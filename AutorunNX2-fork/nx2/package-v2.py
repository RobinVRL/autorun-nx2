#!/usr/bin/env python3
"""Verify distribution/ABI before staging production files; preserve user data."""
import hashlib
import importlib.util
import json
from pathlib import Path, PurePosixPath
import shutil

here = Path(__file__).resolve().parent
root = here.parent
upstream = here / "upstream"
build = here / "production-v2-build"
stage = root / "ReleaseV2/switch/AutorunV2"
bundle = Path((here / "component-cache/stage-source.txt").read_text(encoding="utf-8-sig").strip())
manifest_path = bundle / "horizon-dlls/manifest.json"
manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
feature_path = here / "production-v2-source/horizon-wine/tools/runtime_features.py"
spec = importlib.util.spec_from_file_location("nx2_runtime_features", feature_path)
feature_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(feature_module)
features = set(feature_module.features())
plans = []
pe_build = here / "pe-build"
local_dlls = json.loads((pe_build / "local-dlls.json").read_text(encoding="utf-8"))
local_dlls_seen = set()
dxvk_seen = set()
dxvk_revision = "b1a1c99ab52b687cf950d62c88bc2fa316b41663"
dxvk_dir = pe_build / "dxvk64"
if (dxvk_dir / "revision.txt").read_text().strip() != dxvk_revision:
    raise ValueError("Patched DXVK revision mismatch")

# The Switch 2 staging backend requires label fixups to read writable storage.
# Validate the rebuilt translator and its exact recipe before Release writes.
fex_spec = importlib.util.spec_from_file_location("nx2_fex_payload", here / "fex/payload.py")
fex_module = importlib.util.module_from_spec(fex_spec)
fex_spec.loader.exec_module(fex_module)
fex_payload = fex_module.validate()


