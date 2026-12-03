"""Verify aligned arena ownership after the platform aligned allocator fails."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


root = Path(__file__).resolve().parents[1]
source = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void *owner;
static unsigned int owner_freed;

static void *fail_aligned_alloc(size_t alignment, size_t size)
{
    assert(alignment == 0x200000 && size == 0x200000);
    return NULL;
}

void *record_malloc(size_t size)
{
    assert(size >= 0x3fffff);
    owner = malloc(size);
    return owner;
}

static void record_free(void *ptr)
{
    if (ptr == owner) ++owner_freed;
    free(ptr);
}

#define aligned_alloc fail_aligned_alloc
#define malloc record_malloc
#define free record_free
#include "horizon_pool.h"

int main(void)
{
    struct horizon_page_pool pool = {0};
    const size_t size = 0x60000;
    unsigned char *text = horizon_pages_alloc_dedicated(&pool, size);
    assert(text && owner && !((uintptr_t)text % HORIZON_POOL_ARENA));
    assert((uintptr_t)text >= (uintptr_t)owner);
    assert((uintptr_t)text - (uintptr_t)owner < HORIZON_POOL_ARENA);
    memset(text, 0x5a, size);
    assert(text[size - 1] == 0x5a && horizon_pages_free(&pool, text, size));
    assert(!owner_freed);
    assert(horizon_pages_trim(&pool) == HORIZON_POOL_ARENA);
    assert(owner_freed == 1 && !pool.active_arenas && !pool.arenas);
    puts("Switch 2 aligned arena fallback and ownership passed");
}
'''

cc = os.environ.get("CC") or shutil.which("clang") or shutil.which("gcc")
with tempfile.TemporaryDirectory(prefix="nx2-aligned-arena-") as temp:
    c = Path(temp) / "test.c"
    exe = c.with_suffix(".exe" if os.name == "nt" else ".bin")
    c.write_text(source)
    include = root / "upstream/dlls/ntdll/unix"
    subprocess.run([cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-D__SWITCH2__",
                    "-I", str(include), str(c), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
