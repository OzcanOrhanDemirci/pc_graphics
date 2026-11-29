// Scene 2 "Fener": OptiX device programs, compiled at run time with NVRTC (F5 recompiles them).
// Two fixed shots, and a lamp that only turns. Everything that does not move is baked once per shot at load, at S
// fixed sub-pixel positions (a (0,2)-net, the same in every pixel and every frame); each frame adds only what moves.
// No frame-to-frame randomness, no accumulation, no temporal filter: every frame is the same deterministic sum.
//   __raygen__bakeSurface  per pixel, S sub-samples: the first hit; the light that does not move (moon with shadows,
//                          the fog-sky light, the lantern's leak, the cabin window), fogged; the beam's light on each
//                          hit as a weight and an azimuth (folded into two pairs); the sub-samples that see the sea.
//   __raygen__bakeVolume   per pixel: nv fixed equi-angular fog samples spread over the S sub-rays and the lamp's
//                          visibility of each (one bit); the leak scattered in the fog; the moon's in-scatter.
//   __raygen__bakeMirror   the mirror image: what the flat sea reflects, seen from the eye mirrored in the water, as
//                          a lat-long map from the horizon up (wider than the shot: the waves tilt the reflections);
//                          baked like the surfaces, and the fog above the water like the eye's (moon, leak, bits).
//   __raygen__mirror       each frame: the mirror image with the beams on what it shows and in the fog above it.
//   __raygen__sea          each frame: the sea's sub-samples (waves, the mirror image looked up along each wave's
//                          reflected ray, glints).
//   __raygen__compose      each frame: the baked light + the beams on surfaces + the beams in the fog (arithmetic over
//                          the baked bits) + the sea -> hdr, emissive.
//   __raygen__final        glows, vignette, filmic curve, grade, a fixed blue-noise dither.
#include <optix.h>
#include "scenes/fener/fener_params.h"

extern "C" {
__constant__ FenerParams params;
}

// =====================================================================================================
// small helpers
// =====================================================================================================
static __forceinline__ __device__ unsigned int hashU32(unsigned int x) {
    x ^= x >> 16; x *= 0x7feb352dU; x ^= x >> 15; x *= 0x846ca68bU; x ^= x >> 16;
    return x;
}
static __forceinline__ __device__ float hashF(unsigned int x) { return (hashU32(x) >> 8) * (1.0f / 16777216.0f); }
static __forceinline__ __device__ float fracf(float x) { return x - floorf(x); }
static __forceinline__ __device__ float wrapPi(float a) { return a - 2.0f * M_PIf * floorf((a + M_PIf) / (2.0f * M_PIf)); }

// A fixed blue-noise value per pixel, decorrelated per dimension k by an offset into the tile (no frame index).
static __forceinline__ __device__ float blueFixed(unsigned int x, unsigned int y, unsigned int k) {
    const unsigned int ox = hashU32(k * 2u + 1u) & 127u, oy = hashU32(k * 2u + 2u) & 127u;
    return params.blueNoise ? params.blueNoise[((y + oy) & 127u) * 128u + ((x + ox) & 127u)] : 0.5f;
}
// Point k of the 2-D Sobol sequence (a (0,2)-sequence), shifted on the torus by a fixed offset per set j.
static __forceinline__ __device__ unsigned int sobolY(unsigned int i) {
    unsigned int r = 0;
    for (unsigned int v = 1u << 31; i; i >>= 1, v ^= v >> 1)
        if (i & 1u) r ^= v;
    return r;
}
static __forceinline__ __device__ float2 net2(unsigned int k, unsigned int j) {
    const float x = __brev(k) * 2.3283064365e-10f, y = sobolY(k) * 2.3283064365e-10f;
    return make_float2(fracf(x + hashF(j * 2u + 11u)), fracf(y + hashF(j * 2u + 12u)));
}
// distances of the sub-samples' first hits, 16 bits on a log scale from 1 cm to 100 km (relative step 2.5e-4)
static __forceinline__ __device__ unsigned short encodeDepth(float t) {
    const float a = (logf(fmaxf(t, 0.01f)) + 4.6051702f) * (1.0f / 16.118096f);
    return (unsigned short)(saturate(a) * 65535.0f + 0.5f);
}
static __forceinline__ __device__ float decodeDepth(unsigned short c) { return 0.01f * expf(float(c) * (16.118096f / 65535.0f)); }

static __forceinline__ __device__ float3 sampleCosine(float u1, float u2, float3 n) {
    const float r = sqrtf(u1), phi = 2.0f * M_PIf * u2;
    const Frame f = Frame::from(n);
    return f.toWorld(make_float3(r * cosf(phi), r * sinf(phi), sqrtf(fmaxf(0.0f, 1.0f - u1))));
}
static __forceinline__ __device__ float henyeyGreenstein(float c, float g) {
    const float d = 1.0f + g * g - 2.0f * g * c;
    return (1.0f - g * g) / (4.0f * M_PIf * d * sqrtf(d));
}
// Robust ray origin offset (Waechter & Binder, Ray Tracing Gems ch. 6).
static __forceinline__ __device__ float3 offsetRay(float3 p, float3 n) {
    const float origin = 1.0f / 32.0f, floatScale = 1.0f / 65536.0f, intScale = 256.0f;
    const int3 of = make_int3(int(intScale * n.x), int(intScale * n.y), int(intScale * n.z));
    const float3 pi = make_float3(__int_as_float(__float_as_int(p.x) + (p.x < 0 ? -of.x : of.x)),
                                  __int_as_float(__float_as_int(p.y) + (p.y < 0 ? -of.y : of.y)),
                                  __int_as_float(__float_as_int(p.z) + (p.z < 0 ? -of.z : of.z)));
    return make_float3(fabsf(p.x) < origin ? p.x + floatScale * n.x : pi.x, fabsf(p.y) < origin ? p.y + floatScale * n.y : pi.y,
                       fabsf(p.z) < origin ? p.z + floatScale * n.z : pi.z);
}
static __forceinline__ __device__ float lum(float3 c) { return 0.2126f * c.x + 0.7152f * c.y + 0.0722f * c.z; }
static __forceinline__ __device__ float3 f3(float4 a) { return make_float3(a.x, a.y, a.z); }
static __forceinline__ __device__ float4 fetchClamp(const float4* img, int w, int h, int x, int y) {
    x = max(0, min(w - 1, x));
    y = max(0, min(h - 1, y));
    return img[y * w + x];
}
static __forceinline__ __device__ float4 bilinear(const float4* img, int w, int h, float x, float y) {   // pixel units, centres at +0.5
    x -= 0.5f; y -= 0.5f;
    const int x0 = int(floorf(x)), y0 = int(floorf(y));
    const float tx = x - x0, ty = y - y0;
    return (fetchClamp(img, w, h, x0, y0) * (1.0f - tx) + fetchClamp(img, w, h, x0 + 1, y0) * tx) * (1.0f - ty) +
           (fetchClamp(img, w, h, x0, y0 + 1) * (1.0f - tx) + fetchClamp(img, w, h, x0 + 1, y0 + 1) * tx) * ty;
}

