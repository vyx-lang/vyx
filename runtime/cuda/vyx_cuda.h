#ifndef VYX_CUDA_H
#define VYX_CUDA_H
/* Host SDK for generated Vyx PTX bundles and native CUDA applications. A
   handle owns a primary context reference and optionally its default module.
   Calls on a handle are externally synchronized. Destroy child resources
   before closing it. Positive errors are CUDA driver results; negative
   errors are Vyx SDK results. Launches and stream operations are asynchronous.
   Caller owns the lifetimes of all buffers/modules used by pending work. */
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#ifdef _WIN32
#include <windows.h>
#define VYX_CUDA_CC WINAPI
typedef HMODULE vyx_cuda_driver;
#else
#include <dlfcn.h>
#define VYX_CUDA_CC
typedef void *vyx_cuda_driver;
#endif

#ifdef __cplusplus
extern "C" {
#endif

typedef struct { unsigned x, y, z; } vyx_cuda_dim3;
enum {
    VYX_CUDA_UNAVAILABLE = -1, VYX_CUDA_INVALID = -2, VYX_CUDA_LAYOUT = -3,
    VYX_CUDA_UNSUPPORTED = -4, VYX_CUDA_NO_MEMORY = -5,
    VYX_CUDA_NOT_READY = 600
};
enum {
    VYX_CUDA_STREAMS = 1u, VYX_CUDA_EVENTS = 2u, VYX_CUDA_GRAPHS = 4u,
    VYX_CUDA_ASYNC_MEMORY = 8u, VYX_CUDA_DEVICE_INFO = 16u,
    VYX_CUDA_PARAM_INFO = 32u, VYX_CUDA_DEVICE_COPY = 64u
};
typedef struct {
    int driver_version, major, minor, multiprocessors, max_threads_per_block;
    int warp_size, max_shared_per_block;
    unsigned features;
    size_t total_memory;
    char name[256];
} vyx_cuda_device_info;
typedef struct { size_t offset, size, alignment; } vyx_cuda_param;
typedef struct {
    const char *symbol;
    size_t count;
    const vyx_cuda_param *params;
} vyx_cuda_kernel;

typedef struct {
    vyx_cuda_driver driver;
    int device;
    void *context, *module;
    int (VYX_CUDA_CC *init)(unsigned);
    int (VYX_CUDA_CC *get_device)(int *, int);
    int (VYX_CUDA_CC *retain)(void **, int);
    int (VYX_CUDA_CC *release)(int);
    int (VYX_CUDA_CC *push)(void *);
    int (VYX_CUDA_CC *pop)(void **);
    int (VYX_CUDA_CC *load)(void **, const void *);
    int (VYX_CUDA_CC *unload)(void *);
    int (VYX_CUDA_CC *function)(void **, void *, const char *);
    int (VYX_CUDA_CC *param_info)(void *, size_t, size_t *, size_t *);
    int (VYX_CUDA_CC *launch)(void *, unsigned, unsigned, unsigned, unsigned, unsigned,
                              unsigned, unsigned, void *, void **, void **);
    int (VYX_CUDA_CC *alloc)(uint64_t *, size_t);
    int (VYX_CUDA_CC *free_device)(uint64_t);
    int (VYX_CUDA_CC *htod)(uint64_t, const void *, size_t);
    int (VYX_CUDA_CC *dtoh)(void *, uint64_t, size_t);
    int (VYX_CUDA_CC *sync)(void);
    int (VYX_CUDA_CC *driver_version)(int *);
    int (VYX_CUDA_CC *device_attribute)(int *, int, int);
    int (VYX_CUDA_CC *device_name)(char *, int, int);
    int (VYX_CUDA_CC *device_total_mem)(size_t *, int);
    int (VYX_CUDA_CC *dtod)(uint64_t, uint64_t, size_t);
    int (VYX_CUDA_CC *memset8)(uint64_t, unsigned char, size_t);
    int (VYX_CUDA_CC *stream_create)(void **, unsigned);
    int (VYX_CUDA_CC *stream_destroy)(void *);
    int (VYX_CUDA_CC *stream_sync)(void *);
    int (VYX_CUDA_CC *stream_query)(void *);
    int (VYX_CUDA_CC *stream_wait_event)(void *, void *, unsigned);
    int (VYX_CUDA_CC *event_create)(void **, unsigned);
    int (VYX_CUDA_CC *event_destroy)(void *);
    int (VYX_CUDA_CC *event_record)(void *, void *);
    int (VYX_CUDA_CC *event_query)(void *);
    int (VYX_CUDA_CC *event_sync)(void *);
    int (VYX_CUDA_CC *event_elapsed)(float *, void *, void *);
    int (VYX_CUDA_CC *host_alloc)(void **, size_t, unsigned);
    int (VYX_CUDA_CC *host_free)(void *);
    int (VYX_CUDA_CC *htod_async)(uint64_t, const void *, size_t, void *);
    int (VYX_CUDA_CC *dtoh_async)(void *, uint64_t, size_t, void *);
    int (VYX_CUDA_CC *dtod_async)(uint64_t, uint64_t, size_t, void *);
    int (VYX_CUDA_CC *capture_begin)(void *, int);
    int (VYX_CUDA_CC *capture_end)(void *, void **);
    int (VYX_CUDA_CC *graph_destroy)(void *);
    int (VYX_CUDA_CC *graph_instantiate)(void **, void *, unsigned long long);
    int (VYX_CUDA_CC *graph_instantiate_v2)(void **, void *, void **, char *, size_t);
    int (VYX_CUDA_CC *graph_exec_destroy)(void *);
    int (VYX_CUDA_CC *graph_launch)(void *, void *);
} vyx_cuda_module;

static inline int vyx_cuda_leave(vyx_cuda_module *m, int status) {
    void *previous;
    int popped = m->pop(&previous);
    return status ? status : popped;
}

static inline int vyx_cuda_close(vyx_cuda_module *m) {
    if (!m) return -2;
    int status = 0;
    if (m->module) {
        status = m->push(m->context);
        if (!status) status = vyx_cuda_leave(m, m->unload(m->module));
    }
    if (m->context) {
        int released = m->release(m->device);
        if (!status) status = released;
    }
    if (m->driver) {
#ifdef _WIN32
        FreeLibrary(m->driver);
#else
        dlclose(m->driver);
#endif
    }
    memset(m, 0, sizeof(*m));
    return status;
}

/* Pass fresh storage, or a handle previously closed. No module is loaded. */
static inline int vyx_cuda_device_open(vyx_cuda_module *m, int device_ordinal) {
    if (!m || device_ordinal < 0) return VYX_CUDA_INVALID;
    memset(m, 0, sizeof(*m));
#ifdef _WIN32
    m->driver = LoadLibraryExW(L"nvcuda.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
#define VYX_CUDA_GET(symbol) GetProcAddress(m->driver, symbol)
#else
    m->driver = dlopen("libcuda.so.1", RTLD_NOW | RTLD_LOCAL);
#define VYX_CUDA_GET(symbol) dlsym(m->driver, symbol)
#endif
    if (!m->driver) return -1;
    int status = -1;
#define VYX_CUDA_BIND(field, symbol) do { \
    void (*address)(void) = (void (*)(void))VYX_CUDA_GET(symbol); \
    memcpy(&m->field, &address, sizeof(m->field)); \
} while (0)
#define VYX_CUDA_REQUIRE(field, symbol) do { \
    VYX_CUDA_BIND(field, symbol); if (!m->field) goto failed; \
} while (0)
    VYX_CUDA_REQUIRE(init, "cuInit");
    VYX_CUDA_REQUIRE(get_device, "cuDeviceGet");
    VYX_CUDA_REQUIRE(retain, "cuDevicePrimaryCtxRetain");
    VYX_CUDA_REQUIRE(release, "cuDevicePrimaryCtxRelease_v2");
    VYX_CUDA_REQUIRE(push, "cuCtxPushCurrent_v2");
    VYX_CUDA_REQUIRE(pop, "cuCtxPopCurrent_v2");
    VYX_CUDA_REQUIRE(load, "cuModuleLoadData");
    VYX_CUDA_REQUIRE(unload, "cuModuleUnload");
    VYX_CUDA_REQUIRE(function, "cuModuleGetFunction");
    VYX_CUDA_BIND(param_info, "cuFuncGetParamInfo");
    VYX_CUDA_REQUIRE(launch, "cuLaunchKernel");
    VYX_CUDA_REQUIRE(alloc, "cuMemAlloc_v2");
    VYX_CUDA_REQUIRE(free_device, "cuMemFree_v2");
    VYX_CUDA_REQUIRE(htod, "cuMemcpyHtoD_v2");
    VYX_CUDA_REQUIRE(dtoh, "cuMemcpyDtoH_v2");
    VYX_CUDA_REQUIRE(sync, "cuCtxSynchronize");
    VYX_CUDA_BIND(driver_version, "cuDriverGetVersion");
    VYX_CUDA_BIND(device_attribute, "cuDeviceGetAttribute");
    VYX_CUDA_BIND(device_name, "cuDeviceGetName");
    VYX_CUDA_BIND(device_total_mem, "cuDeviceTotalMem_v2");
    VYX_CUDA_BIND(dtod, "cuMemcpyDtoD_v2");
    VYX_CUDA_BIND(memset8, "cuMemsetD8_v2");
    VYX_CUDA_BIND(stream_create, "cuStreamCreate");
    VYX_CUDA_BIND(stream_destroy, "cuStreamDestroy_v2");
    VYX_CUDA_BIND(stream_sync, "cuStreamSynchronize");
    VYX_CUDA_BIND(stream_query, "cuStreamQuery");
    VYX_CUDA_BIND(stream_wait_event, "cuStreamWaitEvent");
    VYX_CUDA_BIND(event_create, "cuEventCreate");
    VYX_CUDA_BIND(event_destroy, "cuEventDestroy_v2");
    VYX_CUDA_BIND(event_record, "cuEventRecord");
    VYX_CUDA_BIND(event_query, "cuEventQuery");
    VYX_CUDA_BIND(event_sync, "cuEventSynchronize");
    VYX_CUDA_BIND(event_elapsed, "cuEventElapsedTime");
    VYX_CUDA_BIND(host_alloc, "cuMemHostAlloc");
    VYX_CUDA_BIND(host_free, "cuMemFreeHost");
    VYX_CUDA_BIND(htod_async, "cuMemcpyHtoDAsync_v2");
    VYX_CUDA_BIND(dtoh_async, "cuMemcpyDtoHAsync_v2");
    VYX_CUDA_BIND(dtod_async, "cuMemcpyDtoDAsync_v2");
    VYX_CUDA_BIND(capture_begin, "cuStreamBeginCapture_v2");
    VYX_CUDA_BIND(capture_end, "cuStreamEndCapture");
    VYX_CUDA_BIND(graph_destroy, "cuGraphDestroy");
    VYX_CUDA_BIND(graph_instantiate, "cuGraphInstantiateWithFlags");
    VYX_CUDA_BIND(graph_instantiate_v2, "cuGraphInstantiate_v2");
    VYX_CUDA_BIND(graph_exec_destroy, "cuGraphExecDestroy");
    VYX_CUDA_BIND(graph_launch, "cuGraphLaunch");
#undef VYX_CUDA_REQUIRE
#undef VYX_CUDA_BIND
#undef VYX_CUDA_GET
    status = m->init(0);
    if (!status) status = m->get_device(&m->device, device_ordinal);
    if (!status) status = m->retain(&m->context, m->device);
    if (!status) return 0;
failed:
    vyx_cuda_close(m);
    return status;
}

