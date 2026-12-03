Autorun NX2 2685 source-matched offline test package

This archive contains switch/autorun-nx2 with the 2684 Wine NRO, the 2685
source-built ARM64X PE ntdll.dll with the v2 loader ABI and heap reservation
rollback fix, 1,610 other pinned Windows DLLs, assets, and ten genuine
PE32/PE64 smoke programs.

Wine NRO SHA256:
93D3C28E10112103CDF8272863B2B394572D6F338E2D242941E4BFB3BE4D6577
ARM64X PE ntdll.dll SHA256:
3ED0BE8E80C8974EDC85FF98E7F92BE4263A8D7AFBEFCBA5792562D2AE907C06

Copy the switch folder to the SD root with Autorun closed, preserving other
files you wish to keep. Back up the existing Wine NRO and ntdll.dll before
replacing them. The matching v2 DLL must accompany this NRO; the old pinned
ntdll.dll has an incompatible loader ABI. The package does not change
kaiHEN, RO, the forwarder, or the console kernel.

See nx2/HARDWARE-TEST-2684.md in the source workspace for the test order,
expected guest files, and logs. The package passed host structural, import,
hash, and ZIP CRC checks. PE execution and graphics on a physical Switch 2
remain unverified.
