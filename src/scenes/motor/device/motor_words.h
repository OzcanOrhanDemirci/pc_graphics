// Scene 14 "Motor": a film's words in the OptiX programs. motor.cu takes this in only when a film brings words (MT_WORDS); the
// application's own program is the same without it.
//   wordsAlong            what a reflected ray passes of them
//   __raygen__wordlight   the lamps' light on every plane that words lie in, with the shadows on it
//   __raygen__words       the words over the finished picture: how much of them stands free of what is before them
#pragma once

DEV float3 pageNormal(const MPage& P) { return make_float3(P.to[2], P.to[6], P.to[10]); }
DEV float3 pageOrigin(const MPage& P) { return make_float3(P.to[3], P.to[7], P.to[11]); }

// the words a reflected ray passes on its way, nearest first: their light, how much of the ray they take, and how far the first
// of them is that takes most of it. (They are asked for in a world of their own: every other ray meets the hall without them)
DEV float wordsAlong(float3 o, float3 d, float far, float3& light, float& first) {
    light = make_float3(0, 0, 0);
    first = far;
    float left = 1.0f, from = 0.0f;
    for (int k = 0; k < 2 * MT_WORD_DEEP && left > 0.004f; ++k) {
        optixTraverse(params.words, o, d, from, far, 0.0f, OptixVisibilityMask(0xFFu), OPTIX_RAY_FLAG_DISABLE_ANYHIT, 0, 1, 0);
        if (!optixHitObjectIsHit()) break;
        const float t = optixHitObjectGetRayTmax();
        const MWord& w = params.word[optixHitObjectGetInstanceId()];
        const uint3 v = w.idx[optixHitObjectGetPrimitiveIndex()];
        const float2 b = optixHitObjectGetTriangleBarycentrics();
        from = t + 0.002f + t * 2e-6f;
        const bool back = w.to[2] * d.x + w.to[6] * d.y + w.to[10] * d.z > 0.0f;
        if (back && w.sides < 2) continue;
        const float a = w.show * wordDrawn(w.s[v.x] * (1.0f - b.x - b.y) + w.s[v.y] * b.x + w.s[v.z] * b.y, w.reveal, w.soft);
        if (a <= 0.0f) continue;
        light += wordRadiance(w, pageLight(params.page[w.page], params.wordLight, o + d * t, back)) * (left * a);
        if (left > 0.5f && left * (1.0f - a) <= 0.5f) first = t;
        left *= 1.0f - a;
    }
    return 1.0f - left;
}

