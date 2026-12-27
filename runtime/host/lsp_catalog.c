/* Persistent language-service symbol catalog. Declaration/import rows originate
   from the actual Vyx compiler AST, not a second parser. Immutable per-file
   shards and an atomically published manifest support independent readers. */
#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#define _XOPEN_SOURCE 700
/* Darwin hides O_NOFOLLOW and flock in strict C/POSIX mode. The cache
   requires these real no-follow/locking APIs, not insecure fallbacks. */
#if defined(__APPLE__)
#define _DARWIN_C_SOURCE
#endif
#endif
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <limits.h>
#include <errno.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wchar.h>
#include <aclapi.h>
#include <sddl.h>
#else
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/mman.h>
#include <fcntl.h>
#include <unistd.h>
#endif
#define SCHEMA 2u
#define BLOOM 1024u
#define KINDS 27u
#define MF "catalog.v1"
#define MH "VYXCAT02"
#define SH "VYXSHD02"
#define HINIT UINT64_C(14695981039346656037)
#define HPRIME UINT64_C(1099511628211)
typedef struct { uint8_t *p; size_t n; } Str;
typedef struct { uint8_t *p; size_t n,c; int bad; } Buf;
typedef struct { const uint8_t *p; size_t n,i; int bad; } Rd;
typedef struct {
    Str path,module,imports;
    uint64_t ph,source,sum,bytes,rows,kinds[KINDS];
    uint8_t bloom[BLOOM],*data;
    int seen,verified;
} File;
typedef struct {
    Str path; File *files; size_t n,cap,*map,mcap;
    int persistent,status,dirty,bad;
#ifdef _WIN32
    wchar_t *dir;
#else
    int dirfd;
#endif
} Catalog;
typedef struct { const uint8_t *p; size_t n;
#ifdef _WIN32
    HANDLE fd,map;
#else
    int fd;
#endif
} Map;
static uint64_t hash_more(uint64_t h,const uint8_t *p,size_t n){for(size_t i=0;i<n;++i){h^=p[i];h*=HPRIME;}return h;}
static uint64_t hash(const uint8_t *p,size_t n){return hash_more(HINIT,p,n);}
static uint8_t fold(uint8_t c){return c>='A'&&c<='Z'?(uint8_t)(c+32):c;}
static uint8_t path_byte(uint8_t c){
#ifdef _WIN32
    return c=='\\'?'/':fold(c);
#else
    return c;
#endif
}
static uint64_t path_hash(const uint8_t *p,size_t n){uint64_t h=HINIT;for(size_t i=0;i<n;++i){h^=path_byte(p[i]);h*=HPRIME;}return h;}
static int eq(Str s,const uint8_t *p,size_t n){return s.n==n&&(!n||memcmp(s.p,p,n)==0);}
static int peq(Str s,const uint8_t *p,size_t n){if(s.n!=n)return 0;for(size_t i=0;i<n;++i)if(path_byte(s.p[i])!=path_byte(p[i]))return 0;return 1;}
static int valid(const uint8_t *p,size_t n,int empty){
    if((!p&&n)||(!n&&!empty))return 0;
    for(size_t i=0;i<n;){
        uint8_t c=p[i++];if(c<32||c==127)return 0;if(c<128)continue;
        size_t k=c>=194&&c<=223?1:c>=224&&c<=239?2:c>=240&&c<=244?3:0;
        if(!k||k>n-i)return 0;uint8_t d=p[i];
        if((c==224&&d<160)||(c==237&&d>=160)||(c==240&&d<144)||(c==244&&d>=144))return 0;
        for(size_t j=0;j<k;++j)if((p[i++]&192)!=128)return 0;
    }return 1;
}
static int dupstr(Str *s,const uint8_t *p,size_t n){s->p=NULL;s->n=0;if(!n)return 1;if(n==SIZE_MAX)return 0;s->p=malloc(n+1);if(!s->p)return 0;memcpy(s->p,p,n);s->p[n]=0;s->n=n;return 1;}
static void dropstr(Str *s){free(s->p);s->p=NULL;s->n=0;}
static int reserve(Buf *b,size_t n){
    if(b->bad||n>SIZE_MAX-b->n){b->bad=1;return 0;}size_t need=b->n+n;if(need<=b->c)return 1;
    size_t c=b->c?b->c:256;while(c<need){if(c>SIZE_MAX/2){c=need;break;}c*=2;}uint8_t *p=realloc(b->p,c);
    if(!p){b->bad=1;return 0;}b->p=p;b->c=c;return 1;
}
static void put(Buf *b,const void *p,size_t n){if(reserve(b,n)){if(n)memcpy(b->p+b->n,p,n);b->n+=n;}}
static void u32(Buf *b,uint32_t v){uint8_t p[4];for(unsigned i=0;i<4;++i)p[i]=(uint8_t)(v>>(8*i));put(b,p,4);}
static void u64(Buf *b,uint64_t v){uint8_t p[8];for(unsigned i=0;i<8;++i)p[i]=(uint8_t)(v>>(8*i));put(b,p,8);}
static void str(Buf *b,const uint8_t *p,size_t n){if(n>UINT32_MAX)b->bad=1;else{u32(b,(uint32_t)n);put(b,p,n);}}
static const uint8_t *take(Rd *r,size_t n){if(r->bad||n>r->n-r->i){r->bad=1;return NULL;}const uint8_t *p=r->p+r->i;r->i+=n;return p;}
static uint32_t r32(Rd *r){const uint8_t *p=take(r,4);uint32_t v=0;if(p)for(unsigned i=0;i<4;++i)v|=(uint32_t)p[i]<<(8*i);return v;}
static uint64_t r64(Rd *r){const uint8_t *p=take(r,8);uint64_t v=0;if(p)for(unsigned i=0;i<8;++i)v|=(uint64_t)p[i]<<(8*i);return v;}
static Str rstr(Rd *r){size_t n=r32(r);const uint8_t *p=take(r,n);Str s={(uint8_t*)p,p?n:0};return s;}
static int done(Rd *r){return !r->bad&&r->i==r->n;}
static void *outbuf(Buf *b,int32_t *n){if(!n||b->bad||b->n>INT32_MAX){if(n)*n=0;free(b->p);return NULL;}*n=(int32_t)b->n;return b->p;}
static void count32(Buf *b,uint32_t n){if(b->n>=4)for(unsigned i=0;i<4;++i)b->p[i]=(uint8_t)(n>>(8*i));}
static void freefile(File *f){dropstr(&f->path);dropstr(&f->module);dropstr(&f->imports);free(f->data);memset(f,0,sizeof(*f));}
static void freefiles(Catalog *c){for(size_t i=0;i<c->n;++i)freefile(&c->files[i]);free(c->files);free(c->map);c->files=NULL;c->map=NULL;c->n=c->cap=c->mcap=0;}

