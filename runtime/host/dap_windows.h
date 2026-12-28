#ifndef VYX_DAP_WINDOWS_H
#define VYX_DAP_WINDOWS_H
/* Windows debugger child setup. No process-global DLL search or environment
   mutations; an SDK may carry a private matching Python installation. */
#include <winreg.h>
#ifdef _MSC_VER
#pragma comment(lib, "advapi32.lib")
#endif
#include <wctype.h>
#include <limits.h>

static wchar_t *dap_wide(const char *s) {
    int n=MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,s,-1,NULL,0);
    if(n<=0||n>32760)return NULL;
    wchar_t *out=malloc((size_t)n*sizeof(*out));
    if(!out||!MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,s,-1,out,n)){free(out);return NULL;}
    return out;
}
static wchar_t *dap_wcopy(const wchar_t *s) {
    size_t n=wcslen(s)+1;wchar_t *out=malloc(n*sizeof(*out));if(out)memcpy(out,s,n*sizeof(*out));return out;
}
static wchar_t *dap_join(const wchar_t *base,const wchar_t *leaf) {
    size_t a=wcslen(base),b=wcslen(leaf);if(a+b+2>32767)return NULL;
    wchar_t *out=malloc((a+b+2)*sizeof(*out));if(!out)return NULL;
    memcpy(out,base,a*sizeof(*out));if(a&&base[a-1]!=L'\\'&&base[a-1]!=L'/')out[a++]=L'\\';memcpy(out+a,leaf,(b+1)*sizeof(*out));return out;
}
static wchar_t *dap_dir(const wchar_t *path) {
    wchar_t *out=dap_wcopy(path);if(!out)return NULL;
    wchar_t *end=out+wcslen(out);while(end>out&&end[-1]!=L'\\'&&end[-1]!=L'/')--end;
    if(end==out){free(out);return NULL;}if(end>out+3)--end;*end=0;return out;
}
static wchar_t *dap_env(const wchar_t *key) {
    DWORD n=GetEnvironmentVariableW(key,NULL,0);if(!n||n>32767)return NULL;
    wchar_t *out=malloc((size_t)n*sizeof(*out));if(!out)return NULL;
    DWORD got=GetEnvironmentVariableW(key,out,n);if(!got||got>=n){free(out);return NULL;}return out;
}
static int dap_file(const wchar_t *path) {
    DWORD a=GetFileAttributesW(path);return a!=INVALID_FILE_ATTRIBUTES&&!(a&FILE_ATTRIBUTE_DIRECTORY);
}
static int dap_directory(const wchar_t *path) {
    DWORD a=GetFileAttributesW(path);return a!=INVALID_FILE_ATTRIBUTES&&(a&FILE_ATTRIBUTE_DIRECTORY);
}
static wchar_t *dap_resolve_exe(const char *program) {
    wchar_t *wide=dap_wide(program);if(!wide)return NULL;
    wchar_t *out=malloc(32768*sizeof(*out));if(!out){free(wide);return NULL;}
    DWORD n;
    if(wcschr(wide,L'\\')||wcschr(wide,L'/')||wcschr(wide,L':'))n=GetFullPathNameW(wide,32768,out,NULL);
    else n=SearchPathW(NULL,wide,L".exe",32768,out,NULL);
    free(wide);if(!n||n>=32768||!dap_file(out)){free(out);return NULL;}return out;
}
/* Read the actual PE import table without mapping executable code into vyxc.
   A matching pythonXY.dll or stable python3.dll basename is an ABI requirement, not a guess based
   on LLDB's advertised version. Reject malformed offsets and unbounded input. */
