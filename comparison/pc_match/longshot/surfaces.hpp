// SPDX-License-Identifier: GPL-3.0-only
// Cycles center-flow and instance checks. The renderer inputs remain separate.
#pragma once
struct Surfaces {
    std::vector<Motion> motion;
    std::vector<uint32_t> instance;
    std::vector<uint8_t> kind;
    int w = 0, h = 0;

    void read(const fs::path &root, int width, int height) {
        w = width;
        h = height;
        motion = load<Motion>(root / "flow.bin", w * h);
        instance = load<uint32_t>(root / "instance.u32", w * h);
        kind = load<uint8_t>(root / "id.bin", w * h);
        for (size_t i = 0; i < motion.size(); ++i) {
            auto v = motion[i];
            check(instance[i] && kind[i] < 8 && std::isfinite(float(v.x)) && std::isfinite(float(v.y)),
                  "bad center identity or motion");
        }
    }

    bool previous(int t, Point &point) const {
        auto center = [&](int frame) { return (frame * h + int(point.y + .5)) * w + int(point.x + .5); };
        int i = center(t);
        auto same = [&](int j) { return instance[i] == instance[j] && kind[i] == kind[j]; };
        // Anchor a fractional trajectory to one surface. Renormalize only
        // motion. Keep the bilinear error footprint at mixed edges intact.
        double u = point.x - int(point.x), v = point.y - int(point.y);
        double x = 0, y = 0, weight = 0;
        for (int b = 0; b < 2; ++b)
            for (int a = 0; a < 2; ++a) {
                double k = (a ? u : 1 - u) * (b ? v : 1 - v);
                int j = (t * h + int(point.y) + b) * w + int(point.x) + a;
                if (k <= 0 || !same(j))
                    continue;
                x += k * float(motion[j].x);
                y += k * float(motion[j].y);
                weight += k;
            }
        if (weight <= 0)
            return false;
        point.x += x / weight;
        point.y += y / weight;
        return point.x >= 0 && point.y >= 0 && point.x < w - 1 && point.y < h - 1 && same(center(t - 1));
    }
};
