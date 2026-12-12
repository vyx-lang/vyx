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
int32_t vyx_async_ready(void *handle);
void vyx_async_yield(void);
void vyx_async_sleep(uint64_t milliseconds);
void vyx_async_wait_flag(int32_t *flag);
void vyx_async_notify(void);
void *vyx_async_current(void);
/* Feed unscheduled entries to this worker without migrating live stacks. */
void vyx_async_worker_run(void *queue, void (*entry)(void *), void *first, void *(*take)(void *));
#ifdef __cplusplus
}
#endif
#endif
