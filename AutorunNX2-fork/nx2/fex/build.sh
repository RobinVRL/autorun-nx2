#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
python_cmd=python3
if ! "$python_cmd" -c 'import sys; assert sys.version_info >= (3,11)' >/dev/null 2>&1; then python_cmd=python; fi
if "$python_cmd" nx2/fex/payload.py check 2>/dev/null; then exit 0; fi
revision=395b132f346b1a45def246d10c52245edba1ef02
source_dir="${NX2_FEX_SOURCE:-$PWD/nx2/fex/build/source}"
build_dir="${NX2_FEX_BUILD:-$PWD/nx2/fex/build/arm64ec}"
abi="$PWD/nx2/upstream/horizon-wine/fex"
if [[ ! -d "$source_dir/.git" ]]; then
    [[ ! -e "$source_dir" ]] || { echo "Refusing to overwrite $source_dir" >&2; exit 1; }
    git init "$source_dir"
    git -C "$source_dir" remote add origin https://github.com/FEX-Emu/FEX.git
    git -C "$source_dir" fetch --depth=1 origin "$revision"
    git -C "$source_dir" checkout --detach FETCH_HEAD
fi
[[ "$(git -C "$source_dir" rev-parse HEAD)" == "$revision" ]] || { echo 'Unexpected FEX revision' >&2; exit 1; }
if ! git -C "$source_dir" apply --reverse --check "$PWD/nx2/fex/fixup.patch" 2>/dev/null; then
    if ! git -C "$source_dir" apply --reverse --check "$abi/horizon.patch" 2>/dev/null; then
        [[ -z "$(git -C "$source_dir" status --porcelain)" ]] || { echo 'Unexpected FEX edits; no files reset' >&2; exit 1; }
        git -C "$source_dir" apply "$abi/horizon.patch"
    fi
    git -C "$source_dir" apply --check "$PWD/nx2/fex/fixup.patch"
    git -C "$source_dir" apply "$PWD/nx2/fex/fixup.patch"
fi
git -C "$source_dir" submodule update --init --depth=1 External/fmt External/xxhash External/range-v3 External/unordered_dense External/rpmalloc Source/Common/cpp-optparse
if ! git -C "$source_dir" apply --reverse --check "$PWD/nx2/fex/startup.patch" 2>/dev/null &&
   ! git -C "$source_dir" apply --reverse --check "$PWD/nx2/fex/trace.patch" 2>/dev/null; then
    git -C "$source_dir" apply --check "$PWD/nx2/fex/trace.patch"
    git -C "$source_dir" apply "$PWD/nx2/fex/trace.patch"
fi
"$python_cmd" nx2/fex/payload.py abi
if ! git -C "$source_dir" apply --reverse --check "$PWD/nx2/fex/startup.patch" 2>/dev/null; then
    git -C "$source_dir" apply --check "$PWD/nx2/fex/startup.patch"
    git -C "$source_dir" apply "$PWD/nx2/fex/startup.patch"
fi
abi="$PWD/nx2/fex/build/abi"
if ! git -C "$source_dir" apply --reverse --check "$PWD/nx2/fex/return-dispatch.patch" 2>/dev/null; then
    git -C "$source_dir" apply --check "$PWD/nx2/fex/return-dispatch.patch"
    git -C "$source_dir" apply "$PWD/nx2/fex/return-dispatch.patch"
