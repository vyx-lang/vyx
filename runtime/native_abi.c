// Preserve the C entry points used by previously compiled Vyx objects.
#include <stddef.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#else
#include <pthread.h>
#endif

extern size_t _ZN3vyx7runtime5panic13checked_bytesEii(int, int);
extern int _ZN3vyx7runtime5panic13panic_messageERKu7vyx_str(const void *);
extern void *_ZN3vyx7runtime5panic12allocate_envEu9vyx_usize(size_t);
extern void _ZN3vyx7runtime5panic11release_envEPv(void *);

size_t rt_mem_size(int count, int words) {
    return _ZN3vyx7runtime5panic13checked_bytesEii(count, words);
}

int rt_panic(const void *view) {
    return _ZN3vyx7runtime5panic13panic_messageERKu7vyx_str(view);
}

void *__vyx_env_alloc(size_t bytes) {
    return _ZN3vyx7runtime5panic12allocate_envEu9vyx_usize(bytes);
}

void __vyx_env_release(void *env) {
    _ZN3vyx7runtime5panic11release_envEPv(env);
}

// The pinned bootstrap compiler predates the Vyx cfn type.
void rt_call_env_destructor(void *env) {
    void (*destroy)(void *);
    memcpy(&destroy, env, sizeof destroy);
    destroy(env);
}

FILE *rt_stdout_stream(void) { return stdout; }
FILE *rt_stderr_stream(void) { return stderr; }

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

void *rt_heap_aligned_allocate(size_t bytes, size_t alignment) {
    if (alignment == 0 || (alignment & (alignment - 1)) != 0) return NULL;
    const size_t mask = alignment - 1;
    if (mask > SIZE_MAX - sizeof(void *)) return NULL;
    const size_t overhead = mask + sizeof(void *);
    if (bytes > SIZE_MAX - overhead) return NULL;
    void *allocation = malloc(bytes + overhead);
    if (!allocation) return NULL;
    unsigned char *start = (unsigned char *)allocation + sizeof(void *);
    unsigned char *aligned = start + ((-(uintptr_t)start) & mask);
    memcpy(aligned - sizeof(void *), &allocation, sizeof allocation);
    return aligned;
}

void rt_heap_aligned_release(void *address) {
    void *allocation;
    memcpy(&allocation, (unsigned char *)address - sizeof(void *), sizeof allocation);
    free(allocation);
}
