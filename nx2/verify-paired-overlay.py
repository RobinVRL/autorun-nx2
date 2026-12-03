#!/usr/bin/env python3
"""Verify a paired Wine payload over the pinned 2688 offline stage.

Reads files only. The paired ZIP replaces the stage's runtime NRO and native
system32 ntdll; all other Windows DLLs must still match the pinned manifest.
This checks package composition, not execution on Switch 2.
"""
import hashlib
import json
import argparse
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parent.parent
STAGE = ROOT / "build/nx2-offline-2688-v2/switch/autorun-nx2"
MANIFEST = ROOT / "upstream/horizon-dlls/switch/wine/horizon-dlls/manifest.json"
NRO = "switch/autorun-nx2/wine-nx-runtime.nro"
NTDLL = "switch/autorun-nx2/drive_c/windows/system32/ntdll.dll"
EXPECTED_NTDLL = "fb35abb7d6d88b2b568d549862e5fb2ee0df0444022bc79eaa5cdb632b0e4566"
CANDIDATES = {
    "2692": ("autorun-nx2-pe-winsock-2692-paired-candidate.zip",
             "16076a6b247429ca8bce3b329c302e7202bbfd9a1d6873164fe8be561a1d9746",
             "1b6929f8434540a7e24b435c9b89864be6baa3e3fff86f4838483b1e422c0f1c",
             b"nx2-pe-winsock-2692"),
    "2693": ("autorun-nx2-pe-queue-2693-paired-candidate.zip",
             "4cbf9d81339bb20c48ee0c4db49bcfdf086034bbc939bca7607a2eec0c34e237",
             "fdf8cc057446b90888a29a85708d48f2b06f51f49a4270e35b0729bf29416d9e",
             b"nx2-pe-queue-2693"),
    "2694": ("autorun-nx2-pe-handoff-2694-paired-candidate.zip",
             "601cf795ae2518736d5c7c4e3c701b7e8d735dbaed4c0280e26b0f31b318ce37",
             "badeecaccacec9c39e67cdccb3cc58a01c7054cbf7006731ff265b7b187719bf",
             b"nx2-pe-handoff-2694"),
    "2695": ("autorun-nx2-pe-loader-target-2695-paired-candidate.zip",
             "3cc7b5ce5c1416bc262bcafbbd4ae073d5557febadfe993b65844bfee1c96c40",
             "df0bbb62256ab21580d78beba79b922559ee314fe472fec5e2872d6e0b21bf7a",
             b"nx2-pe-loader-target-2695"),
}


def digest(stream):
    h = hashlib.sha256()
    for block in iter(lambda: stream.read(1 << 20), b""):
        h.update(block)
    return h.hexdigest()


def file_hash(path):
    with path.open("rb") as stream:
        return digest(stream)


def require(actual, expected, label):
    if actual.lower() != expected.lower():
        raise ValueError(f"{label}: expected {expected}, got {actual}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", choices=CANDIDATES, default="2695")
    args = parser.parse_args()
    name, expected_zip, expected_nro, marker = CANDIDATES[args.candidate]
    package_path = ROOT / "build" / name
    audit = json.loads((STAGE / "nx2-payload-audit.json").read_text())
    manifest = json.loads(MANIFEST.read_text())
    require(file_hash(package_path), expected_zip, "paired ZIP hash")
    require(file_hash(STAGE / "wine-nx-runtime.nro"), audit["runtime_nro_sha256"],
            "base-stage NRO")
    require(file_hash(STAGE / "drive_c/windows/system32/ntdll.dll"),
            audit["pe_ntdll_v2_sha256"], "base-stage native ntdll")
    require(file_hash(MANIFEST), audit["manifest_sha256"], "pinned manifest")
    if audit["dll_files_verified_and_staged"] != len(manifest["files"]):
        raise ValueError("base-stage DLL count differs from manifest")

    replaced = Path("drive_c/windows/system32/ntdll.dll")
    checked = 0
    for entry in manifest["files"]:
        relative = Path(entry["path"]) / entry["name"]
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"unsafe manifest path: {relative}")
        if relative == replaced:
            continue
        path = STAGE / relative
        if not path.is_file() or path.is_symlink() or path.stat().st_size != entry["size"]:
            raise ValueError(f"missing or wrong-sized staged DLL: {relative}")
        require(file_hash(path), entry["sha256"], str(relative))
        checked += 1

    with zipfile.ZipFile(package_path) as package:
        expected = {NRO, NTDLL, "README.txt"}
        if set(package.namelist()) != expected or len(package.infolist()) != len(expected):
            raise ValueError("paired ZIP entries differ from the Wine-only overlay")
        with package.open(NRO) as stream:
            require(digest(stream), expected_nro, "overlay NRO")
        with package.open(NTDLL) as stream:
            require(digest(stream), EXPECTED_NTDLL, "overlay native ntdll")
        with package.open(NRO) as stream:
            image = stream.read()
        if image[16:20] != b"NRO0" or marker not in image:
            raise ValueError("overlay NRO header or build marker missing")
        if EXPECTED_NTDLL.encode() not in image or audit["pe_ntdll_v2_sha256"].encode() not in image:
            raise ValueError("overlay NRO lacks paired and rollback DLL guards")

    if checked != len(manifest["files"]) - 1:
        raise ValueError("not every non-replaced DLL was checked")
    for name, expected_hash in audit["genuine_pe_smoke_artifact_hashes"].items():
        require(file_hash(STAGE / "drive_c" / name), expected_hash, name)
    for name, key in (("autorun-nx2-probe.nro", "platform_probe_nro_sha256"),
                      ("autorun-nx2-vulkan-probe.nro", "ouncevk_probe_nro_sha256")):
        require(file_hash(STAGE / name), audit[key], name)
    print(f"PASS: {args.candidate} overlay, {checked} unchanged DLLs, native ntdll, "
          f"{len(audit['genuine_pe_smoke_artifact_hashes'])} PE samples and native probes")


if __name__ == "__main__":
    main()
