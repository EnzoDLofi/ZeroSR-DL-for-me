// SPDX-License-Identifier: GPL-3.0-only
// Renderer-independent exercise of the exact staging code on Vulkan 1.3 lavapipe.
#include <vulkan/vulkan.h>
#include <array>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>
#include "jitter.h"
#ifdef ZERO_LS_MATH
#include <dlss_math.h>
#endif

#ifdef NDEBUG
#error This test requires assertions
#endif

#define CHECK(call) do { VkResult result = (call); if (result != VK_SUCCESS) { \
    std::fprintf(stderr, #call " failed: %d\n", int(result)); std::abort(); } } while (0)

namespace mkwvk {
struct TemporalImage {
    unsigned width{}, height{};
    VkImage image{};
    VkDeviceMemory memory{};
    VkImageUsageFlags usage{};
    VkFormat format{};
};
struct TemporalFrame {
    TemporalImage color, depth, motion, output;
    unsigned render_w = 80, render_h = 64;
    unsigned jitter_phases = 18;
    float jitter[2]{};
    bool reset{}, depth_reversed{};
    float near_z = .1f, far_z = 100, fov_y = 1;
    float projection[16]{};
};

using VmaAllocation = VkDeviceMemory;
static VkInstance instance;
static VkPhysicalDevice gpu;
static VkDevice device;
static VkCommandPool pool;
static VkCommandBuffer cmd;
static VkQueue queue;
static uint64_t sent, completed;
static unsigned allocated, checked;
static uint64_t vk_timeline_completed() { return completed; }
static uint64_t vk_retirement_value() { return sent + 1; }

static void init() {
    VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};
    app.apiVersion = VK_API_VERSION_1_3;
    VkInstanceCreateInfo ii{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
    ii.pApplicationInfo = &app;
    CHECK(vkCreateInstance(&ii, nullptr, &instance));
    unsigned count = 1;
    CHECK(vkEnumeratePhysicalDevices(instance, &count, &gpu));
    VkPhysicalDeviceProperties prop;
    vkGetPhysicalDeviceProperties(gpu, &prop);
    assert(prop.deviceType == VK_PHYSICAL_DEVICE_TYPE_CPU);
    assert(std::strstr(prop.deviceName, "llvmpipe"));
    float priority = 1;
    VkDeviceQueueCreateInfo qi{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
    qi.queueCount = 1;
    qi.pQueuePriorities = &priority;
    VkPhysicalDeviceVulkan13Features features{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES};
    features.synchronization2 = true;
    VkDeviceCreateInfo di{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};
    di.pNext = &features;
    di.queueCreateInfoCount = 1;
    di.pQueueCreateInfos = &qi;
    CHECK(vkCreateDevice(gpu, &di, nullptr, &device));
    vkGetDeviceQueue(device, 0, 0, &queue);
    VkCommandPoolCreateInfo pi{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
    pi.flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
    CHECK(vkCreateCommandPool(device, &pi, nullptr, &pool));
    VkCommandBufferAllocateInfo ca{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
    ca.commandPool = pool;
    ca.commandBufferCount = 1;
    CHECK(vkAllocateCommandBuffers(device, &ca, &cmd));
}

static VkDeviceMemory allocate(VkMemoryRequirements req, VkMemoryPropertyFlags flags) {
    VkPhysicalDeviceMemoryProperties p;
    vkGetPhysicalDeviceMemoryProperties(gpu, &p);
    unsigned index = 0;
    while (index < p.memoryTypeCount && (!(req.memoryTypeBits & (1u << index)) ||
            (p.memoryTypes[index].propertyFlags & flags) != flags)) ++index;
    assert(index < p.memoryTypeCount);
    VkMemoryAllocateInfo ai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
    ai.allocationSize = req.size;
    ai.memoryTypeIndex = index;
    VkDeviceMemory m;
    CHECK(vkAllocateMemory(device, &ai, nullptr, &m));
    return m;
}
static bool create_buffer_cached(uint64_t bytes, VkBufferUsageFlags flags, VkBuffer &buf,
                                 VmaAllocation &mem, void **mapped, bool) {
    VkBufferCreateInfo ci{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
    ci.size = bytes;
    ci.usage = flags;
    CHECK(vkCreateBuffer(device, &ci, nullptr, &buf));
    VkMemoryRequirements req;
    vkGetBufferMemoryRequirements(device, buf, &req);
    mem = allocate(req, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
    CHECK(vkBindBufferMemory(device, buf, mem, 0));
    CHECK(vkMapMemory(device, mem, 0, VK_WHOLE_SIZE, 0, mapped));
    std::memset(*mapped, 0xcd, bytes);
    ++allocated;
    return true;
}
static bool invalidate_mapped_checked(VmaAllocation mem, uint64_t) {
    VkMappedMemoryRange range{VK_STRUCTURE_TYPE_MAPPED_MEMORY_RANGE};
    range.memory = mem;
    range.size = VK_WHOLE_SIZE;
    CHECK(vkInvalidateMappedMemoryRanges(device, 1, &range));
    ++checked;
    return true;
}
static void destroy_buffer(VkBuffer buf, VmaAllocation mem) {
    vkUnmapMemory(device, mem);
    vkDestroyBuffer(device, buf, nullptr);
    vkFreeMemory(device, mem, nullptr);
    --allocated;
}

static void allocate(TemporalImage &im, VkFormat fmt, unsigned w, unsigned h) {
    im.width = w;
    im.height = h;
    im.format = fmt;
    im.usage = VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT;
    VkImageCreateInfo ic{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
    ic.imageType = VK_IMAGE_TYPE_2D;
    ic.format = fmt;
    ic.extent = {w, h, 1};
    ic.mipLevels = ic.arrayLayers = 1;
    ic.samples = VK_SAMPLE_COUNT_1_BIT;
    ic.usage = im.usage;
    CHECK(vkCreateImage(device, &ic, nullptr, &im.image));
    VkMemoryRequirements req;
    vkGetImageMemoryRequirements(device, im.image, &req);
    im.memory = allocate(req, 0);
    CHECK(vkBindImageMemory(device, im.image, im.memory, 0));
}

static void clear(const TemporalImage &im, float x, float y = 0, bool first = false) {
    VkImageMemoryBarrier b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};
    b.oldLayout = first ? VK_IMAGE_LAYOUT_UNDEFINED : VK_IMAGE_LAYOUT_GENERAL;
    b.newLayout = VK_IMAGE_LAYOUT_GENERAL;
    b.srcAccessMask = first ? 0 : VK_ACCESS_MEMORY_WRITE_BIT | VK_ACCESS_MEMORY_READ_BIT;
    b.dstAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
    b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    b.image = im.image;
    b.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT,
                         0, 0, nullptr, 0, nullptr, 1, &b);
    const VkClearColorValue color{{x, y, .125f, 1}};
    vkCmdClearColorImage(cmd, im.image, VK_IMAGE_LAYOUT_GENERAL, &color, 1, &b.subresourceRange);
}

static void execute() {
    CHECK(vkEndCommandBuffer(cmd));
    VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO};
    submit.commandBufferCount = 1;
    submit.pCommandBuffers = &cmd;
    CHECK(vkQueueSubmit(queue, 1, &submit, nullptr));
    ++sent;
    CHECK(vkQueueWaitIdle(queue));
    completed = sent;
}
}  // namespace mkwvk

#include "capture.hpp"

static void phase(unsigned n, mkwvk::TemporalFrame &f) {
    float c[2]{.25f, -.75f};
    assert(!zero_after_projection(0, n, f.render_w, f.render_h, c));
    assert(c[0] == .25f && c[1] == -.75f);
#ifdef ZERO_LS_MATH
    float p[16]{};
    p[0] = 1;
    p[5] = 16.f / 9;
    assert(!dlss_jitter_clip(p, 0, n, 18, 80, 64, c));
    p[14] = -1;
    assert(dlss_jitter_clip(p, 0, n, 18, 80, 64, c));
#endif
    float prior[] = {c[0], c[1]};
    assert(zero_after_projection(1, n, f.render_w, f.render_h, c));
    if (zero_requested_pattern() == ZERO_NATIVE) assert(c[0] == prior[0] && c[1] == prior[1]);
    float cam[] = {-c[0], -c[1]};
#ifdef ZERO_LS_MATH
    mkwvk::dlss_math::jitter_to_pixels(cam, f.render_w, f.render_h, f.jitter);
#else
    f.jitter[0] = cam[0] * .5f * f.render_w;
    f.jitter[1] = -cam[1] * .5f * f.render_h;
    if (zero_requested_pattern() == ZERO_NATIVE) f.jitter[0] = f.jitter[1] = .25f;
#endif
}

int main(int argc, char **argv) {
    using namespace mkwvk;
    assert(argc == 2);
    std::string test = argv[1];
    if (test == "refused") {
        assert(!zero_capture::requested());
        return 0;
    }
    assert(zero_capture::requested());
    init();
    TemporalFrame f;
    f.projection[0] = 1.46f;
    f.projection[5] = 1.83f;
    f.projection[10] = -(f.far_z + f.near_z) / (f.far_z - f.near_z);
    f.projection[11] = -2 * f.far_z * f.near_z / (f.far_z - f.near_z);
    f.fov_y = 2 * std::atan(1 / f.projection[5]);
    f.projection[14] = -1;
    const auto fmt = test == "packed" ? VK_FORMAT_B10G11R11_UFLOAT_PACK32 : VK_FORMAT_R16G16B16A16_SFLOAT;
    allocate(f.color, fmt, 96, 72);
    allocate(f.depth, VK_FORMAT_R32_SFLOAT, 96, 72);
    allocate(f.motion, VK_FORMAT_R16G16_SFLOAT, 96, 72);
    allocate(f.output, fmt, 120, 96);
    std::vector<zero_capture::Record *> tickets;
    for (unsigned i = 0; i <= 4; ++i) {
        unsigned n = i - 1;
        phase(n, f);
        if (i == 3 && test == "wrong") f.jitter[0] += .1f;
        f.reset = i == 1 || (i == 3 && test == "reset");
        VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
        CHECK(vkBeginCommandBuffer(cmd, &begin));
        clear(f.color, .125f * i, .75f, !i);
        clear(f.depth, .25f, 0, !i);
        clear(f.motion, 1, -2, !i);
        clear(f.output, 0, 0, !i);
        uint64_t frame = 100 + i + (i == 3 && test == "gap");
        auto *ticket = zero_capture::before(cmd, f, frame, test != "hdr", !f.reset, 7);
        clear(f.color, .875f, .875f);  // an engine that overwrites all inputs
        clear(f.motion, -4, -4);
        clear(f.depth, .625f);
        clear(f.output, .875f, i * .125f);
        if (ticket) {
            if (!(i == 2 && test == "failed")) zero_capture::after(cmd, *ticket);
            tickets.push_back(ticket);
        }
        clear(f.output, .375f);  // later HUD work must stay out of this capture
        execute();
        assert(!checked);
    }
    if (test == "late") completed = 0;
    for (auto it = tickets.rbegin(); it != tickets.rend(); ++it) zero_capture::retire(**it);
    if (test == "late") assert(!checked);
    assert(!allocated && !zero_capture::take.pending);
    for (const auto *im : {&f.color, &f.depth, &f.motion, &f.output}) {
        vkDestroyImage(device, im->image, nullptr);
        vkFreeMemory(device, im->memory, nullptr);
    }
    vkDestroyCommandPool(device, pool, nullptr);
    vkDestroyDevice(device, nullptr);
    vkDestroyInstance(instance, nullptr);
}
