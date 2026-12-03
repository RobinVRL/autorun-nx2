# Autorun NX2 — verified status (2026-12-03)

**2714 PE32 WoW64 loader-hash fix (source; not yet run in Eglantine or on
hardware).** The confirmed 2713 Eglantine PE32 failure (libwow64fex
`InitCRTProcess` → `HorizonInitialize` → `GetModuleHandleW(L"ntdll.dll")`
→ PE `LdrGetDllHandle` = `STATUS_DLL_NOT_FOUND`, then exit `0xc0000142`)
has a source-proven cause. `wine_nx_bind_loader_indexes_v2` makes the PE
ntdll search the native loader's `hash_table`, but the two sides bucketed
names with different `RtlHashUnicodeString` algorithms: the native shim in
`horizon-wine/source/ntdll_pe_compat.c` used djb2 (seed 5381, ×33), and the
PE ntdll uses Wine's x65599 with upper-case folding. The native loader
inserted `ntdll.dll` into bucket 13, and the PE lookup probed bucket 20.
`LoadLibrary`-style loads survived because they fall back to the full-path
`InLoadOrderModuleList` walk; `LdrGetDllHandle` passes `find_loaded=TRUE` and
stops after the basename miss. The shim now computes Wine's x65599 value
with ASCII upper-casing, which matches the PE ntdll before and after
`locale_init` for ASCII names. The same fix is applied to
`AutorunNX2-fork/nx2/production-v2-source`. The new
`horizon-wine/tests/check_loader_hash_parity.py` compiles both unmodified
production function bodies. It passes with the fix and reproduces the
13/20 bucket split on the 2713 shim. `check_loader_indexes.py` replaces the
hash with its own x65599 stand-in, so it could not detect this mismatch.
Build marker: `nx2-loader-hash-2714-dev`. Only the NRO changes. The pinned
ARM64X `system32/ntdll.dll` is unchanged. Next: rebuild the NRO and rerun
the Eglantine PE32 test (2048 MiB) and the PE64 test (1664 MiB, as a
regression check, because the PE side can now find natively loaded modules
by basename). Hardware still needs a 2714 run with a stopped-thread capture
for the PE32 `heap-call-enter` and PE64 ARM64EC handoff stalls.

**2709 Switch 2 hardware result.** The returned NRO and ARM64X DLL match
the packaged 2709 SHA-256 hashes, and both verbose logs identify
`nx2-pe64-direct-loader-2709-dev`. PE32 again returns from the two native
bootstrap probes and stops at `heap-call-enter`. PE64 again stops at the
ARM64EC loader handoff with the direct entry enabled. Removing the synthetic
BRK and kernel exception return was insufficient to advance PE64. The only
supplied Horizon trace belongs to the PE32 startup sequence and ends at a
successful image mapping. Both logs record `[PE WATCH] armed`; neither
records a snapshot, pause error, exception, or guest success. The first
stopped PC for each guest is still unknown.

Disassembly of the returned DLL identifies the earliest stack and image-data
accesses for the next context capture. PE32 first stores to the host stack at
`0xffe6a68c`, then reads the image debug flag at `0xfff901d8` from
`0xffe6a6a8`. PE64 first stores to the guest stack at `0xffefd568`, then
loads the ARM64EC initialization slot at `0xfff917b0` from `0xffefd57c`.
The two stack mappings differ, while both image-data accesses use the same
low `.data` region. These are instruction addresses from the paired image,
not captured fault PCs. PE32's first allocation stub loads its patched
dispatcher pointer via a relocated literal before entering the ELF bridge.

With Unicorn 2.1.4 loaded from the workspace build directory, the returned
2709 PE32 image at `0xffe30000` completes `RtlCreateHeap` through the real
bootstrap and dispatcher assembly with two mocked allocation calls. A
subsequent `RtlAllocateHeap` returns memory that passes a write/read check.
An isolated probe of the ARM64EC entry at the same base, using the PE64
log's stack, TEB and CPU-area addresses, reaches the ARM64EC
`NtAllocateVirtualMemory` syscall stub at `0xffef9d70` after 593 instructions.
The ARM64EC probe uses the native view of the paired image and stops before
dispatcher entry. These host results prioritize checking both live allocation
stubs and their dispatcher slots. The five compiled FEX exception cases also
pass under Unicorn. None of these runs exercises Horizon kernel services.

The paired DLL's version-1 ARM64X dynamic fixups change its exported
`__wine_syscall_dispatcher` RVA from `0x1617e8` in the native view to
`0x165028` in the AMD64/ARM64EC view. Both locations match the loads in
their `NtAllocateVirtualMemory` stubs. The runtime resolves the export
after mapping each view, so the on-disk export and stub layouts agree.
The contents of the PE64 slot and the actual execution PCs at the console
stall are still unobserved.

**2708 development candidate awaiting Switch 2 smoke results.** The 2707
verbose/profiler logs show the PE watcher armed in both runs, without a
snapshot. PE32 ends at `heap-call-enter` and PE64 ends at the ARM64EC handoff,
with the PE stack commit as its last Horizon trace event. The dispatcher’s
profile counters are sampled in batches of 64 and exclude
`NtReadVirtualMemory`. A zero count cannot establish that no call entered
the dispatcher. The verbose trace also begins after service validation.

The 2708 PE watcher serializes pause/read/resume with the profiler and
keeps its pending capture when the lock is busy. The general stall reporter
uses a nonblocking acquisition so it cannot wait on the profiler between PE
polls. `build/autorun-nx2-2708-development.zip` contains the incrementally
linked `nx2-pe-watch-profile-2708-dev` NRO and the pinned ARM64X DLL. The
package validator verified the build marker, NRO header, DLL guard and
payload hashes. The watcher regression, production ELF dispatcher BTI check,
ARM64EC context handoff fixture, and ARM64EC syscall cross-assembly checks
passed. The Unicorn check could not run in the Windows Python environment
because the Unicorn module is unavailable. Both physical guest stalls remain
open pending new smoke logs or guest-written success files.

**December 2 continuation: first PE32 heap-backend integration regression (no release).**
Added `nx2/check-pe32-first-heap-vm.py`, which compiles the *actual production*
`horizon.c` backing allocator, `map_backing_at_locked`, map/unmap/permission
adapters, and `horizon_pool.h` against deterministic mocked Horizon services.
It exercises the first 64 KiB low-address RO guest-data allocation and local
RW stack-region mapping, 2 MiB-aligned backing arena, reservation/metadata
lifecycle, rejected guest-data mapping and metadata-failure rollback. PASS.
Existing `check-wine-vm-backend.py`, `check-pe-heap-syscall-stage.py`, PE
watchdog, five compiled FEX exception cases and read-only evidence collector
all PASS. The first native PE32 heap allocation backend did not reproduce a
source-proven fault; mocked Horizon services do not establish what happened
in the physical kernel. Source and binary PE64 FEX exception/return audit
also found no new execution defect. Neither PE32 RtlCreateHeap return nor
PE64 ARM64EC loader entry can be claimed fixed without a real console
stopped PC/SP/LR/X18 (and fault ESR/FAR or SVC results). The original
paired **2706** ZIP and strict-pinned ARM64X DLL are unchanged; **2707**
remains an unreleased thread-watch development candidate. The physical
2706 evidence collection step is still OPEN.

**December 2 follow-on: 2707 native watcher thread-routing DEV candidate (not a release).**
`upstream/horizon-wine/source/runtime.c` now arms the PE stopped-thread
watchdog against the *thread actually entering the PE boundary*, instead of
unconditionally sampling the main launcher thread captured when the watcher
started. The target handle is published with the start tick; a watcher uses a
local handle for pause, context read, and resume; unrelated threads cannot
cancel another handoff; and a new handoff replacing an old one cannot cause
the watcher to resume the wrong native thread. This fixes a source-proven
thread-selection problem for **secondary** native PE entries. The PE64 smoke
startup currently calls `wine_nx_start_arm64ec_thread()` from the *main*
runtime thread, so this is **not evidence** of a fix for its first physical
ARM64EC loader stall or for the PE32 heap stall. No hardware 2706 logs exist.

The existing `nx2/check-pe-handoff-watch.py` production-extracted executable
regression now tests non-main thread 8, cancellation by unrelated thread 7,
replacement while thread 7 is paused (resume must use the local handle),
pause/context retries and unavailable services. All PASS. The actual NX2
production runtime cross-build produced a **development-only** `build/upstream-nx2-audit/wine-nx-runtime.nro`
with marker `nx2-pe-watch-thread-2707`, SHA-256
`3C10796AB6F9001CF1062368BA958B49604512139172159ACC1C6AAFFBF898EE`.
The five compiled FEX exception cases, compiled-ELF syscall BTI, PE bootstrap
ABI, ARM64EC preloader and SD evidence collector regressions also PASS.
This 2707 binary was **not** packaged/deployed as a new release: the user's
requirement is to avoid diagnostics-only releases without a substantive
guest execution correction. The newest supported paired release remains
`build/autorun-nx2-pe-watch-retry-2706.zip` (SHA-256
`F9DDD20154F7E5218CA4DEE11878C2F2808A6EB97D3EBC522F97753C19CBDCE5`),
with strict-pinned DLL guard unchanged. The code's source status is now 2707
development, but the stage and paired deployment ZIP are still 2706.

Other source checks: the launcher sets `wine_nx_console_active = 0` before
running the chosen program; direct startup defaults to
`wine_nx_console_quiet = 1`. Accordingly, `log_line()` normally cannot drive
`consoleUpdate(NULL)` between `stage=heap-call-enter` and the PE heap call
in those startup paths. Production-binary PE32 syscall stub/dispatcher and
PE64 FEX BRK/exception-return instruction review found no further provable
execution flaw without the physical PC/SP/LR/X18, ESR/FAR and first syscall
or exception trace. The physical 2706 run remains an open dependency.

**December 2 continuation: console evidence collection hardened (no binary release).**
The production read-only collector `nx2/collect-console-evidence.ps1` now
includes the physically observed `switch/autorun-nx2/logs2/` layout and the
two guest-written proof files `drive_c/autorun-nx2-pe32.log` and
`drive_c/autorun-nx2-pe64.log`, in addition to its prior runtime log paths.
Without these additions an actual 2706 guest-entry result could be left out
of the evidence ZIP. `nx2/check-console-evidence-collector.ps1` tests a
simulated SD containing *only* logs2 and the two guest outputs, verifies
the captured 2706 marker and watch count, checks the original SD files remain
byte-identical, and proves an existing evidence ZIP cannot be overwritten.
The executable collector regression, PE handoff watchdog, five compiled FEX
exception cases and production-ELF syscall BTI tests all PASS. The verified
2706 paired ZIP and protected DLL remain unchanged; no newly generated
2706 hardware smoke logs or successful Switch 2 Windows guest execution
have been observed. The next step remains a real console PE32+PE64 run and
collection to `build/autorun-nx2-2706-console-evidence.zip`.

**2706 watchdog retry release, December 2 (host-verified; physical run pending).**
The newest paired archive is `build/autorun-nx2-pe-watch-retry-2706.zip`
(12,235,517 bytes; SHA-256
`F9DDD20154F7E5218CA4DEE11878C2F2808A6EB97D3EBC522F97753C19CBDCE5`).
The packaged NRO is `build/autorun-nx2-pe-watch-retry-2706.nro`
(34,058,288 bytes; SHA-256
`FD28574C191E7CC94CB33CC9494DF3EE0CC77E2374B40140D59434AB0F3EE29E`),
with build marker `nx2-pe-watch-retry-2706`. Its unchanged strict-pinned
ARM64X system32/ntdll.dll is 2,293,760 bytes, SHA-256
`FB35ABB7D6D88B2B568D549862E5FB2EE0DF0444022BC79EAA5CDB632B0E4566`.
The ZIP contents (NRO, DLL, README and SHA256SUMS) were read back and verified
against both binaries' SHA-256; 2705's original release was preserved.

New source-backed capture correction in `upstream/horizon-wine/source/runtime.c`:
the old PE watcher consumed its one-shot deadline *before* attempting
`svcSetThreadActivity` and `svcGetThreadContext3`. A transient pause or context
failure could therefore lose the only PC observation. The 2706 watcher preserves
the pending snapshot across up to three failed pause attempts, logs the fourth,
retries an unsuccessful context read up to four times while the target is
paused, restores the target thread to runnable before logging, and rejects a
snapshot whose handoff was cancelled or replaced. The production-extracted
fixture `nx2/check-pe-handoff-watch.py` now covers recoverable/unrecoverable
pause and context failures, resume retry, cancellation and unavailable services.
The full NX2 NRO cross-build, ARM64EC five-case executable FEX regression,
PE native bootstrap ABI, ARM64EC preloader reporter and compiled-ELF dispatcher
BTI checks all passed. This is a **snapshot reliability fix**, not evidence
of the cause or resolution of the PE32 heap/PE64 loader stalls; no physical
2706 PE32/PE64 execution log is present. The read-only SD evidence collector
`nx2/collect-console-evidence.ps1` defaults to this 2706 marker and output
`build/autorun-nx2-2706-console-evidence.zip`; its host self-test collected
seven old logs, correctly marked them stale, and deleted only the test archive.
Run the two real smoke executables on Switch 2 with the paired 2706 ZIP and
collect PC/SP/LR/X18/ESR/FAR and `[PE WATCH]`/`[AMD64 PRELOADER]` evidence
before claiming Windows guest execution or issuing root-cause code changes.

**December 2 continued investigation (new executable regression, no new release).**
`nx2/check-fex-context-restore-unicorn.py` now builds the real
`upstream/horizon-wine/source/fex_context.S` AArch64 assembly, links its
exception-entry dependencies, and runs the synthetic BRK restoration,
registered FEX exception-capture, and first-fault preloader paths in Unicorn.
It exercises five distinct cases: armed/unarmed restore, initial/nested capture,
and a first preloader fault without a registered FEX exception slot. All PASS with actual
register/memory assertions for x0-x29, PC/SP/LR, q0-q31, FPCR/FPSR,
exception ESR/FAR, preserved context, preloader stage, first-fault snapshot
fallthrough, and both `svc #0x28` handoffs. Previously passed preloader, dispatch BTI and PE watchdog checks
also passed again. The emulator stops at SVC, so success does **not** verify
Horizon delivery, guest execution after SVC or real PE64 application startup.
Neither released runtime binary nor protected DLL was changed; the paired
2705 SHA-256 remains
`A66E13A26F888AD5065D83F0EB9F00DE62558D0CA941155486DA4161E852DFEE`.
There are still no physical 2705 logs or source-proven corrections for the two
runtime stalls. A loader trace marker such as `stage=heap-call-enter` is also
written before `runtime.c:log_line()` can call `consoleUpdate(NULL)` on the
main thread; it is not unambiguous proof that the immediately following native
call was entered. The 2705 physical thread PC/ESR evidence is needed before
altering execution or console rendering paths on that basis.

**2705 follow-up, December 2 (hardware dependency).** Verified existing
`build/autorun-nx2-pe-watch-boundary-2705.zip` and NRO SHA-256 match the
original release. No new physical 2705 smoke runs, fault PC/ESR/FAR or watcher
messages are present in the shared workspace. A fresh source/binary audit of
PE32 confirmed that the native `RtlCreateHeap` first reserve+commit and later
bins allocation take the intended Wine virtual-memory paths, while the host
emulator deliberately replaces the actual Horizon memory syscalls. A further
review of native code landing instructions found that neither the passing
RtlGetCurrentPeb PE export nor the heap PE export begins with BTI; the passed
leaf test therefore does not establish a heap-only BTI issue. There is still
no source-proven correction for the remaining physical execution stalls.

Added a read-only `nx2/collect-console-evidence.ps1` helper to collect logs
and installed NRO/DLL hashes from a mounted Switch SD card into
`build/autorun-nx2-2705-console-evidence.zip`. It checks for the 2705 runtime
marker, warns about stale logs and counts `[PE WATCH]` and
`[AMD64 PRELOADER]` lines. A host test against the preserved 2704 log tree
collected seven logs and correctly flagged the absent 2705 marker. This tool
does not modify the SD card. Hardware testing and a return of the generated
evidence archive remain a necessary external action; 2705 has not been
demonstrated to execute genuine Windows games.

**2705 PE handoff watcher guard visibility (December 2, host build).** The
2704 physical tests remained silent about `[PE WATCH]` despite the successful
stall-watcher startup; without a watch entry marker it was impossible to tell
whether the PE entry path armed a snapshot or silently rejected it. Build
`nx2-pe-watch-boundary-2705` logs an explicit watcher-active/handle-mismatch
reason or an `[PE WATCH] armed` marker at each PE boundary, before entering
PE32 native heap or the PE64 FEX handoff. Existing permission-hint checks,
250 ms pause/context sampling, resume-before-log, and protection safeguards
remain in place. This is a capture-path correction, not proof of a fixed PE
heap or ARM64EC execution defect. The production watchdog fixture passed its
timing, mismatch and unavailable-service cases. NX2 NRO full cross-build,
compiled-ELF BTI test, FEX preloader and ARM64EC handoff regressions passed;
actual paired PE ntdll RtlCreateHeap returned after 3,746 instructions and
two mocked syscalls in the host emulator. NRO SHA-256:
`4ECF8004FB48959A7C45751B714779E5D93A4E5AFFAE23B68EA721C49432B993`.
The verified paired development archive is
`build/autorun-nx2-pe-watch-boundary-2705.zip`, SHA-256
`A66E13A26F888AD5065D83F0EB9F00DE62558D0CA941155486DA4161E852DFEE`,
including the pinned ARM64X system32 ntdll.dll, README and SHA256SUMS.
The strict existing DLL hash checks are preserved; the historical 2688
binary-required guard fixture could not run because its reference file is
absent from this workspace. No new console execution of 2705 has occurred.
Collect `[PE WATCH]` armed, mismatch, unavailable or context result in both
smoke logs, `[AMD64 PRELOADER]` if present, and crash PC/ESR/FAR if available.
Do not substitute a guard-mismatch message for a stopped-thread PC.

**2704 physical result and paired deployment (December 1).** The preserved
2704 PE32 and PE64 smoke logs in
`build/autorun-nx2-pe-bti-2704-nro-only/switch/autorun-nx2/` identify
`nx2-pe-bti-bridges-2704`. PE32's real `RtlGetCurrentPeb` and
`RtlInitUnicodeString` both returned correctly, but the real
`RtlCreateHeap` call still stops before the first traced syscall or heap
return. PE64 still stops after `continuing ARM64EC loader context`.
Neither executable has demonstrated guest startup on physical Switch 2.

The cross-build was rerun from the current tree and reproduced NRO SHA-256
`7EF00EA87EBF6206A9FC52BA20D2A747F5A68701D0445E95778E4B01E001193B`.
The real packaged PE `ZwClose` and `ZwAllocateVirtualMemory` stubs put the
syscall index in x8, save x30 in x9, and branch through the patched x16
dispatcher without clobbering the saved caller LR. The actual compact ARM64X
PE DLL passed the v2 binder, relocation and unwind validators and the host
Unicorn RtlCreateHeap probe with the production assembly dispatcher (two
mocked allocations, two matching syscall calls). This does not reproduce the
on-device stop. The paired development ZIP, with only the NRO and verified
source-matched system32/ntdll.dll plus instructions/checksums, is
`build/autorun-nx2-pe-bti-2704-paired.zip`, SHA-256
`31B5E830611C84D4A4F4E6620D2653DE0F5E769E3C4F18970CFCFF021AF29FEF`.
Its DLL SHA-256 is
`FB35ABB7D6D88B2B568D549862E5FB2EE0DF0444022BC79EAA5CDB632B0E4566`.
The installed generic horizon-dlls ntdll is not interchangeable with this
verified binary. The package does not touch kernel, RO or kaiHEN; console
execution still needs a stopped-thread PC/ESR/FAR or equivalent first-fault
evidence to isolate the remaining failures.

