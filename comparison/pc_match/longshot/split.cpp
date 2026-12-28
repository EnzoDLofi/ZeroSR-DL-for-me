// SPDX-License-Identifier: GPL-3.0-only
// Match gradients on frames 8..15. Evaluate the fitted filter on 16..23.
// Separate the signed jitter projection from same-phase luma variation.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <vector>

namespace fs = std::filesystem;
using Image = std::vector<float>;
constexpr int count = 24, begin = 8, test = 16;
static void check(bool ok, const char *what) {
    if (!ok)
        throw std::runtime_error(what);
}

struct Lens {
    double x, y, front, back;
    double z(float d) const { return 1. / (d / front + (1 - d) / back); }
};
struct Motion {
    _Float16 x, y;
};
struct Pixel {
    uint8_t r, g, b, a;
};
static_assert(sizeof(Motion) == 4 && sizeof(Pixel) == 4);

template <typename T> static std::vector<T> load(const fs::path &path, size_t frame) {
    const size_t bytes = count * frame * sizeof(T);
    check(fs::file_size(path) == bytes, "unexpected stream size");
    std::ifstream file(path, std::ios::binary);
    file.exceptions(std::ios::failbit | std::ios::badbit);
    std::vector<T> values(frame * count);
    file.read(reinterpret_cast<char *>(values.data()), bytes);
    return values;
}

struct Sample {
    int j;
    float u, v;
    float at(const Image &p, int w, int offset = 0) const {
        int k = j + offset;
        float a = (1 - u) * p[k] + u * p[k + 1], b = (1 - u) * p[k + w] + u * p[k + w + 1];
        return (1 - v) * a + v * b;
    }
};
struct Pair {
    int i;
    Sample previous;
    float predicted, perpendicular;
};
struct Point {
    double x, y;
};
#include "surfaces.hpp"

using Trajectory = std::array<Sample, count - begin>;
using Pairs = std::array<std::vector<Pair>, count>;

struct Sequence {
    int iw, ih, w, h, area;
    double sx, sy;
    std::array<Lens, count> lens{};
    std::vector<float> depth;
    std::vector<Motion> flow;
    Surfaces surfaces;
    Image truth;
    explicit Sequence(const fs::path &root, bool cycles) {
        std::ifstream src(root / "source.txt");
        src.exceptions(std::ios::failbit | std::ios::badbit);
        std::string magic;
        int n;
        double fps;
        src >> magic >> iw >> ih >> w >> h >> n >> fps;
        check(magic == (cycles ? "ZERO_PC_1" : "ZERO_PC_2") && n == count && 64 <= iw && iw < w &&
                  w <= 4096 && 64 <= ih && ih < h && h <= 4096 && w * h <= 1200000 && 1 <= fps && fps <= 240,
              "requires a 24-frame private take or verified Cycles scene");
        area = w * h;
        sx = double(w) / iw;
        sy = double(h) / ih;
        for (int t = 0; t < count; ++t) {
            int id, reset;
            double fov;
            auto &a = lens[t];
            src >> id >> a.x >> a.y >> reset;
            if (cycles) {
                // turbine.py exports .05 / distance in a reversed infinite projection.
                a.front = .05;
                a.back = INFINITY;
                fov = 0; // not used by this scorer
            } else {
                src >> a.front >> a.back >> fov;
            }
            check(id == t && reset == (t == 0) && std::abs(a.x) <= .5 && std::abs(a.y) <= .5 && 0 < a.front &&
                      a.front < a.back && (cycles || (a.back < 1e9 && 0 < fov && fov < 3.142)) &&
                      a.x == lens[t % 4].x && a.y == lens[t % 4].y,
                  "invalid or noncyclic labels");
        }
        depth = load<float>(root / "depth.r32f", iw * ih);
        flow = load<Motion>(root / "motion.rg16f", iw * ih);
        if (cycles) {
            surfaces.read(root, w, h);
            truth = luma((root / "truth.rgba").c_str());
        }
        for (size_t i = 0; i < flow.size(); ++i)
            check(std::isfinite(float(flow[i].x)) && std::isfinite(float(flow[i].y)) &&
                      (cycles ? 0 < depth[i] : 0 <= depth[i]) && depth[i] <= 1,
                  "invalid motion or depth");
    }

