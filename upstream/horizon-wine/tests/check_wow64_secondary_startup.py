#!/usr/bin/env python3
"""Run real extracted NX2 WOW64 secondary-thread startup with mocked Wine server state."""
from pathlib import Path
import os
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
runtime = (root / "horizon-wine/source/runtime.c").read_text()
signal = (root / "dlls/ntdll/unix/signal_arm64.c").read_text()


def extract(source, signature):
    start = source.index(signature)
    begin = source.index("{", start)
    level = 0
    for pos in range(begin, len(source)):
        level += (source[pos] == "{") - (source[pos] == "}")
        if not level:
            return source[start:pos + 1] + "\n"
    raise AssertionError(f"unterminated function: {signature}")


init = extract(runtime, "static NTSTATUS runtime_init_x86_context(")
start = extract(runtime, "static NTSTATUS runtime_start_x86_thread(")
wow = extract(signal, "void *get_wow_context( CONTEXT *context )")
thread = extract(signal, "void DECLSPEC_NORETURN signal_start_thread(")
assert "NtTerminateThread( GetCurrentThread(), status )" in thread
assert "abort_thread( status )" in thread
assert "wine_nx_set_active_pe_teb( teb )" in thread
assert "for (;;) sleep( 3600 )" not in thread.split("if (get_wow_teb( teb ))", 1)[1].split("(void)suspend;", 1)[0]
assert start.index("runtime_init_x86_context(") < start.index("wait_suspend(") < start.index("call_pe_entry_point(")

