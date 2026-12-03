"""Validate and package the locally corrected ARM64EC FEX translator."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys

HERE = Path(__file__).resolve().parent
NX2 = HERE.parent
REVISION = '395b132f346b1a45def246d10c52245edba1ef02'
NAME = 'libarm64ecfex.dll'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def inputs():
    files = [HERE / name for name in ('build.sh', 'fixup.patch', 'trace.patch', 'startup.patch', 'return-dispatch.patch', 'conservative-entry.patch', 'nx2_trace.h', 'payload.py', 'run-tests.py', 'test.cpp', 'startup-test.cpp')]
    files += [NX2 / 'upstream/horizon-wine/fex' / name for name in
              ('horizon.patch', 'unixlib.h', 'jit_registry.h', 'code_storage.h', 'cache_policy.h')]
    files += [NX2 / 'host-tools/llvm-mingw-lock.json']
    return {str(path.relative_to(NX2)): sha(path) for path in files}


def validate():
    manifest = json.loads((HERE / 'payload/manifest.json').read_text())
    if manifest['revision'] != REVISION or manifest['inputs'] != inputs():
        raise ValueError('FEX build inputs changed; run nx2/fex/build.sh')
    if sha(HERE / 'payload' / NAME) != manifest['sha256']:
        raise ValueError('Corrected FEX payload hash mismatch')
    for name, digest in manifest['licenses'].items():
        if Path(name).name != name or sha(HERE / 'payload/licenses' / name) != digest:
            raise ValueError('FEX license hash mismatch')
    return manifest


def build(source, binary, llvm):
    target = HERE / 'payload'
    target.mkdir(exist_ok=True)
    image = target / NAME
    subprocess.run([str(llvm / 'llvm-strip.exe'), '--strip-debug', '-o', str(image), str(binary)], check=True)
    data = image.read_bytes()
    pe = struct.unpack_from('<I', data, 0x3c)[0]
    if data[:2] != b'MZ' or data[pe:pe+4] != b'PE\0\0' or struct.unpack_from('<H', data, pe+4)[0] not in (0x8664, 0xa641):
        raise ValueError('Invalid ARM64EC PE image')
    info = subprocess.check_output([str(llvm / 'llvm-readobj.exe'), '--coff-imports', '--coff-exports', '--coff-load-config', str(image)], text=True)
    if set(re.findall(r'Import \{\n  Name: (.+)', info)) != {'ntdll.dll'}:
        raise ValueError('Unexpected FEX DLL imports')
    required = set(re.findall(r'^@ (?:stdcall|extern) (\w+)',
                   (NX2 / 'upstream/dlls/winebox64ec/winebox64ec.spec').read_text(), re.M))
    if not required <= set(re.findall(r'^  Name: (.+)$', info, re.M)):
        raise ValueError('FEX DLL exports do not match pinned Wine')
    if not re.search(r'CHPEMetadataPointer: 0x[1-9A-Fa-f][0-9A-Fa-f]*', info):
        raise ValueError('FEX DLL lacks ARM64EC metadata')
    licenses = target / 'licenses'
    licenses.mkdir(exist_ok=True)
    paths = {'FEX-MIT.txt': source / 'LICENSE', 'FEX-LLVM.txt': llvm.parent / 'LICENSE.TXT',
             'FEX-optparse.txt': source / 'Source/Common/cpp-optparse/LICENSE'}
    for name, license in [('fmt', 'LICENSE'), ('xxhash', 'LICENSE'), ('range-v3', 'LICENSE.txt'),
                          ('unordered_dense', 'LICENSE'), ('rpmalloc', 'LICENSE'),
                          ('tiny-json', 'LICENSE'), ('cephes', 'LICENSE')]:
        paths[f'FEX-{name}.txt'] = source / 'External' / name / license
    for name, path in paths.items():
        shutil.copyfile(path, licenses / name)
    softfloat = (source / 'External/SoftFloat-3e/include/SoftFloat-3e/softfloat.h').read_text()
    (licenses / 'FEX-SoftFloat.txt').write_text(softfloat.split('*/', 1)[0] + '*/\n')
    manifest = {'revision': REVISION, 'inputs': inputs(), 'sha256': sha(image),
                'size': image.stat().st_size,
                'licenses': {path.name: sha(path) for path in licenses.iterdir()}}
    (target / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    validate()
    print('Validated corrected ARM64EC FEX DLL:', manifest['sha256'])


if __name__ == '__main__':
    if sys.argv[1] == 'abi':
        target = HERE / 'build/abi'
        target.mkdir(parents=True, exist_ok=True)
        for path in (NX2 / 'upstream/horizon-wine/fex').glob('*.h'):
            shutil.copyfile(path, target / path.name)
        shutil.copyfile(HERE / 'nx2_trace.h', target / 'nx2_trace.h')
    elif sys.argv[1] == 'check':
        validate()
        print('Corrected FEX payload is current')
    else:
        build(*map(Path, sys.argv[1:4]))