static int allocfiles(Catalog *c,size_t n){
    if(n<=c->cap)return 1;if(n>SIZE_MAX/sizeof(File))return 0;
    size_t cap=c->cap?c->cap:16;while(cap<n){if(cap>SIZE_MAX/2){cap=n;break;}cap*=2;}
    if(cap>SIZE_MAX/sizeof(File))cap=n;File *p=realloc(c->files,cap*sizeof(File));if(!p)return 0;c->files=p;c->cap=cap;return 1;
}
static int rebuild(Catalog *c,size_t want){
    if(want>SIZE_MAX/2)return 0;size_t cap=16;
    while(cap<want*2){if(cap>SIZE_MAX/2)return 0;cap*=2;}
    if(cap>SIZE_MAX/sizeof(size_t))return 0;size_t *map=calloc(cap,sizeof(size_t));if(!map)return 0;
    for(size_t i=0;i<c->n;++i){File *f=&c->files[i];size_t k=(size_t)f->ph&(cap-1);
        while(map[k]){if(peq(c->files[map[k]-1].path,f->path.p,f->path.n)){free(map);return 0;}k=(k+1)&(cap-1);}map[k]=i+1;}
    free(c->map);c->map=map;c->mcap=cap;return 1;
}
static size_t locate(Catalog *c,const uint8_t *p,size_t n,uint64_t h){
    if(!c->mcap)return SIZE_MAX;size_t i=(size_t)h&(c->mcap-1);
    while(c->map[i]){size_t j=c->map[i]-1;File *f=&c->files[j];if(f->ph==h&&peq(f->path,p,n))return j;i=(i+1)&(c->mcap-1);}return SIZE_MAX;
}
static int addmap(Catalog *c,size_t i){
    if(c->n>=c->mcap/2)return rebuild(c,c->n+1);size_t k=(size_t)c->files[i].ph&(c->mcap-1);
    while(c->map[k])k=(k+1)&(c->mcap-1);c->map[k]=i+1;return 1;
}
static int filecmp(const void *aa,const void *bb){
    const File *a=aa,*b=bb;size_t n=a->path.n<b->path.n?a->path.n:b->path.n;
    for(size_t i=0;i<n;++i){uint8_t x=path_byte(a->path.p[i]),y=path_byte(b->path.p[i]);if(x!=y)return x<y?-1:1;}
    return a->path.n<b->path.n?-1:a->path.n>b->path.n?1:0;
}
static void bits(uint8_t a,uint8_t b,uint8_t c,size_t *x,size_t *y){
    uint32_t v=(uint32_t)fold(a)*UINT32_C(73856093)^(uint32_t)fold(b)*UINT32_C(19349663)^(uint32_t)fold(c)*UINT32_C(83492791);
    *x=v%(BLOOM*8u);v^=v>>16;v*=UINT32_C(0x7feb352d);v^=v>>15;*y=v%(BLOOM*8u);
}
static void bloom_add(uint8_t *b,const uint8_t *p,size_t n){
    for(size_t i=2;i<n;++i){size_t x,y;bits(p[i-2],p[i-1],p[i],&x,&y);b[x>>3]|=(uint8_t)(1u<<(x&7));b[y>>3]|=(uint8_t)(1u<<(y&7));}
}
static int bloom_maybe(const uint8_t *b,const uint8_t *p,size_t n){
    for(size_t i=2;i<n;++i){size_t x,y;bits(p[i-2],p[i-1],p[i],&x,&y);if(!(b[x>>3]&(1u<<(x&7)))||!(b[y>>3]&(1u<<(y&7))))return 0;}return 1;
}
static int packed_strings(const uint8_t *p,size_t n,uint32_t *count){
    if(!n){*count=0;return 1;}if(!p)return 0;Rd r={p,n,0,0};uint32_t c=0;
    while(r.i<r.n&&!r.bad){Str s=rstr(&r);if(!valid(s.p,s.n,0)||c==UINT32_MAX)return 0;++c;}*count=c;return done(&r);
}
static int analyze(const uint8_t *p,size_t n,File *f){
    memset(f->kinds,0,sizeof(f->kinds));memset(f->bloom,0,sizeof(f->bloom));f->rows=0;if(!n)return 1;
    Rd r={p,n,0,0};
    while(r.i<r.n&&!r.bad){
        Str name=rstr(&r);uint32_t kind=r32(&r),line=r32(&r),col=r32(&r),el=r32(&r),ec=r32(&r);
        if(!valid(name.p,name.n,0)||!kind||kind>=KINDS||line>INT32_MAX||col>INT32_MAX||el>INT32_MAX||ec>INT32_MAX||el<line||(el==line&&ec<col)||r.bad)return 0;
        ++f->rows;++f->kinds[kind];bloom_add(f->bloom,name.p,name.n);
    }return done(&r);
}
static void shard_name(const File *f,char *out,size_t n){
    (void)snprintf(out,n,"v2_%016llx_%016llx_%016llx.shard",(unsigned long long)f->ph,(unsigned long long)f->source,(unsigned long long)f->sum);
}
#ifdef _WIN32
static wchar_t *wide(const uint8_t *p,size_t n){
    if(!p||!n||n>INT_MAX)return NULL;int k=MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,(const char*)p,(int)n,NULL,0);if(k<=0)return NULL;
    wchar_t *w=malloc(((size_t)k+1)*sizeof(wchar_t));if(!w)return NULL;
    if(MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,(const char*)p,(int)n,w,k)!=k){free(w);return NULL;}w[k]=0;return w;
}
static int fromwide(Str *s,const wchar_t *w){
    int n=WideCharToMultiByte(CP_UTF8,WC_ERR_INVALID_CHARS,w,-1,NULL,0,NULL,NULL);if(n<=0)return 0;
    s->p=malloc((size_t)n);if(!s->p)return 0;if(WideCharToMultiByte(CP_UTF8,WC_ERR_INVALID_CHARS,w,-1,(char*)s->p,n,NULL,NULL)!=n){dropstr(s);return 0;}s->n=(size_t)n-1;return 1;
}
static wchar_t *joinw(const wchar_t *d,const char *name){
    size_t n=wcslen(d),m=strlen(name);if(n>SIZE_MAX/sizeof(wchar_t)-m-2)return NULL;
    wchar_t *p=malloc((n+m+2)*sizeof(wchar_t));if(!p)return NULL;memcpy(p,d,n*sizeof(wchar_t));p[n++]=L'\\';for(size_t i=0;i<m;++i)p[n+i]=(uint8_t)name[i];p[n+m]=0;return p;
}
/* Cache keys contain source bytes. Even a caller-selected shared TEMP must
   not make them readable by other users. Explicit protected owner-only DACL
   on every cache directory; never upgrade/reuse an insecure old directory.
   Advapi32 is resolved dynamically so the compiler runtime needs no new link. */
