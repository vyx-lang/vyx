#ifndef VYX_PARALLEL_H
#define VYX_PARALLEL_H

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
    VYX_PARALLEL_RUNTIME_ERROR = -2
};

typedef int (*vyx_parallel_callback)(int task, void *context);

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

#ifdef __cplusplus
}
#endif
#endif
