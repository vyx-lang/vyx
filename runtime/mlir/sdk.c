#include "sdk.h"

#include "llvm-c/Core.h"
#include "mlir-c/BuiltinAttributes.h"
#include "mlir-c/BuiltinTypes.h"
#include "mlir-c/Dialect/LLVM.h"
#include "mlir-c/IR.h"
#include "mlir-c/Pass.h"
#include "mlir-c/RegisterEverything.h"
#include "mlir-c/Target/LLVMIR.h"

#include <stdio.h>
#include <string.h>

typedef struct {
    VyxMlirWrite write;
    void *user;
} Output;

static void print_mlir(MlirStringRef chunk, void *opaque) {
    Output *output = opaque;
    output->write(chunk.data, chunk.length, output->user);
}

static void print_diagnostic(MlirStringRef chunk, void *unused) {
    (void)unused;
    fwrite(chunk.data, 1, chunk.length, stderr);
}

static MlirNamedAttribute named(MlirContext context, const char *name, MlirAttribute value) {
    MlirIdentifier key = mlirIdentifierGet(context, mlirStringRefCreateFromCString(name));
    return mlirNamedAttributeGet(key, value);
}

static MlirValue literal_op(MlirBlock block, MlirLocation location, const char *name,
                            MlirType result, intptr_t operand_count, const MlirValue *operands,
                            const MlirNamedAttribute *attribute) {
    MlirOperationState state = mlirOperationStateGet(mlirStringRefCreateFromCString(name), location);
    if (operand_count) mlirOperationStateAddOperands(&state, operand_count, operands);
    if (!mlirTypeIsNull(result)) mlirOperationStateAddResults(&state, 1, &result);
    if (attribute) mlirOperationStateAddAttributes(&state, 1, attribute);
    MlirOperation op = mlirOperationCreate(&state);
    mlirBlockAppendOwnedOperation(block, op);
    return mlirTypeIsNull(result) ? (MlirValue){NULL} : mlirOperationGetResult(op, 0);
}

static void emit_text_literal(MlirContext context, MlirBlock module, MlirOperation first, size_t index,
                              VyxMlirBytes text) {
    MlirLocation location = mlirLocationUnknownGet(context);
    MlirType i32 = mlirIntegerTypeGet(context, 32), i8 = mlirIntegerTypeGet(context, 8);
    MlirType bytes_type = mlirLLVMArrayTypeGet(i8, (unsigned)text.size);
    MlirType fields[] = {i32, bytes_type};
    MlirType layout = mlirLLVMStructTypeLiteralGet(context, 2, fields, false);
    MlirRegion initializer = mlirRegionCreate();
    MlirBlock init = mlirBlockCreate(0, NULL, NULL);
    mlirRegionAppendOwnedBlock(initializer, init);

    MlirValue aggregate = literal_op(init, location, "llvm.mlir.undef", layout, 0, NULL, NULL);
    MlirNamedAttribute length = named(context, "value", mlirIntegerAttrGet(i32, (int64_t)text.size));
    MlirNamedAttribute bytes = named(context, "value",
        mlirStringAttrGet(context, mlirStringRefCreate(text.data, text.size)));
    MlirValue values[] = {
        literal_op(init, location, "llvm.mlir.constant", i32, 0, NULL, &length),
        literal_op(init, location, "llvm.mlir.constant", bytes_type, 0, NULL, &bytes),
    };
    for (int64_t i = 0; i < 2; ++i) {
        MlirValue operands[] = {aggregate, values[i]};
        MlirNamedAttribute position = named(context, "position", mlirDenseI64ArrayGet(context, 1, &i));
        aggregate = literal_op(init, location, "llvm.insertvalue", layout, 2, operands, &position);
    }
    literal_op(init, location, "llvm.return", (MlirType){NULL}, 1, &aggregate, NULL);

    char symbol[48];
    snprintf(symbol, sizeof symbol, "__vyx_str_%zu", index);
    MlirNamedAttribute attributes[] = {
        named(context, "sym_name", mlirStringAttrGet(context, mlirStringRefCreateFromCString(symbol))),
        named(context, "global_type", mlirTypeAttrGet(layout)),
        named(context, "constant", mlirUnitAttrGet(context)),
        named(context, "linkage", mlirAttributeParseGet(context,
            mlirStringRefCreateFromCString("#llvm.linkage<private>"))),
    };
    MlirOperationState state = mlirOperationStateGet(mlirStringRefCreateFromCString("llvm.mlir.global"), location);
    mlirOperationStateAddAttributes(&state, sizeof attributes / sizeof *attributes, attributes);
    mlirOperationStateAddOwnedRegions(&state, 1, &initializer);
    MlirOperation global = mlirOperationCreate(&state);
    if (mlirOperationIsNull(first)) mlirBlockAppendOwnedOperation(module, global);
    else mlirBlockInsertOwnedOperationBefore(module, first, global);
}

