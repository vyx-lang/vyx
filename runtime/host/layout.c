/* Target C header facts used by compiler host FFI. This file is never linked. */
#ifndef _WIN32
#define _XOPEN_SOURCE 700
#define _DEFAULT_SOURCE
#if defined(__APPLE__)
#define _DARWIN_C_SOURCE
#endif
#endif
#include <errno.h>
#include <limits.h>
#include <stddef.h>
#include <stdint.h>
#include <sys/stat.h>

#define VYX_ABI(name, value) const uint64_t vyx_abi_const_##name = (value)

VYX_ABI(HOST_WORD_BITS, CHAR_BIT * sizeof(void *));
VYX_ABI(HOST_POINTER_ALIGN, _Alignof(void *));
VYX_ABI(HOST_I16_ALIGN, _Alignof(uint16_t));
VYX_ABI(HOST_I32_ALIGN, _Alignof(uint32_t));
VYX_ABI(HOST_I64_ALIGN, _Alignof(uint64_t));
VYX_ABI(HOST_F32_ALIGN, _Alignof(float));
VYX_ABI(HOST_F64_ALIGN, _Alignof(double));
VYX_ABI(HOST_ENOTDIR, ENOTDIR);
VYX_ABI(HOST_EEXIST, EEXIST);
VYX_ABI(HOST_STAT_SIZE, sizeof(struct stat));
VYX_ABI(HOST_STAT_MODE, offsetof(struct stat, st_mode));
VYX_ABI(HOST_STAT_MODE_SIZE, sizeof(((struct stat *)0)->st_mode));
VYX_ABI(HOST_MODE_MASK, S_IFMT);
VYX_ABI(HOST_DIRECTORY, S_IFDIR);
VYX_ABI(HOST_REGULAR, S_IFREG);

#ifdef _WIN32
#include <windows.h>
VYX_ABI(HOST_WINDOWS, 1);
VYX_ABI(HOST_MAX_PATH, MAX_PATH);
VYX_ABI(HOST_FIND_SIZE, sizeof(WIN32_FIND_DATAA));
VYX_ABI(HOST_FIND_ATTRIBUTES, offsetof(WIN32_FIND_DATAA, dwFileAttributes));
VYX_ABI(HOST_FIND_NAME, offsetof(WIN32_FIND_DATAA, cFileName));
VYX_ABI(HOST_INFO_SIZE, sizeof(BY_HANDLE_FILE_INFORMATION));
VYX_ABI(HOST_INFO_VOLUME, offsetof(BY_HANDLE_FILE_INFORMATION, dwVolumeSerialNumber));
VYX_ABI(HOST_INFO_ID_HIGH, offsetof(BY_HANDLE_FILE_INFORMATION, nFileIndexHigh));
VYX_ABI(HOST_INFO_ID_LOW, offsetof(BY_HANDLE_FILE_INFORMATION, nFileIndexLow));
VYX_ABI(HOST_OVERLAPPED_SIZE, sizeof(OVERLAPPED));
#else
#include <dirent.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <sys/file.h>
VYX_ABI(HOST_WINDOWS, 0);
VYX_ABI(HOST_DIRENT_NAME, offsetof(struct dirent, d_name));
VYX_ABI(HOST_STAT_DEVICE, offsetof(struct stat, st_dev));
VYX_ABI(HOST_STAT_DEVICE_SIZE, sizeof(((struct stat *)0)->st_dev));
VYX_ABI(HOST_STAT_INODE, offsetof(struct stat, st_ino));
VYX_ABI(HOST_STAT_INODE_SIZE, sizeof(((struct stat *)0)->st_ino));
VYX_ABI(HOST_LOCK_FLAGS, O_RDWR | O_CREAT | O_CLOEXEC);
VYX_ABI(HOST_LOCK_EXCLUSIVE, LOCK_EX);
VYX_ABI(HOST_EINTR, EINTR);
VYX_ABI(HOST_DLOPEN, RTLD_NOW | RTLD_LOCAL);
#if defined(__APPLE__) || defined(__NetBSD__)
/* Some libc headers select a versioned link name for these layouts. */
#define VYX_ABI_SYMBOL(name, function) const void *const vyx_abi_symbol_##name = (const void *)&function
VYX_ABI_SYMBOL(host_stat_name, stat);
VYX_ABI_SYMBOL(host_lstat_name, lstat);
VYX_ABI_SYMBOL(host_fstat_name, fstat);
VYX_ABI_SYMBOL(host_readdir_name, readdir);
#endif
#endif
