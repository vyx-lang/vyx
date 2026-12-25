/* The native standard library shares exactly the driver ABI and capability
 * checks of generated PTX host launchers. No CUDA toolkit is a build dependency. */
#include "../../runtime/cuda/vyx_cuda.h"
#include <stdlib.h>

int rt_cuda_open(void **out, int ordinal) {
    if (!out) return VYX_CUDA_INVALID;
    *out = NULL;
    if (ordinal < 0) return VYX_CUDA_INVALID;
    vyx_cuda_module *m = calloc(1, sizeof(*m));
    if (!m) return VYX_CUDA_NO_MEMORY;
    int status = vyx_cuda_device_open(m, ordinal);
    if (status) { free(m); return status; }
    *out = m;
    return 0;
}
int rt_cuda_close(void *p) {
    if (!p) return VYX_CUDA_INVALID;
    int status = vyx_cuda_close(p);
    free(p);
    return status;
}
unsigned rt_cuda_features(void *p) { return vyx_cuda_features(p); }
int rt_cuda_info(void *p, int *values, uint64_t *memory, char *name) {
    if (!values || !memory || !name) return VYX_CUDA_INVALID;
    vyx_cuda_device_info info;
    int status = vyx_cuda_get_device_info(p, &info);
    if (status) return status;
    values[0] = info.driver_version; values[1] = info.major; values[2] = info.minor;
    values[3] = info.multiprocessors; values[4] = info.max_threads_per_block;
    values[5] = info.warp_size; values[6] = info.max_shared_per_block;
    *memory = info.total_memory;
    memcpy(name, info.name, sizeof(info.name));
    return 0;
}
int rt_cuda_load(void *p, void **out, const void *image) { return vyx_cuda_load_image(p, out, image); }
int rt_cuda_unload(void *p, void *module) { return vyx_cuda_unload_image(p, module); }
int rt_cuda_alloc(void *p, uint64_t *out, size_t bytes) { return vyx_cuda_alloc(p, out, bytes); }
int rt_cuda_free(void *p, uint64_t addr) { return vyx_cuda_free(p, addr); }
int rt_cuda_upload(void *p, uint64_t dst, const void *src, size_t bytes) { return vyx_cuda_upload(p, dst, src, bytes); }
int rt_cuda_download(void *p, void *dst, uint64_t src, size_t bytes) { return vyx_cuda_download(p, dst, src, bytes); }
int rt_cuda_copy(void *p, uint64_t dst, uint64_t src, size_t bytes) { return vyx_cuda_copy_device(p, dst, src, bytes); }
int rt_cuda_fill(void *p, uint64_t dst, unsigned char byte, size_t bytes) { return vyx_cuda_fill_bytes(p, dst, byte, bytes); }
int rt_cuda_sync(void *p) { return vyx_cuda_synchronize(p); }
int rt_cuda_stream_create(void *p, void **stream, unsigned flags) { return vyx_cuda_stream_create(p, stream, flags); }
int rt_cuda_stream_destroy(void *p, void *stream) { return vyx_cuda_stream_destroy(p, stream); }
int rt_cuda_stream_sync(void *p, void *stream) { return vyx_cuda_stream_synchronize(p, stream); }
int rt_cuda_stream_query(void *p, void *stream) { return vyx_cuda_stream_query(p, stream); }
int rt_cuda_event_create(void *p, void **event, unsigned flags) { return vyx_cuda_event_create(p, event, flags); }
int rt_cuda_event_destroy(void *p, void *event) { return vyx_cuda_event_destroy(p, event); }
int rt_cuda_event_record(void *p, void *event, void *stream) { return vyx_cuda_event_record(p, event, stream); }
int rt_cuda_event_query(void *p, void *event) { return vyx_cuda_event_query(p, event); }
int rt_cuda_event_sync(void *p, void *event) { return vyx_cuda_event_synchronize(p, event); }
int rt_cuda_event_elapsed(void *p, float *ms, void *start, void *end) { return vyx_cuda_event_elapsed_ms(p, ms, start, end); }
int rt_cuda_stream_wait(void *p, void *stream, void *event) { return vyx_cuda_stream_wait_event(p, stream, event); }
int rt_cuda_pinned_alloc(void *p, void **out, size_t bytes) { int status = vyx_cuda_pinned_alloc(p, out, bytes); if (!status) memset(*out, 0, bytes); return status; }
int rt_cuda_pinned_free(void *p, void *host) { return vyx_cuda_pinned_free(p, host); }
int rt_cuda_upload_async(void *p, uint64_t dst, const void *src, size_t bytes, void *stream) { return vyx_cuda_upload_async(p, dst, src, bytes, stream); }
int rt_cuda_download_async(void *p, void *dst, uint64_t src, size_t bytes, void *stream) { return vyx_cuda_download_async(p, dst, src, bytes, stream); }
int rt_cuda_copy_async(void *p, uint64_t dst, uint64_t src, size_t bytes, void *stream) { return vyx_cuda_copy_device_async(p, dst, src, bytes, stream); }
int rt_cuda_capture_begin(void *p, void *stream, int mode) { return vyx_cuda_capture_begin(p, stream, mode); }
int rt_cuda_capture_end(void *p, void *stream, void **graph) { return vyx_cuda_capture_end(p, stream, graph); }
int rt_cuda_graph_destroy(void *p, void *graph) { return vyx_cuda_graph_destroy(p, graph); }
int rt_cuda_graph_instantiate(void *p, void *graph, void **execution, uint64_t flags) { return vyx_cuda_graph_instantiate(p, graph, execution, flags); }
int rt_cuda_graph_exec_destroy(void *p, void *execution) { return vyx_cuda_graph_exec_destroy(p, execution); }
int rt_cuda_graph_launch(void *p, void *execution, void *stream) { return vyx_cuda_graph_launch(p, execution, stream); }

