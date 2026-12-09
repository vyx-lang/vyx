/* Process-local integer vectors and host I/O. The compiler supplies all language
   semantics and constructs tool argument vectors in Vyx. */
#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include "config.h"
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
#include <spawn.h>
#include <sys/wait.h>
#include <unistd.h>
extern char **environ;
#endif

typedef struct { int *data; int len, cap, readonly; } Vector;
static Vector *vectors;
static int count, capacity;
static void fatal(const char *why) { fprintf(stderr, "vyxc: %s\n", why); exit(1); }
static void file_error(const char *path) { perror(path); exit(1); }
static void *resize(void *p, size_t count, size_t size) {
    if (count > SIZE_MAX / size) fatal("allocation too large");
    void *q = realloc(p, count * size);
    if (!q) fatal("out of memory");
    return q;
}
static int grow(int n) {
    if (n >= INT_MAX / 2) fatal("vector too large");
    return n ? n * 2 : 16;
}
int rt_vec(void) {
    if (count + 1 >= capacity) {
        capacity = grow(capacity);
        vectors = resize(vectors, capacity, sizeof *vectors);
    }
    vectors[++count] = (Vector){0};
    return count;
}
static Vector *vec(int id) {
    if (id < 1 || id > count) fatal("invalid buffer");
    return &vectors[id];
}
static Vector *writable(int id) {
    Vector *v = vec(id);
    if (v->readonly) fatal("cannot modify literal bytes");
    return v;
}
static void reserve(Vector *v, int n) {
    if (n <= v->cap) return;
    int cap = grow(v->cap);
    if (cap < n) cap = n;
    v->data = resize(v->data, cap, sizeof(int));
    v->cap = cap;
}
int rt_len(int v) { return vec(v)->len; }
int rt_get(int v, int i) {
    Vector *a = vec(v);
    if (i < 0 || i >= a->len) fatal("buffer index out of range");
    return a->data[i];
}
int rt_set(int v, int i, int val) {
    Vector *a = writable(v);
    if (i < 0 || i >= a->len) fatal("buffer index out of range");
    a->data[i] = val; return 0;
}
int rt_push(int v, int val) {
    Vector *a = writable(v);
    if (a->len == INT_MAX) fatal("buffer too large");
    reserve(a, a->len + 1); a->data[a->len++] = val; return 0;
}
int rt_trim(int v, int len) {
    Vector *a = writable(v);
    if (len < 0 || len > a->len) fatal("invalid buffer length");
    a->len = len; return 0;
}
int rt_append(int dst, int src) {
    Vector *a = writable(dst), *b = vec(src);
    if (!b->len) return 0;
    if (b->len > INT_MAX - a->len) fatal("buffer too large");
    reserve(a, a->len + b->len);
    memcpy(a->data + a->len, b->data, (size_t)b->len * sizeof(int));
    a->len += b->len; return 0;
}
int rt_equal(int a, int b) {
    Vector *x = vec(a), *y = vec(b);
    return x->len == y->len && (!x->len || !memcmp(x->data, y->data, (size_t)x->len * sizeof(int)));
}
static int bytes(const char *s, size_t n) {
    if (n > INT_MAX) fatal("byte sequence too large");
    int id = rt_vec(); Vector *v = vec(id); reserve(v, (int)n);
    for (size_t i = 0; i < n; ++i) v->data[v->len++] = (unsigned char)s[i];
    return id;
}
static int string(const char *s) { return bytes(s, strlen(s)); }
static char *as_string(int id) {
    Vector *v = vec(id); char *s = resize(NULL, (size_t)v->len + 1, 1);
    for (int i = 0; i < v->len; ++i) {
        if (!v->data[i]) fatal("embedded NUL in path or argument");
        s[i] = (char)v->data[i];
    }
    s[v->len] = 0; return s;
}
/* A literal's address and length are stable for the lifetime of the process. */
typedef struct {
    const char *data;
    size_t length, capacity;
    int owned;
} StaticString;

typedef struct Literal {
    StaticString descriptor;
    int view;
    struct Literal *next;
} Literal;

