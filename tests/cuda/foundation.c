/* Optional real-device oracle, compiled but never run by the headless test. */
#include "gpu.ptx.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

typedef int (*matrix_launch)(vyx_cuda_module *, vyx_cuda_dim3, vyx_cuda_dim3,
                             unsigned, uint64_t, uint64_t, uint64_t);
typedef int (*single_launch)(vyx_cuda_module *, vyx_cuda_dim3, vyx_cuda_dim3,
                             unsigned, uint64_t);
enum mode { TF32, FP16, BF16 };
enum { GUARD = 2, LIMIT = 1024 };
static const float sentinel = -1234.0f;
static const uint32_t uint_sentinel = 0xa5a55a5au;
static FILE *results;

static uint32_t bits(float x) { uint32_t b; memcpy(&b, &x, sizeof(b)); return b; }
static float from_bits(uint32_t b) { float x; memcpy(&x, &b, sizeof(x)); return x; }
/* Every input of this oracle is zero or in the normal FP16 range. Thus
   mantissa rounding in the f32 representation is also exact for FP16. */
static float quantize(float x, enum mode mode) {
    uint32_t b = bits(x), shift = mode == BF16 ? 16u : 13u;
    uint32_t half = 1u << (shift-1), mask = (1u << shift)-1;
    if (mode == TF32) b += half;
    else b += half - 1u + ((b >> shift) & 1u);
    return from_bits(b & ~mask);
}
static int release(vyx_cuda_module *m, uint64_t *p, unsigned n, int status) {
    for (unsigned i=0;i<n;++i) if(p[i]) {
        int result = vyx_cuda_free(m,p[i]); if(!status) status=result;
    }
    return status;
}
static void init_float(float *out, size_t capacity) {
    for(size_t i=0;i<capacity+2*GUARD;++i) out[i]=sentinel;
}
static int check_float(const char *name, const float *out, size_t count, size_t capacity,
                       const double *expected, const double *full, double tolerance) {
    double error=0, loss=0; size_t invalid=0, guard_bad=0;
    for(size_t i=0;i<count;++i) {
        double actual=out[GUARD+i];
        if(!isfinite(actual)) { ++invalid; error=INFINITY; continue; }
        double e=fabs(actual-expected[i]);
        if(e>error) error=e;
        if(full && fabs(actual-full[i])>loss) loss=fabs(actual-full[i]);
    }
    for(size_t i=0;i<GUARD;++i) if(out[i]!=sentinel) ++guard_bad;
    for(size_t i=GUARD+count;i<GUARD+capacity+GUARD;++i) if(out[i]!=sentinel) ++guard_bad;
    printf("%s: n=%zu max_abs_error=%.9g tolerance=%.9g invalid=%zu guards=%zu/%zu",
           name,count,error,tolerance,invalid,guard_bad,2*GUARD+capacity-count);
    if(full) printf(" max_abs_vs_unquantized=%.9g",loss);
    puts("");
    if(results) {
        fprintf(results,"%s f32 %zu %.17g",name,count,tolerance);
        for(size_t i=0;i<count;++i) fprintf(results," %08x",(unsigned)bits(out[GUARD+i]));
        fputc('\n',results);
    }
    return (invalid || guard_bad || error>tolerance) ? -20 : 0;
}
static int check_uint(const char *name, const uint32_t *out, const uint32_t *expected, size_t count) {
    uint32_t error=0; size_t guard_bad=0;
    for(size_t i=0;i<count;++i) {
        uint32_t a=out[GUARD+i], b=expected[i], e=a>b?a-b:b-a;
        if(e>error) error=e;
    }
    for(size_t i=0;i<GUARD;++i) {
        if(out[i]!=uint_sentinel) ++guard_bad;
        if(out[GUARD+count+i]!=uint_sentinel) ++guard_bad;
    }
    printf("%s: n=%zu max_abs_error=%u tolerance=0 guards=%zu/%u\n",name,count,(unsigned)error,guard_bad,2*GUARD);
    if(results) {
        fprintf(results,"%s u32 %zu 0",name,count);
        for(size_t i=0;i<count;++i) fprintf(results," %08x",(unsigned)out[GUARD+i]);
        fputc('\n',results);
    }
    return (error || guard_bad) ? -40 : 0;
}
static float operand(size_t i, unsigned salt, int exact) {
    if(exact) return ((int)((i*(salt+5))%(salt+17))-(int)((salt+17)/2))*0.125f;
    /* Deterministic nonrepresentable inputs, including both signs and exact
       rounding ties for 10-bit and 7-bit fraction precision. */
    float x;
    switch(i%7) {
    case 0: x=0.5f+((float)((i+salt)%16)+0.5f)/2048.0f; break;
    case 1: x=1.0f+((float)((i+salt)%16)+0.5f)/128.0f; break;
    default: x=0.25f+(float)((i*(salt+7)+13)%57343)/32768.0f; break;
    }
    return (i+salt)%2 ? -x:x;
}
static int tensor(vyx_cuda_module *m, const char *name, matrix_launch launch, enum mode mode,
                  unsigned batches, unsigned rows, unsigned inner, unsigned cols, int exact) {
    float a[LIMIT], b[LIMIT], out[LIMIT+2*GUARD];
    double expected[LIMIT], full[LIMIT];
    size_t na=batches*rows*inner, nb=batches*inner*cols, nc=batches*rows*cols;
    if(na>LIMIT || nb>LIMIT || nc>LIMIT) return -1;
    for(size_t i=0;i<na;++i) a[i]=operand(i,2,exact);
    for(size_t i=0;i<nb;++i) b[i]=operand(i,4,exact);
    init_float(out,nc);
    for(unsigned batch=0;batch<batches;++batch)
        for(unsigned r=0;r<rows;++r) for(unsigned c=0;c<cols;++c) {
            double s=0, f=0;
            for(unsigned k=0;k<inner;++k) {
                float x=a[(batch*rows+r)*inner+k], y=b[(batch*inner+k)*cols+c];
                s+=(double)quantize(x,mode)*quantize(y,mode); f+=(double)x*y;
            }
            size_t i=(batch*rows+r)*cols+c; expected[i]=s; full[i]=f;
        }
    uint64_t p[3]={0}; int status=0;
    size_t sizes[3]={na*sizeof(float),nb*sizeof(float),(nc+2*GUARD)*sizeof(float)};
    for(unsigned i=0;i<3 && !status;++i) status=vyx_cuda_alloc(m,&p[i],sizes[i]);
    if(!status) status=vyx_cuda_upload(m,p[0],a,sizes[0]);
    if(!status) status=vyx_cuda_upload(m,p[1],b,sizes[1]);
    if(!status) status=vyx_cuda_upload(m,p[2],out,sizes[2]);
    unsigned tiles=batches*((rows+15)/16)*((cols+7)/8);
    /* Test flattened multidimensional geometry, plus excess warps. */
    vyx_cuda_dim3 block={16,4,2}, grid={1,(tiles+3)/4+1,1};
    if(!status) status=launch(m,grid,block,0,p[2]+GUARD*sizeof(float),p[0],p[1]);
    if(!status) status=vyx_cuda_synchronize(m);
    if(!status) status=vyx_cuda_download(m,out,p[2],sizes[2]);
    char label[96]; snprintf(label,sizeof(label),"%s_%s",name,exact?"exact":"rounded");
    if(!status) status=check_float(label,out,nc,nc,expected,full,exact?0:2e-5);
    return release(m,p,3,status);
}
static int shaped(vyx_cuda_module *m) {
    enum { R=5, C=37, N=R*C };
    float a[N], out[N+2*GUARD], gamma[C], beta[C]; double expected[N];
    uint64_t p[4]={0}; int status=0;
    for(unsigned i=0;i<N;++i) a[i]=((int)(i*13%31)-15)*0.125f;
    for(unsigned i=0;i<C;++i) { gamma[i]=0.5f+(float)(i%17)*0.0625f; beta[i]=((int)(i%9)-4)*0.0625f; }
    size_t sizes[4]={sizeof(a),sizeof(out),sizeof(gamma),sizeof(beta)};
    for(unsigned i=0;i<4 && !status;++i) status=vyx_cuda_alloc(m,&p[i],sizes[i]);
    if(!status) status=vyx_cuda_upload(m,p[0],a,sizeof(a));
    if(!status) status=vyx_cuda_upload(m,p[2],gamma,sizeof(gamma));
    if(!status) status=vyx_cuda_upload(m,p[3],beta,sizeof(beta));
    const vyx_cuda_dim3 block={16,4,2}, grid={1,1,2};
    const uint64_t dst=p[1]+GUARD*sizeof(float);
#define BEGIN() do { if(!status) { init_float(out,N); status=vyx_cuda_upload(m,p[1],out,sizeof(out)); } } while(0)
#define LAUNCH(name, ...) do { if(!status) status=vyx_gpu_launch_##name(m,grid,block,0,dst,__VA_ARGS__); \
    if(!status) status=vyx_cuda_synchronize(m); \
    if(!status) status=vyx_cuda_download(m,out,p[1],sizeof(out)); } while(0)
