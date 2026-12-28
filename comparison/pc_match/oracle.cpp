// Standalone, privileged geometry diagnostic. Never linked by the upscalers.
#define ZERO_STATION_ORACLE
#include "station_gl.h"

#undef ZERO_STATION_ORACLE
static const char *pointShader =
#include "station_scene.inc"
    ;

// Execute the ordinary render program without supersampling. Re-evaluating
// trace() inside a much larger shader can change fused float operations at
// the very edge of a leaf or wire. Keep exact input IDs and an independently
// regenerated display-center ID. No capture identities enter this pass.
struct PointWitness {
    GLuint program{}, previous{}, center{}, donors{}, scratch[6]{};
    const GLenum formats[6] = {GL_RGBA16F, GL_RG16F, GL_R32F, GL_R32UI, GL_R8, GL_RGBA16F};

    PointWitness(const Sequence &s, unsigned seed, int flags) {
        GLint active;
        glGetIntegerv(GL_CURRENT_PROGRAM, &active);
        previous = GLuint(active);
        program = glCreateShaderProgramv(GL_COMPUTE_SHADER, 1, &pointShader);
        GLint ok;
        glGetProgramiv(program, GL_LINK_STATUS, &ok);
        if (!ok) {
            char log[4096]{};
            glGetProgramInfoLog(program, sizeof(log), nullptr, log);
            throw std::runtime_error(log);
        }
        glCreateTextures(GL_TEXTURE_2D, 6, scratch);
        for (int k = 0; k < 6; ++k) {
            glTextureStorage2D(scratch[k], 1, formats[k], s.ow, s.oh);
            if (k != 3 && k != 5)
                glBindImageTexture(k, scratch[k], 0, GL_FALSE, 0, GL_WRITE_ONLY, formats[k]);
        }
        center = scratch[3];
        glCreateTextures(GL_TEXTURE_2D_ARRAY, 1, &donors);
        glTextureStorage3D(donors, 1, GL_R32UI, s.iw, s.ih, 4);
        for (GLuint tex : {center, donors}) {
            glTextureParameteri(tex, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
            glTextureParameteri(tex, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
        }
        glBindTextureUnit(1, scratch[5]);
        glBindTextureUnit(3, center);
        glBindTextureUnit(4, donors);
        glProgramUniform1f(program, 5, 0.f);
        glProgramUniform1i(program, 6, 1);
        glProgramUniform1ui(program, 7, seed);
        glProgramUniform1i(program, 8, flags & 15);
        glProgramUniform1i(program, 9, 1); // no previous radiance
        check(glGetError() == GL_NO_ERROR, "point witness setup");
    }
    void draw(const Sequence &s, int f, Pose a, float t) {
        glUseProgram(program);
        glUniform4f(1, a.x, a.y, a.z, a.yaw);
        glUniform4f(2, a.x, a.y, a.z, a.yaw);
        glUniform2f(3, t, t);
        glUniform1ui(10, f);
        for (bool high : {true, false}) {
            const int w = high ? s.ow : s.iw, h = high ? s.oh : s.ih;
            auto label = high ? Label{} : s.labels[f];
            glUniform2i(0, w, h);
            glUniform4f(4, label.x, label.y, 0, 0);
            glBindImageTexture(3, high ? center : donors, 0, GL_FALSE, high ? 0 : f % 4, GL_WRITE_ONLY, GL_R32UI);
            glDispatchCompute((w + 7) / 8, (h + 7) / 8, 1);
            glMemoryBarrier(GL_SHADER_IMAGE_ACCESS_BARRIER_BIT | GL_TEXTURE_FETCH_BARRIER_BIT);
        }
        glUseProgram(previous);
        check(glGetError() == GL_NO_ERROR, "point witness dispatch");
    }
    ~PointWitness() {
        glDeleteTextures(6, scratch);
        glDeleteTextures(1, &donors);
        glDeleteProgram(program);
    }
};

struct Support {
    uint32_t masks, surface, center, unused;
};
constexpr int layers = 6;
constexpr std::array<const char *, layers> methods{"bilinear", "current",   "prior",
                                                   "checked",  "unchecked", "unchecked_prior"};
constexpr const char *states[] = {"reset", "visible", "uncovered", "entry"};
constexpr const char *coverage[] = {"hole", "current_only", "prior_only", "both"};

template <class T> struct Input {
    std::ifstream stream;
    vector<T> data;
    Input(fs::path file, size_t n, int frames) : stream(file, std::ios::binary), data(n) {
        check(stream && fs::file_size(file) == sizeof(T) * n * frames, "bad input " + file.string());
    }
    void next() {
        check(bool(stream.read(reinterpret_cast<char *>(data.data()), sizeof(T) * data.size())),
              "short oracle input");
    }
};

struct Error {
    uint64_t n{}, absolute{}, squared{}, severe{};
    void add(RGBA value, RGBA reference) {
        if (!value.a)
            return;
        int r = std::abs(int(value.r) - reference.r), g = std::abs(int(value.g) - reference.g);
        int b = std::abs(int(value.b) - reference.b);
        ++n;
        absolute += r + g + b;
        squared += r * r + g * g + b * b;
        severe += std::max({r, g, b}) >= 64;
    }
};

// Each display pixel enters one bin. No estimate is scored where the
// corresponding method has no donor. The reader can separately measure
// a fixed fallback policy by adding bilinear errors in the hole bins.
struct Bin {
    int n{};
    int donors[4][7]{};
    Error measures[layers]{};
};
static void header() {
    std::printf("frame,state,coverage,kind,reactive,pixels");
    for (int age = 0; age < 4; age++)
        for (auto key : {"in_view", "visible", "source", "identity", "reciprocal", "accepted", "footprint"})
            std::printf(",%s%d", key, age);
    for (auto method : methods)
        for (auto key : {"n", "absolute", "squared", "severe"})
            std::printf(",%s_%s", method, key);
    std::printf("\n");
}
static void line(int frame, int state, int cover, int kind, int reactive, const Bin &bin) {
    std::printf("%d,%s,%s,%d,%d,%d", frame, states[state], coverage[cover], kind, reactive, bin.n);
    for (auto &age : bin.donors)
        for (auto x : age)
            std::printf(",%d", x);
    for (auto &m : bin.measures)
        for (uint64_t x : {m.n, m.absolute, m.squared, m.severe})
            std::printf(",%llu", (unsigned long long)x);
    std::printf("\n");
}

static void analyze(const fs::path &root, const Sequence &s, const string &view, unsigned seed, int flags) {
    const size_t low = size_t(s.iw) * s.ih, n = size_t(s.ow) * s.oh;
    Input<RGBA> input(root / "in.rgba", low, s.count), truth(root / "truth.rgba", n, s.count);
    Input<float> depth(root / "depth.r32f", low, s.count);
    Input<Byte> cls(root / "id.bin", n, s.count), hudMask(root / "coverage.r8", n, s.count);
    Input<uint32_t> instance(root / "instance.u32", n, s.count);
    vector<RGBA> output(layers * n);
    vector<Support> support(n);
    GLint layerLimit;
    glGetIntegerv(GL_MAX_ARRAY_TEXTURE_LAYERS, &layerLimit);
    check(layerLimit >= layers, "array support");
    GLuint in, out, meta;
    glCreateTextures(GL_TEXTURE_2D_ARRAY, 1, &in);
    glTextureStorage3D(in, 1, GL_RGBA8, s.iw, s.ih, 4);
    glTextureParameteri(in, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTextureParameteri(in, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glBindTextureUnit(2, in);
    glCreateTextures(GL_TEXTURE_2D_ARRAY, 1, &out);
    glTextureStorage3D(out, 1, GL_RGBA8, s.ow, s.oh, layers);
    glBindImageTexture(5, out, 0, GL_TRUE, 0, GL_WRITE_ONLY, GL_RGBA8);
    glCreateTextures(GL_TEXTURE_2D, 1, &meta);
    glTextureStorage2D(meta, 1, GL_RGBA32UI, s.ow, s.oh);
    glBindImageTexture(6, meta, 0, GL_FALSE, 0, GL_WRITE_ONLY, GL_RGBA32UI);
    glUniform2i(0, s.ow, s.oh);
    glUniform1i(8, flags);
    glUniform2i(11, s.iw, s.ih);
    check(glGetError() == GL_NO_ERROR, "oracle setup");
    header();
    int available = 0;
    PointWitness witness(s, seed, flags);
    uint64_t excluded = 0, mismatch = 0, boundary = 0, evaluated = 0;
    for (int f = 0; f < s.count; ++f) {
        // Only actual quantized source RGB reaches the projection pass.
        // Depth 1 marks the input HUD in the station renderer.
        input.next();
        depth.next();
        for (size_t i = 0; i < low; i++)
            input.data[i].a = depth.data[i] >= .999f ? 0 : 255;
        glTextureSubImage3D(in, 0, 0, 0, f % 4, s.iw, s.ih, 1, GL_RGBA, GL_UNSIGNED_BYTE, input.data.data());
        available = s.labels[f].reset ? 1 : std::min(4, available + 1);
        glUniform1i(12, available);
        for (int age = 0; age < available; ++age) {
            int j = f - age;
            float t = view == "rest" ? 0 : j * 30.f / s.fps;
            auto a = camera(view, j, t, seed, s.count / 2);
            if (!age)
                witness.draw(s, f, a, t);
            glUniform4f(13 + age, a.x, a.y, a.z, a.yaw);
            glUniform4f(17 + age, s.labels[j].x, s.labels[j].y, t, float(j % 4));
        }
        glDispatchCompute((s.ow + 7) / 8, (s.oh + 7) / 8, 1);
        glMemoryBarrier(GL_TEXTURE_UPDATE_BARRIER_BIT | GL_SHADER_IMAGE_ACCESS_BARRIER_BIT);
        read(out, GL_RGBA, GL_UNSIGNED_BYTE, output);
        read(meta, GL_RGBA_INTEGER, GL_UNSIGNED_INT, support);
        check(glGetError() == GL_NO_ERROR, "oracle readback");
        // Independent witnesses enter on the CPU after prediction.
        truth.next();
        cls.next();
        instance.next();
        hudMask.next();
        Bin bins[4][4][8][2]{};
        for (size_t i = 0; i < n; ++i) {
            if (cls.data[i] == 6 || hudMask.data[i] != 0) {
                ++excluded;
                continue;
            }
            const auto [mask, id, center, unused] = support[i];
            int kind = cls.data[i];
            if (kind > 7 || center != ((instance.data[i] << 8) | unsigned(kind))) {
                ++mismatch;
                continue;
            }
            if ((id & 0x00ffffffu) != center) {
                // Exact ordinary-program ID agrees with the stored capture.
                // Prove the disagreement is at a boundary, then exclude it.
                check(id & (1u << 25), "unexplained analytic geometry disagreement");
                ++boundary;
                continue;
            }
            ++evaluated;
            int reactive = (id >> 24) & 1;
            unsigned projected = mask & 15, seen = (mask >> 4) & 15, accepted = (mask >> 20) & 15;
            int state = available == 1 ? 0 : (seen & 2) ? 1 : (projected & 2) ? 2 : 3;
            int cover = ((accepted & 1) ? 1 : 0) + ((accepted & 14) ? 2 : 0);
            if (!(projected & 1) || !(seen & 1) || (seen & ~projected) || (accepted & ~seen) ||
                (projected >> available) || (mask >> 28) || bool(output[n + i].a) != bool(cover & 1) ||
                bool(output[2 * n + i].a) != bool(cover & 2) || bool(output[3 * n + i].a) != bool(cover) ||
                !output[i].a)
                throw std::runtime_error("invalid visibility or eligibility mask");
            auto &bin = bins[state][cover][kind][reactive];
            ++bin.n;
            for (int age = 0; age < available; age++)
                for (int j = 0; j < 7; j++)
                    bin.donors[age][j] += (mask >> (4 * j + age)) & 1;
            for (int l = 0; l < layers; l++)
                bin.measures[l].add(output[l * n + i], truth.data[i]);
        }
        for (int state = 0; state < 4; state++)
            for (int cover = 0; cover < 4; cover++)
                for (int kind = 0; kind < 8; kind++)
                    for (int r = 0; r < 2; r++) {
                        const auto &bin = bins[state][cover][kind][r];
                        if (bin.n)
                            line(f, state, cover, kind, r, bin);
                    }
    }
    glDeleteTextures(1, &in);
    glDeleteTextures(1, &out);
    glDeleteTextures(1, &meta);
    std::fprintf(stderr, "oracle scored=%llu excluded_hud=%llu geometry_disagreement=%llu excluded_edge=%llu\n",
                 (unsigned long long)evaluated, (unsigned long long)excluded, (unsigned long long)mismatch,
                 (unsigned long long)boundary);
    check(evaluated + excluded + mismatch + boundary == uint64_t(s.count) * n && evaluated > 0 && !mismatch,
          "different center geometry");
    check(std::fflush(stdout) == 0 && !std::ferror(stdout), "oracle report failed");
}

int main(int argc, char **argv) try {
    check(argc == 5, "oracle DIR CAMERA SEED EFFECT");
    fs::path root = argv[1];
    Sequence s(root);
    unsigned seed = std::stoul(argv[3]);
    const std::map<string, int> kinds = {{"base", 3},  {"bare", 0},    {"tram", 1},     {"wind", 2},
                                         {"glass", 7}, {"sparks", 11}, {"stacked", 15}, {"grain", 3},
                                         {"taa", 3},   {"soft", 3}};
    Context gl(seed);
    analyze(root, s, argv[2], seed, kinds.at(argv[4]));
    return 0;
} catch (const std::exception &e) {
    std::fprintf(stderr, "oracle: %s\n", e.what());
    return 1;
}
