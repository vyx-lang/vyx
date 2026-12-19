/* SDK header facts and link names for the target C ABI. */
#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#define _FILE_OFFSET_BITS 64
#define _DARWIN_C_SOURCE
#define _GNU_SOURCE
#endif
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/stat.h>

const int32_t vxio_errno_codes[] = {
    ENOENT, ENOTDIR, EACCES, EPERM, EEXIST, EINVAL, ENAMETOOLONG, EOVERFLOW,
    ENOMEM, ENOTSUP, ENOSYS, EINTR, EIO, ERANGE,
};
const int32_t vxio_seek_bases[] = { SEEK_SET, SEEK_CUR, SEEK_END };

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
typedef struct _stat64 Stat;
#define FILE_MASK _S_IFMT
#define FILE_TYPE _S_IFREG
#define DIRECTORY_TYPE _S_IFDIR

const size_t vxio_find_size = sizeof(WIN32_FIND_DATAW);
const size_t vxio_find_name = offsetof(WIN32_FIND_DATAW, cFileName);
#ifdef _MSC_VER
const wchar_t *const vxio_file_modes[] = { L"rbN", L"wbN", L"abN", L"r+bN" };
#else
const wchar_t *const vxio_file_modes[] = { L"rb", L"wb", L"ab", L"r+b" };
#endif
#else
#include <dirent.h>
#include <fcntl.h>
typedef struct stat Stat;
#define FILE_MASK S_IFMT
#define FILE_TYPE S_IFREG
#define DIRECTORY_TYPE S_IFDIR
#ifndef O_LARGEFILE
#define O_LARGEFILE 0
#endif

const int32_t vxio_open_flags[] = {
    O_LARGEFILE | O_CLOEXEC | O_RDONLY, O_LARGEFILE | O_CLOEXEC | O_WRONLY | O_CREAT | O_TRUNC,
    O_LARGEFILE | O_CLOEXEC | O_WRONLY | O_CREAT | O_APPEND, O_LARGEFILE | O_CLOEXEC | O_RDWR,
};
const char *const vxio_file_modes[] = { "rb", "wb", "ab", "r+b" };
const size_t vxio_dir_name = offsetof(struct dirent, d_name);
/* Headers may select a versioned symbol, e.g. Darwin stat$INODE64. */
int (*const vxio_stat_entry)(const char *, Stat *) = stat;
struct dirent *(*const vxio_readdir_entry)(DIR *) = readdir;
int (*const vxio_rename_entry)(const char *, const char *) = rename;
int (*const vxio_seek_entry)(FILE *, off_t, int) = fseeko;
off_t (*const vxio_tell_entry)(FILE *) = ftello;
_Static_assert(sizeof(off_t) == 8, "64-bit file offsets");

#ifdef __ANDROID__
#include <linux/aio_abi.h>
#include <poll.h>
#include <sys/eventfd.h>
#include <sys/syscall.h>
const intptr_t vxio_android_aio[] = {
    SYS_io_setup, SYS_io_destroy, SYS_io_submit, SYS_io_getevents, IOCB_CMD_PREAD, IOCB_CMD_PWRITE,
    IOCB_FLAG_RESFD, EFD_CLOEXEC | EFD_NONBLOCK, EAGAIN, POLLIN,
};
_Static_assert(sizeof(nfds_t) == sizeof(uint32_t), "poll count width");
_Static_assert(sizeof(aio_context_t) == sizeof(uintptr_t), "AIO context width");
_Static_assert(sizeof(struct iocb) == 64 && offsetof(struct iocb, aio_buf) == 24 &&
    offsetof(struct iocb, aio_offset) == 40, "AIO request layout");
_Static_assert(sizeof(struct io_event) == 32 && offsetof(struct io_event, res) == 16, "AIO event layout");
#else
#include <aio.h>
#include <pthread.h>
#include <signal.h>
_Static_assert(sizeof(pthread_t) == sizeof(uintptr_t), "pthread handle width");
const size_t vxio_aio_layout[] = {
    sizeof(struct aiocb), offsetof(struct aiocb, aio_fildes), offsetof(struct aiocb, aio_buf),
    offsetof(struct aiocb, aio_nbytes), offsetof(struct aiocb, aio_offset),
    offsetof(struct aiocb, aio_sigevent.sigev_notify), SIGEV_NONE, EINPROGRESS,
};
__typeof__(&aio_read) const vxio_aio_read_entry = aio_read;
__typeof__(&aio_write) const vxio_aio_write_entry = aio_write;
__typeof__(&aio_error) const vxio_aio_error_entry = aio_error;
__typeof__(&aio_return) const vxio_aio_return_entry = aio_return;
__typeof__(&aio_cancel) const vxio_aio_cancel_entry = aio_cancel;
__typeof__(&aio_suspend) const vxio_aio_suspend_entry = aio_suspend;
#endif
#endif

_Static_assert(sizeof(((Stat *)0)->st_size) == 8, "64-bit file size");
_Static_assert(sizeof(((Stat *)0)->st_mode) == 2 || sizeof(((Stat *)0)->st_mode) == 4, "mode_t width");
const size_t vxio_stat_layout[] = {
    sizeof(Stat), offsetof(Stat, st_size), offsetof(Stat, st_mode),
    sizeof(((Stat *)0)->st_mode), FILE_MASK, FILE_TYPE, DIRECTORY_TYPE,
};
