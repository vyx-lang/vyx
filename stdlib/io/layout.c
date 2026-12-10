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
#endif

_Static_assert(sizeof(((Stat *)0)->st_size) == 8, "64-bit file size");
_Static_assert(sizeof(((Stat *)0)->st_mode) == 2 || sizeof(((Stat *)0)->st_mode) == 4, "mode_t width");
const size_t vxio_stat_layout[] = {
    sizeof(Stat), offsetof(Stat, st_size), offsetof(Stat, st_mode),
    sizeof(((Stat *)0)->st_mode), FILE_MASK, FILE_TYPE, DIRECTORY_TYPE,
};
