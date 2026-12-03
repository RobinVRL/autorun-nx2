# Autorun NX2 on Eglantine

## Goal

Reproduce the 2709 Switch 2 guest stalls in Eglantine, then capture the faulting or stopped instructions so debugging can start. Keep testing local to the workspace. Avoid Daybreak, firmware changes, and security scans.

## Hardware reference

- PE32 reaches the native `RtlCreateHeap` call at `0xffe6a688` after both bootstrap probes return.
- PE64 reaches the ARM64EC loader handoff to `0xffefd568` even with 2709's direct loader entry.
- Both hardware runs arm the watcher. Neither records a stopped PC or guest success. The supplied Horizon trace is from PE32.

The reference logs and matching binaries are in `build/autorun-nx2-2709-development/switch/autorun-nx2/`.

## Emulator status (December 2 follow-up)

The local Eglantine checkout has an opt-in `EDEN_NX2_AUTORUN_RO=1` mode with an `ldr:ro` service override and handlers for commands 65010, 65011, and 65017–65019. The NRO startup table also now supplies the syscall-availability hints from the real homebrew loader. That resolved the `KUSER_SHARED_DATA` allocation's `errno=88` (`ENOSYS`) for **both PE32 and PE64**. The old 0x1359 service error is also gone.

The synthetic NRO startup configuration now provides an opt-in heap override, default 1024 MiB, configurable with `EDEN_NX2_AUTORUN_HEAP_MB` from 256 through 2048 MiB. Smaller heaps caused `errno=12` (`ENOMEM`) when the guest allocated dedicated executable backing for native DLL text. At 2048 MiB, the **PE32 test passes every earlier native-DLL allocation and actually executes past the hardware's RtlCreateHeap stall**:

- `[LDR NTDLL] stage=heap-call-enter func=0xffe6a688`
- `[LDR NTDLL] stage=heap-call-return heap=0x8090000`
- Native DLL attach completes, Wine enters x86 `LdrInitializeThunk`, and the later emulator exit is `0xc0000142` (`STATUS_DLL_INIT_FAILED`), with `[BOX64EXIT] eip=7bc4eefc` in x86 `ntdll.dll+4eefc`. There is still no guest success line.

The **PE64 test also matches the hardware handoff marker** `[PE HANDOFF] arm64ec code=0xffefd568` and `[PE WATCH] armed`. At 2048 MiB the emulator can still fail allocation of native executable backing for `libarm64ecfex.dll`. At **1536 MiB**, after fixing the startup process handle (libnx config entry **10**, not 2), the extended syscall hints (entry **17**, not 13), and the `Stack` section-alias eligibility for same-process Autorun mapping, PE64 **loads libarm64ecfex.dll, continues beyond the handoff, and stalls**. The `10s` and `15s` snapshots both show guest thread `4w` stopped at **`libarm64ecfex.dll+0x2150`**, stack `0x8014e840`, LR `libarm64ecfex.dll+0x214c`. Disassembly of the deployed ARM64EC DLL places this location at `LogMan::Msg` adjacent to the `LookupCache` constructor's allocation-failure/assert branch. It suggests checking the FEX JIT allocation return and assertion path, not treating this PC alone as proof of the precise underlying failure. The console never writes a guest success line. Hardware evidence still lacks a corresponding PC, so only the handoff boundary and subsequent no-frame stall have been matched, not equivalence of the actual stalled instruction.

The paired 2709 `wine-nx-runtime.nro` and DLLs were not changed. Eglantine's revised CLI rebuilt and linked successfully at `build/eglantine-compat-build/bin/eden-cli.exe`. The bounded runner preserves evidence in per-run directories:

- PE32 at the 2048 MiB setting, repeated after all SVC changes: `build/eglantine-2709-test/compat-pe32-20261202-124926-109/`.
- PE64 at the 1536 MiB setting with reproducible FEX stall snapshots: `build/eglantine-2709-test/compat-pe64-20261202-124845-845/`.
- PE64 at the 2048 MiB setting that still failed executable backing: `build/eglantine-2709-test/compat-pe64-20261202-122748-317/`.
- Initial `ENOSYS` reference: `build/eglantine-2709-test/compat-pe32-20261202-120929-909/`.

From PowerShell in `build/eglantine-2709-test/`, repeat each bounded run with:

