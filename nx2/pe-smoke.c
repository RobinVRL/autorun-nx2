/* SPDX-License-Identifier: MIT
 * Genuine PE32/PE32+ loader smoke. Imports real kernel32.dll functions
 * through Wine and writes a file on C:. No CRT, emulation, or fake calls.
 * Exit code: 0 success; 2 CreateFile, 3 WriteFile, 4 CloseHandle failure.
 */
#if defined(_WIN64)
#define NX_WINAPI
static const char message[] = "Autorun NX2: PE32+ x64 executed kernel32 CreateFile/WriteFile/CloseHandle\r\n";
#ifdef NX2_SMOKE_HOST_TEST
/* Native Windows executable validation only: write inside the test directory,
 * never to the root of the developer's C: drive. The Switch build keeps the
 * original Wine C: path exactly unchanged. */
static const char filename[] = "autorun-nx2-pe64-host.log";
#else
static const char filename[] = "C:\\autorun-nx2-pe64.log";
#endif
/* Keep an actual DIR64 base relocation. The NX2 low-map Wine path must load
 * this genuine PE32+ image below its preferred 0x140000000 base. */
static const char *volatile relocated_filename = filename;
#else
#define NX_WINAPI __attribute__((stdcall))
static const char message[] = "Autorun NX2: PE32 x86 executed kernel32 CreateFile/WriteFile/CloseHandle\r\n";
#ifdef NX2_SMOKE_HOST_TEST
static const char filename[] = "autorun-nx2-pe32-host.log";
#else
static const char filename[] = "C:\\autorun-nx2-pe32.log";
#endif
#endif

typedef void *NX_HANDLE;
typedef unsigned long NX_DWORD;
typedef int NX_BOOL;

__declspec(dllimport) NX_HANDLE NX_WINAPI CreateFileA(
    const char *name, NX_DWORD access, NX_DWORD share_mode, void *security,
    NX_DWORD creation, NX_DWORD attributes, NX_HANDLE template_file);
__declspec(dllimport) NX_BOOL NX_WINAPI WriteFile(
    NX_HANDLE file, const void *bytes, NX_DWORD count, NX_DWORD *written,
    void *overlapped);
__declspec(dllimport) NX_BOOL NX_WINAPI CloseHandle(NX_HANDLE handle);
__declspec(dllimport) __attribute__((noreturn)) void NX_WINAPI ExitProcess(NX_DWORD result);

void Nx2Main(void)
{
    NX_DWORD written = 0;
#if defined(_WIN64)
    NX_HANDLE file = CreateFileA(relocated_filename, 0x40000000ul, 0, 0, 2, 0x80, 0);
#else
    NX_HANDLE file = CreateFileA(filename, 0x40000000ul, 0, 0, 2, 0x80, 0);
#endif
    if (file == (NX_HANDLE)-1) ExitProcess(2);
    NX_BOOL wrote = WriteFile(file, message, (NX_DWORD)(sizeof(message) - 1), &written, 0);
    NX_BOOL closed = CloseHandle(file);
    if (!wrote || written != sizeof(message) - 1) ExitProcess(3);
    if (!closed) ExitProcess(4);
    ExitProcess(0);
}
