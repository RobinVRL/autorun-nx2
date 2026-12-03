#!/usr/bin/env python3
"""Check production ELF -> ARM64EC PE entry trampoline register preservation.

ARM64EC guests can clobber x23/x24/x28; native AAPCS64 requires preserving
them. Extract actual assembly and cross assemble, rather than modeling it.
"""
import ast
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
runtime = (root / "upstream/horizon-wine/source/runtime.c").read_text()
start = runtime.index('    ".global wine_nx_invoke_pe_entry_abi')
end = runtime.index("\n);", start)
parts = re.findall(r'"(?:\\.|[^"\\])*"', runtime[start:end])
assembly = "".join(ast.literal_eval(part) for part in parts)
assert "wine_nx_invoke_pe_entry_abi:" in assembly
assert runtime.index("wine_nx_set_active_pe_teb( teb );", end) < runtime.index(
    "wine_nx_invoke_pe_entry_abi( entry, teb )", end)

expected = (
    "stp x29, x30, [sp, #-64]!",
    "stp x18, x23, [sp, #16]",
    "stp x24, x28, [sp, #32]",
    "mov x16, x0",
    "mov x18, x1",
    "blr x16",
    "ldp x18, x23, [sp, #16]",
    "ldp x24, x28, [sp, #32]",
    "ldp x29, x30, [sp], #64",
    "ret",
)
previous = -1
for instruction in expected:
    position = assembly.find(instruction, previous + 1)
    assert position > previous, f"missing/out-of-order ABI instruction: {instruction}"
    previous = position
assert "hint #34" in assembly

cc = os.environ.get("WINE_NX_AARCH64_CC") or shutil.which("aarch64-none-elf-gcc")
if not cc and os.name == "nt":
    candidate = Path("C:/devkitPro/devkitA64/bin/aarch64-none-elf-gcc.exe")
    if candidate.is_file():
        cc = str(candidate)
if cc:
    with tempfile.TemporaryDirectory(prefix="nx2-pe-entry-abi-") as directory:
        source = Path(directory) / "entry.S"
        output = Path(directory) / "entry.o"
        source.write_text(".text\n" + assembly + "\n", encoding="utf-8")
        subprocess.run([cc, "-c", str(source), "-o", str(output)], check=True)
        assert output.stat().st_size > 0
    print("PE entry ABI: AAPCS64/ARM64EC preservation and cross assembly PASS")
else:
    print("PE entry ABI: source preservation PASS (AArch64 compiler unavailable)")
