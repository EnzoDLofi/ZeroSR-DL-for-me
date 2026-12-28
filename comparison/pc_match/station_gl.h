#pragma once
#include <EGL/egl.h>
#include <EGL/eglext.h>
#define GL_GLEXT_PROTOTYPES
#include <GL/glcorearb.h>

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>

namespace fs = std::filesystem;
using std::string;
using std::vector;
using Byte = uint8_t;
using Half = _Float16;
struct RGBA {
    Byte r, g, b, a;
};
struct Motion {
    Half x, y;
};
struct Pixel {
    Half r, g, b, depth;
};
struct Light {
    Half r, g, b;
};
struct Label {
    float x, y;
    int reset;
};
struct Pose {
    float x, y, z, yaw;
};
static_assert(sizeof(Motion) == 4 && sizeof(Pixel) == 8 && sizeof(Light) == 6 && sizeof(RGBA) == 4);
static void check(bool ok, const string &msg) {
    if (!ok)
        throw std::runtime_error(msg);
}

static const char *scene =
#include "station_scene.inc"
    ;

static uint32_t mix32(uint32_t x) {
    x ^= x >> 16;
    x *= 0x7feb352du;
    x ^= x >> 15;
    x *= 0x846ca68bu;
    return x ^ (x >> 16);
}

static Pose camera(const string &name, int f, float tick, unsigned seed, int cut) {
    float x = .35f * (float(mix32(seed) & 1023) / 511.f - 1.f);
    if (name == "rest")
        return {x, 0, 0, 0};
    if (name == "pan")
        return {x + .011f * tick, 0, 0, .0007f * tick};
    if (name == "walk")
        return {x + .018f * tick, .017f * std::sin(tick * .48f), .032f * tick, 0};
    if (name == "strafe")
        return {x + .055f * tick, 0, 0, 0};
    if (name == "turn")
        return {x, 0, 0, .184f * std::sin(tick * .158f - .91f)};
    if (name == "stopgo") {
        float distance = std::min(8.f, tick) - .84f * std::max(0.f, tick - 15);
        return {x + .049f * distance, 0, 0, .0042f * distance};
    }
    if (name == "cut")
        return {x + .033f * tick, 0, 0, f < cut ? -.19f : .235f};
    throw std::runtime_error("unknown station camera");
}

struct Context {
    EGLDisplay display = EGL_NO_DISPLAY;
    EGLContext context = EGL_NO_CONTEXT;
    GLuint program = 0, material = 0;

    explicit Context(unsigned seed) {
        auto list = (PFNEGLQUERYDEVICESEXTPROC)eglGetProcAddress("eglQueryDevicesEXT");
        auto platform = (PFNEGLGETPLATFORMDISPLAYEXTPROC)eglGetProcAddress("eglGetPlatformDisplayEXT");
        EGLDeviceEXT devices[16];
        EGLint n = 0;
        check(list && platform && list(16, devices, &n), "EGL device enumeration");
        for (int i = 0; i < n; ++i) {
            display = platform(EGL_PLATFORM_DEVICE_EXT, devices[i], nullptr);
            if (!eglInitialize(display, nullptr, nullptr))
                continue;
            eglBindAPI(EGL_OPENGL_API);
            EGLint options[] = {EGL_CONTEXT_MAJOR_VERSION, 4, EGL_CONTEXT_MINOR_VERSION, 5, EGL_NONE};
            context = eglCreateContext(display, EGL_NO_CONFIG_KHR, EGL_NO_CONTEXT, options);
            if (context && eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, context))
                break;
            if (context)
                eglDestroyContext(display, context);
            eglTerminate(display);
            context = EGL_NO_CONTEXT;
        }
        check(context != EGL_NO_CONTEXT, "offscreen OpenGL 4.5");
        std::fprintf(stderr, "Station GL %s, %s\n", glGetString(GL_RENDERER), glGetString(GL_VERSION));
        GLuint shader = glCreateShader(GL_COMPUTE_SHADER);
        glShaderSource(shader, 1, &scene, nullptr);
        glCompileShader(shader);
        GLint ok = 0;
        glGetShaderiv(shader, GL_COMPILE_STATUS, &ok);
        char text[8192];
        if (!ok) {
            glGetShaderInfoLog(shader, sizeof(text), nullptr, text);
            throw std::runtime_error(text);
        }
        program = glCreateProgram();
        glAttachShader(program, shader);
        glLinkProgram(program);
        glGetProgramiv(program, GL_LINK_STATUS, &ok);
        if (!ok) {
            glGetProgramInfoLog(program, sizeof(text), nullptr, text);
            throw std::runtime_error(text);
        }
        glDeleteShader(shader);
        glUseProgram(program);
        glPixelStorei(GL_PACK_ALIGNMENT, 1);

        // A seeded stone finish and brick pattern. The same physical atlas
        // is mip-filtered separately for the input and unbiased reference.
        vector<RGBA> pixels(512 * 512);
        for (unsigned y = 0; y < 512; ++y)
            for (unsigned x = 0; x < 512; ++x) {
                unsigned fine = mix32(seed + x + 512 * y);
                unsigned brick_x = (x + (y / 16 % 2) * 16) % 512;
                unsigned brick = mix32(seed + brick_x / 32 + y / 16 * 16);
                bool joint = brick_x % 32 <= 1 || y % 16 == 0;
                pixels[y * 512 + x] = {Byte(55 + fine % 180),
                                       Byte(joint ? 53 : 132 + brick % 72 + (fine >> 8) % 44), 0, 255};
            }
        glCreateTextures(GL_TEXTURE_2D, 1, &material);
        glTextureStorage2D(material, 10, GL_RGBA8, 512, 512);
        glTextureSubImage2D(material, 0, 0, 0, 512, 512, GL_RGBA, GL_UNSIGNED_BYTE, pixels.data());
        glTextureParameteri(material, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR);
        glTextureParameteri(material, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
        glGenerateTextureMipmap(material);
        glBindTextureUnit(0, material);
        glUniform1ui(7, seed);
        check(glGetError() == GL_NO_ERROR, "material setup");
    }

    ~Context() {
        glDeleteTextures(1, &material);
        glDeleteProgram(program);
        eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
        eglDestroyContext(display, context);
        eglTerminate(display);
    }
};

struct Sequence {
    int iw{}, ih{}, ow{}, oh{}, count{};
    float fps{};
    vector<Label> labels;
    explicit Sequence(const fs::path &folder) {
        std::ifstream f(folder / "source.txt");
        string name;
        f >> name >> iw >> ih >> ow >> oh >> count >> fps;
        check(f && name == "ZERO_PC_1" && iw >= 64 && ih >= 64 && ow >= iw && oh >= ih && ow <= 4096 &&
                  oh <= 4096 && count > 0 && count <= 4096 && fps >= 1 && fps <= 240,
              "invalid station source");
        for (int i = 0; i < count; ++i) {
            int index = -1;
            Label l{};
            f >> index >> l.x >> l.y >> l.reset;
            check(f && index == i && std::abs(l.x) <= .5f && std::abs(l.y) <= .5f &&
                      (l.reset == 1 || (l.reset == 0 && i)),
                  "invalid timeline");
            labels.push_back(l);
        }
    }
};

template <class T> static void read(GLuint id, GLenum layout, GLenum type, vector<T> &data) {
    glGetTextureImage(id, 0, layout, type, GLsizei(data.size() * sizeof(T)), data.data());
}
