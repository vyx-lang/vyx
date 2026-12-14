#!/usr/bin/env bash
# Identify the running machine independently of any requested build target.
case "$(uname -s)-$(uname -m)" in
    Linux-x86_64) host_id=linux-x86_64 ;;
    MINGW*-x86_64|MSYS*-x86_64) host_id=windows-x86_64 ;;
    Darwin-arm64) host_id=macos-arm64 ;;
    Darwin-x86_64) host_id=macos-x86_64 ;;
    *) echo "Unsupported SDK host: $(uname -sm)" >&2; exit 1 ;;
esac
if [[ -n ${VYX_CI_HOST:-} && $VYX_CI_HOST != "$host_id" ]]; then
    echo "Expected $VYX_CI_HOST, got $host_id" >&2
    exit 1
fi
exe='' obj=o mlir=lib/libvyx_mlir.so
scratch=${RUNNER_TEMP:-/tmp}
case "$host_id" in
    windows-*)
        exe=.exe obj=obj mlir=bin/vyx_mlir.dll
        scratch=$(cygpath -u "$scratch")
        ;;
    macos-*) mlir=lib/libvyx_mlir.dylib ;;
esac
sdk_asset=vyxc-$host_id.tar.gz
native_path() {
    if [[ $host_id == windows-* ]]; then cygpath -am "$1"; else printf '%s\n' "$1"; fi
}
checksum() {
    local sum
    sum=$(cmake -E sha256sum "$1")
    printf '%s  %s\n' "${sum%% *}" "$1"
}
