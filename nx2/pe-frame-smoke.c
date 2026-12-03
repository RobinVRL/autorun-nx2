/* SPDX-License-Identifier: MIT
 * Genuine Windows GDI/window/input smoke for NX2, compiled as PE32 and PE32+.
 * This executable imports the real Wine kernel32/user32/gdi32 interfaces.
 * Its progress log confirms Windows API execution and changing draw calls;
 * an actual display recording is still required to confirm presented pixels.
 * No CRT, substitute renderer, or platform-specific fake service is used.
 */
#if defined(_WIN64)
#define NX_WINAPI
#define NX_LOGFILE "C:\\autorun-nx2-pe64-frame.log"
#else
#define NX_WINAPI __attribute__((stdcall))
#define NX_LOGFILE "C:\\autorun-nx2-pe32-frame.log"
#endif

typedef unsigned char BYTE;
typedef unsigned short WORD, ATOM;
typedef unsigned long DWORD, UINT, COLORREF;
typedef long LONG;
typedef short SHORT;
typedef int BOOL;
typedef void *HANDLE, *HMODULE, *HINSTANCE, *HWND, *HBRUSH, *HDC;
typedef __INTPTR_TYPE__ LONG_PTR, LPARAM, LRESULT;
typedef __UINTPTR_TYPE__ WPARAM;
typedef const char *LPCSTR;

typedef struct { LONG x, y; } NX_POINT;
typedef struct { LONG left, top, right, bottom; } NX_RECT;
typedef struct
{
    HWND hwnd;
    UINT message;
    WPARAM wParam;
    LPARAM lParam;
    DWORD time;
    NX_POINT point;
    DWORD private_data;
} NX_MSG;
typedef LRESULT (NX_WINAPI *NX_WNDPROC)(HWND, UINT, WPARAM, LPARAM);
typedef struct
{
    UINT style;
    NX_WNDPROC procedure;
    int class_extra, window_extra;
    HINSTANCE instance;
    HANDLE icon, cursor;
    HBRUSH background;
    LPCSTR menu_name, class_name;
} NX_WNDCLASS;

typedef struct
{
    WORD buttons;
    BYTE left_trigger, right_trigger;
    SHORT thumb_lx, thumb_ly, thumb_rx, thumb_ry;
} NX_GAMEPAD;
typedef struct { DWORD packet; NX_GAMEPAD gamepad; } NX_INPUT_STATE;
typedef DWORD (NX_WINAPI *NX_XINPUT_STATE)(DWORD, NX_INPUT_STATE *);

__declspec(dllimport) HANDLE NX_WINAPI CreateFileA(LPCSTR, DWORD, DWORD, void *, DWORD, DWORD, HANDLE);
__declspec(dllimport) BOOL NX_WINAPI WriteFile(HANDLE, const void *, DWORD, DWORD *, void *);
__declspec(dllimport) BOOL NX_WINAPI CloseHandle(HANDLE);
__declspec(dllimport) void NX_WINAPI Sleep(DWORD);
__declspec(dllimport) DWORD NX_WINAPI GetTickCount(void);
__declspec(dllimport) HMODULE NX_WINAPI GetModuleHandleA(LPCSTR);
__declspec(dllimport) HMODULE NX_WINAPI LoadLibraryA(LPCSTR);
__declspec(dllimport) void *NX_WINAPI GetProcAddress(HMODULE, LPCSTR);
__declspec(dllimport) __attribute__((noreturn)) void NX_WINAPI ExitProcess(DWORD);

__declspec(dllimport) ATOM NX_WINAPI RegisterClassA(const NX_WNDCLASS *);
__declspec(dllimport) HWND NX_WINAPI CreateWindowExA(DWORD, LPCSTR, LPCSTR, DWORD,
                                                     int, int, int, int, HWND, HANDLE, HINSTANCE, void *);
__declspec(dllimport) BOOL NX_WINAPI ShowWindow(HWND, int);
__declspec(dllimport) BOOL NX_WINAPI UpdateWindow(HWND);
__declspec(dllimport) BOOL NX_WINAPI PeekMessageA(NX_MSG *, HWND, UINT, UINT, UINT);
__declspec(dllimport) BOOL NX_WINAPI TranslateMessage(const NX_MSG *);
__declspec(dllimport) LRESULT NX_WINAPI DispatchMessageA(const NX_MSG *);
__declspec(dllimport) LRESULT NX_WINAPI DefWindowProcA(HWND, UINT, WPARAM, LPARAM);
__declspec(dllimport) BOOL NX_WINAPI DestroyWindow(HWND);
__declspec(dllimport) HDC NX_WINAPI GetDC(HWND);
__declspec(dllimport) int NX_WINAPI ReleaseDC(HWND, HDC);
__declspec(dllimport) SHORT NX_WINAPI GetAsyncKeyState(int);
__declspec(dllimport) HBRUSH NX_WINAPI CreateSolidBrush(COLORREF);
__declspec(dllimport) int NX_WINAPI FillRect(HDC, const NX_RECT *, HBRUSH);
__declspec(dllimport) BOOL NX_WINAPI DeleteObject(HANDLE);

static const char filename[] = NX_LOGFILE;
/* PE64 low-map loader must relocate a genuine absolute 64-bit pointer. */
static const char *volatile relocated_filename = filename;
static HANDLE report;
static volatile int stopped;
static volatile int io_error;

static unsigned int append_text(char *dst, unsigned int at, const char *text)
{
    while (*text) dst[at++] = *text++;
    return at;
}

static unsigned int append_uint(char *dst, unsigned int at, DWORD number)
{
    char reversed[12];
    unsigned int count = 0;
    do { reversed[count++] = '0' + number % 10; number /= 10; } while (number);
    while (count) dst[at++] = reversed[--count];
    return at;
}

