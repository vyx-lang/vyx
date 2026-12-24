/* Native resources only. Admission, the work queue, task ownership and
   wakeups are shared with the default SDK backend in parallel.vyx. */
#if !defined(_WIN32) && !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L
#endif
#include <limits.h>
#include <stdint.h>
#include <stdlib.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <process.h>
typedef SRWLOCK queue_lock;
#else
#include <pthread.h>
#include <unistd.h>
typedef pthread_mutex_t queue_lock;
#endif

void *vyx_portable_queue_mutex(void) {
    queue_lock *lock = malloc(sizeof *lock);
    if (!lock) return NULL;
#ifdef _WIN32
    InitializeSRWLock(lock);
#else
    if (pthread_mutex_init(lock, NULL)) { free(lock); return NULL; }
#endif
    return lock;
}
void vyx_portable_queue_acquire(void *lock) {
#ifdef _WIN32
    AcquireSRWLockExclusive(lock);
#else
    if (pthread_mutex_lock(lock)) abort();
#endif
}
void vyx_portable_queue_release(void *lock) {
#ifdef _WIN32
    ReleaseSRWLockExclusive(lock);
#else
    if (pthread_mutex_unlock(lock)) abort();
#endif
}
void vyx_portable_queue_destroy(void *lock) {
#ifndef _WIN32
    if (pthread_mutex_destroy(lock)) abort();
#endif
    free(lock);
}
int32_t vyx_portable_worker_count(void) {
#ifdef _WIN32
    DWORD_PTR process_mask, system_mask;
    if (GetProcessAffinityMask(GetCurrentProcess(), &process_mask, &system_mask) && process_mask) {
        int count = 0;
        while (process_mask) { process_mask &= process_mask - 1; ++count; }
        return count;
    }
    SYSTEM_INFO info;
    GetSystemInfo(&info);
    return info.dwNumberOfProcessors ? (int32_t)info.dwNumberOfProcessors : 1;
#else
    long count = sysconf(_SC_NPROCESSORS_ONLN);
    return count < 1 ? 1 : count > INT32_MAX ? INT32_MAX : (int32_t)count;
#endif
}

typedef void (*worker_entry)(void *);
struct worker_start { worker_entry run; void *context; };
#ifdef _WIN32
static unsigned __stdcall run_worker(void *arg)
#else
static void *run_worker(void *arg)
#endif
{
    struct worker_start start = *(struct worker_start *)arg;
    free(arg);
    start.run(start.context);
    return 0;
}

/* The Vyx arena reserves a dispatcher slot before this call. A dispatcher
   drains multiple jobs. The last retiring dispatcher releases a closed queue;
   no thread handle is kept by the pool or by individual task handles. */
int32_t vyx_portable_worker_launch(worker_entry run, void *context) {
    struct worker_start *start = malloc(sizeof *start);
    if (!start) return -1;
    start->run = run;
    start->context = context;
#ifdef _WIN32
    uintptr_t worker = _beginthreadex(NULL, 0, run_worker, start, 0, NULL);
    if (!worker) { free(start); return -1; }
    CloseHandle((HANDLE)worker);
#else
    pthread_t worker;
    pthread_attr_t attr;
    if (pthread_attr_init(&attr)) { free(start); return -1; }
    int status = pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED);
    if (!status) status = pthread_create(&worker, &attr, run_worker, start);
    pthread_attr_destroy(&attr);
    if (status) { free(start); return -1; }
#endif
    return 0;
}