    Image luma(const char *file) const {
        auto input = load<Pixel>(file, area);
        Image a(input.size());
        for (size_t i = 0; i < a.size(); ++i) {
            auto p = input[i];
            a[i] = .299f * p.r + .587f * p.g + .114f * p.b;
        }
        return a;
    }
    int input(int t, Point p) const {
        int x = int(std::floor((p.x + .5) / sx + lens[t].x));
        int y = int(std::floor((p.y + .5) / sy + lens[t].y));
        return x < 0 || y < 0 || x >= iw || y >= ih ? -1 : (t * ih + y) * iw + x;
    }
    bool previous(int t, Point &p) const {
        int i = input(t, p);
        if (i < 0)
            return false;
        if (!truth.empty())
            return surfaces.previous(t, p);
        p.x += float(flow[i].x) * sx;
        p.y += float(flow[i].y) * sy;
        if (p.x < 0 || p.y < 0 || p.x >= w - 1 || p.y >= h - 1)
            return false;
        int j = input(t - 1, p);
        if (j < 0)
            return false;
        double a = lens[t].z(depth[i]), b = lens[t - 1].z(depth[j]);
        return std::max(a, b) <= 1.05 * std::min(a, b);
    }
    Sample sample(int t, Point p) const {
        return {t * area + int(p.y) * w + int(p.x), float(p.x - int(p.x)), float(p.y - int(p.y))};
    }

    Pairs pairs(const Image &anchor) const {
        Pairs result;
        for (int t = begin; t < count; ++t) {
            auto &v = result[t];
            v.reserve(area);
            const double jx = (lens[t - 1].x - lens[t].x) * sx, jy = (lens[t - 1].y - lens[t].y) * sy;
            for (int y = 0; y < h - 1; ++y)
                for (int x = 0; x < w - 1; ++x) {
                    Point p{double(x), double(y)};
                    if (!previous(t, p))
                        continue;
                    int i = t * area + y * w + x;
                    Sample q = sample(t - 1, p);
                    float r = 0, cross = 0;
                    if (x && y && p.x >= 1 && p.x < w - 2 && p.y >= 1 && p.y < h - 2) {
                        auto gradient = [&](int step) {
                            return .25 * (anchor[i + step] - anchor[i - step] + q.at(anchor, w, step) -
                                          q.at(anchor, w, -step));
                        };
                        double gx = gradient(1), gy = gradient(w);
                        r = float(jx * gx + jy * gy);
                        cross = float(jx * gy - jy * gx);
                    }
                    v.push_back({i, q, r, cross});
                }
        }
        return result;
    }

    std::vector<Trajectory> tracks() const {
        std::vector<Trajectory> result;
        result.reserve(area);
        for (int y = 0; y < h - 1; ++y)
            for (int x = 0; x < w - 1; ++x) {
                Point p{double(x), double(y)};
                Trajectory a;
                int t = count - 1;
                for (;;) {
                    a[t - begin] = sample(t, p);
                    if (t == begin || !previous(t, p))
                        break;
                    --t;
                }
                if (t == begin)
                    result.push_back(a);
            }
        check(!result.empty(), "no full trajectories");
        return result;
    }
    void smooth(Image &out, const Image &src) const {
        Image tmp(area);
        for (int t = begin - 1; t < count; ++t) {
            auto axis = [&](float *dst, const float *in, int width, int height, int dx, int dy) {
                for (int y = 0; y < height; ++y)
                    for (int x = 0; x < width; ++x) {
                        auto at = [&](int offset) {
                            return in[dy * y + dx * std::clamp(x + offset, 0, width - 1)];
                        };
                        dst[dy * y + dx * x] =
                            (at(-2) + at(2) + 4 * (at(-1) + at(1)) + 6 * at(0)) * (1.f / 16);
                    }
            };
            axis(tmp.data(), src.data() + t * area, w, h, 1, w);
            axis(out.data() + t * area, tmp.data(), h, w, w, 1);
        }
    }
};

#include "regions.hpp"

struct Fit {
    double alpha, gradient, blurred;
    bool matched;
};
static Fit fit(const Pairs &pairs, int w, const Image &a, const Image &blur, double target, int first,
               int end) {
    struct Edge {
        float g, d;
    };
    std::vector<Edge> edges;
    size_t n = 0;
    for (int t = first; t < end; ++t)
        n += pairs[t].size();
    check(n, "empty calibration split");
    edges.reserve(2 * n);
    double raw = 0, smooth = 0;
    for (int t = first; t < end; ++t)
        for (const Pair &p : pairs[t])
            for (int j : {p.i + 1, p.i + w}) {
                float g = a[p.i] - a[j], b = blur[p.i] - blur[j];
                raw += std::abs(g);
                smooth += std::abs(b);
                edges.push_back({g, b - g});
            }
    raw /= edges.size();
    smooth /= edges.size();
    if (std::abs(target - raw) <= 1e-6)
        return {0, raw, smooth, true};
    if (target > raw + 1e-6 || target < smooth - 1e-6)
        return {0, raw, smooth, false};
    double lo = 0, hi = 1;
    for (int k = 0; k < 18; ++k) {
        float alpha = float((lo + hi) * .5);
        double sum = 0;
        for (const Edge e : edges)
            sum += std::abs(e.g + alpha * e.d);
        if (sum / edges.size() > target)
            lo = alpha;
        else
            hi = alpha;
    }
    return {(lo + hi) * .5, raw, smooth, true};
}

