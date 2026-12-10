#include "../runtime/async.h"
#include <assert.h>
#include <string.h>

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#endif

#ifdef __ANDROID__
#include <fenv.h>
#include <pthread.h>

static pthread_t creator;
static void rounding(void *arg) {
    int mode = *(int *)arg;
    assert(pthread_equal(pthread_self(), creator));
    assert(fesetround(mode) == 0);
    for (int i = 0; i < 32; ++i) {
        vyx_async_yield();
        assert(fegetround() == mode);
    }
}
static void check_android_context(void) {
    creator = pthread_self();
    int initial = fegetround(), down = FE_DOWNWARD, up = FE_UPWARD;
    void *a = vyx_async_spawn(rounding, &down);
    void *b = vyx_async_spawn(rounding, &up);
    vyx_async_release(a);
    vyx_async_release(b);
    assert(fegetround() == initial);
}
#endif

static int trace;
static int wait_count;
static void *target;

static void child(void *context) {
    int *result = context;
    trace = trace * 10 + 3;
    vyx_async_sleep(2);
    *result += 40;
}

static void parent(void *context) {
    int local = 2;
    trace = trace * 10 + 1;
    void *job = vyx_async_spawn(child, &local);
    vyx_async_wait(job);
    assert(vyx_async_ready(job));
    vyx_async_release(job);
    *(int *)context = local;
}

static void observer(void *context) {
    (void)context;
    trace = trace * 10 + 2;
    vyx_async_yield();
    vyx_async_wait(target);
    ++wait_count;
}

static void increment(void *context) { ++*(int *)context; }

#ifdef _WIN32
static void check_existing_fiber(void) {
    void *root = ConvertThreadToFiberEx(NULL, FIBER_FLAG_FLOAT_SWITCH);
    assert(root);
    int result = 0;
    void *work = vyx_async_spawn(increment, &result);
    vyx_async_release(work);
    assert(result == 1 && IsThreadAFiber() && GetCurrentFiber() == root);
    assert(ConvertFiberToThread());
}
#endif

static void wait_indirect(void *context) { vyx_async_wait(*(void **)context); }

int main(int argc, char **argv) {
    if (argc == 2 && strcmp(argv[1], "cycle") == 0) {
        void *right = NULL;
        void *left = vyx_async_spawn(wait_indirect, &right);
        right = vyx_async_spawn(wait_indirect, &left);
        vyx_async_wait(left);
        return 0;
    }
#ifdef __ANDROID__
    check_android_context();
#endif
#ifdef _WIN32
    check_existing_fiber();
#endif
    int result = 0;
    target = vyx_async_spawn(parent, &result);
    void *first = vyx_async_spawn(observer, 0);
    void *second = vyx_async_spawn(observer, 0);
    assert(!vyx_async_ready(target));
    vyx_async_yield();
    assert(trace == 1 && !vyx_async_ready(target));
    vyx_async_wait(second);
    assert(result == 42 && trace == 1223 && wait_count == 2);
    vyx_async_release(target);
    vyx_async_release(first);
    vyx_async_release(second);
    void *unfinished = vyx_async_spawn(increment, &result);
    vyx_async_release(unfinished);
    assert(result == 43);
    void *background = vyx_async_spawn(increment, &result);
    vyx_async_sleep(0);
    assert(result == 44 && vyx_async_ready(background));
    vyx_async_release(background);
    return 0;
}
