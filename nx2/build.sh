#!/bin/sh
set -eu

: "${DEVKITPRO:=/c/devkitPro}"
export DEVKITPRO
export PATH="$DEVKITPRO/devkitA64/bin:$DEVKITPRO/tools/bin:/usr/bin:/bin:$PATH"
root="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
cmake -S "$root/nx2" -B "$root/build/nx2" -G 'Unix Makefiles' \
    -DCMAKE_TOOLCHAIN_FILE="$DEVKITPRO/libounce/cmake/Switch2.cmake" \
    -DCMAKE_BUILD_TYPE=Release
cmake --build "$root/build/nx2" --parallel 4