static inline int vyx_cuda_load_image(vyx_cuda_module *m, void **module, const void *image) {
    if (!m || !m->context || !module || !image) return VYX_CUDA_INVALID;
    if (module == &m->module && m->module) return VYX_CUDA_INVALID;
    *module = NULL;
    int status = m->push(m->context);
    return status ? status : vyx_cuda_leave(m, m->load(module, image));
}
static inline int vyx_cuda_unload_image(vyx_cuda_module *m, void *module) {
    if (!m || !m->context || !module) return VYX_CUDA_INVALID;
    int status = m->push(m->context);
    if (status) return status;
    status = m->unload(module);
    if (!status && module == m->module) m->module = NULL;
    return vyx_cuda_leave(m, status);
}

/* PTX (NUL-terminated), CUBIN and FATBIN images are accepted by the driver. */
static inline int vyx_cuda_open(vyx_cuda_module *m, int device_ordinal, const void *image) {
    if (!m || !image || device_ordinal < 0) return VYX_CUDA_INVALID;
    int status = vyx_cuda_device_open(m, device_ordinal);
    if (!status) {
        status = vyx_cuda_load_image(m, &m->module, image);
        if (status) vyx_cuda_close(m);
    }
    return status;
}

static inline unsigned vyx_cuda_features(const vyx_cuda_module *m) {
    if (!m || !m->context) return 0;
    unsigned features = 0;
    if (m->stream_create && m->stream_destroy && m->stream_sync && m->stream_query)
        features |= VYX_CUDA_STREAMS;
    if (m->event_create && m->event_destroy && m->event_record && m->event_query &&
        m->event_sync && m->event_elapsed && m->stream_wait_event) features |= VYX_CUDA_EVENTS;
    if ((features & VYX_CUDA_STREAMS) && m->capture_begin && m->capture_end &&
        m->graph_destroy && (m->graph_instantiate || m->graph_instantiate_v2) &&
        m->graph_exec_destroy && m->graph_launch) features |= VYX_CUDA_GRAPHS;
    if ((features & VYX_CUDA_STREAMS) && m->host_alloc && m->host_free && m->htod_async &&
        m->dtoh_async && m->dtod_async) features |= VYX_CUDA_ASYNC_MEMORY;
    if (m->driver_version && m->device_attribute && m->device_name && m->device_total_mem)
        features |= VYX_CUDA_DEVICE_INFO;
    if (m->param_info) features |= VYX_CUDA_PARAM_INFO;
    if (m->dtod && m->memset8) features |= VYX_CUDA_DEVICE_COPY;
    return features;
}

