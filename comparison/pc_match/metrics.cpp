// Paired quality score. RGB is displayed sRGB, linear truth is the renderer's
// actual averaged radiance. All metrics include edges and all startup frames.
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

template <class T> struct Stream {
    std::ifstream file;
    vector<T> buf;
    Stream(fs::path path, size_t pixels, int frames) : file(path, std::ios::binary), buf(pixels) {
        if (!file || fs::file_size(path) != pixels * frames * sizeof(T))
            throw std::runtime_error("bad stream: " + path.filename().string());
    }
    void read() {
        if (!file.read(reinterpret_cast<char *>(buf.data()), buf.size() * sizeof(T)))
            throw std::runtime_error("short frame");
    }
};

static float linear[256], half[65536];
struct RGB {
    uint8_t r, g, b, a;
    float y() const { return .299f * r + .587f * g + .114f * b; }
};
struct Radiance { uint16_t r, g, b; };
struct Motion { uint16_t x, y; };
static_assert(sizeof(RGB) == 4 && sizeof(Radiance) == 6 && sizeof(Motion) == 4);
static constexpr int ages = 7, tile = 32;

struct Track {
    // Count from a disocclusion, recording the direction of the old occluder.
    int8_t sign{};
    uint8_t age{};
};
struct Stats {
    // Sufficient statistics. Use a single contrast normalization per clip.
    double n{}, abs{}, rgb2{}, linear2{}, severe{}, y2{}, e_h{}, target2{}, test2{}, cross{};
    double bright{}, eb{}, dark{}, ed{}, lost{}, tracked{}, flicker2{};
    void add(int dr, int dg, int db, float energy, float err, float t, float a,
             bool valid, float step) {
        ++n;
        abs += dr + dg + db;
        rgb2 += dr*dr + dg*dg + db*db;
        linear2 += energy;
        severe += std::max({dr, dg, db}) >= 64;
        y2 += err * err;
        e_h += err * a;
        target2 += t * t;
        test2 += a * a;
        cross += t * a;
        if (t >= 12) {
            ++bright;
            eb += err;
            lost += a < .25f * t;
        } else if (t <= -12) {
            ++dark;
            ed += err;
            lost += a > .25f * t;
        }
        tracked += valid;
        flicker2 += step * step;
    }
    void print() const {
        std::printf("[%.0f,%.0f,%.0f,%.9g,%.0f,%.9g,%.9g,%.9g,%.9g,%.9g,"
                    "%.0f,%.9g,%.0f,%.9g,%.0f,%.0f,%.9g]",
                    n, abs, rgb2, linear2, severe, y2, e_h, target2, test2, cross,
                    bright, eb, dark, ed, lost, tracked, flicker2);
    }
};

static inline float high(const vector<float> &y, int i, int l, int r, int up, int down) {
    return y[i] - .25f * (y[l] + y[r] + y[up] + y[down]);
}
static float square(float s) { return s * s; }

