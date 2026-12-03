#!/usr/bin/env python3
"""Guard PE main-module attach state around failed Windows DLL callbacks."""

from pathlib import Path

source = (Path(__file__).resolve().parents[2] / "dlls/ntdll/loader.c").read_text()
start = source.index("NTSTATUS wine_nx_loader_attach_main(void)")
end = source.index("\n#endif", start)
body = source[start:end]

assert 'if (attach_done) return STATUS_SUCCESS;' in body
early = body.index('attach_done = TRUE;')
attached = body.index('wine_nx_main_module->ldr.Flags |= LDR_PROCESS_ATTACHED;')
callbacks = body.index('walk_node_dependencies( wine_nx_main_module->ldr.DdagNode')
tls = body.index('call_tls_callbacks( wine_nx_main_module->ldr.DllBase, DLL_PROCESS_ATTACH );')
failure = body.index('if (status)', tls)
rollback_bit = body.index('wine_nx_main_module->ldr.Flags &= ~LDR_PROCESS_ATTACHED;', failure)
rollback_flag = body.index('attach_done = FALSE;', rollback_bit)
release = body.index('RtlLeaveCriticalSection( &loader_section );', rollback_flag)
assert early < attached < callbacks < tls < failure < rollback_bit < rollback_flag < release
assert body.count('wine_nx_main_module->ldr.Flags |= LDR_PROCESS_ATTACHED;') == 1
assert body.count('wine_nx_main_module->ldr.Flags &= ~LDR_PROCESS_ATTACHED;') == 1

print('Wine NX2 main-module process attach: DLL dependency failure resets attached flag and attach_done PASS')
