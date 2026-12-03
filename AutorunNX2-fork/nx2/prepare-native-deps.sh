#!/usr/bin/env bash
set -euo pipefail
# Only SDK-approved common portlibs may fall back to portlibs/switch.
# Graphics and libnx itself must come from the installed Switch 2 SDK.
declare -a packages=()
for pair in \
    'libSDL2.a:switch-sdl2' 'libSDL2_ttf.a:switch-sdl2_ttf' \
    'libfreetype.a:switch-freetype' 'libharfbuzz.a:switch-harfbuzz' \
    'libpng.a:switch-libpng' 'libturbojpeg.a:switch-libjpeg-turbo' \
    'libbz2.a:switch-bzip2' 'libz.a:switch-zlib' 'libzstd.a:switch-libzstd' \
    'libcurl.a:switch-curl' 'libminizip.a:switch-zlib' 'libmbedtls.a:switch-mbedtls'; do
    archive="${pair%%:*}"
    if [[ ! -f "$DEVKITPRO/portlibs/switch2/lib/$archive" && ! -f "$DEVKITPRO/portlibs/switch/lib/$archive" ]]; then
        packages+=("${pair#*:}")
    fi
done
if ((${#packages[@]})); then
    command -v pacman >/dev/null || { echo "Missing dependency installer (pacman): ${packages[*]}"; exit 1; }
    echo "Installing missing common build dependencies: ${packages[*]}"
    pacman -S --needed --noconfirm "${packages[@]}"
fi
