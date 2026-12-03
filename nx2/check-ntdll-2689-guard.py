#!/usr/bin/env python3
"""Verify NX2's source-backed 2688/2689 ntdll allowlist and actual PE payloads.

The repository manifest's old ntdll must remain un-installable.  This check
does not claim hardware execution; it verifies that adding the PE heap fix
did not discard 2688 rollback hashes or create a size-only acceptance rule.
"""
import hashlib
from pathlib import Path
import re

root = Path(__file__).resolve().parents[1]
source = (root / "upstream/horizon-wine/source/horizon_dlls.c").read_text()

constants = {}
for key, value in re.findall(r'^#define (NX2_NTDLL_\w+) "([0-9a-f]{64})"$', source, re.M):
    constants[key] = value

expected = {
    "NX2_NTDLL_FULL_SHA256": "3ed0be8e80c8974edc85ff98e7f92be4263a8d7afbefcba5792562d2ae907c06",
    "NX2_NTDLL_COMPACT_SHA256": "ea2b06b23ed2e0ec567462bb3d8b71db3512a1dd36f0b7f93d8078a390210ca6",
    "NX2_NTDLL_FULL_HEAP_SHA256": "fca580dff3d34050ac07fee9f95b991799cb6502f5deef07dd04a25f9fc527ea",
    "NX2_NTDLL_COMPACT_HEAP_SHA256": "11c7b65e3f8d16a07388aa8f588528ae817d003d577db8da3dd0005f13e2d165",
}
assert all(constants.get(key) == digest for key, digest in expected.items()), "NX2 strict 2688/2689 rollback SHA-256 allowlist changed"
guard = source.split("static int nx2_valid_ntdll(", 1)[1].split("\n#endif", 1)[0]
for key in expected:
    assert f"!strcmp( digest, {key} )" in guard, f"missing exact SHA check: {key}"
for name in ("NX2_NTDLL_FULL_SIZE", "NX2_NTDLL_COMPACT_SIZE"):
    assert name in guard, f"missing exact PE size check: {name}"
assert "hash_file( path, digest" in guard, "no file-content hashing"
assert "&&" in guard and "||" in guard, "size/hash conjunctive acceptance changed"
for anchor in ("horizon_dlls_plan(", "horizon_dlls_apply(", "horizon_dlls_ready("):
    assert anchor in source, f"DLL lifecycle entry point missing: {anchor}"
assert source.count("nx2_system_ntdll(") >= 8, "old repository replacement guard was weakened"

files = (
    (root / "build/nx2-offline-2688-v2/switch/autorun-nx2/drive_c/windows/system32/ntdll.dll",
     "NX2_NTDLL_COMPACT_SHA256", 2293760),
    (root / "build/worker2-ntdll-arm64x-pe-v2/ntdll.dll", "NX2_NTDLL_FULL_HEAP_SHA256", 7340032),
    (root / "build/worker2-ntdll-arm64x-pe-v2/ntdll-stripped.dll",
     "NX2_NTDLL_COMPACT_HEAP_SHA256", 2293760),
)
for path, key, size in files:
    data = path.read_bytes()
    assert len(data) == size, f"unexpected size {path}"
    assert hashlib.sha256(data).hexdigest() == expected[key], f"unexpected contents {path}"
    print(f"PASS: {path.name}: {key} size={size}")
print("PASS: strict NX2 2688 rollback + 2689 heap DLL SHA/size protection preserved")