/* Scalar/pointer kernel parameters use their exact native bit patterns. Only
 * 1/2/4/8-byte scalar arguments are accepted; aggregate ABI is intentionally
 * not guessed. cuFuncGetParamInfo is required, unlike generated PTX headers
 * whose signature metadata is already known. Extra/missing arguments are
 * rejected BEFORE the asynchronous device submission. */
int rt_cuda_launch_checked(void *p, void *module, const char *symbol,
                           unsigned gx, unsigned gy, unsigned gz,
                           unsigned bx, unsigned by, unsigned bz,
                           unsigned shared_bytes, void *stream,
                           size_t count, const uint64_t *bits, const size_t *sizes) {
    vyx_cuda_module *m = p;
    if (!m || !m->context || !module || !symbol || !*symbol ||
        !gx || !gy || !gz || !bx || !by || !bz || count > 4096 ||
        (count && (!bits || !sizes))) return VYX_CUDA_INVALID;
    if (!m->param_info) return VYX_CUDA_UNSUPPORTED;
    typedef union { uint8_t u8; uint16_t u16; uint32_t u32; uint64_t u64; } scalar;
    scalar *storage = count ? calloc(count, sizeof(*storage)) : NULL;
    void **args = count ? calloc(count, sizeof(*args)) : NULL;
    if (count && (!storage || !args)) { free(storage); free(args); return VYX_CUDA_NO_MEMORY; }
    int status = m->push(m->context);
    if (!status) {
        void *function = NULL;
        status = m->function(&function, module, symbol);
        size_t offset = 0;
        for (size_t i = 0; i < count && !status; ++i) {
            size_t width = sizes[i], actual_offset = 0, actual_width = 0;
            switch (width) {
                case 1: storage[i].u8 = (uint8_t)bits[i]; break;
                case 2: storage[i].u16 = (uint16_t)bits[i]; break;
                case 4: storage[i].u32 = (uint32_t)bits[i]; break;
                case 8: storage[i].u64 = bits[i]; break;
                default: status = VYX_CUDA_LAYOUT; continue;
            }
            args[i] = &storage[i];
            offset = (offset + width - 1) & ~(width - 1);
            int queried = m->param_info(function, i, &actual_offset, &actual_width);
            if (queried == 1) status = VYX_CUDA_LAYOUT;
            else if (queried) status = queried;
            else if (actual_offset != offset || actual_width != width) status = VYX_CUDA_LAYOUT;
            offset += width;
        }
        if (!status) {
            size_t extra_offset, extra_width;
            int queried = m->param_info(function, count, &extra_offset, &extra_width);
            if (queried != 1) status = queried == 0 ? VYX_CUDA_LAYOUT : queried;
        }
        if (!status) status = m->launch(function, gx, gy, gz, bx, by, bz, shared_bytes, stream, args, NULL);
        status = vyx_cuda_leave(m, status);
    }
    free(storage); free(args);
    return status;
}
uint64_t rt_cuda_float_bits(float value) { uint32_t v; memcpy(&v, &value, sizeof(v)); return v; }
uint64_t rt_cuda_double_bits(double value) { uint64_t v; memcpy(&v, &value, sizeof(v)); return v; }


/* TMA maps are encoded by CUDA in a correctly aligned C object, then
   uploaded to a driver-owned 128-byte device allocation. The layout
   span is independently validated against the typed source allocation. */
#include "../../runtime/cuda/vyx_cuda_tma.h"
int rt_cuda_tma_map(void *p,uint64_t *out,uint64_t source,size_t source_bytes,
                    int dtype,unsigned rank,const uint64_t *dims,const uint64_t *strides,
                    const uint32_t *tile,const uint32_t *step) {
    vyx_cuda_module *m=p;
    if(!out)return VYX_CUDA_INVALID;
    *out=0;
    if(!m || !m->context || !source || !source_bytes || dtype<VYX_TMA_U8 ||
       dtype>VYX_TMA_TF32_FTZ || rank<1 || rank>5 || !dims || !tile || !step ||
       (rank>1&&!strides))return VYX_CUDA_INVALID;
    static const unsigned widths[]={1,2,4,4,8,8,2,4,8,2,4,4,4};
    uint64_t width=widths[dtype];
    if(!dims[0] || dims[0]>UINT64_MAX/width)return VYX_CUDA_INVALID;
    uint64_t span=dims[0]*width;
    for(unsigned i=1;i<rank;++i) {
        if(!dims[i] || strides[i-1]<span || dims[i]-1>(UINT64_MAX-span)/strides[i-1])
            return VYX_CUDA_INVALID;
        span+=(dims[i]-1)*strides[i-1];
    }
    if(span>source_bytes)return VYX_CUDA_INVALID;
    vyx_cuda_device_info info;
    int status=vyx_cuda_get_device_info(m,&info);
    if(status)return status;
    if(info.major<9)return VYX_CUDA_UNSUPPORTED;
    vyx_cuda_tensor_map descriptor;
    status=vyx_cuda_tensor_map_encode(m,&descriptor,(vyx_cuda_tma_dtype)dtype,rank,source,dims,strides,tile,step);
    if(status)return status;
    uint64_t map=0;
    status=vyx_cuda_alloc(m,&map,sizeof(descriptor));
    if(!status)status=vyx_cuda_upload(m,map,&descriptor,sizeof(descriptor));
    if(status){if(map)vyx_cuda_free(m,map);return status;}
    *out=map;
    return 0;
}
