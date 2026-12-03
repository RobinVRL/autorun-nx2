Autorun NX2 2688 source-matched Wine ARM64X test package

The 2688 runtime validates the installed ARM64X system32/ntdll.dll using
SHA-256, requires the source-built v2 loader-index ABI, and prevents the
online Windows DLL repository from reinstalling its incompatible older
ntdll.dll during Verify or Update. The rest of the DLL catalog is managed
normally. The compact Wine PE DLL keeps its CHPE, unwind and relocation data.

Wine NRO SHA256:
91543D89796BF339767ED2185CA2F1320F65026CE6ABAE145A70B762214A9D95
ARM64X PE ntdll.dll SHA256 (compact 2685 v2):
EA2B06B23ED2E0EC567462BB3D8B71DB3512A1DD36F0B7F93D8078A390210CA6

The physical 2687 logs show PE32 rejected the old ntdll.dll at
wine_nx_bind_loader_indexes_v2 and both x64 programs stopped at the ARM64EC
loader context continuation. The 2688 source and package address the DLL
version conflict; physical PE execution remains to be tested.

With Autorun closed, first back up existing
switch/autorun-nx2/wine-nx-runtime.nro and
switch/autorun-nx2/drive_c/windows/system32/ntdll.dll.
Extract the archive's switch folder to the SD card root, replacing the
matching files. Preserve game files, config and logs. The smaller paired
archive contains exactly those two runtime files and this README. No
kaiHEN, RO, forwarder, kernel or console restart is required.

Run nx2-pe64-smoke.exe and then nx2-pe32-smoke.exe. For each program, collect
the complete logs and any guest-created drive_c/autorun-nx2-pe*.log. Do not
claim PE execution or graphical game playability without genuine guest output.

Host structural, import and ZIP checks do not prove Switch 2 execution.
