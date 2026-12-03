#!/usr/bin/env python3
"""Check actual NX2 syscall return assembly for safe ARM64EC metadata probing.

This host regression extracts the production assembler rather than a retyped
copy, checks each pre-PE-TLS null guard, then cross-assembles it when a toolchain
is available. The full live ARM64 dispatcher integration test remains separate.
"""
from pathlib import Path
import ast
import os
import re
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
source = (root / "upstream/dlls/ntdll/unix/signal_arm64.c").read_text()
signature = '.global __wine_syscall_dispatcher'
index = source.index(signature)
begin = source.rfind('__asm__(', 0, index)
end = source.index('\n);', index)
fragment = source[begin:end]
assembly = ''.join(ast.literal_eval(x) for x in re.findall(r'"(?:\\.|[^"\\])*"', fragment))
assert '__wine_syscall_dispatcher:' in assembly
start = assembly.index('__wine_syscall_dispatcher:')
return_path = assembly.index('ldp x29, x30, [sp], #256', start)
branch = assembly.index('1:', return_path)
check = assembly[return_path:branch]

# On the return path, an absent authoritative TEB or PEB must dispatch through
# the fallback before any dereference. A missing bitmap returns natively.
assert check.index('cbz x18, 1f') < check.index('ldr x16, [x18, #0x60]')
assert check.index('cbz x16, 1f') > check.index('ldr x16, [x18, #0x60]')
assert check.index('cbz x16, 1f') < check.index('ldr x16, [x16, #0x368]')
assert 'cbz x16, 2f' in check
assert 'tbnz x16, #0, 2f' in check
assert 'br x16' in assembly[branch:]

# Verify the register and return-value ABI still matches the C signature.
assert 'str x9, [sp, #8]' in assembly
assert 'stp x21, x19, [sp, #-16]!' in assembly
assert 'bl wine_nx_do_syscall' in assembly
assert 'bl wine_nx_current_teb' in assembly

toolchain = os.environ.get('WINE_NX_AARCH64_CC') or os.environ.get('ARM64_CC')
if not toolchain:
    toolchain = shutil.which('aarch64-none-elf-gcc') or shutil.which('aarch64-linux-gnu-gcc')
if not toolchain and os.name == 'nt':
    candidate = Path('C:/devkitPro/devkitA64/bin/aarch64-none-elf-gcc.exe')
    if candidate.is_file():
        toolchain = str(candidate)
if toolchain:
    with tempfile.TemporaryDirectory(prefix='nx2-arm64ec-syscall-') as temp:
        src = Path(temp) / 'dispatch.S'
        obj = Path(temp) / 'dispatch.o'
        src.write_text(assembly + '\n.section .note.GNU-stack,"",%progbits\n')
        subprocess.run([toolchain, '-c', str(src), '-o', str(obj)], check=True)
        assert obj.stat().st_size > 0
    print('NX2 ARM64EC syscall handoff: metadata guards and cross-assembly PASS')
else:
    print('NX2 ARM64EC syscall handoff: metadata guards PASS (ARM64 cross-compiler unavailable)')
