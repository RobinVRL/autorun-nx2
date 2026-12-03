#!/usr/bin/env python3
"""Exercise the actual NX Vulkan VI-surface ownership and host swapchain sizing."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
driver = (root / "dlls/win32u/winnx_vulkan.c").read_text()
core = (root / "dlls/win32u/vulkan.c").read_text()


def function(source, signature):
    start = source.index(signature)
    opening = source.index("{", start)
    depth = 0
    for i in range(opening, len(source)):
        depth += (source[i] == "{") - (source[i] == "}")
        if not depth:
            return source[start:i + 1] + "\n"
    raise AssertionError(f"unterminated function {signature}")


surface = function(driver, "static VkResult nx_vulkan_surface_create(")
scaling = function(core, "static BOOL nx_scaled_host_extent(")
create = function(core, "static VkResult win32u_vkCreateSwapchainKHR(")
present = function(core, "static VkResult win32u_vkQueuePresentKHR(")
fsimages = function(core, "static VkResult init_fs_hack_images(")
assert create.index("if (!surface || !NtUserIsWindow( surface->hwnd ))") < create.index(
    "surface->obj.host.surface")
assert create.index("init_fs_hack_images(") < create.index("init_blit_images(") < create.index(
    "instance->p_insert_object( instance, &swapchain->obj.obj );")
assert present.index("if (!swapchain->fshack_dpi) continue;") < present.index(
    "hack = &swapchain->fs_hack_images[")
assert present.index("present_info->pImageIndices[i] >= swapchain->n_images") < present.index(
    "hack = &swapchain->fs_hack_images[")
assert fsimages.index("swapchain->n_images = i + 1;") < fsimages.index(
    "p_vkCreateSemaphore(")
assert "res = VK_ERROR_OUT_OF_HOST_MEMORY;" in fsimages
assert "device->p_vkFreeMemory(" in fsimages

fixture = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdarg.h>
#define TRUE 1
#define FALSE 0
typedef int BOOL;
typedef void *HWND;
typedef void *VkInstance;
typedef uint64_t VkSurfaceKHR;
typedef int VkResult;
typedef int VkStructureType;
typedef unsigned int VkFlags;
typedef int VkAllocationCallbacks;
typedef unsigned int VkBool32;
#define VK_SUCCESS 0
#define VK_TRUE 1
#define VK_ERROR_NATIVE_WINDOW_IN_USE_KHR -1000000001
#define NX_STRUCTURE_TYPE_VI_SURFACE_CREATE_INFO_NN ((VkStructureType)1000062000)
#define TRACE(...) ((void)0)
#define ERR(...) ((void)0)
struct client_surface { HWND hwnd; unsigned int raw; };
struct vulkan_instance { struct { VkInstance instance; } host; };
struct nx_vi_surface_create_info {
    VkStructureType sType;
    const void *pNext;
    VkFlags flags;
    void *window;
};
typedef struct { uint32_t width, height; } VkExtent2D;
typedef struct { VkExtent2D currentExtent; } VkSurfaceCapabilitiesKHR;
static int acquired, released, creates, occupied, create_error;
static int window_value;
static void *wine_nx_gl_acquire_window(void)
{
    if (occupied) return NULL;
    occupied = 1;
    acquired++;
    return &window_value;
}
static void wine_nx_gl_release_window(void)
{
    assert(occupied);
    occupied = 0;
    released++;
}
static VkResult wine_nx_vkCreateViSurfaceNN(VkInstance instance,
                const struct nx_vi_surface_create_info *info,
                const VkAllocationCallbacks *allocator, VkSurfaceKHR *handle)
{
    assert(instance == (VkInstance)&window_value);
    assert(info->sType == NX_STRUCTURE_TYPE_VI_SURFACE_CREATE_INFO_NN);
    assert(info->window == &window_value && !allocator);
    creates++;
    if (create_error) return create_error;
    *handle = 0x12345678;
    return VK_SUCCESS;
}
static void nx_log(const char *format, ...) { (void)format; }
'''
fixture += "\n" + surface + "\n" + scaling
fixture += r'''
int main(void)
{
    struct client_surface client = {.hwnd = (HWND)(uintptr_t)0x55, .raw = 1};
    struct vulkan_instance instance = {.host.instance = &window_value};
    VkSurfaceKHR handle = 0;
    VkExtent2D requested = {800, 600}, host = {0, 0};
    VkSurfaceCapabilitiesKHR caps = {.currentExtent = {1280, 720}};

    assert(nx_vulkan_surface_create(&client, &instance, &handle) == VK_SUCCESS);
    assert(handle == 0x12345678 && acquired == 1 && creates == 1 && !released);
    assert(nx_vulkan_surface_create(&client, &instance, &handle) == VK_ERROR_NATIVE_WINDOW_IN_USE_KHR);
    assert(creates == 1 && acquired == 1);
    wine_nx_gl_release_window();
    create_error = -12;
    assert(nx_vulkan_surface_create(&client, &instance, &handle) == -12);
    assert(acquired == 2 && released == 2 && !occupied);
    create_error = 0;
    assert(nx_vulkan_surface_create(&client, &instance, &handle) == VK_SUCCESS);
    assert(acquired == 3 && creates == 3 && handle == 0x12345678);
    wine_nx_gl_release_window();
    assert(acquired == released && !occupied);

    assert(nx_scaled_host_extent(&caps, &requested, &host));
    assert(host.width == 1280 && host.height == 720);
    requested = host;
    assert(!nx_scaled_host_extent(&caps, &requested, &host));
    caps.currentExtent.width = 0xffffffffu;
    assert(!nx_scaled_host_extent(&caps, &requested, &host));
    caps.currentExtent.width = 0;
    assert(!nx_scaled_host_extent(&caps, &requested, &host));
    puts("NX Vulkan WSI: surface ownership/release, errors and fixed-screen extent PASS");
    return 0;
}
'''

cc = os.environ.get("CC") or shutil.which("gcc") or shutil.which("clang")
if not cc:
    raise RuntimeError("host C compiler not found (set CC)")
with tempfile.TemporaryDirectory(prefix="nx2-vulkan-wsi-") as temp:
    source = Path(temp) / "test.c"
    executable = Path(temp) / ("test.exe" if os.name == "nt" else "test")
    source.write_text(fixture)
    subprocess.run([cc, "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                    str(source), "-o", str(executable)], check=True)
    subprocess.run([str(executable)], check=True)
