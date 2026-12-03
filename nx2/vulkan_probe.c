/* SPDX-License-Identifier: MIT
 * Real Switch 2 OunceVK Vulkan capability probe. No synthetic GPU results.
 * The actual Vulkan calls happen only when run on physical hardware.
 */
#include <switch.h>
#include <vulkan/vulkan.h>

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/stat.h>

static FILE *log_file;

static void report(const char *format, ...)
{
    va_list args, copy;
    va_start(args, format);
    va_copy(copy, args);
    vprintf(format, args);
    putchar('\n');
    fflush(stdout);
    if (log_file)
    {
        vfprintf(log_file, format, copy);
        fputc('\n', log_file);
        fflush(log_file);
    }
    va_end(copy);
    va_end(args);
}

static void inspect_device(VkPhysicalDevice device)
{
    VkPhysicalDeviceProperties props;
    vkGetPhysicalDeviceProperties(device, &props);
    report("[GPU] device=%s vendor=%04x id=%04x api=%u.%u.%u",
           props.deviceName, props.vendorID, props.deviceID,
           VK_VERSION_MAJOR(props.apiVersion),
           VK_VERSION_MINOR(props.apiVersion),
           VK_VERSION_PATCH(props.apiVersion));
    uint32_t count = 0;
    VkResult rc = vkEnumerateDeviceExtensionProperties(device, NULL, &count, NULL);
    report("[GPU] enumerate-device-extensions result=%d count=%u", rc, count);
    if (rc != VK_SUCCESS || !count) return;
    VkExtensionProperties *exts = calloc(count, sizeof(*exts));
    if (!exts)
    {
        report("[GPU] out of memory while listing extensions");
        return;
    }
    rc = vkEnumerateDeviceExtensionProperties(device, NULL, &count, exts);
    report("[GPU] device-extensions result=%d", rc);
    if (rc == VK_SUCCESS || rc == VK_INCOMPLETE)
        for (uint32_t i = 0; i < count; ++i)
            report("[GPU] device-ext %s version=%u", exts[i].extensionName, exts[i].specVersion);
    free(exts);
}

static void inspect_vulkan(void)
{
    uint32_t count = 0;
    VkResult rc = vkEnumerateInstanceExtensionProperties(NULL, &count, NULL);
    report("[VULKAN] instance extensions result=%d count=%u", rc, count);
    if (rc != VK_SUCCESS) return;
    VkExtensionProperties *exts = count ? calloc(count, sizeof(*exts)) : NULL;
    if (count && !exts)
    {
        report("[VULKAN] out of memory while listing extensions");
        return;
    }
    rc = vkEnumerateInstanceExtensionProperties(NULL, &count, exts);
    report("[VULKAN] extensions query result=%d", rc);
    if (rc == VK_SUCCESS || rc == VK_INCOMPLETE)
        for (uint32_t i = 0; i < count; ++i)
            report("[VULKAN] instance-ext %s version=%u", exts[i].extensionName, exts[i].specVersion);
    free(exts);
    if (rc != VK_SUCCESS) return;

    const VkApplicationInfo application = {
        .sType = VK_STRUCTURE_TYPE_APPLICATION_INFO,
        .pApplicationName = "Autorun NX2 Vulkan Probe",
        .applicationVersion = VK_MAKE_VERSION(0, 1, 0),
        .pEngineName = "OunceVK",
        .engineVersion = VK_MAKE_VERSION(0, 1, 0),
        .apiVersion = VK_API_VERSION_1_0,
    };
    const VkInstanceCreateInfo create = {
        .sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,
        .pApplicationInfo = &application,
    };
    VkInstance instance = VK_NULL_HANDLE;
    rc = vkCreateInstance(&create, NULL, &instance);
    report("[VULKAN] vkCreateInstance result=%d instance=%p", rc, (void *)instance);
    if (rc != VK_SUCCESS) return;
    count = 0;
    rc = vkEnumeratePhysicalDevices(instance, &count, NULL);
    report("[VULKAN] physical devices result=%d count=%u", rc, count);
    if (rc == VK_SUCCESS && count)
    {
        VkPhysicalDevice *devices = calloc(count, sizeof(*devices));
        if (devices)
        {
            rc = vkEnumeratePhysicalDevices(instance, &count, devices);
            report("[VULKAN] physical device query result=%d", rc);
            if (rc == VK_SUCCESS || rc == VK_INCOMPLETE)
                for (uint32_t i = 0; i < count; ++i) inspect_device(devices[i]);
            free(devices);
        }
        else report("[VULKAN] out of memory while querying devices");
    }
    vkDestroyInstance(instance, NULL);
    report("[VULKAN] vkDestroyInstance completed");
    report("[VULKAN] surface/presentation/DXVK/VKD3D=NOT_TESTED");
}

int main(void)
{
    consoleInit(NULL);
    Result sd = fsdevMountSdmc();
    if (R_SUCCEEDED(sd))
    {
        mkdir("sdmc:/switch/autorun-nx2", 0777);
        mkdir("sdmc:/switch/autorun-nx2/logs", 0777);
        log_file = fopen("sdmc:/switch/autorun-nx2/logs/ouncevk-probe.log", "w");
    }
    report("Autorun NX2 OunceVK capability probe (hardware-only results)");
    report("[FS] sdmc=0x%08x log=%s", sd, log_file ? "open" : "unavailable");
    inspect_vulkan();
    report("[END] Press PLUS to exit.");
    PadState pad;
    padConfigureInput(1, HidNpadStyleSet_NpadStandard);
    padInitializeDefault(&pad);
    while (appletMainLoop())
    {
        padUpdate(&pad);
        consoleUpdate(NULL);
        if (padGetButtonsDown(&pad) & HidNpadButton_Plus) break;
    }
    if (log_file) fclose(log_file);
    if (R_SUCCEEDED(sd)) fsdevUnmountAll();
    consoleExit(NULL);
    return 0;
}
