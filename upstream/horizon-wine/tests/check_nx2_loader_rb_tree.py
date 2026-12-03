#!/usr/bin/env python3
"""Run the actual NX2 Wine DLL base-index red/black implementation.

Former NRO shim's RtlRbRemoveNode was a no-op and insert did not rebalance.
Compile the production replacements with ASan/UBSan and exercise mixed
insertion/unload, index lookup, parent/color invariants and minimum pointers.
This tests real tree operations but not Switch execution.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
source = (root / 'source/ntdll_pe_compat.c').read_text()
loader = (root.parent / 'dlls/ntdll/loader.c').read_text()
start = source.index('static RTL_BALANCED_NODE *nx_rtl_node_parent(')
end = source.index('ULONG WINAPI RtlRandom(', start)
implementation = source[start:end]
assert 'void WINAPI RtlRbInsertNodeEx(' in implementation
assert 'void WINAPI RtlRbRemoveNode(' in implementation
assert 'nx_rtl_rotate( tree, parent, right );' in implementation
assert 'if (tree->root) tree->root->Red = 0;' in implementation
assert 'RtlRbRemoveNode( &base_address_index_tree' in loader
assert 'rtl_rb_tree_put( &base_address_index_tree' in loader

fixture = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uintptr_t ULONG_PTR;
typedef unsigned char BOOLEAN, UCHAR;
typedef int BOOL;
#define WINAPI
#define RTL_BALANCED_NODE_RESERVED_PARENT_MASK 3
typedef struct _RTL_BALANCED_NODE {
    union {
        struct _RTL_BALANCED_NODE *Children[2];
        struct { struct _RTL_BALANCED_NODE *Left, *Right; };
    };
    union {
        UCHAR Red : 1;
        UCHAR Balance : 2;
        ULONG_PTR ParentValue;
    };
} RTL_BALANCED_NODE;
typedef struct _RTL_RB_TREE {
    RTL_BALANCED_NODE *root, *min;
} RTL_RB_TREE;
'''
tests = r'''
enum { N = 512, ROUNDS = 24000 };
typedef struct { int key; RTL_BALANCED_NODE link; } node;
static node nodes[N];
static bool present[N];
static RTL_RB_TREE tree;
static uint32_t rand_state = 0x1badf00du;
static int seen;
static uint32_t random_value(void) {
    rand_state ^= rand_state << 13;
    rand_state ^= rand_state >> 17;
    rand_state ^= rand_state << 5;
    return rand_state;
}
static node *owner(RTL_BALANCED_NODE *link) {
    return (node *)((char *)link - offsetof(node, link));
}
static void insert(int key) {
    RTL_BALANCED_NODE *parent = NULL, *it = tree.root;
    BOOLEAN right = 0;
    assert(!present[key]);
    while (it) {
        parent = it;
        right = key > owner(it)->key;
        assert(key != owner(it)->key);
        it = it->Children[right];
    }
    RtlRbInsertNodeEx(&tree, parent, right, &nodes[key].link);
    present[key] = true;
}
static int check_node(RTL_BALANCED_NODE *link, RTL_BALANCED_NODE *parent,
                      int low, int high, int depth, int *height) {
    if (!link) return 1; /* NIL leaves count as black */
    assert(depth < N);
    assert(nx_rtl_node_parent(link) == parent);
    node *obj = owner(link);
    assert(obj->key > low && obj->key < high);
    assert(present[obj->key]);
    assert(!link->Red || ((!link->Left || !link->Left->Red) &&
                          (!link->Right || !link->Right->Red)));
    ++seen;
    if (depth > *height) *height = depth;
    int l = check_node(link->Left, link, low, obj->key, depth + 1, height);
    int r = check_node(link->Right, link, obj->key, high, depth + 1, height);
    assert(l == r);
    return l + !link->Red;
}
static void validate(void) {
    int count = 0, min_key = N, height = 0;
    for (int i=0; i<N; i++) if (present[i]) {
        ++count;
        if (i < min_key) min_key = i;
    }
    seen = 0;
    if (tree.root) assert(!tree.root->Red);
    check_node(tree.root, NULL, -1, N, 0, &height);
    assert(seen == count);
    if (!count) assert(!tree.root && !tree.min);
    else {
        assert(tree.min && owner(tree.min)->key == min_key);
        /* RB invariant bounds worst-case height to 2 * ceil(log2(N+1)). */
        assert(height <= 20);
    }
}
int main(void) {
    for (int i=0; i<N; i++) nodes[i].key = i;
    validate();
    /* Worst-case sorted insertions previously produced a 512-deep list. */
    for (int i=0; i<N; i++) insert(i);
    validate();
    /* Removing a loaded module must make it disappear from index searches. */
    for (int i=0; i<N; i += 2) {
        RtlRbRemoveNode(&tree, &nodes[i].link);
        present[i] = false;
        validate();
    }
    for (int round=0; round<ROUNDS; round++) {
        int key = (int)(random_value() % N);
        if (present[key]) {
            RtlRbRemoveNode(&tree, &nodes[key].link);
            present[key] = false;
        } else insert(key);
        if (!(round % 7)) validate();
    }
    validate();
    for (int i=0; i<N; i++) if (present[i]) {
        RtlRbRemoveNode(&tree, &nodes[i].link);
        present[i] = false;
        validate();
    }
    puts("Wine NX2 DLL index: 512 sorted insertions, 24k mixed operations, unload and red/black invariants PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='wine-nx-rb-tree-') as directory:
    path = Path(directory)
    (path / 'rb.c').write_text(fixture + implementation + tests)
    cc = os.environ.get('CC') or shutil.which('gcc') or shutil.which('clang')
    if not cc:
        raise RuntimeError('host compiler unavailable')
    subprocess.run([cc, '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                    '-fsanitize=address,undefined', str(path / 'rb.c'),
                    '-o', str(path / 'rb')], check=True)
    subprocess.run([str(path / 'rb')], check=True)