static int secure_dir(const wchar_t *path,int create){
    HMODULE dll=LoadLibraryW(L"advapi32.dll");if(!dll)return 0;
    typedef BOOL (WINAPI *OpenTokenFn)(HANDLE,DWORD,PHANDLE);
    typedef BOOL (WINAPI *TokenInfoFn)(HANDLE,TOKEN_INFORMATION_CLASS,LPVOID,DWORD,PDWORD);
    typedef BOOL (WINAPI *SidTextFn)(PSID,LPWSTR*);
    typedef BOOL (WINAPI *SddlFn)(LPCWSTR,DWORD,PSECURITY_DESCRIPTOR*,PULONG);
    typedef DWORD (WINAPI *SecurityFn)(LPWSTR,SE_OBJECT_TYPE,SECURITY_INFORMATION,PSID*,PSID*,PACL*,PACL*,PSECURITY_DESCRIPTOR*);
    typedef BOOL (WINAPI *ControlFn)(PSECURITY_DESCRIPTOR,PSECURITY_DESCRIPTOR_CONTROL,LPDWORD);
    typedef BOOL (WINAPI *EqualFn)(PSID,PSID);
    typedef BOOL (WINAPI *AceFn)(PACL,DWORD,LPVOID*);
    OpenTokenFn open_token=(OpenTokenFn)GetProcAddress(dll,"OpenProcessToken");
    TokenInfoFn token_info=(TokenInfoFn)GetProcAddress(dll,"GetTokenInformation");
    SidTextFn sid_text=(SidTextFn)GetProcAddress(dll,"ConvertSidToStringSidW");
    SddlFn sddl=(SddlFn)GetProcAddress(dll,"ConvertStringSecurityDescriptorToSecurityDescriptorW");
    SecurityFn security=(SecurityFn)GetProcAddress(dll,"GetNamedSecurityInfoW");
    ControlFn control=(ControlFn)GetProcAddress(dll,"GetSecurityDescriptorControl");
    EqualFn equalsid=(EqualFn)GetProcAddress(dll,"EqualSid");
    AceFn getace=(AceFn)GetProcAddress(dll,"GetAce");
    HANDLE token=NULL;TOKEN_USER *tu=NULL;LPWSTR sid=NULL;PSECURITY_DESCRIPTOR created=NULL,actual=NULL;
    DWORD need=0;int ok=0;
    if(!open_token||!token_info||!sid_text||!sddl||!security||!control||!equalsid||!getace||
       !open_token(GetCurrentProcess(),TOKEN_QUERY,&token))goto cleanup;
    (void)token_info(token,TokenUser,NULL,0,&need);
    if(!need||(tu=(TOKEN_USER*)malloc(need))==NULL||!token_info(token,TokenUser,tu,need,&need))goto cleanup;
    if(create){
        if(!sid_text(tu->User.Sid,&sid))goto cleanup;
        size_t n=wcslen(sid);if(n>128)goto cleanup;
        wchar_t text[384];int wrote=swprintf(text,sizeof(text)/sizeof(*text),L"O:%lsD:P(A;OICI;FA;;;%ls)",sid,sid);
        if(wrote<0||!sddl(text,SDDL_REVISION_1,&created,NULL))goto cleanup;
        SECURITY_ATTRIBUTES sa={sizeof(sa),created,FALSE};
        if(!CreateDirectoryW(path,&sa)&&GetLastError()!=ERROR_ALREADY_EXISTS)goto cleanup;
    }
    DWORD attrs=GetFileAttributesW(path);
    if(attrs==INVALID_FILE_ATTRIBUTES||!(attrs&FILE_ATTRIBUTE_DIRECTORY)||(attrs&FILE_ATTRIBUTE_REPARSE_POINT))goto cleanup;
    PSID owner=NULL;PACL acl=NULL;SECURITY_DESCRIPTOR_CONTROL flags=0;DWORD rev=0;
    if(security((LPWSTR)path,SE_FILE_OBJECT,OWNER_SECURITY_INFORMATION|DACL_SECURITY_INFORMATION,&owner,NULL,&acl,NULL,&actual)!=ERROR_SUCCESS||
       !actual||!owner||!acl||!equalsid(owner,tu->User.Sid)||!control(actual,&flags,&rev)||!(flags&SE_DACL_PROTECTED)||acl->AceCount!=1)goto cleanup;
    void *raw=NULL;
    if(!getace(acl,0,&raw)||!raw)goto cleanup;
    ACCESS_ALLOWED_ACE *ace=(ACCESS_ALLOWED_ACE*)raw;
    if(ace->Header.AceType!=ACCESS_ALLOWED_ACE_TYPE||
       (ace->Header.AceFlags&(OBJECT_INHERIT_ACE|CONTAINER_INHERIT_ACE))!=(OBJECT_INHERIT_ACE|CONTAINER_INHERIT_ACE)||
       (ace->Header.AceFlags&(INHERIT_ONLY_ACE|NO_PROPAGATE_INHERIT_ACE))||
       (ace->Mask&FILE_ALL_ACCESS)!=FILE_ALL_ACCESS||!equalsid((PSID)&ace->SidStart,tu->User.Sid))goto cleanup;
    ok=1;
cleanup:
    if(actual)LocalFree(actual);if(created)LocalFree(created);if(sid)LocalFree(sid);
    free(tu);if(token)CloseHandle(token);FreeLibrary(dll);return ok;
}
static int safedir(const wchar_t *p,int create){
    if(create&&!CreateDirectoryW(p,NULL)&&GetLastError()!=ERROR_ALREADY_EXISTS)return 0;
    DWORD a=GetFileAttributesW(p);return a!=INVALID_FILE_ATTRIBUTES&&(a&FILE_ATTRIBUTE_DIRECTORY)&&!(a&FILE_ATTRIBUTE_REPARSE_POINT);
}
static int opendircat(Catalog *c,const uint8_t *p,size_t n){c->dir=wide(p,n);if(!c->dir)return 0;if(!secure_dir(c->dir,0)){free(c->dir);c->dir=NULL;return 0;}return 1;}
static void closedircat(Catalog *c){free(c->dir);c->dir=NULL;}
static int mapopen(Catalog *c,const char *name,Map *m){
    memset(m,0,sizeof(*m));m->fd=INVALID_HANDLE_VALUE;if(!c->dir||!safedir(c->dir,0))return -1;
    wchar_t *p=joinw(c->dir,name);if(!p)return -1;
    HANDLE h=CreateFileW(p,GENERIC_READ,FILE_SHARE_READ|FILE_SHARE_WRITE|FILE_SHARE_DELETE,NULL,OPEN_EXISTING,FILE_FLAG_OPEN_REPARSE_POINT,NULL);free(p);
    if(h==INVALID_HANDLE_VALUE){DWORD e=GetLastError();return e==ERROR_FILE_NOT_FOUND||e==ERROR_PATH_NOT_FOUND?0:-1;}
    BY_HANDLE_FILE_INFORMATION info;LARGE_INTEGER size;
    if(!GetFileInformationByHandle(h,&info)||(info.dwFileAttributes&(FILE_ATTRIBUTE_DIRECTORY|FILE_ATTRIBUTE_REPARSE_POINT))||
       !GetFileSizeEx(h,&size)||size.QuadPart<=0||(uint64_t)size.QuadPart>SIZE_MAX){CloseHandle(h);return -1;}
    HANDLE map=CreateFileMappingW(h,NULL,PAGE_READONLY,0,0,NULL);if(!map){CloseHandle(h);return -1;}
    void *data=MapViewOfFile(map,FILE_MAP_READ,0,0,0);if(!data){CloseHandle(map);CloseHandle(h);return -1;}
    m->p=data;m->n=(size_t)size.QuadPart;m->fd=h;m->map=map;return 1;
}
static void mapclose(Map *m){if(m->p)UnmapViewOfFile(m->p);if(m->map)CloseHandle(m->map);if(m->fd!=INVALID_HANDLE_VALUE)CloseHandle(m->fd);}

/* A Windows reader may briefly retain a mapping of the destination even
   with FILE_SHARE_DELETE. Retry only transient sharing/access conflicts. */
