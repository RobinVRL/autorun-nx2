"""Exercise Switch 2 VirtualAlloc bounds with a mocked Horizon stack region."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


root = Path(__file__).resolve().parents[1]
source = (root / "upstream/dlls/ntdll/unix/virtual.c").read_text()
start = source.index("static NTSTATUS allocate_virtual_memory(")
end = source.index("/* Round parameters to a page boundary */", start)
bounds = source[start:end].split("#ifdef __SWITCH2__", 1)[1].split("#endif", 1)[0]

fixture = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
typedef uintptr_t ULONG_PTR;
typedef unsigned int ULONG;
#define limit_4g ((ULONG_PTR)0x100000000ULL)
#define PAGE_READWRITE 4u
#define PAGE_EXECUTE_READWRITE 0x40u
#define MEM_RESERVE 0x2000u
#define MEM_TOP_DOWN 0x100000u
#define STATUS_NO_MEMORY 0xc0000017u
#define min(a,b) ((a) < (b) ? (a) : (b))
#define max(a,b) ((a) > (b) ? (a) : (b))
static int arm64ec = 1, stack_available = 1;
static ULONG_PTR stack_low = 0x800000000ULL, stack_high = 0x880000000ULL;
int is_arm64ec(void) { return arm64ec; }
int horizon_get_stack_region(void **start, void **end)
{
    *start = (void *)stack_low;
    *end = (void *)stack_high;
    return stack_available;
}
static unsigned int check(void **ret, ULONG type, ULONG protect,
                          ULONG_PTR limit_low, ULONG_PTR limit_high,
                          ULONG_PTR expected_low, ULONG_PTR expected_high)
{
    (void)ret; (void)type; (void)protect;
''' + bounds + r'''
    assert(limit_low == expected_low && limit_high == expected_high);
    return 0;
}
int main(void)
{
    void *base = NULL;
    assert(!check(&base, MEM_RESERVE | MEM_TOP_DOWN, PAGE_READWRITE, limit_4g, 0,
                  stack_low, stack_high - 1));
    assert(!check(&base, MEM_RESERVE, PAGE_READWRITE, stack_low + 0x10000, stack_high - 0x10001,
                  stack_low + 0x10000, stack_high - 0x10001));
    assert(!check(&base, MEM_RESERVE, PAGE_READWRITE, 0, 0, 0, limit_4g - 1));
    assert(check(&base, MEM_RESERVE, PAGE_READWRITE, stack_high, 0, 0, 0) == STATUS_NO_MEMORY);
    assert(!check(&base, MEM_RESERVE, PAGE_EXECUTE_READWRITE, limit_4g, 0, limit_4g, limit_4g - 1));
    base = (void *)stack_low;
    assert(!check(&base, MEM_RESERVE, PAGE_READWRITE, limit_4g, 0, limit_4g, limit_4g - 1));
    base = NULL;
    arm64ec = 0;
    assert(!check(&base, MEM_RESERVE, PAGE_READWRITE, limit_4g, 0, limit_4g, limit_4g - 1));
    arm64ec = 1;
    stack_available = 0;
    assert(check(&base, MEM_RESERVE, PAGE_READWRITE, limit_4g, 0, 0, 0) == STATUS_NO_MEMORY);
    puts("Switch 2 ARM64EC high allocation bounds passed");
}
'''

cc = os.environ.get("CC") or shutil.which("clang") or shutil.which("gcc")
with tempfile.TemporaryDirectory(prefix="nx2-fex-vm-") as temp:
    c = Path(temp) / "test.c"
    exe = c.with_suffix(".exe" if os.name == "nt" else ".bin")
    c.write_text(fixture)
    subprocess.run([cc, "-std=c11", "-Wall", "-Wextra", "-Werror", str(c), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