**2703 native PE preflight (December 1).** Before creating the native PE
heap, the Switch 2 loader now calls the paired ntdll's `RtlGetCurrentPeb`
and `RtlInitUnicodeString` with a null source. The calls separate native
entry and the x18 TEB read from use of a PE stack frame. Each phase is
logged and mismatches stop startup. Both real exports returned the expected
results through the production AArch64 thunk in a host emulator at the 2702
address layout. The watchdog, bootstrap ABI and heap syscall trace checks
passed. The full NRO was rebuilt and staged as
`switch/autorun-nx2/wine-nx-runtime.nro`, marker `nx2-pe-preflight-2703`,
SHA-256 `d9f9f8690bd46694198f1f24498433b48d20ae816eda54128e61077b49a6b890`.
Physical verification is pending.

**2702 physical PE32 result (December 1).** The logs confirm the main thread
changed from priority 44 to 59 before the first native PE call. Startup
still stopped at `heap-call-enter`, with no recorded syscall, return,
exception, or watchdog snapshot. Verified copies are in
`build/hardware-evidence-2702/20261201-user-supplied/`.

**2702 WoW64 startup scheduling (December 1).** The Switch 2 runtime now
applies the existing priority-59 transition before the native WoW64 loader
can enter PE ntdll. Previously it happened after that loader returned, leaving
the watcher and same-core workers at lower priorities during the observed
stall. The runtime checks the loader's syscall hints before the transition.
The heap entry marker now follows watchdog arming, and watchdog and PE ntdll
lines are flushed immediately. The startup ordering regression, watchdog,
bootstrap ABI and heap syscall trace checks passed. The full NRO cross-built
and was staged in `switch/autorun-nx2/wine-nx-runtime.nro`.
Build marker `nx2-wow64-scheduler-2702`, SHA-256
`8e9c2ad4b6c5c06219972a0dd4157a5eca4595a9eeb051fc46d20277fc9de1b1`.

**2701 physical PE32 result (December 1).** The launcher and smoke logs
identify `nx2-pe-watch-2701` and capture the same run. The runtime reports
that the stall watcher started. The smoke test loads all four native WoW64
modules and enters PE ntdll's `RtlCreateHeap` at `0xffe6a688`. Neither log
contains a heap return, heap syscall trace, exception report, or watchdog
snapshot. The physical startup stall remains. Verified copies are in
`build/hardware-evidence-2701/20261201-user-supplied/`.

**2701 watchdog correction (November 30).** Both supplied 2700 logs stop at
`stage=heap-call-enter` with no watchdog snapshot. The user reported the
Switch 2 closed the software with its generic error screen. Verified copies
of the two logs are in `build/hardware-evidence-2700/20261130-user-supplied/`.

The 2700 startup watchdog and the general stall reporter could invoke
`svcSetThreadActivity` or `svcGetThreadContext3` without checking the
loader's syscall availability hints. 2701 shares the profiler's existing
availability check and reports when snapshots are unavailable. The host
regression reproduced the unguarded pause and passes with either service
absent. The Switch 2 cross-build and ZIP verification passed.
The overlay for the existing install is `build/autorun-nx2-2701-pe-watch.zip`
with SHA-256 `5352bcd0960fe49f9ba5b98a41b00e9316b58bcec7fd74abb920668266e1941e`.
It includes the 2701 runtime and its paired ARM64X `ntdll.dll`.
Whether the watchdog contributed to the 2700 close is unknown. The
2701 physical result above confirms the PE startup stall persists.

**2700 startup watchdog (November 30).** The general stall watcher waits
for several frame intervals. The PE32 main thread also joins its registry
after the native heap call that stalls. The NX2 watcher now arms at the
PE32 heap call or the PE64 context handoff and attempts one main-thread
snapshot after 250 ms. The `[PE WATCH]` line records PC, SP, LR and x18,
or the failed thread API and result. It resumes the thread before logging.

The production watchdog fixture passes timing, cancellation, context-read
failure and resume-retry checks. The Switch 2 cross-build passed. On the
host, the native ARM64 view of the paired ntdll reached the heap allocation trace
in the compiled runtime ELF at the observed PE32 addresses with synthetic
TLS and guest memory. This test stops before Horizon allocates any pages.
The physical PE startup stall remains unresolved.

The `build/autorun-nx2-2700-pe-handoff.zip` overlay selects the PE32 smoke
program on the existing 2699 installation. The NRO and ZIP payload and CRC
checks passed. ZIP SHA-256 is
`56038904aca2b410c6487a58219a97ffc8bc24483962d5b2422e62701886f03a`.

**2699 physical Switch 2 results (November 30).** All four supplied logs
identify `nx2-pe-reloc-2699`. The SDL launcher initialized in 124 ms and
handed off Celeste. Celeste and the PE32 smoke test both reached the native
ntdll `RtlCreateHeap` call at `0xffe6a688`. Their logs end before any heap
syscall or return. The PE64 smoke test reported matching mapped and PE
header bases (`0xffe30000`), prepared ARM64EC ntdll successfully, and then
stopped at `continuing ARM64EC loader context`. Both entry points were
reported on RX pages. No guest output, exception record, or stopped-thread
context was captured. The startup stall remains on build 2699. Verified
copies of the four logs are in
`build/hardware-evidence-2699/20261130-user-supplied/`.

**2699 PE relocation fix (November 30).** The server can suggest a PE DLL
address outside the NX2 guest image window. Previously, Wine applied base
fixups for that address even after mapping the image elsewhere. The loader
then had to make the already-published native code writable for a second
relocation. NX2 now applies the fixups for the actual mapped address before
publishing the sections as executable.

The regression failed against the old logic and passed with the fix. A host
test applied Wine's production relocation routine to all 25 blocks in the
paired PE ntdll at `0xffe30000`. The result matched the reference image and
completed `RtlCreateHeap` and an allocation through the Wine syscall bridge
in Unicorn with mocked allocation services. The Switch 2 NRO cross-build
passed. Its build marker is `nx2-pe-reloc-2699` and SHA-256 is
`692f49b820c949a35edc90d8af459454000b9caa665b57b589bb665873ad6b87`.

`build/autorun-nx2-2699-offline.zip` includes the matched NRO, ARM64X ntdll,
Wine DLLs and PE smoke programs. All 1,611 DLLs, 10 smoke executables, and
the ZIP CRCs passed verification. The ZIP SHA-256 is
`3c9774ef3f6e4c235c062d08dce24bdc6d1992a14788ed5e0b6e4ce337f96106`.

Lichii launched 2699 and reached its text menu fallback after the shared-font
service failed. Both PE smoke runs reached Wine virtual memory initialization
and then stopped at the emulator's fixed `KUSER_SHARED_DATA` mapping at
`0x7ffe0000` (`rc=0x1359`), before PE DLL relocation. The logs are under
`build/autorun-nx2-2699-test/`.

**2697 regression and corrected 2698 cache sequence (November 30):** The
supplied 2697 PE32 logs are preserved at
`build/hardware-evidence-2697/20261130-user-supplied-pe32/`. Unlike 2696,
2697 stops at `map_view` for native ntdll, before relocation and heap entry.
The new late flush of the dedicated heap source was the only relevant
publication change. That source can be inaccessible after it is lent into a
guest data mapping, making the late flush an unsafe placement. The 2698
source flush now occurs immediately after the relocated text copy, before
the guest alias is mapped; the existing guest-alias flush remains immediately
before RO RX promotion. `nx2/check-native-image-rx.py` checks both positions
and its production-source RX lifecycle fixture passes. Full Switch 2 ELF/NRO
cross-build passed. Build marker: `nx2-pe-cache-2698`. NRO SHA-256:
`D9AE5CC60ED134ADE3ABD3E4250066602C715515694F4AFCCA972464C981EE0A`.
The WinSCP ZIP `build/autorun-nx2-2698-pe32-winscp.zip` has the unchanged
paired ntdll, original PE32 smoke EXE and launch marker; ZIP SHA-256:
`D4CD8226377747ABEC30BF154054A1C85034F326F4BEABFC7EBC2C48839C8996`.
Exact paths, payload hashes and CRC pass. See the physical result above;
2698 is not a proven PE fix. No Kaihen change.

**2696 physical section audit and 2697 native code cache fix (November 30):**
The supplied 2696 logs are preserved at
`build/hardware-evidence-2696/20261130-user-supplied-pe32/`. All nine loaded
ntdll PE sections report expected kernel permissions: native text and
hexpthk RX, data RW, and read-only sections R. Execution still stops after
`stage=heap-call-enter`, with no native heap syscall, return or exception.

The native PE RX publication path copied relocated text through a dedicated
heap source alias, then cleaned only the guest alias before asking RO to
unmap the data source and map that physical backing RX. It now cleans the
source alias first and the guest alias second before the RO handoff. The
production-source RX lifecycle test checks both flushes and passes; the full
Switch 2 ELF/NRO cross-build passes. Build marker: `nx2-pe-cache-2697`.
NRO SHA-256:
`073462513B9C2065B294062D8C16B7741B80048BA94642F66E6ACD4841B5A457`.
The WinSCP ZIP `build/autorun-nx2-2697-pe32-winscp.zip` contains that NRO,
the unchanged paired ntdll, original PE32 smoke EXE and launch marker.
ZIP SHA-256:
`1D10891FBAD2FABB8460FC5338D42F1CFFE924DDB5B5B116DD038250C36334A2`.
Its exact paths, payload hashes and CRC pass. This is a plausible shared
cache-coherency fix, not a physically verified PE execution result. No
Kaihen modification.

**2696 PE section audit candidate (November 30):** The 2695 PE32 physical run
still stopped immediately after `RtlCreateHeap` entry, despite RX code and RW
stack/TEB. A host Unicorn run now also executes the packaged PE heap through
the production Wine syscall dispatcher and thunk using the observed address
pattern, with Horizon allocation mocked. To inspect the remaining live VM
gap, the shared NX2 reporter now queries every section of the loaded native
PE ntdll before the first call, logging each section's kernel type,
permission and attribute. The source compiles and links into a full Switch 2
ELF/NRO. Build marker: `nx2-pe-sections-2696`. NRO SHA-256:
`4B86B878A619E0C71933455AD80E00F3FF10424C15334B06C0C16095B06C64BF`.
The WinSCP ZIP `build/autorun-nx2-2696-pe32-winscp.zip` includes that NRO,
the unchanged paired ntdll, PE32 smoke EXE and headless marker. ZIP SHA-256:
`BC7F8D1CF5D0B3BD2BF5B77D525D6B75D814998E67C37C09F9038267967EFC15`.
Its exact paths, payload hashes and CRC pass. This is a diagnostic candidate;
no 2696 physical PE execution result or Kaihen change is claimed.

**Production PE syscall bridge host gate (November 30):** The host ARM64
probe now cross-links Wine's production `__wine_syscall_dispatcher` assembly,
patches the packaged PE ntdll's actual dispatcher slot, and executes the
native thunk, PE `RtlCreateHeap`, PE `ZwAllocateVirtualMemory` stubs, Unix
dispatcher entry/return and PE `RtlAllocateHeap` at the hardware PE32 image
base with the observed TEB/PEB/stack address pattern. Two dispatcher calls
carry syscall index 24, the expected process handle, TEB and aligned stack;
the heap returns and a 64-byte allocation passes write/read. The C syscall
service and Horizon VM remain mocked. Evidence:
`build/host-arm64/full-dispatcher-physical-layout.txt`. This excludes a
general register/return-flow defect in the production assembly under the
synthetic environment, while the live physical stop remains unresolved.

**Physical 2695 PE32 evidence (November 30):** User-supplied logs are
preserved with SHA-256 at `build/hardware-evidence-2695/20261130-user-supplied-pe32/`.
The build marker confirms 2695. The newly enabled shared handoff report
shows PE `RtlCreateHeap` code at `0xffe6a688` in a kernel RX region, a
stack-local address in a RW region, and the PE TEB in a RW region. Execution
still stops immediately after `stage=heap-call-enter`: no heap syscall,
return, exception, stall report, or guest output. A host run of the packaged
PE ntdll plus production call thunk using the same PE base and the observed
low TEB/PEB and high stack address pattern completes `RtlCreateHeap` and
`RtlAllocateHeap` with a mocked allocation service; see
`build/host-arm64/physical-address-layout.txt`. This rules out those address
values alone as the cause but does not reproduce live image data mappings,
kernel exception delivery, or actual syscalls. The physical fault remains
unresolved; no 2696 build or new on-device test is claimed.

**WinSCP PE32 transfer ZIP (November 30):** Created
`build/autorun-nx2-2695-pe32-winscp.zip` for PC extraction and FTP upload.
It contains the hash-verified 2695 NRO, paired ARM64X ntdll, original PE32
smoke EXE, `headless-test.txt` selecting that EXE, and WinSCP instructions.
ZIP SHA-256 is
`40A55FCFEB71F3519BA5E73BF5358AA3789C2F6AED1C09E1DB6AC29241DB6B8B`.
Archive CRC, exact SD-relative paths, marker text, and payload hashes passed.
No PowerShell installation step or Kaihen file is required by this ZIP.

**2695 evidence helper repair (November 30):** Final handoff check found that
`nx2/hardware-evidence-2695.ps1` referenced a nonexistent standalone NRO.
It now reads the hash-verified NRO from the paired candidate directory.
`Prepare`, `SelectPE32`, and `Collect` dry runs pass against the isolated
workspace SD tree; `SelectPE32 -Apply` wrote and verified its headless marker
there. The 2695 overlay verifier passes all 1,610 unchanged DLLs, ten PE
samples and native probes. No physical SD content was changed.

**Native-to-PE thunk host gate (November 30):** The host ARM64 harness now
extracts and cross-assembles the actual `wine_nx_invoke_pe_bootstrap_abi`
assembly from Wine's loader, invokes the packaged 2695 PE `RtlCreateHeap`
through it at the physical PE32 image base, and supplies the minimal mock
allocation service. The PE call returns a nonzero heap after 3,636 combined
instructions and restores native x18/x23/x24/x28; a subsequent PE
`RtlAllocateHeap` and 64-byte payload write/read pass. Evidence:
`build/host-arm64/thunk-heap-roundtrip-hardware-base.txt`. This checks the
production call bridge and PE heap path locally but cannot simulate the live
Horizon kernel mapping, exception entry, or complete Wine runtime.

**Expanded host PE heap execution (November 30):** The same packaged 2695
ARM64X ntdll relocated to `0xffe30000` now executes through `RtlCreateHeap`
under Unicorn with a minimal mock of `NtAllocateVirtualMemory`: two mapped
allocations, 3,618 PE instructions, nonzero heap return. A subsequent real
PE `RtlAllocateHeap` executes 736 instructions, returns a mapped 64-byte
allocation, and passes a payload write/read. Results are saved at
`build/host-arm64/heap-roundtrip-hardware-base.txt`. This isolates the PE
heap algorithm from the live handoff; the syscall service, complete TEB/PEB,
and Horizon mapping are mocked, so it is not proof of Switch execution.

**Host ARM64 PE execution probe (November 30):** An isolated Unicorn harness
now loads the actual packaged ARM64X `ntdll.dll` PE image, gives it a minimal
TEB/PEB and stack, and executes its exported `RtlCreateHeap` from the image's
preferred base. It executes 170 ARM64 instructions and reaches the
`NtAllocateVirtualMemory` dispatcher call (`index=24`). The same result holds
after PE relocation to `0xffe30000`, matching the physical PE32
`RtlCreateHeap` address `0xffe6a688`. The harness leaves
the Wine syscall dispatcher unbound and stops there by design; this does not
prove heap creation succeeds. It does prove the packaged PE entry code can
run to its first syscall in a host ARM64 interpreter. The physical 2694 logs
show no such syscall after either handoff, narrowing the remaining fault to
actual handoff/context, live image mapping/fixups, or platform behavior.
Source: `nx2/host-pe-arm64-probe.py`. No hardware test was requested.

**Lichii host execution of 2695 (November 30):** The installed Lichii
`nx2-build-83` was run automatically with an alternate config pointing to an
isolated workspace SD tree containing the verified 2695 NRO, paired ntdll,
and offline Wine files. Both genuine PE32 and PE64 smoke executables entered
the Wine launcher and completed `virtual_init`. Both then failed during the
first fixed low mapping: `KUSER_SHARED_DATA` at `0x7ffe0000`, with
`map_code rc=0x1359`, `errno=22`, and Wine status `0xc000000d`. Their full
runtime and program logs are preserved in `build/lichii-evidence-2695/`.
This emulator run does not reach the native ntdll/ARM64EC handoff seen on
hardware. Lichii's stock low-address VM behavior is the present emulator
limit; the 2695 build still has no physical execution result. No Kaihen
change or user hardware run was needed.

**2694 physical evidence and 2695 loader target repair (November 30):**
The three supplied 2694 logs are preserved at
`build/hardware-evidence-2694/20261130-user-supplied/`. PE64 reports its
ARM64EC loader page as Horizon type `0x8`, RX (`perm=0x5`), and guest stack
and TEB as type `0x9`, RW (`perm=0x3`), then stops after the loader handoff.
`[STALL] watcher started` is present in `autorun_runtime.log`, but no stall
snapshot or exception follows. PE32 reaches native `RtlCreateHeap` entry and
stops again; its expected shared `[PE HANDOFF] wow64` report is absent.
This exposed a build-wide target mismatch: `wine-ntdll-loader-real` was
compiled with `__SWITCH__` but not `__SWITCH2__`, unlike the Unix ntdll
objects. CMake now shares the platform definition with that target, and
`nx2/verify-build.ps1` checks its generated flags. The rebuilt loader object
has `-D__SWITCH2__` and an unresolved reference to the shared handoff
reporter, proving the PE32 report is linked into the new runtime. Full NX2
ELF/NRO build passed.

The versioned `nx2-pe-loader-target-2695` NRO SHA256 is
`DF0BBB62256AB21580D78BEBA79B922559EE314FE472FEC5E2872D6E0B21BF7A`.
Its paired ZIP SHA256 is
`3CC7B5CE5C1416BC262BCAFBBD4AE073D5557FEBADFE993B65844BFEE1C96C40`.
Package checks and the read-only 2695 offline overlay verifier pass. The
compact ARM64X ntdll is unchanged. This repairs whole-target build
consistency and PE32 diagnostics; **2695 has no physical PE execution
result** and does not yet prove the startup fault fixed.
`nx2/hardware-evidence-2695.ps1` pins the new pair and passed a dry run
against an isolated simulated SD tree. No Kaihen change.

**2694 shared handoff diagnostic candidate (November 30):** The watcher
lifecycle and common PE code/stack/TEB mapping report are versioned
`nx2-pe-handoff-2694`. Full Switch target ELF/NRO generation passed; the NRO
SHA256 is `BADEECACCACEC9C39E67CDCCB3CC58A01C7054CBF7006731FF265B7B187719BF`.
`nx2/package-pe-handoff-2694.ps1` paired it with the unchanged validated
compact ARM64X ntdll; ZIP SHA256 is
`601CF795AE2518736D5C7C4E3C701B7E8D735DBAED4C0280E26B0F31B318CE37`.
NRO0, build marker, strict DLL guard, target flag, embedded content and
read-only 2694 overlay verification over all 1,610 unchanged DLLs, ten PE
samples and two native probes passed. The user-supplied 2693 logs remain
the latest physical evidence; 2694 has **no** on-device result and does not
yet prove a startup fix. No Kaihen code or package was modified.

**Physical 2693 PE entry evidence and shared handoff work (November 30):**
User-supplied logs were preserved with SHA-256 at
`build/hardware-evidence-2693/20261130-user-supplied/`. Both runs identify
`[BUILD] nx2-pe-queue-2693`. PE32 again stops after
`stage=heap-call-enter` for native `RtlCreateHeap` at `0xffe6a688`; PE64
again stops after ARM64EC loader handoff to `0xffefd568`. Neither log shows
guest output, a PE heap syscall, `[EXC]`, `[STALL]`, or a stopped-thread
context. The loader maps the shared ARM64X ntdll successfully in both runs,
but this does **not** prove that its native code executed.

