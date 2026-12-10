#if !defined(_WIN32) && !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L
#endif
#include "async.h"
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
static void wait_for_initializer(void) { Sleep(1); }
#else
#include <time.h>
static void wait_for_initializer(void) {
    const struct timespec pause = {0, 1000000};
    nanosleep(&pause, NULL);
}
#endif

/* Zero means retryable and one means initialized. The initializer uses the
 * current task's address or, outside a task, a thread-local address. */
static _Thread_local unsigned char initializer_thread;

int32_t __vyx_static_enter(_Atomic uintptr_t *guard) {
    uintptr_t state = atomic_load_explicit(guard, memory_order_acquire);
    if (state == 1) return 0;
    void *task = vyx_async_current();
    const uintptr_t owner = (uintptr_t)(task ? task : &initializer_thread);
    for (;;) {
        if (state == 1) return 0;
        if (state == owner) {
            fputs("recursive initialization of a static local\n", stderr);
            exit(EXIT_FAILURE);
        }
        if (!state && atomic_compare_exchange_strong_explicit(guard, &state, owner,
                memory_order_acq_rel, memory_order_acquire)) return 1;
        if (task) vyx_async_sleep(1);
        else wait_for_initializer();
        state = atomic_load_explicit(guard, memory_order_acquire);
    }
}

void __vyx_static_commit(_Atomic uintptr_t *guard) {
    atomic_store_explicit(guard, 1, memory_order_release);
}

void __vyx_static_abort(_Atomic uintptr_t *guard) {
    atomic_store_explicit(guard, 0, memory_order_release);
}
