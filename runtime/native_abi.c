#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#else
#include <pthread.h>
#endif

// Use system TLS keys so LLVM's JIT can load this archive on the host.
static uintptr_t allocate_thread_id(void) {
    static _Atomic uintptr_t next;
    uintptr_t previous = atomic_load_explicit(&next, memory_order_relaxed);
    do {
        if (previous == UINTPTR_MAX) abort();
    } while (!atomic_compare_exchange_weak_explicit(&next, &previous, previous + 1,
                                                     memory_order_relaxed, memory_order_relaxed));
    return previous + 1;
}

#ifdef _WIN32
static DWORD thread_id_key;
static BOOL CALLBACK create_thread_id_key(PINIT_ONCE once, PVOID parameter, PVOID *context) {
    (void)once;
    (void)parameter;
    (void)context;
    thread_id_key = TlsAlloc();
    return thread_id_key != TLS_OUT_OF_INDEXES;
}

uint64_t rt_local_thread_id(void) {
    static INIT_ONCE once = INIT_ONCE_STATIC_INIT;
    if (!InitOnceExecuteOnce(&once, create_thread_id_key, NULL, NULL)) abort();
    uintptr_t id = (uintptr_t)TlsGetValue(thread_id_key);
    if (id == 0) {
        id = allocate_thread_id();
        if (!TlsSetValue(thread_id_key, (void *)id)) abort();
    }
    return id;
}
#else
static pthread_key_t thread_id_key;
static void create_thread_id_key(void) {
    if (pthread_key_create(&thread_id_key, NULL) != 0) abort();
}

uint64_t rt_local_thread_id(void) {
    static pthread_once_t once = PTHREAD_ONCE_INIT;
    if (pthread_once(&once, create_thread_id_key) != 0) abort();
    uintptr_t id = (uintptr_t)pthread_getspecific(thread_id_key);
    if (id == 0) {
        id = allocate_thread_id();
        if (pthread_setspecific(thread_id_key, (void *)id) != 0) abort();
    }
    return id;
}
#endif
