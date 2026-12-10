#ifndef VYX_STD_IO_NATIVE_H
#define VYX_STD_IO_NATIVE_H

#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#define _FILE_OFFSET_BITS 64
#endif

#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
typedef wchar_t IoChar;
#else
typedef char IoChar;
#endif

typedef struct { int32_t kind, code; } IoError;

enum {
    IO_NOT_FOUND = 1, IO_DENIED, IO_EXISTS, IO_INVALID, IO_UTF8, IO_NO_MEMORY,
    IO_UNSUPPORTED, IO_INTERRUPTED, IO_OTHER, IO_WRITE_ZERO
};

void vxio_set_error(IoError *error, int32_t kind, int32_t code);
void vxio_errno(IoError *error, int code);
IoChar *vxio_native_text(const void *view, IoError *error);
char *vxio_copy_text(const char *text, IoError *error);
#ifdef _WIN32
void vxio_win_error(IoError *error, DWORD code);
char *vxio_utf8(const wchar_t *text, IoError *error);
#endif

#endif
