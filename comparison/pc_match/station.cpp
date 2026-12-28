// Independent station family for run.py. Top-down coordinates throughout.
// No game assets, compositor code, model inputs or texture files are shared
// with temporal_bench/render.cpp. Only the capture protocol is common.
#include "station_gl.h"

static Byte encode[65536];
static Half decode[256];
static Byte srgb(Half h) {
    uint16_t i;
    std::memcpy(&i, &h, sizeof(h));
    return encode[i];
}
static void transfer() {
    for (uint32_t i = 0; i < 65536; ++i) {
        Half raw;
        uint16_t v = i;
        std::memcpy(&raw, &v, sizeof(raw));
        float x = raw;
        if (!(x >= 0.f && x <= 1.f))
            continue;
        float y = x <= .0031308f ? x * 12.92f : 1.055f * std::pow(x, 1.f / 2.4f) - .055f;
        encode[i] = Byte(std::lround(y * 255));
    }
    for (int i = 0; i < 256; ++i) {
        float x = i / 255.f;
        decode[i] = Half(x <= .04045f ? x / 12.92f : std::pow((x + .055f) / 1.055f, 2.4f));
        check(srgb(decode[i]) == i, "transfer mismatch");
    }
}
static RGBA output(Pixel p) {
    return {srgb(p.r), srgb(p.g), srgb(p.b), 255};
}

// A small screen-space route indicator. Fixed and post use the same
// output-space coverage and linear blend, including the translucent panel.
struct Paint {
    float r, g, b, alpha;
};
static Paint hud(float x, float y, int f) {
    x -= 53.25f;
    y -= 42.5f;
    if (x < 0 || y < 0 || x >= 322 || y >= 84 || x + y < 10 || x + y > 396)
        return {};
    const Paint paper{.94f, .95f, .92f, 1}, accent{.27f, .91f, .75f, 1}, gold{1, .61f, .17f, 1};
    if (x < 5 || (y >= 80.f && x < 148))
        return accent;
    if (x > 22 && x < 63 && std::abs(y - 40.f) < 1.8f)
        return paper;
    if (std::abs(x + std::abs(y - 40.f) - 62.f) < 2.5f && std::abs(y - 40.f) < 17.f)
        return paper;
    if (x >= 84 && x < 280 && y >= 58 && y < 61)
        return x < 157.f + float(f % 29) * 3.f ? gold : Paint{.18f, .25f, .31f, 1};
    if (x >= 83 && x < 286 && y >= 14 && y < 44) {
        // R T E   0 2. Glyph cells sit between input centres at most scales.
        static const int text[] = {0x6BAD, 0x7492, 0x79A7, 0, 0x7B6F, 0x73E7};
        int a = int((x - 83.f) / 8.5f), b = int((y - 14.f) / 6.f);
        if (a % 4 < 3 && ((text[a / 4] >> (14 - (a % 4 + 3 * b))) & 1))
            return a >= 16 ? gold : paper;
    }
    if (std::hypot(x - 298.f, y - 59.f) < 4.25f)
        return accent;
    return {.014f, .026f, .052f, .84f};
}

template <class F> static void each_hud(int w, int h, int f, Label label, bool display, F apply) {
    const int n = display ? 4 : 1;
    const float sx = 1920.f / w, sy = 1080.f / h;
    for (int y = std::max(0, int(40 / sy) - 1); y < std::min(h, int(130 / sy) + 2); ++y) {
        for (int x = std::max(0, int(50 / sx) - 1); x < std::min(w, int(380 / sx) + 2); ++x) {
            Paint sum{};
            for (int v = 0; v < n; ++v)
                for (int u = 0; u < n; ++u) {
                    auto p = hud((x + (u + .5f) / n - label.x) * sx, (y + (v + .5f) / n - label.y) * sy, f);
                    sum.r += p.r * p.alpha;
                    sum.g += p.g * p.alpha;
                    sum.b += p.b * p.alpha;
                    sum.alpha += p.alpha;
                }
            if (!sum.alpha)
                continue;
            const float scale = 1.f / (n * n);
            Paint p{sum.r * scale, sum.g * scale, sum.b * scale, sum.alpha * scale};
            bool center = hud((x + .5f - label.x) * sx, (y + .5f - label.y) * sy, f).alpha > 0;
            apply(size_t(y) * w + x, p, center);
        }
    }
}
static void blend(Pixel &base, Paint over) {
    base.r = Half(over.r + (1 - over.alpha) * float(base.r));
    base.g = Half(over.g + (1 - over.alpha) * float(base.g));
    base.b = Half(over.b + (1 - over.alpha) * float(base.b));
}

