// Post-score diagnostic. Geometry is used only to partition already rendered pixels.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace fs = std::filesystem;
using std::vector;
using U64 = std::uint64_t;
struct Pixel {
    uint8_t r, g, b, a;
    float y() const { return .299f * r + .587f * g + .114f * b; }
};
struct Flow { _Float16 x, y; };
static_assert(sizeof(Pixel) == 4 && sizeof(Flow) == 4);
static constexpr int first = 12, frames = 24;
static constexpr int classes = 8, phases = 4, speeds = 7, shapes = 5, histories = 4, halos = 2;
static constexpr int groups = classes * phases * speeds * shapes * histories * halos;

template<class T> struct Stream {
    std::ifstream file;
    vector<T> pixels;
    Stream(fs::path name, size_t count) : file(name, std::ios::binary), pixels(count) {
        size_t per_frame = sizeof(T) * count;
        if (!file || fs::file_size(name) != frames * per_frame || !file.seekg((first-1) * per_frame))
            throw std::runtime_error("expected 24 frames in " + name.filename().string());
    }
    void read() {
        if (!file.read(reinterpret_cast<char *>(pixels.data()), sizeof(T) * pixels.size()))
            throw std::runtime_error("truncated stream");
    }
};

struct Arm {
    Stream<Pixel> rgb;
    vector<float> y, err, prior;
    Arm(fs::path path, int n) : rgb(path, n), y(n), err(n), prior(n) {}
    void read(const vector<float> &truth) {
        rgb.read();
        for (size_t i = 0; i < y.size(); ++i) {
            y[i] = rgb.pixels[i].y();
            err[i] = y[i] - truth[i];
        }
    }
};

static int bucket(float x) {
    return (x >= 4) + (x >= 8) + (x >= 16) + (x >= 32) + (x >= 64);
}
static int speed(float v) {
    return (v >= .0625f) + (v >= 1) + (v >= 9) + (v >= 64) + (v >= 256) + (v >= 1024);
}

struct Cell {
    U64 n{}, sum{}, rgb2{}, tracked{}, sharp{}, lost{}, worse{}, added{}, removed{};
    double y2{}, ht2{}, ha2{}, cross{}, signed_y{}, temporal2{};
    std::array<U64, 6> peak{}, delta{};
    void add(const Pixel &a, const Pixel &b, float e, float ht, float ha, bool valid, float dt, float ref) {
        const int r = std::abs(a.r - b.r), g = std::abs(a.g - b.g), blue = std::abs(a.b - b.b);
        ++n;
        ++peak[bucket(float(std::max({r, g, blue})))];
        sum += r + g + blue;
        rgb2 += r*r + g*g + blue*blue;
        y2 += e*e;
        signed_y += e;
        ht2 += ht*ht;
        ha2 += ha*ha;
        cross += ht*ha;
        if (std::abs(ht) >= 12) {
            ++sharp;
            lost += ht > 0 ? ha < .25f*ht : ha > .25f*ht;
        }
        if (valid) {
            ++tracked;
            ++delta[bucket(std::abs(dt))];
            temporal2 += dt*dt;
            worse += std::abs(dt) > std::abs(ref);
            added += std::abs(dt) >= 16 && std::abs(ref) < 16;
            removed += std::abs(dt) < 16 && std::abs(ref) >= 16;
        }
    }
    void print(int arm, int key) const {
        if (!n) return;
        int halo = key % halos; key /= halos;
        int history = key % histories; key /= histories;
        int shape = key % shapes; key /= shapes;
        int velocity = key % speeds; key /= speeds;
        std::printf("%d,%d,%d,%d,%d,%d,%d", arm, key / phases, key % phases, velocity, shape, history, halo);
        auto integer = [](U64 n) { std::printf(",%llu", static_cast<unsigned long long>(n)); };
        for (U64 value : {n, sum, rgb2, tracked, sharp, lost, worse, added, removed}) integer(value);
        for (U64 value : peak) integer(value);
        for (U64 value : delta) integer(value);
        for (double value : {y2, ht2, ha2, cross, signed_y, temporal2})
            std::printf(",%.17g", value);
        std::putchar('\n');
    }
};

static float high(const vector<float>& a, int i, int l, int r, int up, int down) {
    return a[i] - .25f * (a[l] + a[r] + a[up] + a[down]);
}

