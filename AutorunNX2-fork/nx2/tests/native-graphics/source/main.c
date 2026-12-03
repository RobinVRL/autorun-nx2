// SPDX-License-Identifier: MIT
//
// Adapted from ouncebrew/ounce-devkit examples/vulkan-clear (MIT).
// Native diagnostic: direct clear followed by offscreen transfer blit.
// Press + to exit.
//
// The program uses the default NWindow through VK_NN_vi_surface, as on
// Switch 1. It clears each swapchain image with vkCmdClearColorImage, so it
// needs no shaders.
#include <math.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>

#include <switch.h>

#define VK_USE_PLATFORM_VI_NN 1
#include <vulkan/vulkan.h>

#define MAX_IMAGES 8

typedef struct {
    VkInstance instance;
    VkSurfaceKHR surface;
    VkPhysicalDevice physical_device;
    uint32_t queue_family;
    VkDevice device;
    VkQueue queue;
    VkSwapchainKHR swapchain;
    uint32_t image_count;
    VkImage images[MAX_IMAGES];
    VkCommandPool command_pool;
    VkCommandBuffer command_buffer;
    VkSemaphore acquired;
    VkSemaphore rendered;
    VkFence frame_done;
    VkExtent2D extent;
    VkFormat format;
    VkImage offscreen;
    VkDeviceMemory offscreen_memory;
    VkBuffer readback;
    VkDeviceMemory readback_memory;
    VkBool32 coherent;
    VkBool32 transfer_test;
    VkBool32 readback_test;
} Renderer;

// Stops the program with a message if a Vulkan call fails.
static void check(VkResult result, const char *what)
{
    if (result != VK_SUCCESS) {
        printf("%s failed: %d\n", what, result);
        exit(1);
    }
}

static void create_instance(Renderer *r)
{
    const char *extensions[] = {
        VK_KHR_SURFACE_EXTENSION_NAME,
        VK_NN_VI_SURFACE_EXTENSION_NAME,
    };
    const VkApplicationInfo app = {
        .sType = VK_STRUCTURE_TYPE_APPLICATION_INFO,
        .pApplicationName = "vulkan-clear",
        .apiVersion = VK_API_VERSION_1_3,
    };
    const VkInstanceCreateInfo info = {
        .sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,
        .pApplicationInfo = &app,
        .enabledExtensionCount = 2,
        .ppEnabledExtensionNames = extensions,
    };
    check(vkCreateInstance(&info, NULL, &r->instance), "vkCreateInstance");

    const VkViSurfaceCreateInfoNN surface = {
        .sType = VK_STRUCTURE_TYPE_VI_SURFACE_CREATE_INFO_NN,
        .window = nwindowGetDefault(),
    };
    check(vkCreateViSurfaceNN(r->instance, &surface, NULL, &r->surface),
          "vkCreateViSurfaceNN");
}

static void create_device(Renderer *r)
{
    uint32_t count = 1;
    vkEnumeratePhysicalDevices(r->instance, &count, &r->physical_device);
    if (count == 0) {
        printf("No GPU\n");
        exit(1);
    }
    uint32_t families = 0;
    vkGetPhysicalDeviceQueueFamilyProperties(r->physical_device, &families, NULL);
    VkQueueFamilyProperties *props = calloc(families, sizeof(*props));
    if (!props) exit(1);
    vkGetPhysicalDeviceQueueFamilyProperties(r->physical_device, &families, props);
    for (r->queue_family = 0; r->queue_family < families; r->queue_family++) {
        VkBool32 present = VK_FALSE;
        check(vkGetPhysicalDeviceSurfaceSupportKHR(r->physical_device, r->queue_family, r->surface, &present), "surface support");
        if (present && (props[r->queue_family].queueFlags & VK_QUEUE_GRAPHICS_BIT)) break;
    }
    free(props);
    if (r->queue_family == families) { printf("No graphics/present queue\n"); exit(1); }
    VkPhysicalDeviceProperties gpu;
    vkGetPhysicalDeviceProperties(r->physical_device, &gpu);
    printf("GPU: %s; queue=%u\n", gpu.deviceName, r->queue_family);

    const float priority = 1.0f;
    const VkDeviceQueueCreateInfo queue = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,
        .queueFamilyIndex = r->queue_family,
        .queueCount = 1,
        .pQueuePriorities = &priority,
    };
    const char *extensions[] = {VK_KHR_SWAPCHAIN_EXTENSION_NAME};
    const VkDeviceCreateInfo info = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,
        .queueCreateInfoCount = 1,
        .pQueueCreateInfos = &queue,
        .enabledExtensionCount = 1,
        .ppEnabledExtensionNames = extensions,
    };
    check(vkCreateDevice(r->physical_device, &info, NULL, &r->device),
          "vkCreateDevice");
    vkGetDeviceQueue(r->device, r->queue_family, 0, &r->queue);
}

