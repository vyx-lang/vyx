#ifdef __ANDROID__
#define _GNU_SOURCE
#endif
#include "native.h"
#ifndef _WIN32
#include <fcntl.h>
#include <signal.h>
#include <unistd.h>
#ifdef __ANDROID__
#include <linux/aio_abi.h>
#include <sys/syscall.h>
#include <time.h>
#else
#include <aio.h>
#endif
#endif

typedef struct {
    uint64_t offset;
    int pending;
#ifdef _WIN32
    HANDLE file;
    OVERLAPPED request;
#elif defined(__ANDROID__)
    int file;
    aio_context_t context;
    struct iocb request;
#else
    int file;
    struct aiocb request;
#endif
} AsyncFile;

void *vxio_async_open(const void *path, int32_t writing, IoError *error) {
    IoChar *name = vxio_native_text(path, error);
    if (!name) return NULL;
    AsyncFile *file = calloc(1, sizeof *file);
    if (!file) { free(name); vxio_errno(error, ENOMEM); return NULL; }
#ifdef _WIN32
    file->file = CreateFileW(name, writing ? GENERIC_WRITE : GENERIC_READ, FILE_SHARE_READ,
        NULL, writing ? CREATE_ALWAYS : OPEN_EXISTING, FILE_FLAG_OVERLAPPED, NULL);
    if (file->file == INVALID_HANDLE_VALUE) vxio_win_error(error, GetLastError());
    else {
        file->request.hEvent = CreateEventW(NULL, TRUE, FALSE, NULL);
        if (!file->request.hEvent) {
            vxio_win_error(error, GetLastError());
            CloseHandle(file->file);
        }
    }
    int opened = file->request.hEvent != NULL;
#else
    int flags = writing ? O_WRONLY | O_CREAT | O_TRUNC : O_RDONLY;
#ifdef __ANDROID__
    if (syscall(SYS_io_setup, 1u, &file->context) != 0) {
        vxio_errno(error, errno); free(name); free(file); return NULL;
    }
#endif
    file->file = open(name, flags | O_CLOEXEC, 0666);
    int opened = file->file >= 0;
    if (!opened) {
        vxio_errno(error, errno);
#ifdef __ANDROID__
        syscall(SYS_io_destroy, file->context);
#endif
    }
#endif
    free(name);
    if (!opened) { free(file); return NULL; }
    return file;
}

void vxio_async_start(void *handle, unsigned char *data, size_t count, int32_t writing, IoError *error) {
    AsyncFile *file = handle;
    if (file->pending || count > UINT32_MAX || file->offset > INT64_MAX - count) {
        vxio_errno(error, EINVAL); return;
    }
#ifdef _WIN32
    HANDLE event = file->request.hEvent;
    memset(&file->request, 0, sizeof file->request);
    file->request.hEvent = event;
    file->request.Offset = (DWORD)file->offset;
    file->request.OffsetHigh = (DWORD)(file->offset >> 32);
    BOOL done = writing ? WriteFile(file->file, data, (DWORD)count, NULL, &file->request)
                        : ReadFile(file->file, data, (DWORD)count, NULL, &file->request);
    if (!done) {
        DWORD code = GetLastError();
        if (code == ERROR_HANDLE_EOF && !writing) return;
        if (code != ERROR_IO_PENDING) { vxio_win_error(error, code); return; }
    }
#elif defined(__ANDROID__)
    memset(&file->request, 0, sizeof file->request);
    file->request.aio_lio_opcode = writing ? IOCB_CMD_PWRITE : IOCB_CMD_PREAD;
    file->request.aio_fildes = (uint32_t)file->file;
    file->request.aio_buf = (uintptr_t)data;
    file->request.aio_nbytes = count;
    file->request.aio_offset = (int64_t)file->offset;
    struct iocb *request = &file->request;
    if (syscall(SYS_io_submit, file->context, 1L, &request) != 1) {
        vxio_errno(error, errno); return;
    }
#else
    memset(&file->request, 0, sizeof file->request);
    file->request.aio_fildes = file->file;
    file->request.aio_buf = data;
    file->request.aio_nbytes = count;
    file->request.aio_offset = (off_t)file->offset;
    file->request.aio_sigevent.sigev_notify = SIGEV_NONE;
    if ((writing ? aio_write(&file->request) : aio_read(&file->request)) != 0) {
        vxio_errno(error, errno); return;
    }
#endif
    file->pending = 1;
}

int32_t vxio_async_poll(void *handle, size_t *count, IoError *error) {
    AsyncFile *file = handle;
    *count = 0;
    if (!file->pending) return 1;
#ifdef _WIN32
    DWORD transferred;
    if (!GetOverlappedResult(file->file, &file->request, &transferred, FALSE)) {
        DWORD code = GetLastError();
        if (code == ERROR_IO_INCOMPLETE) return 0;
        file->pending = 0;
        if (code == ERROR_HANDLE_EOF) return 1;
        vxio_win_error(error, code); return -1;
    }
    *count = transferred;
#elif defined(__ANDROID__)
    struct io_event event;
    struct timespec zero = {0};
    long ready = syscall(SYS_io_getevents, file->context, 0L, 1L, &event, &zero);
    if (ready == 0 || (ready < 0 && errno == EINTR)) return 0;
    if (ready < 0) {
        int code = errno;
        syscall(SYS_io_destroy, file->context);
        file->context = 0;
        file->pending = 0;
        vxio_errno(error, code); return -1;
    }
    if (event.res < 0) {
        file->pending = 0;
        vxio_errno(error, (int)-event.res); return -1;
    }
    *count = (size_t)event.res;
#else
    int code = aio_error(&file->request);
    if (code == EINPROGRESS) return 0;
    if (code < 0) {
        file->pending = 0;
        vxio_errno(error, errno); return -1;
    }
    ssize_t transferred = aio_return(&file->request);
    if (code != 0 || transferred < 0) {
        file->pending = 0;
        vxio_errno(error, code ? code : errno); return -1;
    }
    *count = (size_t)transferred;
#endif
    file->pending = 0;
    file->offset += *count;
    return 1;
}

void vxio_async_close(void *handle, IoError *error) {
    AsyncFile *file = handle;
#ifdef _WIN32
    if (file->pending) {
        DWORD count;
        CancelIoEx(file->file, &file->request);
        GetOverlappedResult(file->file, &file->request, &count, TRUE);
    }
    CloseHandle(file->request.hEvent);
    if (!CloseHandle(file->file)) vxio_win_error(error, GetLastError());
#else
#ifdef __ANDROID__
    if (file->context) syscall(SYS_io_destroy, file->context);
#else
    if (file->pending) {
        const struct aiocb *requests[] = {&file->request};
        aio_cancel(file->file, &file->request);
        while (aio_error(&file->request) == EINPROGRESS) aio_suspend(requests, 1, NULL);
        aio_return(&file->request);
    }
#endif
    if (close(file->file) != 0) vxio_errno(error, errno);
#endif
    free(file);
}
