#!/usr/bin/env python3
"""Exercise production WOW64 get/set CONTEXT entry guards and delegation."""
from pathlib import Path
import subprocess
import tempfile

source = (Path(__file__).resolve().parents[1] / "upstream/dlls/ntdll/unix/signal_arm64.c").read_text()

def extract(signature):
    start = source.index(signature)
    opening = source.index("{", start)
    depth = 0
    for i in range(opening, len(source)):
        depth += (source[i] == "{") - (source[i] == "}")
        if not depth:
            return source[start:i + 1]
    raise AssertionError(f"unterminated function {signature}")

functions = "\n\n".join(extract(signature) for signature in (
    "NTSTATUS set_thread_wow64_context(", "NTSTATUS get_thread_wow64_context("))

fixture = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
typedef int32_t NTSTATUS;
typedef uint32_t ULONG;
typedef uintptr_t HANDLE;
typedef int BOOL;
typedef struct { unsigned Machine; } WOW64_CPURESERVED;
typedef struct { unsigned ContextFlags; } I386_CONTEXT;
typedef struct { void *TlsSlots[64]; } TEB;
struct thread_data { int value; };
#define TRUE 1
#define FALSE 0
#define WOW64_TLS_CPURESERVED 12
#define IMAGE_FILE_MACHINE_I386 0x14c
#define THREAD_SET_CONTEXT 0x10
#define THREAD_GET_CONTEXT 0x8
#define STATUS_SUCCESS 0
#define STATUS_INFO_LENGTH_MISMATCH ((NTSTATUS)0xc0000004u)
#define STATUS_INVALID_PARAMETER ((NTSTATUS)0xc000000du)
#define STATUS_ACCESS_DENIED ((NTSTATUS)0xc0000022u)

static TEB mock_teb, *current;
static WOW64_CPURESERVED reserved = { IMAGE_FILE_MACHINE_I386 };
static I386_CONTEXT saved;
static struct thread_data thread;
static int probes, transfers;
static NTSTATUS access_status;
static TEB *NtCurrentTeb(void) { ++probes; return current; }
static NTSTATUS check_current_thread_context_access(HANDLE handle, unsigned access)
{
    assert(handle == 0x1234);
    assert(access == THREAD_SET_CONTEXT || access == THREAD_GET_CONTEXT);
    return access_status;
}
static struct thread_data *get_thread_data(void) { return &thread; }
static I386_CONTEXT *get_cpu_area(struct thread_data *td, int machine)
{
    assert(td == &thread && machine == IMAGE_FILE_MACHINE_I386);
    return &saved;
}
static NTSTATUS horizon_transfer_i386_context(WOW64_CPURESERVED *cpu, I386_CONTEXT *area,
                                                I386_CONTEXT *context, BOOL set)
{
    assert(cpu == &reserved && area == &saved && context && (set == 0 || set == 1));
    ++transfers;
    if (set) area->ContextFlags = context->ContextFlags;
    else context->ContextFlags = area->ContextFlags;
    return STATUS_SUCCESS;
}
'''

tests = r'''
int main(void)
{
    I386_CONTEXT input = { 0x13579 }, output = {0};
    assert(set_thread_wow64_context(0x1234, &input, sizeof(input) - 1) == STATUS_INFO_LENGTH_MISMATCH);
    assert(get_thread_wow64_context(0x1234, &output, sizeof(output) - 1) == STATUS_INFO_LENGTH_MISMATCH);
    assert(!probes && !transfers);
    access_status = STATUS_ACCESS_DENIED;
    assert(set_thread_wow64_context(0x1234, &input, sizeof(input)) == STATUS_ACCESS_DENIED);
    assert(get_thread_wow64_context(0x1234, &output, sizeof(output)) == STATUS_ACCESS_DENIED);
    assert(!probes && !transfers);
    access_status = STATUS_SUCCESS;
    assert(set_thread_wow64_context(0x1234, &input, sizeof(input)) == STATUS_INVALID_PARAMETER);
    assert(get_thread_wow64_context(0x1234, &output, sizeof(output)) == STATUS_INVALID_PARAMETER);
    assert(probes == 2 && !transfers);
    current = &mock_teb;
    assert(set_thread_wow64_context(0x1234, &input, sizeof(input)) == STATUS_INVALID_PARAMETER);
    assert(get_thread_wow64_context(0x1234, &output, sizeof(output)) == STATUS_INVALID_PARAMETER);
    assert(!transfers);
    mock_teb.TlsSlots[WOW64_TLS_CPURESERVED] = &reserved;
    assert(set_thread_wow64_context(0x1234, &input, sizeof(input)) == STATUS_SUCCESS);
    assert(get_thread_wow64_context(0x1234, &output, sizeof(output)) == STATUS_SUCCESS);
    assert(transfers == 2 && saved.ContextFlags == input.ContextFlags &&
           output.ContextFlags == input.ContextFlags);
    puts("WOW64 TEB boundary PASS: invalid size, access denial, missing TEB/CPU, and live context transfer");
    return 0;
}
'''

with tempfile.TemporaryDirectory(prefix="nx2-wow64-teb-") as directory:
    source_file = Path(directory) / "test.c"
    executable = Path(directory) / "test"
    source_file.write_text(fixture + functions + tests)
    subprocess.run(["gcc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined",
                    str(source_file), "-o", str(executable)], check=True)
    subprocess.run([str(executable)], check=True)