The stall-watcher startup contained a general lifecycle bug: a failed
`threadCreate` set `stall_watch_running=1` even though no watcher existed.
Startup now distinguishes create failure, start failure and success in the
log; a production-source ASan/UBSan fixture passed all three paths. A shared
pre-entry helper now reports Horizon's actual code, stack and TEB page
mapping state for both WoW64 and ARM64EC handoffs. Native RX mapping and
PE bootstrap regressions pass; the Switch ELF/NRO cross-build passed with
SHA256 `0825F5707BA4CC189000CE953E89A64A34E129A38733844944060A1497329DFC`.
That NRO is an **unstaged diagnostic build** still carrying the 2693 marker;
the packaged 2693 pair remains unchanged. These changes improve evidence
at the common execution boundary but are not a proven PE startup fix.

**2693 install/evidence helper (November 30):** User requested installation
and log instructions. New `nx2/hardware-evidence-2693.ps1` pins the exact
2693 NRO, unchanged compact ARM64X ntdll and paired ZIP hashes. `Prepare`
dry-run verified those files against an isolated simulated SD tree; `Prepare
-Apply` backed up and installed both files there, and `SelectPE64` and
`SelectPE32` each wrote the expected headless marker. These were workspace
simulation checks, not Switch 2 runs. The helper copies the runtime and both
smoke logs into distinct timestamped evidence directories after each run.

**2693 queue-preservation paired candidate (November 30):** The extended
production-source queue regression also verified that a file over 64 KiB is
rejected without rewriting or removing it. The versioned
`nx2-pe-queue-2693` Switch NRO built with SHA256
`FDF8CC057446B90888A29A85708D48F2B06F51F49A4270E35B0729BF29416D9E`.
`nx2/package-pe-queue-2693.ps1` paired it with the unchanged compact ARM64X
ntdll in `build/autorun-nx2-pe-queue-2693-paired-candidate.zip` (SHA256
`4CBF9D81339BB20C48EE0C4DB49BCFDF086034BBC939BCA7607A2EEC0C34E237`).
Its NRO0, marker, strict DLL guard, target flags and embedded content checks
passed. The read-only `nx2/verify-paired-overlay.py` now verifies both 2693
and preserved 2692 overlays over the pinned offline stage; both passed all
1,610 unchanged DLLs, ten PE samples and two native probes. The runtime
still has no verified on-device PE32/PE64 execution result.

**Run-next launch queue fix (November 30):** The runtime's setup-resume
queue previously read only 2,047 bytes before prepending a new program,
silently discarding later entries. Popping an entry longer than the launch
buffer also removed it before truncating its path. `run_next_read()` now
reads a complete bounded queue (up to 64 KiB); push refuses an oversized
queue without rewriting it, and pop leaves an entry in place if it does not
fit the caller's buffer. A production-source host fixture exercised multiple
1,000-byte entries and an oversized first entry under ASan/UBSan and passed.
The Switch-target ELF/NRO build passed, output SHA256
`0EFD23C6784E6CFF1A772493CB18BF5453E90037948495493FE6D25DAFE06D2D`.
This newer source build is **unstaged** and still carries the 2692 marker;
the preserved 2692 paired ZIP remains the last packaged candidate.

**Common PE entry review (November 30):** Disassembly of the packaged compact
ARM64X `ntdll.dll` shows both native `RtlCreateHeap` (RVA `0x3a688`) and
ARM64EC `LdrInitializeThunk` (RVA `0xcd568`) begin with ordinary stack
instructions, with no `bti` landing instruction. The NX2 ELF also has no
GNU branch-protection property, and target compiler flags do not request
`-mbranch-protection`. The 2690 logs stop at calls into these entries, but
have no PC/ESR/FAR or effective BTI page attribute. This common property is
worth checking in a real crash context; it does not prove BTI enforcement
or justify patching PE code. No local QEMU/FEX/Unicorn ARM64 PE execution
environment was available to resolve the stop off-device.

**2692 effective overlay verification (November 30):** New read-only
`nx2/verify-paired-overlay.py` checks the 2692 paired ZIP as an overlay on the
pinned 2688 v2 offline stage. It verified the base-stage NRO and source-built
ntdll against its audit, the pinned manifest hash, **1,610 unchanged staged
DLLs** against their individual manifest hashes and sizes, the replacement
ARM64X ntdll and NRO hashes, NRO0/version/strict DLL guards, all ten genuine
PE smoke artifact hashes and both native probe NRO hashes. It passed.
Together with the separate 1,611-file source repository compatibility check,
this verifies the intended file composition without copying or altering the
existing stage. It does not execute a PE or establish physical runtime
behavior, graphics, audio or playability.

**2692 dependency and mapping audit (November 30):** Re-running
`py -3 nx2/package-offline.py` verified all **1,611/1,611** pinned DLL
payload hashes and interface requirements (977.5 MiB) without restaging.
The 2692 paired ZIP separately verifies its NRO and compact ARM64X ntdll
contents. `nx2/verify-build.ps1` still targets the historical 2688 offline
stage and its audit hash, so it is not an integrated 2692-stage verifier.
Loader source maps the packaged DLL's `.data` section committed and readable;
the `check-dedicated-native-text.py` host fixture passes neighbor preservation,
multi-piece remapping, rollback, ownership and idempotence. Neither check
proves the effective `.data` permission on the stopped physical 2690 thread.

**PE32 pre-syscall disassembly review (November 30):** The compact ARM64X
`ntdll.dll` used with 2690-2692 exports native `RtlCreateHeap` at RVA
`0x3a688`. Its first instructions store registers to the caller stack, then
load the debug-channel flag at RVA `0x1601d8` in `.data`; another `.data`
read at RVA `0x163000` precedes the call to `allocate_region` at function
offset `0x10c`. With the logged 2690 image base `0xffe30000`, those reads
would address `0xfff901d8` and `0xfff93000`. The PE section table places
both inside `.data`, but no physical register, PC, fault address or effective
page-permission snapshot exists at the stop. The missing VM syscall marker
therefore leaves stack access, data access, debug logging and branch entry
unresolved. A stale `virtual.c` comment claiming the first syscall was the
latest confirmed physical boundary was corrected; no behavior changed.

**2692 Winsock validation paired candidate (November 30):** The current
source is versioned `nx2-pe-winsock-2692` and built into
`build/autorun-nx2-pe-winsock-2692.nro` (SHA256
`1B6929F8434540A7E24B435C9B89864BE6BAA3E3FFF86F4838483B1E422C0F1C`).
`nx2/package-pe-winsock-2692.ps1` paired it with the unchanged validated
compact ARM64X `ntdll.dll` (SHA256
`FB35ABB7D6D88B2B568D549862E5FB2EE0DF0444022BC79EAA5CDB632B0E4566`)
in `build/autorun-nx2-pe-winsock-2692-paired-candidate.zip` (SHA256
`16076A6B247429CA8BCE3B329C302E7202BBFD9A1D6873164FE8BE561A1D9746`).
The packaging verifier passed NRO0, version marker, strict DLL hashes, target
flags and embedded ZIP content checks. This candidate includes the two
sanitizer-proved native Winsock pointer validations; it is **not** a fix for
the unresolved PE32/PE64 physical entry stops. No 2692 on-device execution
or gameplay result exists. The preserved 2691 pair was not modified.

**Native Winsock output-buffer validation (November 30):** A second
`getaddrinfo` regression reproduced a null write under UBSan/ASan when the
native caller supplied a valid size but no result buffer. The native path
now returns `WSAEFAULT` after retaining the size-negotiation behavior.
`ws2_hostname.c` passes with both sanitizers, and the canonical Switch-target
build compiled, linked and generated an NRO with SHA256
`4C910F3041EB63869BA706379C21721C386914E21A849D1AA965ACB368540F5C`.
This supersedes the previous unstaged build output; no paired package or
physical execution result has been produced from these source changes.

**Native Winsock `getaddrinfo` validation (November 30):** A source-derived
host regression passed a null native size pointer to the `ws2_32` Unix call
and reproduced a null dereference under UBSan/ASan. The native path now
returns `WSAEFAULT`, consistent with its WoW64 counterpart. The complete
`ws2_hostname.c` host test passes under UBSan/ASan. The canonical Switch
target build compiled `ws2_32_unix_stub.o`, linked the runtime ELF, and
generated an NRO with SHA256
`DDEB158DC2839B0651FE7EEA800BBEE3E06E72E1A821C4877B5ADCA90D662055`.
This is a build output, not a staged or physically tested release candidate;
the preserved 2691 paired package remains the last staged candidate.

**2690 stop analysis recheck (November 30):** The 2690 PE32 stop address
`0xffe6a688` matches the compact ARM64X DLL's native `RtlCreateHeap` entry.
That entry lacks a `bti` instruction, but the rebuilt 2691 ELF reports only
a GNU build-id note, and the NX2 PE mapping source has no `PROT_BTI` use.
The logs contain no stopped-thread PC, ESR, or fault address. These facts do
not establish a BTI fault or justify changing branch targets. The 2691 FEX
preloader register-order regression and PE heap rollback regression both
passed again on the host (`py -3`); physical PE execution remains unverified.

**WoW64 DNS source and 2691 binary recheck (November 30):** The remaining
`ws2_32` WoW64 `getaddrinfo` table stub now packs IPv4 `WS_addrinfo32` nodes
with 32-bit pointers, size negotiation, canonical names and linked results.
The source-derived `ws2_hostname.c` regression failed at the old stub, then
passed for two results and `EAI_AGAIN`. ASan/UBSan caught misalignment of a
second node after an uneven canonical-name length; the packing now aligns
nodes to four bytes and the sanitizer run passes. The current
`ws2_32_unix_stub.o` cross-compiles against the NX2 target flags. An initial
full build using an alternate MSYS path triggered a broad rebuild and one
FFmpeg configure fork failure. Retrying the project script through its
canonical `/c/Users/...` path completed FFmpeg, Wine, Box64, ELF link and NRO
generation. The rebuilt NRO SHA256 is
`29FE956DF19CAF217DC89A2EC5757E94B9E182319E4D2143AE97544CF938D6AD`,
**identical** to the preserved 2691 candidate. The rebuilt ELF includes
`wine_nx_wow64_getaddrinfo`; therefore the earlier assertion that the DNS
source change was absent from that 2691 binary was incorrect. The source
change predates the preserved artifact. This is a host and cross-build
reproduction, not a physical PE or network execution result. No kaiHEN
change was made.


**2691 physical evidence gate (November 29, late evening Central):** A fresh search of
the shared workspace found no 2691 on-device PE32/PE64 log, crash dump or
stopped-thread context; latest physical smoke logs remain 2690. No additional
native execution-boundary defect is proved, so there is **no 2692 build or
release**. `nx2/HARDWARE-TEST-2691.md` now documents the exact paired install,
PE64-then-PE32 on-device procedure, `[STALL]` stopped-thread PC collection,
ordinary `[EXC]` ESR/PC/FAR limitations and the external-debugger evidence
dependency. `nx2/hardware-evidence-2691.ps1` provides SHA-checked dry-run and
backup/rollback deployment, per-smoke headless selection, and separate
timestamped log collection; its complete action sequence passed against an
**isolated simulated SD**, not a console. Neither original 2691 artifact nor
its marker or strict DLL SHA+size allowlist was changed. Physical guest
execution and gameplay remain **unverified**.

## 2691 FEX ARM64EC X2/X3 restoration -- paired candidate, physical execution pending

New **physical 2690** PE32 log again stops at native `RtlCreateHeap` entry
`0xffe6a688` without a syscall-enter or heap-return marker. The matching
source-built compact 2690 DLL's real PE `SizeOfImage` is `0x1c0000` and its
native export `RtlCreateHeap` RVA is `0x3a688`, matching the mapped base
`0xffe30000`. PE64 physical 2690 stops after ARM64EC handoff with
`LdrInitializeThunk` at `0xffefd568` (ARM64EC RVA `0xcd568` in the same DLL)
and no subsequent preloader-exception report. These addresses support the
intended PE image layout; they do **not** independently prove the installed
card DLL's SHA-256. The paired compact DLL hash is
`FB35ABB7D6D88B2B568D549862E5FB2EE0DF0444022BC79EAA5CDB632B0E4566`,
size `2293760`. The full debug DLL is `7340032` bytes, SHA-256
`A98375B68C9E4EA07A6D0A0B1A50A26C1EE01EB2E8D80AD5AA5A48B9AE35C3D9`.
Both have the same `SizeOfImage`; CHPE metadata version 2 and native/ARM64EC/x64
code maps, PE exports and v2 loader binder have been independently inspected.

**Substantive 2691 source correction:** `upstream/horizon-wine/source/fex_context.S`
previously wrote the stage-3 preloader-probe marker *after* restoring guest
registers X2 and X3 and therefore overwrote both registers immediately before
`svcReturnFromException` (`svc #0x28`). The marker now runs before restoration
of the Windows ARM64 context. The new production disassembly regression
`upstream/horizon-wine/tests/check_fex_preloader_restore.py` verifies the
stage-3 release store precedes the guest register loads. It PASSES along with
the FEX CONTEXT/FPCR/FPSR layout checks, initial/suspended ARM64EC handoff,
X18 restoration, PE32 bootstrap ABI and preloader exception probe tests. Full
NX2 AArch64 `wine-nx-runtime-nro` compile/link/NRO generation PASSED. The original
Windows ARM64 CONTEXT offsets were preserved; the withdrawn speculative FEX
offset correction was **not** introduced.

**Deployment remains a Wine-only two-file update:**
`build/autorun-nx2-pe-fex-2691-paired-candidate.zip`, SHA-256
`32C5C8F5FAB14653C84878E0D5D9A4557D1EA509F1D92D1F6CC8E6E20435B1CA`.
Contains `switch/autorun-nx2/wine-nx-runtime.nro` (standalone copy
`build/autorun-nx2-pe-fex-2691.nro`, SHA-256
`29FE956DF19CAF217DC89A2EC5757E94B9E182319E4D2143AE97544CF938D6AD`),
the identical compact 2690 `system32/ntdll.dll` and `README.txt`. Runtime marker:
`nx2-pe-fex-registers-2691`. The DLL manager still accepts only the exact
2688, 2689 and 2690 source-built full/compact SHA+size pairs and excludes the
obsolete pinned repository ntdll from update/download planning, installation
and manifest recording. No kernel, RO, kaiHEN, other DLL, forwarder, prior NRO
or release ZIP was changed.

Install by backing up both existing SD files, then copying both `wine-nx-runtime.nro`
and `drive_c/windows/system32/ntdll.dll` from the paired archive to their
matching `switch/autorun-nx2/` locations. Run PE64 smoke **first**, then PE32;
preserve `nx2-pe64-smoke.log`, `nx2-pe32-smoke.log` and `autorun_runtime.log`.
The register corruption fix is **source verified**, not physical loader/game
execution. PE32's first native heap syscall/return remains physically
unverified and needs an on-device instruction/fault observation before a
further PE32-specific correction can be justified.

## 2690 ARM64X relocation and ARM64EC first-exception probe -- paired candidate, hardware pending

New physical 2689 logs still stop at native PE32 RtlCreateHeap entry and PE64
ARM64EC context continuation; neither confirmed game execution. Two proven
production-source defects have now been corrected:

- `upstream/dlls/ntdll/loader.c`: PE base relocation protections now check
  NtProtectVirtualMemory errors, skip zero-size sections and restore prior
  protections on relocation failure. Five executable production-source tests PASS.
- `upstream/dlls/ntdll/unix/virtual.c`: ARM64X dynamic relocation processing
  previously advanced directly to the end of all relocation blocks after the
  first. The shipping PE ntdll actually has TWO page blocks. The corrected
  parser applies both, including formerly skipped CHPE fixups at RVAs
  0x1362ac, 0x1362c4 and 0x1362c8. Production-source regression with actual
  DLL payload PASS; AArch64 object compile PASS.

`signal_arm64.c`, `fex_context.S` and `horizon.c` now capture the actual first
PE64 preloader exception, if delivered, with BRK/context restore stages and
kernel PC/FAR/SP/ESR/X18 in `[AMD64 PRELOADER]` via ordinary libnx exception
handler. Production reporter test PASS and all three AArch64 objects built.
No FEX CONTEXT offset changes; if Horizon hangs before exception delivery,
no reporter line is guaranteed.

The new source-built ARM64X ntdll full SHA256 is
`A98375B68C9E4EA07A6D0A0B1A50A26C1EE01EB2E8D80AD5AA5A48B9AE35C3D9`
and compact SHA256 is
`FB35ABB7D6D88B2B568D549862E5FB2EE0DF0444022BC79EAA5CDB632B0E4566`.
The 2688/2689 exact SHA+size guards remain intact, and the incompatible pinned
repository DLL is still rejected. PE structural/CHPE/ABI tests, full NX2 NRO
cross-build, all source regressions and strict paired package tests PASS.

The Wine-only paired package `build/autorun-nx2-pe-entry-2690-paired-candidate.zip`
SHA256 is `EB9C5565665FA1FF1906EE94C2ABDFFF8630E6252136EA49373D1B33BCA2687A`.
Its NRO is `build/autorun-nx2-pe-entry-2690.nro`, SHA256
`0648CC639BDE1386634E5787DECA8980E9323BBA9291C7431B11DAD2E634406B`,
marker `nx2-pe-reloc-context-2690`. The ZIP includes this NRO plus the new
compact `system32/ntdll.dll`. The prior 2688 and 2689 artifacts are unchanged.
On-device PE32 RtlCreateHeap completion and PE64 loader entry still require
fresh physical smoke evidence; do not claim either is fixed until checked.
## 2689 PE32 heap and ARM64EC X18 continuation — paired candidate, device pending

This is a host-verified **candidate**, not a confirmed physical startup fix.
The PE32 source-built ARM64X `ntdll.dll` now reserves and commits its first
fully committed heap region in one `NtAllocateVirtualMemory` request, avoiding
the NX2 two-mapping reserve/commit transition. Partial-commit heaps retain
their former failure rollback. In NX2's native ARM64EC continuation, a context
converted from AMD64 without the X18 flag now restores the active PE TEB into
X18; explicit X18 and non-EC contexts remain unchanged. The withdrawn FEX
ARM64 `CONTEXT` FP/SIMD offset change was not reintroduced.

The 2688 `horizon_dlls.c` strict SHA/size protection and original two allowed
DLL hashes are retained, adding only source-validated ARM64X v2 heap candidates:
full `FCA580DFF3D34050AC07FEE9F95B991799CB6502F5DEEF07DD04A25F9FC527EA`
and compact `11C7B65E3F8D16A07388AA8F588528AE817D003D577DB8DA3DD0005F13E2D165`.
Both new DLLs passed ARM64X CHPE/exception/relocation/loader-index binder
validation. The full NX2 AArch64 cross-build passed; new marker
`nx2-pe-heap-x18-2689` is embedded in
`build/autorun-nx2-pe-heap-2689.nro`, SHA256
`198C4647BA8A26B52CCE0BE2C366AF155214D706A63C0C282BEC6AECF0E259B6`.
The matched two-file Wine update is
`build/autorun-nx2-pe-heap-2689-paired-candidate.zip`, SHA256
`DEC4E96417FA964DE4F2967E41CEA368931434A502767C5E44CF73130CBEED9B`;
NRO0, build marker, old/new guard strings and the ZIP entries and hashes passed
package checks. Host executable regressions for heap full/partial commit,
ARM64EC X18 restoration and loader initial/suspended context all passed.
The prior 2688 releases and staged NRO were not replaced. **Neither native
RtlCreateHeap return nor FEX loader entry is physically confirmed** by these
checks; obtain PE32, PE64 and autorun runtime logs from the new paired build.

## 2688 ARM64X ntdll DLL-manager guard — host verified, device pending

New physical 2687 logs show PE32 completed native Wine initialization and
loaded four native WoW64 modules, then failed explicitly because the on-card
ARM64 PE ntdll.dll lacks `wine_nx_bind_loader_indexes_v2`. Both PE64 smoke
and glxgears.x64 reached "[AMD64] continuing ARM64EC loader context" without
observable guest execution. The DLL launcher reported all 1,611 repository
files up to date because its pinned manifest still advertises the older,
incompatible `system32/ntdll.dll` (SHA256
`9B60D0F0E9DA75E05FA390FD4445982AD8CF5BE452638E2E0B1C5AA412561444`).
That message did not check the loader-index ABI.

