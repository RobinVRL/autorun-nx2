#!/usr/bin/env python3
"""Check register preservation across the production FEX SVC handoff.

Decode the actual AArch64 object so a stage marker accidentally placed after
guest register restoration fails even when source comments still look correct.
"""
from pathlib import Path
import os
import re
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
source = root / 'source/fex_context.S'
prefix = os.environ.get('DEVKITA64', 'C:/devkitPro/devkitA64')
cc = os.environ.get('WINE_NX_AARCH64_GCC', prefix + '/bin/aarch64-none-elf-gcc.exe')
objdump = os.environ.get('WINE_NX_AARCH64_OBJDUMP', prefix + '/bin/aarch64-none-elf-objdump.exe')

with tempfile.TemporaryDirectory(prefix='fex-preloader-') as directory:
    obj = Path(directory) / 'fex_context.o'
    subprocess.run([cc, '-c', '-D__SWITCH2__', str(source), '-o', str(obj)], check=True)
    assembly = subprocess.run([objdump, '-dr', str(obj)], check=True,
                              capture_output=True, text=True).stdout

start = assembly.index('<__wrap___libnx_exception_entry>:')
instructions = []
for line in assembly[start:].splitlines()[1:]:
    match = re.match(r'\s*([0-9a-f]+):\s+[0-9a-f]{8}\s+([^\s]+)\s*(.*)', line)
    if match:
        instructions.append((int(match.group(1), 16), match.group(2), match.group(3)))

def locations(pattern):
    return [offset for offset, op, args in instructions
            if re.search(pattern, op + ' ' + args)]

svcs = locations(r'^svc\s+#0x28\b')
assert len(svcs) == 2, 'expected one FEX capture SVC and one restore SVC'
restore = [entry for entry in instructions if svcs[0] < entry[0] < svcs[1]]
stage3 = [offset for offset, op, args in restore if op == 'stlr' and args == 'w2, [x3]']
assert len(stage3) == 1, 'expected one preloader stage-3 release store'
context = [offset for offset, op, args in restore if op == 'ldr' and args == 'x2, [x1]']
assert len(context) == 1, 'expected one context pointer load'
assert stage3[0] < context[0], 'stage-3 instrumentation clobbers guest x2/x3 after restore'

last_stores = [(offset, op, args) for offset, op, args in restore
               if op in ('stp', 'str') and re.search(r'\[x1(?:,|\])', args)]
assert last_stores and last_stores[-1][0] < svcs[1]
assert all(not (op == 'adrp' and 'preloader_probe' in args)
           for offset, op, args in restore if offset > context[0])
assert all(not (op == 'stlr' and offset > context[0]) for offset, op, args in restore)

print('FEX preloader: stage-3 writes precede guest X2/X3 restoration; AArch64 object PASS')
