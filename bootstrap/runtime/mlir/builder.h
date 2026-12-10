#ifndef VYX_MLIR_BUILDER_H
#define VYX_MLIR_BUILDER_H

#include "sdk.h"
#include "mlir-c/IR.h"

MlirModule vyx_mlir_build(MlirContext context, const VyxMlirInput *input);

#endif
