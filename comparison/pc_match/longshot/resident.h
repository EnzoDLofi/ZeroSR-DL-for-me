// Desktop pilot profiling only. C and C++ workers share the same Vulkan
// sampling, device-local snapshot schedule and external counter handshake.
#pragma once
#if defined(__ANDROID__) || defined(DD_ZERO_REPLAY) || defined(DD_ZERO_DRIVER)
#error Desktop fixed-extent diagnostic only
#endif
#include <vulkan/vulkan.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#ifdef RZ_CPU_TEST
enum { RZ_N = 24, RZ_IN_W = 288, RZ_IN_H = 160, RZ_W = 432, RZ_H = 240 };
#else
enum { RZ_N = 24, RZ_IN_W = 768, RZ_IN_H = 432, RZ_W = 1152, RZ_H = 648 };
#endif
static const VkDeviceSize rz_bytes = (VkDeviceSize)RZ_W * RZ_H * 4;
static struct {
    VkDevice dev;
    VkPhysicalDevice gpu;
    VkQueue queue;
    VkCommandBuffer cmd;
    VkQueryPool clock;
    VkFence fence;
    VkBuffer capture;
    VkDeviceMemory storage;
    uint64_t mask;
    double period;
    unsigned warm, cycles, frames, shadow;
    unsigned cycle, index, snapshot;
    uint64_t start, stop;
} rz;

static void rz_check(int ok, int line) {
    if (!ok) {
        fprintf(stderr, "resident invariant failed at line %d\n", line);
        fflush(stderr);
        _Exit(1);
    }
}
#define RZ_CHECK(x) rz_check(!!(x), __LINE__)
#define RZ_VK(x) RZ_CHECK((x) == VK_SUCCESS)

static uint64_t rz_ns(void) {
    struct timespec t;
    RZ_CHECK(clock_gettime(CLOCK_MONOTONIC, &t) == 0);
    return (uint64_t)t.tv_sec * 1000000000ull + t.tv_nsec;
}

static void rz_wait(const char *label) {
    printf("RESIDENT %s\n", label);
    fflush(stdout);
    char ack[16];
    RZ_CHECK(fgets(ack, sizeof ack, stdin) && !strcmp(ack, "go\n"));
}

