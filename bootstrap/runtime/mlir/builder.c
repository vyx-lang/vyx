#include "builder.h"

#include "mlir-c/BuiltinAttributes.h"
#include "mlir-c/BuiltinTypes.h"
#include "mlir-c/Dialect/LLVM.h"

#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// The record layout is shared with compiler/codegen/mlir_sdk.vyx.
enum { TYPE_ARRAY = 1, TYPE_STRUCT, TYPE_PACKED, TYPE_VECTOR, TYPE_FUNC, TYPE_LLVM_FUNC, TYPE_LLVM_VARARG };
enum { TYPE_PTR = -100, TYPE_PTR_MARKER = -101, TYPE_INDEX = -102, TYPE_F32 = -103, TYPE_F64 = -104, TYPE_PTR_SHARED = -105, TYPE_F16 = -106, TYPE_BF16 = -107 };
enum { ATTR_SYMBOL = 1, ATTR_STRING, ATTR_I64, ATTR_INT, ATTR_FLOAT, ATTR_TYPE,
       ATTR_I32_ARRAY, ATTR_I64_ARRAY, ATTR_UNIT, ATTR_BOOL, ATTR_ENUM, ATTR_SYMBOLS,
       ATTR_I32_LIST, ATTR_NESTED_SYMBOL, ATTR_DICT_ARRAY };
enum { OP_NAME, OP_TYPE, OP_RESULT, OP_OPERANDS, OP_ATTRIBUTES, OP_TARGETS, OP_REGIONS, OP_WIDTH };
enum { BLOCK_LABEL, BLOCK_ARGS, BLOCK_CODE, BLOCK_WIDTH };

typedef struct {
    const VyxMlirInput *input;
    MlirContext context;
    MlirLocation location;
    MlirType *types;
    size_t type_capacity;
    int valid;
} Builder;

typedef struct {
    Builder *builder;
    MlirValue *values;
    size_t value_capacity;
} Frame;

static void *allocate(void *old, size_t count, size_t size) {
    void *memory = count <= SIZE_MAX / size ? realloc(old, count * size) : NULL;
    if (count && !memory) {
        fprintf(stderr, "vyxc: out of memory constructing MLIR\n");
        exit(1);
    }
    return memory;
}

static size_t grow(size_t capacity, size_t index) {
    return index >= capacity * 2 ? index + 1 : capacity * 2;
}

static VyxMlirWords words(Builder *builder, int handle) {
    return handle ? builder->input->read(handle) : (VyxMlirWords){NULL, 0};
}

static MlirStringRef string(Builder *builder, int handle, char *scratch, size_t capacity) {
    VyxMlirWords spelling = words(builder, handle);
    char *bytes = spelling.count < capacity ? scratch : allocate(NULL, spelling.count + 1, 1);
    for (size_t i = 0; i < spelling.count; ++i) bytes[i] = (char)spelling.items[i];
    bytes[spelling.count] = 0;
    return mlirStringRefCreate(bytes, spelling.count);
}

static void release_string(MlirStringRef text, char *scratch) {
    if (text.data != scratch) free((void *)text.data);
}

static MlirType type(Builder *builder, int handle);

static MlirType compound_type(Builder *builder, const int32_t *record) {
    MlirContext context = builder->context;
    if (record[0] == TYPE_ARRAY) return mlirLLVMArrayTypeGet(type(builder, record[1]), (unsigned)record[2]);
    if (record[0] == TYPE_VECTOR) {
        int64_t dimension = record[2];
        return mlirVectorTypeGet(1, &dimension, type(builder, record[1]));
    }
    VyxMlirWords fields = words(builder, record[1]);
    MlirType local[16];
    MlirType *items = fields.count <= 16 ? local : allocate(NULL, fields.count, sizeof *items);
    for (size_t i = 0; i < fields.count; ++i) items[i] = type(builder, fields.items[i]);
    MlirType result;
    if (record[0] == TYPE_STRUCT || record[0] == TYPE_PACKED) {
        result = mlirLLVMStructTypeLiteralGet(context, (intptr_t)fields.count, items, record[0] == TYPE_PACKED);
    } else if (record[0] == TYPE_FUNC) {
        MlirType output = {NULL};
        if (record[2]) output = type(builder, record[2]);
        result = mlirFunctionTypeGet(context, (intptr_t)fields.count, items, record[2] != 0, &output);
    } else {
        result = mlirLLVMFunctionTypeGet(type(builder, record[2]), (intptr_t)fields.count, items, record[0] == TYPE_LLVM_VARARG);
    }
    if (items != local) free(items);
    return result;
}

