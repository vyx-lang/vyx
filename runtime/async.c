/* Cooperative tasks run on the calling thread. A suspended task retains its
 * native stack (including Vyx locals, borrows and pending destructors). */
#if defined(__APPLE__)
#define _XOPEN_SOURCE 600
#define _DARWIN_C_SOURCE
#elif !defined(_WIN32)
#define _XOPEN_SOURCE 700
#define _DEFAULT_SOURCE
#endif
#include "async.h"
#include <stdlib.h>
#include <stdio.h>

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
typedef void *NativeContext;
#else
#include <errno.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#if defined(__ANDROID__)
typedef void *NativeContext;
extern void vyx_android_switch(void **from, void *to, void (*entry)(void), void *shadow);
#else
#include <ucontext.h>
typedef ucontext_t NativeContext;
#endif
#endif

typedef struct Task Task;
typedef struct {
    NativeContext root;
#ifdef _WIN32
    int converted;
#endif
    Task *current;
    Task *first, *last;
    Task *timers;
} Executor;

struct Task {
    Executor *executor;
    NativeContext frame;
#ifndef _WIN32
    void *mapping;
    size_t mapping_size;
#if defined(__ANDROID__)
    void (*first_entry)(void);
    void *shadow;
#endif
#endif
    void (*entry)(void *);
    void *context;
    Task *next;
    Task *waiting_for;
    Task *first_waiter, *last_waiter;
    uint64_t deadline;
    int started, done;
};

static _Thread_local Executor executor;
static const size_t stack_size = 1024 * 1024;

void *vyx_async_current(void) { return executor.current; }

static void fail(const char *message) {
    fprintf(stderr, "Vyx async: %s\n", message);
    abort();
}

static Task *checked(void *handle) {
    Task *task = handle;
    if (!task || task->executor != &executor) fail("invalid or foreign task handle");
    return task;
}

static void enqueue(Task *task) {
    task->next = NULL;
    if (executor.last) executor.last->next = task;
    else executor.first = task;
    executor.last = task;
}

static uint64_t now_us(void) {
#ifdef _WIN32
    static _Thread_local LARGE_INTEGER frequency;
    LARGE_INTEGER counter;
    if (!frequency.QuadPart && !QueryPerformanceFrequency(&frequency)) fail("clock frequency unavailable");
    if (!QueryPerformanceCounter(&counter)) fail("clock unavailable");
    uint64_t count = (uint64_t)counter.QuadPart;
    uint64_t rate = (uint64_t)frequency.QuadPart;
    return (count / rate) * 1000000 + ((count % rate) * 1000000) / rate;
#else
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) fail("clock_gettime failed");
    return (uint64_t)t.tv_sec * 1000000 + (uint64_t)t.tv_nsec / 1000;
#endif
}

static uint64_t after_ms(uint64_t duration) {
    uint64_t now = now_us();
    return duration > (UINT64_MAX - now) / 1000 ? UINT64_MAX : now + duration * 1000;
}

static void sleep_until(uint64_t deadline) {
    uint64_t now = now_us();
    if (deadline <= now) return;
    uint64_t duration = deadline - now;
    /* Bound each OS wait to a day so that DWORD and time_t stay in range. */
    if (duration > UINT64_C(86400000000)) duration = UINT64_C(86400000000);
#ifdef _WIN32
    Sleep((DWORD)((duration + 999) / 1000));
#else
    struct timespec t = {(time_t)(duration / 1000000), (long)(duration % 1000000) * 1000};
    if (nanosleep(&t, NULL) && errno != EINTR) fail("nanosleep failed");
#endif
}

static void suspend(Task *task) {
#ifdef _WIN32
    (void)task;
    SwitchToFiber(executor.root);
#elif defined(__ANDROID__)
    vyx_android_switch(&task->frame, executor.root, NULL, NULL);
#else
    if (swapcontext(&task->frame, &executor.root)) fail("suspension failed");
#endif
}

static void finish(Task *task) {
    task->done = 1;
    while (task->first_waiter) {
        Task *waiter = task->first_waiter;
        task->first_waiter = waiter->next;
        waiter->waiting_for = NULL;
        enqueue(waiter);
    }
    task->last_waiter = NULL;
}

