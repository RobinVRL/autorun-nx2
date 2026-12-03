#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
rev=1ac9b6cf37b90f2d5783dd7ef389bebbe1c68877
root="$PWD/nx2"
widl="$(tr -d '\r\n' < "$root/host-tools/widl-path.txt")"
llvm="$(dirname "$(cygpath -u "$widl")")"
export PATH="/usr/bin:$llvm:$PATH"
hash -r
# The host winebuild tools must be built with MSYS GCC, not LLVM-MinGW gcc.
# The PE targets themselves use the pinned LLVM-MinGW cross compilers.
if ! /usr/bin/gcc -dumpmachine 2>/dev/null | grep -Eq '^x86_64-pc-(msys|cygwin)$'; then
    echo 'PE build requires MSYS2 host GCC. Set NX2_PE_BASH to a working MSYS2 bash (e.g. C:\msys64\usr\bin\bash.exe).' >&2
    exit 1
fi
for tool in git make bison flex aarch64-w64-mingw32-clang arm64ec-w64-mingw32-clang x86_64-w64-mingw32-clang llvm-readobj; do
    command -v "$tool" >/dev/null || { echo "Missing PE build tool: $tool" >&2; exit 1; }
done
py=python3
if ! "$py" -c 'import sys; assert sys.version_info >= (3,11)' 2>/dev/null; then py=python; fi
"$py" -c 'import sys; assert sys.version_info >= (3,11)'
if [[ ! -e "$root/pe-source/.git" ]]; then
    [[ ! -e "$root/pe-source" ]] || { echo 'Refusing to overwrite existing pe-source' >&2; exit 1; }
    git -C "$root/upstream" worktree add --detach "$root/pe-source" "$rev"
fi
"$py" nx2/prepare-pe-dlls.py
cd "$root/pe-build"
# Retain configured objects, generated headers and host tools between runs.
# Refuse to reuse incompatible objects after a compiler/toolchain change.
recipe="$(printf '%s\n' "$rev" "$llvm" "$(gcc -dumpmachine)" "$(gcc --version | head -n1)" "$(arm64ec-w64-mingw32-clang --version | head -n1)" 'pe-config-v2')"
if [[ -f config.recipe && "$(cat config.recipe)" != "$recipe" ]]; then
    echo 'PE toolchain changed. Rename nx2/pe-build and rerun Build.bat for a clean PE cache.' >&2
    exit 1
fi
if [[ ! -f Makefile || ! -f config.recipe ]]; then
    # Match the proven manual configure with LLVM-MinGW first; the subsequent
    # make invocation resolves gcc to /usr/bin/gcc for native host tools.
    PATH="$llvm:$PATH" CC=gcc ../pe-source/configure --enable-archs=aarch64,arm64ec,i386 \
        --enable-winebox64=aarch64 --enable-winebox64ec=arm64ec \
        --disable-tests --without-x --without-freetype --without-alsa --without-pulse \
        --without-dbus --without-fontconfig --without-udev --without-usb \
        --without-gstreamer --enable-winegstreamer --without-vulkan 2>&1 | tee configure-pe.log
    printf '%s\n' "$recipe" > config.recipe
fi
mapfile -t targets < targets.txt
if (( ${#targets[@]} )); then
    make -j"${WINE_NX_JOBS:-2}" "${targets[@]}" 2>&1 | tee pe-dll-build.log
    for dll in "${targets[@]}"; do
        test -s "$dll"
        llvm-readobj --file-headers "$dll" > "$dll.headers.txt"
        grep -q 'COFF-ARM64X' "$dll.headers.txt" || { echo "Not an ARM64X DLL: $dll" >&2; exit 1; }
        sha256sum "$dll"
    done
fi
# Independent Windows AMD64 test, not a native ARM64 JIT test.
x86_64-w64-mingw32-clang -O2 -Wall -Wextra -static \
    ../tests/guest-runtime/probe.c -o NX2RuntimeProbe.tmp.exe
mv NX2RuntimeProbe.tmp.exe NX2RuntimeProbe.exe
llvm-readobj --file-headers NX2RuntimeProbe.exe > probe.headers.txt
grep -q 'IMAGE_FILE_MACHINE_AMD64' probe.headers.txt
# Separate graphics probe; retain the existing runtime regression executable.
x86_64-w64-mingw32-clang -O2 -Wall -Wextra -static \
    ../tests/guest-runtime/graphics.c -o NX2GraphicsProbe.tmp.exe -lopengl32 -lgdi32 -luser32 -ldxguid -luuid
mv NX2GraphicsProbe.tmp.exe NX2GraphicsProbe.exe
llvm-readobj --file-headers NX2GraphicsProbe.exe > graphics-probe.headers.txt
grep -q 'IMAGE_FILE_MACHINE_AMD64' graphics-probe.headers.txt
# 64-41 minimal AMD64 entry tests: no CRT, only ntdll (A: entry+exit, B: adds native return round trips).
for variant in A B; do
    flags=''
    [ "$variant" = B ] && flags='-DYIELD_LOOP'
    x86_64-w64-mingw32-clang -O1 -nostdlib -ffreestanding -fno-stack-protector \
        -Wl,-e,start -Wl,--subsystem,console $flags \
        ../tests/x64-entry/entry.c -o "NX2X64Entry${variant}.tmp.exe" -lntdll
    mv "NX2X64Entry${variant}.tmp.exe" "NX2X64Entry${variant}.exe"
    llvm-readobj --file-headers "NX2X64Entry${variant}.exe" > "x64-entry-${variant}.headers.txt"
    grep -q 'IMAGE_FILE_MACHINE_AMD64' "x64-entry-${variant}.headers.txt"
done
cp targets.json local-dlls.json.tmp
mv local-dlls.json.tmp local-dlls.json
bash "$root/build-dxvk.sh"
echo 'Incremental PE DLLs, patched DXVK and guest runtime probe ready.'
