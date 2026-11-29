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
    return params.fogRho0 * expf(-fmaxf(y, -20.0f) / params.fogH) + params.fogGround * expf(-fmaxf(y, -5.0f) / params.fogGroundH) +
           params.fogHaze * expf(-fmaxf(y, -20.0f) / params.fogHazeH);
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
    // the haze thins with height (fog.haze_height): distance pales the far ranges, looking up the night shows through
    return params.fogRho0 * h + params.fogHaze * expLayer(y0, dy, fminf(t, 2.0e5f), params.fogHazeH);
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
    // the aureole (art): the moon's light in a high thin haze, behind everything: the ridges below it stand out as edges
    L += params.moonE * (params.moonAureole * henyeyGreenstein(c, params.moonAureoleG));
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
    float3 albedo;      // the material's, times its texture's luminance pattern (a modelled tree)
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

// The modelled trees' needle cards are cut by their alpha maps in every ray (REVIZYON §9.3). A ray carries a cone
// (its width at t = 0 and its spread, metres and radians) for the texture's level of detail, and its role: a shadow ray
// multiplies the light each card lets through over the cone's footprint; one of a pixel's S sub-samples stops on a card
// in proportion to the card's coverage over the pixel (alpha to coverage, thresholds stratified over the S). The camera
// and the trees never move, so whatever this decides is baked once: nothing cut can flicker by itself.
#define FRAY_SHADOW 0x80000000u
#define FRAY_SAMPLE(k, n) (((unsigned int)(k) & 0xFFu) | (((unsigned int)(n) & 0xFFu) << 8))

static __forceinline__ __device__ float2 baryUV(const float2* uv, uint3 tri, float2 b) {
    const float b0 = 1.0f - b.x - b.y;
    return uv[tri.x] * b0 + uv[tri.y] * b.x + uv[tri.z] * b.y;
}
// the level of detail of a texture over a triangle for a cone of width w (world metres) at the hit: the ray cones of
// Akenine-Möller et al. (2019), with the triangle's own texel density (Orman's)
static __forceinline__ __device__ float coneLod(float3 p0, float3 p1, float3 p2, float2 t0, float2 t1, float2 t2, float scale,
                                                float texelArea, float width, float cosTheta) {
    const float worldArea = 0.5f * length(cross(p1 - p0, p2 - p0)) * scale * scale;
    const float2 a = t1 - t0, b = t2 - t0;
    const float uvArea = 0.5f * fabsf(a.x * b.y - a.y * b.x) * texelArea;
    if (worldArea <= 0.0f || uvArea <= 0.0f) return 0.0f;
    return 0.5f * log2f(uvArea / worldArea) + log2f(fmaxf(width, 1e-6f) / fmaxf(cosTheta, 0.2f));
}

extern "C" __global__ void __anyhit__alpha() {
    const unsigned int ii = optixGetInstanceIndex(), prim = optixGetPrimitiveIndex();
    const FInstance& in = params.instances[ii];
    const FMesh& g = params.meshes[in.mesh];
    const FMaterial& m = params.materials[g.mat[prim]];
    if (!m.alphaTex) return;   // bark, dead branches: opaque
    const uint3 tri = g.idx[prim];
    const float2 t0 = g.uv[tri.x], t1 = g.uv[tri.y], t2 = g.uv[tri.z];
    const float2 uv = baryUV(g.uv, tri, optixGetTriangleBarycentrics());
    const float width = __uint_as_float(optixGetPayload_0()) + optixGetRayTmax() * __uint_as_float(optixGetPayload_1());
    const float lod = coneLod(g.pos[tri.x], g.pos[tri.y], g.pos[tri.z], t0, t1, t2, in.scale, m.texelArea, width, 1.0f);
    const float a = tex2DLod<float>(cudaTextureObject_t(m.alphaTex), uv.x, uv.y, fmaxf(lod, 0.0f));
    // level 0 is the card's own cut; from level 1 on a texel holds the share of its footprint the needles cover
    const float far = saturate(lod);
    const unsigned int info = optixGetPayload_2();
    if (info & FRAY_SHADOW) {
        const float cov = far * a + (1.0f - far) * saturate((a - m.alphaCutoff) * 4.0f + 0.5f);
        const float T = __uint_as_float(optixGetPayload_3()) * (1.0f - cov);
        if (T < 0.03f) optixTerminateRay();   // (accepts this hit: the light is all but gone)
        optixSetPayload_3(__float_as_uint(T));
        optixIgnoreIntersection();
    }
    const unsigned int n = (info >> 8) & 0xFFu;
    if (n > 0u && far > 0.0f) {
        // the coverage over the whole pixel: every sub-sample reads nearly the same, and the share that stops is it
        const float ac = tex2DLod<float>(cudaTextureObject_t(m.alphaTex), uv.x, uv.y, fmaxf(lod + params.covBias, 0.0f));
        const unsigned int hs = hashU32(ii * 0x9E3779B9u ^ (prim + 1u) * 0x85EBCA6Bu);
        const float tk = fracf((float(info & 0xFFu) + 0.5f) / float(n) + float(hs >> 8) * (1.0f / 16777216.0f));
        const float v = a + (ac - a) * far, cut = m.alphaCutoff + (tk - m.alphaCutoff) * far;
        if (v < cut) optixIgnoreIntersection();
        return;
    }
    if (a < m.alphaCutoff) optixIgnoreIntersection();
}

