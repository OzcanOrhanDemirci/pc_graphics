// Scene 2 "Fener": the sea's FFT waves (three cascades, choppy, LEAN pyramids) and the mirror image's pyramid.
// See fener_sea.h; the design is docs/fener/REVIZYON.md §8.
#include "scenes/fener/fener_sea.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <random>

#define FSCHECK(x)                                                                                          \
    do {                                                                                                    \
        cudaError_t e_ = (x);                                                                               \
        if (e_ != cudaSuccess) std::fprintf(stderr, "fener_sea %s:%d %s\n", __FILE__, __LINE__, cudaGetErrorString(e_)); \
    } while (0)

namespace {

constexpr double kPi = 3.14159265358979323846;

__device__ __forceinline__ float2 cmul(float2 a, float2 b) { return make_float2(a.x * b.x - a.y * b.y, a.x * b.y + a.y * b.x); }
__device__ __forceinline__ unsigned int bitrev(unsigned int x, int bits) { return __brev(x) >> (32 - bits); }

// The inverse FFT (no 1/N), radix-2 in shared memory, one line per block (as Koy's): blockIdx.x = line,
// blockIdx.y = field; rows (stride 1) or columns (stride N).
__global__ void fftLines(float2* data, int N, int bits, bool columns) {
    extern __shared__ float2 sh[];
    float2* base = data + size_t(blockIdx.y) * N * N;
    const int line = blockIdx.x;
    for (int i = threadIdx.x; i < N; i += blockDim.x) sh[bitrev(i, bits)] = base[columns ? i * N + line : line * N + i];
    __syncthreads();
    for (int len = 2; len <= N; len <<= 1) {
        const int half = len >> 1;
        for (int b = threadIdx.x; b < N / 2; b += blockDim.x) {
            const int group = b / half, j = b % half;
            const int i0 = group * len + j, i1 = i0 + half;
            float sn, cs;
            sincospif(2.0f * j / len, &sn, &cs);
            const float2 t = cmul(make_float2(cs, sn), sh[i1]);
            const float2 u = sh[i0];
            sh[i0] = make_float2(u.x + t.x, u.y + t.y);
            sh[i1] = make_float2(u.x - t.x, u.y - t.y);
        }
        __syncthreads();
    }
    for (int i = threadIdx.x; i < N; i += blockDim.x) base[columns ? i * N + line : line * N + i] = sh[i];
}

__device__ __forceinline__ float2 mulI(float2 a) { return make_float2(-a.y, a.x); }   // i a
__device__ __forceinline__ float2 scl(float2 a, float s) { return make_float2(a.x * s, a.y * s); }
__device__ __forceinline__ float2 add2(float2 a, float2 b) { return make_float2(a.x + b.x, a.y + b.y); }

// The spectra at time t, two real fields per complex field (each real field's spectrum is Hermitian):
// 0: Dx + i Dz, 1: hx + i hz, 2: Dxx + i Dzz, 3: Dxz + i h. D = -i k/|k| H (Tessendorf's choppy displacement).
__global__ void seaSpectrum(const float2* h0, const float* omega, float2* spec, int N, float patch, float t) {
    const int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= N * N) return;
    const int m = i % N, n = i / N;
    const int mm = (N - m) % N, nn = (N - n) % N;
    const float kx = 2.0f * M_PIf / patch * float(m < N / 2 ? m : m - N);
    const float kz = 2.0f * M_PIf / patch * float(n < N / 2 ? n : n - N);
    const float k = sqrtf(kx * kx + kz * kz);
    const size_t NN = size_t(N) * N;
    if (k < 1e-6f) {
        for (int f = 0; f < 4; ++f) spec[f * NN + i] = make_float2(0.0f, 0.0f);
        return;
    }
    float sn, cs;
    sincosf(omega[i] * t, &sn, &cs);
    const float2 a = h0[i], b = h0[nn * N + mm];
    // H = h0(k) e^{iwt} + conj(h0(-k)) e^{-iwt}
    const float2 H = make_float2(a.x * cs - a.y * sn + b.x * cs - b.y * sn, a.x * sn + a.y * cs - (b.x * sn + b.y * cs));
    const float ik = 1.0f / k;
    const float2 mH = make_float2(H.y, -H.x);   // -i H
    const float2 Dx = scl(mH, kx * ik), Dz = scl(mH, kz * ik);
    const float2 hx = scl(mulI(H), kx), hz = scl(mulI(H), kz);
    const float2 Dxx = scl(H, kx * kx * ik), Dzz = scl(H, kz * kz * ik), Dxz = scl(H, kx * kz * ik);
    spec[i] = add2(Dx, mulI(Dz));
    spec[NN + i] = add2(hx, mulI(hz));
    spec[2 * NN + i] = add2(Dxx, mulI(Dzz));
    spec[3 * NN + i] = add2(Dxz, mulI(H));
}

