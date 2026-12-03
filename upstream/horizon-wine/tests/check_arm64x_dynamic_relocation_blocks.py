#!/usr/bin/env python3
"""Exercise production ARM64X dynamic fixup traversal on the packaged ntdll.

The ARM64X relocation stream can hold multiple IMAGE_BASE_RELOCATION page
blocks. Skipping the second block produces an incorrect hybrid PE header and
CHPE load configuration before the image's native code is published as RX.
"""
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
source = (root / "dlls/ntdll/unix/virtual.c").read_text()
marker = "static void apply_arm64x_relocations("
start = source.index(marker)
opening = source.index("{", start)
depth, end = 1, opening + 1
while depth:
    depth += (source[end] == "{") - (source[end] == "}")
    end += 1
function = source[start:end]

dll = root.parent / "build/worker2-ntdll-arm64x-pe-v2/ntdll-stripped.dll"
if not dll.is_file():
    raise SystemExit(f"missing existing, already-built ARM64X DLL: {dll}")
raw = dll.read_bytes()

pe_offset, = struct.unpack_from("<I", raw, 0x3c)
assert raw[pe_offset:pe_offset + 4] == b"PE\0\0"
section_count, = struct.unpack_from("<H", raw, pe_offset + 6)
optional_size, = struct.unpack_from("<H", raw, pe_offset + 20)
optional = pe_offset + 24
assert struct.unpack_from("<H", raw, optional)[0] == 0x20b
section_offset = optional + optional_size
sections = []
for i in range(section_count):
    s = section_offset + 40 * i
    virtual_size, va, file_size, file_offset = struct.unpack_from("<IIII", raw, s + 8)
    sections.append((va, max(virtual_size, file_size), file_offset))

def from_rva(rva, count):
    for va, size, file_offset in sections:
        if va <= rva and rva + count <= va + size:
            result = raw[file_offset + rva - va:file_offset + rva - va + count]
            assert len(result) == count
            return result
    raise AssertionError(f"RVA {rva:#x} not in mapped PE sections")

load_config_rva, = struct.unpack_from("<I", raw, optional + 0x70 + 10 * 8)
assert load_config_rva
config = from_rva(load_config_rva, 0x120)
table_offset, table_section = struct.unpack_from("<IH", config, 0xe0)
assert 1 <= table_section <= section_count
table_rva = sections[table_section - 1][0] + table_offset
version, table_size = struct.unpack("<II", from_rva(table_rva, 8))
assert version in (1, 2)
dyn = from_rva(table_rva, table_size + 8)

if version == 1:
    symbol, payload_size = struct.unpack_from("<QI", dyn, 8)
    assert symbol == 6, "expected ARM64X native hybrid dynamic relocation record"
    payload = dyn[8 + 12:8 + 12 + payload_size]
else:
    header_size, payload_size, symbol = struct.unpack_from("<IIQ", dyn, 8)
    assert symbol == 6
    payload = dyn[8 + header_size:8 + header_size + payload_size]

blocks, index = [], 0
while index < len(payload):
    if len(payload) - index < 8:
        raise AssertionError("truncated ARM64X block")
    page, size = struct.unpack_from("<II", payload, index)
    assert size >= 8 and size % 2 == 0 and index + size <= len(payload)
    blocks.append((page, size))
    index += size
assert len(blocks) >= 2, "existing ARM64X ntdll must prove multi-block behavior"

# Apply the real source function to a synthetic writable PE image. The source
# DLL supplies the actual relocation payload; the fixture checks that fixups
# on *both* pages run, rather than only the first IMAGE_BASE_RELOCATION.
fixture = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned short USHORT;
typedef struct { uint32_t VirtualAddress, SizeOfBlock; } IMAGE_BASE_RELOCATION;
#define IMAGE_DVRT_ARM64X_FIXUP_TYPE_ZEROFILL 0
#define IMAGE_DVRT_ARM64X_FIXUP_TYPE_VALUE 1
#define IMAGE_DVRT_ARM64X_FIXUP_TYPE_DELTA 2
__FUNCTION__
int main(int argc, char **argv)
{
    FILE *file;
    unsigned char *base;
    unsigned char relocs[4096];
    size_t len, image_size = 2 * 1024 * 1024;
    assert(argc == 2);
    file = fopen(argv[1], "rb");
    assert(file);
    len = fread(relocs, 1, sizeof(relocs), file);
    assert(feof(file));
    fclose(file);
    base = calloc(1, image_size);
    assert(base);
    apply_arm64x_relocations((char *)base, (const IMAGE_BASE_RELOCATION *)relocs, len);
    /* First block overwrites the DOS machine header and following values. */
    assert(*(uint16_t *)(base + 0x7c) == 0x8664);
    /* Second block writes the native ARM64X CodeMap/CHPE metadata fields. */
    assert(*(uint32_t *)(base + 0x1362ac) == 0x82e1c);
    assert(*(uint32_t *)(base + 0x1362c4) == 0x170000);
    assert(*(uint32_t *)(base + 0x1362c8) == 0x8bc8);
    puts("PASS ARM64X dynamic relocation: both real ntdll page blocks applied");
    free(base);
    return 0;
}
'''
cc = shutil.which("cc") or shutil.which("gcc")
if not cc:
    raise SystemExit("host GCC required to execute source-based ARM64X fixup test")

with tempfile.TemporaryDirectory(prefix="nx2-arm64x-relocs-") as temp:
    temp = Path(temp)
    src, out, payload_file = temp / "fixups.c", temp / "fixups", temp / "ntdll-arm64x.bin"
    src.write_text(fixture.replace("__FUNCTION__", function))
    payload_file.write_bytes(payload)
    subprocess.run([cc, "-O0", "-std=c11", "-Wall", "-Wextra", "-Werror",
                    str(src), "-o", str(out)], check=True)
    subprocess.run([str(out), str(payload_file)], check=True)
print(f"PASS: {len(blocks)} actual ARM64X dynamic relocation blocks from {dll.name}")
