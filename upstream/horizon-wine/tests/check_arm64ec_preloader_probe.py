#!/usr/bin/env python3
"""Exercise production PE64 preloader report and verify Horizon handoff wiring.

The host test compiles the real report function extracted from signal_arm64.c.
The ARM64 exception entry itself requires Horizon and is separately cross-built.
"""
import os
from pathlib import Path
import re
import subprocess
import tempfile


root = Path(__file__).resolve().parents[2]
signal = (root / 'dlls/ntdll/unix/signal_arm64.c').read_text()
horizon = (root / 'dlls/ntdll/unix/horizon.c').read_text()
assembly = (root / 'horizon-wine/source/fex_context.S').read_text()

probe_start = signal.index('struct wine_nx_arm64ec_preloader_probe\n{')
probe_end = signal.index('\n#endif', probe_start)
production = signal[probe_start:probe_end]

# The actual libnx returnentry invokes this ordinary C handler; it is the
# only location permitted to format/write the fault.  Check the *call site*,
# not merely a declaration or a test-only copy of the implementation.
handler = horizon.split('void __libnx_exception_handler( ThreadExceptionDump *ctx )', 1)[1]
handler = handler.split('\n}', 1)[0]
assert re.search(r'extern void wine_nx_arm64ec_preloader_exception_report\(void\)\s*'
                 r'__attribute__\(\(weak\)\)', horizon)
assert re.search(r'if\s*\(wine_nx_arm64ec_preloader_exception_report\)\s*'
                 r'wine_nx_arm64ec_preloader_exception_report\(\)', handler)
assert handler.index('wine_nx_arm64ec_preloader_exception_report();') < handler.index(
    'horizon_redirect_user_shared_data( ctx )')

startup = signal.split('void DECLSPEC_NORETURN wine_nx_start_arm64ec_thread(', 1)[1]
startup = startup.split('void DECLSPEC_NORETURN signal_start_thread(', 1)[0]
for member in ('loader', 'stack', 'teb', 'kernel_tls', 'fault_seen', 'reported', 'stage'):
    assert f'wine_nx_arm64ec_preloader_probe.{member}' in startup
assert startup.index('wine_nx_arm64ec_preloader_probe.stage, 1') < startup.index(
    'horizon_enter_pe_loader( &initial )')

# Use kernel ThreadExceptionDump offsets (not Windows CONTEXT offsets) for
# first-fault PC, FAR, SP, ESR.  Only the restoring BRK is allowed to change
# the stage; no logging, calls or register-layout edits in the wrapper.
entry = assembly.split('__wrap___libnx_exception_entry:', 1)[1]
capture = entry.split('.Lcapture:', 1)[0]
restore = entry.split('.Lrestore:', 1)[1]
for src, dest in ((88, 24), (112, 32), (80, 40), (108, 56)):
    assert re.search(rf'ldr [wx]3, \[x1, #{src}\]\s+str [wx]3, \[x2, #{dest}\]', capture)
assert 'str x18, [x2, #48]' in capture
assert 'ldr x4, [x2, #72]' in capture
assert 'cmp x3, x4' in capture
assert re.search(r'mov w3, #2\s+add x2, x2, #60\s+stlr w3, \[x2\]', restore)
assert re.search(r'mov w2, #3\s+add x3, x3, #60\s+stlr w2, \[x3\]', restore)
restore_svc = re.search(r'^\s+svc #0x28\s*$', restore, re.MULTILINE)
assert restore_svc and restore.index('mov w2, #3') < restore_svc.start()
assert 'wine_nx_runtime_trace' not in assembly and '\n    bl ' not in assembly
assert '    ldr w3, [x2, #784]' in restore
assert '    ldr w3, [x2, #788]' in restore

fixture = r'''
#define _CRT_SECURE_NO_WARNINGS
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uintptr_t ULONG_PTR;
#define C_ASSERT(test) _Static_assert(test, #test)
static char trace[256];
static unsigned int traces;
void wine_nx_runtime_trace(const char *message)
{
    ++traces;
    snprintf(trace, sizeof(trace), "%s", message);
}
'''
fixture += '\n' + production + '\n'
fixture += r'''
int main(void)
{
    struct wine_nx_arm64ec_preloader_probe *p = &wine_nx_arm64ec_preloader_probe;
    void *logged_pc = NULL;
    p->loader = 0xffefd4c8u;
    p->stack = 0x8014fc70u;
    p->teb = 0x1550000u;
    p->kernel_tls = 0x200000u;
    p->stage = 1;
    wine_nx_arm64ec_preloader_exception_report();
    assert(traces == 0); /* no fabricated fault on an armed handoff */

    p->pc = 0xffefd4c8u;
    p->far = 0xffefd4c8u;
    p->sp = 0x8014fc50u;
    p->x18 = p->teb;
    p->esr = 0x8600000du;
    p->stage = 3;
    __atomic_store_n(&p->fault_seen, 1, __ATOMIC_RELEASE);
    wine_nx_arm64ec_preloader_exception_report();
    assert(traces == 1 && p->reported == 1);
    assert(strstr(trace, "[AMD64 PRELOADER] first exception stage=3"));
    assert(strstr(trace, "kind=instruction"));
    assert(strstr(trace, "esr=8600000d"));
    assert(sscanf(strstr(trace, " pc="), " pc=%p", &logged_pc) == 1);
    assert((uintptr_t)logged_pc == p->pc);
    wine_nx_arm64ec_preloader_exception_report();
    assert(traces == 1); /* no duplicate log or recursive write */

    p->reported = 0;
    p->stage = 2;
    p->esr = 0x96000045u;
    wine_nx_arm64ec_preloader_exception_report();
    assert(traces == 2 && strstr(trace, "stage=2") && strstr(trace, "kind=data"));
    puts("ARM64EC preloader probe: real reporter, one-shot logging and handler wiring PASS");
    return 0;
}
'''

with tempfile.TemporaryDirectory(prefix='arm64ec-preloader-probe-') as folder:
    folder = Path(folder)
    source = folder / 'probe.c'
    program = folder / ('probe.exe' if os.name == 'nt' else 'probe')
    source.write_text(fixture)
    subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-Wall', '-Wextra',
                    '-Werror', '-O2', str(source), '-o', str(program)], check=True)
    subprocess.run([str(program)], check=True)
