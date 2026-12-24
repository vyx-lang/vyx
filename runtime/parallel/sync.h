#ifndef VYX_SYNC_H
#define VYX_SYNC_H
#include "parallel.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef void (*vyx_sync_entry)(void *context);

VYX_PARALLEL_API void *vyx_sync_require_handle(void *handle);
VYX_PARALLEL_API int32_t vyx_sync_parallelism(void);
VYX_PARALLEL_API void vyx_sync_yield(void);
VYX_PARALLEL_API void *vyx_sync_spawn(vyx_sync_entry entry, void *context);
VYX_PARALLEL_API void *vyx_sync_pool_new(int32_t workers);
VYX_PARALLEL_API void vyx_sync_pool_release(void *pool);
/* Submit a dispatcher whose context and completion are owned by the caller. */
VYX_PARALLEL_API int32_t vyx_sync_enqueue(void *pool, vyx_sync_entry entry, void *context);
VYX_PARALLEL_API void *vyx_sync_submit(void *pool, vyx_sync_entry entry, void *context);
VYX_PARALLEL_API int32_t vyx_sync_join(void *handle);
VYX_PARALLEL_API void vyx_sync_on_finish(void *handle, vyx_parallel_notify notify, void *context);
VYX_PARALLEL_API void vyx_sync_join_release(void *handle);
VYX_PARALLEL_API void vyx_sync_join_detach(void *handle);
VYX_PARALLEL_API void vyx_sync_bind_cancel(void *word);
VYX_PARALLEL_API void *vyx_sync_cancel_word(void);

VYX_PARALLEL_API void *vyx_sync_ref_new(void);
VYX_PARALLEL_API void vyx_sync_ref_retain(void *reference);
VYX_PARALLEL_API int32_t vyx_sync_ref_try_retain(void *reference);
VYX_PARALLEL_API int32_t vyx_sync_ref_release(void *reference);
VYX_PARALLEL_API void vyx_sync_ref_weak_retain(void *reference);
VYX_PARALLEL_API void vyx_sync_ref_weak_release(void *reference);

VYX_PARALLEL_API void *vyx_sync_mutex_new(void);
VYX_PARALLEL_API void vyx_sync_mutex_delete(void *mutex);
VYX_PARALLEL_API void vyx_sync_mutex_lock(void *mutex);
VYX_PARALLEL_API int32_t vyx_sync_mutex_try_lock(void *mutex);
VYX_PARALLEL_API void vyx_sync_mutex_unlock(void *mutex);
VYX_PARALLEL_API void *vyx_sync_rw_new(void);
VYX_PARALLEL_API void vyx_sync_rw_delete(void *mutex);
VYX_PARALLEL_API void vyx_sync_rw_read(void *mutex);
VYX_PARALLEL_API void vyx_sync_rw_write(void *mutex);
VYX_PARALLEL_API int32_t vyx_sync_rw_try_read(void *mutex);
VYX_PARALLEL_API int32_t vyx_sync_rw_try_write(void *mutex);
VYX_PARALLEL_API void vyx_sync_rw_read_unlock(void *mutex);
VYX_PARALLEL_API void vyx_sync_rw_write_unlock(void *mutex);

VYX_PARALLEL_API void *vyx_sync_condition_new(void);
VYX_PARALLEL_API void vyx_sync_condition_delete(void *condition);
VYX_PARALLEL_API void vyx_sync_condition_wait(void *condition, void *locked_mutex);
VYX_PARALLEL_API void vyx_sync_condition_one(void *condition);
VYX_PARALLEL_API void vyx_sync_condition_all(void *condition);

VYX_PARALLEL_API void *vyx_sync_atomic_new(uint64_t value);
VYX_PARALLEL_API void vyx_sync_atomic_delete(void *atomic);
VYX_PARALLEL_API uint64_t vyx_sync_atomic_load(void *atomic);
VYX_PARALLEL_API void vyx_sync_atomic_store(void *atomic, uint64_t value);
VYX_PARALLEL_API uint64_t vyx_sync_atomic_exchange(void *atomic, uint64_t value);
VYX_PARALLEL_API int32_t vyx_sync_atomic_compare(void *atomic, uint64_t *expected, uint64_t value);
VYX_PARALLEL_API uint64_t vyx_sync_atomic_add(void *atomic, uint64_t delta);

#ifdef __cplusplus
}
#endif
#endif
