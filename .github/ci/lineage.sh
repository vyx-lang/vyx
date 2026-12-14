#!/usr/bin/env bash
# This file is sourced from the root of a full checkout, including tags.
set -euo pipefail
source .github/ci/platform.sh
die() { echo "::error::$*" >&2; exit 1; }
head_sha=$(git rev-parse HEAD)
[[ $head_sha == "${GITHUB_SHA:-$head_sha}" ]] || die "Checkout does not match this run"
mothers=()
while IFS= read -r revision || [[ -n $revision ]]; do
    revision=${revision%$'\r'}
    [[ $revision =~ ^[[:space:]]*(#.*)?$ ]] && continue
    [[ $revision =~ ^[0-9a-f]{40}$ ]] || die "Invalid SHA in bootstrap/lineage.txt"
    stage=$((${#mothers[@]} + 1))
    ref="refs/tags/transition/v$stage"
    [[ $(git rev-parse --verify "$ref^{commit}") == "$revision" ]] || die "Tag $ref does not match $revision"
    if ((stage > 1)); then
        parent=${mothers[stage-2]}
        if [[ $parent == "$revision" ]] || ! git merge-base --is-ancestor "$parent" "$revision"; then
            die "Broken ancestry at transition/v$stage"
        fi
    fi
    mothers+=("$revision")
done < bootstrap/lineage.txt
stage=${#mothers[@]}
((stage > 0)) || die "No released mother in this checkout. The historical C++ root builds separately."
mother=${mothers[stage-1]}
git merge-base --is-ancestor "$mother" "$head_sha" || die "Mother is not an ancestor of this checkout"
branch=${GITHUB_BASE_REF:-${GITHUB_REF_NAME:-}}
if [[ $branch =~ ^bootstrap/v[0-9]+$ ]]; then
    [[ $branch == "bootstrap/v$((stage + 1))" ]] || die "Wrong parent count on $branch"
fi
seed_tag="transition/v$stage"
seed_name() { printf 'vyxc-seed-%s-%s.tar.gz' "$1" "${2:-$host_id}"; }
echo "Using $seed_tag ($mother) for $head_sha" >&2
