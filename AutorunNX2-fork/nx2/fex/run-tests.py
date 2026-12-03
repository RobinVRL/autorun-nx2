"""Exercise the actual FEX emitter with stale RX and independent writable bytes."""
from pathlib import Path
import subprocess
import sys
import tempfile

source, compiler = map(Path, sys.argv[1:3])
here = Path(__file__).resolve().parent
header = source / 'CodeEmitter/CodeEmitter/Emitter.h'
fixed = header.read_text()
broken = fixed.replace('*WritableAddress(Instruction) &', '*Instruction &')
broken = broken.replace('DestReg(WritableAddress(Instructions)[0])', 'DestReg(Instructions[0])')
assert broken != fixed, 'corrected fixups missing from FEX source'
with tempfile.TemporaryDirectory(prefix='nx2-fex-labels-') as folder:
    folder = Path(folder)
    include = folder / 'include/CodeEmitter'
    include.mkdir(parents=True)
    (include / 'Emitter.h').write_text(broken)
    common = [str(compiler), '-std=c++20', '-O2', '-static', '-DFEX_HORIZON']
    common += ['-I' + str(source / directory) for directory in
               ('FEXCore/include', 'CodeEmitter', 'FEXHeaderUtils', 'External/fmt/include')]
    common += ['-I' + str(here)]
    for name, extra, expected in [('unfixed', ['-I' + str(folder / 'include')], False),
                                  ('fixed', [], True)]:
        binary = folder / (name + '.exe')
        subprocess.run(common[:1] + extra + common[1:] + [str(here / 'test.cpp'), '-o', str(binary)], check=True)
        result = subprocess.run([str(binary)], check=False)
        if (result.returncode == 0) != expected:
            raise RuntimeError(f'{name} emitter regression test returned {result.returncode}')
        print(f'{name}: ' + ('PASS' if expected else 'reproduced original corruption'), flush=True)
    module = (source / 'Source/Windows/ARM64EC/Module.cpp').read_text()
    begin = module.index('#ifdef FEX_HORIZON\n  // This is x86 data consumed by FEX')
    end = module.index('  FEXCore::Allocator::HorizonTrace(NX2_TRACE_DISPATCH_RESOLVED', begin)
    end = module.index('#endif', end) + len('#endif')
    harness = (here / 'startup-test.cpp').read_text().replace('// STARTUP_UNDER_TEST', module[begin:end])
    test = folder / 'startup.cpp'
    test.write_text(harness)
    binary = folder / 'startup.exe'
    subprocess.run([str(compiler), '-std=c++20', '-O2', '-static', '-DFEX_HORIZON',
                    '-I' + str(here), str(test), '-o', str(binary)], check=True)
    subprocess.run([str(binary)], check=True)
