#!/usr/bin/env python3
"""Run production Win32 Vulkan external-memory query behavior without NVK interop."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
source = (root / "dlls/win32u/vulkan.c").read_text()
driver = (root / "dlls/win32u/winnx_vulkan.c").read_text()


def extract(sig):
    start = source.index(sig)
    brace = source.index("{", start)
    level = 0
    for pos in range(brace, len(source)):
        level += (source[pos] == "{") - (source[pos] == "}")
        if not level:
            return source[start:pos + 1] + "\n"
    raise AssertionError(sig)


query = extract("static void get_physical_device_external_buffer_properties(")
mapping = extract("static void map_external_memory_properties(")
image_query = extract("static VkResult get_physical_device_image_format_properties(")
create_buffer = extract("static VkResult win32u_vkCreateBuffer(")
create_image = extract("static VkResult win32u_vkCreateImage(")
assert "get_host_external_memory_type()" in query
assert query.index("if (!host_type)") < query.index("p_vkGetPhysicalDeviceExternalBufferProperties(")
assert "memset( &buffer_properties->externalMemoryProperties, 0," in query
assert "if (!host_type) return VK_ERROR_FORMAT_NOT_SUPPORTED;" in image_query
for create in (create_buffer, create_image):
    assert "if (!host_type)" in create
    assert "return VK_ERROR_INVALID_EXTERNAL_HANDLE;" in create
    assert create.index("if (!host_type)") < create.index("return device->p_vkCreate")
assert "Do not advertise an external Win32 memory bridge absent from OunceVK" in driver
assert "nvk_switch_export_memory" in driver

fixture = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define __SWITCH__ 1
typedef uint32_t UINT;
typedef uint32_t VkExternalMemoryHandleTypeFlagBits;
typedef struct {
    uint32_t externalMemoryFeatures;
    VkExternalMemoryHandleTypeFlagBits compatibleHandleTypes;
    VkExternalMemoryHandleTypeFlagBits exportFromImportedHandleTypes;
} VkExternalMemoryProperties;
typedef struct { VkExternalMemoryProperties externalMemoryProperties; } VkExternalBufferProperties;
typedef struct { VkExternalMemoryHandleTypeFlagBits handleType; } VkPhysicalDeviceExternalBufferInfo;
struct vulkan_physical_device { struct { void *physical_device; } host; };
typedef void (*PFN_vkGetPhysicalDeviceExternalBufferProperties)(
    void *, const VkPhysicalDeviceExternalBufferInfo *, VkExternalBufferProperties *);
#define VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_WIN32_BIT 0x01u
#define VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_WIN32_KMT_BIT 0x02u
#define VK_EXTERNAL_MEMORY_HANDLE_TYPE_D3D11_TEXTURE_BIT 0x04u
#define VK_EXTERNAL_MEMORY_HANDLE_TYPE_D3D11_TEXTURE_KMT_BIT 0x08u
#define VK_EXTERNAL_MEMORY_HANDLE_TYPE_D3D12_HEAP_BIT 0x10u
#define VK_EXTERNAL_MEMORY_HANDLE_TYPE_D3D12_RESOURCE_BIT 0x20u
#define EXTERNAL_MEMORY_WIN32_BITS 0x3fu
#define VK_EXTERNAL_MEMORY_HANDLE_TYPE_HOST_ALLOCATION_BIT_EXT 0x80u
#define VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_FD_BIT 0x100u
#define VK_EXTERNAL_MEMORY_FEATURE_IMPORTABLE_BIT 0x01u
#define VK_EXTERNAL_MEMORY_FEATURE_EXPORTABLE_BIT 0x02u
static VkExternalMemoryHandleTypeFlagBits host_type;
static int host_calls;
static VkExternalMemoryHandleTypeFlagBits get_host_external_memory_type(void) { return host_type; }
static void host_query(void *physical, const VkPhysicalDeviceExternalBufferInfo *info,
                       VkExternalBufferProperties *properties)
{
    assert(physical == (void *)(uintptr_t)0x77);
    assert(info->handleType == host_type);
    host_calls++;
    properties->externalMemoryProperties.externalMemoryFeatures = VK_EXTERNAL_MEMORY_FEATURE_IMPORTABLE_BIT;
}
'''
fixture += "\n" + mapping + "\n" + query
fixture += r'''
int main(void)
{
    struct vulkan_physical_device physical = {.host.physical_device = (void *)(uintptr_t)0x77};
    VkPhysicalDeviceExternalBufferInfo input = {.handleType = VK_EXTERNAL_MEMORY_HANDLE_TYPE_D3D11_TEXTURE_BIT};
    VkExternalBufferProperties properties;
    memset(&properties, 0xcc, sizeof(properties));
    host_type = 0;
    get_physical_device_external_buffer_properties(&physical, &input, &properties, host_query);
    assert(host_calls == 0 && input.handleType == VK_EXTERNAL_MEMORY_HANDLE_TYPE_D3D11_TEXTURE_BIT);
    assert(properties.externalMemoryProperties.externalMemoryFeatures == 0);
    assert(properties.externalMemoryProperties.compatibleHandleTypes == 0);
    assert(properties.externalMemoryProperties.exportFromImportedHandleTypes == 0);

    host_type = VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_FD_BIT;
    memset(&properties, 0, sizeof(properties));
    input.handleType = VK_EXTERNAL_MEMORY_HANDLE_TYPE_D3D11_TEXTURE_BIT;
    get_physical_device_external_buffer_properties(&physical, &input, &properties, host_query);
    assert(host_calls == 1 && input.handleType == host_type);
    assert(properties.externalMemoryProperties.compatibleHandleTypes ==
           VK_EXTERNAL_MEMORY_HANDLE_TYPE_D3D11_TEXTURE_BIT);
    assert(properties.externalMemoryProperties.exportFromImportedHandleTypes ==
           VK_EXTERNAL_MEMORY_HANDLE_TYPE_D3D11_TEXTURE_BIT);
    assert(properties.externalMemoryProperties.externalMemoryFeatures ==
           VK_EXTERNAL_MEMORY_FEATURE_IMPORTABLE_BIT);

    host_type = VK_EXTERNAL_MEMORY_HANDLE_TYPE_HOST_ALLOCATION_BIT_EXT;
    input.handleType = VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_WIN32_BIT;
    memset(&properties, 0, sizeof(properties));
    get_physical_device_external_buffer_properties(&physical, &input, &properties, host_query);
    assert(host_calls == 2 && (properties.externalMemoryProperties.externalMemoryFeatures &
           (VK_EXTERNAL_MEMORY_FEATURE_IMPORTABLE_BIT | VK_EXTERNAL_MEMORY_FEATURE_EXPORTABLE_BIT)) ==
           (VK_EXTERNAL_MEMORY_FEATURE_IMPORTABLE_BIT | VK_EXTERNAL_MEMORY_FEATURE_EXPORTABLE_BIT));
    puts("NX external memory: OunceVK unsupported handles report zero; mapped host types work PASS");
    return 0;
}
'''
compiler = os.environ.get("CC") or shutil.which("gcc") or shutil.which("clang")
if not compiler:
    raise RuntimeError("host C compiler required")
with tempfile.TemporaryDirectory(prefix="nx2-external-interop-") as temp:
    c = Path(temp) / "interop.c"
    executable = Path(temp) / ("interop.exe" if os.name == "nt" else "interop")
    c.write_text(fixture)
    subprocess.run([compiler, "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                    str(c), "-o", str(executable)], check=True)
    subprocess.run([str(executable)], check=True)
