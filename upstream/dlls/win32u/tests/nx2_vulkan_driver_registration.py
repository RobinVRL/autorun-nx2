#!/usr/bin/env python3
"""Exercise the Switch win32u display-driver registration with real C branches."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
driver = (root / "driver.c").read_text()
vulkan = (root / "vulkan.c").read_text()
switch = driver[driver.index("#ifdef __SWITCH__", driver.index("static void load_display_driver(void)")):]
switch = switch[:switch.index("        __wine_set_user_driver( &null_user_driver, WINE_GDI_DRIVER_VERSION );")]
init = vulkan[vulkan.index("static void vulkan_driver_init(void)"):vulkan.index("static void vulkan_driver_load(void)")]

stub = r'''
#include <assert.h>
#include <stdio.h>
typedef unsigned int UINT;
#define __SWITCH__ 1
#define STATUS_NOT_IMPLEMENTED 0xc0000002u
#define WINE_VULKAN_DRIVER_VERSION 7
#define WINE_GDI_DRIVER_VERSION 9
struct vulkan_driver_funcs { int marker; };
static const struct vulkan_driver_funcs native = {42};
static const struct vulkan_driver_funcs fallback = {0};
static const struct vulkan_driver_funcs nulldrv_funcs = {0};
static const struct vulkan_driver_funcs *driver_funcs;
static void *vulkan_handle;
struct gdi_device_manager;
struct window_rects;
struct window_surface;
struct client_surface;
typedef void *HWND, *HCURSOR;
typedef int BOOL, INT;
typedef unsigned int DWORD;
static unsigned int native_calls, stub_calls, desktop_calls;
static UINT wine_nx_drv_VulkanInit(UINT version, void *handle,
                                  const struct vulkan_driver_funcs **result)
{
    assert(version == WINE_VULKAN_DRIVER_VERSION && handle == vulkan_handle);
    *result = &native;
    native_calls++;
    return 0;
}
static UINT unimplemented(UINT version, void *handle,
                          const struct vulkan_driver_funcs **result)
{
    (void)version; (void)handle; (void)result;
    stub_calls++;
    return STATUS_NOT_IMPLEMENTED;
}
struct user_driver_funcs {
    BOOL (*pCreateWindow)(HWND);
    struct client_surface *(*pCreateClientSurface)(HWND, int, BOOL);
    BOOL (*pCreateWindowSurface)(HWND, BOOL, const void *, struct window_surface **);
    void (*pWindowPosChanged)(HWND, HWND, HWND, UINT, const struct window_rects *, struct window_surface *);
    BOOL (*pProcessEvents)(DWORD);
    BOOL (*pSetCursorPos)(INT, INT);
    void (*pSetCursor)(HWND, HCURSOR);
    BOOL (*pShowSoftwareKeyboard)(HWND);
    UINT (*pOpenGLInit)(UINT, const void *, const void **);
    UINT (*pUpdateDisplayDevices)(const struct gdi_device_manager *, void *);
    UINT (*pVulkanInit)(UINT, void *, const struct vulkan_driver_funcs **);
};
static struct user_driver_funcs null_user_driver = {.pVulkanInit = unimplemented};
static struct user_driver_funcs *user_driver = &null_user_driver;
static const struct user_driver_funcs lazy_load_driver = {0};
typedef unsigned int USEROBJECTFLAGS;
typedef void *HWINSTA;
static int is_service_process(void) { return 0; }
static int load_desktop_driver(HWND hwnd) { (void)hwnd; return 0; }
static HWND get_desktop_window(void) { return NULL; }
static HWINSTA NtUserGetProcessWindowStation(void) { return NULL; }
static void __wine_set_user_driver(const struct user_driver_funcs *driver, int version)
{
    assert(driver == &null_user_driver && version == WINE_GDI_DRIVER_VERSION);
    desktop_calls++;
}
static BOOL wine_nx_drv_CreateWindow(HWND hwnd) { (void)hwnd; return 1; }
static struct client_surface *wine_nx_drv_CreateClientSurface(HWND hwnd, int format, BOOL raw)
{ (void)hwnd; (void)format; (void)raw; return NULL; }
static BOOL wine_nx_drv_CreateWindowSurface(HWND hwnd, BOOL layered, const void *rect,
                                            struct window_surface **surface)
{ (void)hwnd; (void)layered; (void)rect; (void)surface; return 1; }
static void wine_nx_drv_WindowPosChanged(HWND hwnd, HWND after, HWND owner, UINT flags,
                                        const struct window_rects *rects, struct window_surface *surface)
{ (void)hwnd; (void)after; (void)owner; (void)flags; (void)rects; (void)surface; }
static BOOL wine_nx_drv_ProcessEvents(DWORD flags) { (void)flags; return 1; }
static BOOL wine_nx_drv_SetCursorPos(INT x, INT y) { (void)x; (void)y; return 1; }
static void wine_nx_drv_SetCursor(HWND hwnd, HCURSOR cursor) { (void)hwnd; (void)cursor; }
static BOOL wine_nx_drv_ShowSoftwareKeyboard(HWND hwnd) { (void)hwnd; return 1; }
static UINT wine_nx_drv_UpdateDisplayDevices(const struct gdi_device_manager *manager, void *param)
{ (void)manager; (void)param; return 1; }
static UINT wine_nx_drv_OpenGLInit(UINT version, const void *funcs, const void **driver)
{ (void)version; (void)funcs; (void)driver; return 1; }
static int wine_nx_display_devices = 1;
#define ERR(...) ((void)0)
'''

# Use the production Switch branch with precisely the system registration call.
registration = switch[switch.index("        {"):]
registration = registration[:registration.rindex("        }") + len("        }")]
registration = "static void register_driver(void)\n{\n" + registration + "\n}\n"
registration = registration.replace("extern BOOL wine_nx_drv_CreateWindow( HWND );", "")
registration = registration.replace("extern struct client_surface *wine_nx_drv_CreateClientSurface( HWND, int, BOOL );", "")
registration = registration.replace("extern BOOL wine_nx_drv_CreateWindowSurface( HWND, BOOL, const RECT *, struct window_surface ** );", "")
registration = registration.replace("extern void wine_nx_drv_WindowPosChanged( HWND, HWND, HWND, UINT,\n                                                      const struct window_rects *, struct window_surface * );", "")
for signature in (
    "extern BOOL wine_nx_drv_ProcessEvents( DWORD );",
    "extern BOOL wine_nx_drv_SetCursorPos( INT, INT );",
    "extern void wine_nx_drv_SetCursor( HWND, HCURSOR );",
    "extern BOOL wine_nx_drv_ShowSoftwareKeyboard( HWND );",
    "extern UINT wine_nx_drv_UpdateDisplayDevices( const struct gdi_device_manager *, void * );",
    "extern UINT wine_nx_drv_OpenGLInit( UINT, const struct opengl_funcs *, const struct opengl_driver_funcs ** );",
    "extern UINT wine_nx_drv_VulkanInit( UINT, void *, const struct vulkan_driver_funcs ** );",
    "extern int wine_nx_display_devices __attribute__((weak));",
):
    registration = registration.replace(signature, "")
registration = registration.replace("#if defined(WINE_NX_MESA_SWITCH) || defined(WINE_NX_OUNCEVK)",
                                    "#if defined(WINE_NX_MESA_SWITCH) || defined(WINE_NX_OUNCEVK)")
registration = registration.replace("if (!&wine_nx_display_devices || wine_nx_display_devices)",
                                    "if (wine_nx_display_devices)")
init = init.replace("static void vulkan_driver_init(void)", "static void vulkan_driver_init(void)")
fixture = stub + registration + "\n" + init + r'''
int main(void)
{
    assert(user_driver->pVulkanInit == unimplemented);
    register_driver();
    assert(desktop_calls == 0);
#if defined(WINE_NX_MESA_SWITCH) || defined(WINE_NX_OUNCEVK)
    assert(user_driver->pVulkanInit == wine_nx_drv_VulkanInit);
#else
    assert(user_driver->pVulkanInit == unimplemented);
#endif
    vulkan_driver_init();
#if defined(WINE_NX_MESA_SWITCH) || defined(WINE_NX_OUNCEVK)
    assert(native_calls == 1 && !stub_calls && driver_funcs == &native);
#else
    assert(!native_calls && stub_calls == 1 && driver_funcs == &nulldrv_funcs);
#endif
    puts("win32u native Vulkan registration and core vulkan_driver_init passed");
}
'''

compiler = os.environ.get("CC") or shutil.which("clang") or shutil.which("gcc")
if not compiler:
    raise RuntimeError("host C compiler required")
with tempfile.TemporaryDirectory(prefix="nx2-vulkan-driver-registration-") as directory:
    path = Path(directory)
    c = path / "registration.c"
    c.write_text(fixture)
    for target, definition in (("ounce", "WINE_NX_OUNCEVK"), ("mesa", "WINE_NX_MESA_SWITCH"),
                               ("none", None)):
        exe = path / (target + (".exe" if os.name == "nt" else ""))
        args = [compiler, "-std=gnu11", "-w", "-Werror=implicit-function-declaration"]
        if definition:
            args += ["-D" + definition]
        subprocess.run(args + [str(c), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
    print("NX2 Vulkan driver registration: OunceVK/Mesa/no-backend passed")