static const uint8_t *dap_rva(const uint8_t *data,size_t size,const IMAGE_SECTION_HEADER *sections,unsigned count,DWORD rva,size_t need) {
    for(unsigned i=0;i<count;++i){IMAGE_SECTION_HEADER row;memcpy(&row,sections+i,sizeof(row));
        if(rva<row.VirtualAddress)continue;size_t delta=(size_t)(rva-row.VirtualAddress);
        if(delta>row.SizeOfRawData||need>row.SizeOfRawData-delta)continue;
        size_t off=(size_t)row.PointerToRawData+delta;if(off<=size&&need<=size-off)return data+off;
    }return NULL;
}
static void dap_import_name(const uint8_t *data,size_t size,const IMAGE_SECTION_HEADER *sections,unsigned count,DWORD rva,char python[32],int *uses_lldb) {
    const uint8_t *name=dap_rva(data,size,sections,count,rva,1);if(!name)return;
    size_t remain=size-(size_t)(name-data),n=0;while(n<remain&&n<64&&name[n])++n;if(n==remain||n==64)return;
    if(uses_lldb&&n==11&&!_stricmp((const char *)name,"liblldb.dll"))*uses_lldb=1;
    if(python&&n>=11&&n<32&&!_strnicmp((const char *)name,"python",6)&&!_stricmp((const char *)name+n-4,".dll")){
        size_t j=6;while(j<n-4&&name[j]>='0'&&name[j]<='9')++j;
        if(j==n-4&&(j>=8||(j==7&&name[6]=='3'))){memcpy(python,name,n);python[n]=0;}
    }
}
static void dap_pe_imports(const wchar_t *path,WORD *machine,char python[32],int *uses_lldb) {
    HANDLE file=CreateFileW(path,GENERIC_READ,FILE_SHARE_READ|FILE_SHARE_DELETE,NULL,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,NULL);
    if(file==INVALID_HANDLE_VALUE)return;
    LARGE_INTEGER length;HANDLE map=NULL;const uint8_t *data=NULL;
    if(!GetFileSizeEx(file,&length)||length.QuadPart<(LONGLONG)sizeof(IMAGE_DOS_HEADER)||length.QuadPart>512LL*1024*1024)goto done;
    size_t size=(size_t)length.QuadPart;map=CreateFileMappingW(file,NULL,PAGE_READONLY,0,0,NULL);if(!map)goto done;
    data=MapViewOfFile(map,FILE_MAP_READ,0,0,0);if(!data)goto done;
    IMAGE_DOS_HEADER dos;memcpy(&dos,data,sizeof(dos));if(dos.e_magic!=IMAGE_DOS_SIGNATURE||dos.e_lfanew<0)goto done;
    size_t nt=(size_t)dos.e_lfanew;if(nt>size||size-nt<4+sizeof(IMAGE_FILE_HEADER))goto done;
    DWORD sig;memcpy(&sig,data+nt,4);if(sig!=IMAGE_NT_SIGNATURE)goto done;
    IMAGE_FILE_HEADER fh;memcpy(&fh,data+nt+4,sizeof(fh));if(machine)*machine=fh.Machine;
    size_t opt=nt+4+sizeof(fh);if(fh.SizeOfOptionalHeader<2||opt>size||fh.SizeOfOptionalHeader>size-opt)goto done;
    WORD magic;memcpy(&magic,data+opt,2);size_t directory=0;
    if(magic==IMAGE_NT_OPTIONAL_HDR64_MAGIC)directory=offsetof(IMAGE_OPTIONAL_HEADER64,DataDirectory);
    else if(magic==IMAGE_NT_OPTIONAL_HDR32_MAGIC)directory=offsetof(IMAGE_OPTIONAL_HEADER32,DataDirectory);else goto done;
    size_t sec=opt+fh.SizeOfOptionalHeader;if(sec>size||fh.NumberOfSections>96||fh.NumberOfSections>(size-sec)/sizeof(IMAGE_SECTION_HEADER))goto done;
    const IMAGE_SECTION_HEADER *sections=(const IMAGE_SECTION_HEADER *)(data+sec);
    size_t index=directory+IMAGE_DIRECTORY_ENTRY_IMPORT*sizeof(IMAGE_DATA_DIRECTORY);
    if(index+sizeof(IMAGE_DATA_DIRECTORY)<=fh.SizeOfOptionalHeader){
        IMAGE_DATA_DIRECTORY imports;memcpy(&imports,data+opt+index,sizeof(imports));
        if(imports.VirtualAddress)for(unsigned i=0;i<2048&&i<(imports.Size/sizeof(IMAGE_IMPORT_DESCRIPTOR))+1;++i){
            size_t off=(size_t)i*sizeof(IMAGE_IMPORT_DESCRIPTOR);if(off>UINT32_MAX-imports.VirtualAddress)break;
            const uint8_t *p=dap_rva(data,size,sections,fh.NumberOfSections,imports.VirtualAddress+(DWORD)off,sizeof(IMAGE_IMPORT_DESCRIPTOR));if(!p)break;
            IMAGE_IMPORT_DESCRIPTOR row;memcpy(&row,p,sizeof(row));if(!row.Name)break;dap_import_name(data,size,sections,fh.NumberOfSections,row.Name,python,uses_lldb);
        }
    }
    /* LLVM 23 delay-loads liblldb.dll on Windows. PE delay import records
       contain eight DWORDs; current x64/ARM64 binaries use RVA attributes. */
    index=directory+IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT*sizeof(IMAGE_DATA_DIRECTORY);
    if(index+sizeof(IMAGE_DATA_DIRECTORY)<=fh.SizeOfOptionalHeader){
        IMAGE_DATA_DIRECTORY delay;memcpy(&delay,data+opt+index,sizeof(delay));
        if(delay.VirtualAddress)for(unsigned i=0;i<2048&&i<(delay.Size/(8*sizeof(DWORD)))+1;++i){
            size_t off=(size_t)i*8*sizeof(DWORD);if(off>UINT32_MAX-delay.VirtualAddress)break;
            const uint8_t *p=dap_rva(data,size,sections,fh.NumberOfSections,delay.VirtualAddress+(DWORD)off,8*sizeof(DWORD));if(!p)break;
            DWORD row[8];memcpy(row,p,sizeof(row));if(!row[1])break;if(row[0]&1)dap_import_name(data,size,sections,fh.NumberOfSections,row[1],python,uses_lldb);
        }
    }
done:if(data)UnmapViewOfFile(data);if(map)CloseHandle(map);CloseHandle(file);
}
static int dap_python_valid(const wchar_t *home,const wchar_t *dll,WORD expected) {
    if(!home||!dap_directory(home))return 0;wchar_t *file=dap_join(home,dll);if(!file)return 0;
    WORD machine=0;if(dap_file(file))dap_pe_imports(file,&machine,NULL,NULL);free(file);
    if(!machine||machine!=expected)return 0;
    /* LLVM 23+ may import Python's stable ABI shim. An isolated runtime still
       needs its real versioned DLL, the same architecture and standard library. */
    if(!_wcsicmp(dll,L"python3.dll")){
        for(unsigned minor=11;minor<=19;++minor){wchar_t versioned[32];swprintf(versioned,32,L"python3%u.dll",minor);if(dap_python_valid(home,versioned,expected))return 1;}return 0;
    }
    wchar_t *stdlib=dap_join(home,L"Lib\\encodings\\__init__.py");int ok=stdlib&&dap_file(stdlib);free(stdlib);
    if(!ok){wchar_t zip[32];size_t n=wcslen(dll);if(n>=sizeof(zip)/sizeof(*zip))return 0;memcpy(zip,dll,(n+1)*sizeof(*zip));memcpy(zip+n-4,L".zip",5*sizeof(*zip));stdlib=dap_join(home,zip);ok=stdlib&&dap_file(stdlib);free(stdlib);}
    return ok;
}
static wchar_t *dap_python_from_env(const wchar_t *key,const wchar_t *dll,WORD machine) {
    wchar_t *value=dap_env(key);if(value&&!dap_python_valid(value,dll,machine)){free(value);value=NULL;}return value;
}
static wchar_t *dap_python_from_path(const wchar_t *dll,WORD machine) {
    wchar_t *path=dap_env(L"PATH");if(!path)return NULL;wchar_t *p=path,*found=NULL;
    while(*p){wchar_t *end=wcschr(p,L';');if(end)*end=0;size_t n=wcslen(p);if(n>1&&p[0]==L'"'&&p[n-1]==L'"'){p[n-1]=0;++p;}
        if(*p&&dap_python_valid(p,dll,machine)){found=dap_wcopy(p);break;}if(!end)break;p=end+1;}
    free(path);return found;
}
static wchar_t *dap_python_from_uv(const wchar_t *base,const wchar_t *version,const wchar_t *dll,WORD machine) {
    if(!base||!dap_directory(base))return NULL;wchar_t pattern[64];swprintf(pattern,64,L"cpython-%ls*-windows-*",version);
    wchar_t *spec=dap_join(base,pattern);if(!spec)return NULL;WIN32_FIND_DATAW data;HANDLE h=FindFirstFileW(spec,&data);free(spec);if(h==INVALID_HANDLE_VALUE)return NULL;
    wchar_t *found=NULL;do{if(!(data.dwFileAttributes&FILE_ATTRIBUTE_DIRECTORY))continue;wchar_t *candidate=dap_join(base,data.cFileName);
        if(candidate&&dap_python_valid(candidate,dll,machine)){if(!found||_wcsicmp(candidate,found)>0){free(found);found=candidate;candidate=NULL;}}free(candidate);
    }while(FindNextFileW(h,&data));FindClose(h);return found;
}
static wchar_t *dap_python_registry(const wchar_t *version,const wchar_t *dll,WORD machine) {
    wchar_t key[128];swprintf(key,128,L"Software\\Python\\PythonCore\\%ls\\InstallPath",version);
    HKEY roots[2]={HKEY_CURRENT_USER,HKEY_LOCAL_MACHINE};for(unsigned i=0;i<2;++i){wchar_t value[32768];DWORD length=sizeof(value);
        if(RegGetValueW(roots[i],key,NULL,RRF_RT_REG_SZ|RRF_RT_REG_EXPAND_SZ,NULL,value,&length)==ERROR_SUCCESS&&dap_python_valid(value,dll,machine))return dap_wcopy(value);}
    return NULL;
}
static wchar_t *dap_python_home(const wchar_t *adapter,const wchar_t *dll,WORD machine,int *bad_explicit) {
    wchar_t *v=dap_env(L"VYX_LLDB_PYTHON_HOME");if(v){if(dap_python_valid(v,dll,machine))return v;free(v);*bad_explicit=1;return NULL;}
    wchar_t *dir=dap_dir(adapter),*root=dir?dap_dir(dir):NULL,*candidate=root?dap_join(root,L"python"):NULL;
    if(candidate&&dap_python_valid(candidate,dll,machine)){free(dir);free(root);return candidate;}free(candidate);free(root);
    if(dir&&dap_python_valid(dir,dll,machine))return dir;free(dir);
    const wchar_t *keys[]={L"PYTHONHOME",L"CONDA_PREFIX",L"VIRTUAL_ENV"};for(unsigned i=0;i<3;++i){v=dap_python_from_env(keys[i],dll,machine);if(v)return v;}
    v=dap_python_from_path(dll,machine);if(v)return v;
    /* Stable ABI is not a specific CPython minor. Prefer known supported
       installed minors beginning at 3.11; never substitute a wrong exact ABI. */
    int stable=!_wcsicmp(dll,L"python3.dll");wchar_t version[16],compact[16];
    size_t n=wcslen(dll)-4;if(!stable&&(n<8||n>10))return NULL;
    for(unsigned minor=11;minor<=(stable?19:11);++minor){
        if(stable){swprintf(version,16,L"3.%u",minor);swprintf(compact,16,L"3%u",minor);}
        else{size_t digits=n-6;wmemcpy(compact,dll+6,digits);compact[digits]=0;version[0]=compact[0];version[1]=L'.';wmemcpy(version+2,compact+1,digits);}
        v=dap_python_registry(version,dll,machine);if(v)return v;
        wchar_t rel[64];swprintf(rel,64,L"Programs\\Python\\Python%ls",compact);
        wchar_t *local=dap_env(L"LOCALAPPDATA");candidate=local?dap_join(local,rel):NULL;free(local);
        if(candidate&&dap_python_valid(candidate,dll,machine))return candidate;free(candidate);
        wchar_t *uv=dap_env(L"UV_PYTHON_INSTALL_DIR");v=dap_python_from_uv(uv,version,dll,machine);free(uv);if(v)return v;
        wchar_t *roaming=dap_env(L"APPDATA");uv=roaming?dap_join(roaming,L"uv\\python"):NULL;free(roaming);
        v=dap_python_from_uv(uv,version,dll,machine);free(uv);if(v)return v;
    }return NULL;
}
static int dap_env_cmp(const void *a,const void *b){return _wcsicmp(*(const wchar_t *const *)a,*(const wchar_t *const *)b);}
static int dap_env_key(const wchar_t *entry,const wchar_t *key){size_t n=wcslen(key);return !_wcsnicmp(entry,key,n)&&entry[n]==L'=';}
static wchar_t *dap_python_environment(const wchar_t *home) {
    wchar_t *old=dap_env(L"PATH"),*dlls=dap_join(home,L"DLLs");const wchar_t *prior=old?old:L"";const wchar_t *extra=dlls&&dap_directory(dlls)?dlls:L"";
    size_t plen=wcslen(home)+wcslen(extra)+wcslen(prior)+9,hlen=wcslen(home)+12;
    wchar_t *path=malloc(plen*sizeof(*path)),*pyhome=malloc(hlen*sizeof(*pyhome));LPWCH original=GetEnvironmentStringsW();wchar_t *result=NULL;
    if(!path||!pyhome||!original)goto done;
    swprintf(path,plen,L"PATH=%ls;%ls%ls%ls",home,extra,*extra?L";":L"",prior);swprintf(pyhome,hlen,L"PYTHONHOME=%ls",home);
    size_t count=0;for(wchar_t *e=original;*e;e+=wcslen(e)+1)++count;
    const wchar_t **entries=malloc((count+3)*sizeof(*entries));if(!entries)goto done;count=0;
    for(wchar_t *e=original;*e;e+=wcslen(e)+1)if(!dap_env_key(e,L"PATH")&&!dap_env_key(e,L"PYTHONHOME")&&!dap_env_key(e,L"PYTHONDONTWRITEBYTECODE"))entries[count++]=e;
    /* Debugging must not mutate the verified SDK or an external Python tree. */
    entries[count++]=path;entries[count++]=pyhome;entries[count++]=L"PYTHONDONTWRITEBYTECODE=1";qsort(entries,count,sizeof(*entries),dap_env_cmp);
    size_t total=1;for(size_t i=0;i<count;++i){size_t n=wcslen(entries[i])+1;if(n>SIZE_MAX-total){free(entries);goto done;}total+=n;}
    result=malloc(total*sizeof(*result));if(result){wchar_t *out=result;for(size_t i=0;i<count;++i){size_t n=wcslen(entries[i])+1;memcpy(out,entries[i],n*sizeof(*out));out+=n;}*out=0;}free(entries);
done:if(original)FreeEnvironmentStringsW(original);free(path);free(pyhome);free(old);free(dlls);return result;
}
/* Resolve only the selected debugger, and add the selected ABI-compatible
   Python root to the child's environment. Do not alter LSP or debuggees'
   parent environment or assume a particular drive/installation. */
