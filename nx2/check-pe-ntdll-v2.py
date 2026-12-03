#!/usr/bin/env python3
"""Validate a source-rebuilt ARM64 PE ntdll against the NX2 native ABI.

This checks PE file structure, required exported entry points and writable
dispatcher/TEB data slots. It never patches or replaces a DLL, and export
compatibility alone cannot prove PE initialization, execution or playability.
"""

import argparse
import hashlib
from pathlib import Path
import sys

import pefile


REQUIRED_FUNCTIONS = (
    "wine_nx_bind_loader_indexes_v2",  # Four pointers; token NX2I = 0x4e583249
    "RtlCreateHeap",
    "RtlAllocateHeap",
    "RtlFreeHeap",
    "version_init",
    "locale_init",
)
REQUIRED_WRITABLE = (
    "__wine_syscall_dispatcher",
    "__wine_unix_call_dispatcher",
    "__wine_unixlib_handle",
    "wine_nx_pe_teb",
    "wine_nx_user_shared_data",
)


def check(path: Path) -> bool:
    errors = []
    blob = path.read_bytes()
    pe = pefile.PE(data=blob, fast_load=False)
    if pe.FILE_HEADER.Machine != 0xAA64:
        errors.append(f"not ARM64 PE (machine=0x{pe.FILE_HEADER.Machine:04x})")
    if pe.OPTIONAL_HEADER.Magic != 0x20B:
        errors.append("not a PE32+ ARM64 image")
    if not pe.FILE_HEADER.Characteristics & 0x2000:
        errors.append("PE image lacks DLL characteristic")
    # The native/ARM64EC loader maps the DLL at a dynamic executable backing
    # address and must unwind its native functions through exception delivery.
    # Require real relocation and exception directories before deployment.
    exception_dir = pe.OPTIONAL_HEADER.DATA_DIRECTORY[3]
    relocation_dir = pe.OPTIONAL_HEADER.DATA_DIRECTORY[5]
    if not exception_dir.VirtualAddress or not exception_dir.Size:
        errors.append("ARM64X PE ntdll lacks native exception/unwind directory")
    if not relocation_dir.VirtualAddress or not relocation_dir.Size:
        errors.append("ARM64X PE ntdll lacks base relocation directory")
    # ARM64X ntdll must carry real ARM64EC metadata for x64-translated
    # thunks and exception/context continuation, not just native ARM64 code.
    load_config = getattr(pe, "DIRECTORY_ENTRY_LOAD_CONFIG", None)
    chpe_pointer = int(getattr(load_config.struct, "CHPEMetadataPointer", 0)) if load_config else 0
    imagebase = int(pe.OPTIONAL_HEADER.ImageBase)
    imageend = imagebase + int(pe.OPTIONAL_HEADER.SizeOfImage)
    if not imagebase <= chpe_pointer < imageend:
        errors.append("ARM64X/ARM64EC CHPE load-config metadata missing or outside image")
    elif pe.get_section_by_rva(chpe_pointer - imagebase) is None:
        errors.append("ARM64EC CHPE metadata points outside mapped PE sections")

    exports = {symbol.name.decode("ascii", errors="replace"): symbol
               for symbol in pe.DIRECTORY_ENTRY_EXPORT.symbols if symbol.name}
    for name in REQUIRED_FUNCTIONS + REQUIRED_WRITABLE:
        entry = exports.get(name)
        if entry is None:
            errors.append(f"required export missing: {name}")
            continue
        if entry.forwarder:
            errors.append(f"required export unexpectedly forwarded: {name}")
            continue
        section = pe.get_section_by_rva(entry.address)
        if section is None:
            errors.append(f"required export has no mapped section: {name}")
            continue
        is_code = name in REQUIRED_FUNCTIONS
        required_flag = 0x20000000 if is_code else 0x80000000  # IMAGE_SCN_MEM_EXECUTE/WRITE
        if not section.Characteristics & required_flag:
            required_type = "executable code" if is_code else "writable data"
            errors.append(f"{name} not in {required_type} section")

    print(f"DLL={path.resolve()}")
    print(f"BYTES={len(blob)}")
    print(f"SHA256={hashlib.sha256(blob).hexdigest().upper()}")
    print(f"ARM64_PE_MACHINE=0x{pe.FILE_HEADER.Machine:04X}")
    print(f"ARM64EC_CHPE_POINTER=0x{chpe_pointer:016X}")
    print(f"UNWIND_DIRECTORY_BYTES={exception_dir.Size}")
    print(f"RELOCATION_DIRECTORY_BYTES={relocation_dir.Size}")
    print(f"EXPORTS={len(exports)}")
    if errors:
        for error in errors:
            print(f"FAIL: {error}")
        return False
    print("PASS: ARM64 PE ntdll structurally exports the NX2 v2 entry/dispatcher/heap contract")
    print("NOTE: matching source, loader callback ABI, hardware execution and game rendering require separate proof")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dll", type=Path, help="path to a source-built ARM64 system32/ntdll.dll")
    args = parser.parse_args()
    try:
        sys.exit(0 if check(args.dll) else 2)
    except (OSError, pefile.PEFormatError) as exc:
        print(f"FAIL: cannot validate PE image: {exc}", file=sys.stderr)
        sys.exit(2)
