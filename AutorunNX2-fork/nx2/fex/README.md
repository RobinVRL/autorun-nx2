# Switch 2 FEX staging correction

Build.bat invokes build.sh after preparing LLVM-MinGW. This builds only
ARM64EC FEX, revision 395b132f346b1a45def246d10c52245edba1ef02, with the
pinned upstream horizon-wine/fex/horizon.patch and this folder's fixup.patch.

Fixups read instructions/registers from writable staging and keep RX addresses
for displacement calculations. A CMake path conversion supports MSYS linking.
No RO changes or WSL are needed.

Generated source/build outputs and payload live in ignored build/ and payload/.
Recipe/input hashes invalidate stale payloads. Unexpected source edits are not
reset. For an intentional upstream patch update use new NX2_FEX_SOURCE and
NX2_FEX_BUILD directories, retaining the existing ones for review. These
variables also allow reusing an isolated developer checkout.

run-tests.py SOURCE LLVM_BIN/x86_64-w64-mingw32-clang++.exe exercises the actual
emitter with coherent and separate staging, and reproduces the unfixed failure.
These are host instruction-encoding tests, not translated execution tests.

payload.py validates PE metadata, exports, imports and inputs, and preserves
licenses. Packaging overlays this single corrected DLL and its local manifest
record. Applying online upstream DLL updates would replace it; avoid that
during testing. See NX2-FEX-64-15.md for evidence and install instructions.

64-16 adds trace.patch and nx2_trace.h for bounded initialization diagnostics.
The DLL probes the optional trace extension through QUERY before calling the
appended slot 16. Existing v3 operations are retained; older runtimes reject
the diagnostic probe and receive no trace calls. Normal builds copy the pinned
ABI headers plus the shared trace header into build/abi. See NX2-FEX-64-16.md
for the confirmed console branch correction and remaining application crash.

64-17 adds startup.patch: the x86 return stub is allocated as RW data, written
before guest-code notification, and its following NTDLL redirection lookup is
checked. startup-test.cpp is populated with the actual source block by the
test runner and checks success/error paths using mocked calls. It does not
test console kernel permissions. See NX2-FEX-64-17.md for current evidence.
