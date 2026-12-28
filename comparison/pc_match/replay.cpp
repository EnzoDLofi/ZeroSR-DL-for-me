// Offscreen Vulkan super-resolution for the matched PC bench. One process per
// provider and clip. No swapchain, interposer, game, driver profile or downloads.
#include <vulkan/vulkan.h>
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

namespace fs = std::filesystem;
using Names = std::vector<const char *>;

static void require(bool ok, const std::string &what) {
    if (!ok) throw std::runtime_error(what);
}
static void vk_check(VkResult code, const char *what) {
    if (code != VK_SUCCESS)
        throw std::runtime_error(std::string(what) + " returned " + std::to_string(code));
}
#define VK(expr) vk_check((expr), #expr)

struct Label {
    int frame;
    float x, y; // Image displacement, right/down positive, in input pixels.
    int reset;
    // ZERO_PC_2 carries measured positive distances and vertical FOV in radians.
    float near_z = .05f, far_z = 0, fov_y = 1;
};
struct Clip {
    uint32_t w, h, ow, oh, count;
    float fps;
    std::vector<Label> labels;
    bool reactive{}, measured_camera{};
#ifdef ZERO_VARIABLE
    bool dynamic{}, auto_exposure{}, query_jitter{}, force_quality{};
#endif
    explicit Clip(const fs::path &in) {
        std::ifstream file(in / "source.txt");
        std::string magic;
        require((file >> magic >> w >> h >> ow >> oh >> count >> fps) &&
                (magic == "ZERO_PC_1" || magic == "ZERO_PC_2") &&
                w >= 64 && h >= 64 && ow >= w && oh >= h && ow <= 4096 && oh <= 4096 &&
                count > 0 && count <= 4096 && fps >= 1 && fps <= 240, "bad clip header");
        measured_camera = magic == "ZERO_PC_2";
        for (uint32_t i = 0; i < count; ++i) {
            Label l{};
            require((file >> l.frame >> l.x >> l.y >> l.reset) && l.frame == int(i) &&
                    std::abs(l.x) <= .5f && std::abs(l.y) <= .5f &&
                    (l.reset == 1 || (i && l.reset == 0)), "bad source label");
            if (measured_camera) {
                require((file >> l.near_z >> l.far_z >> l.fov_y) &&
                        l.near_z > 0 && l.far_z > l.near_z && std::isfinite(l.far_z) &&
                        l.fov_y > 0 && l.fov_y < 3.14159265f, "invalid camera");
            }
            labels.push_back(l);
        }
        require(!(file >> magic), "unexpected source label");
        for (auto name : {"in.rgba", "motion.rg16f", "depth.r32f"})
            require(fs::file_size(in / name) == uint64_t(w) * h * 4 * count, name);
        reactive = fs::exists(in / "reactive.r8");
        if (reactive)
            require(fs::file_size(in / "reactive.r8") == uint64_t(w) * h * count, "reactive.r8");
    }
};

