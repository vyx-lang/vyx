#ifndef VYX_PARALLEL_H
#define VYX_PARALLEL_H
#include <stdint.h>

#ifdef _WIN32
# ifdef VYX_PARALLEL_BUILD
#  define VYX_PARALLEL_API __declspec(dllexport)
# else
#  define VYX_PARALLEL_API __declspec(dllimport)
# endif
#else
# define VYX_PARALLEL_API __attribute__((visibility("default")))
#endif

#ifdef __cplusplus
extern "C" {
#endif

enum {
    VYX_PARALLEL_INVALID_GRAPH = -1,
    VYX_PARALLEL_RUNTIME_ERROR = -2,
    VYX_PARALLEL_CANCELLED = -3
};

typedef int (*vyx_parallel_callback)(int task, void *context);
typedef void (*vyx_parallel_notify)(void *context);

/* Run one invocation per vertex after its predecessors succeed. Vertices are
   numbered [0, count); each edge is predecessors[i] -> successors[i].
   workers bounds the number of simultaneous callbacks for this invocation.
   Each callback returns zero on success or a positive error code. On failure
   running callbacks finish, pending work may be skipped, and the first
   observed failure is returned. All callbacks have returned on exit.
   Repeated edges and cycles are invalid. Invalid graphs run no callbacks.
   Distinct invocations may run concurrently. The caller owns and synchronizes
   the callback context for the full duration of this synchronous call. */
VYX_PARALLEL_API int vyx_parallel_run(int workers, int count, int edges,
                                      const int *predecessors, const int *successors,
                                      vyx_parallel_callback callback, void *context);

/* submit copies the edges and queues work before returning. On success the
   caller keeps context live through wait or release. A failed submission
   leaves *handle null and drains any work already started. Waiting is
   repeatable by one owner; release joins and destroys the handle. */
VYX_PARALLEL_API int vyx_parallel_submit(int workers, int count, int edges,
                                         const int *predecessors, const int *successors,
                                         vyx_parallel_callback callback, void *context, void **handle);
VYX_PARALLEL_API int vyx_parallel_wait(void *handle);
/* The sole owner registers once. The callback just signals a Vyx word. */
VYX_PARALLEL_API void vyx_parallel_on_finish(void *handle, vyx_parallel_notify notify, void *context);
VYX_PARALLEL_API int32_t vyx_parallel_cancel(void *handle);
VYX_PARALLEL_API int32_t vyx_parallel_is_cancelled(void);
VYX_PARALLEL_API void vyx_parallel_release(void *handle);
/* Drop the owner without joining. Context must remain alive through notify. */
VYX_PARALLEL_API void vyx_parallel_detach(void *handle);
VYX_PARALLEL_API uint64_t vyx_parallel_graph_id(void);

#ifdef __cplusplus
}
#endif
#endif
