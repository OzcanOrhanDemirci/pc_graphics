#include "scenes/fener/fener_renderer.h"
#include "core/bloom.h"

#include <nvrtc.h>
#include <optix_stack_size.h>
#include <optix_stubs.h>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <sstream>

#define CUDA_CHECK(x)                                                                                   \
    do {                                                                                                \
        cudaError_t e_ = (x);                                                                           \
        if (e_ != cudaSuccess) {                                                                        \
            std::fprintf(stderr, "CUDA %s:%d %s: %s\n", __FILE__, __LINE__, #x, cudaGetErrorString(e_)); \
            std::exit(1);                                                                               \
        }                                                                                               \
    } while (0)
#define OPTIX_CHECK(x)                                                                                    \
    do {                                                                                                  \
        OptixResult r_ = (x);                                                                             \
        if (r_ != OPTIX_SUCCESS) {                                                                        \
            std::fprintf(stderr, "OptiX %s:%d %s: %s\n", __FILE__, __LINE__, #x, optixGetErrorString(r_)); \
            std::exit(1);                                                                                 \
        }                                                                                                 \
    } while (0)

struct __align__(OPTIX_SBT_RECORD_ALIGNMENT) FRecord {
    char header[OPTIX_SBT_RECORD_HEADER_SIZE];
};

static void optixLog(unsigned int level, const char* tag, const char* msg, void*) {
    if (level <= 2) std::fprintf(stderr, "[optix %u][%s] %s\n", level, tag, msg);
}
static std::string readText(const std::string& path) {
    std::ifstream in(path, std::ios::binary);
    std::stringstream ss;
    ss << in.rdbuf();
    return ss.str();
}
template <class T> static T* devAlloc(size_t count) {
    void* p = nullptr;
    CUDA_CHECK(cudaMalloc(&p, count * sizeof(T)));
    CUDA_CHECK(cudaMemset(p, 0, count * sizeof(T)));
    return static_cast<T*>(p);
}

bool FenerRenderer::init(unsigned int width, unsigned int height, const std::string& root, unsigned int mirrorW, unsigned int mirrorH) {
    root_ = root;
    width_ = width;
    height_ = height;
    cudaDeviceProp prop{};
    CUDA_CHECK(cudaGetDeviceProperties(&prop, 0));
    deviceName_ = prop.name;
    CUDA_CHECK(cudaSetDevice(0));
    CUDA_CHECK(cudaFree(nullptr));
    CUDA_CHECK(cudaStreamCreate(&stream_));
    CUDA_CHECK(cudaEventCreate(&ev0_));
    CUDA_CHECK(cudaEventCreate(&ev1_));
    OPTIX_CHECK(optixInit());
    OptixDeviceContextOptions o{};
    o.logCallbackFunction = optixLog;
    o.logCallbackLevel = 4;
    OPTIX_CHECK(optixDeviceContextCreate(nullptr, &o, &context_));

    const size_t n = size_t(width) * height;
    params_.width = width;
    params_.height = height;
    params_.seaL = devAlloc<float4>(n);
    params_.mW = mirrorW;
    params_.mH = mirrorH;
    params_.mirrorL = devAlloc<float4>(size_t(mirrorW) * mirrorH);
    mirrorPyr_.init(int(mirrorW), int(mirrorH));
    params_.mirrorTex = mirrorPyr_.texture();
    params_.hdr = devAlloc<float4>(n);
    params_.emissive = devAlloc<float4>(n);
    params_.output = devAlloc<uchar4>(n);
    frameBytes_ = n * (3 * sizeof(float4) + sizeof(uchar4)) + size_t(mirrorW) * mirrorH * sizeof(float4) * 7 / 3;   // + its pyramid
    unsigned int w = width, h = height;
    for (int k = 0; k < kWideLevels; ++k) {
        w = std::max(1u, w / 2);
        h = std::max(1u, h / 2);
        wideLevels_[k] = devAlloc<float4>(size_t(w) * h);
        wideAccum_[k] = devAlloc<float4>(size_t(w) * h);
        frameBytes_ += 2 * size_t(w) * h * sizeof(float4);
        if (k < kNarrowLevels) {
            narrowLevels_[k] = devAlloc<float4>(size_t(w) * h);
            narrowAccum_[k] = devAlloc<float4>(size_t(w) * h);
            frameBytes_ += 2 * size_t(w) * h * sizeof(float4);
        }
    }
    CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&dParams_), sizeof(FenerParams)));
    setSampling(FenerSampling());
    return true;
}

