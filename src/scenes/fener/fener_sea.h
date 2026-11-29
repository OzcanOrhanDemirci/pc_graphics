// Scene 2 "Fener": the sea's waves (Tessendorf's FFT, three cascades, choppy) as LEAN slope pyramids, and the
// per-frame mirror image as a mip pyramid for the rough reflections. CUDA kernels outside the OptiX programs.
// Design: docs/fener/REVIZYON.md §8.
#pragma once
#include "shared/vec.h"

#include <cuda_runtime.h>

#include <vector>

#ifndef FENER_SEA_CASCADES
#define FENER_SEA_CASCADES 3      // also in fener_params.h (the device programs see that one)
#endif

struct FenerSeaSettings {
    int N = 512;                                    // grid per cascade (power of two)
    float patch[FENER_SEA_CASCADES] = {256.0f, 37.3f, 6.1f};   // metres; incommensurate, so no pattern repeats
    float minWave = 0.03f;                          // metres: shorter waves are the tail (an unresolved variance)
    float wind = 4.0f;                              // m/s at 10 m
    float windDirDeg = -90.0f;                      // the direction the waves travel (degrees from +x towards +z)
    float fetchKm = 2.0f;                           // JONSWAP fetch: a strait between islands
    float gamma = 3.3f;                             // JONSWAP peak enhancement
    float spread = 6.0f;                            // directional spreading exponent (cos^2s of half the angle)
    float amplitude = 1.0f;                         // art: scale on the wind sea's heights
    float swellHeight = 0.0f;                       // significant height (m) of a long, narrow swell (0: none)
    float swellLength = 60.0f;                      // its peak wavelength (m)
    float swellDirDeg = -80.0f;                     // its direction (as windDirDeg)
    float choppy = 1.0f;                            // lambda of the horizontal displacement (sharp crests)
    float loopSeconds = 56.0f;                      // > 0: omega quantised to 2 pi / loop (a seamless loop)
    unsigned int seed = 11;
};

// Per cascade two mip-mapped float4 textures (wrap, linear, anisotropic), over the undisplaced grid:
//   T0 = (lambda Dx, lambda Dz, J sx, J sz)
//   T1 = (J sx^2, J sz^2, J sx sz, J)
// s = the slope of the displaced surface (dh/dX), J = the area the texel covers once displaced (det of the
// displacement's Jacobian, clamped >= 0.05). Averaged mips keep the J-weighted moments exact (LEAN): a footprint's
// mean slope is T0.zw / T1.w, its covariance T1.xyz / T1.w minus the mean's square.
class FenerSea {
public:
    bool init(const FenerSeaSettings& s);
    void release();
    void update(float t, cudaStream_t s);
    unsigned long long tex0(int c) const { return c_[c].t0; }
    unsigned long long tex1(int c) const { return c_[c].t1; }
    float patch(int c) const { return set_.patch[c]; }
    // measured from the field (the top mip after the first update): slope variance per axis each cascade holds
    float fieldVar[FENER_SEA_CASCADES] = {};
    float ms = 0.0f;                                // the last update's GPU time
    const FenerSeaSettings& settings() const { return set_; }

private:
    struct Cascade {
        float2* h0 = nullptr;                       // N x N spectrum amplitudes
        float* omega = nullptr;                     // quantised angular frequency per k
        float2* spec = nullptr;                     // 4 complex fields (two real fields each)
        cudaMipmappedArray_t a0 = nullptr, a1 = nullptr;
        std::vector<cudaSurfaceObject_t> s0, s1;
        unsigned long long t0 = 0, t1 = 0;
        int levels = 0;
    };
    FenerSeaSettings set_;
    Cascade c_[FENER_SEA_CASCADES];
    cudaEvent_t e0_ = nullptr, e1_ = nullptr;
    bool measured_ = false;
};

// The mirror image (linear float4, w x h) copied into a mip pyramid each frame: rough reflections read it with
// tex2DGrad. Clamped, linear, anisotropic.
class FenerMirrorPyramid {
public:
    bool init(int w, int h);
    void release();
    void build(const float4* src, cudaStream_t s);
    unsigned long long texture() const { return tex_; }
    int levels() const { return levels_; }

private:
    int w_ = 0, h_ = 0, levels_ = 0;
    cudaMipmappedArray_t arr_ = nullptr;
    std::vector<cudaSurfaceObject_t> surf_;
    unsigned long long tex_ = 0;
};
