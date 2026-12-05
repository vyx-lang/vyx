#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <psapi.h>
#include <stdint.h>
#include <stdio.h>
static uint64_t before;
static uint64_t private_usage(void) {
    PROCESS_MEMORY_COUNTERS_EX info = {0};
    if (!K32GetProcessMemoryInfo(GetCurrentProcess(), (PROCESS_MEMORY_COUNTERS *)&info, sizeof(info))) return UINT64_MAX;
    return info.PrivateUsage;
}
int32_t vxc_test_memory_begin(void) { before = private_usage(); return before == UINT64_MAX; }
int64_t vxc_test_memory_end(void) {
    uint64_t after = private_usage();
    if (after == UINT64_MAX) return -1;
    printf("commit before=%llu after=%llu\n", (unsigned long long)before, (unsigned long long)after);
    return after > before ? (int64_t)(after - before) : 0;
}