#define CHECK(name,count,tolerance) do { if(!status) status=check_float(name,out,count,N,expected,NULL,tolerance); } while(0)
    BEGIN(); LAUNCH(warp_softmax,p[0]);
    for(unsigned r=0;r<R;++r) {
        double max=a[r*C], sum=0;
        for(unsigned c=1;c<C;++c) max=fmax(max,a[r*C+c]);
        for(unsigned c=0;c<C;++c) sum+=exp(a[r*C+c]-max);
        for(unsigned c=0;c<C;++c) expected[r*C+c]=exp(a[r*C+c]-max)/sum;
    }
    CHECK("warp_softmax",N,2e-6);
    BEGIN(); LAUNCH(transpose37,p[0]);
    for(unsigned r=0;r<R;++r) for(unsigned c=0;c<C;++c) expected[c*R+r]=a[r*C+c];
    CHECK("transpose37",N,0);
    BEGIN(); LAUNCH(sum37,p[0]);
    for(unsigned r=0;r<R;++r) { double sum=0; for(unsigned c=0;c<C;++c) sum+=a[r*C+c]; expected[r]=sum; }
    CHECK("sum37",R,0);
    BEGIN(); LAUNCH(max37,p[0]);
    for(unsigned r=0;r<R;++r) { double max=a[r*C]; for(unsigned c=1;c<C;++c) max=fmax(max,a[r*C+c]); expected[r]=max; }
    CHECK("max37",R,0);
    BEGIN(); LAUNCH(add37,p[0],p[0]); for(unsigned i=0;i<N;++i) expected[i]=2.0*a[i];
    CHECK("add37",N,0);
    BEGIN(); LAUNCH(sigmoid37,p[0]); for(unsigned i=0;i<N;++i) expected[i]=1.0/(1.0+exp(-a[i]));
    CHECK("sigmoid37",N,2e-6);
    BEGIN(); LAUNCH(silu37,p[0]); for(unsigned i=0;i<N;++i) expected[i]=a[i]/(1.0+exp(-a[i]));
    CHECK("silu37",N,3e-6);
    BEGIN(); LAUNCH(gelu37,p[0]);
    for(unsigned i=0;i<N;++i) { double x=a[i]; expected[i]=0.5*x*(1.0+tanh(0.7978845608*(x+0.044715*x*x*x))); }
    CHECK("gelu37",N,3e-6);
    BEGIN(); LAUNCH(layer_norm37,p[0],p[2],p[3]);
    for(unsigned r=0;r<R;++r) {
        double mean=0,v=0; for(unsigned c=0;c<C;++c) mean+=a[r*C+c]; mean/=C;
        for(unsigned c=0;c<C;++c) { double d=a[r*C+c]-mean; v+=d*d; } v/=C;
        for(unsigned c=0;c<C;++c) expected[r*C+c]=(a[r*C+c]-mean)/sqrt(v+1e-5)*gamma[c]+beta[c];
    }
    CHECK("layer_norm37",N,2e-5);
    BEGIN(); LAUNCH(rms_norm37,p[0],p[2]);
    for(unsigned r=0;r<R;++r) {
        double v=0; for(unsigned c=0;c<C;++c) v+=(double)a[r*C+c]*a[r*C+c]; v/=C;
        for(unsigned c=0;c<C;++c) expected[r*C+c]=a[r*C+c]/sqrt(v+1e-5)*gamma[c];
    }
    CHECK("rms_norm37",N,2e-5);