def checked_relative(value):
    path = PurePosixPath(value.replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts or ":" in str(path):
        raise ValueError(f"Unsafe package path: {value}")
    return Path(*path.parts)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


for entry in manifest["files"]:
    # The upstream manifest stores a folder and a filename separately.
    relative = checked_relative(entry["path"]) / checked_relative(entry["name"])
    if relative.parts[0] not in ("drive_c", "share", "horizon-dlls", "licenses"):
        raise ValueError(f"Unexpected distribution folder: {relative}")
    source = bundle / relative
    if not source.is_file() or source.stat().st_size != entry["size"] or sha(source) != entry["sha256"].lower():
        raise ValueError(f"DLL bundle file failed verification: {relative}")
    # Compare actual interface hashes. Do not claim latest DLLs match pinned
    # Wine just because both are present. Other optional requirements remain
    # visible to the production DLL manager's eligibility checks.
    requirements = entry.get("requires", {})
    def strings(value):
        if isinstance(value, str): yield value
        elif isinstance(value, list):
            for item in value: yield from strings(item)
        elif isinstance(value, dict):
            for item in value.values(): yield from strings(item)
    mismatch = [item for item in strings(requirements) if item.startswith("iface:") and item not in features]
    if mismatch:
        raise ValueError(f"Runtime/DLL ABI mismatch for {relative}: {mismatch}; use a matching DLL distribution")
    if relative.as_posix() == "drive_c/windows/system32/libarm64ecfex.dll":
        source = here / "fex/payload/libarm64ecfex.dll"
        entry["size"] = fex_payload["size"]
        entry["sha256"] = fex_payload["sha256"]
        entry.pop("compressed", None)
        entry["nx2_local_override"] = {
            "revision": fex_payload["revision"], "fix": "nx2/fex/fixup.patch",
            "inputs": fex_payload["inputs"],
        }
    if relative.parts[:3] == ("drive_c", "windows", "system32") and relative.name in local_dlls:
        local_path = checked_relative(local_dlls[relative.name])
        source = pe_build / local_path
        if not source.is_file() or source.read_bytes()[:2] != b"MZ":
            raise ValueError(f"Missing or invalid rebuilt PE DLL: {source}")
        entry["size"] = source.stat().st_size
        entry["sha256"] = sha(source)
        entry.pop("compressed", None)
        entry["nx2_local_override"] = {
            "revision": "1ac9b6cf37b90f2d5783dd7ef389bebbe1c68877",
            "source": "nx2/pe-overrides/dlls/" + relative.stem,
        }
        local_dlls_seen.add(relative.name)
    if relative.as_posix() in ("drive_c/dxvk64/d3d11.dll", "drive_c/dxvk64/dxgi.dll"):
        source = dxvk_dir / relative.name
        data = source.read_bytes()
        pe = int.from_bytes(data[0x3c:0x40], "little")
        if data[:2] != b"MZ" or data[pe:pe+4] != b"PE\x00\x00" or data[pe+4:pe+6] != b"\x64\x86":
            raise ValueError(f"Patched DXVK DLL is not AMD64: {source}")
        entry["size"] = source.stat().st_size
        entry["sha256"] = sha(source)
        entry.pop("compressed", None)
        entry["nx2_local_override"] = {"revision": dxvk_revision, "source": "nx2/patch-dxvk-present.py"}
        dxvk_seen.add(relative.name)
    plans.append((source, relative))

if dxvk_seen != {"d3d11.dll", "dxgi.dll"}:
    raise ValueError(f"Missing expected DXVK AMD64 distribution entries: {dxvk_seen}")
plans.append((dxvk_dir / "LICENSE", Path("licenses/DXVK-NX2-LICENSE.txt")))

if local_dlls_seen != set(local_dlls):
    raise ValueError(f"Local DLL targets missing from distribution: {set(local_dlls) - local_dlls_seen}")
probe = pe_build / "NX2RuntimeProbe.exe"
if not probe.is_file() or probe.read_bytes()[:2] != b"MZ":
    raise ValueError("Missing AMD64 guest runtime probe")
plans.append((probe, Path("drive_c/games/NX2RuntimeProbe/NX2RuntimeProbe.exe")))
graphics_probe = pe_build / "NX2GraphicsProbe.exe"
if not graphics_probe.is_file() or graphics_probe.read_bytes()[:2] != b"MZ":
    raise ValueError("Missing AMD64 graphics probe")
plans.append((graphics_probe, Path("drive_c/games/NX2GraphicsProbe/NX2GraphicsProbe.exe")))
for variant in ("A", "B"):
    entry_test = pe_build / f"NX2X64Entry{variant}.exe"
    if not entry_test.is_file() or entry_test.read_bytes()[:2] != b"MZ":
        raise ValueError(f"Missing AMD64 entry test {variant}")
    plans.append((entry_test, Path(f"drive_c/games/NX2X64Entry{variant}/NX2X64Entry{variant}.exe")))

# Keep the installed DLL record consistent with all verified local PE overrides.
# The verified upstream distribution cache is never modified.
manifest_path = here / "fex/build/distribution-manifest.json"
manifest_path.parent.mkdir(parents=True, exist_ok=True)
manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")

nro = build / "wine-nx-runtime.nro"
with nro.open("rb") as stream:
    header = stream.read(0x20)
if header[0x10:0x14] != b"NRO0":
    raise ValueError("Missing or invalid production NRO; refusing to stage the diagnostic executable")
for folder, pattern in (("fonts", "*.ttf"), ("nls", "*.nls")):
    resources = sorted((upstream / folder).glob(pattern))
    if not resources:
        raise ValueError(f"Pinned Wine source lacks {folder} resources")
    for source in resources:
        plans.append((source, Path("share/wine") / folder / source.name))
        if folder == "fonts":
            plans.append((source, Path("drive_c/windows/fonts") / source.name))
for source, relative in (
    (manifest_path, "horizon-dlls/manifest.json"),
    (bundle / "horizon-dlls/classes.reg", "horizon-dlls/classes.reg"),
    (upstream / "COPYING.LIB", "licenses/Wine-LGPL-2.1.txt"),
    (here / "production-v2-source/horizon-wine/vendor/box64/LICENSE", "licenses/Box64-MIT.txt"),
    (here / "production-v2-source/horizon-wine/vendor/ffmpeg/COPYING.LGPLv2.1", "licenses/FFmpeg-LGPL-2.1.txt"),
    (upstream / "horizon-wine/licenses/libjpeg-turbo.txt", "licenses/libjpeg-turbo.txt"),
):
    if not source.is_file(): raise ValueError(f"Required resource missing: {source}")
    plans.append((source, Path(relative)))
for source in (bundle / "licenses").rglob("*"):
    if source.is_file(): plans.append((source, Path("licenses") / source.relative_to(bundle / "licenses")))
for name in fex_payload["licenses"]:
    plans.append((here / "fex/payload/licenses" / name, Path("licenses") / name))
# All input validation precedes writes to Release. No mirror/delete or /XO:
# every package-owned file is verified, regardless of its modification time.
stage.mkdir(parents=True, exist_ok=True)
hashes = {}
for source, relative in plans:
    target = stage / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    expected = sha(source)
    if not target.is_file() or sha(target) != expected:
        temporary = target.with_name(target.name + ".nx2-stage")
        shutil.copyfile(source, temporary)
        if sha(temporary) != expected: raise IOError(f"Staging verification failed: {relative}")
        temporary.replace(target)
    hashes[relative.as_posix()] = expected
# Replace NRO last, so a failed dependency validation keeps the old executable.
target = stage / "AutorunV2.nro"
temporary = stage / "autorun.nro.nx2-stage"
shutil.copyfile(nro, temporary)
if sha(temporary) != sha(nro): raise IOError("NRO staging verification failed")
temporary.replace(target)
hashes["AutorunV2.nro"] = sha(target)
native_probe = here / "tests/native-graphics/NX2NativeGraphicsProbe.nro"
with native_probe.open("rb") as stream:
    if stream.read(0x20)[0x10:0x14] != b"NRO0":
        raise ValueError("Invalid native graphics probe NRO")
native_target = stage.parent / native_probe.name
native_tmp = native_target.with_suffix(".nro.nx2-stage")
if not native_target.is_file() or sha(native_target) != sha(native_probe):
    shutil.copyfile(native_probe, native_tmp)
    if sha(native_tmp) != sha(native_probe): raise IOError("Native probe staging verification failed")
    native_tmp.replace(native_target)
report = {
    "standalone_nro": {"name": native_target.name, "sha256": sha(native_target)},
    "platform": "Switch 2/libounce/OunceVK", "wine": "1ac9b6cf37b90f2d5783dd7ef389bebbe1c68877",
    "configuration": {"amd64": True, "fex": True, "box64": "interpreter", "winevulkan": True},
    "hardware_tested": False, "files": hashes, "locally_built_dlls": sorted(local_dlls), "dxvk_nx2_revision": dxvk_revision,
    "limitations": ["concurrent FEX JIT publication not validated", "shared cross-process GPU memory unsupported",
                    "32-bit fixed-address availability depends on the actual host mappings",
                    "Only selected patched Wine PE DLLs are built locally; remaining DLLs use the verified distribution",
                    "Wine Mono and autorun-setup.exe are not produced by this build"],
}
(stage / "build-manifest.json").write_text(json.dumps(report, indent=2) + "\n")
print(f"Production files staged with SHA256 checks: {len(hashes)}")
