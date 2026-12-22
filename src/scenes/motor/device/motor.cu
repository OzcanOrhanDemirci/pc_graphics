// Scene 14 "Motor": the OptiX programs (compiled at run time by NVRTC; F5 compiles them again).
//   __raygen__render   a pixel: its one ray at this frame's place in it, the surface it meets with the marks of the
//                      process that made it, and `spp` light paths from there; the guides DLSS Ray Reconstruction reads
//   __raygen__room     the studio's own light: the irradiance of its six faces, once at load
//   __raygen__final    exposure, glare, AgX, sRGB, a fixed dither
//   (and for a film that brings words two more, device/motor_words.h)
// Lengths are millimetres. There is no any-hit and no closest-hit program: traversal only, everything is shaded here.
#include <optix.h>

#include "scenes/motor/motor_shared.h"
#include "shared/display.h"

extern "C" {
__constant__ MotorParams params;
}

#define DEV static __forceinline__ __device__

// ------------------------------------------------------------------------------------------------ numbers
DEV unsigned int hash32(unsigned int x) {
    x ^= x >> 16;
    x *= 0x7feb352du;
    x ^= x >> 15;
    x *= 0x846ca68bu;
    x ^= x >> 16;
    return x;
}
DEV unsigned int hash2(unsigned int a, unsigned int b) { return hash32(a * 0x9E3779B9u ^ hash32(b)); }
DEV float unit(unsigned int h) { return float(h >> 8) * (1.0f / 16777216.0f); }
DEV float rnd1(int i, unsigned int seed) { return unit(hash2(unsigned(i), seed)); }
DEV float fracf(float x) { return x - floorf(x); }

// a pixel's numbers: pairs of a Sobol sequence, Owen-scrambled (Burley 2020), each pair shuffled by itself: every 4, 16,
// 64 samples of a pixel cover each pair's square evenly, across the frames as within one, and no two pixels alike
struct Rng {
    unsigned int pix, idx, dim;
};
DEV unsigned int owen(unsigned int x, unsigned int seed) {   // x with its bits already reversed; the result reversed too
    x += seed;
    x ^= x * 0x6c50b47cu;
    x ^= x * 0xb82f1e52u;
    x ^= x * 0xc7afe638u;
    x ^= x * 0x8d22f6e6u;
    return x;
}
DEV float2 next2(Rng& r) {
    const unsigned int h = hash2(r.pix, r.dim * 0x51ED270Bu + 7u);
    ++r.dim;
    unsigned int i = __brev(owen(__brev(r.idx), h));
    const unsigned int x = i;                                 // van der Corput: the index's bits reversed, twice cancels
    unsigned int y = 0u;
    for (unsigned int v = 1u << 31; i; i >>= 1, v ^= v >> 1)
        if (i & 1u) y ^= v;
    const unsigned int a = __brev(owen(x, hash32(h ^ 0x9E3779B9u))), b = __brev(owen(__brev(y), hash32(h ^ 0x7F4A7C15u)));
    return make_float2(float(a >> 8) * (1.0f / 16777216.0f), float(b >> 8) * (1.0f / 16777216.0f));
}

DEV float3 xfPoint(const float m[12], float3 p) {
    return make_float3(m[0] * p.x + m[1] * p.y + m[2] * p.z + m[3], m[4] * p.x + m[5] * p.y + m[6] * p.z + m[7], m[8] * p.x + m[9] * p.y + m[10] * p.z + m[11]);
}
DEV float3 xfVector(const float m[12], float3 v) {
    return make_float3(m[0] * v.x + m[1] * v.y + m[2] * v.z, m[4] * v.x + m[5] * v.y + m[6] * v.z, m[8] * v.x + m[9] * v.y + m[10] * v.z);
}
// the transform is rigid: its inverse turns by the transpose
DEV float3 xfVectorT(const float m[12], float3 v) {
    return make_float3(m[0] * v.x + m[4] * v.y + m[8] * v.z, m[1] * v.x + m[5] * v.y + m[9] * v.z, m[2] * v.x + m[6] * v.y + m[10] * v.z);
}
DEV float3 octDecode(unsigned int e) {
    const float x = float(short(e & 0xFFFFu)) * (1.0f / 32767.0f), y = float(short(e >> 16)) * (1.0f / 32767.0f);
    float3 n = make_float3(x, y, 1.0f - fabsf(x) - fabsf(y));
    const float t = fmaxf(-n.z, 0.0f);
    n.x += n.x >= 0.0f ? -t : t;
    n.y += n.y >= 0.0f ? -t : t;
    return normalize(n);
}
DEV float lum(float3 c) { return luminance709(c); }
DEV float3 safeNormalize(float3 v, float3 other) {
    const float l = dot(v, v);
    return l > 1e-20f ? v * rsqrtf(l) : other;
}

// ------------------------------------------------------------------------------------------------ rays
struct Hit {
    bool hit;
    float capT;               // > 0: the ray entered through the section there; what it then meets from inside is cut open
    int face;                 // the section's plane it entered by
    float t;
    unsigned int inst, prim;
    float2 b;
};
DEV Hit trace(float3 o, float3 d, float tmin, float tmax, unsigned int mask, unsigned int cull = OPTIX_RAY_FLAG_NONE) {
    optixTraverse(params.handle, o, d, tmin, tmax, 0.0f, OptixVisibilityMask(mask), OPTIX_RAY_FLAG_DISABLE_ANYHIT | cull, 0, 1, 0);
    Hit h;
    h.capT = 0.0f;
    h.face = 0;
    h.hit = optixHitObjectIsHit();
    h.t = tmax;
    if (!h.hit) return h;
    h.t = optixHitObjectGetRayTmax();
    h.inst = optixHitObjectGetInstanceId();
    h.prim = optixHitObjectGetPrimitiveIndex();
    h.b = optixHitObjectGetTriangleBarycentrics();
    return h;
}
// the stretch [a, b] of a ray where the section has taken the parts away; face: the plane it leaves that room by
DEV bool goneSpan(float3 o, float3 d, float& a, float& b, int& face) {
    a = -1e30f;
    b = 1e30f;
    face = 0;
    for (int k = 0; k < params.nCut; ++k) {
        const float dn = dot(d, params.cutN[k]), s = params.cutD[k] - dot(o, params.cutN[k]);
        if (fabsf(dn) < 1e-9f) {
            if (s >= 0.0f) return false;
            continue;
        }
        const float t = s / dn;
        if (dn > 0.0f) a = fmaxf(a, t);
        else if (t < b) {
            b = t;
            face = k;
        }
    }
    return a < b;
}
// What a ray meets: the motor's parts (where the section, when there is one, has left them) and the hall's own things.
// The section cuts a ray into stretches, each a question to the tracer. Every ray is asked every question, an empty one
// (kNone long, of nothing) where it has none to ask: rays go through the card in groups, and a group in which some skip a
// call falls apart and stays apart in all that follows. Asked so, the section costs half of what it did when each ray
// asked only its own (measured: 24.8 ms to 11.5 with the quarter open, the picture the same)
constexpr float kNone = 1e-6f;
// parts, hall: the bits of the instances' masks asked for. What the section cuts is 1 (the housing's side, the rotor) or 4 (what
// sits in the housing's bore), what it leaves whole 2
DEV Hit see(float3 o, float3 d, float tmin, float tmax, unsigned int parts = 5u, unsigned int hall = 2u) {
    if (!params.cut) return trace(o, d, tmin, tmax, parts | hall);
    float a = 0.0f, b = 0.0f;
    int face = 0;
    const bool gone = goneSpan(o, d, a, b, face) && b > tmin && a < tmax;
    // from the kept side: motor and hall together as far as the section
    const bool first = !gone || a > tmin;
    Hit h = trace(o, d, first ? tmin : 0.0f, !first ? kNone : gone ? a : tmax, !first ? 0u : parts | hall);
    // in the room it has made only what is not cut, and past it the parts again
    const bool on = gone && !h.hit;
    const Hit w = trace(o, d, on ? fmaxf(a, tmin) : 0.0f, on ? tmax : kNone, on ? hall : 0u);
    if (on) h = w;
    // inside a part where the ray comes in? Then the next face seen from behind comes before the next seen from the
    // front. Parts pressed together share a face, met in either order: a fit's breadth is given
    const float end = h.hit ? fminf(tmax, h.t) : tmax;
    const bool past = on && b < end;
    const Hit front = trace(o, d, past ? b : 0.0f, past ? end : kNone, past ? parts : 0u, OPTIX_RAY_FLAG_CULL_BACK_FACING_TRIANGLES);
    Hit back = trace(o, d, past ? b : 0.0f, past ? end : kNone, past ? parts : 0u, OPTIX_RAY_FLAG_CULL_FRONT_FACING_TRIANGLES);
    bool in = back.hit && (!front.hit || back.t <= front.t + 0.03f);
    if (back.hit && !in && back.inst != front.inst) {
        // the part left first is not the one met first: either it is entered on the way there, or the ray set out inside it
        // and only ran into what is pressed or screwed into its far side, at a glancing angle far ahead of its own wall
        in = true;
        float t = front.t;
        for (int k = 0; k < 6; ++k) {
            const Hit f = trace(o, d, t + 0.0005f, back.t, parts, OPTIX_RAY_FLAG_CULL_BACK_FACING_TRIANGLES);
            if (!f.hit) break;
            if (f.inst == back.inst) {
                in = false;
                break;
            }
            t = f.t;
        }
    }
    if (in) {
        back.capT = b;
        back.face = face;
        h = back;
    } else if (front.hit) h = front;
    return h;
}
// ------------------------------------------------------------------------------------------------ the trembling
// how far the stator's side is moved at a point of the assembled motor: radially and along the turn (micrometres, true)
DEV float2 tremble(float3 p, const float* q, bool outer) {
    const float r = sqrtf(p.x * p.x + p.y * p.y);
    outer = outer || r > 120.1f;                // (the sleeve's flange lies between the housing's face and the shield and goes with them)
    float a = atan2f(p.y, p.x) * (180.0f / M_PIf);
    if (a < 0.0f) a += 360.0f;
    const int c = min(int(a / 15.0f), MT_CELLS - 1);
    const float x = (a / 15.0f - c) * 63.0f + 0.5f, y = 0.5f + (outer ? params.bendIn + fmaxf(r - params.bendJ, 0.0f) * params.bendOs : fminf((r - params.bendR0) * params.bendRs, params.bendIn - 1.0f));
    float2 d = make_float2(0.0f, 0.0f);
    for (int m = 0; m < params.nBend; ++m) {
        const float2 v = tex2DLayered<float2>(params.bendTex, x, y, m);
        const float w = q[c * MT_MODES + m];
        d.x += v.x * w;
        d.y += v.y * w;
    }
    // held by the end shields, and nothing of it left near the axis
    // (nor of the feet, bolted down)
    const float z = fabsf(p.z), k = (1.0f - 0.92f * smoothstepf(params.bendZ0, params.bendZ1, z)) * smoothstepf(36.0f, 74.0f, r) * smoothstepf(-149.0f, -112.0f, p.y);
    return make_float2(d.x * k, d.y * k);
}
// the same as a displacement seen (mm), for a frame `to` that carries the motor's into the world
DEV float3 swayed(float3 p, const float to[12], const float* q, float scale, bool outer) {
    const float2 d = tremble(p, q, outer);
    const float r = fmaxf(sqrtf(p.x * p.x + p.y * p.y), 1e-3f);
    const float3 e = make_float3(p.x / r, p.y / r, 0.0f);
    return xfVector(to, make_float3(e.x * d.x - e.y * d.y, e.y * d.x + e.x * d.y, 0.0f)) * scale;
}
DEV bool swayOf(const Hit& h, float3 o, float3 d, float3& now, float3& was) {
    if (!h.hit) return false;
    const MInst& I = params.insts[h.inst];
    if (!(I.flags & MI_BENDS)) return false;
    const float3 x = o + d * (h.capT > 0.0f ? h.capT : h.t);
    const float3 q = xfVectorT(I.now, make_float3(x.x - I.now[3], x.y - I.now[7], x.z - I.now[11])), p = xfPoint(I.field, q);
    float to[12];   // the motor's frame to the world, for this copy: now after the field's own way back
    for (int i = 0; i < 3; ++i)
        for (int j = 0; j < 3; ++j) to[i * 4 + j] = I.now[i * 4] * I.field[j * 4] + I.now[i * 4 + 1] * I.field[j * 4 + 1] + I.now[i * 4 + 2] * I.field[j * 4 + 2];
    to[3] = to[7] = to[11] = 0.0f;
    now = swayed(p, to, params.bend, params.bendScale, (I.flags & MI_OUTER) != 0u);
    was = swayed(p, to, params.bendLast, params.bendScaleLast, (I.flags & MI_OUTER) != 0u);
    return true;
}
// a body the eye's ray passes at rest: does it sway into it? Asked at the section, or where the ray comes nearest to its
// axis. The displacement there, for the next body from k on; false: no more to ask
DEV bool nearMiss(int& k, float3 eye, float3 d, float tmin, float3& shift) {
    for (; k < params.nBodies; ++k) {
        const MBody& B = params.bodies[k];
        const float3 e = xfVectorT(B.to, make_float3(eye.x - B.to[3], eye.y - B.to[7], eye.z - B.to[11])), v = xfVectorT(B.to, d);
        float t = -1.0f;
        float ga, gb;
        int face;
        if (params.cut && goneSpan(eye, d, ga, gb, face) && gb < 1e5f) t = gb;
        float3 p = e + v * t;
        float r = sqrtf(p.x * p.x + p.y * p.y);
        if (t < tmin || r < 73.6f || r > B.r1 || p.z < B.z0 || p.z > B.z1) {
            const float vv = v.x * v.x + v.y * v.y;
            if (vv < 1e-6f) continue;
            t = -(e.x * v.x + e.y * v.y) / vv;
            p = e + v * t;
            r = sqrtf(p.x * p.x + p.y * p.y);
            if (t < tmin || r < B.r0 || r > B.r1 || p.z < B.z0 || p.z > B.z1) continue;
        }
        shift = swayed(p, B.to, params.bend, params.bendScale, B.outer != 0);
        ++k;
        return true;
    }
    return false;
}
// the hold before and after (view 5): a direction turned about the motor's axis, forwards as the motor turns, and how far off
// a hit stands (what the section opens stands at the cut)
DEV float3 turned(float3 v, float a) {
    const float c = cosf(a), s = sinf(a);
    return make_float3(v.x, c * v.y - s * v.z, s * v.y + c * v.z);
}
DEV float farOf(const Hit& h) { return h.capT > 0.0f ? h.capT : h.t; }

