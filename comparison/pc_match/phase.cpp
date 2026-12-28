// Track the same surface through the last three RGSS4 cycles and measure
// repeated luma error. This is separate from the adjacent-pair quality score.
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

struct Pixel {
    uint8_t r, g, b, a;
    float y() const { return .299f * r + .587f * g + .114f * b; }
};
struct Motion {
    _Float16 u, v;
};
static_assert(sizeof(Pixel) == 4 && sizeof(Motion) == 4);
constexpr int frames = 12;
using Track = std::array<float, frames>;
constexpr const char *groups[] = {
    "sky", "opaque",         "foliage",         "wire",        "actor", "held", "hud", "live",
    "all", "same_footprint", "mixed_footprint", "touched_hud", "no_hud"};

template <class T> static std::ifstream stream(fs::path path, int size) {
    std::ifstream file(path, std::ios::binary);
    auto bytes = size_t(size) * frames * sizeof(T);
    if (!file || fs::file_size(path) != 2 * bytes || !file.seekg(bytes))
        throw std::runtime_error("incorrect 24-frame stream " + path.filename().string());
    return file;
}

template <class T> static void read(std::ifstream &file, vector<T> &out) {
    if (!file.read(reinterpret_cast<char *>(out.data()), out.size() * sizeof(T)))
        throw std::runtime_error("short phase input");
}

template <class T> static vector<T> load(fs::path path, int size) {
    auto file = stream<T>(path, size);
    vector<T> data(size * frames);
    read(file, data);
    return data;
}

struct Stats {
    int tracks = 0, recurring = 0;
    double variance{}, fundamental{}, alternating{}, residual{}, lag1{}, lag4{}, cross{};
    void add(const Track &x) {
        double mean = 0, q[4]{}, block[3]{};
        for (int i = 0; i < frames; ++i) {
            mean += x[i] / 12.;
            q[i % 4] += x[i] / 3.;
            block[i / 4] += x[i] / 4.;
        }
        ++tracks;
        auto sq = [](double v) { return v * v; };
        // The four-bin mean has a sine/cosine pair at fps/4 and an
        // alternating component at fps/2. Retain the orthogonal remainder.
        fundamental += (sq(q[0] - q[2]) + sq(q[1] - q[3])) / 8.;
        alternating += sq((q[0] - q[1] + q[2] - q[3]) / 4.);
        for (int i = 0; i < frames; ++i) {
            variance += sq(x[i] - mean) / 12.;
            residual += sq(x[i] - q[i % 4]) / 12.;
            if (i)
                lag1 += sq(x[i] - x[i - 1]) / 11.;
            if (i >= 4)
                lag4 += sq(x[i] - x[i - 4]) / 8.;
        }
        // Unlike a nonnegative Fourier magnitude, independent noise has
        // zero expected aligned product across two different cycles.
        for (int p = 0; p < 4; ++p) {
            double a = x[p] - block[0], b = x[4 + p] - block[1], c = x[8 + p] - block[2];
            cross += (a * b + a * c + b * c) / 12.;
        }
        auto [lo, hi] = std::minmax_element(q, q + 4);
        bool persists = true;
        for (int i = 0; i < frames; i += 4)
            persists &= x[i + (hi - q)] - x[i + (lo - q)] >= 16.f;
        recurring += persists;
    }
    void print(const char *group) const {
        std::printf("%s,%d,%d,%.16g,%.16g,%.16g,%.16g,%.16g,%.16g,%.16g\n", group, tracks, recurring,
                    variance, fundamental, alternating, residual, lag1, lag4, cross);
    }
};

