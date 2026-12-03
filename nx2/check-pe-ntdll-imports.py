#!/usr/bin/env python3
"""Check packaged system32 ntdll imports against both ARM64X export views.

pefile exposes the on-disk ARM64 view. ARM64EC modules use the hybrid export
view reported by llvm-readobj; comparing those modules to ARM64-only exports
would incorrectly flag valid EC-only functions as absent.
"""
import argparse
from collections import Counter
from pathlib import Path
import re
import subprocess
import sys

import pefile


def check(system32: Path, readobj: str = "llvm-readobj") -> bool:
    ntdll = system32 / "ntdll.dll"
    pe = pefile.PE(str(ntdll))
    arm_names = {entry.name.lower() for entry in pe.DIRECTORY_ENTRY_EXPORT.symbols if entry.name}
    arm_ordinals = {entry.ordinal for entry in pe.DIRECTORY_ENTRY_EXPORT.symbols}
    exports_text = subprocess.check_output([readobj, "--coff-exports", str(ntdll)], text=True)
    hybrid_names = {name.lower().encode() for name in re.findall(r"^    Name: (.+)$", exports_text, re.M)}
    hybrid_ordinals = {int(value) for value in re.findall(r"^    Ordinal: (\d+)$", exports_text, re.M)}
    counts = Counter()
    missing = []

    for path in system32.glob("*.dll"):
        if path.name.lower() == "ntdll.dll":
            continue
        image = pefile.PE(str(path), fast_load=True)
        image.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]])
        for descriptor in getattr(image, "DIRECTORY_ENTRY_IMPORT", []):
            if descriptor.dll.lower() != b"ntdll.dll":
                continue
            machine = image.FILE_HEADER.Machine
            counts[machine] += 1
            if machine not in (0xAA64, 0x8664):
                missing.append((path.name, machine, "unsupported importer machine"))
                continue
            names, ordinals = ((arm_names, arm_ordinals) if machine == 0xAA64
                               else (hybrid_names, hybrid_ordinals))
            for entry in descriptor.imports:
                if entry.name is not None and entry.name.lower() not in names:
                    missing.append((path.name, machine, entry.name.decode(errors="replace")))
                elif entry.name is None and entry.ordinal not in ordinals:
                    missing.append((path.name, machine, f"#{entry.ordinal}"))

    print(f"ntdll importers: ARM64={counts[0xAA64]} ARM64EC/AMD64={counts[0x8664]}")
    for filename, machine, symbol in missing[:30]:
        print(f"missing ntdll import: {filename} machine=0x{machine:04x} {symbol}")
    if not counts[0xAA64] or not counts[0x8664]:
        print("missing expected ARM64 or ARM64EC importers", file=sys.stderr)
        return False
    return not missing


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("system32", type=Path)
    parser.add_argument("--readobj", default="llvm-readobj",
                        help="path to llvm-readobj (for the ARM64EC hybrid export view)")
    args = parser.parse_args()
    try:
        sys.exit(0 if check(args.system32, args.readobj) else 1)
    except (OSError, subprocess.CalledProcessError, pefile.PEFormatError) as exc:
        print(f"ntdll import scan failed: {exc}", file=sys.stderr)
        sys.exit(1)
