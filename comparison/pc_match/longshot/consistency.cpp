// SPDX-License-Identifier: GPL-3.0-only
// Measured-image diagnostics when independent truth is absent. The same
// renderer motion, depth and eligibility mask apply to every output.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

namespace fs = std::filesystem;

struct Pixel {
    uint8_t r, g, b, a;
    float y() const { return .299f * r + .587f * g + .114f * b; }
};
struct Motion { _Float16 x, y; };
static_assert(sizeof(Pixel) == 4 && sizeof(Motion) == 4 && sizeof(float) == 4);

static void check(bool ok, const char *message) {
    if (!ok) throw std::runtime_error(message);
}

struct Label {
    double x, y, near_z, far_z;
    double z(float d) const { return 1. / (d / near_z + (1 - d) / far_z); }
};

template<class T> struct Stream {
    std::ifstream file;
    std::vector<T> a, b;
    Stream(const fs::path &path, size_t n, int count) :
        file(path, std::ios::binary), a(n), b(n) {
        check(fs::file_size(path) == count*n*sizeof(T), "unexpected stream size");
        file.exceptions(std::ios::failbit | std::ios::badbit);
    }
    void read() {
        a.swap(b);
        file.read(reinterpret_cast<char *>(a.data()), a.size()*sizeof(T));
    }
};

struct Pair {
    int i, j;
    float u, v, speed;
    float sample(const std::vector<Pixel> &p, int w) const {
        const float a = (1-u)*p[j].y() + u*p[j+1].y();
        const float b = (1-u)*p[j+w].y() + u*p[j+w+1].y();
        return (1-v)*a + v*b;
    }
};

struct Score {
    int pixels{}, over{};
    double temporal{}, gradient{}, live{};
    std::array<int, 256> histogram{};
    void add(double error, double edge, double delta) {
        ++pixels;
        over += error >= 16.;
        temporal += error;
        gradient += edge;
        live += delta;
        ++histogram[std::clamp(int(error + .5), 0, 255)];
    }
    void print(int index, int frame, const char *group) const {
        std::cout << index << ',' << frame << ',' << group << ',' << pixels << ',' << over << ','
                  << temporal << ',' << gradient << ',' << live << ',';
        for (size_t i = 0; i < histogram.size(); ++i) {
            if (i) std::cout << ' ';
            std::cout << histogram[i];
        }
        std::cout << '\n';
    }
};

int main(int argc, char **argv) try {
    check(3 <= argc && argc <= 18, "consistency STREAM_DIR DISPLAY.rgba [DISPLAY.rgba ...]");
    const fs::path root(argv[1]);
    std::ifstream src(root / "source.txt");
    src.exceptions(std::ios::failbit | std::ios::badbit);
    std::string magic;
    int iw, ih, w, h, count;
    double fps;
    src >> magic >> iw >> ih >> w >> h >> count >> fps;
    check(magic == "ZERO_PC_2" && 64 <= iw && iw < w && w <= 4096 &&
          64 <= ih && ih < h && h <= 4096 && 2 <= count && count <= 32 &&
          1 <= fps && fps <= 240 && int64_t(w)*h*argc <= (int64_t(1)<<27), "bad sequence");
    const double sx = double(w)/iw, sy = double(h)/ih;
    Stream<Motion> motion(root / "motion.rg16f", iw*ih, count);
    Stream<float> depth(root / "depth.r32f", iw*ih, count);
    Stream<Pixel> live(root / "active.rgba", w*h, count);
    std::vector<Stream<Pixel>> output;
    for (int a=2; a<argc; ++a) output.emplace_back(argv[a], w*h, count);
    Label curr{}, prev{};
    std::vector<Pair> valid;
    valid.reserve(w*h);
    std::cout.precision(16);
    std::cout << "arm,frame,group,pixels,over,temporal,gradient,live,histogram\n";
    for (int frame=0; frame<count; ++frame) {
        int id, reset;
        double fov;
        prev = curr;
        src >> id >> curr.x >> curr.y >> reset >> curr.near_z >> curr.far_z >> fov;
        check(id == frame && reset == (frame==0) && std::abs(curr.x) <= .5 && std::abs(curr.y) <= .5 &&
              0 < curr.near_z && curr.near_z < curr.far_z && curr.far_z < 1e9 &&
              0 < fov && fov < 3.14159265, "bad camera label");
        depth.read();
        motion.read();
        live.read();
        for (auto &s : output) s.read();
        for (int i=0; i<iw*ih; ++i) {
            const auto v = motion.a[i];
            check(0 <= depth.a[i] && depth.a[i] <= 1 && std::isfinite(float(v.x)) &&
                  std::isfinite(float(v.y)), "nonfinite motion or invalid depth");
        }
        if (!frame) continue;
        valid.clear();
        const auto input = [&](double x, double y, Label lens) {
            int u = int(std::floor((x+.5)/sx + lens.x));
            int v = int(std::floor((y+.5)/sy + lens.y));
            return u < 0 || v < 0 || u >= iw || v >= ih ? -1 : v*iw+u;
        };
        for (int y=0; y<h-1; ++y) for (int x=0; x<w-1; ++x) {
            int i = input(x, y, curr);
            if (i < 0) continue;
            // Current-to-previous motion already excludes the camera jitter.
            double dx = float(motion.a[i].x)*sx, dy = float(motion.a[i].y)*sy;
            double u = x+dx, v = y+dy;
            if (u < 0 || u >= w-1 || v < 0 || v >= h-1) continue;
            int j = input(u, v, prev);
            if (j < 0) continue;
            double a = curr.z(depth.a[i]), b = prev.z(depth.b[j]);
            if (std::max(a,b) > 1.05*std::min(a,b)) continue;
            valid.push_back({y*w+x, int(v)*w+int(u), float(u-int(u)), float(v-int(v)),
                             float(std::sqrt(dx*dx+dy*dy))});
        }
        for (size_t index=0; index<output.size(); ++index) {
            auto &s = output[index];
            Score all, still, moving;
            for (auto p : valid) {
                float value = s.a[p.i].y();
                double error = std::abs(value-p.sample(s.b, w));
                double delta = std::abs(value-live.a[p.i].y());
                double edge = .5*(std::abs(value-s.a[p.i+1].y()) + std::abs(value-s.a[p.i+w].y()));
                all.add(error, edge, delta);
                if (p.speed < .1f) still.add(error, edge, delta);
                if (p.speed >= .25f) moving.add(error, edge, delta);
            }
            all.print(index, frame, "all");
            still.print(index, frame, "still");
            moving.print(index, frame, "moving");
        }
    }
    src.exceptions(std::ios::badbit);
    check(!(src >> magic), "unexpected camera labels");
    return 0;
} catch (const std::exception &e) {
    std::cerr << "consistency: " << e.what() << '\n';
    return 1;
}