// The post arm receives the same native HUD on every output. Composition
// is outside vendor/Zero GPU timings. Never modify a saved input or target.
static void overlay(fs::path src, fs::path dest, int w, int h, int frames) {
    check(w >= 64 && h >= 64 && w <= 4096 && h <= 4096 && frames >= 1 && frames <= 4096 &&
              fs::file_size(src) == size_t(w) * h * frames * 4 && !fs::exists(dest),
          "invalid private HUD stream");
    std::ifstream in(src, std::ios::binary);
    std::ofstream out(dest, std::ios::binary);
    vector<RGBA> frame(size_t(w) * h);
    for (int f = 0; f < frames; ++f) {
        check(bool(in.read(reinterpret_cast<char *>(frame.data()), frame.size() * 4)), "short input");
        each_hud(w, h, f, {}, true, [&](size_t i, Paint p, bool) {
            const RGBA c = frame[i];
            Pixel base{decode[c.r], decode[c.g], decode[c.b], 0};
            blend(base, p);
            frame[i] = output(base);
        });
        check(bool(out.write(reinterpret_cast<const char *>(frame.data()), frame.size() * 4)),
              "short output");
    }
    out.close();
    check(bool(out), "HUD write failed");
}

template <class T> static void write(std::ofstream &stream, const vector<T> &data) {
    check(bool(stream.write(reinterpret_cast<const char *>(data.data()), data.size() * sizeof(T))),
          "short image stream");
}