static int atomic_move(const wchar_t *temp,const wchar_t *dst){
    for(unsigned i=0;i<40;++i){
        if(MoveFileExW(temp,dst,MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH))return 1;
        DWORD e=GetLastError();if(e!=ERROR_SHARING_VIOLATION&&e!=ERROR_LOCK_VIOLATION&&e!=ERROR_ACCESS_DENIED)return 0;
        Sleep(i<5?1:5);
    }return 0;
}
static int writefile(Catalog *c,const char *name,const uint8_t *a,size_t an,const uint8_t *b,size_t bn){
    if(!c->dir||!safedir(c->dir,0))return 0;wchar_t *dst=joinw(c->dir,name);if(!dst)return 0;
    DWORD attr=GetFileAttributesW(dst);if(attr!=INVALID_FILE_ATTRIBUTES&&(attr&(FILE_ATTRIBUTE_DIRECTORY|FILE_ATTRIBUTE_REPARSE_POINT))){free(dst);return 0;}
    HANDLE h=INVALID_HANDLE_VALUE;wchar_t *tmp=NULL;
    for(unsigned i=0;i<32;++i){char token[96];(void)snprintf(token,sizeof(token),"tmp_%08lx_%016llx_%u",(unsigned long)GetCurrentProcessId(),(unsigned long long)GetTickCount64(),i);
        free(tmp);tmp=joinw(c->dir,token);if(!tmp)break;h=CreateFileW(tmp,GENERIC_WRITE,0,NULL,CREATE_NEW,FILE_ATTRIBUTE_NORMAL|FILE_FLAG_WRITE_THROUGH,NULL);
        if(h!=INVALID_HANDLE_VALUE||GetLastError()!=ERROR_FILE_EXISTS)break;}
    int ok=h!=INVALID_HANDLE_VALUE,created=ok;
    for(unsigned k=0;k<2&&ok;++k){const uint8_t *p=k?b:a;size_t n=k?bn:an;
        while(n){DWORD chunk=n>1048576?1048576:(DWORD)n,got=0;if(!WriteFile(h,p,chunk,&got,NULL)||got!=chunk){ok=0;break;}p+=got;n-=got;}}
    if(ok&&!FlushFileBuffers(h))ok=0;if(created&&!CloseHandle(h))ok=0;
    if(ok){attr=GetFileAttributesW(dst);if(attr!=INVALID_FILE_ATTRIBUTES&&(attr&(FILE_ATTRIBUTE_DIRECTORY|FILE_ATTRIBUTE_REPARSE_POINT)))ok=0;}
    if(ok)ok=atomic_move(tmp,dst);
    if(created&&!ok)DeleteFileW(tmp);free(tmp);free(dst);return ok;
}
static int compiler_hash(const uint8_t *p,size_t n,uint64_t *out){
    wchar_t *w=wide(p,n);if(!w)return 0;HANDLE h=CreateFileW(w,GENERIC_READ,FILE_SHARE_READ|FILE_SHARE_WRITE|FILE_SHARE_DELETE,NULL,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,NULL);free(w);
    if(h==INVALID_HANDLE_VALUE)return 0;uint8_t buf[32768];DWORD got=0;uint64_t v=HINIT;int ok=1;
    do{if(!ReadFile(h,buf,sizeof(buf),&got,NULL)){ok=0;break;}v=hash_more(v,buf,got);}while(got);
    CloseHandle(h);*out=v;return ok;
}
static int canonical(const uint8_t *p,size_t n,Str *s){
    wchar_t *w=wide(p,n);if(!w)return 0;HANDLE h=CreateFileW(w,0,FILE_SHARE_READ|FILE_SHARE_WRITE|FILE_SHARE_DELETE,NULL,OPEN_EXISTING,FILE_FLAG_BACKUP_SEMANTICS,NULL);
    DWORD need=h!=INVALID_HANDLE_VALUE?GetFinalPathNameByHandleW(h,NULL,0,FILE_NAME_NORMALIZED|VOLUME_NAME_DOS):0;wchar_t *result=NULL;
    if(need&&need<32768){result=malloc(((size_t)need+1)*sizeof(wchar_t));if(result){DWORD got=GetFinalPathNameByHandleW(h,result,need+1,FILE_NAME_NORMALIZED|VOLUME_NAME_DOS);if(!got||got>need){free(result);result=NULL;}}}
    if(h!=INVALID_HANDLE_VALUE)CloseHandle(h);free(w);if(!result)return 0;int ok=fromwide(s,result);free(result);return ok;
}
static int cachepath(uint64_t key,uint64_t binary,Str *s){
    wchar_t temp[32768];DWORD m=GetTempPathW((DWORD)(sizeof(temp)/sizeof(*temp)),temp);if(!m||m>=sizeof(temp)/sizeof(*temp))return 0;
    while(m>3&&(temp[m-1]==L'\\'||temp[m-1]==L'/'))temp[--m]=0;
    wchar_t *root=joinw(temp,"vyx-lsp-catalog-v2-owner");if(!root)return 0;if(!secure_dir(root,1)){free(root);return 0;}
    char sub[64];(void)snprintf(sub,sizeof(sub),"p_%016llx_%016llx",(unsigned long long)key,(unsigned long long)binary);
    wchar_t *project=joinw(root,sub);free(root);if(!project)return 0;if(!secure_dir(project,1)){free(project);return 0;}
    wchar_t *file=joinw(project,MF);free(project);if(!file)return 0;int ok=fromwide(s,file);free(file);return ok;
}
#else
static int safefd(int fd){struct stat s;return fstat(fd,&s)==0&&S_ISDIR(s.st_mode)&&s.st_uid==geteuid()&&!(s.st_mode&(S_IWGRP|S_IWOTH));}
static int opendircat(Catalog *c,const uint8_t *p,size_t n){
    Str s;if(!dupstr(&s,p,n))return 0;c->dirfd=open((const char*)s.p,O_RDONLY|O_DIRECTORY|O_NOFOLLOW);dropstr(&s);
    if(c->dirfd<0)return 0;if(!safefd(c->dirfd)){close(c->dirfd);c->dirfd=-1;return 0;}return 1;
}
static void closedircat(Catalog *c){if(c->dirfd>=0)close(c->dirfd);c->dirfd=-1;}
static int mapopen(Catalog *c,const char *name,Map *m){
    memset(m,0,sizeof(*m));m->fd=-1;int fd=openat(c->dirfd,name,O_RDONLY|O_NOFOLLOW);if(fd<0)return errno==ENOENT?0:-1;
    struct stat st;if(fstat(fd,&st)!=0||!S_ISREG(st.st_mode)||st.st_uid!=geteuid()||st.st_size<=0||(uint64_t)st.st_size>SIZE_MAX){close(fd);return -1;}
    size_t n=(size_t)st.st_size;void *p=mmap(NULL,n,PROT_READ,MAP_PRIVATE,fd,0);if(p==MAP_FAILED){close(fd);return -1;}
    m->p=p;m->n=n;m->fd=fd;return 1;
}
static void mapclose(Map *m){if(m->p)munmap((void*)m->p,m->n);if(m->fd>=0)close(m->fd);}
static int writefile(Catalog *c,const char *name,const uint8_t *a,size_t an,const uint8_t *b,size_t bn){
    struct stat st;if(fstatat(c->dirfd,name,&st,AT_SYMLINK_NOFOLLOW)==0&&!S_ISREG(st.st_mode))return 0;
    int fd=-1;char tmp[96];
    for(unsigned k=0;k<32;++k){(void)snprintf(tmp,sizeof(tmp),"tmp_%08lx_%u",(unsigned long)getpid(),k);
        fd=openat(c->dirfd,tmp,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW,0600);if(fd>=0||errno!=EEXIST)break;}
    int ok=fd>=0;for(unsigned k=0;k<2&&ok;++k){const uint8_t *p=k?b:a;size_t n=k?bn:an;
        while(n){size_t chunk=n>1048576?1048576:n;ssize_t got=write(fd,p,chunk);if(got<0&&errno==EINTR)continue;if(got<=0){ok=0;break;}p+=got;n-=(size_t)got;}}
    if(ok&&fsync(fd)!=0)ok=0;if(fd>=0&&close(fd)!=0)ok=0;
    if(ok&&fstatat(c->dirfd,name,&st,AT_SYMLINK_NOFOLLOW)==0&&!S_ISREG(st.st_mode))ok=0;
    if(ok&&renameat(c->dirfd,tmp,c->dirfd,name)!=0)ok=0;
    if(fd>=0&&!ok)unlinkat(c->dirfd,tmp,0);return ok;
}
static int compiler_hash(const uint8_t *p,size_t n,uint64_t *out){
    Str s;if(!dupstr(&s,p,n))return 0;int fd=open((const char*)s.p,O_RDONLY);dropstr(&s);if(fd<0)return 0;
    uint8_t buf[32768];uint64_t h=HINIT;int ok=1;
    for(;;){ssize_t got=read(fd,buf,sizeof(buf));if(got<0&&errno==EINTR)continue;if(got<0){ok=0;break;}if(!got)break;h=hash_more(h,buf,(size_t)got);}close(fd);*out=h;return ok;
}
static int canonical(const uint8_t *p,size_t n,Str *s){
    Str input;if(!dupstr(&input,p,n))return 0;char *real=realpath((const char*)input.p,NULL);dropstr(&input);if(!real)return 0;
    s->p=(uint8_t*)real;s->n=strlen(real);return 1;
}

