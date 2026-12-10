#ifndef VYX_MLIR_SDK_H
#define VYX_MLIR_SDK_H

#include <stddef.h>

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

enum { VYX_MLIR_NO_ATTRIBUTE, VYX_MLIR_SYMBOL_ATTRIBUTE, VYX_MLIR_INTEGER_ATTRIBUTE };

typedef struct {
    VyxMlirBytes name, key, symbol;
    int attribute_kind, integer;
} VyxMlirRecipe;

typedef struct {
    VyxMlirBytes source, imports, exports;
    const VyxMlirBytes *literals;
    size_t literal_count;
    const VyxMlirRecipe *recipes;
    size_t recipe_count;
} VyxMlirInput;

enum { VYX_MLIR_TEXT, VYX_MLIR_LLVM_IR, VYX_MLIR_CALL_GRAPH };

typedef int (*VyxMlirTransform)(const VyxMlirInput *input, const char *passes,
                               int format, VyxMlirWrite write, void *user);

VYX_MLIR_EXPORT int vyx_mlir_transform_v1(const VyxMlirInput *input,
                                         const char *passes, int format,
                                         VyxMlirWrite write, void *user);
#endif