The NX2-only `horizon_dlls.c` DLL-manager path now hashes the actual native
system32 ntdll and accepts only source-built ARM64X v2 DLLs: the full 2685 DLL
SHA256 `3ED0BE8E80C8974EDC85FF98E7F92BE4263A8D7AFBEFCBA5792562D2AE907C06`
and compact 2685 DLL SHA256
`EA2B06B23ED2E0EC567462BB3D8B71DB3512A1DD36F0B7F93D8078A390210CA6`.
It rejects the old binary at launcher readiness, and excludes native ntdll
from old-repository update planning, download, bundle extraction and manifest
recording. The launcher directs a missing-v2-DLL user to the source-matched
package. Switch 1 handling remains unchanged by the NX2 guards.

The cross-built 2688 NRO embeds `nx2-arm64x-ntdll-guard-2688`, SHA256
`91543D89796BF339767ED2185CA2F1320F65026CE6ABAE145A70B762214A9D95`.
The corrected small paired ZIP is
`build/autorun-nx2-wine-pe-v2-2688.zip` (12,634,343 bytes, SHA256
`A0C41270CA972903BCD85D0FC7A60F3A6128AFD9D4F878200F5AD986DBE15C6F`).
The complete offline ZIP is `build/nx2-offline-2688-v2.zip` (229,006,106
bytes, SHA256
`333C507A43F03386FCF5D540246CAF2D6B775944B6D020FA48BD5367541054FF`),
with 1,721 verified entries. Both ZIP CRC scans passed. The PE ntdll v2
validator, binder disassembly, 483 native/EC ntdll importer checks, 1,611 DLL
hash/feature checks, FEX contracts, ten genuine smoke images, NX2 NRO
verification, and Switch 1 preservation all passed. The manager source also
compiled as an AArch64 object with `-D__SWITCH2__ -Wall -Werror`; an
independent host executable manager test was unavailable. No console run of
2688, verified guest PE execution, or Windows game rendering is claimed.
The 2687 ZIPs are superseded by 2688 because the DLL manager needed this
readiness and repository downgrade protection.

## 2686 Winsock IPv4 nameinfo — host verified, device pending

The packaged `ws2_32` unixlib previously returned `STATUS_NOT_IMPLEMENTED`
for `getnameinfo` in both native and WoW64 tables. It now converts a Windows
IPv4 sockaddr and nameinfo flags to the libounce resolver call, and maps
resolver success/errors back to Winsock status. A source-derived WSL host
test first failed at the old stub, then passed for native and WoW64 numeric
host/service output and an `EAI_AGAIN` result. The full NX2 NRO cross-build
passed with embedded marker `nx2-ws2-nameinfo-2686`; NRO SHA256
`BCF22499FE81E5DDC7528D5BBAAB4B57B9CD3A687E085CA6D88AA5505128E080`.
The source-built 2685 ARM64X ntdll remains paired at SHA256
`3ED0BE8E80C8974EDC85FF98E7F92BE4263A8D7AFBEFCBA5792562D2AE907C06`.
The separate `build/nx2-offline-2686-v2/switch/autorun-nx2` stage passed
`verify-build.ps1`. `build/nx2-offline-2686-v2.zip` contains the same 1,721
file names as the 2685 ZIP, is 230,456,022 bytes, has SHA256
`993A1DD57EEFBB86F2665C9E7FF5A629D05D8F23FF091A11EC2158EBD4A2D997`,
and passed full ZIP CRC. These checks do not execute PE code or prove DNS,
Wine startup, or rendering on physical Switch 2. No kaiHEN change was made.

## 2685 PE ntdll heap reservation rollback — host verified, device pending

Wine PE `ntdll.dll` `allocate_region` left a successful `MEM_RESERVE` mapping
behind when the following `MEM_COMMIT` failed. A new source-derived compiled
test, `check_pe_heap_region_rollback.py`, reproduced the missing release,
then passed after adding `NtFreeVirtualMemory(..., MEM_RELEASE)` on that
failure path. The existing native/PE critical-section bridge test passed.
The unchanged 2684 NRO cross-built again (SHA256
`93D3C28E10112103CDF8272863B2B394572D6F338E2D242941E4BFB3BE4D6577`).
The actual ARM64X PE ntdll rebuilt successfully with the fix: debug DLL
SHA256 `3ED0BE8E80C8974EDC85FF98E7F92BE4263A8D7AFBEFCBA5792562D2AE907C06`;
compact DLL SHA256 `EA2B06B23ED2E0EC567462BB3D8B71DB3512A1DD36F0B7F93D8078A390210CA6`.
Both passed the PE structural validator. The new, separate offline stage
`build/nx2-offline-2685-v2/switch/autorun-nx2` passed the full default
`verify-build.ps1`, including source-built binder disassembly, import and
FEX contracts, 1,611 pinned DLLs and ten genuine PE32/PE64 programs.
`build/nx2-offline-2685-v2.zip` has 1,721 files including root
`README.txt`, 230,455,146 bytes, SHA256
`456412F7FDA92A895BDEB4DC28FB8DABD145975ED9FFA376AECA8ADF587229B6`.
Full ZIP CRC passed; its file-name set exactly matches the 2684 ZIP's
1,721 files (the older ZIP also has 25 directory entries). The 2684 stage
and ZIP remain preserved; its compact
DLL was retained separately for the historical 2684 deployment script.
The staging command now copies `nx2/offline-readme-2685.txt` into the stage
root; a fresh staging run passed and produced matching README bytes.
This fixes a failed-commit leak but does not prove that this path caused the
2675 physical stop. No 2685 device execution, guest-created output, or game
rendering is verified. No kaiHEN change was made.

## PE32 first-heap boundary audit — source and host evidence

The current PE bootstrap calls the source-built ntdll `RtlCreateHeap` through
`wine_nx_invoke_pe_bootstrap_abi`, which supplies the Wine TEB in x18 and
preserves host callee-saved registers. Wine's `allocate_region` then calls
`NtAllocateVirtualMemory` first with `MEM_RESERVE` and then with `MEM_COMMIT`.
The 2684 source already records entry and return markers for those native
heap VM calls. The available 2675 physical summary does not distinguish
which call stopped or establish a return status, so this audit does not
justify changing the mapping backend. The compiled
`check_nx2_critical_section_bridge.py` host test passed on 2026-11-29;
that test does not execute the PE heap on Switch 2.

## ARM64EC handoff fixture correction — host verified

The source-derived ARM64EC entry handoff test fixture had used
`CONTEXT_ARM64_X18=0x400008`; Wine's `include/winnt.h` defines the flag as
`0x400010`. The fixture now uses the header value and checks that the header
definition still matches. Both `check_arm64ec_entry_handoff.py` and
`check_continue_context.py` pass after the correction. This repairs a host
test blind spot; it does not establish that the 2684 ARM64EC continuation
runs on Switch 2 or explain the 2675 physical stop.

## 2684 source-matched full offline package — host verified, no hardware execution

`build/nx2-offline-2684-v2.zip` now contains a separate complete SD layout
with the 2684 Wine NRO, the source-built ARM64X PE `ntdll.dll` exporting the
v2 loader-index binder, 1,610 other pinned DLLs, assets, and ten genuine
PE32/PE64 smoke programs. ZIP size 224,928,831 bytes, 1,746 entries, SHA256
`D8AA46BFD69E687147B936755B8A4E39297F15764F5F67F493895A9488EB0F12`.
Full ZIP CRC check passed; the NRO and DLL extracted from the archive match
the pinned 2684 SHA256 values below, and all ten test EXEs are present.

`nx2/package-offline.py --stage --pe-ntdll-v2` stages the matched pair into
`build/nx2-offline-2684-v2/switch/autorun-nx2` without altering the legacy
staging folder or Switch 1 package. It first validates all 1,611 pinned DLL
source hashes, then replaces only the staged `system32/ntdll.dll` with the
source-built ARM64X v2 file. The audit records that exception and its hash.
`nx2/verify-build.ps1 -PeNtdllV2` passed the NRO, v2 binder disassembly,
PE DLL structural contract, FEX imports/syscall IDs, all ten PE machine and
relocation checks, payload hashes, and Switch 1 preservation. The FEX
contract checker now accepts an explicit `v2` ABI mode; its legacy mode still
passes the old pinned file, while v2 mode correctly rejects that old file.
An independent package import scan found 480 ARM64 and 3 ARM64EC system32
DLLs importing ntdll; their respective ARM64 and ARM64X export views contain
every imported name/ordinal. The raw ARM64 view alone omits two ARM64EC-only
FEX symbols, so it is not a valid substitute for the hybrid view in this
check. That view-aware scan is now reproducible as
`nx2/check-pe-ntdll-imports.py` and is part of the v2 offline verifier; a
fresh run passed. The current WoW64 loader compiled host regression also passes after
updating one obsolete assertion to the current bootstrap rollback path.
All current `check_nx2_*.py` host regressions passed, as did the PE context,
TEB, VM and native RX checks. The D3D11 production-function lifecycle test
had a test-only C fixture conflict with the `gets` library declaration and
unused counters; after renaming the counter and asserting the recorded call
counts/HRESULT, it compiles and passes. Vulkan lifecycle and Win32u graphics
host regressions also pass. These host checks do not execute Windows guest
code or prove console graphics.
After the review, a fresh `build-full-nx2.ps1 -SkipWidl` rebuild produced
the **same** 2684 NRO SHA256 as the ZIP. The v2 offline verifier passed again
with the view-aware import scan, and the ZIP SHA256 remained unchanged.
Plain `nx2/verify-build.ps1` now defaults to this current v2 stage and passes;
`-PeNtdllV2:$false` selects an older pinned stage explicitly. This prevents
the current verifier from silently targeting the obsolete, incompatible
offline DLL.
Plain `nx2/package-offline.py --stage` now defaults to the same v2 stage;
`--legacy-pinned` is required for the historical old-DLL stage. A fresh
default stage and verifier passed, and the ZIP's audit bytes still matched
the staged audit with a clean CRC and unchanged SHA256.
No kaiHEN, RO, kernel or forwarder change was made.

This is a coherent **offline test package**, not evidence of successful
Switch 2 execution. The latest physical PE32/PE64 stops remain those from
2675. Neither Windows-created smoke output nor changing game frames have
been observed for this matched pair.

## 2684 Wine main-module attach recovery — current, no hardware execution

`build/autorun-nx2-attach-recovery-2684.nro` and
`build/autorun-nx2-attach-recovery-2684-nro-only.zip` were fully cross-built
with `build-full-nx2.ps1 -SkipWidl` and validated. NRO size 34,050,096;
NRO SHA-256 `93D3C28E10112103CDF8272863B2B394572D6F338E2D242941E4BFB3BE4D6577`,
ZIP SHA-256 `CB370595650635CBDE0C57B29B10C7A83BF28B4B6F7A97F3B9A415D3297CF033`.
The NRO0 header, `nx2-attach-recovery-2684` marker, `__SWITCH2__` flags,
staged payload identity and two-file NRO-only ZIP checks passed. This is a
separate preserved release from 2680–2683, without any kernel/RO/kaiHEN
change. Physical PE32, PE64, Windows frame output and gameplay remain
unverified.

The production Wine loader previously set the main PE module's
`LDR_PROCESS_ATTACHED` flag before dependency DLL attach callbacks, but only
reset its separate `attach_done` flag on callback error. If a Windows DLL
failed process attach, a retry could still see a wrongly attached main
module. The 2684 source now clears both flags after a failed dependency
attach. The focused source-derived regression for callback sequence, TLS
and rollback passed; native AArch64 object compilation and full NRO
cross-build passed. The existing 2683 OunceVK driver registration and
bootstrap state/ABI fixes remain integrated.

New genuine PE32/PE64 Windows GDI, Vulkan, D3D11 and thread/TLS/heap smoke
programs are separately compiled in `switch/autorun-nx2/drive_c` with real
Win32 imports; no physical game execution has been demonstrated. A
source-matched PE ARM64X DLL has now been built separately with the required
`wine_nx_bind_loader_indexes_v2` export. See `nx2/HARDWARE-TEST-2684.md`.
The genuine Windows Vulkan PE32/PE64 probe received a source-proven
presentation synchronization correction after the 2684 NRO build. It now
uses per-swapchain-image command buffers, submission fences and present-wait
semaphores, plus a bounded multi-generation retirement history. The production
acquire→submit→fence→present functions ran in an executable mock-ICD
integration test covering changing image indexes, two chained recreations
and double-free avoidance; `nx2/test-pe-vulkan-lifecycle.py` passed. The
actual guest EXEs independently compile with verified x86 HIGHLOW and x64
DIR64 relocations. At final process exit, the probe deliberately leaves
unretired present-owned Vulkan objects for OS cleanup since Vulkan 1.0's
queue idle alone cannot prove presentation completion; this is not a game
renderer success claim.
The new `nx2/check-pe-ntdll-v2.py` validates machine/PE32+ type, executable
entry-point exports and writable dispatcher/TEB export slots without
modifying the DLL. It also requires mapped ARM64EC CHPE load-config metadata
for ARM64X PE64 continuation, real ARM64 unwind and relocations. It correctly
**rejects** the existing offline ARM64
ntdll.dll (2,293,760 bytes; SHA256
`9B60D0F0E9DA75E05FA390FD4445982AD8CF5BE452638E2E0B1C5AA412561444`)
solely because its v2 binder export is absent; all other required exports
and section permissions passed structural validation. The genuine multiarch
**ARM64X Wine PE ntdll.dll has now built successfully** at
`build/worker2-ntdll-arm64x-pe-v2/ntdll.dll` (7,340,032 bytes; SHA-256
`5E7CFBACF1FABB3E0E45D7643A729519DFB4D137FB8E6D2674A1A62E07D4E204`).
It contains mapped CHPE ARM64EC metadata at 0x180136284, the v2 binder,
all required readable code/writable dispatcher data, 35,784 bytes of unwind
information and 2,296 bytes of base relocations. The validator now **passes**
exit zero for this file, and the disassembly of the actual binder verifies
four argument-pointer checks, four shared-index/lock stores and `NX2I`
return token. The new `nx2/build-pe-ntdll-arm64x-v2.ps1` reproducibly
rebuilds the DLL from isolated WSL ext4 source using local LLVM-mingw,
flex/bison/m4; a repeated build returned the identical SHA-256. WSL source
`loader.c` and `ntdll.spec` hashes exactly matched the current project.

**Recommended compact ARM64X PE DLL:**
`build/worker2-ntdll-arm64x-pe-v2/ntdll-stripped.dll` (2,293,760 bytes),
SHA-256 `DC024B9E3F13BE5B9DE338C4EE6E223C27B7351F28089FA62CB7BDE6BECC4749`.
Stripping dropped seven debug-only sections, shrinking `SizeOfImage` from
`0x690000` to `0x1c0000`, matching the old offline DLL's image reservation.
All nine retained sections were byte-identical to the debug binary; CHPE
ARM64/ARM64EC/X64 maps, exception/unwind tables, relocations, exported v2
binder, four pointer slot stores and `NX2I` return token passed the PE and
disassembly validators. The unstripped debug DLL remains preserved separately.

No installed Wine DLL was overwritten. The added guarded script
`nx2/deploy-2684-wine-pe-v2.ps1` validates the NRO/DLL pair, backs up both
existing SD Wine files, checks SHA-256 and supports no-reboot replacement;
dry-run and full replace against a simulated SD root **passed** for both
the original debug and recommended compact DLL. This is
deployment harness evidence, **not a console run**. Next indispensable
steps are PE64-first and PE32-second physical smoke logs, actual
guest-created Windows output, and changing game frames/controller response.

## 2683 Wine Vulkan registration + PE bootstrap state — preceding

**New standalone Wine-only release:**
`build/autorun-nx2-vulkan-bootstrap-2683.nro` and its separately versioned
`build/autorun-nx2-vulkan-bootstrap-2683-nro-only.zip`. Exact NRO SHA256
`237EEBA13F2D922EAD21CC3F68FCDCE35C06F22E6BC5AEEC1E0DE69C284AEE0B`;
ZIP SHA256 `EDA50D1A63B4927137C2057F64E9739FA9E89B2B2472EF1350893127D454CE30`.
`build-full-nx2.ps1 -SkipWidl` successfully cross-built the complete runtime;
NRO0, `nx2-vulkan-bootstrap-2683`, `__SWITCH2__` flags, staged/payload hash
identity and exactly two ZIP entries verified. No console execution yet.

The actual `upstream/dlls/win32u/driver.c` Switch branch now registers the
Vulkan display driver when either `WINE_NX_OUNCEVK` **or**
`WINE_NX_MESA_SWITCH` is built. Previously the OunceVK Vulkan source was
compiled but Wine's production null display driver could lack `pVulkanInit`,
causing Windows Vulkan initialization to fail before the backend ran.
The new production-extracted executable regression tested registration and
`vulkan_driver_init` under all three OunceVK/Mesa/no-backend configurations;
all passed. Source-derived EGL window ownership, Vulkan VI surface,
OpenGL, external-memory and graphics regressions passed, plus fresh
AArch64 compile of `driver.c`, `winnx_opengl.c` and `winnx_vulkan.c`.

Native Wine PE ntdll bootstrap now uses an atomic three-state guard:
unstarted, in-progress and ready. Reentrant PE callbacks get a real
`STATUS_DLL_INIT_FAILED` until initialization finishes; failed heap/version/
indexes stages release the guard, and completion is published only after
the real PE heap, version/locale, index sharing and critical-section binding
succeed. Focused source checks for completion order, reentry, and rollback
pass; native AArch64 production compilation succeeds.

Separate genuine Windows PE32 and PE32+ Vulkan probes are now cross-built
at `switch/autorun-nx2/drive_c/nx2-pe32-vulkan-smoke.exe` and
`nx2-pe64-vulkan-smoke.exe`; they create Win32 surfaces, real command-buffer
clear-color frames, queue submissions, swapchain presents and a forced
resize/recreation, reporting each Vulkan failure to a **guest-created** file.
Neither guest program has executed on Switch 2. See the detailed
`nx2/HARDWARE-TEST-2683.md` for no-reboot NRO replacement, matching ARM64
PE DLL dependency, ordered PE64/PE32 smokes and game-frame evidence.

Additional new genuine Windows PE32/PE32+ D3D11/DXGI probes were compiled
at `switch/autorun-nx2/drive_c/nx2-pe32-d3d11-smoke.exe` and
`nx2-pe64-d3d11-smoke.exe`. Both link real d3d11.dll, kernel32 and user32;
they create Win32 swapchains, clear changing render targets, present through
DXGI, release the buffers and resize/recreate at frame 120, logging each
HRESULT to guest-created files. PE import architecture/relocations were
validated; no host or Switch 2 rendering execution is claimed. The GDI
frame tests draw with genuine GDI `FillRect`/window DC calls and require
separate screen video: this Wine tree's `NtGdiFlush` returns TRUE without
doing a separate presentation flush, so it cannot establish that frames
reached the Switch display.

## 2682 Wine XInput reconnect release — preceding (not hardware-tested)

`build/autorun-nx2-xinput-reconnect-2682.nro` and its paired
`build/autorun-nx2-xinput-reconnect-2682-nro-only.zip` cross-built through
`build-full-nx2.ps1 -SkipWidl`, preserving all preceding releases. The NRO
is 34,041,904 bytes, SHA-256
`436319E12DFD90F786608CA56300630B8182F7D60A5B7C97994415784A5243EA`;
the ZIP SHA-256 is
`5B7A742DA369877DB40D0A07DA764F21FFD4DD51C910E088E6C3923233FB2DB2`.
Verified NRO0, `nx2-xinput-reconnect-2682` marker, `__SWITCH2__` target flags,
staged NRO hash and exact two-entry NRO-only ZIP with matching binary.

The production Switch XInput Unix-call bridge previously reused its last
gamepad packet when the pad disconnected and reconnected with identical
buttons, and when switching back from keyboard/mouse mode. It now tracks
connection transitions under the pad mutex and increments the XInput packet
on reconnection regardless of identical button values. The actual
`xinput_unix.c` host test, including native and WoW64 call tables, physical
disconnect/reconnect and keyboard-mode transitions, passed compiled native
execution under WSL Ubuntu GCC. This corrects observable Windows controller
state semantics, but actual device/game input remains unverified.

