#!/usr/bin/env python3
"""Archive and CRC-check the source-matched 2688 NRO and compact v2 PE DLL."""
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT / "build/nx2-offline-2688-v2"
RUNTIME = STAGE / "switch/autorun-nx2"
NRO = "switch/autorun-nx2/wine-nx-runtime.nro"
NTDLL = "switch/autorun-nx2/drive_c/windows/system32/ntdll.dll"
EXPECTED_NRO = "91543d89796bf339767ed2185ca2f1320f65026ce6abae145a70b762214a9d95"
EXPECTED_NTDLL = "ea2b06b23ed2e0ec567462bb3d8b71db3512a1dd36f0b7f93d8078a390210ca6"


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def archive(name, files):
    output = ROOT / "build" / name
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite existing archive: {output}")
    try:
        with ZipFile(output, "w", compression=ZIP_DEFLATED, compresslevel=6, allowZip64=True) as zipped:
            for file in files:
                zipped.write(file, file.relative_to(STAGE).as_posix())
        with ZipFile(output) as zipped:
            assert len(zipped.namelist()) == len(files), "Archive entry count changed"
            assert zipped.testzip() is None, "Archive CRC verification failed"
        print(f"{output.name}: entries={len(files)} bytes={output.stat().st_size} sha256={sha256(output)}")
    except Exception:
        output.unlink(missing_ok=True)
        raise


def main():
    for relative, expected in ((NRO, EXPECTED_NRO), (NTDLL, EXPECTED_NTDLL)):
        path = STAGE / relative
        if sha256(path) != expected:
            raise ValueError(f"Source-matched pair differs: {path}")
    audit = json.loads((RUNTIME / "nx2-payload-audit.json").read_text())
    if audit["runtime_nro_sha256"] != EXPECTED_NRO or audit["pe_ntdll_v2_sha256"] != EXPECTED_NTDLL:
        raise ValueError("Package pair disagrees with payload audit")
    readme = STAGE / "README.txt"
    if not readme.is_file():
        raise FileNotFoundError(readme)
    archive("autorun-nx2-wine-pe-v2-2688.zip", [readme, STAGE / NRO, STAGE / NTDLL])
    archive("nx2-offline-2688-v2.zip", sorted(path for path in STAGE.rglob("*") if path.is_file()))


if __name__ == "__main__":
    main()
