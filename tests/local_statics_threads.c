#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include <stdatomic.h>
#include <stdint.h>
#ifdef _WIN32
#include <windows.h>
static void pause_tick(void) { Sleep(1); }
#else
#include <pthread.h>
#include <time.h>
static void pause_tick(void) {
    const struct timespec pause = {0, 1000000};
    nanosleep(&pause, 0);
}
#endif

extern int32_t vyx_read_static(void);
extern uint64_t rt_local_thread_id(void);
enum { workers = 8 };
static atomic_int entered, initializations;
static int32_t values[workers];
static uint64_t thread_ids[workers];

int32_t static_seed(void) {
    int attempt = atomic_fetch_add(&initializations, 1);
    for (int i = 0; i < 20; ++i) pause_tick();
    return attempt == 0 ? -1 : 40;
}

#ifdef _WIN32
static DWORD WINAPI read_shared(void *context) {
#else
static void *read_shared(void *context) {
#endif
    int32_t *result = context;
    const uint64_t id = rt_local_thread_id();
    atomic_fetch_add(&entered, 1);
    while (atomic_load(&entered) < workers) pause_tick();
    *result = vyx_read_static();
    if (id == rt_local_thread_id()) thread_ids[result - values] = id;
    return 0;
}

int main(void) {
#ifdef _WIN32
    HANDLE threads[workers];
    for (int i = 0; i < workers; ++i) {
        threads[i] = CreateThread(0, 0, read_shared, &values[i], 0, 0);
        if (!threads[i]) return 1;
    }
    if (WaitForMultipleObjects(workers, threads, TRUE, 5000) != WAIT_OBJECT_0) return 2;
    for (int i = 0; i < workers; ++i) CloseHandle(threads[i]);
#else
    pthread_t threads[workers];
    for (int i = 0; i < workers; ++i)
        if (pthread_create(&threads[i], 0, read_shared, &values[i])) return 1;
    for (int i = 0; i < workers; ++i)
        if (pthread_join(threads[i], 0)) return 2;
#endif
    int failures = 0;
    for (int i = 0; i < workers; ++i) {
        if (values[i] == -1) ++failures;
        else if (values[i] != 42) return 3;
        if (!thread_ids[i] || thread_ids[i] == rt_local_thread_id()) return 5;
        for (int j = 0; j < i; ++j)
            if (thread_ids[i] == thread_ids[j]) return 6;
    }
    if (failures != 1 || vyx_read_static() != 42 || atomic_load(&initializations) != 2) return 4;
    return 42;
}
