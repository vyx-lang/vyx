#if defined(__ANDROID__)
#define _GNU_SOURCE
#endif
#include "native.h"
#ifdef _WIN32
#include <wchar.h>
#else
#include <signal.h>
#include <spawn.h>
#include <sys/wait.h>
#include <unistd.h>
#ifdef __ANDROID__
#include <fcntl.h>
#endif
extern char **environ;
#endif

IoChar **vxio_argv_new(size_t count, IoError *error) {
    if (count > SIZE_MAX / sizeof(IoChar *) - 1) {
        vxio_errno(error, EOVERFLOW);
        return NULL;
    }
    IoChar **args = calloc(count + 1, sizeof *args);
    if (!args) vxio_errno(error, ENOMEM);
    return args;
}

void vxio_argv_set(IoChar **args, size_t index, const void *value, IoError *error) {
    args[index] = vxio_native_text(value, error);
}

void vxio_argv_drop(IoChar **args, size_t count) {
    for (size_t i = 0; i < count; ++i) free(args[i]);
    free(args);
}

char *vxio_arg(const char *const *argv, int32_t index, IoError *error) {
#ifdef _WIN32
    (void)argv;
    // Use the wide command line even when the CRT's main uses a legacy code page.
    HMODULE shell = LoadLibraryExW(L"shell32.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!shell) { vxio_win_error(error, GetLastError()); return NULL; }
    typedef wchar_t **(WINAPI *ParseArgs)(const wchar_t *, int *);
    ParseArgs parse = (ParseArgs)GetProcAddress(shell, "CommandLineToArgvW");
    if (!parse) {
        vxio_win_error(error, GetLastError()); FreeLibrary(shell); return NULL;
    }
    int count = 0;
    wchar_t **wide = parse(GetCommandLineW(), &count);
    char *result = NULL;
    if (!wide) vxio_win_error(error, GetLastError());
    else {
        if (index < count) result = vxio_utf8(wide[index], error);
        else vxio_errno(error, EINVAL);
        LocalFree(wide);
    }
    FreeLibrary(shell);
    return result;
#else
    return vxio_copy_text(argv[index], error);
#endif
}

typedef struct {
#ifdef _WIN32
    HANDLE handle;
#else
    pid_t pid;
#endif
    int exited;
    uint32_t code;
    int32_t signal;
} IoProcess;

#ifdef _WIN32
static wchar_t *command_line(IoChar **args, IoError *error) {
    size_t capacity = 1;
    for (size_t i = 0; args[i]; ++i) {
        size_t length = wcslen(args[i]);
        if (length > (SIZE_MAX - capacity - 3) / 2) {
            vxio_errno(error, EOVERFLOW); return NULL;
        }
        capacity += length * 2 + 3;
    }
    if (capacity > SIZE_MAX / sizeof(wchar_t)) { vxio_errno(error, EOVERFLOW); return NULL; }
    wchar_t *line = malloc(capacity * sizeof *line);
    if (!line) { vxio_errno(error, ENOMEM); return NULL; }
    wchar_t *out = line;
    for (size_t index = 0; args[index]; ++index) {
        if (index) *out++ = L' ';
        *out++ = L'"';
        const wchar_t *in = args[index];
        for (;;) {
            size_t slashes = 0;
            while (*in == L'\\') { ++slashes; ++in; }
            if (!*in || *in == L'"') slashes *= 2;
            while (slashes) { *out++ = L'\\'; --slashes; }
            if (!*in) break;
            if (*in == L'"') *out++ = L'\\';
            *out++ = *in++;
        }
        *out++ = L'"';
    }
    *out = L'\0';
    return line;
}

static int spawn_process(IoProcess *child, IoChar **args, IoError *error) {
    wchar_t *line = command_line(args, error);
    if (!line) return 0;
    STARTUPINFOW startup = {0};
    startup.cb = sizeof startup;
    PROCESS_INFORMATION process;
    BOOL success = CreateProcessW(NULL, line, NULL, NULL, TRUE, 0, NULL, NULL, &startup, &process);
    if (!success) vxio_win_error(error, GetLastError());
    free(line);
    if (!success) return 0;
    CloseHandle(process.hThread);
    child->handle = process.hProcess;
    return 1;
}
#else
#if defined(__ANDROID__) && __ANDROID_API__ < 28
static char *find_program(const char *program, IoError *error) {
    if (strchr(program, '/')) return vxio_copy_text(program, error);
    const char *list = getenv("PATH");
    if (!list) list = "/system/bin:/system/xbin";
    size_t length = strlen(program);
    int code = ENOENT;
    for (;;) {
        const char *end = strchr(list, ':');
        size_t prefix = end ? (size_t)(end - list) : strlen(list);
        if (prefix > SIZE_MAX - length - 2) { vxio_errno(error, EOVERFLOW); return NULL; }
        char *path = malloc(prefix + length + 2);
        if (!path) { vxio_errno(error, ENOMEM); return NULL; }
        memcpy(path, list, prefix);
        if (prefix) path[prefix++] = '/';
        memcpy(path + prefix, program, length + 1);
        if (access(path, X_OK) == 0) return path;
        if (errno == EACCES) code = EACCES;
        free(path);
        if (!end) break;
        list = end + 1;
    }
    vxio_errno(error, code);
    return NULL;
}

static int spawn_process(IoProcess *child, IoChar **args, IoError *error) {
    char *program = find_program(args[0], error);
    if (!program) return 0;
    int report[2];
    if (pipe2(report, O_CLOEXEC) != 0) {
        vxio_errno(error, errno); free(program); return 0;
    }
    pid_t pid = fork();
    if (pid == 0) {
        close(report[0]);
        execve(program, args, environ);
        int code = errno;
        while (write(report[1], &code, sizeof code) < 0 && errno == EINTR) {}
        _exit(127);
    }
    int code = errno;
    close(report[1]);
    free(program);
    if (pid < 0) {
        close(report[0]); vxio_errno(error, code); return 0;
    }
    ssize_t count;
    do { count = read(report[0], &code, sizeof code); } while (count < 0 && errno == EINTR);
    if (count < 0) code = errno;
    close(report[0]);
    if (count) {
        if (count < 0) kill(pid, SIGKILL);
        while (waitpid(pid, NULL, 0) < 0 && errno == EINTR) {}
        vxio_errno(error, count == sizeof code || count < 0 ? code : EIO);
        return 0;
    }
    child->pid = pid;
    return 1;
}
#else
static int spawn_process(IoProcess *child, IoChar **args, IoError *error) {
    int code = posix_spawnp(&child->pid, args[0], NULL, NULL, args, environ);
    if (code) vxio_errno(error, code);
    return code == 0;
}
#endif
#endif

void *vxio_spawn(IoChar **args, IoError *error) {
    if (!args[0] || !args[0][0]) { vxio_errno(error, EINVAL); return NULL; }
    IoProcess *child = calloc(1, sizeof *child);
    if (!child) { vxio_errno(error, ENOMEM); return NULL; }
    if (!spawn_process(child, args, error)) { free(child); return NULL; }
    return child;
}

int32_t vxio_wait(void *handle, int32_t block, uint32_t *code, int32_t *signal_number, IoError *error) {
    IoProcess *child = handle;
    if (!child->exited) {
#ifdef _WIN32
        DWORD wait = WaitForSingleObject(child->handle, block ? INFINITE : 0);
        if (wait == WAIT_TIMEOUT) return 0;
        if (wait != WAIT_OBJECT_0) { vxio_win_error(error, GetLastError()); return -1; }
        DWORD result;
        if (!GetExitCodeProcess(child->handle, &result)) { vxio_win_error(error, GetLastError()); return -1; }
        child->code = result;
#else
        int status;
        pid_t pid;
        do { pid = waitpid(child->pid, &status, block ? 0 : WNOHANG); } while (pid < 0 && errno == EINTR);
        if (pid < 0) { vxio_errno(error, errno); return -1; }
        if (!pid) return 0;
        if (WIFEXITED(status)) child->code = (uint32_t)WEXITSTATUS(status);
        if (WIFSIGNALED(status)) child->signal = WTERMSIG(status);
#endif
        child->exited = 1;
    }
    *code = child->code;
    *signal_number = child->signal;
    return 1;
}

void vxio_terminate(void *handle, IoError *error) {
    IoProcess *child = handle;
    uint32_t code;
    int32_t signal_number;
    if (vxio_wait(child, 0, &code, &signal_number, error) != 0) return;
#ifdef _WIN32
    if (!TerminateProcess(child->handle, 1)) {
        DWORD failure = GetLastError();
        if (vxio_wait(child, 0, &code, &signal_number, error) == 0) vxio_win_error(error, failure);
    }
#else
    if (kill(child->pid, SIGTERM) != 0) vxio_errno(error, errno);
#endif
}

void vxio_process_drop(void *handle) {
    IoProcess *child = handle;
    IoError error = {0};
    uint32_t code;
    int32_t signal_number;
    vxio_wait(child, 1, &code, &signal_number, &error);
#ifdef _WIN32
    CloseHandle(child->handle);
#endif
    free(child);
}
