// Native Linux DLSS Super Resolution through a locally installed NGX SDK.
// Fail if NGX chooses a different library from the one in the run manifest.
#pragma once
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <nvsdk_ngx_helpers.h>
#include <nvsdk_ngx_helpers_vk.h>

static void ngx_check(NVSDK_NGX_Result r, const char *what) {
    if (NVSDK_NGX_FAILED(r)) {
        char code[32];
        snprintf(code, sizeof(code), "0x%x", unsigned(r));
        throw std::runtime_error(std::string(what) + " returned " + code);
    }
}
#define NGX(expr) ngx_check((expr), #expr)

struct NgxSession {
    NVSDK_NGX_Parameter *params{};
    NVSDK_NGX_Handle *feature{};
    VkDevice device{};
    ~NgxSession() {
        if (feature) NVSDK_NGX_VULKAN_ReleaseFeature(feature);
        if (params) NVSDK_NGX_VULKAN_DestroyParameters(params);
        if (device) NVSDK_NGX_VULKAN_Shutdown1(device);
    }
};

struct Worker : NgxSession {
    static constexpr auto layout = VK_IMAGE_LAYOUT_GENERAL;
    std::wstring cache = fs::current_path().wstring(), folder;
    const wchar_t *path{};
#ifdef ZERO_VARIABLE
    unsigned lo_w{}, lo_h{}, hi_w{}, hi_h{};
#endif
    NVSDK_NGX_FeatureCommonInfo info{};
    static constexpr const char *project = "c3df81a5-e81c-4067-825e-901b16519803";
    Worker(Replay &v, const Clip &clip, const fs::path &library) : folder(library.parent_path().wstring()) {
        // NGX selects the library by name in this directory. A new UUID identifies
        // this harness as a custom engine independent of any game.
        path = folder.c_str();
        info.PathListInfo = {&path, 1};
        NVSDK_NGX_FeatureDiscoveryInfo f{};
        f.SDKVersion = NVSDK_NGX_Version_API;
        f.FeatureID = NVSDK_NGX_Feature_SuperSampling;
        f.Identifier.IdentifierType = NVSDK_NGX_Application_Identifier_Type_Project_Id;
        f.Identifier.v.ProjectDesc = {project, NVSDK_NGX_ENGINE_TYPE_CUSTOM, "1"};
        f.ApplicationDataPath = cache.c_str();
        f.FeatureInfo = &info;
        auto extensions = [&](bool device) {
            uint32_t n{};
            VkExtensionProperties *props{};
            if (device)
                NGX(NVSDK_NGX_VULKAN_GetFeatureDeviceExtensionRequirements(v.instance, v.gpu, &f, &n, &props));
            else NGX(NVSDK_NGX_VULKAN_GetFeatureInstanceExtensionRequirements(&f, &n, &props));
            Names names;
            for (uint32_t i = 0; i < n; ++i) names.push_back(props[i].extensionName);
            return names;
        };
        v.start(extensions(false), 0x10de);
        v.prepare(clip, extensions(true), false);
        NGX(NVSDK_NGX_VULKAN_Init_with_ProjectID(project, NVSDK_NGX_ENGINE_TYPE_CUSTOM, "1",
            cache.c_str(), v.instance, v.gpu, v.device, vkGetInstanceProcAddr, vkGetDeviceProcAddr, &info));
        device = v.device;
        NGX(NVSDK_NGX_VULKAN_GetCapabilityParameters(&params));
        int available{};
        NGX(params->Get(NVSDK_NGX_Parameter_SuperSampling_Available, &available));
        require(available, "NGX has no DLSS Super Resolution");
        auto mode = clip.w == clip.ow && clip.h == clip.oh ? NVSDK_NGX_PerfQuality_Value_DLAA :
            clip.ow >= clip.w * 1.9f ? NVSDK_NGX_PerfQuality_Value_MaxPerf :
            clip.ow >= clip.w * 1.65f ? NVSDK_NGX_PerfQuality_Value_Balanced :
            NVSDK_NGX_PerfQuality_Value_MaxQuality;
#ifdef ZERO_VARIABLE
        // The 540p control uses the same Quality mode as a DRS interval
        // which starts at 900p. Runtime-reported dimensions remain binding.
        if (clip.force_quality) mode = NVSDK_NGX_PerfQuality_Value_MaxQuality;
#endif
        unsigned w{}, h{}, maxw{}, maxh{}, minw{}, minh{};
        float sharp{};
        NGX(NGX_DLSS_GET_OPTIMAL_SETTINGS(params, clip.ow, clip.oh, mode, &w, &h, &maxw, &maxh,
                                           &minw, &minh, &sharp));
        std::cout << "settings " << mode << ' ' << w << ' ' << h << ' ' << minw << ' ' << minh
                  << ' ' << maxw << ' ' << maxh << '\n';
        require(clip.w >= minw && clip.w <= maxw && clip.h >= minh && clip.h <= maxh,
                "input outside NGX render range");
        NVSDK_NGX_DLSS_Create_Params create{};
        create.Feature = {clip.w, clip.h, clip.ow, clip.oh, mode};
        create.InFeatureCreateFlags = NVSDK_NGX_DLSS_Feature_Flags_DepthInverted |
                                      NVSDK_NGX_DLSS_Feature_Flags_MVLowRes;
#ifdef ZERO_VARIABLE
        require(!clip.query_jitter, "NGX does not supply jitter positions");
        lo_w = minw; lo_h = minh; hi_w = maxw; hi_h = maxh;
        if (clip.force_quality) {
            require(w >= clip.w && h >= clip.h, "input exceeds Quality recommendation");
            create.Feature = {w, h, clip.ow, clip.oh, mode};
        }
        std::cout << "capacity " << (clip.force_quality ? w : clip.w) << ' '
                  << (clip.force_quality ? h : clip.h) << '\n';
        if (clip.auto_exposure) create.InFeatureCreateFlags |= NVSDK_NGX_DLSS_Feature_Flags_AutoExposure;
#endif
        v.begin();
        NGX(NGX_VULKAN_CREATE_DLSS_EXT1(device, v.cmd, 1, 1, &feature, params, &create));
        v.submit();
        // The Linux driver may dlopen an anonymous copy via /proc/self/fd/N
        // and close the descriptor. Require the complete NGX source path on
        // that executable memfd, or the original file's device and inode.
        struct stat file{};
        require(!stat(library.c_str(), &file), "cannot identify runtime");
        std::ifstream maps("/proc/self/maps");
        std::string line;
        bool matched = false;
        while (std::getline(maps, line)) {
            if (line.find("libnvidia-ngx-dlss.so") == line.npos) continue;
            unsigned major_id{}, minor_id{};
            unsigned long long inode{};
            char flags[5]{};
            require(sscanf(line.c_str(), "%*s %4s %*s %x:%x %llu", flags, &major_id,
                           &minor_id, &inode) == 4, "invalid NGX mapping");
            if (flags[2] == 'x') {
                std::string suffix = " /memfd:" + library.string() + " (deleted)";
                bool copy = line.size() >= suffix.size() &&
                    line.compare(line.size() - suffix.size(), suffix.size(), suffix) == 0;
                require(copy || (makedev(major_id, minor_id) == file.st_dev && inode == file.st_ino),
                        "different NGX runtime");
                matched = true;
            }
        }
        require(matched, "NGX runtime unavailable");
        std::cout << "provider dlss-native " << library.filename().string() << '\n';
    }
    void run(Replay &v, const Clip &c, Label label) {
        auto resource = [](Image &i, bool write = false) {
            return NVSDK_NGX_Create_ImageView_Resource_VK(i.view, i.object, range, i.info.format,
                                                          i.info.extent.width, i.info.extent.height, write);
        };
        auto color = resource(v.color), depth = resource(v.depth), motion = resource(v.motion);
        auto exposure = resource(v.exposure), out = resource(v.out, true);
        NVSDK_NGX_VK_DLSS_Eval_Params eval{};
        eval.Feature.pInColor = &color;
        eval.Feature.pInOutput = &out;
        eval.pInDepth = &depth;
        eval.pInMotionVectors = &motion;
        eval.pInExposureTexture = &exposure;
#ifdef ZERO_VARIABLE
        require(c.w >= lo_w && c.w <= hi_w && c.h >= lo_h && c.h <= hi_h, "DRS outside NGX range");
        if (c.auto_exposure) eval.pInExposureTexture = nullptr;
#endif
        NVSDK_NGX_Resource_VK reactive{};
        if (c.reactive) {
            reactive = resource(v.reactive);
            eval.pInBiasCurrentColorMask = &reactive;
        }
        eval.InRenderSubrectDimensions = {c.w, c.h};
        eval.InMVScaleX = eval.InMVScaleY = 1;
        eval.InJitterOffsetX = label.x;
        eval.InJitterOffsetY = label.y;
        eval.InReset = label.reset;
        eval.InFrameTimeDeltaInMsec = 1000.f / c.fps;
        eval.InPreExposure = eval.InExposureScale = 1;
        NGX(NGX_VULKAN_EVALUATE_DLSS_EXT(v.cmd, feature, params, &eval));
    }
    void finish() {
        NGX(NVSDK_NGX_VULKAN_ReleaseFeature(feature));
        feature = nullptr;
        NGX(NVSDK_NGX_VULKAN_DestroyParameters(params));
        params = nullptr;
        NGX(NVSDK_NGX_VULKAN_Shutdown1(device));
        device = nullptr;
    }
};