// the first thing the eye's ray meets, everything on the stator's side seen where the trembling has moved it: the ray
// is moved back by the displacement of what it meets until both agree. o and d come back as the ray's then, now and
// was as how far the point stands off its place in this frame and in the last. (One call of the tracer, in a loop: each
// more would be the whole of it once more in the program)
DEV Hit seeSwayed(float3& o, float3& d, float tmin, float tmax, float3& now, float3& was) {
    const float3 eye = o, look = d;
    now = was = make_float3(0, 0, 0);
    const bool sways = params.nBend > 0 && params.bendScale > 0.0f;
    float3 shift = make_float3(0, 0, 0);
    int body = 0, settled = -1;                 // settled: how often the ray has been moved by what it met, -1: not yet
    Hit rest;
    float3 from = eye;
    float end = tmax;
    unsigned int parts = params.hold ? 1u : 5u, hall = 2u;
    int half = 0;
    for (int i = 0;; ++i) {
        const Hit h = see(params.hold ? from : eye - shift, d, tmin, end, parts, hall);
        if (i == 0) rest = h;
        if (params.hold) {
            // twice: as it comes, against all that stands; turned back by its half's angle, against what turns in the bore
            if (i == 0) {
                const float t = (params.cutD[0] - dot(eye, params.cutN[0])) / dot(look, params.cutN[0]);
                half = eye.z + look.z * t > params.axisAt.z ? 0 : 1;
                from = params.axisAt + turned(eye - params.axisAt, -params.holdNow[half]);
                d = turned(look, -params.holdNow[half]);
                parts = 4u;
                hall = 0u;
                if (rest.hit) end = farOf(rest);
                continue;
            }
            if (!h.hit || (rest.hit && farOf(rest) <= farOf(h))) {
                d = look;
                return rest;
            }
            const float3 p = from + d * farOf(h) - params.axisAt;
            now = turned(p, params.holdNow[half]) - p;
            was = turned(p, params.holdWas[half]) - p;
            o = from;
            return h;
        }
        if (!sways || i > 10) return h;
        float3 a, b;
        if (swayOf(h, eye - shift, d, a, b)) {
            if (settled >= 0) {
                o = eye - shift;
                now = shift;                    // (the point stands exactly under the pixel ..
                was = b + (shift - a);          // .. and what is left of the difference moved then as it does now)
            }
            if (++settled == 2) return h;
            shift = a;
        } else {
            if (settled >= 0) {                 // it has swayed out of the ray: what stands behind it
                o = eye - shift;
                now = was = make_float3(0, 0, 0);
                return h;
            }
            if (!nearMiss(body, eye, d, tmin, shift)) return rest;
        }
    }
}

// a path's next ray, the threads then sorted by what it met: gone to the studio, or on another part
DEV Hit traceSorted(float3 o, float3 d) {
    if (params.cut) {
        const Hit k = see(o, d, 0.0f, 1e5f);
        if (params.sorting) optixReorder(k.hit ? 1u : 0u, 1);
        return k;
    }
    optixTraverse(params.handle, o, d, 0.0f, 1e5f, 0.0f, OptixVisibilityMask(0xFFu), OPTIX_RAY_FLAG_DISABLE_ANYHIT, 0, 1, 0);
    if (params.sorting) optixReorder(optixHitObjectIsHit() ? 1u : 0u, 1);
    Hit h;
    h.capT = 0.0f;
    h.face = 0;
    h.hit = optixHitObjectIsHit();
    h.t = 1e5f;
    if (!h.hit) return h;
    h.t = optixHitObjectGetRayTmax();
    h.inst = optixHitObjectGetInstanceId();
    h.prim = optixHitObjectGetPrimitiveIndex();
    h.b = optixHitObjectGetTriangleBarycentrics();
    return h;
}
DEV bool blockedIn(float3 o, float3 d, float tmin, float tmax, unsigned int mask) {
    optixTraverse(params.handle, o, d, tmin, tmax, 0.0f, OptixVisibilityMask(mask), OPTIX_RAY_FLAG_DISABLE_ANYHIT | OPTIX_RAY_FLAG_TERMINATE_ON_FIRST_HIT, 0, 1, 0);
    return optixHitObjectIsHit();
}
DEV bool blocked(float3 o, float3 d, float tmax, unsigned int mask) {
    if (!params.cut || mask != 0xFFu) return blockedIn(o, d, 0.0f, tmax, mask);
    // (as in see: the same questions for all)
    float a = 0.0f, b = 0.0f;
    int face;
    const bool gone = goneSpan(o, d, a, b, face) && b > 0.0f && a < tmax;
    bool hit = blockedIn(o, d, 0.0f, tmax, gone ? 2u : mask);
    const bool before = gone && !hit && a > 0.0f;
    hit |= blockedIn(o, d, 0.0f, before ? a : kNone, before ? 5u : 0u);
    const bool past = gone && !hit && b < tmax;
    hit |= blockedIn(o, d, past ? b : 0.0f, past ? tmax : kNone, past ? 5u : 0u);
    return hit;
}
DEV float3 lift(float3 p, float3 ng) {
    const float a = fmaxf(fabsf(p.x), fmaxf(fabsf(p.y), fabsf(p.z)));
    return p + ng * fmaxf(0.0015f, a * 6e-7f);
}

// ------------------------------------------------------------------------------------------------ the studio
// the box from inside: how far to its wall, which face (0 x-, 1 x+, 2 y-, 3 y+, 4 z-, 5 z+)
DEV float roomHit(float3 o, float3 d, int& face) {
    const float tx = d.x > 0 ? (params.roomHi.x - o.x) / d.x : d.x < 0 ? (params.roomLo.x - o.x) / d.x : 1e16f;
    const float ty = d.y > 0 ? (params.roomHi.y - o.y) / d.y : d.y < 0 ? (params.roomLo.y - o.y) / d.y : 1e16f;
    const float tz = d.z > 0 ? (params.roomHi.z - o.z) / d.z : d.z < 0 ? (params.roomLo.z - o.z) / d.z : 1e16f;
    if (tx <= ty && tx <= tz) {
        face = d.x > 0 ? 1 : 0;
        return tx;
    }
    if (ty <= tz) {
        face = d.y > 0 ? 3 : 2;
        return ty;
    }
    face = d.z > 0 ? 5 : 4;
    return tz;
}
DEV float3 roomNormal(int face) {
    const float s = (face & 1) ? -1.0f : 1.0f;
    return face < 2 ? make_float3(s, 0, 0) : face < 4 ? make_float3(0, s, 0) : make_float3(0, 0, s);
}
DEV float2 roomUv(int face, float3 p) {
    const float3 q = make_float3((p.x - params.roomLo.x) / (params.roomHi.x - params.roomLo.x), (p.y - params.roomLo.y) / (params.roomHi.y - params.roomLo.y),
                                 (p.z - params.roomLo.z) / (params.roomHi.z - params.roomLo.z));
    return face < 2 ? make_float2(q.z, q.y) : face < 4 ? make_float2(q.x, q.z) : make_float2(q.x, q.y);
}
DEV float3 roomPoint(int face, float2 uv) {
    float3 q;
    if (face < 2) q = make_float3(face == 1 ? 1.0f : 0.0f, uv.y, uv.x);
    else if (face < 4) q = make_float3(uv.x, face == 3 ? 1.0f : 0.0f, uv.y);
    else q = make_float3(uv.x, uv.y, face == 5 ? 1.0f : 0.0f);
    return params.roomLo + q * (params.roomHi - params.roomLo);
}
DEV float3 roomIrradiance(int face, float2 uv) {
    const float x = clampf(uv.x * MT_ROOM_N - 0.5f, 0.0f, MT_ROOM_N - 1.001f), y = clampf(uv.y * MT_ROOM_N - 0.5f, 0.0f, MT_ROOM_N - 1.001f);
    const int i = int(x), j = int(y);
    const float a = x - i, b = y - j;
    const float4* E = params.roomE + face * MT_ROOM_N * MT_ROOM_N;
    const float4 e = (E[j * MT_ROOM_N + i] * (1 - a) + E[j * MT_ROOM_N + i + 1] * a) * (1 - b) +
                     (E[(j + 1) * MT_ROOM_N + i] * (1 - a) + E[(j + 1) * MT_ROOM_N + i + 1] * a) * b;
    return make_float3(e.x, e.y, e.z);
}
DEV float3 roomRadiance(int face, float3 p) { return params.roomAlbedo[face] * roomIrradiance(face, roomUv(face, p)) * (INV_PIf * params.roomGain); }

// the film's ground along a ray that meets no part, x, y its place on the picture
DEV float3 groundLight(float3 d, float x, float y) {
    const float a = atan2f(d.x, d.z) - params.groundAt, side = 0.72f + 0.17f * cosf(a) + 0.11f * cosf(2.0f * a);
    const float px = (x - params.groundMid.x) / params.groundReach.x, dy = y - params.groundMid.y, py = dy / (dy > 0.0f ? params.groundReach.y : params.groundReach.z);
    return (params.groundLo + (params.groundHi - params.groundLo) * (side * expf(-px * px - py * py))) * params.groundGain;
}

DEV float rim(float x, float soft) { return soft > 0.0f ? smoothstepf(0.0f, soft, 1.0f - fabsf(x)) : 1.0f; }
DEV float3 lightLe(const MLight& l, float a, float b) { return l.le * (rim(a, l.soft) * rim(b, l.soft)); }
// the light a ray meets first before tmax (-1: none)
DEV int lightHit(float3 o, float3 d, float& tmax, float3& le) {
    int best = -1;
    for (int i = 0; i < params.nLights; ++i) {
        const MLight& l = params.lights[i];
        const float dn = dot(d, l.n);
        if (dn >= -1e-6f) continue;
        const float t = dot(l.c - o, l.n) / dn;
        if (t <= 0.0f || t >= tmax) continue;
        const float3 q = o + d * t - l.c;
        const float a = dot(q, l.u) / dot(l.u, l.u), b = dot(q, l.v) / dot(l.v, l.v);
        if (fabsf(a) > 1.0f || fabsf(b) > 1.0f) continue;
        tmax = t;
        best = i;
        le = lightLe(l, a, b);
    }
    return best;
}
// how a surface point shares its light samples among the lights
DEV float lightWeight(const MLight& l, float3 p, float3 n) {
    const float3 q = l.c - p;
    const float r2 = dot(q, q);
    const float facing = -dot(q, l.n);
    if (facing <= 0.0f) return 0.0f;
    const float r = sqrtf(r2);
    return l.power * (facing / r) * fmaxf(dot(q, n) / r + 0.35f, 0.02f) / r2;
}
DEV float lightPdf(int i, float3 p, float3 n) {
    float sum = 0.0f, w = 0.0f;
    for (int k = 0; k < params.nLights; ++k) {
        const float x = lightWeight(params.lights[k], p, n);
        sum += x;
        if (k == i) w = x;
    }
    return sum > 0.0f ? w / sum : 0.0f;
}

