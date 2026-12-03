/* SPDX-License-Identifier: MIT
 * Windows Vulkan WSI smoke: genuine PE32/PE32+ Win32 surface, device, swapchain,
 * queue submission, clear-color commands, acquisition/presentation/recreation.
 * No CRT, fake renderer or host-side Vulkan injection. Vulkan entry points
 * are loaded from the Windows Vulkan loader at run time.
 */
#define WIN32_LEAN_AND_MEAN
#define VK_USE_PLATFORM_WIN32_KHR
#define VK_NO_PROTOTYPES
#include <windows.h>
#include "deps/SDL2/src/video/khronos/vulkan/vulkan.h"

#ifdef _WIN64
#define NX_LOG_NAME "C:\\autorun-nx2-pe64-vulkan.log"
#else
#define NX_LOG_NAME "C:\\autorun-nx2-pe32-vulkan.log"
#endif

static const char filename[] = NX_LOG_NAME;
static const char *volatile relocated_filename = filename;
static HANDLE output = INVALID_HANDLE_VALUE;
static volatile BOOL quit_requested;

static PFN_vkGetInstanceProcAddr get_instance;
static PFN_vkGetDeviceProcAddr get_device;
static PFN_vkDestroyInstance destroy_instance;
static PFN_vkDestroySurfaceKHR destroy_surface;
static PFN_vkDestroyDevice destroy_device;
static PFN_vkGetDeviceQueue get_queue;
static PFN_vkGetPhysicalDeviceSurfaceCapabilitiesKHR get_surface_caps;
static PFN_vkGetPhysicalDeviceSurfaceFormatsKHR get_surface_formats;
static PFN_vkCreateSwapchainKHR create_swapchain;
static PFN_vkDestroySwapchainKHR destroy_swapchain;
static PFN_vkGetSwapchainImagesKHR get_images;
static PFN_vkAcquireNextImageKHR acquire_image;
static PFN_vkQueuePresentKHR present;
static PFN_vkCreateCommandPool create_pool;
static PFN_vkDestroyCommandPool destroy_pool;
static PFN_vkAllocateCommandBuffers alloc_commands;
static PFN_vkResetCommandBuffer reset_command;
static PFN_vkBeginCommandBuffer begin_command;
static PFN_vkEndCommandBuffer end_command;
static PFN_vkCmdPipelineBarrier pipeline_barrier;
static PFN_vkCmdClearColorImage clear_color;
static PFN_vkCreateSemaphore create_semaphore;
static PFN_vkDestroySemaphore destroy_semaphore;
static PFN_vkDeviceWaitIdle device_idle;
static PFN_vkCreateFence create_fence;
static PFN_vkDestroyFence destroy_fence;
static PFN_vkWaitForFences wait_fences;
static PFN_vkResetFences reset_fences;
static PFN_vkQueueSubmit submit;

static VkInstance instance;
static VkSurfaceKHR surface;
static VkPhysicalDevice physical;
static VkDevice device;
static VkQueue queue;
static VkSwapchainKHR swapchain;
static VkCommandPool pool;
static VkCommandBuffer commands[16];
static VkSemaphore image_ready, render_done[16];
static VkFence submission_fences[16];
static VkImage images[16];
static uint32_t image_count, queue_index;
static unsigned char submission_pending[16];
/* Unextended Vulkan cannot supply a presentation-completion fence. When a
 * swapchain is replaced, keep its present-wait semaphores and swapchain alive
 * until an image from the replacement has completed a presentation and has
 * subsequently been acquired again. Earlier retired generations follow it. */
struct retired_swapchain
{
    VkSwapchainKHR handle;
    VkSemaphore render_done[16];
};
static struct retired_swapchain retired[256];
static uint32_t retired_count;
static uint32_t first_present_index = UINT32_MAX;
static BOOL first_present_pending;
/* Windows x86 emits a compiler float marker even without CRT dependencies. */
int _fltused = 0;
/* Keep the 128 Vulkan extension records out of Nx2Main's guarded Win32 stack. */
static VkExtensionProperties extensions[128];

