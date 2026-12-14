#!/usr/bin/env bash
set -euo pipefail
source .github/ci/lineage.sh
args=(-G Ninja "-DVYX_LLVM_BIN=$VYX_LLVM_BIN")
if [[ $host_id != linux-* ]]; then
    args+=("-DCMAKE_PREFIX_PATH=$VYX_CI_PREFIX" "-DMLIR_DIR=$VYX_CI_PREFIX/lib/cmake/mlir"
           "-DLLVM_DIR=$VYX_CI_PREFIX/lib/cmake/llvm" -DCMAKE_BUILD_TYPE=Release)
fi
case "$1" in
    mothers)
        cmake -S . -B build "${args[@]}"
        cmake --build build --target "transition-$mother"
        ;;
    compiler)
        seed="$scratch/seed"
        if [[ $host_id == linux-* ]]; then
            rustc -vV | grep '^LLVM version: 19\.'
            cargo --version
            args+=(-DVYX_TEST_RUST_CLANG=/usr/lib/llvm-19/bin/clang)
        fi
        cmake -S . -B build "${args[@]}" \
            "-DVYX_SEED_COMPILER=$(native_path "$seed/bin/vyxc$exe")" \
            "-DVYX_SEED_RUNTIME=$(native_path "$seed/lib/vyx_runtime.a")" \
            "-DPython3_EXECUTABLE=$(native_path "$(command -v python)")"
        cmake --build build
        test ! -e build/transitions
        ;;
    *) die "Expected mothers or compiler" ;;
esac