The blocker from 2681 remains: the existing ARM64 PE ntdll.dll in the
offline payload exports the obsolete loader-index helper ABI. The 2682 Wine
NRO fails safely before invoking that helper, and an ARM64 PE rebuild with
`wine_nx_bind_loader_indexes_v2` must be deployed separately before genuine
PE32/PE64 program execution can be verified. No game is yet demonstrated
playable on physical Switch 2. No-reboot installation and sequential guest
tests are documented for this exact build in `nx2/HARDWARE-TEST-2682.md`.

## 2681 loader ABI safety release — preceding (not hardware-tested)

`build/autorun-nx2-loader-abi-2681.nro` and matching
`build/autorun-nx2-loader-abi-2681-nro-only.zip` cross-built with
`build-full-nx2.ps1 -SkipWidl` and passed NRO0, embedded
`nx2-loader-abi-2681` marker, `__SWITCH2__` flags, staged hash and exact
two-entry ZIP integrity checks. NRO SHA-256:
`52A3CF9802A832AED4ABB55F5F2CEB646DB21E7DEB2E1372B800A091AEFC07EE`.
ZIP SHA-256:
`EA06A1B9730A9424153ABD4E95E4D1FE487CC4A2FEF1A5DE390BE6AC1154B532`.
The new production native/PE loader now resolves **only**
`wine_nx_bind_loader_indexes_v2` in PE ARM64 ntdll.dll and checks its four
pointer arguments' return token. The prior 2679 offline PE DLL exports the
different **zero-argument** `wine_nx_init_loader_indexes`, proven via PE
export table and disassembly to rewrite native module index node links.
Requiring a versioned export prevents old DLL code running with new ABI;
an incompatible DLL fails before the index helper executes. The source
contains the correct v2 PE function and export definition, but the full
offline PE DLL has **not** yet been rebuilt to match; no PE32/PE64 or game
execution is proven by the NRO-only release.

Also compiled separate authentic x86 PE32 and x64 PE32+ Windows thread/TLS/
heap/synchronization probes into `switch/autorun-nx2/drive_c/`, in addition
to the GDI/XInput changing-frame probes described below. Each thread test
launches four Windows API threads, uses Windows mutexes and per-thread TLS,
joins and validates worker exit status, and writes actual guest progress
messages on success. No physical Windows thread execution is verified.
See `nx2/HARDWARE-TEST-2681.md` for exact no-reboot installation, PE64-first,
PE32-second logs, guest output and changing frame/controller tests.

## 2680 integrated Wine changes (unverified on physical hardware)

The preceding **Wine-only** release is
`build/autorun-nx2-shared-loader-gl-fpu-2680.nro` and its matching
`-nro-only.zip`, with marker `nx2-shared-loader-gl-fpu-2680`, NRO SHA-256
`3C0CA968C050CD3720D7E618C32857E0A38D7B725192AF3A232420693865E6C1`.
`build-full-nx2.ps1 -SkipWidl` finished successfully, including production
AArch64 Wine, OpenGL and Box64 objects. This release integrates native/PE
ntdll loader index/lock sharing (instead of corrupting intrusive module
links by inserting nodes twice), serialized NWindow/EGL creation/destruction,
and WoW64 inline Unix-call floating-point/SIMD context synchronization.
The new index-sharing fixture passed compiled execution; source-derived
OpenGL surface, Vulkan WSI, XInput, critical-section bridge and WOW64 loader
regressions also passed on host. The changed Box64 executable regression
cross-built for AArch64 but could not run without a compatible target.

Two additional genuine Windows graphical tests were built separately:
`switch/autorun-nx2/drive_c/nx2-pe64-frame-smoke.exe` and
`nx2-pe32-frame-smoke.exe`. Each imports KERNEL32, USER32 and GDI32, draws
changing Windows GDI frames, queries XInput/keyboard state and writes its
guest log only upon Windows API execution. These programs have not executed
through NX2 Wine or on physical Switch 2 hardware.

**Blocking dependency:** The legacy ARM64 PE copy under
`switch/wine/drive_c/windows/system32/ntdll.dll` lacks the
`wine_nx_init_loader_indexes` export, but the **actual full offline payload**
under `build/nx2-offline/switch/autorun-nx2/drive_c/windows/system32/ntdll.dll`
does export an older **zero-argument** version. Its ARM64 disassembly shows
it reinitializing a separate hash table and inserting existing module links.
The new four-argument PE binder source and `.spec` return a versioned
`0x4e583249` token when native/PE indexes and locks are shared. The offline
PE DLL remains unchanged, so a matching Wine PE DLL build/deployment is
required before the new loader-index stage can succeed. The offline bundle
does contain ARM64 kernel32/user32/gdi32; their absence from the *legacy*
`switch/wine` directory is not a missing-offline-dependency finding. The
NRO-only ZIP intentionally includes no PE DLL or kernel-related components.
The 2675 hardware evidence
remains the latest for PE32/PE64: PE32 enters native `RtlCreateHeap` with no
observed return, PE64 stops during ARM64EC loader context continuation.
No PE32/PE64 guest smoke, Windows-generated frames, controller interaction or
playable game is physically proven by 2680. The correct test steps and paths
are in `nx2/HARDWARE-TEST-2680.md`; prior numbered builds are preserved.

## Physical fixed-low mapping probe result

The user supplied a photo of the guarded native probe on a physical Switch 2.
The probe reports kaiHEN protocol 7, `sdmc_mount=0x00000000`, `log=open`,
ordinary mapping syscall hints present, `map_physical_2c=1`, and privileged
`create_shared_50=0` / `map_transfer_51=0`. The alias region begins at
`0x21e8600000`, and the stack region at `0x7884600000`, both far above
Windows `KUSER_SHARED_DATA` at `0x7ffe0000`. Crucially, the actual call
`svcMapPhysicalMemory(0x7ffe0000, 0x1000)` **failed** with `0x0000dc01`.
Libounce decodes that as kernel `InvalidMemoryRange` (module 1,
description 110). No page was mapped, so there was no permission or
write/read roundtrip to validate. Native JIT execution still returned 42.
The absence of a copied `platform-probe.log` does not invalidate the visible
result; the console reports it opened the SD log. This rules out using
`svcMapPhysicalMemory` at this fixed low address in the tested process.
Wine's fixed-address requirement remains unsatisfied, and no PE entry point
has executed. The next implementation route requires an authorized kaiHEN
service extension for general low-address mappings or coordinated guest
address translation across Wine and the CPU translators.

## Guarded fixed-low physical-memory experiment prepared

The official libounce interface exposes `svcMapPhysicalMemory` (SVC `0x2c`),
but the supplied physical logs do not establish that it can map the required
`0x7ffe0000` page. A new native probe now checks syscall hints and an unmapped
destination before attempting one page, then queries actual permissions,
checks a real write/read roundtrip, and unmaps it. It reports every outcome
under `[LOWMAP]`; no Wine mapping path was changed on the strength of an
unverified capability. The new probe cross-compiled and its standalone ZIP
passed 7-Zip integrity verification. NRO SHA256:
`0cf80d121b9890bbab81a14e942434a4f5aed0c3cee9f5b398d54e2af45f7066`.
See `nx2/HARDWARE-TEST.md` for the exact console run. The previous staged
probe file was locked during the staging copy, so this build is staged under
the separate `autorun-nx2-lowmap-probe.nro` name. No hardware result for the
new test exists yet.

## Corrected reading of supplied `logs2` hardware traces

The supplied `switch/autorun-nx2/logs2/nx2-pe64-smoke.log` **does** identify
`[BUILD] nx2-vm-2642`. Its matching `autorun_runtime.log` also identifies
`nx2-vm-2642`. This proves the new native heap page-table allocation completes
on physical NX2 hardware for PE64, followed by successful Wine virtual-memory
initialization. The next operation is the fixed writable
`KUSER_SHARED_DATA` map at `0x7ffe0000`; the NX2 backend explicitly rejects it
because that address is outside the permitted stack region (`errno=134`,
`STATUS_INVALID_PARAMETER`). The previous statement that no 2642 hardware log
was available was incorrect.

The supplied `logs2/nx2-pe32-smoke.log` identifies `[BUILD] nx2-vm-2641` and
stops at the old page-table allocation. It does not validate the 2642 native
heap change for PE32. The available platform-probe log predates the refreshed
probe and lacks the new alias/stack region and mapping-hint observations.
Neither trace shows a PE entry point or Windows API call executing.

## Lichii emulator check

The installed Lichii `nx2-build-83` was tested from PowerShell with the
staged `autorun-nx2-probe.nro`. Its log confirms `Load: Loading
autorun_nx2_probe`, so the emulator can recognize this NRO. It then reports
repeated unmapped writes at address zero and a `FakePageFaultHandler` error
described by Lichii itself as a likely Dynarmic error. The probe's SD-card
`platform-probe.log` is zero bytes; none of its VM/JIT measurements were
recorded. A separate Wine NRO CLI attempt produced no `Load: Loading` entry
or Wine trace. Thus Lichii has **not** executed the NX2 runtime or a PE test.
These emulator outcomes are useful bring-up evidence, but they cannot verify
kaiHEN hardware mappings, permissions, or genuine translated execution.

## Latest host recheck and hardware handoff

The native probe now logs actual alias/stack region bounds and loader syscall
hints for ordinary, shared, physical, and transfer-memory mapping. It does
not invoke privileged mapping services or infer success from a hint. Probe
cross-build PASS; staged probe SHA256
`8ef17b7ce3a2f07f0626180331fea2b2895b3cd18eef83ec553e2fafccdb782e`.
The offline package was restaged, and `nx2/verify-build.ps1` passed with the
new probe hash and all 1,611 DLLs. Run the refreshed probe once and preserve
`logs/platform-probe.log` alongside the PE64/PE32 logs below. No hardware
result from this refreshed probe is available yet.

Rebuilt `nx2-vm-2642` with `build-full-nx2.ps1 -SkipWidl` on 2026-11-28.
The staged NRO remains byte-identical (SHA256
`469c03b8548ef39abc95544e03babcab276fbe110e278bf3ce43c2aa091fd92c`).
`nx2/verify-build.ps1` passed the NRO, object flags, 1,611-file offline
payload, authentic PE import tables, and Switch 1 preservation checks.
`nx2/check-wine-vm-backend.py` passed its host-mocked permission, data move,
ownership, and rollback checks using `py -3`.

The newest available physical PE logs identify build `nx2-vm-2641`; there is
still **no console log for `nx2-vm-2642`**. The latter's native heap fix is
therefore unverified on hardware. The fixed writable `KUSER_SHARED_DATA`
placement at `0x7ffe0000` remains unsupported by the current NX2 stack-region
mapping backend. The physical protocol-7 JIT success does not grant the
privileged process-code mapping SVCs needed for that address. No genuine x86
or x64 PE execution can be claimed. The exact next test is to replace the
SD-card NRO with this hash, run PE64 then PE32 as in `nx2/HARDWARE-TEST.md`,
and return both fresh `logs/nx2-pe*-smoke.log` files plus
`logs/autorun_runtime.log`. Check that each reports `[BUILD] nx2-vm-2642`.

## New physical tests in PE64 → PE32 order; NX2 native-metadata allocation fix

The uploaded `nx2-pe64-smoke(2).log`, `nx2-pe32-smoke(4).log`
and `autorun_runtime(6).log` all show build `nx2-vm-2641`.
With **PE64 launched first**, Wine passed its 2,098,184-byte
`virtual_init` page-table allocation, recorded the kernel stack
region `0xf9ba00000–0x101ba00000`, reserved 3,898 MiB of guest
virtual-address space, and reached `[INIT] virtual memory ready`.
The next fixed writable map to Windows `KUSER_SHARED_DATA` at
`0x7ffe0000` failed with `[HMAP] ... errno=134` and
`STATUS_INVALID_PARAMETER (0xc000000d)`. The later `errno=88`
printed by the outer failure handler was not the inner mapping
error; the handler has been corrected not to report a potentially
overwritten errno.

With **PE32 launched second**, the log reached
`[NX2 VM] page tables allocating bytes=2098184` but did **not**
reach `page tables allocated` or an explicit allocator failure.
The log alone cannot distinguish a fault, a deadlock, or an
interrupted allocation. The size rounds to 513 memory pages,
one page beyond Wine's 512-page backing arena, causing the old
NX2 `mmap` path to enter chunked `svcMapMemory` mapping.
The source's direct backing-allocation path can attempt a 4 MiB
aligned heap allocation while VM locks are held, but this is
**not proven** to be the actual stall. The order dependence is
an observation, not proof of a cross-launch leak.

Wine's page-protection directory, free-range index, and
`file_view` descriptors are **internal native metadata**,
not guest pages. For NX2 only, `virtual.c` now allocates the
initial metadata arena and subsequent descriptor/protection
blocks via libounce's native `calloc` rather than guest
`mmap`, removing the unnecessary stack-region mapping,
kernel move, and related VM-lock sequence for those objects.
Switch 1 mappings are untouched. The fixed-page mapping guard
also logs its unsupported range directly to the game log, and
the outer `KUSER_SHARED_DATA` error reports status without
an unreliable errno.

**New NRO build ID:** `nx2-vm-2642`. Cross-build and link PASS,
SHA256 `469c03b8548ef39abc95544e03babcab276fbe110e278bf3ce43c2aa091fd92c`
for `switch/autorun-nx2/wine-nx-runtime.nro` (34,021,424 bytes).
The host-mocked SVC contract test passed, and offline staging
verified all 1,611 DLLs. This build's native metadata allocation
change **has not yet been verified on the console**. It does
not resolve the separate unsupported fixed guest mapping at
`0x7ffe0000` or establish PE execution.

## Latest hardware logs: PE64 enters virtual_init; mixed-target compile bug fixed

The new supplied `autorun_runtime(5).log`,
`nx2-pe64-smoke(1).log` and `nx2-pe32-smoke(3).log` confirm the new runtime
entry marker executes on hardware for **both** machines:
`[NX2 VM] virtual_init enter machine=0x8664` (PE64) and
`machine=0x014c` (PE32). PE64 still produces **no** subsequent
`[INIT] virtual memory ready` or `[VA]` output, so its actual failure
inside `virtual_init` is unproven. PE32 completes virtual initialization,
then still reports an unsuccessful mapping at Windows shared-data address
`0x7ffe0000` (`errno=134`).

Auditing the **actual generated CMake flags and NRO strings** exposed a
material build error: `runtime.c` received `__SWITCH2__`, but the
separately compiled `wine-virtual-real` and `wine-horizon-real` object
targets **did not**. Therefore the last artifact contained its runtime
entry marker but **not** the intended NX2-specific virtual-memory diagnostic
strings and cannot be used to verify that every intended NX2 VM branch
executed. Earlier source-based attribution of errno 134 specifically to
`nx2_data_mapping_region` was premature for that binary.

`upstream/horizon-wine/CMakeLists.txt` now conditionally adds `__SWITCH2__`
to `WINE_SWITCH_NTDLL_DEFS`, preserving Switch 1 flags. The newly rebuilt
NRO contains explicit ntdll markers for pthread initialization, address
limits, ARM64EC cap, writewatch, page-table allocation, rejected fixed maps
and initial USD mapping failure. An explicit check replaces Release's
compiled-out assertion before dereferencing a failed page-table allocation.
`nx2/verify-build.ps1` now verifies both CMake object-target flags and the
actual linked diagnostic strings to prevent this regression. Cross-build
success does not establish PE execution or fix the fixed-address constraint.

**Final corrected build:** `build-full-nx2.ps1 -SkipWidl` PASS, NRO0/AArch64
PIE verified, SHA256
`a3fb0176447a491e05008edff33da06aaef533499c85c570981a42a605682353`
for `switch/autorun-nx2/wine-nx-runtime.nro` (34,021,424 bytes).
`nx2/check-wine-vm-backend.py` PASS (host-mocked SVC behavior only).
`nx2/package-offline.py --stage` PASS (1,611 verified DLLs).
`nx2/verify-build.ps1` PASS, including newly added compile-definition and
linked-string regression checks and unchanged Switch 1 runtime. There is
**no physical run of this corrected build yet**. Copy its single new NRO to
`sdmc:/switch/autorun-nx2/wine-nx-runtime.nro`, retaining the existing
verified offline payload, then save fresh PE64 and PE32 program logs.
Its log `[BUILD]` identifier is `nx2-vm-2641`; earlier hardware runs reported
`nx-amd64-fex-2640`. Do not confuse those builds.

## New physical hardware logs: PE32 fixed-low mapping blocked, PE64 early stop

The latest supplied `nx2-pe32-smoke(2).log` reaches Wine's native stack
region discovery (`0x693b600000–0x69bb600000`), early guest virtual-address
reservations (3,898 MiB), and `[INIT] virtual memory ready`. It then stops
at `[HMAP] map_backing failed addr=0x7ffe0000 ... errno=134`. This address
is Wine's fixed `KUSER_SHARED_DATA` page. The installed newlib headers
define errno 134 as `ENOTSUP`. Once built with `__SWITCH2__`, the intended
`horizon.c:nx2_data_mapping_region` rejects such an address **before**
`svcMapMemory` because the target lies outside the kernel stack-mapping
region. The earlier hardware binary lacked the consistent ntdll compilation
defines, however, so its error alone does **not** establish which code branch
produced errno 134 or that the kernel rejected a syscall.

The official Horizon API only permits the ordinary `svcMapMemory` destination
within the process stack region, whereas `svcMapPhysicalMemory` maps within
the alias region. `svcCreateSharedMemory`, mapping transfer memory into
arbitrary space, and process-code mapping need capabilities not established
for the game-role NRO. kaiHEN protocol 7's supported JIT publishing does not
provide arbitrary fixed low-address writable data mappings. An existing
library allocation or `virtmemAddReservation` does not solve this hardware
placement requirement. **Full Wine fixed-VA and PE execution remain blocked**,
pending supported kernel VM functionality or a much larger guest-address
translation implementation. No privileged kernel operation was bypassed.

The PE64 log `nx2-pe64-smoke.log` and the matching
`autorun_runtime(4).log` stop immediately after
`[INIT] Wine paths/unix bridge ready`; no PE64 kernel mapping result or
successful `virtual_init` appears, so that stop's cause is unproven. The
`platform-probe.log` again shows kaiHEN protocol 7 and successful native
JIT execution returning 42. The SDL/OpenGL ES 2 launcher also initializes.
The warnings about core 3, network DLL discovery, and missing SD read cache
precede successful game selection and are not evidence of this mapping error.

The probe's `[JIT] created type=0` does **not** establish privileges for
native SVCs 0x73/0x77/0x78. Binary inspection of the installed libounce and
kaiHEN archives confirmed that kaiHEN supplies JIT mapping hooks through
RO commands 65010/65011 and that libounce uses type 0 for this fallback
path. The direct kernel CodeMemory branch would report type 1 and requires
capabilities for SVCs 0x4B/0x4C; there is no evidence it can map a writable
owner view at `0x7ffe0000` on this console.

For the next useful runtime trace, the NX2 runtime now emits urgent
`[NX2 VM] virtual_init enter`, a page-table allocation size and completion
marker, plus an explicit `[FAIL]` when `KUSER_SHARED_DATA` allocation
is rejected. The NX2 low-window warning no longer suggests installing
Switch 1 Atmosphere patches. The refreshed full cross-build passed, creating
`switch/autorun-nx2/wine-nx-runtime.nro` with SHA256
`38a264df20896c2e16a19197f7eb736a856a9e031d6741191a8db7645298314e`.
That build adds diagnostics and error clarity; no hardware fix for 0x7ffe0000
is claimed.

## NX2 Wine VM data-mapping backend: host-built, hardware unverified

Implemented an NX2-specific guest **data-memory** backend in
`upstream/dlls/ntdll/unix/horizon.c`. The existing Switch 1 process-code
mapping path remains intact behind compile guards. NX2 now checks the
ordinary SVC permissions 0x02/0x04/0x05 and uses `svcMapMemory` to move
page-aligned heap backing to a free guest address and `svcUnmapMemory` to
restore the source. A source stays tracked as borrowed until unmap succeeds,
including error and rollback paths. Non-fixed allocations search the
documented stack-mapping region using `virtmemFindStack`; the map operation
checks its destination against the kernel-reported stack region. A fixed
mapping outside that region fails with ENOTSUP rather than pretending
arbitrary-address aliases are available.