```powershell
$env:EDEN_NX2_AUTORUN_HEAP_MB = '2048'
powershell -NoProfile -ExecutionPolicy Bypass -File .\run-compat-smoke.ps1 -Guest pe32 -TimeoutSeconds 30
$env:EDEN_NX2_AUTORUN_HEAP_MB = '1536'
powershell -NoProfile -ExecutionPolicy Bypass -File .\run-compat-smoke.ps1 -Guest pe64 -TimeoutSeconds 30
```

The local GDB stub was tested with the exact matching `build/nx2-2709-dev-link/wine-nx-runtime.elf`: NRO base, `main`, and `wine_nx_start_arm64ec_thread` instruction bytes matched the running NRO. A software breakpoint at `main` fired, but continuing with GDB led to an unrelated early emulator memory-access stop, before the standard guest logging started; a later breakpoint at `0xffefd568` could not be installed before that DLL was mapped. The debugger-on configuration was restored after the test. Do not interpret those exploratory GDB stops as guest Windows faults.

## Next debugging step

The 2710 local test runtime resolves the PE64 FEX allocation range conflict.
Wide-host FEX requests an address at or above 4 GiB via `NtAllocateVirtualMemoryEx`.
The Switch 2 runtime previously capped that request below 4 GiB. It now intersects
explicit high ARM64EC read/write reservations with the Horizon stack region,
where `MapMemory` can back the allocation. Ordinary guest allocations retain
their low-address bounds.

At the same 1536 MiB setting, Eglantine with 2710 advanced past the FEX stall
and reached a later `kernel32.dll` executable-backing failure (`ENOMEM`).
See `build/eglantine-2709-test/compat-pe64-20261202-174051-498/`.
The 2048 MiB PE32 regression again returned a heap at `0x8090000` and then
exited with `0xc0000142` at the previous x86 loader location. See
`build/eglantine-2709-test/compat-pe32-20261202-174137-562/`.
The new NRO is `build/nx2-2710-dev-link/wine-nx-runtime.nro`. The paired 2709
binaries remain available for comparison.

The supplied 2710 Switch 2 logs still end at `RtlCreateHeap` entry for PE32
and the ARM64EC loader handoff for PE64. The PE64 Horizon trace ends at the
stack commit. Neither hardware log captures a watcher snapshot, and the PE64
log does not show the FEX allocation reached in Eglantine.

### kaiHEN comparison

The 2710 physical trace records successful RX publication for both ntdll
text ranges and a successful commit for the PE64 startup stack. In the local
kaiHEN RO source, RX publication borrows the backing through the kernel and
sets its permissions. Wine cleans the writable aliases and invalidates the
instruction cache when publishing the RX alias. Eglantine handles the same
operations in its emulated page table and CPU translator. A successful map
therefore narrows the investigation to the physical execution of the published
pages and the later handoff, with no evidence of an RO command failure so far.
The local kaiHEN RO session regression passed using mocked kernel calls.
The 2710 logs do not identify the exact RO revision installed on the console.

### Additional Eglantine heap settings

At 1792 MiB, 2710 reached the ARM64EC handoff and then failed executable
backing preparation for `libarm64ecfex.dll` with `ENOMEM`. At 1664 MiB with
verbose tracing, it completed several `NtAllocateVirtualMemoryEx` calls
after the handoff and again advanced to `kernel32.dll`, where executable
backing preparation failed with `ENOMEM`. Neither run wrote the guest
success line. The executable-backing failure can occur at different DLLs
as the emulator heap setting changes.

Evidence is in `build/eglantine-2709-test/compat-pe64-20261202-175341-861/`
and `build/eglantine-2709-test/compat-pe64-20261202-175425-115/`.

The local 2711 diagnostic build distinguishes backing metadata failure from
dedicated-page allocation failure. At 1664 MiB it reproduced the latter
twice for the `0x60000`-byte `kernel32.dll` text span, with `heap_free=0x608c0000`
(1544.75 MiB) on both attempts. The linked runtime routes `aligned_alloc`
through libounce's mimalloc. The free-heap count describes aggregate available
space and does not guarantee a particular aligned allocation can succeed.
Evidence is in `build/eglantine-2709-test/compat-pe64-2711-1664/`.

The 2712 test adds an arena fallback that keeps the original allocation for
cleanup and lends only a complete 2 MiB-aligned span. Its host regression
passed with the aligned allocator forced to fail. At 1664 MiB, 2712 passed
the earlier dedicated-backing failure and initialized NLS. PE64 then stopped
at `0x8037ef3c` in all three stall samples. Subtracting the logged NRO base
`0x8025f000` and symbolizing the matching ELF resolves the PC to the `brk`
in `wine_nx_fex_continue_context`. The stack goes through
`horizon_continue_context`, `signal_set_full_context`, `NtContinueEx`, the
syscall dispatcher, and ARM64EC `LdrInitializeThunk+0xcc`. This is later
than both the 2710 simulator failure and the last hardware marker.
See `build/eglantine-2709-test/compat-pe64-2712-1664-180134/`.

