// Current-picture diagnostic on Zero spatial output. Separable Catmull-Rom
// at the known displacement, with clamp-to-edge sampling and no history.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <vector>

struct Axis {
    int base;
    std::array<float, 4> w;
    explicit Axis(float x) {
        int k = int(std::floor(x));
        float t = x - k, a = t*t, b = a*t;
        base = k-1;
        w = {-.5f*t+a-.5f*b, 1-2.5f*a+1.5f*b, .5f*t+2*a-1.5f*b, -.5f*a+.5f*b};
    }
};

int main(int argc, char **argv) {
    try {
        if (argc != 4) throw std::runtime_error("recenter SOURCE.txt SHIFTED.rgba OUT.rgba");
        std::ifstream labels(argv[1]);
        std::string magic;
        int iw, ih, w, h, count;
        float fps;
        if (!(labels >> magic >> iw >> ih >> w >> h >> count >> fps) || magic != "ZERO_PC_1" ||
            iw < 64 || ih < 64 || w < iw || h < ih || w > 4096 || h > 4096 || count < 1 ||
            count > 4096 || std::filesystem::file_size(argv[2]) != uint64_t(w)*h*4*count ||
            std::filesystem::exists(argv[3])) throw std::runtime_error("bad input or existing output");
        std::ifstream file(argv[2], std::ios::binary);
        std::ofstream out(argv[3], std::ios::binary);
        out.exceptions(std::ios::failbit | std::ios::badbit);
        std::vector<uint8_t> raw(w*h*4);
        std::vector<float> rows(w*h*4);
        for (int f = 0; f < count; ++f) {
            float dx, dy;
            int index, reset;
            if (!(labels >> index >> dx >> dy >> reset) || f != index ||
                std::abs(dx) > .5f || std::abs(dy) > .5f ||
                !file.read(reinterpret_cast<char *>(raw.data()), raw.size()))
                throw std::runtime_error("bad frame or label");
            Axis u(dx*w/iw), v(dy*h/ih);
            for (int y = 0; y < h; ++y) {
                for (int x = 0; x < w; ++x) {
                    int i = (y*w+x)*4;
                    for (int c = 0; c < 3; ++c) {
                        float s = 0;
                        for (int k = 0; k < 4; ++k)
                            s += u.w[k] * raw[4*(y*w + std::clamp(x+u.base+k, 0, w-1))+c];
                        rows[i+c] = s;
                    }
                    rows[i+3] = 255;
                }
            }
            for (int y = 0; y < h; ++y) {
                int base[4];
                for (int k = 0; k < 4; ++k) base[k] = std::clamp(y+v.base+k, 0, h-1)*w*4;
                for (int x = 0; x < w*4; ++x) {
                    float s = 0;
                    for (int k = 0; k < 4; ++k) s += v.w[k]*rows[base[k]+x];
                    raw[y*w*4+x] = uint8_t(std::clamp(s+.5f, 0.f, 255.f));
                }
            }
            out.write(reinterpret_cast<char *>(raw.data()), raw.size());
        }
        out.close();
        return 0;
    } catch (const std::exception &e) {
        std::cerr << "recenter: " << e.what() << '\n';
        return 1;
    }
}
