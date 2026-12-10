#include "native.h"

void vxio_set_error(IoError *error, int32_t kind, int32_t code) {
    error->kind = kind;
    error->code = code;
}

void vxio_errno(IoError *error, int code) {
    int kind = IO_OTHER;
    if (code == ENOENT || code == ENOTDIR) kind = IO_NOT_FOUND;
    else if (code == EACCES || code == EPERM) kind = IO_DENIED;
    else if (code == EEXIST) kind = IO_EXISTS;
    else if (code == EINVAL || code == ENAMETOOLONG || code == EOVERFLOW) kind = IO_INVALID;
    else if (code == ENOMEM) kind = IO_NO_MEMORY;
    else if (code == ENOTSUP || code == ENOSYS) kind = IO_UNSUPPORTED;
    else if (code == EINTR) kind = IO_INTERRUPTED;
    vxio_set_error(error, kind, code ? code : EIO);
}

#ifdef _WIN32
void vxio_win_error(IoError *error, DWORD code) {
    int kind = IO_OTHER;
    switch (code) {
    case ERROR_FILE_NOT_FOUND: case ERROR_PATH_NOT_FOUND: case ERROR_ENVVAR_NOT_FOUND:
        kind = IO_NOT_FOUND; break;
    case ERROR_ACCESS_DENIED: case ERROR_SHARING_VIOLATION: kind = IO_DENIED; break;
    case ERROR_ALREADY_EXISTS: case ERROR_FILE_EXISTS: kind = IO_EXISTS; break;
    case ERROR_INVALID_PARAMETER: case ERROR_INVALID_NAME: case ERROR_FILENAME_EXCED_RANGE:
        kind = IO_INVALID; break;
    case ERROR_NO_UNICODE_TRANSLATION: kind = IO_UTF8; break;
    case ERROR_NOT_ENOUGH_MEMORY: case ERROR_OUTOFMEMORY: kind = IO_NO_MEMORY; break;
    case ERROR_NOT_SUPPORTED: case ERROR_CALL_NOT_IMPLEMENTED: kind = IO_UNSUPPORTED; break;
    case ERROR_OPERATION_ABORTED: kind = IO_INTERRUPTED; break;
    }
    vxio_set_error(error, kind, (int32_t)code);
}

char *vxio_utf8(const wchar_t *text, IoError *error) {
    int length = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, text, -1, NULL, 0, NULL, NULL);
    if (!length) { vxio_win_error(error, GetLastError()); return NULL; }
    char *copy = malloc((size_t)length);
    if (!copy) { vxio_errno(error, ENOMEM); return NULL; }
    if (!WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, text, -1, copy, length, NULL, NULL)) {
        vxio_win_error(error, GetLastError());
        free(copy);
        return NULL;
    }
    return copy;
}
#endif

static int32_t view_length(const void *view) {
    int32_t length;
    memcpy(&length, view, sizeof length);
    return length;
}

const unsigned char *vxio_view_bytes(const void *view) {
    return (const unsigned char *)view + sizeof(int32_t);
}

IoChar *vxio_native_text(const void *view, IoError *error) {
    int32_t length = view_length(view);
    const unsigned char *bytes = vxio_view_bytes(view);
    if (memchr(bytes, 0, (size_t)length)) {
        vxio_errno(error, EINVAL);
        return NULL;
    }
#ifdef _WIN32
    if (!length) {
        wchar_t *empty = calloc(1, sizeof *empty);
        if (!empty) vxio_errno(error, ENOMEM);
        return empty;
    }
    int count = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, (const char *)bytes, length, NULL, 0);
    if (!count) { vxio_win_error(error, GetLastError()); return NULL; }
    wchar_t *result = calloc((size_t)count + 1, sizeof *result);
    if (!result) { vxio_errno(error, ENOMEM); return NULL; }
    if (!MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, (const char *)bytes, length, result, count)) {
        vxio_win_error(error, GetLastError());
        free(result);
        return NULL;
    }
    return result;
#else
    char *result = malloc((size_t)length + 1);
    if (!result) { vxio_errno(error, ENOMEM); return NULL; }
    memcpy(result, bytes, (size_t)length);
    result[length] = '\0';
    return result;
#endif
}
