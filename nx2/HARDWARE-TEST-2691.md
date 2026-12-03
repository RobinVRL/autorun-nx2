# Autorun NX2 2691 — physical PE64/PE32 execution evidence

This procedure uses **the already built 2691 candidate**, not a rebuilt,
diagnostic-only NRO. As of November 29, 2026, the shared workspace contains no
physical **2691** smoke log, crash report, or stopped-thread context. The last
actual console logs are from **2690**, and neither PE family has demonstrated a
successful guest run. Do not interpret PE `SizeOfImage = 0x1c0000` as a DLL
mismatch: it is correct for the compact source-built ARM64X ntdll.

## Identical, source-matched Wine files

From the Windows workspace `C:\Users\thedi\Downloads\autorun-test-build-4`:

| Existing artifact | SHA-256 |
| --- | --- |
| `build/autorun-nx2-pe-fex-2691-paired-candidate.zip` | `32C5C8F5FAB14653C84878E0D5D9A4557D1EA509F1D92D1F6CC8E6E20435B1CA` |
| `build/autorun-nx2-pe-fex-2691.nro` | `29FE956DF19CAF217DC89A2EC5757E94B9E182319E4D2143AE97544CF938D6AD` |
| `build/worker-prime-ntdll-arm64x-pe-2690/ntdll-stripped.dll` | `FB35ABB7D6D88B2B568D549862E5FB2EE0DF0444022BC79EAA5CDB632B0E4566` |

The existing paired ZIP contains only `README.txt`,
`switch/autorun-nx2/wine-nx-runtime.nro`, and
`switch/autorun-nx2/drive_c/windows/system32/ntdll.dll`. It preserves 2688,
2689, 2690 DLL allowlist hashes and the 2691 X2/X3 fix. Keep every published
rollback file. No kernel, RO, kaiHEN, forwarder, dependency, or graphics update
is part of this test.

## 1. Back up and install both Wine files

Exit Autorun completely. With the SD card mounted on Windows, determine its
**actual** drive letter from File Explorer. The following example uses `E:\`;
**replace that with the verified mounted SD root.** Never point it at the
project directory or an arbitrary Windows disk.

In PowerShell from the project root:

```powershell
$sd = 'E:\'  # EXAMPLE ONLY: replace with the actual SD root
powershell -NoProfile -ExecutionPolicy Bypass -File .\nx2\hardware-evidence-2691.ps1 -SdRoot $sd -Action Prepare
```

This is a **dry run**: it verifies the 2691 archive and both source files by
exact SHA-256, checks that the SD contains an existing Autorun NX2 NRO and
`system32/ntdll.dll`, and shows the current and proposed hashes without
changing the SD. Check the reported SD path carefully. Then, while Autorun is
closed:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\nx2\hardware-evidence-2691.ps1 -SdRoot $sd -Action Prepare -Apply
```

The script copies **both existing Wine files** into a unique directory under
`sdmc:/switch/autorun-nx2/backups/pre-2691-evidence-.../`, verifies backups,
stages both new files, installs and independently hashes each one, and restores
both original files if either installation fails. Existing release archives,
system files and other installed DLLs are untouched. If the pair is already
installed with both exact hashes, it reports that no replacement is needed.

Manual alternative: back up both original SD paths before replacing **both**
with the two matching paths from the paired ZIP. Do not copy just the NRO.

Keep the existing `drive_c/nx2-pe64-smoke.exe` and
`drive_c/nx2-pe32-smoke.exe` on the SD. If either is missing, restore the
original compiled sample from `build/nx2-offline-2688-v2/switch/autorun-nx2/drive_c/`;
do not replace any unrelated offline DLLs or the verified paired ntdll.

## 2. Run the real PE64 smoke first

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\nx2\hardware-evidence-2691.ps1 -SdRoot $sd -Action SelectPE64 -Apply
```

This verifies the two exact installed 2691 hashes and the smoke executable,
backs up any previous `headless-test.txt`, then writes exactly:

```text
sdmc:/switch/autorun-nx2/drive_c/nx2-pe64-smoke.exe
```

Unmount/eject the SD cleanly and launch the **existing**
`switch/autorun-nx2/wine-nx-runtime.nro` from hbmenu with no program arguments.
The headless marker is accepted only if there is no forwarded game, queued
resume, or extra command-line argument. It bypasses the launcher UI, **not**
the authentic Wine executable loader or PE instructions. Verify a fresh log
contains `[BUILD] nx2-pe-fex-registers-2691` and
`[NX2 TEST] explicit headless PE test`.

Record the screen or any fatal error. When progress stops, leave the app open
for at least 30 seconds to give the built-in 10-second stall watcher a chance
to sample the registered threads. It may not succeed if the kernel refuses
thread pausing/context reads or the process has already stopped. Do **not**
restart Autorun before copying the logs: each new launch reopens
`autorun_runtime.log`.

After closing the app and mounting the SD in Windows again, collect immediately:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\nx2\hardware-evidence-2691.ps1 -SdRoot $sd -Action Collect -Apply
```