// Visibility masks: 1 everything that blocks light, 2 camera-only things (the lantern glass, the window pane).
// role FRAY_SAMPLE(j, S): sub-sample j of S; width0 and spread: the ray's cone.
static __forceinline__ __device__ Hit trace(float3 o, float3 d, float tmax, unsigned int mask, float width0, float spread, unsigned int role) {
    unsigned int p0 = __float_as_uint(width0), p1 = __float_as_uint(spread), p2 = role, p3 = 0u;
    optixTraverse(params.handle, o, d, 0.0f, tmax, 0.0f, OptixVisibilityMask(mask), OPTIX_RAY_FLAG_NONE, 0, 1, 0, p0, p1, p2, p3);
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
    const FMaterial& mt = params.materials[h.mat];
    h.albedo = mt.albedo;
    if (mt.albedoTex && m.uv) {   // the texture's luminance pattern over the material's own colour (no green)
        const float2 uv = baryUV(m.uv, tri, b);
        const float lod = coneLod(v0, v1, v2, m.uv[tri.x], m.uv[tri.y], m.uv[tri.z], in.scale, mt.texelArea, width0 + h.t * spread,
                                  fabsf(dot(h.ng, d)));
        const float4 c = tex2DLod<float4>(cudaTextureObject_t(mt.albedoTex), uv.x, uv.y, fmaxf(lod, 0.0f));
        h.albedo = mt.albedo * (lum(make_float3(c.x, c.y, c.z)) * mt.lumK);
    }
    return h;
}
// The light let through from o along d to tmax (0 .. 1): anything solid stops it, a needle card lets through its
// uncovered share over the ray's cone (width0 at o, widening by spread: the light's own size), so a shadow through a
// crown is a smooth fraction, not a pattern of needle-sized holes the turning beam would read differently each frame.
static __forceinline__ __device__ float through(float3 o, float3 d, float tmax, float width0, float spread) {
    unsigned int p0 = __float_as_uint(width0), p1 = __float_as_uint(fmaxf(spread, 0.0f)), p2 = FRAY_SHADOW, p3 = __float_as_uint(1.0f);
    optixTraverse(params.handle, o, d, 0.0f, tmax, 0.0f, OptixVisibilityMask(1u), OPTIX_RAY_FLAG_TERMINATE_ON_FIRST_HIT, 0, 1, 0, p0, p1, p2,
                  p3);
    return optixHitObjectIsHit() ? 0.0f : __uint_as_float(p3);
}
// a fixed threshold in [0, 1) for a baked visibility bit: the golden-ratio sequence over the bits' order, offset per
// pixel by a fixed blue noise (k: the dimension)
static __forceinline__ __device__ float bitThreshold(unsigned int s, unsigned int x, unsigned int y, unsigned int k) {
    return fracf((float(s) + 0.5f) * 0.6180340f + blueFixed(x, y, k));
}

// =====================================================================================================
// light on a diffuse surface
// =====================================================================================================
// The far mountains' albedo (art): dark rock, and snow on gentle ground above a line that wanders with a soft noise;
// per point from the smooth normal, so its edges follow the slopes and not the mesh's cells.
static __forceinline__ __device__ float3 farAlbedo(float3 p, float3 n, float3 rock) {
    const float line = params.snowFrom + params.snowVar * (2.0f * fbm(p.x / params.snowScale, p.z / params.snowScale, 3) - 1.0f);
    const float s = smoothstepf(line - params.snowFade, line + params.snowFade, p.y) * smoothstepf(params.snowNy0, params.snowNy1, n.y);
    return rock + (params.farSnow - rock) * s;
}

