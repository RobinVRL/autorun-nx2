#!/usr/bin/env python3
"""Validate the exact 2688/2689/2690 PE ntdll rollback hashes and 2690 build files."""
import hashlib
from pathlib import Path
import re

root = Path(__file__).resolve().parents[1]
source = (root / 'upstream/horizon-wine/source/horizon_dlls.c').read_text()
hashes = dict(re.findall(r'^#define (NX2_NTDLL_\w+_SHA256) "([0-9a-f]{64})"$', source, re.M))
expected = {
    'NX2_NTDLL_FULL_SHA256': '3ed0be8e80c8974edc85ff98e7f92be4263a8d7afbefcba5792562d2ae907c06',
    'NX2_NTDLL_COMPACT_SHA256': 'ea2b06b23ed2e0ec567462bb3d8b71db3512a1dd36f0b7f93d8078a390210ca6',
    'NX2_NTDLL_FULL_HEAP_SHA256': 'fca580dff3d34050ac07fee9f95b991799cb6502f5deef07dd04a25f9fc527ea',
    'NX2_NTDLL_COMPACT_HEAP_SHA256': '11c7b65e3f8d16a07388aa8f588528ae817d003d577db8da3dd0005f13e2d165',
    'NX2_NTDLL_FULL_RELOC_SHA256': 'a98375b68c9e4ea07a6d0a0b1a50a26c1ee01eb2e8d80ad5aa5a48b9ae35c3d9',
    'NX2_NTDLL_COMPACT_RELOC_SHA256': 'fb35abb7d6d88b2b568d549862e5fb2ee0df0444022bc79eaa5cdb632b0e4566',
}
assert hashes == expected, 'unexpected or missing NX2 PE DLL hash allowlist entry'
guard = source.split('static int nx2_valid_ntdll(', 1)[1].split('\n#endif', 1)[0]
assert 'hash_file( path, digest' in guard
for key in expected:
    assert f'!strcmp( digest, {key} )' in guard, f'missing hash binding {key}'
assert 'NX2_NTDLL_FULL_SIZE' in guard and 'NX2_NTDLL_COMPACT_SIZE' in guard
assert source.count('nx2_system_ntdll(') >= 8
files = [
    ('build/nx2-offline-2688-v2/switch/autorun-nx2/drive_c/windows/system32/ntdll.dll', 'NX2_NTDLL_COMPACT_SHA256', 2293760),
    ('build/worker2-ntdll-arm64x-pe-v2/ntdll.dll', 'NX2_NTDLL_FULL_HEAP_SHA256', 7340032),
    ('build/worker2-ntdll-arm64x-pe-v2/ntdll-stripped.dll', 'NX2_NTDLL_COMPACT_HEAP_SHA256', 2293760),
    ('build/worker-prime-ntdll-arm64x-pe-2690/ntdll.dll', 'NX2_NTDLL_FULL_RELOC_SHA256', 7340032),
    ('build/worker-prime-ntdll-arm64x-pe-2690/ntdll-stripped.dll', 'NX2_NTDLL_COMPACT_RELOC_SHA256', 2293760),
]
for name, key, size in files:
    data = (root / name).read_bytes()
    assert len(data) == size, f'wrong size for {name}'
    assert hashlib.sha256(data).hexdigest() == expected[key], f'wrong hash for {name}'
    print(f'PASS: {key} {size} bytes')
print('PASS: all exact 2688/2689/2690 DLL hashes preserved; unlisted repository DLL rejected')