int main(int argc, char **argv) try {
    if (argc != 5 && argc != 7)
        throw std::runtime_error("phase REF IMAGE WIDTH HEIGHT [GAIN EXPECTED_RMSE]");
    const double gain = argc == 7 ? std::stod(argv[5]) : 1.;
    const double expected = argc == 7 ? std::stod(argv[6]) : 0.;
    if (!(gain > 0 && std::isfinite(gain) && expected >= 0 && std::isfinite(expected)))
        throw std::runtime_error("invalid contrast or expected luma error");
    int w = std::stoi(argv[3]), h = std::stoi(argv[4]);
    if (w < 2 || h < 2 || w > 4096 || h > 4096)
        throw std::runtime_error("bad display size");
    const int n = w * h, last = (frames - 1) * n;
    fs::path root(argv[1]);
    const auto flow = load<Motion>(root / "flow.bin", n);
    const auto kind = load<uint8_t>(root / "id.bin", n);
    const auto ids = load<uint32_t>(root / "instance.u32", n);
    const auto hud = load<uint8_t>(root / "coverage.r8", n);
    vector<float> error(frames * n);
    auto reference = stream<Pixel>(root / "truth.rgba", n), image = stream<Pixel>(argv[2], n);
    vector<Pixel> a(n), b(n);
    double square = 0;
    for (int f = 0; f < frames; ++f) {
        read(reference, a);
        read(image, b);
        for (int i = 0; i < n; ++i) {
            int j = f * n + i;
            if (kind[j] > 7 || !std::isfinite(float(flow[j].u)) || !std::isfinite(float(flow[j].v)))
                throw std::runtime_error("invalid class or motion");
            error[j] = b[i].y() - a[i].y();
            if (gain != 1.) {
                int left = i % w ? i - 1 : i, right = i % w < w - 1 ? i + 1 : i;
                int up = i >= w ? i - w : i, down = i < n - w ? i + w : i;
                float high = b[i].y() - .25f * (b[left].y() + b[right].y() + b[up].y() + b[down].y());
                error[j] += (gain - 1.) * high;
            }
            square += double(error[j]) * error[j];
        }
    }
    if (argc == 7 && std::abs(std::sqrt(square / (frames * n)) - expected) > .0001)
        throw std::runtime_error("different settled luma RMSE");
    std::array<Stats, std::size(groups)> stats{};
    for (int y = 0; y < h; ++y)
        for (int x = 0; x < w; ++x) {
            int index = last + y * w + x;
            auto same = [&](int j) { return kind[index] == kind[j] && ids[index] == ids[j]; };
            float u = x, v = y;
            bool eligible = true, pure = true, overlay = false;
            Track track{};
            for (int f = frames - 1; f >= 0; --f) {
                if (!(u >= 0 && v >= 0 && u <= w - 1 && v <= h - 1)) {
                    eligible = false;
                    break;
                }
                int nearest = f * n + int(v + .5f) * w + int(u + .5f);
                if (!same(nearest)) {
                    eligible = false;
                    break;
                }
                int left = int(u), top = int(v);
                float dx = u - left, dy = v - top;
                float du = 0, dv = 0, weight = 0;
                for (int j = 0; j < 4; ++j) {
                    float k = ((j & 1) ? dx : 1 - dx) * ((j & 2) ? dy : 1 - dy);
                    if (!(k > 0))
                        continue;
                    int i = f * n + (top + (j >> 1)) * w + left + (j & 1);
                    // Preserve visible edge mixtures in the measured error.
                    // Only flow must stay on the tracked surface.
                    track[f] += k * error[i];
                    overlay |= hud[i] != 0;
                    if (!same(i)) {
                        pure = false;
                        continue;
                    }
                    du += k * float(flow[i].u);
                    dv += k * float(flow[i].v);
                    weight += k;
                }
                if (!(weight > 0))
                    throw std::runtime_error("no motion on matching center");
                u += du / weight;
                v += dv / weight;
            }
            if (!eligible)
                continue;
            stats[8].add(track);
            stats[kind[index]].add(track);
            stats[pure ? 9 : 10].add(track);
            stats[overlay ? 11 : 12].add(track);
        }
    std::puts("group,tracks,recurring,variance,fundamental,alternating,residual,lag1,lag4,cross");
    for (size_t i = 0; i < stats.size(); ++i)
        stats[i].print(groups[i]);
    if (std::fflush(stdout) || std::ferror(stdout))
        throw std::runtime_error("phase output failed");
    return 0;
} catch (const std::exception &e) {
    std::fprintf(stderr, "phase: %s\n", e.what());
    return 1;
}