Wine's x86/x64 guest executable pages are translated as **readable data**,
while the separate generated ARM64 code remains in the already integrated
kaiHEN JIT arena. `svcSetMemoryPermission` is attempted only for
non-executable None/R/RW page requests, and unsupported kernel permission
transitions fail explicitly. **The kernel is not known to permit these
transitions on all `svcMapMemory` destination states.** NX2 also avoids
fault-driven anonymous and file-view lazy commits until supported exception
delivery is verified. `virtual.c` now retains its old page metadata when
NX2 native protection changes fail, rolls back new allocations with failed
executable-page protection, and reports placeholder transition errors.

`C:\Python314\python.exe .\nx2\check-wine-vm-backend.py`: **PASS** using
host-mocked kernel calls for destination bounds, permission lowering,
borrowed backing, map/unmap errors and rollback. Full Wine NX2 cross-build,
ELF link and NRO creation: **PASS**, producing
`switch/autorun-nx2/wine-nx-runtime.nro` with SHA256
`cfe7e8083294355821dfdf3b69d75c7056b0930079c8632f2ebef5e6074f7d7`.
These are host checks. The physical console has **not** validated a single
fixed `svcMapMemory` guest mapping or permission transition yet. Native
Win32 image placement outside the kernel stack mapping region, full section
aliases, demand-fault delivery, and translated PE32/PE32+ execution remain
unverified or unsupported with the documented game-role APIs; full Wine VM
compatibility cannot yet be claimed.

## Physical NX2 platform probe: JIT and filesystem pass

The supplied hardware screenshot confirms the startup SD mount is present,
the duplicate mount is skipped, and fopen succeeds. Both mkdir calls
return errno 17 (existing directories). kaiHEN protocol 7 matches the
expected protocol. The own-process handle is available, but all three
legacy syscall hints (0x73, 0x77, 0x78) are zero. This directly explains
the ENOSYS return in check_code_memory_syscalls(); it does not establish
the result of invoking those syscalls. The address space is 39-bit and
the ASLR reservation succeeds; fixed mapping and exception delivery are
explicitly NOT_TESTED. The worker thread returns 42, and JIT creation,
RX permission query (5), execution returning 42, and close all succeed.
The reported total and used process memory are 9596567552 and 9592549376
bytes respectively; these counters are not a measurement of free guest RAM.
PE32, PE32+ and graphics remain NOT_TESTED in this probe. A supported NX2
general-purpose memory backend remains the next Wine blocker.

## Documentation-based probe mount fix

Checked libnx startup implementation (switchbrew/libnx
`nx/source/runtime/init.c`): the default `__appInit` invokes
`fsInitialize()` and `fsdevMountSdmc()` *before* `main()`.
`nx/source/runtime/devices/fs_dev.c` refuses duplicate names in
`fsdevMountDevice()`, while `fsdevMountSdmc()` can surface the
duplicate as `LibnxError_OutOfMemory`. The probe incorrectly called
`fsdevMountSdmc()` again and only attempted to write its log when
that redundant call succeeded. This explains the missing log if the
default SD mount is present, although physical verification is pending.
The corrected probe checks `fsdevGetDeviceFileSystem("sdmc")` first,
reuses an existing mount, mounts only when absent, and leaves automatic
unmounting to the runtime. Mount/mkdir/fopen errors remain visible on-screen.
The updated native NRO cross-build passed. SHA256
`cd1ce79936fbdd616238f951f57731d4aec3a8f89aef9a752234b8066324e043`.

## Native probe log not created: diagnostics update

The user reports launching `autorun-nx2-probe.nro` but finding no
`platform-probe.log`. Inspection found the probe only attempted to create
the file if `fsdevMountSdmc` returned success, and it did not report
mount/mkdir/fopen errors. The native probe now prints those exact return
values on screen, accepts an existing sdmc mount, and attempts
`sdmc:/platform-probe.log` if the project logs path cannot be opened. The
probe rebuilt successfully, SHA256
`f262fd918ff5b9a043cbe2b98ce24e101ac3286a4a48059d5d296a12f5ce4846`.
Filesystem functionality and successful log creation have not yet been
verified on physical hardware.

## Hardware run 2: Wine memory backing blocked

Both supplied logs now reach [NX2 BOOT] per-program logging returned,
[CPU] FEX-2609 and [INIT] Wine paths/unix bridge ready. The next and final
line is [HMAP] create_backing failed addr=0x5e4f343000 size=0x201000
prot=0x3 errno=88. Newlib defines 88 as ENOSYS. The first operation in
create_backing_locked is check_code_memory_syscalls(), which requires
loader hints 0x73, 0x77, 0x78 and a valid own-process handle. At least
one missing prerequisite is the leading explanation; the logs do not
identify which. The installed kaiHEN JIT alias API does not provide a
general fixed-address RW mapping and permission-management replacement.
Do not bypass the syscall check or install Switch 1 patches. The platform
probe now reports the four prerequisite values; these are hints, not
proof of successful mappings. A real NX2 memory backend remains needed.
No translated PE execution has been observed.

## Hardware run: launcher passes, PE32 startup stops

The supplied autorun_runtime(1).log records a 39-bit address space, SDL
OpenGL ES 2 launcher ready in 75 ms, and selection of nx2-pe32-smoke.exe.
The last recorded line is [SETTINGS]; the user reports the per-program
log is empty. This suggests, but does not prove, a stall in open_game_log.
NX2 now avoids reopening the active runtime log for copying, uses native
SD I/O without the inherited cache during bring-up, uses unbuffered logs,
and records [NX2 BOOT] markers before and after per-program log opening.
Switch 1 behavior is preserved. Startup history remains in the main log.
Physical confirmation of the change and PE execution are pending.

## Hardware screenshot: HOC loader recovery, fixed in host build

The user supplied a screenshot containing the exact NX2 launcher dialog:
`Boot configuration recovery / HOC loader recovery needs attention`.
Its source was traced to `horizon-wine/source/launcher_setup.c:133-136`,
where `setup_boot_recover("sdmc:", ...)` runs when the Switch 1 Quick Setup
is offered. The recovery routine reaches `setup_boot.c:883-884` if a HOC
loader transaction cannot be recovered. This UI was evidence of a wrongly
enabled Switch 1 boot-setup workflow in the NX2 launcher, **not** proof that
the NX2 Wine core or Windows PE loader had failed.

`horizon-wine/source/launcher.c` now uses NX2 compile conditionals to
exclude the automatic Quick Setup trigger, the Hekate/HOC/Mesosphere recovery
entry, and misleading Switch 1 setup instructions. Explicit Quick Setup on
NX2 displays a kaiHEN/hbmenu explanation, while Windows DLL installation
remains independently available under Settings > System. No Hekate INI, HOC
loader or console system partition was edited during diagnosis or rebuild.
The original Switch 1 source path remains unchanged behind `#else`.

**Corrected NRO rebuilt and offline package refreshed:** SHA256
`80619c6dfcf04ea1a18b9c106da74068b8dc8cb86d0c958573be8bb2b48d47a3`,
34,037,808 bytes, at
`switch/autorun-nx2/wine-nx-runtime.nro` and
`build/nx2-offline/switch/autorun-nx2/wine-nx-runtime.nro`.
The static build verification passed after repackaging; hardware testing
of the corrected version is pending. Earlier hashes in this document are
historical and must not be used to identify this fix.

## Latest build (supersedes historical bring-up notes below)

**Full original Wine ARM64 host build + native NRO: PASS. Physical runtime:
NOT TESTED.** The earlier FFmpeg, media, Box64, allocator, SDL2, and Wine IDL
build blockers described below have been resolved for the full runtime target.
The original upstream commit stays pinned at
`1ac9b6cf37b90f2d5783dd7ef389bebbe1c68877`; the NX2 port maintains
uncommitted source changes on top of that revision.

Run these reproducible Windows commands from the project root:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\build-full-nx2.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\nx2\build-pe-smoke.ps1
& C:\Python314\python.exe .\nx2\package-offline.py --stage
```

The full build links `build/upstream-nx2-audit/wine-nx-runtime.elf` (ELF64
AArch64 position-independent) and creates
`switch/autorun-nx2/wine-nx-runtime.nro` (NRO0, 34,086,960 bytes,
SHA256 `42a597edcb0cc921d6fda96b42f498bf34a67cf6fb7a8789ce4c5ad465e6264b`).
It
compiles the upstream Wine in-process server, NTDLL/PE loader, Win32u,
launcher, audio and input adapters, Box64 interpreter and ARM64 dynarec, FEX
integration, WoW64, ARM64EC adapters, original winevulkan Unix thunks and the
Win32u Vulkan driver. OunceVK exports the actual `vkCreateViSurfaceNN`
entrypoint linked by this driver. No graphics runtime behavior has been tested.

### Actual integration changes

- `cmake/Media.cmake` verifies clean pinned FFmpeg
  `3a0867c2bfda4a4d4309ca1a8cbdc6175e67f587`, compiles it with the
  Switch 2 CPU and libounce, and uses LLVM for FFmpeg host tools. Five actual
  AArch64 media libraries were built. The original Wine WIDL generator and
  259 interface-header targets were also compiled/generated.
- `horizon-wine/CMakeLists.txt` selects the libounce/OunceVK toolchain,
  links pinned Box64 `2f130fab1d6e1a4ee8a71dc60cfdfcc839ad192a`,
  compiled media, SDL2/SDL2_ttf, curl, kaiHEN and core libraries, and
  excludes Switch 1-specific boot payload/forwarder assumptions. Original
  Switch 1 paths remain behind conditionals.
- `native_heap_nx2.c` uses the actual libounce allocator to avoid the
  observed duplicate newlib `_malloc_r` failure. Process free-memory
  estimates come from real `svcGetInfo` calls; unsupported detailed allocator
  statistics are explicitly unavailable.
- `fex_jit.c` and `wow64_box64_dynarec.c` use `libounce` Jit objects
  plus `kaihenJitPublishRanges` on NX2 to publish modified translated-code
  ranges from staging memory to RX. The original Switch 1 RW/RX code remains
  unchanged. This integration compiles, but requires real hardware checks of
  JIT permissions, alias synchronization, and execution across threads.
- FEX's real source was fetched at its upstream pin
  `395b132f346b1a45def246d10c52245edba1ef02` and the upstream
  `horizon-wine/fex/horizon.patch` was applied; the patch SHA256 is
  `af9728e14310751b15a9010e535deaf5d29f475ee52facd70af094ccfa7981ca`.
  `nx2/bootstrap-fex.sh` reproduces this operation without resetting other
  changes. Building the FEX Windows ARM64EC CPU DLLs from this source still
  requires an audited LLVM-MinGW toolchain providing
  `arm64ec-w64-mingw32-clang` and
  `aarch64-w64-mingw32-clang`; these executables were absent from the local
  installed toolchains. The manifest's prebuilt FEX DLLs are staged, but
  are not proven to work on the console.
- `dlls/win32u/winnx_vulkan.c` and the Wine Vulkan thunks compile with
  OunceVK's real `VK_NN_vi_surface` path. NVK-only external memory/native
  shared handles are unavailable; DXVK/VKD3D-Proton and game rendering are
  **not** validated. No graphics success is inferred from linking.
- The NX2 runtime now uses `sdmc:/switch/autorun-nx2/` for its files,
  DLLs, logs and generated console paths, isolating it from Switch 1's
  `sdmc:/switch/wine/` package.
- Wine's built-in Unix loader defaults use the NX2 path. The update installer
  on NX2 accepts only archives rooted at `switch/autorun-nx2/`, preventing a
  Switch 1 release archive from being applied to the NX2 root. Switch 1
  installer behavior is unchanged.
- An explicit `headless-test.txt` marker selects **only** the generated
  PE32/PE32+ smoke executables for a real Wine startup path without requiring
  the SDL launcher to draw successfully. The marker is opt-in; the regular
  launcher remains the default. See `nx2/HARDWARE-TEST.md`.

### Offline hardware payload and Windows test programs

The pinned Windows DLL submodule at
`67e2303dee9191b7ce4e2d1ccb47957d15c8a98b` contains a manifest
built from an older Wine source revision
`0f568da072d1f24fc131fc322205128657a9cdc5`. All **1,611** packaged
files passed exact SHA256 and size checks against that manifest; all declared
`requires.features` are present in the current Wine runtime interface
inventory. These are provenance-limited prebuilt Windows modules; they
have **not** been independently recompiled or executed. The game-fixes
submodule is pinned at `f9aad4c44c2c555fb71348b1bfd8857a5e5475ca`.

`nx2/package-offline.py --stage` builds an independent 978 MiB+
**hardware-test payload** at
`build/nx2-offline/switch/autorun-nx2/`, containing the full NRO, native
probe, 1,611 DLL files, manifest, classes.reg, fonts/NLS and two real PE
loader test executables. See `nx2-payload-audit.json` for the runtime NRO
SHA256, manifest SHA256, and tested file count. This folder is deliberately
separate from the existing Switch 1 assets.

`nx2/build-pe-smoke.ps1` uses LLVM + Windows SDK import libraries to produce
genuine **x86 PE32** and **x64 PE32+** samples that import real `KERNEL32.dll`
`CreateFileA`, `WriteFile`, `CloseHandle`, and `ExitProcess`. LLVM verified
machine codes 0x014c and 0x8664 and real import tables. Both binaries are
packaged, with selectors `target-pe32.txt` and `target-pe64.txt`.
Headless test selectors `headless-pe32.txt` and `headless-pe64.txt` bypass
only the launcher, retaining real DLL and PE execution.
The smoke builds use LLVM `/Brepro`; two consecutive builds produced identical
SHA256 values for the x86 and x64 files:
`39a32a8e5d6f3d1c5f533678da2f6906dd73fe9df4867354f02dc8f196c541e8`
and `3e67b060e4a42f9f8e59d16827fdd0e36fc41d0099bbd39ff0fbbdcb2f678c0a`.
Successful PE execution through Wine has **not** been observed.

### Host regression evidence and limitations

- Full Wine and OunceVK NRO incremental compilation/link and staging:
  **PASS** on the installed ounce-devkit. Box64 source generation is stable
  across reconfiguration, avoiding unnecessary recompilation of dynarec passes.
- PE32/PE32+ generation: **PASS**, import tables checked with
  `llvm-readobj`, deterministic SHA256 across two rebuilds.
- OunceVK hardware capability probe: **host PASS** cross-built an independent
  `autorun-nx2-vulkan-probe.nro`, querying real Vulkan instance/device
  extensions and device properties on physical hardware. Its result log
  `logs/ouncevk-probe.log` is still pending; Vulkan presentation remains
  untested.
- The verified offline compatibility payload includes prebuilt AMD64 DXVK
  `d3d11.dll` / `dxgi.dll` and VKD3D-Proton `d3d12.dll` /
  `d3d12core.dll`, plus Wine's own system DLLs and FEX modules.
  The pinned DXVK source revision is
  `b1a1c99ab52b687cf950d62c88bc2fa316b41663` (3.1.1), and
  VKD3D-Proton is `3b10bd7a7ec6a7347e616cf8bea59333afec2255`
  (3.0.1). Independent source builds require LLVM-MinGW, Meson and
  shader-tool dependencies. A package's presence is **not** evidence of
  actual DXVK/VKD3D initialization or graphics capabilities.
- Pinned DLL payload verification: **PASS**, 1,611/1,611 source-manifest
  hashes and declared runtime interface requirements.
- `check_dxvk_payload.py`, `check_classes_reg.py`,
  `check_config_json.py`, and
  `horizon-dlls/tools/test_compat_runtime.py`: **PASS** as host-side
  tests (using installed LLVM and/or MSYS GCC).
- Original full FEX/Box64 execution test suites require an AArch64 Linux
  host, a separate pinned FEX upstream source tree, or sanitizer libraries
  unavailable from the current MSYS host compiler. Attempts to run
  `check_fex_jit_bridge.py`, `check_horizon_native_view.py`, and
  `check_horizon_guest_reserve.py` on this Windows host stopped at compiler
  environment dependencies. These tests are **not passing tests**, and
  cannot substitute for real kaiHEN hardware measurements.

### Exact next blockers and physical evidence required

1. Boot the native probe on a real Switch 2 running supported kaiHEN from
   hbmenu and retrieve `switch/autorun-nx2/logs/platform-probe.log`.
   Confirm real process address-space size, total/used RAM, thread test and
   the actual AArch64 JIT routine returning 42.
2. Run `wine-nx-runtime.nro` and retrieve its `logs/` files. Confirm
   Wine/NTDLL environment initialization, actual fixed-address PE mappings
   and supported exception delivery. No such log has been supplied so far.
3. Select the real PE32/PE32+ tests (instructions: `nx2/HARDWARE-TEST.md`).
   Confirm the logged PE machine, loaded `KERNEL32.dll` imports, exit status,
   and creation of `drive_c/autorun-nx2-pe32.log` and
   `drive_c/autorun-nx2-pe64.log`. Compiled samples alone do not prove
   translated execution.
4. Validate FEX/Box64 JIT publication under concurrent execution, guest
   faults and code modification; verify that private Switch 1 exception
   ABI assumptions hold or replace with supported NX2 services.
5. Check OunceVK's extensions, Vulkan surface creation and presentation on
   hardware; build/verify DXVK and VKD3D-Proton game modules against the
   actual supported extension set. Native D3D shared memory interop and
   audio/controller behavior remain unverified.

The original full Wine NRO and all source targets needed for it compile and
link using the installed toolchain. The older optional
`wine-nx-pe-real-run-nro` source smoke target still has
a verified independent compiler failure in the obsolete
`HORIZON_STANDALONE_SYNTAX` shim (missing Wine TEB/rbtree definitions).
This target's failure does **not** affect the successfully linked full Wine
NRO or the separately compiled authentic PE32/PE32+ tests.

For `Clair Obscur: Expedition 33`, Steam's published Windows minimum calls
for DirectX 12 and 8 GB RAM
(`https://store.steampowered.com/app/1903340/Clair_Obscur_Expedition_33/`).
Actual usable Switch 2 RAM, correct Vulkan feature coverage, Windows game
startup and GPU performance remain unmeasured, so this is an investigation
target only.

**Milestone status:** native full runtime source compilation, native NRO
packaging, initial Wine Vulkan thunks, and pinned offline DLL staging are
host PASS. JIT/VM/exception physical validation, Wine startup, translated
x86/x64 execution, PE32/PE32+ execution, Vulkan presentation, real DXVK/
VKD3D-Proton, audio/controller integration, and game gameplay all remain
NOT TESTED on physical Switch 2. A full-functionality release and sustained
authentic Windows gameplay cannot be claimed. Clair Obscur: Expedition 33
remains a long-term high-resource D3D12/VKD3D compatibility target with
no functional NX2 validation.

---

## Historical initial bring-up (before full runtime build)

## Current result

**Milestone 1, host build: PASS.** The separate NX2 project builds an actual
64-bit AArch64 NRO against ounce-devkit/libounce/libkaihen on Windows using the
MSYS2 devkit. The ELF is position-independent (ELF64 AArch64, DYN); the generated
NRO has the `NRO0` header. This is a **diagnostic NRO**, not the Wine runtime.
All statements below distinguish host verification from hardware validation.

Run `powershell -NoProfile -ExecutionPolicy Bypass -File .\build-nx2.ps1` from
the project root. Verified cross-build output:

- `build/nx2/autorun-nx2-probe.elf` — 4,505,184 bytes
- `build/nx2/autorun-nx2-probe.nro` — 358,597 bytes
- `switch/autorun-nx2/autorun-nx2-probe.nro` — staged SD card copy
- NRO SHA256: `00457d8f3de4ea7b9ef5c303aace6270061d2a7417665475d37a76b895f5cd49`

The first build and a second incremental build completed successfully.

## Source and dependency audit

The source checkout is `upstream/`, pinned to
`autorunhq/autorun@1ac9b6cf37b90f2d5783dd7ef389bebbe1c68877`.
The upstream Git tree is clean; source changes are confined to the independent
`nx2/` project. Existing `switch/wine/` assets have not been executed.

