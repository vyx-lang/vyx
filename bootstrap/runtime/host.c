/* Platform file, process and toolchain adapters for the bootstrap compiler. */
#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include "config.h"
#include "boot_vec.h"
#include "mlir/sdk.h"
#include <errno.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <direct.h>
#include <process.h>
#else
#include <dirent.h>
#include <dlfcn.h>
#include <spawn.h>
#include <sys/wait.h>
#include <unistd.h>
extern char **environ;
#endif

static void fatal(const char *why) { fprintf(stderr, "vyxc: %s\n", why); exit(1); }
static void file_error(const char *path) { perror(path); exit(1); }
static void *resize(void *p, size_t count, size_t size) {
    if (count > SIZE_MAX / size) fatal("allocation too large");
    void *q = realloc(p, count * size);
    if (!q) fatal("out of memory");
    return q;
}
static int bytes(const char *s, size_t n) {
    if (n > INT_MAX) fatal("byte sequence too large");
    int id = boot_vec_new();
    for (size_t i = 0; i < n; ++i) boot_vec_push(id, (unsigned char)s[i]);
    return id;
}
static int string(const char *s) { return bytes(s, strlen(s)); }
int rt_target_triple(void) {
    const char *target = getenv("VYX_TARGET_TRIPLE");
    return string(target && *target ? target : VYX_HOST_TRIPLE);
}
int rt_host_llvm_profile(int layout) {
    return string(layout ? VYX_HOST_LLVM_LAYOUT : VYX_HOST_TRIPLE);
}
static char *as_string(int id) {
    int len = boot_vec_len(id); char *s = resize(NULL, (size_t)len + 1, 1);
    for (int i = 0; i < len; ++i) {
        int c = boot_vec_get(id, i);
        if (!c) fatal("embedded NUL in path or argument");
        s[i] = (char)c;
    }
    s[len] = 0; return s;
}