int main(int argc, char **argv) try {
    if (argc < 6 || argc > 12)
        throw std::runtime_error("motion_bins REFERENCE W H BASELINE.rgba OTHER.rgba ...");
    fs::path root = argv[1];
    int w = std::stoi(argv[2]), h = std::stoi(argv[3]), count = argc - 4;
    if (w < 2 || h < 2 || w > 4096 || h > 4096)
        throw std::runtime_error("bad framebuffer size");
    const int n = w*h;
    Stream<Pixel> truth(root / "truth.rgba", n);
    Stream<Flow> flow(root / "flow.bin", n);
    Stream<uint8_t> kind(root / "id.bin", n);
    Stream<uint32_t> ids(root / "instance.u32", n);
    vector<float> yref(n);
    vector<uint8_t> old_kind(n);
    vector<uint32_t> old_id(n);
    vector<Arm> arms;
    arms.reserve(count);
    for (int a = 0; a < count; ++a)
        arms.emplace_back(argv[a+4], n);
    vector<Cell> table(groups * count);
    for (int f = first-1; f < frames; ++f) {
        truth.read(); flow.read(); kind.read(); ids.read();
        for (int i = 0; i < n; ++i) {
            yref[i] = truth.pixels[i].y();
            if (kind.pixels[i] >= classes || !std::isfinite(float(flow.pixels[i].x)) ||
                !std::isfinite(float(flow.pixels[i].y)))
                throw std::runtime_error("invalid class or vector");
        }
        for (Arm &arm : arms) arm.read(yref);
        for (int y = 0; f >= first && y < h; ++y) {
            const int up = y > 0 ? -w : 0, down = y + 1 < h ? w : 0;
            for (int x = 0; x < w; ++x) {
                int i = y*w + x, l = x ? i-1 : i, r = x + 1 < w ? i+1 : i;
                const int cls = kind.pixels[i];
                const auto id = ids.pixels[i];
                // Count real neighbors, with no wrapping or invented border data.
                int other = 0;
                bool seam = false, wire = false;
                for (int yy = std::max(0, y-1); yy <= std::min(y+1, h-1); ++yy) {
                    for (int j = yy*w + std::max(0, x-1); j <= yy*w + std::min(w-1, x+1); ++j) {
                        other += kind.pixels[j] != cls;
                        seam |= ids.pixels[j] != id;
                        wire |= kind.pixels[j] == 3;
                    }
                }
                int shape = other == 0 ? int(seam) : 2 + (other >= 4) + (other >= 7);
                int halo = wire && cls != 3;
                float dx = float(flow.pixels[i].x), dy = float(flow.pixels[i].y);
                float px = x + dx, py = y + dy;
                int history = 3, j = 0;
                float u = 0, v = 0;
                if (px >= 0 && px < w-1 && py >= 0 && py < h-1) {
                    auto same = [&](int k) { return cls == old_kind[k] && id == old_id[k]; };
                    if (same(int(py + .5f)*w + int(px + .5f))) {
                        j = int(py)*w + int(px);
                        u = px - int(px);
                        v = py - int(py);
                        bool pure = same(j) && (u == 0 || same(j+1)) && (v == 0 || same(j+w)) &&
                                    (u == 0 || v == 0 || same(j+w+1));
                        history = pure ? 0 : 1;
                    } else history = 2;
                }
                bool valid = history < 2;
                int index = (cls*phases + f%phases)*speeds + speed(dx*dx + dy*dy);
                index = ((index*shapes + shape)*histories + history)*halos + halo;
                float ht = high(yref, i, l, r, i+up, i+down), control = 0;
                for (int a = 0; a < count; ++a) {
                    const Arm &p = arms[a];
                    float dt = 0;
                    if (valid) {
                        const auto &e = p.prior;
                        float prev = (1-v)*((1-u)*e[j]+u*e[j+1]) + v*((1-u)*e[j+w]+u*e[j+w+1]);
                        dt = p.err[i] - prev;
                    }
                    if (!a) control = dt;
                    table[index*count+a].add(p.rgb.pixels[i], truth.pixels[i], p.err[i], ht,
                                             high(p.y, i, l, r, i+up, i+down), valid, dt, control);
                }
            }
        }
        for (Arm &arm : arms) arm.prior.swap(arm.err);
        old_id.swap(ids.pixels);
        old_kind.swap(kind.pixels);
    }
    std::puts("arm,class,phase,speed,shape,history,halo,n,absolute,rgb2,tracked,sharp,lost,worse,added,removed,"
              "p0,p4,p8,p16,p32,p64,d0,d4,d8,d16,d32,d64,y2,ht2,ha2,cross,signed_y,temporal2");
    for (int index = 0; index < groups; ++index)
        for (int a = 0; a < count; ++a)
            table[index*count+a].print(a, index);
    return 0;
} catch (const std::exception &e) {
    std::fprintf(stderr, "motion_bins: %s\n", e.what());
    return 1;
}