// =====================================================================================================
// camera
// =====================================================================================================
static __forceinline__ __device__ float3 cameraRay(const FCamera& c, float px, float py) {   // px, py in pixels from the top left
    const float u = (2.0f * px / params.width - 1.0f) * c.tanHalfX;
    const float v = (1.0f - 2.0f * py / params.height) * c.tanHalfY;
    return normalize(c.fwd + c.right * u + c.up * v);
}
static __forceinline__ __device__ float3 subRay(const FCamera& c, unsigned int x, unsigned int y, unsigned int j) {
    return cameraRay(c, float(x) + params.sub[j].x, float(y) + params.sub[j].y);
}
// The mirror image: directions from the eye mirrored in the sea plane, (u, v) in [0,1]^2 -> azimuth around the shot's
// own, elevation elMax * v^2 from the horizon (rows crowd where the reflections are sharpest).
static __forceinline__ __device__ float3 mirrorDir(float u, float v) {
    const float az = params.v.mAz0 + (u - 0.5f) * 2.0f * params.v.mAzHalf, el = params.mElMax * v * v;
    const float ce = cosf(el);
    return make_float3(sinf(az) * ce, sinf(el), cosf(az) * ce);
}
static __forceinline__ __device__ float2 mirrorPixel(float3 r) {   // r normalised, r.y >= 0; pixel units
    const float u = wrapPi(atan2f(r.x, r.z) - params.v.mAz0) / (2.0f * params.v.mAzHalf) + 0.5f;
    const float v = sqrtf(asinf(clampf(r.y, 0.0f, 1.0f)) / params.mElMax);
    return make_float2(u * params.mW, v * params.mH);
}

// =====================================================================================================
// atmosphere: exponential height fog + thin haze, everything analytic
// =====================================================================================================
// two layers: the strait's fog (tens of metres) and a ground mist hugging the forest floor and the water (metres)
static __forceinline__ __device__ float fogSigma(float y) {
    return params.fogRho0 * expf(-fmaxf(y, -20.0f) / params.fogH) + params.fogGround * expf(-fmaxf(y, -5.0f) / params.fogGroundH) + params.fogHaze;
}
static __forceinline__ __device__ float expLayer(float y0, float dy, float t, float H) {   // integral of exp(-y/H) along the ray
    const float k = 1.0f / H;
    const float a = expf(-fmaxf(y0, -20.0f) * k);
    if (fabsf(dy) < 1e-4f) return a * t;
    return (a - expf(-fmaxf(y0 + dy * t, -20.0f) * k)) / (dy * k);
}
// optical depth from height y0 along a ray whose vertical direction component is dy, for distance t
static __forceinline__ __device__ float fogTau(float y0, float dy, float t) {
    const float h = expLayer(y0, dy, t, params.fogH) + params.fogGround / params.fogRho0 * expLayer(y0, dy, t, params.fogGroundH);
    // the haze thins with height too (scale ~2 km): looking up, the night sky shows through
    const float hazePath = fminf(fminf(t, 40000.0f), 2000.0f / fmaxf(dy, 0.05f));
    return params.fogRho0 * h + params.fogHaze * hazePath;
}
// Moonlit fog seen along d: the multiple-scattering glow of an infinitely deep fog (art-directed, unshadowed).
static __forceinline__ __device__ float3 fogAmbientL(float3 d) {
    const float c = dot(d, params.moonDir);
    const float halo = params.fogAmbientHalo * henyeyGreenstein(c, params.fogAmbientG) * 4.0f * M_PIf;
    return params.fogAmbient * ((1.0f - params.fogAmbientHalo) + halo);
}
static __forceinline__ __device__ float3 applyFog(float3 L, float3 o, float3 d, float t) {
    const float T = expf(-fogTau(o.y, d.y, t));
    return L * T + fogAmbientL(d) * (1.0f - T);
}

// Gradient noise for the clouds (cheap value noise is enough at this softness).
static __forceinline__ __device__ float vnoise(float x, float y) {
    const float ix = floorf(x), iy = floorf(y), fx = x - ix, fy = y - iy;
    const float ux = fx * fx * (3.0f - 2.0f * fx), uy = fy * fy * (3.0f - 2.0f * fy);
    const unsigned int X = unsigned(int(ix)), Y = unsigned(int(iy));
    const float a = hashF(X * 73856093u ^ Y * 19349663u), b = hashF((X + 1u) * 73856093u ^ Y * 19349663u);
    const float c = hashF(X * 73856093u ^ (Y + 1u) * 19349663u), e = hashF((X + 1u) * 73856093u ^ (Y + 1u) * 19349663u);
    return lerpf(lerpf(a, b, ux), lerpf(c, e, ux), uy);
}
static __forceinline__ __device__ float fbm(float x, float y, int oct) {
    float s = 0.0f, a = 0.5f, n = 0.0f;
    for (int k = 0; k < oct; ++k) { s += a * vnoise(x, y); n += a; x = x * 2.03f + 17.1f; y = y * 2.03f + 5.3f; a *= 0.5f; }
    return s / n;
}

// The sky above the fog: night, a thin cloud veil lit near the moon, the moon's disc. Then the fog in front of it.
static __forceinline__ __device__ float3 skyL(float3 o, float3 d, bool disc) {
    const float up = fmaxf(d.y, 1e-3f);
    float3 L = params.nightSky;
    const float u = d.x / up, v = d.z / up;
    float cl = fbm(u * 0.9f + 3.0f, v * 0.9f * 0.35f + 1.0f / up * 2.4f, 4);
    cl = smoothstepf(0.45f, 0.85f, cl) * smoothstepf(0.02f, 0.15f, up) * 0.8f;
    const float c = dot(d, params.moonDir);
    const float lit = 0.25f + 3.0f * henyeyGreenstein(c, 0.75f);
    L = L * (1.0f - cl * 0.6f) + params.nightSky * 0.30f * lit * cl * 8.0f;
    if (disc) {
        const float edge = smoothstepf(params.moonCosMax - 0.00004f, params.moonCosMax + 0.00002f, c);
        L += params.moonDisc * (edge * (1.0f - 0.75f * cl));
    }
    const float T = expf(-fogTau(o.y, d.y, 1e6f));
    return L * T + fogAmbientL(d) * (1.0f - T);
}