static int same(const char *a, const char *b)
{
    while (*a && *a == *b) { ++a; ++b; }
    return *a == *b;
}

static unsigned int add_text(char *line, unsigned int n, const char *text)
{
    while (*text) line[n++] = *text++;
    return n;
}

static unsigned int add_number(char *line, unsigned int n, uint32_t value)
{
    char digits[16];
    unsigned int i = 0;
    do { digits[i++] = (char)('0' + value % 10); value /= 10; } while (value);
    while (i) line[n++] = digits[--i];
    return n;
}

static void record(const char *what, int32_t result, uint32_t value)
{
    char line[192];
    DWORD written = 0;
    unsigned int size = add_text(line, 0, what);
    line[size++] = ' ';
    if (result < 0) { line[size++] = '-'; result = -(int64_t)result; }
    size = add_number(line, size, (uint32_t)result);
    line[size++] = ' ';
    size = add_number(line, size, value);
    line[size++] = '\r';
    line[size++] = '\n';
    if (output != INVALID_HANDLE_VALUE && (!WriteFile(output, line, size, &written, NULL) || written != size))
        ExitProcess(85);
}

__declspec(noreturn) static void failure(const char *where, VkResult result)
{
    record(where, (int32_t)result, 0);
    ExitProcess(40);
}

static LRESULT CALLBACK window_proc(HWND hwnd, UINT msg, WPARAM wparam, LPARAM lparam)
{
    if (msg == WM_CLOSE || msg == WM_DESTROY || (msg == WM_KEYDOWN && wparam == VK_ESCAPE))
        quit_requested = TRUE;
    return DefWindowProcA(hwnd, msg, wparam, lparam);
}

