#!/usr/bin/env python3
"""Compile the actual WOW64 native-loader transition with host stubs."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
loader = (root / "dlls/ntdll/loader.c").read_text()
signature = "NTSTATUS wine_nx_loader_prepare_wow64("
start = loader.index(signature)
brace = loader.index("{", start)
depth = 0
for i in range(brace, len(loader)):
    depth += (loader[i] == "{") - (loader[i] == "}")
    if depth == 0:
        actual_function = loader[start:i + 1]
        break
else:
    raise AssertionError("native loader function does not terminate")

# Verify the exact hardware-log transition, including native PE code entered
# before the TLS and process-attach stages. This is a source-order assertion,
# not a claim that hardware has passed these stages.
patch = loader[loader.index("static NTSTATUS wine_nx_patch_ntdll_dispatchers("):
               loader.index("static WINE_MODREF *wine_nx_build_main_module(")]
assert patch.index("PE ntdll dispatchers patched") < patch.index("stage=heap-call-enter")
assert patch.index("stage=heap-call-enter") < patch.index("stage=heap-call-return")
assert patch.index("stage=heap-ready") < patch.index("stage=version-call-enter")
assert patch.index("stage=version-call-enter") < patch.index("stage=locale-resolved")
assert patch.index("stage=locale-resolved") < patch.index("stage=indexes-call-enter")
assert patch.index("stage=indexes-call-enter") < patch.index("stage=bootstrap-complete")
assert "status = STATUS_NO_MEMORY;" in patch
assert "goto bootstrap_failed;" in patch
assert "return STATUS_PROCEDURE_NOT_FOUND;" in patch
assert actual_function.index("status = wine_nx_patch_ntdll_dispatchers();") < actual_function.index(
    "status = alloc_thread_tls();")
assert actual_function.index("status = alloc_thread_tls();") < actual_function.index(
    "status = process_attach(")
assert actual_function.index("if (!prepare || !prepare_fn || !cpu_dll)") < actual_function.index(
    "*prepare = prepare_fn;") < actual_function.index("*cpu_dll = names[3];")
assert actual_function.index("RtlLeaveCriticalSection( &loader_section );") < actual_function.index(
    "wine_nx_enable_pe_critical_sections();")

fixture = r'''
#include <assert.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>
typedef int NTSTATUS;
typedef int BOOL;
typedef void *HMODULE;
typedef void *HANDLE;
typedef wchar_t WCHAR;
#define TRUE 1
#define FALSE 0
#define STATUS_SUCCESS 0
#define STATUS_INVALID_PARAMETER ((NTSTATUS)0xc000000du)
#define STATUS_NO_MEMORY ((NTSTATUS)0xc0000017u)
#define STATUS_DLL_NOT_FOUND ((NTSTATUS)0xc0000135u)
#define STATUS_DLL_INIT_FAILED ((NTSTATUS)0xc0000142u)
#define STATUS_PROCEDURE_NOT_FOUND ((NTSTATUS)0xc000007au)
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
typedef struct { void *DdagNode; HMODULE DllBase; } LDR_DATA_TABLE_ENTRY;
typedef struct { LDR_DATA_TABLE_ENTRY ldr; } WINE_MODREF;
typedef struct { unsigned long WowTebOffset; } TEB;
static TEB teb = {1};
static TEB *NtCurrentTeb(void) { return &teb; }
static int wine_nx_loader_ready = 1;
static int loader_section;
static void *node_ntdll;
static WINE_MODREF mods[4];
static int lock_held, load_count, attach_count, tls_count, patch_count;
static int fail_load, fail_attach, fail_export;
static NTSTATUS fail_patch, fail_tls;
static void *exception_hook;
static const WCHAR *cpu_selected;
static int tracing;

static void wine_nx_trace(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    va_end(ap);
    (void)fmt;
    tracing++;
}
static void RtlEnterCriticalSection(void *cs) { (void)cs; assert(!lock_held); lock_held = 1; }
static void RtlLeaveCriticalSection(void *cs) { (void)cs; assert(lock_held); lock_held = 0; }
/* This mock only checks the outer loader lock was released before activating
 * the real PE synchronization; check_nx2_critical_section_bridge executes
 * the production native lock/PE dispatch implementation with live threads. */
static NTSTATUS wine_nx_enable_pe_critical_sections(void) { assert(!lock_held); return STATUS_SUCCESS; }
static NTSTATUS load_dll(const WCHAR *dir, const WCHAR *name, int flags,
                         WINE_MODREF **out, BOOL system)
{
    int i = load_count++;
    (void)dir;
    (void)name;
    (void)flags;
    (void)system;
    assert(i < 4 && lock_held);
    if (i == fail_load) return STATUS_DLL_NOT_FOUND;
    *out = &mods[i];
    return STATUS_SUCCESS;
}
static NTSTATUS wine_nx_patch_ntdll_dispatchers(void)
{
    patch_count++;
    assert(lock_held && load_count == 4);
    return fail_patch;
}
static NTSTATUS alloc_thread_tls(void)
{
    tls_count++;
    assert(lock_held && patch_count == 1);
    return fail_tls;
}
static NTSTATUS process_attach(void *node, void *reserved)
{
    int i = attach_count++;
    assert(lock_held && tls_count == 1 && reserved == (void *)1);
    assert(node == mods[i].ldr.DdagNode);
    if (i == fail_attach) return STATUS_DLL_INIT_FAILED;
    return STATUS_SUCCESS;
}
static void *RtlFindExportedRoutineByName(HMODULE module, const char *name)
{
    assert(module == mods[0].ldr.DllBase || module == mods[1].ldr.DllBase);
    if (!strcmp(name, "Wow64LdrpInitialize"))
        return fail_export == 1 ? NULL : (void *)0x123456;
    if (!strcmp(name, "pWow64PrepareForException"))
        return fail_export == 2 ? NULL : &exception_hook;
    if (!strcmp(name, "Wow64PrepareForException"))
        return fail_export == 3 ? NULL : (void *)0xabcdef;
    if (!strcmp(name, "__wine_switch_cpu_dll"))
        return fail_export == 4 ? NULL : &cpu_selected;
    assert(!"unknown export");
    return NULL;
}
'''
fixture += "\n" + actual_function + "\n"
fixture += r'''
static void reset(void)
{
    lock_held = load_count = attach_count = tls_count = patch_count = tracing = 0;
    fail_load = fail_attach = -1;
    fail_export = 0;
    fail_patch = fail_tls = STATUS_SUCCESS;
    exception_hook = NULL;
    cpu_selected = NULL;
    node_ntdll = NULL;
    teb.WowTebOffset = 1;
    wine_nx_loader_ready = 1;
    for (int i = 0; i < 4; i++) {
        mods[i].ldr.DdagNode = (void *)(uintptr_t)(0x100 + i);
        mods[i].ldr.DllBase = (void *)(uintptr_t)(0x200 + i);
    }
}
static void check(NTSTATUS expected, int expected_load, int expected_tls,
                  int expected_attach, int expected_patch)
{
    HMODULE ntdll = NULL;
    void *init = NULL;
    NTSTATUS status = wine_nx_loader_prepare_wow64(&ntdll, &init, TRUE);
    assert(status == expected && !lock_held);
    assert(load_count == expected_load && tls_count == expected_tls);
    assert(attach_count == expected_attach && patch_count == expected_patch);
    if (expected != STATUS_SUCCESS) assert(!exception_hook && !cpu_selected);
    else {
        assert(ntdll == mods[0].ldr.DllBase && init == (void *)0x123456);
        assert(exception_hook == (void *)0xabcdef && cpu_selected && cpu_selected[0] == L'l');
    }
}
int main(void)
{
    reset();
    check(STATUS_SUCCESS, 4, 1, 4, 1);
    reset();
    wine_nx_loader_ready = 0;
    check(STATUS_INVALID_PARAMETER, 0, 0, 0, 0);
    reset();
    teb.WowTebOffset = 0;
    check(STATUS_INVALID_PARAMETER, 0, 0, 0, 0);
    reset();
    fail_load = 2;
    check(STATUS_DLL_NOT_FOUND, 3, 0, 0, 0);
    reset();
    fail_patch = STATUS_NO_MEMORY;
    check(STATUS_NO_MEMORY, 4, 0, 0, 1);
    reset();
    fail_tls = STATUS_NO_MEMORY;
    check(STATUS_NO_MEMORY, 4, 1, 0, 1);
    reset();
    fail_attach = 1;
    check(STATUS_DLL_INIT_FAILED, 4, 1, 2, 1);
    for (int i = 1; i <= 4; i++) {
        reset();
        fail_export = i;
        check(STATUS_PROCEDURE_NOT_FOUND, 4, 1, 4, 1);
    }
    reset();
    {
        HMODULE ntdll = NULL;
        void *init = NULL;
        assert(wine_nx_loader_prepare_wow64(&ntdll, &init, FALSE) == STATUS_SUCCESS);
        assert(cpu_selected && cpu_selected[0] == L'w');
    }
    puts("WOW64 native loader: TLS/attach/export preflight, FEX and failure propagation PASS");
    return 0;
}
'''
fixture = fixture.replace("#include <assert.h>", "#include <assert.h>\n#include <stdint.h>", 1)

cc = os.environ.get("CC") or shutil.which("gcc") or shutil.which("clang")
if not cc:
    raise RuntimeError("host C compiler required (set CC)")
with tempfile.TemporaryDirectory(prefix="nx2-wow64-native-loader-") as temp:
    folder = Path(temp)
    source_file = folder / "loader.c"
    binary = folder / ("loader.exe" if os.name == "nt" else "loader")
    source_file.write_text(fixture)
    subprocess.run([cc, "-std=gnu11", "-fshort-wchar", "-Wall", "-Wextra",
                    "-Werror", str(source_file), "-o", str(binary)], check=True)
    subprocess.run([str(binary)], check=True)
