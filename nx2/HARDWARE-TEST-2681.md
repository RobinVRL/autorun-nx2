# Autorun NX2 2681 — Wine-only ABI safety and hardware evidence

Latest standalone Wine build: `build/autorun-nx2-loader-abi-2681.nro`
and `build/autorun-nx2-loader-abi-2681-nro-only.zip` (34,041,904 NRO bytes).
NRO SHA-256: `52A3CF9802A832AED4ABB55F5F2CEB646DB21E7DEB2E1372B800A091AEFC07EE`.
ZIP SHA-256: `EA06A1B9730A9424153ABD4E95E4D1FE487CC4A2FEF1A5DE390BE6AC1154B532`.
The archive has **exactly** `switch/autorun-nx2/wine-nx-runtime.nro` and
`README.txt`. NRO0, build marker and `__SWITCH2__` flags were verified.

## Install the Wine runtime without rebooting

Close Autorun from HOME, extract the archive and replace just
`sdmc:/switch/autorun-nx2/wine-nx-runtime.nro` with
`switch/autorun-nx2/wine-nx-runtime.nro`. Relaunch it through the usual
hbmenu entry. Do not restart the Switch; preserve existing forwarder, kaiHEN,
RO, kernel, dependencies and game files. The first log must contain
`[BUILD] nx2-loader-abi-2681`.

## ABI validation requirement

The **actual offline** ARM64 PE `ntdll.dll` in
`build/nx2-offline/switch/autorun-nx2/drive_c/windows/system32/ntdll.dll`
exports the **old** `wine_nx_init_loader_indexes`, which reindexes the PEB's
intrusive module nodes without native index sharing. 2680 would call it with
four unexpected arguments and detect failure only after its destructive
action. 2681 now requires the **distinct, versioned** PE export
`wine_nx_bind_loader_indexes_v2(ptr,ptr,ptr,ptr)` returning `0x4e583249`.
The offline DLL has not yet been rebuilt and lacks this export. Therefore
the matching PE DLL remains necessary for execution beyond loader-index
bootstrap. On the existing offline payload, the expected error is
`missing wine_nx_bind_loader_indexes_v2; incompatible ARM64 PE ntdll.dll
(old indexes ABI)`. This is a real, actionable incompatibility failure;
it does **not** prove PE64, PE32 or Windows games execute. Never rename an
old export to mimic v2 or binary-patch an older PE DLL.

## Genuine Windows execution tests, in order

Use the existing genuine `nx2-pe64-smoke.exe` **first**, then
`nx2-pe32-smoke.exe` under `sdmc:/switch/autorun-nx2/drive_c/`. Select each
in the Wine launcher, or use its matching headless file as described in
`nx2/HARDWARE-TEST-2680.md`. For each run preserve the unedited files in
`sdmc:/switch/autorun-nx2/logs/`, particularly
`nx2-pe64-smoke.log`, `nx2-pe32-smoke.log`, and `autorun_runtime.log`.
Actual guest `CreateFileA`/`WriteFile`/`CloseHandle`/`ExitProcess` calls
must produce **new** `drive_c/autorun-nx2-pe64.log` and
`drive_c/autorun-nx2-pe32.log` with the genuine smoke string and clean exit.
The first failed or missing stage, native heap syscall and ARM64EC context
continuation traces must be preserved even if no guest output is created.

Once those pass, two new kinds of separately compiled genuine Windows PE
probes can be copied to the same `drive_c/` directory. Test **PE64 then PE32**
at each stage; these EXEs are intentionally outside the NRO-only ZIP:

1. `nx2-pe64-thread-smoke.exe` / `nx2-pe32-thread-smoke.exe` imports Windows
   `CreateThread`, `TlsAlloc`, `TlsSetValue`, `GetProcessHeap`, `HeapAlloc`,
   `CreateMutexA`, `WaitForSingleObject` and `GetExitCodeThread`, starts four
   native Windows worker threads, verifies per-thread TLS isolation and joins
   each worker. Clean exit **0** and newly generated
   `drive_c/autorun-nx2-pe64-thread.log` /
   `drive_c/autorun-nx2-pe32-thread.log` with four `guest_worker_tls`, four
   `guest_joined_worker` and `guest_workers_complete 4 0` are required.
2. `nx2-pe64-frame-smoke.exe` / `nx2-pe32-frame-smoke.exe` creates an actual
   Win32 window with USER32, draws changing GDI frames via `FillRect`, pumps
   Windows messages, polls keyboard and `XInputGetState`, then exits after
   about 30 seconds. Require a **screen recording** showing the changing
   Windows-generated image (log-only draws cannot prove presentation), and
   freshly generated `drive_c/autorun-nx2-pe64-frame.log` /
   `drive_c/autorun-nx2-pe32-frame.log` with increasing `frames_changed`,
   controller `input_buttons_keyboard` and/or `input_axis_flags` events,
   and `completed_frames_input_changes`. Press A and D-pad directions and
   move the left stick during the video; the state must actually change.

For genuine gameplay after all probes, record game identity and graphics
backend, successful DXVK/Direct3D capability checks, several minutes of
**game-produced** changing frames, correct controller response, swapchain
acquire/present/recreation and clean closure. Do not infer support for NVK
external memory or announce playability from NRO compilation, native tests,
fixture execution or launcher rendering.