// =====================================================================================================
// the lamp: two opposite beams (narrow in azimuth, a near-horizontal main lobe plus a weak downward spill) + leak.
// Only the azimuth profile moves; the vertical profile, the distances and the shadows do not.
// =====================================================================================================
static __forceinline__ __device__ float lampAz(float3 w) { return atan2f(-w.x, -w.z); }   // w: from the lamp outwards
static __forceinline__ __device__ float lampVert(float3 w) {
    const float el = asinf(clampf(w.y, -1.0f, 1.0f));
    const float dv = (el - params.beamTilt) / params.beamWv, ds = (el - params.spillTilt) / params.spillWv;
    return expf(-dv * dv) + params.spillK * expf(-ds * ds);
}
static __forceinline__ __device__ float lampAzProfile(float az) {   // the two beams at the lamp's present angle
    const float x0 = wrapPi(az - params.lampPhi) / params.beamW, x1 = wrapPi(az - params.lampPhi - M_PIf) / params.beamW;
    return expf(-x0 * x0) + expf(-x1 * x1);
}
static __forceinline__ __device__ float lampIntensity(float3 w, bool leak) {
    return params.lampI * lampAzProfile(lampAz(w)) * lampVert(w) + (leak ? params.lampLeak : 0.0f);
}
// The beam's phase function in the fog: HG(g) mixed with a sharper forward lobe.
static __forceinline__ __device__ float beamPhase(float c) {
    return (1.0f - params.beamPhaseHalo) * henyeyGreenstein(c, params.beamPhaseG) + params.beamPhaseHalo * henyeyGreenstein(c, 0.8f);
}

// =====================================================================================================
// geometry
// =====================================================================================================
struct Hit {
    bool hit;
    float t;
    float3 p, ng, ns;
    int mat;
};
static __forceinline__ __device__ float3 xformP(const FInstance& in, float3 p) {
    return make_float3(in.r0.x * p.x + in.r0.y * p.y + in.r0.z * p.z + in.r0.w, in.r1.x * p.x + in.r1.y * p.y + in.r1.z * p.z + in.r1.w,
                       in.r2.x * p.x + in.r2.y * p.y + in.r2.z * p.z + in.r2.w);
}
static __forceinline__ __device__ float3 xformV(const FInstance& in, float3 v) {   // rotation + uniform scale: normals transform alike
    return make_float3(in.r0.x * v.x + in.r0.y * v.y + in.r0.z * v.z, in.r1.x * v.x + in.r1.y * v.y + in.r1.z * v.z,
                       in.r2.x * v.x + in.r2.y * v.y + in.r2.z * v.z);
}

// Visibility masks: 1 everything that blocks light, 2 camera-only things (the lantern glass, the window pane).
static __forceinline__ __device__ Hit trace(float3 o, float3 d, float tmax, unsigned int mask) {
    optixTraverse(params.handle, o, d, 0.0f, tmax, 0.0f, OptixVisibilityMask(mask), OPTIX_RAY_FLAG_DISABLE_ANYHIT, 0, 1, 0);
    Hit h;
    h.hit = optixHitObjectIsHit();
    h.mat = -1;
    if (!h.hit) return h;
    const unsigned int ii = optixHitObjectGetInstanceIndex();
    const unsigned int prim = optixHitObjectGetPrimitiveIndex();
    const FInstance in = params.instances[ii];
    const FMesh& m = params.meshes[in.mesh];
    h.mat = m.mat[prim];
    h.t = optixHitObjectGetRayTmax();
    const float2 b = optixHitObjectGetTriangleBarycentrics();
    const uint3 tri = m.idx[prim];
    const float3 v0 = m.pos[tri.x], v1 = m.pos[tri.y], v2 = m.pos[tri.z];
    const float b0 = 1.0f - b.x - b.y;
    h.p = xformP(in, v0 * b0 + v1 * b.x + v2 * b.y);
    h.ng = normalize(xformV(in, cross(v1 - v0, v2 - v0)));
    h.ns = normalize(xformV(in, m.nrm[tri.x] * b0 + m.nrm[tri.y] * b.x + m.nrm[tri.z] * b.y));
    if (dot(h.ng, d) > 0.0f) h.ng = -h.ng;   // two-sided: face the incoming ray
    if (dot(h.ns, h.ng) < 0.0f) h.ns = -h.ns;
    return h;
}
static __forceinline__ __device__ bool visible(float3 o, float3 d, float tmax) {
    optixTraverse(params.handle, o, d, 0.0f, tmax, 0.0f, OptixVisibilityMask(1u),
                  OPTIX_RAY_FLAG_DISABLE_ANYHIT | OPTIX_RAY_FLAG_TERMINATE_ON_FIRST_HIT, 0, 1, 0);
    return !optixHitObjectIsHit();
}

