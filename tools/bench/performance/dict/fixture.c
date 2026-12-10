#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#ifdef _WIN32
#include <windows.h>
#else
#include <time.h>
#endif

// All clients receive identical precomputed input arrays and use the same clock.
static uint32_t *keys, *hits, *misses;
static uint32_t count;
static uint64_t stamps[6];
static unsigned phase;

static uint32_t mix(uint32_t x) {
    x ^= x >> 16;
    x *= UINT32_C(0x7feb352d);
    x ^= x >> 15;
    x *= UINT32_C(0x846ca68b);
    return x ^ (x >> 16);
}

uint32_t bench_init(void) {
    uint32_t seed;
    if (scanf("%" SCNu32 " %" SCNu32, &count, &seed) != 2 ||
        count == 0 || count > (1u << 26)) abort();
    keys = malloc(count * sizeof(*keys));
    hits = malloc(count * sizeof(*hits));
    misses = malloc(count * sizeof(*misses));
    if (!keys || !hits || !misses) abort();
    for (uint32_t i = 0; i < count; ++i) {
        keys[i] = hits[i] = mix(seed + i);
        misses[i] = mix(seed + count + i);
    }
    for (uint32_t i = count; i > 1; --i) {
        seed = seed * UINT32_C(1664525) + UINT32_C(1013904223);
        uint32_t j = mix(seed) % i;
        uint32_t temp = hits[j];
        hits[j] = hits[i - 1];
        hits[i - 1] = temp;
    }
    return count;
}

const uint32_t *bench_keys(void) { return keys; }
const uint32_t *bench_hits(void) { return hits; }
const uint32_t *bench_misses(void) { return misses; }

void bench_stamp(void) {
#ifdef _WIN32
    LARGE_INTEGER value;
    if (!QueryPerformanceCounter(&value)) abort();
    stamps[phase++] = (uint64_t)value.QuadPart;
#else
    struct timespec value;
    if (clock_gettime(CLOCK_MONOTONIC, &value)) abort();
    stamps[phase++] = (uint64_t)value.tv_sec * UINT64_C(1000000000) + value.tv_nsec;
#endif
}

int bench_finish(uint64_t read_sum, uint32_t false_hits, uint64_t updated, uint32_t removed,
                 uint32_t initial_size, uint32_t final_size) {
    uint64_t expected = (uint64_t)count * (count + 1) / 2;
    if (phase != 6 || read_sum != expected || false_hits ||
        updated != expected + count || removed != count || initial_size != count || final_size != 0) {
        fprintf(stderr, "dict validation failed: hits=%" PRIu64 " misses=%" PRIu32
                " updated=%" PRIu64 " removed=%" PRIu32 " sizes=%" PRIu32 "/%" PRIu32 "\n",
                read_sum, false_hits, updated, removed, initial_size, final_size);
        return 1;
    }
    double frequency = 1e9;
#ifdef _WIN32
    LARGE_INTEGER f;
    if (!QueryPerformanceFrequency(&f)) abort();
    frequency = (double)f.QuadPart;
#endif
    for (unsigned i = 0; i < 5; ++i)
        printf("%.6f%c", (stamps[i+1] - stamps[i]) * 1e3 / frequency, i == 4 ? '\n' : ' ');
    free(misses); free(hits); free(keys);
    return 0;
}