Verified upstream pins:

| Component | Revision or identity |
|---|---|
| Wine/Autorun | `1ac9b6cf37b90f2d5783dd7ef389bebbe1c68877` |
| Box64 | `2f130fab1d6e1a4ee8a71dc60cfdfcc839ad192a` |
| FFmpeg | `3a0867c2bfda4a4d4309ca1a8cbdc6175e67f587` |
| horizon-dlls gitlink | `67e2303dee9191b7ce4e2d1ccb47957d15c8a98b` |
| game-fixes gitlink | `f9aad4c44c2c555fb71348b1bfd8857a5e5475ca` |
| Upstream Switch 1 image tag | `ghcr.io/autorunhq/switch-dev:2026.10.01` |

The gitlink submodules were not initialized. The upstream image has a version
tag, not a pinned image digest. A source build must verify these dependencies.

The unpacked Switch 1 distribution includes 102 PE files (91 DLL, seven EXE,
three DRV and one ACM), six marked ARM64 and 96 x86. No embedded certificate
table was found in these files. Most contain Wine builtin markers, but this is
not evidence that every component is trusted. Static inspection found no proof
of a Trojan; it also cannot certify the package as safe. The packaged runtime
SHA256 is `ecfca4e323d249559299212a1680afa509ead5563873e4fe84e777fdb0ecffb5`.
The existing `target.txt` and `args.txt` disagree on the target executable.
Neither the packaged NRO nor any EXE was run.

## Hardware validation — pending

The probe requires a **physical Switch 2 booted into compatible kaiHEN with
hbloader's ldr:ro service override**. Copy
`switch/autorun-nx2/autorun-nx2-probe.nro` to the SD card, run it from
hbmenu, press PLUS to exit, then capture
`sdmc:/switch/autorun-nx2/logs/platform-probe.log`.

The NRO exercises genuine `svcGetInfo` process RAM and address range values,
`virtmemFindAslr`/reservation, a worker thread, kaiHEN session status, and
`jitCreate` with a staged two-instruction AArch64 program. If executable
permission is verified, it calls the generated code and checks return value
42. All failures are recorded with Horizon result codes.

The following are **unverified**, even if host compilation succeeds:

- Fixed-address executable mappings and Windows image base placement.
- CPU exception dispatch and FEX's private exception ABI.
- Code memory alias publication across threads and translation cache coherency.
- Executing genuine x86/x64 code through FEX or Box64.
- The Wine server, PE32/PE32+ DLL loading, Win32 input, audio or OunceVK.
- Realistic free RAM, frame rate and sustained game stability.

## Full upstream Wine build — first verified blocker

Executed the untouched upstream CMake configuration through
`nx2/configure-upstream-audit.sh` with
`WINE_NX_AMD64=ON`, `WINE_NX_FEX=ON`, and Box64 interpreter/dynarec enabled.
The build system correctly detects GNU AArch64 16.1.0 through the Switch 2
toolchain, then stops at
`upstream/horizon-wine/cmake/Media.cmake:6`:

```text
Run horizon-wine/tools/bootstrap-wma.sh before configuring the runtime
```

That dependency is FFmpeg pinned to the revision above. Once fetched and
audited, `Media.cmake:28-30` still hardcodes Switch 1 libnx and A57 flags.
The existing `horizon-wine/CMakeLists.txt` also assumes Switch 1 SDL2,
turbojpeg/minizip/mbedTLS, Mesa archives, forwarder boot artifacts, and
fixed-address process memory operations. The local portlibs do not provide
`libSDL2.a`, so the complete original launcher cannot yet link unchanged.

Before advancing the full build, port these integrations to the corresponding
libounce/OunceVK services. The core runtime's `horizon.c` fixed-address code
mapping and `fex_jit.c` code aliases need physical validation. In particular,
the Switch 1 Atmosphere/Mesosphere/HOC boot payload bundling is incompatible
with this project's Switch 2 deployment requirements and must be excluded.

## Milestone ledger

| Milestone | Status |
|---|---|
| 1. Native NX2 toolchain and NRO build | **Host PASS**, physical launch pending |
| 2. JIT, virtual memory, threads, exceptions, RAM | Probe built; physical logs pending |
| 3. FEX/Box64 translated execution | Pending |
| 4. Full Wine startup and Windows DLLs | Pending |
| 5. Genuine PE32 / PE32+ execution | Pending |
| 6. Vulkan / DXVK / VKD3D-Proton | Pending |
| 7. Graphics, audio and controller | Pending |
| 8. Windows game gameplay | Pending |
| 9. Launcher and offline release | Pending |
| Expedition 33 compatibility | Long-term research only |

**External blocker:** there is currently no physical Switch 2 execution log
from this probe. No emulator or host result can establish kaiHEN's actual JIT
permissions, native mappings or exception behavior. Work requiring those
hardware capabilities is blocked pending the log.
# NX2 low-address mapping work (2026-11-28)

**2668 NX2 heap accounting (2026-11-29):** The installed libounce header
states that its mimalloc heap is not described by newlib's `fake_heap_*` or
`mallinfo`. This explains the 2659 hardware report of 9024 MB total and
9020 MB used despite substantial heap capacity. NX2 Wine memory reporting,
native allocator estimate, SD cache budget and progress display now use
`heapGetFreeSize()` (and `heapGetTotalSize()` for the display), while Switch 1
retains its newlib path. Cross-build and offline verifier pass. The staged NRO
SHA256 is `6214d0015b17465c3a43704e490637f4cd187b2922a1ce423dea30826ceb04f4`.
The complete offline folder has been restaged at `build/nx2-offline/switch`;
no 2668 ZIP or physical execution result exists yet. Available-memory
reporting on hardware and genuine PE execution remain unverified.

**2667 failed-remap alias tracking (2026-11-29):** On an RX-to-data
protection change, if mapping the data alias fails but RO successfully
restores its JIT RX alias, the NRO now marks the source pages borrowed again.
Previously `unmap_code_memory_range` cleared that bit and the restoration
left it clear despite an active alias. The host fixture injects this exact
failure and checks owner, RX state and alias tracking. NX2 cross-build,
native RX fixture, VM adapter test, offline verifier, all 1,611 pinned DLL
checks and Switch 1 preservation pass. NRO SHA256
`9d62393356b07699579e3553901b929b4a3403e4f0e77d35be9eb887782bfe68`.
The complete 1,737-entry package is `build/nx2-offline-2667.zip`, SHA256
`ca812eb18127a7a12a6007b3efd5033edef36c7b60ff73e694c9c6954b4e85cc`.
No 2667 physical execution result exists; genuine PE entry execution and
essential runtime services remain unverified.

**2666 RX rollback ownership fix (2026-11-29):** If RO accepts a native RX
mapping but refuses the subsequent undo after a failed permission check, the
NRO now records both `native_rx` and `native_code`. The kernel still owns that
exact JIT alias in this failure case; preserving both flags prevents later
subrange protection from splitting its backing metadata. The host fixture now
asserts this ownership after the failed undo. NX2 cross-build, native RX
fixture, VM adapter test, offline verifier, 1,611 pinned DLL checks and
Switch 1 preservation pass. NRO SHA256
`59b31a6771974fc33e6eb1284c5836e08d1b9729412bff3cd6888a9ca7683c56`.
The 1,737-entry offline package is `build/nx2-offline-2666.zip`, SHA256
`00eb68054956d436a4597188c3159f61c2633cf2c9313e0f7ad8a9fb9aff6f2e`.
No 2666 physical execution result exists. Genuine x86/x64 PE execution and
essential runtime services remain unverified.

**2665 native image protection consistency (2026-11-29):** The PE mapper now
returns a real loader failure if `set_vprot` fails for a native ARM64 or
CHPE-marked ARM64EC image. Previously it could log the failure and still
publish code RX, leaving Wine's protection metadata inconsistent with the
kernel. A subrange request that asks for the same effective permissions as an
existing native code mapping is now a no-op; requests that need to split RO's
exact RX range still fail with `ENOTSUP`. Cross-build, native RX host fixture,
VM adapter test, offline verifier, all 1,611 pinned DLL checks, and Switch 1
preservation pass. NRO SHA256
`2e566626c8f321a886e03301d9f7374b769f5ec0950f757aecd719155a0928f6`.
The complete 1,737-entry package is `build/nx2-offline-2665.zip`, SHA256
`27fcb064dd37c80245360a75c05327efea790746e6ff8ee5b53aeb1b33ec7b9c`.
No 2665 physical execution result exists. Genuine PE32/PE64 entry execution,
essential services and graphics remain unverified.

**2664 mixed ARM64EC code handoff (2026-11-29):** The PE mapper now publishes
executable sections through the installed RO RX JIT mapping for images whose
Wine CHPE metadata marks them ARM64EC, as well as pure ARM64 images. Ordinary
AMD64 PE sections remain translated guest code. The packaged
`libarm64ecfex.dll` is machine `0x8664`, has a nonzero CHPE metadata pointer,
and has two executable sections whose rounded virtual sizes match their raw
sizes (`.text` 0x1ff000, `.hexpthk` 0x1000). This closes the source path that
previously skipped all native code in that FEX DLL. Cross-build, VM adapter,
offline verifier, 1,611 pinned DLL checks, and Switch 1 preservation pass.
NRO SHA256 `1a412c82b7d45aa64693cb20738e11604a944f23f675b60c4295c2d8900a1516`.
The complete 1,737-entry package is `build/nx2-offline-2664.zip`, SHA256
`361e346e9836c9f27c434dd007fbb24c7e7ccc05dd42e7187ff67fc5df2f2e32`.
No 2664 physical execution result exists; mixed code handoff and genuine PE
entry execution remain unverified. No kaiHEN update is required by this change.

**2663 native instruction-cache publication (2026-11-29):** The NRO now
flushes the writable data alias before handing an ARM64 PE code section to
kaiHEN's exact RX JIT mapping, then invalidates the instruction cache at the
RX alias after the kernel permission query succeeds. The same sequence runs
when relocation restores a section from RW to RX. This changes only the NRO;
no kaiHEN update is required. The host fixture passes exact handoff,
RX-RW-RX, rollback, split rejection and cache-call ordering. NX2 cross-build,
VM adapter test, offline verifier, and all 1,611 pinned DLL checks pass.
The NRO SHA256 is
`443f9a7dabc6901f1ed085b32de5c5fe4384890b98b1dc5d0f52f6d6bfd3dc00`.
The complete 1,737-entry offline package is `build/nx2-offline-2663.zip`
(SHA256 `94c20e1362a0c0efed051c716bae5a2c86193ace410ea59b3f60a02d1cab08db`).
No 2663 physical result exists. These local checks do not establish native
module execution, PE entry-point execution, graphics, or complete x86/x64
compatibility. Mixed ARM64EC code, partial native RX ownership changes and
general high guest mappings remain open.

**2662 relocation-safe native RX (2026-11-29):** Source review found that
`virtual_relocate_module` can make native PE code sections writable after the
2661 RX handoff, then restore their original protection. The 2661 backend
would have left that restored section readable but non-executable. Build 2662
keeps persistent native-code identity across RX-to-RW transitions and hands
the same exact backing back to RO's RX JIT mapping on restore. The relocation
routine now checks every `NtProtectVirtualMemory` result before writing and
reports a failed restore instead of continuing as though it succeeded. A
host fixture runs the actual handoff/protection functions through RX-RW-RX,
rollback, and split rejection; it passes. NX2 cross-build, VM adapter check,
1,611 pinned DLL checks and offline verifier pass. NRO SHA256
`e2c1011652765f66a87ad1f5bbc9d3b96a6ef482070131f36d37a5a9e314c14e`.
Full package `build/nx2-offline-2662.zip`, 1,737 entries, SHA256
`8a74be8d2e6782c03a1a156f6ba3a011b9d875255b33de06ae4dfa5246227096`.
No 2662 hardware execution result exists; full x86/x64 operation is not
verified. Mixed ARM64EC pages, partial RX ownership transitions and general
high guest addresses remain open.

**2661 local native RX implementation (2026-11-29):** Pure ARM64 PE images
now hand complete executable section backings from the installed RO guest-data
mapping to its existing RX JIT mapping command after Wine has copied and
relocated the sections. The handoff verifies the kernel reports RX; its
backing records which RO command owns the alias so full unmap and teardown
use the matching command. Failure attempts to restore the data mapping and
keeps source pages conservatively marked borrowed if restoration fails.
Split/shared backings and partial RX protection changes are rejected with a
real error; W+X is not reported as successful. No kaiHEN source or installed
component changed. A focused host test checks handoff, permission validation,
rollback, and split rejection. NX2 cross-build, VM contract test, 1,611 DLL
staging and offline verifier pass. NRO SHA256
`7feb3ad8acf78c7066885b58f6f3fe83e5fc5c283e5d831a3a330cd7f00def2f`.
Full package `build/nx2-offline-2661.zip`, 1,737 entries, SHA256
`5cb972c9ca529c1d06dc0b7dc66bd91998d77ce9647890a8d3009490522cda5e`.
There is no 2661 hardware execution result. The exact-range restriction may
still prevent some native sections or later protection changes; mixed
ARM64EC images and general >4 GiB guest mapping remain unimplemented.

**Native ARM64 execute-permission audit (2026-11-29):** The NX2 data backend
converts every `PROT_EXEC` guest mapping to readable non-executable data in
`get_effective_horizon_prot`. That is appropriate for x86/x64 bytes consumed
by FEX, but Wine also loads ARM64 native ntdll/wow64/win32u/FEX DLLs at low
addresses (`0xffe30000` and below in the physical PE32 log). Their native
ARM64 code must eventually execute. The current RO guest-data commands
65017-65019 support None/R/RW, not RX. The installed RO's separate JIT code
command 65010 can create RX mappings, but it owns whole exact ranges and
cannot simply protect a subrange of an existing guest-data mapping. A valid
NRO-side solution must partition native code and data mappings, preserve
backing ownership and rollback, and distinguish native ARM64 pages from
translated x86 pages. No execute permission or PE entry-point execution is
claimed. The ARM64EC startup and thread-context host fixtures pass, and the
WoW64 thread-context fixture passes under GCC; these checks do not exercise
physical executable mappings. The ARM64EC transition fixture requires an
AArch64 host and was not run in x86-64 WSL.

The PE image mapper loads headers and each file-backed section separately,
then applies the section's final protection after relocations. This gives an
NRO-only route to executable native sections: use the already installed RO
JIT command for native ARM64 code sections after writes finish, while keeping
data sections on the guest-data command. It is not yet implemented. The
backend must hand off each exact RO-owned backing to an exact JIT-owned range;
its current `split_backing_mapping` and protection paths can issue partial
unmaps, whereas both RO command families require exact original ranges.
Any implementation must preserve the source pages and rollback if either
unmap/remap step fails, and handle later protection changes and teardown.

**2660 local handoff tracing (2026-11-29):** The 2659 PE64 log ends after
`[AMD64] startup status=00000000`, before any translated PE entry-point
evidence. The PE32 log ends inside `wine_nx_loader_prepare_wow64` after ntdll
dispatcher patching. Source review found several unmarked operations at both
handoffs: main thread registration and ARM64EC context transfer on PE64;
native TLS allocation and each module's `process_attach` on PE32. Build 2660
adds bounded markers at those exact points without changing behavior or
kaiHEN. Cross-build and offline verifier pass; the staged NRO is
`switch/autorun-nx2/wine-nx-runtime.nro`, SHA256
`08d24be77dbc206fc7b7cb0c2c06b6a447c411bdd062229a04364104d51d1980`.
The complete `build/nx2-offline-2660.zip` contains 1,737 entries, SHA256
`d4e8eb5944976f5221164c1102710c8e1a946c04c230ddd9dca9d1a4a12abe5e`.
No 2660 hardware result exists. Current evidence is insufficient to identify
whether these stops are TLS, native module attach, or CPU context transition;
no execution claim is made.

**2659 physical result (2026-11-29):** The 1 MiB ARM64EC emulator stack now
lands in the kernel stack region (`CPU area=0x489e00000`), and the PE64 log
reaches `[AMD64] startup status=00000000`. The prior repeated high-address
mapping failures are absent. This is successful Wine startup preparation,
not evidence that the PE64 entry point or Windows imports executed. The PE32
log again reaches PE ntdll dispatcher patching and then stops. Neither smoke
test has recorded its expected output. Widening RO's guest mapper above
4 GiB would not address these current stopping points; doing so for general
Win64 compatibility would require mapping, reservation, permission, and
address-placement changes plus a new installed RO component.

**2658 physical result and 2659 response (2026-11-29):** User supplied
hardware logs from build 2658. Both PE32 and PE64 pass `init_first_thread`,
Wine NLS/environment, image mapping and shared-data initialization. PE32
maps its real PE32 image, then loads ARM64 ntdll, wow64, wow64win, win32u and
libwow64fex with successful loader statuses. It stops after patching PE
ntdll dispatchers, before evidence of x86 instructions executing. PE64 maps
its real PE32+ image, prepares ARM64EC ntdll, then repeatedly tries a 1 MiB
mapping at `0x100000000` and higher. RO rejects these requests with `0x1759`;
the old 2657 `0xd401` permission/PROT_NONE failures no longer appear in the
2658 PE64 log. The high mapping is the ARM64EC emulator stack requested by
`init_thread_stack` with a 4 GiB lower bound. It is a native stack, so build
2659 bounds it to the kernel-reported NX2 stack region where `svcMapMemory`
can serve it. This changes only the NRO; kaiHEN is unchanged. Cross-build,
offline verifier, VM adapter host test and 1,611 pinned DLL checks pass.
NRO SHA256: `d10e43862be91c6d54114c34ccca2c7770122f95d32c7d7b68ed9a2c15d3c274`.
Full ZIP `build/nx2-offline-2659.zip`: 1,737 entries, SHA256
`e9c2dcc4b55c65e197587d14985d2f8874342b9661d8e6316b2af3832633387a`.
No 2659 hardware result or genuine translated PE entry-point evidence yet.

**2657 physical result and 2658 response (2026-11-29):** The supplied 2657
PE64 log reaches server initialization, Wine environment setup, and a real
PE32+ image header (`machine=0x8664`, four sections, imports and relocations).
It does not execute the entry point. RO page protection returns `0xd401`
for several image pages. A later attempt to map a reserved 64 KiB range as
`PROT_NONE` fails during RO protection (`0xd401`), preventing the next commit.
The PE32 log stops at `[NX2 SERVER] preparing initial thread data`, before
the corresponding low mapping result. The probe screenshots confirm native
JIT execution and OunceVK extension enumeration, not Wine execution.

Build 2658 changes only the NRO: NX2 reservation commits now map the pages
Wine requested directly, avoiding the failed inaccessible chunk transition.
For low-address page protection, the NRO tries the ordinary hinted
`svcSetMemoryPermission` and falls back to the existing RO service on kernel
failure. Whether the ordinary SVC accepts these aliases is **unverified**;
the code preserves the real failure if both reject it. No kaiHEN change or
console restart is required. The NX2 cross-build, VM adapter host test,
1,611 staged DLL checks, FEX ABI checks, and `nx2/verify-build.ps1` pass.
NRO SHA256: `c8df8152e9e7644b3afdea92063792c84e29096a298cf9b8c889230b7a3d10f8`.
`build/nx2-offline-2658.zip` has 1,737 entries, SHA256
`c8898ac806a8bd65961d4fa4b715a07ae54f86e1b4e2994af90677884338f29b`.
No 2658 hardware result exists. PE32's earlier stop and PE64 permission
acceptance both remain open.

**2657 source audit (2026-11-29):** Reviewed the fixed-mapping route through
`horizon_mmap_fixed`, backing creation, the NX2 stack-region SVC adapter,
the installed RO map/protect/unmap calls, and server bootstrap pipe handoff.
No new source failure was established from the 2650 logs: they stop before
the worker's first pipe-ready marker, and 2657 has not run on hardware.
The old `nx2/check-wine-vm-backend.py` fixture had fallen behind the RO
adapter and failed to compile. It now mocks the actual low-address RO
commands and verifies map, read-only protect and unmap, alongside the
existing stack-region permission and rollback cases; the test passes.
The POSIX descriptor and pipe-read regression checks also pass under WSL.
This is a host contract check, not evidence of PE execution on Switch 2.