// What does not move, from fixed samples (set j: each sub-sample its own shift of the same net): the moon with its
// shadow ray, the lantern's leak, the cabin window (nwin points on the pane), the fog-sky light (nsky cosine rays).
// The beam's light goes out as a weight Lb (everything but the azimuth profile) at the lamp azimuth az. albedo: the
// hit's (Hit.albedo); w0: the footprint of the point (its shadow rays' cones start that wide). The far mountains
// (m.far > 0) get their snow, a long-reach sky light and the optional key (art: the moon is behind them).
static __device__ float3 staticLight(float3 p, float3 n, float3 ng, const FMaterial& m, float3 albedo, float w0, unsigned int j, float3& Lb,
                                     float& az) {
    const float3 po = offsetRay(p, n);
    const bool far = m.far > 0.0f;
    if (far) albedo = farAlbedo(p, n, albedo);
    // a needle card is lit from behind (the moon faces the camera): its shadow rays leave from the light's side, or
    // every card would shadow itself and the wrap would never let the moon through a crown's rim
    const bool card = m.alphaTex != 0ull;
    auto from = [&](float3 l) { return card ? offsetRay(p, dot(ng, l) >= 0.0f ? ng : -ng) : po; };
    const float wrap = m.wrap;
    auto cosTerm = [&](float c) { return fmaxf(0.0f, (c + wrap) / (1.0f + wrap)); };
    float3 L = make_float3(0.0f, 0.0f, 0.0f);
    Lb = make_float3(0.0f, 0.0f, 0.0f);
    az = 0.0f;
    // moon
    {
        const float c = cosTerm(dot(n, params.moonDir));
        if (c > 0.0f) {
            const float sm = sqrtf(fmaxf(0.0f, 1.0f - params.moonCosMax * params.moonCosMax)) / params.moonCosMax;
            const float T = through(from(params.moonDir), params.moonDir, 1e5f, w0, sm);
            L += params.moonE * (c * T * expf(-fogTau(p.y, params.moonDir.y, 1e6f)));
        }
    }
    // the far mountains' key (art): a soft light from above, one direction per sub-sample over its cone
    if (far && params.farKeyK > 0.0f) {
        const float2 u = net2(j, 41u);
        const float r = params.farKeySoft * sqrtf(u.x), ph = 2.0f * M_PIf * u.y;
        const Frame f = Frame::from(params.farKeyDir);
        const float3 l = normalize(f.toWorld(make_float3(r * cosf(ph), r * sinf(ph), 1.0f)));
        const float c = dot(n, l);
        if (c > 0.0f) L += params.moonE * (params.farKeyK * c * through(po, l, 3e4f, w0, 0.0f) * expf(-fogTau(p.y, l.y, 1e6f)));
    }
    // lamp: the leak stays, the beam leaves as a weight
    {
        const float3 v = params.lampPos - p;
        const float r2 = dot(v, v), r = sqrtf(r2);
        const float3 w = v / r;
        const float c = cosTerm(dot(n, w));
        if (c > 0.0f) {
            const float T = through(from(w), w, r - params.lampClear, w0, (params.lampConeR - w0) / r);
            if (T > 0.0f) {
                const float k = c * T / r2 * expf(-fogTau(p.y, w.y, r)) * params.lampSurfK;
                L += params.lampColor * (params.lampLeak * k);
                Lb = params.lampColor * (params.lampI * lampVert(-w) * k);
                az = lampAz(-w);
            }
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
                if (maxc(Ek) > 1e-7f) E += Ek * through(from(w), w, r - 0.05f, w0, (0.5f - w0) / r);
            }
        }
        L += E / float(params.nwin);
    }
    L = L * albedo * INV_PIf;
    Lb = Lb * albedo * INV_PIf;
    // the fog's own glow over the open hemisphere, occluded by cosine rays (the forest floor stays dark; on the far
    // mountains over a long reach and with no floor: their gullies and cirques dark, their shoulders open)
    {
        const float reach = far ? params.farAoM : 60.0f, open0 = far ? 0.0f : 0.15f;
        float3 Sk = make_float3(0.0f, 0.0f, 0.0f);
        for (unsigned int k = 0; k < params.nsky; ++k) {
            const float2 u = net2(k, j * 3u + 2u);
            const float3 d = sampleCosine(u.x, u.y, n);
            const float open = through(from(d), d, reach, w0, 0.5f);
            Sk += fogAmbientL(d) * (open * (1.0f - open0) + open0);
        }
        L += Sk / float(params.nsky) * albedo * (far ? m.far : 1.0f);
    }
    return L;
}

