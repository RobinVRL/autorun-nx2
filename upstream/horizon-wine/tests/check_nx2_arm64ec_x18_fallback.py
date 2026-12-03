#!/usr/bin/env python3
"""Exercise the production NX2 ARM64EC X18 continuation and frame fallback."""
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
source = (root / "dlls/ntdll/unix/signal_arm64.c").read_text()


def extract(signature, section):
    start = section.index(signature)
    opening = section.index("{", start)
    depth = 0
    for index in range(opening, len(section)):
        depth += (section[index] == "{") - (section[index] == "}")
        if depth == 0:
            return section[start:index + 1]
    raise AssertionError(f"Unterminated function: {signature}")


switch_section, unix_section = source.split("#else /* __SWITCH__ */", 1)
continue_fn = extract("NTSTATUS signal_set_full_context( CONTEXT *context )", switch_section)
set_fn = extract("NTSTATUS WINAPI NtSetContextThread( HANDLE handle, const CONTEXT *context )", unix_section)
assert "#ifdef __SWITCH2__" in continue_fn and "#ifdef __SWITCH2__" in set_fn
assert re.search(r"else if \(self && is_arm64ec\(\) && \(flags & CONTEXT_CONTROL\)\)", set_fn)

fixture = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint32_t DWORD;
typedef uint32_t NTSTATUS;
typedef uintptr_t ULONG_PTR;
typedef uintptr_t SIZE_T;
typedef void *HANDLE;
typedef int BOOL;
typedef struct { uintptr_t X[29], Fp, Lr, Sp, Pc; uint32_t Cpsr, Fpcr, Fpsr;
                 unsigned char V[512]; uint32_t ContextFlags; } CONTEXT;
#define X18 X[18]
#define WINAPI
#define FALSE 0
#define CONTEXT_ARM64 0x400000
#define CONTEXT_ARM64_FULL 0x400007
#define CONTEXT_ARM64_X18 (CONTEXT_ARM64 | 0x10)
#define CONTEXT_INTEGER 0x400002
#define CONTEXT_CONTROL 0x400001
#define CONTEXT_FLOATING_POINT 0x400004
#define CONTEXT_DEBUG_REGISTERS 0x400008
#define RESTORE_FLAGS_EMULATION 0x10000000
#define STATUS_SUCCESS 0
#define STATUS_UNSUCCESSFUL 0xc0000001u
#define STATUS_INVALID_PARAMETER 0xc000000du
#define STATUS_INVALID_ADDRESS 0xc0000141u
#define STATUS_PARTIAL_COPY 0x8000000du
#define STATUS_ACCESS_DENIED 0xc0000022u
#define IMAGE_FILE_MACHINE_ARM64 0xaa64
#define FIXME(...) ((void)0)
#define NtCurrentProcess() ((HANDLE)1)
#define GetCurrentThread() ((HANDLE)2)
typedef struct { unsigned char EcCodeBitMap; } PEB;
static PEB peb_value = {1};
static PEB *peb = &peb_value;
static int ec_mode;
static int native_continue_calls, native_write_calls, callback_calls;
static int direct_continue_calls;
static CONTEXT resumed, guest_written, original;
static void *pKiUserEmulationDispatcher = (void *)0x6000;
static void *pRtlUserThreadStart = (void *)0x7000;
struct syscall_frame { uintptr_t x[29], fp, lr, sp, pc;
                       uint32_t cpsr, fpcr, fpsr, restore_flags; unsigned char v[512]; };
