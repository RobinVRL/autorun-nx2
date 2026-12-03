#!/usr/bin/env python3
"""Execute production Win32 syscall-stage logger, using native heap flags.

No success or syscall result is replaced. The only purpose is to distinguish
real PE ntdll's first virtual-memory syscall from an exception or lock stall
at the native RtlCreateHeap boundary shown in the physical 2675 logs.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
virtual = (root / "upstream/dlls/ntdll/unix/virtual.c").read_text()
loader = (root / "upstream/dlls/ntdll/loader.c").read_text()
signature = "static void nx2_pe_heap_virtual_probe("
start = virtual.index(signature)
brace = virtual.index("{", start)
depth = 1
end = brace + 1
while depth:
    depth += (virtual[end] == "{") - (virtual[end] == "}")
    end += 1
probe = virtual[start:end]

bootstrap = loader[loader.index("static NTSTATUS wine_nx_patch_ntdll_dispatchers("):
                   loader.index("static WINE_MODREF *wine_nx_build_main_module(")]
enable = "__atomic_store_n( &wine_nx_native_pe_heap_probe, 1, __ATOMIC_RELEASE );"
disable = "__atomic_store_n( &wine_nx_native_pe_heap_probe, 0, __ATOMIC_RELEASE );"
call = "real_heap = (HANDLE)wine_nx_call_pe_bootstrap( real_create_heap,"
assert bootstrap.index(enable) < bootstrap.index(call) < bootstrap.index(disable)
assert virtual.index('nx2_pe_heap_virtual_probe( "enter",') < virtual.index(
    "NTSTATUS status = allocate_virtual_memory( ret, size_ptr, type, protect, 0, limit, 0, 0 );")
assert virtual.index('nx2_pe_heap_virtual_probe( "return",') > virtual.index(
    "NTSTATUS status = allocate_virtual_memory( ret, size_ptr, type, protect, 0, limit, 0, 0 );")

fixture = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef int32_t LONG, NTSTATUS;
typedef size_t SIZE_T;
typedef uint32_t ULONG;
volatile LONG wine_nx_native_pe_heap_probe;
static unsigned logged;
static char last_message[192];
void wine_nx_runtime_trace( const char *message )
{
    ++logged;
    snprintf(last_message, sizeof(last_message), "%s", message);
}
'''
tests = r'''
int main(void)
{
    nx2_pe_heap_virtual_probe("enter", (void *)0x40000, 0x10000, 0x2000, 4, 0);
    assert(!logged);
    __atomic_store_n(&wine_nx_native_pe_heap_probe, 1, __ATOMIC_RELEASE);
    nx2_pe_heap_virtual_probe("enter", (void *)0x40000, 0x10000, 0x2000, 4, 0);
    assert(logged == 1 && strstr(last_message, "syscall=enter"));
    nx2_pe_heap_virtual_probe("return", (void *)0x50000, 0x10000, 0x2000, 4, (NTSTATUS)0xc0000017);
    assert(logged == 2 && strstr(last_message, "syscall=return"));
    assert(strstr(last_message, "status=0xc0000017"));
    __atomic_store_n(&wine_nx_native_pe_heap_probe, 0, __ATOMIC_RELEASE);
    nx2_pe_heap_virtual_probe("enter", NULL, 8, 0x1000, 4, 0);
    assert(logged == 2);
    __atomic_store_n(&wine_nx_native_pe_heap_probe, 1, __ATOMIC_RELEASE);
    for (unsigned i=0; i<100; ++i)
        nx2_pe_heap_virtual_probe("return", NULL, i, 0x1000, 4, 0);
    assert(logged == 32);
    puts("PE native heap VA syscall-stage logging: disabled/enter/return/error/bounded PASS");
}
'''
with tempfile.TemporaryDirectory(prefix="wine-nx-pe-heap-stage-") as directory:
    path = Path(directory)
    (path / "stage.c").write_text(fixture + probe + tests)
    compiler = os.environ.get("WINE_NX_HOST_CC") or shutil.which("gcc") or shutil.which("clang")
    if not compiler:
        raise RuntimeError("host compiler unavailable")
    subprocess.run([compiler, "-std=gnu11", "-Wall", "-Wextra", "-Wno-address",
                    "-fsanitize=address,undefined", str(path / "stage.c"), "-o", str(path / "stage")],
                   check=True)
    subprocess.run([str(path / "stage")], check=True)