static double sq(double x) {
    return x * x;
}

static void evaluate(int index, const char *mode, const Image &a, const Image &error, const Pairs &pairs,
                     const std::vector<Trajectory> &tracks, int w) {
    for (int t = begin; t < count; ++t) {
        double change = 0, edge = 0, dot = 0, scale = 0, perp = 0, perp_scale = 0, rms = 0;
        int severe = 0;
        for (const Pair &p : pairs[t]) {
            float y = a[p.i];
            double d = error[p.i] - p.previous.at(error, w);
            change += std::abs(d);
            severe += std::abs(d) >= 16;
            edge += .5 * (std::abs(y - a[p.i + 1]) + std::abs(y - a[p.i + w]));
            dot += d * p.predicted;
            scale += sq(p.predicted);
            perp += d * p.perpendicular;
            perp_scale += sq(p.perpendicular);
            rms += sq(d);
        }
        std::cout << "pair " << index << ' ' << mode << ' ' << t << ' ' << pairs[t].size() << ' ' << change
                  << ' ' << edge << ' ' << severe << ' ' << dot << ' ' << scale << ' ' << perp << ' '
                  << perp_scale << ' ' << rms << '\n';
    }
    double fundamental = 0, alternating = 0, total = 0, lag1 = 0, lag4 = 0;
    int swings = 0;
    for (const Trajectory &a_track : tracks) {
        double phases[4]{}, values[16]{}, cycle[4]{};
        for (int j = 0; j < 16; ++j) {
            double y = a_track[j].at(error, w);
            phases[j % 4] += y * .25;
            cycle[j / 4] += y * .25;
            values[j] = y;
        }
        fundamental += (sq(phases[0] - phases[2]) + sq(phases[1] - phases[3])) / 8;
        alternating += sq((phases[0] - phases[1] + phases[2] - phases[3]) / 4);
        for (int j = 0; j < 16; ++j) {
            total += sq(values[j] - cycle[j / 4]) / 16;
            if (j)
                lag1 += sq(values[j] - values[j - 1]) / 15;
            if (j >= 4)
                lag4 += sq(values[j] - values[j - 4]) / 12;
        }
        auto range = std::minmax_element(phases, phases + 4);
        swings += *range.second - *range.first >= 16;
    }
    std::cout << "track " << index << ' ' << mode << ' ' << tracks.size() << ' ' << fundamental << ' '
              << alternating << ' ' << total << ' ' << lag1 << ' ' << lag4 << ' ' << swings << '\n';
}

int main(int argc, char **argv) try {
    const bool cycles = argc > 1 && std::string(argv[1]) == "--cycles";
    if (cycles) {
        ++argv;
        --argc;
    }
    check(argc >= 6 && argc <= 29, "split TAKE EARLY_TARGET LATE_TARGET CENTER.rgba DISPLAY.rgba ...");
    std::cout.precision(16);
    Sequence scene(argv[1], cycles);
    double early = std::stod(argv[2]), late = std::stod(argv[3]);
    check(0 < early && early < 255 && 0 < late && late < 255, "bad targets");
    auto anchor = scene.luma(argv[4]);
    auto pairs = scene.pairs(anchor);
    Regions regions(scene, pairs, anchor);
    anchor = {};
    auto tracks = scene.tracks();
    for (int k = 5; k < argc; ++k) {
        Image raw = scene.luma(argv[k]), smooth(raw.size()), adjusted(raw.size());
        scene.smooth(smooth, raw);
        auto emit = [&](int slot, const char *mode, const Image &display) {
            Image diff;
            if (cycles) {
                diff.resize(display.size());
                for (size_t i = 0; i < diff.size(); ++i)
                    diff[i] = display[i] - scene.truth[i];
            }
            const Image &error = cycles ? diff : display;
            evaluate(k - 5, mode, display, error, pairs, tracks, scene.w);
            regions.compare(k - 5, mode, slot, error);
        };
        emit(0, "raw", raw);
        for (int part = 0; part <= 1; ++part) {
            const char *mode = part ? "exact" : "split";
            Fit f = fit(pairs, scene.w, raw, smooth, part ? late : early, part ? test : begin,
                        part ? count : test);
            std::cout << "fit " << k - 5 << ' ' << mode << ' ' << f.matched << ' ' << f.alpha << ' '
                      << f.gradient << ' ' << f.blurred << '\n';
            if (!f.matched)
                continue;
            for (size_t j = 0; j < smooth.size(); ++j)
                adjusted[j] = float((1 - f.alpha) * raw[j] + f.alpha * smooth[j]);
            emit(part + 1, mode, adjusted);
        }
        std::cout.flush();
    }
    return 0;
} catch (const std::exception &e) {
    std::cerr << "split: " << e.what() << '\n';
    return 1;
}
