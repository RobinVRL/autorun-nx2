/* SPDX-License-Identifier: MIT
 * Windows PE32 and PE32+ thread/TLS/synchronization/heap execution probe.
 * Genuine kernel32 APIs execute in guest threads, use per-thread TEB-backed
 * TLS, wait through the Windows synchronization path and create a guest file.
 * No CRT, host callbacks or substitute platform services.
 */
#if defined(_WIN64)
#define NX_WINAPI
#define NX_LOGFILE "C:\\autorun-nx2-pe64-thread.log"
#else
#define NX_WINAPI __attribute__((stdcall))
#define NX_LOGFILE "C:\\autorun-nx2-pe32-thread.log"
#endif

typedef unsigned long DWORD;
typedef long LONG;
typedef int BOOL;
typedef void *HANDLE;
typedef __UINTPTR_TYPE__ NX_SIZE;
typedef DWORD (NX_WINAPI *NX_THREAD_START)(void *);
#define NX_WAIT_OBJECT_0 0
#define NX_WAIT_FAILED 0xffffffffu
#define NX_WAIT_TIMEOUT 0x102u
#define NX_TLS_OUT_OF_INDEXES 0xffffffffu

__declspec(dllimport) HANDLE NX_WINAPI CreateFileA(const char *, DWORD, DWORD, void *, DWORD, DWORD, HANDLE);
__declspec(dllimport) BOOL NX_WINAPI WriteFile(HANDLE, const void *, DWORD, DWORD *, void *);
__declspec(dllimport) BOOL NX_WINAPI CloseHandle(HANDLE);
__declspec(dllimport) HANDLE NX_WINAPI CreateThread(void *, NX_SIZE, NX_THREAD_START, void *, DWORD, DWORD *);
__declspec(dllimport) DWORD NX_WINAPI WaitForSingleObject(HANDLE, DWORD);
__declspec(dllimport) BOOL NX_WINAPI GetExitCodeThread(HANDLE, DWORD *);
__declspec(dllimport) DWORD NX_WINAPI TlsAlloc(void);
__declspec(dllimport) BOOL NX_WINAPI TlsFree(DWORD);
__declspec(dllimport) BOOL NX_WINAPI TlsSetValue(DWORD, void *);
__declspec(dllimport) void *NX_WINAPI TlsGetValue(DWORD);
__declspec(dllimport) HANDLE NX_WINAPI CreateMutexA(void *, BOOL, const char *);
__declspec(dllimport) BOOL NX_WINAPI ReleaseMutex(HANDLE);
__declspec(dllimport) HANDLE NX_WINAPI GetProcessHeap(void);
__declspec(dllimport) void *NX_WINAPI HeapAlloc(HANDLE, DWORD, NX_SIZE);
__declspec(dllimport) BOOL NX_WINAPI HeapFree(HANDLE, DWORD, void *);
__declspec(dllimport) DWORD NX_WINAPI GetCurrentThreadId(void);
__declspec(dllimport) __attribute__((noreturn)) void NX_WINAPI ExitProcess(DWORD);

struct nx_worker
{
    DWORD index;
    DWORD thread_id;
    DWORD return_code;
};
static HANDLE report_file, report_mutex;
static DWORD tls_index;
static const char path[] = NX_LOGFILE;
static const char *volatile relocated_path = path; /* PE64 DIR64 relocation */

static unsigned int emit_text(char *out, unsigned int len, const char *text)
{
    while (*text) out[len++] = *text++;
    return len;
}

static unsigned int emit_number(char *out, unsigned int len, DWORD n)
{
    char digits[11];
    unsigned int i = 0;
    do { digits[i++] = (char)('0' + n % 10); n /= 10; } while (n);
    while (i) out[len++] = digits[--i];
    return len;
}

static BOOL write_status(const char *label, DWORD number, DWORD value)
{
    char line[160];
    DWORD written = 0;
    unsigned int length;
    BOOL success;

    if (WaitForSingleObject(report_mutex, 15000) != NX_WAIT_OBJECT_0) return 0;
    length = emit_text(line, 0, label);
    line[length++] = ' ';
    length = emit_number(line, length, number);
    line[length++] = ' ';
    length = emit_number(line, length, value);
    line[length++] = '\r';
    line[length++] = '\n';
    success = WriteFile(report_file, line, length, &written, 0) && written == length;
    if (!ReleaseMutex(report_mutex)) return 0;
    return success;
}

static DWORD NX_WINAPI worker_main(void *param)
{
    struct nx_worker *worker = param;
    HANDLE heap = GetProcessHeap();
    DWORD *memory;
    DWORD token = 0x1400u + worker->index;

    worker->thread_id = GetCurrentThreadId();
    if (!heap || !(memory = HeapAlloc(heap, 0, sizeof(*memory)))) return 31;
    *memory = token;
    if (!TlsSetValue(tls_index, memory) || TlsGetValue(tls_index) != memory) return 32;
    if (*(DWORD *)TlsGetValue(tls_index) != token) return 33;
    if (!write_status("guest_worker_tls", worker->index, *memory)) return 34;
    if (!TlsSetValue(tls_index, 0)) return 35;
    if (TlsGetValue(tls_index)) return 36;
    if (!HeapFree(heap, 0, memory)) return 37;
    return worker->index + 10;
}

void Nx2Main(void)
{
    enum { WORKERS = 4 };
    struct nx_worker workers[WORKERS];
    HANDLE handles[WORKERS];
    unsigned int i;

    report_file = CreateFileA(relocated_path, 0x40000000u, 0, 0, 2, 0x80, 0);
    if (report_file == (HANDLE)-1) ExitProcess(1);
    if (!(report_mutex = CreateMutexA(0, 0, 0))) ExitProcess(2);
    if ((tls_index = TlsAlloc()) == NX_TLS_OUT_OF_INDEXES) ExitProcess(3);
    /* A parent-thread TLS value must remain untouched by worker threads. */
    if (!TlsSetValue(tls_index, (void *)(__UINTPTR_TYPE__)0x45678u)) ExitProcess(4);
    if (!write_status("guest_main_thread", GetCurrentThreadId(), tls_index)) ExitProcess(5);

    for (i = 0; i < WORKERS; ++i)
    {
        workers[i].index = i;
        workers[i].thread_id = 0;
        workers[i].return_code = 0;
        handles[i] = CreateThread(0, 0, worker_main, &workers[i], 0, 0);
        if (!handles[i]) ExitProcess(10 + i);
    }
    for (i = 0; i < WORKERS; ++i)
    {
        if (WaitForSingleObject(handles[i], 15000) != NX_WAIT_OBJECT_0) ExitProcess(20 + i);
        if (!GetExitCodeThread(handles[i], &workers[i].return_code)) ExitProcess(25 + i);
        if (workers[i].return_code != i + 10 || !workers[i].thread_id) ExitProcess(30 + i);
        if (!write_status("guest_joined_worker", workers[i].thread_id, workers[i].return_code)) ExitProcess(40 + i);
        if (!CloseHandle(handles[i])) ExitProcess(50 + i);
    }
    if (TlsGetValue(tls_index) != (void *)(__UINTPTR_TYPE__)0x45678u) ExitProcess(60);
    if (!write_status("guest_workers_complete", WORKERS, 0)) ExitProcess(61);
    if (!TlsFree(tls_index) || !CloseHandle(report_mutex)) ExitProcess(62);
    if (!CloseHandle(report_file)) ExitProcess(63);
    ExitProcess(0);
}