// a point of a page's grid: every lamp as a fixed raster of points on it, each seen or not from here. The raster is the same for
// all points and all frames: shadows are soft and lie still
extern "C" __global__ void __raygen__wordlight() {
    const int i = int(optixGetLaunchIndex().x);
    int k = 0;
    while (k + 1 < params.nPages && i >= params.page[k + 1].at) ++k;
    const MPage& P = params.page[k];
    const int cells = P.nx * P.ny, j = i - P.at, c = j % cells;
    const float3 n = pageNormal(P) * (j >= cells ? -1.0f : 1.0f);
    const float3 p = xfPoint(P.to, make_float3(P.lo.x + P.pitch * float(c % P.nx), P.lo.y + P.pitch * float(c / P.nx), 0.0f)) + n * 0.05f;
    float3 E = make_float3(0, 0, 0);
    for (int m = 0; m < params.nLights; ++m) {
        const MLight& l = params.lights[m];
        const float un = dot(l.u, n), vn = dot(l.v, n);
        if (dot(l.c - p, n) + fabsf(un) + fabsf(vn) <= 0.0f || dot(p - l.c, l.n) <= 0.0f) continue;
        const float lu = length(l.u), lv = length(l.v);
        const int nu = lu > 12.0f * lv ? 42 : lu > 2.0f * lv ? 24 : lv > 12.0f * lu ? 3 : lv > 2.0f * lu ? 6 : 12, nv = 126 / nu;
        for (int q = 0; q < nu * nv; ++q) {
            const float a = (float(q % nu) + 0.5f) / nu * 2.0f - 1.0f, b = (float(q / nu) + 0.5f) / nv * 2.0f - 1.0f;
            const float3 to = l.c + l.u * a + l.v * b - p;
            const float r2 = dot(to, to), r = sqrtf(r2);
            const float3 d = to * (1.0f / r);
            const float cs = dot(d, n), cl = -dot(d, l.n);
            if (cs <= 0.0f || cl <= 0.0f || blocked(p, d, r * 0.9995f, 0xFFu)) continue;
            E += lightLe(l, a, b) * (cs * cl * l.area / (r2 * float(nu * nv)));
        }
    }
    // .. and what the hall itself sends back
    const int N = 48;
    const Frame f = Frame::from(n);
    float3 S = make_float3(0, 0, 0);
    for (int q = 0; q < N; ++q) {
        const float u = (q + 0.5f) / N, r = sqrtf(u), phi = 2.399963f * q;
        const float3 d = f.toWorld(make_float3(r * cosf(phi), r * sinf(phi), sqrtf(1.0f - u)));
        int face;
        const float tr = roomHit(p, d, face);
        S += blocked(p, d, tr, 0xFFu) ? params.ambient * 0.3f : roomRadiance(face, p + d * tr);
    }
    E += S * (M_PIf / N);
    params.wordLight[i] = make_float4(E.x, E.y, E.z, 1.0f);
}