static void create_swapchain(Renderer *r)
{
    VkSurfaceCapabilitiesKHR caps;
    check(vkGetPhysicalDeviceSurfaceCapabilitiesKHR(r->physical_device,
                                                    r->surface, &caps),
          "vkGetPhysicalDeviceSurfaceCapabilitiesKHR");

    uint32_t format_count = 1;
    VkSurfaceFormatKHR format;
    vkGetPhysicalDeviceSurfaceFormatsKHR(r->physical_device, r->surface,
                                         &format_count, &format);

    r->extent = caps.currentExtent;
    r->format = format.format;
    r->readback_test = !!(caps.supportedUsageFlags & VK_IMAGE_USAGE_TRANSFER_SRC_BIT);
    printf("Native format=%u usage=%#x extent=%ux%u\n", format.format, caps.supportedUsageFlags, r->extent.width, r->extent.height);
    const VkSwapchainCreateInfoKHR info = {
        .sType = VK_STRUCTURE_TYPE_SWAPCHAIN_CREATE_INFO_KHR,
        .surface = r->surface,
        .minImageCount = caps.minImageCount,
        .imageFormat = format.format,
        .imageColorSpace = format.colorSpace,
        .imageExtent = caps.currentExtent,
        .imageArrayLayers = 1,
        .imageUsage = VK_IMAGE_USAGE_TRANSFER_DST_BIT | (caps.supportedUsageFlags & VK_IMAGE_USAGE_TRANSFER_SRC_BIT),
        .imageSharingMode = VK_SHARING_MODE_EXCLUSIVE,
        .preTransform = VK_SURFACE_TRANSFORM_IDENTITY_BIT_KHR,
        .compositeAlpha = VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR,
        .presentMode = VK_PRESENT_MODE_FIFO_KHR,
        .clipped = VK_TRUE,
    };
    check(vkCreateSwapchainKHR(r->device, &info, NULL, &r->swapchain),
          "vkCreateSwapchainKHR");

    r->image_count = MAX_IMAGES;
    check(vkGetSwapchainImagesKHR(r->device, r->swapchain, &r->image_count,
                                  r->images),
          "vkGetSwapchainImagesKHR");
    printf("Swapchain: %ux%u, %u images\n", caps.currentExtent.width,
           caps.currentExtent.height, r->image_count);
}

static void create_frame_objects(Renderer *r)
{
    const VkCommandPoolCreateInfo pool = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
        .flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT,
        .queueFamilyIndex = r->queue_family,
    };
    check(vkCreateCommandPool(r->device, &pool, NULL, &r->command_pool),
          "vkCreateCommandPool");

    const VkCommandBufferAllocateInfo buffer = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
        .commandPool = r->command_pool,
        .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY,
        .commandBufferCount = 1,
    };
    check(vkAllocateCommandBuffers(r->device, &buffer, &r->command_buffer),
          "vkAllocateCommandBuffers");

    const VkSemaphoreCreateInfo semaphore = {
        .sType = VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO,
    };
    check(vkCreateSemaphore(r->device, &semaphore, NULL, &r->acquired),
          "vkCreateSemaphore");
    check(vkCreateSemaphore(r->device, &semaphore, NULL, &r->rendered),
          "vkCreateSemaphore");

    const VkFenceCreateInfo fence = {
        .sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO,
        .flags = VK_FENCE_CREATE_SIGNALED_BIT,
    };
    check(vkCreateFence(r->device, &fence, NULL, &r->frame_done),
          "vkCreateFence");
}