// ------------------------------------------------------------------------------------------------ noise for skins
// value noise in space with its gradient (Quilez)
DEV float cell(int3 c, unsigned int seed) { return unit(hash32(unsigned(c.x) * 73856093u ^ unsigned(c.y) * 19349663u ^ unsigned(c.z) * 83492791u ^ seed)); }
DEV float4 noised(float3 x, unsigned int seed) {
    const float3 fl = make_float3(floorf(x.x), floorf(x.y), floorf(x.z));
    const int3 i = make_int3(int(fl.x), int(fl.y), int(fl.z));
    const float3 w = x - fl;
    const float3 u = make_float3(w.x * w.x * w.x * (w.x * (w.x * 6 - 15) + 10), w.y * w.y * w.y * (w.y * (w.y * 6 - 15) + 10), w.z * w.z * w.z * (w.z * (w.z * 6 - 15) + 10));
    const float3 du = make_float3(30 * w.x * w.x * (w.x * (w.x - 2) + 1), 30 * w.y * w.y * (w.y * (w.y - 2) + 1), 30 * w.z * w.z * (w.z * (w.z - 2) + 1));
    float v[8];
    for (int k = 0; k < 8; ++k) v[k] = cell(make_int3(i.x + (k & 1), i.y + ((k >> 1) & 1), i.z + (k >> 2)), seed);
    const float k0 = v[0], k1 = v[1] - v[0], k2 = v[2] - v[0], k3 = v[4] - v[0], k4 = v[0] - v[1] - v[2] + v[3], k5 = v[0] - v[2] - v[4] + v[6], k6 = v[0] - v[1] - v[4] + v[5],
                k7 = -v[0] + v[1] + v[2] - v[3] + v[4] - v[5] - v[6] + v[7];
    const float val = k0 + k1 * u.x + k2 * u.y + k3 * u.z + k4 * u.x * u.y + k5 * u.y * u.z + k6 * u.z * u.x + k7 * u.x * u.y * u.z;
    return make_float4((k1 + k4 * u.y + k6 * u.z + k7 * u.y * u.z) * du.x, (k2 + k5 * u.z + k4 * u.x + k7 * u.z * u.x) * du.y,
                       (k3 + k6 * u.x + k5 * u.y + k7 * u.x * u.y) * du.z, val * 2.0f - 1.0f) * 1.0f;
}
// smooth noise on a line and on a stretched lattice, -1 .. 1
DEV float line(float x, unsigned int seed) {
    const float f = floorf(x);
    const float t = x - f, u = t * t * (3 - 2 * t);
    return (rnd1(int(f), seed) * (1 - u) + rnd1(int(f) + 1, seed) * u) * 2 - 1;
}
DEV float streak(float x, float y, unsigned int seed) {
    const float fx = floorf(x);
    const float t = x - fx, u = t * t * (3 - 2 * t);
    float r[2];
    for (int k = 0; k < 2; ++k) {
        const unsigned int s = hash2(unsigned(int(fx) + k), seed);
        const float yy = y + unit(s) * 17.0f, fy = floorf(yy), v = yy - fy, w = v * v * (3 - 2 * v);
        r[k] = rnd1(int(fy), s) * (1 - w) + rnd1(int(fy) + 1, s) * w;
    }
    return (r[0] * (1 - u) + r[1] * u) * 2 - 1;
}

// ------------------------------------------------------------------------------------------------ the marks of a tool
// what a process leaves within a pixel's footprint: the mean slope across (s) and along (t) the lay, and the variance
// of the slopes finer than the footprint, which the gloss takes over
struct Marks {
    float ms, mt, vs, vt;
};

// a train of cusps, feed f apart, each an arc of radius r (the tool's nose): the surface a lathe or a face mill leaves.
// The mean of the slope and of its square over [s - w/2, s + w/2] are exact (their integrals are closed), so nothing
// aliases however far the eye is
DEV void cusps(Marks& m, float s, float f, float r, float w, unsigned int seed, float uneven) {
    w = fmaxf(w, 0.02f * f);
    const float P = f * f * f / (12.0f * r * r), h3 = f * f * f * 0.125f;
    float H[2], G[2];
    int id = 0;
    for (int k = 0; k < 2; ++k) {
        const float x = (s + (k ? 0.5f : -0.5f) * w) / f, i = floorf(x), c = (x - i - 0.5f) * f;
        H[k] = c * c / (2 * r);
        G[k] = i * P + (c * c * c + h3) / (3 * r * r);
    }
    id = int(floorf(s / f));
    float mean = (H[1] - H[0]) / w, sq = (G[1] - G[0]) / w;
    // no two revolutions alike: the tool vibrates, the metal tears
    // (one revolution's own marks only while the footprint is well inside it: past that they would alias)
    const float near = saturate(1.6f - 2.4f * w / f), top = f / (2 * r);
    mean = mean * (1.0f + uneven * near * (rnd1(id, seed) - 0.5f) * 1.2f) + uneven * near * top * 0.35f * (rnd1(id, seed + 1u) - 0.5f);
    // and slower waves over many of them
    const float slow = 9.0f * f;
    mean += uneven * top * 0.22f * line(s / slow, seed + 2u) * saturate(2.0f - w / slow);
    m.ms += mean;
    m.vs += fmaxf(sq - (H[1] - H[0]) * (H[1] - H[0]) / (w * w), 0.0f) + uneven * uneven * top * top * 0.02f * (1.0f - near);
}
// scratches of many widths along the lay (grinding, brushing, rolling): bands of noise, each kept while the footprint
// resolves it and handed to the gloss when it does not
DEV void scratches(Marks& m, float s, float t, float amp, float len, float ws, float wt, unsigned int seed) {
    float lam = 0.016f, a = amp;
    for (int k = 0; k < 4; ++k) {
        const float q = ws / lam;
        const float keep = q < 2.5f ? expf(-1.6f * q * q) : 0.0f;
        const float var = a * a * 0.22f;
        if (keep > 0.004f) m.ms += a * keep * streak(s / lam, t / (len * (0.8f + 0.9f * k)), seed + unsigned(k) * 101u);
        m.vs += var * (1.0f - keep * keep);
        lam *= 3.1f;
        a *= 0.52f;
    }
}

struct Surf {
    float3 p, ng, n, t, b;    // the point, its geometric and shading normals (towards the eye), the lay's frame
    float3 f0, f82, albedo, film;
    float ax, ay;             // the base gloss along t and b
    float coat, coatA;
    float3 glow;
};

// the skin of a casting, a moulding, a varnish: bumps in space, no seam and no texture coordinate. Returns the slopes'
// variance finer than the footprint
DEV float bumps(float3 q, float3& g, float lam, float amp, int octaves, float w, unsigned int seed, float gain) {
    float var = 0.0f;
    g = make_float3(0, 0, 0);
    for (int k = 0; k < octaves; ++k) {
        const float r = w / lam;
        const float keep = r < 2.2f ? expf(-1.4f * r * r) : 0.0f;
        if (keep > 0.004f) {
            const float4 v = noised(q * (1.0f / lam), seed + unsigned(k) * 977u);
            g += make_float3(v.x, v.y, v.z) * (amp * keep);
        }
        var += amp * amp * 0.17f * (1.0f - keep * keep);
        lam *= 0.47f;
        amp *= gain;
    }
    return var;
}

DEV void fromMaterial(Surf& s, const MMaterial& m) {
    s.f0 = m.f0;
    s.f82 = m.f82;
    s.albedo = m.albedo;
    s.film = m.film;
    s.coat = m.coat;
    s.coatA = m.coatRough;
    s.ax = s.ay = m.rough;
    s.glow = make_float3(0, 0, 0);
}

