#include "mlir-c/IR.h"
#include "mlir/CAPI/IR.h"
#include "mlir/Dialect/LLVMIR/LLVMDialect.h"
#include "mlir/IR/BuiltinAttributes.h"
#include "llvm/BinaryFormat/Dwarf.h"
#include "llvm/IR/Module.h"
#include "llvm-c/Core.h"
#include <vector>

using namespace mlir;
using namespace mlir::LLVM;

static llvm::StringRef text(MlirStringRef value) { return {value.data, value.length}; }
static DIFileAttr sourceFile(MLIRContext *ctx, llvm::StringRef path) {
    const auto split = path.find_last_of("/\\");
    if (split == llvm::StringRef::npos) return DIFileAttr::get(ctx, path, "");
    return DIFileAttr::get(ctx, path.substr(split + 1), path.substr(0, split));
}

// A thin, typed bridge to MLIR's LLVM debug metadata. These are real dialect
// attributes; the normal MLIR-to-LLVM translation owns DWARF/CodeView emission.
extern "C" MlirAttribute vyx_di_unit(MlirContext context, MlirStringRef path, int optimized) {
    auto *ctx = unwrap(context);
    auto file = sourceFile(ctx, text(path));
    auto id = DistinctAttr::create(UnitAttr::get(ctx));
    return wrap(DICompileUnitAttr::get(ctx, id, llvm::dwarf::DW_LANG_C_plus_plus, file,
        StringAttr::get(ctx, "Vyx"), optimized != 0, DIEmissionKind::Full));
}
extern "C" MlirAttribute vyx_di_function(MlirContext context, MlirAttribute unit,
    MlirStringRef path, MlirStringRef name, MlirStringRef linkage, unsigned line,
    intptr_t count, const MlirAttribute *types, int optimized) {
    auto *ctx=unwrap(context); auto cu=cast<DICompileUnitAttr>(unwrap(unit));
    auto file=sourceFile(ctx,text(path));
    llvm::SmallVector<DITypeAttr> signature;
    for(intptr_t i=0;i<count;++i) signature.push_back(dyn_cast_or_null<DITypeAttr>(unwrap(types[i])));
    auto type=DISubroutineTypeAttr::get(ctx,signature);
    auto flags=DISubprogramFlags::Definition;
    if(optimized) flags=flags|DISubprogramFlags::Optimized;
    return wrap(DISubprogramAttr::get(DistinctAttr::create(UnitAttr::get(ctx)),cu,file,
        text(name),text(linkage),file,line,line,flags,type));
}
extern "C" MlirAttribute vyx_di_block(MlirContext context, MlirAttribute parent,
    MlirStringRef path,unsigned line,unsigned column) {
    auto *ctx=unwrap(context);
    return wrap(DILexicalBlockAttr::get(cast<DIScopeAttr>(unwrap(parent)),sourceFile(ctx,text(path)),line,column));
}
extern "C" MlirAttribute vyx_di_basic(MlirContext context,MlirStringRef name,uint64_t bits,unsigned encoding) {
    return wrap(DIBasicTypeAttr::get(unwrap(context),llvm::dwarf::DW_TAG_base_type,text(name),bits,encoding));
}
extern "C" MlirAttribute vyx_di_pointer(MlirContext context,MlirStringRef name,MlirAttribute target,uint64_t bits,unsigned align) {
    auto *ctx=unwrap(context);
    return wrap(DIDerivedTypeAttr::get(ctx,llvm::dwarf::DW_TAG_pointer_type,StringAttr::get(ctx,text(name)),
        dyn_cast_or_null<DITypeAttr>(unwrap(target)),bits,align,0));
}
extern "C" MlirAttribute vyx_di_member(MlirContext context,MlirStringRef name,MlirAttribute base,uint64_t bits,unsigned align,uint64_t offset) {
    auto *ctx=unwrap(context);
    return wrap(DIDerivedTypeAttr::get(ctx,llvm::dwarf::DW_TAG_member,StringAttr::get(ctx,text(name)),
        cast<DITypeAttr>(unwrap(base)),bits,align,offset));
}
extern "C" MlirAttribute vyx_di_record(MlirContext context,MlirStringRef name,uint64_t bits,uint64_t align,
    intptr_t count,const MlirAttribute *members) {
    auto *ctx=unwrap(context); llvm::SmallVector<DINodeAttr> fields;
    for(intptr_t i=0;i<count;++i) fields.push_back(cast<DINodeAttr>(unwrap(members[i])));
    return wrap(DICompositeTypeAttr::get(ctx,llvm::dwarf::DW_TAG_structure_type,StringAttr::get(ctx,text(name)),
        {},0,{},{},DIFlags::Zero,bits,align,fields));
}
extern "C" MlirAttribute vyx_di_array(MlirContext context,MlirStringRef name,MlirAttribute element,uint64_t bits,uint64_t align,int64_t count) {
    auto *ctx=unwrap(context);auto i64=IntegerType::get(ctx,64);
    auto range=DISubrangeAttr::get(ctx,IntegerAttr::get(i64,count),IntegerAttr::get(i64,0),{},{});
    llvm::SmallVector<DINodeAttr> bounds{range};
    return wrap(DICompositeTypeAttr::get(ctx,llvm::dwarf::DW_TAG_array_type,StringAttr::get(ctx,text(name)),
        {},0,{},cast<DITypeAttr>(unwrap(element)),DIFlags::Zero,bits,align,bounds));
}
extern "C" MlirAttribute vyx_di_variable(MlirContext context,MlirAttribute scope,MlirStringRef name,MlirStringRef path,
        unsigned line,unsigned arg,unsigned alignment,MlirAttribute type) {
    auto *ctx=unwrap(context);
    return wrap(DILocalVariableAttr::get(cast<DIScopeAttr>(unwrap(scope)),text(name),sourceFile(ctx,text(path)),line,
        arg,alignment,cast<DITypeAttr>(unwrap(type))));
}
extern "C" MlirAttribute vyx_di_expression(MlirContext context) { return wrap(DIExpressionAttr::get(unwrap(context))); }
extern "C" void vyx_di_module_flags(LLVMModuleRef opaque,int codeView) {
    auto *module=llvm::unwrap(opaque);
    if(codeView && !module->getModuleFlag("CodeView")) module->addModuleFlag(llvm::Module::Warning,"CodeView",1u);
}
