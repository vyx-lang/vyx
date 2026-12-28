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
# An optional private Windows debugger must be actually usable when present;
# test the same automatic selection as an IDE, with no external overrides.
if [[ -x "$root/tools/debugger/lldb/bin/lldb-dap$exe" ]]; then
    env -u VYX_LLDB_DAP -u VYX_LLDB_PYTHON_HOME "$cc" dap --debugger lldb --probe
    env -u VYX_LLDB_DAP -u VYX_LLDB_PYTHON_HOME VYX_DAP_REQUIRE_CLEAN_EXIT=1 python "$repo/tests/dap.py" --compiler "$cc" --backend lldb
fi
# A native installed-SDK project must not need a WebAssembly linker.
VYX_WASM_LD="$(native_path "$root/missing-wasm-ld")" "$cc" run --manifest hello/Vyx.toml -j2
# A real Wasm link from the relocated SDK must discover the host LLVM
# toolchain, without reusing the intentionally invalid native override.
mkdir web
cat > web/Vyx.toml <<'TOML'
[project]
name = "installed_wasm"
default = "web"
[targets.web]
kind = "wasm"
sources = ["main.vyx"]
TOML
cat > web/main.vyx <<'VYX'
module installed_wasm;
export "C" { fn answer() -> i32 { return 42; } }
VYX
wasm_ld=
for candidate in "$(dirname "$clang")/wasm-ld$exe" "$(dirname "$clang")/wasm-ld-18$exe" "wasm-ld$exe" wasm-ld-18; do
    if tool=$(command -v "$candidate" 2>/dev/null); then
        wasm_ld=$tool
        break
    fi
done
[[ -n $wasm_ld ]] || die "Installed CI toolchain lacks wasm-ld"
"$wasm_ld" --version
# Apple/other vendor Clang builds may omit the WebAssembly code generator.
# Probe the actual target, and only skip the specific unsupported-backend case.
printf 'int probe(void) { return 42; }\n' > web-probe.c
if "$clang" --target=wasm32-unknown-unknown -c web-probe.c -o web-probe.o > web-probe.log 2>&1; then
    VYX_CLANG="$clang" "$cc" build --manifest web/Vyx.toml -j2 --artifact-file "$root/web.txt"
    test "$(od -An -tx1 -N8 "$(tr -d '\r' < web.txt)" | tr -d ' \r\n')" = 0061736d01000000
    echo "Installed SDK WebAssembly link verified"
elif grep -Eiq 'no available targets|unable to create target.*wasm|unknown target triple.*wasm|unsupported target.*wasm' web-probe.log; then
    cat web-probe.log
    echo "Installed WebAssembly link not exercised: selected Clang has no Wasm backend (LLD available)"
else
    cat web-probe.log >&2
    die "Unexpected WebAssembly compiler probe failure"
fi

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
