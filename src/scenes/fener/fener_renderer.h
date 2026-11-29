// Scene 2 "Fener": OptiX pipeline (NVRTC hot reload of src/device/fener.cu), acceleration structures for the
// instanced world, the bake of the two fixed shots, the per-frame passes and their timings.
#pragma once
#include "scenes/fener/fener_scene.h"
#include "scenes/fener/fener_params.h"
#include "scenes/fener/fener_sea.h"

#include <cuda_runtime.h>
#include <optix.h>

#include <string>
#include <vector>

struct FenerTimes {      // milliseconds of the last frame's passes
    float waves = 0, mirror = 0, pyramid = 0, sea = 0, compose = 0, glow = 0, final = 0;
    float water() const { return waves + mirror + pyramid + sea; }
    float total() const { return water() + compose + glow + final; }
};

// The fixed sampling (bake.* in the config). The reference of tools/kararlilik.py is the same method, finer.
struct FenerSampling {
    unsigned int S = 16;         // sub-samples per pixel: 4, 16 or 64 (a (0,2)-net)
    unsigned int nv = 256;       // the beams' fog samples per pixel (a multiple of 32 and of S)
    unsigned int nm = 1024;      // the moon's fog samples per pixel (a multiple of S)
    unsigned int nsky = 16;      // per sub-sample: fog-sky rays
    unsigned int nwin = 16;      // per sub-sample: points on the cabin window
    unsigned int nvm = 128;      // per mirror pixel: the beams' fog samples above the water (a multiple of 32 and of S)
    unsigned int nmm = 256;      // per mirror pixel: the moon's fog samples (a multiple of S)
    bool operator==(const FenerSampling& o) const {
        return S == o.S && nv == o.nv && nm == o.nm && nsky == o.nsky && nwin == o.nwin && nvm == o.nvm && nmm == o.nmm;
    }
};

class FenerRenderer {
public:
    bool init(unsigned int width, unsigned int height, const std::string& root, unsigned int mirrorW = 2688, unsigned int mirrorH = 1152);
    void shutdown();
    bool compileDevice(std::string& log);
    void uploadScene(const FenerScene& scene);   // the baked shots are dropped: bake them again
    void setSampling(const FenerSampling& s);    // a different sampling drops the baked shots
    double bakeView(int v, const FCamera& cam, float exposure);   // seconds
    void useView(int v);
    void setExposure(int v, float exposure) { views_[v].exposure = exposure; }
    void setMirror(float elMaxRad, float marginRad) { params_.mElMax = elMaxRad; mirrorMargin_ = marginRad; }
    void setSea(const FenerSeaSettings& s);    // the waves (each frame at params().time)
    const FenerSea& sea() const { return sea_; }
    bool baked(int v) const { return baked_[v]; }
    void renderFrame();                    // the shot in use at params().time and lampPhi; output in params().output
    void download(std::vector<uchar4>& out);
    void downloadHdr(std::vector<float4>& out);

    FenerParams& params() { return params_; }
    const FenerTimes& times() const { return times_; }
    std::string deviceName() const { return deviceName_; }
    size_t bakedBytes() const { return viewBytes_[0] + viewBytes_[1]; }
    size_t frameBytes() const { return frameBytes_ + seaBytes_; }
    size_t gasBytes() const { return gasBytes_; }     // the meshes' acceleration structures (the trees' compacted)

private:
    void launch(CUdeviceptr raygen, unsigned int w, unsigned int h, float* ms);
    void freeView(int v);
    template <class T> T* viewAlloc(int v, size_t count);

    std::string root_, deviceName_;
    unsigned int width_ = 0, height_ = 0;
    OptixDeviceContext context_ = nullptr;
    OptixModule module_ = nullptr;
    OptixPipeline pipeline_ = nullptr;
    std::vector<OptixProgramGroup> groups_;
    OptixShaderBindingTable sbt_{};
    CUdeviceptr rgBakeSurface_ = 0, rgBakeVolume_ = 0, rgBakeMirror_ = 0, rgMirror_ = 0, rgSea_ = 0, rgCompose_ = 0, rgFinal_ = 0, missRecord_ = 0, hitRecord_ = 0;
    CUdeviceptr dParams_ = 0;
    cudaStream_t stream_ = nullptr;
    cudaEvent_t ev0_ = nullptr, ev1_ = nullptr;
    FenerParams params_{};
    FenerTimes times_;
    FenerSampling sampling_;
    FBakeView views_[2] = {};
    bool baked_[2] = {false, false};
    int cur_ = 0;
    std::vector<void*> viewBuffers_[2];
    size_t viewBytes_[2] = {0, 0};
    size_t frameBytes_ = 0, seaBytes_ = 0;
    float mirrorMargin_ = 0.35f;
    std::vector<void*> sceneBuffers_;
    size_t gasBytes_ = 0;
    FenerSea sea_;
    FenerMirrorPyramid mirrorPyr_;
    static const int kWideLevels = 7, kNarrowLevels = 4;
    float4* wideLevels_[kWideLevels] = {};
    float4* wideAccum_[kWideLevels] = {};
    float4* narrowLevels_[kNarrowLevels] = {};
    float4* narrowAccum_[kNarrowLevels] = {};
};
