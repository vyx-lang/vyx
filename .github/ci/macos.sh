#!/usr/bin/env bash
# Copy non-system Mach-O dependencies from the build prefix and make every
# reference relative to its loader. Sign only after changing install names.
bundle_macho() {
    local file=$1 dir=$2 dep name src ref
    while IFS= read -r dep; do
        case "$dep" in
            /System/*|/usr/lib/*) continue ;;
        esac
        name=${dep##*/}
        if [[ $name == "${file##*/}" ]]; then
            install_name_tool -id "@rpath/$name" "$file"
            continue
        fi
        if [[ ! -f "$dir/lib/$name" ]]; then
            src="$VYX_CI_PREFIX/lib/$name"
            [[ -f "$src" ]] || die "Unresolved dependency of $file: $dep"
            install -m755 "$src" "$dir/lib/$name"
            bundle_macho "$dir/lib/$name" "$dir"
        fi
        ref="@loader_path/$name"
        if [[ "$file" == "$dir/bin/"* ]]; then ref="@loader_path/../lib/$name"; fi
        install_name_tool -change "$dep" "$ref" "$file"
    done < <(otool -L "$file" | sed -n '2,$s/^[[:space:]]*\(.*\) (compatibility version.*/\1/p')
    codesign --force --sign - "$file"
    codesign --verify "$file"
}