static int dap_prepare_windows(const char *program,wchar_t **application,wchar_t **environment) {
    *environment=NULL;*application=dap_resolve_exe(program);if(!*application)return 0;
    WORD machine=0;char python[32]={0};int uses_lldb=0;dap_pe_imports(*application,&machine,python,&uses_lldb);
    if(uses_lldb&&!python[0]){wchar_t *dir=dap_dir(*application),*lib=dir?dap_join(dir,L"liblldb.dll"):NULL;if(lib)dap_pe_imports(lib,NULL,python,NULL);free(lib);free(dir);}
    if(!python[0])return 1;
    wchar_t *dll=dap_wide(python);int bad=0;wchar_t *home=dll?dap_python_home(*application,dll,machine,&bad):NULL;free(dll);
    if(!home){fprintf(stderr,"vyxc: DAP adapter %s requires %s; %s. Select an ABI-matched Python runtime with VYX_LLDB_PYTHON_HOME, or use a complete debugger SDK.\n",program,python,bad?"configured Python home is incompatible":"no compatible Python home was found");free(*application);*application=NULL;return 0;}
    *environment=dap_python_environment(home);free(home);if(!*environment){free(*application);*application=NULL;return 0;}return 1;
}
static void dap_windows_exit(uint32_t code){
    if(code==0xc0000135u)fprintf(stderr,"vyxc: DAP debugger failed to load a required DLL (Windows 0xC0000135). Check its Python/runtime dependencies or use a complete debugger SDK.\n");
    else if(code==0xc06d007eu)fprintf(stderr,"vyxc: DAP debugger failed to delay-load a required DLL (Windows 0xC06D007E). Check its Python/runtime dependencies or use a complete debugger SDK.\n");
    else if(code==0xc0000409u)fprintf(stderr,"vyxc: DAP debugger crashed before or during the session (Windows 0xC0000409). An adapter failing at initialize on official LLVM 22.1.0-22.1.4 needs the upstream startup fix (22.1.5+; LLVM issue #193971). If the DAP disconnect response already arrived, this is a separate adapter shutdown failure; inspect the reported exit status.\n");
}
#endif