fi
"$python_cmd" - "$(cygpath -m "$source_dir/FEXCore/Source/Interface/Core/Dispatcher/Dispatcher.cpp")" <<'NX2_CONSERVATIVE_ENTRY_PY'
import sys
from pathlib import Path
path = Path(sys.argv[1])
raw = path.read_bytes()
crlf = b"\r\n" in raw
data = raw.replace(b"\r\n", b"\n")
old = "  FillSpecialRegs(TMP1, TMP2, {.SetFIZ = false, .SetPredRegs = true});\n\n  // As ARM64EC uses this as an entrypoint for both guest calls and host returns, opportunistically try to return\n  // using the call-ret stack to avoid unbalancing it.\n  ldp<ARMEmitter::IndexType::OFFSET>(TMP1, TMP2, REG_CALLRET_SP);\n  // EC_CALL_CHECKER_PC_REG is REG_PF which isn't touched by any of the above\n  sub(ARMEmitter::Size::i64Bit, TMP1, EC_CALL_CHECKER_PC_REG, TMP1);\n  (void)cbnz(ARMEmitter::Size::i64Bit, TMP1, &LoopTop);\n\n  // If the entry at the TOS is for the target address, pop it and return to the JIT code\n  add(ARMEmitter::Size::i64Bit, REG_CALLRET_SP, REG_CALLRET_SP, 0x10);\n  ret(TMP2);\n\n  // Enter JIT\n#endif".encode()
new = "  FillSpecialRegs(TMP1, TMP2, {.SetFIZ = false, .SetPredRegs = true});\n\n#ifdef FEX_HORIZON\n  // Native reentry need not have a matching translated call-ret entry.\n  // Resolve RIP through the normal dispatcher instead of speculating on\n  // a cached host return target before the first guest block is compiled.\n  (void)b(&LoopTop);\n#else\n  // As ARM64EC uses this as an entrypoint for both guest calls and host returns, opportunistically try to return\n  // using the call-ret stack to avoid unbalancing it.\n  ldp<ARMEmitter::IndexType::OFFSET>(TMP1, TMP2, REG_CALLRET_SP);\n  // EC_CALL_CHECKER_PC_REG is REG_PF which isn't touched by any of the above\n  sub(ARMEmitter::Size::i64Bit, TMP1, EC_CALL_CHECKER_PC_REG, TMP1);\n  (void)cbnz(ARMEmitter::Size::i64Bit, TMP1, &LoopTop);\n\n  // If the entry at the TOS is for the target address, pop it and return to the JIT code\n  add(ARMEmitter::Size::i64Bit, REG_CALLRET_SP, REG_CALLRET_SP, 0x10);\n  ret(TMP2);\n#endif\n\n  // Enter JIT\n#endif".encode()
if data.count(new) == 1 and data.count(old) == 0:
    print("[FEX] conservative entry already applied")
elif data.count(old) == 1 and data.count(new) == 0:
    data = data.replace(old, new, 1)
    path.write_bytes(data.replace(b"\n", b"\r\n") if crlf else data)
    print("[FEX] conservative entry applied")
else:
    sys.exit("[FEX] unexpected dispatcher context; no edits made: " + str(path))
NX2_CONSERVATIVE_ENTRY_PY
widl="$(cat nx2/host-tools/widl-path.txt | tr -d '\r\n')"
llvm="$(dirname "$(cygpath -u "$widl")")"
export PATH="$llvm:$PATH"
# Upstream custom commands call python3 explicitly; bypass the Store alias.
mkdir -p nx2/fex/build/tools
python_path="$(cygpath -u "$("$python_cmd" -c 'import sys; print(sys.executable)')")"
printf '#!/bin/sh\nexec "%s" "$@"\n' "$python_path" > nx2/fex/build/tools/python3
chmod +x nx2/fex/build/tools/python3
export PATH="$PWD/nx2/fex/build/tools:$PATH"
"$python_cmd" nx2/fex/run-tests.py "$(cygpath -m "$source_dir")" "$(cygpath -m "$llvm/x86_64-w64-mingw32-clang++.exe")"
cmake -S "$source_dir" -B "$build_dir" -G Ninja \
    -DCMAKE_TOOLCHAIN_FILE="$source_dir/Data/CMake/toolchain_mingw.cmake" \
    -DMINGW_TRIPLE=arm64ec-w64-mingw32 -DCMAKE_BUILD_TYPE=Release \
    -DOVERRIDE_VERSION=FEX-2609 -DOVERRIDE_HASH="$revision" \
    -DENABLE_LTO=OFF -DBUILD_TESTING=OFF -DBUILD_FEXCONFIG=OFF \
    -DENABLE_JEMALLOC_GLIBC_ALLOC=OFF -DENABLE_OFFLINE_TELEMETRY=OFF -DTUNE_CPU=none \
    -DFEX_HORIZON=ON -DFEX_HORIZON_ABI_DIR="$abi"
cmake --build "$build_dir" --target arm64ecfex --parallel "${WINE_NX_JOBS:-2}"
"$python_cmd" nx2/fex/payload.py "$(cygpath -m "$source_dir")" "$(cygpath -m "$build_dir/Bin/libarm64ecfex.dll")" "$(cygpath -m "$llvm")"