static int cachepath(uint64_t key,uint64_t binary,Str *s){
    const char *temp=getenv("TMPDIR");if(!temp||!*temp)temp="/tmp";char *real=realpath(temp,NULL);if(!real)return 0;
    size_t rn=strlen(real)+64;char *root=malloc(rn);if(!root){free(real);return 0;}
    (void)snprintf(root,rn,"%s/vyx-lsp-catalog-v2-%lu",real,(unsigned long)geteuid());free(real);
    if(mkdir(root,0700)!=0&&errno!=EEXIST){free(root);return 0;}int rfd=open(root,O_RDONLY|O_DIRECTORY|O_NOFOLLOW);
    if(rfd<0||!safefd(rfd)){if(rfd>=0)close(rfd);free(root);return 0;}
    char sub[64];(void)snprintf(sub,sizeof(sub),"p_%016llx_%016llx",(unsigned long long)key,(unsigned long long)binary);
    if(mkdirat(rfd,sub,0700)!=0&&errno!=EEXIST){close(rfd);free(root);return 0;}
    int pfd=openat(rfd,sub,O_RDONLY|O_DIRECTORY|O_NOFOLLOW);close(rfd);
    if(pfd<0||!safefd(pfd)){if(pfd>=0)close(pfd);free(root);return 0;}close(pfd);
    size_t n=strlen(root)+strlen(sub)+strlen(MF)+3;char *out=malloc(n);if(!out){free(root);return 0;}
    (void)snprintf(out,n,"%s/%s/%s",root,sub,MF);free(root);s->p=(uint8_t*)out;s->n=strlen(out);return 1;
}
#endif
static int splitindex(Catalog *c,const uint8_t *p,size_t n){
    if(!valid(p,n,0))return 0;
#ifdef _WIN32
    if(n<3||!((p[1]==':'&&(p[2]=='/'||p[2]=='\\'))||(p[0]=='\\'&&p[1]=='\\')))return 0;
#else
    if(p[0]!='/')return 0;
#endif
    size_t i=n;while(i&&p[i-1]!='/'&&p[i-1]!='\\')--i;
    if(!i||n-i!=strlen(MF)||memcmp(p+i,MF,n-i)!=0)return 0;
    if(!dupstr(&c->path,p,n))return 0;return opendircat(c,p,i-1);
}
static int readmanifest(Catalog *c){
    Map m;int found=mapopen(c,MF,&m);if(found<=0)return found;
    Rd r={m.p,m.n,0,0};const uint8_t *magic=take(&r,8);uint32_t schema=r32(&r),count=r32(&r);uint64_t payload=r64(&r),sum=r64(&r);
    int ok=magic&&memcmp(magic,MH,8)==0&&schema==SCHEMA&&!r.bad&&payload==r.n-r.i&&hash(r.p+r.i,(size_t)payload)==sum;
    if(ok&&(count>(r.n-r.i)/(3*4+6*8+KINDS*8+BLOOM)||!allocfiles(c,count)))ok=0;
    for(uint32_t i=0;i<count&&ok;++i){
        File f={0};Str path=rstr(&r),mod=rstr(&r),imports=rstr(&r);uint32_t unused;
        f.ph=r64(&r);f.source=r64(&r);f.sum=r64(&r);f.bytes=r64(&r);f.rows=r64(&r);uint64_t schema2=r64(&r),total=0;
        for(unsigned k=0;k<KINDS;++k){f.kinds[k]=r64(&r);if(UINT64_MAX-total<f.kinds[k])ok=0;else total+=f.kinds[k];}
        const uint8_t *bloom=take(&r,BLOOM);
        if(!ok||r.bad||!valid(path.p,path.n,0)||!valid(mod.p,mod.n,1)||!packed_strings(imports.p,imports.n,&unused)||
           f.ph!=path_hash(path.p,path.n)||schema2!=SCHEMA||f.bytes>INT32_MAX||f.rows>f.bytes/25||f.rows!=total||f.kinds[0]||
           !bloom||!dupstr(&f.path,path.p,path.n)||!dupstr(&f.module,mod.p,mod.n)||!dupstr(&f.imports,imports.p,imports.n)){freefile(&f);ok=0;break;}
        memcpy(f.bloom,bloom,BLOOM);c->files[c->n++]=f;
    }
    if(!done(&r))ok=0;if(ok&&!rebuild(c,c->n+1))ok=0;mapclose(&m);
    if(!ok){freefiles(c);return -1;}return 1;
}
static int openshard(Catalog *c,const File *f,Map *m,const uint8_t **out,int deep){
    if(!c->persistent){*out=f->data;return !f->bytes||f->data!=NULL;}
    char name[96];shard_name(f,name,sizeof(name));if(mapopen(c,name,m)!=1)return 0;
    Rd r={m->p,m->n,0,0};const uint8_t *magic=take(&r,8);uint32_t schema=r32(&r);(void)r32(&r);
    uint64_t ph=r64(&r),source=r64(&r),sum=r64(&r),bytes=r64(&r),rows=r64(&r);Str path=rstr(&r);
    const uint8_t *data=take(&r,bytes>SIZE_MAX?SIZE_MAX:(size_t)bytes);
    int ok=magic&&memcmp(magic,SH,8)==0&&schema==SCHEMA&&ph==f->ph&&source==f->source&&sum==f->sum&&bytes==f->bytes&&rows==f->rows&&peq(f->path,path.p,path.n)&&data&&done(&r);
    if(ok&&deep){File check={0};ok=hash(data,(size_t)bytes)==sum&&analyze(data,(size_t)bytes,&check)&&check.rows==f->rows&&memcmp(check.kinds,f->kinds,sizeof(f->kinds))==0&&memcmp(check.bloom,f->bloom,BLOOM)==0;}
    if(!ok){mapclose(m);return 0;}*out=data;return 1;
}
static int writeshard(Catalog *c,File *f,const uint8_t *rows){
    if(!c->persistent){if(!f->bytes)return 1;f->data=malloc((size_t)f->bytes);if(!f->data)return 0;memcpy(f->data,rows,(size_t)f->bytes);return 1;}
    Map m;const uint8_t *old;if(openshard(c,f,&m,&old,1)){mapclose(&m);return 1;}
    char name[96];shard_name(f,name,sizeof(name));Buf h={0};put(&h,SH,8);u32(&h,SCHEMA);u32(&h,0);
    u64(&h,f->ph);u64(&h,f->source);u64(&h,f->sum);u64(&h,f->bytes);u64(&h,f->rows);str(&h,f->path.p,f->path.n);
    int ok=!h.bad&&writefile(c,name,h.p,h.n,rows,(size_t)f->bytes);free(h.p);return ok;
}
/* The storage identity follows the native file/directory, but editor URIs
   are produced independently from the client's workspace spelling. */
void *rt_lsp_canonical_path(const uint8_t *name,int32_t n,int32_t *outlen){
    if(outlen)*outlen=0;if(!outlen||n<=0||!valid(name,(size_t)n,0))return NULL;
    Str out={0};if(!canonical(name,(size_t)n,&out))return NULL;
#ifdef _WIN32
    /* GetFinalPathNameByHandleW uses Win32 extended-length volume spelling.
       The compiler's ordinary path APIs and file URIs use DOS/UNC spelling. */
    if(out.n>=8&&out.p[0]==92&&out.p[1]==92&&out.p[2]=='?'&&out.p[3]==92){
        if(out.p[5]==':'){
            memmove(out.p,out.p+4,out.n-4+1);out.n-=4;
        }else if(out.p[4]=='U'&&out.p[5]=='N'&&out.p[6]=='C'&&out.p[7]==92){
            memmove(out.p+2,out.p+8,out.n-8+1);out.p[0]=out.p[1]=92;out.n-=6;
        }else{dropstr(&out);return NULL;}
    }
#endif
    if(!out.n||out.n>INT32_MAX||!valid(out.p,out.n,0)){dropstr(&out);return NULL;}
    *outlen=(int32_t)out.n;return out.p;
}
uint64_t rt_lsp_catalog_fingerprint(const uint8_t *p,int32_t n){if(n<0||(!p&&n))return 0;return hash(p,(size_t)n);}
void *rt_lsp_catalog_cache_path(const uint8_t *manifest,int32_t mn,const uint8_t *compiler,int32_t cn,int32_t *outlen){
    if(outlen)*outlen=0;if(!outlen||mn<=0||cn<=0||!valid(manifest,(size_t)mn,0)||!valid(compiler,(size_t)cn,0))return NULL;
    Str canonical_name={0},out={0};uint64_t binary=0;
    if(!canonical(manifest,(size_t)mn,&canonical_name)||!compiler_hash(compiler,(size_t)cn,&binary)){dropstr(&canonical_name);return NULL;}
    uint64_t key=path_hash(canonical_name.p,canonical_name.n);dropstr(&canonical_name);
    if(!cachepath(key,binary,&out)||out.n>INT32_MAX){dropstr(&out);return NULL;}*outlen=(int32_t)out.n;return out.p;
}
void *rt_lsp_catalog_open(const uint8_t *path,int32_t n){
    if(n<0||(!path&&n))return NULL;Catalog *c=calloc(1,sizeof(Catalog));if(!c)return NULL;
#ifndef _WIN32
    c->dirfd=-1;
#endif
    if(n){c->persistent=1;if(!splitindex(c,path,(size_t)n)){closedircat(c);dropstr(&c->path);free(c);return NULL;}
        c->status=readmanifest(c);if(c->status<0)c->dirty=1;}
    return c;
}
int32_t rt_lsp_catalog_status(Catalog *c){return c?c->status:-1;}
int32_t rt_lsp_catalog_dirty(Catalog *c){return c?c->dirty:-1;}
void rt_lsp_catalog_close(Catalog *c){if(c){freefiles(c);closedircat(c);dropstr(&c->path);free(c);}}
void rt_lsp_catalog_free(void *p){free(p);}
int32_t rt_lsp_catalog_begin(Catalog *c){if(!c||c->bad)return -1;for(size_t i=0;i<c->n;++i)c->files[i].seen=0;return 0;}
int32_t rt_lsp_catalog_touch(Catalog *c,const uint8_t *p,int32_t n,uint64_t hash_value){
    if(!c||c->bad||n<=0||!valid(p,(size_t)n,0))return -1;
    size_t i=locate(c,p,(size_t)n,path_hash(p,(size_t)n));if(i==SIZE_MAX||c->files[i].source!=hash_value)return 0;
    File *f=&c->files[i];if(!f->verified){Map m;const uint8_t *rows;if(!openshard(c,f,&m,&rows,1))return 0;
        if(c->persistent)mapclose(&m);f->verified=1;}f->seen=1;return 1;
}

