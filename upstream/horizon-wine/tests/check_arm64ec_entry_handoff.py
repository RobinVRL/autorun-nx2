#!/usr/bin/env python3
"""Exercise native ARM64EC startup handoff and unexpected-return cleanup."""
from pathlib import Path
import os
import re
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
source = (root / "dlls/ntdll/unix/signal_arm64.c").read_text()
runtime = (root / "horizon-wine/source/runtime.c").read_text()
winnt = (root / "include/winnt.h").read_text()
assert re.search(r"#define\s+CONTEXT_ARM64_X18\s+\(CONTEXT_ARM64\s*\|\s*0x00000010\)", winnt)

signature = "void DECLSPEC_NORETURN wine_nx_start_arm64ec_thread("
start = source.index(signature)
open_brace = source.index("{", start)
depth = 0
for i in range(open_brace, len(source)):
    depth += (source[i] == "{") - (source[i] == "}")
    if not depth:
        function = source[start:i + 1]
        break
else:
    raise AssertionError("ARM64EC handoff function not found")

assert runtime.index("status = runtime_prepare_arm64ec();") < runtime.index(
    "wine_nx_start_arm64ec_thread( (PRTL_THREAD_START_ROUTINE)entry,")
assert function.index("wait_suspend( &initial )") < function.index("horizon_continue_context( &initial )")
assert re.search(r'#ifdef __SWITCH2__\s+wine_nx_watch_native_pe_handoff\( 1 \);.*?'
                 r'horizon_enter_pe_loader\( &initial \);\s+#else\s+'
                 r'horizon_continue_context\( &initial \);', function, re.S)
assert function.index("horizon_continue_context( &initial )") < function.index(
    "NtTerminateThread( GetCurrentThread(), STATUS_UNSUCCESSFUL )")

