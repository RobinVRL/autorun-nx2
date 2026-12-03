# Autorun NX2 — physical Switch 2 test procedure

## Guarded low-address mapping probe

`autorun-nx2-lowmap-probe.nro` is a separate, newer native probe (SHA256
`0cf80d121b9890bbab81a14e942434a4f5aed0c3cee9f5b398d54e2af45f7066`).
It checks whether documented SVC `0x2c` can place a real writable page at
`0x7ffe0000`. It first checks syscall hints and that the address is unmapped.
If the map succeeds, it queries permissions, writes and reads a sentinel, and
unmaps the page. Every result is logged as `[LOWMAP]`; a failure is useful
evidence and is not treated as success. Extract `autorun-nx2-lowmap-probe.zip`
to the SD root, launch `switch/autorun-nx2/autorun-nx2-lowmap-probe.nro` from
hbmenu, then save `switch/autorun-nx2/logs/platform-probe.log`. This test does
not run Wine or a PE program.

## Newest NX2 virtual-memory test — build nx2-vm-2642

The supplied `logs2` PE64 run has already verified that the 2642 native heap
page-table allocation completes on hardware. It then fails at the fixed
`KUSER_SHARED_DATA` map, with the backend reporting that `0x7ffe0000` lies
outside the permitted stack region. The `logs2` PE32 file is from build 2641,
so a 2642 PE32 run is still unverified. The existing platform-probe log also
predates the refreshed probe below.

The refreshed native platform probe has SHA256
`8ef17b7ce3a2f07f0626180331fea2b2895b3cd18eef83ec553e2fafccdb782e`.
Run it once before the Wine tests and preserve `logs/platform-probe.log`.
It now records the alias and stack region bounds and syscall *hints* for
ordinary, shared, physical, and transfer-memory mapping. Hints alone do not
prove a syscall can place a page at `0x7ffe0000`; the probe makes no such
mapping attempt. The previous probe already verified native JIT execution.

The newest `switch/autorun-nx2/wine-nx-runtime.nro` has SHA256
`469c03b8548ef39abc95544e03babcab276fbe110e278bf3ce43c2aa091fd92c`.
Copy it over the existing NRO on the SD card; the verified DLL
payload can remain. The previous `nx2-vm-2641` logs from
PE64 then PE32 showed PE64 finishing metadata allocation
before hitting the unsupported fixed Windows shared-data
address, while PE32 stopped during its initial metadata
allocation. This next build moves **Wine's own native
bookkeeping** onto the native heap rather than asking the
guest mapping backend to map that 2 MiB+ region.

The new logs must say `[BUILD] nx2-vm-2642` and should contain
`[NX2 VM] native heap page tables allocating`. Look for
`[NX2 VM] native heap page tables allocated` in both PE32
and PE64 logs. The usual `KUSER_SHARED_DATA` fixed mapping
failure may still follow, since the authorized kernel VM
limitations remain. Preserve both logs, regardless of outcome.
No translated x86/x64 execution has yet been confirmed.

The full AArch64 Wine NRO **compiles and starts its native Wine bridge** on
physical NX2 hardware. The November 28 PE32 run reaches virtual-memory
initialization but fails at the mandatory `0x7ffe0000` fixed shared-data map
because the documented mapping service only accepts destinations in the
kernel stack region. PE32/PE32+ Windows instructions have **not** been
observed executing. These tests collect evidence without modifying firmware
or using any Switch 1 boot patches.

**Fresh build after the November 28 logs:** The separately compiled ntdll
objects were missing the `__SWITCH2__` build definition. This is fixed
in the new NRO, SHA256
`a3fb0176447a491e05008edff33da06aaef533499c85c570981a42a605682353`.
It contains explicit `[NX2 VM]` phase markers from Wine's own `virtual.c`
and an urgent failure if the initial page-table allocation fails. Existing
offline DLL files need not be recopied if they match the verified payload;
replace `sdmc:/switch/autorun-nx2/wine-nx-runtime.nro` with the new file.
Run the **PE64 sample first** and preserve the new
`logs/nx2-pe64-smoke.log`; then run PE32 and preserve
`logs/nx2-pe32-smoke.log`. These logs determine whether PE64 fails during
address-space discovery, page-table setup or later, and whether PE32
specifically reaches the newly compiled fixed-mapping guard.
Both new logs must identify `[BUILD] nx2-vm-2641`; the prior
`nx-amd64-fex-2640` label indicates an older NRO remains on the SD card.

## Prepare an SD card

Copy the **contents** of `build/nx2-offline/` to the SD card root, keeping the
directory `switch/autorun-nx2/`. Its DLLs, test executables, fonts and NLS
data must remain in that exact tree. No networking is required for these
tests. The pinned manifest and `nx2-payload-audit.json` identify the prebuilt
DLL inputs. Only run this on a Switch 2 with compatible kaiHEN and hbmenu;
the runtime requires the supported libounce services.