static constexpr VkImageSubresourceRange range{VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
static constexpr auto all = VK_PIPELINE_STAGE_ALL_COMMANDS_BIT;
struct Image {
    VkImage object{};
    VkDeviceMemory memory{};
    VkImageView view{};
    VkImageCreateInfo info{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
    VkImageLayout layout = VK_IMAGE_LAYOUT_UNDEFINED;
    VkDeviceSize offset{};
    VkBufferImageCopy region() const {
        VkBufferImageCopy r{};
        r.bufferOffset = offset;
        r.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
        r.imageExtent = info.extent;
        return r;
    }
    void transition(VkCommandBuffer cmd, VkImageLayout target, VkAccessFlags access) {
        VkImageMemoryBarrier b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};
        b.srcAccessMask = layout == VK_IMAGE_LAYOUT_UNDEFINED ? 0 :
            VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT;
        b.dstAccessMask = access;
        b.oldLayout = layout;
        b.newLayout = target;
        b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
        b.image = object;
        b.subresourceRange = range;
        vkCmdPipelineBarrier(cmd, all, all, 0, 0, nullptr, 0, nullptr, 1, &b);
        layout = target;
    }
};
struct Replay {
    VkInstance instance{};
    VkPhysicalDevice gpu{};
    VkPhysicalDeviceProperties props{};
    VkDevice device{};
    VkQueue queue{};
    VkCommandPool pool{};
    VkCommandBuffer cmd{};
    VkQueryPool clock{};
    VkBuffer staging{};
    VkDeviceMemory host{};
    char *mapped{};
    Image color, motion, depth, exposure, out, reactive, source, displayed;
    uint64_t mask{};
    Replay() = default;
    Replay(const Replay &) = delete;
    ~Replay() {
        if (device) {
            vkDeviceWaitIdle(device);
            if (mapped) vkUnmapMemory(device, host);
            vkDestroyBuffer(device, staging, nullptr);
            vkFreeMemory(device, host, nullptr);
            for (auto im : {&color, &motion, &depth, &exposure, &out, &reactive, &source, &displayed}) {
                vkDestroyImageView(device, im->view, nullptr);
                vkDestroyImage(device, im->object, nullptr);
                vkFreeMemory(device, im->memory, nullptr);
            }
            vkDestroyQueryPool(device, clock, nullptr);
            vkDestroyCommandPool(device, pool, nullptr);
            vkDestroyDevice(device, nullptr);
        }
        if (instance) vkDestroyInstance(instance, nullptr);
    }
    void start(const Names &extensions, uint32_t vendor) {
        VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};
        app.pApplicationName = "Zero matched replay";
        app.apiVersion = VK_API_VERSION_1_3;
        VkInstanceCreateInfo info{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
        info.pApplicationInfo = &app;
        info.enabledExtensionCount = uint32_t(extensions.size());
        info.ppEnabledExtensionNames = extensions.data();
        VK(vkCreateInstance(&info, nullptr, &instance));
        uint32_t n = 0;
        VK(vkEnumeratePhysicalDevices(instance, &n, nullptr));
        std::vector<VkPhysicalDevice> cards(n);
        VK(vkEnumeratePhysicalDevices(instance, &n, cards.data()));
        for (auto card : cards) {
            VkPhysicalDeviceProperties p;
            vkGetPhysicalDeviceProperties(card, &p);
            if (vendor && p.vendorID != vendor) continue;
            if (!gpu || p.deviceType == VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU) {
                gpu = card;
                props = p;
            }
        }
        require(gpu && props.apiVersion >= VK_API_VERSION_1_3, "no suitable Vulkan 1.3 GPU");
        std::cout << "gpu " << props.vendorID << ' ' << props.deviceID << ' ' << props.driverVersion
                  << ' ' << props.deviceName << '\n';
    }
    VkDeviceMemory allocate(VkMemoryRequirements req, VkMemoryPropertyFlags flags) {
        VkPhysicalDeviceMemoryProperties p;
        vkGetPhysicalDeviceMemoryProperties(gpu, &p);
        for (uint32_t i = 0; i < p.memoryTypeCount; ++i) {
            if ((req.memoryTypeBits & (1u << i)) && (p.memoryTypes[i].propertyFlags & flags) == flags) {
                VkMemoryAllocateInfo a{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
                a.memoryTypeIndex = i;
                a.allocationSize = req.size;
                VkDeviceMemory mem;
                VK(vkAllocateMemory(device, &a, nullptr, &mem));
                return mem;
            }
        }
        throw std::runtime_error("missing memory type");
    }
    VkDeviceSize make_image(Image &im, VkDeviceSize offset, VkFormat format, uint32_t w, uint32_t h) {
        auto &i = im.info;
        i.imageType = VK_IMAGE_TYPE_2D;
        i.format = format;
        i.extent = {w, h, 1};
        i.mipLevels = i.arrayLayers = 1;
        i.samples = VK_SAMPLE_COUNT_1_BIT;
        i.usage = VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT |
                  VK_IMAGE_USAGE_SAMPLED_BIT;
        if (&im == &out) i.usage |= VK_IMAGE_USAGE_STORAGE_BIT;
        VK(vkCreateImage(device, &i, nullptr, &im.object));
        VkMemoryRequirements req;
        vkGetImageMemoryRequirements(device, im.object, &req);
        im.memory = allocate(req, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
        VK(vkBindImageMemory(device, im.object, im.memory, 0));
        VkImageViewCreateInfo view{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};
        view.image = im.object;
        view.viewType = VK_IMAGE_VIEW_TYPE_2D;
        view.format = format;
        view.subresourceRange = range;
        VK(vkCreateImageView(device, &view, nullptr, &im.view));
        im.offset = offset;
        return offset + VkDeviceSize(w) * h * (format == VK_FORMAT_R8_UNORM ? 1 :
            format == VK_FORMAT_R16G16B16A16_SFLOAT ? 8 : 4);
    }
    void prepare(const Clip &clip, const Names &extensions, bool descriptors) {
        uint32_t n = 0;
        vkGetPhysicalDeviceQueueFamilyProperties(gpu, &n, nullptr);
        std::vector<VkQueueFamilyProperties> q(n);
        vkGetPhysicalDeviceQueueFamilyProperties(gpu, &n, q.data());
        uint32_t family = 0;
        while (family < n && ((q[family].queueFlags & 3u) != 3u || !q[family].timestampValidBits)) ++family;
        require(family < n, "no graphics + compute queue with timestamps");
        mask = UINT64_MAX >> (64 - q[family].timestampValidBits);

        VkPhysicalDeviceComputeShaderDerivativesFeaturesKHR derivatives{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_COMPUTE_SHADER_DERIVATIVES_FEATURES_KHR};
        VkPhysicalDeviceDescriptorBufferFeaturesEXT db{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DESCRIPTOR_BUFFER_FEATURES_EXT};
        db.pNext = &derivatives;
        VkPhysicalDeviceVulkan13Features v13{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES};
        VkPhysicalDeviceVulkan12Features v12{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES};
        VkPhysicalDeviceVulkan11Features v11{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_1_FEATURES};
        VkPhysicalDeviceFeatures2 features{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2};
        features.pNext = &v11;
        v11.pNext = &v12;
        v12.pNext = &v13;
        if (descriptors) v13.pNext = &db;
        vkGetPhysicalDeviceFeatures2(gpu, &features);
        if (descriptors) require(derivatives.computeDerivativeGroupLinear && db.descriptorBuffer &&
            v12.bufferDeviceAddress && v12.shaderInt8 &&
            v12.shaderFloat16 && v13.shaderIntegerDotProduct, "missing Vulkan INT8 model features");

        float priority = 0.25f;
        VkDeviceQueueCreateInfo qinfo{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
        qinfo.queueFamilyIndex = family;
        qinfo.queueCount = 1;
        qinfo.pQueuePriorities = &priority;
        VkDeviceCreateInfo device_info{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};
        device_info.pNext = &features;
        device_info.queueCreateInfoCount = 1;
        device_info.pQueueCreateInfos = &qinfo;
        device_info.enabledExtensionCount = uint32_t(extensions.size());
        device_info.ppEnabledExtensionNames = extensions.data();
        VK(vkCreateDevice(gpu, &device_info, nullptr, &device));
        vkGetDeviceQueue(device, family, 0, &queue);
        VkCommandPoolCreateInfo cp{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
        cp.queueFamilyIndex = family;
        cp.flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
        VK(vkCreateCommandPool(device, &cp, nullptr, &pool));
        VkCommandBufferAllocateInfo ca{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
        ca.commandPool = pool;
        ca.commandBufferCount = 1;
        VK(vkAllocateCommandBuffers(device, &ca, &cmd));
        VkQueryPoolCreateInfo qi{VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO};
        qi.queryType = VK_QUERY_TYPE_TIMESTAMP;
        qi.queryCount = 2;
        VK(vkCreateQueryPool(device, &qi, nullptr, &clock));
        // Both vendors receive the same sRGB code values as Zero, widened to
        // FP16 for the compatibility backend. Keep format conversion outside
        // of GPU timestamps, and quantize once to the display format.
        make_image(color, 0, VK_FORMAT_R16G16B16A16_SFLOAT, clip.w, clip.h);
        make_image(out, 0, VK_FORMAT_R16G16B16A16_SFLOAT, clip.ow, clip.oh);
        auto size = make_image(source, 0, VK_FORMAT_R8G8B8A8_UNORM, clip.w, clip.h);
        size = make_image(motion, size, VK_FORMAT_R16G16_SFLOAT, clip.w, clip.h);
        size = make_image(depth, size, VK_FORMAT_R32_SFLOAT, clip.w, clip.h);
        size = make_image(exposure, size, VK_FORMAT_R32_SFLOAT, 1, 1);
        size = make_image(displayed, size, VK_FORMAT_R8G8B8A8_UNORM, clip.ow, clip.oh);
        if (clip.reactive) size = make_image(reactive, size, VK_FORMAT_R8_UNORM, clip.w, clip.h);
        VkBufferCreateInfo buf{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
        buf.size = size;
        buf.usage = VK_BUFFER_USAGE_TRANSFER_SRC_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT;
        VK(vkCreateBuffer(device, &buf, nullptr, &staging));
        VkMemoryRequirements req;
        vkGetBufferMemoryRequirements(device, staging, &req);
        host = allocate(req, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
        VK(vkBindBufferMemory(device, staging, host, 0));
        void *ptr;
        VK(vkMapMemory(device, host, 0, size, 0, &ptr));
        mapped = static_cast<char *>(ptr);
        const float one = 1;
        std::memcpy(mapped + exposure.offset, &one, sizeof(one));
    }
    void begin() {
        VK(vkResetCommandBuffer(cmd, 0));
        VkCommandBufferBeginInfo bi{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
        bi.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
        VK(vkBeginCommandBuffer(cmd, &bi));
    }
    void submit() {
        VK(vkEndCommandBuffer(cmd));
        VkSubmitInfo si{VK_STRUCTURE_TYPE_SUBMIT_INFO};
        si.commandBufferCount = 1;
        si.pCommandBuffers = &cmd;
        VK(vkQueueSubmit(queue, 1, &si, VK_NULL_HANDLE));
        VK(vkQueueWaitIdle(queue));
    }
    void convert(Image &from, Image &to) {
        from.transition(cmd, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, VK_ACCESS_TRANSFER_READ_BIT);
        to.transition(cmd, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_ACCESS_TRANSFER_WRITE_BIT);
        VkImageBlit blit{};
        blit.srcSubresource = blit.dstSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
        blit.srcOffsets[1] = blit.dstOffsets[1] =
            {int32_t(from.info.extent.width), int32_t(from.info.extent.height), 1};
        vkCmdBlitImage(cmd, from.object, from.layout, to.object, to.layout, 1, &blit, VK_FILTER_NEAREST);
    }
    void upload(VkImageLayout layout) {
        begin();
        vkCmdResetQueryPool(cmd, clock, 0, 2);
        for (Image *im : {&source, &depth, &motion, &exposure, &reactive}) {
            if (!im->object) continue;
            im->transition(cmd, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_ACCESS_TRANSFER_WRITE_BIT);
            auto region = im->region();
            vkCmdCopyBufferToImage(cmd, staging, im->object, im->layout, 1, &region);
            if (im == &source) {
                convert(source, color);
                im = &color;
            }
            im->transition(cmd, layout, VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_TRANSFER_READ_BIT);
        }
        // NGX can clear the destination before writing it in a shader.
        // The transfer must wait for the layout transition as well.
        out.transition(cmd, VK_IMAGE_LAYOUT_GENERAL, VK_ACCESS_SHADER_WRITE_BIT |
                       VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_TRANSFER_WRITE_BIT);
        vkCmdWriteTimestamp(cmd, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, clock, 0);
    }
    double readback() {
        vkCmdWriteTimestamp(cmd, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, clock, 1);
        convert(out, displayed);
        displayed.transition(cmd, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, VK_ACCESS_TRANSFER_READ_BIT);
        auto region = displayed.region();
        vkCmdCopyImageToBuffer(cmd, displayed.object, displayed.layout, staging, 1, &region);
        VkMemoryBarrier host_read{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
        host_read.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
        host_read.dstAccessMask = VK_ACCESS_HOST_READ_BIT;
        vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_HOST_BIT,
                             0, 1, &host_read, 0, nullptr, 0, nullptr);
        submit();
        uint64_t ticks[2];
        VK(vkGetQueryPoolResults(device, clock, 0, 2, sizeof(ticks), ticks, 8,
                                 VK_QUERY_RESULT_64_BIT | VK_QUERY_RESULT_WAIT_BIT));
        return ((ticks[1] - ticks[0]) & mask) * double(props.limits.timestampPeriod) / 1000;
    }
};

#if defined(ZERO_DLSS)
#include "dlss.h"
#elif defined(ZERO_FSR4)
#include "fsr4_vk.h"
#else
#error Build with an explicit vendor SDK.
#endif

#ifdef ZERO_VARIABLE
#include "transitions.h"
#else
int main(int argc, char **argv) {
    try {
        require(argc == 4 || argc == 5, "usage: worker CLIP_DIR OUT.rgba PROVIDER_LIBRARY [signals]");
        std::string signals = argc == 5 ? argv[4] : "all";
        require(signals == "all" || signals == "flat-depth" || signals == "zero-motion" ||
                signals == "neither" || signals == "opposite" || signals == "unmasked", "unknown signals");
        const fs::path root(argv[1]), target(argv[2]), runtime = fs::canonical(argv[3]);
        require(!fs::exists(target) && !fs::exists("vendor.part"), "output already exists");
        Clip clip(root);
        if (signals == "unmasked") {
            require(clip.reactive, "no reactive mask to remove");
            clip.reactive = false;
        }
        std::cout << "signals " << signals << " reactive " << clip.reactive << '\n';
        if (clip.measured_camera) std::cout << "camera reversed-finite per-frame\n";
        std::ifstream color(root / "in.rgba", std::ios::binary);
        std::ifstream depth(root / "depth.r32f", std::ios::binary);
        std::ifstream motion(root / "motion.rg16f", std::ios::binary);
        std::ifstream reactive;
        if (clip.reactive) reactive.open(root / "reactive.r8", std::ios::binary);
        Replay vk;
        Worker worker(vk, clip, runtime);
        std::ofstream out("vendor.part", std::ios::binary);
        out.exceptions(std::ios::failbit | std::ios::badbit);
        const size_t bytes = size_t(clip.w) * clip.h * 4;
        for (auto label : clip.labels) {
            require((color.read(vk.mapped + vk.source.offset, bytes) &&
                     motion.read(vk.mapped + vk.motion.offset, bytes) &&
                     depth.read(vk.mapped + vk.depth.offset, bytes)), "truncated input");
            if (clip.reactive)
                require(bool(reactive.read(vk.mapped + vk.reactive.offset, bytes / 4)), "truncated mask");
            if (signals == "flat-depth" || signals == "neither") {
                auto p = reinterpret_cast<float *>(vk.mapped + vk.depth.offset);
                std::fill_n(p, bytes / 4, .01f);
            }
            if (signals == "zero-motion" || signals == "neither")
                std::memset(vk.mapped + vk.motion.offset, 0, bytes);
            if (signals == "opposite") {
                label.x = -label.x;
                label.y = -label.y;
            }
            vk.upload(worker.layout);
            worker.run(vk, clip, label);
            double us = vk.readback();
            out.write(vk.mapped + vk.displayed.offset, size_t(clip.ow) * clip.oh * 4);
            std::cout << "frame " << label.frame << ' ' << std::fixed << std::setprecision(3)
                      << us << ' ' << label.reset << '\n';
        }
        out.close();
        worker.finish();
        fs::rename("vendor.part", target);
        return 0;
    } catch (const std::exception &e) {
        std::cerr << "replay: " << e.what() << '\n';
        return 1;
    }
}
#endif
