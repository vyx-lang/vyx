/* Internal compiler-only bounded parallel region. No per-task process launch,
   callbacks use independent TLS storage or explicitly immutable input views. */
#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
/* Darwin's processor-count selector is an extension to strict POSIX. */
#if defined(__APPLE__)
#define _DARWIN_C_SOURCE
#endif
#endif
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <stdatomic.h>
#include <time.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <process.h>
#else
#include <pthread.h>
#include <unistd.h>
#endif

typedef void (*VyxCompilerTask)(void *, int32_t);
typedef struct {
    void *context;
    VyxCompilerTask task;
    atomic_uint next;
    atomic_uint participating;
    uint32_t count;
} VyxCompilerRegion;

typedef struct {
    VyxCompilerRegion *region;
    uint32_t first;
} VyxCompilerWorker;

/* Each successfully started worker owns one initial job. The remaining jobs
   are dynamically claimed as before. In particular, a fast caller cannot
   exhaust the whole region while an OS-created worker is still being
   scheduled. Participation counts actual callbacks, not thread creation. */
static void drain(VyxCompilerRegion *r,uint32_t first,uint32_t spare_begin,uint32_t spare_end) {
    atomic_fetch_add_explicit(&r->participating,1u,memory_order_relaxed);
    r->task(r->context,(int32_t)first);
    /* Only the caller receives any reserved jobs for a failed launch. */
    for(uint32_t i=spare_begin;i<spare_end;++i)r->task(r->context,(int32_t)i);
    for (;;) {
        uint32_t i=atomic_fetch_add_explicit(&r->next,1u,memory_order_relaxed);
        if(i>=r->count) return;
        r->task(r->context,(int32_t)i);
    }
}
#ifdef _WIN32
static unsigned __stdcall worker(void *p) {
    VyxCompilerWorker *w=(VyxCompilerWorker *)p;drain(w->region,w->first,0,0);return 0;
}
#else
static void *worker(void *p) {
    VyxCompilerWorker *w=(VyxCompilerWorker *)p;drain(w->region,w->first,0,0);return NULL;
}
#endif

/* Environment fallback is valid for the project runner's per-child budget.
   Explicit CLI overrides the env only for this driver invocation. */
int32_t rt_compiler_workers(int32_t request) {
    if(request>=1 && request<=64) return request;
    if(request!=0) return -1;
    const char *s=getenv("VYX_FRONTEND_JOBS");
    if(s && *s) {
        unsigned n=0;
        for(;*s;++s) {
            if(*s<'0'||*s>'9'||n>64) return -1;
            n=n*10u+(unsigned)(*s-'0');
        }
        return n>=1&&n<=64?(int32_t)n:-1;
    }
#ifdef _WIN32
    return GetActiveProcessorCount(ALL_PROCESSOR_GROUPS)>1?2:1;
#elif defined(_SC_NPROCESSORS_ONLN)
    return sysconf(_SC_NPROCESSORS_ONLN)>1?2:1;
#else
    /* POSIX does not require a processor-count selector. Avoid guessing
       hardware concurrency; explicit --jobs still works on these hosts. */
    return 1;
#endif
}

/* The caller participates; creation pressure only reduces the actual team.
   Every job is claimed once, even if starting some OS threads fails. Join is
   the publication fence before reading any callback output. */
int32_t rt_compiler_parallel_for(void *context,VyxCompilerTask task,int32_t count,int32_t workers) {
    if(!task||count<0||workers<1||workers>64)return -1;
    if(!count)return 0;
    if(workers>count)workers=count;
    /* Reserve [0, workers) for initial callbacks. A failed start leaves
       reservations [started+1, workers) to the caller, never to the tail. */
    VyxCompilerRegion r={context,task,ATOMIC_VAR_INIT((uint32_t)workers),ATOMIC_VAR_INIT(0u),(uint32_t)count};
    VyxCompilerWorker jobs[63];
    int started=0;
#ifdef _WIN32
    HANDLE threads[63];
    for(int i=1;i<workers;++i) {
        jobs[started]=(VyxCompilerWorker){&r,(uint32_t)i};
        uintptr_t h=_beginthreadex(NULL,0,worker,&jobs[started],0,NULL);
        if(!h)break;
        threads[started++]=(HANDLE)h;
    }
    drain(&r,0,(uint32_t)started+1,(uint32_t)workers);
    for(int i=0;i<started;++i) {if(WaitForSingleObject(threads[i],INFINITE)!=WAIT_OBJECT_0)abort();CloseHandle(threads[i]);}
#else
    pthread_t threads[63];
    for(int i=1;i<workers;++i) {
        jobs[started]=(VyxCompilerWorker){&r,(uint32_t)i};
        if(pthread_create(&threads[started],NULL,worker,&jobs[started])!=0)break;
        ++started;
    }
    drain(&r,0,(uint32_t)started+1,(uint32_t)workers);
    for(int i=0;i<started;++i)if(pthread_join(threads[i],NULL)!=0)abort();
#endif
    return (int32_t)atomic_load_explicit(&r.participating,memory_order_relaxed);
}

uint64_t rt_compiler_clock_ns(void) {
#ifdef _WIN32
    LARGE_INTEGER t,f;
    if(!QueryPerformanceCounter(&t)||!QueryPerformanceFrequency(&f)||f.QuadPart<=0)return 0;
    uint64_t ticks=(uint64_t)t.QuadPart, hz=(uint64_t)f.QuadPart;
    return (ticks/hz)*UINT64_C(1000000000)+(ticks%hz)*UINT64_C(1000000000)/hz;
#else
    struct timespec t;
    if(clock_gettime(CLOCK_MONOTONIC,&t)!=0)return 0;
    return (uint64_t)t.tv_sec*UINT64_C(1000000000)+(uint64_t)t.tv_nsec;
#endif
}
