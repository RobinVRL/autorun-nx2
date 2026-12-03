#!/usr/bin/env python3
"""Execute the production PE Vulkan probe's swapchain and command lifecycle.

The host executable uses a mock Vulkan ICD; the functions under test are taken
directly from pe-vulkan-smoke.c and are compiled unchanged. This verifies the
observable API ownership/order without claiming hardware presentation.
"""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parent
source = (root / "pe-vulkan-smoke.c").read_text()


def function(signature):
    start = source.index(signature)
    opening = source.index("{", start)
    level = 0
    for index in range(opening, len(source)):
        level += (source[index] == "{") - (source[index] == "}")
        if not level:
            return source[start:index + 1] + "\n"
    raise AssertionError("unterminated production function: " + signature)


functions = "\n".join(function(name) for name in (
    "static uint32_t choose_alpha(",
    "static void prepare_swapchain(",
    "static void retire_swapchain(",
    "static void release_retired_swapchains(",
    "static void reclaim_retired_after_acquire(",
    "static void initialize_swapchain_semaphores(",
    "static void render_frame(",
    "static VkResult present_acquired_frame(",
))

header = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define VK_NO_PROTOTYPES
#include "deps/SDL2/src/video/khronos/vulkan/vulkan.h"
typedef int BOOL;
typedef void *HWND;
typedef struct { int left, top, right, bottom; } RECT;
#define TRUE 1
#define FALSE 0
static VkDevice device = (VkDevice)(uintptr_t)1;
static VkQueue queue = (VkQueue)(uintptr_t)5;
static VkPhysicalDevice physical = (VkPhysicalDevice)(uintptr_t)2;
static VkSurfaceKHR surface = (VkSurfaceKHR)(uintptr_t)3;
static VkSwapchainKHR swapchain;
static VkCommandBuffer commands[16];
static VkSemaphore image_ready, render_done[16];
static VkFence submission_fences[16];
static VkImage images[16];
static uint32_t image_count, queue_index;
static unsigned char submission_pending[16];
struct retired_swapchain { VkSwapchainKHR handle; VkSemaphore render_done[16]; };
static struct retired_swapchain retired[256];
static uint32_t retired_count;
static uint32_t first_present_index = UINT32_MAX;
static BOOL first_present_pending;
static int created_swapchains, destroyed_swapchains, created_semaphores, destroyed_semaphores;
static int idle_count, waited_fences, reset_commands, begins, ends, barriers, clears;
static int submissions, presentations, reset_fences_count, rendered_index = 2;
static int width = 1200, height = 720;
static VkSwapchainKHR destroyed_handles[256];
static VkSemaphore destroyed_handles_sema[4096];
static VkResult mock_caps(VkPhysicalDevice p, VkSurfaceKHR s, VkSurfaceCapabilitiesKHR *caps)
{
    assert(p == physical && s == surface);
    memset(caps, 0, sizeof(*caps));
    caps->minImageCount = 2; caps->maxImageCount = 5;
    caps->minImageExtent = (VkExtent2D){64, 64};
    caps->maxImageExtent = (VkExtent2D){1920, 1080};
    caps->currentExtent = (VkExtent2D){UINT32_MAX, UINT32_MAX};
    caps->supportedUsageFlags = VK_IMAGE_USAGE_TRANSFER_DST_BIT;
    caps->supportedCompositeAlpha = VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR;
    caps->currentTransform = VK_SURFACE_TRANSFORM_IDENTITY_BIT_KHR;
    return VK_SUCCESS;
}
static VkResult mock_formats(VkPhysicalDevice p, VkSurfaceKHR s, uint32_t *count, VkSurfaceFormatKHR *formats)
{
    assert(p == physical && s == surface && *count >= 1);
    *count = 1;
    /* Vulkan's single VK_FORMAT_UNDEFINED entry means the application chooses. */
    formats[0] = (VkSurfaceFormatKHR){ VK_FORMAT_UNDEFINED, VK_COLOR_SPACE_SRGB_NONLINEAR_KHR };
    return VK_SUCCESS;
}
static int GetClientRect(HWND hwnd, RECT *rect)
{
    assert(hwnd == (HWND)(uintptr_t)4);
    *rect = (RECT){0, 0, width, height};
    return 1;
}
static VkResult mock_create_swapchain(VkDevice d, const VkSwapchainCreateInfoKHR *info,
                                      const VkAllocationCallbacks *allocation, VkSwapchainKHR *handle)
{
    assert(d == device && !allocation && info->surface == surface);
    assert(info->minImageCount == 2 && info->imageUsage == VK_IMAGE_USAGE_TRANSFER_DST_BIT);
    assert(info->imageFormat == VK_FORMAT_B8G8R8A8_UNORM);
    assert(info->imageExtent.width == (unsigned)width && info->imageExtent.height == (unsigned)height);
    if (created_swapchains)
        assert(info->oldSwapchain == swapchain);
    else
        assert(!info->oldSwapchain);
    *handle = (VkSwapchainKHR)(uintptr_t)(100 + ++created_swapchains);
    return VK_SUCCESS;
}
static VkResult mock_images(VkDevice d, VkSwapchainKHR s, uint32_t *count, VkImage *out)
{
    assert(d == device && s == swapchain && *count == 16);
    *count = 3;
    for (uint32_t i = 0; i < *count; ++i)
        out[i] = (VkImage)(uintptr_t)(1000 + i + created_swapchains * 4);
    return VK_SUCCESS;
}
static void mock_destroy_swapchain(VkDevice d, VkSwapchainKHR s, const VkAllocationCallbacks *a)
{
    assert(d == device && s && !a && destroyed_swapchains < 256);
    for (int i = 0; i < destroyed_swapchains; ++i) assert(destroyed_handles[i] != s);
    destroyed_handles[destroyed_swapchains++] = s;
}
static VkResult mock_idle(VkDevice d) { assert(d == device); ++idle_count; return VK_SUCCESS; }
static VkResult mock_wait(VkDevice d, uint32_t n, const VkFence *f, VkBool32 all, uint64_t timeout)
{
    assert(d == device && n == 1 && f && all && timeout == 5000000000ULL);
    ++waited_fences;
    return VK_SUCCESS;
}
static VkResult mock_semaphore(VkDevice d, const VkSemaphoreCreateInfo *info,
                                const VkAllocationCallbacks *a, VkSemaphore *out)
{
    assert(d == device && info->sType == VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO && !a);
    *out = (VkSemaphore)(uintptr_t)(2000 + ++created_semaphores);
    return VK_SUCCESS;
}
static void mock_destroy_semaphore(VkDevice d, VkSemaphore sem, const VkAllocationCallbacks *a)
{
    assert(d == device && sem && !a && destroyed_semaphores < 4096);
    for (int i = 0; i < destroyed_semaphores; ++i) assert(destroyed_handles_sema[i] != sem);
    destroyed_handles_sema[destroyed_semaphores++] = sem;
}
static VkResult mock_reset(VkCommandBuffer cb, VkCommandBufferResetFlags flags)
{ assert(cb == commands[rendered_index] && !flags); ++reset_commands; return VK_SUCCESS; }
static VkResult mock_begin(VkCommandBuffer cb, const VkCommandBufferBeginInfo *info)
{ assert(cb == commands[rendered_index] && info->sType == VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO); ++begins; return VK_SUCCESS; }
static VkResult mock_end(VkCommandBuffer cb)
{ assert(cb == commands[rendered_index]); ++ends; return VK_SUCCESS; }
static void mock_barrier(VkCommandBuffer cb, VkPipelineStageFlags src, VkPipelineStageFlags dst,
                         VkDependencyFlags flags, uint32_t mc, const VkMemoryBarrier *mb,
                         uint32_t bc, const VkBufferMemoryBarrier *bb, uint32_t ic,
                         const VkImageMemoryBarrier *barrier)
{
    assert(cb == commands[rendered_index] && !flags && !mc && !mb && !bc && !bb && ic == 1);
    assert(barrier->image == images[rendered_index]);
    if (!(barriers % 2)) assert(barrier->oldLayout == VK_IMAGE_LAYOUT_UNDEFINED &&
                                barrier->newLayout == VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
    else assert(barrier->oldLayout == VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL &&
                barrier->newLayout == VK_IMAGE_LAYOUT_PRESENT_SRC_KHR);
    ++barriers;
}
static void mock_clear(VkCommandBuffer cb, VkImage image, VkImageLayout layout,
                       const VkClearColorValue *color, uint32_t n, const VkImageSubresourceRange *range)
{
    assert(cb == commands[rendered_index] && image == images[rendered_index] && layout == VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
    assert(n == 1 && color->float32[3] == 1 && range->aspectMask == VK_IMAGE_ASPECT_COLOR_BIT);
    ++clears;
}
static PFN_vkGetPhysicalDeviceSurfaceCapabilitiesKHR get_surface_caps = mock_caps;
static PFN_vkGetPhysicalDeviceSurfaceFormatsKHR get_surface_formats = mock_formats;
static PFN_vkCreateSwapchainKHR create_swapchain = mock_create_swapchain;
static PFN_vkDestroySwapchainKHR destroy_swapchain = mock_destroy_swapchain;
static PFN_vkGetSwapchainImagesKHR get_images = mock_images;
static PFN_vkDeviceWaitIdle device_idle = mock_idle;
static PFN_vkWaitForFences wait_fences = mock_wait;
static PFN_vkCreateSemaphore create_semaphore = mock_semaphore;
static PFN_vkDestroySemaphore destroy_semaphore = mock_destroy_semaphore;
static PFN_vkResetCommandBuffer reset_command = mock_reset;
static PFN_vkBeginCommandBuffer begin_command = mock_begin;
static PFN_vkEndCommandBuffer end_command = mock_end;
static PFN_vkCmdPipelineBarrier pipeline_barrier = mock_barrier;
static PFN_vkCmdClearColorImage clear_color = mock_clear;
static VkResult mock_reset_fences(VkDevice d, uint32_t n, const VkFence *f)
{
    assert(d == device && n == 1 && f && *f == submission_fences[rendered_index]);
    ++reset_fences_count;
    return VK_SUCCESS;
}
static VkResult mock_submit(VkQueue q, uint32_t n, const VkSubmitInfo *info, VkFence f)
{
    assert(q == queue && n == 1 && f == submission_fences[rendered_index]);
    assert(info->waitSemaphoreCount == 1 && info->pWaitSemaphores[0] == image_ready);
    assert(info->pWaitDstStageMask[0] == VK_PIPELINE_STAGE_TRANSFER_BIT);
    assert(info->commandBufferCount == 1 && info->pCommandBuffers[0] == commands[rendered_index]);
    assert(info->signalSemaphoreCount == 1 && info->pSignalSemaphores[0] == render_done[rendered_index]);
    ++submissions;
    return VK_SUCCESS;
}
static VkResult mock_present(VkQueue q, const VkPresentInfoKHR *info)
{
    assert(q == queue && info->waitSemaphoreCount == 1);
    assert(info->pWaitSemaphores[0] == render_done[rendered_index]);
    assert(info->swapchainCount == 1 && info->pSwapchains[0] == swapchain);
    assert(info->pImageIndices[0] == (unsigned)rendered_index);
    assert(submissions == presentations + 1);
    ++presentations;
    return VK_SUCCESS;
}
static PFN_vkResetFences reset_fences = mock_reset_fences;
static PFN_vkQueueSubmit submit = mock_submit;
static PFN_vkQueuePresentKHR present = mock_present;
static void record(const char *message, int32_t result, uint32_t value)
{ (void)message; (void)result; (void)value; }
__declspec(noreturn) static void failure(const char *where, VkResult result)
{
    fprintf(stderr, "unexpected production failure %s: %d\n", where, result);
    abort();
}
'''

checks = r'''
int main(void)
{
    HWND hwnd = (HWND)(uintptr_t)4;
    assert(choose_alpha(VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR) == VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR);
    for (uint32_t i = 0; i < 16; ++i)
    {
        commands[i] = (VkCommandBuffer)(uintptr_t)(700 + i);
        submission_fences[i] = (VkFence)(uintptr_t)(800 + i);
    }
    prepare_swapchain(hwnd);
    assert(created_swapchains == 1 && !retired_count && image_count == 3);
    initialize_swapchain_semaphores();
    assert(created_semaphores == 16 && first_present_index == UINT32_MAX);
    image_ready = (VkSemaphore)(uintptr_t)1999;
    assert(present_acquired_frame(3, 2) == VK_SUCCESS);
    assert(reset_commands == 1 && begins == 1 && ends == 1 && barriers == 2 && clears == 1);
    assert(submissions == 1 && presentations == 1 && first_present_index == 2 && first_present_pending);

    VkSwapchainKHR first = swapchain;
    VkSemaphore first_render_done[16];
    for (uint32_t i = 0; i < 16; ++i) first_render_done[i] = render_done[i];
    width = 1400; height = 900;
    retire_swapchain();
    prepare_swapchain(hwnd);
    assert(retired_count == 1 && retired[0].handle == first && !destroyed_swapchains);
    for (uint32_t i = 0; i < 16; ++i)
        assert(retired[0].render_done[i] == first_render_done[i] && !render_done[i]);
    initialize_swapchain_semaphores();
    assert(created_semaphores == 32);
    rendered_index = 1;
    assert(present_acquired_frame(4, 1) == VK_SUCCESS);
    assert(retired_count == 1 && !destroyed_swapchains);

    /* Recreate again before reacquiring first presented image. Both generations
     * must remain intact and no old presentation semaphore can be destroyed. */
    VkSwapchainKHR second = swapchain;
    width = 1600; height = 1000;
    retire_swapchain();
    prepare_swapchain(hwnd);
    assert(retired_count == 2 && retired[0].handle == first && retired[1].handle == second);
    assert(!destroyed_swapchains && !destroyed_semaphores);
    initialize_swapchain_semaphores();
    rendered_index = 0;
    assert(present_acquired_frame(5, 0) == VK_SUCCESS);
    rendered_index = 1;
    assert(present_acquired_frame(6, 1) == VK_SUCCESS);
    assert(retired_count == 2 && !destroyed_swapchains);
    rendered_index = 0;
    assert(present_acquired_frame(7, 0) == VK_SUCCESS);
    assert(!retired_count && !first_present_pending);
    assert(destroyed_swapchains == 2 && destroyed_semaphores == 32);
    assert(destroyed_handles[0] == first && destroyed_handles[1] == second);
    reclaim_retired_after_acquire(0);
    release_retired_swapchains();
    assert(destroyed_swapchains == 2 && destroyed_semaphores == 32);
    assert(idle_count == 2 && submissions == 5 && presentations == 5);
    assert(reset_commands == 5 && begins == 5 && ends == 5 && barriers == 10 && clears == 5);
    assert(reset_fences_count == 5 && waited_fences == 5);
    puts("PE Vulkan lifecycle: command buffers, image reuse, multi-generation retirement, no double free PASS");
}
'''

compiler = os.environ.get("CC") or shutil.which("clang") or shutil.which("gcc")
if not compiler:
    raise RuntimeError("host C compiler required")
with tempfile.TemporaryDirectory(prefix="nx2-pe-vulkan-lifecycle-") as directory:
    path = Path(directory)
    c = path / "lifecycle.c"
    exe = path / ("lifecycle.exe" if os.name == "nt" else "lifecycle")
    c.write_text(header + functions + checks)
    subprocess.run([compiler, "-std=gnu11", "-Werror", "-Wno-unused-parameter", "-Wno-unused-variable",
                    "-Wno-unused-function", "-I", str(root), str(c), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
