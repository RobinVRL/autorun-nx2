#!/bin/sh
# Compile the pinned Wine IDL compiler for generated COM headers.
set -eu
export PATH="/usr/bin:/bin:$PATH"
root="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
build="$root/build/widl-host"
mkdir -p "$build"
cd "$build"
if [ ! -f Makefile ]; then
    "$root/upstream/configure" --enable-win64 --without-mingw --disable-tests --without-x --without-freetype \
        --without-alsa --without-pulse --without-dbus --without-fontconfig \
        --without-udev --without-usb --without-gstreamer --without-vulkan \
        > configure.log 2>&1 || {
            tail -n 70 configure.log
            exit 1
        }
fi
make -j4 tools/widl/widl.exe > build.log 2>&1 || {
    tail -n 70 build.log
    exit 1
}
printf '%s\n' "Built Wine's IDL compiler: $build/tools/widl/widl.exe"
# Generate the COM interfaces from this exact Wine tree's IDL definitions.
# Explicit targets exclude unrelated generated graphics files such as
# rmxftmpl.h, whose generator is outside the PE header dependency graph.
awk '/^include\/[A-Za-z0-9_]+\.h:/ {name=$1; sub(/:$/, "", name); print name}' Makefile |
    sort -u > idl-targets-all.txt
set --
while IFS= read -r target; do
    if [ -f "$root/upstream/${target%.h}.idl" ]; then
        set -- "$@" "$target"
    fi
done < idl-targets-all.txt
[ "$#" -gt 0 ] || { echo "No Wine IDL header targets found" >&2; exit 1; }
make -j4 "$@" > headers.log 2>&1 || {
    tail -n 70 headers.log
    exit 1
}
printf 'Generated %s Wine IDL targets: %s\n' "$#" "$build/include"
