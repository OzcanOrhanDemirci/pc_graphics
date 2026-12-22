// Scene 14 "Motor": a film's words, as the host (motor_words.cpp), the kernels (motor_words.cu) and the OptiX programs
// (device/motor_words.h) share them. Lettering, curves, dots, drawings: flat shapes that stand in the hall as things do, pale
// inlays lit by its lamps and by a light of their own.
// Where the eye meets them itself they are laid over the finished picture with their exact coverage: DLSS would smear a shape as
// fine as a letter, and one it does not smear it lets tremble. What mirrors them meets them as geometry, like anything else.
#pragma once
#include "shared/display.h"
#include "shared/vec.h"

#define MT_WORD_R 1.1122f     // the pixel's filter: how far it reaches (pixels)
#define MT_WORD_TAPS 256      // where a pixel asks what stands before a word; the first MT_WORD_FEW are spread as evenly
#define MT_WORD_FEW 32
#define MT_WORD_DEEP 6        // planes of words behind one another in one pixel, or passed by one reflected ray
#define MT_WORD_ONE 16777216.0f   // a full pixel in the kernels' whole numbers (sums that do not depend on their order)
#define MT_WORD_TONES 33      // a colour's steps from no light to MT_WORD_MOST
#define MT_WORD_MOST 1.06f    // the brightest an inlay gets, for a full light of 1: a lamp close by makes it bright, never a glare

// an object as it is in this frame
struct MWord {
    const uint3* idx;
    const float* s;           // every corner's place in the drawing, 0 .. 1
    const float* shade;       // .. and how dense the inlay is there (a photograph), null: full everywhere
    float to[12];             // its own plane (x to the right, y up, z out of it; mm) to the world
    float3 tone[MT_WORD_TONES];   // its radiance in more and more light (see wordRadiance)
    float light;              // its own light, a share of full light ..
    float lit;                // .. and the share an irradiance of 1 from the lamps makes
    float show, reveal, soft; // how far it is there; what stands past `reveal` is not, over a rim `soft` wide in s
    int sides;                // 1: only from its front, 2: from behind too
    int page;
};

// a plane that words lie in: the lamps' light on it, a grid over what stands there, and where it is in the picture
struct MPage {
    float to[12];
    float2 lo;                // the grid's first point, its pitch (mm), its size, where it begins among all of them
    float pitch;
    int nx, ny, at, sides;
    float slack;              // what stands no further than this before it (mm) does not hide it: a trembling wall it lies on
    int x, y, w, h, layer;    // its part of the picture (pixels), where that begins in the layers
};

// ---- the pixel's filter: k(x) k(y), k = 35 / (32 R) (1 - (x/R)^2)^3. Its reach is chosen so that the light of a hairline, summed over
// the pixels, is the same wherever it lies between them (within 0.3 %): nothing pulses while the eye moves
HD float wordFilter(float x) {
    const float u = x * (1.0f / MT_WORD_R), k = 1.0f - u * u;
    return k > 0.0f ? (35.0f / (32.0f * MT_WORD_R)) * k * k * k : 0.0f;
}
HD float wordFilterSum(float x) {   // its integral from the left
    const float u = clampf(x * (1.0f / MT_WORD_R), -1.0f, 1.0f), v = u * u;
    return 0.5f + (35.0f / 32.0f) * u * (1.0f - v * (1.0f - v * (0.6f - v * (1.0f / 7.0f))));
}
// how much of itself a drawing shows at s: all of it with reveal 1, nothing with 0
HD float wordDrawn(float s, float reveal, float soft) {
    if (reveal >= 1.0f) return 1.0f;
    const float w = fmaxf(soft, 1e-4f);
    return smoothstepf(0.0f, 1.0f, (reveal * (1.0f + w) - s) / w);
}

// the lamps' light at a point of a page: its grid through a cubic B-spline, smooth in its slope too, so that no cell shows
HD float3 pageLight(const MPage& P, const float4* grid, float3 p, bool back) {
    const float3 r = make_float3(p.x - P.to[3], p.y - P.to[7], p.z - P.to[11]);
    const float u = (P.to[0] * r.x + P.to[4] * r.y + P.to[8] * r.z - P.lo.x) / P.pitch, v = (P.to[1] * r.x + P.to[5] * r.y + P.to[9] * r.z - P.lo.y) / P.pitch;
    const float fu = floorf(u), fv = floorf(v), a = u - fu, b = v - fv;
    const float wu[4] = {(1 - a) * (1 - a) * (1 - a) / 6.0f, (3 * a * a * a - 6 * a * a + 4) / 6.0f, (-3 * a * a * a + 3 * a * a + 3 * a + 1) / 6.0f, a * a * a / 6.0f};
    const float wv[4] = {(1 - b) * (1 - b) * (1 - b) / 6.0f, (3 * b * b * b - 6 * b * b + 4) / 6.0f, (-3 * b * b * b + 3 * b * b + 3 * b + 1) / 6.0f, b * b * b / 6.0f};
    const float4* g = grid + P.at + (back && P.sides > 1 ? P.nx * P.ny : 0);
    float3 c = make_float3(0, 0, 0);
    for (int j = 0; j < 4; ++j) {
        const int y = int(clampf(fv + float(j - 1), 0.0f, float(P.ny - 1)));
        for (int i = 0; i < 4; ++i) {
            const int x = int(clampf(fu + float(i - 1), 0.0f, float(P.nx - 1)));
            const float4 e = g[y * P.nx + x];
            const float w = wu[i] * wv[j];
            c += make_float3(e.x * w, e.y * w, e.z * w);
        }
    }
    return c;
}
// what an inlay radiates in the light it has, its own and the lamps'. Light counts here as the screen shows it: half of it, half as bright in
// the same colour. The curve to the screen would do otherwise with something this pale: it presses all that is bright together,
// so that no shadow showed on a letter, and turns it brown on its way to black
HD float3 wordRadiance(const MWord& w, float3 lamps) {
    const float3 k = make_float3(w.light, w.light, w.light) + lamps * w.lit;
    const float all = luminance709(k), over = all - 1.0f, room = MT_WORD_MOST - 1.0f, y = over > 0.0f ? 1.0f + room * over / (over + room) : all;
    const float t = clampf(y * (float(MT_WORD_TONES - 1) / MT_WORD_MOST), 0.0f, float(MT_WORD_TONES - 1) - 0.001f), i = floorf(t);
    return k * lerp3(w.tone[int(i)], w.tone[int(i) + 1], t - i) * (1.0f / fmaxf(all, 1e-6f));
}