static uint32_t memory_type(Renderer *r, uint32_t bits, VkMemoryPropertyFlags flags)
{
    VkPhysicalDeviceMemoryProperties p;
    vkGetPhysicalDeviceMemoryProperties(r->physical_device, &p);
    for (uint32_t i=0; i<p.memoryTypeCount; i++)
        if ((bits & (1u<<i)) && (p.memoryTypes[i].propertyFlags & flags)==flags) return i;
    printf("No memory type: bits=%#x flags=%#x\n", bits, flags);
    exit(1);
}

static void create_diagnostics(Renderer *r)
{
    VkFormatProperties fp;
    vkGetPhysicalDeviceFormatProperties(r->physical_device, r->format, &fp);
    printf("Format optimal features=%#x\n", fp.optimalTilingFeatures);
    r->transfer_test = (fp.optimalTilingFeatures & (VK_FORMAT_FEATURE_BLIT_SRC_BIT|VK_FORMAT_FEATURE_BLIT_DST_BIT)) == (VK_FORMAT_FEATURE_BLIT_SRC_BIT|VK_FORMAT_FEATURE_BLIT_DST_BIT);
    VkMemoryRequirements req;
    VkMemoryAllocateInfo alloc = {.sType=VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
    if (r->transfer_test) {
        VkImageCreateInfo image = {.sType=VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO,.imageType=VK_IMAGE_TYPE_2D,.format=r->format,.extent={640,360,1},.mipLevels=1,.arrayLayers=1,.samples=VK_SAMPLE_COUNT_1_BIT,.tiling=VK_IMAGE_TILING_OPTIMAL,.usage=VK_IMAGE_USAGE_TRANSFER_SRC_BIT|VK_IMAGE_USAGE_TRANSFER_DST_BIT,.sharingMode=VK_SHARING_MODE_EXCLUSIVE,.initialLayout=VK_IMAGE_LAYOUT_UNDEFINED};
        check(vkCreateImage(r->device,&image,NULL,&r->offscreen),"offscreen create");
        vkGetImageMemoryRequirements(r->device,r->offscreen,&req);
        alloc.allocationSize=req.size;
        alloc.memoryTypeIndex=memory_type(r,req.memoryTypeBits,VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
        check(vkAllocateMemory(r->device,&alloc,NULL,&r->offscreen_memory),"offscreen allocate");
        check(vkBindImageMemory(r->device,r->offscreen,r->offscreen_memory,0),"offscreen bind");
    }
    if (r->readback_test && r->format==VK_FORMAT_R8G8B8A8_UNORM) {
        VkBufferCreateInfo buffer={.sType=VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,.size=4,.usage=VK_BUFFER_USAGE_TRANSFER_DST_BIT,.sharingMode=VK_SHARING_MODE_EXCLUSIVE};
        check(vkCreateBuffer(r->device,&buffer,NULL,&r->readback),"readback create");
        vkGetBufferMemoryRequirements(r->device,r->readback,&req);
        alloc.allocationSize=req.size;
        alloc.memoryTypeIndex=memory_type(r,req.memoryTypeBits,VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT);
        VkPhysicalDeviceMemoryProperties p;
        vkGetPhysicalDeviceMemoryProperties(r->physical_device,&p);
        r->coherent=!!(p.memoryTypes[alloc.memoryTypeIndex].propertyFlags & VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
        check(vkAllocateMemory(r->device,&alloc,NULL,&r->readback_memory),"readback allocate");
        check(vkBindBufferMemory(r->device,r->readback,r->readback_memory,0),"readback bind");
    } else r->readback_test=VK_FALSE;
    printf("Transfer test=%u readback=%u coherent=%u\n",r->transfer_test,r->readback_test,r->coherent);
}

// Records a layout change of IMAGE from OLD_LAYOUT to NEW_LAYOUT.
static void transition(VkCommandBuffer cmd, VkImage image,
                       VkImageLayout old_layout, VkImageLayout new_layout,
                       VkAccessFlags src_access, VkAccessFlags dst_access)
{
    const VkImageMemoryBarrier barrier = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,
        .srcAccessMask = src_access,
        .dstAccessMask = dst_access,
        .oldLayout = old_layout,
        .newLayout = new_layout,
        .srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
        .dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
        .image = image,
        .subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1},
    };
    vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_TRANSFER_BIT,
                         VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0, NULL, 0, NULL,
                         1, &barrier);
}

