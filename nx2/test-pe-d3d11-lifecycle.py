#!/usr/bin/env python3
"""Compile and execute the production D3D11 resize/present functions with COM mocks.

This checks HRESULT and back-buffer reference ordering. A host COM mock cannot
establish that the Nintendo Switch 2 GPU, DXVK, or Wine rendered pixels.
"""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parent
source = (root / "pe-d3d11-smoke.c").read_text()


def function(signature):
    start = source.index(signature)
    brace = source.index("{", start)
    depth = 0
    for pos in range(brace, len(source)):
        depth += (source[pos] == "{") - (source[pos] == "}")
        if not depth:
            return source[start:pos + 1] + "\n"
    raise ValueError("Unterminated production function: " + signature)


functions = "\n".join(function(signature) for signature in (
    "static ID3D11RenderTargetView *make_render_target(",
    "static ID3D11RenderTargetView *resize_render_target(",
    "static BOOL present_frame(",
))

head = r'''
#include <assert.h>
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdarg.h>
#include <string.h>
typedef int32_t HRESULT;
typedef unsigned int UINT;
typedef uint32_t DWORD;
typedef int BOOL;
#define TRUE 1
#define FALSE 0
#define S_OK ((HRESULT)0)
#define E_FAIL ((HRESULT)0x80004005u)
#define DXGI_ERROR_INVALID_CALL ((HRESULT)0x887a0001u)
#define DXGI_ERROR_DEVICE_REMOVED ((HRESULT)0x887a0005u)
#define DXGI_ERROR_DEVICE_RESET ((HRESULT)0x887a0007u)
#define DXGI_STATUS_OCCLUDED ((HRESULT)0x087a0001u)
#define DXGI_FORMAT_UNKNOWN 0
#define FAILED(hr) ((HRESULT)(hr) < 0)
typedef struct ID3D11Device { int dummy; } ID3D11Device;
typedef struct ID3D11DeviceContext { int dummy; } ID3D11DeviceContext;
typedef struct IDXGISwapChain { int dummy; } IDXGISwapChain;
typedef struct ID3D11RenderTargetView { int refs; } ID3D11RenderTargetView;
typedef struct ID3D11Texture2D { int refs; } ID3D11Texture2D;
typedef ID3D11Texture2D ID3D11Resource;
static const int IID_ID3D11Texture2D = 5;
static ID3D11Device dev_storage;
static ID3D11DeviceContext ctx_storage;
static IDXGISwapChain swap_storage;
static ID3D11RenderTargetView view_storage;
static ID3D11Texture2D texture_storage;
static ID3D11Device *device = &dev_storage;
static ID3D11DeviceContext *context = &ctx_storage;
static IDXGISwapChain *swap = &swap_storage;
static int bound, textures_live, flushes, state_clears, unbinds, releases;
static int creates, get_buffers, resize_attempts, resized, presents, occluded;
static int event_count;
static char events[100][48];
static HRESULT present_code = S_OK;
static HRESULT resized_code = S_OK;
static HRESULT removed_code = E_FAIL;
static int made_null_view, made_null_buffer;
static void record_event(const char *name)
{
    assert(event_count < 100);
    snprintf(events[event_count++], sizeof(events[0]), "%s", name);
}
static void expect_event(int index, const char *name)
{
    assert(index < event_count && !strcmp(events[index], name));
}
static HRESULT mocked_getbuffer(IDXGISwapChain *sw, UINT index, const void *iid, void **out)
{
    assert(sw == swap && !index && iid == &IID_ID3D11Texture2D);
    record_event("getbuffer");
    ++get_buffers;
    if (made_null_buffer) { *out = NULL; return S_OK; }
    ++textures_live;
    texture_storage.refs = 1;
    *out = &texture_storage;
    return S_OK;
}
static HRESULT mocked_create_view(ID3D11Device *d, ID3D11Resource *texture, void *desc,
                                  ID3D11RenderTargetView **out)
{
    assert(d == device && texture == (ID3D11Resource *)&texture_storage && !desc);
    record_event("create_view");
    ++creates;
    if (made_null_view) { *out = NULL; return S_OK; }
    ++textures_live;
    view_storage.refs = 1;
    *out = &view_storage;
    return S_OK;
}
static unsigned int mocked_texture_release(ID3D11Texture2D *texture)
{
    assert(texture == &texture_storage && textures_live > 0);
    record_event("release_texture");
    --textures_live;
    return 0;
}
static void mocked_om(ID3D11DeviceContext *c, UINT count, ID3D11RenderTargetView *const *views, void *dsv)
{
    assert(c == context && !dsv);
    if (!count)
    {
        assert(!views);
        record_event("unbind");
        ++unbinds;
        bound = 0;
    }
    else
    {
        assert(count == 1 && views && *views == &view_storage);
        record_event("bind");
        bound = 1;
    }
}
static void mocked_clear(ID3D11DeviceContext *c)
{
    assert(c == context && !bound);
    record_event("clearstate");
    ++state_clears;
}
static void mocked_flush(ID3D11DeviceContext *c)
{
    assert(c == context);
    record_event("flush");
    ++flushes;
}
static unsigned int mocked_view_release(ID3D11RenderTargetView *view)
{
    assert(view == &view_storage && view->refs == 1 && !bound && textures_live > 0);
    record_event("release_view");
    ++releases;
    --textures_live;
    view->refs = 0;
    return 0;
}
static HRESULT mocked_resize(IDXGISwapChain *sw, UINT buffers, UINT width,
                             UINT height, UINT format, UINT flags)
{
    assert(sw == swap && buffers == 2 && format == DXGI_FORMAT_UNKNOWN && !flags);
    assert(width == 640 && height == 400);
    assert(!bound && !textures_live);
    record_event("resize");
    ++resize_attempts;
    if (resized_code == S_OK) ++resized;
    return resized_code;
}
static HRESULT mocked_present(IDXGISwapChain *sw, UINT sync, UINT flags)
{
    assert(sw == swap && sync == 1 && !flags);
    record_event("present");
    ++presents;
    if (present_code == DXGI_STATUS_OCCLUDED) ++occluded;
    return present_code;
}
static HRESULT mocked_removed(ID3D11Device *d)
{
    assert(d == device);
    record_event("removed_reason");
    return removed_code;
}
#define IDXGISwapChain_GetBuffer mocked_getbuffer
#define ID3D11Device_CreateRenderTargetView mocked_create_view
#define ID3D11Texture2D_Release mocked_texture_release
#define ID3D11DeviceContext_OMSetRenderTargets mocked_om
#define ID3D11DeviceContext_ClearState mocked_clear
#define ID3D11DeviceContext_Flush mocked_flush
#define ID3D11RenderTargetView_Release mocked_view_release
#define IDXGISwapChain_ResizeBuffers mocked_resize
#define IDXGISwapChain_Present mocked_present
#define ID3D11Device_GetDeviceRemovedReason mocked_removed
static int failures, reports;
static const char *last_fail, *last_report;
static HRESULT last_hr;
static void report_hresult(const char *label, HRESULT hr)
{
    ++reports;
    last_report = label;
    last_hr = hr;
}
/* The test isolates fail() through setjmp, so unexpected HRESULT cases remain
 * executable instead of terminating the host process. */
#include <setjmp.h>
static jmp_buf failure_jmp;
__declspec(noreturn) static void fail(const char *label, HRESULT hr)
{
    last_fail = label;
    last_hr = hr;
    ++failures;
    longjmp(failure_jmp, 1);
}
'''