static MlirType type(Builder *builder, int handle) {
    MlirContext context = builder->context;
    switch (handle) {
        case 0: return mlirLLVMVoidTypeGet(context);
        case TYPE_PTR: return mlirLLVMPointerTypeGet(context, 0);
        case TYPE_PTR_MARKER: return mlirLLVMPointerTypeGet(context, 1);
        case TYPE_PTR_SHARED: return mlirLLVMPointerTypeGet(context, 3);
        case TYPE_F16: return mlirF16TypeGet(context);
        case TYPE_BF16: return mlirBF16TypeGet(context);
        case TYPE_INDEX: return mlirIndexTypeGet(context);
        case TYPE_F32: return mlirF32TypeGet(context);
        case TYPE_F64: return mlirF64TypeGet(context);
    }
    if (handle < 0) return mlirIntegerTypeGet(context, (unsigned)-handle);
    size_t index = (size_t)handle;
    if (index >= builder->type_capacity) {
        size_t capacity = grow(builder->type_capacity, index);
        builder->types = allocate(builder->types, capacity, sizeof *builder->types);
        memset(builder->types + builder->type_capacity, 0, (capacity - builder->type_capacity) * sizeof *builder->types);
        builder->type_capacity = capacity;
    }
    if (mlirTypeIsNull(builder->types[index])) {
        MlirType result = compound_type(builder, words(builder, handle).items);
        builder->types[index] = result;
    }
    return builder->types[index];
}

static MlirAttribute byte_attribute(Builder *builder, int kind, int handle) {
    char scratch[128];
    MlirStringRef text = string(builder, handle, scratch, sizeof scratch);
    MlirAttribute result;
    if (kind == ATTR_SYMBOL) result = mlirFlatSymbolRefAttrGet(builder->context, text);
    else if (kind == ATTR_STRING) result = mlirStringAttrGet(builder->context, text);
    else result = mlirAttributeParseGet(builder->context, text);
    release_string(text, scratch);
    return result;
}

static uint64_t bits(const int32_t *data) {
    return (uint32_t)data[0] | ((uint64_t)(uint32_t)data[1] << 32);
}

static MlirNamedAttribute named_attribute(Builder *builder, const int32_t *row);

static MlirAttribute attribute(Builder *builder, const int32_t *row) {
    MlirContext context = builder->context;
    int kind = row[0], value = row[2];
    switch (kind) {
        case ATTR_SYMBOL:
        case ATTR_STRING:
        case ATTR_ENUM:
            return byte_attribute(builder, kind, value);
        case ATTR_I64:
            return mlirIntegerAttrGet(mlirIntegerTypeGet(context, 64), value);
        case ATTR_INT: {
            const int32_t *integer = words(builder, value).items;
            return mlirIntegerAttrGet(type(builder, integer[0]), (int64_t)bits(integer + 1));
        }
        case ATTR_FLOAT: {
            // MLIR 18's FloatAttr C constructor accepts double. Its hex
            // attribute parser also preserves f32 NaN payloads exactly.
            const int32_t *floating = words(builder, value).items;
            int width = floating[0] == TYPE_F32 ? 32 : 64;
            char spelling[40];
            snprintf(spelling, sizeof spelling, "0x%" PRIX64 " : f%d", bits(floating + 1), width);
            return mlirAttributeParseGet(context, mlirStringRefCreateFromCString(spelling));
        }
        case ATTR_TYPE:
            return mlirTypeAttrGet(type(builder, value));
        case ATTR_I32_ARRAY: {
            VyxMlirWords list = words(builder, value);
            return mlirDenseI32ArrayGet(context, (intptr_t)list.count, list.items);
        }
        case ATTR_I64_ARRAY: {
            VyxMlirWords list = words(builder, value);
            int64_t local[8];
            int64_t *items = list.count <= 8 ? local : allocate(NULL, list.count, sizeof *items);
            for (size_t i = 0; i < list.count; ++i) items[i] = list.items[i];
            MlirAttribute result = mlirDenseI64ArrayGet(context, (intptr_t)list.count, items);
            if (items != local) free(items);
            return result;
        }
        case ATTR_UNIT:
            return mlirUnitAttrGet(context);
        case ATTR_BOOL:
            return mlirBoolAttrGet(context, value != 0);
        case ATTR_SYMBOLS:
        case ATTR_I32_LIST: {
            VyxMlirWords list = words(builder, value);
            MlirAttribute *items = list.count ? allocate(NULL, list.count, sizeof *items) : NULL;
            MlirType i32 = mlirIntegerTypeGet(context, 32);
            for (size_t i = 0; i < list.count; ++i)
                items[i] = kind == ATTR_SYMBOLS ? byte_attribute(builder, ATTR_SYMBOL, list.items[i])
                                              : mlirIntegerAttrGet(i32, list.items[i]);
            MlirAttribute result = mlirArrayAttrGet(context, (intptr_t)list.count, items);
            free(items);
            return result;
        }
        case ATTR_NESTED_SYMBOL: {
            const int32_t *symbols = words(builder, value).items;
            char buffer[128];
            MlirStringRef root = string(builder, symbols[0], buffer, sizeof buffer);
            MlirAttribute leaf = byte_attribute(builder, ATTR_SYMBOL, symbols[1]);
            MlirAttribute result = mlirSymbolRefAttrGet(context, root, 1, &leaf);
            release_string(root, buffer);
            return result;
        }
        case ATTR_DICT_ARRAY: {
            VyxMlirWords list = words(builder, value);
            MlirAttribute *items = list.count ? allocate(NULL, list.count, sizeof *items) : NULL;
            for (size_t i = 0; i < list.count; ++i) {
                VyxMlirWords entries = words(builder, list.items[i]);
                MlirNamedAttribute *named = entries.count ? allocate(NULL, entries.count, sizeof *named) : NULL;
                for (size_t j = 0; j < entries.count; ++j)
                    named[j] = named_attribute(builder, words(builder, entries.items[j]).items);
                items[i] = mlirDictionaryAttrGet(context, (intptr_t)entries.count, named);
                free(named);
            }
            MlirAttribute result = mlirArrayAttrGet(context, (intptr_t)list.count, items);
            free(items);
            return result;
        }
    }
    return (MlirAttribute){NULL};
}

