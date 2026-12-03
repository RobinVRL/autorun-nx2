#!/usr/bin/env python3
"""Exercise the actual NX2 native PE RX handoff with mocked RO ownership."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
source = (root / "upstream/dlls/ntdll/unix/horizon.c").read_text()
start = source.index("static int publish_native_image_code_locked( void *addr, size_t size )\n{")
brace = source.index("{", start) + 1
depth = 1
while depth:
    depth += (source[brace] == "{") - (source[brace] == "}")
    brace += 1
function = source[start:brace]
prepare_start = source.index("static int prepare_native_image_code_locked( void *addr, size_t size )\n{")
prepare_end = source.index("{", prepare_start) + 1
prepare_depth = 1
while prepare_depth:
    prepare_depth += (source[prepare_end] == "{") - (source[prepare_end] == "}")
    prepare_end += 1
prepare_source = source[prepare_start:prepare_end]
assert (prepare_source.index("memcpy( backing->heap_addr, addr, size );") <
        prepare_source.index("armDCacheFlush( backing->heap_addr, size );") <
        prepare_source.index("map_code_memory_range( addr, backing->heap_addr, size,"))
assert (function.index("armDCacheFlush( backing_addr, backing_size );") <
        function.index("NX2_RO_UNMAP_GUEST_DATA"))
start = source.index("static int protect_code_mapping( struct horizon_mapping *mapping, int prot )")
brace = source.index("{", start) + 1
depth = 1
while depth:
    depth += (source[brace] == "{") - (source[brace] == "}")
    brace += 1
protect_function = source[start:brace]

def extract_function(marker):
    start = source.index(marker)
    brace = source.index("{", start) + 1
    depth = 1
    while depth:
        depth += (source[brace] == "{") - (source[brace] == "}")
        brace += 1
    return source[start:brace]

range_function = extract_function("static int nx2_native_code_range_locked( struct horizon_backing *backing )")
transition_function = extract_function("static int nx2_native_code_protect_locked( struct horizon_backing *backing, int prot )")
piece_function = extract_function("static int nx2_native_protect_piece_locked( struct horizon_mapping *mapping,")
unmap_function = extract_function("static int nx2_unmap_native_backing_locked( struct horizon_backing *backing )")
range_unmap_function = extract_function("static int unmap_range_locked( void *addr, size_t size )")

virtual_source = (root / "upstream/dlls/ntdll/unix/virtual.c").read_text()
map_view_call = virtual_source.index("status = map_image_view( &view, &pe_mapping->image,")
mapping_start = virtual_source.index("if (status) goto done;", map_view_call) + len("if (status) goto done;")
mapping_end = virtual_source.index('#ifdef __SWITCH__\n    horizon_trace( "[VM] map_image_into_view', mapping_start)
relocation_base_selection = virtual_source[mapping_start:mapping_end]

fixture = r'''
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stddef.h>
#include <string.h>
typedef uint64_t u64;
typedef uint32_t u32;
typedef int Result;
typedef int BOOL;
#define TRUE 1
#define FALSE 0
#define __SWITCH2__ 1
#define PROT_NONE 0
#define PROT_READ 1
#define PROT_WRITE 2
#define PROT_EXEC 4
#define Perm_R 1
#define Perm_Rw 3
#define Perm_Rx 5
#define R_FAILED(rc) ((rc) != 0)
#define R_SUCCEEDED(rc) ((rc) == 0)
#define NX2_RO_MAP_JIT_CODE 65010
#define NX2_RO_UNMAP_JIT_CODE 65011
#define NX2_RO_MAP_GUEST_DATA 65017
#define NX2_RO_UNMAP_GUEST_DATA 65018
typedef struct { u64 addr, size; u32 perm; } MemoryInfo;
struct horizon_backing { void *heap_addr, *code_addr; size_t size; unsigned refs; BOOL native_code, native_rx; };
struct horizon_mapping { void *addr; size_t size, source_offset; int prot; struct horizon_backing *backing;
    void *reservation, *section; unsigned char section_state; };
#define SECTION_NONE 0
#define SECTION_ANCHOR 1
#define SECTION_NATIVE 2
#define min(a,b) ((a)<(b)?(a):(b))
#define max(a,b) ((a)>(b)?(a):(b))
static struct horizon_backing backing;
static struct horizon_mapping mapping, second;
static int split, mapping_alive, second_alive;
static int owner, commands, fail_jit, wrong_perm, fail_jit_unmap, fail_data_map;
static int dflushes, iinvalidations, alias_live;
static void armDCacheFlush(void *addr, size_t size)
{ assert(owner == 1 && addr == backing.code_addr && size == backing.size); dflushes++; }
static void armICacheInvalidate(void *addr, size_t size)
{ assert(owner == 2 && addr == backing.code_addr && size == backing.size); iinvalidations++; }
static struct horizon_mapping *find_overlap_mapping(void *addr, size_t size)
{
    (void)size;
    if (mapping_alive && (uintptr_t)addr >= (uintptr_t)mapping.addr &&
        (uintptr_t)addr < (uintptr_t)mapping.addr + mapping.size) return &mapping;
    if (split && second_alive && (uintptr_t)addr >= (uintptr_t)second.addr &&
        (uintptr_t)addr < (uintptr_t)second.addr + second.size) return &second;
    return NULL;
}
static void list_remove_mapping(struct horizon_mapping *part)
{
    if (part == &mapping) { assert(mapping_alive); mapping_alive = 0; }
    else { assert(part == &second && second_alive); second_alive = 0; }
}
static void release_backing(struct horizon_backing *owner)
{ assert(owner == &backing && owner->refs); owner->refs--; }
static void free_mapping(struct horizon_mapping *part)
{ assert(part == &mapping || part == &second); }
static int change_section_range(struct horizon_mapping *m, char *start, size_t size, int state, int prot)
{ (void)m;(void)start;(void)size;(void)state;(void)prot;assert(0);return -1; }
static int split_reservation_mapping(struct horizon_mapping *m, char *start, size_t size)
{ (void)m;(void)start;(void)size;assert(0);return -1; }
static int split_backing_mapping(struct horizon_mapping *m, char *start, size_t size)
{ (void)m;(void)start;(void)size;assert(0);return -1; }
static Result nx2_ro_data_request(u32 cmd, u64 dst, u64 src, u64 size)
{
    assert(dst == (u64)(uintptr_t)backing.code_addr);
    assert(src == (u64)(uintptr_t)backing.heap_addr && size == backing.size);
    commands++;
    if (cmd == NX2_RO_UNMAP_GUEST_DATA) { assert(owner == 1); owner = 0; return 0; }
    if (cmd == NX2_RO_MAP_JIT_CODE) { assert(owner == 0); if (fail_jit) return 9; owner = 2; return 0; }
    if (cmd == NX2_RO_UNMAP_JIT_CODE) { assert(owner == 2); if (fail_jit_unmap) return 8; owner = 0; return 0; }
    assert(0); return 7;
}
static Result svcQueryMemory(MemoryInfo *info, u32 *page, u64 addr)
{
    (void)page; assert(owner == 2);
    *info = (MemoryInfo){addr, backing.size, wrong_perm ? 1 : Perm_Rx};
    return 0;
}
static int map_code_memory_range(void *addr, void *source, size_t size, int prot, int error)
{
    (void)prot; (void)error;
    assert(addr == backing.code_addr && source == backing.heap_addr && size == backing.size && owner == 0);
    if (fail_data_map) return -1;
    owner = alias_live = 1;
    return 0;
}
static int unmap_code_memory_range(void *addr, void *source, size_t size)
{
    assert(addr == backing.code_addr && source == backing.heap_addr && size == backing.size && owner);
    owner = alias_live = 0;
    backing.native_rx = FALSE;
    return 0;
}
static void note_alias_source(void *source, void *addr, size_t size, BOOL mapped)
{
    assert(source == backing.heap_addr && addr == backing.code_addr && size == backing.size);
    alias_live = mapped;
}
static int get_effective_horizon_prot(int prot)
{
    return prot & PROT_EXEC ? (prot & ~PROT_EXEC) | PROT_READ : prot;
}
static int set_perm_fail;
static int set_code_memory_perm(void *addr, void *source, size_t size, int prot, BOOL accessible)
{
    (void)addr; (void)source; (void)size; (void)prot; (void)accessible;
    return set_perm_fail ? -1 : 0;
}
#define wine_nx_runtime_trace(...) ((void)0)
#define horizon_trace(...) ((void)0)
#define WARN(...) ((void)0)
'''

test = r'''
static void reset(void)
{
    backing = (struct horizon_backing){(void *)0x200000000ULL, (void *)0x10000000, 0x2000, 1, 0, 0};
    mapping = (struct horizon_mapping){.addr = (void *)0x10000000, .size = 0x2000,
                                       .source_offset = 0, .prot = PROT_READ,
                                       .backing = &backing};
    second = (struct horizon_mapping){0};
    split = 0;
    mapping_alive = 1;
    second_alive = 0;
    owner = alias_live = 1;
    commands = fail_jit = wrong_perm = fail_jit_unmap = fail_data_map = dflushes = iinvalidations = set_perm_fail = 0;
}
int main(void)
{
    test_initial_relocation_base();
    reset();
    assert(!publish_native_image_code_locked(mapping.addr, mapping.size));
    assert(owner == 2 && backing.native_code && backing.native_rx && commands == 2);
    assert(dflushes == 1 && iinvalidations == 1);
    // Publishing an already RX backing is idempotent; no new ownership SVC.
    assert(!publish_native_image_code_locked(mapping.addr, mapping.size) && owner == 2 && commands == 2);
    assert(!protect_code_mapping(&mapping, PROT_READ | PROT_WRITE));
    assert(owner == 1 && backing.native_code && !backing.native_rx);
    assert(!protect_code_mapping(&mapping, PROT_READ | PROT_EXEC));
    assert(owner == 2 && backing.native_code && backing.native_rx);
    assert(dflushes == 2 && iinvalidations == 2);
    assert(protect_code_mapping(&mapping, PROT_READ | PROT_WRITE | PROT_EXEC) == -1 && owner == 2);
    reset();
    assert(!publish_native_image_code_locked(mapping.addr, mapping.size));
    fail_data_map = 1;
    assert(protect_code_mapping(&mapping, PROT_READ | PROT_WRITE) == -1);
    assert(owner == 2 && alias_live && backing.native_rx);
    reset(); fail_jit = 1;
    assert(publish_native_image_code_locked(mapping.addr, mapping.size) == -1);
    assert(owner == 1 && !backing.native_rx && commands == 2);
    reset(); wrong_perm = 1;
    assert(publish_native_image_code_locked(mapping.addr, mapping.size) == -1);
    assert(owner == 1 && !backing.native_rx && commands == 3);
    reset(); wrong_perm = fail_jit_unmap = 1;
    assert(publish_native_image_code_locked(mapping.addr, mapping.size) == -1);
    assert(owner == 2 && backing.native_rx && backing.native_code && commands == 3);
    // An executable section must never borrow a larger backing containing
    // adjacent writable data; RO's JIT command would turn it all RX.
    reset(); backing.size = 0x3000;
    assert(publish_native_image_code_locked(mapping.addr, mapping.size) == -1);
    assert(owner == 1 && commands == 0);
    // Full-range native transition must use original RO alias ownership even
    // when the requested page is only one part of a split metadata record.
    reset();
    assert(!publish_native_image_code_locked(mapping.addr, mapping.size));
    assert(!nx2_native_code_protect_locked(&backing, PROT_READ | PROT_WRITE));
    assert(owner == 1 && !backing.native_rx && mapping.prot == (PROT_READ | PROT_WRITE));
    assert(!nx2_native_code_protect_locked(&backing, PROT_READ | PROT_EXEC));
    assert(owner == 2 && backing.native_rx && mapping.prot == PROT_READ);
    // A rejected executable-write request must never issue a JIT or data SVC.
    int before = commands;
    assert(nx2_native_code_protect_locked(&backing, PROT_READ | PROT_WRITE | PROT_EXEC) == -1);
    assert(commands == before && backing.native_rx && owner == 2);
    // On failed RW map the old RX JIT owner must be restored, not recycled.
    fail_data_map = 1;
    before = commands;
    assert(nx2_native_code_protect_locked(&backing, PROT_READ | PROT_WRITE) == -1);
    assert(owner == 2 && backing.native_rx && alias_live && commands == before + 1);
    reset();
    assert(!publish_native_image_code_locked(mapping.addr, mapping.size));
    fail_jit = 1;
    fail_data_map = 1;
    assert(nx2_native_code_protect_locked(&backing, PROT_READ | PROT_WRITE) == -1);
    assert(owner == 0 && !backing.native_rx && !alias_live);
    // A split metadata view still belongs to one full physical alias. A
    // partial NtProtect RW must fail without changing ownership; RX is a no-op.
    reset();
    assert(!publish_native_image_code_locked(mapping.addr, mapping.size));
    mapping.size = 0x1000;
    second = (struct horizon_mapping){.addr = (void *)0x10001000, .size = 0x1000,
                                      .source_offset = 0x1000, .prot = PROT_READ,
                                      .backing = &backing};
    split = 1;
    second_alive = 1;
    backing.refs = 2;
    char *next = NULL;
    before = commands;
    assert(nx2_native_protect_piece_locked(&mapping, (char *)mapping.addr, (char *)mapping.addr + 0x1000,
                                           PROT_READ | PROT_WRITE, &next) == -1);
    assert(commands == before && owner == 2 && backing.native_rx);
    assert(!nx2_native_protect_piece_locked(&mapping, (char *)mapping.addr,
                                            (char *)mapping.addr + 0x1000,
                                            PROT_READ | PROT_EXEC, &next));
    assert(next == (char *)second.addr && commands == before);
    // A FULL request must not call unmap on the first 4K piece. It must
    // transition 8K at once and update both pieces' effective permissions.
    assert(!nx2_native_protect_piece_locked(&mapping, (char *)mapping.addr,
                                            (char *)mapping.addr + 0x2000,
                                            PROT_READ | PROT_WRITE, &next));
    assert(next == (char *)mapping.addr + 0x2000 && owner == 1 && !backing.native_rx);
    assert(mapping.prot == (PROT_READ | PROT_WRITE) && second.prot == mapping.prot);
    assert(!nx2_native_protect_piece_locked(&mapping, (char *)mapping.addr,
                                            (char *)mapping.addr + 0x2000,
                                            PROT_READ | PROT_EXEC, &next));
    assert(owner == 2 && backing.native_rx && mapping.prot == PROT_READ && second.prot == PROT_READ);
    // Fragmented native ownership must be unmapped as ONE RO JIT allocation;
    // deleting only the first mapping node cannot release the physical owner.
    before = commands;
    second_alive = 0;
    assert(nx2_unmap_native_backing_locked(&backing) == -1);
    assert(owner == 2 && backing.native_rx && commands == before);
    second_alive = 1;
    assert(unmap_range_locked(second.addr, second.size) == -1 && errno == ENOTSUP);
    assert(mapping_alive && second_alive && owner == 2 && commands == before);
    assert(!unmap_range_locked(mapping.addr, 0x2000));
    assert(owner == 0 && !backing.native_rx && !alias_live);
    assert(backing.refs == 0 && !mapping_alive && !second_alive);
    puts("NX2 native RX: exact handoff, RX-RW-RX cycle, rollback and mixed-backing exclusion passed");
}
'''

relocation_test = r'''
#define __SWITCH__ 1
#define IMAGE_FLAGS_ImageDynamicallyRelocated 1
#define wine_server_client_ptr(p) ((uintptr_t)(p))

static uintptr_t initial_relocation_base( uintptr_t preferred, uintptr_t hint,
                                          uintptr_t mapped, unsigned int flags )
{
    struct { struct { uintptr_t base, map_addr; unsigned int image_flags; } image; }
        mapping = {{preferred, hint, flags}}, *pe_mapping = &mapping;
    struct { void *base; } file_view = {(void *)mapped}, *view = &file_view;
''' + relocation_base_selection + r'''
    return pe_mapping->image.map_addr;
}

static void test_initial_relocation_base(void)
{
    const uintptr_t preferred = UINT64_C(0x180000000), mapped = UINT64_C(0xffe30000);
    const uintptr_t high_hint = UINT64_C(0x6fffffe30000), occupied_hint = UINT64_C(0x75000000);
    const unsigned int dynamic = IMAGE_FLAGS_ImageDynamicallyRelocated;

    /* The header base must match the mapping before native text becomes RX. */
    assert(initial_relocation_base(preferred, high_hint, mapped, dynamic) == mapped);
    assert(initial_relocation_base(preferred, occupied_hint, mapped, dynamic) == mapped);
    assert(initial_relocation_base(preferred, 0, mapped, dynamic) == mapped);
    assert(initial_relocation_base(preferred, mapped, mapped, dynamic) == mapped);
    assert(initial_relocation_base(mapped, 0, mapped, dynamic) == mapped);
    assert(initial_relocation_base(preferred, 0, mapped, 0) == 0);
}
'''

compiler = os.environ.get("CC") or shutil.which("gcc") or shutil.which("clang")
if not compiler:
    raise RuntimeError("host C compiler required")
with tempfile.TemporaryDirectory(prefix="nx2-native-rx-") as directory:
    path = Path(directory)
    c = path / "test.c"
    exe = path / ("test.exe" if os.name == "nt" else "test")
    c.write_text(fixture + range_function +
                 'static int publish_native_image_code_locked( void *addr, size_t size );\n' +
                 transition_function + function + piece_function + unmap_function +
                 range_unmap_function +
                 protect_function + relocation_test + test)
    subprocess.run([compiler, "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-pthread",
                    str(c), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