checks = r'''
int main(void)
{
    ID3D11RenderTargetView *view;
    view = make_render_target(device, swap);
    assert(view == &view_storage && textures_live == 1);
    assert(creates == 1 && get_buffers == 1);
    mocked_om(context, 1, &view, NULL);
    event_count = 0;
    view = resize_render_target(device, context, swap, view, 640, 400);
    assert(view == &view_storage && resized == 1 && textures_live == 1);
    assert(resize_attempts == 1 && creates == 2 && get_buffers == 2);
    assert(unbinds == 1 && state_clears == 1 && flushes == 1 && releases == 1);
    assert(event_count == 8);
    expect_event(0, "unbind");
    expect_event(1, "clearstate");
    expect_event(2, "flush");
    expect_event(3, "release_view");
    expect_event(4, "resize");
    expect_event(5, "getbuffer");
    expect_event(6, "create_view");
    expect_event(7, "release_texture");

    present_code = S_OK;
    assert(present_frame(swap, device, 0) == TRUE);
    present_code = DXGI_STATUS_OCCLUDED;
    assert(present_frame(swap, device, 30) == FALSE);
    assert(occluded == 1 && reports == 1 && !strcmp(last_report, "dxgi_present_occluded"));
    present_code = DXGI_ERROR_DEVICE_REMOVED;
    assert(setjmp(failure_jmp) == 0 ? (present_frame(swap, device, 60), 0) : 1);
    assert(failures == 1 && !strcmp(last_fail, "dxgi_present"));
    assert(last_hr == DXGI_ERROR_DEVICE_REMOVED);
    assert(presents == 3);
    assert(reports == 2 && !strcmp(last_report, "d3d11_device_removed_reason"));

    /* A failed ResizeBuffers must stop before obtaining a new backbuffer. */
    resized_code = DXGI_ERROR_INVALID_CALL;
    view_storage.refs = 1;
    bound = 1;
    const int old_gets = get_buffers;
    assert(setjmp(failure_jmp) == 0 ? (resize_render_target(device, context, swap, view, 640, 400), 0) : 1);
    assert(failures == 2 && !strcmp(last_fail, "dxgi_resize_buffers"));
    assert(get_buffers == old_gets);
    assert(!textures_live);

    /* Success with a null COM result is a broken contract, not a valid RTV. */
    resized_code = S_OK;
    made_null_view = 1;
    assert(setjmp(failure_jmp) == 0 ? (make_render_target(device, swap), 0) : 1);
    assert(failures == 3 && !strcmp(last_fail, "d3d11_render_target"));
    assert(!textures_live);
    puts("D3D11 production COM lifecycle: resize ordering, HRESULT, occlusion, device loss PASS");
    return 0;
}
'''

compiler = os.environ.get("CC") or shutil.which("clang") or shutil.which("gcc")
if not compiler:
    raise SystemExit("No host C compiler found")
with tempfile.TemporaryDirectory(prefix="nx2-d3d11-test-") as directory:
    target = Path(directory)
    c_file = target / "d3d11_lifecycle.c"
    exe_file = target / ("d3d11_lifecycle.exe" if os.name == "nt" else "d3d11_lifecycle")
    c_file.write_text(head + functions + checks)
    subprocess.run([compiler, "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
                    "-Wno-unused-function", "-Wno-unused-variable", str(c_file), "-o", str(exe_file)], check=True)
    subprocess.run([str(exe_file)], check=True)