// =====================================================================================================
// light on a diffuse surface
// =====================================================================================================
// What does not move, from fixed samples (set j: each sub-sample its own shift of the same net): the moon with its
// shadow ray, the lantern's leak, the cabin window (nwin points on the pane), the fog-sky light (nsky cosine rays).
// The beam's light goes out as a weight Lb (everything but the azimuth profile) at the lamp azimuth az.
static __device__ float3 staticLight(float3 p, float3 n, const FMaterial& m, unsigned int j, float3& Lb, float& az) {
    const float3 po = offsetRay(p, n);
    const float wrap = m.wrap;
    auto cosTerm = [&](float c) { return fmaxf(0.0f, (c + wrap) / (1.0f + wrap)); };
    float3 L = make_float3(0.0f, 0.0f, 0.0f);
    Lb = make_float3(0.0f, 0.0f, 0.0f);
    az = 0.0f;
    // moon
    {
        const float c = cosTerm(dot(n, params.moonDir));
        if (c > 0.0f && visible(po, params.moonDir, 1e5f)) L += params.moonE * (c * expf(-fogTau(p.y, params.moonDir.y, 1e6f)));
    }
    // lamp: the leak stays, the beam leaves as a weight
    {
        const float3 v = params.lampPos - p;
        const float r2 = dot(v, v), r = sqrtf(r2);
        const float3 w = v / r;
        const float c = cosTerm(dot(n, w));
        if (c > 0.0f && visible(po, w, r - 0.6f)) {
            const float k = c / r2 * expf(-fogTau(p.y, w.y, r)) * params.lampSurfK;
            L += params.lampColor * (params.lampLeak * k);
            Lb = params.lampColor * (params.lampI * lampVert(-w) * k);
            az = lampAz(-w);
        }
    }
    // cabin window: a rectangle emitting along winN
    {
        const float area = length(cross(params.winU, params.winV));
        float3 E = make_float3(0.0f, 0.0f, 0.0f);
        for (unsigned int k = 0; k < params.nwin; ++k) {
            const float2 u = net2(k, j * 3u + 1u);
            const float3 q = params.winCorner + params.winU * u.x + params.winV * u.y;
            const float3 v = q - p;
            const float r2 = dot(v, v), r = sqrtf(r2);
            const float3 w = v / r;
            const float cl = -dot(w, params.winN), c = cosTerm(dot(n, w));
            if (cl > 0.0f && c > 0.0f) {
                const float3 Ek = params.winRadiance * (cl * c * area / r2);
                if (maxc(Ek) > 1e-7f && visible(po, w, r - 0.05f)) E += Ek;
            }
        }
        L += E / float(params.nwin);
    }
    L = L * m.albedo * INV_PIf;
    Lb = Lb * m.albedo * INV_PIf;
    // the fog's own glow over the open hemisphere, occluded by cosine rays (the forest floor stays dark)
    {
        float3 Sk = make_float3(0.0f, 0.0f, 0.0f);
        for (unsigned int k = 0; k < params.nsky; ++k) {
            const float2 u = net2(k, j * 3u + 2u);
            const float3 d = sampleCosine(u.x, u.y, n);
            const float open = visible(po, d, 60.0f) ? 1.0f : 0.0f;
            Sk += fogAmbientL(d) * (open * 0.85f + 0.15f);
        }
        L += Sk / float(params.nsky) * m.albedo;
    }
    return L;
}

// =====================================================================================================
// the sea: a plane at y = 0 with a sum of wind waves (2nd-order Stokes crests), filtered by the pixel footprint
// =====================================================================================================
static __forceinline__ __device__ float3 waveNormal(float x, float z, float foot, float& sigU) {
    float gx = 0.0f, gz = 0.0f, res = 0.0f;
    const float steep = 0.050f;
    for (int k = 0; k < 40; ++k) {
        const float h1 = hashF(k * 3u + 101u), h2 = hashF(k * 3u + 102u), h3 = hashF(k * 3u + 103u);
        const float wl = expf(lerpf(-1.05f, 2.64f, h1));                 // 0.35 .. 14 m
        const float ang = 1.5f * M_PIf + (h2 - 0.5f) * 1.1f;             // travelling towards -z (the camera's shore)
        const float kx = cosf(ang), kz = sinf(ang);
        const float kk = 2.0f * M_PIf / wl;
        const float A = steep * wl / (2.0f * M_PIf) * (0.6f + 0.6f * h3);
        float om = sqrtf(9.81f * kk);
        if (params.waveLoop > 0.0f) {   // a loop: the nearest whole number of periods in waveLoop seconds (at least one)
            const float turn = 6.2831853f / params.waveLoop;
            om = fmaxf(1.0f, rintf(om / turn)) * turn;
        }
        const float ph = kk * (x * kx + z * kz) - om * params.time + 6.2831853f * hashF(k * 7u + 5u);
        const float fd = expf(-sqr(foot / (wl * 0.22f)));
        const float s = -A * kk * (sinf(ph) + 0.7f * sinf(2.0f * ph)) * fd;
        gx += s * kx;
        gz += s * kz;
        res += sqr(A * kk * fd) * 0.75f;
    }
    sigU = sqrtf(fmaxf(0.13f * 0.13f - res, 0.004f));
    return normalize(make_float3(-gx, 1.0f, -gz));
}
// Smith masking for Beckmann slopes (Walter et al. 2007): the waves hide each other at grazing angles.
static __forceinline__ __device__ float smithG1(float cosT, float sig) {
    const float c = clampf(cosT, 1e-4f, 1.0f);
    const float a = c / (sig * sqrtf(fmaxf(1.0f - c * c, 1e-8f)));
    return a >= 1.6f ? 1.0f : (3.535f * a + 2.181f * a * a) / (1.0f + 2.276f * a + 2.577f * a * a);
}
// Beckmann glint of a small light seen in the sea (unresolved wave slopes): radiance per unit irradiance.
static __forceinline__ __device__ float glint(float3 l, float3 v, float3 n, float sig, float F, float cosv) {
    const float3 h = normalize(l + v);
    const float ch = clampf(dot(h, n), 1e-3f, 1.0f);
    const float tan2 = (1.0f - ch * ch) / (ch * ch);
    const float D = expf(-tan2 / (sig * sig)) / (M_PIf * sig * sig * ch * ch * ch * ch);
    const float G = smithG1(cosv, sig) * smithG1(dot(l, n), sig);
    return D * G * F / (4.0f * cosv);
}

struct SeaPoint {
    float3 d, P, n;
    float t, sigU, F, cosv;
};
static __forceinline__ __device__ SeaPoint seaPoint(const FCamera& cam, unsigned int x, unsigned int y, unsigned int j) {
    SeaPoint s;
    s.d = subRay(cam, x, y, j);
    s.t = cam.pos.y / fmaxf(-s.d.y, 1e-6f);
    s.P = cam.pos + s.d * s.t;
    const float foot = s.t * (2.0f * cam.tanHalfY / params.height) / fmaxf(-s.d.y, 0.02f);
    s.n = waveNormal(s.P.x, s.P.z, foot, s.sigU);
    s.cosv = clampf(dot(s.n, -s.d), 1e-3f, 1.0f);
    s.F = 0.02f + 0.98f * powf(1.0f - s.cosv, 5.0f);
    return s;
}

