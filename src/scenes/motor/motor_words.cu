// Scene 14 "Motor": a film's words over the picture, the exact part. Every triangle of a word, thrown onto the picture by the host, adds
// to each pixel near it the light its area sends through the pixel's filter: an integral over the triangle, taken round its
// edges (Green), in closed form. No samples, so nothing for an edge to step over while the eye drifts; and in whole numbers, so
// that the sum is the same in whatever order the card comes to them.
#include "scenes/motor/motor_words.h"

namespace {

// the part of the integral one edge brings: the filter's sum over x along it, times its height at y. Where the edge runs past the
// filter's right end the sum is one and the rest closes by itself; within it both are polynomials, which seven points take exactly
__device__ float edgePart(float2 a, float2 b) {
    const float R = MT_WORD_R, dx = b.x - a.x, dy = b.y - a.y;
    if (fabsf(dy) < 1e-9f) return 0.0f;
    float t0 = (-R - a.y) / dy, t1 = (R - a.y) / dy;
    if (t0 > t1) {
        const float t = t0;
        t0 = t1;
        t1 = t;
    }
    t0 = fmaxf(t0, 0.0f);
    t1 = fminf(t1, 1.0f);
    if (t0 >= t1) return 0.0f;
    const float x0 = a.x + dx * t0, x1 = a.x + dx * t1, right = fmaxf(x0, x1), left = fminf(x0, x1);
    if (right <= -R) return 0.0f;
    if (left >= R) return wordFilterSum(a.y + dy * t1) - wordFilterSum(a.y + dy * t0);
    float sum = 0.0f;
    if (right > R) {
        const float t = clampf((R - a.x) / dx, t0, t1);
        if (dx > 0.0f) sum += wordFilterSum(a.y + dy * t1) - wordFilterSum(a.y + dy * t), t1 = t;
        else sum += wordFilterSum(a.y + dy * t) - wordFilterSum(a.y + dy * t0), t0 = t;
    }
    if (left < -R) {
        const float t = clampf((-R - a.x) / dx, t0, t1);
        if (dx > 0.0f) t0 = t;
        else t1 = t;
    }
    const float at[4] = {0.0f, 0.4058451513773972f, 0.7415311855993945f, 0.9491079123427585f};
    const float of[4] = {0.4179591836734694f, 0.3818300505051189f, 0.2797053914892766f, 0.1294849661688697f};
    const float m = 0.5f * (t0 + t1), h = 0.5f * (t1 - t0);
    float in = 0.0f;
    for (int k = 0; k < 4; ++k)
        for (int side = 0; side < (k ? 2 : 1); ++side) {
            const float t = m + (side ? -h : h) * at[k];
            in += of[k] * wordFilterSum(a.x + dx * t) * wordFilter(a.y + dy * t);
        }
    return sum + in * h * dy;
}

__global__ void wordCover(const WordTri* tris, const WordTile* tiles, int n, int* cover, int4 rect, float reveal, float soft, bool shaded) {
    const int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= n) return;
    const WordTile T = tiles[i];
    const WordTri R = tris[T.tri];
    // measured from the tile's first pixel, in small numbers
    const float2 o = make_float2(T.x + 0.5f, T.y + 0.5f), a = R.p[0] - o, b = R.p[1] - o, c = R.p[2] - o;
    const float area = (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x);
    if (fabsf(area) < 1e-10f) return;
    const float sign = area > 0.0f ? 1.0f : -1.0f;
    // the place in the drawing (and the inlay's density), right under perspective: it over the depth and one over the depth are planes
    const bool part = reveal < 1.0f;
    const float2 ab = b - a, ac = c - a;
    const float qx = ((R.q[1] - R.q[0]) * ac.y - (R.q[2] - R.q[0]) * ab.y) / area, qy = ((R.q[2] - R.q[0]) * ab.x - (R.q[1] - R.q[0]) * ac.x) / area;
    const float sx = ((R.s[1] - R.s[0]) * ac.y - (R.s[2] - R.s[0]) * ab.y) / area, sy = ((R.s[2] - R.s[0]) * ab.x - (R.s[1] - R.s[0]) * ac.x) / area;
    const auto place = [&](float x, float y) {
        const float q = R.q[0] + qx * (x - a.x) + qy * (y - a.y), s = R.s[0] + sx * (x - a.x) + sy * (y - a.y);
        return q > 1e-12f ? clampf(s / q, R.lo, R.hi) : R.lo;
    };
    const float gx = ((R.d[1] - R.d[0]) * ac.y - (R.d[2] - R.d[0]) * ab.y) / area, gy = ((R.d[2] - R.d[0]) * ab.x - (R.d[1] - R.d[0]) * ac.x) / area;
    if (part) {
        // (the rim is never narrower than the picture can show: a line's tip glides, it does not step)
        const float mx = 0.5f * T.w, my = 0.5f * T.h, s = place(mx, my), dx = place(mx + 1.0f, my) - s, dy = place(mx, my + 1.0f) - s;
        soft = fmaxf(soft, 1.5f * sqrtf(dx * dx + dy * dy));
        if (wordDrawn(R.lo, reveal, soft) <= 0.0f) return;
    }
    for (int y = 0; y < T.h; ++y)
        for (int x = 0; x < T.w; ++x) {
            const float2 d = make_float2(float(x), float(y));
            float k = sign * (edgePart(a - d, b - d) + edgePart(b - d, c - d) + edgePart(c - d, a - d));
            if (k <= 0.0f) continue;
            if (part) k *= wordDrawn(place(d.x, d.y), reveal, soft);
            if (shaded) k *= clampf((R.d[0] + gx * (d.x - a.x) + gy * (d.y - a.y)) / fmaxf(R.q[0] + qx * (d.x - a.x) + qy * (d.y - a.y), 1e-12f), 0.0f, 1.0f);
            atomicAdd(cover + (T.y + y - rect.y) * rect.z + T.x + x - rect.x, int(k * MT_WORD_ONE + 0.5f));
        }
}

