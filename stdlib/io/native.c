#include "native.h"
#include <limits.h>
#include <sys/stat.h>
#ifndef _WIN32
#include <dirent.h>
#include <fcntl.h>
#include <unistd.h>
#endif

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

char *vxio_copy_text(const char *text, IoError *error) {
    size_t bytes = strlen(text) + 1;
    char *copy = malloc(bytes);
    if (copy) memcpy(copy, text, bytes);
    else vxio_errno(error, ENOMEM);
    return copy;
}

FILE *vxio_open(const void *path, int32_t mode, IoError *error) {
    IoChar *name = vxio_native_text(path, error);
    if (!name) return NULL;
#ifdef _WIN32
#ifdef _MSC_VER
    static const wchar_t *const modes[] = {L"rbN", L"wbN", L"abN", L"r+bN"};
    FILE *file = NULL;
    int failure = _wfopen_s(&file, name, modes[mode]);
#else
    static const wchar_t *const modes[] = {L"rb", L"wb", L"ab", L"r+b"};
    FILE *file = _wfopen(name, modes[mode]);
    int failure = errno;
#endif
#else
    static const char *const modes[] = {"rb", "wb", "ab", "r+b"};
    static const int access[] = {O_RDONLY, O_WRONLY | O_CREAT | O_TRUNC,
                                O_WRONLY | O_CREAT | O_APPEND, O_RDWR};
    int fd = open(name, access[mode] | O_CLOEXEC, 0666);
    FILE *file = fd < 0 ? NULL : fdopen(fd, modes[mode]);
    int failure = errno;
    if (!file && fd >= 0) close(fd);
#endif
    if (!file) vxio_errno(error, failure);
    free(name);
    return file;
}

FILE *vxio_standard(int32_t stream) {
    switch (stream) { case 0: return stdin; case 1: return stdout; default: return stderr; }
}

size_t vxio_read(FILE *file, unsigned char *bytes, size_t count, IoError *error) {
    clearerr(file);
    size_t result = fread(bytes, 1, count, file);
    if (ferror(file)) vxio_errno(error, errno);
    return result;
}

int32_t vxio_get_byte(FILE *file, IoError *error) {
    errno = 0;
    int byte = fgetc(file);
    if (byte == EOF && ferror(file)) vxio_errno(error, errno);
    return byte == EOF ? -1 : byte;
}

size_t vxio_write(FILE *file, const unsigned char *data, size_t count, IoError *error) {
    clearerr(file);
    size_t result = fwrite(data, 1, count, file);
    if (ferror(file)) vxio_errno(error, errno);
    return result;
}

void vxio_flush(FILE *file, IoError *error) {
    if (fflush(file) != 0) vxio_errno(error, errno);
}

void vxio_close(FILE *file, IoError *error) {
    if (fclose(file) != 0) vxio_errno(error, errno);
}

uint64_t vxio_seek(FILE *file, int64_t offset, int32_t from, IoError *error) {
    static const int base[] = {SEEK_SET, SEEK_CUR, SEEK_END};
#ifdef _WIN32
    if (_fseeki64(file, offset, base[from]) != 0) { vxio_errno(error, errno); return 0; }
    int64_t position = _ftelli64(file);
#else
    if (fseeko(file, (off_t)offset, base[from]) != 0) { vxio_errno(error, errno); return 0; }
    off_t position = ftello(file);
#endif
    if (position < 0) { vxio_errno(error, errno); return 0; }
    return (uint64_t)position;
}

int32_t vxio_metadata(const void *path, uint64_t *size, IoError *error) {
    IoChar *name = vxio_native_text(path, error);
    if (!name) return 0;
#ifdef _WIN32
    struct _stat64 data;
    int code = _wstat64(name, &data);
#else
    struct stat data;
    int code = stat(name, &data);
#endif
    if (code != 0) vxio_errno(error, errno);
    free(name);
    if (code != 0) return 0;
    *size = (uint64_t)data.st_size;
#ifdef _WIN32
    if ((data.st_mode & _S_IFMT) == _S_IFREG) return 1;
    if ((data.st_mode & _S_IFMT) == _S_IFDIR) return 2;
#else
    if (S_ISREG(data.st_mode)) return 1;
    if (S_ISDIR(data.st_mode)) return 2;
#endif
    return 3;
}