// =====================================================================================================
// bake: the surfaces (per pixel, all S sub-samples; launched in bands of rows)
// =====================================================================================================
// The beam's weights of a pixel's sub-samples folded into two (weight, azimuth) pairs: the azimuths of one surface
// lie within a hair of each other; two pairs keep the near and the far side of a silhouette apart.
static __device__ void foldBeam(const float3* bw, const float* baz, int nb, float4& p0, float4& p1) {
    p0 = p1 = make_float4(0.0f, 0.0f, 0.0f, 0.0f);
    if (nb == 0) return;
    int a = 0;
    for (int k = 1; k < nb; ++k)
        if (lum(bw[k]) > lum(bw[a])) a = k;
    int b = a;
    float far = 0.0f;
    for (int k = 0; k < nb; ++k) {
        const float dd = fabsf(wrapPi(baz[k] - baz[a]));
        if (dd > far) { far = dd; b = k; }
    }
    float3 W0 = make_float3(0.0f, 0.0f, 0.0f), W1 = W0;
    float s0 = 0.0f, s1 = 0.0f, y0 = 0.0f, y1 = 0.0f;
    for (int k = 0; k < nb; ++k) {
        const float da = wrapPi(baz[k] - baz[a]), db = wrapPi(baz[k] - baz[b]);
        const float yk = lum(bw[k]) + 1e-30f;
        if (fabsf(da) <= fabsf(db)) { W0 += bw[k]; s0 += yk * da; y0 += yk; }
        else { W1 += bw[k]; s1 += yk * db; y1 += yk; }
    }
    p0 = make_float4(W0.x, W0.y, W0.z, baz[a] + s0 / y0);
    if (y1 > 0.0f) p1 = make_float4(W1.x, W1.y, W1.z, baz[b] + s1 / y1);
}

extern "C" __global__ void __raygen__bakeSurface() {
    const uint3 idx = optixGetLaunchIndex();
    const unsigned int x = idx.x, y = idx.y + params.bakeY0;
    if (y >= params.height) return;
    const unsigned int i = y * params.width + x;
    const FBakeView& V = params.v;
    const FCamera& cam = V.cam;
    const float3 o = cam.pos;
    const unsigned int S = params.S;
    const float invS = 1.0f / float(S);
    float3 stat = make_float3(0.0f, 0.0f, 0.0f);
    unsigned long long seaMask = 0ull;
    float3 bw[FENER_MAX_S];
    float baz[FENER_MAX_S];
    int nb = 0;
    float4 g0 = make_float4(1e30f, 0.0f, 1.0f, 0.0f);
    float bestC = 1e30f;
    for (unsigned int j = 0; j < S; ++j) {
        const float3 d = subRay(cam, x, y, j);
        const float tSea = d.y < -1e-5f ? (o.y / -d.y) : 1e30f;
        const Hit h = trace(o, d, fminf(tSea, 6.0e4f), 3u);
        float depth;
        float3 nrm = make_float3(0.0f, 1.0f, 0.0f);
        if (h.hit) {
            const FMaterial m = params.materials[h.mat];
            const float T = expf(-fogTau(o.y, d.y, h.t));
            float3 L = m.emission;
            if (m.kind == FK_DIFFUSE) {
                float3 Lb;
                float az;
                L += staticLight(h.p, h.ns, m, j, Lb, az);
                if (maxc(Lb) > 0.0f) { bw[nb] = Lb * (T * invS); baz[nb] = az; ++nb; }
            } else if (m.kind == FK_LAMP_GLASS) {   // the glazing: a base glow, and the beam when it faces the eye
                L = params.lampColor * params.lampGlassBase;
                bw[nb] = params.lampColor * (params.lampGlassK * lampVert(-d) * T * invS);
                baz[nb] = lampAz(-d);
                ++nb;
            }
            stat += (L * T + fogAmbientL(d) * (1.0f - T)) * invS;
            depth = h.t;
            nrm = h.ns;
        } else if (tSea < 1e29f) {   // the sea: drawn each frame; its fog is here
            seaMask |= 1ull << j;
            stat += fogAmbientL(d) * ((1.0f - expf(-fogTau(o.y, d.y, tSea))) * invS);
            depth = tSea;
        } else {
            stat += skyL(o, d, true) * invS;
            depth = 1e30f;
        }
        V.depth[size_t(i) * S + j] = encodeDepth(depth);
        const float cd = sqr(params.sub[j].x - 0.5f) + sqr(params.sub[j].y - 0.5f);
        if (cd < bestC) { bestC = cd; g0 = make_float4(depth, nrm.x, nrm.y, nrm.z); }
    }
    float4 p0, p1;
    foldBeam(bw, baz, nb, p0, p1);
    V.stat[i] = make_float4(stat.x, stat.y, stat.z, 0.0f);
    V.lamp[2 * size_t(i)] = p0;
    V.lamp[2 * size_t(i) + 1] = p1;
    V.sea[i] = seaMask;
    V.gdepth[i] = g0;
}

// =====================================================================================================
// bake: the fog's light that does not move, along one ray (the eye's sub-rays and the mirror's alike)
// =====================================================================================================
// The beams' fog samples: K per sub-ray at the fixed fractions u = (k + (j + 0.5) / S) / K of an equi-angular
// distribution around the ray's closest approach to the lamp (Kulla & Fajardo 2012). Over the S sub-rays the
// fractions interleave: the pixel sees S * K evenly spread samples, its footprint is covered too.
struct EquiAngular {
    float delta, D, ta, tb;
    __device__ void set(float3 o, float3 d, float3 lp, float tEnd) {
        delta = dot(lp - o, d);
        D = fmaxf(length(lp - o - d * delta), 0.05f);
        ta = atan2f(-delta, D);
        tb = atan2f(tEnd - delta, D);
    }
    __device__ float at(float u, float& pdf) const {
        const float th = lerpf(ta, tb, u);
        const float t = delta + D * tanf(th);
        pdf = D / ((tb - ta) * (D * D + sqr(t - delta)));
        return t;
    }
};

// Sub-ray j of a pixel from o along d to tEnd: the lamp's visibility of its K beam samples (bit j * K + k, gathered
// in word and stored to vis every 32 bits), the lantern's leak scattered there (added to leak, per unit lampColor),
// and the moon's single scattering from M distances drawn in proportion to sigma * transmittance (inverse of the
// optical depth by Newton; returned, per unit moonE).
static __device__ float fogRayBake(float3 o, float3 d, float tEnd, unsigned int j, unsigned int S, unsigned int K, unsigned int M,
                                   unsigned int* vis, unsigned int& word, float& leak) {
    const float3 lp = params.lampPos;
    EquiAngular ea;
    ea.set(o, d, lp, tEnd);
    for (unsigned int k = 0; k < K; ++k) {
        const unsigned int s = j * K + k;
        float pdf;
        const float t = ea.at((k + (j + 0.5f) / S) / K, pdf);
        const float3 P = o + d * t;
        const float3 v = P - lp;
        const float r = fmaxf(length(v), 0.05f);
        const float3 w = v / r;
        if (visible(P, -w, r - 0.6f)) {
            word |= 1u << (s & 31u);
            const float T = expf(-fogTau(o.y, d.y, t) - fogTau(lp.y, w.y, r));
            leak += fogSigma(P.y) * T * params.lampLeak / (r * r) * beamPhase(dot(w, -d)) / pdf;
        }
        if ((s & 31u) == 31u) { vis[s >> 5] = word; word = 0u; }
    }
    const float scat = 1.0f - expf(-fogTau(o.y, d.y, tEnd));
    if (scat <= 1e-5f || M == 0u) return 0.0f;
    const float ph = henyeyGreenstein(dot(d, params.moonDir), 0.7f) * 0.6f + 0.4f / (4.0f * M_PIf);
    float m = 0.0f;
    for (unsigned int k = 0; k < M; ++k) {
        const float u = (k + (j + 0.5f) / S) / M;
        const float tauT = -logf(1.0f - u * scat);
        float t = clampf(tauT / fmaxf(fogSigma(o.y), 1e-7f), 0.0f, tEnd);
        for (int it = 0; it < 8; ++it) {
            const float f = fogTau(o.y, d.y, t) - tauT;
            t = clampf(t - f / fmaxf(fogSigma(o.y + d.y * t), 1e-7f), 0.0f, tEnd);
        }
        const float3 P = o + d * t;
        if (visible(P, params.moonDir, 1e5f)) m += expf(-fogTau(P.y, params.moonDir.y, 1e6f));
    }
    return scat * ph * params.volMoonScale * m / float(M);
}

