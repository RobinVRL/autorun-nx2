# Autorun NX2 2680 — Wine-only hardware execution evidence

Release: `build/autorun-nx2-shared-loader-gl-fpu-2680.nro` (34,041,904 bytes)
and `build/autorun-nx2-shared-loader-gl-fpu-2680-nro-only.zip`. NRO SHA-256:
`3C0CA968C050CD3720D7E618C32857E0A38D7B725192AF3A232420693865E6C1`.
The ZIP contains **only** `switch/autorun-nx2/wine-nx-runtime.nro` and
`README.txt`. Other builds, patches, kernel components and releases remain as
they were. The release is compiled, but no physical test of 2680 has occurred.

## No-reboot deployment

Close Autorun from HOME. Copy the archive's
`switch/autorun-nx2/wine-nx-runtime.nro` over the existing file at
`sdmc:/switch/autorun-nx2/wine-nx-runtime.nro`. Relaunch the Wine NRO from
hbmenu; **do not restart the console**. Leave the existing game data,
forwarder, kaiHEN, RO, dependencies, kernel interface and configuration
unchanged. The logs must show `[BUILD] nx2-shared-loader-gl-fpu-2680` or an
older NRO is still being launched.

**Known PE DLL ABI mismatch:** There are two distinct DLL trees in the source
workspace. The legacy `switch/wine/drive_c/windows/system32/ntdll.dll` has no
`wine_nx_init_loader_indexes` export. The relevant full offline payload at
`build/nx2-offline/switch/autorun-nx2/drive_c/windows/system32/ntdll.dll`
**does** export it, but disassembly proves that its existing implementation
still builds separate loader indexes, using the older zero-argument contract.
The 2680 source changes the export to bind the native hash/tree/loader/PEB
locks and return token `0x4e583249` (`NX2I`). Thus the existing offline PE
ntdll.dll is still incompatible even though its export name is present. The
offline payload does include ARM64 `kernel32`, `user32`, and `gdi32` DLLs;
these are not missing from that payload. The NRO-only ZIP does not replace PE
DLLs. A matching rebuilt ARM64 PE ntdll.dll is needed before the new index
stage can complete. Preserve any incompatibility log rather than interpreting
it as Windows program execution. The PE32 heap return and PE64 ARM64EC
continuation remain independently unverified on physical hardware.

## Real Windows execution smoke, in order

Use the already-staged genuine files under
`sdmc:/switch/autorun-nx2/drive_c/`. Select `nx2-pe64-smoke.exe` in the
launcher **first**, followed by `nx2-pe32-smoke.exe`. The headless markers
`headless-pe64.txt` and `headless-pe32.txt` from the existing offline payload
may be used individually by copying one to
`sdmc:/switch/autorun-nx2/headless-test.txt`. Remove the marker when done.
On each run, save the full, unedited contents of:

- `sdmc:/switch/autorun-nx2/logs/nx2-pe64-smoke.log`
- `sdmc:/switch/autorun-nx2/logs/nx2-pe32-smoke.log`
- `sdmc:/switch/autorun-nx2/logs/autorun_runtime.log`

For actual guest execution proof, the **guest Windows** `CreateFileA`,
`WriteFile`, `CloseHandle`, and `ExitProcess` calls must create new files
`sdmc:/switch/autorun-nx2/drive_c/autorun-nx2-pe64.log` and
`sdmc:/switch/autorun-nx2/drive_c/autorun-nx2-pe32.log`, with the correct
message from `nx2/pe-smoke.c` and a clean process exit. An `[IMAGE]` or
`[LDR]` trace alone does not prove Windows instructions ran. For the known
2675 stalls, preserve the last `[LDR NTDLL]` / `[NX2 VM]` stages, syscall
markers, `[ARM64EC]`, FEX/Box64 translation counters and exception details.

## Changing Windows frames, gamepad and sustained loop

After both file-I/O smokes succeed, copy the **separately compiled** new
`switch/autorun-nx2/drive_c/nx2-pe64-frame-smoke.exe` and
`nx2-pe32-frame-smoke.exe` to the same SD card directory. These authentic
Windows PE32+ and PE32 programs import KERNEL32, USER32 and GDI32, call
`RegisterClassA` and `CreateWindowExA`, paint a moving rectangle and changing
color using Windows `GetDC`, `CreateSolidBrush`, `FillRect`, `ReleaseDC`,
poll `GetAsyncKeyState`, and dynamically load `xinput1_3.dll` to query
`XInputGetState`. They run for up to 30 seconds or until Esc/close.

Launch the PE64 frame probe first and PE32 second. Record the **Windows
application window**, showing the changing color and moving shape, with a
video or frames and the generated files:

- `sdmc:/switch/autorun-nx2/drive_c/autorun-nx2-pe64-frame.log`
- `sdmc:/switch/autorun-nx2/drive_c/autorun-nx2-pe32-frame.log`

Log entries `window_created`, increasing `frames_changed`,
`xinput_connected 1`, `input_buttons_keyboard`, `input_axis_flags` after
gamepad presses/left-stick motion, and `completed_frames_input_changes`
show corresponding Windows API activity. The initial idle sample does not
count as an input event. To demonstrate gamepad delivery, press/release A and
directional buttons and move the left stick while the window is visible; the
log must show nonzero corresponding buttons or axis values and transitions.
Generated draw calls by themselves **do not prove pixels were presented**:
check the displayed moving image separately. A completed 30-second loop and
clean exit are the minimum for this probe; a real game requires substantially
longer sustained frame changes and interactive response through its own
Windows rendering/input path.

For a real title after these probes pass, record the game and renderer,
full logs, visible changing **game-produced** frames over several minutes,
controller-caused on-screen actions, swapchain acquire/present/recreate
events, frame latency, crashes and process termination. NVK external-memory
capabilities are constrained; no DXVK/D3D or gameplay feature is assumed to
work until the game's actual requested Vulkan operations succeed. All testing
uses existing installed kaiHEN/RO protocols without replacing or altering
kernel-side components.
