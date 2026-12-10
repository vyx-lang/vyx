#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>

/* A retained token must never select a new listener, even on another event. */
uint64_t vyx_event_subscription_id(void) {
    static _Atomic uint64_t next;
    uint64_t id = atomic_load_explicit(&next, memory_order_relaxed);
    do {
        if (id == UINT64_MAX) abort();
    } while (!atomic_compare_exchange_weak_explicit(&next, &id, id + 1,
                                                     memory_order_relaxed, memory_order_relaxed));
    return id + 1;
}