// =====================================================================================================
// bake: the mirror image (per pixel below the horizon; the flat sea's reflection, lit like the surfaces, and the
// fog above the water lit like the eye's: the moon's in-scatter, the leak, the beams' visibility bits)
// =====================================================================================================
// Mirror pixel (x, y), sub-ray j: the reflected direction, and where the ray from the mirrored eye comes out of the
// water (P; far out when it grazes). The bake and each frame place it identically.
static __forceinline__ __device__ float3 mirrorRay(float3 eye, unsigned int x, unsigned int y, unsigned int j, float3& P) {
    const float3 r = mirrorDir((x + params.sub[j].x) / params.mW, (y + params.sub[j].y) / params.mH);
    const float tc = fminf(-eye.y / fmaxf(r.y, 1e-6f), 3.0e4f);
    P = make_float3(eye.x + r.x * tc, 0.02f, eye.z + r.z * tc);
    return r;
}

extern "C" __global__ void __raygen__bakeMirror() {
    const uint3 idx = optixGetLaunchIndex();
    const unsigned int x = idx.x, y = idx.y + params.bakeY0;
    if (y >= params.mH) return;
    const unsigned int i = y * params.mW + x;
    const FBakeView& V = params.v;
    const float3 eye = make_float3(V.cam.pos.x, -V.cam.pos.y, V.cam.pos.z);
    const unsigned int S = params.S, K = params.nvm / S, M = params.nmm / S, NW = params.nvm >> 5;
    const float invS = 1.0f / float(S);
    float3 stat = make_float3(0.0f, 0.0f, 0.0f);
    float3 bw[FENER_MAX_S];
    float baz[FENER_MAX_S];
    int nb = 0;
    float dist = 1e30f, bestC = 1e30f, leak = 0.0f, moon = 0.0f;
    unsigned int word = 0u;
    for (unsigned int j = 0; j < S; ++j) {
        float3 P;
        const float3 r = mirrorRay(eye, x, y, j, P);
        const Hit h = trace(P, r, 2.0e4f, 1u);
        float3 L;
        float t = 1e30f;
        if (!h.hit) {
            L = skyL(P, r, false);   // the moon's disc is the sea's glint, not the mirror's
        } else {
            const FMaterial m = params.materials[h.mat];
            const float T = expf(-fogTau(P.y, r.y, h.t));
            L = m.emission;
            if (m.kind == FK_DIFFUSE) {
                float3 Lb;
                float az;
                L += staticLight(h.p, h.ns, m, j, Lb, az);
                if (maxc(Lb) > 0.0f) { bw[nb] = Lb * (T * invS); baz[nb] = az; ++nb; }
            }
            L = L * T + fogAmbientL(r) * (1.0f - T);
            t = h.t;
        }
        stat += L * invS;
        // the fog above the water along r, to the distance each frame decodes
        const unsigned short code = encodeDepth(t);
        V.mdepth[size_t(i) * S + j] = code;
        moon += fogRayBake(P, r, fminf(decodeDepth(code), 3.0e4f), j, S, K, M, V.mvis + size_t(i) * NW, word, leak);
        const float cd = sqr(params.sub[j].x - 0.5f) + sqr(params.sub[j].y - 0.5f);
        if (cd < bestC) { bestC = cd; dist = t; }
    }
    stat += params.moonE * (moon * invS);
    float4 p0, p1;
    foldBeam(bw, baz, nb, p0, p1);
    V.mstat[i] = make_float4(stat.x, stat.y, stat.z, dist);
    V.mlamp[2 * size_t(i)] = p0;
    V.mlamp[2 * size_t(i) + 1] = p1;
    V.mleak[i] = leak * params.volBeamScale / float(params.nvm);
}

// =====================================================================================================
// bake: the fog (per pixel; after bakeSurface, which leaves the sub-samples' distances)
// =====================================================================================================
extern "C" __global__ void __raygen__bakeVolume() {
    const uint3 idx = optixGetLaunchIndex();
    const unsigned int x = idx.x, y = idx.y + params.bakeY0;
    if (y >= params.height) return;
    const unsigned int i = y * params.width + x;
    const FBakeView& V = params.v;
    const FCamera& cam = V.cam;
    const unsigned int S = params.S, K = params.nv / S, M = params.nm / S, NW = params.nv >> 5;
    float leak = 0.0f, moon = 0.0f;
    unsigned int word = 0u;
    for (unsigned int j = 0; j < S; ++j) {
        const float3 d = subRay(cam, x, y, j);
        const float tEnd = fminf(decodeDepth(V.depth[size_t(i) * S + j]), 3.0e4f);
        moon += fogRayBake(cam.pos, d, tEnd, j, S, K, M, V.vis + size_t(i) * NW, word, leak);
    }
    V.leak[i] = leak * params.volBeamScale / float(params.nv);
    V.stat[i].w = moon / float(S);
}