static void rz_allocate(VkDeviceSize size, VkBufferUsageFlags usage, VkMemoryPropertyFlags flags,
                        VkBuffer *buffer, VkDeviceMemory *memory) {
    VkBufferCreateInfo info = {VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
    info.size = size;
    info.usage = usage;
    RZ_VK(vkCreateBuffer(rz.dev, &info, NULL, buffer));
    VkMemoryRequirements req;
    VkPhysicalDeviceMemoryProperties props;
    vkGetBufferMemoryRequirements(rz.dev, *buffer, &req);
    vkGetPhysicalDeviceMemoryProperties(rz.gpu, &props);
    VkMemoryAllocateInfo allocation = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
    allocation.allocationSize = req.size;
    uint32_t i = 0;
    while (i < props.memoryTypeCount && (!(req.memoryTypeBits & (1u << i)) ||
            (props.memoryTypes[i].propertyFlags & flags) != flags)) ++i;
    RZ_CHECK(i < props.memoryTypeCount);
    allocation.memoryTypeIndex = i;
    RZ_VK(vkAllocateMemory(rz.dev, &allocation, NULL, memory));
    RZ_VK(vkBindBufferMemory(rz.dev, *buffer, *memory, 0));
}

static void rz_init(VkDevice dev, VkPhysicalDevice gpu, VkQueue queue, VkCommandBuffer cmd,
                    uint64_t mask, double period) {
    char line[80], extra;
    RZ_CHECK(fgets(line, sizeof line, stdin) &&
             sscanf(line, "RZ1 %u %u %u %c", &rz.warm, &rz.cycles, &rz.shadow, &extra) == 3);
    RZ_CHECK(rz.cycles >= 1 && rz.cycles <= 1024 && rz.warm >= 1 && rz.warm <= 256 && rz.shadow <= 1);
    RZ_CHECK(mask != 0 && period > 0);
    rz.dev = dev;
    rz.gpu = gpu;
    rz.queue = queue;
    rz.cmd = cmd;
    rz.mask = mask;
    rz.period = period;
    rz.frames = (rz.cycles + rz.warm + 2) * RZ_N;
    VkQueryPoolCreateInfo query = {VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO};
    query.queryType = VK_QUERY_TYPE_TIMESTAMP;
    query.queryCount = 2 * rz.frames;
    RZ_VK(vkCreateQueryPool(dev, &query, NULL, &rz.clock));
    VkFenceCreateInfo fence = {VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
    RZ_VK(vkCreateFence(dev, &fence, NULL, &rz.fence));
    rz_allocate(3 * RZ_N * rz_bytes, VK_BUFFER_USAGE_TRANSFER_DST_BIT | VK_BUFFER_USAGE_TRANSFER_SRC_BIT,
                VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT, &rz.capture, &rz.storage);
}

static void rz_record(void) {
    RZ_VK(vkResetCommandBuffer(rz.cmd, 0));
    VkCommandBufferBeginInfo info = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    info.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
    RZ_VK(vkBeginCommandBuffer(rz.cmd, &info));
}

// Preserve ordinary per-frame retirement for descriptor and verifier ownership.
// Do not overlap the work of independent frames or synchronously fetch times.
static void rz_submit(void) {
    RZ_VK(vkEndCommandBuffer(rz.cmd));
    VkSubmitInfo submit = {VK_STRUCTURE_TYPE_SUBMIT_INFO};
    submit.commandBufferCount = 1;
    submit.pCommandBuffers = &rz.cmd;
    RZ_VK(vkResetFences(rz.dev, 1, &rz.fence));
    RZ_VK(vkQueueSubmit(rz.queue, 1, &submit, rz.fence));
}

static void rz_retire(void) {
    RZ_VK(vkWaitForFences(rz.dev, 1, &rz.fence, VK_TRUE, 10000000000ull));
}

static void rz_phase(unsigned cycle) {
    rz.cycle = cycle;
    unsigned last = rz.warm + rz.cycles;
    rz.snapshot = cycle == 0 ? 1 : cycle == last ? 2 : cycle == last + 1 ? 3 : 0;
    if (cycle == 1) rz_wait("READY");
    if (cycle == rz.warm + 1) {
        rz_wait("BUSY");
        rz.start = rz_ns();
    }
    if (cycle == last + 1) {
        rz.stop = rz_ns();
        rz_wait("DONE");
    }
}

static void rz_start(unsigned frame) {
    rz.index = rz.cycle * RZ_N + frame;
    RZ_CHECK(rz.index < rz.frames);
    if (!rz.index) vkCmdResetQueryPool(rz.cmd, rz.clock, 0, 2 * rz.frames);
    vkCmdWriteTimestamp(rz.cmd, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, rz.clock, 2 * rz.index);
}

static void rz_end(void) {
    vkCmdWriteTimestamp(rz.cmd, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, rz.clock, 2 * rz.index + 1);
}

static void rz_copy(VkImage image) {
    RZ_CHECK(rz.snapshot >= 1 && rz.snapshot <= 3);
    VkBufferImageCopy b = {};
    b.bufferOffset = ((rz.snapshot - 1) * RZ_N + rz.index % RZ_N) * rz_bytes;
    b.imageSubresource.aspectMask = VK_IMAGE_ASPECT_COLOR_BIT;
    b.imageSubresource.layerCount = 1;
    b.imageExtent.width = RZ_W;
    b.imageExtent.height = RZ_H;
    b.imageExtent.depth = 1;
    vkCmdCopyImageToBuffer(rz.cmd, image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, rz.capture, 1, &b);
}

static void rz_barrier(VkAccessFlags src, VkAccessFlags dst, VkPipelineStageFlags stage) {
    VkMemoryBarrier barrier = {VK_STRUCTURE_TYPE_MEMORY_BARRIER};
    barrier.srcAccessMask = src;
    barrier.dstAccessMask = dst;
    vkCmdPipelineBarrier(rz.cmd, VK_PIPELINE_STAGE_TRANSFER_BIT, stage, 0, 1, &barrier, 0, NULL, 0, NULL);
}

static void rz_finish(FILE *output) {
    RZ_CHECK(rz.index + 1 == rz.frames && rz.stop > rz.start && rz.start > 0);
    // Pull three complete streams in one transfer, after the counter window.
    VkDeviceSize bytes = rz_bytes * RZ_N;
    VkDeviceMemory memory;
    VkBuffer staging;
    rz_allocate(3 * bytes, VK_BUFFER_USAGE_TRANSFER_DST_BIT,
                VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT,
                &staging, &memory);
    rz_record();
    rz_barrier(VK_ACCESS_TRANSFER_WRITE_BIT, VK_ACCESS_TRANSFER_READ_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT);
    VkBufferCopy copy = {0, 0, 3 * bytes};
    vkCmdCopyBuffer(rz.cmd, rz.capture, staging, 1, &copy);
    rz_barrier(VK_ACCESS_TRANSFER_WRITE_BIT, VK_ACCESS_HOST_READ_BIT, VK_PIPELINE_STAGE_HOST_BIT);
    rz_submit();
    rz_retire();
    void *mapped;
    RZ_VK(vkMapMemory(rz.dev, memory, 0, 3 * bytes, 0, &mapped));
    RZ_CHECK(fwrite(mapped, 1, bytes, output) == bytes && !fflush(output));
    uint8_t *p = (uint8_t *)mapped;
    int drift = 0;
    for (int i = 1; i <= 2; ++i) {
        const uint8_t *q = p + bytes * i;
        if (memcmp(p, q, bytes)) {
            unsigned changed = 0, peak = 0;
            for (VkDeviceSize j = 0; j < bytes; ++j) {
                unsigned d = p[j] > q[j] ? p[j] - q[j] : q[j] - p[j];
                if (d) ++changed;
                if (d > peak) peak = d;
            }
            fprintf(stderr, "snapshot %d changed bytes %u peak %u\n", i, changed, peak);
            drift = 1;
        }
    }
    vkUnmapMemory(rz.dev, memory);
    vkDestroyBuffer(rz.dev, staging, NULL);
    vkFreeMemory(rz.dev, memory, NULL);
    uint64_t *t = (uint64_t *)calloc(2 * rz.frames, sizeof(uint64_t));
    RZ_CHECK(t != NULL);
    RZ_VK(vkGetQueryPoolResults(rz.dev, rz.clock, 0, 2 * rz.frames, 16 * rz.frames, t, 8,
                                VK_QUERY_RESULT_64_BIT | VK_QUERY_RESULT_WAIT_BIT));
    printf("RZ1 %u %u %u %llu %.12g %llu %llu\n", rz.warm, rz.cycles, rz.shadow,
           (unsigned long long)rz.mask, rz.period, (unsigned long long)rz.start, (unsigned long long)rz.stop);
    for (unsigned i = 0; i < rz.frames; ++i)
        printf("RZ_T %u %llu %llu\n", i, (unsigned long long)t[2*i], (unsigned long long)t[2*i+1]);
    free(t);
    vkDestroyBuffer(rz.dev, rz.capture, NULL);
    vkFreeMemory(rz.dev, rz.storage, NULL);
    vkDestroyQueryPool(rz.dev, rz.clock, NULL);
    vkDestroyFence(rz.dev, rz.fence, NULL);
    RZ_CHECK(!drift);
    puts("RZ_SNAPSHOTS 3");
}
