// SPDX-License-Identifier: GPL-3.0-only
// Private opt-in renderer diagnostics. Include after the renderer's command recorder.
// All calls run under the same renderer lock as the temporal engine.
#pragma once
#include "jitter.h"
#include <cerrno>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <dirent.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

namespace mkwvk {
namespace {
namespace zero_capture {

constexpr unsigned limit = 32;
constexpr uint64_t MiB = 1024 * 1024;
struct Record {
    TemporalFrame f{};
    VkBuffer buffer{};
    VmaAllocation allocation{};
    void *mapped{};
    uint64_t frame{}, retire{}, offset[4]{}, bytes[4]{}, size{};
    unsigned number{}, index{};
    int actors{};
    bool motion{}, good{};
};

struct Take {
    Record records[limit]{};
    int dir = -1;
    zero_pattern mode = ZERO_INACTIVE;
    bool failed{};
    unsigned goal{}, skip{}, seen{}, started{}, written{};
    uint64_t pending{};
};
static Take take;

static void stop(const char *why) {
    if (!take.failed) std::fprintf(stderr, "ZERO_LS incomplete %u/%u: %s\n",
                                   take.written, take.goal, why);
    take.failed = true;
    if (take.dir >= 0) close(take.dir);
    take.dir = -1;
}

static bool number(const char *name, unsigned high, unsigned &value) {
    const char *s = getenv(name);
    if (!s || !*s) return false;
    unsigned v = 0;
    for (; *s; ++s) {
        if (*s < '0' || *s > '9' || (v = 10 * v + unsigned(*s - '0')) > high) return false;
    }
    value = v;
    return true;
}

static int fresh(const char *name) {
    return openat(take.dir, name, O_WRONLY | O_CLOEXEC | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
}

// A refused write, stale run, unretired buffer or failed engine call must never yield a complete take.
static bool mark(const char *name) {
    const int fd = fresh(name);
    if (fd < 0) return false;
    const bool ok = dprintf(fd, "ZERO_LS_1 %u %u %u\n", unsigned(take.mode), take.goal, take.skip) > 0;
    return close(fd) == 0 && ok;
}

static bool start() {
    take.mode = zero_requested_pattern();
    if (take.mode == ZERO_INACTIVE) return false;
    if (!number("ZERO_LS_FRAMES", limit, take.goal) || !take.goal ||
        !number("ZERO_LS_SKIP", 1000000, take.skip)) {
        stop("bad frame interval");
        return false;
    }
    const int d = open(getenv("ZERO_LS_CAPTURE"), O_RDONLY | O_CLOEXEC | O_DIRECTORY | O_NOFOLLOW);
    struct stat info{};
    if (d < 0 || fstat(d, &info) || !S_ISDIR(info.st_mode) || info.st_uid != geteuid() ||
        (info.st_mode & 0777) != 0700) {
        if (d >= 0) close(d);
        stop("private capture directory required");
        return false;
    }
    take.dir = d;
    int other = dup(d);
    DIR *scan = other >= 0 ? fdopendir(other) : nullptr;
    if (!scan) {
        if (other >= 0) close(other);
        stop("cannot scan directory");
        return false;
    }
    bool empty = true;
    errno = 0;
    while (dirent *e = readdir(scan)) {
        if (strcmp(e->d_name, ".") && strcmp(e->d_name, "..")) { empty = false; break; }
    }
    const bool ok = errno == 0 && empty;
    closedir(scan);
    if (!ok || !mark("capture.start")) {
        stop("directory occupied or locked");
        return false;
    }
    std::fprintf(stderr, "ZERO_LS armed pattern=%u skip=%u frames=%u\n",
                 unsigned(take.mode), take.skip, take.goal);
    return true;
}

static bool requested() {
    static const bool active = start();
    return active;
}

static unsigned stride(VkFormat fmt) {
    if (fmt == VK_FORMAT_R16G16B16A16_SFLOAT) return 8;
    if (fmt == VK_FORMAT_B10G11R11_UFLOAT_PACK32) return 4;
    return 0;
}

static bool fits(const TemporalImage &im, unsigned w, unsigned h) {
    return im.image && im.width >= w && im.height >= h &&
           (im.usage & VK_IMAGE_USAGE_TRANSFER_SRC_BIT);
}

static bool match(const TemporalFrame &f, unsigned index) {
    const float x = f.jitter[0], y = f.jitter[1];
    if (!std::isfinite(x) || !std::isfinite(y)) return false;
    if (take.mode == ZERO_NATIVE) return std::fabs(x) <= .51f && std::fabs(y) <= .51f;
    float px[2]{};
    if (take.mode == ZERO_RGSS) zero_rgss(index, px);
    return std::fabs(px[0] - x) <= .0002f && std::fabs(px[1] - y) <= .0002f;
}

// Copy only the active top-left rectangle. Restore GENERAL for both the
// provider and the renderer, even when the provider rejects an evaluation.
static void image_copy(VkCommandBuffer cmd, const Record &r, const TemporalImage &im,
                       unsigned plane, unsigned w, unsigned h) {
    VkImageMemoryBarrier2 b{};
    b.sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2;
    b.srcStageMask = VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT;
    b.srcAccessMask = VK_ACCESS_2_MEMORY_WRITE_BIT | VK_ACCESS_2_MEMORY_READ_BIT;
    b.dstStageMask = VK_PIPELINE_STAGE_2_COPY_BIT;
    b.dstAccessMask = VK_ACCESS_2_TRANSFER_READ_BIT;
    b.oldLayout = VK_IMAGE_LAYOUT_GENERAL;
    b.newLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
    b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    b.image = im.image;
    b.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    VkDependencyInfo info{};
    info.sType = VK_STRUCTURE_TYPE_DEPENDENCY_INFO;
    info.imageMemoryBarrierCount = 1;
    info.pImageMemoryBarriers = &b;
    vkCmdPipelineBarrier2(cmd, &info);
    VkBufferImageCopy c{};
    c.bufferOffset = r.offset[plane];
    c.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
    c.imageExtent = {w, h, 1};
    vkCmdCopyImageToBuffer(cmd, im.image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, r.buffer, 1, &c);
    b.srcStageMask = VK_PIPELINE_STAGE_2_COPY_BIT;
    b.srcAccessMask = VK_ACCESS_2_TRANSFER_READ_BIT;
    b.dstStageMask = VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT;
    b.dstAccessMask = VK_ACCESS_2_MEMORY_READ_BIT | VK_ACCESS_2_MEMORY_WRITE_BIT;
    b.oldLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
    b.newLayout = VK_IMAGE_LAYOUT_GENERAL;
    vkCmdPipelineBarrier2(cmd, &info);
}

static Record *before(VkCommandBuffer cmd, const TemporalFrame &f, uint64_t now,
                      bool dlss_ldr, bool motion, int actors) {
    if (!requested() || take.failed || take.started == take.goal) return nullptr;
    const unsigned rw = f.render_w, rh = f.render_h, ow = f.output.width, oh = f.output.height;
    const unsigned serial = take.seen++, index = take.started;
    if (serial < take.skip) return nullptr;
    const auto &first = take.records[0];
    const bool valid = dlss_ldr && !f.depth_reversed && stride(f.color.format) &&
        f.output.format == f.color.format && f.depth.format == VK_FORMAT_R32_SFLOAT &&
        f.motion.format == VK_FORMAT_R16G16_SFLOAT && rw >= 64 && rh >= 64 &&
        ow <= 4096 && oh <= 4096 && rw < ow && rh < oh &&
        fits(f.color, rw, rh) && fits(f.depth, rw, rh) && fits(f.motion, rw, rh) &&
        fits(f.output, ow, oh) && match(f, index);
    if (!index && !valid) {
        if (((serial - take.skip) & 63u) == 0) {
            std::fprintf(stderr, "ZERO_LS waiting pass=%u ldr=%u %ux%u->%ux%u jitter=%.7g,%.7g\n",
                         serial, unsigned(dlss_ldr), rw, rh, ow, oh, f.jitter[0], f.jitter[1]);
        }
        return nullptr;
    }
    if (!valid || (index && (f.reset || !motion || now != first.frame + index ||
        rw != first.f.render_w || rh != first.f.render_h || ow != first.f.output.width ||
        oh != first.f.output.height || f.color.format != first.f.color.format ||
        f.color.width != first.f.color.width || f.color.height != first.f.color.height))) {
        stop("changed extent, phase, reset, gap, duplicate or unsupported frame");
        return nullptr;
    }
    Record &r = take.records[index];
    r.index = index;
    r.number = serial;
    r.f = f;
    r.frame = now;
    r.retire = vk_retirement_value();
    r.motion = motion;
    r.actors = actors;
    const uint64_t pixels = uint64_t(rw) * rh;
    r.bytes[0] = pixels * stride(f.color.format);
    r.bytes[1] = r.bytes[2] = pixels * 4;
    r.bytes[3] = uint64_t(ow) * oh * stride(f.output.format);
    for (unsigned i = 0; i < 4; ++i) {
        r.offset[i] = (r.size + 255) & ~uint64_t(255);
        r.size = r.offset[i] + r.bytes[i];
    }
    if (!r.retire || r.size * take.goal > 1024 * MiB || r.size + take.pending > 256 * MiB ||
        !create_buffer_cached(r.size, VK_BUFFER_USAGE_TRANSFER_DST_BIT,
                              r.buffer, r.allocation, &r.mapped, true)) {
        stop("timeline, size budget or staging failure");
        return nullptr;
    }
    if (!r.mapped) {
        destroy_buffer(r.buffer, r.allocation);
        stop("unmapped staging buffer");
        return nullptr;
    }
    ++take.started;
    take.pending += r.size;
    image_copy(cmd, r, f.color, 0, rw, rh);
    image_copy(cmd, r, f.depth, 1, rw, rh);
    image_copy(cmd, r, f.motion, 2, rw, rh);
    return &r;
}

static void after(VkCommandBuffer cmd, Record &r) {
    image_copy(cmd, r, r.f.output, 3, r.f.output.width, r.f.output.height);
    VkMemoryBarrier2 b{};
    b.sType = VK_STRUCTURE_TYPE_MEMORY_BARRIER_2;
    b.srcStageMask = VK_PIPELINE_STAGE_2_COPY_BIT;
    b.srcAccessMask = VK_ACCESS_2_TRANSFER_WRITE_BIT;
    b.dstStageMask = VK_PIPELINE_STAGE_2_HOST_BIT;
    b.dstAccessMask = VK_ACCESS_2_HOST_READ_BIT;
    VkDependencyInfo info{};
    info.sType = VK_STRUCTURE_TYPE_DEPENDENCY_INFO;
    info.memoryBarrierCount = 1;
    info.pMemoryBarriers = &b;
    vkCmdPipelineBarrier2(cmd, &info);
    r.good = true;
}

static bool write_plane(int fd, const unsigned char *data, uint64_t n) {
    while (n) {
        const ssize_t wrote = write(fd, data, n);
        if (wrote < 0 && errno == EINTR) continue;
        if (wrote <= 0) return false;
        n -= uint64_t(wrote);
        data += wrote;
    }
    return true;
}

static bool publish(const Record &r) {
    char name[32];
    std::snprintf(name, sizeof name, "%03u.frame", r.index);
    const int fd = fresh(name);
    if (fd < 0) return false;
    const auto &f = r.f;
    bool ok = dprintf(fd, "ZERO_LS_1 %u %u %llu %u %u %u %u %u %u %u %.9g %.9g %u %u %u %d %.9g %.9g %.9g",
        r.index, r.number, (unsigned long long)r.frame, f.render_w, f.render_h,
        f.output.width, f.output.height, f.color.width, f.color.height,
        unsigned(f.color.format), f.jitter[0], f.jitter[1], f.jitter_phases,
        unsigned(f.reset), unsigned(r.motion), r.actors, f.near_z, f.far_z, f.fov_y) > 0;
    for (float p : f.projection) ok = ok && dprintf(fd, " %.9g", p) > 0;
    ok = ok && dprintf(fd, "\n") > 0;
    for (unsigned i = 0; i < 4 && ok; ++i) {
        const auto *data = static_cast<const unsigned char *>(r.mapped) + r.offset[i];
        ok = write_plane(fd, data, r.bytes[i]);  // never expose staging padding
    }
    return close(fd) == 0 && ok;
}

// Release through the renderer's own completed-work queue, including failures.
// Its shutdown drain can also run callbacks on an incomplete submission.
static void retire(Record &r) {
    if (!take.failed && (!r.good || vk_timeline_completed() < r.retire ||
        !invalidate_mapped_checked(r.allocation, r.size) || !publish(r))) {
        stop("evaluation, retirement or write failed");
    }
    destroy_buffer(r.buffer, r.allocation);
    take.pending -= r.size;
    if (!take.failed && ++take.written == take.goal) {
        if (!mark("capture.done")) { stop("completion marker failure"); return; }
        close(take.dir);
        take.dir = -1;
        std::fprintf(stderr, "ZERO_LS complete %u frames\n", take.goal);
    }
}

}  // namespace zero_capture
}  // namespace
}  // namespace mkwvk
