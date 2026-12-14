#include <stdatomic.h>
#include <stdint.h>
#ifdef _WIN32
#include <windows.h>
#else
#include <pthread.h>
#endif

extern int storage_worker(int value);
enum { workers = 4 };
static atomic_int arrived;
static int results[workers];

void storage_barrier(void) {
    atomic_fetch_add(&arrived, 1);
    while (atomic_load(&arrived) < workers) {}
}

#ifdef _WIN32
static DWORD WINAPI run(void *arg) {
#else
static void *run(void *arg) {
#endif
    int index = (int)(intptr_t)arg;
    results[index] = storage_worker(index + 1);
    return 0;
}

int test_parallel_storage(void) {
#ifdef _WIN32
    HANDLE threads[workers];
#else
    pthread_t threads[workers];
#endif
    int count = 0;
    for (; count < workers; ++count) {
        void *arg = (void *)(intptr_t)count;
#ifdef _WIN32
        threads[count] = CreateThread(NULL, 0, run, arg, 0, NULL);
        if (!threads[count]) break;
#else
        if (pthread_create(&threads[count], NULL, run, arg) != 0) break;
#endif
    }
    if (count < workers) atomic_store(&arrived, workers);
    int failed = count != workers;
    for (int i = 0; i < count; ++i) {
#ifdef _WIN32
        failed |= WaitForSingleObject(threads[i], INFINITE) != WAIT_OBJECT_0;
        CloseHandle(threads[i]);
#else
        failed |= pthread_join(threads[i], NULL) != 0;
#endif
        failed |= results[i];
    }
    return failed;
}