#undef CHECK
#undef LAUNCH
#undef BEGIN
    return release(m,p,4,status);
}
static int integers(vyx_cuda_module *m, const char *name, single_launch launch, unsigned bytes, int primitive) {
    uint64_t p=0; uint32_t out[256+2*GUARD], expected[256];
    unsigned count=primitive?128:256;
    size_t size=(count+2*GUARD)*sizeof(uint32_t);
    for(unsigned i=0;i<count+2*GUARD;++i) out[i]=uint_sentinel;
    int status=vyx_cuda_alloc(m,&p,size);
    if(!status) status=vyx_cuda_upload(m,p,out,size);
    vyx_cuda_dim3 grid={primitive?1u:2u,1,1}, block={128,1,1};
    if(!status) status=launch(m,grid,block,bytes,p+GUARD*sizeof(uint32_t));
    if(!status) status=vyx_cuda_synchronize(m);
    if(!status) status=vyx_cuda_download(m,out,p,size);
    for(unsigned t=0;t<count;++t) {
        if(!primitive) expected[t]=t^1u;
        else {
            unsigned lane=t%32, base=t-lane;
            expected[t]=(t^1)+(lane==31?t:t+1)+(lane==0?t:t-1)+base+
                        (base==0?0xffffu:0)+32*base+496u+(base==0)+1u+lane+32u;
        }
    }
    if(!status) status=check_uint(name,out,expected,count);
    return release(m,&p,1,status);
}
/* Default loads the embedded PTX, optional image path selects exact CUBIN. */
static int open_file(vyx_cuda_module *m,const char *path) {
    FILE *file=NULL;
#ifdef _WIN32
    if(fopen_s(&file,path,"rb")!=0) return -2;
#else
    file=fopen(path,"rb"); if(!file) return -2;
#endif
    if(fseek(file,0,SEEK_END)!=0) { fclose(file); return -2; }
    long size=ftell(file);
    if(size<=0 || size>128L*1024*1024 || fseek(file,0,SEEK_SET)!=0) { fclose(file); return -2; }
    unsigned char *image=(unsigned char *)malloc((size_t)size+1);
    if(!image) { fclose(file); return -2; }
    size_t read=fread(image,1,(size_t)size,file); fclose(file);
    image[size]=0; int status=-2;
    if(read==(size_t)size) status=vyx_cuda_open(m,0,image);
    free(image); return status;
}
int main(int argc,char **argv) {
    const char *image=NULL, *record=NULL;
    for(int i=1;i<argc;++i) {
        if(!strcmp(argv[i],"--results") && i+1<argc && !record) record=argv[++i];
        else if(!image) image=argv[i];
        else return 2;
    }
    vyx_cuda_module m;
    int status=image?open_file(&m,image):vyx_gpu_open(&m,0);
    if(status==-1 || status==100) return 77;
    if(status) { fprintf(stderr,"CUDA module open: %d\n",status); return 1; }
    vyx_cuda_device_info info;
    status=vyx_cuda_get_device_info(&m,&info);
    if(!status) printf("device=%s sm=%d%d driver=%d sm_count=%d warp=%d image=%s\n",
                       info.name,info.major,info.minor,info.driver_version,info.multiprocessors,info.warp_size,image?"CUBIN":"PTX");
    if(!status && record) {
#ifdef _WIN32
        if(fopen_s(&results,record,"wb")!=0) status=-2;
#else
        results=fopen(record,"wb"); if(!results) status=-2;
#endif
    }
#define TENSOR(name,mode,b,r,k,c) do { \
    for(int exact=1;exact>=0 && !status;--exact) \
        status=tensor(&m,#name,vyx_gpu_launch_##name,mode,b,r,k,c,exact); } while(0)
    TENSOR(tf32,TF32,1,17,19,13);
    TENSOR(fp16,FP16,1,17,19,13);
    TENSOR(bf16,BF16,1,17,19,13);
    TENSOR(tf32_batch,TF32,2,16,8,8);
    TENSOR(tf32_ragged_batch,TF32,2,17,19,13);
    TENSOR(fp16_ragged_batch,FP16,2,17,19,13);
    TENSOR(bf16_ragged_batch,BF16,2,17,19,13);
#undef TENSOR
    if(!status) status=shaped(&m);
    if(!status) status=integers(&m,"shared_pair",vyx_gpu_launch_shared_pair,0,0);
    if(!status) status=integers(&m,"dynamic_pair",vyx_gpu_launch_dynamic_pair,512,0);
    if(!status) status=integers(&m,"primitives",vyx_gpu_launch_primitives,0,1);
    if(results && fclose(results)!=0 && !status) status=-2;
    int closed=vyx_cuda_close(&m); if(!status) status=closed;
    if(status) fprintf(stderr,"GPU foundation hardware oracle: %d\n",status);
    return status!=0;
}
