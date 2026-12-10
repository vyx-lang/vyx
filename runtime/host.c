/* Platform file, process and toolchain adapters for the bootstrap compiler. */
#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include "config.h"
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
#include <process.h>
#else
#include <dirent.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <signal.h>
#include <spawn.h>
#include <sys/wait.h>
#include <unistd.h>
extern char **environ;
#endif

extern int boot_vec_new(void);
extern int boot_vec_len(int);
extern int boot_vec_get(int, int);
extern int boot_vec_push(int, int);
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
static char *as_string(int id) {
    int len = boot_vec_len(id); char *s = resize(NULL, (size_t)len + 1, 1);
    for (int i = 0; i < len; ++i) {
        int c = boot_vec_get(id, i);
        if (!c) fatal("embedded NUL in path or argument");
        s[i] = (char)c;
    }
    s[len] = 0; return s;
}

static VyxMlirTransform mlir_transform(void) {
    static VyxMlirTransform transform;
    if (transform) return transform;
    const char *path = getenv("VYX_MLIR_LIBRARY");
    if (!path || !*path) path = VYX_MLIR_LIBRARY;
#ifdef _WIN32
    DWORD length = GetFullPathNameA(path, 0, NULL, NULL);
    if (!length) file_error(path);
    char *absolute = resize(NULL, length, 1);
    if (!GetFullPathNameA(path, length, absolute, NULL)) file_error(path);
    HMODULE module = LoadLibraryExA(absolute, NULL,
        LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
    if (module) transform = (VyxMlirTransform)GetProcAddress(module, "vyx_mlir_transform_v1");
    DWORD error = GetLastError();
    free(absolute);
    if (!transform) {
        fprintf(stderr, "vyxc: cannot load MLIR 18 SDK binding %s (Windows error %lu)\n",
                path, (unsigned long)error);
        exit(1);
    }
#else
    void *module = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    if (module) transform = (VyxMlirTransform)dlsym(module, "vyx_mlir_transform_v1");
    if (!transform) {
        fprintf(stderr, "vyxc: cannot load MLIR 18 SDK binding %s: %s\n", path, dlerror());
        exit(1);
    }
#endif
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

static VyxMlirRecipe mlir_recipe(int row) {
    VyxMlirRecipe recipe = {.name = mlir_bytes(boot_vec_get(row, 0))};
    int attribute = boot_vec_get(row, 1);
    if (attribute) {
        recipe.attribute_kind = boot_vec_get(attribute, 0);
        recipe.key = mlir_bytes(boot_vec_get(attribute, 1));
        if (recipe.attribute_kind == VYX_MLIR_SYMBOL_ATTRIBUTE)
            recipe.symbol = mlir_bytes(boot_vec_get(attribute, 2));
        else recipe.integer = boot_vec_get(attribute, 2);
    }
    return recipe;
}

int rt_mlir_transform(int input, int pipeline, int strings, int imports, int exports, int operations, int format) {
    VyxMlirTransform transform = mlir_transform();
    char *passes = as_string(pipeline);
    int count = boot_vec_len(strings);
    VyxMlirBytes *literals = count ? resize(NULL, (size_t)count, sizeof *literals) : NULL;
    for (int i = 0; i < count; ++i) literals[i] = mlir_bytes(boot_vec_get(strings, i));
    int recipe_count = boot_vec_len(operations);
    VyxMlirRecipe *recipes = recipe_count ? resize(NULL, (size_t)recipe_count, sizeof *recipes) : NULL;
    for (int i = 0; i < recipe_count; ++i) recipes[i] = mlir_recipe(boot_vec_get(operations, i));
    VyxMlirInput request = {
        .source = mlir_bytes(input), .imports = mlir_bytes(imports), .exports = mlir_bytes(exports),
        .literals = literals, .literal_count = (size_t)count,
        .recipes = recipes, .recipe_count = (size_t)recipe_count,
    };
    int output = boot_vec_new();
    int ok = transform(&request, passes, format, mlir_output, &output);
    for (int i = 0; i < recipe_count; ++i) {
        free((void *)recipes[i].name.data);
        free((void *)recipes[i].key.data);
        free((void *)recipes[i].symbol.data);
    }
    free(recipes);
    for (int i = 0; i < count; ++i) free((void *)literals[i].data);
    free(literals);
    free(passes);
    free((void *)request.source.data);
    free((void *)request.imports.data);
    free((void *)request.exports.data);
    if (!ok) fatal("MLIR SDK rejected the generated module");
    return output;
}
/* The lexer has already validated the decimal spelling. Each conversion
   rounds directly to its destination precision in the C startup locale. */
float rt_parse_f32(int digits) {
    char *s = as_string(digits);
    float value = strtof(s, NULL);
    free(s);
    return value;
}
double rt_parse_f64(int digits) {
    char *s = as_string(digits);
    double value = strtod(s, NULL);
    free(s);
    return value;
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
FILE *rt_host_open(int path, int writing) {
    char *name = as_string(path);
    FILE *stream = fopen(name, writing ? "wb" : "rb");
    if (!stream) file_error(name);
    free(name);
    return stream;
}
void rt_host_file_error(int path) { file_error(as_string(path)); }
/* Publish a finished binary in one rename, on the destination filesystem. */
int rt_atomic_write(int path, int data) {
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
    int count = boot_vec_len(data);
    for (int i = 0; ok && i < count; ++i)
        ok = fputc(boot_vec_get(data, i), out) != EOF;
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
        VYX_DCI_DIRECT, VYX_PROJECT, VYX_CMAKE, VYX_WEB, VYX_LLI};
    static const char *keys[] = {"VYX_MLIR_OPT","VYX_MLIR_TRANSLATE","VYX_CLANG","VYX_RUNTIME","VYX_PYTHON","VYX_DCI_DIRECT","VYX_PROJECT","VYX_CMAKE","VYX_WEB","VYX_LLI"};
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

/* Start native backend tools before waiting. The producer writes only to its
   immediate consumer. Parent-owned pipe ends never survive a child exec. */
#ifdef _WIN32
typedef HANDLE PipeEnd;
typedef HANDLE Child;
#define NO_PIPE NULL
static void close_end(PipeEnd end) { if (end) CloseHandle(end); }
static int make_pipe(PipeEnd ends[2]) { return CreatePipe(&ends[0], &ends[1], NULL, 65536) != 0; }

static HANDLE child_stream(HANDLE stream, DWORD access) {
    HANDLE dup = NULL;
    if (stream && stream != INVALID_HANDLE_VALUE) {
        if (DuplicateHandle(GetCurrentProcess(), stream, GetCurrentProcess(), &dup,
                            0, TRUE, DUPLICATE_SAME_ACCESS)) return dup;
        if (GetLastError() != ERROR_INVALID_HANDLE) return NULL;
    }
    SECURITY_ATTRIBUTES sa = {sizeof(sa), NULL, TRUE};
    dup = CreateFileA("NUL", access, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa,
                      OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    return dup == INVALID_HANDLE_VALUE ? NULL : dup;
}
static int launch_stage(char **argv, PipeEnd in, PipeEnd out, Child *child) {
    STARTUPINFOEXA si = {0};
    PROCESS_INFORMATION pi = {0};
    HANDLE handles[] = {
        child_stream(in ? in : GetStdHandle(STD_INPUT_HANDLE), GENERIC_READ),
        child_stream(out ? out : GetStdHandle(STD_OUTPUT_HANDLE), GENERIC_WRITE),
        child_stream(GetStdHandle(STD_ERROR_HANDLE), GENERIC_WRITE)
    };
    si.StartupInfo.cb = sizeof(si);
    si.StartupInfo.dwFlags = STARTF_USESTDHANDLES;
    si.StartupInfo.hStdInput = handles[0]; si.StartupInfo.hStdOutput = handles[1];
    si.StartupInfo.hStdError = handles[2];
    SIZE_T size = 0;
    InitializeProcThreadAttributeList(NULL, 1, 0, &size);
    si.lpAttributeList = resize(NULL, size, 1);
    BOOL initialized = InitializeProcThreadAttributeList(si.lpAttributeList, 1, 0, &size);
    BOOL ok = FALSE;
    if (initialized && handles[0] && handles[1] && handles[2] &&
        UpdateProcThreadAttribute(si.lpAttributeList, 0, PROC_THREAD_ATTRIBUTE_HANDLE_LIST,
                                  handles, sizeof(handles), NULL, NULL)) {
        size_t length = 0;
        for (int i = 0; argv[i]; ++i) length += strlen(argv[i])*2 + 4;
        char *line = resize(NULL, length, 1), *p = line;
        for (int i = 0; argv[i]; ++i) {
            char *arg = quote(argv[i]);
            if (i) *p++ = ' ';
            size_t len = strlen(arg); memcpy(p, arg, len); p += len; free(arg);
        }
        *p = 0;
        ok = CreateProcessA(NULL, line, NULL, NULL, TRUE, EXTENDED_STARTUPINFO_PRESENT,
                            NULL, NULL, &si.StartupInfo, &pi);
        free(line);
    }
    if (initialized) DeleteProcThreadAttributeList(si.lpAttributeList);
    free(si.lpAttributeList);
    for (int i = 0; i < 3; ++i) close_end(handles[i]);
    if (ok) { CloseHandle(pi.hThread); *child = pi.hProcess; }
    return ok != 0;
}
static void stop_child(Child child) { TerminateProcess(child, 1); }
static int finish_child(Child child) {
    DWORD code = 1;
    if (WaitForSingleObject(child, INFINITE) == WAIT_OBJECT_0) GetExitCodeProcess(child, &code);
    CloseHandle(child); return code == 0;
}
#else
typedef int PipeEnd;
typedef pid_t Child;
#define NO_PIPE (-1)
static void close_end(PipeEnd end) { if (end >= 0) close(end); }
static int make_pipe(PipeEnd ends[2]) {
    if (pipe(ends) < 0) return 0;
    for (int i = 0; i < 2; ++i) {
        /* Keep file actions valid even if the caller closed a standard fd. */
        if (ends[i] <= STDERR_FILENO) {
            int fd = fcntl(ends[i], F_DUPFD_CLOEXEC, STDERR_FILENO + 1);
            if (fd < 0) goto fail;
            close(ends[i]); ends[i] = fd;
        } else if (fcntl(ends[i], F_SETFD, FD_CLOEXEC) < 0) goto fail;
    }
    return 1;
fail:
    close(ends[0]); close(ends[1]); return 0;
}
static int launch_stage(char **argv, PipeEnd in, PipeEnd out, Child *child) {
    posix_spawn_file_actions_t actions;
    if (posix_spawn_file_actions_init(&actions)) return 0;
    int rc = 0;
    if (in != NO_PIPE) rc = posix_spawn_file_actions_adddup2(&actions, in, STDIN_FILENO);
    if (!rc && out != NO_PIPE) rc = posix_spawn_file_actions_adddup2(&actions, out, STDOUT_FILENO);
    if (!rc) rc = posix_spawnp(child, argv[0], &actions, NULL, argv, environ);
    posix_spawn_file_actions_destroy(&actions); return !rc;
}
static void stop_child(Child child) { kill(child, SIGKILL); }
static int finish_child(Child child) {
    int status; pid_t rc;
    do { rc = waitpid(child, &status, 0); } while (rc < 0 && errno == EINTR);
    return rc == child && WIFEXITED(status) && WEXITSTATUS(status) == 0;
}
#endif
int rt_run_pipeline(int commands) {
    int count = boot_vec_len(commands);
    if (!count) fatal("empty tool pipeline");
    if (count == 1) return run_tool(boot_vec_get(commands, 0), 1);
    Child *children = resize(NULL, count, sizeof *children);
    int started = 0, failed = -1;
    PipeEnd input = NO_PIPE;
    for (int i = 0; i < count; ++i) {
        PipeEnd ends[2] = {NO_PIPE, NO_PIPE};
        if (i+1 < count && !make_pipe(ends)) { failed = i; break; }
        int args = boot_vec_get(commands, i), n = boot_vec_len(args);
        char **argv = resize(NULL, (size_t)n+1, sizeof *argv);
        for (int j = 0; j < n; ++j) argv[j] = as_string(boot_vec_get(args, j));
        argv[n] = NULL;
        int ok = n && launch_stage(argv, input, ends[1], &children[i]);
        for (int j = 0; j < n; ++j) free(argv[j]);
        free(argv); close_end(input); close_end(ends[1]); input = ends[0];
        if (!ok) { failed = i; break; }
        ++started;
    }
    close_end(input);
    if (failed >= 0) for (int i = 0; i < started; ++i) stop_child(children[i]);
    for (int i = 0; i < started; ++i) {
        if (!finish_child(children[i]) && failed < 0) failed = i;
    }
    free(children);
    if (failed >= 0) fatal(as_string(boot_vec_get(boot_vec_get(commands, failed), 0)));
    return 0;
}

int rt_run(int args) { return run_tool(args, 1); }
int rt_run_status(int args) { return run_tool(args, 0); }
