// Compile only in private scratch with the exact matched replay headers.
#define main rz_archive_main
#include "replay.cpp"
#undef main
#include "resident.h"

struct ResidentInput {
    Image color, motion, depth;
    void load(Replay &v) {
        v.make_image(color, v.color.offset, v.color.info.format, RZ_IN_W, RZ_IN_H);
        v.make_image(motion, v.motion.offset, v.motion.info.format, RZ_IN_W, RZ_IN_H);
        v.make_image(depth, v.depth.offset, v.depth.info.format, RZ_IN_W, RZ_IN_H);
    }
    void exchange(Replay &v) {
        std::swap(color, v.color);
        std::swap(motion, v.motion);
        std::swap(depth, v.depth);
    }
    void discard(Replay &v) {
        for (auto p : {&color, &motion, &depth}) {
            vkDestroyImageView(v.device, p->view, nullptr);
            vkDestroyImage(v.device, p->object, nullptr);
            vkFreeMemory(v.device, p->memory, nullptr);
        }
    }
};

int main(int argc, char **argv) {
    try {
        require(argc == 5 && std::string(argv[4]) == "all", "fixed pilot required");
        const fs::path root(argv[1]), target(argv[2]), runtime = fs::canonical(argv[3]);
        require(!fs::exists(target), "existing output");
        Clip clip(root);
        require(clip.measured_camera && !clip.reactive && clip.count == RZ_N &&
                clip.w == RZ_IN_W && clip.h == RZ_IN_H && clip.ow == RZ_W && clip.oh == RZ_H,
                "different pilot geometry");
        std::cout << "signals all reactive 0\ncamera reversed-finite per-frame\n";
        Replay v;
        Worker worker(v, clip, runtime);
        rz_init(v.device, v.gpu, v.queue, v.cmd, v.mask, v.props.limits.timestampPeriod);
        require(!rz.shadow, "unexpected verifier");
        ResidentInput inputs[RZ_N];
        {
            std::ifstream color(root / "in.rgba", std::ios::binary);
            std::ifstream depth(root / "depth.r32f", std::ios::binary);
            std::ifstream motion(root / "motion.rg16f", std::ios::binary);
            const size_t bytes = size_t(clip.w) * clip.h * 4;
            for (unsigned i = 0; i < RZ_N; ++i) {
                require(clip.labels[i].frame == int(i) && clip.labels[i].reset == (i == 0), "bad reset");
                inputs[i].load(v);
                inputs[i].exchange(v);
                require(color.read(v.mapped + v.source.offset, bytes) &&
                        motion.read(v.mapped + v.motion.offset, bytes) &&
                        depth.read(v.mapped + v.depth.offset, bytes), "truncated input");
                v.upload(worker.layout);
                v.submit();
                inputs[i].exchange(v);
            }
        }
        for (unsigned pass = 0; pass < rz.warm + rz.cycles + 2; ++pass) {
            rz_phase(pass);
            for (unsigned i = 0; i < RZ_N; ++i) {
                inputs[i].exchange(v);
                rz_record();
                v.out.transition(v.cmd, VK_IMAGE_LAYOUT_GENERAL, VK_ACCESS_SHADER_READ_BIT |
                                 VK_ACCESS_SHADER_WRITE_BIT | VK_ACCESS_TRANSFER_WRITE_BIT);
                rz_start(i);
                worker.run(v, clip, clip.labels[i]);
                rz_end();
                if (rz.snapshot) {
                    v.convert(v.out, v.displayed);
                    v.displayed.transition(v.cmd, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, VK_ACCESS_TRANSFER_READ_BIT);
                    rz_copy(v.displayed.object);
                }
                rz_submit();
                rz_retire();
                inputs[i].exchange(v);
            }
        }
        worker.finish();
        FILE *out = fopen(target.c_str(), "wbx");
        require(out, "cannot create snapshot");
        rz_finish(out);
        require(!fclose(out), "failed snapshot");
        for (auto &input : inputs) input.discard(v);
        return 0;
    } catch (const std::exception &e) {
        std::cerr << "resident: " << e.what() << '\n';
        return 1;
    }
}
