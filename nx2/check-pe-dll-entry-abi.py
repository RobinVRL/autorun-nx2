#!/usr/bin/env python3
"""Regress production Wine ARM64EC DLL/TLS callback native ABI transition.

AAPCS64 host registers x18/x23/x24/x28 must survive native PE callbacks,
whose calling convention does not promise to preserve them. The actual thunk
is extracted from ntdll loader.c and assembled with devkitA64 when available.
"""
import ast
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
source = (root / "upstream/dlls/ntdll/loader.c").read_text()
start = source.index('    ".global wine_nx_invoke_pe_dll_entry_abi')
end = source.index("\n);", start)
strings = re.findall(r'"(?:\\.|[^"\\])*"', source[start:end])
asm = "".join(ast.literal_eval(value) for value in strings)
expected = [
    "hint #34",
    "stp x29, x30, [sp, #-64]!",
    "stp x18, x23, [sp, #16]",
    "stp x24, x28, [sp, #32]",
    "mov x16, x0",
    "mov x18, x4",
    "mov x0, x1",
    "mov w1, w2",
    "mov x2, x3",
    "blr x16",
    "ldp x18, x23, [sp, #16]",
    "ldp x24, x28, [sp, #32]",
    "ldp x29, x30, [sp], #64",
    "ret",
]
previous = -1
for instruction in expected:
    found = asm.find(instruction, previous + 1)
    assert found > previous, f"missing or out-of-order DLL ABI operation: {instruction}"
    previous = found
wrapper = source[end:source.index("#elif defined(__x86_64__)", end)]
assert "wine_nx_set_active_pe_teb( teb );" in wrapper
assert "wine_nx_invoke_pe_dll_entry_abi( proc, module, reason, reserved, teb )" in wrapper
assert "call_dll_entry_point( (DLLENTRYPROC)*callback, module, reason, NULL )" in source
assert "retv = call_dll_entry_point( entry, module, reason, lpReserved )" in source

cc = os.environ.get("WINE_NX_AARCH64_CC") or shutil.which("aarch64-none-elf-gcc")
if not cc and os.name == "nt":
    cc_candidate = Path("C:/devkitPro/devkitA64/bin/aarch64-none-elf-gcc.exe")
    if cc_candidate.is_file():
        cc = str(cc_candidate)
if cc:
    with tempfile.TemporaryDirectory(prefix="nx2-pe-dll-entry-abi-") as directory:
        asm_file = Path(directory) / "callback.S"
        obj = Path(directory) / "callback.o"
        asm_file.write_text(".text\n" + asm, encoding="utf-8")
        subprocess.run([cc, "-c", str(asm_file), "-o", str(obj)], check=True)
        assert obj.stat().st_size > 0
print("PE DLL/TLS entry ABI: host register/stack/TEB preservation PASS"
      + (" (real ARM64 cross assembly)" if cc else " (source only)"))
