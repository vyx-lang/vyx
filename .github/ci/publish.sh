#!/usr/bin/env bash
# A retry must not change a compiler already used as a bootstrap input.
set -euo pipefail
source .github/ci/lineage.sh
assets=$(realpath "$2")

publish() {
    local tag=$1 sha=$2 archive=$3 title=$4 notes=$5 existing
    shift 5
    if existing=$(gh release view "$tag" --json assets --jq '.assets[].name' 2>/dev/null); then
        if ! grep -Fxq "$archive" <<<"$existing" || ! grep -Fxq "$archive.sha256" <<<"$existing"; then
            die "Incomplete release $tag. Repair its assets before retrying."
        fi
        echo "Already published $tag, preserving existing files"
        return
    fi
    (cd "$assets" && sha256sum -c "$archive.sha256")
    gh release create "$tag" --target "$sha" --title "$title" --notes "$notes" "$@" \
        "$assets/$archive" "$assets/$archive.sha256"
}

case "$1" in
    mothers)
        for i in "${!mothers[@]}"; do
            sha=${mothers[i]}
            version="v$((i + 1))"
            parent="frozen C++ seed"
            if ((i > 0)); then parent=${mothers[i-1]}; fi
            publish "transition/$version" "$sha" "$(seed_name "$sha")" "Vyx bootstrap $version" \
                "Linux x86-64, LLVM 18. Source $sha. Parent $parent. Stage 1 and 2 MLIR and objects verified." \
                --verify-tag --prerelease --latest=false
        done
        ;;
    compiler)
        version=$(tar -xOf "$assets/vyxc-linux-x86_64.tar.gz" ./version.txt | sed -n '1p')
        flags=(--prerelease --latest=false)
        if [[ $branch == main && $(gh api "repos/$GH_REPO/commits/main" --jq .sha) == "$head_sha" ]]; then
            flags=(--latest)
        fi
        publish "build-$head_sha" "$head_sha" vyxc-linux-x86_64.tar.gz "$version (${head_sha:0:12})" \
            "Linux x86-64 SDK, LLVM 18. Source $head_sha. Built with $seed_tag ($mother). Entry point bin/vyxc." \
            "${flags[@]}"
        ;;
    *) die "Expected mothers or compiler" ;;
esac
