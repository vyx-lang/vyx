/* Filesystem and subprocess primitives for the Vyx package resolver. */
#ifndef _WIN32
#define _XOPEN_SOURCE 700
#endif
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <sys/stat.h>
#ifdef _WIN32
#include <io.h>
#include <direct.h>
#include <windows.h>
#define dup _dup
#define dup2 _dup2
#define close _close
#define fileno _fileno
#else
#include <unistd.h>
#include <fcntl.h>
#include <sys/file.h>
#endif

extern char *rt_host_string(int);
extern int rt_host_text(const char *);
extern int boot_vec_new(void), boot_vec_push(int, int), rt_run_status(int);
static void pkg_die(const char *s) {
    fprintf(stderr, "vyxc: %s\n", s);
    exit(1);
}

/* Serialized from reading the old lock through atomic installation of the new one.
   The OS releases this process-owned lock even when a tool or the resolver fails. */
#ifdef _WIN32
static HANDLE cache_lock = INVALID_HANDLE_VALUE;
#else
static int cache_lock = -1;
#endif
int rt_pkg_lock(int path) {
    char *name = rt_host_string(path);
#ifdef _WIN32
    OVERLAPPED pos = {0};
    cache_lock = CreateFileA(name, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
                             NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (cache_lock == INVALID_HANDLE_VALUE ||
        !LockFileEx(cache_lock, LOCKFILE_EXCLUSIVE_LOCK, 0, 1, 0, &pos))
        pkg_die("cannot lock package cache");
#else
    cache_lock = open(name, O_RDWR | O_CREAT | O_CLOEXEC, 0666);
    if (cache_lock < 0) {
        perror(name);
        exit(1);
    }
    while (flock(cache_lock, LOCK_EX) < 0) {
        if (errno != EINTR) {
            perror(name);
            exit(1);
        }
    }
#endif
    free(name);
    return 0;
}
int rt_pkg_unlock(void) {
#ifdef _WIN32
    if (cache_lock != INVALID_HANDLE_VALUE)
        CloseHandle(cache_lock);
    cache_lock = INVALID_HANDLE_VALUE;
#else
    if (cache_lock >= 0)
        close(cache_lock);
    cache_lock = -1;
#endif
    return 0;
}

/* All calls supply a local path. Existing parents may be symlinks. */
static int make_directories(char *path) {
    struct stat st;
    if (stat(path, &st) == 0) {
        if (st.st_mode & S_IFDIR) return 0;
        errno = ENOTDIR;
        return -1;
    }
    char *split = strrchr(path, '/');
#ifdef _WIN32
    char *backslash = strrchr(path, '\\');
    if (backslash && (!split || backslash > split)) split = backslash;
#endif
    if (split && split != path) {
        char saved = *split;
        *split = 0;
        int result = make_directories(path);
        *split = saved;
        if (result != 0) return result;
    }
#ifdef _WIN32
    int result = _mkdir(path);
#else
    int result = mkdir(path, 0777);
#endif
    if (result != 0 && errno == EEXIST && stat(path, &st) == 0 && (st.st_mode & S_IFDIR))
        return 0;
    return result;
}
int rt_pkg_mkdir(int path) {
    char *name = rt_host_string(path);
    if (make_directories(name) != 0) { perror(name); exit(1); }
    free(name);
    return 0;
}

int rt_pkg_exists(int path) {
    char *s = rt_host_string(path);
    struct stat st;
    int result = stat(s, &st) == 0 ? ((st.st_mode & S_IFDIR) ? 2 : 1) : 0;
    free(s);
    return result;
}
int rt_pkg_canonical(int path) {
    char *s = rt_host_string(path);
#ifdef _WIN32
    char *p = _fullpath(NULL, s, 0);
#else
    char *p = realpath(s, NULL);
#endif
    if (!p) {
        perror(s);
        exit(1);
    }
    int v = rt_host_text(p);
    free(s);
    free(p);
    return v;
}
int rt_pkg_capture(int args) {
    FILE *f = tmpfile();
    if (!f)
        pkg_die("cannot create subprocess output");
    fflush(stdout);
    int fd = fileno(stdout), saved = dup(fd);
    if (saved < 0 || dup2(fileno(f), fd) < 0)
        pkg_die("cannot redirect subprocess output");
    int status = rt_run_status(args);
    fflush(stdout);
    if (dup2(saved, fd) < 0)
        pkg_die("cannot restore stdout");
    close(saved);
    if (status != 0) {
        fclose(f);
        pkg_die("package subprocess failed");
    }
    rewind(f);
    int bytes = boot_vec_new(), c;
    while ((c = fgetc(f)) != EOF)
        boot_vec_push(bytes, (unsigned char)c);
    if (ferror(f))
        pkg_die("cannot read subprocess output");
    fclose(f);
    return bytes;
}