// the point in the part's own space, its normal there; w: the footprint's width (mm) before the slant, dv: the ray
DEV void machine(Surf& s, const MFace& f, float3 q, float3 nq, float3 dq, float2 uv, float w, bool detail) {
    // the lay: where the tool went (t), and the way across it on the surface (a)
    float3 rel = q - f.origin, across, along;
    float S = 0.0f, T = 0.0f;
    const bool turned = f.process == P_TURNED || f.process == P_BORED || f.process == P_DRILLED || f.process == P_ROLLED_THREAD ||
                        (f.process == P_GROUND && f.p[0] < 0.5f) || f.process == P_SHEET_STACK || f.process == P_CUT_EDGE;
    if (turned) {
        const float z = dot(rel, f.axis);
        const float3 rad = rel - f.axis * z;
        const float r = length(rad);
        along = safeNormalize(cross(f.axis, rad), f.xdir);
        along = safeNormalize(along - nq * dot(along, nq), f.xdir);
        across = cross(nq, along);
        const float3 e = rad * (1.0f / fmaxf(r, 1e-6f));
        const float ang = atan2f(dot(e, cross(f.axis, f.xdir)), dot(e, f.xdir));
        // the arc length along the profile, whatever its slope: axial on a cylinder, radial on a face
        const float ca = fabsf(dot(across, f.axis)), cr = fabsf(dot(across, e));
        S = ca >= cr ? z / fmaxf(ca, 0.5f) : r / fmaxf(cr, 0.5f);
        if (dot(across, ca >= cr ? f.axis : e) < 0.0f) across = -across, along = -along;
        T = ang * r;
        if (f.process == P_TURNED || f.process == P_BORED || f.process == P_DRILLED) S += f.p[0] * ang * (0.5f * INV_PIf);   // one feed a turn: a screw line
    } else {
        along = safeNormalize(f.xdir - nq * dot(f.xdir, nq), safeNormalize(cross(nq, make_float3(0.31f, 0.93f, 0.17f)), f.xdir));
        across = cross(nq, along);
        T = dot(rel, along);
        S = dot(rel, across);
    }
    // the footprint on the surface: stretched along the view's slant
    const float c = fmaxf(fabsf(dot(dq, nq)), 0.08f);
    const float3 slant = safeNormalize(dq - nq * dot(dq, nq), across);
    const float stretch = 1.0f / c;
    const float ka = dot(slant, across), kl = dot(slant, along);
    const float ws = w * sqrtf(1.0f + ka * ka * (stretch * stretch - 1.0f)), wt = w * sqrtf(1.0f + kl * kl * (stretch * stretch - 1.0f));
    const float wm = sqrtf(ws * wt);
    Marks m = {0, 0, 0, 0};
    float a2s = s.ax * s.ax, a2t = s.ay * s.ay;      // the base gloss's own spread, squared
    float3 g = make_float3(0, 0, 0);
    float iso = 0.0f;
    const unsigned int sd = f.seed;
    switch (f.process) {
    case P_TURNED:
    case P_BORED:
    case P_DRILLED: {
        cusps(m, S, fmaxf(f.p[0], 0.02f), fmaxf(f.p[1], 0.2f), ws, sd, 1.0f);
        scratches(m, S, T, 0.030f, 110.0f, ws, wt, sd + 11u);
        break;
    }
    case P_FACE_MILLED: {
        const float R = fmaxf(f.p[0], 2.0f), feed = fmaxf(f.p[1], 0.05f), step = f.p[2] > 0.1f ? f.p[2] : 1.6f * R, ra = fmaxf(f.p[3], 0.1f) * 1e-3f;
        const float r = feed * feed / (32.0f * ra);
        // the leading edge's arcs, and the fainter ones its trailing edge cuts back across them: the phase of each, and
        // the way across it on the plane
        float s1, s2, run;
        float3 d1, d2;
        unsigned int lane = 0u;
        const float Rp = f.p[4];
        if (Rp > 0.0f) {
            // the cutter's centre ran round a circle (a ring's end face milled in one turn)
            const float3 y = cross(f.axis, f.xdir);
            const float px = dot(rel, f.xdir), py = dot(rel, y), rr = fmaxf(sqrtf(px * px + py * py), 1.0f), th = atan2f(py, px);
            const float ca = clampf((rr * rr + Rp * Rp - R * R) / (2.0f * rr * Rp), -0.999f, 0.999f), al = acosf(ca);
            s1 = (th - al) * Rp;
            s2 = (th + al) * Rp;
            // each arc is a circle about its centre: across it is the way from that centre
            const float3 c1 = f.xdir * (Rp * cosf(th - al)) + y * (Rp * sinf(th - al)), c2 = f.xdir * (Rp * cosf(th + al)) + y * (Rp * sinf(th + al));
            const float3 in = f.xdir * px + y * py;
            d1 = safeNormalize(in - c1, along);
            d2 = safeNormalize(in - c2, across);
            run = rr * th;
        } else {
            const float ln = floorf(S / step + 0.5f), v = clampf((S - ln * step) / R, -0.985f, 0.985f), root = sqrtf(1.0f - v * v);
            lane = unsigned(int(ln));
            s1 = T - R * root + 0.37f * ln * feed;
            s2 = T + R * root + 0.61f * ln * feed;
            d1 = safeNormalize(along * 1.0f + across * (v / root), along);
            d2 = safeNormalize(along * 1.0f - across * (v / root), along);
            run = R * v;
        }
        Marks a = {0, 0, 0, 0}, b = {0, 0, 0, 0};
        const float k1 = fabsf(dot(slant, d1)), k2 = fabsf(dot(slant, d2));
        cusps(a, s1, feed, r, w * sqrtf(1.0f + k1 * k1 * (stretch * stretch - 1.0f)), sd + lane * 31u, 1.3f);
        cusps(b, s2, feed, 2.2f * r, w * sqrtf(1.0f + k2 * k2 * (stretch * stretch - 1.0f)), sd + lane * 37u + 5u, 1.3f);
        g = d1 * a.ms + d2 * b.ms;
        // the lay follows the arc
        along = safeNormalize(cross(nq, d1), along);
        across = d1;
        m.vs += a.vs + b.vs;
        m.vt += 0.15f * b.vs;
        scratches(m, s1, run, 0.022f, 40.0f, ws, wt, sd + 23u);
        break;
    }
    case P_GROUND: {
        const float ra = fmaxf(f.p[1], 0.05f);
        scratches(m, S, T, 0.05f + 0.07f * ra, 2.5f * fmaxf(f.p[2], 3.0f), ws, wt, sd);
        break;
    }
    case P_ROLLED_THREAD:
        scratches(m, S, T, 0.05f, 12.0f, ws, wt, sd);
        break;
    case P_SHEET_STACK:
    case P_CUT_EDGE: {
        // 500 punched edges: each a smooth sheared band and a torn one, a hair out of line with the next, the varnish
        // dark between them
        const float pitch = f.process == P_SHEET_STACK ? fmaxf(f.p[0], 0.05f) : 1e6f;
        const float z = dot(rel, f.axis), x = z / pitch, i = floorf(x), u = f.process == P_SHEET_STACK ? x - i : saturate(z / fmaxf(f.p[0], 0.05f));
        const float wz = ws / (f.process == P_SHEET_STACK ? pitch : fmaxf(f.p[0], 0.05f));
        const float near = saturate(1.6f - 1.6f * wz);
        const float r0 = rnd1(int(i), sd), r1 = rnd1(int(i), sd + 3u);
        const float half = 0.5f * fmaxf(wz, 1e-3f);
        auto cover = [&](float a, float b) { return saturate((fminf(u + half, b) - fmaxf(u - half, a)) / (2.0f * half)); };   // how much of the footprint lies in [a, b]
        const float gap = f.process == P_SHEET_STACK ? lerpf(0.07f, saturate(cover(-0.035f, 0.035f) + cover(0.965f, 1.035f)), near) : 0.0f;
        const float shear = 0.38f + 0.16f * r0, torn = lerpf(0.5f, cover(shear, 0.965f), near);
        // the sheet's own place: tilted a little by the punch, its corners rolled
        const float tilt = (r1 - 0.5f) * 0.10f + (u < 0.16f ? -(0.16f - u) * 1.6f : 0.0f) + (u > 0.93f ? (u - 0.93f) * 2.2f : 0.0f);
        const float sgn = dot(across, f.axis) < 0.0f ? -1.0f : 1.0f;
        m.ms += near * tilt * sgn;
        m.vs += lerpf(0.030f, 0.004f, near) + torn * 0.05f;
        m.vt += 0.004f + torn * 0.035f;
        // the torn band's grain and the shear marks through the thickness
        scratches(m, T, S, 0.0f, 1.0f, wt, ws, sd);
        const float grain = 0.05f * torn;
        if (detail && wm < 0.2f) {
            const float4 v = noised(make_float3(T, z * 0.6f, 3.1f * i) * (1.0f / 0.035f), sd);
            const float keep = expf(-2.0f * (wm / 0.035f) * (wm / 0.035f));
            m.mt += v.x * grain * keep;
            m.ms += v.y * grain * keep;
        }
        // what tells a stack from a turned bar at arm's length: sheets lie in drifts a few hundredths out of line, and the
        // die's worn spots draw streaks along the axis through every sheet they cut
        float drift = 0.0f, streaks = 0.0f;
        if (f.process == P_SHEET_STACK && detail) {
            const float lam[3] = {0.9f, 3.4f, 11.0f}, amp[3] = {0.030f, 0.022f, 0.012f};
            for (int k = 0; k < 3; ++k) {
                const float keep = expf(-1.5f * (ws / lam[k]) * (ws / lam[k]));
                const float v = line(z / lam[k], sd + 40u + unsigned(k));
                m.ms += amp[k] * keep * v * sgn;
                drift += keep * v * (k == 0 ? 0.045f : 0.06f);
                m.vs += amp[k] * amp[k] * 0.3f * (1.0f - keep * keep);
            }
            // (a rotor's rim shows them most: nothing else on its skin tells the eye that it turns)
            const float lt[3] = {0.35f, 1.3f, 5.0f}, at[3] = {0.010f, 0.008f, 0.005f}, rim[3] = {1.0f, 3.5f, 5.0f};
            for (int k = 0; k < 3; ++k) {
                const float keep = expf(-1.5f * (wt / lt[k]) * (wt / lt[k]));
                const float v = streak(T / lt[k], z / 90.0f, sd + 50u + unsigned(k)) * (f.p[3] > 0.5f ? rim[k] : 1.0f);
                m.mt += at[k] * keep * v;
                streaks += keep * v * 0.010f;
                m.vt += at[k] * at[k] * 0.22f * (1.0f - keep * keep);
            }
        }
        const float dark = (1.0f - 0.82f * gap - 0.16f * torn - 0.10f * near * (r0 - 0.5f)) * (1.0f + drift + streaks);
        s.f0 = s.f0 * dark;
        s.albedo = s.albedo * dark;
        break;
    }
    case P_SHEET_FACE: {
        scratches(m, S, T, 0.020f, 30.0f, ws, wt, sd);
        iso = bumps(q, g, 0.30f, 0.020f, detail ? 3 : 0, wm, sd, 0.9f);
        iso += 0.006f;
        // the varnish: a little uneven, as rollers leave it
        if (detail) {
            const float4 v = noised(q * (1.0f / 1.7f), sd + 5u), v2 = noised(make_float3(S * 0.9f, T * 0.02f, 0.0f), sd + 6u);
            s.f0 = s.f0 * (1.0f + 0.05f * v.w + 0.06f * v2.w);
        }
        break;
    }
    case P_CAST:
        iso = bumps(q, g, 1.9f, 0.022f, detail ? 6 : 0, wm, sd, 1.12f) + 0.005f;
        if (detail) {
            const float4 v = noised(make_float3(q.x * 0.05f, q.y * 0.05f, q.z * 0.014f), sd + 5u), v2 = noised(q * (1.0f / 0.9f), sd + 9u);
            const float k = 1.0f + 0.10f * v.w + 0.05f * v2.w;
            s.f0 = s.f0 * k;
        }
        break;
    case P_BLASTED: {
        const float d = fmaxf(f.p[0], 0.08f);
        iso = bumps(q, g, d * 1.5f, 0.085f, detail ? 4 : 0, wm, sd, 0.95f) + 0.007f;
        if (detail) {
            // the shot does not strike everywhere alike, and the metal's flow in the die shows through it
            const float4 v = noised(q * (1.0f / 11.0f), sd + 5u), v2 = noised(make_float3(q.x * 0.045f, q.y * 0.045f, q.z * 0.012f), sd + 7u);
            s.f0 = s.f0 * (1.0f + 0.07f * v.w + 0.09f * v2.w);
            iso *= 1.0f + 0.35f * v.w;
        }
        if (f.p[2] > 0.5f && f.material == M_COPPER) {
            // oxide grown by the weld's heat, thinner with the distance: from the cut plane a pale pinkish copper, a thin
            // gold line, blue and teal to nearly black, then brown-gold fading out (as photographed on such welds)
            const float4 v = noised(q * (1.0f / 0.9f), sd + 21u);
            const float x = uv.x + 0.30f * v.w;
            const float3 one = make_float3(1, 1, 1), pale = make_float3(0.97f, 1.06f, 1.12f), gold = make_float3(1.02f, 0.80f, 0.36f), blue = make_float3(0.26f, 0.40f, 0.62f),
                         teal = make_float3(0.20f, 0.36f, 0.38f), dark = make_float3(0.16f, 0.17f, 0.20f), brown = make_float3(0.72f, 0.60f, 0.42f);
            float3 c;
            if (x < 2.7f) c = pale;
            else if (x < 3.0f) c = lerp3(pale, gold, (x - 2.7f) / 0.3f);
            else if (x < 3.35f) c = lerp3(gold, blue, (x - 3.0f) / 0.35f);
            else if (x < 3.9f) c = lerp3(blue, teal, (x - 3.35f) / 0.55f);
            else if (x < 4.6f) c = lerp3(teal, dark, (x - 3.9f) / 0.7f);
            else if (x < 5.4f) c = lerp3(dark, brown, (x - 4.6f) / 0.8f);
            else c = lerp3(brown, one, saturate((x - 5.4f) / 1.6f));
            s.f0 = s.f0 * lerp3(one, c, 0.75f);
        }
        break;
    }
    case P_MOULDED:
        iso = bumps(q, g, fmaxf(f.p[0], 0.1f), 0.05f, detail ? 4 : 0, wm, sd, 0.95f) + 0.004f;
        break;
    case P_COATED:
        iso = bumps(q, g, fmaxf(f.p[0], 0.05f) * 2.0f, 0.055f, detail ? 4 : 0, wm, sd, 0.95f) + 0.008f;
        break;
    case P_PAPER: {
        iso = bumps(make_float3(S, T * 0.35f, dot(rel, nq)), g, 0.35f, 0.05f, detail ? 4 : 0, wm, sd, 0.9f);
        g = across * g.x + along * (0.35f * g.y);
        if (detail) {
            const float4 v = noised(make_float3(S * 4.0f, T * 1.1f, 0.0f), sd + 5u);
            s.albedo = s.albedo * (1.0f + 0.07f * v.w);
        }
        break;
    }
    case P_SINTERED:
        scratches(m, S, T, 0.12f, 7.0f, ws, wt, sd);
        iso = bumps(q, g, 0.25f, 0.05f, detail ? 3 : 0, wm, sd, 0.9f);
        break;
    case P_WIRE:
    case P_WELD: {
        // drawn copper under its film: the die's fine lines along the wire, the film itself smooth but not flat
        iso = bumps(q, g, 5.0f, 0.016f, detail ? 3 : 0, wm, sd, 0.7f);
        if (f.process == P_WELD) iso += bumps(q, g, 0.8f, 0.05f, detail ? 4 : 0, wm, sd, 0.8f);
        break;
    }
    case P_PLATED:
        iso = bumps(q, g, 1.2f, 0.012f, detail ? 4 : 0, wm, sd, 0.9f);
        break;
    default:
        break;
    }
    // the slopes tilt the normal; what is finer than the pixel widens the gloss
    float3 n2 = nq - across * m.ms - along * m.mt - (g - nq * dot(g, nq));
    n2 = safeNormalize(n2, nq);
    // never past the horizon the eye sees
    const float nv = -dot(n2, dq);
    if (nv < 0.02f) n2 = safeNormalize(n2 + dq * (nv - 0.02f), nq);
    s.n = n2;
    s.t = safeNormalize(along - n2 * dot(along, n2), across);
    s.b = cross(n2, s.t);
    s.ax = sqrtf(clampf(a2t + 2.0f * (m.vt + iso), 1e-5f, 0.9f));
    s.ay = sqrtf(clampf(a2s + 2.0f * (m.vs + iso), 1e-5f, 0.9f));
}

