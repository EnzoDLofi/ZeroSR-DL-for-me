// SPDX-License-Identifier: GPL-3.0-only
// Probe the real Vulkan path with no surface, display enumeration or window.
#include <vulkan/vulkan.h>
#include <cstdio>
#include <vector>
#define OK(call) do { VkResult result = (call); if (result != VK_SUCCESS) { \
    std::fprintf(stderr, #call " returned %d\n", int(result)); return 1; } } while (0)

int main() {
    VkInstance instance;
    VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};
    app.apiVersion = VK_API_VERSION_1_3;
    VkInstanceCreateInfo create{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
    create.pApplicationInfo = &app;
    const char *surfaces[] = {"VK_KHR_surface", "VK_KHR_xlib_surface", "VK_KHR_xcb_surface",
                              "VK_KHR_wayland_surface"};
    create.enabledExtensionCount = 4;
    create.ppEnabledExtensionNames = surfaces;
    OK(vkCreateInstance(&create, nullptr, &instance));
    uint32_t n = 1;
    VkPhysicalDevice gpu;
    OK(vkEnumeratePhysicalDevices(instance, &n, &gpu));
    if (n != 1) return 2;
    VkPhysicalDeviceProperties props{};
    vkGetPhysicalDeviceProperties(gpu, &props);
    if (props.vendorID != 0x10de || props.deviceType != VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU ||
        props.apiVersion < VK_API_VERSION_1_3) return 3;
    vkGetPhysicalDeviceQueueFamilyProperties(gpu, &n, nullptr);
    std::vector<VkQueueFamilyProperties> queues(n);
    vkGetPhysicalDeviceQueueFamilyProperties(gpu, &n, queues.data());
    const unsigned want = VK_QUEUE_GRAPHICS_BIT | VK_QUEUE_COMPUTE_BIT;
    unsigned family = 0;
    while (family < n && (queues[family].queueFlags & want) != want) ++family;
    if (family == n) return 4;
    float prio = .25f;
    VkDeviceQueueCreateInfo qi{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
    qi.queueFamilyIndex = family;
    qi.queueCount = 1;
    qi.pQueuePriorities = &prio;
    VkDeviceCreateInfo ci{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};
    ci.queueCreateInfoCount = 1;
    ci.pQueueCreateInfos = &qi;
    const char *required[] = {"VK_KHR_swapchain", "VK_KHR_swapchain_mutable_format",
                              "VK_NVX_binary_import", "VK_NVX_image_view_handle"};
    ci.enabledExtensionCount = 4;
    ci.ppEnabledExtensionNames = required;
    VkDevice device;
    OK(vkCreateDevice(gpu, &ci, nullptr, &device));
    VkQueue q;
    vkGetDeviceQueue(device, family, 0, &q);
    VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO};
    OK(vkQueueSubmit(q, 1, &submit, nullptr));
    OK(vkQueueWaitIdle(q));
    vkDestroyDevice(device, nullptr);
    vkDestroyInstance(instance, nullptr);
    std::printf("%s\n", props.deviceName);
}
