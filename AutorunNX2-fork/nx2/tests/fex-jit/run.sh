#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../../.." && pwd)"
mkdir -p "$here/build"
"${HOST_CC:-gcc}" -std=gnu11 -Wall -Wextra -Werror \
    -I"$here" -I"$root/nx2/upstream/horizon-wine/source" \
    "$root/nx2/source/fex_jit_nx2.c" "$here/test.c" -pthread \
    -o "$here/build/fex-jit-test"
"$here/build/fex-jit-test"
echo 'FEX JIT publication regression tests: PASS (injected failure messages are expected)'