// The assembly layer still supplies SSA names and the remaining ABI
// templates. These records carry the inputs to the actual operation builder.
typedef struct {
    const VyxMlirInput *input;
    int valid;
} Materialization;

static void materialize_operation(MlirOperation draft, void *opaque) {
    Materialization *state_output = opaque;
    MlirStringRef operation = mlirIdentifierStr(mlirOperationGetName(draft));
    int required = mlirStringRefEqual(operation, mlirStringRefCreateFromCString("vyx.draft"));
    if (!required && !mlirStringRefEqual(operation, mlirStringRefCreateFromCString("llvm.mlir.zero"))) return;
    MlirAttribute marker = mlirOperationGetDiscardableAttributeByName(draft, mlirStringRefCreateFromCString("vyx.recipe"));
    if (!required && mlirAttributeIsNull(marker)) return;
    if (mlirAttributeIsNull(marker) || !mlirAttributeIsAInteger(marker)) {
        state_output->valid = 0;
        return;
    }
    uint64_t index = mlirIntegerAttrGetValueUInt(marker);
    if (index >= state_output->input->recipe_count) {
        state_output->valid = 0;
        return;
    }
    const VyxMlirRecipe *recipe = &state_output->input->recipes[index];
    MlirContext context = mlirOperationGetContext(draft);
    MlirStringRef name = mlirStringRefCreate(recipe->name.data, recipe->name.size);
    const char *dot = memchr(name.data, '.', name.length);
    if (dot) mlirContextGetOrLoadDialect(context, mlirStringRefCreate(name.data, dot - name.data));
    if (!mlirContextIsRegisteredOperation(context, name)) {
        fprintf(stderr, "vyxc: MLIR SDK has no builder for %.*s\n", (int)name.length, name.data);
        state_output->valid = 0;
        return;
    }
    MlirOperationState state = mlirOperationStateGet(name, mlirOperationGetLocation(draft));
    intptr_t count = mlirOperationGetNumOperands(draft);
    for (intptr_t i = 0; i < count; ++i) {
        MlirValue value = mlirOperationGetOperand(draft, i);
        mlirOperationStateAddOperands(&state, 1, &value);
    }
    intptr_t results = mlirOperationGetNumResults(draft);
    for (intptr_t i = 0; i < results; ++i) {
        MlirType type = mlirValueGetType(mlirOperationGetResult(draft, i));
        mlirOperationStateAddResults(&state, 1, &type);
    }
    if (recipe->attribute_kind != VYX_MLIR_NO_ATTRIBUTE) {
        MlirAttribute attribute;
        if (recipe->attribute_kind == VYX_MLIR_SYMBOL_ATTRIBUTE)
            attribute = mlirFlatSymbolRefAttrGet(context, mlirStringRefCreate(recipe->symbol.data, recipe->symbol.size));
        else attribute = mlirIntegerAttrGet(mlirIntegerTypeGet(context, 64), recipe->integer);
        MlirNamedAttribute item = named(context, recipe->key.data, attribute);
        mlirOperationStateAddAttributes(&state, 1, &item);
    }
    MlirOperation op = mlirOperationCreate(&state);
    mlirBlockInsertOwnedOperationBefore(mlirOperationGetBlock(draft), draft, op);
    for (intptr_t i = 0; i < results; ++i)
        mlirValueReplaceAllUsesOfWith(mlirOperationGetResult(draft, i), mlirOperationGetResult(op, i));
    mlirOperationDestroy(draft);
}

static void attach_companion(MlirOperation module, const char *key, VyxMlirBytes source) {
    if (!source.data) return;
    MlirAttribute text = mlirStringAttrGet(mlirOperationGetContext(module),
        mlirStringRefCreate(source.data, source.size));
    mlirOperationSetDiscardableAttributeByName(module, mlirStringRefCreateFromCString(key), text);
}

static int operation_is(MlirOperation op, const char *name) {
    return mlirStringRefEqual(mlirIdentifierStr(mlirOperationGetName(op)),
                              mlirStringRefCreateFromCString(name));
}

static void graph_entry(Output *output, char kind, MlirStringRef name) {
    // Kind followed by the little-endian byte length of the symbol.
    char header[] = {kind, (char)name.length, (char)(name.length >> 8),
                    (char)(name.length >> 16), (char)(name.length >> 24)};
    output->write(header, sizeof header, output->user);
    if (name.length) print_mlir(name, output);
}