void vxio_path_op(const void *path, int32_t operation, IoError *error) {
    IoChar *name = vxio_native_text(path, error);
    if (!name) return;
#ifdef _WIN32
    BOOL result;
    switch (operation) {
    case 0: result = CreateDirectoryW(name, NULL); break;
    case 1: result = RemoveDirectoryW(name); break;
    case 2: result = DeleteFileW(name); break;
    default: result = SetCurrentDirectoryW(name); break;
    }
    if (!result) vxio_win_error(error, GetLastError());
#else
    int result;
    switch (operation) {
    case 0: result = mkdir(name, 0777); break;
    case 1: result = rmdir(name); break;
    case 2: result = unlink(name); break;
    default: result = chdir(name); break;
    }
    if (result != 0) vxio_errno(error, errno);
#endif
    free(name);
}

void vxio_rename(const void *from, const void *to, IoError *error) {
    IoChar *a = vxio_native_text(from, error);
    if (!a) return;
    IoChar *b = vxio_native_text(to, error);
    if (b) {
#ifdef _WIN32
        if (!MoveFileExW(a, b, MOVEFILE_REPLACE_EXISTING)) vxio_win_error(error, GetLastError());
#else
        if (rename(a, b) != 0) vxio_errno(error, errno);
#endif
    }
    free(a);
    free(b);
}

char *vxio_cwd(IoError *error) {
    size_t capacity = 256;
    for (;;) {
#ifdef _WIN32
        wchar_t *buffer = malloc(capacity * sizeof *buffer);
        if (!buffer) { vxio_errno(error, ENOMEM); return NULL; }
        DWORD count = GetCurrentDirectoryW((DWORD)capacity, buffer);
        if (!count) vxio_win_error(error, GetLastError());
        char *result = count && count < capacity ? vxio_utf8(buffer, error) : NULL;
        free(buffer);
        if (count < capacity) return result;
        capacity = count;
#else
        char *buffer = malloc(capacity);
        if (!buffer) { vxio_errno(error, ENOMEM); return NULL; }
        if (getcwd(buffer, capacity)) return buffer;
        int code = errno;
        free(buffer);
        if (code != ERANGE || capacity > SIZE_MAX / 2) { vxio_errno(error, code); return NULL; }
        capacity *= 2;
#endif
    }
}

char *vxio_getenv(const void *name, IoError *error) {
    IoChar *key = vxio_native_text(name, error);
    if (!key) return NULL;
    char *result = NULL;
#ifdef _WIN32
    for (;;) {
        SetLastError(ERROR_SUCCESS);
        DWORD length = GetEnvironmentVariableW(key, NULL, 0);
        if (!length) {
            DWORD code = GetLastError();
            if (code == ERROR_SUCCESS) result = vxio_copy_text("", error);
            else if (code != ERROR_ENVVAR_NOT_FOUND) vxio_win_error(error, code);
            break;
        }
        wchar_t *value = malloc((size_t)length * sizeof *value);
        if (!value) { vxio_errno(error, ENOMEM); break; }
        SetLastError(ERROR_SUCCESS);
        DWORD count = GetEnvironmentVariableW(key, value, length);
        DWORD code = GetLastError();
        if (count < length) {
            if (count) result = vxio_utf8(value, error);
            else if (code == ERROR_SUCCESS) result = vxio_copy_text("", error);
            else if (code != ERROR_ENVVAR_NOT_FOUND) vxio_win_error(error, code);
            free(value);
            break;
        }
        free(value);
    }
#else
    const char *value = getenv(key);
    if (value) result = vxio_copy_text(value, error);
#endif
    free(key);
    return result;
}

