#!/usr/bin/env python3
"""Compile the production scaled-present command-buffer ownership branch."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

source = (Path(__file__).resolve().parents[1] / "vulkan.c").read_text()
start = source.index("        if (!hack->cmd || hack->cmd_queue_idx != queue->info.queueFamilyIndex)", source.index("static VkResult win32u_vkQueuePresentKHR("))
opening = source.index("{", start)
depth = 0
for end in range(opening, len(source)):
    depth += (source[end] == "{") - (source[end] == "}")
    if not depth:
        branch = source[start:end + 1]
        break
else:
    raise AssertionError("unterminated command ownership block")

fixture = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#define VK_QUEUE_COMPUTE_BIT 2
#define VK_NULL_HANDLE 0
#define VK_ERROR_FEATURE_NOT_PRESENT (-8)
#define VK_ERROR_INITIALIZATION_FAILED (-3)
typedef int VkResult;
typedef uintptr_t VkCommandBuffer;
struct hack_image { VkCommandBuffer cmd; unsigned cmd_queue_idx; };
struct swapchain { unsigned cmd_pools[4]; };
struct queue_properties { unsigned queueFlags; };
struct device {
    struct { int device; } host;
    struct queue_properties queue_props[4];
    void (*p_vkFreeCommandBuffers)(int, unsigned, int, VkCommandBuffer *);
};
struct queue { struct device *device; struct { unsigned queueFamilyIndex; } info; };
static unsigned frees, free_pool, alloc_fail, record_fail, allocations;
static void free_command(int device, unsigned pool, int count, VkCommandBuffer *cmd)
{
    assert(device == 7 && count == 1 && *cmd);
    ++frees;
    free_pool = pool;
}
static VkCommandBuffer create_hack_cmd(struct queue *queue, struct swapchain *swapchain, unsigned idx)
{
    assert(queue && swapchain && idx == queue->info.queueFamilyIndex);
    ++allocations;
    return alloc_fail ? VK_NULL_HANDLE : 0xcafe;
}
static VkResult record_compute_cmd(struct device *device, struct swapchain *swapchain, struct hack_image *hack)
{
    assert(device && swapchain && hack->cmd == 0xcafe);
    return record_fail ? -1 : 0;
}
static VkResult exercise(struct queue *queue, struct swapchain *swapchain, struct hack_image *hack)
{
    struct device *device = queue->device;
    VkResult res = 0;
"""
fixture += branch
fixture += r"""
    return res;
failed:
    return res;
}
static void reset(struct hack_image *hack)
{
    *hack = (struct hack_image){.cmd = 0xbeef, .cmd_queue_idx = 0};
    frees = free_pool = allocations = alloc_fail = record_fail = 0;
}
int main(void)
{
    struct device device = {.host.device = 7, .p_vkFreeCommandBuffers = free_command};
    struct queue queue = {.device = &device, .info.queueFamilyIndex = 1};
    struct swapchain swapchain = {.cmd_pools = {40, 41, 42, 43}};
    struct hack_image hack;
    device.queue_props[1].queueFlags = VK_QUEUE_COMPUTE_BIT;
    reset(&hack);
    alloc_fail = 1;
    assert(exercise(&queue, &swapchain, &hack) == VK_ERROR_INITIALIZATION_FAILED);
    assert(frees == 1 && free_pool == 40 && !hack.cmd);
    reset(&hack);
    record_fail = 1;
    assert(exercise(&queue, &swapchain, &hack) == VK_ERROR_INITIALIZATION_FAILED);
    assert(frees == 2 && free_pool == 41 && !hack.cmd);
    reset(&hack);
    assert(exercise(&queue, &swapchain, &hack) == 0);
    assert(frees == 1 && free_pool == 40 && hack.cmd == 0xcafe && hack.cmd_queue_idx == 1);
    reset(&hack);
    device.queue_props[1].queueFlags = 0;
    assert(exercise(&queue, &swapchain, &hack) == VK_ERROR_FEATURE_NOT_PRESENT);
    assert(frees == 0 && hack.cmd == 0xbeef && allocations == 0);
    puts("NX2 swapchain command pool ownership PASS");
    return 0;
}
"""
cc = os.environ.get("CC") or shutil.which("gcc") or shutil.which("clang")
if not cc:
    raise RuntimeError("host compiler missing")
with tempfile.TemporaryDirectory(prefix="nx2-swapchain-cmd-") as directory:
    path = Path(directory) / "ownership.c"
    executable = Path(directory) / ("ownership.exe" if os.name == "nt" else "ownership")
    path.write_text(fixture)
    subprocess.run([cc, "-std=c11", "-Wall", "-Wextra", "-Werror", str(path), "-o", str(executable)], check=True)
    subprocess.run([str(executable)], check=True)
