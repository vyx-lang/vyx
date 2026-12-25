/* CUDA ABI/ownership regression with an in-process fake driver. Never load
 * libcuda or invoke a GPU; every observed CUDA call below is a test double. */
#ifdef VYX_CUDA_FAKE_NATIVE
#define rt_cuda_open rt_cuda_open_real
#endif
#include "../../stdlib/cuda/bridge.c"
#ifdef VYX_CUDA_FAKE_NATIVE
#undef rt_cuda_open
#endif
#include <assert.h>
#include <stdio.h>
#ifdef _WIN32
#define FAKE_CC WINAPI
#else
#define FAKE_CC
#endif
static int context_token, module_token, function_token, stream_token, event_token, graph_token, exec_token;
static int pushes, pops, depth, launches, syncs, destroyed, capture, fail_push, param_fail, last_stream, queries;
#ifdef VYX_CUDA_FAKE_NATIVE
static size_t expected_count = 2;
#else
static size_t expected_count = 3;
#endif
static int FAKE_CC push(void *p) { assert(p == &context_token); if (fail_push) return 201; ++pushes; ++depth; return 0; }
static int FAKE_CC pop(void **p) { assert(depth == 1); *p = &context_token; ++pops; --depth; return 0; }
static int FAKE_CC load(void **p, const void *image) { assert(depth && image); *p = &module_token; return 0; }
static int FAKE_CC unload(void *p) { assert(depth && p == &module_token); ++destroyed; return 0; }
static int FAKE_CC function(void **out, void *m, const char *symbol) { assert(depth && m == &module_token);
#ifdef VYX_CUDA_FAKE_NATIVE
    if (strcmp(symbol,"foo")) return 500;
#else
    if (strcmp(symbol,"entry")) return 500;
#endif
    *out = &function_token; return 0; }
