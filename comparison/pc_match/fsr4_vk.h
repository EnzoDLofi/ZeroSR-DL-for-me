// Independent fsr4-vk 4.1.1 INT8 compatibility arm via the FidelityFX C API.
// A different provider (including FSR 3 or FP8) is a failed observation.
#pragma once
#include <cfloat>
#include <cstdlib>
#include <dlfcn.h>
#define __declspec(x)
#include <api/include/vk/ffx_api_vk.h>
#include <upscalers/include/ffx_upscale.h>
#undef __declspec

static void ffx_check(ffxReturnCode_t code, const char *what) {
    if (code != FFX_API_RETURN_OK)
        throw std::runtime_error(std::string(what) + " returned " + std::to_string(code));
}
#define FFX(expr) ffx_check((expr), #expr)

struct FfxSession {
    void *module{};
    ffxContext context{};
    PfnFfxDestroyContext destroy{};
    PfnFfxDispatch dispatch{};
    ffxCreateBackendVKDesc_DEPRECATED backend{};
    ffxCreateContextDescUpscale desc{};
    ~FfxSession() {
        if (context && destroy) destroy(&context, nullptr);
        if (module) dlclose(module);
    }
    template <typename T> T symbol(const char *name) {
        auto fn = reinterpret_cast<T>(dlsym(module, name));
        require(fn, name);
        return fn;
    }
};

