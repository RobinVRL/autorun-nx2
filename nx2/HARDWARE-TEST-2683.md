# Autorun NX2 2683: Wine runtime and authentic Windows graphics smoke

2683 is a **compiled, unverified-on-console** Wine-only NRO. It enables the
production OunceVK Vulkan display driver through the same win32u registration
path as Mesa-Switch and protects PE ntdll bootstrap against reentry before
heap, version/locale, loader indexes and critical sections are ready.

Files:

- `build/autorun-nx2-vulkan-bootstrap-2683.nro` (34,050,096 bytes), SHA-256
  `237EEBA13F2D922EAD21CC3F68FCDCE35C06F22E6BC5AEEC1E0DE69C284AEE0B`
- `build/autorun-nx2-vulkan-bootstrap-2683-nro-only.zip`, SHA-256
  `EDA50D1A63B4927137C2057F64E9739FA9E89B2B2472EF1350893127D454CE30`

The ZIP has **only** `README.txt` and
`switch/autorun-nx2/wine-nx-runtime.nro`, with matching NRO hashes.
NRO0, `nx2-vulkan-bootstrap-2683` and `__SWITCH2__` were validated.

## No-reboot replacement

Exit Autorun to HOME. Replace exactly
`sdmc:/switch/autorun-nx2/wine-nx-runtime.nro` with the ZIP entry
`switch/autorun-nx2/wine-nx-runtime.nro` and launch the existing hbmenu entry
again. Preserve all kaiHEN, RO, kernel, dependencies, forwarder and data.
Do **not** restart the Switch. Verify the first full runtime log identifies
`[BUILD] nx2-vulkan-bootstrap-2683`.

**Existing offline ARM64 PE ntdll.dll is incompatible.** Its old export
`wine_nx_init_loader_indexes` has zero parameters and reindexes shared module
nodes. Current native Wine resolves the different PE export
`wine_nx_bind_loader_indexes_v2(ptr,ptr,ptr,ptr)`, required to share native
hash/tree and loader/PEB locks. The currently available offline PE DLL
**does not** export v2. The NRO-only ZIP intentionally cannot update it.
Until the genuine matching PE DLL has been rebuilt and deployed separately,
the expected actionable error is
`missing wine_nx_bind_loader_indexes_v2; incompatible ARM64 PE ntdll.dll
(old indexes ABI)`. The runtime must stop safely at this boundary. Do not
interpret the mismatch as gameplay progress or rename the obsolete export.

## Execution order and evidence

After the matching ARM64 PE DLL has been installed, run these **real Windows**
executables, each from `sdmc:/switch/autorun-nx2/drive_c/`, always PE64
before PE32 within each family:

1. `nx2-pe64-smoke.exe`, then `nx2-pe32-smoke.exe`. Preserve the fresh
   `sdmc:/switch/autorun-nx2/logs/nx2-pe64-smoke.log`,
   `nx2-pe32-smoke.log` and `autorun_runtime.log`. Guest `CreateFileA`,
   `WriteFile`, `CloseHandle` and `ExitProcess` must produce new
   `drive_c/autorun-nx2-pe64.log` and `drive_c/autorun-nx2-pe32.log`.
2. `nx2-pe64-thread-smoke.exe`, then `nx2-pe32-thread-smoke.exe`.
   Require new `drive_c/autorun-nx2-pe64-thread.log` and
   `drive_c/autorun-nx2-pe32-thread.log`, each showing four
   `guest_worker_tls`, four `guest_joined_worker` and
   `guest_workers_complete 4 0` after genuine Win32 `CreateThread`, TLS,
   heap operations, mutexes and waits; exit status must be zero.
3. `nx2-pe64-frame-smoke.exe`, then `nx2-pe32-frame-smoke.exe`.
   The user32/gdi32 Win32 program draws a changing background and moving
   rectangle for around 30 seconds. Capture **visible Windows-generated
   changing frames** on the display plus fresh
   `drive_c/autorun-nx2-pe64-frame.log` and
   `drive_c/autorun-nx2-pe32-frame.log`. Check increasing `frames_changed`,
   XInput connection, and real button/left-stick changes while pressing
   A, directional buttons and moving the stick.
4. New: `nx2-pe64-vulkan-smoke.exe`, then `nx2-pe32-vulkan-smoke.exe`.
   This guest program dynamically loads `vulkan-1.dll`, registers an actual
   Win32 window and Vulkan `VK_KHR_win32_surface`, chooses a graphics/present
   queue, creates the swapchain and command pool, clears acquired images to
   **changing colors**, executes a queue submission and present each frame,
   and forcibly recreates the swapchain after resizing at frame 120.
   Require new `drive_c/autorun-nx2-pe64-vulkan.log` and
   `drive_c/autorun-nx2-pe32-vulkan.log` with `win32_surface_created`,
   `device_created_queue`, `swapchain_images`, increasing
   `submitted_presented_frame`, `swapchain_recreated` and
   `completed_frames_recreates`. Record an actual **screen video** of changing
   Vulkan clear colors, since success logs alone do not establish display
   presentation. A clean exit requires at least 60 successful presents and
   one recreation; failures state the exact Vulkan call/result. The test
   requests `VK_IMAGE_USAGE_TRANSFER_DST_BIT`; unsupported usage is reported
   and never falsely treated as a successful swapchain.
5. New: `nx2-pe64-d3d11-smoke.exe`, then `nx2-pe32-d3d11-smoke.exe`.
   These genuine Windows programs import `d3d11.dll` and use
   `D3D11CreateDeviceAndSwapChain` with a real Win32 window, DXGI swapchain,
   D3D11 device context/render target, `ClearRenderTargetView` of a changing
   color, and `IDXGISwapChain::Present` for up to 240 frames. At frame 120,
   the program releases back-buffer references, calls `ResizeBuffers`,
   recreates the render-target view, and resumes presentation. Require
   freshly created `drive_c/autorun-nx2-pe64-d3d11.log` and
   `drive_c/autorun-nx2-pe32-d3d11.log` containing
   `d3d11_device_feature_level`, increasing `d3d11_presented_frames`,
   `dxgi_swapchain_recreated` and `completed_frames_resizes`. Record a
   **screen video** showing changing frames from the Windows D3D11 program,
   distinct from launcher/compositor rendering. DXVK, Win32 Vulkan
   extensions, or external-memory failures must remain visible as actual
   HRESULT/Vulkan errors. A clean test requires at least 60 successful
   presents and one buffer resize.

The new PE Vulkan, D3D11, GDI, and thread probes were separately compiled for x86
PE32 and x64 PE32+, with genuine Windows import tables and PE64 DIR64
relocations. They are **not included** in the NRO-only ZIP; copy their EXEs
from the repository `switch/autorun-nx2/drive_c/` to the SD `drive_c/`.

Finally test a *real Windows game* for several minutes, with clearly visible
**game-produced** changing frames, input-correlated actions, sustained
frame acquire/present cycles, window/swapchain resize if applicable and
clean exit. Note the requested Vulkan/DXVK/D3D extensions and whether OunceVK
actually provides them. NVK external-memory support must not be assumed.
The latest **physical** evidence still stops earlier: 2675 PE32 enters
native `RtlCreateHeap` without return, and PE64 stops during ARM64EC loader
context continuation. Neither failure's exact root cause is proven by those
logs. No build 2676–2683 has been physically verified here.
