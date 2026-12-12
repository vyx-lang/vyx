/* Clang emits these ABI facts into a build-time file. This TU is never linked. */
#if defined(__APPLE__)
#define _XOPEN_SOURCE 600
#define _DARWIN_C_SOURCE
#else
#define _XOPEN_SOURCE 700
#define _DEFAULT_SOURCE
#endif
#include <errno.h>
#include <limits.h>
#include <pthread.h>
#include <stddef.h>
#include <stdint.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define VYX_ABI(name, value) const uint64_t vyx_abi_const_##name = (value)
#define VYX_ABI_SIGNED(name, type) const uint64_t vyx_abi_signed_##name = sizeof(type) * CHAR_BIT

VYX_ABI(PAGE_SIZE_QUERY, _SC_PAGESIZE);
VYX_ABI(STACK_MAP_FLAGS, MAP_PRIVATE | MAP_ANONYMOUS);
VYX_ABI(STACK_NO_ACCESS, PROT_NONE);
VYX_ABI(STACK_READ_WRITE, PROT_READ | PROT_WRITE);
VYX_ABI(MONOTONIC_CLOCK, CLOCK_MONOTONIC);
VYX_ABI(REALTIME_CLOCK, CLOCK_REALTIME);
VYX_ABI(MUTEX_SIZE, sizeof(pthread_mutex_t));
VYX_ABI(CONDITION_SIZE, sizeof(pthread_cond_t));
VYX_ABI(WAIT_TIMEOUT, ETIMEDOUT);
VYX_ABI(SLEEP_INTERRUPTED, EINTR);
VYX_ABI(TIMESPEC_SIZE, sizeof(struct timespec));
VYX_ABI(TIMESPEC_ALIGN, _Alignof(struct timespec));
VYX_ABI(TIMESPEC_SECONDS, offsetof(struct timespec, tv_sec));
VYX_ABI(TIMESPEC_NANOS, offsetof(struct timespec, tv_nsec));
VYX_ABI_SIGNED(AsyncTimeSeconds, __typeof__(((struct timespec *)0)->tv_sec));
VYX_ABI_SIGNED(AsyncTimeNanos, __typeof__(((struct timespec *)0)->tv_nsec));
VYX_ABI_SIGNED(AsyncMapOffset, off_t);

#if defined(__ANDROID__)
#if defined(__aarch64__)
VYX_ABI(SHADOW_STACK_SIZE, 64 * 1024);
#else
VYX_ABI(SHADOW_STACK_SIZE, 0);
#endif
#else
#include <ucontext.h>
VYX_ABI(CONTEXT_SIZE, sizeof(ucontext_t));
VYX_ABI(CONTEXT_ALIGN, _Alignof(ucontext_t));
VYX_ABI(CONTEXT_STACK_PTR, offsetof(ucontext_t, uc_stack.ss_sp));
VYX_ABI(CONTEXT_STACK_SIZE, offsetof(ucontext_t, uc_stack.ss_size));
VYX_ABI(CONTEXT_STACK_FLAGS, offsetof(ucontext_t, uc_stack.ss_flags));
VYX_ABI(CONTEXT_LINK, offsetof(ucontext_t, uc_link));
#endif