// Per texel the displaced surface's slope s = J^-1 grad h (J symmetric) and the area weight J, into level 0.
__global__ void seaPack(const float2* spec, int N, float lambda, cudaSurfaceObject_t s0, cudaSurfaceObject_t s1) {
    const int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= N * N) return;
    const size_t NN = size_t(N) * N;
    const float2 f0 = spec[i], f1 = spec[NN + i], f2 = spec[2 * NN + i], f3 = spec[3 * NN + i];
    const float J11 = 1.0f + lambda * f2.x, J22 = 1.0f + lambda * f2.y, J12 = lambda * f3.x;
    const float Jw = fmaxf(J11 * J22 - J12 * J12, 0.05f);
    const float sx = (J22 * f1.x - J12 * f1.y) / Jw, sz = (J11 * f1.y - J12 * f1.x) / Jw;
    const int x = i % N, y = i / N;
    surf2Dwrite(make_float4(lambda * f0.x, lambda * f0.y, Jw * sx, Jw * sz), s0, x * int(sizeof(float4)), y);
    surf2Dwrite(make_float4(Jw * sx * sx, Jw * sz * sz, Jw * sx * sz, Jw), s1, x * int(sizeof(float4)), y);
}

// One mip level from the one above: the mean of 2x2 (sizes may be odd: reads clamp).
__global__ void mipDown(cudaSurfaceObject_t src, int sw, int sh, cudaSurfaceObject_t dst, int dw, int dh) {
    const int x = blockIdx.x * blockDim.x + threadIdx.x, y = blockIdx.y * blockDim.y + threadIdx.y;
    if (x >= dw || y >= dh) return;
    const int x0 = min(2 * x, sw - 1), x1 = min(2 * x + 1, sw - 1), y0 = min(2 * y, sh - 1), y1 = min(2 * y + 1, sh - 1);
    const int B = int(sizeof(float4));
    const float4 a = surf2Dread<float4>(src, x0 * B, y0), b = surf2Dread<float4>(src, x1 * B, y0);
    const float4 c = surf2Dread<float4>(src, x0 * B, y1), d = surf2Dread<float4>(src, x1 * B, y1);
    surf2Dwrite(make_float4(0.25f * (a.x + b.x + c.x + d.x), 0.25f * (a.y + b.y + c.y + d.y), 0.25f * (a.z + b.z + c.z + d.z),
                            0.25f * (a.w + b.w + c.w + d.w)),
                dst, x * B, y);
}

__global__ void toSurface(const float4* src, int w, int h, cudaSurfaceObject_t dst) {
    const int x = blockIdx.x * blockDim.x + threadIdx.x, y = blockIdx.y * blockDim.y + threadIdx.y;
    if (x >= w || y >= h) return;
    surf2Dwrite(src[size_t(y) * w + x], dst, x * int(sizeof(float4)), y);
}

float jonswap(float w, float wind, float fetchM, float gamma) {
    const float g = 9.81f;
    const float X = g * fetchM / (wind * wind);
    const float alpha = 0.076f * std::pow(X, -0.22f);
    const float wp = 22.0f * (g / wind) * std::pow(X, -0.33f);   // Hasselmann et al. 1973
    const float sig = w <= wp ? 0.07f : 0.09f;
    const float r = std::exp(-(w - wp) * (w - wp) / (2.0f * sig * sig * wp * wp));
    return alpha * g * g / std::pow(w, 5.0f) * std::exp(-1.25f * std::pow(wp / w, 4.0f)) * std::pow(gamma, r);
}

double spreadNorm(float s) {   // the integral of |cos(th / 2)|^(2s) over the circle
    double n = 0.0;
    for (int k = 0; k < 3600; ++k) n += std::pow(std::fabs(std::cos(0.5 * (k * 2.0 * kPi / 3600.0))), 2.0 * s) * (2.0 * kPi / 3600.0);
    return n;
}