struct Worker : FfxSession {
    static constexpr auto layout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
    Worker(Replay &v, const Clip &clip, const fs::path &library) {
        // This compatibility build pads the INT8 working grid and drifts
        // across unaligned targets. Keep the input dimensions independent.
        require(clip.ow % 8 == 0 && clip.oh % 8 == 0, "fsr4-vk requires 8-aligned output dimensions");
        // Explicit process-local settings. Log to this replay's own directory.
        setenv("FSR4_VK_MODEL", "int8", 1);
        setenv("FSR4_VK_WATERMARK", "0", 1);
        setenv("FSR4_VK_DEBUG_VIEW", "0", 1);
        setenv("FSR4_VK_LOG_PATH", "./fsr4.log", 1);
        setenv("FSR4_VK_EXTENSIVE_LOG", "1", 1);
        v.start({}, 0);
        v.prepare(clip, {VK_EXT_DESCRIPTOR_BUFFER_EXTENSION_NAME,
                         VK_KHR_COMPUTE_SHADER_DERIVATIVES_EXTENSION_NAME}, true);
        module = dlopen(library.c_str(), RTLD_NOW | RTLD_LOCAL);
        if (!module) throw std::runtime_error(dlerror());
        auto create = symbol<PfnFfxCreateContext>("ffxCreateContext");
        auto query = symbol<PfnFfxQuery>("ffxQuery");
        destroy = symbol<PfnFfxDestroyContext>("ffxDestroyContext");
        dispatch = symbol<PfnFfxDispatch>("ffxDispatch");

        // The compatibility library expects backend ID 3, the original
        // Vulkan API descriptor still declared in current FidelityFX SDKs.
        backend.header.type = FFX_API_CREATE_CONTEXT_DESC_TYPE_BACKEND_VK_DEPRECATED;
        backend.vkDevice = v.device;
        backend.vkPhysicalDevice = v.gpu;
        backend.vkDeviceProcAddr = vkGetDeviceProcAddr;
        desc.header.type = FFX_API_CREATE_CONTEXT_DESC_TYPE_UPSCALE;
        desc.header.pNext = &backend.header;
        desc.maxRenderSize = {clip.w, clip.h};
        desc.maxUpscaleSize = {clip.ow, clip.oh};
        desc.flags = FFX_UPSCALE_ENABLE_DEPTH_INVERTED | FFX_UPSCALE_ENABLE_NON_LINEAR_COLORSPACE;
        if (!clip.measured_camera) desc.flags |= FFX_UPSCALE_ENABLE_DEPTH_INFINITE;
#ifdef ZERO_VARIABLE
        if (clip.dynamic) desc.flags |= FFX_UPSCALE_ENABLE_DYNAMIC_RESOLUTION;
        if (clip.auto_exposure) desc.flags |= FFX_UPSCALE_ENABLE_AUTO_EXPOSURE;
#endif
        FFX(create(&context, &desc.header, nullptr));
        ffxQueryGetProviderVersion ver{};
        ver.header.type = FFX_API_QUERY_DESC_TYPE_GET_PROVIDER_VERSION;
        FFX(query(&context, &ver.header));
        constexpr uint64_t expected = (0xF5A5CA1FULL << 32) | FFX_UPSCALER_MAKE_VERSION(4, 1, 1);
        require(ver.versionName && std::string(ver.versionName) == "4.1.1 Vulkan INT8" &&
                ver.versionId == expected, "unexpected FSR model/provider");
#ifdef ZERO_VARIABLE
        if (clip.query_jitter) {
            require(!clip.dynamic, "one SDK jitter cycle requires a fixed size");
            int32_t n = 0;
            ffxQueryDescUpscaleGetJitterPhaseCount phases{};
            phases.header.type = FFX_API_QUERY_DESC_TYPE_UPSCALE_GETJITTERPHASECOUNT;
            phases.renderWidth = clip.w;
            phases.displayWidth = clip.ow;
            phases.pOutPhaseCount = &n;
            FFX(query(&context, &phases.header));
            require(n > 0, "invalid provider jitter length");
            for (auto label : clip.labels) {
                float x{}, y{};
                ffxQueryDescUpscaleGetJitterOffset point{};
                point.header.type = FFX_API_QUERY_DESC_TYPE_UPSCALE_GETJITTEROFFSET;
                point.index = label.frame;
                point.phaseCount = n;
                point.pOutX = &x;
                point.pOutY = &y;
                FFX(query(&context, &point.header));
                require(std::abs(x - label.x) <= 1e-6f && std::abs(y - label.y) <= 1e-6f,
                        "source differs from FFX jitter query");
                std::cout << "jitter " << label.frame << ' ' << n << ' ' << std::setprecision(9)
                          << x << ' ' << y << '\n';
            }
        }
#endif
        std::cout << "provider fsr4-vk " << ver.versionName << ' ' << ver.versionId << '\n';
    }
    void run(Replay &v, const Clip &c, Label label) {
        auto resource = [](Image &i, bool write = false) {
            return ffxApiGetResourceVK(reinterpret_cast<void *>(i.object),
                ffxApiGetImageResourceDescriptionVK(i.object, i.info, 0),
                write ? FFX_API_RESOURCE_STATE_UNORDERED_ACCESS : FFX_API_RESOURCE_STATE_COMPUTE_READ);
        };
        ffxDispatchDescUpscale e{};
        e.header.type = FFX_API_DISPATCH_DESC_TYPE_UPSCALE;
        e.commandList = v.cmd;
        e.color = resource(v.color);
        e.depth = resource(v.depth);
        e.motionVectors = resource(v.motion);
        e.exposure = resource(v.exposure);
#ifdef ZERO_VARIABLE
        if (c.auto_exposure) e.exposure = {};
#endif
        e.output = resource(v.out, true);
        if (c.reactive) e.reactive = resource(v.reactive);
        e.jitterOffset = {label.x, label.y};
        e.motionVectorScale = {1, 1};
        e.renderSize = {c.w, c.h};
        e.upscaleSize = {c.ow, c.oh};
        e.frameTimeDelta = 1000.f / c.fps;
        e.preExposure = 1;
        e.reset = label.reset;
        // The SDK expects the two plane distances swapped for inverted depth.
        e.cameraNear = c.measured_camera ? label.far_z : FLT_MAX;
        e.cameraFar = label.near_z;
        e.cameraFovAngleVertical = label.fov_y;
        e.viewSpaceToMetersFactor = 1;
        e.flags = FFX_UPSCALE_FLAG_NON_LINEAR_COLOR_SRGB;
        FFX(dispatch(&context, &e.header));
    }
    void finish() {
        FFX(destroy(&context, nullptr));
        context = nullptr;
    }
};
