#include "gpu.ptx.h"
#include "vyx_cuda_tma.h"
#include <stdio.h>
#include <stdlib.h>
static int open_image(vyx_cuda_module *m,const char *path) {
    if (!path) return vyx_gpu_open(m,0);
    FILE *f=NULL;
#ifdef _WIN32
    if(fopen_s(&f,path,"rb")!=0)return -2;
#else
    f=fopen(path,"rb"); if(!f)return -2;
#endif
    if(fseek(f,0,SEEK_END)!=0){fclose(f);return -2;}
    long n=ftell(f);
    if(n<=0 || n>64L*1024*1024 || fseek(f,0,SEEK_SET)!=0){fclose(f);return -2;}
    unsigned char *bytes=malloc((size_t)n+1);
    if(!bytes){fclose(f);return -5;}
    size_t count=fread(bytes,1,(size_t)n,f);fclose(f);bytes[n]=0;
    int s=count==(size_t)n?vyx_cuda_open(m,0,bytes):-2;
    free(bytes);return s;
}
int main(int argc,char **argv) {
    if(argc>2)return 2;
    vyx_cuda_module m;
    int s=open_image(&m,argc==2?argv[1]:NULL);
    if(s) {fprintf(stderr,"open=%d\n",s);return 1;}
    uint64_t in=0,out=0,im=0,om=0;
    const uint64_t dims[2]={8,4},strides[1]={32};
    const uint32_t box[2]={8,4},step[2]={1,1};
    vyx_cuda_tensor_map a,b;
    enum {GUARD=4,N=32,CAP=N+2*GUARD};
    const uint32_t sentinel=0x5aa5a55au;
    uint32_t src[CAP],dst[CAP],unchanged[CAP];
    for(unsigned i=0;i<CAP;++i) {src[i]=sentinel;dst[i]=sentinel;}
    for(unsigned i=0;i<N;++i)src[GUARD+i]=3*i+17;
#define DO(op) do {if(!s){s=(op);if(s)fprintf(stderr,#op " -> %d\n",s);}}while(0)
    DO(vyx_cuda_alloc(&m,&in,sizeof(src))); DO(vyx_cuda_alloc(&m,&out,sizeof(dst)));
    DO(vyx_cuda_alloc(&m,&im,sizeof(a))); DO(vyx_cuda_alloc(&m,&om,sizeof(b)));
    DO(vyx_cuda_upload(&m,in,src,sizeof(src))); DO(vyx_cuda_upload(&m,out,dst,sizeof(dst)));
    if(!s && vyx_cuda_tensor_map_encode(&m,&a,VYX_TMA_U32,0,in,dims,strides,box,step)!=VYX_CUDA_INVALID)s=90;
    if(!s && vyx_cuda_tensor_map_encode(&m,&a,VYX_TMA_U32,2,in+1,dims,strides,box,step)!=VYX_CUDA_INVALID)s=91;
    DO(vyx_cuda_tensor_map_encode(&m,&a,VYX_TMA_U32,2,in+GUARD*sizeof(uint32_t),dims,strides,box,step));
    DO(vyx_cuda_tensor_map_encode(&m,&b,VYX_TMA_U32,2,out+GUARD*sizeof(uint32_t),dims,strides,box,step));
    DO(vyx_cuda_upload(&m,im,&a,sizeof(a))); DO(vyx_cuda_upload(&m,om,&b,sizeof(b)));
    vyx_cuda_dim3 grid={1,1,1},block={32,1,1};
    DO(vyx_gpu_launch_tma(&m,grid,block,0,om,im)); DO(vyx_cuda_synchronize(&m));
    DO(vyx_cuda_download(&m,dst,out,sizeof(dst))); DO(vyx_cuda_download(&m,unchanged,in,sizeof(unchanged)));
    if(!s)for(unsigned i=0;i<CAP;++i) {
        unsigned expected=(i<GUARD || i>=GUARD+N)?sentinel:src[i]+7u;
        if(dst[i]!=expected || unchanged[i]!=src[i]) {fprintf(stderr,"i=%u value=%u expected=%u\n",i,dst[i],expected);s=99;}
    }
    if(om)vyx_cuda_free(&m,om);
    if(im)vyx_cuda_free(&m,im);
    if(out)vyx_cuda_free(&m,out);
    if(in)vyx_cuda_free(&m,in);
    vyx_cuda_close(&m);
    if(!s)printf("TMA %s: 2D bulk load/store, 32 exact outputs, 8 output guards unchanged, input unchanged, two encoder diagnostics\n",argc==2?"CUBIN":"PTX");
    return s?1:0;
}
