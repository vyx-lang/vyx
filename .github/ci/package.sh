#!/usr/bin/env bash
# Usage: bash .github/ci/package.sh mothers|compiler BUILD OUTPUT
set -euo pipefail
source .github/ci/lineage.sh
source .github/ci/macos.sh
build=$(realpath "$2")
mkdir -p "$3"
output=$(realpath "$3")
work=$(mktemp -d "$scratch/vyxc-package.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT

if [[ $host_id == windows-* ]]; then
    producer=$build
    if [[ $1 == mothers ]]; then producer=$build/transitions/$mother/build; fi
    "$producer/vyxc_stage2.exe" .github/ci/windows.vyx --emit=exe -o "$work/vyxc.exe"
fi

pack() {
    local sha=$1 bin=$2 name=$3 depth=$4 dll
    local dir="$work/$sha"
    mkdir -p "$dir/bin" "$dir/lib"
    if [[ $host_id == windows-* ]]; then
        install -m755 "$work/vyxc.exe" "$dir/bin/"
    else
        install -m755 .github/ci/vyxc "$dir/bin/vyxc"
    fi
    install -m755 "$bin/vyxc_stage2$exe" "$dir/bin/vyxc-native$exe"
    install -m644 "$bin/vyx_runtime.a" "$dir/lib/"
    printf '%s\n' "$sha" > "$dir/source-commit"
    : > "$dir/lineage.txt"
    if ((depth > 0)); then
        printf '%s\n' "${mothers[@]:0:depth}" > "$dir/lineage.txt"
    fi
    # v1/v2 use the command-line MLIR tools. v3+ load their own MLIR SDK.
    if ((depth >= 2)); then
        install -m755 "$bin/${mlir#*/}" "$dir/$mlir"
        mkdir -p "$dir/licenses"
        case "$host_id" in
            linux-*) cp /usr/share/common-licenses/Apache-2.0 "$dir/licenses/" ;;
            windows-*)
                for dll in zlib.dll zlib1.dll zstd.dll libzstd.dll; do
                    if [[ -f $bin/$dll ]]; then cp "$bin/$dll" "$dir/bin/"; fi
                done
                ;;
            macos-*)
                bundle_macho "$dir/$mlir" "$dir"
                if [[ $name != "$sdk_asset" && $depth -le 3 ]]; then
                    cp cmake/darwin-host.patch "$dir/"
                fi
                ;;
        esac
        if [[ -n ${VYX_CI_LICENSES:-} ]]; then cp -R "$VYX_CI_LICENSES/." "$dir/licenses/"; fi
        git archive "$sha" -- stdlib | tar -xf - -C "$dir"
    fi
    if [[ $name == "$sdk_asset" ]]; then
        git archive "$sha" -- cmake runtime tools/dci | tar -xf - -C "$dir"
        install -m755 "$bin/vyx-jobs$exe" "$dir/bin/"
        # Optional, reproducibly verified private debugger. The build host
        # explicitly supplies it; packaging never downloads or installs tools.
        if [[ $host_id == windows-* && -n ${VYX_DAP_BUNDLE:-} ]]; then
            local debugger_bundle
            debugger_bundle=$(realpath "$VYX_DAP_BUNDLE")
            python tools/dap/windows_bundle.py verify "$debugger_bundle"
            mkdir -p "$dir/tools/debugger/lldb"
            cp -R "$debugger_bundle/." "$dir/tools/debugger/lldb/"
        fi
        case "$host_id" in
            windows-*)
                cp "$bin/vyx_parallel.dll" "$dir/bin/"
                cp "$bin/vyx_parallel.lib" "$dir/lib/"
                ;;
            macos-*)
                install -m755 "$bin/libvyx_parallel.dylib" "$dir/lib/"
                bundle_macho "$dir/lib/libvyx_parallel.dylib" "$dir"
                bundle_macho "$dir/bin/vyx-jobs" "$dir"
                ;;
            linux-*)
                cp -L "$bin/libvyx_parallel.so" "$dir/lib/"
                ;;
        esac
        "$dir/bin/vyxc$exe" version | tr -d '\r' > "$dir/version.txt"
        grep -Fx "commit-hash: $sha" "$dir/version.txt"
    fi
    COPYFILE_DISABLE=1 tar -czf "$output/$name" -C "$dir" .
    (cd "$output" && checksum "$name" > "$name.sha256")
}

case "$1" in
    mothers)
        for i in "${!mothers[@]}"; do
            sha=${mothers[i]}
            bin="$build/transitions/$sha/build"
            cmp "$bin/stage1.mlir" "$bin/stage2.mlir"
            cmp "$bin/stage1.$obj" "$bin/stage2.$obj"
            pack "$sha" "$bin" "$(seed_name "$sha")" "$i"
        done
        ;;
    compiler) pack "$head_sha" "$build" "$sdk_asset" "$stage" ;;
    *) die "Expected mothers or compiler" ;;
esac