// ------------------------------------------------------------------------------------------------ over the picture
// the radiance the screen shows as S and W in the shares 1 - a and a. A pixel's light is a sum on the screen, not before the curve that
// leads to it: mixed there, a pale edge on black stone would come out fat and step where it should run, and a word half there brown
DEV float3 mixSeen(float3 S, float3 W, float a, unsigned int px, unsigned int py) {
    if (a <= 0.0005f || a >= 0.9995f) return S + (W - S) * a;
    const float3 s = seenAs(S, px, py), w = seenAs(W, px, py), want = s + (w - s) * a;
    // on the line between the two first, by its brightness ..
    const float y0 = luminance709(s), y1 = luminance709(w), y = luminance709(want);
    float lo = 0.0f, hi = 1.0f;
    for (int k = 0; k < 10; ++k) {
        const float m = 0.5f * (lo + hi);
        if ((luminance709(seenAs(S + (W - S) * m, px, py)) < y) == (y1 > y0)) lo = m;
        else hi = m;
    }
    float3 x = fmaxf3(S + (W - S) * (0.5f * (lo + hi)), make_float3(1e-5f, 1e-5f, 1e-5f));
    // .. then each colour of it (Newton, in the logarithm; two steps as a rule)
    for (int k = 0; k < 8; ++k) {
        const float h = 0.02f;
        const float3 f = seenAs(x, px, py), r = want - f;
        if (maxc(fmaxf3(r, -r)) < 1e-4f) break;
        const bool nx = f.x < 0.3f * want.x - 1e-4f, ny = f.y < 0.3f * want.y - 1e-4f, nz = f.z < 0.3f * want.z - 1e-4f;
        if (nx || ny || nz) {   // (a colour the curve has clipped to nothing gives no slope to go by: it is lifted first)
            const auto lift = [](float w, float g) { return fminf(1.5f * sqrtf((w + 1e-3f) / (g + 1e-3f)), 8.0f); };
            x = x * make_float3(nx ? lift(want.x, f.x) : 1.0f, ny ? lift(want.y, f.y) : 1.0f, nz ? lift(want.z, f.z) : 1.0f);
            continue;
        }
        const float3 u = (seenAs(make_float3(x.x * (1.0f + h), x.y, x.z), px, py) - f) * (1.0f / h), v = (seenAs(make_float3(x.x, x.y * (1.0f + h), x.z), px, py) - f) * (1.0f / h),
                     q = (seenAs(make_float3(x.x, x.y, x.z * (1.0f + h)), px, py) - f) * (1.0f / h);
        const float3 vq = cross(v, q);
        const float det = dot(u, vq);
        if (fabsf(det) < 1e-18f) break;
        const float3 d = make_float3(dot(r, vq), dot(u, cross(r, q)), dot(u, cross(v, r))) * (1.0f / det);
        x = x * make_float3(expf(clampf(d.x, -1.0f, 1.0f)), expf(clampf(d.y, -1.0f, 1.0f)), expf(clampf(d.z, -1.0f, 1.0f)));
    }
    return x;
}
// how far along the view a page is under a pixel
DEV float pageDepth(const MPage& P, float cx, float cy) {
    const float3 n = pageNormal(P), d = params.W + params.U * (cx / float(params.width) * 2.0f - 1.0f) + params.V * (1.0f - cy / float(params.height) * 2.0f);
    const float dn = dot(n, d);
    return fabsf(dn) > 1e-9f ? dot(pageOrigin(P) - params.eye, n) / dn : -1.0f;
}
// what lies behind a page where something before it covers a part of the pixel: the picture there is a mixture with that thing's
// own light, so it is taken from beside, from pixels in which nothing stands before the page
DEV float3 behind(const MPage& P, int px, int py, float3 here) {
    const int R = 4, N = 2 * R + 1;
    bool open[N * N];
    for (int k = 0; k < N * N; ++k) {
        const int x = px + k % N - R, y = py + k / N - R;
        const float z = pageDepth(P, x + 0.5f, y + 0.5f);
        open[k] = x >= 0 && y >= 0 && x < int(params.width) && y < int(params.height) && params.depth[y * int(params.width) + x] > z - 1.0f - 0.002f * z;
    }
    float3 c = make_float3(0, 0, 0);
    float sum = 0.0f;
    for (int j = 1; j < N - 1; ++j)
        for (int i = 1; i < N - 1; ++i) {
            const int k = j * N + i;
            if (!open[k]) continue;
            const bool edge = !(open[k - 1] && open[k + 1] && open[k - N] && open[k + N]);   // (the picture's own softness reaches a pixel far)
            const float w = expf(-0.25f * float((i - R) * (i - R) + (j - R) * (j - R))) * (edge ? 0.01f : 1.0f);
            const float4 h = params.hdr[(py + j - R) * int(params.width) + px + i - R];
            c += make_float3(h.x, h.y, h.z) * w;
            sum += w;
        }
    return sum > 1e-4f ? c * (1.0f / sum) : here;
}

