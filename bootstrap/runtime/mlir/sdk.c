#include "builder.h"

#include "llvm-c/Core.h"
#include "mlir-c/BuiltinAttributes.h"
#include "mlir-c/IR.h"
#include "mlir-c/Pass.h"
#include "mlir-c/RegisterEverything.h"
#include "mlir-c/Target/LLVMIR.h"

#include <stdio.h>
#include <stdlib.h>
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

static int llvm_name_starts(LLVMValueRef value, const char *prefix) {
    size_t size = 0, len = strlen(prefix);
    const char *name = LLVMGetValueName2(value, &size);
    return size >= len && memcmp(name, prefix, len) == 0;
}

/* Keep the bootstrap translator equivalent to the self-hosted SDK. A
   callsite attribute survives intrinsic declaration canonicalization by a
   newer LLVM linker; the direct calling function must also be convergent. */
static int preserve_nvvm_convergence(LLVMModuleRef module, LLVMContextRef context) {
    unsigned kind = LLVMGetEnumAttributeKindForName("convergent", 10);
    if (!kind) return 0;
    LLVMAttributeRef attr = LLVMCreateEnumAttribute(context, kind, 0);
    for (LLVMValueRef f = LLVMGetFirstFunction(module); f; f = LLVMGetNextFunction(f))
        if (llvm_name_starts(f, "llvm.nvvm.mma.")) LLVMAddAttributeAtIndex(f, LLVMAttributeFunctionIndex, attr);
    int changed;
    do {
        changed = 0;
        for (LLVMValueRef f = LLVMGetFirstFunction(module); f; f = LLVMGetNextFunction(f))
            for (LLVMBasicBlockRef b = LLVMGetFirstBasicBlock(f); b; b = LLVMGetNextBasicBlock(b))
                for (LLVMValueRef i = LLVMGetFirstInstruction(b); i; i = LLVMGetNextInstruction(i)) {
                    if (!LLVMIsACallInst(i)) continue;
                    LLVMValueRef callee = LLVMGetCalledValue(i);
                    if (!LLVMIsAInlineAsm(callee) && (!LLVMIsAFunction(callee) || !LLVMGetEnumAttributeAtIndex(callee, LLVMAttributeFunctionIndex, kind))) continue;
                    LLVMAddCallSiteAttribute(i, LLVMAttributeFunctionIndex, attr);
                    if (!LLVMGetEnumAttributeAtIndex(f, LLVMAttributeFunctionIndex, kind)) {
                        LLVMAddAttributeAtIndex(f, LLVMAttributeFunctionIndex, attr);
                        changed = 1;
                    }
                }
    } while (changed);
    return 1;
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

typedef struct {
    char *data;
    size_t length, capacity;
} Assembly;

static void append_assembly(MlirStringRef text, void *opaque) {
    Assembly *source = opaque;
    if (text.length >= SIZE_MAX - source->length) {
        fputs("vyxc: MLIR adapter is too large\n", stderr);
        exit(1);
    }
    size_t next = source->length + text.length;
    if (next >= source->capacity) {
        size_t capacity = next + 1;
        if (capacity <= SIZE_MAX / 2) capacity *= 2;
        char *data = realloc(source->data, capacity);
        if (!data) {
            fputs("vyxc: out of memory loading MLIR adapter\n", stderr);
            exit(1);
        }
        source->data = data;
        source->capacity = capacity;
    }
    memcpy(source->data + source->length, text.data, text.length);
    source->data[next] = 0;
    source->length = next;
}

// DCI toolchain adapters are supplied as assembly. Give their parser only
// the function declarations needed to verify calls to the Vyx module.
// The SDK-built bodies and globals remain in their original module.
static int import_adapters(MlirContext context, MlirModule module, VyxMlirBytes adapters) {
    const MlirStringRef marker = mlirStringRefCreateFromCString("vyx.dci_import_stub");
    const MlirStringRef name_key = mlirStringRefCreateFromCString("sym_name");
    const MlirStringRef type_key = mlirStringRefCreateFromCString("function_type");
    const MlirStringRef visibility_key = mlirStringRefCreateFromCString("sym_visibility");
    const MlirStringRef func = mlirStringRefCreateFromCString("func.func");
    const MlirLocation location = mlirLocationUnknownGet(context);
    Assembly source = {NULL, 0, 0};
    MlirBlock body = mlirModuleGetBody(module);
    for (MlirOperation op = mlirBlockGetFirstOperation(body); !mlirOperationIsNull(op);
         op = mlirOperationGetNextInBlock(op)) {
        if (!operation_is(op, "func.func")) continue;
        MlirNamedAttribute attrs[] = {
            mlirNamedAttributeGet(mlirIdentifierGet(context, name_key), mlirOperationGetInherentAttributeByName(op, name_key)),
            mlirNamedAttributeGet(mlirIdentifierGet(context, type_key), mlirOperationGetInherentAttributeByName(op, type_key)),
            mlirNamedAttributeGet(mlirIdentifierGet(context, visibility_key),
                                  mlirStringAttrGet(context, mlirStringRefCreateFromCString("private"))),
            mlirNamedAttributeGet(mlirIdentifierGet(context, marker), mlirUnitAttrGet(context)),
        };
        MlirOperationState state = mlirOperationStateGet(func, location);
        mlirOperationStateAddAttributes(&state, sizeof attrs / sizeof *attrs, attrs);
        MlirRegion empty = mlirRegionCreate();
        mlirOperationStateAddOwnedRegions(&state, 1, &empty);
        MlirOperation stub = mlirOperationCreate(&state);
        mlirOperationPrint(stub, append_assembly, &source);
        append_assembly(mlirStringRefCreate("\n", 1), &source);
        mlirOperationDestroy(stub);
    }
    append_assembly(mlirStringRefCreate(adapters.data, adapters.size), &source);
    MlirModule foreign = mlirModuleCreateParse(context, mlirStringRefCreate(source.data, source.length));
    free(source.data);
    if (mlirModuleIsNull(foreign)) return 0;
    MlirOperation op = mlirBlockGetFirstOperation(mlirModuleGetBody(foreign));
    while (!mlirOperationIsNull(op)) {
        MlirOperation next = mlirOperationGetNextInBlock(op);
        if (mlirAttributeIsNull(mlirOperationGetDiscardableAttributeByName(op, marker))) {
            mlirOperationRemoveFromParent(op);
            mlirBlockAppendOwnedOperation(body, op);
        }
        op = next;
    }
    mlirModuleDestroy(foreign);
    return 1;
}

int vyx_mlir_transform_v2(const VyxMlirInput *input, const char *passes,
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
    const char *dialects[] = {"arith", "builtin", "cf", "func", "llvm", "scf"};
    for (size_t i = 0; i < sizeof dialects / sizeof *dialects; ++i)
        mlirContextGetOrLoadDialect(context, mlirStringRefCreateFromCString(dialects[i]));
    MlirModule module = vyx_mlir_build(context, input);
    int valid = !mlirModuleIsNull(module);
    if (valid && input->adapters.size) {
        valid = import_adapters(context, module, input->adapters);
        if (!valid) mlirModuleDestroy(module);
    }
    if (valid) {
        MlirOperation operation = mlirModuleGetOperation(module);
        attach_companion(operation, "vyx.cabi.imports", input->imports);
        attach_companion(operation, "vyx.cabi.exports", input->exports);
        valid = mlirOperationVerify(operation);
        if (valid && *passes) {
            MlirPassManager manager = mlirPassManagerCreate(context);
            MlirLogicalResult parsed = mlirParsePassPipeline(
                mlirPassManagerGetAsOpPassManager(manager), mlirStringRefCreateFromCString(passes),
                print_diagnostic, NULL);
            valid = mlirLogicalResultIsSuccess(parsed)
                && mlirLogicalResultIsSuccess(mlirPassManagerRunOnOp(manager, operation));
            mlirPassManagerDestroy(manager);
        }
        if (valid && format == VYX_MLIR_LLVM_IR) {
            mlirRegisterAllLLVMTranslations(context);
            LLVMContextRef llvm_context = LLVMContextCreate();
            LLVMModuleRef output = mlirTranslateModuleToLLVMIR(operation, llvm_context);
            valid = output != NULL;
            if (valid) valid = preserve_nvvm_convergence(output, llvm_context);
            if (valid) {
                char *text = LLVMPrintModuleToString(output);
                write(text, strlen(text), user);
                LLVMDisposeMessage(text);
            }
            if (output) LLVMDisposeModule(output);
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
