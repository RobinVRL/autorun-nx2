#!/bin/sh
set -eu

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=$(CDPATH= cd -- "$here/../../.." && pwd)
build=${BUILD_DIR:-"$root/horizon-wine/toolchains/build-arm64ec-dispatchers"}
cc=${CC:-cc}

if [ "$(uname -m)" != aarch64 ]; then
    echo "SKIP arm64ec-dispatchers: requires an ARM64 Linux host (found $(uname -m)); run under an ARM64 VM or a configured qemu-aarch64 user emulator" >&2
    exit 77
fi
mkdir -p "$build"
python3 "$here/extract_dispatchers.py" "$root/dlls/ntdll/unix/signal_arm64.c" "$build/dispatchers.S"
"$cc" -std=c11 -O2 -g -Wall -Wextra -Werror -fno-pie -no-pie \
    "$build/dispatchers.S" "$here/stubs.S" "$here/dispatchers_test.c" \
    -o "$build/arm64ec-dispatchers"
exec "$build/arm64ec-dispatchers"