static int measure(int argc, char **argv) {
    if (argc != 8) throw std::runtime_error("metrics REFERENCE OUT WIDTH HEIGHT FRAMES CUT RESET");
    fs::path root(argv[1]);
    int w = std::stoi(argv[3]), h = std::stoi(argv[4]), count = std::stoi(argv[5]);
    int cut = std::stoi(argv[6]), reset = std::stoi(argv[7]);
    if (w < 4 || h < 4 || w > 4096 || h > 4096 || count < 1 || count > 4096)
        throw std::runtime_error("bad timeline");
    for (int i = 0; i < 256; ++i) {
        float a = i / 255.f;
        linear[i] = a <= .04045f ? a / 12.92f : std::pow((a + .055f) / 1.055f, 2.4f);
    }
    for (int i = 0; i < 65536; ++i) {
        int e = (i >> 10) & 31, m = i & 1023;
        float f = e ? std::ldexp(1024.f + m, e - 25) : std::ldexp(float(m), -24);
        half[i] = i & 32768 ? -f : f;
    }
    int n = w * h, tx = (w + tile - 1) / tile, ty = (h + tile - 1) / tile;
    Stream<RGB> out(argv[2], n, count), ref(root / "truth.rgba", n, count);
    Stream<Radiance> rad(root / "truth.rgb16f", n, count);
    Stream<Motion> flow(root / "flow.bin", n, count);
    Stream<uint8_t> cls(root / "id.bin", n, count);
    Stream<uint32_t> instance(root / "instance.u32", n, count);
    vector<uint8_t> oldcls(n);
    vector<uint32_t> oldid(n);
    vector<float> a(n), t(n), prior(n), err(n), prev(n);
    vector<Track> track(n), last(n);
    for (int f = 0; f < count; ++f) {
        out.read(); ref.read(); rad.read(); flow.read(); cls.read(); instance.read();
        for (int i = 0; i < n; ++i) {
            t[i] = ref.buf[i].y();
            a[i] = out.buf[i].y();
            err[i] = a[i] - t[i];
        }
        std::array<Stats, 9> stats{};
        std::array<std::array<double, 3>, ages> trail{};
        vector<int> bad(tx * ty);
        const bool continuity = f > 0 && f != cut && f != reset;
        for (int y = 0; y < h; ++y) {
            int up = y ? -w : 0, down = y < h-1 ? w : 0;
            for (int x = 0; x < w; ++x) {
                int i = y*w + x;
                int c = cls.buf[i];
                if (c > 7) throw std::runtime_error("bad class");
                const RGB &o = out.buf[i], &r = ref.buf[i];
                const Radiance &q = rad.buf[i];
                int dr = std::abs(o.r-r.r), dg = std::abs(o.g-r.g), db = std::abs(o.b-r.b);
                float energy = square(linear[o.r] - half[q.r]) + square(linear[o.g] - half[q.g]) +
                               square(linear[o.b] - half[q.b]);
                if (!(energy >= 0 && energy < 3.001f)) throw std::runtime_error("bad linear reference");
                int l = x ? i-1 : i, b = x < w-1 ? i+1 : i;
                float ha = high(a, i, l, b, i+up, i+down), ht = high(t, i, l, b, i+up, i+down);
                float px = x + half[flow.buf[i].x], py = y + half[flow.buf[i].y];
                float step = 0;
                bool valid = false;
                Track mark{};
                if (continuity && px >= 0 && px < w-1 && py >= 0 && py < h-1) {
                    int nearest = int(py + .5f)*w + int(px + .5f);
                    int was = oldcls[nearest];
                    if (was == c && oldid[nearest] == instance.buf[i]) {
                        int j = int(py)*w + int(px);
                        float u = px - int(px), v = py - int(py);
                        float p = (1-v)*((1-u)*prev[j] + u*prev[j+1]) +
                                  v*((1-u)*prev[j+w] + u*prev[j+w+1]);
                        step = err[i] - p;
                        valid = true;
                        mark = last[nearest];
                        if (mark.sign && ++mark.age >= ages) mark = {};
                    } else if ((c == 0 || c == 1 || c == 7) && was >= 2 && was <= 5) {
                        float gap = prior[nearest] - t[i];
                        if (std::abs(gap) >= 16) mark.sign = gap > 0 ? 1 : -1;
                    }
                }
                track[i] = mark;
                if (mark.sign) {
                    auto &row = trail[mark.age];
                    ++row[0];
                    float ghost = err[i] * mark.sign;
                    row[1] += ghost;
                    row[2] += ghost >= 16;
                }
                stats[c].add(dr, dg, db, energy, err[i], ht, ha, valid, step);
                stats[8].add(dr, dg, db, energy, err[i], ht, ha, valid, step);
                bad[(y/tile)*tx + x/tile] += dr + dg + db;
            }
        }
        double worst = 0;
        int wx = 0, wy = 0;
        for (int j = 0; j < ty; ++j) for (int i = 0; i < tx; ++i) {
            // Only whole tiles enter the maximum, so one edge pixel cannot win.
            if (w < (i+1)*tile || h < (j+1)*tile) continue;
            double mae = bad[j*tx+i] / (3. * tile * tile);
            if (mae > worst) { worst = mae; wx = i*tile; wy = j*tile; }
        }
        std::printf("{\"frame\":%d,\"worst\":[%.6f,%d,%d],\"stats\":[", f, worst, wx, wy);
        for (int k = 0; k < 9; ++k) { if (k) std::putchar(','); stats[k].print(); }
        std::printf("],\"trail\":[");
        for (int k = 0; k < ages; ++k)
            std::printf("%s[%.0f,%.9g,%.0f]", k ? "," : "", trail[k][0], trail[k][1], trail[k][2]);
        std::printf("]}\n");
        std::swap(prev, err); std::swap(prior, t); std::swap(track, last);
        std::swap(oldcls, cls.buf); std::swap(oldid, instance.buf);
    }
    return 0;
}

int main(int argc, char **argv) {
    try { return measure(argc, argv); }
    catch (const std::exception &e) { std::fprintf(stderr, "metrics: %s\n", e.what()); return 1; }
}
