#!/usr/bin/env python3
"""Host contract test for the NX2 Wine VM SVC adapters.

Compiles the actual functions from horizon.c with a mocked kernel.  This
verifies ownership, rollback and permission choices, not physical NX2 support
for any particular fixed guest address.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
source = (root / "upstream/dlls/ntdll/unix/horizon.c").read_text()


def function(marker):
    start = source.index(marker)
    pos = source.index("{", start) + 1
    depth = 1
    while depth:
        depth += (source[pos] == "{") - (source[pos] == "}")
        pos += 1
    return source[start:pos] + "\n"


fixture = r"""
#define __SWITCH2__ 1
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint32_t u32;
typedef uint64_t u64;
typedef int Result;
typedef int BOOL;
#define TRUE 1
#define FALSE 0
#define PROT_NONE 0
#define PROT_READ 1
#define PROT_WRITE 2
#define PROT_EXEC 4
#define Perm_None 0
#define Perm_R 1
#define Perm_Rw 3
#define Perm_Rx 5
#define Module_Kernel 1
#define KernelError_InvalidMemoryState 7
#define KernelError_ResourceExhausted 8
#define KernelError_OutOfMemory 9
#define InfoType_StackRegionAddress 14
#define InfoType_StackRegionSize 15
#define CUR_PROCESS_HANDLE 0xffff8001u
#define R_FAILED(rc) ((rc) != 0)
#define R_SUCCEEDED(rc) ((rc) == 0)
#define R_MODULE(rc) 1
#define R_DESCRIPTION(rc) (rc)
#define WARN(...) ((void)0)
#define horizon_trace(...) ((void)0)
static void wine_nx_runtime_trace(const char *message) { (void)message; }

static int missing_hint, map_failure, unmap_failure, perm_failure;
static int mapped, borrowed, maps, unmaps, perms, last_perm;
static int ro_maps, ro_unmaps, ro_perms;
static void *mapped_address, *mapped_source;
static size_t mapped_size;
static int releasing_everything;
struct horizon_backing { void *heap_addr, *code_addr; size_t size; BOOL native_rx; };
struct horizon_mapping { struct horizon_backing *backing; };
static struct horizon_mapping *find_overlap_mapping(void *addr, size_t size)
{
    (void)addr; (void)size;
    return NULL;  /* RX ownership is exercised by check-native-image-rx.py. */
}

static int envIsSyscallHinted(int id)
{
    assert(id == 2 || id == 4 || id == 5);
    return id != missing_hint;
}
static Result svcGetInfo(u64 *out, int type, u32 handle, u64 sub)
{
    assert(handle == CUR_PROCESS_HANDLE && sub == 0);
    if (type == InfoType_StackRegionAddress) *out = 0x10000000ULL;
    else if (type == InfoType_StackRegionSize) *out = 0x40000000ULL;
    else assert(0);
    return 0;
}
static Result svcMapMemory(void *dst, void *src, size_t size)
{
    ++maps;
    if (map_failure) return map_failure;
    assert(!mapped && !borrowed && size == 4096);
    mapped = 1;
    mapped_address = dst;
    mapped_source = src;
    mapped_size = size;
    last_perm = Perm_Rw;
    return 0;
}
static Result svcUnmapMemory(void *dst, void *src, size_t size)
{
    ++unmaps;
    if (unmap_failure) return unmap_failure;
    assert(mapped && dst == mapped_address && src == mapped_source && size == mapped_size);
    mapped = 0;
    return 0;
}
static Result svcSetMemoryPermission(void *addr, size_t size, u32 permission)
{
    /* Exercise the RO fallback when the local SVC refuses a low alias. */
    if (addr == (void *)0x400000) return 0xd401;
    ++perms;
    assert(mapped && addr == mapped_address && size == mapped_size);
    assert(permission == Perm_None || permission == Perm_R || permission == Perm_Rw);
    if (perm_failure) return perm_failure;
    last_perm = (int)permission;
    return 0;
}
enum { NX2_RO_UNMAP_JIT_CODE = 65011, NX2_RO_MAP_GUEST_DATA = 65017,
       NX2_RO_UNMAP_GUEST_DATA = 65018,
       NX2_RO_PROTECT_GUEST_DATA = 65019 };