const StaticString *__vyx_literal(const char *s, int len) {
    static Literal *buckets[1024];
    size_t bucket = ((uintptr_t)s >> 2) % 1024;
    for (Literal *e = buckets[bucket]; e; e = e->next)
        if (e->descriptor.data == s && e->descriptor.length == (size_t)len) return &e->descriptor;
    Literal *e = resize(NULL, 1, sizeof *e);
    *e = (Literal){{s, (size_t)len, (size_t)len, 0}, 0, buckets[bucket]};
    buckets[bucket] = e; return &e->descriptor;
}
/* Compiler-facing byte view of a static literal. Store the view on first use. */
int rt_text(const StaticString *s) {
    Literal *literal = (Literal *)s;
    if (!literal->view) {
        literal->view = bytes(s->data, s->length);
        vec(literal->view)->readonly = 1;
    }
    return literal->view;
}
int rt_arg(char **argv, int i) { return string(argv[i]); }
int rt_windows(void) {
#ifdef _WIN32
    return 1;
#else
    return 0;
#endif
}
int rt_fatal(int message) {
    for (int i = 0; i < rt_len(message); ++i) fputc(rt_get(message, i), stderr);
    fputc('\n', stderr); exit(1);
}
int rt_read(int path) {
    char *s = as_string(path); FILE *f = fopen(s, "rb"); if (!f) file_error(s);
    int v = rt_vec(), c; while ((c = fgetc(f)) != EOF) rt_push(v, c);
    if (ferror(f) || fclose(f)) file_error(s);
    free(s); return v;
}
static void write_bytes(FILE *f, int data) {
    Vector *v = vec(data);
    for (int i = 0; i < v->len; ++i) if (fputc(v->data[i], f) == EOF) file_error("write");
}
int rt_stdout(int data) { write_bytes(stdout, data); return 0; }
int rt_write(int path, int data) {
    char *s = as_string(path); FILE *f = fopen(s, "wb"); if (!f) file_error(s);
    write_bytes(f, data); if (fclose(f)) file_error(s); free(s); return 0;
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
static char *temps[8]; static int ntemps;
static void cleanup(void) { while (ntemps) { char *p = temps[--ntemps]; remove(p); free(p); } }
int rt_temp(void) {
    if (!ntemps) atexit(cleanup);
    if (ntemps == 8) fatal("too many temporary files");
#ifdef _WIN32
    char base[MAX_PATH], path[MAX_PATH];
    if (!GetTempPathA(MAX_PATH,base) || !GetTempFileNameA(base,"vyx",0,path)) fatal("cannot create temporary file");
#else
    char path[] = "/tmp/vyxc-XXXXXX"; int fd = mkstemp(path); if (fd < 0) file_error(path); close(fd);
#endif
    int id = string(path); temps[ntemps++] = as_string(id); return id;
}
int rt_tool(int which) {
    static const char *defaults[] = {MLIR_OPT, MLIR_TRANSLATE, CLANG, VYX_RUNTIME};
    static const char *keys[] = {"VYX_MLIR_OPT","VYX_MLIR_TRANSLATE","VYX_CLANG","VYX_RUNTIME"};
    if (which < 0 || which > 3) fatal("unknown tool");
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
int rt_run(int args) {
    int n = rt_len(args); if (!n) fatal("empty tool command");
    char **argv = resize(NULL, (size_t)n+1, sizeof *argv);
    for (int i = 0; i < n; ++i) argv[i] = as_string(rt_get(args,i));
    argv[n] = NULL;
    char *program = argv[0];
#ifdef _WIN32
    for (int i = 0; i < n; ++i) {
        char *raw = argv[i]; argv[i] = quote(raw); if (i) free(raw);
    }
    intptr_t status = _spawnvp(_P_WAIT,program,(const char *const *)argv);
    if (status == -1) file_error(program);
    if (status) fatal(program);
    free(program);
#else
    pid_t pid; int rc = posix_spawnp(&pid,program,NULL,NULL,argv,environ);
    if (rc) { errno = rc; file_error(program); }
    int status;
    while (waitpid(pid,&status,0) < 0) if (errno != EINTR) file_error(program);
    if (!WIFEXITED(status) || WEXITSTATUS(status)) fatal(program);
#endif
    for (int i = 0; i < n; ++i) free(argv[i]);
    free(argv); return 0;
}
