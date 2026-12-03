#!/usr/bin/env python3
"""Execute Wine's production PE relocation protection/error-unwind routine.

An ARM64 ntdll syscall stub contains an absolute dispatcher-slot pointer.
Silently ignoring a failed section unprotect can leave that DIR64 pointer
unrelocated and break the first native RtlCreateHeap syscall before Unix entry.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
source = (root / "dlls/ntdll/loader.c").read_text()
start = source.index("static NTSTATUS perform_relocations(")
end = source.index("\n/*************************************************************************", start)
function = source[start:end]

assert function.index("goto restore_sections;") < function.index("LdrProcessRelocationBlock(")
assert function.count("goto restore_sections;") == 3
assert "if (!size) continue;" in function
assert "if (!status && restore_status) status = restore_status;" in function

cc = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc")
if not cc:
    raise SystemExit("A native C compiler is required for this executable regression")

fixture = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint32_t ULONG;
typedef uint32_t NTSTATUS;
typedef uint16_t USHORT;
typedef uintptr_t SIZE_T;
typedef intptr_t INT_PTR;

enum { PAGE_READWRITE = 4, PAGE_READONLY = 2, PAGE_EXECUTE_READ = 0x20,
       IMAGE_FILE_DLL = 0x2000, IMAGE_FILE_RELOCS_STRIPPED = 1,
       IMAGE_DIRECTORY_ENTRY_BASERELOC = 5,
       STATUS_SUCCESS = 0, STATUS_ACCESS_DENIED = 0xc0000022u,
       STATUS_INVALID_IMAGE_FORMAT = 0xc000007bu,
       STATUS_CONFLICTING_ADDRESSES = 0xc0000018u,
       STATUS_ACCESS_VIOLATION = 0xc0000005u, STATUS_NO_MEMORY = 0xc0000017u };

typedef struct { ULONG VirtualAddress, Size; } IMAGE_DATA_DIRECTORY;
typedef struct { ULONG NumberOfSections, Characteristics; } IMAGE_FILE_HEADER;
typedef struct { uintptr_t ImageBase; ULONG SectionAlignment;
                 IMAGE_DATA_DIRECTORY DataDirectory[16]; } IMAGE_OPTIONAL_HEADER;
typedef struct { IMAGE_FILE_HEADER FileHeader;
                 IMAGE_OPTIONAL_HEADER OptionalHeader; } IMAGE_NT_HEADERS;
typedef struct { ULONG VirtualAddress, SizeOfRawData; } IMAGE_SECTION_HEADER;
typedef struct { ULONG VirtualAddress, SizeOfBlock; } IMAGE_BASE_RELOCATION;

static IMAGE_SECTION_HEADER sections[3];
static char *image;
static ULONG page_size = 4096;
static int fail_acquire, fail_restore, fail_relocation;
static unsigned int acquire_calls, restore_calls, relocation_calls;
static ULONG restored[3];

#define WARN(...) ((void)0)
#define TRACE(...) ((void)0)
#define NtCurrentProcess() ((void *)-1)
#define GetProcessHeap() ((void *)1)
#define RtlAllocateHeap(heap, flags, size) calloc(1, size)
#define RtlFreeHeap(heap, flags, pointer) free(pointer)
#define IMAGE_FIRST_SECTION(nt) (sections)
#define get_rva(module, rva) ((void *)((char *)(module) + (rva)))

typedef struct { void *ImageBaseAddress; } PEB;
typedef struct { PEB *Peb; } TEB;
static PEB peb;
static TEB teb = { &peb };
static TEB *NtCurrentTeb(void) { return &teb; }

static NTSTATUS NtProtectVirtualMemory(void *process, void **addr, SIZE_T *size,
                                      ULONG prot, ULONG *previous)
{
    ULONG offset = (ULONG)((char *)*addr - image);
    unsigned int index;
    (void)process;
    assert(*size == 0x1000);
    index = (offset == 0x1000) ? 0 : (offset == 0x3000) ? 1 : 99;
    assert(index != 99);
    if (prot == PAGE_READWRITE)
    {
        ++acquire_calls;
        if ((int)acquire_calls == fail_acquire) return STATUS_ACCESS_DENIED;
        *previous = index ? PAGE_READONLY : PAGE_EXECUTE_READ;
    }
    else
    {
        assert(prot == (index ? PAGE_READONLY : PAGE_EXECUTE_READ));
        ++restore_calls;
        restored[index]++;
        if ((int)restore_calls == fail_restore) return STATUS_ACCESS_DENIED;
        *previous = PAGE_READWRITE;
    }
    return STATUS_SUCCESS;
}

static IMAGE_BASE_RELOCATION *LdrProcessRelocationBlock(void *base, ULONG count,
                                                         USHORT *entries, INT_PTR delta)
{
    IMAGE_BASE_RELOCATION *block = (IMAGE_BASE_RELOCATION *)((char *)entries - sizeof(*block));
    (void)base;
    (void)delta;
    assert(count == 1);
    relocation_calls++;
    if (fail_relocation) return NULL;
    return (IMAGE_BASE_RELOCATION *)((char *)block + block->SizeOfBlock);
}

/* Actual production function, not a reimplementation. */
__PRODUCTION_FUNCTION__

static void run_case(const char *name, int acquire_failure, int bad_relocation,
                     int restore_failure, NTSTATUS expected, unsigned int acquisitions,
                     unsigned int restorations, unsigned int relocations)
{
    IMAGE_NT_HEADERS nt = { 0 };
    IMAGE_BASE_RELOCATION *block;
    NTSTATUS status;
    memset(sections, 0, sizeof(sections));
    sections[0].VirtualAddress = 0x1000;
    sections[0].SizeOfRawData = 0x1000;
    sections[1].VirtualAddress = 0x3000;
    sections[1].SizeOfRawData = 0x1000;
    sections[2].VirtualAddress = 0x5000;  /* zero-size .bss: must skip */
    nt.FileHeader.NumberOfSections = 3;
    nt.FileHeader.Characteristics = IMAGE_FILE_DLL;
    nt.OptionalHeader.ImageBase = (uintptr_t)image - 0x1000;
    nt.OptionalHeader.SectionAlignment = 0x1000;
    nt.OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_BASERELOC].VirtualAddress = 0x7000;
    nt.OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_BASERELOC].Size = 10;
    block = (IMAGE_BASE_RELOCATION *)(image + 0x7000);
    block->VirtualAddress = 0x1000;
    block->SizeOfBlock = 10;
    *(USHORT *)(block + 1) = 0xa001;
    fail_acquire = acquire_failure;
    fail_relocation = bad_relocation;
    fail_restore = restore_failure;
    acquire_calls = restore_calls = relocation_calls = 0;
    memset(restored, 0, sizeof(restored));

    status = perform_relocations(image, &nt, 0x8000);
    if (status != expected || acquire_calls != acquisitions ||
        restore_calls != restorations || relocation_calls != relocations)
    {
        fprintf(stderr, "FAIL %s: status=%08x acquisitions=%u restores=%u relocs=%u\n",
                name, status, acquire_calls, restore_calls, relocation_calls);
        exit(1);
    }
    assert(restored[0] == !!restorations);
    assert(restored[1] == (restorations == 2));
    puts(name);
}

int main(void)
{
    image = calloc(1, 0x9000);
    assert(image);
    run_case("PASS relocation success and empty section", 0, 0, 0,
             STATUS_SUCCESS, 2, 2, 1);
    run_case("PASS first protection failure aborts relocations", 1, 0, 0,
             STATUS_ACCESS_DENIED, 1, 0, 0);
    run_case("PASS second protection failure unwinds previous section", 2, 0, 0,
             STATUS_ACCESS_DENIED, 2, 1, 0);
    run_case("PASS malformed relocations restore all protections", 0, 1, 0,
             STATUS_INVALID_IMAGE_FORMAT, 2, 2, 1);
    run_case("PASS failed restoration reports failure", 0, 0, 1,
             STATUS_ACCESS_DENIED, 2, 2, 1);
    free(image);
    return 0;
}
'''

with tempfile.TemporaryDirectory(prefix="nx2-pe-relocations-") as tmp:
    source_file = Path(tmp) / "relocations.c"
    binary = Path(tmp) / "relocations"
    source_file.write_text(fixture.replace("__PRODUCTION_FUNCTION__", function))
    subprocess.run([cc, "-std=c11", "-O0", "-Wall", "-Wextra", "-Werror",
                    "-Wno-unused-function", str(source_file), "-o", str(binary)], check=True)
    subprocess.run([str(binary)], check=True)
print("PE relocation protection/error unwind: production-source executable PASS")