// A mip-mapped float4 array, its surfaces per level and a filtered texture over it.
void makePyramid(int w, int h, int levels, bool wrap, cudaMipmappedArray_t& arr, std::vector<cudaSurfaceObject_t>& surf,
                 unsigned long long& tex) {
    cudaChannelFormatDesc fd = cudaCreateChannelDesc<float4>();
    FSCHECK(cudaMallocMipmappedArray(&arr, &fd, make_cudaExtent(w, h, 0), levels, cudaArraySurfaceLoadStore));
    surf.clear();
    for (int l = 0; l < levels; ++l) {
        cudaArray_t a = nullptr;
        FSCHECK(cudaGetMipmappedArrayLevel(&a, arr, l));
        cudaResourceDesc rd{};
        rd.resType = cudaResourceTypeArray;
        rd.res.array.array = a;
        cudaSurfaceObject_t so = 0;
        FSCHECK(cudaCreateSurfaceObject(&so, &rd));
        surf.push_back(so);
    }
    cudaResourceDesc rd{};
    rd.resType = cudaResourceTypeMipmappedArray;
    rd.res.mipmap.mipmap = arr;
    cudaTextureDesc td{};
    td.addressMode[0] = td.addressMode[1] = wrap ? cudaAddressModeWrap : cudaAddressModeClamp;
    td.filterMode = cudaFilterModeLinear;
    td.mipmapFilterMode = cudaFilterModeLinear;
    td.readMode = cudaReadModeElementType;
    td.normalizedCoords = 1;
    td.maxMipmapLevelClamp = float(levels - 1);
    td.maxAnisotropy = 16;
    cudaTextureObject_t t = 0;
    FSCHECK(cudaCreateTextureObject(&t, &rd, &td, nullptr));
    tex = t;
}

void freePyramid(cudaMipmappedArray_t& arr, std::vector<cudaSurfaceObject_t>& surf, unsigned long long& tex) {
    if (tex) cudaDestroyTextureObject(cudaTextureObject_t(tex));
    for (auto s : surf) cudaDestroySurfaceObject(s);
    if (arr) cudaFreeMipmappedArray(arr);
    tex = 0;
    surf.clear();
    arr = nullptr;
}

void buildMips(const std::vector<cudaSurfaceObject_t>& surf, int w, int h, cudaStream_t s) {
    for (size_t l = 1; l < surf.size(); ++l) {
        const int sw = std::max(1, w >> (l - 1)), sh = std::max(1, h >> (l - 1));
        const int dw = std::max(1, w >> l), dh = std::max(1, h >> l);
        mipDown<<<dim3((dw + 15) / 16, (dh + 15) / 16), dim3(16, 16), 0, s>>>(surf[l - 1], sw, sh, surf[l], dw, dh);
    }
}

}   // namespace

bool FenerSea::init(const FenerSeaSettings& o) {
    release();
    set_ = o;
    const int N = o.N;
    const int C = FENER_SEA_CASCADES;
    const float twoPi = 2.0f * float(kPi);
    const float w0 = o.loopSeconds > 0.0f ? twoPi / o.loopSeconds : 0.0f;
    const float wdir = o.windDirDeg * float(kPi) / 180.0f, sdir = o.swellDirDeg * float(kPi) / 180.0f;
    const double nWind = spreadNorm(o.spread), nSwell = spreadNorm(24.0f);
    const float ws = std::sqrt(9.81f * twoPi / std::max(o.swellLength, 1.0f)), sigW = 0.07f * ws;
    for (int c = 0; c < C; ++c) {
        // this cascade's band of wavenumbers: from 4x its own fundamental up to 4x the next one's (the last: minWave)
        const float lo = c == 0 ? 0.0f : 4.0f * twoPi / o.patch[c];
        const float hi = c == C - 1 ? twoPi / o.minWave : 4.0f * twoPi / o.patch[c + 1];
        const float dk = twoPi / o.patch[c];
        std::vector<float2> h0(size_t(N) * N);
        std::vector<float> om(size_t(N) * N);
        std::mt19937 rng(o.seed + 977u * unsigned(c));
        std::normal_distribution<float> nd(0.0f, 1.0f);
        for (int n = 0; n < N; ++n)
            for (int m = 0; m < N; ++m) {
                const size_t i = size_t(n) * N + m;
                const float kx = dk * float(m < N / 2 ? m : m - N), kz = dk * float(n < N / 2 ? n : n - N);
                const float k = std::sqrt(kx * kx + kz * kz);
                const float a = nd(rng), b = nd(rng);
                if (k < 1e-6f || k <= lo || k > hi) { h0[i] = make_float2(0, 0); om[i] = 0.0f; continue; }
                const float w = std::sqrt(9.81f * k);
                const float th = std::atan2(kz, kx);
                const float Dw = float(std::pow(std::fabs(std::cos(0.5 * (th - wdir))), 2.0 * o.spread) / nWind);
                float S = jonswap(w, o.wind, o.fetchKm * 1000.0f, o.gamma) * o.amplitude * o.amplitude * Dw;
                if (o.swellHeight > 0.0f) {
                    const float Ds = float(std::pow(std::fabs(std::cos(0.5 * (th - sdir))), 48.0) / nSwell);
                    const float g = std::exp(-0.5f * (w - ws) * (w - ws) / (sigW * sigW)) / (std::sqrt(twoPi) * sigW);
                    S += o.swellHeight * o.swellHeight / 16.0f * g * Ds;
                }
                const float Phi = S * (9.81f / (2.0f * w)) / k;   // per unit area of the (kx, kz) plane
                const float amp = std::sqrt(0.5f * Phi * dk * dk);
                h0[i] = make_float2(a * amp, b * amp);
                om[i] = w0 > 0.0f ? w0 * std::max(1.0f, std::round(w / w0)) : w;
            }
        Cascade& q = c_[c];
        FSCHECK(cudaMalloc(&q.h0, h0.size() * sizeof(float2)));
        FSCHECK(cudaMemcpy(q.h0, h0.data(), h0.size() * sizeof(float2), cudaMemcpyHostToDevice));
        FSCHECK(cudaMalloc(&q.omega, om.size() * sizeof(float)));
        FSCHECK(cudaMemcpy(q.omega, om.data(), om.size() * sizeof(float), cudaMemcpyHostToDevice));
        FSCHECK(cudaMalloc(&q.spec, size_t(4) * N * N * sizeof(float2)));
        q.levels = int(std::log2(float(N))) + 1;
        makePyramid(N, N, q.levels, true, q.a0, q.s0, q.t0);
        makePyramid(N, N, q.levels, true, q.a1, q.s1, q.t1);
    }
    FSCHECK(cudaEventCreate(&e0_));
    FSCHECK(cudaEventCreate(&e1_));
    measured_ = false;
    return cudaGetLastError() == cudaSuccess;
}