static Result nx2_ro_data_request(u32 command, u64 destination, u64 arg1, u64 arg2)
{
    assert(destination == 0x400000 && arg1);
    if (command == NX2_RO_MAP_GUEST_DATA)
    {
        ++ro_maps;
        if (map_failure) return map_failure;
        assert(!mapped && arg2 == 4096);
        mapped = 1;
        mapped_address = (void *)(uintptr_t)destination;
        mapped_source = (void *)(uintptr_t)arg1;
        mapped_size = arg2;
        last_perm = Perm_Rw;
    }
    else if (command == NX2_RO_UNMAP_GUEST_DATA)
    {
        ++ro_unmaps;
        if (unmap_failure) return unmap_failure;
        assert(mapped && (void *)(uintptr_t)arg1 == mapped_source && arg2 == mapped_size);
        mapped = 0;
    }
    else
    {
        assert(command == NX2_RO_PROTECT_GUEST_DATA);
        ++ro_perms;
        assert(mapped && arg1 == mapped_size);
        assert(arg2 == Perm_None || arg2 == Perm_R || arg2 == Perm_Rw);
        if (perm_failure) return perm_failure;
        last_perm = arg2;
    }
    return 0;
}
static void note_alias_source(void *src, void *dst, size_t size, BOOL add)
{
    assert(src == mapped_source && dst == mapped_address && size == mapped_size);
    borrowed = add;
}
static void describe_memory(void *addr, char *buffer, size_t size)
{
    (void)addr;
    snprintf(buffer, size, "mock");
}
"""

for marker in (
    "static u32 get_horizon_perm(",
    "static int get_effective_horizon_prot(",
    "static BOOL nx2_data_mapping_region(",
    "static int check_code_memory_syscalls(",
    "static int set_code_memory_perm(",
    "static int map_code_memory_range(",
    "static int unmap_code_memory_range(",
    "static BOOL horizon_lazy_faults_available(",
):
    fixture += function(marker)

fixture += r"""
int main(void)
{
    unsigned char source_page[4096];
    void *destination = (void *)0x20000000;

    /* The actual NX2 guest executable bytes are input to FEX/Box64, never
     * executable host ARM64 pages.  The kernel may only see R, RW or None. */
    assert(get_effective_horizon_prot(PROT_EXEC) == PROT_READ);
    assert(get_effective_horizon_prot(PROT_READ | PROT_EXEC) == PROT_READ);
    assert(get_effective_horizon_prot(PROT_WRITE | PROT_EXEC) == (PROT_WRITE | PROT_READ));
    assert(get_effective_horizon_prot(PROT_NONE) == PROT_NONE);
    assert(!horizon_lazy_faults_available());
    assert(nx2_data_mapping_region(destination, 4096));
    assert(!nx2_data_mapping_region((void *)0x400000, 4096));
    assert(!nx2_data_mapping_region((void *)0x4ffff000, 8192));

    missing_hint = 4;
    assert(check_code_memory_syscalls() == -1 && errno == ENOSYS);
    missing_hint = 0;
    assert(check_code_memory_syscalls() == 0);
    errno = 0;
    assert(map_code_memory_range((void *)0x400000, source_page, 4096,
                                 PROT_READ | PROT_EXEC, EINVAL) == 0);
    assert(ro_maps == 1 && ro_perms == 1 && last_perm == Perm_R && borrowed);
    assert(unmap_code_memory_range((void *)0x400000, source_page, 4096) == 0);
    assert(ro_unmaps == 1 && !mapped && !borrowed && !maps);

    /* Normal RW mapping moves source and later returns it. */
    assert(map_code_memory_range(destination, source_page, 4096,
                                 PROT_READ | PROT_WRITE, EEXIST) == 0);
    assert(mapped && borrowed && maps == 1 && !perms && last_perm == Perm_Rw);
    assert(unmap_code_memory_range(destination, source_page, 4096) == 0);
    assert(!mapped && !borrowed && unmaps == 1);

    /* Guest RX is host R, and permission transitions use SVC 0x02. */
    assert(map_code_memory_range(destination, source_page, 4096,
                                 PROT_READ | PROT_EXEC, EEXIST) == 0);
    assert(mapped && borrowed && perms == 1 && last_perm == Perm_R);
    assert(set_code_memory_perm(destination, source_page, 4096,
                                PROT_READ | PROT_WRITE, FALSE) == 0);
    assert(last_perm == Perm_Rw);
    assert(set_code_memory_perm(destination, source_page, 4096,
                                PROT_NONE, FALSE) == 0);
    assert(last_perm == Perm_None);
    assert(unmap_code_memory_range(destination, source_page, 4096) == 0);
    assert(!borrowed && !mapped);

    /* Refuse an unusable mapping without taking ownership. */
    map_failure = KernelError_InvalidMemoryState;
    errno = 0;
    assert(map_code_memory_range(destination, source_page, 4096,
                                 PROT_READ | PROT_WRITE, EINVAL) == -1);
    assert(errno == EEXIST && !mapped && !borrowed);
    map_failure = 0;

    /* Restore the source on a failed read-only permission change. */
    perm_failure = 0x40;
    errno = 0;
    assert(map_code_memory_range(destination, source_page, 4096, PROT_READ, EINVAL) == -1);
    assert(errno == EINVAL && !mapped && !borrowed);

    /* If the rollback itself fails, the backing must stay borrowed. */
    unmap_failure = 0x41;
    assert(map_code_memory_range(destination, source_page, 4096, PROT_READ, EINVAL) == -1);
    assert(mapped && borrowed);
    perm_failure = 0;
    unmap_failure = 0;
    assert(unmap_code_memory_range(destination, source_page, 4096) == 0);
    assert(!mapped && !borrowed);

    /* A failed unmap must leave ownership untouched for a later retry. */
    assert(map_code_memory_range(destination, source_page, 4096,
                                 PROT_READ | PROT_WRITE, EINVAL) == 0);
    unmap_failure = 0x42;
    assert(unmap_code_memory_range(destination, source_page, 4096) == -1);
    assert(mapped && borrowed);
    unmap_failure = 0;
    assert(unmap_code_memory_range(destination, source_page, 4096) == 0);
    assert(!mapped && !borrowed);

    puts("NX2 Wine VM: permission lowering, data moves, ownership and rollback passed");
    return 0;
}
"""

compiler = os.environ.get("CC")
if not compiler:
    compiler = shutil.which("gcc") or shutil.which("clang")
if not compiler and os.name == "nt":
    compiler = str(Path("C:/Program Files/LLVM/bin/clang.exe"))
if not compiler or (os.path.isabs(compiler) and not Path(compiler).is_file()):
    raise RuntimeError("Host GCC/Clang is required for the NX2 VM contract check")

with tempfile.TemporaryDirectory(prefix="nx2-wine-vm-") as directory:
    path = Path(directory)
    test_source = path / "vm.c"
    executable = path / ("vm.exe" if os.name == "nt" else "vm")
    test_source.write_text(fixture)
    subprocess.run(
        [compiler, "-std=gnu11", "-Wall", "-Wextra", "-Werror",
         "-Wno-unused-parameter", "-Wno-unused-function",
         str(test_source), "-o", str(executable)],
        check=True,
    )
    subprocess.run([str(executable)], check=True)