bool FenerRenderer::compileDevice(std::string& log) {
    const std::string srcPath = root_ + "/src/scenes/fener/device/fener.cu";
    const std::string src = readText(srcPath);
    if (src.empty()) { log = "cannot read " + srcPath; return false; }
    nvrtcProgram prog;
    if (nvrtcCreateProgram(&prog, src.c_str(), "fener.cu", 0, nullptr, nullptr) != NVRTC_SUCCESS) { log = "nvrtcCreateProgram failed"; return false; }
    const std::string inc[] = {"-I" + root_ + "/src", "-I" + root_ + "/src/scenes/fener/device", "-I" + root_ + "/third_party/optix/include",
                               "-I" + root_ + "/third_party/cuda/include"};
    std::vector<const char*> opts = {"--std=c++17", "-arch=compute_89", "--use_fast_math", "--relocatable-device-code=true",
                                     "--optix-ir", "-lineinfo", "-D__x86_64"};
    for (const auto& s : inc) opts.push_back(s.c_str());
    const nvrtcResult cr = nvrtcCompileProgram(prog, int(opts.size()), opts.data());
    size_t logSize = 0;
    nvrtcGetProgramLogSize(prog, &logSize);
    std::string nvlog(logSize, '\0');
    if (logSize > 1) nvrtcGetProgramLog(prog, nvlog.data());
    if (cr != NVRTC_SUCCESS) {
        log = "NVRTC: " + nvlog;
        nvrtcDestroyProgram(&prog);
        return false;
    }
    size_t irSize = 0;
    nvrtcGetOptiXIRSize(prog, &irSize);
    std::string ir(irSize, '\0');
    nvrtcGetOptiXIR(prog, ir.data());
    nvrtcDestroyProgram(&prog);

    OptixModuleCompileOptions mco{};
    mco.maxRegisterCount = OPTIX_COMPILE_DEFAULT_MAX_REGISTER_COUNT;
    mco.optLevel = OPTIX_COMPILE_OPTIMIZATION_DEFAULT;
    mco.debugLevel = OPTIX_COMPILE_DEBUG_LEVEL_MINIMAL;
    OptixPipelineCompileOptions pco{};
    pco.usesMotionBlur = 0;
    pco.traversableGraphFlags = OPTIX_TRAVERSABLE_GRAPH_FLAG_ALLOW_SINGLE_LEVEL_INSTANCING;
    pco.numPayloadValues = 4;   // a ray's cone (width, spread), its role, a shadow ray's light let through
    pco.numAttributeValues = 2;
    pco.exceptionFlags = OPTIX_EXCEPTION_FLAG_NONE;
    pco.pipelineLaunchParamsVariableName = "params";
    pco.pipelineLaunchParamsSizeInBytes = sizeof(FenerParams);
    pco.usesPrimitiveTypeFlags = OPTIX_PRIMITIVE_TYPE_FLAGS_TRIANGLE;

    char olog[8192];
    size_t olen = sizeof(olog);
    OptixModule module = nullptr;
    OptixResult r = optixModuleCreate(context_, &mco, &pco, ir.data(), ir.size(), olog, &olen, &module);
    if (r != OPTIX_SUCCESS) { log = std::string("optixModuleCreate: ") + optixGetErrorString(r) + "\n" + olog; return false; }

    const char* rgNames[7] = {"__raygen__bakeSurface", "__raygen__bakeVolume", "__raygen__bakeMirror", "__raygen__mirror",
                              "__raygen__sea", "__raygen__compose", "__raygen__final"};
    const int RG = 7;
    std::vector<OptixProgramGroupDesc> d(RG + 2);
    for (auto& x : d) std::memset(&x, 0, sizeof(x));
    for (int i = 0; i < RG; ++i) {
        d[i].kind = OPTIX_PROGRAM_GROUP_KIND_RAYGEN;
        d[i].raygen.module = module;
        d[i].raygen.entryFunctionName = rgNames[i];
    }
    d[RG + 0].kind = OPTIX_PROGRAM_GROUP_KIND_MISS;        // traversal only: no programs
    d[RG + 1].kind = OPTIX_PROGRAM_GROUP_KIND_HITGROUP;    // built-in triangles; the needle cards' alpha test
    d[RG + 1].hitgroup.moduleAH = module;
    d[RG + 1].hitgroup.entryFunctionNameAH = "__anyhit__alpha";
    std::vector<OptixProgramGroup> groups(d.size());
    OptixProgramGroupOptions go{};
    olen = sizeof(olog);
    r = optixProgramGroupCreate(context_, d.data(), unsigned(d.size()), &go, olog, &olen, groups.data());
    if (r != OPTIX_SUCCESS) { log = std::string("optixProgramGroupCreate: ") + optixGetErrorString(r) + "\n" + olog; return false; }
    OptixPipelineLinkOptions lo{};
    lo.maxTraceDepth = 1;
    OptixPipeline pipeline = nullptr;
    olen = sizeof(olog);
    r = optixPipelineCreate(context_, &pco, &lo, groups.data(), unsigned(groups.size()), olog, &olen, &pipeline);
    if (r != OPTIX_SUCCESS) { log = std::string("optixPipelineCreate: ") + optixGetErrorString(r) + "\n" + olog; return false; }
    OPTIX_CHECK(optixPipelineSetStackSizeFromCallDepths(pipeline, 1, 0, 0, 0, 2));

    CUDA_CHECK(cudaDeviceSynchronize());
    if (pipeline_) optixPipelineDestroy(pipeline_);
    for (auto g : groups_) optixProgramGroupDestroy(g);
    if (module_) optixModuleDestroy(module_);
    pipeline_ = pipeline;
    groups_ = groups;
    module_ = module;

    auto record = [&](OptixProgramGroup g, CUdeviceptr& dst) {
        FRecord rec{};
        OPTIX_CHECK(optixSbtRecordPackHeader(g, &rec));
        if (!dst) CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&dst), sizeof(FRecord)));
        CUDA_CHECK(cudaMemcpy(reinterpret_cast<void*>(dst), &rec, sizeof(FRecord), cudaMemcpyHostToDevice));
    };
    record(groups_[0], rgBakeSurface_);
    record(groups_[1], rgBakeVolume_);
    record(groups_[2], rgBakeMirror_);
    record(groups_[3], rgMirror_);
    record(groups_[4], rgSea_);
    record(groups_[5], rgCompose_);
    record(groups_[6], rgFinal_);
    record(groups_[RG + 0], missRecord_);
    record(groups_[RG + 1], hitRecord_);
    sbt_ = {};
    sbt_.missRecordBase = missRecord_;
    sbt_.missRecordStrideInBytes = sizeof(FRecord);
    sbt_.missRecordCount = 1;
    sbt_.hitgroupRecordBase = hitRecord_;
    sbt_.hitgroupRecordStrideInBytes = sizeof(FRecord);
    sbt_.hitgroupRecordCount = 1;
    log = nvlog;
    return true;
}