static int FAKE_CC param(void *f, size_t i, size_t *offset, size_t *width) {
    assert(depth && f == &function_token); ++queries;
    const size_t offsets[] = {0,8,12,16}; const size_t widths[] = {8,4,2,8};
    if (i >= expected_count) return 1;
    *offset = offsets[i]; *width = widths[i]; if (param_fail) ++*offset;
    return 0;
}
static int FAKE_CC launch(void *f,unsigned gx,unsigned gy,unsigned gz,unsigned bx,unsigned by,unsigned bz,unsigned shared,void *stream,void **args,void **extra) {
#ifdef VYX_CUDA_FAKE_NATIVE
    assert(depth && f == &function_token && gx == 1 && gy == 1 && gz == 1 && bx == 128 && by == 1 && bz == 1 && shared == 0 && !extra);
    assert(*(uint64_t *)args[0] != 0 && *(uint32_t *)args[1] == 128);
#else
    assert(depth && f == &function_token && gx == 2 && gy == 1 && gz == 1 && bx == 128 && by == 1 && bz == 1 && shared == 256 && !extra);
    assert(*(uint64_t *)args[0] == 0x123456789abcdef0ull);
    assert(*(uint32_t *)args[1] == 0xfffffff0u);
    assert(*(uint16_t *)args[2] == 0x1234u);
#endif
    assert(!stream || stream == &stream_token); last_stream = stream != NULL;
    ++launches; return 0;
}
static int FAKE_CC allocate(uint64_t *p, size_t n) { assert(depth); *p = (uint64_t)(uintptr_t)malloc(n); return *p ? 0 : 2; }
static int FAKE_CC free_device(uint64_t p) { assert(depth); free((void *)(uintptr_t)p); ++destroyed; return 0; }
static int FAKE_CC upload(uint64_t dst,const void *src,size_t n) { assert(depth); memcpy((void *)(uintptr_t)dst,src,n); return 0; }
static int FAKE_CC download(void *dst,uint64_t src,size_t n) { assert(depth); memcpy(dst,(void *)(uintptr_t)src,n); return 0; }
static int FAKE_CC copy_device(uint64_t dst,uint64_t src,size_t n) { assert(depth); memcpy((void *)(uintptr_t)dst,(void *)(uintptr_t)src,n); return 0; }
static int FAKE_CC fill(uint64_t dst,unsigned char byte,size_t n) { assert(depth); memset((void *)(uintptr_t)dst,byte,n); return 0; }
static int FAKE_CC sync(void) { assert(depth); ++syncs; return 0; }
static int FAKE_CC stream_create(void **p,unsigned flags) { assert(depth && flags == 1); *p = &stream_token; return 0; }
static int FAKE_CC stream_destroy(void *p) { assert(depth && p == &stream_token); ++destroyed; return 0; }
static int FAKE_CC stream_sync(void *p) { assert(depth && p == &stream_token); ++syncs; return 0; }
static int FAKE_CC stream_query(void *p) { assert(depth && p == &stream_token); return VYX_CUDA_NOT_READY; }
static int FAKE_CC event_create(void **p,unsigned flags) { assert(depth && flags == 0); *p = &event_token; return 0; }
static int FAKE_CC event_destroy(void *p) { assert(depth && p == &event_token); ++destroyed; return 0; }
static int FAKE_CC event_record(void *e,void *s) { assert(depth && e == &event_token && s == &stream_token); return 0; }
static int FAKE_CC event_query(void *e) { assert(depth && e == &event_token); return 0; }
static int FAKE_CC event_sync(void *e) { assert(depth && e == &event_token); ++syncs; return 0; }
static int FAKE_CC event_elapsed(float *ms,void *a,void *b) { assert(depth && a == &event_token && b == &event_token); *ms = 7.5f; return 0; }
static int FAKE_CC stream_wait(void *s,void *e,unsigned flags) { assert(depth && s == &stream_token && e == &event_token && flags == 0); return 0; }
static int FAKE_CC host_alloc(void **p,size_t n,unsigned flags) { assert(depth && flags == 0); *p = malloc(n); if (*p) memset(*p,0xaa,n); return *p ? 0 : 2; }
static int FAKE_CC host_free(void *p) { assert(depth); free(p); ++destroyed; return 0; }
static int FAKE_CC upload_async(uint64_t dst,const void *src,size_t n,void *s) { assert(s == &stream_token); return upload(dst,src,n); }
static int FAKE_CC download_async(void *dst,uint64_t src,size_t n,void *s) { assert(s == &stream_token); return download(dst,src,n); }
static int FAKE_CC copy_async(uint64_t dst,uint64_t src,size_t n,void *s) { assert(s == &stream_token); return copy_device(dst,src,n); }
static int FAKE_CC capture_begin(void *s,int mode) { assert(depth && s == &stream_token && mode==1 && !capture); capture=1; return 0; }
static int FAKE_CC capture_end(void *s,void **g) { assert(depth && s == &stream_token && capture); capture=0; *g=&graph_token; return 0; }
static int FAKE_CC graph_destroy(void *g) { assert(depth && g == &graph_token); ++destroyed; return 0; }
static int FAKE_CC graph_instantiate(void **e,void *g,unsigned long long flags) { assert(depth && g == &graph_token && !flags); *e=&exec_token; return 0; }
static int FAKE_CC graph_instantiate_v2(void **e,void *g,void **node,char *log,size_t size) { assert(!node && !log && !size); return graph_instantiate(e,g,0); }
static int FAKE_CC graph_destroy_exec(void *e) { assert(depth && e == &exec_token); ++destroyed; return 0; }
static int FAKE_CC graph_launch(void *e,void *s) { assert(depth && e == &exec_token && s == &stream_token); ++launches; return 0; }
static int FAKE_CC version(int *v) { *v=13000; return 0; }
static int FAKE_CC attribute(int *v,int a,int d) { assert(d==3); switch(a) { case 75:*v=12;break; case 76:*v=0;break; case 16:*v=84;break; case 1:*v=1024;break; case 10:*v=32;break; case 8:*v=49152;break; default:return 1; } return 0; }
static int FAKE_CC name(char *p,int n,int d) { assert(n==256 && d==3); memcpy(p,"FAKE CUDA (not a GPU)",sizeof("FAKE CUDA (not a GPU)")); return 0; }
static int FAKE_CC memory(size_t *n,int d) { assert(d==3); *n=12345678; return 0; }
static int FAKE_CC release(int d) { assert(d==3 && !depth); ++destroyed; return 0; }