extern "C" __global__ void __raygen__words() {
    const uint3 li = optixGetLaunchIndex();
    const int px = int(li.x) + params.wordX, py = int(li.y) + params.wordY, at = py * int(params.width) + px;
    // the pages with something in this pixel, the farthest first
    int n = 0, page[MT_WORD_DEEP];
    float deep[MT_WORD_DEEP];
    float4 what[MT_WORD_DEEP];
    for (int k = 0; k < params.nPages; ++k) {
        const MPage& P = params.page[k];
        const int x = px - P.x, y = py - P.y;
        if (x < 0 || y < 0 || x >= P.w || y >= P.h || n == MT_WORD_DEEP) continue;
        const float4 c = params.wordLayer[P.layer + y * P.w + x];
        if (c.w < 1e-5f) continue;
        const float z = pageDepth(P, px + 0.5f, py + 0.5f);
        if (z <= 0.0f) continue;
        int i = n++;
        for (; i > 0 && deep[i - 1] < z; --i) page[i] = page[i - 1], deep[i] = deep[i - 1], what[i] = what[i - 1];
        page[i] = k;
        deep[i] = z;
        what[i] = c;
    }
    if (!n) return;

    // does anything stand before them? A few rays round the pixel, as far as a trembling wall may lean into it, against everything as it
    // lies; only where one is stopped is it asked exactly, for every tap, what the eye sees there
    const float pixel = params.pixelAngle * deep[0], reach = 1.0f + (params.nBend > 0 ? 1.0f : 0.0f) / (MT_WORD_R * fmaxf(pixel, 1e-4f));
    const auto look = [&](int k, float wide, float& len) {
        const float x = (px + 0.5f + params.wordTaps[k].x * wide) / float(params.width) * 2.0f - 1.0f, y = 1.0f - (py + 0.5f + params.wordTaps[k].y * wide) / float(params.height) * 2.0f;
        const float3 d = params.W + params.U * x + params.V * y;
        len = length(d);
        return d * (1.0f / len);
    };
    // (the distance to a page along a tap's ray, less what may stand before it unseen)
    const auto reaches = [&](int i, float3 d) {
        const MPage& P = params.page[page[i]];
        const float3 m = pageNormal(P);
        const float dn = dot(m, d), t = fabsf(dn) > 1e-9f ? dot(pageOrigin(P) - params.eye, m) / dn : -1.0f;
        return t > 0.0f ? t - P.slack - 3e-6f * t : 0.0f;
    };
    bool clear = true;
    for (int k = 0; k < MT_WORD_FEW && clear; ++k) {
        float len;
        const float3 d = look(k, reach, len);
        float most = 0.0f;
        for (int i = 0; i < n; ++i) most = fmaxf(most, reaches(i, d));
        int face;
        clear = !blockedIn(params.eye, d, 1.0f, fmaxf(most, 1.0f), 0xFFu) && roomHit(params.eye, d, face) >= most;
    }
    float shown[MT_WORD_DEEP], all = 0.0f;
    for (int i = 0; i < n; ++i) shown[i] = clear ? 1.0f : 0.0f;
    for (int k = 0, last = clear ? 0 : MT_WORD_FEW; k < last; ++k) {
        float len;
        const float3 d = look(k, 1.0f, len);
        float t[MT_WORD_DEEP], most = 0.0f;
        for (int i = 0; i < n; ++i) t[i] = reaches(i, d), most = fmaxf(most, t[i]);
        float3 from = params.eye, along = d, now, was;
        const Hit h = seeSwayed(from, along, 1.0f, fmaxf(most, 1.0f), now, was);
        int face;
        const float stop = fminf(h.hit ? farOf(h) : 1e30f, roomHit(params.eye, d, face)), w = params.wordTaps[k].z;
        for (int i = 0; i < n; ++i)
            if (t[i] > 0.0f && stop >= t[i]) shown[i] += w;
        all += w;
        if (k == MT_WORD_FEW - 1)
            for (int i = 0; i < n; ++i)
                if (shown[i] > 1e-6f && shown[i] < all * 0.9999f) last = MT_WORD_TAPS;
    }
    const float4 h = params.hdr[at];
    float3 c = make_float3(h.x, h.y, h.z);
    for (int i = 0; i < n; ++i) {
        const float v = clear ? 1.0f : shown[i] / fmaxf(all, 1e-6f);
        if (v <= 0.0f) continue;
        // (the car's lines that run nearer than the word stay before it)
        const float3 W = make_float3(what[i].x, what[i].y, what[i].z) * (1.0f / what[i].w) + (params.nSegs > 0 ? carLight(make_float2(px + 0.5f, py + 0.5f), deep[i]) : make_float3(0, 0, 0));
        const float3 S = v < 0.999f ? behind(params.page[page[i]], px, py, c) : c;
        c += (mixSeen(S, W, fminf(what[i].w, 1.0f), px, py) - S) * v;
    }
    params.wordHdr[at] = make_float4(fmaxf(c.x, 0.0f), fmaxf(c.y, 0.0f), fmaxf(c.z, 0.0f), h.w);
}