static MlirNamedAttribute named_attribute(Builder *builder, const int32_t *row) {
    char scratch[48];
    MlirStringRef key = string(builder, row[1], scratch, sizeof scratch);
    MlirIdentifier name = mlirIdentifierGet(builder->context, key);
    release_string(key, scratch);
    return mlirNamedAttributeGet(name, attribute(builder, row));
}

static void bind(Frame *frame, int id, MlirValue value) {
    size_t index = (size_t)id;
    if (index >= frame->value_capacity) {
        size_t capacity = grow(frame->value_capacity, index);
        frame->values = allocate(frame->values, capacity, sizeof *frame->values);
        memset(frame->values + frame->value_capacity, 0, (capacity - frame->value_capacity) * sizeof *frame->values);
        frame->value_capacity = capacity;
    }
    frame->values[index] = value;
}

static MlirRegion region(Frame *frame, int handle);

static void operations(Frame *frame, MlirBlock block, const MlirBlock *labels, size_t label_count, int handle) {
    Builder *builder = frame->builder;
    MlirContext context = builder->context;
    VyxMlirWords code = words(builder, handle);
    for (size_t i = 0; builder->valid && i < code.count; i += OP_WIDTH) {
        const int32_t *op = code.items + i;
        char scratch[96];
        MlirStringRef name = string(builder, op[OP_NAME], scratch, sizeof scratch);
        MlirOperationState state = mlirOperationStateGet(name, builder->location);
        VyxMlirWords operands = words(builder, op[OP_OPERANDS]);
        MlirValue local[16];
        MlirValue *values = operands.count <= 16 ? local : allocate(NULL, operands.count, sizeof *values);
        for (size_t j = 0; j < operands.count; ++j) {
            size_t id = (size_t)operands.items[j];
            if (id >= frame->value_capacity || mlirValueIsNull(frame->values[id])) {
                fprintf(stderr, "vyxc: MLIR %.*s uses undefined value %zu\n", (int)name.length, name.data, id);
                builder->valid = 0;
                break;
            }
            values[j] = frame->values[id];
        }
        if (builder->valid && operands.count) mlirOperationStateAddOperands(&state, (intptr_t)operands.count, values);
        if (values != local) free(values);
        if (!builder->valid) { release_string(name, scratch); return; }
        if (op[OP_TYPE]) {
            MlirType result = type(builder, op[OP_TYPE]);
            mlirOperationStateAddResults(&state, 1, &result);
        }
        VyxMlirWords targets = words(builder, op[OP_TARGETS]);
        for (size_t j = 0; j < targets.count; ++j) {
            size_t id = (size_t)(targets.items[j] + 1);
            if (id >= label_count || mlirBlockIsNull(labels[id])) {
                fprintf(stderr, "vyxc: MLIR branch to undefined block %d\n", targets.items[j]);
                builder->valid = 0;
                break;
            }
            mlirOperationStateAddSuccessors(&state, 1, labels + id);
        }
        VyxMlirWords attributes = words(builder, op[OP_ATTRIBUTES]);
        for (size_t j = 0; j < attributes.count; ++j) {
            const int32_t *row = words(builder, attributes.items[j]).items;
            char key_buffer[48];
            MlirStringRef key = string(builder, row[1], key_buffer, sizeof key_buffer);
            MlirAttribute value = attribute(builder, row);
            if (!mlirAttributeIsNull(value)) {
                MlirNamedAttribute item = mlirNamedAttributeGet(mlirIdentifierGet(context, key), value);
                mlirOperationStateAddAttributes(&state, 1, &item);
            } else {
                fprintf(stderr, "vyxc: MLIR %.*s has an invalid %.*s attribute\n",
                    (int)name.length, name.data, (int)key.length, key.data);
                builder->valid = 0;
            }
            release_string(key, key_buffer);
        }
        VyxMlirWords regions = words(builder, op[OP_REGIONS]);
        for (size_t j = 0; builder->valid && j < regions.count; ++j) {
            if (labels) {
                MlirRegion child = region(frame, regions.items[j]);
                mlirOperationStateAddOwnedRegions(&state, 1, &child);
            } else {
                Frame child_frame = {builder, NULL, 0};
                MlirRegion child = region(&child_frame, regions.items[j]);
                mlirOperationStateAddOwnedRegions(&state, 1, &child);
                free(child_frame.values);
            }
        }
        MlirOperation built = mlirOperationCreate(&state);
        release_string(name, scratch);
        if (mlirOperationIsNull(built)) { builder->valid = 0; return; }
        mlirBlockAppendOwnedOperation(block, built);
        if (op[OP_TYPE]) bind(frame, op[OP_RESULT], mlirOperationGetResult(built, 0));
    }
}