#ifdef _WIN32
static VOID CALLBACK task_main(void *unused) {
    (void)unused;
#else
static void task_main(void) {
#endif
    Task *task = executor.current;
    task->entry(task->context);
    finish(task);
    suspend(task);
    fail("completed task resumed");
}

static void start(Task *task) {
#ifdef _WIN32
    task->frame = CreateFiberEx(0, stack_size, FIBER_FLAG_FLOAT_SWITCH, task_main, NULL);
    if (!task->frame) fail("CreateFiberEx failed");
#else
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0) fail("invalid page size");
    size_t bytes = ((stack_size + page - 1) / page) * page;
    task->mapping_size = bytes + page;
#if defined(__ANDROID__) && defined(__aarch64__)
    // AArch64's shadow stack grows upwards. Place it below the guard page
    // of the downward-growing native stack so both overflows hit the guard.
    size_t shadow_size = ((64 * 1024 + page - 1) / page) * page;
    task->mapping_size += shadow_size;
#endif
    task->mapping = mmap(NULL, task->mapping_size, PROT_NONE,
                         MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (task->mapping == MAP_FAILED) fail("cannot allocate task stack");
    void *stack = (char *)task->mapping + page;
#if defined(__ANDROID__) && defined(__aarch64__)
    task->shadow = task->mapping;
    if (mprotect(task->shadow, shadow_size, PROT_READ | PROT_WRITE)) fail("cannot protect shadow stack");
    stack = (char *)stack + shadow_size;
#endif
    if (mprotect(stack, bytes, PROT_READ | PROT_WRITE)) fail("cannot protect task stack");
#if defined(__ANDROID__)
    task->frame = (char *)stack + bytes;
    task->first_entry = task_main;
#else
    if (getcontext(&task->frame)) fail("getcontext failed");
    task->frame.uc_stack.ss_sp = stack;
    task->frame.uc_stack.ss_size = bytes;
    task->frame.uc_stack.ss_flags = 0;
    task->frame.uc_link = NULL;
    makecontext(&task->frame, task_main, 0);
#endif
#endif
    task->started = 1;
}

static void enter_executor(void) {
#ifdef _WIN32
    executor.converted = !IsThreadAFiber();
    executor.root = executor.converted ? ConvertThreadToFiberEx(NULL, FIBER_FLAG_FLOAT_SWITCH) : GetCurrentFiber();
    if (!executor.root) fail("ConvertThreadToFiberEx failed");
#endif
}

static void leave_executor(void) {
#ifdef _WIN32
    if (executor.converted && !ConvertFiberToThread()) fail("ConvertFiberToThread failed");
#endif
}

static void run_one(void) {
    Task *task = executor.first;
    executor.first = task->next;
    if (!executor.first) executor.last = NULL;
    task->next = NULL;
    if (!task->started) start(task);
    executor.current = task;
#ifdef _WIN32
    SwitchToFiber(task->frame);
    if (task->done) DeleteFiber(task->frame);
#else
#if defined(__ANDROID__)
    void (*entry)(void) = task->first_entry;
    task->first_entry = NULL;
    vyx_android_switch(&executor.root, task->frame, entry, task->shadow);
#else
    if (swapcontext(&executor.root, &task->frame)) fail("resumption failed");
#endif
    if (task->done && munmap(task->mapping, task->mapping_size)) fail("cannot free task stack");
#endif
    executor.current = NULL;
}

static void wake_timers(void) {
    if (!executor.timers) return;
    uint64_t now = now_us();
    while (executor.timers && executor.timers->deadline <= now) {
        Task *task = executor.timers;
        executor.timers = task->next;
        enqueue(task);
    }
}

/* A promise uses the same wait queue as a scheduled task. */
void *vyx_async_event(void) {
    Task *task = calloc(1, sizeof(*task));
    if (!task) fail("cannot allocate task handle");
    task->executor = &executor;
    return task;
}

void vyx_async_signal(void *handle) {
    Task *event = checked(handle);
    if (event->entry || event->done) fail("invalid promise completion");
    finish(event);
}

void *vyx_async_spawn(void (*entry)(void *), void *context) {
    if (!entry) fail("missing task entry");
    Task *task = vyx_async_event();
    task->entry = entry;
    task->context = context;
    enqueue(task);
    return task;
}

int32_t vyx_async_ready(void *handle) { return checked(handle)->done; }

void vyx_async_wait(void *handle) {
    Task *target = checked(handle);
    if (target->done) return;
    Task *self = executor.current;
    if (self) {
        for (Task *t = target; t; t = t->waiting_for) {
            if (t == self) fail("cyclic task wait");
        }
        self->waiting_for = target;
        if (target->last_waiter) target->last_waiter->next = self;
        else target->first_waiter = self;
        target->last_waiter = self;
        suspend(self);
        return;
    }
    enter_executor();
    while (!target->done) {
        wake_timers();
        if (executor.first) run_one();
        else if (executor.timers) sleep_until(executor.timers->deadline);
        else fail("no task can make progress");
    }
    leave_executor();
}

void vyx_async_release(void *handle) {
    vyx_async_wait(handle);
    free(handle);
}

void vyx_async_yield(void) {
    Task *self = executor.current;
    wake_timers();
    if (self) {
        enqueue(self);
        suspend(self);
    } else if (executor.first) {
        enter_executor();
        run_one();
        leave_executor();
    }
}

void vyx_async_sleep(uint64_t milliseconds) {
    if (!milliseconds) {
        vyx_async_yield();
        return;
    }
    uint64_t deadline = after_ms(milliseconds);
    Task *self = executor.current;
    if (self) {
        self->deadline = deadline;
        Task **pos = &executor.timers;
        while (*pos && (*pos)->deadline <= deadline) pos = &(*pos)->next;
        self->next = *pos;
        *pos = self;
        suspend(self);
        return;
    }
    enter_executor();
    while (now_us() < deadline) {
        wake_timers();
        if (executor.first) run_one();
        else if (executor.timers && executor.timers->deadline < deadline) sleep_until(executor.timers->deadline);
        else sleep_until(deadline);
    }
    leave_executor();
}
