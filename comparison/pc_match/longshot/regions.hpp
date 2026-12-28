// SPDX-License-Identifier: GPL-3.0-only
// Same-pixel severe residual transitions with common, reconstruction-independent labels.
#pragma once
#include <functional>

struct Counts {
    int n{}, old{}, fresh{}, lost{}, gained{}, over32{}, was32{}, neighbor{}, isolated{};
    double old_change{}, change{};
    void add(float a, float b, bool adjacent) {
        ++n;
        old += a >= 16;
        fresh += b >= 16;
        lost += a >= 16 && b < 16;
        gained += a < 16 && b >= 16;
        over32 += b >= 32;
        was32 += a >= 32;
        neighbor += b >= 16 && adjacent;
        isolated += a < 16 && b >= 16 && !adjacent;
        old_change += a;
        change += b;
    }
    void print(int index, const char *mode, const char *group, int key) const {
        if (!n)
            return;
        std::cout << "bin " << index << ' ' << mode << ' ' << group << ' ' << key << ' ' << n << ' ' << old
                  << ' ' << fresh << ' ' << lost << ' ' << gained << ' ' << was32 << ' ' << over32 << ' '
                  << neighbor << ' ' << isolated << ' ' << old_change << ' ' << change << '\n';
    }
};

struct Regions {
    struct Labels {
        uint8_t speed, depth, edge, discontinuity, divergence, valid;
    };
    std::array<std::vector<Labels>, count> labels;
    std::array<std::vector<float>, 3> baseline;
    const Sequence &scene;
    const Pairs &pairs;
    Regions(const Sequence &s, const Pairs &list, const Image &anchor) : scene(s), pairs(list) {
        auto bin = [](double x, std::initializer_list<double> bounds) -> uint8_t {
            return std::upper_bound(bounds.begin(), bounds.end(), x) - bounds.begin();
        };
        for (int t = test; t < count; ++t) {
            labels[t].reserve(list[t].size());
            for (const Pair &p : list[t]) {
                int pos = p.i - t * s.area;
                int x = pos % s.w, y = pos / s.w;
                Point a{double(x), double(y)};
                int i = s.input(t, a);
                auto v = s.flow[i];
                double speed = std::hypot(float(v.x) * s.sx, float(v.y) * s.sy);
                double z = s.lens[t].z(s.depth[i]), ratio = 1, jump = 0;
                int u = i % s.iw, w = i / s.iw % s.ih;
                for (int h : {-1, 0, 1})
                    for (int k : {-1, 0, 1}) {
                        if (u + k < 0 || u + k >= s.iw || w + h < 0 || w + h >= s.ih || (!k && !h))
                            continue;
                        int j = i + h * s.iw + k;
                        double b = s.lens[t].z(s.depth[j]);
                        ratio = std::max(ratio, std::max(z, b) / std::min(z, b));
                        auto m = s.flow[j];
                        jump = std::max(jump, std::hypot((float(v.x) - float(m.x)) * s.sx,
                                                         (float(v.y) - float(m.y)) * s.sy));
                    }
                float edge = 0;
                for (int offset : {x ? -1 : 0, 1, y ? -s.w : 0, s.w})
                    edge = std::max(edge, std::abs(anchor[p.i] - anchor[p.i + offset]));
                uint8_t age = 0;
                while (age < 8 && s.previous(t - age, a))
                    ++age;
                check(age > 0, "bad pair history");
                labels[t].push_back({bin(speed, {.25, 1, 2, 3, 5, 8, 12, 16}),
                                     bin(z / s.lens[t].front, {2, 3, 6, 10, 20, 30, 50, 100}),
                                     bin(edge, {2, 4, 8, 16, 32, 64, 96}),
                                     bin(ratio, {1.01, 1.05, 1.10, 1.25, 1.50, 2}),
                                     bin(jump, {.1, .25, .5, 1, 2, 4, 8}), age});
            }
        }
    }
    void compare(int index, const char *mode, int slot, const Image &a) {
        auto &old = baseline[slot];
        if (index && old.empty())
            return;
        size_t cursor = 0;
        std::array<Counts, count> frame{}, phase{}, speed{}, depth{}, edge{}, discontinuity{}, divergence{},
            history{};
        std::array<Counts, 128> joint{};
        Counts all;
        int w = scene.w, h = scene.h;
        int sx = (w + 31) / 32, sy = (h + 31) / 32;
        std::vector<int> tiles((count - test) * sx * sy);
        std::vector<float> error(scene.area);
        for (int t = test; t < count; ++t) {
            std::fill(error.begin(), error.end(), 0);
            for (const Pair &p : pairs[t])
                error[p.i - t * scene.area] = std::abs(a[p.i] - p.previous.at(a, w));
            if (!index) {
                for (const Pair &p : pairs[t])
                    old.push_back(error[p.i - t * scene.area]);
                continue;
            }
            int j = 0;
            for (const Pair &p : pairs[t]) {
                int pos = p.i - t * scene.area, x = pos % w, y = pos / w;
                float prior = old.at(cursor++), curr = error[pos];
                bool adjacent = false;
                if (curr >= 16) {
                    for (int dy = y ? -1 : 0; dy <= 1; ++dy)
                        for (int dx = x ? -1 : 0; dx <= 1; ++dx)
                            adjacent |= (dx || dy) && error[pos + dx + dy * w] >= 16;
                    if (prior < 16)
                        ++tiles[((t - test) * sy + y / 32) * sx + x / 32];
                }
                const auto &v = labels[t][j++];
                int cell = int(v.edge >= 4) + 2 * int(v.discontinuity >= 2) + 4 * int(v.divergence >= 4) +
                           8 * int(v.valid < 8) + 16 * int(v.speed >= 5);
                for (Counts *bucket : {&all, &frame[t], &phase[t % 4], &speed[v.speed], &depth[v.depth],
                                       &edge[v.edge], &discontinuity[v.discontinuity],
                                       &divergence[v.divergence], &history[v.valid], &joint[cell]})
                    bucket->add(prior, curr, adjacent);
            }
        }
        if (!index)
            return;
        check(cursor == old.size(), "mismatched transition points");
        all.print(index, mode, "all", 0);
        auto show = [&](const auto &values, const char *name) {
            for (size_t k = 0; k < values.size(); ++k)
                values[k].print(index, mode, name, int(k));
        };
        show(frame, "frame");
        show(phase, "phase");
        show(speed, "speed");
        show(depth, "depth");
        show(edge, "edge");
        show(discontinuity, "depth_ratio");
        show(divergence, "flow_jump");
        show(history, "history");
        show(joint, "joint");
        std::sort(tiles.begin(), tiles.end(), std::greater<int>{});
        int top1 = 0, top5 = 0, any = 0;
        for (size_t i = 0; i < tiles.size(); ++i) {
            if (100 * i < tiles.size())
                top1 += tiles[i];
            if (20 * i < tiles.size())
                top5 += tiles[i];
            any += bool(tiles[i]);
        }
        std::cout << "cluster " << index << ' ' << mode << ' ' << tiles.size() << ' ' << any << ' ' << top1
                  << ' ' << top5 << '\n';
    }
};