static void render(const fs::path &folder, const Sequence &s, const string &view, unsigned seed,
                   const string &ui, int flags, bool truth, int samples, float bias) {
    int w = truth ? s.ow : s.iw, h = truth ? s.oh : s.ih;
    size_t n = size_t(w) * h;
    vector<RGBA> rgb(n);
    vector<Pixel> pixels(n);
    vector<Light> linear(n);
    vector<Motion> motion(n);
    vector<float> depth(n);
    vector<uint32_t> ids(n);
    vector<Byte> classes(n), mask(n);
    const GLenum formats[] = {GL_RGBA16F, GL_RG16F, GL_R32F, GL_R32UI, GL_R8, GL_RGBA16F};
    GLuint tex[6];
    glCreateTextures(GL_TEXTURE_2D, 6, tex);
    for (int i = 0; i < 6; ++i) {
        glTextureStorage2D(tex[i], 1, formats[i], w, h);
        glTextureParameteri(tex[i], GL_TEXTURE_MIN_FILTER, GL_LINEAR);
        glTextureParameteri(tex[i], GL_TEXTURE_MAG_FILTER, GL_LINEAR);
        glTextureParameteri(tex[i], GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
        glTextureParameteri(tex[i], GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    }
    auto stream = [&](const char *name) {
        auto file = folder / name;
        check(!fs::exists(file), "existing image stream");
        return std::ofstream(file, std::ios::binary);
    };
    auto image = stream(truth ? "truth.rgba" : "in.rgba");
    auto flow = stream(truth ? "flow.bin" : "motion.rg16f");
    auto extra = stream(truth ? "truth.rgb16f" : "depth.r32f");
    auto map = stream(truth ? "coverage.r8" : "reactive.r8");
    std::ofstream cls, inst;
    if (truth) {
        cls = stream("id.bin");
        inst = stream("instance.u32");
    }
    glUniform2i(0, w, h);
    glUniform1f(5, truth ? 0.f : bias);
    glUniform1i(6, samples);
    glUniform1i(8, truth ? (flags & 15) : flags);
    int cut = view == "cut" ? s.count / 2 : -1;
    for (int f = 0; f < s.count; ++f) {
        int reset = truth ? !f || f == cut : s.labels[f].reset;
        int last = reset ? f : f - 1;
        float t = view == "rest" ? 0 : f * 30.f / s.fps;
        float prev = view == "rest" ? 0 : last * 30.f / s.fps;
        Pose a = camera(view, f, t, seed, cut), b = camera(view, last, prev, seed, cut);
        auto label = truth ? Label{} : s.labels[f];
        auto prior = truth ? Label{} : s.labels[last];
        glUniform4f(1, a.x, a.y, a.z, a.yaw);
        glUniform4f(2, b.x, b.y, b.z, b.yaw);
        glUniform2f(3, t, prev);
        glUniform4f(4, label.x, label.y, prior.x, prior.y);
        glUniform1i(9, reset);
        glUniform1ui(10, f);
        glBindTextureUnit(1, tex[5]);
        for (int i = 0; i < 5; ++i)
            glBindImageTexture(i, tex[i], 0, GL_FALSE, 0, GL_WRITE_ONLY, formats[i]);
        glDispatchCompute((w + 7) / 8, (h + 7) / 8, 1);
        glMemoryBarrier(GL_TEXTURE_UPDATE_BARRIER_BIT | GL_SHADER_IMAGE_ACCESS_BARRIER_BIT |
                        GL_TEXTURE_FETCH_BARRIER_BIT);
        read(tex[0], GL_RGBA, GL_HALF_FLOAT, pixels);
        read(tex[1], GL_RG, GL_HALF_FLOAT, motion);
        if (truth) {
            read(tex[3], GL_RED_INTEGER, GL_UNSIGNED_INT, ids);
            std::fill(mask.begin(), mask.end(), 0);
        } else {
            read(tex[2], GL_RED, GL_FLOAT, depth);
            read(tex[4], GL_RED, GL_UNSIGNED_BYTE, mask);
        }
        check(glGetError() == GL_NO_ERROR, "station readback");
#ifdef ZERO_EV_STEP
        // Two stops of world brightness before the HUD, in linear light.
        // The same change reaches every source, native AA and truth.
        check(s.count == 24 && flags == 3, "exposure control requires a 24-frame base scene");
        if (f >= 8 && f < 16)
            for (auto &p : pixels) {
                p.r = Half(.25f * float(p.r));
                p.g = Half(.25f * float(p.g));
                p.b = Half(.25f * float(p.b));
            }
#endif
        if (ui != "hidden" && (truth || ui != "post") && (ui != "blink" || ((f / 4) % 2 == 0))) {
            each_hud(w, h, f, ui == "shifted" ? label : Label{}, truth, [&](size_t i, Paint p, bool center) {
                blend(pixels[i], p);
                mask[i] = std::max(mask[i], Byte(std::lround(255 * p.alpha)));
                if (!center)
                    return;
                motion[i] = {};
                if (truth)
                    ids[i] = (64u << 8) | 6u;
                else
                    depth[i] = 1;
            });
        }
        for (size_t i = 0; i < n; ++i) {
            const Pixel &p = pixels[i];
            rgb[i] = output(p);
            if (truth) {
                linear[i] = {p.r, p.g, p.b};
                classes[i] = Byte(ids[i] & 255);
                ids[i] >>= 8;
            }
        }
        write(image, rgb);
        write(flow, motion);
        write(map, mask);
        if (truth) {
            write(extra, linear);
            write(inst, ids);
            write(cls, classes);
        } else
            write(extra, depth);
        std::swap(tex[0], tex[5]);
    }
    glDeleteTextures(6, tex);
    for (auto *file : {&image, &flow, &extra, &map, &cls, &inst})
        if (file->is_open()) {
            file->close();
            check(bool(*file), "station stream close");
        }
}

int main(int argc, char **argv) try {
    transfer();
    if (argc == 7 && string(argv[1]) == "overlay") {
        overlay(argv[2], argv[3], std::stoi(argv[4]), std::stoi(argv[5]), std::stoi(argv[6]));
        return 0;
    }
    check(argc == 10, "station DIR CAMERA SEED HUD BIAS TRUTH SPP EFFECT NATIVE");
    const fs::path folder = argv[1];
    const Sequence s(folder);
    unsigned seed = std::stoul(argv[3]);
    const std::map<string, int> kinds = {{"base", 3},  {"bare", 0},    {"tram", 1},     {"wind", 2},
                                         {"glass", 7}, {"sparks", 11}, {"stacked", 15}, {"grain", 19},
                                         {"taa", 35},  {"soft", 3}};
    int spp = std::stoi(argv[7]), count = int(std::sqrt(spp));
    check(count >= 2 && count <= 16 && count * count == spp, "bad truth samples");
    string effect = argv[8];
    int flags = kinds.at(effect);
    Context gl(seed);
    if (!std::stoi(argv[9]))
        render(folder, s, argv[2], seed, argv[4], flags, false, effect == "soft" ? 2 : 1, std::stof(argv[5]));
    if (std::stoi(argv[6]))
        render(folder, s, argv[2], seed, argv[4], flags, true, count, 0);
    return 0;
} catch (const std::exception &e) {
    std::fprintf(stderr, "station: %s\n", e.what());
    return 1;
}