template <class T> static T* upload(const std::vector<T>& v, std::vector<void*>& owned) {
    if (v.empty()) return nullptr;
    T* p = nullptr;
    CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&p), v.size() * sizeof(T)));
    CUDA_CHECK(cudaMemcpy(p, v.data(), v.size() * sizeof(T), cudaMemcpyHostToDevice));
    owned.push_back(p);
    return p;
}

// compact: built, then copied into the size it needs (a modelled tree's GAS, shared by thousands of copies)
static void* buildAS(OptixDeviceContext ctx, const OptixBuildInput& bi, OptixTraversableHandle& handle, bool compact = false,
                     size_t* bytes = nullptr) {
    OptixAccelBuildOptions ao{};
    ao.buildFlags = OPTIX_BUILD_FLAG_PREFER_FAST_TRACE | (compact ? OPTIX_BUILD_FLAG_ALLOW_COMPACTION : 0u);
    ao.operation = OPTIX_BUILD_OPERATION_BUILD;
    OptixAccelBufferSizes sizes{};
    OPTIX_CHECK(optixAccelComputeMemoryUsage(ctx, &ao, &bi, 1, &sizes));
    void *temp = nullptr, *out = nullptr;
    size_t* compSize = nullptr;
    CUDA_CHECK(cudaMalloc(&temp, sizes.tempSizeInBytes));
    CUDA_CHECK(cudaMalloc(&out, sizes.outputSizeInBytes));
    OptixAccelEmitDesc emit{};
    if (compact) {
        CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&compSize), sizeof(size_t)));
        emit.type = OPTIX_PROPERTY_TYPE_COMPACTED_SIZE;
        emit.result = CUdeviceptr(compSize);
    }
    OPTIX_CHECK(optixAccelBuild(ctx, nullptr, &ao, &bi, 1, CUdeviceptr(temp), sizes.tempSizeInBytes, CUdeviceptr(out), sizes.outputSizeInBytes,
                                &handle, compact ? &emit : nullptr, compact ? 1u : 0u));
    CUDA_CHECK(cudaDeviceSynchronize());
    cudaFree(temp);
    size_t used = sizes.outputSizeInBytes;
    if (compact) {
        size_t cs = 0;
        CUDA_CHECK(cudaMemcpy(&cs, compSize, sizeof(size_t), cudaMemcpyDeviceToHost));
        cudaFree(compSize);
        if (cs < sizes.outputSizeInBytes) {
            void* small = nullptr;
            CUDA_CHECK(cudaMalloc(&small, cs));
            OPTIX_CHECK(optixAccelCompact(ctx, nullptr, handle, CUdeviceptr(small), cs, &handle));
            CUDA_CHECK(cudaDeviceSynchronize());
            cudaFree(out);
            out = small;
            used = cs;
        }
    }
    if (bytes) *bytes += used;
    return out;
}