The tool copies existing smoke and runtime logs, plus any real guest-written
success files, to a **new unique** `build/hardware-evidence-2691/<timestamp>/`
directory in the Windows project. It never changes the SD logs and warns if a
file is missing or the runtime log lacks the 2691 marker. Preserve the folder
for the next source investigation.

## 3. Then run the real PE32 smoke

After PE64 evidence is safely copied, select the other executable:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\nx2\hardware-evidence-2691.ps1 -SdRoot $sd -Action SelectPE32 -Apply
```

This writes `sdmc:/switch/autorun-nx2/drive_c/nx2-pe32-smoke.exe` to
`headless-test.txt`, after backing up the previous marker. Run the same NRO
from hbmenu again, allow the stall watcher a chance to report if the PE32
runtime appears stuck, and repeat `-Action Collect -Apply` **before another
launch**. A second timestamped evidence folder preserves the PE32 run
separately from PE64.

Look for fresh **two-file, real-guest** success outputs in
`drive_c/autorun-nx2-pe64.log` and `drive_c/autorun-nx2-pe32.log` and a clean
Windows process exit. Mere presence of those filenames from an older attempt
is not success; compare timestamps and contents. Remove `headless-test.txt`
after testing to return to ordinary launcher operation, or restore the saved
previous marker from `backups/`.

## 4. What the existing 2691 instrumentation can actually prove

| Evidence | Meaning and limitations |
| --- | --- |
| `[BUILD] nx2-pe-fex-registers-2691` | Intended NRO was launched; **does not** establish that installed DLL bytes match (the deployment script verifies the latter). |
| `[LDR NTDLL] stage=heap-call-enter` | PE32 reached the native heap call boundary. Without return or syscall it does **not** reveal the faulting instruction. |
| `[NX2 VM] native PE heap syscall=` | The PE native heap entered Wine's Unix virtual-memory syscall path. |
| `[LDR NTDLL] stage=heap-call-return` | First native `RtlCreateHeap` returned; subsequent real guest progress still needs confirmation. |
| `[AMD64] continuing ARM64EC loader context` | PE64 entered the FEX handoff; **not** proof `svc #0x28` returned to the guest. |
| `[AMD64 PRELOADER]` or `[EXC]` | If delivered to the normal handler, gives the first fault/handoff details. The FEX synthetic BRK is deliberately handled without the normal reporter, and some libnx entry failures can abort before logging. |
| `[EXC] desc=... esr=... pc=... far=...` | An actual dispatched exception with the hardware ESR, PC, FAR and more registers/memory-state metadata. |
| `[STALL] thread ... at ... sp=... lr=...` | Existing 2691 watcher obtained a **stopped thread PC** via `svcSetThreadActivity` and `svcGetThreadContext3`. It is a useful nonexception snapshot, but **does not provide ESR or FAR**. |
| `[STALL] 0 of N threads read` or no `[STALL]` | No usable thread snapshot; possible thread-registration, syscall permissions, crash/entry abort or logging limitations. Does not prove BTI, permission or mapping fault. |

The stall watcher is already compiled into `runtime.c` and
`thread_profile.c`; no new diagnostic build is required. It logs initial
stalls after approximately 10 seconds without frames, at most three reports,
and tries to pause each known thread. If a PE32 thread has a PC around
`0xffe6a688`, **retain the full `[STALL]` line** and matching loader map
addresses, rather than inferring one instruction solely from the missing
heap syscall marker.

## 5. If both normal logs are silent

The normal libnx handler in `upstream/dlls/ntdll/unix/horizon.c` records PC,
ESR, FAR and registers **only if invoked**. Some crashes instead die in
`__libnx_exception_entry` before Wine's handler, and an infinite loop may
never generate an exception. The FEX stage-3 marker occurs *before* its SVC
and cannot prove a successful return.

First check both timestamped capture folders for `[STALL]` or `[EXC]`, along
with any fatal-error screen or crash-report **path actually shown** by the
installed homebrew environment. Photograph the full screen and preserve the
exact report if one exists. Do not assume Switch 1 Atmosphere paths such as
`/atmosphere/erpt_reports` or `/atmosphere/fatal_errors` exist or apply to the
Switch 2 kaiHEN environment; no standard kaiHEN automatic stopped-thread dump
path has been verified for this setup. Do not install a different kernel,
debugger, crash sysmodule or custom firmware just to make this test pass.

If no `[STALL]` thread PC and no exception PC/ESR/FAR is available, an
**already supported and authorized** external debugger or platform-generated
crash context is necessary to identify the precise PE32 instruction. Its
capture must state the process/thread, PC, SP/LR, and when an exception truly
occurred the ESR/FAR, with the entry page's *actual* effective permissions and
BTI attributes if supported. The known 2690 PE32 native entry is
`0xffe6a688`; the ARM64EC loader implementation in the 2690/2691 paired DLL
is at `0xffefd568`. These runtime addresses are only valid when the new log
confirms the same mapped base. Current available kaiHEN documentation does not
establish a safe user-accessible external debug-attach procedure here, so no
unsupported SVC, debug privilege, or made-up debugger command is prescribed.

Until physical evidence exists, keep **2691** as the current candidate: no
diagnostics-only 2692, no speculative BTI patch, no widened DLL hash allowlist
and no claim of PE32, PE64 or game playability.
