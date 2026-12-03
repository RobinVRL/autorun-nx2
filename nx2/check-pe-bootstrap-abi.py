#!/usr/bin/env python3
"""Validate actual Wine NX2 ARM64EC bootstrap heap/version/locale/index ABI.

The guest PE ntdll initializers are called from an AAPCS64 native ELF loader.
Unlike AAPCS64, ARM64EC does not preserve x23/x24/x28. Regression targets
the full six-argument bridge and its actual four production call sites:
heap, version, locale and the v2 binder with four live native pointers.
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
start = source.index('    ".global wine_nx_invoke_pe_bootstrap_abi')
end = source.index("\n);", start)
asm = "".join(ast.literal_eval(s) for s in
              re.findall(r'"(?:\\.|[^"\\])*"', source[start:end]))
instructions = [
    "hint #34", "stp x29, x30, [sp, #-64]!",
    "stp x18, x23, [sp, #16]", "stp x24, x28, [sp, #32]",
    "mov x16, x0", "mov x18, x1",
    "mov x0, x2", "mov x1, x3", "mov x2, x4",
    "mov x3, x5", "mov x4, x6", "mov x5, x7", "blr x16",
    "ldp x18, x23, [sp, #16]", "ldp x24, x28, [sp, #32]",
    "ldp x29, x30, [sp], #64", "ret",
]
cursor = -1
for instruction in instructions:
    position = asm.find(instruction, cursor + 1)
    assert position > cursor, f"ABI instruction missing/misordered: {instruction}"
    cursor = position

bootstrap = source[source.index("static NTSTATUS wine_nx_patch_ntdll_dispatchers("):
                   source.index("static WINE_MODREF *wine_nx_build_main_module(")]
assert "wine_nx_call_pe_bootstrap( real_create_heap," in bootstrap
assert "HEAP_GROWABLE, 0, 0, 0, 0, 0" in bootstrap
for name in ("version_init_fn", "locale_init_fn"):
    assert f"wine_nx_call_pe_bootstrap( {name}, 0, 0, 0, 0, 0, 0 )" in bootstrap
assert 'RtlFindExportedRoutineByName( ntdll->ldr.DllBase, "wine_nx_bind_loader_indexes_v2" )' in bootstrap
assert "binding = wine_nx_call_pe_bootstrap( init_loader_indexes," in bootstrap
for argument in ("(ULONG_PTR)hash_table,",
                 "(ULONG_PTR)&base_address_index_tree,",
                 "(ULONG_PTR)&loader_section,",
                 "(ULONG_PTR)&peb_lock, 0, 0 )"):
    assert argument in bootstrap, f"shared-index bootstrap argument missing: {argument}"
assert "if (binding != 0x4e583249)" in bootstrap
assert bootstrap.index('"wine_nx_bind_loader_indexes_v2"') < bootstrap.index("stage=heap-call-enter")
assert "stage=heap-call-return" in bootstrap
assert bootstrap.index("wine_nx_check_pe_bootstrap( ntdll, peb )") < bootstrap.index("stage=heap-call-enter")
check = source.split("static NTSTATUS wine_nx_check_pe_bootstrap(", 1)[1].split("\n#endif", 1)[0]
assert '"RtlGetCurrentPeb"' in check and '"RtlInitUnicodeString"' in check
assert check.count("wine_nx_call_pe_bootstrap(") == 2
assert "stage=bootstrap-complete" in bootstrap

cc = os.environ.get("WINE_NX_AARCH64_CC") or shutil.which("aarch64-none-elf-gcc")
if not cc and os.name == "nt":
    candidate = Path("C:/devkitPro/devkitA64/bin/aarch64-none-elf-gcc.exe")
    if candidate.is_file():
        cc = str(candidate)
if cc:
    with tempfile.TemporaryDirectory(prefix="nx2-pe-bootstrap-abi-") as directory:
        assembly = Path(directory) / "entry.S"
        obj = Path(directory) / "entry.o"
        assembly.write_text(".text\n" + asm, encoding="utf-8")
        subprocess.run([cc, "-c", str(assembly), "-o", str(obj)], check=True)
        assert obj.stat().st_size > 0
print("PE ntdll bootstrap: heap/version/locale/v2-indexes live four-pointer six-argument ABI PASS"
      + (" (AArch64 cross assembly)" if cc else " (source only)"))