static void draw_frame(Renderer *r, uint32_t frame)
{
    check(vkWaitForFences(r->device, 1, &r->frame_done, VK_TRUE, UINT64_MAX),
          "vkWaitForFences");
    vkResetFences(r->device, 1, &r->frame_done);

    uint32_t index;
    VkResult result = vkAcquireNextImageKHR(r->device, r->swapchain,
                                            UINT64_MAX, r->acquired,
                                            VK_NULL_HANDLE, &index);
    if (result != VK_SUCCESS && result != VK_SUBOPTIMAL_KHR)
        check(result, "vkAcquireNextImageKHR");

    const VkBool32 transfer = frame >= 120 && r->transfer_test;
    const VkClearColorValue color = {{transfer ? 0.05f : 0.05f, transfer ? 0.85f : 0.1f, transfer ? 0.1f : 0.95f, 1.0f}};
    if (frame==0 || frame==120) printf("[STAGE] %s\n",transfer?"GREEN offscreen blit":"BLUE direct clear");
    const VkImageSubresourceRange range = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};

    VkCommandBuffer cmd = r->command_buffer;
    const VkCommandBufferBeginInfo begin = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO,
        .flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT,
    };
    vkResetCommandBuffer(cmd, 0);
    vkBeginCommandBuffer(cmd, &begin);
    transition(cmd, r->images[index], VK_IMAGE_LAYOUT_UNDEFINED,
               VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 0,
               VK_ACCESS_TRANSFER_WRITE_BIT);
    if (transfer) {
        transition(cmd,r->offscreen,VK_IMAGE_LAYOUT_UNDEFINED,VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,0,VK_ACCESS_TRANSFER_WRITE_BIT);
        vkCmdClearColorImage(cmd,r->offscreen,VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,&color,1,&range);
        transition(cmd,r->offscreen,VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,VK_ACCESS_TRANSFER_WRITE_BIT,VK_ACCESS_TRANSFER_READ_BIT);
        VkImageBlit b={.srcSubresource={VK_IMAGE_ASPECT_COLOR_BIT,0,0,1},.srcOffsets={{0,0,0},{640,360,1}},.dstSubresource={VK_IMAGE_ASPECT_COLOR_BIT,0,0,1},.dstOffsets={{0,0,0},{r->extent.width,r->extent.height,1}}};
        vkCmdBlitImage(cmd,r->offscreen,VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,r->images[index],VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,1,&b,VK_FILTER_NEAREST);
    } else vkCmdClearColorImage(cmd,r->images[index],VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,&color,1,&range);
    const VkBool32 sample = r->readback_test && (frame==0 || frame==120);
    if (sample) {
        transition(cmd,r->images[index],VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,VK_ACCESS_TRANSFER_WRITE_BIT,VK_ACCESS_TRANSFER_READ_BIT);
        VkBufferImageCopy copy={.imageSubresource={VK_IMAGE_ASPECT_COLOR_BIT,0,0,1},.imageOffset={r->extent.width/2,r->extent.height/2,0},.imageExtent={1,1,1}};
        vkCmdCopyImageToBuffer(cmd,r->images[index],VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,r->readback,1,&copy);
        VkMemoryBarrier host={.sType=VK_STRUCTURE_TYPE_MEMORY_BARRIER,.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT,.dstAccessMask=VK_ACCESS_HOST_READ_BIT};
        vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,1,&host,0,NULL,0,NULL);
        transition(cmd,r->images[index],VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,VK_IMAGE_LAYOUT_PRESENT_SRC_KHR,VK_ACCESS_TRANSFER_READ_BIT,0);
    } else transition(cmd,r->images[index],VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,VK_IMAGE_LAYOUT_PRESENT_SRC_KHR,VK_ACCESS_TRANSFER_WRITE_BIT,0);
    check(vkEndCommandBuffer(cmd), "vkEndCommandBuffer");

    const VkPipelineStageFlags wait_stage = VK_PIPELINE_STAGE_TRANSFER_BIT;
    const VkSubmitInfo submit = {
        .sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
        .waitSemaphoreCount = 1,
        .pWaitSemaphores = &r->acquired,
        .pWaitDstStageMask = &wait_stage,
        .commandBufferCount = 1,
        .pCommandBuffers = &cmd,
        .signalSemaphoreCount = 1,
        .pSignalSemaphores = &r->rendered,
    };
    check(vkQueueSubmit(r->queue, 1, &submit, r->frame_done), "vkQueueSubmit");

    if (sample) {
        check(vkWaitForFences(r->device,1,&r->frame_done,VK_TRUE,5000000000ull),"readback fence");
        void *mapped;
        check(vkMapMemory(r->device,r->readback_memory,0,VK_WHOLE_SIZE,0,&mapped),"readback map");
        if (!r->coherent) {
            VkMappedMemoryRange range={.sType=VK_STRUCTURE_TYPE_MAPPED_MEMORY_RANGE,.memory=r->readback_memory,.offset=0,.size=VK_WHOLE_SIZE};
            check(vkInvalidateMappedMemoryRanges(r->device,1,&range),"readback invalidate");
        }
        unsigned char *p=mapped;
        printf("[READBACK] frame=%u RGBA=%02x %02x %02x %02x\n",frame,p[0],p[1],p[2],p[3]);
        vkUnmapMemory(r->device,r->readback_memory);
    }
    const VkPresentInfoKHR present = {
        .sType = VK_STRUCTURE_TYPE_PRESENT_INFO_KHR,
        .waitSemaphoreCount = 1,
        .pWaitSemaphores = &r->rendered,
        .swapchainCount = 1,
        .pSwapchains = &r->swapchain,
        .pImageIndices = &index,
    };
    result = vkQueuePresentKHR(r->queue, &present);
    if (result != VK_SUCCESS && result != VK_SUBOPTIMAL_KHR)
        check(result, "vkQueuePresentKHR");
    check(vkQueueWaitIdle(r->queue), "present queue idle");
    if (frame==0 || frame==120 || frame==239) printf("[PRESENT] frame=%u result=%d\n",frame,result);
}