// ------------------------------------------------------------------------------------------------ what is computed
// dark to bright, evenly in lightness (Matt Zucker's fit of matplotlib's inferno, CC0), as light
DEV float3 heat(float t) {
    t = saturate(t);
    const float3 c0 = make_float3(0.0002189403691192265f, 0.001651004631001012f, -0.01948089843709184f), c1 = make_float3(0.1065134194856116f, 0.5639564367884091f, 3.932712388889277f),
                 c2 = make_float3(11.60249308247187f, -3.972853965665698f, -15.9423941062914f), c3 = make_float3(-41.70399613139459f, 17.43639888205313f, 44.35414519872813f),
                 c4 = make_float3(77.162935699427f, -33.40235894210092f, -81.80730925738993f), c5 = make_float3(-71.31942824499214f, 32.62606426397723f, 73.20951985803202f),
                 c6 = make_float3(25.13112622477341f, -12.24266895238567f, -23.07032500287172f);
    const float3 c = fmaxf3(c0 + (c1 + (c2 + (c3 + (c4 + (c5 + c6 * t) * t) * t) * t) * t) * t, make_float3(0, 0, 0));
    return make_float3(powf(c.x, 2.2f), powf(c.y, 2.2f), powf(c.z, 2.2f));
}
// a film's own colours for the field, between their places evenly as the eye takes it
DEV float3 fieldColour(float t) {
    const float x = saturate(t) * (MT_RAMP - 1);
    const int i = min(int(x), MT_RAMP - 2);
    const float3 a = params.fieldRamp[i], b = params.fieldRamp[i + 1];
    const auto mid = [&](float p, float q) { return powf(lerpf(powf(p, 0.4545f), powf(q, 0.4545f), x - i), 2.2f); };
    return make_float3(mid(a.x, b.x), mid(a.y, b.y), mid(a.z, b.z));
}
// the field at radius r (0 .. 1 of its raster) and angle phi at the rotor's place `deg`: (Bx, By, A). A motor that brakes is
// the mirror picture of one that drives (flip): the angle and the rotor's place change sign
DEV float3 fieldAt(cudaTextureObject_t t, float r, float phi, float deg, bool rotorFrame, int flip) {
    if (flip) phi = -phi, deg = -deg;
    const float turns = floorf(deg / 15.0f), x = (deg - 15.0f * turns) * 2.0f;   // half-degree steps
    const int i = min(int(x), 29);
    const float a = x - i;
    float3 v[2];
    for (int k = 0; k < 2; ++k) {
        int st = i + k;
        float n = turns;
        if (st == 30) st = 0, n += 1.0f;
        // after 15 degrees the whole picture is the first one turned by 15; in the rotor's own frame it is the same
        const float p = (rotorFrame ? phi : phi - 15.0f * n) / 45.0f, sector = floorf(p);
        const float4 q = tex3D<float4>(t, (p - sector) * 512.0f, r * 512.0f, st + 0.5f);
        const float sgn = (int(sector) & 1) ? -1.0f : 1.0f, ang = (sector * 45.0f + (rotorFrame ? 0.0f : 15.0f * n)) * (M_PIf / 180.0f), c = cosf(ang), z = sinf(ang);
        v[k] = make_float3(sgn * (q.x * c - q.y * z), sgn * (q.x * z + q.y * c), sgn * q.z);
    }
    const float3 b = lerp3(v[0], v[1], a);
    return flip ? make_float3(b.x, -b.y, -b.z) : b;
}
// how warm the metal is at a point (the assembled motor's frame), degrees C; < -1000: not known
DEV float warmth(const MInst& I, float3 p) {
    if (I.heat < 0 || I.heat >= params.nHeat || !params.heatTex) return -1e4f;
    const MHeat& h = params.heat[I.heat];
    return tex2DLayered<float>(params.heatTex, (sqrtf(p.x * p.x + p.y * p.y) - h.r0) * h.rs + 0.5f, (p.z - h.z0) * h.zs + 0.5f, I.heat);
}
// which way the current runs at a point of a conductor, against its phase's: up one leg of a hairpin and down the other, in
// through one tip of a weld and out through its neighbour
DEV float way(const MInst& I, float3 q) {
    if (I.flags & MI_LEGS) return atan2f(q.y, q.x) > 0.3926991f ? -I.sense : I.sense;
    if (I.flags & MI_TIPS) return q.x > 0.0f ? -I.sense : I.sense;
    return I.sense;
}
// the light of a current in its wire: bands that swing along it as the charge does, forth and back with the phase, and are
// brightest where they run fastest. Between them the metal shows what it is and how warm. mean 1; w the footprint (mm)
DEV float bands(const MInst& I, float3 q, int phase, float w) {
    if (params.bandLen <= 0.0f) return 1.0f;
    // the way along the wire: up a hairpin's first leg, over its crown and down the second
    float s = I.flags & MI_ROD ? q.z : I.role == 5 ? q.y + q.z : q.x + q.y + q.z;
    if (I.flags & MI_LEGS) {
        const float a = atan2f(q.y, q.x), r = sqrtf(q.x * q.x + q.y * q.y);
        s = (a > 0.3926991f ? 192.7f - q.z : q.z) + r * a;
    }
    const float x = fracf((s - I.sense * params.phaseWay[phase] * params.bandWay) / params.bandLen) - 0.5f, c = 0.5f + 0.5f * cosf(2.0f * M_PIf * x);
    return lerpf(c * c * (8.0f / 3.0f), 1.0f, smoothstepf(0.22f, 0.55f, w / params.bandLen));
}
// the motor at work: q0 the point where it lies in the part as assembled (a wire's twisted shape), w the footprint, facing how
// squarely the eye meets it. The temperature as a view of its own, or on the metal itself: cool light is current, warm light is heat
DEV void atWork(Surf& s, const MInst& I, float3 q0, bool copper, float w, float facing, int view, float& value, bool rubber, bool face = false) {
    // face: on the cut. rubber: a seal's lip is at its heat at once, by its own friction, and a red ring on a cold shield would take the eye
    // from the copper a film speaks of
    if (view == 3) {
        const float T = rubber && params.fieldOwn ? -1e4f : warmth(I, xfPoint(I.field, q0));   // (a film leaves its seals black: see `rubber`)
        if (T < -1000.0f) {
            s.f0 = s.f0 * 0.35f;
            s.albedo = s.albedo * 0.35f;
            return;
        }
        value = T;
        s.glow = heat(0.04f + 0.94f * (T - params.heatLo) / (params.heatHi - params.heatLo)) * 0.62f;
        // (every material alike beneath it, grey: the colour is the reading, copper must not tinge it)
        s.f0 = make_float3(0.11f, 0.11f, 0.11f);
        s.albedo = make_float3(0.03f, 0.03f, 0.03f);
        s.film = make_float3(1, 1, 1);
        return;
    }
    if (view == 4) {
        // the trembling: how far the point stands off its place along the radius, outwards warm, inwards cool
        const float3 p = xfPoint(I.field, q0);
        s.f0 = make_float3(0.13f, 0.13f, 0.13f);
        s.albedo = make_float3(0.035f, 0.035f, 0.035f);
        s.film = make_float3(1, 1, 1);
        if (!(I.flags & MI_BENDS) || !params.nBend) return;
        const float2 u = tremble(p, params.bend, (I.flags & MI_OUTER) != 0u);
        value = sqrtf(u.x * u.x + u.y * u.y);
        const float k = clampf(u.x / params.bendTop, -1.0f, 1.0f), a = fabsf(k);   // (in proportion: a housing that moves a twelfth of the teeth stays grey)
        s.glow = lerp3(make_float3(0.045f, 0.047f, 0.052f), k > 0.0f ? make_float3(1.0f, 0.36f, 0.05f) : make_float3(0.06f, 0.36f, 1.0f), a) * (I.role >= 4 ? 0.34f : 0.75f);
        // (the wires darker than the iron they lie in: without the teeth's outlines there is nothing to be seen moving)
        return;
    }
    if (view == 5) {
        // the hold: what can move stands light, what holds it and what turns inside dark, and over the joint runs a line of paint,
        // as a fitter draws one to see later whether anything has moved
        const float3 p = xfPoint(I.field, q0);
        const bool sits = (I.flags & MI_BENDS) && !(I.flags & MI_OUTER), turns = !(I.flags & MI_BENDS);
        const float dark = sits ? 0.92f : turns ? 0.15f : 0.26f;
        s.f0 = s.f0 * dark;
        s.albedo = s.albedo * dark;
        if (turns) return;
        const float r = sqrtf(p.x * p.x + p.y * p.y);
        if (r < 89.0f || r > 127.0f) return;
        for (int k = 0; k < 2; ++k) {
            const float c = cosf(params.holdMark[k]), g = fabsf(p.x);      // (the same on both sides of the upright)
            const float off = fabsf(g * c - p.y * sinf(params.holdMark[k])), ahead = g * sinf(params.holdMark[k]) + p.y * c;
            const float in = (1.0f - smoothstepf(1.9f - 0.5f * w, 1.9f + 0.5f * w, off)) * (ahead > 0.0f ? 1.0f : 0.0f);
            if (in <= 0.0f) continue;
            const float3 paint = make_float3(1.0f, 0.60f, 0.03f);
            s.f0 = lerp3(s.f0, make_float3(0.04f, 0.04f, 0.04f), in);
            s.film = lerp3(s.film, make_float3(1, 1, 1), in);
            s.albedo = lerp3(s.albedo, paint * 0.75f, in);
            s.glow += paint * (0.30f * in);
        }
        return;
    }
    const bool across = params.fieldOwn && params.cut == 1;   // a film's section across the axis: the field's picture has its conductors too
    if ((view != 0 && !(view == 1 && across && I.role >= 4)) || params.running <= 0.001f) return;
    const float T = warmth(I, xfPoint(I.field, q0));
    float3 warm = make_float3(0, 0, 0), tint = make_float3(1, 1, 1);
    if (T > -1000.0f) {
        const float k = saturate((T - params.warmLo) / (params.warmHi - params.warmLo)) * params.running;
        // red light growing in the metal, the way hot iron is known; the metal itself only darkens and keeps its grey: an amber light,
        // or a warm tint of what it reflects, made bronze or wood of the steel
        warm = lerp3(make_float3(0.60f, 0.022f, 0.004f), make_float3(1.0f, 0.135f, 0.016f), smoothstepf(0.10f, 0.85f, k)) * (0.60f * powf(k, 2.7f));
        const float dark = 1.0f - 0.55f * k;
        tint = make_float3(dark, dark, dark);
    }
    float3 cool = make_float3(0, 0, 0);
    float lit = 0.0f;
    if (I.role >= 4 && copper) {
        const float x = xfPoint(I.field, q0).x;
        const int phase = I.role == 4 ? I.phase : x < -11.0f ? 0 : x > 11.0f ? 2 : 1;
        const float c = params.phaseNow[phase], a = fmaxf(params.ampLevel, 1e-4f);
        const float i2 = lerpf(saturate(c * c), 0.5f, params.phaseSteady);
        // (where a wire is cut across nothing of its bands is seen but their coming and going: there it is blue while its current is strong
        // and copper while it is weak, with little between, for the two lights together make a violet that means neither)
        const float k = a * params.running * (across && face ? 1.7f * smoothstepf(0.16f, 0.88f, i2) : i2 * bands(I, q0, phase, w));
        cool = make_float3(0.035f, 0.30f, 1.0f) * (0.95f * k * (0.45f + 0.55f * facing));
        lit = fminf(1.0f, 1.3f * k);
        // (the polished ends mirror a grey hall: a little of the copper's own colour as light, or nobody would take them for copper)
        if (across && face) s.f0 = s.f0 * 0.45f, s.glow += make_float3(0.27f, 0.092f, 0.036f) * (1.0f - lit);
    }
    // the warmth stays, steady, between the current's bands: two colours beside each other, not mixed to white
    s.glow += warm * (1.0f - 0.92f * lit) * (0.55f + 0.45f * facing) + cool;
    s.f0 = s.f0 * lerp3(tint, make_float3(0.26f, 0.38f, 0.60f), lit);
    s.albedo = s.albedo * tint;
}
// the quantity at a point of the metal, laid over the surface as light of its own; w the footprint (mm)
DEV void analysis(Surf& s, const MInst& I, float3 q, float3 nq, float w, int place, int view, float& value) {   // place: 2 the cut face, 1 flush with it, 0 elsewhere
    value = -1.0f;
    if (!view || view > 2 || I.role == 0 || I.role == 5) return;
    // the solution is a sheet's own plane, the same all along its pack: a sheet's face and any cut through the steel carry
    // it, not the walls of slots and holes, which are air's. In a section across the axis it is the cut's alone (a magnet's
    // end lies on it): a sheet further down a hole would only smear it into the air
    const bool flat = fabsf(nq.z) >= 0.7f;
    if (I.role != 4 && place != 2 && (!flat || (params.cut == 1 && place == 0))) return;
    const float3 p = xfPoint(I.field, q);
    if (I.role == 4) {
        // a conductor: how much current it carries at this instant, warm one way, cold the other
        if (view != 1 || params.fieldOwn) return;   // (in a film's own look: atWork)
        const float i = params.phaseNow[I.phase] * params.phaseLevel * way(I, q), k = fabsf(i);   // warm: towards +z, the drive end
        // (the copper's own colour stands back: it is orange itself, and under the lamps it would pass for a current)
        s.glow = (i > 0.0f ? make_float3(1.0f, 0.27f, 0.03f) : make_float3(0.10f, 0.24f, 1.0f)) * (0.62f * powf(k, 1.15f));
        s.f0 = make_float3(0.20f, 0.19f, 0.185f);
        s.film = make_float3(1, 1, 1);
        return;
    }
    const float r = sqrtf(p.x * p.x + p.y * p.y), phi = atan2f(p.y, p.x) * (180.0f / M_PIf);
    float t;
    float3 lineC = make_float3(0, 0, 0);
    if (view == 1) {
        if (!params.fieldTex[0]) return;
        const bool rotor = I.role != 1;
        const float u = rotor ? (r - 24.0f) / 49.2f : (r - 74.0f) / 36.0f;
        // the pack this slice of the stator faces
        const float skew = rotor ? I.skew : params.packSkew[min(max(int((p.z + 70.0f) / 35.0f), 0), 3)];
        const float deg = (params.rotorAngle + skew) * (180.0f / M_PIf);
        float3 f = fieldAt(params.fieldTex[I.role - 1], saturate(u), phi, deg, rotor, params.fieldFlip);
        if (params.fieldMix > 0.0f && params.fieldWas[I.role - 1]) f = lerp3(f, fieldAt(params.fieldWas[I.role - 1], saturate(u), phi, deg, rotor, params.fieldFlipWas), params.fieldMix);
        if (params.fieldOwn) f = f * params.fieldGain;
        const float b = sqrtf(f.x * f.x + f.y * f.y);
        value = b;
        t = b / params.bTop;
        // the lines of flux: level lines of A, spaced by equal flux; |grad A| is |B| itself, so a line's width is known
        const float a = f.z / params.lineStep, d = fabsf(a - floorf(a) - 0.5f) * params.lineStep / fmaxf(b, 0.02f);
        const float half = fmaxf(0.10f, 0.55f * w);
        if (flat) lineC = make_float3(1.0f, 0.97f, 0.90f) * ((1.0f - smoothstepf(half, half + fmaxf(0.9f * w, 0.03f), d)) * saturate(0.16f / w) * saturate(6.0f * b));
    } else {
        if (!params.stressTex || I.role != 2) return;
        const float sector = floorf(phi / 45.0f);
        const float4 v = tex2D<float4>(params.stressTex, (phi / 45.0f - sector) * 512.0f, saturate((r - 24.0f) / 49.2f) * 512.0f);
        if (params.stressFitTex) {
            // the fit's stress at rest and the whole at 18,000 rpm: what the speed adds grows with its square, component
            // by component; the one number to hold against the yield is taken after
            const float4 f = tex2D<float4>(params.stressFitTex, (phi / 45.0f - sector) * 512.0f, saturate((r - 24.0f) / 49.2f) * 512.0f);
            const float x = f.x + (v.x - f.x) * params.stressScale, y = f.y + (v.y - f.y) * params.stressScale, z = f.z + (v.z - f.z) * params.stressScale;
            value = sqrtf(fmaxf(x * x - x * y + y * y + 3.0f * z * z, 0.0f));
        } else value = v.x;
        t = value / params.sTop;
    }
    if (view == 1 && params.fieldOwn) {
        const float m = params.fieldOver;
        s.glow = fieldColour(t) * m + lineC * 0.85f;
        s.f0 = s.f0 * lerpf(1.0f, 0.22f, m);
        s.albedo = s.albedo * lerpf(1.0f, 0.2f, m);
        return;
    }
    const float3 c = heat(0.04f + 0.94f * t);
    s.glow = c * 0.62f + lineC * 0.85f;
    s.f0 = s.f0 * 0.22f;
    s.albedo = s.albedo * 0.2f;
}