void FenerRenderer::uploadScene(const FenerScene& s) {
    CUDA_CHECK(cudaDeviceSynchronize());
    for (void* p : sceneBuffers_) cudaFree(p);
    sceneBuffers_.clear();
    gasBytes_ = 0;
    if (s.meshes.size() > FENER_MAX_MESHES) std::fprintf(stderr, "too many meshes: %zu\n", s.meshes.size());
    std::vector<OptixTraversableHandle> gas(s.meshes.size(), 0);
    for (size_t k = 0; k < s.meshes.size() && k < FENER_MAX_MESHES; ++k) {
        const FMeshCPU& m = s.meshes[k];
        FMesh& dm = params_.meshes[k];
        dm.pos = upload(m.pos, sceneBuffers_);
        dm.nrm = upload(m.nrm, sceneBuffers_);
        dm.idx = upload(m.idx, sceneBuffers_);
        dm.mat = upload(m.mat, sceneBuffers_);
        dm.uv = upload(m.uv, sceneBuffers_);
        if (m.idx.empty()) continue;
        OptixBuildInput bi{};
        bi.type = OPTIX_BUILD_INPUT_TYPE_TRIANGLES;
        CUdeviceptr verts = CUdeviceptr(dm.pos);
        bi.triangleArray.vertexFormat = OPTIX_VERTEX_FORMAT_FLOAT3;
        bi.triangleArray.vertexStrideInBytes = sizeof(float3);
        bi.triangleArray.numVertices = unsigned(m.pos.size());
        bi.triangleArray.vertexBuffers = &verts;
        bi.triangleArray.indexFormat = OPTIX_INDICES_FORMAT_UNSIGNED_INT3;
        bi.triangleArray.indexStrideInBytes = sizeof(uint3);
        bi.triangleArray.numIndexTriplets = unsigned(m.idx.size());
        bi.triangleArray.indexBuffer = CUdeviceptr(dm.idx);
        // a needle card is cut by its alpha map; a shadow ray multiplies what each lets through, once per card
        const unsigned int flags[1] = {unsigned(m.cutout ? OPTIX_GEOMETRY_FLAG_REQUIRE_SINGLE_ANYHIT_CALL : OPTIX_GEOMETRY_FLAG_DISABLE_ANYHIT)};
        bi.triangleArray.flags = flags;
        bi.triangleArray.numSbtRecords = 1;
        sceneBuffers_.push_back(buildAS(context_, bi, gas[k], m.cutout || m.idx.size() > 200000, &gasBytes_));
    }
    std::vector<OptixInstance> inst;
    std::vector<FInstance> finst;
    inst.reserve(s.instances.size());
    for (const FInstanceCPU& in : s.instances) {
        if (in.mesh < 0 || size_t(in.mesh) >= gas.size() || !gas[in.mesh]) continue;
        OptixInstance oi{};
        std::memcpy(oi.transform, in.m, sizeof(in.m));
        oi.instanceId = unsigned(inst.size());
        oi.sbtOffset = 0;
        oi.visibilityMask = in.mask;
        oi.flags = OPTIX_INSTANCE_FLAG_NONE;
        oi.traversableHandle = gas[in.mesh];
        inst.push_back(oi);
        FInstance f{};
        f.r0 = make_float4(in.m[0], in.m[1], in.m[2], in.m[3]);
        f.r1 = make_float4(in.m[4], in.m[5], in.m[6], in.m[7]);
        f.r2 = make_float4(in.m[8], in.m[9], in.m[10], in.m[11]);
        f.mesh = in.mesh;
        f.scale = std::sqrt(in.m[0] * in.m[0] + in.m[4] * in.m[4] + in.m[8] * in.m[8]);
        finst.push_back(f);
    }
    OptixInstance* dInst = upload(inst, sceneBuffers_);
    params_.instances = upload(finst, sceneBuffers_);
    params_.materials = upload(s.materials, sceneBuffers_);
    OptixBuildInput bi{};
    bi.type = OPTIX_BUILD_INPUT_TYPE_INSTANCES;
    bi.instanceArray.instances = CUdeviceptr(dInst);
    bi.instanceArray.numInstances = unsigned(inst.size());
    OptixTraversableHandle h = 0;
    sceneBuffers_.push_back(buildAS(context_, bi, h));
    params_.handle = h;
    params_.lampPos = s.lampPos;
    params_.winCorner = s.winCorner;
    params_.winU = s.winU;
    params_.winV = s.winV;
    params_.winN = s.winN;
    freeView(0);
    freeView(1);
}

