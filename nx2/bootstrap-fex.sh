#!/bin/sh
# Fetch the exact FEX upstream revision used by the pinned Autorun DLL build.
# Never resets an existing checkout and never runs any downloaded binaries.
set -eu
export PATH="/usr/bin:/bin:$PATH"
root="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
source="$root/upstream/horizon-wine/toolchains/fex-2609"
revision=395b132f346b1a45def246d10c52245edba1ef02
patch="$root/upstream/horizon-wine/fex/horizon.patch"

if [ ! -d "$source/.git" ]; then
    if [ -e "$source" ]; then
        echo "Refusing to overwrite existing FEX folder: $source" >&2
        exit 1
    fi
    mkdir -p "$source"
    git -C "$source" init -q
    git -C "$source" config core.autocrlf false
    git -C "$source" remote add origin https://github.com/FEX-Emu/FEX.git
    git -C "$source" fetch --depth=1 origin "$revision"
    git -C "$source" checkout -q --detach FETCH_HEAD
fi

if [ "$(git -C "$source" rev-parse HEAD)" != "$revision" ]; then
    echo "Pinned FEX revision mismatch; nothing was reset" >&2
    exit 1
fi
if git -C "$source" apply --reverse --check "$patch" 2>/dev/null; then
    echo "FEX Horizon patch already applied"
elif [ -n "$(git -C "$source" status --porcelain)" ]; then
    echo "FEX source contains unknown changes; refusing to apply Horizon patch" >&2
    exit 1
else
    git -C "$source" apply --check "$patch"
    git -C "$source" apply "$patch"
fi
echo "FEX pinned upstream: $revision"
echo "Horizon patch SHA256:"
sha256sum "$patch"
echo "FEX source availability does not imply that ARM64EC CPU modules were built."
