#!/usr/bin/env bash
# Exercise the installed archive, not a compiler from the build tree.
set -euo pipefail
source .github/ci/lineage.sh
repo=$PWD
assets=$(realpath "$1")
root=$(mktemp -d "$scratch/vyxc-installed.XXXXXXXX")
trap 'rm -rf -- "$root"' EXIT
(cd "$assets" && [[ $(cat "$sdk_asset.sha256") == "$(checksum "$sdk_asset")" ]])
tar -xzf "$assets/$sdk_asset" -C "$root"
[[ $(cat "$root/source-commit") == "$head_sha" ]]
cc="$root/bin/vyxc$exe"
clang=$(native_path "$(command -v clang)")
if [[ $host_id == linux-* ]]; then clang=$(command -v clang-18); fi
cd "$root"
"$cc" new hello
"$cc" run --manifest hello/Vyx.toml -j2
# The version hook stores its own CMake cache next to the manifest. Use a
# fresh source bundle so it cannot pick up a previous SDK's install path.
mkdir src
git -C "$repo" archive HEAD -- Vyx.toml compiler cmake/CompilerVersion.cmake cmake/CompilerVersion.vyx | tar -xf - -C src
"$cc" build --manifest src/Vyx.toml -j2 --build-dir "$root/project" --artifact-file "$root/compiler.txt"
VYX_RUNTIME="$(native_path "$root/lib/vyx_runtime.a")" VYX_STDLIB="$(native_path "$root/stdlib")" VYX_CLANG="$clang" \
    VYX_MLIR_LIBRARY="$(native_path "$root/$mlir")" \
    "$(tr -d '\r' < compiler.txt)" "$repo/tests/native.vyx" --emit=exe -o "modular-probe$exe"
expect_42() {
    local status=0
    "$1" || status=$?
    test "$status" -eq 42
}
expect_42 "./modular-probe$exe" > native-output
test "$(cat native-output)" = AB
"$cc" "$repo/tests/closures.vyx" --emit=exe -o "closures$exe"
expect_42 "./closures$exe"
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
"$clang" client.o provider.o -o "linked$exe"
mv answer.dcib answer.offline
expect_42 "./linked$exe"
