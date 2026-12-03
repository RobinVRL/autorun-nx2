Autorun NX2 2687 source-matched offline test package

This archive contains switch/autorun-nx2 with the 2687 Wine NRO, the 2685
source-built ARM64X PE ntdll.dll with the v2 loader ABI and heap reservation
rollback fix, 1,610 other pinned Windows DLLs, assets, and ten genuine
PE32/PE64 smoke programs. The 2687 NRO adds WoW64 IPv4 getaddrinfo support
and retains native and WoW64 IPv4 getnameinfo support.

Wine NRO SHA256:
203D7C066BDD755609DD3058F025C77C11F127E3C8A8C7D0712272CAFCD44114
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
