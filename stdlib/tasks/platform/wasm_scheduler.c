/* A freestanding, single-instance WebAssembly executor. It runs only
   heap-frame polls (or finite compatibility entries) and never fabricates
   native threads. Timer deadlines advance a deterministic logical clock
   when the ready queue is empty; there is no host clock import. */
#include <stddef.h>
#include <stdint.h>

#if !defined(__wasm32__) || defined(__wasm_atomics__)
#error "This executor is for single-threaded bare wasm32 only"
#endif

extern void *malloc(size_t);
extern void free(void *);
extern int posix_memalign(void **, size_t, size_t);
extern void abort(void);

typedef void (*entry_fn)(void *);
typedef int32_t (*poll_fn)(void *);
typedef struct task task;
typedef struct queue { task *first, *last; } queue;

struct task {
    entry_fn entry;
    poll_fn poll;
    void *context;
    task *next, *waiting_for;
    int32_t *word, *cancel;
    int32_t expected, budget;
    uintptr_t epoch;
    uint64_t deadline;
    int watched_epoch, parked, done, urgent, detached;
    entry_fn cleanup;
    void *cleanup_data;
};

static queue normal, priority;
static task *blocked, *current;
static unsigned priority_turns, live;
static uintptr_t epoch = 1;
static uint64_t clock_ms = 1;

static uint64_t earlier(uint64_t a, uint64_t b) {
    return !a || (b && b < a) ? b : a;
}
static int expired(uint64_t deadline) { return deadline && clock_ms >= deadline; }
static uint64_t deadline_after(uint64_t ms) {
    return UINT64_MAX - clock_ms < ms ? UINT64_MAX : clock_ms + ms;
}

static task *checked(void *handle) {
    if (!handle) abort();
    return (task *)handle;
}
static task *create(entry_fn entry, poll_fn poll, void *data) {
    task *t = (task *)malloc(sizeof(task));
    if (!t) abort();
    *t = (task){.entry = entry, .poll = poll, .context = data};
    ++live;
    return t;
}
static void destroy(task *t) {
    if (!t->done || !live) abort();
    --live;
    free(t);
}
static void push(queue *q, task *t) {
    t->next = NULL;
    if (q->last) q->last->next = t; else q->first = t;
    q->last = t;
}
static task *pop(queue *q) {
    task *t = q->first;
    if (!t) abort();
    q->first = t->next;
    if (!q->first) q->last = NULL;
    t->next = NULL;
    return t;
}
static void enqueue(task *t) { push(t->urgent ? &priority : &normal, t); }
static int has_ready(void) { return normal.first || priority.first; }
static task *next_ready(void) {
    if (priority.first && (priority_turns < 8 || !normal.first)) {
        ++priority_turns;
        return pop(&priority);
    }
    priority_turns = 0;
    return pop(&normal);
}
static void changed(void) {
    if (++epoch == 0) ++epoch;
}
static void wake(void) {
    task **link = &blocked;
    while (*link) {
        task *t = *link;
        int ready = (t->word && *t->word != t->expected)
                 || (t->watched_epoch && t->epoch != epoch)
                 || expired(t->deadline);
        if (ready) {
            *link = t->next;
            t->word = NULL;
            enqueue(t);
        } else {
            link = &t->next;
        }
    }
}
static void dependency(task *owner, task *target) {
    for (task *t = target; t; t = t->waiting_for)
        if (t == owner) abort();
    if (owner) owner->waiting_for = target;
}
static void park(task *t, int32_t *word, int32_t expected,
                 uintptr_t observed, int watch_epoch, uint64_t deadline) {
    if (!t || !t->poll || t->parked) abort();
    t->word = word;
    t->expected = expected;
    t->epoch = observed;
    t->watched_epoch = watch_epoch;
    t->deadline = deadline;
    t->parked = 1;
    t->next = blocked;
    blocked = t;
}
static void finish(task *t) {
    if (t->done || t->parked) abort();
    if (t->detached && t->cleanup_data) {
        void *data = t->cleanup_data;
        t->cleanup_data = NULL;
        t->cleanup(data);
    }
    t->done = 1;
    changed();
}
static void run_one(void) {
    task *t = next_ready();
    task *previous = current;
    current = t;
    t->parked = 0;
    t->waiting_for = NULL;
    t->budget = 128;
    if (t->poll) {
        if (t->poll(t->context)) finish(t);
        else if (!t->parked) enqueue(t);
    } else {
        if (!t->entry) abort();
        t->entry(t->context);
        finish(t);
    }
    current = previous;
    if (t->detached && t->done) destroy(t);
}
// Run an available poll first. With no ready work, advance only to the
// earliest logical deadline. A missing deadline means a causal deadlock,
// rather than a fictitious wall-clock sleep.
static int drive(uint64_t limit) {
    wake();
    if (has_ready()) { run_one(); return 1; }
    uint64_t next = limit;
    for (task *t = blocked; t; t = t->next) next = earlier(next, t->deadline);
    if (!next || next <= clock_ms) return 0;
    clock_ms = next;
    wake();
    return 1;
}
static void wait_task(task *target) {
    if (target->done) return;
    task *owner = current;
    dependency(owner, target);
    while (!target->done)
        if (!drive(0)) abort();
    if (owner) owner->waiting_for = NULL;
}

