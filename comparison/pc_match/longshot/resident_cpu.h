// CPU Vulkan smoke fixture. This file is never included by a provider build.
#ifndef RZ_CPU_TEST
#error Test fixture only
#endif
struct Worker {
    static constexpr auto layout = VK_IMAGE_LAYOUT_GENERAL;
    Worker(Replay &v, const Clip &clip, const fs::path &) {
        v.start({}, 0);
        require(v.props.deviceType == VK_PHYSICAL_DEVICE_TYPE_CPU, "software driver required");
        v.prepare(clip, {}, false);
        std::cout << "provider CPU-test\n";
    }
    void run(Replay &v, const Clip &, Label label) {
        VkClearColorValue color{};
        color.float32[0] = (label.frame % 2) ? 1.0f : 0.0f;
        color.float32[1] = label.reset ? 1.0f : 0.0f;
        color.float32[3] = 1;
        vkCmdClearColorImage(v.cmd, v.out.object, VK_IMAGE_LAYOUT_GENERAL, &color, 1, &range);
    }
    void finish() {}
};
