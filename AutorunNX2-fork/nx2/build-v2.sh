#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${DEVKITPRO:=/opt/devkitpro}"
if command -v cygpath >/dev/null 2>&1; then
    DEVKITPRO="$(cygpath -u "$DEVKITPRO")"
fi
export DEVKITPRO DEVKITA64="$DEVKITPRO/devkitA64"
export PATH="$DEVKITA64/bin:$DEVKITPRO/tools/bin:$DEVKITPRO/portlibs/switch2/bin:/usr/bin:$PATH"
export PKG_CONFIG_LIBDIR="$DEVKITPRO/portlibs/switch2/lib/pkgconfig:$DEVKITPRO/portlibs/switch/lib/pkgconfig"
export PKG_CONFIG_PATH=""
export PYTHONUTF8=1
export WINE_NX_JOBS="${WINE_NX_JOBS:-2}"
generator='Unix Makefiles'
cmake_help="$(cmake --help 2>/dev/null || true)"
native_windows_cmake=0
if [[ "$cmake_help" == *'MSYS Makefiles'* ]]; then
    generator='MSYS Makefiles'
    native_windows_cmake=1
fi
sdk_cmake="$DEVKITPRO"
echo 'Autorun NX2 V2 standalone build'
for tool in git cmake make aarch64-none-elf-gcc; do
    command -v "$tool" >/dev/null || { echo "Missing build tool: $tool"; exit 1; }
done
python_cmd=python3
if ! "$python_cmd" -c 'import sys; assert sys.version_info >= (3, 11)' >/dev/null 2>&1; then python_cmd=python; fi
"$python_cmd" -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11 or later required"'
python_executable="$("$python_cmd" -c 'import sys; print(sys.executable)')"
make_executable="$(command -v make)"
if command -v cygpath >/dev/null 2>&1; then
    if ((native_windows_cmake)); then
        sdk_cmake="$(cygpath -m "$DEVKITPRO")"
        python_executable="$(cygpath -m "$python_executable")"
        make_executable="$(cygpath -m "$make_executable")"
    else
        sdk_cmake="$(cygpath -u "$DEVKITPRO")"
        python_executable="$(cygpath -u "$python_executable")"
        make_executable="$(cygpath -u "$make_executable")"
    fi
fi
echo "CMake: $(command -v cmake) [$generator]"
echo "CMake SDK path: $sdk_cmake"
echo "CMake make: $make_executable"
test -f "$DEVKITPRO/libounce/switch2_cpu.mk" || { echo 'Missing libounce Switch 2 SDK'; exit 1; }
test -f "$DEVKITPRO/portlibs/switch2/lib/libvulkan.a" || { echo 'Missing OunceVK in Switch 2 portlibs'; exit 1; }
bash nx2/prepare-native-deps.sh
bash nx2/fetch-runtime-source.sh
# Build the checked-in V2 source directly; upstream cache is for shared PE inputs.
test -f nx2/production-v2-source/horizon-wine/source/runtime.c
src="$PWD/nx2/production-v2-source/horizon-wine"
sh "$src/tools/bootstrap-box64-core.sh"
sh "$src/tools/bootstrap-wma.sh"
echo 'Preparing host WIDL for Wine COM headers'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$(cygpath -w "$PWD/nx2/prepare-host-tools.ps1")"
bash nx2/fex/build.sh
widl_windows="$(cat nx2/host-tools/widl-path.txt | tr -d '\r\n')"
export NX2_WIDL="$(cygpath -u "$widl_windows")"
echo 'Building changed Wine PE DLLs and AMD64 guest runtime probe'
# Use the regular MSYS2 host shell if Build.bat found one; its GCC was
# independently verified during the manual ARM64X MSACM32 build.
if [[ -n "${NX2_PE_BASH:-}" ]]; then
    pe_bash="$(cygpath -u "$NX2_PE_BASH")"
    # Separate MSYS installations have different /home mount roots. Pass a
    # Windows absolute path and resolve it inside the receiving shell.
    repo_windows="$(cygpath -m "$PWD")"
    MSYS2_ARG_CONV_EXCL='*' MSYSTEM=MSYS CHERE_INVOKING=1 "$pe_bash" --login -c '
        set -e
        cd "$(cygpath -u "$1")"
        printf "PE build working directory: %s\n" "$PWD"
        test -f nx2/build-pe-dlls.sh
        exec /usr/bin/bash nx2/build-pe-dlls.sh
    ' nx2-pe "$repo_windows"
else
    bash nx2/build-pe-dlls.sh
fi
"$python_cmd" nx2/prepare-headers.py --source "$PWD/nx2/production-v2-source" --output "$PWD/nx2/generated-headers/include"
cmake -S "$src" -B nx2/production-v2-build -G "$generator" \
    -DNX2_DEVKITPRO="$sdk_cmake" \
    -DNX2_PYTHON_EXECUTABLE="$python_executable" \
    -DCMAKE_MAKE_PROGRAM="$make_executable" \
    -DCMAKE_TOOLCHAIN_FILE="$PWD/nx2/cmake/switch2-toolchain.cmake" \
    -DWINE_NX_PE_BUILD_DIR="$PWD/nx2/generated-headers" \
    -DWINE_NX_AMD64=ON -DWINE_NX_FEX=ON \
    -DWINE_NX_BOX64_INTERPRETER=ON -DWINE_NX_BOX64_DYNAREC=OFF \
    -DWINE_NX_USB_STORAGE=OFF -DWINE_NX_BOOT_BUNDLE= \
    -DWINE_NX_SWAP_POC=OFF -DWINE_NX_MESA_SWITCH_DIR= \
    -DCMAKE_BUILD_TYPE=RelWithDebInfo
# Build only the production target, not upstream's diagnostic NRO targets.
"$python_cmd" nx2/build-output.py --log nx2/compiler-v2-output.log --summary nx2/warning-v2-summary.txt -- \
    cmake --build nx2/production-v2-build --target wine-nx-runtime-nro --parallel "$WINE_NX_JOBS"
test -f nx2/production-v2-build/wine-nx-runtime.nro
echo 'Building standalone Switch 2 Vulkan diagnostic'
make -C nx2/tests/native-graphics -j "$WINE_NX_JOBS"
test -f nx2/tests/native-graphics/NX2NativeGraphicsProbe.nro
# Stage only after the native target succeeds; never substitute the probe.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$(cygpath -w "$PWD/nx2/package-components.ps1")"
"$python_cmd" nx2/package-v2.py
echo 'Build completed: ReleaseV2/switch/AutorunV2 (NRO, local PE DLLs, verified distribution, AMD64 probe)'
echo 'Runtime remains unverified until tested on Switch 2. Log: switch/AutorunV2/logs/autorun_runtime.log'
