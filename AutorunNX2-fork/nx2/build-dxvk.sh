#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
root="$PWD/nx2"
rev=b1a1c99ab52b687cf950d62c88bc2fa316b41663
src="$root/dxvk-source"
out="$root/dxvk-build"
# Use the regular MSYS2 installation already selected for PE builds.
# Install missing build prerequisites automatically, without changing SDK tools.
packages=(mingw-w64-x86_64-gcc mingw-w64-x86_64-meson mingw-w64-x86_64-ninja mingw-w64-x86_64-glslang mingw-w64-x86_64-pkgconf)
missing=()
for p in "${packages[@]}"; do
    pacman -Q "$p" >/dev/null 2>&1 || missing+=("$p")
done
if (( ${#missing[@]} )); then
    pacman -S --needed --noconfirm "${missing[@]}"
fi
export PATH="/mingw64/bin:/usr/bin:$PATH"
unset CC CXX CFLAGS CXXFLAGS CPPFLAGS LDFLAGS PKG_CONFIG_LIBDIR PKG_CONFIG_PATH
hash -r
for t in x86_64-w64-mingw32-gcc x86_64-w64-mingw32-g++ x86_64-w64-mingw32-windres meson ninja glslangValidator; do
    command -v "$t" >/dev/null || { echo "Missing DXVK build tool: $t" >&2; exit 1; }
done
if [[ ! -d "$src/.git" ]]; then
    [[ ! -e "$src" ]] || { echo "Refusing to overwrite existing DXVK source" >&2; exit 1; }
    git clone --branch v3.1.1 --depth 1 https://github.com/doitsujin/dxvk.git "$src"
fi
[[ "$(git -C "$src" rev-parse HEAD)" == "$rev" ]] || { echo "DXVK revision mismatch" >&2; exit 1; }
git -C "$src" submodule update --init --recursive --depth 1
python3 "$root/patch-dxvk-present.py" "$src"
mkdir -p "$out"
# Cross file from pinned DXVK, using MSYS2's matching Windows GNU compiler.
# Run only the D3D11/DXGI pair (same source revision/private ABI).
if [[ ! -f "$out/build.ninja" ]]; then
    meson setup "$out" "$src" --cross-file "$src/build-win64.txt" \
        --buildtype release --wrap-mode forcefallback \
        -Denable_d3d8=false -Denable_d3d9=false -Denable_d3d10=false \
        -Denable_d3d11=true -Denable_dxgi=true
fi
ninja -C "$out" -j "${WINE_NX_JOBS:-2}"
mkdir -p "$root/pe-build/dxvk64"
for name in d3d11 dxgi; do
    dll="$out/src/$name/$name.dll"
    test -s "$dll"
    # PE AMD64 validation in Python at package time; do not substitute ARM64.
    cp "$dll" "$root/pe-build/dxvk64/$name.dll.tmp"
    mv "$root/pe-build/dxvk64/$name.dll.tmp" "$root/pe-build/dxvk64/$name.dll"
done
cp "$src/LICENSE" "$root/pe-build/dxvk64/LICENSE"
printf '%s\n' "$rev" > "$root/pe-build/dxvk64/revision.txt"
echo 'NX2 DXVK 3.1.1 patched AMD64 D3D11/DXGI pair ready.'