static vyx_cuda_module fake_device(void) {
    vyx_cuda_module m = {0};
    m.context=&context_token; m.device=3; m.push=push; m.pop=pop;
    m.load=load; m.unload=unload; m.function=function; m.param_info=param; m.launch=launch;
    m.alloc=allocate; m.free_device=free_device; m.htod=upload; m.dtoh=download; m.dtod=copy_device; m.memset8=fill; m.sync=sync;
    m.stream_create=stream_create; m.stream_destroy=stream_destroy; m.stream_sync=stream_sync; m.stream_query=stream_query; m.stream_wait_event=stream_wait;
    m.event_create=event_create; m.event_destroy=event_destroy; m.event_record=event_record; m.event_query=event_query; m.event_sync=event_sync; m.event_elapsed=event_elapsed;
    m.host_alloc=host_alloc; m.host_free=host_free; m.htod_async=upload_async; m.dtoh_async=download_async; m.dtod_async=copy_async;
    m.capture_begin=capture_begin; m.capture_end=capture_end; m.graph_destroy=graph_destroy; m.graph_instantiate=graph_instantiate; m.graph_exec_destroy=graph_destroy_exec; m.graph_launch=graph_launch;
    m.driver_version=version; m.device_attribute=attribute; m.device_name=name; m.device_total_mem=memory; m.release=release;
    return m;
}
#ifdef VYX_CUDA_FAKE_NATIVE
/* Inject at rt_cuda_open only. The Vyx package and all subsequent C bridge
 * calls are the real implementation; the CUDA driver itself is the fake. */
