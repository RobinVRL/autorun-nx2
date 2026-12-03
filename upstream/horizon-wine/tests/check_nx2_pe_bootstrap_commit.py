#!/usr/bin/env python3
"""Ensure the native→PE bootstrap publishes success only after all stages."""
from pathlib import Path

root = Path(__file__).resolve().parents[2]
source = (root / "dlls/ntdll/loader.c").read_text()
start = source.index("static NTSTATUS wine_nx_patch_ntdll_dispatchers(void)")
end = source.index("\nstatic WINE_MODREF *wine_nx_build_main_module(", start)
body = source[start:end]

skip = body.index('if (__atomic_load_n( &bootstrap_state, __ATOMIC_ACQUIRE ) == 2) return STATUS_SUCCESS;')
claim = body.index('if (!__atomic_compare_exchange_n( &bootstrap_state, &expected, 1, FALSE,')
dispatch = body.index("*syscall_dispatcher = __wine_syscall_dispatcher;")
heap = body.index('stage=heap-call-return')
version = body.index('stage=version-call-enter')
locale = body.index('stage=locale-call-enter')
indexes = body.index("binding != 0x4e583249")
bridge = body.index("wine_nx_real_pe_ntdll_for_critical_sections = ntdll->ldr.DllBase;")
commit = body.index('__atomic_store_n( &bootstrap_state, 2, __ATOMIC_RELEASE );')
success = body.index("return STATUS_SUCCESS;", commit)
rollback = body.index('__atomic_store_n( &bootstrap_state, 0, __ATOMIC_RELEASE );')

assert skip < claim < dispatch < heap < version < locale < indexes < bridge < commit < success < rollback
assert body.index("if (!init_loader_indexes)") < dispatch
assert body.index("if (real_heap)") < commit
assert body.count('goto bootstrap_failed;') >= 4
assert body.index('if (expected == 2) return STATUS_SUCCESS;') < dispatch
assert body.index('return STATUS_DLL_INIT_FAILED;') < dispatch
assert body.index('bootstrap_failed:') > success
assert body.count('__atomic_store_n( &bootstrap_state, 2, __ATOMIC_RELEASE );') == 1
assert body.count('__atomic_store_n( &bootstrap_state, 0, __ATOMIC_RELEASE );') == 1
for stage in ('STATUS_NO_MEMORY', 'STATUS_INVALID_IMAGE_FORMAT'):
    assert stage in body
print("Wine NX2 PE bootstrap: atomic in-progress/reentry guard, post-initialization commit and failed-stage rollback PASS")
