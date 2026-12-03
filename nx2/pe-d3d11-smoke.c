/* SPDX-License-Identifier: MIT
 * Genuine Windows Direct3D 11 guest test (PE32 and PE32+). The title creates
 * its own Win32 window, D3D11 device, DXGI swapchain, render target and
 * changing GPU clear frames; resizes its swapchain in the live loop.
 * All rendering is performed by the guest D3D11/DXGI implementation (DXVK
 * on Wine when enabled). No host graphics substitution or launcher drawing.
 */
#define WIN32_LEAN_AND_MEAN
#define COBJMACROS
#include <windows.h>
#include <initguid.h>
#include <d3d11.h>

#ifdef _WIN64
#define NX_LOG_NAME "C:\\autorun-nx2-pe64-d3d11.log"
#else
#define NX_LOG_NAME "C:\\autorun-nx2-pe32-d3d11.log"
#endif

static const char log_name[] = NX_LOG_NAME;
static const char *volatile relocated_log_name = log_name;
static HANDLE output = INVALID_HANDLE_VALUE;
static volatile BOOL quit_requested;
int _fltused = 0;

static unsigned int write_text(char *line, unsigned int n, const char *text)
{
    while (*text) line[n++] = *text++;
    return n;
}

static unsigned int write_decimal(char *line, unsigned int n, DWORD number)
{
    char reverse[12];
    unsigned int i = 0;
    do { reverse[i++] = '0' + (char)(number % 10); number /= 10; } while (number);
    while (i) line[n++] = reverse[--i];
    return n;
}

static void report(const char *message, DWORD first, DWORD second)
{
    char line[180];
    DWORD written = 0;
    unsigned int size = write_text(line, 0, message);
    line[size++] = ' ';
    size = write_decimal(line, size, first);
    line[size++] = ' ';
    size = write_decimal(line, size, second);
    line[size++] = '\r';
    line[size++] = '\n';
    if (output != INVALID_HANDLE_VALUE && (!WriteFile(output, line, size, &written, NULL) || written != size))
        ExitProcess(81);
}

static void report_hresult(const char *message, HRESULT hr)
{
    static const char digits[] = "0123456789abcdef";
    char line[192];
    unsigned int size = write_text(line, 0, message);
    DWORD written = 0;
    DWORD bits = (DWORD)hr;

    size = write_text(line, size, " hr=0x");
    for (int shift = 28; shift >= 0; shift -= 4) line[size++] = digits[(bits >> shift) & 15u];
    line[size++] = '\r';
    line[size++] = '\n';
    if (output != INVALID_HANDLE_VALUE && (!WriteFile(output, line, size, &written, NULL) || written != size))
        ExitProcess(81);
}

__declspec(noreturn) static void fail(const char *what, HRESULT hr)
{
    report_hresult(what, hr);
    ExitProcess(40);
}

static LRESULT CALLBACK window_proc(HWND hwnd, UINT message, WPARAM wparam, LPARAM lparam)
{
    if (message == WM_CLOSE || message == WM_DESTROY || (message == WM_KEYDOWN && wparam == VK_ESCAPE))
        quit_requested = TRUE;
    return DefWindowProcA(hwnd, message, wparam, lparam);
}

static ID3D11RenderTargetView *make_render_target(ID3D11Device *device, IDXGISwapChain *swap)
{
    ID3D11Texture2D *backbuffer = NULL;
    ID3D11RenderTargetView *view = NULL;
    HRESULT result;

    if (FAILED(result = IDXGISwapChain_GetBuffer(swap, 0, &IID_ID3D11Texture2D, (void **)&backbuffer)) || !backbuffer)
        fail("dxgi_backbuffer", result);
    result = ID3D11Device_CreateRenderTargetView(device, (ID3D11Resource *)backbuffer, NULL, &view);
    ID3D11Texture2D_Release(backbuffer);
    if (FAILED(result) || !view) fail("d3d11_render_target", result);
    return view;
}

/* DXGI requires all direct and indirect references to the old back buffer to
 * be released before ResizeBuffers. Unbind first, discard context state and
 * commands referring to the old RTV, then release it before changing buffers.
 * Wine's d3d11_swapchain_ResizeBuffers validates back-buffer reference counts
 * explicitly; DXVK also needs the immediate context unbound. */
static ID3D11RenderTargetView *resize_render_target(ID3D11Device *device,
        ID3D11DeviceContext *context, IDXGISwapChain *swap, ID3D11RenderTargetView *view,
        UINT width, UINT height)
{
    HRESULT result;

    ID3D11DeviceContext_OMSetRenderTargets(context, 0, NULL, NULL);
    ID3D11DeviceContext_ClearState(context);
    ID3D11DeviceContext_Flush(context);
    ID3D11RenderTargetView_Release(view);
    result = IDXGISwapChain_ResizeBuffers(swap, 2, width, height, DXGI_FORMAT_UNKNOWN, 0);
    if (FAILED(result)) fail("dxgi_resize_buffers", result);
    if (result != S_OK) fail("dxgi_resize_status", result);
    return make_render_target(device, swap);
}

/* Positive DXGI status results are not failures, but they are not proof that
 * any changing image was displayed. In particular, Wine's DXGI swapchain
 * returns DXGI_STATUS_OCCLUDED when IsIconic(window) is true. */
