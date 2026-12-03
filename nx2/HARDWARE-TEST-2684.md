# Autorun NX2 2684 — no-reboot Wine deployment and real Windows execution

The complete source-matched offline SD layout is now packaged as
`build/nx2-offline-2684-v2.zip` (SHA256
`D8AA46BFD69E687147B936755B8A4E39297F15764F5F67F493895A9488EB0F12`).
It contains both Wine files described below and the ten PE32/PE64 smoke
executables. Its host verifier and ZIP CRC check pass; physical execution
remains unverified. The earlier NRO-only ZIP remains available for a small
two-file update alongside the separately built PE DLL.

Latest self-contained Wine NRO: `build/autorun-nx2-attach-recovery-2684.nro`,
34,050,096 bytes, SHA-256
`93D3C28E10112103CDF8272863B2B394572D6F338E2D242941E4BFB3BE4D6577`.
Matching NRO-only ZIP:
`build/autorun-nx2-attach-recovery-2684-nro-only.zip`, SHA-256
`CB370595650635CBDE0C57B29B10C7A83BF28B4B6F7A97F3B9A415D3297CF033`.
It contains **exactly** `README.txt` and
`switch/autorun-nx2/wine-nx-runtime.nro`. NRO0, build marker
`nx2-attach-recovery-2684`, `__SWITCH2__` flags, staged/payload hashes and
full `build-full-nx2.ps1 -SkipWidl` passed.

**Matching Wine PE DLL is source-built and structurally validated. Recommended
compact deployment file:** `build/worker2-ntdll-arm64x-pe-v2/ntdll-stripped.dll`,
2,293,760 bytes, SHA-256
`DC024B9E3F13BE5B9DE338C4EE6E223C27B7351F28089FA62CB7BDE6BECC4749`.
It exports the four-argument `wine_nx_bind_loader_indexes_v2`, real heap,
dispatcher and version functions, and contains mapped ARM64EC CHPE metadata,
ARM64/ARM64EC native unwind and relocation directories. The DLL was produced
from the same `upstream/dlls/ntdll/loader.c` and `ntdll.spec` source bytes as
the 2684 build, with Wine's actual multiarch ARM64X linker. The NRO-only ZIP
still has **only the two required entries** and does not contain the DLL.
The full source-built debug DLL is preserved at
`build/worker2-ntdll-arm64x-pe-v2/ntdll.dll` (7,340,032 bytes, SHA-256
`5E7CFBACF1FABB3E0E45D7643A729519DFB4D137FB8E6D2674A1A62E07D4E204`).
Stripping removed only debug sections: the compact file's 9 mapped sections
are byte-identical, and its PE image reservation is `0x1c0000` instead of
`0x690000`. CHPE hybrid maps, the v2 binder's machine code, writable data
slots, unwind information and base relocations passed both validators.

**No-reboot paired installation:** Exit Autorun from HOME. Replace
`sdmc:/switch/autorun-nx2/wine-nx-runtime.nro` with the NRO-only ZIP's
`switch/autorun-nx2/wine-nx-runtime.nro`. Also replace **only Wine's PE DLL**
at `sdmc:/switch/autorun-nx2/drive_c/windows/system32/ntdll.dll` with the
compact source-built `build/worker2-ntdll-arm64x-pe-v2/ntdll-stripped.dll`,
renamed to `ntdll.dll` on the SD card.
Preserve the old Wine NRO and DLL as backups; keep kaiHEN, RO, installed
kernel, forwarder, dependencies, game files and all earlier releases
unchanged. Relaunch the existing hbmenu entry **without a Switch restart**.
Verify `[BUILD] nx2-attach-recovery-2684` in
`sdmc:/switch/autorun-nx2/logs/autorun_runtime.log`.