// =====================================================================================================
// each frame: the sea
// =====================================================================================================
// The beams in the fog along sub-ray j (from o along d to tEnd), from its K baked visibility bits: arithmetic only.
// The beams' horizontal axis and the wedges either side are the frame's (beamAxis).
struct BeamAxis {
    float eX, eZ, tw;
};
static __forceinline__ __device__ BeamAxis beamAxis() {
    BeamAxis b;
    b.eX = -sinf(params.lampPhi);   // the first beam's horizontal axis
    b.eZ = -cosf(params.lampPhi);
    b.tw = tanf(4.0f * params.beamW);   // the wedges' half width: 4 beam widths (exp(-16))
    return b;
}
static __device__ float beamRay(const BeamAxis& ax, float3 o, float3 d, float tEnd, unsigned int j, unsigned int S, unsigned int K,
                                const unsigned int* vis) {
    const float3 lp = params.lampPos;
    const float invW = 1.0f / params.beamW;
    EquiAngular ea;
    ea.set(o, d, lp, tEnd);
    // the sample's horizontal offset from the lamp, across and along the beams' axis: linear in t
    const float qx = o.x - lp.x, qz = o.z - lp.z;
    const float c0 = qx * ax.eZ - qz * ax.eX, s0 = qx * ax.eX + qz * ax.eZ;
    const float c1 = d.x * ax.eZ - d.z * ax.eX, s1 = d.x * ax.eX + d.z * ax.eZ;
    float sum = 0.0f;
    for (unsigned int k = 0; k < K; ++k) {
        const float th = lerpf(ea.ta, ea.tb, (k + (j + 0.5f) / S) / K);
        const float t = ea.delta + ea.D * tanf(th);
        const float across = c0 + c1 * t, along = s0 + s1 * t;
        if (fabsf(across) > ax.tw * fabsf(along)) continue;   // outside both beams' wedges
        const unsigned int s = j * K + k;
        if (!((vis[s >> 5] >> (s & 31u)) & 1u)) continue;
        const float3 P = o + d * t;
        const float3 v = P - lp;
        const float r = fmaxf(length(v), 0.05f);
        const float3 w = v / r;
        const float a = atan2f(fabsf(across), fabsf(along)) * invW;   // the angle to the nearer beam's axis
        const float I = params.lampI * expf(-a * a) * lampVert(w);
        const float pdf = ea.D / ((ea.tb - ea.ta) * (ea.D * ea.D + sqr(t - ea.delta)));
        const float T = expf(-fogTau(o.y, d.y, t) - fogTau(lp.y, w.y, r));
        sum += fogSigma(P.y) * T * I / (r * r) * beamPhase(dot(w, -d)) / pdf;
    }
    return sum;
}
// art: the soft ceiling on the in-scattered beam (INSIDE clamps its fog likewise); the eye's fog and the mirror's
static __forceinline__ __device__ float3 beamCap(float3 Lf) {
    const float Y = lum(Lf);
    return Y > 0.0f ? Lf * (1.0f / (1.0f + Y / params.volBeamCap)) : Lf;
}

extern "C" __global__ void __raygen__mirror() {
    const uint3 idx = optixGetLaunchIndex();
    const unsigned int x = idx.x, y = idx.y, i = y * params.mW + x;
    const FBakeView& V = params.v;
    const float4 m = V.mstat[i];
    float3 c = f3(m);
    for (int k = 0; k < 2; ++k) {
        const float4 b = V.mlamp[2 * size_t(i) + k];
        if (b.x + b.y + b.z > 0.0f) c += f3(b) * lampAzProfile(b.w);
    }
    // the beams in the fog above the water, as the eye sees them in the fog in front of it
    {
        const float3 eye = make_float3(V.cam.pos.x, -V.cam.pos.y, V.cam.pos.z);
        const unsigned int S = params.S, K = params.nvm / S, NW = params.nvm >> 5;
        const unsigned int* vis = V.mvis + size_t(i) * NW;
        const unsigned short* dep = V.mdepth + size_t(i) * S;
        const BeamAxis ax = beamAxis();
        float sum = 0.0f;
        for (unsigned int j = 0; j < S; ++j) {
            float3 P;
            const float3 r = mirrorRay(eye, x, y, j, P);
            sum += beamRay(ax, P, r, fminf(decodeDepth(dep[j]), 3.0e4f), j, S, K, vis);
        }
        c += beamCap(params.lampColor * (sum * params.volBeamScale / float(params.nvm) + V.mleak[i]));
    }
    params.mirrorL[i] = make_float4(c.x, c.y, c.z, m.w);
}

// What a wave at P reflects along r: the mirror image at the point the flat reflection reaches (its distance L0 along
// r), seen from the mirrored eye.
static __forceinline__ __device__ float3 mirrorLookup(float3 eye, float3 P, float3 r, float L0) {
    const float3 v = L0 < 1e29f ? normalize(P + r * L0 - eye) : r;
    float2 px = mirrorPixel(v);
    px.x = clampf(px.x, 0.5f, params.mW - 0.5f);
    px.y = clampf(px.y, 0.5f, params.mH - 0.5f);
    return f3(bilinear(params.mirrorL, int(params.mW), int(params.mH), px.x, px.y));
}

extern "C" __global__ void __raygen__sea() {
    const uint3 idx = optixGetLaunchIndex();
    const unsigned int x = idx.x, y = idx.y, i = y * params.width + x;
    const unsigned long long mask = params.v.sea[i];
    if (!mask) { params.seaL[i] = make_float4(0.0f, 0.0f, 0.0f, 0.0f); return; }
    const FCamera& cam = params.v.cam;
    const float3 o = cam.pos, eye = make_float3(o.x, -o.y, o.z);
    const unsigned int S = params.S;
    const float3 wc = params.winCorner + (params.winU + params.winV) * 0.5f;
    const float winArea = length(cross(params.winU, params.winV));
    float3 acc = make_float3(0.0f, 0.0f, 0.0f);
    for (unsigned int j = 0; j < S; ++j) {
        if (!((mask >> j) & 1ull)) continue;
        const SeaPoint s = seaPoint(cam, x, y, j);
        const float3 v = -s.d;
        float3 r = reflect3(s.d, s.n);
        r.y = fabsf(r.y) + 1e-4f;
        r = normalize(r);
        // the flat reflection's distance: the mirror image's, along the flat reflected ray (nearest pixel)
        const float2 pf = mirrorPixel(make_float3(s.d.x, -s.d.y, s.d.z));
        const unsigned int fx = min(unsigned(fmaxf(pf.x, 0.0f)), params.mW - 1), fy = min(unsigned(fmaxf(pf.y, 0.0f)), params.mH - 1);
        const float L0 = params.mirrorL[fy * params.mW + fx].w;
        float3 L = mirrorLookup(eye, s.P, r, L0) * s.F + params.waterDeep * (1.0f - s.F);
        // glints of the small lights: moon, lamp, window
        L += params.moonDisc * (glint(params.moonDir, v, s.n, s.sigU, s.F, s.cosv) * (1.0f - params.moonCosMax) * 2.0f * M_PIf * params.moonGlintK);
        {
            const float3 vl = params.lampPos - s.P;
            const float rl = length(vl);
            const float3 wl = vl / rl;
            const float E = lampIntensity(-wl, true) / (rl * rl) * expf(-fogTau(s.P.y, wl.y, rl)) * params.lampSurfK;
            L += params.lampColor * (E * glint(wl, v, s.n, s.sigU, s.F, s.cosv));
        }
        {
            const float3 vw = wc - s.P;
            const float rw = length(vw);
            const float3 ww = vw / rw;
            const float E = fmaxf(-dot(ww, params.winN), 0.0f) * winArea / (rw * rw);
            L += params.winRadiance * (E * glint(ww, v, s.n, s.sigU, s.F, s.cosv) * expf(-fogTau(s.P.y, ww.y, rw)));
        }
        acc += L * expf(-fogTau(o.y, s.d.y, s.t));
    }
    acc = acc / float(S);
    params.seaL[i] = make_float4(acc.x, acc.y, acc.z, 0.0f);
}