struct thread_data { void *teb; };
static struct thread_data thread = { (void *)0x7ffa0000 };
static struct syscall_frame frame;
static struct thread_data *get_thread_data(void) { return &thread; }
static struct syscall_frame *get_syscall_frame(struct thread_data *data)
{ (void)data; return &frame; }
static void *NtCurrentTeb(void) { return thread.teb; }
static int is_arm64ec(void) { return ec_mode; }
static int is_ec_code(uintptr_t address) { return address != 0x5000; }
static int is_emulated_code(uintptr_t address) { return address == 0x5000; }
static void horizon_get_address_space_limits(void **start, void **end)
{ *start = (void *)0x1000; *end = (void *)0x900000; }
static NTSTATUS NtWriteVirtualMemory(HANDLE process, CONTEXT *destination,
                                   const CONTEXT *context, SIZE_T size, SIZE_T *written)
{
    (void)process; (void)destination;
    assert(size == sizeof(*context));
    guest_written = *context;
    *written = size;
    native_write_calls++;
    return STATUS_SUCCESS;
}
static void horizon_trace(const char *format, ...) { (void)format; }
static void horizon_continue_context(const CONTEXT *context)
{ resumed = *context; native_continue_calls++; }
void horizon_enter_pe_loader(const CONTEXT *context)
{ resumed = *context; direct_continue_calls++; }
static NTSTATUS set_thread_context(HANDLE handle, const CONTEXT *context,
                                   BOOL *self, unsigned int machine)
{ (void)handle; (void)context; (void)self; (void)machine; callback_calls++; return STATUS_SUCCESS; }
'''

# Both production functions compile under the NX2 guard in this fixture.
fixture += "\n" + continue_fn + "\n" + set_fn + "\n"
fixture += r'''
static void reset(void)
{
    memset(&frame, 0, sizeof(frame));
    memset(&resumed, 0, sizeof(resumed));
    memset(&guest_written, 0, sizeof(guest_written));
    native_continue_calls = native_write_calls = callback_calls = 0;
    direct_continue_calls = 0;
    original = (CONTEXT){0};
    original.ContextFlags = CONTEXT_ARM64_FULL;
    original.X18 = 0x11111111;
    original.Pc = 0x4000;
    original.Sp = 0x8000;
}
int main(void)
{
    reset(); ec_mode = 1;
    assert(signal_set_full_context(&original) == STATUS_UNSUCCESSFUL);
    assert(native_continue_calls == 1 && resumed.X18 == (uintptr_t)thread.teb);
    assert(resumed.ContextFlags & CONTEXT_ARM64_X18);
    assert(original.X18 == 0x11111111 && original.ContextFlags == CONTEXT_ARM64_FULL);

    reset(); ec_mode = 1; original.Pc = (uintptr_t)pRtlUserThreadStart;
    assert(signal_set_full_context(&original) == STATUS_UNSUCCESSFUL);
    assert(direct_continue_calls == 1 && !native_continue_calls && !native_write_calls);
    assert(resumed.Pc == (uintptr_t)pRtlUserThreadStart && resumed.X18 == (uintptr_t)thread.teb);

    reset(); ec_mode = 1; original.Pc = (uintptr_t)pRtlUserThreadStart; original.Sp++;
    assert(signal_set_full_context(&original) == STATUS_UNSUCCESSFUL);
    assert(!direct_continue_calls && native_continue_calls == 1);

    reset(); ec_mode = 1;
    original.ContextFlags |= CONTEXT_ARM64_X18;
    assert(signal_set_full_context(&original) == STATUS_UNSUCCESSFUL);
    assert(resumed.X18 == 0x11111111 && (resumed.ContextFlags & CONTEXT_ARM64_X18));

    reset(); ec_mode = 1; original.Pc = 0x5000;
    assert(signal_set_full_context(&original) == STATUS_UNSUCCESSFUL);
    assert(native_write_calls == 1 && guest_written.X18 == (uintptr_t)thread.teb);
    assert(guest_written.ContextFlags & CONTEXT_ARM64_X18);
    assert(resumed.Pc == (uintptr_t)pKiUserEmulationDispatcher);
    assert(resumed.X18 == (uintptr_t)thread.teb);

    reset(); ec_mode = 0;
    assert(signal_set_full_context(&original) == STATUS_UNSUCCESSFUL);
    assert(resumed.X18 == 0x11111111 && resumed.ContextFlags == CONTEXT_ARM64_FULL);

    reset(); ec_mode = 1; frame.x[18] = 0x5555;
    assert(NtSetContextThread(GetCurrentThread(), &original) == STATUS_SUCCESS);
    assert(frame.x[18] == (uintptr_t)thread.teb);
    assert(frame.restore_flags & (CONTEXT_ARM64_X18 & ~CONTEXT_ARM64));

    reset(); ec_mode = 1; frame.x[18] = 0x5555;
    original.ContextFlags |= CONTEXT_ARM64_X18;
    assert(NtSetContextThread(GetCurrentThread(), &original) == STATUS_SUCCESS);
    assert(frame.x[18] == original.X18);

    reset(); ec_mode = 0; frame.x[18] = 0x5555;
    assert(NtSetContextThread(GetCurrentThread(), &original) == STATUS_SUCCESS);
    assert(frame.x[18] == 0x5555);

    reset(); ec_mode = 1; frame.x[18] = 0x5555;
    original.ContextFlags = CONTEXT_INTEGER;
    assert(NtSetContextThread(GetCurrentThread(), &original) == STATUS_SUCCESS);
    assert(frame.x[18] == 0x5555);

    puts("NX2 ARM64EC X18: implicit/explicit continuation, guest dispatch, native isolation and frame restore PASS");
    return 0;
}
'''

with tempfile.TemporaryDirectory(prefix="nx2-arm64ec-x18-") as directory:
    file = Path(directory) / "check.c"
    exe = Path(directory) / ("check.exe" if os.name == "nt" else "check")
    file.write_text(fixture)
    cc = os.environ.get("CC") or shutil.which("clang") or shutil.which("gcc")
    if not cc:
        raise RuntimeError("C compiler required")
    subprocess.run([cc, "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror",
                    "-D__SWITCH2__", str(file), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