void FenerSea::update(float t, cudaStream_t s) {
    const int N = set_.N, bits = int(std::log2(float(N)));
    if (e0_) cudaEventRecord(e0_, s);
    for (int c = 0; c < FENER_SEA_CASCADES; ++c) {
        Cascade& q = c_[c];
        if (!q.spec) return;
        seaSpectrum<<<(N * N + 255) / 256, 256, 0, s>>>(q.h0, q.omega, q.spec, N, set_.patch[c], t);
        fftLines<<<dim3(N, 4), 256, N * sizeof(float2), s>>>(q.spec, N, bits, false);
        fftLines<<<dim3(N, 4), 256, N * sizeof(float2), s>>>(q.spec, N, bits, true);
        seaPack<<<(N * N + 255) / 256, 256, 0, s>>>(q.spec, N, set_.choppy, q.s0[0], q.s1[0]);
        buildMips(q.s0, N, N, s);
        buildMips(q.s1, N, N, s);
    }
    if (e1_) {
        cudaEventRecord(e1_, s);
        cudaEventSynchronize(e1_);
        cudaEventElapsedTime(&ms, e0_, e1_);
    }
    if (!measured_) {   // the slope variance the field really holds (the top mip: the whole patch's J-weighted mean)
        measured_ = true;
        for (int c = 0; c < FENER_SEA_CASCADES; ++c) {
            cudaArray_t top = nullptr;
            FSCHECK(cudaGetMipmappedArrayLevel(&top, c_[c].a1, c_[c].levels - 1));
            float4 v{};
            FSCHECK(cudaMemcpy2DFromArray(&v, sizeof(float4), top, 0, 0, sizeof(float4), 1, cudaMemcpyDeviceToHost));
            fieldVar[c] = v.w > 0.0f ? 0.5f * (v.x + v.y) / v.w : 0.0f;
        }
        std::printf("deniz: %dx%d, kademeler %.1f / %.1f / %.1f m, egim varyansi (eksen basina) %.5f + %.5f + %.5f\n", N, N,
                    set_.patch[0], set_.patch[1], set_.patch[2], fieldVar[0], fieldVar[1], fieldVar[2]);
    }
}

void FenerSea::release() {
    for (auto& q : c_) {
        if (q.h0) cudaFree(q.h0);
        if (q.omega) cudaFree(q.omega);
        if (q.spec) cudaFree(q.spec);
        freePyramid(q.a0, q.s0, q.t0);
        freePyramid(q.a1, q.s1, q.t1);
        q = Cascade();
    }
    if (e0_) cudaEventDestroy(e0_);
    if (e1_) cudaEventDestroy(e1_);
    e0_ = e1_ = nullptr;
}

bool FenerMirrorPyramid::init(int w, int h) {
    release();
    w_ = w;
    h_ = h;
    levels_ = 1;
    while ((std::max(w, h) >> levels_) >= 1) ++levels_;
    makePyramid(w, h, levels_, false, arr_, surf_, tex_);
    return cudaGetLastError() == cudaSuccess;
}

void FenerMirrorPyramid::build(const float4* src, cudaStream_t s) {
    if (!arr_) return;
    toSurface<<<dim3((w_ + 15) / 16, (h_ + 15) / 16), dim3(16, 16), 0, s>>>(src, w_, h_, surf_[0]);
    buildMips(surf_, w_, h_, s);
}

void FenerMirrorPyramid::release() {
    freePyramid(arr_, surf_, tex_);
    levels_ = 0;
}