**FEX package contract (2026-11-29):** The staged `libarm64ecfex.dll` and
`libwow64fex.dll` pass `check_fex_contract.py` against the packaged ntdll and
wow64 DLLs: respectively 123 and 129 resolved imports, 20 and 22 expected
CPU exports, and matching native syscall IDs. `nx2/verify-build.ps1` now
requires this check and passes on the 2657 offline stage. This validates the
file-level ABI contract, not translated Windows instruction execution.
The AArch64-only FEX context and CPU-feature host tests cannot run in the
available x86-64 WSL toolchain. Other focused FEX host fixtures for heap,
self-modifying code, WoW64 thread context, JIT bridge and memory passed.

**2657 local result (2026-11-29):** The server worker's profile registration
uses a POSIX thread key for its per-thread affinity flag. Build 2657 creates
that key on the main thread before `server_init_process()`, alongside the
existing pre-spawn server-context key initialization. The core-affinity host
test, NX2 cross-build, and offline verifier passed. NRO SHA256
`9affa1d986e3d337f7e6ae0c15d3dd8f68be3bf9645d4b464c8622517a8b2f31`.
Full offline package: `build/nx2-offline-2657.zip`, 223,446,557 bytes,
SHA256 `bd87a2d36e5cbbe118f49c5c80c84cf895576541d8e8bf525c003412c3cb5f08`.
No device PE execution result exists for this revision. kaiHEN is unchanged.

**Local Lichii evidence (2026-11-29):** The installed `eden-cli.exe --help`
returned no text. Its existing `%APPDATA%/eden/log/eden_log.txt` records an
earlier `autorun_nx2_probe` NRO load on Lichii `nx2-build-83`, followed by
unmapped low-address writes, stubbed Switch 2 graphics/session services and
an unimplemented `svcGetInfo id=0x24`. Lichii can recognize this NRO, but
that log does not establish successful kaiHEN/RO guest mapping semantics or
Wine startup. No 2656 NRO emulator run was performed. Emulator execution
would not replace a physical console check of the installed kaiHEN extension.

**2656 local result (2026-11-29):** The 2650 bootstrap change resolved the
first server connection's request pipe before `pthread_create`, but child
server connections still depended on the worker-side lookup that 2650
removed. Build 2656 resolves each child request pipe on its creating worker
before spawning the child, preserving the client-core handoff for Wine
threads. The NRO cross-build passed (SHA256
`44885d7a2c056a0b07f0215d3b359f8e990e4a261d98b41a22638bb42f04131f`).
Linux host fixtures for pipe descriptors, pipe reads, queue wakes, and
thread-fd lifecycle passed; stale test fixtures were updated for the current
source and host compiler. The refreshed offline stage passed
`nx2/verify-build.ps1`. Package `build/nx2-offline-2656.zip` is 223,446,495
bytes, SHA256
`3cf3dc76b57aee31643245377ce88d7990fa7df8a581694ec3b86941b9048c8c`.
No new physical PE execution result is available. kaiHEN was not changed.

**2655 local result (2026-11-29):** Wine's `NtAllocateVirtualMemory` and
`NtMapViewOfSection` guest entry points now constrain automatic placement to
the installed mapper's below-4-GiB range, matching the 2653 PE image path.
Native ARM64 code and stack paths remain separate. The NX2
`GetSystemInfo` highest user address now reports the same limit; the address
space host fixture passed in both Switch 1 and Switch 2 configurations.
Cross-build passed (NRO SHA256
`42c3a36fa5911233692b7bed1198274bd5179351f8e97226b0fdae8ab81a3a0d`).
The refreshed offline stage passed `nx2/verify-build.ps1` and is zipped at
`build/nx2-offline-2655.zip` (223,446,560 bytes, 1,737 entries, SHA256
`cc09f04edb232172d5377b0b832100ca295008e9ee6f174ecbb5b67f94067343`).
No Switch 2 PE execution has been observed. Fixed guest addresses above
4 GiB and applications requiring a wider guest VA remain unsupported by
the installed mapping service. kaiHEN was not changed.

**2653 local result (2026-11-29):** Wine's NX2 PE image placement now
restricts image mappings to the installed guest mapping service's supported
range below 4 GiB. A fixed PE32+ preferred base above that range is allowed
to fail normally; Wine then searches the low range, where images with real
base relocations can load. The existing PE64 smoke had preferred base
`0x140000000` and no relocation directory, so it could not exercise that
path. Rebuilt smoke SHA256
`5ab2aa9b0bbba3dbe440a1a95b5f56df3188651452c5431263ed865ae273f733`
has a genuine `DIR64` relocation and the same real KERNEL32 imports. The
build script and offline verifier now require that relocation.
The staged `system32` ntdll.dll, kernel32.dll, and kernelbase.dll also have
`DIR64` relocations despite preferred bases at `0x180000000`, so their PE
headers permit loading in the low guest range. This is a file-format check,
not a runtime result. Of 597 staged system32 PE32+ DLLs, 595 prefer bases
above 4 GiB, and none of those has the `IMAGE_FILE_RELOCS_STRIPPED` flag;
14 omit relocation records but Wine's relocation path accepts such images
when that flag is clear. NX2 NRO
cross-build passed (SHA256
`ccbd618f2504163d4babb33e8bf518eac9d6df8f233da1ba7be51bf54691fbe4`).
The offline stage passed `nx2/verify-build.ps1`: 1,611 pinned DLL files,
both PE smoke imports, NRO0, NX2 compile flags, and Switch 1 hash. Complete
staged SD package: `build/nx2-offline-2653.zip` (223,446,336 bytes, 1,737
ZIP entries, SHA256
`322138d00c83868e37343cce25298e01db8a7bf9cd26dc41570b1a30d3a006ab`).
This does not establish PE execution on hardware. PE32+ images without
relocations and general guest allocations above 4 GiB remain unsupported by
the installed mapping service. No kaiHEN change was made.

**Additional local checks (2026-11-29):** Ubuntu WSL can run the repository's
Linux host fixtures without involving the console. `check_horizon_mappings.py`,
`check_horizon_sections.py`, `check_horizon_reservation_transition.py`,
`check_fex_jit_bridge.py`, and `check_fex_memory.py` passed. The reservation
transition fixture was updated to extract the current
`horizon_lazy_faults_available()` policy. `check_loader_indexes.py` is stale
against current Wine declarations and did not compile; it supplies no loader
verification. Lichii's local `eden-cli.exe --help` returned no usable command
output, so there is no emulator execution evidence. These checks do not prove
the installed kaiHEN accepts any fixed mapping or that PE64 can use addresses
above 4 GiB. The installed RO mapping command supports destinations below
4 GiB only; guest address placement above that remains an architectural gap
for general PE32+ programs without a new mapping mechanism or translation.

**2652 local result (2026-11-29):** Further source review found the server
worker's next call (`wine_nx_thread_register`) read another `__thread` flag,
`affinity_fixed`. Build 2652 moves that flag and the server direct-sync
thread object cache to POSIX thread keys, in addition to the 2651 server
connection change. This keeps per-thread semantics while avoiding NRO TLS
access on those server paths. `check_core_affinity.py`,
`check_horizon_fast_sync.py` (ASan/UBSan on Windows), and
`check_horizon_thread_tls.py` passed. The NX2 cross-build passed; NRO0 was
verified. Package `build/autorun-nx2-ro-lowmap-2652-server-tls.zip` SHA256
`32c351192e7bca323c41532c0614605dd6dbe6516b0f6e5672bdaab448655558`;
NRO SHA256 `0326ea50a676ba67f66ff56f19ed0b3902b97814cacf4ca32c884e010b9dbeff`.
These are local checks, not evidence of PE execution on Switch 2. Hardware
testing remains deferred per user preference, and kaiHEN is unchanged.

**2650 hardware result (2026-11-29):** The smoke and launcher logs now pass
bootstrap fd handoff and enter `wine_server_call(init_first_thread)`. The
server worker logs entry but stops before its next marker, which followed
assignment to `horizon_server_current` (an NRO `__thread` slot). Build 2651
uses a POSIX thread-specific key for that server context and initializes it
before spawning the worker. It retains the 2650 pipe lookup change. The
cross-build passed and the NRO0 header was verified, but neither local checks
nor the earlier hardware logs establish PE execution. Package:
`build/autorun-nx2-ro-lowmap-2651-server-context.zip` SHA256
`b19b473d9e47c2595b1152e88e68541a9d8c0a5b254b6b47c464753d75e5b71c`;
NRO SHA256 `a444f4f94fcc11da38b8d562a952a98218ae9fe5dc6d36d01eb38fef99b04df0`.
No kaiHEN change is needed. Hardware testing is deferred per user preference.

**2649 hardware result (2026-11-29):** Both `nx2-pe64-smoke.log` and the
launcher runtime log stop after `[NX2 SERVER] worker thread entered`;
`glxgears.x64.log` gets as far as queuing the bootstrap request fd and
starting the worker. No log reaches `worker request pipe resolved`, and none
shows PE mapping or execution. In build 2650, the main thread resolves the
bootstrap request pipe before creating the server worker, avoiding a
concurrent newlib fd-table lookup during thread creation. The NRO-only
cross-build passed and NRO0 magic was verified. Package:
`build/autorun-nx2-ro-lowmap-2650-server-bootstrap.zip` SHA256
`2d62d9e6dafde2155ba0e55f5f61daaa434934ed170420476dfbf98a64191af3`;
NRO SHA256 `bb46928d62771955e3dded7eaec8041e04d26125a848959511fb9a03f55e1aeb`.
Hardware verification is pending. No kaiHEN changes or restart required.

**2648 hardware result:** All three returned logs (`nx2-pe64-smoke`,
`glxgears.x64`, and launcher runtime) enter `horizon_server_connect()`.
The two PE logs end immediately after bootstrap pipe creation; the launcher
runtime reaches `server thread created` and ends before the request fd is
queued. There is still no PE mapping or execution evidence. Build 2649 adds
NRO-only traces at worker entry, request-pipe resolution, thread registration,
detach, control-pipe close, and request-fd queueing to isolate this bootstrap
stall. It does not modify kaiHEN. Hardware verification is pending.
The cross-build passed; the NRO has NRO0 magic at offset 16. Package:
`build/autorun-nx2-ro-lowmap-2649-server-trace.zip` SHA256
`e48e5f381e6a0da9a06326590c4a4216d79f2205f80a8e6246f14b0c2a55f6b7`;
NRO SHA256 `af416c916547ea9f668481eacc9f5110df7a3bb02e3ab76cd80b86219cc91c05`.

**2647 hardware log:** `nx2-pe64-smoke.log` identifies build 2647 and shows
the first 64 KiB Wine thread-data allocation mapped at `0xffff0000`.
The earlier high-address retry loop is gone. The log then ends before
`[INIT] server process initialized`, inside `server_init_process`. No target
PE mapping, imports, or translated execution is recorded. The next NRO-only
diagnostic build, 2648, logs the server connection and first-thread request
boundaries in Wine. Cross-build and NRO0/build-ID checks pass. Package:
`build/autorun-nx2-ro-lowmap-2648-server-trace.zip` SHA256
`ac944bb0d5397cbe2aed62c1ac8138786ea53df1f34a745af057517f6c25b078`;
NRO SHA256
`ecb44349fcfba22954c4b9626c7428509a2c4e22f03c7f8851435def8e57c0de`.
Hardware test pending. It does not change kaiHEN.

**New physical logs from OunceShell:** PE64 build 2646 and GLXgears build
2645 both initialize Wine VM, pass the earlier KUSER failure, then loop over
high addresses starting at `0x7fffff0000`. Every attempted 64 KiB guest
thread-data mapping returns `0x1759` (`BadInput`); the installed custom RO
explicitly accepts only destinations below 4 GiB. The PE32 log is build
2644 and shows the same high-address search. None reaches PE imports or
translated guest instructions. The black screen reflects this repeated
allocation search, not a failure to open logs.

The user explicitly requested **no further kaiHEN replacement or console
restart**. The unshipped experimental RO high-range source edit was reverted.
Build `nx2-ro-lowmap-2647` changes Wine only: the first thread-data mapping
and TEB blocks are placed below 4 GiB, a range already supported by the
installed RO. Cross-build passes; NRO0 and build ID verified. The NRO-only
package is `build/autorun-nx2-ro-lowmap-2647-nro-only.zip` (SHA256
`e6a40602b339ad5427cc818254aba63bf21dec317185802f940a7173b70174be`)
with NRO SHA256
`a773d21017a65f1ff5702359f259e3519ebd61c4144257490e2418ff199131a9`.
Hardware execution of this build remains pending; no PE success is claimed.

The user uploaded the on-console NRO. Its SHA256 matches build 2645 exactly,
so the black screen was not due to a stale NRO copy. The user found no
root-level early trace and reports GLXgears first caused a generic Switch 2
crash screen, then a black screen on a second run. This remains insufficient
to establish whether `main` ran or SD writes failed. Build 2646 adds a
fallback `sdmc:/switch/autorun-nx2/early-boot.log` trace and an on-screen
`startup reached console` marker after `consoleInit`, without changing the
mapping request. Cross-build and NRO0/ID checks pass. The diagnostic package
is `build/autorun-nx2-ro-lowmap-2646-startup-marker.zip` (SHA256
`06d87359c90d079986cdf22a2b822791dc10f1bd476f4dbc356b412237185751`),
containing NRO SHA256
`d7598fe8bdfad7e2e9c58c4bb9e099a214e4b4fd6b8d76301c08e18d85f72a39`.
Hardware test pending.

The user reports that build 2645 still shows a black screen and creates no
`sdmc:/autorun-nx2-early.log`, while a separately downloaded Windows
GLXgears application crashes. The GLXgears project describes a legacy
OpenGL fixed-pipeline demo and warns about OpenGL ES compatibility; its
crash is not evidence of PE smoke-test execution. Build 2645 emits its first
early trace from `main`, before the memory scan or console initialization.
Without that trace or a normal log, the fixed-map RO request is not shown
to have run. The next evidence needed is the on-card NRO SHA256 and any
console crash code; the expected 2645 NRO SHA256 is
`4dcfd7b92e61ba7fff91866ef333f21901a38be692956fda15be433d12e7e0ca`.

**2644 black screen, no newly observed logs:** the user reported a black
screen after installing the corrected NRO, and no apparent new logs. This
does not establish whether the NRO reached `main`: the normal log opens
only after a loader memory scan, console initialization, frame submission,
and filesystem setup. Build `nx2-ro-lowmap-2645` adds append-only early
stages at `sdmc:/autorun-nx2-early.log` before the scan and at later startup
boundaries. `build/autorun-nx2-ro-lowmap-2645-early-log.zip` (SHA256
`452f57221b2aaf9b92c8e09a6cf4ccaeb323b0fdffee30711ef509eaf08cecaa`)
contains only the NRO (SHA256
`4dcfd7b92e61ba7fff91866ef333f21901a38be692956fda15be433d12e7e0ca`).
Cross-build, NRO0 magic and embedded build ID verified. Hardware result
pending. The early trace does not claim guest mapping or PE success.

**Hardware logs for 2643:** `switch/autorun-nx2/logs2/` contains PE64 and
PE32 runs identifying `nx2-ro-lowmap-2643`. Both initialize Wine native VM
and then fail the KUSER_SHARED_DATA map at `0x7ffe0000` with `0x1759`.
This is libounce/RO `BadInput`: the Wine IPC request omitted the 8-byte PID
placeholder required by the same RO command shape used for JIT. It is a
request-encoding error, so these logs do not test whether the kernel accepts
the fixed mapping. The platform probe reports kaiHEN protocol 13 and native
JIT execution; neither PE program reached guest execution.

**Corrected NRO:** `build/autorun-nx2-ro-lowmap-2644-nro-only.zip`
(SHA256 `1f43115cc27ef69a4d435dbc0022b1dbcfD7dc81e63736b6051a1bd98b2a07a3`)
contains the matching NRO with PID placeholder and build ID
`nx2-ro-lowmap-2644`. Embedded NRO SHA256 is
`8cd1e56c69f92a796619d62c2632b316c35ee1393b5dbed07e00b6482a9fe34e`.
Cross-build and NRO0 check pass. Staging to the old working-tree NRO path
failed because another process held it open; use the ZIP's NRO for testing.
The RO component and offline DLL files do not change. Hardware test pending.

**Superseding package:** `build/autorun-nx2-kaihen-20261128.1-lowmap.zip`
(251,249,289 bytes; SHA256
`2cdbea2a63319faebea68c323a9dd0b0c5ef5cc77dc8c4c3c2a8ad3adcffe00e`).
This combines the exact official kaiHEN 20261128.1 release ZIP (SHA256
`d053160eb39c56935cb1825719cc7e1d567a0d067a7a87a7e7419c4f132ed219`)
with the Autorun NX2 offline tree. Only the release's
`sdcard/kaihen/bin/ro/main` is replaced with the low-map RO built from the
20261128.1 source tag. Its packaged hash is
`d2454fb675d50f239ddd65025ca6a697f9b8cb35ea143d42db041a98702025ec`.
The complete modified source, original release bootstrap and licenses are
also included. RO cross-build and host session test pass. This package
supersedes `autorun-nx2-ro-lowmap-2643.zip`; neither has hardware validation.

The test package is `build/autorun-nx2-ro-lowmap-2643.zip` (229,330,150
bytes; SHA256 `3c436c142698e6d2069410d77cf58071fad71b1a9e78b65c8653540fb82025d5`).
It contains the full offline SD tree with the matching Wine NRO, modified
`kaiHEN/ro/main`, and complete kaiHEN source (without build products).
The embedded NRO and RO hashes were checked against their build artifacts.
`README.txt` describes the semi-untethered integration and test procedure.

The physical `svcMapPhysicalMemory(0x7ffe0000)` probe returned kernel
`InvalidMemoryRange` (`0x0000dc01`) on hardware. The ordinary game-role
`svcMapMemory` backend likewise only supports the high stack region. Both
results are real kernel failures; the runtime must not report a successful
KUSER_SHARED_DATA mapping from either path.

An experimental kaiHEN RO extension now implements fixed guest data map,
unmap, and protect commands (65017-65019) in
`nx2/deps/kaihen-source/ro/source/session.cpp`. The Wine NX2 backend calls
these commands for mappings outside the stack region. The RO component and
Wine NRO cross-build, and the RO session host test passes. The new Wine NRO
build ID is `nx2-ro-lowmap-2643` in
`build/upstream-nx2-audit/wine-nx-runtime.nro`. Staging into the old
`switch/autorun-nx2/wine-nx-runtime.nro` failed because another process held
that destination open; the old staged file must not be used for this test.

**This is unverified on hardware.** The installed kaiHEN RO does not have
these commands, so the new NRO cannot use the low mapping until a compatible
RO component is loaded. The existing JIT map command might map a read-only
KUSER page, but it cannot provide the writable guest allocations required by
Wine. No genuine PE32 or PE32+ execution has been verified.

**2698 physical PE32 result (November 30):** User supplied logs from the
2698 WinSCP package are preserved at
`build/hardware-evidence-2698/20261130-user-supplied-pe32/` (SHA-256:
`nx2-pe32-smoke.log` B659793A501DBDDDAD4FCE799B624ADB646C51AD13A16D2F6144927FB6C6DF87;
`autorun_runtime.log` 7F8DAD2D1955D39FF3619F968F83CC446B5D7DD5C14D327DFB6921C62CE222B0).
The PE32 log identifies `nx2-pe-cache-2698`, loads and relocates native ntdll
and WOW64 modules, patches PE dispatchers, and reports executable ntdll code
and readable/writable stack and TEB. Its last line is again
`[LDR NTDLL] stage=heap-call-enter` for the real PE `RtlCreateHeap`; there is
no heap return or native heap syscall. Thus the corrected cache sequence
restores progress lost in 2697 but does not fix the 2696 execution stop.
The separate runtime log identifies the same build but records a launcher
session closed without starting a program, so it does not explain the PE32
stop. No genuine PE32 application execution or game compatibility is verified.