int32_t rt_lsp_catalog_replace(Catalog *c,const uint8_t *p,int32_t n,uint64_t source,
    const uint8_t *mod,int32_t mn,const uint8_t *imports,int32_t in,const uint8_t *rows,int32_t rn){
    uint32_t unused;if(!c||c->bad||n<=0||mn<0||in<0||rn<0||(!rows&&rn)||!valid(p,(size_t)n,0)||!valid(mod,(size_t)mn,1)||!packed_strings(imports,(size_t)in,&unused))return -1;
    File f={0};if(!dupstr(&f.path,p,(size_t)n)||!dupstr(&f.module,mod,(size_t)mn)||!dupstr(&f.imports,imports,(size_t)in)){freefile(&f);return -1;}
    f.ph=path_hash(p,(size_t)n);f.source=source;f.sum=hash(rows,(size_t)rn);f.bytes=(uint64_t)rn;
    if(!analyze(rows,(size_t)rn,&f)||!writeshard(c,&f,rows)){freefile(&f);return -1;}f.seen=f.verified=1;
    size_t i=locate(c,p,(size_t)n,f.ph);if(i!=SIZE_MAX){freefile(&c->files[i]);c->files[i]=f;}
    else{if(c->n==SIZE_MAX||!allocfiles(c,c->n+1)){freefile(&f);return -1;}i=c->n++;c->files[i]=f;if(!addmap(c,i)){c->bad=1;return -1;}}
    c->dirty=1;return 0;
}
int32_t rt_lsp_catalog_finish(Catalog *c){
    if(!c||c->bad)return -1;size_t n=0;
    for(size_t i=0;i<c->n;++i){if(!c->files[i].seen){freefile(&c->files[i]);c->dirty=1;continue;}
        if(n!=i){c->files[n]=c->files[i];memset(&c->files[i],0,sizeof(File));}++n;}
    c->n=n;if(n>1)qsort(c->files,n,sizeof(File),filecmp);if(!rebuild(c,n+1)){c->bad=1;return -1;}return 0;
}
int32_t rt_lsp_catalog_save(Catalog *c,const uint8_t *path,int32_t n){
    if(!c||c->bad||n<0||(!path&&n))return -1;if(!c->persistent)return n==0?0:-1;
    if(!peq(c->path,path,(size_t)n))return -1;if(!c->dirty&&c->status==1)return 0;if(c->n>UINT32_MAX)return -1;
    Buf data={0},head={0};for(size_t i=0;i<c->n;++i){File *f=&c->files[i];
        str(&data,f->path.p,f->path.n);str(&data,f->module.p,f->module.n);str(&data,f->imports.p,f->imports.n);
        u64(&data,f->ph);u64(&data,f->source);u64(&data,f->sum);u64(&data,f->bytes);u64(&data,f->rows);u64(&data,SCHEMA);
        for(unsigned k=0;k<KINDS;++k)u64(&data,f->kinds[k]);put(&data,f->bloom,BLOOM);}
    put(&head,MH,8);u32(&head,SCHEMA);u32(&head,(uint32_t)c->n);u64(&head,data.n);u64(&head,hash(data.p,data.n));
    int ok=!data.bad&&!head.bad&&writefile(c,MF,head.p,head.n,data.p,data.n);free(data.p);free(head.p);
    if(!ok)return -1;c->dirty=0;c->status=1;return 0;
}
int32_t rt_lsp_catalog_files(Catalog *c){return !c||c->bad||c->n>INT32_MAX?-1:(int32_t)c->n;}
uint64_t rt_lsp_catalog_kind_count(Catalog *c,int32_t kind){
    if(!c||c->bad||kind<=0||kind>=(int32_t)KINDS)return 0;uint64_t n=0;for(size_t i=0;i<c->n;++i)n+=c->files[i].kinds[kind];return n;
}
uint64_t rt_lsp_catalog_count(Catalog *c){if(!c||c->bad)return 0;uint64_t n=0;for(size_t i=0;i<c->n;++i)n+=c->files[i].rows;return n;}
int32_t rt_lsp_catalog_counts(Catalog *c,uint64_t *functions,uint64_t *types,uint64_t *total){
    if(!c||c->bad||!functions||!types||!total)return -1;*functions=rt_lsp_catalog_kind_count(c,12);
    *types=rt_lsp_catalog_kind_count(c,23)+rt_lsp_catalog_kind_count(c,5)+rt_lsp_catalog_kind_count(c,11)+rt_lsp_catalog_kind_count(c,10);
    *total=rt_lsp_catalog_count(c);return 0;
}
void *rt_lsp_catalog_sources(Catalog *c,const uint8_t *mod,int32_t n,int32_t *outlen){
    if(outlen)*outlen=-1;if(!outlen||!c||c->bad||n<0||!valid(mod,(size_t)n,1))return NULL;
    Buf out={0};u32(&out,0);uint32_t count=0;for(size_t i=0;i<c->n;++i){File *f=&c->files[i];
       if(n&&!eq(f->module,mod,(size_t)n))continue;if(count==UINT32_MAX){out.bad=1;break;}str(&out,f->path.p,f->path.n);++count;}
    count32(&out,count);return outbuf(&out,outlen);
}
void *rt_lsp_catalog_imports(Catalog *c,const uint8_t *p,int32_t n,int32_t *outlen){
    if(outlen)*outlen=-1;if(!outlen||!c||c->bad||n<=0||!valid(p,(size_t)n,0))return NULL;
    size_t i=locate(c,p,(size_t)n,path_hash(p,(size_t)n));if(i==SIZE_MAX)return NULL;File *f=&c->files[i];uint32_t count=0;
    if(!packed_strings(f->imports.p,f->imports.n,&count))return NULL;Buf out={0};u32(&out,count);put(&out,f->imports.p,f->imports.n);return outbuf(&out,outlen);
}
/* Ranking: exact, prefix, substring. Empty query matches all symbols. */
static int match(const uint8_t *p,size_t n,const uint8_t *q,size_t m){
    if(!m)return 3;if(m>n)return 0;for(size_t i=0;i<=n-m;++i){size_t j=0;while(j<m&&fold(p[i+j])==fold(q[j]))++j;
        if(j==m)return i==0?(m==n?1:2):3;}return 0;
}
static int excluded(File *f,const Str *items,uint32_t n){for(uint32_t i=0;i<n;++i)if(peq(f->path,items[i].p,items[i].n))return 1;return 0;}
typedef struct { uint64_t counts[3],skip[3],take[3]; Buf buckets[3]; uint32_t got[3]; } Query;
static int scan(Catalog *c,const uint8_t *q,size_t qn,const Str *ex,uint32_t exn,Query *query,int collect){
    for(size_t i=0;i<c->n;++i){File *f=&c->files[i];if(excluded(f,ex,exn)||!bloom_maybe(f->bloom,q,qn))continue;
        if(!collect&&!qn){query->counts[2]+=f->rows;continue;}
        if(collect&&!query->take[0]&&!query->take[1]&&!query->take[2])break;
        Map m;const uint8_t *rows;if(!openshard(c,f,&m,&rows,!f->verified))return 0;f->verified=1;
        if(f->bytes){Rd r={rows,(size_t)f->bytes,0,0};
            while(r.i<r.n&&!r.bad){size_t first=r.i;Str name=rstr(&r);(void)take(&r,20);if(r.bad)break;
                int k=match(name.p,name.n,q,qn)-1;if(k<0)continue;if(!collect){++query->counts[k];continue;}
                if(query->skip[k]){--query->skip[k];continue;}if(!query->take[k])continue;
                str(&query->buckets[k],f->path.p,f->path.n);str(&query->buckets[k],f->module.p,f->module.n);
                put(&query->buckets[k],r.p+first,r.i-first);++query->got[k];--query->take[k];
            }
            if(!done(&r)){if(c->persistent)mapclose(&m);return 0;}
        }
        if(c->persistent)mapclose(&m);
    }return 1;
}
void *rt_lsp_catalog_query(Catalog *c,const uint8_t *q,int32_t qlen,int32_t offset,int32_t limit,
                          const uint8_t *exclude,int32_t exclude_bytes,uint64_t *total,int32_t *outlen){
    if(outlen)*outlen=-1;if(total)*total=0;
    uint32_t exn=0;if(!outlen||!total||!c||c->bad||qlen<0||offset<0||limit<0||exclude_bytes<0||
       !valid(q,(size_t)qlen,1)||!packed_strings(exclude,(size_t)exclude_bytes,&exn))return NULL;
    Str *ex=exn?calloc(exn,sizeof(Str)):NULL;if(exn&&!ex){*outlen=0;return NULL;}
    if(exn){Rd r={exclude,(size_t)exclude_bytes,0,0};for(uint32_t i=0;i<exn;++i)ex[i]=rstr(&r);}
    Query query={0};int ok=scan(c,q,(size_t)qlen,ex,exn,&query,0);
    uint64_t skip=(uint64_t)offset,remaining=(uint64_t)limit;
    if(ok){for(unsigned k=0;k<3;++k){*total+=query.counts[k];uint64_t n=query.counts[k];
            query.skip[k]=skip<n?skip:n;skip-=query.skip[k];n-=query.skip[k];query.take[k]=remaining<n?remaining:n;remaining-=query.take[k];}
        if(query.take[0]||query.take[1]||query.take[2])ok=scan(c,q,(size_t)qlen,ex,exn,&query,1);}
    free(ex);Buf out={0};if(ok){u32(&out,query.got[0]+query.got[1]+query.got[2]);for(unsigned k=0;k<3;++k){if(query.buckets[k].bad)out.bad=1;put(&out,query.buckets[k].p,query.buckets[k].n);}}
    for(unsigned k=0;k<3;++k)free(query.buckets[k].p);if(!ok){*total=0;free(out.p);return NULL;}return outbuf(&out,outlen);
}