static inline int vyx_cuda_get_device_info(vyx_cuda_module *m, vyx_cuda_device_info *out) {
    if (!m || !m->context || !out) return VYX_CUDA_INVALID;
    if (!(vyx_cuda_features(m) & VYX_CUDA_DEVICE_INFO)) return VYX_CUDA_UNSUPPORTED;
    vyx_cuda_device_info info;
    memset(&info, 0, sizeof(info));
    info.features = vyx_cuda_features(m);
    int status = m->driver_version(&info.driver_version);
    if (!status) status = m->device_name(info.name, (int)sizeof(info.name), m->device);
    if (!status) status = m->device_total_mem(&info.total_memory, m->device);
    if (!status) status = m->device_attribute(&info.major, 75, m->device);
    if (!status) status = m->device_attribute(&info.minor, 76, m->device);
    if (!status) status = m->device_attribute(&info.multiprocessors, 16, m->device);
    if (!status) status = m->device_attribute(&info.max_threads_per_block, 1, m->device);
    if (!status) status = m->device_attribute(&info.warp_size, 10, m->device);
    if (!status) status = m->device_attribute(&info.max_shared_per_block, 8, m->device);
    if (!status) { info.name[sizeof(info.name)-1] = 0; *out = info; }
    return status;
}

static inline int vyx_cuda_launch_module_stream(vyx_cuda_module *m, void *module,
                                  const vyx_cuda_kernel *kernel, vyx_cuda_dim3 grid,
                                  vyx_cuda_dim3 block, unsigned shared_bytes, void *stream, void **args) {
    if (!m || !m->context || !module || !kernel || !kernel->symbol ||
        !grid.x || !grid.y || !grid.z || !block.x || !block.y || !block.z ||
        (kernel->count && (!args || !kernel->params))) return VYX_CUDA_INVALID;
    int status = m->push(m->context);
    if (status) return status;
    void *function = NULL;
    status = m->function(&function, module, kernel->symbol);
    for (size_t i = 0; !status && i < kernel->count; ++i) {
        if (!args[i]) { status = -2; break; }
        if (m->param_info) {
            size_t offset, size;
            status = m->param_info(function, i, &offset, &size);
            if (status == 1 || (!status && (offset != kernel->params[i].offset || size != kernel->params[i].size)))
                status = VYX_CUDA_LAYOUT;
        }
    }
    if (!status && m->param_info) {
        size_t offset, width;
        int queried = m->param_info(function, kernel->count, &offset, &width);
        /* CUDA_ERROR_INVALID_VALUE denotes the first missing parameter. */
        if (queried != 1) status = queried ? queried : VYX_CUDA_LAYOUT;
    }
    if (!status) status = m->launch(function, grid.x, grid.y, grid.z, block.x, block.y, block.z,
                                    shared_bytes, stream, args, NULL);
    return vyx_cuda_leave(m, status);
}
static inline int vyx_cuda_launch_stream(vyx_cuda_module *m, const vyx_cuda_kernel *kernel,
                                  vyx_cuda_dim3 grid, vyx_cuda_dim3 block, unsigned shared_bytes,
                                  void *stream, void **args) {
    return vyx_cuda_launch_module_stream(m, m ? m->module : NULL, kernel, grid, block, shared_bytes, stream, args);
}
static inline int vyx_cuda_launch(vyx_cuda_module *m, const vyx_cuda_kernel *kernel,
                                  vyx_cuda_dim3 grid, vyx_cuda_dim3 block, unsigned shared_bytes, void **args) {
    return vyx_cuda_launch_stream(m, kernel, grid, block, shared_bytes, NULL, args);
}