fixture = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdarg.h>
typedef int NTSTATUS;
typedef int BOOL;
typedef uintptr_t ULONG_PTR;
typedef unsigned int ULONG;
typedef unsigned int DWORD;
typedef unsigned int USHORT;
typedef uint8_t BYTE;
typedef void (*PRTL_THREAD_START_ROUTINE)(void *, void *);
#define TRUE 1
#define FALSE 0
#define STATUS_SUCCESS 0
#define STATUS_UNSUCCESSFUL ((NTSTATUS)0xc0000001u)
#define STATUS_NOT_SUPPORTED ((NTSTATUS)0xc00000bbu)
#define STATUS_INVALID_PARAMETER ((NTSTATUS)0xc000000du)
#define IMAGE_FILE_MACHINE_I386 0x14c
#define IMAGE_FILE_MACHINE_ARM64 0xaa64
#define CONTEXT_I386_ALL 0x1003f
#define CONTEXT_ARM64_FULL 0x400007
#define CONTEXT_ARM64_X18 0x400010
#define CONTEXT_EXCEPTION_REPORTING 0x80000000u
#define CONTEXT_EXCEPTION_ACTIVE 0x08000000u
#define PtrToUlong(p) ((ULONG)(uintptr_t)(p))
typedef struct { DWORD ControlWord, TagWord; } I386_FLOATING_SAVE_AREA;
typedef struct { DWORD ControlWord, MxCsr; } XMM_SAVE_AREA32;
typedef struct {
    DWORD ContextFlags, Eax, Ebx, Esp, Eip;
    DWORD SegCs, SegDs, SegEs, SegGs, SegSs, SegFs, EFlags;
    I386_FLOATING_SAVE_AREA FloatSave;
    BYTE ExtendedRegisters[512];
} I386_CONTEXT;
typedef struct {
    DWORD ContextFlags;
    ULONG_PTR X18, Sp, Pc;
} CONTEXT;
typedef struct { struct { ULONG_PTR StackBase; } Tib; } TEB;
typedef struct { struct { ULONG_PTR StackBase; } Tib; } TEB32;
typedef struct { ULONG_PTR pRtlUserThreadStart; } INIT_BLOCK;
typedef struct { USHORT Machine; } IMAGE_INFO;
static IMAGE_INFO main_image_info;
static INIT_BLOCK init_block, *pLdrSystemDllInitBlock = &init_block;
static I386_CONTEXT guest_context;
static TEB teb;
static TEB32 teb32;
static int have_cpu, have_wow, wait_count, entry_count, last_suspend;
static CONTEXT suspend_native;
static void *runtime_wow64_initialize = (void *)(uintptr_t)0x123456;
static void *get_wow_context(CONTEXT *context);
static void *get_thread_data(void) { return (void *)&guest_context; }
static TEB *NtCurrentTeb(void) { return &teb; }
static TEB32 *get_wow_teb(TEB *t) { return have_wow && t == &teb ? &teb32 : NULL; }
static void *get_cpu_area(void *data, USHORT machine)
{
    return have_cpu && data == &guest_context && machine == IMAGE_FILE_MACHINE_I386
           ? &guest_context : NULL;
}
static void log_line(const char *fmt, ...) { (void)fmt; }
static void wait_suspend(CONTEXT *context)
{
    assert(get_wow_context(context) == &guest_context);
    assert(guest_context.Eip == (DWORD)init_block.pRtlUserThreadStart);
    suspend_native = *context;
    ++wait_count;
    guest_context.Eip = 0x456789ab;
    guest_context.Eax = 0x89abcdef;
    last_suspend = 1;
}
static int call_pe_entry_point(void *entry)
{
    assert(entry == runtime_wow64_initialize);
    assert(!last_suspend || (guest_context.Eip == 0x456789ab && guest_context.Eax == 0x89abcdef));
    ++entry_count;
    return 0;
}
'''

fixture += init + wow + start
fixture += r'''
static void reset(void)
{
    memset(&guest_context, 0, sizeof(guest_context));
    memset(&suspend_native, 0, sizeof(suspend_native));
    main_image_info.Machine = IMAGE_FILE_MACHINE_I386;
    init_block.pRtlUserThreadStart = 0x10203040;
    teb.Tib.StackBase = 0x71008000;
    teb32.Tib.StackBase = 0x71000000;
    have_cpu = have_wow = 1;
    wait_count = entry_count = last_suspend = 0;
    runtime_wow64_initialize = (void *)(uintptr_t)0x123456;
}
int main(void)
{
    CONTEXT dummy = {0};
    reset();
    assert(runtime_start_x86_thread((PRTL_THREAD_START_ROUTINE)(uintptr_t)0x11223344,
                                    (void *)(uintptr_t)0x77889900, FALSE, &teb) == STATUS_UNSUCCESSFUL);
    assert(entry_count == 1 && wait_count == 0);
    assert(guest_context.Eax == 0x11223344 && guest_context.Ebx == 0x77889900);
    assert(guest_context.Eip == init_block.pRtlUserThreadStart);
    assert(guest_context.Esp == 0x71000000 - 16 && guest_context.SegFs == 0x53);

    reset();
    assert(runtime_start_x86_thread((PRTL_THREAD_START_ROUTINE)(uintptr_t)0x11223344,
                                    (void *)(uintptr_t)0x77889900, TRUE, &teb) == STATUS_UNSUCCESSFUL);
    assert(wait_count == 1 && entry_count == 1);
    assert(suspend_native.Sp == teb.Tib.StackBase &&
           suspend_native.X18 == (ULONG_PTR)&teb &&
           suspend_native.Pc == (ULONG_PTR)runtime_wow64_initialize);
    assert(suspend_native.ContextFlags ==
           (CONTEXT_ARM64_FULL | CONTEXT_ARM64_X18 |
            CONTEXT_EXCEPTION_REPORTING | CONTEXT_EXCEPTION_ACTIVE));
    assert(guest_context.Eip == 0x456789ab && guest_context.Eax == 0x89abcdef);

    reset();
    have_cpu = 0;
    assert(runtime_start_x86_thread((PRTL_THREAD_START_ROUTINE)(uintptr_t)0x11223344,
                                    (void *)(uintptr_t)0x77889900, TRUE, &teb) == STATUS_INVALID_PARAMETER);
    assert(wait_count == 0 && entry_count == 0);

    reset();
    runtime_wow64_initialize = NULL;
    assert(runtime_start_x86_thread((PRTL_THREAD_START_ROUTINE)(uintptr_t)0x11223344,
                                    (void *)(uintptr_t)0x77889900, FALSE, &teb) == STATUS_NOT_SUPPORTED);
    assert(entry_count == 0);

    reset();
    main_image_info.Machine = IMAGE_FILE_MACHINE_ARM64;
    assert(get_wow_context(&dummy) == NULL);
    main_image_info.Machine = IMAGE_FILE_MACHINE_I386;
    have_wow = 0;
    assert(get_wow_context(&dummy) == NULL);
    have_wow = 1;
    assert(get_wow_context(&dummy) == &guest_context);
    puts("WOW64 secondary startup: direct/suspended/resumed context, failures and thread cleanup assertions passed");
    return 0;
}
'''

with tempfile.TemporaryDirectory(prefix="nx2-wow64-thread-") as directory:
    path = Path(directory)
    c = path / "wow64_thread.c"
    exe = path / ("wow64_thread.exe" if os.name == "nt" else "wow64_thread")
    c.write_text(fixture)
    compiler = os.environ.get("CC", "cc")
    subprocess.run([compiler, "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                    str(c), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