static void *mlir_symbol(const char *default_path, const char *symbol) {
    const char *path = getenv("VYX_MLIR_LIBRARY");
    if (!path || !*path) path = default_path;
    void *entry = NULL;
#ifdef _WIN32
    DWORD length = GetFullPathNameA(path, 0, NULL, NULL);
    if (!length) file_error(path);
    char *absolute = resize(NULL, length, 1);
    if (!GetFullPathNameA(path, length, absolute, NULL)) file_error(path);
    HMODULE module = LoadLibraryExA(absolute, NULL,
        LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
    if (module) entry = (void *)GetProcAddress(module, symbol);
    DWORD error = GetLastError();
    free(absolute);
    if (!entry) {
        fprintf(stderr, "vyxc: cannot load MLIR 18 SDK binding %s (Windows error %lu)\n",
                path, (unsigned long)error);
        exit(1);
    }
#else
    void *module = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    if (module) entry = dlsym(module, symbol);
    if (!entry) {
        fprintf(stderr, "vyxc: cannot load MLIR 18 SDK binding %s: %s\n", path, dlerror());
        exit(1);
    }
#endif
    return entry;
}

static VyxMlirTransform mlir_transform(void) {
    static VyxMlirTransform transform;
    if (!transform) transform = (VyxMlirTransform)mlir_symbol(VYX_MLIR_LIBRARY, "vyx_mlir_transform_v2");
    return transform;
}

static void mlir_output(const char *data, size_t size, void *opaque) {
    int output = *(int *)opaque;
    for (size_t i = 0; i < size; ++i) boot_vec_push(output, (unsigned char)data[i]);
}

static VyxMlirBytes mlir_bytes(int vector) {
    if (!vector) return (VyxMlirBytes){NULL, 0};
    int size = boot_vec_len(vector);
    char *data = resize(NULL, (size_t)size + 1, 1);
    for (int i = 0; i < size; ++i) data[i] = (char)boot_vec_get(vector, i);
    data[size] = 0;
    return (VyxMlirBytes){data, (size_t)size};
}

static VyxMlirWords mlir_words(int vector) {
    return (VyxMlirWords){boot_vec_data(vector), (size_t)boot_vec_len(vector)};
}

int rt_mlir_transform(int operations, int pipeline, int imports, int exports, int adapters, int format) {
    VyxMlirTransform transform = mlir_transform();
    char *passes = as_string(pipeline);
    VyxMlirInput request = {
        .operations = operations, .read = mlir_words, .adapters = mlir_bytes(adapters),
        .imports = mlir_bytes(imports), .exports = mlir_bytes(exports),
    };
    int output = boot_vec_new();
    int ok = transform(&request, passes, format, mlir_output, &output);
    free(passes);
    free((void *)request.adapters.data);
    free((void *)request.imports.data);
    free((void *)request.exports.data);
    if (!ok) fatal("MLIR SDK rejected the generated module");
    return output;
}

int rt_llvm_optimize(int input, int output, int passes, int triple, int layout, int flags) {
    static VyxLlvmOptimize optimize;
    if (!optimize) optimize = (VyxLlvmOptimize)mlir_symbol(VYX_OPT_LIBRARY, "vyx_llvm_optimize_v1");
    char *source = as_string(input), *target = as_string(output), *pipeline = as_string(passes);
    char *target_triple = triple ? as_string(triple) : NULL;
    char *data_layout = layout ? as_string(layout) : NULL;
    int result = optimize(source, target, pipeline, target_triple ? target_triple : "",
                          data_layout ? data_layout : "", flags & 1, flags & 2);
    free(source);
    free(target);
    free(pipeline);
    free(target_triple);
    free(data_layout);
    return result;
}
int rt_mlir_optimize_file(int input, int output, int passes, int llvm) {
    VyxMlirOptimizeFile optimize = (VyxMlirOptimizeFile)mlir_symbol(VYX_OPT_LIBRARY, "vyx_mlir_optimize_file_v1");
    char *source = as_string(input), *target = as_string(output), *pipeline = as_string(passes);
    int result = optimize(source, target, pipeline, llvm);
    free(source);
    free(target);
    free(pipeline);
    return result;
}
char *rt_host_string(int id) { return as_string(id); }
int rt_host_text(const char *s) { return string(s); }
/* A project cross-build probes these ABI values with its target Clang. */
static int target_layout(int index, int native) {
    static int initialized, layout[9];
    if (!initialized) {
        const char *spec = getenv("VYX_TARGET_LAYOUT");
        if (spec && *spec) {
            char extra;
            if (sscanf(spec, "%d,%d,%d,%d,%d,%d,%d,%d,%d%c",
                       &layout[0], &layout[1], &layout[2], &layout[3], &layout[4],
                       &layout[5], &layout[6], &layout[7], &layout[8], &extra) != 9)
                fatal("invalid target data layout");
            initialized = 2;
        } else initialized = 1;
    }
    return initialized == 2 ? layout[index] : native;
}
int rt_pointer_bits(void) { return target_layout(0, (int)(sizeof(void *) * 8)); }
int rt_pointer_align(void) { return target_layout(1, _Alignof(void *)); }
int rt_integer_align(int bytes) {
    switch (bytes) {
    case 1: return target_layout(2, _Alignof(uint8_t));
    case 2: return target_layout(3, _Alignof(uint16_t));
    case 4: return target_layout(4, _Alignof(uint32_t));
    case 8: return target_layout(5, _Alignof(uint64_t));
    default: fatal("unsupported integer width"); return 0;
    }
}
int rt_float_align(int bytes) {
    return bytes == 4 ? target_layout(6, _Alignof(float)) : target_layout(7, _Alignof(double));
}

int rt_windows(void) {
#ifdef _WIN32
    return target_layout(8, 1);
#else
    return target_layout(8, 0);
#endif
}
/* Enumerate candidate files only. Module identity is read by the Vyx lexer. */
static char *child_path(const char *dir, const char *name) {
    size_t n = strlen(dir), m = strlen(name);
    if (n > SIZE_MAX - m - 2) fatal("path too long");
    char *path = resize(NULL, n + m + 2, 1);
    memcpy(path, dir, n);
    path[n] = '/';
    memcpy(path + n + 1, name, m + 1);
    return path;
}
static int is_interface_file(const char *name) {
    size_t len = strlen(name);
    return len >= 4 && strcmp(name + len - 4, ".vyi") == 0;
}
static void collect_interfaces(const char *dir, int files) {
#ifdef _WIN32
    WIN32_FIND_DATAA entry;
    char *pattern = child_path(dir, "*");
    HANDLE search = FindFirstFileA(pattern, &entry);
    free(pattern);
    if (search == INVALID_HANDLE_VALUE) {
        if (GetLastError() == ERROR_FILE_NOT_FOUND) return;
        fatal(dir);
    }
    do {
        const char *name = entry.cFileName;
        if (!strcmp(name, ".") || !strcmp(name, "..")) continue;
        if (entry.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) continue;
        char *path = child_path(dir, name);
        if (entry.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) collect_interfaces(path, files);
        else if (is_interface_file(name)) boot_vec_push(files, string(path));
        free(path);
    } while (FindNextFileA(search, &entry));
    if (GetLastError() != ERROR_NO_MORE_FILES) fatal(dir);
    FindClose(search);
#else
    DIR *directory = opendir(dir);
    if (!directory) file_error(dir);
    for (;;) {
        errno = 0;
        struct dirent *entry = readdir(directory);
        if (!entry) { if (errno) file_error(dir); break; }
        const char *name = entry->d_name;
        if (!strcmp(name, ".") || !strcmp(name, "..")) continue;
        char *path = child_path(dir, name);
        struct stat st;
        if (lstat(path, &st) != 0) file_error(path);
        if (S_ISDIR(st.st_mode)) collect_interfaces(path, files);
        else if (S_ISREG(st.st_mode) && is_interface_file(name)) boot_vec_push(files, string(path));
        free(path);
    }
    closedir(directory);
#endif
}
int rt_interface_files(int directory) {
    char *dir = as_string(directory);
    int files = boot_vec_new();
    collect_interfaces(dir, files);
    free(dir);
    return files;
}
/* Publish a finished binary in one rename, on the destination filesystem. */
static int publish(int path, int data, FILE *input) {
    char *dst = as_string(path);
#ifdef _WIN32
    char *dir = _strdup(dst);
    if (!dir) fatal("out of memory");
    char *slash = strrchr(dir, '/'), *back = strrchr(dir, '\\');
    if (back && (!slash || back > slash)) slash = back;
    if (slash) slash[1] = 0;
    char temp[MAX_PATH];
    if (!GetTempFileNameA(slash ? dir : ".", "vyx", 0, temp)) file_error(dst);
    free(dir);
    FILE *out = fopen(temp, "wb");
#else
    size_t size = strlen(dst) + sizeof ".XXXXXX";
    char *temp = resize(NULL, size, 1);
    snprintf(temp, size, "%s.XXXXXX", dst);
    int fd = mkstemp(temp);
    if (fd < 0) file_error(dst);
    FILE *out = fdopen(fd, "wb");
#endif
    int ok = out != NULL;
    if (input) {
        unsigned char buffer[65536];
        size_t count;
        while (ok && (count = fread(buffer, 1, sizeof buffer, input)) != 0)
            ok = fwrite(buffer, 1, count, out) == count;
        if (ferror(input)) ok = 0;
#ifndef _WIN32
        struct stat info;
        if (ok) ok = !fstat(fileno(input), &info) && !chmod(temp, info.st_mode & 0777);
#endif
    } else {
        int count = boot_vec_len(data);
        for (int i = 0; ok && i < count; ++i)
            ok = fputc(boot_vec_get(data, i), out) != EOF;
    }
    if (out && fclose(out)) ok = 0;
#ifdef _WIN32
    if (ok) ok = MoveFileExA(temp, dst, MOVEFILE_REPLACE_EXISTING) != 0;
#else
    if (ok) ok = rename(temp, dst) == 0;
#endif
    if (!ok) { remove(temp); file_error(dst); }
#ifndef _WIN32
    free(temp);
#endif
    free(dst); return 0;
}
int rt_atomic_write(int path, int data) { return publish(path, data, NULL); }
int rt_atomic_copy(int source, int destination) {
    char *path = as_string(source);
    FILE *input = fopen(path, "rb");
    if (!input) file_error(path);
    int result = publish(destination, 0, input);
    fclose(input);
    free(path);
    return result;
}
int rt_remove_temporary(int path, int directory) {
    char *name = as_string(path);
#ifdef _WIN32
    int result = directory ? _rmdir(name) : remove(name);
#else
    int result = directory ? rmdir(name) : remove(name);
#endif
    free(name);
    return result;
}
int rt_same_path(int a, int b) {
    char *x = as_string(a), *y = as_string(b); int same = 0;
#ifdef _WIN32
    HANDLE h1 = CreateFileA(x,0,7,NULL,OPEN_EXISTING,0,NULL);
    HANDLE h2 = CreateFileA(y,0,7,NULL,OPEN_EXISTING,0,NULL);
    BY_HANDLE_FILE_INFORMATION i,j;
    if (GetFileInformationByHandle(h1,&i) && GetFileInformationByHandle(h2,&j))
        same = i.dwVolumeSerialNumber == j.dwVolumeSerialNumber &&
               i.nFileIndexHigh == j.nFileIndexHigh && i.nFileIndexLow == j.nFileIndexLow;
    if (h1 != INVALID_HANDLE_VALUE) CloseHandle(h1);
    if (h2 != INVALID_HANDLE_VALUE) CloseHandle(h2);
#else
    struct stat i,j;
    same = !stat(x,&i) && !stat(y,&j) && i.st_dev == j.st_dev && i.st_ino == j.st_ino;
#endif
    free(x); free(y); return same;
}
int rt_copy(int src, int dst) {
    char *s = as_string(src), *d = as_string(dst);
    FILE *in = fopen(s,"rb"); if (!in) file_error(s);
    FILE *out = fopen(d,"wb"); if (!out) file_error(d);
    unsigned char buf[65536]; size_t n;
    while ((n = fread(buf,1,sizeof buf,in)) > 0)
        if (fwrite(buf,1,n,out) != n) file_error(d);
    if (ferror(in) || fclose(out)) file_error(d);
#ifndef _WIN32
    struct stat st; if (fstat(fileno(in),&st) || chmod(d,st.st_mode & 0777)) file_error(d);
#endif
    fclose(in); free(s); free(d); return 0;
}
static char **temps;
static size_t ntemps, temp_capacity;
static void cleanup(void) {
    while (ntemps) { char *p = temps[--ntemps]; remove(p); free(p); }
    free(temps);
}
int rt_temp(void) {
    if (!ntemps) atexit(cleanup);
    if (ntemps == temp_capacity) {
        temp_capacity = temp_capacity ? temp_capacity * 2 : 8;
        temps = resize(temps, temp_capacity, sizeof *temps);
    }
#ifdef _WIN32
    char base[MAX_PATH], path[MAX_PATH];
    if (!GetTempPathA(MAX_PATH,base) || !GetTempFileNameA(base,"vyx",0,path)) fatal("cannot create temporary file");
#else
    char path[] = "/tmp/vyxc-XXXXXX"; int fd = mkstemp(path); if (fd < 0) file_error(path); close(fd);
#endif
    int id = string(path); temps[ntemps++] = as_string(id); return id;
}
int rt_tool(int which) {
    static const char *defaults[] = {MLIR_OPT, MLIR_TRANSLATE, CLANG, VYX_RUNTIME,
#ifdef _WIN32
        "python",
#else
        "python3",
#endif
        VYX_DCI_DIRECT, VYX_PROJECT, VYX_CMAKE, VYX_WEB, VYX_LLI, VYX_AR, VYX_WASM_LD};
    static const char *keys[] = {"VYX_MLIR_OPT","VYX_MLIR_TRANSLATE","VYX_CLANG","VYX_RUNTIME","VYX_PYTHON","VYX_DCI_DIRECT","VYX_PROJECT","VYX_CMAKE","VYX_WEB","VYX_LLI","VYX_AR","VYX_WASM_LD"};
    if (which < 0 || (size_t)which >= sizeof(defaults)/sizeof(*defaults)) fatal("unknown tool");
    const char *s = getenv(keys[which]); return string(s && *s ? s : defaults[which]);
}
#ifdef _WIN32
static char *quote(const char *s) {
    char *out = resize(NULL, strlen(s)*2 + 3, 1), *p = out;
    *p++ = '"';
    while (*s) {
        size_t slashes = 0;
        while (*s == '\\') { ++slashes; ++s; }
        size_t n = (*s == '"' || !*s) ? slashes*2 : slashes;
        while (n--) *p++ = '\\';
        if (*s == '"') *p++ = '\\';
        if (*s) *p++ = *s++;
    }
    *p++ = '"'; *p = 0; return out;
}
#endif
static int run_tool(int args, int checked) {
    int n = boot_vec_len(args); if (!n) fatal("empty tool command");
    char **argv = resize(NULL, (size_t)n+1, sizeof *argv);
    for (int i = 0; i < n; ++i) argv[i] = as_string(boot_vec_get(args,i));
    argv[n] = NULL;
    char *program = argv[0];
#ifdef _WIN32
    for (int i = 0; i < n; ++i) {
        char *raw = argv[i]; argv[i] = quote(raw); if (i) free(raw);
    }
    intptr_t status = _spawnvp(_P_WAIT,program,(const char *const *)argv);
    if (status == -1) file_error(program);
    if (checked && status) fatal(program);
    int result = (int)status;
    free(program);
#else
    pid_t pid; int rc = posix_spawnp(&pid,program,NULL,NULL,argv,environ);
    if (rc) { errno = rc; file_error(program); }
    int status;
    while (waitpid(pid,&status,0) < 0) if (errno != EINTR) file_error(program);
    int result = WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
    if (checked && result) fatal(program);
#endif
    for (int i = 0; i < n; ++i) free(argv[i]);
    free(argv); return result;
}

int rt_run(int args) { return run_tool(args, 1); }
int rt_run_status(int args) { return run_tool(args, 0); }