void FenerRenderer::launch(CUdeviceptr raygen, unsigned int w, unsigned int h, float* ms) {
    sbt_.raygenRecord = raygen;
    CUDA_CHECK(cudaMemcpyAsync(reinterpret_cast<void*>(dParams_), &params_, sizeof(FenerParams), cudaMemcpyHostToDevice, stream_));
    CUDA_CHECK(cudaEventRecord(ev0_, stream_));
    OPTIX_CHECK(optixLaunch(pipeline_, stream_, dParams_, sizeof(FenerParams), &sbt_, w, h, 1));
    CUDA_CHECK(cudaEventRecord(ev1_, stream_));
    CUDA_CHECK(cudaEventSynchronize(ev1_));
    if (ms) cudaEventElapsedTime(ms, ev0_, ev1_);
}

// The sub-pixel positions: the first S points of the 2-D Sobol sequence, a (0,2)-net (stratified in every
// elementary interval: S strata in x, S in y, sqrt(S) x sqrt(S) cells), centred in their strata.
static void sobolNet(unsigned int S, float2* out) {
    for (unsigned int i = 0; i < S; ++i) {
        unsigned int x = 0, y = 0;
        for (unsigned int b = 0; b < 32; ++b)
            if (i & (1u << b)) x |= 1u << (31 - b);
        for (unsigned int v = 1u << 31, k = i; k; k >>= 1, v ^= v >> 1)
            if (k & 1u) y ^= v;
        const float s = 2.3283064365e-10f, c = 0.5f / float(S);
        out[i] = make_float2(float(x) * s + c, float(y) * s + c);
    }
}

