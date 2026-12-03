#!/usr/bin/env python3
"""Exercise the production PE heap region allocator's full-commit fast path."""
from pathlib import Path
import os
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
source = (root / "dlls/ntdll/heap.c").read_text()
start = source.index("static void *allocate_region( ")
end = source.index("\n}\n", start) + 3
function = source[start:end]

fixture = r'''
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#define __WINE_PE_BUILD 1
#define __aarch64__ 1
typedef size_t SIZE_T;
typedef unsigned long ULONG;
typedef long NTSTATUS;
struct heap { int unused; };
struct peb { unsigned int OSPlatformId; };
struct teb { struct peb *Peb; };
static struct peb peb;
static struct teb teb = { &peb };
static struct teb *NtCurrentTeb(void) { return &teb; }
#define VER_PLATFORM_WIN32_WINDOWS 1
#define HEAP_GROWABLE 2
#define MEM_RESERVE 0x2000
#define MEM_COMMIT 0x1000
#define MEM_RELEASE 0x8000
#define ROUND_SIZE(value, mask) (((value) + (mask)) & ~(mask))
#define WARN(...) ((void)0)
static unsigned int reserve_calls, commit_calls, both_calls, release_calls, fail_both, fail_commit;
static void *region = (void *)(uintptr_t)0x12340000;
static void *NtCurrentProcess(void) { return (void *)(uintptr_t)-1; }
static ULONG get_protection_type(ULONG flags) { (void)flags; return 4; }
static NTSTATUS NtAllocateVirtualMemory(void *process, void **addr, ULONG zero,
                                        SIZE_T *size, ULONG type, ULONG protect)
{
    (void)process; (void)zero; (void)size; (void)protect;
    if (type == (MEM_RESERVE | MEM_COMMIT))
    {
        both_calls++;
        if (fail_both) return -1;
        *addr = region;
    }
    else if (type == MEM_RESERVE) { reserve_calls++; *addr = region; }
    else { assert(type == MEM_COMMIT); commit_calls++; if (fail_commit) return -1; }
    return 0;
}
static NTSTATUS NtFreeVirtualMemory(void *process, void **addr, SIZE_T *size, ULONG type)
{
    (void)process;
    assert(type == MEM_RELEASE && *addr == region && *size == 0);
    release_calls++;
    return 0;
}
'''
checks = r'''
int main(void)
{
    SIZE_T region_size, commit_size;
    region_size = commit_size = 65536;
    assert(allocate_region(NULL, HEAP_GROWABLE, &region_size, &commit_size) == region);
    assert(both_calls == 1 && reserve_calls == 0 && commit_calls == 0 && release_calls == 0);
    fail_both = 1;
    region_size = commit_size = 65536;
    assert(!allocate_region(NULL, HEAP_GROWABLE, &region_size, &commit_size));
    assert(both_calls == 2 && reserve_calls == 0 && release_calls == 0);
    fail_both = 0;
    fail_commit = 1;
    region_size = 131072; commit_size = 65536;
    assert(!allocate_region(NULL, HEAP_GROWABLE, &region_size, &commit_size));
    assert(both_calls == 2 && reserve_calls == 1 && commit_calls == 1 && release_calls == 1);
    fail_commit = 0;
    region_size = 131072; commit_size = 65536;
    assert(allocate_region(NULL, HEAP_GROWABLE, &region_size, &commit_size) == region);
    assert(both_calls == 2 && reserve_calls == 2 && commit_calls == 2 && release_calls == 1);
    puts("PE native heap full-commit and partial-commit fallback passed");
    return 0;
}
'''

with tempfile.TemporaryDirectory(prefix="nx2-pe-heap-full-commit-") as directory:
    c = Path(directory) / "test.c"
    exe = Path(directory) / ("test.exe" if os.name == "nt" else "test")
    c.write_text(fixture + function + checks)
    subprocess.run([os.environ.get("CC", "cc"), "-std=gnu11", "-Wall", "-Wextra",
                    "-Werror", str(c), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
