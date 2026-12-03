/* Minimal AMD64 entry test: no CRT, only ntdll. Isolates "can the emulator
 * run the first x64 instructions and return to native" from user32, imm32,
 * Unity and DXVK.
 *   build A (entry only):    add nothing
 *   build B (return path):   add -DYIELD_LOOP   (x64 -> native -> x64 x3)
 * Success = process ends with exit code 0x4d50 and the syscall trace shows
 * NtTerminateProcess. Failure point is wherever the trace/fault record stops. */
typedef long NTSTATUS;
__declspec(dllimport) NTSTATUS __stdcall NtTerminateProcess(void *, NTSTATUS);
__declspec(dllimport) NTSTATUS __stdcall NtYieldExecution(void);
void __stdcall start(void)
{
#ifdef YIELD_LOOP
    int i;
    for (i = 0; i < 3; i++) NtYieldExecution();
#endif
    NtTerminateProcess((void *)-1, 0x4d50);
    for (;;) {}
}
