#!/usr/bin/env python3
"""Verify pinned Windows DLL payload and stage it for NX2 hardware testing.

The DLL repository contains prebuilt PE binaries. This command checks their
committed manifest hashes and runtime interface requirements, but does not
execute or certify those binaries. It never modifies the Switch 1 package.
The staged output is a compatibility test payload, not a verified release.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
DLL_REPO = ROOT / "upstream/horizon-dlls"
DLL_SOURCE = DLL_REPO / "switch/wine"
MANIFEST = DLL_SOURCE / "horizon-dlls/manifest.json"
EXPECTED_WINE = "1ac9b6cf37b90f2d5783dd7ef389bebbe1c68877"
EXPECTED_DLLS = "67e2303dee9191b7ce4e2d1ccb47957d15c8a98b"
OUTPUT = ROOT / "build/nx2-offline/switch/autorun-nx2"
V2_OUTPUT = ROOT / "build/nx2-offline-2688-v2/switch/autorun-nx2"
V2_NTDLL = ROOT / "build/worker2-ntdll-arm64x-pe-v2/ntdll-stripped.dll"
V2_NRO_SHA256 = "91543d89796bf339767ed2185ca2f1320f65026ce6abae145a70b762214a9d95"
V2_NTDLL_SHA256 = "ea2b06b23ed2e0ec567462bb3d8b71db3512a1dd36f0b7f93d8078a390210ca6"


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def revision(path):
    return subprocess.check_output(
        ["git", "-C", str(path), "rev-parse", "HEAD"], text=True
    ).strip()


def runtime_features():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "upstream/horizon-wine/tools/runtime_features.py")],
        cwd=ROOT / "upstream", check=True, capture_output=True, text=True,
    )
    return set(proc.stdout.splitlines())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", action="store_true", help="copy verified files into build/nx2-offline")
    package_kind = parser.add_mutually_exclusive_group()
    package_kind.add_argument("--pe-ntdll-v2", dest="pe_ntdll_v2", action="store_true", default=True,
                              help="stage the current source-built ARM64X ntdll and matching 2688 NRO (default)")
    package_kind.add_argument("--legacy-pinned", dest="pe_ntdll_v2", action="store_false",
                              help="stage the obsolete pinned ntdll separately for historical audits")
    args = parser.parse_args()
    output = V2_OUTPUT if args.pe_ntdll_v2 else OUTPUT

    if args.pe_ntdll_v2 and args.stage:
        if sha256(ROOT / "switch/autorun-nx2/wine-nx-runtime.nro") != V2_NRO_SHA256:
            raise RuntimeError("The active NRO is not the source-matched 2688 build")
        if not V2_NTDLL.is_file():
            raise RuntimeError(f"Missing source-built ARM64X PE ntdll: {V2_NTDLL}")
        if sha256(V2_NTDLL) != V2_NTDLL_SHA256:
            raise RuntimeError("The ARM64X PE ntdll differs from the source-matched 2685 compact v2 build")
        for check in ("check-pe-ntdll-v2.py", "check-pe-ntdll-binder-disasm.py"):
            subprocess.run([sys.executable, str(ROOT / "nx2" / check), str(V2_NTDLL)], check=True)

    if revision(ROOT / "upstream") != EXPECTED_WINE:
        raise RuntimeError("Wine checkout changed: pinned source mismatch")
    if revision(DLL_REPO) != EXPECTED_DLLS:
        raise RuntimeError("Windows DLL submodule changed: pinned revision mismatch")

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if manifest.get("schema") != 2 or manifest.get("flavor") != "arm64x":
        raise RuntimeError("Unrecognized Windows DLL manifest schema/flavor")
    features = runtime_features()
    verified = []
    incompatible = []
    total_bytes = 0
    for entry in manifest["files"]:
        relative = Path(entry["path"]) / entry["name"]
        if relative.is_absolute() or ".." in relative.parts:
            raise RuntimeError(f"Unsafe manifest path: {relative}")
        original = DLL_SOURCE / relative
        if not original.is_file() or original.is_symlink():
            raise RuntimeError(f"Missing or unexpected DLL path: {relative}")
        if original.stat().st_size != entry["size"]:
            raise RuntimeError(f"Size mismatch: {relative}")
        if sha256(original) != entry["sha256"].lower():
            raise RuntimeError(f"Manifest hash mismatch: {relative}")
        required = set(entry.get("requires", {}).get("features", []))
        missing = sorted(required - features)
        if missing:
            incompatible.append((str(relative), missing))
        else:
            verified.append((original, relative))
            total_bytes += original.stat().st_size

    print(f"Pinned DLL submodule: {EXPECTED_DLLS}")
    print(f"Pinned Wine source: {EXPECTED_WINE}")
    print(f"Manifest built against Wine source: {manifest.get('source', {}).get('commit')}")
    print(f"Hash-valid compatible files: {len(verified)}/{len(manifest['files'])}")
    print(f"Compatible payload: {total_bytes / (1024**2):.1f} MiB")
    for filename, missing in incompatible[:20]:
        print(f"INCOMPATIBLE {filename}: {', '.join(missing)}")
    if incompatible:
        print(f"Blocked files: {len(incompatible)} (not copied)")
        if any(Path(name).name.lower() in ("ntdll.dll", "kernel32.dll", "kernelbase.dll")
               for name, _ in incompatible):
            raise RuntimeError("Core Windows DLLs require unavailable runtime interfaces")
    if not args.stage:
        print("Verification only; pass --stage for a separate NX2 hardware payload.")
        return

    output.mkdir(parents=True, exist_ok=True)
    for index, (original, relative) in enumerate(verified, 1):
        dest = output / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(original, dest)
        if index % 200 == 0:
            print(f"Staged {index}/{len(verified)} verified DLL files", flush=True)

    for name in ("manifest.json", "classes.reg"):
        src = DLL_SOURCE / "horizon-dlls" / name
        dest = output / "horizon-dlls" / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)

    # Wine's font and NLS data are assets, not host executables. Keep their
    # existing Switch 1 source package untouched and record the origin below.
    asset_source = ROOT / "switch/wine/share/wine"
    if asset_source.is_dir():
        shutil.copytree(asset_source, output / "share/wine", dirs_exist_ok=True)

    for name in ("wine-nx-runtime.nro", "autorun-nx2-probe.nro",
                 "autorun-nx2-vulkan-probe.nro"):
        source = ROOT / "switch/autorun-nx2" / name
        if not source.is_file():
            raise RuntimeError(f"Missing compiled NX2 NRO: {source}")
        shutil.copy2(source, output / name)

    pe_tests = {}
    pe_test_names = ["nx2-pe32-smoke.exe", "nx2-pe64-smoke.exe"]
    if args.pe_ntdll_v2:
        pe_test_names.extend(f"nx2-{arch}-{family}-smoke.exe"
                             for arch in ("pe32", "pe64")
                             for family in ("thread", "frame", "vulkan", "d3d11"))
    for name in pe_test_names:
        source = ROOT / "switch/autorun-nx2/drive_c" / name
        if not source.is_file():
            if args.pe_ntdll_v2:
                raise RuntimeError(f"Missing genuine PE smoke executable: {source}")
            continue
        destination = output / "drive_c" / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        pe_tests[name] = sha256(destination)
    for architecture, filename in (("pe32", "nx2-pe32-smoke.exe"),
                                   ("pe64", "nx2-pe64-smoke.exe")):
        if filename in pe_tests:
            (output / f"target-{architecture}.txt").write_text(
                f"sdmc:/switch/autorun-nx2/drive_c/{filename}\n", encoding="utf-8"
            )
            (output / f"headless-{architecture}.txt").write_text(
                f"sdmc:/switch/autorun-nx2/drive_c/{filename}\n", encoding="utf-8"
            )

    if args.pe_ntdll_v2:
        destination = output / "drive_c/windows/system32/ntdll.dll"
        shutil.copy2(V2_NTDLL, destination)
        if sha256(destination) != sha256(V2_NTDLL):
            raise RuntimeError("Staged ARM64X PE ntdll differs from source-built v2 DLL")

    audit = {
        "kind": "NX2 hardware test payload; NOT a verified release",
        "wine_source_revision": EXPECTED_WINE,
        "dll_submodule_revision": EXPECTED_DLLS,
        "dll_manifest_source_revision": manifest.get("source", {}).get("commit"),
        "manifest_sha256": sha256(MANIFEST),
        "runtime_nro_sha256": sha256(output / "wine-nx-runtime.nro"),
        "platform_probe_nro_sha256": sha256(output / "autorun-nx2-probe.nro"),
        "ouncevk_probe_nro_sha256": sha256(output / "autorun-nx2-vulkan-probe.nro"),
        "dll_files_verified_and_staged": len(verified),
        "dll_files_with_unmet_runtime_features": len(incompatible),
        "genuine_pe_smoke_artifact_hashes": pe_tests,
        "compatibility_exceptions": incompatible[:50],
        "assets_origin": str(asset_source) if asset_source.is_dir() else None,
        "warning": "Manifest hashes verify bytes only; no PE file was executed or independently source-rebuilt.",
    }
    if args.pe_ntdll_v2:
        audit["pe_ntdll_v2_sha256"] = sha256(output / "drive_c/windows/system32/ntdll.dll")
        audit["pe_ntdll_v2_source"] = str(V2_NTDLL.relative_to(ROOT))
        audit["warning"] = ("1,611 pinned DLLs were checked; system32/ntdll.dll was replaced "
                            "in this separate staging folder by the source-built ARM64X v2 DLL. "
                            "No guest PE has executed on physical Switch 2.")
    (output / "nx2-payload-audit.json").write_text(
        json.dumps(audit, indent=2) + "\n", encoding="utf-8"
    )
    if args.pe_ntdll_v2:
        shutil.copy2(ROOT / "nx2/offline-readme-2688.txt", output.parents[1] / "README.txt")
    print(f"Staged offline hardware payload: {output}")
    print("Physical Switch 2 execution and provenance of prebuilt DLLs remain unverified.")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
