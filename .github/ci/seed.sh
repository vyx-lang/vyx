#!/usr/bin/env bash
# Usage: bash .github/ci/seed.sh DEST [LOCAL_ASSETS]
# LOCAL_ASSETS is for testing the exact release files before uploading them.
set -euo pipefail
source .github/ci/lineage.sh
seed_asset=$(seed_name "$mother")
dest=$1
mkdir -p "$dest"
dest=$(realpath "$dest")
[[ ! -e "$dest/bin" && ! -e "$dest/lib" ]] || die "Expected a fresh seed directory"
assets=${2:-$dest}
if [[ $# -eq 1 ]]; then
    # A push changing the lineage also starts the one-off mother workflow.
    # Wait for its release, never fall back to rebuilding it here.
    for ((i=0; ; i++)); do
        if files=$(gh release view "$seed_tag" --json isDraft,assets --jq 'select(.isDraft == false) | .assets[].name' 2>/dev/null) &&
            grep -Fxq "$seed_asset" <<<"$files" && grep -Fxq "$seed_asset.sha256" <<<"$files"; then
            break
        fi
        if ((i >= ${VYX_SEED_WAIT:-0})); then
            die "Missing $seed_tag release. Run Publish bootstrap compilers on main, then re-run this build."
        fi
        echo "Waiting for $seed_tag ($((i+1)) of $VYX_SEED_WAIT)"
        sleep 20
    done
    gh release download "$seed_tag" -p "$seed_asset" -p "$seed_asset.sha256" -D "$assets"
fi
(
    cd "$assets"
    # Do not accept a checksum file that selects a different path.
    [[ $(cat "$seed_asset.sha256") == "$(sha256sum "$seed_asset")" ]] || die "Seed checksum mismatch"
    tar -xzf "$seed_asset" --no-same-owner -C "$dest"
)
[[ $(cat "$dest/source-commit") == "$mother" ]] || die "Wrong compiler in $seed_asset"
[[ -x "$dest/bin/vyxc" && -x "$dest/bin/vyxc-native" && -s "$dest/lib/vyx_runtime.a" ]] ||
    die "Incomplete compiler in $seed_asset"
if ((stage > 1)); then
    printf '%s\n' "${mothers[@]:0:stage-1}" | cmp - "$dest/lineage.txt"
else
    [[ ! -s $dest/lineage.txt ]] || die "Unexpected parent for v1"
fi
if ((stage >= 3)); then
    [[ -s $dest/lib/libvyx_mlir.so ]] || die "Missing MLIR library for $seed_tag"
fi
