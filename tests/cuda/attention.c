#include "gpu.ptx.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void *checked(size_t n, size_t size) {
    void *p=calloc(n?n:1,size);
    if(!p) exit(2);
    return p;
}
static float sample(size_t i, unsigned salt) {
    return ((int)((i*(salt+11)+salt*29)%97)-48)/17.0f;
}
static int verify(vyx_cuda_module *m,unsigned b,unsigned qn,unsigned kn,unsigned d,
                  int mask_mode,int causal,float scale) {
    size_t nq=(size_t)b*qn*d,nkv=(size_t)b*kn*d,nmask=(size_t)b*qn*kn;
    float *q=checked(nq,4),*k=checked(nkv,4),*v=checked(nkv,4),*out=checked(nq+4,4),*first=checked(nq,4);
    double *ref=checked(nq,sizeof(double)),*scores=checked(kn,sizeof(double));
    unsigned char *mask=checked(nmask,1),*nonempty=checked((size_t)b*qn,1);
    for(size_t i=0;i<nq;++i) q[i]=sample(i,3);
    for(size_t i=0;i<nkv;++i){k[i]=sample(i,5);v[i]=sample(i,7);}
    for(size_t r=0;r<(size_t)b*qn;++r) for(unsigned j=0;j<kn;++j)
        mask[r*kn+j]=(r%4!=2 && (r+j*3)%5!=0);
    for(unsigned batch=0;batch<b;++batch) for(unsigned r=0;r<qn;++r){
        size_t row=(size_t)batch*qn+r;
        int count=0; double max=0,sum=0;
        for(unsigned j=0;j<kn;++j){
            if((causal && j>r)||(mask_mode&&!mask[row*kn+j])) {
                scores[j]=-INFINITY; continue;
            }
            double score=0;
            for(unsigned col=0;col<d;++col)
                score+=(double)q[row*d+col]*k[((size_t)batch*kn+j)*d+col];
            score*=(double)scale; scores[j]=score;
            if(!count || score>max) max=score;
            ++count;
        }
        if(!count) continue;
        nonempty[row]=1;
        for(unsigned j=0;j<kn;++j){
            if(isinf(scores[j])) continue;
            double w=exp(scores[j]-max); sum+=w;
            for(unsigned col=0;col<d;++col) ref[row*d+col]+=w*v[((size_t)batch*kn+j)*d+col];
        }
        for(unsigned col=0;col<d;++col) ref[row*d+col]/=sum;
    }
    uint64_t p[5]={0};
    size_t size[5]={(nq+4)*4,nq*4,(nkv?nkv:1)*4,(nkv?nkv:1)*4,(nmask?nmask:1)};
    int status=0;
    for(unsigned i=0;i<5 && !status;++i) status=vyx_cuda_alloc(m,&p[i],size[i]);
    if(!status) status=vyx_cuda_upload(m,p[1],q,size[1]);
    if(!status) status=vyx_cuda_upload(m,p[2],k,size[2]);
    if(!status) status=vyx_cuda_upload(m,p[3],v,size[3]);
    if(!status) status=vyx_cuda_upload(m,p[4],mask,size[4]);
    const vyx_cuda_dim3 grid={b*qn+3,1,1}, block={8,2,2};
    double overall=0; size_t differ=0;
    for(unsigned stage=1;stage<=3 && !status;++stage) {
        for(size_t i=0;i<nq+4;++i) out[i]=-789.0f;
        status=vyx_cuda_upload(m,p[0],out,size[0]);
        if(!status) status=vyx_gpu_launch_attention(m,grid,block,2*8*d*stage*4,p[0]+8,p[1],p[2],p[3],
                                                    mask_mode?p[4]:0,b,qn,kn,d,scale,causal,stage);
        if(!status) status=vyx_cuda_synchronize(m);
        if(!status) status=vyx_cuda_download(m,out,p[0],size[0]);
        if(status) break;
        for(unsigned i=0;i<2;++i) if(out[i]!=-789.0f || out[nq+2+i]!=-789.0f) status=-10;
        double err=0;
        for(size_t i=0;i<nq;++i){
            float x=out[i+2];
            double e=fabs((double)x-ref[i]);
            if(!isfinite(x)||e>2e-4) status=-11;
            if(e>err) err=e;
            if(stage==1) first[i]=x;
            else if(memcmp(&first[i],&x,4)) { ++differ; status=-12; }
            if(!nonempty[i/d] && x!=0) status=-13;
        }
        if(err>overall) overall=err;
        printf("B%u Q%u K%u D%u mask=%d causal=%d scale=%g stages=%u max_abs=%.9g tol=2e-4\n",b,qn,kn,d,mask_mode,causal,scale,stage,err);
    }
    printf("case: outputs=%zu max_abs=%.9g stage_bit_diff=%zu status=%d\n",nq,overall,differ,status);
    for(unsigned i=0;i<5;++i) if(p[i]){int rc=vyx_cuda_free(m,p[i]);if(!status) status=rc;}
    free(q);free(k);free(v);free(out);free(first);free(ref);free(scores);free(mask);free(nonempty);
    return status;
}
static int load(vyx_cuda_module *m,const char *path) {
    if(!path) return vyx_gpu_open(m,0);
    FILE *f;
#ifdef _WIN32
    if(fopen_s(&f,path,"rb")) return -1;
#else
    f=fopen(path,"rb"); if(!f) return -1;
#endif
    fseek(f,0,SEEK_END); long length=ftell(f); fseek(f,0,SEEK_SET);
    if(length<=0){fclose(f);return -1;}
    unsigned char *image=checked((size_t)length+1,1);
    size_t n=fread(image,1,(size_t)length,f); fclose(f);
    int result=n==(size_t)length?vyx_cuda_open(m,0,image):-1;
    free(image);return result;
}
int main(int argc,char **argv){
    vyx_cuda_module m;
    int status=load(&m,argc==2?argv[1]:NULL);
    if(status){fprintf(stderr,"load status=%d\n",status);return 1;}
    const unsigned shapes[][4]={{2,7,21,37},{1,5,1,1},{2,11,19,128},{1,9,8,33},
                                {1,3,0,7},{1,32,43,64}};
    for(unsigned i=0;i<sizeof(shapes)/sizeof(shapes[0])&&!status;++i)
        for(unsigned mode=0;mode<4 && !status;++mode)
            status=verify(&m,shapes[i][0],shapes[i][1],shapes[i][2],shapes[i][3],
                          mode&1,!!(mode&2),i==5?1.75f:0.125f);
    int close=vyx_cuda_close(&m);if(!status)status=close;
    printf("attention hardware oracle status=%d\n",status);
    return status?1:0;
}
