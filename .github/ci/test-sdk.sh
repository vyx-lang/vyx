#!/usr/bin/env bash
# Exercise the installed archive, not a compiler from the build tree.
set -euo pipefail
repo=$PWD
assets=$(realpath "$1")
root=$(mktemp -d "${RUNNER_TEMP:-/tmp}/vyxc-installed.XXXXXXXX")
trap 'rm -rf -- "$root"' EXIT
(cd "$assets" && sha256sum -c vyxc-linux-x86_64.tar.gz.sha256)
tar -xzf "$assets/vyxc-linux-x86_64.tar.gz" -C "$root"
cc="$root/bin/vyxc"
cd "$root"
"$cc" new hello
"$cc" run --manifest hello/Vyx.toml -j2
# The version hook stores its own CMake cache next to the manifest. Use a
# fresh source bundle so it cannot pick up a previous SDK's install path.
mkdir src
git -C "$repo" archive HEAD -- Vyx.toml compiler cmake/CompilerVersion.cmake cmake/CompilerVersion.vyx | tar -x -C src
"$cc" build --manifest src/Vyx.toml -j2 --build-dir "$root/project" --artifact-file "$root/compiler.txt"
VYX_RUNTIME="$root/lib/vyx_runtime.a" VYX_STDLIB="$root/stdlib" VYX_CLANG=clang-18 \
    VYX_MLIR_LIBRARY="$root/lib/libvyx_mlir.so" \
    "$(cat compiler.txt)" "$repo/tests/native.vyx" --emit=exe -o modular-probe
expect_42() {
    local status=0
    "$1" || status=$?
    test "$status" -eq 42
}
expect_42 ./modular-probe > native-output
test "$(cat native-output)" = AB
"$cc" "$repo/tests/closures.vyx" --emit=exe -o closures
expect_42 ./closures
cat > provider.vyx <<'VYX'
export "dci" { pub fn answer() -> i32 { return 42; } }
VYX
cat > client.vyx <<'VYX'
@[dcib_import("answer.dcib")]
extern "dci" { pub fn answer() -> i32; }
fn main() -> i32 { return answer(); }
VYX
"$cc" provider.vyx --emit=dcib -o answer.dcib
"$cc" provider.vyx --emit=obj -o provider.o
"$cc" client.vyx --emit=obj -o client.o
clang-18 client.o provider.o -o linked
mv answer.dcib answer.offline
expect_42 ./linked
