#ifndef VYX_CUDA_H
#define VYX_CUDA_H
/* Host SDK for generated Vyx PTX bundles. The caller owns one handle per loaded
   module. Open/close and all calls on a handle are externally synchronized.
   Positive errors are CUresult codes; -1 means the driver is unavailable,
   -2 an invalid argument and -3 a kernel parameter layout mismatch.
   Launches are asynchronous. Synchronize before using their results. */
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

/* Pass fresh storage, or a handle previously closed, and a NUL-terminated PTX image. */
static inline int vyx_cuda_open(vyx_cuda_module *m, int device_ordinal, const void *image) {
    if (!m || !image || device_ordinal < 0) return -2;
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
#undef VYX_CUDA_REQUIRE
#undef VYX_CUDA_BIND
#undef VYX_CUDA_GET
    status = m->init(0);
    if (!status) status = m->get_device(&m->device, device_ordinal);
    if (!status) status = m->retain(&m->context, m->device);
    if (!status) status = m->push(m->context);
    if (!status) status = vyx_cuda_leave(m, m->load(&m->module, image));
    if (!status) return 0;
failed:
    vyx_cuda_close(m);
    return status;
}

static inline int vyx_cuda_launch(vyx_cuda_module *m, const vyx_cuda_kernel *kernel,
                                  vyx_cuda_dim3 grid, vyx_cuda_dim3 block, unsigned shared_bytes,
                                  void **args) {
    if (!m || !m->module || !kernel || !kernel->symbol || (kernel->count && (!args || !kernel->params)))
        return -2;
    int status = m->push(m->context);
    if (status) return status;
    void *function = NULL;
    status = m->function(&function, m->module, kernel->symbol);
    for (size_t i = 0; !status && i < kernel->count; ++i) {
        if (!args[i]) { status = -2; break; }
        if (m->param_info) {
            size_t offset, size;
            status = m->param_info(function, i, &offset, &size);
            if (!status && (offset != kernel->params[i].offset || size != kernel->params[i].size)) status = -3;
        }
    }
    if (!status) status = m->launch(function, grid.x, grid.y, grid.z, block.x, block.y, block.z,
                                    shared_bytes, NULL, args, NULL);
    return vyx_cuda_leave(m, status);
}

static inline int vyx_cuda_alloc(vyx_cuda_module *m, uint64_t *address, size_t size) {
    if (!m || !m->module || !address) return -2;
    int status = m->push(m->context);
    return status ? status : vyx_cuda_leave(m, m->alloc(address, size));
}
static inline int vyx_cuda_free(vyx_cuda_module *m, uint64_t address) {
    if (!m || !m->module) return -2;
    int status = m->push(m->context);
    return status ? status : vyx_cuda_leave(m, m->free_device(address));
}
static inline int vyx_cuda_upload(vyx_cuda_module *m, uint64_t dest, const void *src, size_t size) {
    if (!m || !m->module || !src) return -2;
    int status = m->push(m->context);
    return status ? status : vyx_cuda_leave(m, m->htod(dest, src, size));
}
static inline int vyx_cuda_download(vyx_cuda_module *m, void *dest, uint64_t src, size_t size) {
    if (!m || !m->module || !dest) return -2;
    int status = m->push(m->context);
    return status ? status : vyx_cuda_leave(m, m->dtoh(dest, src, size));
}
static inline int vyx_cuda_synchronize(vyx_cuda_module *m) {
    if (!m || !m->module) return -2;
    int status = m->push(m->context);
    return status ? status : vyx_cuda_leave(m, m->sync());
}
#ifdef __cplusplus
}
#endif
#undef VYX_CUDA_CC
#endif