The optional PowerShell script `nx2/deploy-2684-wine-pe-v2.ps1` performs a
dry-run validation using the **explicit mounted SD-card root**:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\nx2\deploy-2684-wine-pe-v2.ps1 -SdRoot 'E:\'
```

Only after confirming that `E:\` is the correct mounted SD-card drive,
run the same command with `-Apply` added. It backs up both previously
installed Wine files within `switch/autorun-nx2/backups/`, copies the two
matching artifacts, checks SHA-256 after writing and attempts restoration
from verified backups if copying fails. Full tests against an isolated
simulated SD directory passed for both debug and compact DLL variants.
No physical SD deployment has occurred.

The obsolete offline ntdll.dll exports the **different** zero-argument
`wine_nx_init_loader_indexes`, and fails the new ABI validator. If the
old PE file remains installed, the expected error is
`missing wine_nx_bind_loader_indexes_v2; incompatible ARM64 PE ntdll.dll
(old indexes ABI)`. Never rename that obsolete export or patch DLL binaries.

Once the source-matched pair is deployed, run **PE64 before PE32** for each
actual Windows executable family copied into
`sdmc:/switch/autorun-nx2/drive_c/`:

1. `nx2-pe64-smoke.exe`, then `nx2-pe32-smoke.exe`, expecting new
   `drive_c/autorun-nx2-pe64.log` and `drive_c/autorun-nx2-pe32.log` from
   guest `CreateFileA`/`WriteFile` and clean `ExitProcess`.
2. `nx2-pe64-thread-smoke.exe`, then `nx2-pe32-thread-smoke.exe`, expecting
   four worker-TLS and four worker-join records and `guest_workers_complete
   4 0` in fresh `drive_c/autorun-nx2-pe64-thread.log` and
   `drive_c/autorun-nx2-pe32-thread.log`.
3. `nx2-pe64-frame-smoke.exe`, then `nx2-pe32-frame-smoke.exe`, expecting
   real GDI drawing through a Win32 window DC, visible moving frames, XInput controller
   button/stick transitions, fresh `drive_c/autorun-nx2-pe64-frame.log` and
   `drive_c/autorun-nx2-pe32-frame.log`, and a 30-second screen video.
4. `nx2-pe64-vulkan-smoke.exe`, then `nx2-pe32-vulkan-smoke.exe`, expecting
   real Win32 Vulkan `VK_KHR_win32_surface`, swapchain acquisition, clear
   commands, queue submit/present, forced recreation and guest
   `drive_c/autorun-nx2-pe64-vulkan.log` and
   `drive_c/autorun-nx2-pe32-vulkan.log`. Record visible changing Vulkan
   colors and every genuine Vulkan error/result. The test uses per-image
   command buffers, fences and present semaphores and defers unreclaimed
   presentation-owned resources until process termination if the driver
   lacks a present-completion fence. A host mock-ICD lifecycle test passes,
   but that does not establish working OunceVK frames.
5. `nx2-pe64-d3d11-smoke.exe`, then `nx2-pe32-d3d11-smoke.exe`, expecting
   native Windows D3D11 device, DXGI swapchain, actual changing
   `ClearRenderTargetView`/`Present` frames, `ResizeBuffers` and logs
   `drive_c/autorun-nx2-pe64-d3d11.log` and
   `drive_c/autorun-nx2-pe32-d3d11.log`. Capture an actual display video.

Copy the unedited complete
`sdmc:/switch/autorun-nx2/logs/autorun_runtime.log`,
`nx2-pe64-smoke.log` and `nx2-pe32-smoke.log` after each first-stage run.
On failure record the last native heap syscall, ARM64EC context continuation,
FEX/Box64 boundary, DLL attach callback and process-exit marker. Both
guest-generated files and correct clean termination are required to claim
execution; changing Windows **game-produced** pixels and response over
several minutes are required to claim playability. No hardware evidence of
2684 execution or games is available, and the unresolved 2675 PE32
`RtlCreateHeap` / PE64 ARM64EC continuation stops remain the latest
physical observations. NVK/OunceVK external-memory features remain limited.
