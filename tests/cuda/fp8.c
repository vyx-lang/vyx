/* Independent FP8 encode/decode and true MMA numerical oracle. */
#include "gpu.ptx.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
typedef int (*launch3)(vyx_cuda_module *,vyx_cuda_dim3,vyx_cuda_dim3,unsigned,uint64_t,uint64_t,uint64_t);
enum { E4=0,E5=1,BATCH=2,M=17,K=35,N=13,NA=BATCH*M*K,NB=BATCH*K*N,NC=BATCH*M*N };
static const float guard=-1234.0f;
static float decoded(unsigned raw,int mode) {
    unsigned frac_bits=mode==E4?3:2, mask=(1u<<frac_bits)-1, exponent=(raw&127u)>>frac_bits, fraction=raw&mask;
    int bias=mode==E4?7:15; float x;
    if(mode==E4 && exponent==15 && fraction==7) return NAN;
    if(mode==E5 && exponent==31) return fraction?NAN:((raw&128)?-INFINITY:INFINITY);
    x=exponent?ldexpf(1.0f+(float)fraction/(1u<<frac_bits),(int)exponent-bias):
        ldexpf((float)fraction/(1u<<frac_bits),1-bias);
    return (raw&128)?-x:x;
}
static uint8_t encoded(float x,int mode) {
    unsigned limit=mode==E4?0x7e:0x7b, selected=0;
    if(isnan(x)) return mode==E4?0x7f:0x7e;
    unsigned sign=signbit(x)?128:0; double mag=fabs((double)x), best=INFINITY;
    if(mag>decoded(limit,mode)) return (uint8_t)(sign|limit);
    for(unsigned raw=0;raw<=limit;++raw) {
        double d=fabs(mag-decoded(raw,mode));
        if(d<best || (d==best && !(raw&1u))) {best=d;selected=raw;}
    }
    return (uint8_t)(sign|selected);
}
static int free_all(vyx_cuda_module *m,uint64_t *p,size_t n,int status) {
    for(size_t i=0;i<n;++i) if(p[i]) {int result=vyx_cuda_free(m,p[i]); if(!status)status=result;}
    return status;
}
static int encode_test(vyx_cuda_module *m,int mode,launch3 launch) {
    float input[64], output[66]; uint8_t packed[66]; uint64_t p[3]={0}; int status=0;
    const float special[]={0.0f,-0.0f,0.0000001f,-0.0000001f,0.0000152587890625f,0.001953125f,0.0029296875f,0.017578125f,0.9375f,1.0625f,1.125f,1.25f,1.375f,432.f,448.f,464.f,600.f,57344.f,70000.f,INFINITY,-INFINITY,-448.f,-1.0625f,-1.25f};
    for(unsigned i=0;i<64;++i) input[i]=i<sizeof(special)/sizeof(*special)?special[i]:(float)((int)(i*1709%5000)-2500)/251.0f;
    for(unsigned i=0;i<66;++i) {output[i]=guard;packed[i]=0xa5;}
    size_t sizes[]={sizeof(packed),sizeof(output),sizeof(input)};
    for(unsigned i=0;i<3&&!status;++i)status=vyx_cuda_alloc(m,&p[i],sizes[i]);
    if(!status)status=vyx_cuda_upload(m,p[0],packed,sizes[0]);
    if(!status)status=vyx_cuda_upload(m,p[1],output,sizes[1]);
    if(!status)status=vyx_cuda_upload(m,p[2],input,sizes[2]);
    vyx_cuda_dim3 grid={2,1,1},block={64,1,1};
    if(!status)status=launch(m,grid,block,0,p[0]+1,p[1]+sizeof(float),p[2]);
    if(!status)status=vyx_cuda_synchronize(m);
    if(!status)status=vyx_cuda_download(m,packed,p[0],sizes[0]);
    if(!status)status=vyx_cuda_download(m,output,p[1],sizes[1]);
    unsigned bad=0; double error=0;
    if(!status) for(unsigned i=0;i<64;++i) {
        uint8_t expect=encoded(input[i],mode);
        float v=decoded(expect,mode);
        if(packed[i+1]!=expect || output[i+1]!=v || (v==0.0f && !!signbit(output[i+1])!=!!signbit(v))) {
            if(bad<3) fprintf(stderr,"encode mismatch %u raw %02x vs %02x value %g vs %g input %g\n",i,packed[i+1],expect,output[i+1],v,input[i]);
            ++bad;
        }
        error=fmax(error,fabs((double)output[i+1]-v));
    }
    unsigned guards=(packed[0]!=0xa5)+(packed[65]!=0xa5)+(output[0]!=guard)+(output[65]!=guard);
    printf("encode_%s n=64 bit_mismatches=%u max_abs=%g guards=%u/4\n",mode==E4?"e4m3":"e5m2",bad,error,guards);
    if(!status&&(bad||guards))status=-20;
    return free_all(m,p,3,status);
}
static int matmul(vyx_cuda_module *m,const char *name,launch3 launch,launch3 packed_launch,int am,int bm) {
    float a[NA],b[NB],out[NC+2],packed_out[NC+2];uint8_t qa[NA],qb[NB];double reference[NC],orig[NC];
    for(unsigned i=0;i<NA;++i){a[i]=(float)((int)(i*59%2049)-1024)/613.f;qa[i]=encoded(a[i],am);}
    for(unsigned i=0;i<NB;++i){b[i]=(float)((int)(i*89%2039)-1019)/713.f;qb[i]=encoded(b[i],bm);}
    for(unsigned batch=0;batch<BATCH;++batch)for(unsigned i=0;i<M;++i)for(unsigned j=0;j<N;++j) {
        double e=0,f=0;
        for(unsigned k=0;k<K;++k){unsigned ai=(batch*M+i)*K+k,bi=(batch*K+k)*N+j;
            e+=(double)decoded(qa[ai],am)*decoded(qb[bi],bm);f+=(double)a[ai]*b[bi];}
        reference[(batch*M+i)*N+j]=e;orig[(batch*M+i)*N+j]=f;
    }
    for(unsigned i=0;i<NC+2;++i)out[i]=packed_out[i]=guard;
    uint64_t p[6]={0};int status=0;
    size_t sizes[]={sizeof(a),sizeof(b),sizeof(out),sizeof(qa),sizeof(qb),sizeof(packed_out)};
    const void *input[]={a,b,out,qa,qb,packed_out};
    for(unsigned i=0;i<6&&!status;++i) {status=vyx_cuda_alloc(m,&p[i],sizes[i]);if(!status)status=vyx_cuda_upload(m,p[i],input[i],sizes[i]);}
    vyx_cuda_dim3 block={16,4,2},grid={1,4,1};
    if(!status)status=launch(m,grid,block,0,p[2]+sizeof(float),p[0],p[1]);
    if(!status)status=packed_launch(m,grid,block,0,p[5]+sizeof(float),p[3],p[4]);
    if(!status)status=vyx_cuda_synchronize(m);
    if(!status)status=vyx_cuda_download(m,out,p[2],sizes[2]);
    if(!status)status=vyx_cuda_download(m,packed_out,p[5],sizes[5]);
    double error=0,pe=0,loss=0,ploss=0,delta=0; unsigned bits=0,bad=0;
    if(!status)for(unsigned i=0;i<NC;++i){
        float x=out[i+1],y=packed_out[i+1]; if(!isfinite(x)||!isfinite(y))++bad;
        error=fmax(error,fabs((double)x-reference[i]));pe=fmax(pe,fabs((double)y-reference[i]));
        loss=fmax(loss,fabs((double)x-orig[i]));ploss=fmax(ploss,fabs((double)y-orig[i]));delta=fmax(delta,fabs((double)x-y));
        bits+=memcmp(&x,&y,sizeof(x))!=0;
    }
    unsigned guards=(out[0]!=guard)+(out[NC+1]!=guard)+(packed_out[0]!=guard)+(packed_out[NC+1]!=guard);
    printf("matmul_%s n=%d f32_error=%.9g packed_error=%.9g tolerance=2e-5 storage_delta=%.9g storage_bitdiff=%u/%d loss_f32=%.9g loss_packed=%.9g guards=%u/4 invalid=%u\n",
        name,NC,error,pe,delta,bits,NC,loss,ploss,guards,bad);
    if(!status&&(error>2e-5||pe>2e-5||bits||guards||bad))status=-21;
    return free_all(m,p,6,status);
}
static int open_file(vyx_cuda_module *m,const char *path) {
    FILE *f=NULL;
#ifdef _WIN32
    if(fopen_s(&f,path,"rb")!=0)return -2;
#else
    f=fopen(path,"rb");if(!f)return -2;
#endif
    if(fseek(f,0,SEEK_END)!=0){fclose(f);return -2;}long n=ftell(f);
    if(n<=0 || n>128L*1024*1024 || fseek(f,0,SEEK_SET)!=0){fclose(f);return -2;}
    unsigned char *p=malloc((size_t)n+1);if(!p){fclose(f);return -2;}size_t read=fread(p,1,(size_t)n,f);fclose(f);p[n]=0;
    int status=read==(size_t)n?vyx_cuda_open(m,0,p):-2;free(p);return status;
}
int main(int argc,char **argv) {
    if(argc>2)return 2;vyx_cuda_module m;
    int status=argc==2?open_file(&m,argv[1]):vyx_gpu_open(&m,0);
    if(status){fprintf(stderr,"module open %d\n",status);return 1;}
    vyx_cuda_device_info info;status=vyx_cuda_get_device_info(&m,&info);
    if(!status)printf("device=%s sm=%d%d image=%s\n",info.name,info.major,info.minor,argc==2?"CUBIN":"PTX");
    if(!status)status=encode_test(&m,E4,vyx_gpu_launch_encode_e4m3);
    if(!status)status=encode_test(&m,E5,vyx_gpu_launch_encode_e5m2);
#define RUN(name,a,b) if(!status)status=matmul(&m,#name,vyx_gpu_launch_##name,vyx_gpu_launch_##name##_packed,a,b);
    RUN(e4m3,E4,E4); RUN(e5m2,E5,E5); RUN(e4m3_e5m2,E4,E5); RUN(e5m2_e4m3,E5,E4);
#undef RUN
    int close=vyx_cuda_close(&m);if(!status)status=close;
    if(status) fprintf(stderr,"FP8 oracle failed: %d\n",status);
    return status!=0;
}