static BOOL present_frame(IDXGISwapChain *swap, ID3D11Device *device, DWORD frame)
{
    HRESULT result = IDXGISwapChain_Present(swap, 1, 0);

    if (result == S_OK) return TRUE;
    if (result == DXGI_STATUS_OCCLUDED)
    {
        if (!(frame % 30)) report_hresult("dxgi_present_occluded", result);
        return FALSE;
    }
    if (result == DXGI_ERROR_DEVICE_REMOVED || result == DXGI_ERROR_DEVICE_RESET)
        report_hresult("d3d11_device_removed_reason", ID3D11Device_GetDeviceRemovedReason(device));
    fail("dxgi_present", result);
}

void Nx2Main(void)
{
    HINSTANCE program = GetModuleHandleA(NULL);
    WNDCLASSA cls = {0};
    HWND window;
    MSG msg;
    DXGI_SWAP_CHAIN_DESC desc = {0};
    ID3D11Device *device = NULL;
    ID3D11DeviceContext *context = NULL;
    IDXGISwapChain *swap = NULL;
    ID3D11RenderTargetView *view;
    D3D_FEATURE_LEVEL feature;
    HRESULT result;
    DWORD frames = 0, presented = 0, resized = 0;

    output = CreateFileA(relocated_log_name, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS,
                         FILE_ATTRIBUTE_NORMAL, NULL);
    if (output == INVALID_HANDLE_VALUE) ExitProcess(20);
    report("start_pointer_bits", sizeof(void *) * 8, 0);
    cls.lpfnWndProc = window_proc;
    cls.hInstance = program;
    cls.lpszClassName = "NX2GuestD3D11Frame";
    if (!RegisterClassA(&cls)) fail("win32_register_class", E_FAIL);
    window = CreateWindowExA(0, cls.lpszClassName, "Autorun NX2 Windows D3D11 guest",
                             WS_OVERLAPPEDWINDOW, 40, 40, 640, 400,
                             NULL, NULL, program, NULL);
    if (!window) fail("win32_create_window", E_FAIL);
    ShowWindow(window, SW_SHOW);
    UpdateWindow(window);
    report("win32_window_created", 640, 400);

    desc.BufferDesc.Width = 640;
    desc.BufferDesc.Height = 400;
    desc.BufferDesc.RefreshRate.Numerator = 60;
    desc.BufferDesc.RefreshRate.Denominator = 1;
    desc.BufferDesc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    desc.SampleDesc.Count = 1;
    desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
    desc.BufferCount = 2;
    desc.OutputWindow = window;
    desc.Windowed = TRUE;
    desc.SwapEffect = DXGI_SWAP_EFFECT_DISCARD;

    result = D3D11CreateDeviceAndSwapChain(NULL, D3D_DRIVER_TYPE_HARDWARE, NULL, 0,
                                          NULL, 0, D3D11_SDK_VERSION, &desc,
                                          &swap, &device, &feature, &context);
    if (result != S_OK || !swap || !device || !context) fail("d3d11_device_swapchain", result);
    report("d3d11_device_feature_level", (DWORD)feature, 0);
    view = make_render_target(device, swap);

    while (frames < 240 && !quit_requested)
    {
        float color[4];
        while (PeekMessageA(&msg, NULL, 0, 0, PM_REMOVE))
        {
            TranslateMessage(&msg);
            DispatchMessageA(&msg);
        }
        if (quit_requested) break;
        if (frames == 120)
        {
            RECT client;
            if (!SetWindowPos(window, NULL, 0, 0, 720, 480, SWP_NOMOVE | SWP_NOZORDER))
                fail("win32_resize_window", HRESULT_FROM_WIN32(GetLastError()));
            if (!GetClientRect(window, &client))
                fail("win32_resize_client", HRESULT_FROM_WIN32(GetLastError()));
            if (client.right <= client.left || client.bottom <= client.top)
                fail("win32_resize_empty_client", E_FAIL);
            view = resize_render_target(device, context, swap, view,
                                        (UINT)(client.right - client.left),
                                        (UINT)(client.bottom - client.top));
            resized++;
            report("dxgi_swapchain_resized", (DWORD)(client.right - client.left),
                   (DWORD)(client.bottom - client.top));
        }
        color[0] = (float)(frames % 103u) / 102.0f;
        color[1] = (float)((frames * 3u) % 107u) / 106.0f;
        color[2] = (float)((frames * 7u) % 109u) / 108.0f;
        color[3] = 1.0f;
        ID3D11DeviceContext_OMSetRenderTargets(context, 1, &view, NULL);
        ID3D11DeviceContext_ClearRenderTargetView(context, view, color);
        if (present_frame(swap, device, frames)) presented++;
        frames++;
        if (!(frames % 30)) report("d3d11_presented_frames", presented, frames);
        Sleep(16);
    }
    report("completed_frames_resizes", presented, resized);
    ID3D11DeviceContext_OMSetRenderTargets(context, 0, NULL, NULL);
    ID3D11DeviceContext_ClearState(context);
    ID3D11DeviceContext_Flush(context);
    ID3D11RenderTargetView_Release(view);
    IDXGISwapChain_Release(swap);
    ID3D11DeviceContext_Release(context);
    ID3D11Device_Release(device);
    DestroyWindow(window);
    if (!CloseHandle(output)) ExitProcess(82);
    ExitProcess(presented >= 60 && resized >= 1 ? 0 : 41);
}