static void report_event(const char *event, DWORD first, DWORD second)
{
    char line[160];
    DWORD written;
    unsigned int size = append_text(line, 0, event);
    line[size++] = ' ';
    size = append_uint(line, size, first);
    line[size++] = ' ';
    size = append_uint(line, size, second);
    line[size++] = '\r';
    line[size++] = '\n';
    if (report != (HANDLE)-1 && (!WriteFile(report, line, size, &written, 0) || written != size))
    {
        io_error = 1;
        stopped = 1;
    }
}

static LRESULT NX_WINAPI window_proc(HWND hwnd, UINT message, WPARAM wparam, LPARAM lparam)
{
    if (message == 0x0010 || message == 0x0002) stopped = 1; /* WM_CLOSE/WM_DESTROY */
    if (message == 0x0100 && wparam == 0x1b) stopped = 1; /* Escape */
    return DefWindowProcA(hwnd, message, wparam, lparam);
}

void Nx2Main(void)
{
    NX_WNDCLASS cls = {0};
    NX_MSG msg = {0};
    NX_XINPUT_STATE xinput = 0;
    HINSTANCE instance = GetModuleHandleA(0);
    HMODULE xinput_module = LoadLibraryA("xinput1_3.dll");
    HWND window;
    DWORD frames = 0, changed_frames = 0, input_changes = 0, previous_buttons = 0;
    DWORD previous_keyboard = 0, previous_axis = 0, start, elapsed, last_color = ~0ul;
    int previous_connection = -1;
    static const char class_name[] = "NX2RealWin32FrameProbe";

    report = CreateFileA(relocated_filename, 0x40000000ul, 0, 0, 2, 0x80, 0);
    if (report == (HANDLE)-1) ExitProcess(13);
    report_event("start", sizeof(void *) * 8, 0);
    if (xinput_module) xinput = (NX_XINPUT_STATE)GetProcAddress(xinput_module, "XInputGetState");
    report_event("xinput_export", xinput != 0, 0);

    cls.procedure = window_proc;
    cls.instance = instance;
    cls.class_name = class_name;
    if (!RegisterClassA(&cls)) ExitProcess(11);
    window = CreateWindowExA(0, class_name, "Autorun NX2 Windows frame/input test",
                             0x00cf0000ul, 50, 50, 640, 400, 0, 0, instance, 0);
    if (!window) ExitProcess(12);
    ShowWindow(window, 5);
    UpdateWindow(window);
    report_event("window_created", 640, 400);
    start = GetTickCount();
    while (!stopped && (elapsed = GetTickCount() - start) < 30000)
    {
        HDC dc;
        HBRUSH brush;
        NX_RECT whole = {0, 0, 640, 400};
        NX_RECT moving;
        NX_INPUT_STATE state = {0};
        DWORD buttons = 0, keyboard = 0, axis = 0, color;
        int connected = 0;

        while (PeekMessageA(&msg, 0, 0, 0, 1))
        {
            TranslateMessage(&msg);
            DispatchMessageA(&msg);
        }
        if (stopped) break;
        connected = xinput && xinput(0, &state) == 0;
        if (connected) buttons = state.gamepad.buttons;
        if (connected && state.gamepad.thumb_lx > 16000) axis |= 1;
        if (connected && state.gamepad.thumb_lx < -16000) axis |= 2;
        if (connected && state.gamepad.thumb_ly > 16000) axis |= 4;
        if (connected && state.gamepad.thumb_ly < -16000) axis |= 8;
        if (connected != previous_connection)
        {
            report_event("xinput_connected", connected, frames);
            previous_connection = connected;
        }
        if (GetAsyncKeyState(0x25) & 0x8000) keyboard |= 1;
        if (GetAsyncKeyState(0x27) & 0x8000) keyboard |= 2;
        if (buttons != previous_buttons || keyboard != previous_keyboard || axis != previous_axis)
        {
            input_changes++;
            report_event("input_buttons_keyboard", buttons, keyboard);
            report_event("input_axis_flags", axis, frames);
            previous_buttons = buttons;
            previous_keyboard = keyboard;
            previous_axis = axis;
        }
        color = ((frames * 3u) & 255u) | (((frames * 5u) & 255u) << 8) |
                (((frames * 7u) & 255u) << 16);
        dc = GetDC(window);
        if (!dc) ExitProcess(14);
        brush = CreateSolidBrush(color);
        if (!brush || !FillRect(dc, &whole, brush)) ExitProcess(15);
        DeleteObject(brush);
        moving.left = 20 + (LONG)(frames * 5u % 500u);
        moving.top = 150;
        moving.right = moving.left + 80;
        moving.bottom = 235;
        brush = CreateSolidBrush(0x00fffffful ^ color);
        if (!brush || !FillRect(dc, &moving, brush)) ExitProcess(16);
        DeleteObject(brush);
        /* Wine's NtGdiFlush is currently a success-returning stub, so an
         * explicit GdiFlush call would prove nothing about presentation.
         * Release the genuine window DC and require visible changing pixels
         * as separate evidence from the actual Switch frame output. */
        ReleaseDC(window, dc);
        if (color != last_color) changed_frames++;
        last_color = color;
        frames++;
        if (!(frames % 30)) report_event("frames_changed", frames, changed_frames);
        Sleep(33);
    }
    report_event("completed_frames_input_changes", frames, input_changes);
    DestroyWindow(window);
    if (!CloseHandle(report)) ExitProcess(17);
    if (io_error) ExitProcess(19);
    ExitProcess(frames > 30 && changed_frames > 30 ? 0 : 18);
}
