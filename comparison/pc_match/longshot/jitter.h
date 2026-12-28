// SPDX-License-Identifier: GPL-3.0-only
// A local host build can change the picture offset only after the host accepts the
// perspective matrix. Leave reflection, shadow and overlay rejection to the host.
#pragma once
#include <stdlib.h>
#include <string.h>

enum zero_pattern { ZERO_INACTIVE, ZERO_RGSS, ZERO_CENTER, ZERO_NATIVE };

static inline enum zero_pattern zero_requested_pattern(void) {
    const char *dir = getenv("ZERO_LS_CAPTURE"), *pattern = getenv("ZERO_LS_PATTERN");
    if (!dir || dir[0] != '/' || !pattern) return ZERO_INACTIVE;
    if (strcmp(pattern, "rgss") == 0) return ZERO_RGSS;
    if (strcmp(pattern, "off") == 0) return ZERO_CENTER;
    if (strcmp(pattern, "native") == 0) return ZERO_NATIVE;
    return ZERO_INACTIVE;
}

static inline void zero_rgss(unsigned frame, float px[2]) {
    static const float pts[4][2] = {{-.125f, -.375f}, {.375f, -.125f},
                                    {-.375f, .125f}, {.125f, .375f}};
    px[0] = pts[frame & 3][0];
    px[1] = pts[frame & 3][1];
}

static inline int zero_after_projection(int accepted, unsigned frame, unsigned w, unsigned h,
                                        float clip[2]) {
    if (accepted && w && h) {
        enum zero_pattern mode = zero_requested_pattern();
        if (mode == ZERO_CENTER || mode == ZERO_RGSS) {
            float px[2] = {0, 0};
            if (mode == ZERO_RGSS) zero_rgss(frame, px);
            // p[2],p[6] multiply view z while clip w = -z. Image y points down.
            clip[0] = -2 * px[0] / (float)w;
            clip[1] =  2 * px[1] / (float)h;
        }
    }
    return accepted;
}