The 2712 verbose trace confirms that `NtContinueEx` is restoring the
native `RtlUserThreadStart` entry (`PC=0xffefd534`, `SP=0x80150000`,
`X18=0x8001a000`). The 2713 Switch 2 runtime uses its direct resume only
for that aligned native function entry, where x17 is scratch. The ARM64EC
context checks and compiled FEX exception regressions passed. Eglantine at
1664 MiB advanced past the 2712 `BRK` and created the PE64 output file,
which was still empty at the end of the run. The later samples contained
changing guest PCs. An emulator stack-page permission request also
returned `0xd401`. Neither observation identifies the next failure alone.
See `build/eglantine-2709-test/compat-pe64-2713-1664-180517/`.

### Build 2713 with kaiHEN JIT publication in Eglantine

PE64 at 1664 MiB wrote the expected CreateFile/WriteFile/CloseHandle proof
and exited with status zero once Eglantine implemented RO command 65015
for both RO-owned RX mappings and executable aliases created through
`svcControlCodeMemory`. Evidence: `build/eglantine-2709-test/compat-pe64-2713-publish-codeout-181100/`.

PE32 at 2048 MiB with the same emulator and NRO returned from
`RtlCreateHeap` at `0xffe6a688` with heap `0x8090000`. The native loader
successfully attached `libwow64fex.dll` and `wow64win.dll`. The x86 startup
still exited with `STATUS_DLL_INIT_FAILED` and a saved EIP of
`ntdll.dll+0x4eefc`. The EIP is a register snapshot at termination, and
identifying the initialization routine that produced the status requires
additional loader evidence. See `build/eglantine-2709-test/compat-pe32-20261202-181242-671/`.

The physical trace still lacks a stopped PC at the PE64 handoff. A full
physical Switch 2 run remains pending.

Disassembly of the staged PE32 DLLs identifies the saved x86 EIP as
`RtlUserThreadStart`, before its first stack store. The native
`libwow64fex.dll` has a matching explicit termination path in
`FEX::Windows::InitCRTProcess+0x12c`: when `HorizonInitialize` returns false,
it calls `NtTerminateProcess(-1, 0xc0000142)`. The runtime trace matches this
sequence after native `wow64win.dll` loads, with no intervening
`NtQueryVirtualMemory` dispatcher entry. In the deployed DLL,
`UnixLib::Init` looks up `__wine_unix_call_dispatcher` before issuing the
Unix library handle queries. The native ntdll on disk exports that symbol.
The next run needs to capture which ntdll module handle the FEX lookup
uses and the returned dispatcher address to confirm where setup fails.

The verbose trace records a nonzero native PE Unix dispatcher
(`0x806d5a84`) before WOW64 startup. FEX resolves the dispatcher separately
through `GetModuleHandleW` and `GetProcAddress`, which call the native PE
`LdrGetDllHandle` and `LdrGetProcedureAddress`. A useful diagnostic must
capture both lookup statuses and the module base, even if the Unix bridge
is unavailable. The available FEX build at `build/fex-nx2-new/` produces
ARM64EC only. A separate `aarch64-w64-mingw32` build is required to produce
the native ARM64 `libwow64fex.dll` used by this PE32 run.

The staged binaries passed `check_fex_contract.py --loader-index-abi v2`.
The check resolved all 129 WoW64 FEX imports and verified its 22 CPU
exports, alongside the ARM64EC imports, exports, and machine types. This
checks the DLLs on disk. The dynamic ntdll lookup during FEX startup
still needs a live trace.

The native ARM64 diagnostic build confirmed the first failing call.
`LdrGetDllHandle(L"ntdll.dll")` returns `STATUS_DLL_NOT_FOUND`
(`0xc0000135`) with a null module handle. FEX then passes that null handle
to `LdrGetProcedureAddress` and gets the same status. The failure precedes
both Unix-library handle queries and the allocator ABI check. The
instrumented DLL passed the binary contract check with 130 imports, and
the staged original DLL was restored and hash-verified after the test.
See `build/eglantine-2709-test/compat-pe32-20261202-183138-280/nx2-pe32-smoke_verbose.log`.
