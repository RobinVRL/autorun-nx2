/* Minimal AMD64 executable: no CRT, USER32, graphics, or Unity imports. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>

static HANDLE log_file = INVALID_HANDLE_VALUE;
static unsigned failures;
static volatile unsigned seed = 17;
typedef unsigned (*guest_fn)(unsigned);

static void line(const char *s)
{
    DWORD n = 0, written;
    while (s[n]) ++n;
    HANDLE out = GetStdHandle(STD_OUTPUT_HANDLE);
    if (out && out != INVALID_HANDLE_VALUE) WriteFile(out, s, n, &written, NULL);
    if (log_file != INVALID_HANDLE_VALUE) {
        WriteFile(log_file, s, n, &written, NULL);
        FlushFileBuffers(log_file);
    }
}
static void check(int ok, const char *pass, const char *fail)
{
    if (!ok) ++failures;
    line(ok ? pass : fail);
}
__attribute__((noinline)) static unsigned arithmetic(unsigned x)
{
    return (x * 3u + 7u) ^ 0x55u;
}
static guest_fn volatile target = arithmetic;

void mainCRTStartup(void)
{
    /* First observable checkpoint is a real imported native API call. */
    log_file = CreateFileA("C:\\games\\NX2FEXProbe\\NX2FEXProbe.log", GENERIC_WRITE,
                           FILE_SHARE_READ, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    line("[BEGIN] NX2 FEX probe v1: AMD64 entry reached\r\n");
    unsigned x = seed;
    check(target(x) == 111u, "[PASS] indirect guest call and return\r\n",
          "[FAIL] indirect guest call and return\r\n");
    line("[BEGIN] repeated guest calls\r\n");
    unsigned sum = 0;
    for (unsigned i = 0; i < 1024; ++i) sum += target(x);
    check(sum == 111u * 1024u, "[PASS] repeated guest calls\r\n", "[FAIL] repeated guest calls\r\n");
    line("[BEGIN] native API round trip\r\n");
    DWORD pid = GetCurrentProcessId();
    DWORD tid = GetCurrentThreadId();
    check(pid != 0 && tid != 0 && GetCurrentThreadId() == tid,
          "[PASS] native API round trip\r\n", "[FAIL] native API round trip\r\n");
    line("[BEGIN] RW allocation\r\n");
    void *mem = VirtualAlloc(NULL, 65536, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE);
    check(mem != NULL, "[PASS] RW allocation\r\n", "[FAIL] RW allocation\r\n");
    if (mem) {
        /* AMD64: lea eax,[rcx+7]; ret. Windows x64 first argument is ECX. */
        const unsigned char bytes[] = {0x8d, 0x41, 0x07, 0xc3};
        volatile unsigned char *dst = mem;
        for (unsigned i = 0; i < sizeof(bytes); ++i) dst[i] = bytes[i];
        DWORD old = 0;
        line("[BEGIN] RW to RX\r\n");
        BOOL rx = VirtualProtect(mem, 65536, PAGE_EXECUTE_READ, &old);
        check(rx && old == PAGE_READWRITE, "[PASS] RW to RX\r\n", "[FAIL] RW to RX\r\n");
        if (rx) {
            BOOL flushed = FlushInstructionCache(GetCurrentProcess(), mem, sizeof(bytes));
            check(flushed, "[PASS] instruction cache flush\r\n", "[FAIL] instruction cache flush\r\n");
            if (flushed) {
                guest_fn fn = (guest_fn)(uintptr_t)mem;
                line("[BEGIN] dynamically generated guest call\r\n");
                check(fn(x) == x + 7u, "[PASS] dynamically generated guest call\r\n",
                      "[FAIL] dynamically generated guest call\r\n");
                unsigned total = 0;
                for (unsigned i = 0; i < 1024; ++i) total += fn(i);
                check(total == 530944u, "[PASS] repeated generated guest calls\r\n",
                      "[FAIL] repeated generated guest calls\r\n");
            }
        }
        check(VirtualFree(mem, 0, MEM_RELEASE), "[PASS] free guest code\r\n", "[FAIL] free guest code\r\n");
    }
    line(failures ? "[END] FAIL\r\n" : "[END] PASS\r\n");
    if (log_file != INVALID_HANDLE_VALUE) CloseHandle(log_file);
    ExitProcess(failures ? 1u : 0u);
}
