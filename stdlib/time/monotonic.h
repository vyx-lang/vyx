#ifndef VYX_STD_TIME_MONOTONIC_H
#define VYX_STD_TIME_MONOTONIC_H
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
/* UINT64_MAX is an unavailable clock, never a valid sample. */
uint64_t vyx_time_monotonic_nanos(void);
#ifdef __cplusplus
}
#endif
#endif
