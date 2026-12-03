#!/usr/bin/env python3
"""Compile and exercise the real NX2 scaled Vulkan submit error paths."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
src = (root / "dlls/win32u/vulkan.c").read_text()


def extract(signature):
    start = src.index(signature)
    begin = src.index("{", start)
    level = 0
    for i in range(begin, len(src)):
        level += (src[i] == "{") - (src[i] == "}")
        if not level:
            return src[start:i + 1] + "\n"
    raise AssertionError(signature)


submit = extract("static VkResult nx_submit_scaled(")
present = extract("static VkResult win32u_vkQueuePresentKHR(")
assert "return device->p_vkQueueSubmit( queue->host.queue, 1, submit_info, VK_NULL_HANDLE );" in submit
assert "submit_result = device->p_vkQueueSubmit( queue->host.queue, 1, submit_info, VK_NULL_HANDLE );" in submit
assert "return submit_result;" in submit
assert "res = nx_submit_scaled( queue, &submit_info, blit_swapchain, blit_hack, &pool );" in present
assert present.index("res = nx_submit_scaled(") < present.index("if (res)") < present.index(
    "present_info->pWaitSemaphores = &blit_sema;") < present.index(
    "res = device->p_vkQueuePresentKHR(")
assert "presentation aborted" in present

fixture = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef int VkResult;
typedef int LONG;
typedef uint32_t DWORD;
typedef uint32_t UINT;
typedef uint64_t VkDeviceSize;
typedef uintptr_t VkBuffer, VkDeviceMemory, VkFence, VkCommandBuffer, VkImage;
typedef uintptr_t VkCommandPool;
typedef struct { uint32_t width, height; } VkExtent2D;
typedef struct { uint32_t aspectMask, baseMipLevel, levelCount, baseArrayLayer, layerCount; } VkImageSubresourceRange;
typedef struct { uint32_t aspectMask, mipLevel, baseArrayLayer, layerCount; } VkImageSubresourceLayers;
typedef struct { uint32_t width, height, depth; } VkExtent3D;
typedef struct { unsigned sType; VkDeviceSize size; unsigned usage; } VkBufferCreateInfo;
typedef struct { unsigned sType; VkDeviceSize allocationSize; uint32_t memoryTypeIndex; } VkMemoryAllocateInfo;
typedef struct { unsigned sType; VkCommandPool commandPool; unsigned level, commandBufferCount; } VkCommandBufferAllocateInfo;
typedef struct { unsigned sType; } VkCommandBufferBeginInfo, VkFenceCreateInfo;
typedef struct {
    unsigned sType, oldLayout, newLayout, srcQueueFamilyIndex, dstQueueFamilyIndex;
    unsigned srcAccessMask, dstAccessMask;
    VkImage image;
    VkImageSubresourceRange subresourceRange;
} VkImageMemoryBarrier;
typedef struct { VkImageSubresourceLayers imageSubresource; VkExtent3D imageExtent; } VkBufferImageCopy;
typedef struct { VkDeviceSize size; unsigned memoryTypeBits; } VkMemoryRequirements;
typedef struct { uint32_t propertyFlags; } VkMemoryType;
typedef struct { uint32_t memoryTypeCount; VkMemoryType memoryTypes[4]; } VkPhysicalDeviceMemoryProperties;
typedef struct { uint32_t commandBufferCount; const VkCommandBuffer *pCommandBuffers; } VkSubmitInfo;
struct vulkan_instance { void (*p_vkGetPhysicalDeviceMemoryProperties)(void *, VkPhysicalDeviceMemoryProperties *); };
struct vulkan_physical_device { struct vulkan_instance *instance; struct { void *physical_device; } host; };
struct vulkan_device {
    struct { void *device; } host;
    struct vulkan_physical_device *physical_device;
    VkResult (*p_vkQueueSubmit)(void *, uint32_t, const VkSubmitInfo *, VkFence);
    VkResult (*p_vkCreateBuffer)(void *, const VkBufferCreateInfo *, const void *, VkBuffer *);
    void (*p_vkGetBufferMemoryRequirements)(void *, VkBuffer, VkMemoryRequirements *);
    VkResult (*p_vkAllocateMemory)(void *, const VkMemoryAllocateInfo *, const void *, VkDeviceMemory *);
    VkResult (*p_vkBindBufferMemory)(void *, VkBuffer, VkDeviceMemory, VkDeviceSize);
    VkResult (*p_vkAllocateCommandBuffers)(void *, const VkCommandBufferAllocateInfo *, VkCommandBuffer *);
    VkResult (*p_vkBeginCommandBuffer)(VkCommandBuffer, const VkCommandBufferBeginInfo *);
    void (*p_vkCmdPipelineBarrier)(VkCommandBuffer, unsigned, unsigned, unsigned, unsigned, const void *,
                                   unsigned, const void *, unsigned, const VkImageMemoryBarrier *);
    void (*p_vkCmdCopyImageToBuffer)(VkCommandBuffer, VkImage, unsigned, VkBuffer, uint32_t, const VkBufferImageCopy *);
    VkResult (*p_vkEndCommandBuffer)(VkCommandBuffer);
    VkResult (*p_vkCreateFence)(void *, const VkFenceCreateInfo *, const void *, VkFence *);
    VkResult (*p_vkWaitForFences)(void *, uint32_t, const VkFence *, uint32_t, uint64_t);
    VkResult (*p_vkMapMemory)(void *, VkDeviceMemory, VkDeviceSize, VkDeviceSize, unsigned, void **);
    void (*p_vkUnmapMemory)(void *, VkDeviceMemory);
    void (*p_vkDestroyFence)(void *, VkFence, const void *);
    void (*p_vkFreeCommandBuffers)(void *, VkCommandPool, uint32_t, const VkCommandBuffer *);
    void (*p_vkDestroyBuffer)(void *, VkBuffer, const void *);
    void (*p_vkFreeMemory)(void *, VkDeviceMemory, const void *);
};
struct vulkan_queue { struct vulkan_device *device; struct { void *queue; } host; };
struct swapchain { VkExtent2D host_extents; VkCommandPool *cmd_pools; };
struct fs_hack_image { VkImage swapchain_image; uint32_t cmd_queue_idx; };
struct mempool { void *p; };
#define VK_NULL_HANDLE 0
#define VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO 12
#define VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO 13
#define VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO 14
#define VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO 15
#define VK_STRUCTURE_TYPE_FENCE_CREATE_INFO 16
#define VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER 17
#define VK_BUFFER_USAGE_TRANSFER_DST_BIT 0x01
#define VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT 0x01
#define VK_COMMAND_BUFFER_LEVEL_PRIMARY 0
#define VK_IMAGE_LAYOUT_PRESENT_SRC_KHR 1
#define VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL 2
#define VK_QUEUE_FAMILY_IGNORED 0xffffffffu
#define VK_ACCESS_TRANSFER_READ_BIT 1
#define VK_IMAGE_ASPECT_COLOR_BIT 1
#define VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT 1
#define VK_PIPELINE_STAGE_TRANSFER_BIT 2
#define VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT 4
#define VK_WHOLE_SIZE (~(VkDeviceSize)0)
#define VK_TRUE 1
#define VK_ERROR_OUT_OF_HOST_MEMORY -1
static LONG nx_scaled_presents;
static unsigned submits, creates, frees;
static VkResult next_submit_result, next_create_result;
static void nx_vk_trace(const char *fmt, ...) { (void)fmt; }
static void *mem_alloc(struct mempool *pool, size_t size)
{
    (void)pool;
    return malloc(size);
}
static VkResult mock_submit(void *queue, uint32_t count, const VkSubmitInfo *submit, VkFence fence)
{
    (void)queue; (void)fence;
    assert(count == 1 && submit->commandBufferCount >= 1);
    ++submits;
    return next_submit_result;
}
static VkResult mock_create_buffer(void *dev, const VkBufferCreateInfo *info, const void *alloc, VkBuffer *buffer)
{
    (void)dev; (void)alloc; (void)buffer;
    assert(info->size == 1280ull * 720ull * 4ull);
    ++creates;
    return next_create_result;
}
static void mock_destroy_fence(void *d, VkFence f, const void *a) { (void)d; (void)f; (void)a; ++frees; }
static void mock_free_cmds(void *d, VkCommandPool p, uint32_t n, const VkCommandBuffer *c)
{ (void)d; (void)p; (void)n; (void)c; ++frees; }
static void mock_destroy_buffer(void *d, VkBuffer b, const void *a) { (void)d; (void)b; (void)a; ++frees; }
static void mock_free_memory(void *d, VkDeviceMemory m, const void *a) { (void)d; (void)m; (void)a; ++frees; }
'''
fixture += "\n" + submit + "\n"
fixture += r'''
int main(void)
{
    struct vulkan_device device = {
        .p_vkQueueSubmit = mock_submit,
        .p_vkCreateBuffer = mock_create_buffer,
        .p_vkDestroyFence = mock_destroy_fence,
        .p_vkFreeCommandBuffers = mock_free_cmds,
        .p_vkDestroyBuffer = mock_destroy_buffer,
        .p_vkFreeMemory = mock_free_memory
    };
    struct vulkan_queue queue = {.device = &device};
    VkCommandPool pool_handle = 3;
    struct swapchain swapchain = {.host_extents = {1280, 720}, .cmd_pools = &pool_handle};
    struct fs_hack_image hack = {.cmd_queue_idx = 0};
    struct mempool pool = {0};
    VkCommandBuffer cmd = 7;
    VkSubmitInfo submit_info = {.commandBufferCount = 1, .pCommandBuffers = &cmd};

    next_submit_result = -4;
    assert(nx_submit_scaled(&queue, &submit_info, &swapchain, &hack, &pool) == -4);
    assert(submits == 1 && creates == 0);
    next_submit_result = 0;
    assert(nx_submit_scaled(&queue, &submit_info, &swapchain, &hack, &pool) == 0);
    assert(submits == 2 && creates == 0);

    /* The 30th present enables diagnostic capture. If capture setup fails,
     * actual queue submission still determines whether presentation may run. */
    nx_scaled_presents = 29;
    next_create_result = -11;
    next_submit_result = -8;
    assert(nx_submit_scaled(&queue, &submit_info, &swapchain, &hack, &pool) == -8);
    assert(submits == 3 && creates == 1);
    nx_scaled_presents = 89;
    next_submit_result = 0;
    assert(nx_submit_scaled(&queue, &submit_info, &swapchain, &hack, &pool) == 0);
    assert(submits == 4 && creates == 2 && !frees);
    puts("NX scaled Vulkan submit: normal and diagnostic-fallback queue failures propagate PASS");
    return 0;
}
'''

compiler = os.environ.get("CC") or shutil.which("gcc") or shutil.which("clang")
if not compiler:
    raise RuntimeError("host GCC/Clang required")
with tempfile.TemporaryDirectory(prefix="nx2-scaled-submit-") as temp:
    path = Path(temp)
    c = path / "scaled_submit.c"
    exe = path / ("scaled_submit.exe" if os.name == "nt" else "scaled_submit")
    c.write_text(fixture)
    subprocess.run([compiler, "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                    "-Wno-unused-parameter", "-Wno-unused-variable",
                    str(c), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