## Test A: real Horizon process and JIT

**Already verified on physical hardware:** `platform-probe.log` reports
kaiHEN protocol 7, successful file logging and an ARM64 JIT routine returning
42. No repeat of the platform probe is necessary for the current VM blocker.

Open `switch/autorun-nx2/autorun-nx2-probe.nro` from hbmenu. The probe uses
real `svcGetInfo`, `jitCreate`, worker threads and kaiHEN service calls.
Press PLUS when its display is complete. Preserve:

`sdmc:/switch/autorun-nx2/logs/platform-probe.log`

If that file is missing, use the latest diagnostic build (SHA256 starts
`cd1ce799`) and check `sdmc:/platform-probe.log` at the SD-card root as a
fallback. The console prints `[FS] mount result`, `mkdir` and `fopen` errors
even when the SD card cannot be logged to. Record these on-screen messages
with a photograph if neither path contains a file.

Record the actual available memory, address-space size, kaiHEN protocol,
thread result, and `[JIT] executed value=42 pass=1` if it occurs. A failure
code is valuable evidence. The probe does **not** test Wine or FEX execution.

The separate `autorun-nx2-vulkan-probe.nro` creates a real OunceVK Vulkan
instance on the device, enumerates actual instance and device extensions,
queries physical device properties and writes
`sdmc:/switch/autorun-nx2/logs/ouncevk-probe.log`. It is safe to run before
starting the full Wine NRO. This probe does not claim presentation, DXVK or
Direct3D support.

## Test B: genuine x86 PE32

**Current result:** Native Wine initialization completed, then mapping the
Windows `KUSER_SHARED_DATA` page at `0x7ffe0000` returned ENOTSUP (134).
This is a known host-side restriction of the NX2 mapping backend. Repeating
the same test without a new supported mapping capability cannot confirm
guest execution.

The offline payload includes `target-pe32.txt`, whose content is the complete
target path. Copy this file to `switch/autorun-nx2/target.txt` to select the
x86 sample. When the Autorun launcher appears, select
`nx2-pe32-smoke.exe` and run it. To enable automatic program entry through
the legacy configuration path, create `switch/autorun-nx2/run-entry.txt`
containing the digit `1`. A preexisting
`switch/autorun-nx2/config/settings.json` with
`run-the-chosen-program` already set takes precedence.

**Headless first-run test:** If SDL/graphics prevents the launcher from
starting, copy `headless-pe32.txt` from the payload to
`switch/autorun-nx2/headless-test.txt` and launch the original Wine NRO
again. This explicit NX2-only marker bypasses the launcher for the exact
compiled PE32 test executable, but still uses the real Wine DLL verification,
process initialization, loader and translated instructions. It does not
pretend that any guest call succeeded. Remove `headless-test.txt` to return
to normal launcher operation.

The sample is genuine x86 PE32 (machine 0x014c) and imports
`CreateFileA`, `WriteFile`, `CloseHandle`, and `ExitProcess` from the
Windows API. If it genuinely executes successfully, the file
`switch/autorun-nx2/drive_c/autorun-nx2-pe32.log` will contain its success
message. Preserve all files in `switch/autorun-nx2/logs/`, including the
startup and Windows module-loading traces.

## Test C: genuine x64 PE32+

**Current result:** The PE64 log ends after `[INIT] Wine paths/unix bridge
ready`; no later Wine virtual-memory or guest execution evidence was logged.
The next runtime build logs additional `[NX2 VM]` initialization markers to
pin down this earlier stop. Neither test has yet passed.

Copy the payload's `target-pe64.txt` to `target.txt` or select
`nx2-pe64-smoke.exe` in the launcher. The x64 PE32+ sample (machine 0x8664)
uses the same real kernel32 imports. A successful run will create
`switch/autorun-nx2/drive_c/autorun-nx2-pe64.log`.
For the headless test, copy `headless-pe64.txt` to `headless-test.txt`
instead; only these two exact generated test programs are allowed by the
headless marker.

Do not infer success from an NRO appearing in hbmenu or from screen output
alone. Verify the executable's actual Wine loader status, module imports,
process exit code, and the newly created log file.

## Test D: graphics and compatibility

Only after Tests A–C pass, test the existing native OunceVK surface path and
record the enumerated Vulkan extensions, surface creation results, first
present and any failures. Do not assume Mesa/NVK shared-memory export or
Direct3D support exists. Test authentic DXVK/VKD3D-Proton DLLs and games only
when their required Vulkan extensions are confirmed. Keep the complete traces,
reproduction steps, game version, and performance observations. No DRM bypass
or altered console system partitions are part of this workflow.

Clair Obscur: Expedition 33 remains a longer-term high-resource D3D12 target.
No performance, memory-budget, D3D12 feature-level, or gameplay claims are
supported until an authentic physical test is recorded.