// what a point of the motor shows: with a scan, view2 beyond its plane and view before it (the hall keeps view)
DEV int viewAt(const MInst& I, float3 p) {
    return params.scanOn && !(I.flags & MI_STAGE) && dot(params.scanN, p) > params.scanD ? params.view2 : params.view;
}
// the scan's border: a thin line of light where its plane runs over the metal, about 0.6 mm wide and never thinner than one
// and a half pixels, and a faint warmth of a few millimetres beside it. w the footprint (mm)
DEV void scanBorder(Surf& s, const MInst& I, float3 p, float w) {
    if (!params.scanOn || params.scanLine <= 0.0f || (I.flags & MI_STAGE)) return;
    const float px = w / fmaxf(params.footScale, 1e-3f), x = fabsf(dot(params.scanN, p) - params.scanD);
    const float half = fmaxf(0.3f, 0.75f * px), soft = 0.5f * px;
    const float core = 1.0f - smoothstepf(half - soft, half + soft, x), near = 0.05f * expf(-x * 0.4f);
    if (core + near < 1e-4f) return;
    s.glow += make_float3(1.0f, 0.90f, 0.76f) * (params.scanLine * (2.2f * core + near));
}

DEV void surface(const Hit& h, float3 o, float3 d, float w, bool detail, Surf& s, float3& qo, float3& qoLast, float& value) {
    const MInst& I = params.insts[h.inst];
    const MPart& P = params.parts[I.part];
    const uint3 v = P.idx[h.prim];
    const float b1 = h.b.x, b2 = h.b.y, b0 = 1.0f - b1 - b2;
    float3 p0 = P.pos[v.x], p1 = P.pos[v.y], p2 = P.pos[v.z];
    float3 n0, n1, n2;
    if (P.keys > 1) {
        // a wire half untwisted: between two keys
        const float k = clampf(I.key, 0.0f, float(P.keys - 1)), kl = clampf(I.keyLast, 0.0f, float(P.keys - 1));
        const int i = min(int(k), P.keys - 2), il = min(int(kl), P.keys - 2);
        const float a = k - i, al = kl - il;
        const float3 *A = P.keyPos + size_t(i) * P.verts, *B = A + P.verts, *C = P.keyPos + size_t(il) * P.verts, *D = C + P.verts;
        const unsigned int *NA = P.keyNrm + size_t(i) * P.verts, *NB = NA + P.verts;
        const float3 l0 = lerp3(C[v.x], D[v.x], al), l1 = lerp3(C[v.y], D[v.y], al), l2 = lerp3(C[v.z], D[v.z], al);
        qoLast = l0 * b0 + l1 * b1 + l2 * b2;
        p0 = lerp3(A[v.x], B[v.x], a);
        p1 = lerp3(A[v.y], B[v.y], a);
        p2 = lerp3(A[v.z], B[v.z], a);
        n0 = lerp3(octDecode(NA[v.x]), octDecode(NB[v.x]), a);
        n1 = lerp3(octDecode(NA[v.y]), octDecode(NB[v.y]), a);
        n2 = lerp3(octDecode(NA[v.z]), octDecode(NB[v.z]), a);
        qo = p0 * b0 + p1 * b1 + p2 * b2;
    } else {
        n0 = octDecode(P.nrm[v.x]);
        n1 = octDecode(P.nrm[v.y]);
        n2 = octDecode(P.nrm[v.z]);
        qo = p0 * b0 + p1 * b1 + p2 * b2;
        qoLast = qo;
    }
    float3 ng = safeNormalize(cross(p1 - p0, p2 - p0), n0);
    float3 n = safeNormalize(n0 * b0 + n1 * b1 + n2 * b2, ng);
    const float3 dq = xfVectorT(I.now, d);
    if (h.capT > 0.0f) {
        // met from inside after coming in through the section: here the part is cut open. The face is the plane's own,
        // ground as a sample is; a sheet shows its varnished face, a wire its bare copper
        const float3 pw = o + d * h.capT, back = make_float3(pw.x - I.now[3], pw.y - I.now[7], pw.z - I.now[11]);
        qo = xfVectorT(I.now, back);
        qoLast = qo;
        const float3 nc = xfVectorT(I.now, params.cutN[h.face]);
        MFace f = P.faces[P.face[h.prim]];
        // under its coating: the cut goes through the metal, whichever face the ray left by
        if (f.material == M_COPPER_WIRE || f.material == M_TIN) f.material = M_COPPER;
        else if (f.material == M_BLACK_OXIDE || f.material == M_ZINC_FLAKE || f.material == M_PAINT_YELLOW) f.material = M_STEEL;
        const bool sheet = f.material == M_ESTEEL, metal = f.material <= M_STEEL_BEARING || f.material == M_COPPER || f.material == M_STAINLESS;
        f.process = sheet ? (fabsf(nc.z) > 0.9f ? P_SHEET_FACE : P_SHEET_STACK) : metal ? P_GROUND : P_PLAIN;
        f.origin = make_float3(0, 0, sheet ? -70.0f : 0.0f);
        f.axis = sheet && f.process == P_SHEET_STACK ? make_float3(0, 0, 1) : nc;
        f.xdir = fabsf(nc.z) > 0.9f ? make_float3(0.8f, 0.6f, 0) : make_float3(0, 0, 1);
        if (f.process == P_SHEET_STACK) f.p[0] = 0.28f;
        else f.p[0] = 1.0f, f.p[1] = 0.25f, f.p[2] = 9.0f;
        f.seed = 77u;
        fromMaterial(s, params.materials[f.material]);
        machine(s, f, qo, nc, dq, make_float2(0, 0), w, detail);
        analysis(s, I, qo, nc, w, 2, viewAt(I, pw), value);
        atWork(s, I, qo, f.material == M_COPPER, w, 1.0f, viewAt(I, pw), value, f.material == M_RUBBER_BLACK || f.material == M_RUBBER_GREEN, true);
        scanBorder(s, I, pw, w);
        s.p = pw;
        s.ng = params.cutN[h.face];
        s.n = xfVector(I.now, s.n);
        s.t = xfVector(I.now, s.t);
        s.b = xfVector(I.now, s.b);
        return;
    }
    if (dot(ng, dq) > 0.0f) {
        ng = -ng;
        n = -n;
    }
    if (dot(n, ng) < 0.0f) n = -n;
    const float2 uv = P.uv ? P.uv[v.x] * b0 + P.uv[v.y] * b1 + P.uv[v.z] * b2 : make_float2(0, 0);
    MFace f = P.faces[P.face[h.prim]];
    if (f.process == P_SHEET_STACK) f.p[3] = I.role == 2 ? 1.0f : 0.0f;
    if (I.flags & MI_BARREL) {
        // the paint left when the packs were set in line: one stroke along the finished rotor over its first pole, a dab at the
        // drive end over each of the others. It is what lets the eye follow the smooth barrel round
        const float3 a = xfPoint(I.field, qo);
        const float r = sqrtf(a.x * a.x + a.y * a.y), g = atan2f(a.y, a.x) + I.skew, pole = floorf(g / 0.7853982f + 0.5f);
        const float off = fabsf(g - pole * 0.7853982f) * r + 0.35f * sinf(a.z * 0.9f) * sinf(a.z * 0.31f + 1.0f);
        const bool first = fabsf(pole) < 0.5f;
        if (r > 72.6f && fabsf(n.z) < 0.5f && off < (first ? 1.7f : 1.3f) && (first || a.z > 57.0f)) f.material = M_PAINT_YELLOW, f.process = P_PLAIN;
    }
    fromMaterial(s, params.materials[f.material]);
    machine(s, f, qo, n, dq, uv, w, detail);
    s.p = xfPoint(I.now, qo);
    const int view = viewAt(I, s.p);
    analysis(s, I, qo, n, w, params.cutD[0] - dot(s.p, params.cutN[0]) < 1.0f ? 1 : 0, view, value);
    atWork(s, I, P.keys > 1 ? P.pos[v.x] * b0 + P.pos[v.y] * b1 + P.pos[v.z] * b2 : qo, f.material == M_COPPER || f.material == M_COPPER_WIRE || f.material == M_TIN, w,
           fabsf(dot(n, dq)) / fmaxf(length(dq), 1e-6f), view, value, f.material == M_RUBBER_BLACK || f.material == M_RUBBER_GREEN);
    scanBorder(s, I, s.p, w);
    s.ng = xfVector(I.now, ng);
    s.n = xfVector(I.now, s.n);
    s.t = xfVector(I.now, s.t);
    s.b = xfVector(I.now, s.b);
}

// the car's outline on the floor, seen from above: a distance to its lines (mm). Its driven front axle runs under the motor,
// along x; the car comes out of the hall (+z)
DEV float sdRound(float2 p, float2 h, float r) {
    const float2 q = make_float2(fabsf(p.x) - h.x + r, fabsf(p.y) - h.y + r);
    const float a = fmaxf(q.x, 0.0f), b = fmaxf(q.y, 0.0f);
    return sqrtf(a * a + b * b) + fminf(fmaxf(q.x, q.y), 0.0f) - r;
}
DEV float carLines(float x, float z, float w) {
    // the body narrows towards its nose and tail
    const float cz = z + 1470.0f, ends = fabsf(cz) / 2280.0f;
    const float half = 930.0f - 150.0f * ends * ends * ends * ends;
    float L = 0.0f;
    auto draw = [&](float d, float width, float k) {
        const float a = fmaxf(width, 0.6f * w);
        L = fmaxf(L, k * (width / a) * (1.0f - smoothstepf(0.5f * a, 0.5f * a + fmaxf(w, 0.6f), fabsf(d))));
    };
    const float sx = x * 930.0f / half;
    draw(sdRound(make_float2(sx, cz), make_float2(930.0f, 2280.0f), 520.0f), 9.0f, 1.0f);
    draw(sdRound(make_float2(sx, z + 1750.0f), make_float2(700.0f, 1150.0f), 330.0f), 4.0f, 0.45f);        // the cabin's glass
    for (int k = 0; k < 2; ++k) {
        const float az = k ? -2800.0f : 0.0f;
        for (int i = 0; i < 2; ++i) {
            const float wx = x - (i ? 800.0f : -800.0f);
            const float d = sdRound(make_float2(wx, z - az), make_float2(112.0f, 330.0f), 34.0f);
            draw(d, 6.0f, k ? 0.6f : 1.0f);
            if (d < 0.0f && k == 0) {
                // the driven wheels' tread, running with the motor
                const float s = fracf((z - az) / 66.0f - params.wheelAngle * (330.0f / 66.0f));
                L = fmaxf(L, 0.55f * (1.0f - smoothstepf(7.0f, 7.0f + w, fabsf(s - 0.5f) * 66.0f)));
            }
        }
    }
    if (fabsf(x) < 690.0f && fabsf(x) > 60.0f) draw(z, 7.0f, 1.0f);                                          // the half shafts
    return L;
}

// the studio's own floor and walls when the eye sees them
DEV void roomSurface(int face, float3 p, float3 d, float w, Surf& s) {
    s.p = p;
    s.ng = s.n = roomNormal(face);
    makeBasis(s.n, s.t, s.b);
    s.f0 = make_float3(0.0f, 0.0f, 0.0f);
    s.f82 = make_float3(1, 1, 1);
    s.albedo = params.roomAlbedo[face];
    s.film = make_float3(1, 1, 1);
    s.ax = s.ay = 0.6f;
    s.coat = face == 2 ? 0.045f : 0.0f;
    s.coatA = 0.09f;
    s.glow = make_float3(0, 0, 0);
    if (face == 2) {
        // sealed concrete: clouds and fine grain in its tone, the gloss uneven as a mop leaves it
        const float3 q = make_float3(p.x, 0.0f, p.z);
        const float4 a = noised(q * (1.0f / 900.0f), 41u), b = noised(q * (1.0f / 210.0f), 42u);
        const float g = w < 6.0f ? noised(q * (1.0f / 7.0f), 43u).w * (1.0f - w / 6.0f) : 0.0f;
        s.albedo = s.albedo * (1.0f + 0.16f * a.w + 0.10f * b.w + 0.10f * g);
        s.coatA = 0.085f * (1.0f + 0.35f * b.w + 0.25f * a.w);
        if (params.carGlow > 0.0f) s.glow = make_float3(1.0f, 0.62f, 0.34f) * (params.carGlow * carLines(p.x, p.z, w));
    }
}