static void destroy(Renderer *r)
{
    vkDeviceWaitIdle(r->device);
    if (r->readback) vkDestroyBuffer(r->device,r->readback,NULL);
    if (r->readback_memory) vkFreeMemory(r->device,r->readback_memory,NULL);
    if (r->offscreen) vkDestroyImage(r->device,r->offscreen,NULL);
    if (r->offscreen_memory) vkFreeMemory(r->device,r->offscreen_memory,NULL);
    vkDestroyFence(r->device, r->frame_done, NULL);
    vkDestroySemaphore(r->device, r->rendered, NULL);
    vkDestroySemaphore(r->device, r->acquired, NULL);
    vkDestroyCommandPool(r->device, r->command_pool, NULL);
    vkDestroySwapchainKHR(r->device, r->swapchain, NULL);
    vkDestroyDevice(r->device, NULL);
    vkDestroySurfaceKHR(r->instance, r->surface, NULL);
    vkDestroyInstance(r->instance, NULL);
}

int main(int argc, char *argv[])
{
    (void)argc;
    (void)argv;

    // Write the messages to a file on the SD card.
    freopen("sdmc:/switch/NX2NativeGraphicsProbe.log", "w", stdout);
    setvbuf(stdout, NULL, _IOLBF, 0);

    padConfigureInput(1, HidNpadStyleSet_NpadStandard);
    PadState pad;
    padInitializeDefault(&pad);

    Renderer renderer = {0};
    create_instance(&renderer);
    create_device(&renderer);
    create_swapchain(&renderer);
    create_frame_objects(&renderer);
    create_diagnostics(&renderer);

    for (uint32_t frame = 0; appletMainLoop(); frame++) {
        padUpdate(&pad);
        if (padGetButtonsDown(&pad) & HidNpadButton_Plus)
            break;
        draw_frame(&renderer, frame);
        svcSleepThread(33000000);
        if (frame==239) break;
    }

    destroy(&renderer);
    printf("[END] native test completed\n");
    return 0;
}
