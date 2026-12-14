#!/usr/bin/env bash
# A retry must not replace an archive already consumed by a later generation.
set -euo pipefail
source .github/ci/lineage.sh
cd "$2"
hosts=(linux-x86_64 windows-x86_64 macos-arm64 macos-x86_64)
platforms='Linux x86-64, Windows x86-64, macOS arm64 and x86-64'

publish() {
    local tag=$1 sha=$2 prefix=$3 title=$4 notes=$5 existing host file
    local -a files=()
    shift 5
    for host in "${hosts[@]}"; do
        file="$prefix-$host.tar.gz"
        [[ $(cat "$file.sha256") == "$(checksum "$file")" ]] || die "Invalid checksum for $file"
        [[ $(tar -xOf "$file" ./source-commit) == "$sha" ]] || die "Wrong source commit for $file"
        files+=("$file" "$file.sha256")
    done
    if existing=$(gh release view "$tag" --json assets --jq '.assets[].name' 2>/dev/null); then
        # Add new hosts to existing transition releases. Never use --clobber.
        local -a missing=()
        for file in "${files[@]}"; do
            if ! grep -Fxq "$file" <<<"$existing"; then missing+=("$file"); fi
        done
        if ((${#missing[@]})); then
            gh release upload "$tag" "${missing[@]}"
            gh release edit "$tag" --notes "$notes"
        fi
        echo "Preserved existing files for $tag"
        return
    fi
    gh release create "$tag" --target "$sha" --title "$title" --notes "$notes" "$@" "${files[@]}"
}

case "$1" in
    mothers)
        for i in "${!mothers[@]}"; do
            sha=${mothers[i]}
            version="v$((i + 1))"
            parent="frozen C++ seed"
            if ((i > 0)); then parent=${mothers[i-1]}; fi
            extra=
            if ((i == 2 || i == 3)); then
                extra=" macOS archives include darwin-host.patch for file locking and static borrow compatibility."
            fi
            publish "transition/$version" "$sha" "vyxc-seed-$sha" "Vyx bootstrap $version" \
                "$platforms. LLVM/MLIR 18. Source $sha. Parent $parent. Stage 1 and 2 MLIR and objects verified.$extra" \
                --verify-tag --prerelease --latest=false
        done
        ;;
    compiler)
        version=$(tar -xOf "$sdk_asset" ./version.txt | sed -n '1p')
        flags=(--prerelease --latest=false)
        if [[ $branch == main && $(gh api "repos/$GH_REPO/commits/main" --jq .sha) == "$head_sha" ]]; then
            flags=(--latest)
        fi
        publish "build-$head_sha" "$head_sha" vyxc "$version (${head_sha:0:12})" \
            "$platforms. Source $head_sha. Built with $seed_tag ($mother). Entry point bin/vyxc or bin/vyxc.exe. Use the host C/C++ toolchain and CMake/Ninja." \
            "${flags[@]}"
        ;;
    *) die "Expected mothers or compiler" ;;
esac