// ------------------------------------------------------------------------------------------------ how it reflects
DEV float3 fresnel(float3 f0, float3 f82, float c) {
    const float m = saturate(1.0f - c), m2 = m * m, m5 = m2 * m2 * m;
    // Schlick, bent so that at 82 degrees it meets the metal's own tint (Hoffman 2023)
    const float3 s = f0 + (make_float3(1, 1, 1) - f0) * m5;
    const float mb = 6.0f / 7.0f, mb5 = mb * mb * mb * mb * mb, k = 1.0f / ((1.0f / 7.0f) * mb5 * mb);
    const float3 b = (f0 + (make_float3(1, 1, 1) - f0) * mb5) * (make_float3(1, 1, 1) - f82) * k;
    return fmaxf3(s - b * (c * m5 * m), make_float3(0, 0, 0));
}
DEV float ggxD(float3 h, float ax, float ay) {
    const float x = h.x / ax, y = h.y / ay, k = x * x + y * y + h.z * h.z;
    return 1.0f / (M_PIf * ax * ay * k * k);
}
DEV float lambda(float3 v, float ax, float ay) {
    const float t = (sqr(ax * v.x) + sqr(ay * v.y)) / fmaxf(v.z * v.z, 1e-9f);
    return 0.5f * (sqrtf(1.0f + t) - 1.0f);
}
// a half vector among those the eye can see (Dupuy and Benyoub 2023)
DEV float3 sampleH(float3 v, float ax, float ay, float u1, float u2) {
    const float3 q = normalize(make_float3(ax * v.x, ay * v.y, v.z));
    const float phi = 2.0f * M_PIf * u1, z = (1.0f - u2) * (1.0f + q.z) - q.z, r = sqrtf(saturate(1.0f - z * z));
    const float3 h = make_float3(r * cosf(phi), r * sinf(phi), z) + q;
    return normalize(make_float3(ax * h.x, ay * h.y, fmaxf(h.z, 1e-6f)));
}
struct Lobes {
    float3 v;                 // the eye, in the surface's frame
    float pc, ps, pd;         // how the paths are shared: film, gloss, diffuse
    float3 ms;                // the light lost between the gloss's facets, given back
};
DEV Lobes lobes(const Surf& s, float3 toEye) {
    Lobes L;
    L.v = make_float3(dot(toEye, s.t), dot(toEye, s.b), dot(toEye, s.n));
    L.v.z = fmaxf(L.v.z, 1e-3f);
    L.v = normalize(L.v);
    const float fc = s.coat > 0.0f ? s.coat + (1.0f - s.coat) * powf(1.0f - L.v.z, 5.0f) : 0.0f;
    const float gs = lum(fresnel(s.f0, s.f82, L.v.z)) * (1.0f - fc) * lum(s.film * s.film), gd = lum(s.albedo) * (1.0f - fc);
    const float sum = fmaxf(fc + gs + gd, 1e-6f);
    L.pc = fc / sum;
    if (s.coat > 0.0f && L.pc < 0.12f) L.pc = 0.12f;
    const float rest = (1.0f - L.pc) / fmaxf(gs + gd, 1e-6f);
    L.ps = gs * rest;
    L.pd = gd * rest;
    const float E = 1.0f - 0.55f * sqrtf(sqrtf(s.ax * s.ay));
    L.ms = make_float3(1, 1, 1) + s.f0 * (1.0f / E - 1.0f);
    return L;
}
// the reflected share towards l (times its cosine), and how likely sampleLobe goes there
DEV float3 evalLobes(const Surf& s, const Lobes& L, float3 toLight, float& pdf) {
    const float3 l = make_float3(dot(toLight, s.t), dot(toLight, s.b), dot(toLight, s.n)), v = L.v;
    pdf = 0.0f;
    if (l.z <= 0.0f || dot(toLight, s.ng) <= 0.0f) return make_float3(0, 0, 0);
    const float3 h = normalize(l + v);
    const float vh = saturate(dot(v, h));
    float3 f = make_float3(0, 0, 0);
    float through = 1.0f;
    float3 film = make_float3(1, 1, 1);
    if (s.coat > 0.0f) {
        const float D = ggxD(h, s.coatA, s.coatA), lv = lambda(v, s.coatA, s.coatA), ll = lambda(l, s.coatA, s.coatA);
        const float F = s.coat + (1.0f - s.coat) * powf(1.0f - vh, 5.0f);
        f += make_float3(1, 1, 1) * (F * D / ((1.0f + lv + ll) * 4.0f * v.z));
        pdf += L.pc * D / ((1.0f + lv) * 4.0f * v.z);
        through = (1.0f - (s.coat + (1.0f - s.coat) * powf(1.0f - v.z, 5.0f))) * (1.0f - (s.coat + (1.0f - s.coat) * powf(1.0f - l.z, 5.0f)));
        film = s.film * s.film;
    }
    if (L.ps > 0.0f) {
        const float D = ggxD(h, s.ax, s.ay), lv = lambda(v, s.ax, s.ay), ll = lambda(l, s.ax, s.ay);
        f += fresnel(s.f0, s.f82, vh) * L.ms * film * (through * D / ((1.0f + lv + ll) * 4.0f * v.z));
        pdf += L.ps * D / ((1.0f + lv) * 4.0f * v.z);
    }
    if (L.pd > 0.0f) {
        f += s.albedo * (through * INV_PIf * l.z);
        pdf += L.pd * l.z * INV_PIf;
    }
    return f;
}
DEV bool sampleLobe(const Surf& s, const Lobes& L, float uc, float u1, float u2, float3& dir, bool& gloss) {
    float3 l;
    gloss = true;
    if (uc < L.pc) {
        const float3 h = sampleH(L.v, s.coatA, s.coatA, u1, u2);
        l = reflect3(-L.v, h);
    } else if (uc < L.pc + L.ps) {
        const float3 h = sampleH(L.v, s.ax, s.ay, u1, u2);
        l = reflect3(-L.v, h);
    } else {
        gloss = false;
        const float r = sqrtf(u1), phi = 2.0f * M_PIf * u2;
        l = make_float3(r * cosf(phi), r * sinf(phi), sqrtf(fmaxf(0.0f, 1.0f - u1)));
    }
    if (l.z <= 1e-5f) return false;
    dir = normalize(s.t * l.x + s.b * l.y + s.n * l.z);
    return dot(dir, s.ng) > 0.0f;
}

// ------------------------------------------------------------------------------------------------ the display
// a radiance of the picture as the screen shows it, in linear light: the lens's glare over it, exposure, vignette, AgX
DEV float3 seenAs(float3 c, unsigned int px, unsigned int py) {
    if (params.bloom) {
        const int bw = int(params.width / 2), bh = int(params.height / 2);
        const float fx = clampf((float(px) + 0.5f) * 0.5f - 0.5f, 0.0f, float(bw - 1)), fy = clampf((float(py) + 0.5f) * 0.5f - 0.5f, 0.0f, float(bh - 1));
        const int x0 = int(fx), y0 = int(fy), x1 = min(x0 + 1, bw - 1), y1 = min(y0 + 1, bh - 1);
        const float ax = fx - x0, ay = fy - y0;
        const float4 b = params.bloom[y0 * bw + x0] * ((1 - ax) * (1 - ay)) + params.bloom[y0 * bw + x1] * (ax * (1 - ay)) +
                         params.bloom[y1 * bw + x0] * ((1 - ax) * ay) + params.bloom[y1 * bw + x1] * (ax * ay);
        c = c * (1.0f - params.bloomStrength) + make_float3(b.x, b.y, b.z) * params.bloomStrength;
    }
    c *= params.exposure;
    const float u = (float(px) + 0.5f) / params.width - 0.5f, v = (float(py) + 0.5f) / params.height - 0.5f;
    const float r2 = (u * u + v * v) * 2.0f;
    c *= 1.0f - params.vignette * r2;
    return developed(c, params.contrast, params.saturation);
}
// the car's lines at a point of the picture, those no further than z
DEV float3 carLight(float2 p, float z) {
    float3 c = make_float3(0, 0, 0);
    for (int i = 0; i < params.nSegs; ++i) {
        const MSeg& s = params.segs[i];
        const float2 ba = s.b - s.a, pa = p - s.a;
        const float l2 = ba.x * ba.x + ba.y * ba.y, h = l2 > 1e-6f ? saturate((pa.x * ba.x + pa.y * ba.y) / l2) : 0.0f;
        const float dx = pa.x - ba.x * h, dy = pa.y - ba.y * h, d2 = dx * dx + dy * dy, reach = s.width + 1.0f;
        if (d2 > reach * reach) continue;
        const float t = 1.0f / (((1.0f - h) / s.za) + h / s.zb);
        if (t > z) continue;
        const float k = 1.0f - smoothstepf(0.5f * s.width - 0.5f, 0.5f * s.width + 0.7f, sqrtf(d2));
        c = fmaxf3(c, s.color * k);
    }
    return c;
}
#ifdef MT_WORDS
#include "scenes/motor/device/motor_words.h"
#endif

// ------------------------------------------------------------------------------------------------ light paths
// the light leaving s towards the eye along -d: one sample of a light and one of the surface's own lobes at every
// bounce, weighed against each other
DEV float3 pathFrom(Surf s, float3 d, Rng& rng, float& glossT) {
    float3 L = s.glow, thr = make_float3(1, 1, 1);
    glossT = 65504.0f;
    float spread = params.pixelAngle;
    for (int b = 0; b < params.bounces; ++b) {
        const Lobes lb = lobes(s, -d);
        const float3 o = lift(s.p, s.ng);
        // a light
        {
            const float2 pick = next2(rng), at = next2(rng);
            const float uc = pick.x, u1 = at.x, u2 = at.y;
            float w[MT_MAX_LIGHTS], sum = 0.0f;
            for (int k = 0; k < params.nLights; ++k) {
                w[k] = lightWeight(params.lights[k], s.p, s.n);
                sum += w[k];
            }
            float3 dir = make_float3(0.0f, 1.0f, 0.0f), lit = make_float3(0.0f, 0.0f, 0.0f);
            float far = kNone;                  // no light to ask for: the question is empty, and is asked (see)
            if (sum > 0.0f) {
                float x = uc * sum;
                int i = 0;
                for (; i < params.nLights - 1; ++i) {
                    if (x < w[i]) break;
                    x -= w[i];
                }
                const MLight& l = params.lights[i];
                const float a = 2.0f * u1 - 1.0f, c = 2.0f * u2 - 1.0f;
                const float3 q = l.c + l.u * a + l.v * c - o;
                const float r2 = dot(q, q), r = sqrtf(r2);
                dir = q * (1.0f / r);
                const float cl = -dot(dir, l.n);
                if (cl > 0.0f && w[i] > 0.0f) {
                    float pb;
                    const float3 f = evalLobes(s, lb, dir, pb);
                    const float pl = w[i] / sum * r2 / (cl * l.area);
                    lit = thr * f * lightLe(l, a, c) * (1.0f / (pl + pb));   // balance heuristic: pl / (pl + pb) / pl
                    far = r * 0.9995f;
                }
            }
            if (!blocked(o, dir, far, 0xFFu)) {
#ifdef MT_WORDS
                if (params.wordsStand) {   // a word that stands free takes of a lamp's light what it covers
                    float3 none;
                    float at;
                    lit = lit * (1.0f - wordsAlong(o, dir, far, none, at));
                }
#endif
                L += lit;
            }
        }
        // the surface's own lobes
        float3 dir;
        bool gloss;
        const float2 pick = next2(rng), at = next2(rng);
        const float uc = pick.x, u1 = at.x, u2 = at.y;
        if (!sampleLobe(s, lb, uc, u1, u2, dir, gloss)) break;
        float pb;
        const float3 f = evalLobes(s, lb, dir, pb);
        if (!(pb > 0.0f) || maxc(f) <= 0.0f) break;
        thr *= f * (1.0f / pb);
        const Hit h = traceSorted(o, dir);
        float tl = h.t;
        int face;
        const float tr = roomHit(o, dir, face);
        tl = fminf(tl, tr);
        float3 le;
        const int li = lightHit(o, dir, tl, le);
        if (b == 0 && gloss) glossT = tl;
#ifdef MT_WORDS
        if (gloss && params.words) {
            // a film's words mirrored: they pass their light on and leave the rest of the way what they do not cover. (Their light on what
            // is dull is left out: few paths would find them, and those would be sparks)
            float3 lit;
            float at;
            const float a = wordsAlong(o, dir, tl, lit, at);
            L += thr * lit;
            thr *= 1.0f - a;
            if (b == 0 && at < tl) glossT = at;
            if (a > 0.99f) break;
        }
#endif
        if (li >= 0) {
            const MLight& l = params.lights[li];
            const float cl = -dot(dir, l.n), pl = lightPdf(li, s.p, s.n) * tl * tl / (fmaxf(cl, 1e-6f) * l.area);
            L += thr * le * (pb / (pb + pl));
            break;
        }
        if (!h.hit || tr < h.t) {
            L += thr * roomRadiance(face, o + dir * tr);
            break;
        }
        const float q = fminf(maxc(thr), 0.96f);
        if (b >= 2) {
            if (next2(rng).x >= q) break;
            thr *= 1.0f / q;
        }
        // the next surface: its marks only as gloss, the footprint grown by the lobe that led here
        spread += gloss ? 0.35f * sqrtf(s.ax * s.ay) : 0.5f;
        float3 qo, ql;
        const float w = h.t * spread;
        float val;
        surface(h, o, dir, w, false, s, qo, ql, val);
        // (a part's own glow is the analysis's colour, a reading and not a light: it does not fall on its neighbours)
        d = dir;
        if (b == params.bounces - 1) {
            // cut short: what such a surface gathers on average
            L += thr * (s.f0 + s.albedo) * params.ambient;
        }
    }
    return L;
}

