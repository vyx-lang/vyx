#ifndef VYX_ASYNC_H
#define VYX_ASYNC_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Task handles, contexts, and all operations belong to the spawning thread.
 * A context must remain valid through completion. release consumes the handle. */
void *vyx_async_event(void);
void vyx_async_signal(void *handle);
void *vyx_async_spawn(void (*entry)(void *), void *context);
void vyx_async_wait(void *handle);
void vyx_async_release(void *handle);
/* Transfer a local task's observer-owned storage to its executor. */
int32_t vyx_async_can_detach_local(void *handle);
void vyx_async_detach_local(void *handle, void (*cleanup)(void *), void *storage);
int32_t vyx_async_ready(void *handle);
void vyx_async_yield(void);
void vyx_async_sleep(uint64_t milliseconds);
void vyx_async_wait_flag(int32_t *flag);
/* Deadlines use a monotonic clock. Zero means an unbounded wait. Sample the
 * epoch before testing multiple predicates, and recheck them after wakeup. */
uint64_t vyx_async_deadline(uint64_t milliseconds);
int32_t vyx_async_expired(uint64_t deadline);
uintptr_t vyx_async_epoch(void);
int32_t vyx_async_active(void);
void vyx_async_bind_cancel(int32_t *control);
int32_t *vyx_async_cancel_word(void);
void vyx_async_wait_epoch(uintptr_t epoch, uint64_t deadline);
int32_t vyx_async_wait_word(int32_t *flag, int32_t expected, uint64_t deadline);
void vyx_async_prioritize(void *handle);
void vyx_async_notify(void);
void *vyx_async_current(void);
/* Feed unscheduled entries to this worker without migrating live stacks. */
void vyx_async_worker_run(void *queue, void (*entry)(void *), void *first, void *(*take)(void *));
/* Poll entries share the worker's ready queue without owning a fiber stack. */
void vyx_async_worker_run_mixed(void *queue, void (*entry)(void *), int32_t (*poll)(void *),
                               int32_t (*select)(void *), void *first, void *(*take)(void *));
/* Transfer only a frame that explicitly offers a checked movable yield. */
void vyx_async_worker_run_transfer(void *queue, void (*entry)(void *), int32_t (*poll)(void *),
    int32_t (*select)(void *), int32_t (*movable)(void *), void (*requeue)(void *), void *first, void *(*take)(void *));
#ifdef __cplusplus
}
#endif
#endif
