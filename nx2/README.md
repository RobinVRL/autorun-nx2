# Autorun NX2 platform bring-up

This directory is a **separate Switch 2 target**. It builds a native NRO with
libounce and kaiHEN, while retaining the upstream Wine runtime and its source
in ../upstream/. The first executable tests real Horizon process information,
threading, virtual address reservation and a tiny AArch64 JIT routine. The
full Wine NX2 cross-build is documented below. Earlier builds reached native
virtual-memory initialization on hardware. The current 2686 package has
passed host verification but has not been run on hardware.

Requirements: devkitPro with ounce-devkit (libounce, OunceVK and libkaihen);
MSYS2 CMake and make. Build on Windows with `../build-nx2.ps1`, or in the
devkitPro MSYS2 shell:

```sh
export DEVKITPRO=/c/devkitPro
export PATH="$DEVKITPRO/devkitA64/bin:$DEVKITPRO/tools/bin:$PATH"
cmake -S nx2 -B build/nx2 -G "Unix Makefiles" \
  -DCMAKE_TOOLCHAIN_FILE="$DEVKITPRO/libounce/cmake/Switch2.cmake" \
  -DCMAKE_BUILD_TYPE=Release
cmake --build build/nx2 -j4
```

Expected output: `build/nx2/autorun-nx2-probe.nro`. On a physical Switch 2
running kaiHEN, launch from hbmenu and retrieve
`sdmc:/switch/autorun-nx2/logs/platform-probe.log`. The log contains actual
service return codes. No hardware result is implied by a successful build.

Full runtime source: `upstream/horizon-wine/CMakeLists.txt`. The NRO builds,
but authentic Windows executable execution on Switch 2 remains unverified.

## Full Wine NX2 build (source compilation verified)

The independent full runtime **cross-compiles and produces an NRO** using
the pinned Wine, Box64, FFmpeg, Wine IDL generator, libounce and OunceVK.
The current source-matched 2688 offline package passes host verification.
Latest physical 2687 observations: PE32 entered WoW64 native loader setup
then rejected the on-card PE ntdll for its missing v2 loader-index binder.
PE64 and glxgears.x64 both stopped at ARM64EC loader context continuation.
Build 2688 fixes the DLL-manager ABI/readiness and update downgrade paths;
neither PE guest execution nor game graphics are hardware verified:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\build-full-nx2.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\nx2\build-pe-smoke.ps1
py -3 .\nx2\package-offline.py --stage
powershell -NoProfile -ExecutionPolicy Bypass -File .\nx2\verify-build.ps1
py -3 .\nx2\archive-offline-2688.py
```

The current matched stage is `build/nx2-offline-2688-v2/switch/autorun-nx2/`.
Its NRO, source-built ARM64X `ntdll.dll`, and genuine x86/x64 PE smoke samples
are also packaged in `build/nx2-offline-2688-v2.zip`. A smaller paired
repair is `build/autorun-nx2-wine-pe-v2-2688.zip`. The historical
`build/nx2-offline/` stage contains an incompatible older ntdll ABI and must
not be mixed with the 2688 NRO. See `HARDWARE-TEST-2684.md` and the top of
`../STATUS.md` for hashes, verification, and remaining blockers.
