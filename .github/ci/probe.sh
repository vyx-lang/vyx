#!/usr/bin/env bash
# Test the archived compilers outside their original build directories.
set -euo pipefail
source .github/ci/lineage.sh
work=$(mktemp -d "$scratch/vyxc-probe.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
echo 'fn main() -> i32 { return 42; }' > "$work/probe.vyx"
for sha in "${mothers[@]}"; do
    dir="$work/$sha"
    mkdir "$dir"
    if [[ $sha == "$mother" ]]; then
        bash .github/ci/seed.sh "$dir" "$1"
    else
        tar -xzf "$1/$(seed_name "$sha")" -C "$dir"
    fi
    "$dir/bin/vyxc$exe" "$work/probe.vyx" --emit=exe -o "$dir/probe$exe"
    result=0
    "$dir/probe$exe" || result=$?
    test "$result" -eq 42
    echo "Verified $host_id mother $sha"
done
