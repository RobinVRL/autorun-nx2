#!/usr/bin/env python3
"""Exercise the production NX2 first-heap backing path with mocked kernel IPC.

The existing check-wine-vm-backend test covers individual mapping adapters.
This extends that compiled source fixture through create_backing_locked and
map_backing_at_locked: backing pool, reservation, RO/local SVC, and rollback.
It cannot establish whether an actual Switch 2 enters the syscall dispatcher.
"""
from pathlib import Path
import os
import runpy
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


# Reuse the production-source mocks, without maintaining divergent mock SVC
# signatures. run_path also runs the independent adapter regression first.
fixture = runpy.run_path(str(root / "nx2/check-wine-vm-backend.py"))["fixture"]
fixture = fixture.split("int main(void)\n{", 1)[0]


def replace(old, new):
    global fixture
    assert fixture.count(old) == 1, old
    fixture = fixture.replace(old, new)


replace('#include <string.h>', '''#include <string.h>
#include <stdlib.h>
#include <sys/types.h>
#ifdef _WIN32
#include <malloc.h>
/* MinGW/UCRT lacks C11 aligned_alloc. Keep the production pool functions,
 * supplying only host-side aligned allocation/free for their page arena. */
static void *host_aligned_arena;
static void *host_aligned_alloc(size_t alignment, size_t size)
{
    void *ptr = _aligned_malloc(size, alignment);
    assert(ptr && !host_aligned_arena);
    return host_aligned_arena = ptr;
}
static void host_pool_free(void *ptr)
{
    if (ptr == host_aligned_arena) { _aligned_free(ptr); host_aligned_arena = NULL; }
    else free(ptr);
}
#define aligned_alloc host_aligned_alloc
#define free host_pool_free
#endif
#include "horizon_pool.h"
#ifdef _WIN32
#undef aligned_alloc
#undef free
#endif''')
replace(
    'struct horizon_backing { void *heap_addr, *code_addr; size_t size; BOOL native_rx; };',
    'typedef struct { int live; } VirtmemReservation;\n'
    'struct horizon_backing { int fd, refs; size_t size; void *heap_addr, *code_addr; '
    'VirtmemReservation *code_reservation; BOOL native_code, native_rx, write_back; '
    'off_t file_offset; };'
)
replace(
    'struct horizon_mapping { struct horizon_backing *backing; };',
    'struct horizon_mapping { struct horizon_backing *backing; void *addr; size_t size; };'
)
replace('size == 4096);\n    mapped = 1;', 'size >= 4096 && !(size % 4096));\n    mapped = 1;')
replace('assert(!mapped && arg2 == 4096);', 'assert(!mapped && arg2 >= 4096 && !(arg2 % 4096));')

fixture += r"""
#define MAP_SHARED 1
static int dup(int fd) { (void)fd; assert(!"anonymous heap has no fd"); return -1; }
static struct horizon_object_pool backing_pool = { .size = sizeof(struct horizon_backing) };
static struct horizon_page_pool backing_pages;
static struct horizon_mapping live_mapping;
static int reservation_count, mapping_count, failed_metadata, destroyed_count;

static VirtmemReservation *reserve_fixed_range_locked(void *addr, size_t size)
{
    VirtmemReservation *token = malloc(sizeof(*token));
    assert(addr && size && token);
    token->live = 1;
    ++reservation_count;
    return token;
}
static void remove_reservation_locked(VirtmemReservation *token)
{
    assert(token && token->live && reservation_count > 0);
    token->live = 0;
    --reservation_count;
    free(token);
}
static int read_fd_at(int fd, void *ptr, size_t size, off_t offset)
{
    (void)fd; (void)ptr; (void)size; (void)offset;
    assert(!"anonymous first-heap mapping must not read a file");
    return -1;
}
static void destroy_backing(struct horizon_backing *backing)
{
    assert(backing && !borrowed && backing->fd == -1);
    if (backing->code_reservation) remove_reservation_locked(backing->code_reservation);
    if (!horizon_pages_free(&backing_pages, backing->heap_addr, backing->size))
        free(backing->heap_addr);
    horizon_object_free(&backing_pool, backing);
    ++destroyed_count;
}
static struct horizon_mapping *alloc_mapping(void *addr, size_t size,
                                             struct horizon_backing *backing,
                                             size_t offset, VirtmemReservation *reservation, int prot)
{
    assert(!offset && !reservation && prot == (PROT_READ | PROT_WRITE));
    if (failed_metadata) return NULL;
    assert(!mapping_count && !backing->refs);
    live_mapping.addr = addr;
    live_mapping.size = size;
    live_mapping.backing = backing;
    backing->refs++;
    return &live_mapping;
}
static void list_add_mapping(struct horizon_mapping *mapping)
{
    assert(mapping == &live_mapping && mapping->backing);
    ++mapping_count;
}
"""

