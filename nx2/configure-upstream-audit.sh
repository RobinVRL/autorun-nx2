#!/bin/sh
# Read-only build-system audit of the original Wine target.
# Uses a separate build directory and never touches the Switch 1 package.
set -eu
: "${DEVKITPRO:=/c/devkitPro}"
export DEVKITPRO
export PATH="$DEVKITPRO/devkitA64/bin:$DEVKITPRO/tools/bin:/c/Program Files/LLVM/bin:/usr/bin:/bin:$PATH"
root="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
cmake -S "$root/upstream/horizon-wine" -B "$root/build/upstream-nx2-audit" \
    -G 'Unix Makefiles' \
    -DCMAKE_TOOLCHAIN_FILE="$DEVKITPRO/libounce/cmake/Switch2.cmake" \
    -DWINE_NX_AMD64=ON -DWINE_NX_BOX64_INTERPRETER=ON \
    -DWINE_NX_PE_BUILD_DIR="$root/build/widl-host" \
    -DWINE_NX_BOX64_DYNAREC=ON -DWINE_NX_FEX=ON \
    -DWINE_NX_MESA_SWITCH_DIR= -DWINE_NX_LSFG=OFF \
    -DSWITCH_CURL="$DEVKITPRO/portlibs/switch/lib/libcurl.a" \
    -DSWITCH_SDL2="$DEVKITPRO/portlibs/switch/lib/libSDL2.a" \
    -DSWITCH_SDL2_TTF="$DEVKITPRO/portlibs/switch/lib/libSDL2_ttf.a" \
    -DCMAKE_C_FLAGS=-Dstatic_assert=_Static_assert \
    -DCMAKE_BUILD_TYPE=Release
if [ -n "${NX2_BUILD_TARGET:-}" ]; then
    build_log="$root/build/upstream-nx2-audit/build-$NX2_BUILD_TARGET.log"
    if cmake --build "$root/build/upstream-nx2-audit" --target "$NX2_BUILD_TARGET" --parallel 4 > "$build_log" 2>&1; then
        tail -n 16 "$build_log"
    else
        tail -n 90 "$build_log"
        printf '%s\n' "Build log: $build_log" >&2
        exit 1
    fi
fi