int rt_cuda_open(void **out, int ordinal) {
    if (!out || ordinal != 0) return VYX_CUDA_INVALID;
    vyx_cuda_module *m=malloc(sizeof(*m));
    if (!m) return VYX_CUDA_NO_MEMORY;
    *m=fake_device(); *out=m; return 0;
}
int rt_cuda_fake_verified(void) {
    return (!depth && pushes == pops && launches == 4 && syncs == 3 && destroyed == 11 && queries == 9) ? 42 : 1;
}
#else
int main(void) {
    vyx_cuda_module m = fake_device();
    assert(vyx_cuda_features(&m)==127u);
    vyx_cuda_device_info info;
    assert(!vyx_cuda_get_device_info(&m,&info) && info.major==12 && info.driver_version==13000 && info.warp_size==32 && info.total_memory==12345678 && strstr(info.name,"FAKE"));
    void *invalid_device = &context_token;
    assert(rt_cuda_open(&invalid_device,-1)==VYX_CUDA_INVALID); /* no driver loaded */
    void *image=NULL;
    assert(!vyx_cuda_load_image(&m,&image,".version 8.7") && image==&module_token);
    uint64_t a=0,b=0; unsigned host[2]={17,42}, out[2]={0};
    assert(!vyx_cuda_alloc(&m,&a,sizeof(host)) && !vyx_cuda_alloc(&m,&b,sizeof(host)));
    assert(!vyx_cuda_upload(&m,a,host,sizeof(host)) && !vyx_cuda_copy_device(&m,b,a,sizeof(host)) && !vyx_cuda_download(&m,out,b,sizeof(out)) && out[1]==42);
    assert(!vyx_cuda_fill_bytes(&m,b,0,sizeof(host)) && !vyx_cuda_download(&m,out,b,sizeof(out)) && out[1]==0);
    void *stream=NULL,*event=NULL,*pinned=NULL;
    assert(!vyx_cuda_stream_create(&m,&stream,1) && stream==&stream_token);
    assert(!vyx_cuda_event_create(&m,&event,0) && event==&event_token);
    assert(!rt_cuda_pinned_alloc(&m,&pinned,sizeof(host))); /* initialized, unlike driver's raw allocation */
    assert(((unsigned *)pinned)[0]==0); memcpy(pinned,host,sizeof(host));
    assert(!vyx_cuda_upload_async(&m,a,pinned,sizeof(host),stream) && !vyx_cuda_copy_device_async(&m,b,a,sizeof(host),stream));
    assert(!vyx_cuda_download_async(&m,pinned,b,sizeof(host),stream) && ((unsigned *)pinned)[1]==42);
    assert(vyx_cuda_stream_query(&m,stream)==600 && !vyx_cuda_event_record(&m,event,stream) && !vyx_cuda_event_query(&m,event));
    assert(!vyx_cuda_stream_wait_event(&m,stream,event));
    uint64_t bits[]={0x123456789abcdef0ull,0xfffffff0u,0x1234u}; size_t sizes[]={8,4,2};
    assert(!rt_cuda_launch_checked(&m,image,"entry",2,1,1,128,1,1,256,stream,3,bits,sizes) && launches==1 && last_stream && queries==4);
    assert(rt_cuda_launch_checked(&m,image,"entry",2,1,1,128,1,1,256,stream,2,bits,sizes)==VYX_CUDA_LAYOUT && launches==1);
    expected_count=2; assert(rt_cuda_launch_checked(&m,image,"entry",2,1,1,128,1,1,256,stream,3,bits,sizes)==VYX_CUDA_LAYOUT && launches==1); expected_count=3;
    param_fail=1; assert(rt_cuda_launch_checked(&m,image,"entry",2,1,1,128,1,1,256,stream,3,bits,sizes)==VYX_CUDA_LAYOUT && launches==1); param_fail=0;
    assert(rt_cuda_launch_checked(&m,image,"entry",0,1,1,128,1,1,256,stream,3,bits,sizes)==VYX_CUDA_INVALID);
    m.param_info=NULL; assert(rt_cuda_launch_checked(&m,image,"entry",2,1,1,128,1,1,256,stream,3,bits,sizes)==VYX_CUDA_UNSUPPORTED); m.param_info=param;
    m.module=image;
    assert(vyx_cuda_load_image(&m,&m.module,".version 8.7")==VYX_CUDA_INVALID);
    vyx_cuda_param params[]={{0,8,8},{8,4,4},{12,2,2}};
    vyx_cuda_kernel kernel={"entry",3,params};
    uint32_t v32=0xfffffff0u; uint16_t v16=0x1234u; void *args[]={&bits[0],&v32,&v16}; vyx_cuda_dim3 grid={2,1,1},block={128,1,1};
    assert(!vyx_cuda_launch(&m,&kernel,grid,block,256,args) && !last_stream && launches==2);
    assert(!vyx_cuda_launch_stream(&m,&kernel,grid,block,256,stream,args) && last_stream && launches==3);
    void *graph=NULL,*execution=NULL;
    assert(!vyx_cuda_capture_begin(&m,stream,1) && !vyx_cuda_capture_end(&m,stream,&graph));
    assert(!vyx_cuda_graph_instantiate(&m,graph,&execution,0) && execution==&exec_token);
    assert(!vyx_cuda_graph_launch(&m,execution,stream) && launches==4 && syncs==0);
    assert(!vyx_cuda_graph_exec_destroy(&m,execution));
    m.graph_instantiate=NULL; m.graph_instantiate_v2=graph_instantiate_v2;
    assert(vyx_cuda_graph_instantiate(&m,graph,&execution,1)==VYX_CUDA_UNSUPPORTED);
    assert(!vyx_cuda_graph_instantiate(&m,graph,&execution,0));
    assert(!vyx_cuda_graph_exec_destroy(&m,execution) && !vyx_cuda_graph_destroy(&m,graph));
    assert(!vyx_cuda_stream_synchronize(&m,stream) && !vyx_cuda_event_synchronize(&m,event) && !vyx_cuda_synchronize(&m) && syncs==3);
    float ms=0; assert(!vyx_cuda_event_elapsed_ms(&m,&ms,event,event) && ms==7.5f);
    fail_push=1; assert(vyx_cuda_stream_query(&m,stream)==201 && depth==0); fail_push=0;
    m.event_query=NULL; assert(vyx_cuda_event_query(&m,event)==VYX_CUDA_UNSUPPORTED && !(vyx_cuda_features(&m)&VYX_CUDA_EVENTS));
    assert(!vyx_cuda_event_destroy(&m,event) && !vyx_cuda_stream_destroy(&m,stream) && !vyx_cuda_pinned_free(&m,pinned));
    assert(!vyx_cuda_free(&m,a) && !vyx_cuda_free(&m,b));
    assert(!vyx_cuda_unload_image(&m,image) && m.module==NULL);
    assert(!vyx_cuda_close(&m) && !m.context && depth==0 && pushes==pops && destroyed==10);
    puts("CUDA host ABI passed on injected fake driver; no GPU or driver was accessed");
    return 0;
}
#endif
