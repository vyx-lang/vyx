/* Tiny callbacks, independent OS-thread participation, exactly-once jobs.
   The normal region and deterministic POSIX launch-failure case exercise
   the actual native compiler scheduler (no mocked execution of callbacks). */
#if defined(__linux__) && defined(VYX_TEST_PTHREAD_FAILURE)
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <pthread.h>
#endif
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>

typedef void (*Task)(void *,int32_t);
extern int32_t rt_compiler_parallel_for(void *,Task,int32_t,int32_t);

#define MAX_JOBS 1024
typedef struct {
    unsigned epoch;
    int count;
    atomic_uint visits[MAX_JOBS];
    atomic_uint workers;
    atomic_uint invalid;
} Probe;
static _Thread_local unsigned observed_epoch;

static void visit(void *ctx,int32_t index){
    Probe *p=ctx;
    if(observed_epoch!=p->epoch){
        observed_epoch=p->epoch;
        atomic_fetch_add_explicit(&p->workers,1,memory_order_relaxed);
    }
    if(index<0||index>=p->count)atomic_fetch_add_explicit(&p->invalid,1,memory_order_relaxed);
    else atomic_fetch_add_explicit(&p->visits[index],1,memory_order_relaxed);
}

#if defined(__linux__) && defined(VYX_TEST_PTHREAD_FAILURE)
static int permitted_launches=-1;
int __real_pthread_create(pthread_t *,const pthread_attr_t *,void *(*)(void *),void *);
int __wrap_pthread_create(pthread_t *thread,const pthread_attr_t *attr,void *(*entry)(void *),void *arg){
    if(permitted_launches==0)return EAGAIN;
    if(permitted_launches>0)--permitted_launches;
    return __real_pthread_create(thread,attr,entry,arg);
}
#endif

static int run(unsigned epoch,int count,int budget,int expected){
    Probe p;
    p.epoch=epoch;p.count=count;
    atomic_init(&p.workers,0);atomic_init(&p.invalid,0);
    for(int i=0;i<count;++i)atomic_init(&p.visits[i],0);
    int reported=rt_compiler_parallel_for(&p,visit,count,budget);
    unsigned observed=atomic_load_explicit(&p.workers,memory_order_relaxed);
    if(reported!=expected||observed!=(unsigned)expected||atomic_load_explicit(&p.invalid,memory_order_relaxed)){
        fprintf(stderr,"epoch %u count %d budget %d: reported %d actual callback threads %u expected %d\n",
                epoch,count,budget,reported,observed,expected);
        return 0;
    }
    for(int i=0;i<count;++i)if(atomic_load_explicit(&p.visits[i],memory_order_relaxed)!=1){
        fprintf(stderr,"epoch %u count %d budget %d: job %d not executed exactly once\n",epoch,count,budget,i);return 0;
    }
    return 1;
}

int main(void){
    unsigned epoch=0;
    if(rt_compiler_parallel_for(NULL,NULL,1,1)!=-1||
       rt_compiler_parallel_for(NULL,visit,-1,1)!=-1||
       rt_compiler_parallel_for(NULL,visit,1,0)!=-1||
       rt_compiler_parallel_for(NULL,visit,1,65)!=-1||
       rt_compiler_parallel_for(NULL,visit,0,4)!=0)return 1;
    /* A region of only one callback per worker is particularly likely to
       expose the caller/early-worker starvation formerly seen on Windows. */
    for(int pass=0;pass<24;++pass){
        if(!run(++epoch,1,4,1)||!run(++epoch,2,2,2)||!run(++epoch,4,4,4)||
           !run(++epoch,7,4,4)||!run(++epoch,MAX_JOBS,4,4)||!run(++epoch,MAX_JOBS,1,1))return 2;
    }
#if defined(__linux__) && defined(VYX_TEST_PTHREAD_FAILURE)
    /* Real OS threads 0/1/2 followed by a deterministic creation failure.
       The caller must process abandoned reserved jobs AND the dynamic tail. */
    for(int available=0;available<3;++available){
        permitted_launches=available;
        if(!run(++epoch,MAX_JOBS,4,available+1))return 3;
        permitted_launches=available;
        if(!run(++epoch,4,4,available+1))return 3;
    }
    puts("native scheduler forced partial/failed POSIX launch: exact jobs and callback threads PASS");
#endif
    printf("native scheduler: %u regions, exactly-once jobs, independent callback threads PASS\n",epoch);
    return 0;
}
