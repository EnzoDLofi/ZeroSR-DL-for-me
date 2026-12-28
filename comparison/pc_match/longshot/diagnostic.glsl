// A private, immutable, current/previous pair of geometry fields. The
// high resolution motion is sampled at display centers. The low resolution
// motion and depth use the same shifted grid as the provider's input.
layout(set=3, binding=0, std430) readonly buffer Geometry {
    uint signals;
    uint fields[];
} probe;

uint probe_offset(vec2 p, vec2 wh) {
    uvec2 index = uvec2(clamp(floor(p), vec2(0.), wh - 1.));
    return index.y * uint(wh.x) + index.x;
}

uint probe_index(bool previous, bool render, vec2 pixel) {
    uint displayCount = uint(pc.size.z) * uint(pc.size.w);
    uint inputCount = uint(pc.size.x) * uint(pc.size.y);
    uint offset = previous ? displayCount + 2u * inputCount : 0u;
    if (!render) return offset + probe_offset(pixel, pc.size.zw);
    vec2 shifted = pixel * (pc.size.xy / pc.size.zw) + (previous ? pc.er[0].xy : pc.jit.xy);
    return offset + displayCount + probe_offset(shifted, pc.size.xy);
}

vec2 probe_flow(bool previous, vec2 pixel) {
    // Zero motion is a negative control backed by an all-zero buffer.
    bool render = (probe.signals & 4u) != 0u;
    uint block = (probe.signals >> 11u) & 3u;
    if (block != 0u) {
        // Keep a single motion vector for each aligned block of unshifted
        // input pixels. Resolve an even display span's tie down and right.
        vec2 span = (pc.size.zw / pc.size.xy) * float(1u << block);
        pixel = (floor(pixel / span) + .5) * span;
    }
    vec2 f = unpackHalf2x16(probe.fields[probe_index(previous, render, pixel)]);
    if (render) f *= pc.size.zw / pc.size.xy;
    uint steps = (probe.signals >> 9u) & 3u;
    if (steps != 0u) {
        float scale = float(8u >> steps);
        f = roundEven(f * scale) / scale;
    }
    return (probe.signals & 8u) != 0u ? -f : f;
}

float probe_depth(bool previous, vec2 pixel) {
    uint id = probe_index(previous, true, pixel) + uint(pc.size.x) * uint(pc.size.y);
    return uintBitsToFloat(probe.fields[id]);
}

bool probe_reject(vec2 f) {
    if ((probe.signals & 2u) == 0u) return false;
    float current = probe_depth(false, gl_FragCoord.xy);
    float prior = probe_depth(true, gl_FragCoord.xy + f);
    // Flat zero depth permits every history. Keep border handling,
    // history confidence, cuts and all other product guards in place.
    return abs(current-prior) > .05 * max(current, prior);
}