// a word onto its page: what it covers of a pixel, in the light that falls there
__global__ void wordLay(const int* cover, int4 rect, MWord w, MPage P, const float4* grid, WordEye E, float4* layer) {
    const int x = blockIdx.x * blockDim.x + threadIdx.x, y = blockIdx.y * blockDim.y + threadIdx.y;
    if (x >= rect.z || y >= rect.w) return;
    const float k = fminf(float(cover[y * rect.z + x]) * (1.0f / MT_WORD_ONE), 1.0f) * w.show;
    if (k <= 0.0f) return;
    const float3 d = E.W + E.U * ((rect.x + x + 0.5f) / E.width * 2.0f - 1.0f) + E.V * (1.0f - (rect.y + y + 0.5f) / E.height * 2.0f);
    const float3 n = make_float3(P.to[2], P.to[6], P.to[10]), o = make_float3(P.to[3], P.to[7], P.to[11]) - E.eye;
    const float dn = dot(n, d);
    const float3 p = E.eye + d * (fabsf(dn) > 1e-9f ? dot(o, n) / dn : 0.0f), c = wordRadiance(w, pageLight(P, grid, p, dn > 0.0f));
    float4& L = layer[P.layer + (rect.y + y - P.y) * P.w + rect.x + x - P.x];
    L = make_float4(c.x * k + L.x * (1.0f - k), c.y * k + L.y * (1.0f - k), c.z * k + L.z * (1.0f - k), k + L.w * (1.0f - k));
}

}   // namespace

void launchWord(const WordTri* tris, const WordTile* tiles, int n, int* cover, int4 rect, const MWord& w, const MPage& P, const float4* grid, const WordEye& E, float4* layer, cudaStream_t stream) {
    cudaMemsetAsync(cover, 0, size_t(rect.z) * rect.w * sizeof(int), stream);
    wordCover<<<(n + 127) / 128, 128, 0, stream>>>(tris, tiles, n, cover, rect, w.reveal, w.soft, w.shade != nullptr);
    wordLay<<<dim3((rect.z + 15) / 16, (rect.w + 15) / 16), dim3(16, 16), 0, stream>>>(cover, rect, w, P, grid, E, layer);
}