static MlirBlock block(Frame *frame, int handle) {
    Builder *builder = frame->builder;
    VyxMlirWords args = words(builder, handle);
    size_t count = args.count / 2;
    MlirType local_types[16];
    MlirLocation local_locations[16];
    MlirType *types = count <= 16 ? local_types : allocate(NULL, count, sizeof *types);
    MlirLocation *locations = count <= 16 ? local_locations : allocate(NULL, count, sizeof *locations);
    for (size_t i = 0; i < count; ++i) {
        types[i] = type(builder, args.items[i * 2 + 1]);
        locations[i] = builder->location;
    }
    MlirBlock result = mlirBlockCreate((intptr_t)count, types, locations);
    for (size_t i = 0; i < count; ++i) bind(frame, args.items[i * 2], mlirBlockGetArgument(result, (intptr_t)i));
    if (types != local_types) free(types);
    if (locations != local_locations) free(locations);
    return result;
}

static MlirRegion region(Frame *frame, int handle) {
    VyxMlirWords blocks = words(frame->builder, handle);
    MlirRegion result = mlirRegionCreate();
    if (!blocks.count) return result;
    size_t label_count = 1;
    for (size_t i = 0; i < blocks.count; i += BLOCK_WIDTH) {
        size_t end = (size_t)(blocks.items[i + BLOCK_LABEL] + 2);
        if (end > label_count) label_count = end;
    }
    MlirBlock *labels = allocate(NULL, label_count, sizeof *labels);
    memset(labels, 0, label_count * sizeof *labels);
    // Create all blocks before emitting any successor references.
    for (size_t i = 0; i < blocks.count; i += BLOCK_WIDTH) {
        MlirBlock next = block(frame, blocks.items[i + BLOCK_ARGS]);
        mlirRegionAppendOwnedBlock(result, next);
        labels[blocks.items[i + BLOCK_LABEL] + 1] = next;
    }
    for (size_t i = 0; frame->builder->valid && i < blocks.count; i += BLOCK_WIDTH)
        operations(frame, labels[blocks.items[i + BLOCK_LABEL] + 1], labels, label_count, blocks.items[i + BLOCK_CODE]);
    free(labels);
    return result;
}

MlirModule vyx_mlir_build(MlirContext context, const VyxMlirInput *input) {
    MlirLocation location = mlirLocationUnknownGet(context);
    MlirModule module = mlirModuleCreateEmpty(location);
    Builder builder = {input, context, location, NULL, 0, 1};
    Frame root = {&builder, NULL, 0};
    operations(&root, mlirModuleGetBody(module), NULL, 0, input->operations);
    free(root.values);
    free(builder.types);
    if (builder.valid) return module;
    mlirModuleDestroy(module);
    return (MlirModule){NULL};
}