fixture = r'''
#include <assert.h>
#include <setjmp.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef int BOOL;
typedef int NTSTATUS;
typedef uintptr_t ULONG_PTR;
typedef unsigned int ULONG;
typedef void (*PRTL_THREAD_START_ROUTINE)(void *, void *);
#define TRUE 1
#define FALSE 0
#define STATUS_UNSUCCESSFUL ((NTSTATUS)0xc0000001u)
#define STATUS_INVALID_PARAMETER ((NTSTATUS)0xc000000du)
#define STATUS_INVALID_ADDRESS ((NTSTATUS)0xc0000141u)
#define CONTEXT_ARM64_FULL 0x400007
#define CONTEXT_ARM64_X18 0x400010
#define CONTEXT_EXCEPTION_REPORTING 0x80000000u
#define CONTEXT_EXCEPTION_ACTIVE 0x08000000u
#define DECLSPEC_NORETURN __attribute__((noreturn))
#define X0 X[0]
#define X1 X[1]
#define X18 X[18]
#define GetCurrentThread() ((void *)(uintptr_t)0x100)
typedef struct __attribute__((aligned(16))) {
    ULONG ContextFlags, Cpsr;
    uintptr_t X[31], Sp, Pc;
    unsigned char padding[0x280];
} CONTEXT;
typedef struct { struct { void *StackLimit; void *StackBase; } Tib; } TEB;
static void *pLdrInitializeThunk = (void *)(uintptr_t)0x45670000;
static void *pRtlUserThreadStart = (void *)(uintptr_t)0x56780000;
static jmp_buf jump;
static int bind_calls, wait_calls, resume_calls, termination_calls, abort_calls;
static int handoff_fails, trace_handoff, trace_failure;
static NTSTATUS termination_status, abort_status;
static TEB *active_teb;
static TEB *NtCurrentTeb(void) { return active_teb; }
static CONTEXT continued, suspended;
static void wine_nx_set_active_pe_teb(TEB *teb) { active_teb = teb; ++bind_calls; }
static void wine_nx_runtime_trace(const char *message)
{
    if (strstr(message, "guest handoff")) ++trace_handoff;
    if (strstr(message, "unexpectedly returned")) ++trace_failure;
}
static void wait_suspend(CONTEXT *context)
{
    suspended = *context;
    ++wait_calls;
    context->X0 = 0x99887766;
}
static void horizon_continue_context(const CONTEXT *context)
{
    continued = *context;
    ++resume_calls;
    if (!handoff_fails) longjmp(jump, 1);
}
static NTSTATUS NtTerminateThread(void *thread, NTSTATUS status)
{
    assert(thread == GetCurrentThread());
    termination_status = status;
    ++termination_calls;
    return STATUS_UNSUCCESSFUL;
}
static DECLSPEC_NORETURN void abort_thread(NTSTATUS status)
{
    abort_status = status;
    ++abort_calls;
    longjmp(jump, 2);
}
'''
fixture += "\n" + function + "\n"
fixture += r'''
static void reset(void)
{
    bind_calls = wait_calls = resume_calls = 0;
    termination_calls = abort_calls = trace_handoff = trace_failure = 0;
    handoff_fails = 0;
    active_teb = NULL;
    memset(&continued, 0, sizeof(continued));
    memset(&suspended, 0, sizeof(suspended));
}
int main(void)
{
    _Alignas(16) unsigned char stack[0x1600];
    TEB teb = { .Tib.StackLimit = stack, .Tib.StackBase = stack + sizeof(stack) - 3 };
    uintptr_t top = (uintptr_t)teb.Tib.StackBase & ~(uintptr_t)15;
    reset();
    if (!setjmp(jump)) wine_nx_start_arm64ec_thread(
        (PRTL_THREAD_START_ROUTINE)(uintptr_t)0x11220000,
        (void *)(uintptr_t)0x33440000, FALSE, &teb);
    assert(bind_calls == 1 && wait_calls == 0 && resume_calls == 1);
    assert(termination_calls == 0 && abort_calls == 0 && trace_handoff == 1);
    assert(active_teb == &teb && continued.Pc == (uintptr_t)pLdrInitializeThunk);
    assert(continued.X18 == (uintptr_t)&teb && continued.X0 == continued.Sp);
    assert(continued.Sp == top - sizeof(CONTEXT));

    reset();
    if (!setjmp(jump)) wine_nx_start_arm64ec_thread(
        (PRTL_THREAD_START_ROUTINE)(uintptr_t)0x11220000,
        (void *)(uintptr_t)0x33440000, TRUE, &teb);
    assert(wait_calls == 1 && resume_calls == 1 && trace_handoff == 1);
    assert(suspended.Pc == (uintptr_t)pRtlUserThreadStart);
    assert(suspended.ContextFlags ==
           (CONTEXT_ARM64_FULL | CONTEXT_ARM64_X18 | CONTEXT_EXCEPTION_REPORTING | CONTEXT_EXCEPTION_ACTIVE));
    assert(((CONTEXT *)continued.Sp)->X0 == 0x99887766);

    reset();
    handoff_fails = 1;
    if (!setjmp(jump)) wine_nx_start_arm64ec_thread(
        (PRTL_THREAD_START_ROUTINE)(uintptr_t)0x11220000,
        (void *)(uintptr_t)0x33440000, FALSE, &teb);
    assert(resume_calls == 1 && termination_calls == 1 && abort_calls == 1);
    assert(termination_status == STATUS_UNSUCCESSFUL && abort_status == STATUS_UNSUCCESSFUL);
    assert(trace_failure == 1);
    puts("ARM64EC handoff: initial context, suspended guest context, failed continuation cleanup passed");
    return 0;
}
'''

with tempfile.TemporaryDirectory(prefix="nx2-arm64ec-entry-") as directory:
    folder = Path(directory)
    c = folder / "handoff.c"
    exe = folder / ("handoff.exe" if os.name == "nt" else "handoff")
    c.write_text(fixture)
    subprocess.run([os.environ.get("CC", "cc"), "-std=gnu11", "-Wall", "-Wextra",
                    "-Werror", str(c), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