void *vyx_async_spawn(entry_fn entry, void *data) {
    if (!entry) abort();
    task *t = create(entry, NULL, data);
    enqueue(t);
    return t;
}
void *vyx_async_spawn_poll(poll_fn poll, void *data) {
    if (!poll) abort();
    task *t = create(NULL, poll, data);
    enqueue(t);
    return t;
}
void *vyx_async_event(void) { return create(NULL, NULL, NULL); }
void vyx_async_signal(void *handle) {
    task *t = checked(handle);
    if (t->entry || t->poll) abort();
    finish(t);
}
int32_t vyx_async_ready(void *handle) { return checked(handle)->done; }
void vyx_async_wait(void *handle) { wait_task(checked(handle)); }
void vyx_async_release(void *handle) {
    task *t = checked(handle);
    if (t->detached) abort();
    wait_task(t);
    destroy(t);
}
int32_t vyx_async_can_detach_local(void *handle) {
    task *t = checked(handle);
    return !t->detached && (t->entry || t->poll);
}
void vyx_async_detach_local(void *handle, entry_fn cleanup, void *data) {
    task *t = checked(handle);
    if (!vyx_async_can_detach_local(handle) || !cleanup || !data) abort();
    if (t->done) {
        cleanup(data);
        destroy(t);
        return;
    }
    t->detached = 1;
    t->cleanup = cleanup;
    t->cleanup_data = data;
}
void vyx_async_yield(void) {
    wake();
    if (has_ready()) run_one();
}
void vyx_async_sleep(uint64_t ms) {
    if (!ms) { vyx_async_yield(); return; }
    uint64_t deadline = deadline_after(ms);
    while (!expired(deadline) && !(current && current->cancel && *current->cancel != 1))
        if (!drive(deadline)) abort();
}
uintptr_t vyx_async_epoch(void) { return epoch; }
void vyx_async_notify(void) { changed(); }
uint64_t vyx_async_deadline(uint64_t ms) { return deadline_after(ms); }
int32_t vyx_async_expired(uint64_t deadline) { return expired(deadline); }
int32_t vyx_async_active(void) { return live != 0; }
void *vyx_async_current(void) { return current; }
void vyx_async_bind_cancel(int32_t *control) {
    if (current) current->cancel = control;
}
int32_t *vyx_async_cancel_word(void) { return current ? current->cancel : NULL; }
int32_t vyx_async_wait_word(int32_t *word, int32_t expected, uint64_t deadline) {
    if (!word) abort();
    while (*word == expected && !expired(deadline))
        if (!drive(deadline)) abort();
    return *word != expected;
}
void vyx_async_wait_flag(int32_t *word) { (void)vyx_async_wait_word(word, 0, 0); }
void vyx_async_wait_epoch(uintptr_t observed, uint64_t deadline) {
    while (epoch == observed && !expired(deadline))
        if (!drive(deadline)) abort();
}
void vyx_async_prioritize(void *handle) {
    task *t = checked(handle);
    if (t->done || t->urgent) return;
    t->urgent = 1;
    task *previous = NULL;
    for (task *item = normal.first; item; item = item->next) {
        if (item == t) {
            if (previous) previous->next = item->next; else normal.first = item->next;
            if (normal.last == item) normal.last = previous;
            push(&priority, item);
            return;
        }
        previous = item;
    }
}

void vyx_async_frame_wait_task_request(void *handle, uintptr_t observed, uint64_t deadline) {
    if (!current || !current->poll) { vyx_async_wait_epoch(observed, deadline); return; }
    if (handle) dependency(current, checked(handle));
    park(current, NULL, 0, observed, 1, deadline);
}
void vyx_async_frame_wait_request(uintptr_t observed, uint64_t deadline) {
    vyx_async_frame_wait_task_request(NULL, observed, deadline);
}
void vyx_async_frame_sleep_request(uint64_t ms) {
    if (!ms) return;
    if (!current || !current->poll) { vyx_async_sleep(ms); return; }
    int32_t *control = current->cancel;
    if (control && *control != 1) return;
    park(current, control, 1, epoch, 0, deadline_after(ms));
}
void vyx_async_frame_suspend_marker(void) {
    if (current && current->poll) abort();
    vyx_async_yield();
}
int32_t vyx_async_frame_is_active(void) { return current && current->poll; }
int32_t vyx_async_frame_budget(void) {
    if (!current || !current->poll) return 0;
    if (current->budget) --current->budget;
    return current->budget == 0;
}
void vyx_async_frame_offer_move(void) { /* one executor, no foreign worker */ }

// Host-driven applications may optionally advance logical time and run one
// ready callback themselves. No host functions or threads are imported.
int32_t vyx_wasm_async_step(uint64_t now) {
    if (now > clock_ms) clock_ms = now;
    wake();
    if (!has_ready()) return 0;
    run_one();
    return 1;
}
uint64_t vyx_wasm_async_time(void) { return clock_ms; }
uint64_t vyx_wasm_async_next_deadline(void) {
    uint64_t next = 0;
    for (task *t = blocked; t; t = t->next) next = earlier(next, t->deadline);
    return next;
}

void *vyx_async_coro_allocate(uint64_t bytes, uint64_t alignment) {
    if (bytes > SIZE_MAX || !alignment || alignment > SIZE_MAX || (alignment & (alignment - 1))) abort();
    size_t a = (size_t)alignment;
    if (a < sizeof(void *)) a = sizeof(void *);
    void *out = NULL;
    if (posix_memalign(&out, a, bytes ? (size_t)bytes : 1) || !out) abort();
    return out;
}
void vyx_async_coro_release(void *memory, uint64_t alignment) {
    (void)alignment;
    free(memory);
}
