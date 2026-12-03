# Autorun NX2 — release 2682 hardware validation

Wine-only standalone NRO:
`build/autorun-nx2-xinput-reconnect-2682.nro`, 34,041,904 bytes.
SHA-256: `436319E12DFD90F786608CA56300630B8182F7D60A5B7C97994415784A5243EA`.

Matching ZIP:
`build/autorun-nx2-xinput-reconnect-2682-nro-only.zip`.
SHA-256: `5B7A742DA369877DB40D0A07DA764F21FFD4DD51C910E088E6C3923233FB2DB2`.
The ZIP has **exactly** `switch/autorun-nx2/wine-nx-runtime.nro`
and `README.txt`. NRO0, embedded marker
`nx2-xinput-reconnect-2682`, `__SWITCH2__` and matching payload hashes passed.

**No restart:** Close Autorun, copy the ZIP entry
`switch/autorun-nx2/wine-nx-runtime.nro` over
`sdmc:/switch/autorun-nx2/wine-nx-runtime.nro`, and relaunch the Wine NRO
from hbmenu. Keep all installed kaiHEN, RO, kernel, forwarder, game data,
dependencies and prior releases unchanged.

**Required precondition before running Windows games:** The offline ARM64 PE
`ntdll.dll` still has the obsolete zero-argument loader-index export. A
matching, separately rebuilt ARM64 PE ntdll.dll containing the v2 export
`wine_nx_bind_loader_indexes_v2(ptr,ptr,ptr,ptr)` is needed. Until then
2682 is expected to log
`missing wine_nx_bind_loader_indexes_v2; incompatible ARM64 PE ntdll.dll
(old indexes ABI)` and stop before PE heap initialization, rather than
running code with a corrupted loader index. The ZIP deliberately excludes
PE DLLs. Preserve any such error and **do not claim PE execution**.

Once a matching PE DLL is installed, launch the genuine Windows
`nx2-pe64-smoke.exe` **first** and `nx2-pe32-smoke.exe` **second**, both in
`sdmc:/switch/autorun-nx2/drive_c/`. Save exact logs:

- `sdmc:/switch/autorun-nx2/logs/autorun_runtime.log`
- `sdmc:/switch/autorun-nx2/logs/nx2-pe64-smoke.log`
- `sdmc:/switch/autorun-nx2/logs/nx2-pe32-smoke.log`

Genuine guest kernel32 `CreateFileA`/`WriteFile`/`CloseHandle` and clean
`ExitProcess(0)` must produce new
`sdmc:/switch/autorun-nx2/drive_c/autorun-nx2-pe64.log` and
`sdmc:/switch/autorun-nx2/drive_c/autorun-nx2-pe32.log` containing the
compiled test's success message. Preserve loader, virtual-memory, syscall,
heap, ARM64EC continuation, WOW64/FEX/Box64 and termination markers if a
guest file is missing. The previous 2675 physical observations of PE32
entering native `RtlCreateHeap` without a return and PE64 stopping during
ARM64EC loader context continuation remain unresolved.

For subsequent tests, separately copy these authentic Windows binaries
from the local workspace's `switch/autorun-nx2/drive_c/` into that same SD
directory and run **PE64 followed by PE32** for each family:

1. `nx2-pe64-thread-smoke.exe` and `nx2-pe32-thread-smoke.exe` exercise
   `CreateThread`, per-thread `TlsAlloc`/`TlsSetValue` isolation,
   `GetProcessHeap`/`HeapAlloc`, mutexes and thread waits. Require new
   `drive_c/autorun-nx2-pe64-thread.log` and
   `drive_c/autorun-nx2-pe32-thread.log`, four `guest_worker_tls` and four
   `guest_joined_worker` records, `guest_workers_complete 4 0`, and clean
   exit status 0.
2. `nx2-pe64-frame-smoke.exe` and `nx2-pe32-frame-smoke.exe` use genuine
   Windows USER32/GDI32 to show a changing color and moving rectangle for
   roughly 30 seconds, while reading keyboard and XInput controller state.
   Require screen video of **Windows-produced changing pixels**, newly
   created `drive_c/autorun-nx2-pe64-frame.log` and
   `drive_c/autorun-nx2-pe32-frame.log` with increasing `frames_changed`,
   controller connect/changed-button/left-stick records, and completed
   frame counts. Press and release A/D-pad and move the left stick to verify
   changes from the console. Logs of drawing calls alone do not prove frames
   appeared on the Switch display.

Only after all stages pass, demonstrate a genuine Windows game producing
changing frames over several minutes, corresponding controller-directed
on-screen action, real Vulkan/DXVK or OpenGL presentation, swapchain
recreation if exercised and clean Windows process shutdown. State the
game's Vulkan requirements and actual NVK/OunceVK extension support;
do not infer unsupported external-memory or Direct3D functionality.
