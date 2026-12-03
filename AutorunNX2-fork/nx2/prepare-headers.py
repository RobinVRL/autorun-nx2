#!/usr/bin/env python3
"""Generate referenced Wine COM headers using WIDL, without a PE DLL build.

Existing generated headers are reused only when the input hash and WIDL binary
match. This does not claim equivalence to Wine's complete PE configure step.
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--source", type=Path, required=True)
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
root, output = args.source.resolve(), args.output.resolve()
include = root / "include"
output.mkdir(parents=True, exist_ok=True)
# Native Windows programs do not understand MSYS /c/... arguments from Python.
def native(path):
    value = str(path)
    match = re.match(r"^/([a-zA-Z])/(.*)$", value)
    if os.name == "nt" and match:
        return match[1] + ":/" + match[2]
    if os.name != "nt" and os.environ.get("MSYSTEM"):
        return subprocess.check_output(["cygpath", "-w", value], text=True).strip()
    return value

widl = native(os.environ["NX2_WIDL"])
digest = hashlib.sha256(Path(widl).read_bytes())
for source in sorted(include.rglob("*.idl")):
    digest.update(source.relative_to(include).as_posix().encode())
    digest.update(source.read_bytes())
key = digest.hexdigest()
stamp = output / ".widl-inputs"
reuse = stamp.is_file() and stamp.read_text(encoding="utf-8").strip() == key
needed = set()
pattern = re.compile(r'^\s*#\s*include\s*[<"]([^">]+\.h)[">]', re.M)
for folder in (include, root / "horizon-wine/source", root / "dlls"):
    for source in folder.rglob("*"):
        if source.suffix in (".c", ".h"):
            for name in pattern.findall(source.read_text(encoding="utf-8", errors="replace")):
                if not (include / name).is_file() and (include / name).with_suffix(".idl").is_file():
                    needed.add(name)
done = set()
while needed - done:
    name = sorted(needed - done)[0]
    target = output / name
    source = (include / name).with_suffix(".idl")
    target.parent.mkdir(parents=True, exist_ok=True)
    if not reuse or not target.is_file():
        print(f"WIDL {source.name}", flush=True)
        subprocess.run([widl, "--win64", "-h", "-H", native(target), "-I", native(include), native(source)], check=True)
    done.add(name)
    for dependency in pattern.findall(target.read_text(encoding="utf-8", errors="replace")):
        if not (include / dependency).is_file() and (include / dependency).with_suffix(".idl").is_file():
            needed.add(dependency)
stamp.write_text(key + "\n")
print(f"Wine generated headers ready: {len(done)}")