static inline int vyx_cuda_alloc(vyx_cuda_module *m, uint64_t *address, size_t size) {
    if (!m || !m->context || !address || !size) return VYX_CUDA_INVALID;
    *address = 0;
    int status = m->push(m->context);
    return status ? status : vyx_cuda_leave(m, m->alloc(address, size));
}
static inline int vyx_cuda_free(vyx_cuda_module *m, uint64_t address) {
    if (!m || !m->context || !address) return VYX_CUDA_INVALID;
    int status = m->push(m->context);
    return status ? status : vyx_cuda_leave(m, m->free_device(address));
}
static inline int vyx_cuda_upload(vyx_cuda_module *m, uint64_t dest, const void *src, size_t size) {
    if (!m || !m->context || (size && (!src || !dest))) return VYX_CUDA_INVALID;
    if (!size) return 0;
    int status = m->push(m->context);
    return status ? status : vyx_cuda_leave(m, m->htod(dest, src, size));
}
static inline int vyx_cuda_download(vyx_cuda_module *m, void *dest, uint64_t src, size_t size) {
    if (!m || !m->context || (size && (!dest || !src))) return VYX_CUDA_INVALID;
    if (!size) return 0;
    int status = m->push(m->context);
    return status ? status : vyx_cuda_leave(m, m->dtoh(dest, src, size));
}
static inline int vyx_cuda_synchronize(vyx_cuda_module *m) {
    if (!m || !m->context) return VYX_CUDA_INVALID;
    int status = m->push(m->context);
    return status ? status : vyx_cuda_leave(m, m->sync());
}