// =====================================================================================================
// each frame: the beams in the fog, from the baked visibility bits (arithmetic only, no rays)
// =====================================================================================================
static __device__ float beamFog(unsigned int x, unsigned int y, unsigned int i) {
    const FBakeView& V = params.v;
    const FCamera& cam = V.cam;
    const unsigned int S = params.S, K = params.nv / S, NW = params.nv >> 5;
    const unsigned int* vis = V.vis + size_t(i) * NW;
    const unsigned short* dep = V.depth + size_t(i) * S;
    const BeamAxis ax = beamAxis();
    float sum = 0.0f;
    for (unsigned int j = 0; j < S; ++j)
        sum += beamRay(ax, cam.pos, subRay(cam, x, y, j), fminf(decodeDepth(dep[j]), 3.0e4f), j, S, K, vis);
    return sum * params.volBeamScale / float(params.nv);
}

// =====================================================================================================
// each frame: everything into one image
// =====================================================================================================
extern "C" __global__ void __raygen__compose() {
    const uint3 idx = optixGetLaunchIndex();
    const unsigned int x = idx.x, y = idx.y, i = y * params.width + x;
    const FBakeView& V = params.v;
    const float4 st = V.stat[i];
    float3 surf = f3(st) + f3(params.seaL[i]);
    for (int c = 0; c < 2; ++c) {
        const float4 b = V.lamp[2 * size_t(i) + c];
        if (b.x + b.y + b.z > 0.0f) surf += f3(b) * lampAzProfile(b.w);
    }
    const float3 fog = params.moonE * st.w + beamCap(params.lampColor * (beamFog(x, y, i) + V.leak[i]));
    float3 c = params.view == 1 ? surf : params.view == 2 ? fog : surf + fog;
    c = fmaxf3(c, make_float3(0.0f, 0.0f, 0.0f));
    params.hdr[i] = make_float4(c.x, c.y, c.z, 1.0f);
    // the narrow glow's source: only what is really bright (the lamp, the window, the moon)
    const float Y = lum(c) * V.exposure;
    const float k = smoothstepf(params.glowThreshold, params.glowThreshold * 3.0f, Y);
    params.emissive[i] = make_float4(c.x * k, c.y * k, c.z * k, 1.0f);
}

// =====================================================================================================
// final: glows, vignette, filmic curve, grade, dither
// =====================================================================================================
static __forceinline__ __device__ float3 acesFit(float3 x) {
    const float a = 2.51f, b = 0.03f, c = 2.43f, d = 0.59f, e = 0.14f;
    return make_float3(saturate((x.x * (a * x.x + b)) / (x.x * (c * x.x + d) + e)), saturate((x.y * (a * x.y + b)) / (x.y * (c * x.y + d) + e)),
                       saturate((x.z * (a * x.z + b)) / (x.z * (c * x.z + d) + e)));
}
static __forceinline__ __device__ float srgbEncode(float x) {
    x = saturate(x);
    return x <= 0.0031308f ? 12.92f * x : 1.055f * powf(x, 1.0f / 2.4f) - 0.055f;
}

extern "C" __global__ void __raygen__final() {
    const uint3 idx = optixGetLaunchIndex();
    const int W = int(params.width), H = int(params.height);
    const unsigned int i = idx.y * params.width + idx.x;
    float3 c;
    if (params.view == 3) {
        const float z = params.v.gdepth[i].x;
        const float v = z > 1e29f ? 1.0f : saturate(logf(1.0f + z) / logf(1.0f + 3.0e4f));
        c = make_float3(v, v, v);
    } else if (params.view == 4) {
        const float4 g = params.v.gdepth[i];
        c = make_float3(g.y * 0.5f + 0.5f, g.z * 0.5f + 0.5f, g.w * 0.5f + 0.5f);
    } else {
        float3 hdr = f3(params.hdr[i]);
        const float hx = (idx.x + 0.5f) * 0.5f, hy = (idx.y + 0.5f) * 0.5f;
        if (params.glowWide) hdr = hdr * (1.0f - params.glowWideK) + f3(bilinear(params.glowWide, W / 2, H / 2, hx, hy)) * params.glowWideK;
        if (params.glowNarrow) hdr += f3(bilinear(params.glowNarrow, W / 2, H / 2, hx, hy)) * params.glowNarrowK;
        const float u = (idx.x + 0.5f) / W - 0.5f, v = (idx.y + 0.5f) / H - 0.5f;
        const float r2 = (u * u) * 4.0f + (v * v) * 4.0f;
        hdr = hdr * (1.0f - params.vignette * smoothstepf(0.3f, 2.0f, r2));
        c = acesFit(hdr * params.v.exposure);
        c = c + make_float3(0.004f, 0.006f, 0.009f) * (make_float3(1.0f, 1.0f, 1.0f) - c);   // cool lift in the blacks
    }
    // sRGB + TPDF dither from a fixed blue-noise tile (the same every frame: no crawling grain)
    const float n = blueFixed(idx.x, idx.y, 7u) + blueFixed(idx.x, idx.y, 9u) - 1.0f;
    const float r = fminf(fmaxf(srgbEncode(c.x) * 255.0f + 0.5f + n, 0.0f), 255.0f);
    const float g = fminf(fmaxf(srgbEncode(c.y) * 255.0f + 0.5f + n, 0.0f), 255.0f);
    const float b = fminf(fmaxf(srgbEncode(c.z) * 255.0f + 0.5f + n, 0.0f), 255.0f);
    params.output[i] = make_uchar4((unsigned char)r, (unsigned char)g, (unsigned char)b, 255);
}
