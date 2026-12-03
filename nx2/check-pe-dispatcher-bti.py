#!/usr/bin/env python3
"""Check the real NX2 PE-to-ELF indirect-call targets for ARM64 BTI landings.

The PE ntdll syscall and Unix-call stubs branch indirectly through patched
function pointers. Wine's native ARM64 dispatchers start with BTI c; our NX2
replacement entrypoints need the same landing instruction.
"""

import argparse
from pathlib import Path
import re
import shutil
import subprocess


root = Path(__file__).resolve().parents[1]
source = (root / "upstream/dlls/ntdll/unix/signal_arm64.c").read_text()
symbols = ("__wine_syscall_dispatcher", "wine_nx_pe_unix_call_dispatcher")

for symbol in symbols:
    # Match the symbol label and its immediately following instruction, not
    # an unrelated BTI further into a large inline assembly declaration.
    label = rf'"{re.escape(symbol)}:\\n"\s*"\s*hint #34\\n"'
    assert re.search(label, source), f"{symbol} lacks its BTI call landing"

parser = argparse.ArgumentParser()
parser.add_argument("--elf", type=Path, help="Built NX2 ELF to inspect")
args = parser.parse_args()
if args.elf:
    objdump = shutil.which("llvm-objdump")
    if not objdump:
        raise SystemExit("llvm-objdump is required for ELF validation")
    output = subprocess.check_output(
        [objdump, "-d", "--disassemble-symbols=" + ",".join(symbols), str(args.elf)],
        text=True,
    )
    for symbol in symbols:
        assert re.search(rf"<{re.escape(symbol)}>:\s*\n\s*[0-9a-f]+:\s+"
                         r"(?:d503245f|5f2403d5)\s+bti\s+c\b", output, re.I), (
            f"{symbol} compiled ELF does not begin with BTI c"
        )

print("NX2 PE syscall and Unix bridge BTI landings PASS" +
      (" (production ELF)" if args.elf else " (production source)"))