/* All optional operations check capability before pushing the context. */
#define VYX_CUDA_OPTIONAL(m, member, ...) do { \
    if (!(m) || !(m)->context) return VYX_CUDA_INVALID; \
    if (!(m)->member) return VYX_CUDA_UNSUPPORTED; \
    int status = (m)->push((m)->context); \
    return status ? status : vyx_cuda_leave((m), (m)->member(__VA_ARGS__)); \
} while (0)

static inline int vyx_cuda_copy_device(vyx_cuda_module *m, uint64_t dst, uint64_t src, size_t size) {
    if (!m || !m->context || (size && (!dst || !src))) return VYX_CUDA_INVALID;
    if (!size) return 0;
    VYX_CUDA_OPTIONAL(m, dtod, dst, src, size);
}
static inline int vyx_cuda_fill_bytes(vyx_cuda_module *m, uint64_t dst, unsigned char byte, size_t size) {
    if (!m || !m->context || (size && !dst)) return VYX_CUDA_INVALID;
    if (!size) return 0;
    VYX_CUDA_OPTIONAL(m, memset8, dst, byte, size);
}
/* Nonzero stream flags are passed explicitly (1 = NON_BLOCKING). */
static inline int vyx_cuda_stream_create(vyx_cuda_module *m, void **stream, unsigned flags) {
    if (!stream) return VYX_CUDA_INVALID;
    *stream = NULL;
    VYX_CUDA_OPTIONAL(m, stream_create, stream, flags);
}
static inline int vyx_cuda_stream_destroy(vyx_cuda_module *m, void *stream) {
    if (!stream) return VYX_CUDA_INVALID;
    VYX_CUDA_OPTIONAL(m, stream_destroy, stream);
}
static inline int vyx_cuda_stream_synchronize(vyx_cuda_module *m, void *stream) {
    VYX_CUDA_OPTIONAL(m, stream_sync, stream);
}
static inline int vyx_cuda_stream_query(vyx_cuda_module *m, void *stream) {
    VYX_CUDA_OPTIONAL(m, stream_query, stream);
}
static inline int vyx_cuda_event_create(vyx_cuda_module *m, void **event, unsigned flags) {
    if (!event) return VYX_CUDA_INVALID;
    *event = NULL;
    VYX_CUDA_OPTIONAL(m, event_create, event, flags);
}
static inline int vyx_cuda_event_destroy(vyx_cuda_module *m, void *event) {
    if (!event) return VYX_CUDA_INVALID;
    VYX_CUDA_OPTIONAL(m, event_destroy, event);
}
static inline int vyx_cuda_event_record(vyx_cuda_module *m, void *event, void *stream) {
    if (!event) return VYX_CUDA_INVALID;
    VYX_CUDA_OPTIONAL(m, event_record, event, stream);
}
static inline int vyx_cuda_event_query(vyx_cuda_module *m, void *event) {
    if (!event) return VYX_CUDA_INVALID;
    VYX_CUDA_OPTIONAL(m, event_query, event);
}
static inline int vyx_cuda_event_synchronize(vyx_cuda_module *m, void *event) {
    if (!event) return VYX_CUDA_INVALID;
    VYX_CUDA_OPTIONAL(m, event_sync, event);
}
static inline int vyx_cuda_event_elapsed_ms(vyx_cuda_module *m, float *ms, void *start, void *end) {
    if (!ms || !start || !end) return VYX_CUDA_INVALID;
    VYX_CUDA_OPTIONAL(m, event_elapsed, ms, start, end);
}
static inline int vyx_cuda_stream_wait_event(vyx_cuda_module *m, void *stream, void *event) {
    if (!event) return VYX_CUDA_INVALID;
    VYX_CUDA_OPTIONAL(m, stream_wait_event, stream, event, 0);
}
/* Async H2D/D2H require page-locked host memory retained through completion. */
static inline int vyx_cuda_pinned_alloc(vyx_cuda_module *m, void **host, size_t bytes) {
    if (!host || !bytes) return VYX_CUDA_INVALID;
    *host = NULL;
    VYX_CUDA_OPTIONAL(m, host_alloc, host, bytes, 0);
}
static inline int vyx_cuda_pinned_free(vyx_cuda_module *m, void *host) {
    if (!host) return VYX_CUDA_INVALID;
    VYX_CUDA_OPTIONAL(m, host_free, host);
}
static inline int vyx_cuda_upload_async(vyx_cuda_module *m, uint64_t dest, const void *src, size_t size, void *stream) {
    if (!m || !m->context || (size && (!src || !dest))) return VYX_CUDA_INVALID;
    if (!size) return 0;
    VYX_CUDA_OPTIONAL(m, htod_async, dest, src, size, stream);
}
static inline int vyx_cuda_download_async(vyx_cuda_module *m, void *dest, uint64_t src, size_t size, void *stream) {
    if (!m || !m->context || (size && (!dest || !src))) return VYX_CUDA_INVALID;
    if (!size) return 0;
    VYX_CUDA_OPTIONAL(m, dtoh_async, dest, src, size, stream);
}
static inline int vyx_cuda_copy_device_async(vyx_cuda_module *m, uint64_t dst, uint64_t src, size_t size, void *stream) {
    if (!m || !m->context || (size && (!dst || !src))) return VYX_CUDA_INVALID;
    if (!size) return 0;
    VYX_CUDA_OPTIONAL(m, dtod_async, dst, src, size, stream);
}
/* The capture mode is explicit: 0 global, 1 thread-local, 2 relaxed. */
static inline int vyx_cuda_capture_begin(vyx_cuda_module *m, void *stream, int mode) {
    if (!stream || mode < 0 || mode > 2) return VYX_CUDA_INVALID;
    VYX_CUDA_OPTIONAL(m, capture_begin, stream, mode);
}
static inline int vyx_cuda_capture_end(vyx_cuda_module *m, void *stream, void **graph) {
    if (!stream || !graph) return VYX_CUDA_INVALID;
    *graph = NULL;
    VYX_CUDA_OPTIONAL(m, capture_end, stream, graph);
}
static inline int vyx_cuda_graph_destroy(vyx_cuda_module *m, void *graph) {
    if (!graph) return VYX_CUDA_INVALID;
    VYX_CUDA_OPTIONAL(m, graph_destroy, graph);
}
static inline int vyx_cuda_graph_instantiate(vyx_cuda_module *m, void *graph, void **execution, unsigned long long flags) {
    if (!m || !m->context || !graph || !execution) return VYX_CUDA_INVALID;
    *execution = NULL;
    if (!m->graph_instantiate && (!m->graph_instantiate_v2 || flags)) return VYX_CUDA_UNSUPPORTED;
    int status = m->push(m->context);
    if (status) return status;
    if (m->graph_instantiate) status = m->graph_instantiate(execution, graph, flags);
    else status = m->graph_instantiate_v2(execution, graph, NULL, NULL, 0);
    return vyx_cuda_leave(m, status);
}
static inline int vyx_cuda_graph_exec_destroy(vyx_cuda_module *m, void *execution) {
    if (!execution) return VYX_CUDA_INVALID;
    VYX_CUDA_OPTIONAL(m, graph_exec_destroy, execution);
}
static inline int vyx_cuda_graph_launch(vyx_cuda_module *m, void *execution, void *stream) {
    if (!execution) return VYX_CUDA_INVALID;
    VYX_CUDA_OPTIONAL(m, graph_launch, execution, stream);
}
#undef VYX_CUDA_OPTIONAL
#ifdef __cplusplus
}
#endif
#undef VYX_CUDA_CC
#endif
