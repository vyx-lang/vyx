#include "gpu.ptx.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void *checked(size_t n,size_t size){void *p=calloc(n?n:1,size);if(!p)exit(2);return p;}
static float sample(size_t i,unsigned salt){return ((int)((i*(salt+11)+salt*29)%97)-48)/17.0f;}
/* Independent round-to-nearest ties-even, FP16 normal/subnormal. */
static double half_round(double x){
    double a=fabs(x);
    if(a==0) return x;
    int exponent=ilogb(a)-10;
    if(exponent<-24) exponent=-24;
    double n=ldexp(a,-exponent),lo=floor(n),frac=n-lo;
    if(frac>0.5 || (frac==0.5 && fmod(lo,2.0)==1.0)) lo+=1;
    return copysign(ldexp(lo,exponent),x);
}
static int valid(const unsigned char *mask,int mask_mode,int causal,size_t row,unsigned r,unsigned k,unsigned kn){
    return !(causal && k>r) && !(mask_mode && mask[row*kn+k]==0);
}
/* Compute the exact algorithmic reference (quantized Q/K/V and each tile's
 * unnormalized P in FP16; denominator/max and result FP32 on device).
 * Also compute ideal unquantized FP64 attention to report precision loss. */
static void reference(double *ref,double *ideal,unsigned char *nonempty,
                      const float *q,const float *k,const float *v,const unsigned char *mask,
                      unsigned b,unsigned qn,unsigned kn,unsigned d,int mask_mode,int causal,float scale) {
    for(unsigned batch=0;batch<b;++batch) for(unsigned r=0;r<qn;++r){
        size_t row=(size_t)batch*qn+r;
        double running=0,denom=0,imax=0,idenom=0;
        int started=0,istarted=0;
        for(unsigned first=0;first<kn;first+=16){
            double score[16],score_ideal[16],tmax=0,itmax=0;
            unsigned count=0;
            for(unsigned j=0;j<16 && first+j<kn;++j) {
                unsigned key=first+j;
                if(!valid(mask,mask_mode,causal,row,r,key,kn)) continue;
                size_t ki=((size_t)batch*kn+key)*d;
                double dot=0,idot=0;
                for(unsigned col=0;col<d;++col) {
                    double x=q[row*d+col],y=k[ki+col];
                    dot+=half_round(x)*half_round(y); idot+=x*y;
                }
                score[j]=dot*scale;score_ideal[j]=idot*scale;
                if(!count||score[j]>tmax)tmax=score[j];
                if(!count||score_ideal[j]>itmax)itmax=score_ideal[j];
                ++count;
            }
            if(!count)continue;
            double next=started?fmax(running,tmax):tmax;
            double inext=istarted?fmax(imax,itmax):itmax;
            double alpha=started?exp(running-next):0,ialpha=istarted?exp(imax-inext):0;
            denom*=alpha;idenom*=ialpha;
            for(unsigned col=0;col<d;++col){ref[row*d+col]*=alpha;ideal[row*d+col]*=ialpha;}
            for(unsigned j=0;j<16 && first+j<kn;++j){
                unsigned key=first+j;
                if(!valid(mask,mask_mode,causal,row,r,key,kn))continue;
                size_t ki=((size_t)batch*kn+key)*d;
                double p=exp(score[j]-next),ip=exp(score_ideal[j]-inext);
                denom+=p;idenom+=ip;
                double hp=half_round((float)p);
                for(unsigned col=0;col<d;++col){
                    ref[row*d+col]+=hp*half_round(v[ki+col]);
                    ideal[row*d+col]+=ip*v[ki+col];
                }
            }
            running=next;imax=inext;started=istarted=1;
        }
        if(started){
            nonempty[row]=1;
            for(unsigned col=0;col<d;++col){ref[row*d+col]/=denom;ideal[row*d+col]/=idenom;}
        }
    }
}
static int verify(vyx_cuda_module *m,unsigned b,unsigned qn,unsigned kn,unsigned d,int mask_mode,int causal,float scale){
    size_t nq=(size_t)b*qn*d,nkv=(size_t)b*kn*d,nmask=(size_t)b*qn*kn;
    float *q=checked(nq,4),*k=checked(nkv,4),*v=checked(nkv,4),*out=checked(nq+4,4),*first_result=checked(nq,4);
    double *ref=checked(nq,sizeof(double)),*ideal=checked(nq,sizeof(double));
    unsigned char *mask=checked(nmask,1),*nonempty=checked((size_t)b*qn,1);
    for(size_t i=0;i<nq;++i)q[i]=sample(i,3);
    for(size_t i=0;i<nkv;++i){k[i]=sample(i,5);v[i]=sample(i,7);}
    for(size_t r=0;r<(size_t)b*qn;++r)for(unsigned j=0;j<kn;++j)
        mask[r*kn+j]=(r%4!=2 && (r+j*3)%5!=0);
    reference(ref,ideal,nonempty,q,k,v,mask,b,qn,kn,d,mask_mode,causal,scale);
    uint64_t p[5]={0};size_t size[5]={(nq+4)*4,nq*4,(nkv?nkv:1)*4,(nkv?nkv:1)*4,(nmask?nmask:1)};
    int status=0;
    for(unsigned i=0;i<5 && !status;++i)status=vyx_cuda_alloc(m,&p[i],size[i]);
    if(!status)status=vyx_cuda_upload(m,p[1],q,size[1]);
    if(!status)status=vyx_cuda_upload(m,p[2],k,size[2]);
    if(!status)status=vyx_cuda_upload(m,p[3],v,size[3]);
    if(!status)status=vyx_cuda_upload(m,p[4],mask,size[4]);
    vyx_cuda_dim3 grid={b*((qn+15)/16)+3,1,1},block={8,2,2};
    double err=0,loss=0;unsigned executed=0,rejected=0;size_t bit_diff=0;
    for(unsigned stage=0;stage<=4 && !status;++stage){
        unsigned shared=stage==0?1024:((d<16?1024:0)+2*16*d*stage*4);
        int reject=stage>3 || shared>49152;
        for(size_t i=0;i<nq+4;++i)out[i]=-789.0f;
        status=vyx_cuda_upload(m,p[0],out,size[0]);
        if(!status){
            if(stage==0)status=vyx_gpu_launch_attention_tc(m,grid,block,1024,p[0]+8,p[1],p[2],p[3],
                                                            mask_mode?p[4]:0,b,qn,kn,d,scale,causal);
            else status=vyx_gpu_launch_attention_tc_staged(m,grid,block,reject?1024:shared,p[0]+8,p[1],p[2],p[3],
                                                           mask_mode?p[4]:0,b,qn,kn,d,scale,causal,stage);
        }
        if(!status)status=vyx_cuda_synchronize(m);
        if(!status)status=vyx_cuda_download(m,out,p[0],size[0]);
        if(status)break;
        if(reject){
            for(size_t i=0;i<nq+4;++i)if(out[i]!=-789.0f)status=-14;
            ++rejected;
            printf("TC stage=%u shared=%u invalid stage/shared request, reject status=%d\n",stage,shared,status);
            continue;
        }
        ++executed;
        for(unsigned i=0;i<2;++i)if(out[i]!=-789.0f||out[nq+2+i]!=-789.0f)status=-10;
        for(size_t i=0;i<nq;++i){
            double x=out[i+2],e=fabs(x-ref[i]),l=fabs(x-ideal[i]);
            if(!isfinite(x)||e>5e-4)status=-11;
            if(!nonempty[i/d]&&x!=0)status=-13;
            if(stage==0)first_result[i]=out[i+2];
            else if(memcmp(&first_result[i],&out[i+2],4)){++bit_diff;status=-12;}
            if(e>err)err=e;
            if(l>loss)loss=l;
        }
        printf("TC stage=%u shared=%u status=%d\n",stage,shared,status);
    }
    printf("TC B%u Q%u K%u D%u mask=%d causal=%d scale=%g outputs=%zu max_abs=%.9g tolerance=5e-4 loss_vs_unquantized=%.9g executed=%u capacity_rejected=%u bit_diff=%zu status=%d\n",
           b,qn,kn,d,mask_mode,causal,scale,nq,err,loss,executed,rejected,bit_diff,status);
    for(unsigned i=0;i<5;++i)if(p[i]){int rc=vyx_cuda_free(m,p[i]);if(!status)status=rc;}
    free(q);free(k);free(v);free(out);free(first_result);free(ref);free(ideal);free(mask);free(nonempty);
    return status;
}
static int load(vyx_cuda_module *m,const char *path){
    if(!path)return vyx_gpu_open(m,0);
    FILE *f;
#ifdef _WIN32
    if(fopen_s(&f,path,"rb"))return -1;
#else
    f=fopen(path,"rb");if(!f)return -1;
#endif
    fseek(f,0,SEEK_END);long length=ftell(f);fseek(f,0,SEEK_SET);
    if(length<=0){fclose(f);return -1;}
    unsigned char *image=checked((size_t)length+1,1);
    size_t n=fread(image,1,(size_t)length,f);fclose(f);
    int result=n==(size_t)length?vyx_cuda_open(m,0,image):-1;
    free(image);return result;
}
int main(int argc,char **argv){
    vyx_cuda_module m;int status=load(&m,argc==2?argv[1]:NULL);
    if(status){fprintf(stderr,"load status=%d\n",status);return 1;}
    const unsigned shapes[][4]={{2,17,19,37},{1,5,1,1},{2,19,33,128},{1,16,16,33},
                                {1,3,0,7},{1,32,43,64},{1,9,33,125},{1,17,17,126}};
    for(unsigned i=0;i<sizeof(shapes)/sizeof(shapes[0])&&!status;++i)
        for(unsigned mode=0;mode<4&&!status;++mode)
            status=verify(&m,shapes[i][0],shapes[i][1],shapes[i][2],shapes[i][3],
                          mode&1,!!(mode&2),i==5?1.75f:0.125f);
    int close=vyx_cuda_close(&m);if(!status)status=close;
    printf("tensor attention hardware oracle status=%d\n",status);
    return status?1:0;
}
