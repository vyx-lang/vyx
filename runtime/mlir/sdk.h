#ifndef VYX_MLIR_SDK_H
#define VYX_MLIR_SDK_H

#include <stddef.h>
#include <stdint.h>

#ifdef _WIN32
#define VYX_MLIR_EXPORT __declspec(dllexport)
#else
#define VYX_MLIR_EXPORT __attribute__((visibility("default")))
#endif

typedef void (*VyxMlirWrite)(const char *data, size_t size, void *user);
typedef struct {
    const char *data;
    size_t size;
} VyxMlirBytes;

typedef struct {
    const int32_t *items;
    size_t count;
} VyxMlirWords;
typedef VyxMlirWords (*VyxMlirRead)(int buffer);

typedef struct {
    int operations;
    VyxMlirRead read;
    VyxMlirBytes adapters, imports, exports;
} VyxMlirInput;

enum { VYX_MLIR_TEXT, VYX_MLIR_LLVM_IR, VYX_MLIR_CALL_GRAPH };

typedef int (*VyxMlirTransform)(const VyxMlirInput *input, const char *passes,
                               int format, VyxMlirWrite write, void *user);
typedef int (*VyxLlvmOptimize)(const char *input, const char *output, const char *passes,
                              const char *triple, const char *layout, int bitcode, int quiet_parse);
typedef int (*VyxMlirOptimizeFile)(const char *input, const char *output, const char *passes, int llvm);

VYX_MLIR_EXPORT int vyx_mlir_transform_v2(const VyxMlirInput *input,
                                         const char *passes, int format,
                                         VyxMlirWrite write, void *user);
#endif