void FenerRenderer::setSampling(const FenerSampling& in) {
    FenerSampling s = in;
    s.S = s.S >= 64 ? 64u : s.S >= 16 ? 16u : 4u;
    s.nv = std::max(32u, (s.nv + 31u) / 32u * 32u);
    while (s.nv % s.S) s.nv += 32u;
    s.nm = std::max(s.S, (s.nm + s.S - 1u) / s.S * s.S);
    s.nvm = std::max(32u, (s.nvm + 31u) / 32u * 32u);
    while (s.nvm % s.S) s.nvm += 32u;
    s.nmm = std::max(s.S, (s.nmm + s.S - 1u) / s.S * s.S);
    s.nsky = std::max(1u, s.nsky);
    s.nwin = std::max(1u, s.nwin);
    if (!(s == sampling_) || params_.S == 0) {
        freeView(0);
        freeView(1);
    }
    sampling_ = s;
    params_.S = s.S;
    params_.nv = s.nv;
    params_.nm = s.nm;
    params_.nvm = s.nvm;
    params_.nmm = s.nmm;
    params_.nsky = s.nsky;
    params_.nwin = s.nwin;
    params_.covBias = 0.5f * std::log2(float(s.S)) + 0.6f;
    sobolNet(s.S, params_.sub);
}

void FenerRenderer::freeView(int v) {
    CUDA_CHECK(cudaDeviceSynchronize());
    for (void* p : viewBuffers_[v]) cudaFree(p);
    viewBuffers_[v].clear();
    viewBytes_[v] = 0;
    const FCamera cam = views_[v].cam;
    const float e = views_[v].exposure;
    views_[v] = FBakeView{};
    views_[v].cam = cam;
    views_[v].exposure = e;
    baked_[v] = false;
}

template <class T> T* FenerRenderer::viewAlloc(int v, size_t count) {
    T* p = devAlloc<T>(count);
    viewBuffers_[v].push_back(p);
    viewBytes_[v] += count * sizeof(T);
    return p;
}

// Bake one shot: the surfaces, then the fog (which needs the sub-samples' distances). In bands of rows, so that no
// launch holds the GPU long enough for Windows to reset the display driver (TDR, 2 s).
double FenerRenderer::bakeView(int v, const FCamera& cam, float exposure) {
    const auto t0 = std::chrono::steady_clock::now();
    freeView(v);
    const size_t n = size_t(width_) * height_;
    FBakeView& b = views_[v];
    b.cam = cam;
    b.exposure = exposure;
    b.stat = viewAlloc<float4>(v, n);
    b.lamp = viewAlloc<float4>(v, 2 * n);
    b.sea = viewAlloc<unsigned long long>(v, n);
    b.seaVis = viewAlloc<unsigned long long>(v, 3 * n);
    b.depth = viewAlloc<unsigned short>(v, n * params_.S);
    b.vis = viewAlloc<unsigned int>(v, n * (params_.nv / 32));
    b.leak = viewAlloc<float>(v, n);
    b.gdepth = viewAlloc<float4>(v, n);
    const size_t nm = size_t(params_.mW) * params_.mH;
    b.mstat = viewAlloc<float4>(v, nm);
    b.mlamp = viewAlloc<float4>(v, 2 * nm);
    b.mdepth = viewAlloc<unsigned short>(v, nm * params_.S);
    b.mvis = viewAlloc<unsigned int>(v, nm * (params_.nvm / 32));
    b.mleak = viewAlloc<float>(v, nm);
    // the mirror image: the shot's azimuth, its width and a margin either side for the waves' tilt
    b.mAz0 = std::atan2(cam.fwd.x, cam.fwd.z);
    b.mAzHalf = std::atan(cam.tanHalfX) + mirrorMargin_;
    params_.v = b;
    const unsigned int band = params_.S >= 64 ? 16u : 32u;
    for (unsigned int y0 = 0; y0 < height_; y0 += band) {
        params_.bakeY0 = y0;
        launch(rgBakeSurface_, width_, std::min(band, height_ - y0), nullptr);
    }
    for (unsigned int y0 = 0; y0 < height_; y0 += band) {
        params_.bakeY0 = y0;
        launch(rgBakeVolume_, width_, std::min(band, height_ - y0), nullptr);
    }
    for (unsigned int y0 = 0; y0 < params_.mH; y0 += band) {
        params_.bakeY0 = y0;
        launch(rgBakeMirror_, params_.mW, std::min(band, params_.mH - y0), nullptr);
    }
    params_.bakeY0 = 0;
    baked_[v] = true;
    params_.v = views_[cur_];
    return std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
}

