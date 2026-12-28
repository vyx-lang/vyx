#if !defined(_WIN32) && !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L
#endif
#include "monotonic.h"
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#else
#include <time.h>
#endif
uint64_t vyx_time_monotonic_nanos(void) {
#ifdef _WIN32
    LARGE_INTEGER ticks,hz;
    if(!QueryPerformanceFrequency(&hz)||hz.QuadPart<=0||!QueryPerformanceCounter(&ticks)||ticks.QuadPart<0)return UINT64_MAX;
    const uint64_t f=(uint64_t)hz.QuadPart,t=(uint64_t)ticks.QuadPart;
    const uint64_t seconds=t/f,remainder=t%f;
    if(seconds>UINT64_MAX/1000000000ULL||remainder>UINT64_MAX/1000000000ULL)return UINT64_MAX;
    const uint64_t whole=seconds*1000000000ULL,part=remainder*1000000000ULL/f;
    if(part>=UINT64_MAX-whole)return UINT64_MAX;
    return whole+part;
#else
    struct timespec ts;
    if(clock_gettime(CLOCK_MONOTONIC,&ts)!=0||ts.tv_sec<0||ts.tv_nsec<0||ts.tv_nsec>=1000000000L)return UINT64_MAX;
    const uint64_t seconds=(uint64_t)ts.tv_sec;
    if(seconds>UINT64_MAX/1000000000ULL)return UINT64_MAX;
    const uint64_t whole=seconds*1000000000ULL,part=(uint64_t)ts.tv_nsec;
    if(part>=UINT64_MAX-whole)return UINT64_MAX;
    return whole+part;
#endif
}