#define FETCH_INSTANCE(field, name) do { field = (PFN_##name)get_instance(instance, #name); \
                                         if (!(field)) failure("missing_instance_" #name, VK_ERROR_EXTENSION_NOT_PRESENT); } while (0)
#define FETCH_DEVICE(field, name) do { field = (PFN_##name)get_device(device, #name); \
                                       if (!(field)) failure("missing_device_" #name, VK_ERROR_EXTENSION_NOT_PRESENT); } while (0)

static uint32_t choose_alpha(VkCompositeAlphaFlagsKHR flags)
{
    const VkCompositeAlphaFlagBitsKHR options[] = {
        VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR, VK_COMPOSITE_ALPHA_PRE_MULTIPLIED_BIT_KHR,
        VK_COMPOSITE_ALPHA_POST_MULTIPLIED_BIT_KHR, VK_COMPOSITE_ALPHA_INHERIT_BIT_KHR
    };
    for (unsigned int i = 0; i < sizeof(options) / sizeof(options[0]); ++i)
        if (flags & options[i]) return options[i];
    return 0;
}

static void prepare_swapchain(HWND hwnd)
{
    VkSurfaceCapabilitiesKHR caps;
    VkSurfaceFormatKHR formats[32];
    RECT client = {0};
    VkSwapchainCreateInfoKHR info = { .sType = VK_STRUCTURE_TYPE_SWAPCHAIN_CREATE_INFO_KHR };
    VkSwapchainKHR old = swapchain;
    VkResult result;
    uint32_t count = 32, minimum, alpha;

    if ((result = get_surface_caps(physical, surface, &caps)) != VK_SUCCESS) failure("surface_capabilities", result);
    if ((result = get_surface_formats(physical, surface, &count, formats)) != VK_SUCCESS)
        failure("surface_formats", result);
    if (count > 32) count = 32;
    if (!count) failure("no_surface_formats", VK_ERROR_FORMAT_NOT_SUPPORTED);
    if (!(caps.supportedUsageFlags & VK_IMAGE_USAGE_TRANSFER_DST_BIT))
        failure("no_swapchain_transfer_destination", VK_ERROR_FEATURE_NOT_PRESENT);
    alpha = choose_alpha(caps.supportedCompositeAlpha);
    if (!alpha) failure("no_surface_composite_alpha", VK_ERROR_FEATURE_NOT_PRESENT);
    minimum = caps.minImageCount < 2 ? 2 : caps.minImageCount;
    if (caps.maxImageCount && minimum > caps.maxImageCount) minimum = caps.maxImageCount;
    if (minimum > 16) failure("swapchain_image_limit", VK_ERROR_TOO_MANY_OBJECTS);

    info.surface = surface;
    info.minImageCount = minimum;
    info.imageFormat = formats[0].format == VK_FORMAT_UNDEFINED ? VK_FORMAT_B8G8R8A8_UNORM : formats[0].format;
    info.imageColorSpace = formats[0].colorSpace;
    info.imageExtent = caps.currentExtent;
    if (info.imageExtent.width == UINT32_MAX || info.imageExtent.height == UINT32_MAX)
    {
        if (!GetClientRect(hwnd, &client)) failure("swapchain_client_rect", VK_ERROR_SURFACE_LOST_KHR);
        if (info.imageExtent.width == UINT32_MAX) info.imageExtent.width = client.right - client.left;
        if (info.imageExtent.height == UINT32_MAX) info.imageExtent.height = client.bottom - client.top;
    }
    if (info.imageExtent.width < caps.minImageExtent.width) info.imageExtent.width = caps.minImageExtent.width;
    if (info.imageExtent.height < caps.minImageExtent.height) info.imageExtent.height = caps.minImageExtent.height;
    if (info.imageExtent.width > caps.maxImageExtent.width) info.imageExtent.width = caps.maxImageExtent.width;
    if (info.imageExtent.height > caps.maxImageExtent.height) info.imageExtent.height = caps.maxImageExtent.height;
    info.imageArrayLayers = 1;
    info.imageUsage = VK_IMAGE_USAGE_TRANSFER_DST_BIT;
    info.imageSharingMode = VK_SHARING_MODE_EXCLUSIVE;
    info.preTransform = caps.currentTransform;
    info.compositeAlpha = alpha;
    info.presentMode = VK_PRESENT_MODE_FIFO_KHR;
    info.clipped = VK_TRUE;
    info.oldSwapchain = old;
    {
        VkSwapchainKHR next;
        if ((result = create_swapchain(device, &info, NULL, &next)) != VK_SUCCESS)
            failure("swapchain_create", result);
        swapchain = next;
    }
    image_count = 16;
    if ((result = get_images(device, swapchain, &image_count, images)) != VK_SUCCESS || !image_count || image_count > 16)
        failure("swapchain_images", result == VK_SUCCESS ? VK_ERROR_INITIALIZATION_FAILED : result);
    if (old)
    {
        struct retired_swapchain *entry;
        if (retired_count == sizeof(retired) / sizeof(retired[0]))
            failure("retired_swapchain_limit", VK_ERROR_TOO_MANY_OBJECTS);
        entry = &retired[retired_count++];
        entry->handle = old;
        for (uint32_t i = 0; i < 16; ++i)
        {
            entry->render_done[i] = render_done[i];
            render_done[i] = VK_NULL_HANDLE;
        }
    }
    first_present_index = UINT32_MAX;
    first_present_pending = FALSE;
    record("swapchain_extent", (int32_t)info.imageExtent.width, info.imageExtent.height);
    record("swapchain_images", (int32_t)image_count, minimum);
}

static void retire_swapchain(void)
{
    VkResult result;
    if ((result = device_idle(device)) != VK_SUCCESS) failure("device_idle_recreate", result);
    /* Submitted command buffers are idle now. Presentation waits can continue
     * beyond device idle, so defer old swapchain and semaphore destruction. */
    for (uint32_t i = 0; i < 16; ++i)
    {
        if (submission_pending[i])
        {
            if ((result = wait_fences(device, 1, &submission_fences[i], VK_TRUE, 5000000000ULL)) != VK_SUCCESS)
                failure("submission_fence_recreate", result);
            submission_pending[i] = 0;
        }
    }
}

static void release_retired_swapchains(void)
{
    for (uint32_t j = 0; j < retired_count; ++j)
    {
        for (uint32_t i = 0; i < 16; ++i)
            if (retired[j].render_done[i]) destroy_semaphore(device, retired[j].render_done[i], NULL);
        destroy_swapchain(device, retired[j].handle, NULL);
    }
    retired_count = 0;
}

/* Only called after a submission fence proves that its wait on the newly
 * acquired image semaphore has completed. Reacquiring the first image that
 * was presented by this swapchain retires earlier presentation generations. */
static void reclaim_retired_after_acquire(uint32_t index)
{
    if (!first_present_pending || index != first_present_index) return;
    release_retired_swapchains();
    first_present_pending = FALSE;
}

static void initialize_swapchain_semaphores(void)
{
    VkSemaphoreCreateInfo info = { .sType = VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO };
    VkResult result;
    for (uint32_t i = 0; i < 16; ++i)
    {
        if (!render_done[i])
            if ((result = create_semaphore(device, &info, NULL, &render_done[i])) != VK_SUCCESS)
                failure("recreate_render_semaphore", result);
    }
}

static void render_frame(uint32_t frame, uint32_t index)
{
    VkCommandBufferBeginInfo begin = { .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO };
    VkImageMemoryBarrier barrier = { .sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER };
    VkImageSubresourceRange range = { VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1 };
    VkClearColorValue color = { .float32 = {0, 0, 0, 1} };
    VkResult result;

    VkCommandBuffer command = commands[index];
    if ((result = reset_command(command, 0)) != VK_SUCCESS) failure("command_reset", result);
    if ((result = begin_command(command, &begin)) != VK_SUCCESS) failure("command_begin", result);
    barrier.srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    barrier.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    barrier.image = images[index];
    barrier.subresourceRange = range;
    /* Previous contents are intentionally discarded, including on a reused
     * swapchain image. UNDEFINED avoids depending on present layout history. */
    barrier.oldLayout = VK_IMAGE_LAYOUT_UNDEFINED;
    barrier.newLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
    barrier.dstAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
    pipeline_barrier(command, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT,
                     0, 0, NULL, 0, NULL, 1, &barrier);
    color.float32[0] = (float)(frame % 97u) / 96.0f;
    color.float32[1] = (float)((frame * 3u) % 101u) / 100.0f;
    color.float32[2] = (float)((frame * 7u) % 103u) / 102.0f;
    clear_color(command, images[index], VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, &color, 1, &range);
    barrier.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
    barrier.dstAccessMask = 0;
    barrier.oldLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
    barrier.newLayout = VK_IMAGE_LAYOUT_PRESENT_SRC_KHR;
    pipeline_barrier(command, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,
                     0, 0, NULL, 0, NULL, 1, &barrier);
    if ((result = end_command(command)) != VK_SUCCESS) failure("command_end", result);
}

/* Finish the acquire/submit/present sequence for one image. The submission
 * fence protects both its command buffer and reuse of the acquire semaphore.
 * The present semaphore is indexed by the image and cannot be reused until
 * that same swapchain image is reacquired. */
static VkResult present_acquired_frame(uint32_t frame, uint32_t index)
{
    VkPipelineStageFlags wait_stage = VK_PIPELINE_STAGE_TRANSFER_BIT;
    VkSubmitInfo submit_info = { .sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
                                 .waitSemaphoreCount = 1, .pWaitSemaphores = &image_ready,
                                 .pWaitDstStageMask = &wait_stage,
                                 .commandBufferCount = 1, .pCommandBuffers = &commands[index],
                                 .signalSemaphoreCount = 1, .pSignalSemaphores = &render_done[index] };
    VkPresentInfoKHR present_info = { .sType = VK_STRUCTURE_TYPE_PRESENT_INFO_KHR,
                                     .waitSemaphoreCount = 1, .pWaitSemaphores = &render_done[index],
                                     .swapchainCount = 1, .pSwapchains = &swapchain,
                                     .pImageIndices = &index };
    VkResult result;

    if (submission_pending[index])
    {
        if ((result = wait_fences(device, 1, &submission_fences[index], VK_TRUE, 5000000000ULL)) != VK_SUCCESS)
            failure("submission_fence_wait", result);
        submission_pending[index] = 0;
    }
    if ((result = reset_fences(device, 1, &submission_fences[index])) != VK_SUCCESS)
        failure("submission_fence_reset", result);
    render_frame(frame, index);
    if ((result = submit(queue, 1, &submit_info, submission_fences[index])) != VK_SUCCESS)
        failure("queue_submit", result);
    submission_pending[index] = 1;
    if ((result = wait_fences(device, 1, &submission_fences[index], VK_TRUE, 5000000000ULL)) != VK_SUCCESS)
        failure("submission_fence_after_submit", result);
    submission_pending[index] = 0;

    /* This submit consumed the successful acquisition. When it reacquired the
     * first image presented by the current chain, earlier generations are
     * no longer in use by presentation. */
    reclaim_retired_after_acquire(index);
    result = present(queue, &present_info);
    if (result != VK_SUCCESS && result != VK_SUBOPTIMAL_KHR && result != VK_ERROR_OUT_OF_DATE_KHR)
        failure("queue_present", result);
    if (first_present_index == UINT32_MAX && result >= VK_SUCCESS)
    {
        first_present_index = index;
        first_present_pending = TRUE;
    }
    return result;
}

void Nx2Main(void)
{
    HMODULE vulkan;
    HINSTANCE program = GetModuleHandleA(NULL);
    WNDCLASSA cls = {0};
    HWND hwnd;
    MSG msg;
    PFN_vkCreateInstance make_instance;
    PFN_vkEnumerateInstanceExtensionProperties instance_extensions;
    PFN_vkEnumeratePhysicalDevices enumerate_devices;
    PFN_vkGetPhysicalDeviceQueueFamilyProperties queue_families;
    PFN_vkGetPhysicalDeviceSurfaceSupportKHR surface_support;
    PFN_vkCreateWin32SurfaceKHR make_surface;
    PFN_vkCreateDevice make_device;
    PFN_vkEnumerateDeviceExtensionProperties device_extensions;
    VkApplicationInfo app = { .sType = VK_STRUCTURE_TYPE_APPLICATION_INFO,
                              .pApplicationName = "NX2 Windows Vulkan frame probe",
                              .apiVersion = VK_API_VERSION_1_0 };
    const char *needed_extensions[] = {VK_KHR_SURFACE_EXTENSION_NAME, VK_KHR_WIN32_SURFACE_EXTENSION_NAME};
    VkInstanceCreateInfo instance_info = { .sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,
                                           .pApplicationInfo = &app,
                                           .enabledExtensionCount = 2,
                                           .ppEnabledExtensionNames = needed_extensions };
    VkPhysicalDevice devices[16];
    VkQueueFamilyProperties families[32];
    VkDeviceQueueCreateInfo queue_info = { .sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO };
    const char *device_ext = VK_KHR_SWAPCHAIN_EXTENSION_NAME;
    VkDeviceCreateInfo device_info = { .sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,
                                       .queueCreateInfoCount = 1, .pQueueCreateInfos = &queue_info,
                                       .enabledExtensionCount = 1, .ppEnabledExtensionNames = &device_ext };
    VkWin32SurfaceCreateInfoKHR surface_info = { .sType = VK_STRUCTURE_TYPE_WIN32_SURFACE_CREATE_INFO_KHR };
    VkCommandPoolCreateInfo pool_info = { .sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
                                          .flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT };
    VkCommandBufferAllocateInfo allocate_info = { .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
                                                   .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY,
                                                   .commandBufferCount = 16 };
    VkFenceCreateInfo fence_info = { .sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO,
                                     .flags = VK_FENCE_CREATE_SIGNALED_BIT };
    VkResult result;
    VkBool32 supported = VK_FALSE;
    uint32_t count, frame, frames_presented = 0, recreates = 0, suboptimal = 0;
    int found = 0;
    float priority = 1.0f;

    output = CreateFileA(relocated_filename, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (output == INVALID_HANDLE_VALUE) ExitProcess(20);
    record("start_ptr_bits", (int)(sizeof(void *) * 8), 0);
    cls.lpfnWndProc = window_proc;
    cls.hInstance = program;
    cls.lpszClassName = "NX2GuestVulkanSurface";
    if (!RegisterClassA(&cls)) failure("win32_register_class", VK_ERROR_INITIALIZATION_FAILED);
    hwnd = CreateWindowExA(0, cls.lpszClassName, "Autorun NX2 Windows Vulkan guest",
                           WS_OVERLAPPEDWINDOW, 50, 50, 640, 400, NULL, NULL, program, NULL);
    if (!hwnd) failure("win32_create_window", VK_ERROR_INITIALIZATION_FAILED);
    ShowWindow(hwnd, SW_SHOW);
    UpdateWindow(hwnd);
    record("window_created", 640, 400);
    vulkan = LoadLibraryA("vulkan-1.dll");
    if (!vulkan) failure("missing_vulkan_loader", VK_ERROR_INITIALIZATION_FAILED);
    get_instance = (PFN_vkGetInstanceProcAddr)GetProcAddress(vulkan, "vkGetInstanceProcAddr");
    if (!get_instance) failure("missing_vkGetInstanceProcAddr", VK_ERROR_INITIALIZATION_FAILED);
    make_instance = (PFN_vkCreateInstance)get_instance(NULL, "vkCreateInstance");
    instance_extensions = (PFN_vkEnumerateInstanceExtensionProperties)get_instance(NULL, "vkEnumerateInstanceExtensionProperties");
    if (!make_instance || !instance_extensions) failure("missing_instance_entry", VK_ERROR_INITIALIZATION_FAILED);
    count = 128;
    if ((result = instance_extensions(NULL, &count, extensions)) != VK_SUCCESS && result != VK_INCOMPLETE)
        failure("enumerate_instance_extensions", result);
    if (count > 128) count = 128;
    for (uint32_t want = 0; want < 2; want++)
    {
        found = 0;
        for (uint32_t i = 0; i < count; i++) if (same(extensions[i].extensionName, needed_extensions[want])) found = 1;
        if (!found) failure("missing_win32_surface_extension", VK_ERROR_EXTENSION_NOT_PRESENT);
    }
    if ((result = make_instance(&instance_info, NULL, &instance)) != VK_SUCCESS) failure("instance_create", result);
    FETCH_INSTANCE(destroy_instance, vkDestroyInstance);
    FETCH_INSTANCE(destroy_surface, vkDestroySurfaceKHR);
    FETCH_INSTANCE(enumerate_devices, vkEnumeratePhysicalDevices);
    FETCH_INSTANCE(queue_families, vkGetPhysicalDeviceQueueFamilyProperties);
    FETCH_INSTANCE(surface_support, vkGetPhysicalDeviceSurfaceSupportKHR);
    FETCH_INSTANCE(make_surface, vkCreateWin32SurfaceKHR);
    FETCH_INSTANCE(make_device, vkCreateDevice);
    FETCH_INSTANCE(device_extensions, vkEnumerateDeviceExtensionProperties);
    FETCH_INSTANCE(get_surface_caps, vkGetPhysicalDeviceSurfaceCapabilitiesKHR);
    FETCH_INSTANCE(get_surface_formats, vkGetPhysicalDeviceSurfaceFormatsKHR);
    FETCH_INSTANCE(get_device, vkGetDeviceProcAddr);

    surface_info.hinstance = program;
    surface_info.hwnd = hwnd;
    if ((result = make_surface(instance, &surface_info, NULL, &surface)) != VK_SUCCESS)
        failure("win32_surface_create", result);
    record("win32_surface_created", 0, 0);

    count = 16;
    found = 0;
    if ((result = enumerate_devices(instance, &count, devices)) != VK_SUCCESS || !count)
        failure("physical_devices", result == VK_SUCCESS ? VK_ERROR_INITIALIZATION_FAILED : result);
    if (count > 16) count = 16;
    for (uint32_t dev = 0; dev < count && !found; ++dev)
    {
        uint32_t family_count = 32, extension_count = 128;
        VkResult support_result;

        physical = devices[dev];
        queue_families(physical, &family_count, families);
        if (family_count > 32) family_count = 32;
        if ((support_result = device_extensions(physical, NULL, &extension_count, extensions)) != VK_SUCCESS &&
            support_result != VK_INCOMPLETE) continue;
        if (extension_count > 128) extension_count = 128;
        int has_swapchain = 0;
        for (uint32_t e = 0; e < extension_count; e++)
            if (same(extensions[e].extensionName, device_ext)) has_swapchain = 1;
        if (!has_swapchain) continue;
        for (uint32_t family = 0; family < family_count; ++family)
        {
            supported = VK_FALSE;
            if (!(families[family].queueFlags & VK_QUEUE_GRAPHICS_BIT)) continue;
            if (surface_support(physical, family, surface, &supported) != VK_SUCCESS || !supported) continue;
            queue_index = family;
            found = 1;
            break;
        }
    }
    if (!found) failure("no_present_queue_or_swapchain", VK_ERROR_FEATURE_NOT_PRESENT);
    queue_info.queueFamilyIndex = queue_index;
    queue_info.queueCount = 1;
    queue_info.pQueuePriorities = &priority;
    if ((result = make_device(physical, &device_info, NULL, &device)) != VK_SUCCESS)
        failure("device_create", result);
    record("device_created_queue", 0, queue_index);

    FETCH_DEVICE(destroy_device, vkDestroyDevice);
    FETCH_DEVICE(get_queue, vkGetDeviceQueue);
    FETCH_DEVICE(create_swapchain, vkCreateSwapchainKHR);
    FETCH_DEVICE(destroy_swapchain, vkDestroySwapchainKHR);
    FETCH_DEVICE(get_images, vkGetSwapchainImagesKHR);
    FETCH_DEVICE(acquire_image, vkAcquireNextImageKHR);
    FETCH_DEVICE(present, vkQueuePresentKHR);
    FETCH_DEVICE(create_pool, vkCreateCommandPool);
    FETCH_DEVICE(destroy_pool, vkDestroyCommandPool);
    FETCH_DEVICE(alloc_commands, vkAllocateCommandBuffers);
    FETCH_DEVICE(reset_command, vkResetCommandBuffer);
    FETCH_DEVICE(begin_command, vkBeginCommandBuffer);
    FETCH_DEVICE(end_command, vkEndCommandBuffer);
    FETCH_DEVICE(pipeline_barrier, vkCmdPipelineBarrier);
    FETCH_DEVICE(clear_color, vkCmdClearColorImage);
    FETCH_DEVICE(create_semaphore, vkCreateSemaphore);
    FETCH_DEVICE(destroy_semaphore, vkDestroySemaphore);
    FETCH_DEVICE(create_fence, vkCreateFence);
    FETCH_DEVICE(destroy_fence, vkDestroyFence);
    FETCH_DEVICE(wait_fences, vkWaitForFences);
    FETCH_DEVICE(reset_fences, vkResetFences);
    FETCH_DEVICE(device_idle, vkDeviceWaitIdle);
    FETCH_DEVICE(submit, vkQueueSubmit);
    get_queue(device, queue_index, 0, &queue);
    if (!queue) failure("device_queue_missing", VK_ERROR_INITIALIZATION_FAILED);

    pool_info.queueFamilyIndex = queue_index;
    if ((result = create_pool(device, &pool_info, NULL, &pool)) != VK_SUCCESS)
        failure("command_pool_create", result);
    allocate_info.commandPool = pool;
    if ((result = alloc_commands(device, &allocate_info, commands)) != VK_SUCCESS)
        failure("command_buffer_allocate", result);
    for (uint32_t i = 0; i < 16; ++i)
    {
        if ((result = create_fence(device, &fence_info, NULL, &submission_fences[i])) != VK_SUCCESS)
            failure("submission_fence_create", result);
    }
    {
        VkSemaphoreCreateInfo acquire_info = { .sType = VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO };
        if ((result = create_semaphore(device, &acquire_info, NULL, &image_ready)) != VK_SUCCESS)
            failure("image_semaphore_create", result);
    }
    prepare_swapchain(hwnd);
    initialize_swapchain_semaphores();

    for (frame = 0; frame < 240 && !quit_requested; ++frame)
    {
        uint32_t image_index = 0;
        while (PeekMessageA(&msg, NULL, 0, 0, PM_REMOVE))
        {
            TranslateMessage(&msg);
            DispatchMessageA(&msg);
        }
        if (quit_requested) break;
        if (frame == 120)
        {
            /* Explicit swapchain recreation exercises the real Win32 surface
             * lifecycle, even on a display with a constant native extent. */
            SetWindowPos(hwnd, NULL, 0, 0, 720, 480, SWP_NOMOVE | SWP_NOZORDER);
            retire_swapchain();
            prepare_swapchain(hwnd);
            initialize_swapchain_semaphores();
            recreates++;
            record("swapchain_recreated", 0, recreates);
        }
        result = acquire_image(device, swapchain, 5000000000ULL, image_ready, VK_NULL_HANDLE, &image_index);
        if (result == VK_ERROR_OUT_OF_DATE_KHR)
        {
            retire_swapchain();
            prepare_swapchain(hwnd);
            initialize_swapchain_semaphores();
            recreates++;
            record("swapchain_recreated", 0, recreates);
            continue;
        }
        if (result != VK_SUCCESS && result != VK_SUBOPTIMAL_KHR) failure("acquire_image", result);
        if (image_index >= image_count) failure("acquired_image_out_of_range", VK_ERROR_INITIALIZATION_FAILED);
        /* One frame in flight deliberately keeps the acquire semaphore safe
         * for the next frame without a second frame-slot ring. */
        result = present_acquired_frame(frame, image_index);
        if (result == VK_ERROR_OUT_OF_DATE_KHR)
        {
            retire_swapchain();
            prepare_swapchain(hwnd);
            initialize_swapchain_semaphores();
            recreates++;
            record("swapchain_recreated", (int32_t)result, recreates);
        }
        else
        {
            frames_presented++;
            /* SUBOPTIMAL means the frame was displayed. On a fixed-size VI
             * surface Wine may return it every frame; rebuilding indefinitely
             * cannot resolve a persistent client-vs-display size mismatch. */
            if (result == VK_SUBOPTIMAL_KHR && !(suboptimal++ % 30))
                record("present_suboptimal", result, suboptimal);
        }
        if (!(frame % 30)) record("submitted_presented_frame", (int32_t)frames_presented, image_index);
        Sleep(16);
    }

    record("completed_frames_recreates", (int32_t)frames_presented, recreates);
    retire_swapchain();
    /* No present-completion fence is available in the required Vulkan 1.0
     * configuration. vkDeviceWaitIdle only proves submissions have finished;
     * it does NOT prove that the final present released its wait semaphore.
     * Leave all remaining Vulkan objects and the HWND to process teardown.
     * Recreated swapchains are freed earlier after proven reacquisition. */
    record("shutdown_deferred_present_resources", (int32_t)retired_count, image_count);
    if (!CloseHandle(output)) ExitProcess(86);
    ExitProcess(frames_presented >= 60 && recreates >= 1 ? 0 : 41);
}
