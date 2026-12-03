#!/usr/bin/env python3
"""Check source-to-binary NX2 index binder ABI and ARM64X hybrid metadata.

Read-only independent companion to check-pe-ntdll-v2.py: it compares the
production loader's four-argument call and return token with disassembly of
the actual PE ntdll, verifies the binary section destinations are writable,
and checks both ARM64 native and ARM64X/CHPE exception/relocation metadata.
Neither static disassembly nor a structural PE parse proves hardware execution.
"""

import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
NTDLL_SOURCE = ROOT / "upstream/dlls/ntdll/loader.c"
SPEC = ROOT / "upstream/dlls/ntdll/ntdll.spec"
LLVM_OBJDUMP = Path(os.environ.get("LLVM_OBJDUMP", "C:/Program Files/LLVM/bin/llvm-objdump.exe"))
LLVM_READOBJ = Path(os.environ.get("LLVM_READOBJ", "C:/Program Files/LLVM/bin/llvm-readobj.exe"))


def run_tool(tool, *arguments):
    completed = subprocess.run([str(tool), *map(str, arguments)], text=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if completed.returncode:
        raise RuntimeError(f"{tool.name}: {completed.returncode}: {completed.stderr.strip()[:400]}")
    return completed.stdout


def check_source():
    source = NTDLL_SOURCE.read_text()
    spec = SPEC.read_text()
    body = source[source.index("ULONG_PTR CDECL wine_nx_bind_loader_indexes_v2("):
                  source.index("#endif", source.index("ULONG_PTR CDECL wine_nx_bind_loader_indexes_v2("))]
    expected = ("native_hash", "native_tree", "native_loader_lock", "native_peb_lock")
    assert re.search(r"wine_nx_bind_loader_indexes_v2\(\s*LIST_ENTRY \*native_hash,\s*"
                     r"RTL_RB_TREE \*native_tree,\s*RTL_CRITICAL_SECTION \*native_loader_lock,\s*"
                     r"RTL_CRITICAL_SECTION \*native_peb_lock", body), "binder source signature changed"
    for name in expected:
        assert f"!{name}" in body, f"source binder stopped checking {name}"
    assert "!native_hash[0].Flink || !native_hash[0].Blink" in body
    for slot, target in (("wine_nx_shared_hash_table", "native_hash"),
                         ("wine_nx_shared_base_index", "native_tree"),
                         ("wine_nx_shared_loader_section", "native_loader_lock"),
                         ("wine_nx_shared_peb_lock", "native_peb_lock")):
        assert re.search(rf"{slot}\s*=\s*{target}\s*;", body), f"source slot {slot} changed"
    assert "return 0x4e583249" in body, "source binder token changed"
    assert "@ cdecl -private wine_nx_bind_loader_indexes_v2(ptr ptr ptr ptr)" in spec
    bootstrap = source[source.index("static NTSTATUS wine_nx_patch_ntdll_dispatchers("):
                       source.index("static WINE_MODREF *wine_nx_build_main_module(")]
    for snippet in (
        'RtlFindExportedRoutineByName( ntdll->ldr.DllBase, "wine_nx_bind_loader_indexes_v2" )',
        "binding = wine_nx_call_pe_bootstrap( init_loader_indexes,",
        "(ULONG_PTR)hash_table,", "(ULONG_PTR)&base_address_index_tree,",
        "(ULONG_PTR)&loader_section,", "(ULONG_PTR)&peb_lock, 0, 0 );",
        "if (binding != 0x4e583249)",
        "*syscall_dispatcher = __wine_syscall_dispatcher;",
        "*unix_call_dispatcher = __wine_unix_call_dispatcher;",
        "*unixlib_handle = __wine_unixlib_handle;",
        "wine_nx_call_pe_bootstrap( real_create_heap,",
    ):
        assert snippet in bootstrap, f"source loader contract changed: {snippet}"
    return source


def extract_binder_assembly(disasm, address):
    # ARM64X includes several machine-specific copies of this symbol.
    # Demand the exact exported RVA, not the first text label coincidence.
    match = re.search(rf"(?m)^0*{address:x} <wine_nx_bind_loader_indexes_v2>:$", disasm)
    assert match, f"exported binder at 0x{address:x} lacks disassembly label"
    block = disasm[match.end():]
    block = block.lstrip("\r\n")
    block = re.sub(r"^0*[0-9a-f]+ <wine_nx_bind_loader_indexes_v2>:\s*\n", "", block)
    # llvm-objdump sometimes inserts the next symbol without a blank line.
    block = re.split(r"(?m)^[0-9a-f]+ <[^>]+>:$", block, maxsplit=1)[0]
    records = []
    for line in block.splitlines():
        match = re.match(r"^\s*([0-9a-f]+):\s+([0-9a-f]{8})\s+(\w+)\s*(.*)$", line)
        if match:
            records.append((int(match[1], 16), int(match[2], 16), match[3].lower(), match[4].strip()))
        elif records:
            break
    assert records and records[0][0] == address, "binder disassembly empty or shifted"
    return records


def check_binder(pe, section_name, objdump_text):
    exports = {sym.name.decode(): sym for sym in pe.DIRECTORY_ENTRY_EXPORT.symbols if sym.name}
    sym = exports["wine_nx_bind_loader_indexes_v2"]
    assert sym.forwarder is None
    section = pe.get_section_by_rva(sym.address)
    assert section and section.Characteristics & 0x20000000, "binder export is not executable"
    records = extract_binder_assembly(objdump_text, int(pe.OPTIONAL_HEADER.ImageBase) + sym.address)
    mnemonics = [entry[2] for entry in records]
    operands = [entry[3] for entry in records]
    assert all(any(re.search(rf"\bx{i}\b", s) for s in operands[:8]) for i in range(4)), \
        "four binder pointer arguments not present in machine-code guards"
    assert sum(op == "cbz" for op in mnemonics) >= 2, "missing Flink/Blink null checks"
    assert sum(op == "str" for op in mnemonics) == 4, "not exactly four binder slot stores"
    stored = [re.search(r"\bx([0-3])\b", operands[i]) for i, op in enumerate(mnemonics) if op == "str"]
    assert all(stored) and sorted(int(m[1]) for m in stored) == [0, 1, 2, 3], \
        "binder stores do not capture each of x0/x1/x2/x3 exactly once"
    assert any(op == "mov" and "w0, #0x3249" in arg for op, arg in zip(mnemonics, operands)), \
        "binder does not construct low half of NX2I return token"
    assert any(op == "movk" and "w0, #0x4e58, lsl #16" in arg for op, arg in zip(mnemonics, operands)), \
        "binder does not construct high half of NX2I return token"
    assert mnemonics[-1] == "ret" and mnemonics.count("ret") >= 2, \
        "binder missing success or failure return"
    for address, opcode, mnemonic, operand in records:
        if mnemonic == "str":
            # The stores use PC-relative ADRP followed by section-relative
            # immediate offsets; verify the resolved targets are writable PE
            # sections rather than text or read-only memory.
            source_register, base_reg, offset = re.match(
                r"x([0-3]), \[x(\d+), #0x([0-9a-f]+)\]", operand).groups()
            adrp = [rec for rec in records if rec[0] < address and rec[2] == "adrp" and
                    re.match(rf"x{base_reg},", rec[3])]
            assert adrp, f"binder store at 0x{address:x} lacks ADRP base"
            immediate = re.search(r"0x([0-9a-f]+)", adrp[-1][3])
            assert immediate, "cannot parse ADRP target"
            target_va = int(immediate[1], 16) + int(offset, 16)
            target_rva = target_va - int(pe.OPTIONAL_HEADER.ImageBase)
            target_section = pe.get_section_by_rva(target_rva)
            assert target_section and target_section.Characteristics & 0x80000000, \
                f"binder store target at 0x{target_va:x} not in writable section"
    print(f"BINDER={section_name}: RVA=0x{sym.address:X}, checks=4, stores=4, token=0x4E583249")


def check_metadata(pe, readobj_text):
    imagebase = pe.OPTIONAL_HEADER.ImageBase
    size = pe.OPTIONAL_HEADER.SizeOfImage
    # ARM64X is presented by pefile through its ARM64 view (0xAA64), even
    # though the raw COFF header reports 0xA64E. Classify from llvm-readobj's
    # unmodified file header so hybrid images cannot masquerade as ARM64-only.
    if "Machine: IMAGE_FILE_MACHINE_ARM64X (0xA64E)" not in readobj_text:
        assert pe.FILE_HEADER.Machine == 0xAA64
        print("KIND=ARM64-only (no CHPE metadata; not a substitute for ARM64X)")
        assert "CHPEMetadataPointer: 0x0" in readobj_text
        return
    assert pe.FILE_HEADER.Machine in (0xAA64, 0xA64E), "not ARM64X/ARM64 PE"
    assert "Machine: IMAGE_FILE_MACHINE_ARM64EC" in readobj_text
    assert "CHPEMetadata [" in readobj_text and "Version: 0x2" in readobj_text
    assert "CodeMap [" in readobj_text
    for kind in ("ARM64", "ARM64EC", "X64"):
        assert re.search(rf"(?m)^\s*0x[0-9a-fA-F]+ - 0x[0-9a-fA-F]+\s+{kind}\s*$", readobj_text), \
            f"missing CHPE code range: {kind}"
    matches = re.findall(r"ExtraRFETable: 0x([0-9a-fA-F]+)\s*\n\s*ExtraRFETableSize: 0x([0-9a-fA-F]+)",
                         readobj_text)
    assert matches and all(int(start, 16) + int(length, 16) <= size and int(length, 16)
                           for start, length in matches), "CHPE unwind metadata outside image"
    assert "RedirectionMetadata [" in readobj_text
    assert "CodeRangesToEntryPoints [" in readobj_text
    print(f"KIND=ARM64X with three CHPE code families and {len(matches)} native/EC unwind mappings")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dll", type=Path)
    args = parser.parse_args()
    source = check_source()
    sys.path.insert(0, str(ROOT / "build/worker2-ntdll-arm64-pe-v2/pydeps"))
    import pefile
    pe = pefile.PE(str(args.dll), fast_load=False)
    assert pe.OPTIONAL_HEADER.Magic == 0x20B and pe.FILE_HEADER.Characteristics & 0x2000
    assert pe.OPTIONAL_HEADER.DATA_DIRECTORY[3].Size > 0
    assert pe.OPTIONAL_HEADER.DATA_DIRECTORY[5].Size > 0
    assert pe.OPTIONAL_HEADER.DATA_DIRECTORY[5].VirtualAddress > 0
    r = run_tool(LLVM_READOBJ, "--file-headers", "--coff-load-config", args.dll)
    d = run_tool(LLVM_OBJDUMP, "--disassemble", "--disassemble-symbols=wine_nx_bind_loader_indexes_v2", args.dll)
    check_metadata(pe, r)
    check_binder(pe, args.dll.name, d)
    print(f"FILE={args.dll.resolve()}")
    print(f"SIZE={args.dll.stat().st_size}")
    print(f"SHA256={hashlib.sha256(args.dll.read_bytes()).hexdigest().upper()}")
    print("PASS: source-to-binary four-pointer native binder, NX2I return ABI, reloc/unwind checks")


if __name__ == "__main__":
    try:
        main()
    except (AssertionError, OSError, RuntimeError, KeyError, ValueError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        sys.exit(2)