void *rt_lsp_catalog_module(Catalog *c,const uint8_t *p,int32_t n,int32_t *outlen){
    if(outlen)*outlen=-1;
    if(!outlen||!c||c->bad||n<=0||!valid(p,(size_t)n,0))return NULL;
    size_t i=locate(c,p,(size_t)n,path_hash(p,(size_t)n));if(i==SIZE_MAX)return NULL;
    File *f=&c->files[i];if(f->module.n>INT32_MAX)return NULL;
    uint8_t *out=malloc(f->module.n?f->module.n:1);
    if(!out){*outlen=0;return NULL;}if(f->module.n)memcpy(out,f->module.p,f->module.n);
    *outlen=(int32_t)f->module.n;return out;
}


/* Typed semantic sidecar. Keys contain exact caller-supplied version, source
   identity/dependency URI and source bytes. Hashes only locate slots, then
   complete key comparison authorizes each hit. A deterministic fixed-slot
   budget keeps published entries <=128 MiB, and deterministic lock-protected
   temporary files keep crash leftovers bounded without touching old readers. */
#define SEM_MAGIC "VYXSEM02"
#define SEM_KEY_MAX (32u*1024u*1024u)
#define SEM_PAYLOAD_MAX (64u*1024u*1024u)
#define SEM_SMALL (8u*1024u*1024u)
#define SEM_LARGE (64u*1024u*1024u)
#define SEM_SLOTS 8u
#define SEM_HEAD 48u

#ifdef _WIN32
typedef HANDLE SemLock;
static SemLock sem_lock(Catalog *c,unsigned slot){
    char name[32];(void)snprintf(name,sizeof(name),"sem_%u.lock",slot);
    if(!c->dir||!safedir(c->dir,0))return INVALID_HANDLE_VALUE;
    wchar_t *p=joinw(c->dir,name);if(!p)return INVALID_HANDLE_VALUE;
    HANDLE h=CreateFileW(p,GENERIC_READ|GENERIC_WRITE,0,NULL,OPEN_ALWAYS,FILE_FLAG_OPEN_REPARSE_POINT,NULL);free(p);
    if(h==INVALID_HANDLE_VALUE)return h;
    BY_HANDLE_FILE_INFORMATION info;
    if(!GetFileInformationByHandle(h,&info)||(info.dwFileAttributes&(FILE_ATTRIBUTE_DIRECTORY|FILE_ATTRIBUTE_REPARSE_POINT))){CloseHandle(h);return INVALID_HANDLE_VALUE;}
    return h;
}
static int sem_locked(SemLock h){return h!=INVALID_HANDLE_VALUE;}
static void sem_unlock(SemLock h){if(sem_locked(h))CloseHandle(h);}
static int sem_write(Catalog *c,unsigned slot,const uint8_t *head,size_t hn,const uint8_t *key,size_t kn,const uint8_t *payload,size_t pn){
    char target[32],tmpname[32];(void)snprintf(target,sizeof(target),"sem_%u.bin",slot);(void)snprintf(tmpname,sizeof(tmpname),"sem_%u.tmp",slot);
    if(!c->dir||!safedir(c->dir,0))return 0;
    wchar_t *dst=joinw(c->dir,target),*tmp=joinw(c->dir,tmpname);
    if(!dst||!tmp){free(dst);free(tmp);return 0;}
    DWORD attr=GetFileAttributesW(dst);
    if(attr!=INVALID_FILE_ATTRIBUTES&&(attr&(FILE_ATTRIBUTE_DIRECTORY|FILE_ATTRIBUTE_REPARSE_POINT))){free(dst);free(tmp);return 0;}
    attr=GetFileAttributesW(tmp);
    if(attr!=INVALID_FILE_ATTRIBUTES){
        if((attr&(FILE_ATTRIBUTE_DIRECTORY|FILE_ATTRIBUTE_REPARSE_POINT))||!DeleteFileW(tmp)){free(dst);free(tmp);return 0;}
    }
    HANDLE h=CreateFileW(tmp,GENERIC_WRITE,0,NULL,CREATE_NEW,FILE_ATTRIBUTE_NORMAL|FILE_FLAG_WRITE_THROUGH,NULL);
    int ok=h!=INVALID_HANDLE_VALUE,created=ok;
    const uint8_t *parts[3]={head,key,payload};size_t sizes[3]={hn,kn,pn};
    for(unsigned k=0;k<3&&ok;++k){const uint8_t *p=parts[k];size_t n=sizes[k];
        while(n){DWORD chunk=n>1048576?1048576:(DWORD)n,got=0;if(!WriteFile(h,p,chunk,&got,NULL)||got!=chunk){ok=0;break;}p+=got;n-=got;}
    }
    if(ok&&!FlushFileBuffers(h))ok=0;if(created&&!CloseHandle(h))ok=0;
    if(ok){attr=GetFileAttributesW(dst);if(attr!=INVALID_FILE_ATTRIBUTES&&(attr&(FILE_ATTRIBUTE_DIRECTORY|FILE_ATTRIBUTE_REPARSE_POINT)))ok=0;}
    if(ok)ok=atomic_move(tmp,dst);
    if(created&&!ok)DeleteFileW(tmp);free(dst);free(tmp);return ok;
}
#else
#include <sys/file.h>
typedef int SemLock;
static SemLock sem_lock(Catalog *c,unsigned slot){
    char name[32];(void)snprintf(name,sizeof(name),"sem_%u.lock",slot);
    int fd=openat(c->dirfd,name,O_RDWR|O_CREAT|O_NOFOLLOW,0600);
    if(fd<0)return -1;struct stat s;
    if(fstat(fd,&s)!=0||!S_ISREG(s.st_mode)||s.st_uid!=geteuid()||(s.st_mode&(S_IWGRP|S_IWOTH))||flock(fd,LOCK_EX|LOCK_NB)!=0){close(fd);return -1;}
    return fd;
}
static int sem_locked(SemLock h){return h>=0;}
static void sem_unlock(SemLock h){if(sem_locked(h)){(void)flock(h,LOCK_UN);close(h);}}
static int sem_write(Catalog *c,unsigned slot,const uint8_t *head,size_t hn,const uint8_t *key,size_t kn,const uint8_t *payload,size_t pn){
    char target[32],tmp[32];(void)snprintf(target,sizeof(target),"sem_%u.bin",slot);(void)snprintf(tmp,sizeof(tmp),"sem_%u.tmp",slot);
    struct stat st;if(fstatat(c->dirfd,target,&st,AT_SYMLINK_NOFOLLOW)==0&&(!S_ISREG(st.st_mode)||st.st_uid!=geteuid()))return 0;
    if(fstatat(c->dirfd,tmp,&st,AT_SYMLINK_NOFOLLOW)==0){
        if(!S_ISREG(st.st_mode)||st.st_uid!=geteuid()||unlinkat(c->dirfd,tmp,0)!=0)return 0;
    }
    int fd=openat(c->dirfd,tmp,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW,0600);int ok=fd>=0;
    const uint8_t *parts[3]={head,key,payload};size_t sizes[3]={hn,kn,pn};
    for(unsigned k=0;k<3&&ok;++k){const uint8_t *p=parts[k];size_t n=sizes[k];
        while(n){size_t chunk=n>1048576?1048576:n;ssize_t got=write(fd,p,chunk);if(got<0&&errno==EINTR)continue;if(got<=0){ok=0;break;}p+=got;n-=(size_t)got;}
    }
    if(ok&&fsync(fd)!=0)ok=0;if(fd>=0&&close(fd)!=0)ok=0;
    if(ok&&fstatat(c->dirfd,target,&st,AT_SYMLINK_NOFOLLOW)==0&&(!S_ISREG(st.st_mode)||st.st_uid!=geteuid()))ok=0;
    if(ok&&renameat(c->dirfd,tmp,c->dirfd,target)!=0)ok=0;
    if(fd>=0&&!ok)unlinkat(c->dirfd,tmp,0);return ok;
}
#endif
static int sem_open(Catalog *c,const uint8_t *path,size_t n){
    memset(c,0,sizeof(*c));
#ifndef _WIN32
    c->dirfd=-1;
#endif
    c->persistent=1;
    if(!splitindex(c,path,n)){closedircat(c);dropstr(&c->path);return 0;}return 1;
}
static void sem_close(Catalog *c){closedircat(c);dropstr(&c->path);}