void FenerRenderer::setSea(const FenerSeaSettings& s) {
    CUDA_CHECK(cudaDeviceSynchronize());
    sea_.init(s);
    // per cascade: h0, omega, 4 complex fields, two float4 pyramids
    seaBytes_ = size_t(FENER_SEA_CASCADES) * s.N * s.N * (sizeof(float2) + sizeof(float) + 4 * sizeof(float2) + 2 * sizeof(float4) * 4 / 3);
    for (int c = 0; c < FENER_SEA_CASCADES; ++c) {
        params_.seaT0[c] = sea_.tex0(c);
        params_.seaT1[c] = sea_.tex1(c);
        params_.seaInvPatch[c] = 1.0f / s.patch[c];
    }
}

void FenerRenderer::useView(int v) {
    cur_ = v;
    params_.v = views_[v];
}

void FenerRenderer::renderFrame() {
    params_.v = views_[cur_];
    if (!baked_[cur_]) return;
    sea_.update(params_.time, stream_);   // the waves at this moment (their own GPU time)
    times_.waves = sea_.ms;
    launch(rgMirror_, params_.mW, params_.mH, &times_.mirror);
    CUDA_CHECK(cudaEventRecord(ev0_, stream_));
    mirrorPyr_.build(params_.mirrorL, stream_);   // the rough reflections read its pyramid
    CUDA_CHECK(cudaEventRecord(ev1_, stream_));
    CUDA_CHECK(cudaEventSynchronize(ev1_));
    cudaEventElapsedTime(&times_.pyramid, ev0_, ev1_);
    launch(rgSea_, width_, height_, &times_.sea);
    launch(rgCompose_, width_, height_, &times_.compose);
    CUDA_CHECK(cudaEventRecord(ev0_, stream_));
    launchBloom(params_.hdr, int(width_), int(height_), wideLevels_, wideAccum_, kWideLevels, stream_);
    launchBloom(params_.emissive, int(width_), int(height_), narrowLevels_, narrowAccum_, kNarrowLevels, stream_);
    CUDA_CHECK(cudaEventRecord(ev1_, stream_));
    CUDA_CHECK(cudaEventSynchronize(ev1_));
    cudaEventElapsedTime(&times_.glow, ev0_, ev1_);
    params_.glowWide = wideAccum_[0];
    params_.glowNarrow = narrowAccum_[0];
    launch(rgFinal_, width_, height_, &times_.final);
}

void FenerRenderer::download(std::vector<uchar4>& out) {
    out.resize(size_t(width_) * height_);
    CUDA_CHECK(cudaMemcpy(out.data(), params_.output, out.size() * sizeof(uchar4), cudaMemcpyDeviceToHost));
}
void FenerRenderer::downloadHdr(std::vector<float4>& out) {
    out.resize(size_t(width_) * height_);
    CUDA_CHECK(cudaMemcpy(out.data(), params_.hdr, out.size() * sizeof(float4), cudaMemcpyDeviceToHost));
}

// The OptiX objects; the device memory goes with the application's device reset after every scene (app.cpp).
void FenerRenderer::shutdown() {
    cudaDeviceSynchronize();
    sea_.release();
    mirrorPyr_.release();
    if (pipeline_) optixPipelineDestroy(pipeline_);
    for (auto g : groups_) optixProgramGroupDestroy(g);
    if (module_) optixModuleDestroy(module_);
    if (context_) optixDeviceContextDestroy(context_);
    pipeline_ = nullptr;
    groups_.clear();
    module_ = nullptr;
    context_ = nullptr;
}
