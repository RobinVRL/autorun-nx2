#!/usr/bin/env python3
"""Compile the actual NX2 TEB binding helpers with a mocked Unix thread owner."""
from pathlib import Path
import subprocess
import tempfile
import os

source = (Path(__file__).resolve().parents[1] / 'upstream/dlls/ntdll/unix/signal_arm64.c').read_text()
def extract(signature):
    start = source.index(signature)
    end = source.index('\n}', start) + 2
    return source[start:end]

fixture = r'''
#include <assert.h>
typedef struct { int id; } TEB;
static TEB a, b, *current;
static int ec, binds;
static TEB *NtCurrentTeb(void) { return current; }
static int is_arm64ec(void) { return ec; }
void horizon_bind_native_stack(TEB *teb) { assert(teb == current); ++binds; }
'''
test = r'''
int main(void) {
    current = &a; ec = 1;
    wine_nx_set_active_pe_teb(current);
    assert(wine_nx_current_teb() == &a && binds == 0);
    current = &b;
    assert(wine_nx_current_teb() == &b);
    ec = 0;
    wine_nx_set_active_pe_teb(current);
    assert(binds == 1 && wine_nx_current_teb() == &b);
    current = 0;
    assert(!wine_nx_current_teb());
    return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    c = Path(tmp) / 'test.c'
    exe = Path(tmp) / 'test'
    c.write_text(fixture + extract('void wine_nx_set_active_pe_teb( TEB *teb )') + '\n' + extract('void *wine_nx_current_teb(void)') + test)
    subprocess.run([os.environ.get('CC', 'gcc'), '-D__SWITCH2__', '-Wall', '-Wextra', '-Werror', str(c), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
print('NX2 authoritative TEB binding PASS')
