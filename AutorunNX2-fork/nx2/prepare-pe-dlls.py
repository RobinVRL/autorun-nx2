#!/usr/bin/env python3
"""Materialize tracked DLL source overrides into a dedicated pinned PE worktree."""
import json
from pathlib import Path
import re
import subprocess

here = Path(__file__).resolve().parent
source = here / "pe-source"
build = here / "pe-build"
overrides = here / "pe-overrides"
revision = "1ac9b6cf37b90f2d5783dd7ef389bebbe1c68877"

def git(*args):
    return subprocess.check_output(["git", "-C", str(source), *args])

def write_changed(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.is_file() or path.read_bytes() != data:
        path.write_bytes(data)

if git("rev-parse", "HEAD").decode().strip() != revision:
    raise RuntimeError("PE source worktree does not match pinned Wine")
build.mkdir(parents=True, exist_ok=True)
state = build / "overrides.json"
old = set(json.loads(state.read_text()) if state.exists() else [])
current = {}
targets = {}
for path in sorted(overrides.rglob("*")):
    if not path.is_file():
        continue
    relative = path.relative_to(overrides).as_posix()
    parts = relative.split("/")
    if len(parts) < 3 or parts[0] != "dlls" or not re.fullmatch(r"[a-zA-Z0-9_]+", parts[1]):
        raise ValueError(f"Unexpected PE override path: {relative}")
    original = git("show", f"HEAD:{relative}")
    data = path.read_bytes().replace(b"\r\n", b"\n")
    if data == original:
        continue
    current[relative] = data
    name = parts[1] + ".dll"
    targets[name] = f"dlls/{parts[1]}/aarch64-windows/{name}"

# A fresh checkout has pristine Wine; only restore files owned by this script.
for relative in old - current.keys():
    if not relative.startswith("dlls/") or ".." in Path(relative).parts:
        raise ValueError(f"Invalid previous override path: {relative}")
    write_changed(source / relative, git("show", f"HEAD:{relative}"))
for relative, data in current.items():
    write_changed(source / relative, data)

# Wine's built-in import-library writer asserts on ARM64EC hybrid targets.
# Use the installed LLVM dlltool for those targets, as in the hardware-tested
# manual MSACM32 build. Leave all non-hybrid import libraries unchanged.
relative = "tools/makedep.c"
original = git("show", f"HEAD:{relative}")
anchor = b'if (!delay_load_flags[arch]) output_filename( "--without-dlltool" );'
if original.count(anchor) != 1:
    raise RuntimeError("Pinned makedep import library anchor changed")
write_changed(source / relative, original.replace(anchor,
    b'if (!delay_load_flags[arch] && !hybrid_arch) output_filename( "--without-dlltool" );'))
write_changed(state, (json.dumps(sorted(current), indent=2) + "\n").encode())
write_changed(build / "targets.json", (json.dumps(targets, indent=2) + "\n").encode())
write_changed(build / "targets.txt", ("\n".join(targets.values()) + ("\n" if targets else "")).encode())
print("Local PE DLL targets:", ", ".join(targets) or "(none)")
