#!/usr/bin/env python3
"""Exercise the production PE loader's shared native index/lock binding.

Both images link the same LDR_DATA_TABLE_ENTRY nodes. A second index build
rewires their intrusive HashLinks/BaseAddressIndexNode fields and corrupts
the native loader's lookup path. This fixture compiles the actual PE binder
and its redirect macros, and tests native-to-PE insertion and unload.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
loader = (root / 'dlls/ntdll/loader.c').read_text()
spec = (root / 'dlls/ntdll/ntdll.spec').read_text()
start = loader.index('ULONG_PTR CDECL wine_nx_bind_loader_indexes_v2(')
end = loader.index('\n#endif', start)
binder = loader[start:end]
assert '@ cdecl -private wine_nx_bind_loader_indexes_v2(ptr ptr ptr ptr)' in spec
assert '0x4e583249' in binder and 'InitializeListHead' not in binder
assert 'InsertTailList' not in binder and 'rtl_rb_tree_put' not in binder
assert 'wine_nx_shared_hash_table = native_hash;' in binder
assert 'wine_nx_shared_base_index = native_tree;' in binder
assert 'wine_nx_shared_loader_section = native_loader_lock;' in binder
assert 'wine_nx_shared_peb_lock = native_peb_lock;' in binder
patch = loader[loader.index('static NTSTATUS wine_nx_patch_ntdll_dispatchers('):
               loader.index('static WINE_MODREF *wine_nx_build_main_module(')]
assert 'binding != 0x4e583249' in patch
assert 'RtlFindExportedRoutineByName( ntdll->ldr.DllBase, "wine_nx_bind_loader_indexes_v2" )' in patch
assert 'RtlFindExportedRoutineByName( ntdll->ldr.DllBase, "wine_nx_init_loader_indexes" )' not in patch
# A stale offline DLL exports only the old zero-argument function. Detect its
# incompatibility before patching dispatchers, entering PE RtlCreateHeap or
# calling any loader index helper, and refuse to run it under the wrong ABI.
assert patch.index('if (!init_loader_indexes)') < patch.index('*syscall_dispatcher =')
assert patch.index('if (!init_loader_indexes)') < patch.index('real_create_heap =')
assert patch.index('if (!init_loader_indexes)') < patch.index('stage=indexes-call-enter')
assert patch.index('NtTerminateProcess( NtCurrentProcess(), STATUS_INVALID_IMAGE_FORMAT );') < patch.index('*syscall_dispatcher =')
for text in ('(ULONG_PTR)hash_table', '(ULONG_PTR)&base_address_index_tree',
             '(ULONG_PTR)&loader_section', '(ULONG_PTR)&peb_lock'):
    assert text in patch

def excerpt(start_text, end_text):
    return loader[loader.index(start_text):loader.index(end_text, loader.index(start_text))]

hash_decl = excerpt('static LIST_ENTRY hash_table[HASH_MAP_SIZE];',
                    '/* internal representation of loaded modules */')
lock_redirect = excerpt('static RTL_CRITICAL_SECTION *wine_nx_shared_loader_section',
                        'static CRITICAL_SECTION dlldir_section;')
peb_redirect = excerpt('static RTL_CRITICAL_SECTION *wine_nx_shared_peb_lock',
                       'static PEB_LDR_DATA ldr =')
tree_decl = excerpt('static RTL_RB_TREE base_address_index_tree;',
                    'static RTL_BITMAP tls_bitmap;')

fixture = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stddef.h>
typedef uintptr_t ULONG_PTR;
typedef struct LIST_ENTRY { struct LIST_ENTRY *Flink, *Blink; } LIST_ENTRY;
typedef struct RTL_RB_TREE { void *root, *min; } RTL_RB_TREE;
typedef struct RTL_CRITICAL_SECTION { int id; } RTL_CRITICAL_SECTION;
typedef RTL_CRITICAL_SECTION CRITICAL_SECTION;
typedef struct { int ignored; } PEB_LDR_DATA;
typedef struct { int ignored; } RTL_BITMAP;
#define CDECL
#define __WINE_PE_BUILD
#define HASH_MAP_SIZE 32
static void InitializeListHead(LIST_ENTRY *list) { list->Flink=list->Blink=list; }
static void InsertTailList(LIST_ENTRY *head, LIST_ENTRY *node) {
    node->Flink=head; node->Blink=head->Blink;
    head->Blink->Flink=node; head->Blink=node;
}
'''
fixture += hash_decl
fixture += 'static RTL_CRITICAL_SECTION loader_section = {1};\n'
fixture += '#ifdef __WINE_PE_BUILD\n'
fixture += lock_redirect
fixture += 'static RTL_CRITICAL_SECTION peb_lock = {2};\n'
fixture += '#ifdef __WINE_PE_BUILD\n'
fixture += peb_redirect
fixture += tree_decl
fixture += binder
fixture += r'''
int main(void)
{
    LIST_ENTRY native_hash[HASH_MAP_SIZE], first, second;
    RTL_RB_TREE native_tree = {0};
    RTL_CRITICAL_SECTION native_loader = {5}, native_peb = {6};
    for (int i=0;i<HASH_MAP_SIZE;i++) { InitializeListHead(&native_hash[i]); InitializeListHead(&hash_table[i]); }
    InsertTailList(&native_hash[0], &first);
    assert(hash_table[0].Flink == &hash_table[0]);
    assert(!wine_nx_bind_loader_indexes_v2(NULL,&native_tree,&native_loader,&native_peb));
    assert(wine_nx_bind_loader_indexes_v2(native_hash,&native_tree,&native_loader,&native_peb) == 0x4e583249);
    assert(&base_address_index_tree == &native_tree);
    assert(&loader_section == &native_loader && &peb_lock == &native_peb);
    assert(hash_table[0].Flink == &first && first.Flink == &native_hash[0]);
    /* PE-side insertion now touches the native owner's list and tree. */
    InsertTailList(&hash_table[0], &second);
    assert(native_hash[0].Flink == &first && first.Flink == &second);
    assert(second.Blink == &first && second.Flink == &native_hash[0]);
    base_address_index_tree.root = &second;
    assert(native_tree.root == &second);
    /* Unloading from either side retains the other loader's view. */
    first.Blink->Flink=first.Flink;
    first.Flink->Blink=first.Blink;
    assert(native_hash[0].Flink == &second && second.Blink == &native_hash[0]);
    puts("Wine NX2 native/PE indexes: shared hash, RB root, loader/PEB locks, insertion/unload PASS");
}
'''

with tempfile.TemporaryDirectory(prefix='nx2-shared-loader-') as directory:
    path = Path(directory)
    source = path / 'shared_loader.c'
    exe = path / 'shared_loader.exe' if os.name == 'nt' else path / 'shared_loader'
    source.write_text(fixture)
    cc = os.environ.get('CC') or shutil.which('clang') or shutil.which('gcc')
    if not cc:
        clang = Path('C:/Program Files/LLVM/bin/clang.exe')
        if clang.exists():
            cc = str(clang)
    if not cc:
        raise RuntimeError('No C compiler found for native/PE loader bridge test')
    subprocess.run([cc, '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                    str(source), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
