#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include <stdatomic.h>
#ifdef _WIN32
#include <windows.h>
static void pause_tick(void) { Sleep(1); }
#else
#include <time.h>
static void pause_tick(void) {
    struct timespec delay = {0, 1000000};
    nanosleep(&delay, 0);
}
#endif

static atomic_int state;
void sdk_job_gate_wait(void) {
    int idle = 0;
    if (!atomic_compare_exchange_strong(&state, &idle, 1)) return;
    for (int i = 0; i < 3000 && atomic_load(&state) == 1; ++i) pause_tick();
    int waiting = 1;
    atomic_compare_exchange_strong(&state, &waiting, -1);
}
int sdk_job_gate_open(void) {
    for (int i = 0; i < 3000 && atomic_load(&state) == 0; ++i) pause_tick();
    return atomic_exchange(&state, 2) == 1;
}