for marker in (
    "static struct horizon_backing *create_backing_locked(",
    "static int map_backing_at_locked(",
):
    fixture += function(marker)

fixture += r"""
static void teardown_success(void *addr, size_t size)
{
    struct horizon_backing *backing = live_mapping.backing;
    assert(mapping_count == 1 && backing && backing->refs == 1);
    assert(backing->code_addr == addr && backing->size == size);
    assert(reservation_count == 1);
    assert(unmap_code_memory_range(addr, backing->heap_addr, size) == 0);
    live_mapping.backing = NULL;
    mapping_count = 0;
    destroy_backing(backing);
    assert(reservation_count == 0 && !borrowed && !mapped);
}

int main(void)
{
    const size_t first_heap = 0x10000;
    void *low_address = (void *)0x400000;
    void *stack_address = (void *)0x20000000;
    int before;

    /* A real first PE32 heap request through RO, with physically isolated
     * pages, a live reservation, and no instruction-execute permission. */
    assert(map_backing_at_locked(low_address, first_heap, PROT_READ | PROT_WRITE,
                                 -1, 0, 0, EINVAL) == 0);
    assert(ro_maps == 1 && !ro_perms && mapped && borrowed && last_perm == Perm_Rw);
    assert(!maps && live_mapping.backing->heap_addr);
    assert(!((uintptr_t)live_mapping.backing->heap_addr % HORIZON_POOL_ARENA));
    teardown_success(low_address, first_heap);
    assert(ro_unmaps == 1);

    /* The same first-heap request in the local SVC stack mapping region. */
    assert(map_backing_at_locked(stack_address, first_heap, PROT_READ | PROT_WRITE,
                                 -1, 0, 0, EINVAL) == 0);
    assert(maps == 1 && !perms && last_perm == Perm_Rw);
    teardown_success(stack_address, first_heap);
    assert(unmaps == 1);

    /* Rejected RO service must neither consume backing nor retain a token. */
    before = destroyed_count;
    map_failure = KernelError_InvalidMemoryState;
    errno = 0;
    assert(map_backing_at_locked(low_address, first_heap, PROT_READ | PROT_WRITE,
                                 -1, 0, 0, EINVAL) == -1);
    assert(errno == EEXIST && !borrowed && !mapped && !reservation_count);
    assert(destroyed_count == before + 1);
    map_failure = 0;

    /* Mapping succeeds but publication of its metadata fails: rollback must
     * return the borrowed source before freeing its backing pages. */
    before = destroyed_count;
    failed_metadata = 1;
    errno = 0;
    assert(map_backing_at_locked(low_address, first_heap, PROT_READ | PROT_WRITE,
                                 -1, 0, 0, EINVAL) == -1);
    assert(errno == ENOMEM && !borrowed && !mapped && !reservation_count);
    assert(destroyed_count == before + 1 && mapping_count == 0);
    assert(ro_unmaps == 2);

    assert(horizon_pages_trim(&backing_pages) == HORIZON_POOL_ARENA);
    puts("PE32 first-heap VM: production backing, 64KiB RO/local map, metadata and rollback PASS");
    return 0;
}
"""

compiler = os.environ.get("CC") or shutil.which("gcc") or shutil.which("clang")
if not compiler:
    raise RuntimeError("Host GCC/Clang is required")

with tempfile.TemporaryDirectory(prefix="nx2-pe32-first-heap-") as directory:
    src = Path(directory) / "first_heap.c"
    exe = Path(directory) / ("first_heap.exe" if os.name == "nt" else "first_heap")
    src.write_text(fixture)
    subprocess.run([compiler, "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                    "-Wno-unused-parameter", "-Wno-unused-function",
                    "-I", str(root / "upstream/dlls/ntdll/unix"),
                    str(src), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
