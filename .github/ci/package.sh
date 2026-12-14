#!/usr/bin/env bash
# Usage: bash .github/ci/package.sh mothers|compiler BUILD OUTPUT
set -euo pipefail
source .github/ci/lineage.sh
build=$(realpath "$2")
mkdir -p "$3"
output=$(realpath "$3")
work=$(mktemp -d "${RUNNER_TEMP:-/tmp}/vyxc-package.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT

pack() {
    local sha=$1 bin=$2 name=$3 depth=$4
    local dir="$work/$sha"
    mkdir -p "$dir/bin" "$dir/lib"
    install -m755 .github/ci/vyxc "$dir/bin/vyxc"
    install -m755 "$bin/vyxc_stage2" "$dir/bin/vyxc-native"
    install -m644 "$bin/vyx_runtime.a" "$dir/lib/"
    printf '%s\n' "$sha" > "$dir/source-commit"
    : > "$dir/lineage.txt"
    if ((depth > 0)); then
        printf '%s\n' "${mothers[@]:0:depth}" > "$dir/lineage.txt"
    fi
    # v1/v2 use the command-line MLIR tools. v3+ load their own MLIR SDK.
    if ((depth >= 2)); then
        install -m755 "$bin/libvyx_mlir.so" "$dir/lib/"
        mkdir -p "$dir/licenses"
        cp /usr/share/common-licenses/Apache-2.0 "$dir/licenses/"
        git archive "$sha" -- stdlib | tar -x -C "$dir"
    fi
    if [[ $name == vyxc-linux-x86_64.tar.gz ]]; then
        git archive "$sha" -- cmake runtime tools/dci | tar -x -C "$dir"
        install -m755 "$bin/vyx-jobs" "$dir/bin/"
        cp -L "$bin/libvyx_parallel.so" "$bin"/libtbb.so.* "$dir/lib/"
        cp "${VYX_TBB_LICENSE:-/usr/share/doc/libtbb12/copyright}" "$dir/licenses/oneTBB.txt"
        "$dir/bin/vyxc" version > "$dir/version.txt"
        grep -Fx "commit-hash: $sha" "$dir/version.txt"
    fi
    tar -czf "$output/$name" -C "$dir" .
    (cd "$output" && sha256sum "$name" > "$name.sha256")
}

case "$1" in
    mothers)
        for i in "${!mothers[@]}"; do
            sha=${mothers[i]}
            bin="$build/transitions/$sha/build"
            cmp "$bin/stage1.mlir" "$bin/stage2.mlir"
            cmp "$bin/stage1.o" "$bin/stage2.o"
            pack "$sha" "$bin" "$(seed_name "$sha")" "$i"
        done
        ;;
    compiler)
        pack "$head_sha" "$build" vyxc-linux-x86_64.tar.gz "$stage"
        ;;
    *) die "Expected mothers or compiler" ;;
esac