static void *sem_read(Catalog *c,unsigned slot,const uint8_t *key,size_t kn,uint64_t kh,int32_t *outlen){
    char name[32];(void)snprintf(name,sizeof(name),"sem_%u.bin",slot);Map m;
    if(mapopen(c,name,&m)!=1)return NULL;
    size_t cap=slot==SEM_SLOTS?SEM_LARGE:SEM_SMALL;
    void *out=NULL;
    if(m.n>=SEM_HEAD&&m.n<=cap){
        Rd r={m.p,m.n,0,0};const uint8_t *magic=take(&r,8);uint32_t schema=r32(&r);(void)r32(&r);
        uint64_t key_n=r64(&r),payload_n=r64(&r),key_h=r64(&r),payload_h=r64(&r);
        if(magic&&memcmp(magic,SEM_MAGIC,8)==0&&schema==SCHEMA&&key_n==kn&&key_h==kh&&key_n<=SEM_KEY_MAX&&payload_n<=SEM_PAYLOAD_MAX&&
           key_n+payload_n==m.n-SEM_HEAD){
            const uint8_t *original=take(&r,(size_t)key_n),*payload=take(&r,(size_t)payload_n);
            if(original&&payload&&done(&r)&&(!kn||memcmp(original,key,kn)==0)&&hash(payload,(size_t)payload_n)==payload_h){
                out=malloc(payload_n?(size_t)payload_n:1);
                if(out){if(payload_n)memcpy(out,payload,(size_t)payload_n);*outlen=(int32_t)payload_n;}
            }
        }
    }
    mapclose(&m);return out;
}
void *rt_lsp_semcache_get(const uint8_t *path,int32_t pathlen,const uint8_t *key,int32_t keylen,int32_t *outlen){
    if(outlen)*outlen=-1;
    if(!outlen||pathlen<=0||keylen<0||(!key&&keylen)||!valid(path,(size_t)pathlen,0))return NULL;
    *outlen=0;if((uint32_t)keylen>SEM_KEY_MAX)return NULL;
    Catalog c;if(!sem_open(&c,path,(size_t)pathlen))return NULL;
    uint64_t kh=hash(key,(size_t)keylen);void *out=NULL;
    if((size_t)keylen+SEM_HEAD<=SEM_SMALL)out=sem_read(&c,(unsigned)(kh%SEM_SLOTS),key,(size_t)keylen,kh,outlen);
    if(!out)out=sem_read(&c,SEM_SLOTS,key,(size_t)keylen,kh,outlen);
    sem_close(&c);return out;
}
int32_t rt_lsp_semcache_put(const uint8_t *path,int32_t pathlen,const uint8_t *key,int32_t keylen,const uint8_t *payload,int32_t payloadlen){
    if(pathlen<=0||keylen<0||payloadlen<0||(!key&&keylen)||(!payload&&payloadlen)||!valid(path,(size_t)pathlen,0))return -1;
    if((uint32_t)keylen>SEM_KEY_MAX||(uint32_t)payloadlen>SEM_PAYLOAD_MAX)return 0;
    uint64_t size=(uint64_t)keylen+(uint64_t)payloadlen+SEM_HEAD;
    if(size>SEM_LARGE)return 0;
    Catalog c;if(!sem_open(&c,path,(size_t)pathlen))return 0;
    uint64_t kh=hash(key,(size_t)keylen);unsigned slot=size<=SEM_SMALL?(unsigned)(kh%SEM_SLOTS):SEM_SLOTS;
    SemLock lock=sem_lock(&c,slot);int ok=0;
    if(sem_locked(lock)){
        Buf head={0};put(&head,SEM_MAGIC,8);u32(&head,SCHEMA);u32(&head,0);
        u64(&head,(uint64_t)keylen);u64(&head,(uint64_t)payloadlen);u64(&head,kh);u64(&head,hash(payload,(size_t)payloadlen));
        if(!head.bad&&head.n==SEM_HEAD)ok=sem_write(&c,slot,head.p,head.n,key,(size_t)keylen,payload,(size_t)payloadlen);
        free(head.p);sem_unlock(lock);
    }
    sem_close(&c);return ok?1:0;
}

#ifdef __APPLE__
#include <mach-o/dyld.h>
#endif
/* The CLI's argv[0] may be a bare PATH command, a relative name, or even an
   application-supplied string. Workers and the compiler cache must use the
   executable actually loaded by the operating system. */
void *rt_lsp_self_path(int32_t *outlen){
    if(outlen)*outlen=0;if(!outlen)return NULL;
    Str out={0};
#ifdef _WIN32
    size_t cap=512;
    for(;;){
        wchar_t *w=malloc(cap*sizeof(wchar_t));if(!w)return NULL;
        DWORD n=GetModuleFileNameW(NULL,w,(DWORD)cap);
        if(n&&n<cap){
            w[n]=0;int ok=fromwide(&out,w);free(w);if(!ok)return NULL;break;
        }
        free(w);if(!n||cap>=32768)return NULL;cap*=2;if(cap>32768)cap=32768;
    }
#elif defined(__APPLE__)
    uint32_t cap=0;
    if(_NSGetExecutablePath(NULL,&cap)!=-1||!cap)return NULL;
    char *raw=malloc((size_t)cap);if(!raw)return NULL;
    if(_NSGetExecutablePath(raw,&cap)!=0){free(raw);return NULL;}
    char *absolute=realpath(raw,NULL);free(raw);if(!absolute)return NULL;
    out.p=(uint8_t*)absolute;out.n=strlen(absolute);
#else
    size_t cap=512;
    for(;;){
        if(cap>INT32_MAX)return NULL;
        uint8_t *raw=malloc(cap+1);if(!raw)return NULL;
        ssize_t n=readlink("/proc/self/exe",(char*)raw,cap);
        if(n<0){free(raw);return NULL;}
        if((size_t)n<cap){raw[n]=0;out.p=raw;out.n=(size_t)n;break;}
        free(raw);cap*=2;
    }
#endif
    if(!out.n||out.n>INT32_MAX||!valid(out.p,out.n,0)){dropstr(&out);return NULL;}
    *outlen=(int32_t)out.n;return out.p;
}
