#ifndef VYX_CUDA_TMA_H
#define VYX_CUDA_TMA_H
/* Tensor-map host encoding, optional CUDA 12+ driver API. No toolkit
   headers/linking required. A map holds device addresses: keep the
   allocation and the GPU map image alive through all pending work. */
#include "vyx_cuda.h"
#if defined(__cplusplus)
extern "C" {
#define VYX_TMA_ALIGN alignas(128)
#elif defined(_MSC_VER) && !defined(__clang__)
#define VYX_TMA_ALIGN __declspec(align(128))
#else
#define VYX_TMA_ALIGN _Alignas(128)
#endif
typedef struct { VYX_TMA_ALIGN uint64_t opaque[16]; } vyx_cuda_tensor_map;
#undef VYX_TMA_ALIGN
#if defined(__cplusplus)
static_assert(sizeof(vyx_cuda_tensor_map)==128,"TensorMap ABI");
#elif defined(__STDC_VERSION__) && __STDC_VERSION__ >= 201112L
_Static_assert(sizeof(vyx_cuda_tensor_map)==128,"TensorMap ABI");
#endif
typedef enum {
    VYX_TMA_U8=0,VYX_TMA_U16=1,VYX_TMA_U32=2,VYX_TMA_I32=3,VYX_TMA_U64=4,VYX_TMA_I64=5,
    VYX_TMA_F16=6,VYX_TMA_F32=7,VYX_TMA_F64=8,VYX_TMA_BF16=9,VYX_TMA_F32_FTZ=10,
    VYX_TMA_TF32=11,VYX_TMA_TF32_FTZ=12
} vyx_cuda_tma_dtype;

/* The basic tiled encoder supports ranks 1..5, no interleave, no
   swizzle, no promotion, zero OOB fill. dims and tile are fastest-axis
   first. strides gives bytes for dimensions 1..rank-1. The caller owns
   globalAddress's allocation; CUDA validates the shape/layout extras. */
static inline int vyx_cuda_tensor_map_encode(vyx_cuda_module *m, vyx_cuda_tensor_map *map,
    vyx_cuda_tma_dtype dtype,unsigned rank,uint64_t address,const uint64_t *dims,
    const uint64_t *strides,const uint32_t *tile,const uint32_t *step) {
    if (!m || !m->driver || !m->context || !map || ((uintptr_t)map&127u) ||
        dtype<VYX_TMA_U8 || dtype>VYX_TMA_TF32_FTZ || rank<1 || rank>5 ||
        address==0 || (address&15u) || !dims || !tile || !step || (rank>1&&!strides)) return VYX_CUDA_INVALID;
    for (unsigned i=0;i<rank;++i) {
        if (!dims[i] || dims[i]>UINT64_C(4294967296) || !tile[i] || tile[i]>256 || !step[i] || step[i]>8)
            return VYX_CUDA_INVALID;
        if (i && (!strides[i-1] || (strides[i-1]&15u))) return VYX_CUDA_INVALID;
    }
#ifdef _WIN32
#define VYX_TMA_CC WINAPI
#else
#define VYX_TMA_CC
#endif
    typedef int (VYX_TMA_CC *encode_fn)(vyx_cuda_tensor_map*,int,unsigned,void*,
        const uint64_t*,const uint64_t*,const uint32_t*,const uint32_t*,int,int,int,int);
#ifdef _WIN32
    void (*symbol)(void)=(void(*)(void))GetProcAddress(m->driver,"cuTensorMapEncodeTiled");
#else
    void (*symbol)(void)=(void(*)(void))dlsym(m->driver,"cuTensorMapEncodeTiled");
#endif
    if (!symbol) return VYX_CUDA_UNSUPPORTED;
#undef VYX_TMA_CC
    encode_fn encode; memcpy(&encode,&symbol,sizeof(encode));
    int status=m->push(m->context);
    if (status) return status;
    vyx_cuda_tensor_map temporary;
    status=encode(&temporary,(int)dtype,rank,(void*)(uintptr_t)address,dims,strides,tile,step,0,0,0,0);
    if (!status) memcpy(map,&temporary,sizeof(*map));
    return vyx_cuda_leave(m,status);
}
#ifdef __cplusplus
}
#endif
#endif