static void graph_call(MlirOperation op, void *opaque) {
    Output *output = opaque;
    if (operation_is(op, "func.call")) {
        MlirAttribute callee = mlirOperationGetInherentAttributeByName(op, mlirStringRefCreateFromCString("callee"));
        graph_entry(output, 2, mlirFlatSymbolRefAttrGetValue(callee));
    } else if (operation_is(op, "func.call_indirect") || operation_is(op, "llvm.call") ||
               operation_is(op, "llvm.invoke")) {
        graph_entry(output, 3, mlirStringRefCreate(NULL, 0));
    }
}

static void print_call_graph(MlirModule module, Output *output) {
    MlirOperation op = mlirBlockGetFirstOperation(mlirModuleGetBody(module));
    while (!mlirOperationIsNull(op)) {
        if (operation_is(op, "func.func") &&
            !mlirBlockIsNull(mlirRegionGetFirstBlock(mlirOperationGetRegion(op, 0)))) {
            MlirAttribute name = mlirOperationGetInherentAttributeByName(op, mlirStringRefCreateFromCString("sym_name"));
            graph_entry(output, 1, mlirStringAttrGetValue(name));
            mlirOperationWalk(op, graph_call, output, MlirWalkPreOrder);
        }
        op = mlirOperationGetNextInBlock(op);
    }
}

int vyx_mlir_transform_v1(const VyxMlirInput *input, const char *passes,
                          int format, VyxMlirWrite write, void *user) {
    static int passes_registered;
    if (*passes && !passes_registered) {
        mlirRegisterAllPasses();
        passes_registered = 1;
    }
    MlirDialectRegistry registry = mlirDialectRegistryCreate();
    mlirRegisterAllDialects(registry);
    MlirContext context = mlirContextCreateWithRegistry(registry, false);
    mlirDialectRegistryDestroy(registry);
    mlirContextSetAllowUnregisteredDialects(context, true);
    MlirModule module = mlirModuleCreateParse(context, mlirStringRefCreate(input->source.data, input->source.size));
    int valid = !mlirModuleIsNull(module);
    if (valid) {
        MlirOperation operation = mlirModuleGetOperation(module);
        attach_companion(operation, "vyx.cabi.imports", input->imports);
        attach_companion(operation, "vyx.cabi.exports", input->exports);
        if (input->literal_count)
            mlirContextGetOrLoadDialect(context, mlirStringRefCreateFromCString("llvm"));
        MlirBlock body = mlirModuleGetBody(module);
        MlirOperation first = mlirBlockGetFirstOperation(body);
        for (size_t i = 0; i < input->literal_count; ++i)
            emit_text_literal(context, body, first, i, input->literals[i]);
        Materialization construction = {input, 1};
        mlirOperationWalk(operation, materialize_operation, &construction, MlirWalkPostOrder);
        valid = construction.valid;
        mlirContextSetAllowUnregisteredDialects(context, false);
        if (valid && *passes) {
            MlirPassManager manager = mlirPassManagerCreate(context);
            MlirLogicalResult parsed = mlirParsePassPipeline(
                mlirPassManagerGetAsOpPassManager(manager), mlirStringRefCreateFromCString(passes),
                print_diagnostic, NULL);
            valid = mlirLogicalResultIsSuccess(parsed)
                && mlirLogicalResultIsSuccess(mlirPassManagerRunOnOp(manager, operation));
            mlirPassManagerDestroy(manager);
        } else if (valid) {
            valid = mlirOperationVerify(operation);
        }
        if (valid && format == VYX_MLIR_LLVM_IR) {
            mlirRegisterAllLLVMTranslations(context);
            LLVMContextRef llvm_context = LLVMContextCreate();
            LLVMModuleRef output = mlirTranslateModuleToLLVMIR(operation, llvm_context);
            valid = output != NULL;
            if (valid) {
                char *text = LLVMPrintModuleToString(output);
                write(text, strlen(text), user);
                LLVMDisposeMessage(text);
                LLVMDisposeModule(output);
            }
            LLVMContextDispose(llvm_context);
        } else if (valid) {
            Output output = {write, user};
            if (format == VYX_MLIR_CALL_GRAPH) print_call_graph(module, &output);
            else {
                mlirOperationPrint(operation, print_mlir, &output);
                write("\n", 1, user);
            }
        }
        mlirModuleDestroy(module);
    }
    mlirContextDestroy(context);
    return valid;
}