// =====================================================================================================
// the sea's glints: masking of the wave facets (the waves themselves are fener_sea.cu's; read each frame below)
// =====================================================================================================
// Smith masking for Beckmann slopes (Walter et al. 2007): the waves hide each other at grazing angles.
static __forceinline__ __device__ float smithG1(float cosT, float sig) {
    const float c = clampf(cosT, 1e-4f, 1.0f);
    const float a = c / (sig * sqrtf(fmaxf(1.0f - c * c, 1e-8f)));
    return a >= 1.6f ? 1.0f : (3.535f * a + 2.181f * a * a) / (1.0f + 2.276f * a + 2.577f * a * a);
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
    unsigned long long seaMask = 0ull, visMoon = 0ull, visLamp = 0ull, visWin = 0ull;
    const float3 wc = params.winCorner + (params.winU + params.winV) * 0.5f;
    float3 bw[FENER_MAX_S];
    float baz[FENER_MAX_S];
    int nb = 0;
    float4 g0 = make_float4(1e30f, 0.0f, 1.0f, 0.0f);
    float bestC = 1e30f;
    // a sub-sample's cone: the pixel's angle shared by the S sub-samples
    const float pixA = 2.0f * cam.tanHalfY / float(params.height), spread = pixA * rsqrtf(float(S));
    for (unsigned int j = 0; j < S; ++j) {
        const float3 d = subRay(cam, x, y, j);
        const float tSea = d.y < -1e-5f ? (o.y / -d.y) : 1e30f;
        const Hit h = trace(o, d, fminf(tSea, 6.0e4f), 3u, 0.0f, spread, FRAY_SAMPLE(j, S));
        float depth;
        float3 nrm = make_float3(0.0f, 1.0f, 0.0f);
        if (h.hit) {
            const FMaterial m = params.materials[h.mat];
            const float T = expf(-fogTau(o.y, d.y, h.t));
            float3 L = m.emission;
            if (m.kind == FK_DIFFUSE) {
                float3 Lb;
                float az;
                L += staticLight(h.p, h.ns, h.ng, m, h.albedo, h.t * spread, j, Lb, az);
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
        } else if (tSea < 1e29f) {   // the sea: drawn each frame; its fog is here, and which small lights it sees
            seaMask |= 1ull << j;
            stat += fogAmbientL(d) * ((1.0f - expf(-fogTau(o.y, d.y, tSea))) * invS);
            depth = tSea;
            const float3 P = make_float3(o.x + d.x * tSea, 0.02f, o.z + d.z * tSea);
            // through a crown a light is a fraction: bit j holds it against a threshold stratified over the S
            const float w0 = tSea * spread, th = bitThreshold(j, x, y, 14u);
            const float sm = sqrtf(fmaxf(0.0f, 1.0f - params.moonCosMax * params.moonCosMax)) / params.moonCosMax;
            if (through(P, params.moonDir, 1e5f, w0, sm) > th) visMoon |= 1ull << j;
            const float3 vl = params.lampPos - P, vw = wc - P;
            const float rl = length(vl), rw = length(vw);
            // the streak reflects the whole glazing (2.4 m in radius): stop outside the mullions and the low wall,
            // which hide only slivers of it (one mullion faces shot A and hid the lamp from all the water between)
            if (through(P, vl / rl, rl - params.lampClear, w0, (2.4f - w0) / rl) > th) visLamp |= 1ull << j;
            if (through(P, vw / rw, rw - 0.05f, w0, (0.5f - w0) / rw) > th) visWin |= 1ull << j;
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
    V.seaVis[3 * size_t(i)] = visMoon;
    V.seaVis[3 * size_t(i) + 1] = visLamp;
    V.seaVis[3 * size_t(i) + 2] = visWin;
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
// optical depth by Newton; returned, per unit moonE). (px, py): the pixel (its fixed thresholds); pixA: its angle
// (a sample's shadow cone starts as wide as the pixel there). A crown lets a fraction of the lamp through: a sample's
// bit holds it against a threshold stratified along the ray (k-major: the samples a beam's wedge picks, a run of k, are
// stratified among themselves), so the share of lit samples in a wedge is the light let through.
static __device__ float fogRayBake(float3 o, float3 d, float tEnd, unsigned int j, unsigned int S, unsigned int K, unsigned int M,
                                   unsigned int* vis, unsigned int& word, float& leak, unsigned int px, unsigned int py, float pixA,
                                   float w00 = 0.0f) {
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
        const float w0 = w00 + t * pixA;
        const float Tl = through(P, -w, r - params.lampClear, w0, (params.lampConeR - w0) / r);
        if (Tl > 0.0f) {
            if (Tl > bitThreshold(k * S + j, px, py, 13u)) word |= 1u << (s & 31u);
            const float T = expf(-fogTau(o.y, d.y, t) - fogTau(lp.y, w.y, r));
            leak += fogSigma(P.y) * T * Tl * params.lampLeak / (r * r) * beamPhase(dot(w, -d)) / pdf;
        }
        if ((s & 31u) == 31u) { vis[s >> 5] = word; word = 0u; }
    }
    const float scat = 1.0f - expf(-fogTau(o.y, d.y, tEnd));
    if (scat <= 1e-5f || M == 0u) return 0.0f;
    const float cm = dot(d, params.moonDir);
    const float ph = henyeyGreenstein(cm, 0.7f) * 0.6f + 0.4f / (4.0f * M_PIf);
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
        const float sm = sqrtf(fmaxf(0.0f, 1.0f - params.moonCosMax * params.moonCosMax)) / params.moonCosMax;
        const float Tm = through(P, params.moonDir, 1e5f, w00 + t * pixA, sm);
        if (Tm > 0.0f) m += Tm * expf(-fogTau(P.y, params.moonDir.y, 1e6f));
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
    // a mirror pixel's angle (azimuth step, or the elevation step of its row: rows crowd near the horizon); a
    // sub-ray's cone is its share of it, from the mirrored eye
    const float mpix = fmaxf(2.0f * V.mAzHalf / float(params.mW), 2.0f * params.mElMax * ((y + 0.5f) / float(params.mH)) / float(params.mH));
    const float mspread = mpix * rsqrtf(float(S));
    for (unsigned int j = 0; j < S; ++j) {
        float3 P;
        const float3 r = mirrorRay(eye, x, y, j, P);
        const float tc = length(P - eye);
        const Hit h = trace(P, r, 2.0e4f, 1u, tc * mspread, mspread, FRAY_SAMPLE(j, S));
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
                L += staticLight(h.p, h.ns, h.ng, m, h.albedo, (tc + h.t) * mspread, j, Lb, az);
                if (maxc(Lb) > 0.0f) { bw[nb] = Lb * (T * invS); baz[nb] = az; ++nb; }
            }
            L = L * T + fogAmbientL(r) * (1.0f - T);
            t = h.t;
        }
        stat += L * invS;
        // the fog above the water along r, to the distance each frame decodes
        const unsigned short code = encodeDepth(t);
        V.mdepth[size_t(i) * S + j] = code;
        moon += fogRayBake(P, r, fminf(decodeDepth(code), 3.0e4f), j, S, K, M, V.mvis + size_t(i) * NW, word, leak, x, y, mpix, tc * mpix);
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
    const float pixA = 2.0f * cam.tanHalfY / float(params.height);
    for (unsigned int j = 0; j < S; ++j) {
        const float3 d = subRay(cam, x, y, j);
        const float tEnd = fminf(decodeDepth(V.depth[size_t(i) * S + j]), 3.0e4f);
        moon += fogRayBake(cam.pos, d, tEnd, j, S, K, M, V.vis + size_t(i) * NW, word, leak, x, y, pixA);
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

// =====================================================================================================
// each frame: the sea. Tessendorf's waves in cascades (fener_sea.cu), read as LEAN moments over each sub-sample's
// footprint on the water: their mean slope tilts the reflection; the slopes the footprint cannot resolve widen it
// (the mirror image's pyramid) and spread the small lights' glints (a Gaussian in slope space). REVIZYON §8 B, C.
// =====================================================================================================
struct SeaSlopes {
    float mx, mz;              // the footprint's mean slope (dh/dx, dh/dz of the displaced surface)
    float cxx, czz, cxz;       // the covariance of the slopes in it: what the footprint does not resolve
};
// art: static calm streaks (slicks: the short waves damped, the water glassy), stretched along the wind (-z); each
// octave fades to its mean where the footprint outgrows it. A factor on the short waves' slopes.
static __forceinline__ __device__ float seaSlick(float x, float z, float foot) {
    float s = 0.0f, n = 0.0f, a = 1.0f, L = params.seaSlickScale;
    for (int k = 0; k < 3; ++k) {
        const float f = expf(-sqr(foot / (0.35f * L)));
        s += a * lerpf(0.5f, vnoise(x / L + 31.7f * k, z / (2.5f * L) + 7.3f * k), f);
        n += a;
        a *= 0.5f;
        L *= 0.45f;
    }
    return lerpf(params.seaSlickMin, params.seaSlickMax, smoothstepf(0.4f, 0.6f, s / n));
}
// The slopes over a footprint on the water at (px, pz), its edges gx, gy (metres along x, z).
static __device__ SeaSlopes seaSlopes(float px, float pz, float2 gx, float2 gy) {
    // undo the horizontal displacement once (the two long cascades; the short one moves millimetres)
    float x0 = px, z0 = pz;
    for (int c = 0; c < 2; ++c) {
        const float k = params.seaInvPatch[c];
        const float4 t0 = tex2DGrad<float4>(cudaTextureObject_t(params.seaT0[c]), px * k, pz * k, gx * k, gy * k);
        x0 -= t0.x;
        z0 -= t0.y;
    }
    const float foot = sqrtf(fmaxf(gx.x * gx.x + gx.y * gx.y, gy.x * gy.x + gy.y * gy.y));
    const float m = seaSlick(x0, z0, foot);
    SeaSlopes s = {0.0f, 0.0f, 0.0f, 0.0f, 0.0f};
    for (int c = 0; c < FENER_SEA_CASCADES; ++c) {
        const float k = params.seaInvPatch[c];
        const float4 t0 = tex2DGrad<float4>(cudaTextureObject_t(params.seaT0[c]), x0 * k, z0 * k, gx * k, gy * k);
        const float4 t1 = tex2DGrad<float4>(cudaTextureObject_t(params.seaT1[c]), x0 * k, z0 * k, gx * k, gy * k);
        const float iw = 1.0f / fmaxf(t1.w, 1e-6f);
        const float mx = t0.z * iw, mz = t0.w * iw;
        const float g = c == 0 ? 1.0f : m;   // the slicks calm the short waves, not the long ones
        s.mx += g * mx;
        s.mz += g * mz;
        s.cxx += g * g * fmaxf(t1.x * iw - mx * mx, 0.0f);
        s.czz += g * g * fmaxf(t1.y * iw - mz * mz, 0.0f);
        s.cxz += g * g * (t1.z * iw - mx * mz);
    }
    s.cxx += params.seaTailVar * m * m;   // the waves shorter than the finest cascade
    s.czz += params.seaTailVar * m * m;
    return s;
}
// The eye's ray d reflected by a facet of slope (sx, sz); a facet turned away makes it skim the water.
static __forceinline__ __device__ float3 seaReflect(float3 d, float sx, float sz) {
    float3 r = reflect3(d, normalize(make_float3(-sx, 1.0f, -sz)));
    r.y = fabsf(r.y) + 1e-4f;
    return normalize(r);
}
// What a wave at P reflects along r: the mirror image at the point the flat reflection reaches (its distance L0 along
// r), seen from the mirrored eye; normalised texture coordinates.
static __forceinline__ __device__ float2 mirrorUV(float3 eye, float3 P, float3 r, float L0) {
    const float3 v = L0 < 1e29f ? normalize(P + r * L0 - eye) : r;
    const float2 px = mirrorPixel(v);
    return make_float2(px.x / params.mW, px.y / params.mH);
}
// Beckmann roughness of the slopes along w's horizontal direction (Smith's masking).
static __forceinline__ __device__ float seaAlpha(float3 w, const SeaSlopes& s) {
    const float a = w.x * w.x + w.z * w.z;
    const float var = a < 1e-8f ? 0.5f * (s.cxx + s.czz) : (w.x * w.x * s.cxx + w.z * w.z * s.czz + 2.0f * w.x * w.z * s.cxz) / a;
    return sqrtf(2.0f * fmaxf(var, 1e-6f));
}
// A small light (direction l) in the waves, per unit irradiance: the footprint's facets as a Gaussian in slope space
// (mean, covariance: LEAN), D = N(slope of h) / cos^4(h), radiance = F D G / (4 cos v) over the mean plane.
static __device__ float seaGlint(float3 l, float3 v, const SeaSlopes& s, float ixx, float izz, float ixz, float sqrtDet) {
    float3 h = l + v;
    if (h.y <= 1e-5f || l.y <= 0.0f) return 0.0f;
    h = normalize(h);
    const float ex = -h.x / h.y - s.mx, ez = -h.z / h.y - s.mz;
    const float q = ex * ex * ixx + ez * ez * izz + 2.0f * ex * ez * ixz;
    if (q > 80.0f) return 0.0f;
    const float D = expf(-0.5f * q) / (2.0f * M_PIf * sqrtDet * sqr(sqr(h.y)));
    const float F = 0.02f + 0.98f * powf(1.0f - clampf(dot(h, v), 0.0f, 1.0f), 5.0f);
    const float G = smithG1(v.y, seaAlpha(v, s)) * smithG1(l.y, seaAlpha(l, s));
    return F * D * G / (4.0f * fmaxf(v.y, 1e-3f));
}

extern "C" __global__ void __raygen__sea() {
    const uint3 idx = optixGetLaunchIndex();
    const unsigned int x = idx.x, y = idx.y, i = y * params.width + x;
    const FBakeView& V = params.v;
    const unsigned long long mask = V.sea[i];
    if (!mask) { params.seaL[i] = make_float4(0.0f, 0.0f, 0.0f, 0.0f); return; }
    const FCamera& cam = V.cam;
    const float3 o = cam.pos, eye = make_float3(o.x, -o.y, o.z);
    const unsigned int S = params.S;
    // a sub-sample's share of the pixel (a side of 1 / sqrt(S)): the camera ray's change across it
    const float fs = rsqrtf(float(S));
    const float3 dDx = cam.right * (2.0f * cam.tanHalfX / params.width * fs), dDy = cam.up * (-2.0f * cam.tanHalfY / params.height * fs);
    const unsigned long long visMoon = V.seaVis[3 * size_t(i)], visLamp = V.seaVis[3 * size_t(i) + 1], visWin = V.seaVis[3 * size_t(i) + 2];
    const float3 wc = params.winCorner + (params.winU + params.winV) * 0.5f;
    const float winArea = length(cross(params.winU, params.winV));
    const float3 moonE = params.moonDisc * ((1.0f - params.moonCosMax) * 2.0f * M_PIf * params.moonGlintK);
    float3 acc = make_float3(0.0f, 0.0f, 0.0f);
    for (unsigned int j = 0; j < S; ++j) {
        if (!((mask >> j) & 1ull)) continue;
        // the sub-sample's point on the water and its footprint there (anisotropic where the view grazes)
        const float cu = (2.0f * (x + params.sub[j].x) / params.width - 1.0f) * cam.tanHalfX;
        const float cv = (1.0f - 2.0f * (y + params.sub[j].y) / params.height) * cam.tanHalfY;
        const float3 Dn = cam.fwd + cam.right * cu + cam.up * cv;
        const float sD = -o.y / fminf(Dn.y, -1e-7f);
        const float3 P = make_float3(o.x + Dn.x * sD, 0.0f, o.z + Dn.z * sD);
        const float3 d = normalize(Dn), v = -d;
        const float3 fx = (dDx - Dn * (dDx.y / Dn.y)) * sD, fy = (dDy - Dn * (dDy.y / Dn.y)) * sD;
        const SeaSlopes sl = seaSlopes(P.x, P.z, make_float2(fx.x, fx.z), make_float2(fy.x, fy.z));
        // the reflection: the mirror image along the mean slope's ray, filtered over the slopes' spread (the
        // covariance's Cholesky columns, k sigma each, give the lookup's two axes)
        const float3 n = normalize(make_float3(-sl.mx, 1.0f, -sl.mz));
        // the mean reflectance over the footprint's facets, with their masking (Bruneton, Neyret and Holzschuch 2010's
        // fit): at grazing angles rough water reflects less than its mean plane would and glassy water (the slicks)
        // more, which is what shows the calm streaks far away. art: raised to a power: the near water (steeper, low F)
        // darker, the far water (grazing) still the fog it reflects, so the sea merges into it without a horizon line
        const float sV = seaAlpha(v, sl) * 0.70710678f;
        const float Fm = powf(1.0f - clampf(dot(n, v), 0.0f, 1.0f), 5.0f * expf(-2.69f * sV)) / (1.0f + 22.7f * powf(sV, 1.5f));
        const float F = powf(0.02f + 0.98f * Fm, params.waterFresnelPow);
        const float2 pf = mirrorPixel(make_float3(d.x, -d.y, d.z));
        const unsigned int qx = min(unsigned(fmaxf(pf.x, 0.0f)), params.mW - 1), qy = min(unsigned(fmaxf(pf.y, 0.0f)), params.mH - 1);
        const float L0 = params.mirrorL[qy * params.mW + qx].w;
        const float ca = sqrtf(fmaxf(sl.cxx, 1e-12f)), cb = sl.cxz / ca, cc = sqrtf(fmaxf(sl.czz - cb * cb, 1e-12f));
        const float k = params.mirrorRoughK;
        const float2 m0 = mirrorUV(eye, P, seaReflect(d, sl.mx, sl.mz), L0);
        const float2 m1 = mirrorUV(eye, P, seaReflect(d, sl.mx + k * ca, sl.mz + k * cb), L0);
        const float2 m2 = mirrorUV(eye, P, seaReflect(d, sl.mx, sl.mz + k * cc), L0);
        const float4 mi = tex2DGrad<float4>(cudaTextureObject_t(params.mirrorTex), m0.x, m0.y, m1 - m0, m2 - m0);
        float3 L = f3(mi) * F + params.waterDeep * (1.0f - F);
        // the small lights' glints: moon, lamp (its beams sweep the crests), window; each where the bake saw it
        const float det = fmaxf(sl.cxx * sl.czz - sl.cxz * sl.cxz, 1e-14f), id = 1.0f / det;
        const float ixx = sl.czz * id, izz = sl.cxx * id, ixz = -sl.cxz * id, sq = sqrtf(det);
        if ((visMoon >> j) & 1ull)
            L += moonE * (seaGlint(params.moonDir, v, sl, ixx, izz, ixz, sq) * expf(-fogTau(0.0f, params.moonDir.y, 1e6f)));
        if ((visLamp >> j) & 1ull) {
            const float3 vl = params.lampPos - P;
            const float rl = length(vl);
            const float3 wl = vl / rl;
            // the lantern as the eye sees its glazing towards P (base glow, the beams when they face P), times an
            // art area: its streak flares as a beam turns towards the water
            const float Lg = params.lampGlassBase + params.lampGlassK * lampVert(-wl) * lampAzProfile(lampAz(-wl));
            const float E = Lg * params.lampGlintK / (rl * rl) * expf(-fogTau(0.0f, wl.y, rl));
            L += params.lampColor * (E * seaGlint(wl, v, sl, ixx, izz, ixz, sq));
        }
        if ((visWin >> j) & 1ull) {
            const float3 vw = wc - P;
            const float rw = length(vw);
            const float3 ww = vw / rw;
            const float E = fmaxf(-dot(ww, params.winN), 0.0f) * winArea / (rw * rw) * expf(-fogTau(0.0f, ww.y, rw));
            L += params.winRadiance * (E * seaGlint(ww, v, sl, ixx, izz, ixz, sq));
        }
        acc += L * expf(-fogTau(o.y, d.y, sD * length(Dn)));
    }
    acc = acc / float(S);
    if (params.view == 5) {   // debug: the share of the sea sub-samples that see the moon, the lamp, the window
        const float n = float(__popcll(mask));
        acc = make_float3(__popcll(visMoon & mask) / n, __popcll(visLamp & mask) / n, __popcll(visWin & mask) / n) * 4.0f;
    }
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
    float3 c = params.view == 1 ? surf : params.view == 2 ? fog : params.view == 5 ? f3(params.seaL[i]) : surf + fog;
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
        c = c + params.gradeLift * (make_float3(1.0f, 1.0f, 1.0f) - c);   // cool lift in the blacks (grade.lift)
    }
    // sRGB + TPDF dither from a fixed blue-noise tile (the same every frame: no crawling grain)
    const float n = blueFixed(idx.x, idx.y, 7u) + blueFixed(idx.x, idx.y, 9u) - 1.0f;
    const float r = fminf(fmaxf(srgbEncode(c.x) * 255.0f + 0.5f + n, 0.0f), 255.0f);
    const float g = fminf(fmaxf(srgbEncode(c.y) * 255.0f + 0.5f + n, 0.0f), 255.0f);
    const float b = fminf(fmaxf(srgbEncode(c.z) * 255.0f + 0.5f + n, 0.0f), 255.0f);
    params.output[i] = make_uchar4((unsigned char)r, (unsigned char)g, (unsigned char)b, 255);
}