void vxio_setenv(const void *name, const void *value, int32_t remove, IoError *error) {
    IoChar *key = vxio_native_text(name, error);
    if (!key) return;
    IoChar *text = remove ? NULL : vxio_native_text(value, error);
    if (remove || text) {
#ifdef _WIN32
        if (!SetEnvironmentVariableW(key, text)) {
            DWORD code = GetLastError();
            if (!remove || code != ERROR_ENVVAR_NOT_FOUND) vxio_win_error(error, code);
        }
#else
        int status = remove ? unsetenv(key) : setenv(key, text, 1);
        if (status != 0) vxio_errno(error, errno);
#endif
    }
    free(text);
    free(key);
}

#ifdef _WIN32
typedef struct { HANDLE search; WIN32_FIND_DATAW item; int have_item; } IoDirectory;

void *vxio_dir_open(const void *path, IoError *error) {
    wchar_t *name = vxio_native_text(path, error);
    if (!name) return NULL;
    DWORD attr = GetFileAttributesW(name);
    if (attr == INVALID_FILE_ATTRIBUTES || !(attr & FILE_ATTRIBUTE_DIRECTORY)) {
        vxio_win_error(error, attr == INVALID_FILE_ATTRIBUTES ? GetLastError() : ERROR_DIRECTORY);
        free(name);
        return NULL;
    }
    size_t length = wcslen(name);
    wchar_t *pattern = realloc(name, (length + 3) * sizeof *pattern);
    if (!pattern) { free(name); vxio_errno(error, ENOMEM); return NULL; }
    int drive_only = length == 2 && pattern[1] == L':';
    if (length && !drive_only && pattern[length - 1] != L'\\' && pattern[length - 1] != L'/') pattern[length++] = L'\\';
    pattern[length++] = L'*';
    pattern[length] = L'\0';
    IoDirectory *dir = malloc(sizeof *dir);
    if (!dir) { free(pattern); vxio_errno(error, ENOMEM); return NULL; }
    dir->search = FindFirstFileW(pattern, &dir->item);
    DWORD code = GetLastError();
    free(pattern);
    dir->have_item = dir->search != INVALID_HANDLE_VALUE;
    if (!dir->have_item && code != ERROR_FILE_NOT_FOUND) {
        vxio_win_error(error, code); free(dir); return NULL;
    }
    return dir;
}

char *vxio_dir_next(void *handle, IoError *error) {
    IoDirectory *dir = handle;
    while (dir->search != INVALID_HANDLE_VALUE) {
        if (!dir->have_item && !FindNextFileW(dir->search, &dir->item)) {
            DWORD code = GetLastError();
            FindClose(dir->search);
            dir->search = INVALID_HANDLE_VALUE;
            if (code != ERROR_NO_MORE_FILES) vxio_win_error(error, code);
            return NULL;
        }
        dir->have_item = 0;
        const wchar_t *name = dir->item.cFileName;
        if (wcscmp(name, L".") && wcscmp(name, L"..")) return vxio_utf8(name, error);
    }
    return NULL;
}

void vxio_dir_close(void *handle) {
    IoDirectory *dir = handle;
    if (dir->search != INVALID_HANDLE_VALUE) FindClose(dir->search);
    free(dir);
}
#else
void *vxio_dir_open(const void *path, IoError *error) {
    char *name = vxio_native_text(path, error);
    if (!name) return NULL;
    DIR *dir = opendir(name);
    if (!dir) vxio_errno(error, errno);
    free(name);
    return dir;
}

char *vxio_dir_next(void *handle, IoError *error) {
    for (;;) {
        errno = 0;
        struct dirent *entry = readdir(handle);
        if (!entry) {
            if (errno) vxio_errno(error, errno);
            return NULL;
        }
        if (strcmp(entry->d_name, ".") && strcmp(entry->d_name, "..")) {
            return vxio_copy_text(entry->d_name, error);
        }
    }
}

void vxio_dir_close(void *handle) { closedir(handle); }
#endif