// where a world point was in the last frame's picture (pixels)
DEV bool prevPixel(float3 q, float2& pix) {
    const float3 r = q - params.prevEye;
    const float z = dot(r, params.prevW);
    if (z <= 1e-4f) return false;
    const float x = dot(r, params.prevU) / (dot(params.prevU, params.prevU) * z), y = dot(r, params.prevV) / (dot(params.prevV, params.prevV) * z);
    pix = make_float2((x + 1.0f) * 0.5f * float(params.width), (1.0f - y) * 0.5f * float(params.height));
    return true;
}
DEV float2 envTerm(float nv, float rough) {
    const float rx = 1.0f - rough, ry = -0.0275f * rough + 0.0425f, rz = -0.572f * rough + 1.04f, rw = 0.022f * rough - 0.04f;
    const float a004 = fminf(rx * rx, exp2f(-9.28f * nv)) * rx + ry;
    return make_float2(-1.04f * a004 + rz, 1.04f * a004 + rw);
}

extern "C" __global__ void __raygen__render() {
    const uint3 li = optixGetLaunchIndex();
    const unsigned int px = li.x, py = li.y, at = py * params.width + px;
    if (params.layout != sizeof(MotorParams)) {
        params.hdr[at] = make_float4(1, 0, 1, 1);
        return;
    }
    const float cx = float(px) + 0.5f + params.jitter.x, cy = float(py) + 0.5f + params.jitter.y;
    const float x = cx / float(params.width) * 2.0f - 1.0f, y = 1.0f - cy / float(params.height) * 2.0f;
    const float3 d = normalize(params.W + params.U * x + params.V * y);
    float3 from = params.eye, along = d, sway, swayLast;
    const Hit h = seeSwayed(from, along, 1.0f, 1e5f, sway, swayLast);
    int face;
    const float tr = roomHit(params.eye, d, face);
    float t = fminf(h.t, tr);
    if (h.hit && h.capT > 0.0f && h.t <= tr) t = h.capT;   // the cut face is what stands there
    float3 le = make_float3(0, 0, 0);
    // (a lamp turned down to nothing is not there for the eye: what stands behind it is seen, its light stays)
    const int seen = params.lampSeen > 0.0f ? lightHit(params.eye, d, t, le) : -1;
    if (seen >= 0) le = le * params.lampSeen;

    float3 c = le, albedo = make_float3(0.5f, 0.5f, 0.5f), spec = make_float3(0, 0, 0), n = make_float3(0, 0, 0);
    float rough = 1.0f, hitT = 65504.0f, depth = t * dot(d, params.W);
    float3 now = params.eye + d * t, was = now;
    unsigned int pick = 0xFFFFFFFFu;
    float value = -1.0f;
    if (seen < 0) {
        Surf s;
        float3 qo, ql;
        const float w = t * params.pixelAngle * params.footScale;
        if (h.hit && h.t <= tr) {
            surface(h, from, along, w, true, s, qo, ql, value);
            now = s.p + sway;
            const MInst& I = params.insts[h.inst];
            if (viewAt(I, s.p) == 1 && I.role == 1 && value >= 0.0f && params.rotorTurned != 0.0f && (!params.fieldOwn || params.fieldOver > 0.5f)) {
                // the field's lines are what is seen here, and they go round with the rotor over a sheet that stands still
                const float3 p = xfPoint(I.field, ql);
                const float ct = cosf(params.rotorTurned), st = sinf(params.rotorTurned);
                ql = xfVectorT(I.field, make_float3(ct * p.x + st * p.y - I.field[3], ct * p.y - st * p.x - I.field[7], p.z - I.field[11]));
            }
            was = xfPoint(I.last, ql) + swayLast;
            pick = h.inst;
        } else if (params.ground >= 1.0f) {   // (one even surface for DLSS: the hall's edges must not come through it)
            now = was = params.eye + d * 6000.0f;
            depth = 6000.0f * dot(d, params.W);
            roomSurface(0, now, d, w, s);
            s.n = s.ng = d * -1.0f;
        } else {
            roomSurface(face, now, d, w, s);
        }
        Rng rng = {hash2(px, py * 0x1F123BB5u), params.frame, 0u};
        float3 sum = make_float3(0, 0, 0);
        float tSum = 0.0f, tN = 0.0f;
        // the walls' light is computed already and no part throws a shadow that far: no paths there, no noise
        const bool still = pick == 0xFFFFFFFFu && (face != 2 || params.ground >= 1.0f);
        if (still && params.ground < 1.0f) sum = roomRadiance(face, now) * float(params.spp);
        for (int k = 0; k < params.spp && !still; ++k) {
            rng.idx = params.frame * unsigned(params.spp) + unsigned(k);
            rng.dim = 0u;
            float gt;
            float3 L = pathFrom(s, d, rng, gt);
            if (!(isfinite(L.x) && isfinite(L.y) && isfinite(L.z))) {
                L = make_float3(0, 0, 0);
                if (params.badCount) atomicAdd(params.badCount, 1u);
            }
            // one lucky path must not become a spark that DLSS then carries along
            const float m = maxc(L), top = 60.0f / fmaxf(params.exposure, 1e-6f);
            if (m > top) L *= top / m;
            sum += L;
            if (gt < 60000.0f) {
                tSum += gt;
                tN += 1.0f;
            }
        }
        c = sum * (1.0f / float(params.spp));
        if (pick == 0xFFFFFFFFu && params.ground > 0.0f) c = c * (1.0f - params.ground) + groundLight(d, x, y) * params.ground;
        n = s.n;
        // light of a surface's own is told to DLSS as its colour, so that its fine lines are kept
        albedo = s.albedo + s.glow;
        const float nv = saturate(-dot(s.n, d)), a = sqrtf(s.ax * s.ay);
        const float r1 = sqrtf(a);
        const float2 e = envTerm(nv, r1);
        const float fc = s.coat > 0.0f ? s.coat + (1.0f - s.coat) * powf(1.0f - nv, 5.0f) : 0.0f;
        spec = s.f0 * s.film * s.film * ((1.0f - fc) * (e.x + e.y)) + make_float3(fc, fc, fc);
        rough = s.coat > 0.0f && lum(s.f0) < 0.03f ? sqrtf(s.coatA) : r1;
        hitT = tN > 0.0f ? tSum / tN : 65504.0f;
        if (params.debug == 1) c = s.albedo + s.f0;
        else if (params.debug == 2) c = s.n * 0.5f + make_float3(0.5f, 0.5f, 0.5f);
        else if (params.debug == 3) c = make_float3(s.ax, s.ay, s.coatA);
        else if (params.debug == 4) c = s.t * 0.5f + make_float3(0.5f, 0.5f, 0.5f);
    }
    if (params.pick) params.pick[at] = pick;
    if (params.value) params.value[at] = value;
    if (params.depth) params.depth[at] = depth;
    if (!params.dlss) {
        params.accum[at] = params.accumulated > 0 ? params.accum[at] + make_float4(c.x, c.y, c.z, 1.0f) : make_float4(c.x, c.y, c.z, 1.0f);
        params.hdr[at] = params.accum[at] * (1.0f / params.accum[at].w);
        return;
    }
    float2 mv = make_float2(0, 0), pp;
    if (prevPixel(was, pp)) mv = make_float2(pp.x - cx, pp.y - cy);
    surf2Dwrite(make_float4(c.x, c.y, c.z, 1.0f), cudaSurfaceObject_t(params.gColor), int(px * sizeof(float4)), int(py));
    surf2Dwrite(make_float4(albedo.x, albedo.y, albedo.z, 1.0f), cudaSurfaceObject_t(params.gAlbedo), int(px * sizeof(float4)), int(py));
    surf2Dwrite(make_float4(spec.x, spec.y, spec.z, 1.0f), cudaSurfaceObject_t(params.gSpecular), int(px * sizeof(float4)), int(py));
    surf2Dwrite(make_float4(n.x, n.y, n.z, 0.0f), cudaSurfaceObject_t(params.gNormal), int(px * sizeof(float4)), int(py));
    surf2Dwrite(rough, cudaSurfaceObject_t(params.gRough), int(px * sizeof(float)), int(py));
    surf2Dwrite(depth, cudaSurfaceObject_t(params.gDepth), int(px * sizeof(float)), int(py));
    surf2Dwrite(mv, cudaSurfaceObject_t(params.gMotion), int(px * sizeof(float2)), int(py));
    surf2Dwrite(hitT, cudaSurfaceObject_t(params.gHitT), int(px * sizeof(float)), int(py));
}

// the car drawn in lines of light round the motor: over the finished picture (nothing is left for DLSS to gather), hidden
// where a surface stands before it
extern "C" __global__ void __raygen__lines() {
    const uint3 li = optixGetLaunchIndex();
    const unsigned int at = li.y * params.width + li.x;
    const float3 c = carLight(make_float2(li.x + 0.5f, li.y + 0.5f), params.depth[at] + 6.0f);
    params.hdr[at] += make_float4(c.x, c.y, c.z, 0.0f);
}

// how near anything is to the eye, in MT_PROBE directions spread over the sphere
extern "C" __global__ void __raygen__probe() {
    const int i = int(optixGetLaunchIndex().x);
    const float z = 1.0f - (2.0f * i + 1.0f) / MT_PROBE, r = sqrtf(fmaxf(0.0f, 1.0f - z * z)), phi = 2.399963f * i;
    const Hit h = see(params.eye, make_float3(r * cosf(phi), z, r * sinf(phi)), 0.0f, 5000.0f);
    params.probe[i] = h.hit ? h.t : 5000.0f;
}

// ------------------------------------------------------------------------------------------------ the studio's light
// one texel of a face: the lights straight (a grid of points on each, the table in the way), then what the other faces
// sent back in the pass before
extern "C" __global__ void __raygen__room() {
    const uint3 li = optixGetLaunchIndex();
    const int face = int(li.z);
    const float2 uv = make_float2((li.x + 0.5f) / MT_ROOM_N, (li.y + 0.5f) / MT_ROOM_N);
    const float3 n = roomNormal(face), p = roomPoint(face, uv) + n * 0.5f;
    float3 E = make_float3(0, 0, 0);
    Rng rng = {hash2(li.x + 331u * li.y, li.z + 77u), 0u, 0u};
    const int G = 12;
    for (int i = 0; i < params.nLights; ++i) {
        const MLight& l = params.lights[i];
        for (int k = 0; k < G * G; ++k) {
            const float a = ((k % G) + 0.5f) / G * 2 - 1, b = ((k / G) + 0.5f) / G * 2 - 1;
            const float3 q = l.c + l.u * a + l.v * b - p;
            const float r2 = dot(q, q), r = sqrtf(r2);
            const float3 d = q * (1.0f / r);
            const float cs = dot(d, n), cl = -dot(d, l.n);
            if (cs <= 0.0f || cl <= 0.0f) continue;
            if (blocked(p, d, r * 0.999f, 2u)) continue;
            E += lightLe(l, a, b) * (cs * cl * l.area / (r2 * float(G * G)));
        }
    }
    if (params.accumulated > 0) {
        float3 S = make_float3(0, 0, 0);
        const int N = 512;
        Frame fr = Frame::from(n);
        for (int k = 0; k < N; ++k) {
            const float u1 = (k + 0.5f) / N, u2 = fracf(k * 0.6180339887f + unit(rng.pix));
            const float r = sqrtf(u1), phi = 2.0f * M_PIf * u2;
            const float3 d = fr.toWorld(make_float3(r * cosf(phi), r * sinf(phi), sqrtf(1.0f - u1)));
            const Hit h = trace(p, d, 0.0f, 1e5f, 2u);
            int f2;
            const float tr = roomHit(p, d, f2);
            if (h.hit && h.t < tr) S += params.ambient * 0.05f;
            else S += roomRadiance(f2, p + d * tr);
        }
        E += S * (M_PIf / N);
    }
    // written to the second half; the host swaps the halves between passes
    params.roomE[(6 + face) * MT_ROOM_N * MT_ROOM_N + li.y * MT_ROOM_N + li.x] = make_float4(E.x, E.y, E.z, 1.0f);
}

// ------------------------------------------------------------------------------------------------ to the screen
extern "C" __global__ void __raygen__final() {
    const uint3 li = optixGetLaunchIndex();
    const unsigned int px = li.x, py = li.y, i = py * params.width + px;
    const float4 h = params.hdr[i];
    float3 c = make_float3(h.x, h.y, h.z);
    if (params.debug) {
        params.output[i] = make_uchar4((unsigned char)(saturate(c.x) * 255.0f), (unsigned char)(saturate(c.y) * 255.0f), (unsigned char)(saturate(c.z) * 255.0f), 255);
        return;
    }
    c = seenAs(c, px, py);
    // a fixed dither against banding, in the display's own steps (the same every frame: it does not crawl)
    const float dz = unit(hash32(px * 1973u + py * 9277u));
    auto code = [&](float v) { return (unsigned char)(clampf(srgbOetf(v) * 255.0f + dz, 0.0f, 255.0f)); };
    params.output[i] = make_uchar4(code(c.x), code(c.y), code(c.z), 255);
}
