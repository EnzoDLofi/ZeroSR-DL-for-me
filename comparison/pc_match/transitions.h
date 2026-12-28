// Optional fixed-output, variable-input replay. The sources are complete
// independent renders of the same timestamps, never resized copies.
#pragma once
#include <array>

struct Inputs {
    Replay &vk;
    std::vector<std::array<Image, 5>> parked;
    size_t current = 0;

    void exchange(size_t slot, const Clip *create = nullptr) {
        size_t i = 0;
        for (Image *active : {&vk.source, &vk.color, &vk.depth, &vk.motion, &vk.reactive}) {
            auto &spare = parked.at(slot)[i++];
            if (create) {
                if (active->object)
                    vk.make_image(spare, active->offset, active->info.format, create->w, create->h);
            } else {
                std::swap(*active, spare);
            }
        }
    }
    void select(size_t next) {
        if (next != current) {
            exchange(current);
            exchange(next);
            current = next;
        }
    }
    ~Inputs() {
        if (!vk.device) return;
        vkDeviceWaitIdle(vk.device);
        for (auto &row : parked) {
            for (auto &im : row) {
                vkDestroyImageView(vk.device, im.view, nullptr);
                vkDestroyImage(vk.device, im.object, nullptr);
                vkFreeMemory(vk.device, im.memory, nullptr);
            }
        }
    }
};

int main(int argc, char **argv) {
    try {
        require(argc >= 5 && argc <= 20, "usage: worker SCHEDULE OUT.rgba LIBRARY CLIP_DIR...");
        const fs::path target(argv[2]), runtime = fs::canonical(argv[3]);
        require(!fs::exists(target) && !fs::exists("vendor.part"), "output already exists");
        std::ifstream plan(argv[1]);
        std::string magic;
        bool automatic{}, query{}, quality{};
        require((plan >> magic >> automatic >> query >> quality) &&
                magic == "ZERO_SCHEDULE_2", "bad plan");
#if defined(ZERO_FSR4)
        require(!quality, "quality override belongs to NGX");
#endif
        std::vector<Clip> clips;
        for (int i = 4; i < argc; ++i) {
            auto &c = clips.emplace_back(argv[i]);
            auto &m = clips.front();
            require(!c.measured_camera && c.w <= m.w && c.h <= m.h &&
                    c.ow == m.ow && c.oh == m.oh && c.fps == m.fps &&
                    c.count == m.count && c.reactive == m.reactive, "inconsistent sources");
            c.auto_exposure = automatic;
            c.dynamic = argc > 5;
            c.query_jitter = query;
            c.force_quality = quality;
        }
        auto &maximum = clips.front();
        std::vector<unsigned> slots;
        for (unsigned f = 0; f < maximum.count; ++f) {
            unsigned frame{}, slot{};
            bool reset{};
            float fov{};
            require((plan >> frame >> slot >> reset >> fov) && frame == f &&
                    slot < clips.size() && fov > 0 && fov < 3.14159265f, "bad schedule");
            auto &label = clips[slot].labels[f];
            require(!label.reset || reset, "schedule removes an engine reset");
            label.reset = reset;
            label.fov_y = fov;
            slots.push_back(slot);
        }
        require(!(plan >> magic), "trailing schedule");
        std::cout << "signals all reactive " << maximum.reactive << '\n';
        std::cout << "plan " << clips.size() << ' ' << automatic << ' ' << query
                  << ' ' << quality << '\n';
        Replay vk;
        Inputs inputs{vk};
        Worker worker(vk, maximum, runtime);
        inputs.parked.resize(clips.size());
        for (size_t i = 1; i < clips.size(); ++i)
            inputs.exchange(i, &clips[i]);
        std::ofstream out("vendor.part", std::ios::binary);
        out.exceptions(std::ios::failbit | std::ios::badbit);
        for (unsigned f = 0; f < maximum.count; ++f) {
            const unsigned slot = slots[f];
            inputs.select(slot);
            const auto &c = clips[slot];
            const auto label = c.labels[f];
            const fs::path root(argv[slot + 4]);
            auto read = [&](const char *name, const Image &im, size_t bpp) {
                require(im.info.extent.width == c.w && im.info.extent.height == c.h,
                        "incorrect input extent");
                std::ifstream in(root / name, std::ios::binary);
                auto size = bpp * c.w * c.h;
                require(bool(in.seekg(size * f).read(vk.mapped + im.offset, size)), "bad read");
            };
            read("in.rgba", vk.source, 4);
            read("motion.rg16f", vk.motion, 4);
            read("depth.r32f", vk.depth, 4);
            if (c.reactive) read("reactive.r8", vk.reactive, 1);
            vk.upload(worker.layout);
            worker.run(vk, c, label);
            double us = vk.readback();
            out.write(vk.mapped + vk.displayed.offset, size_t(c.ow) * c.oh * 4);
            std::cout << "size " << f << ' ' << slot << ' ' << c.w << ' ' << c.h << ' '
                      << std::fixed << std::setprecision(9) << label.x << ' ' << label.y << ' '
                      << label.fov_y << '\n';
            std::cout << "frame " << f << ' ' << std::fixed << std::setprecision(3)
                      << us << ' ' << label.reset << '\n';
        }
        out.close();
        worker.finish();
        fs::rename("vendor.part", target);
        return 0;
    } catch (const std::exception &e) {
        std::cerr << "schedule: " << e.what() << '\n';
        return 1;
    }
}
