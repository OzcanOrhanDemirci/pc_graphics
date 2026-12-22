#include "scenes/motor/motor_renderer.h"

#include "core/bloom.h"

#include <nvrtc.h>
#include <optix_stubs.h>

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <sstream>

#define CUDA_CHECK(x)                                                                                    \
    do {                                                                                                 \
        cudaError_t e_ = (x);                                                                            \
        if (e_ != cudaSuccess) {                                                                         \
            std::fprintf(stderr, "CUDA %s:%d %s: %s\n", __FILE__, __LINE__, #x, cudaGetErrorString(e_)); \
            std::exit(1);                                                                                \
        }                                                                                                \
    } while (0)
#define OPTIX_CHECK(x)                                                                                     \
    do {                                                                                                   \
        OptixResult r_ = (x);                                                                              \
        if (r_ != OPTIX_SUCCESS) {                                                                         \
            std::fprintf(stderr, "OptiX %s:%d %s: %s\n", __FILE__, __LINE__, #x, optixGetErrorString(r_)); \
            std::exit(1);                                                                                  \
        }                                                                                                  \
    } while (0)

namespace {

struct __align__(OPTIX_SBT_RECORD_ALIGNMENT) Record {
    char header[OPTIX_SBT_RECORD_HEADER_SIZE];
};
void optixLog(unsigned int level, const char* tag, const char* msg, void*) {
    if (level <= 2) std::fprintf(stderr, "[optix %u][%s] %s\n", level, tag, msg);
}
std::string readText(const std::string& path) {
    std::ifstream in(path, std::ios::binary);
    std::stringstream ss;
    ss << in.rdbuf();
    return ss.str();
}
template <class T> T* toDevice(const std::vector<T>& v, std::vector<void*>& owned, size_t* bytes = nullptr) {
    if (v.empty()) return nullptr;
    T* p = nullptr;
    CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&p), v.size() * sizeof(T)));
    CUDA_CHECK(cudaMemcpy(p, v.data(), v.size() * sizeof(T), cudaMemcpyHostToDevice));
    owned.push_back(p);
    if (bytes) *bytes += v.size() * sizeof(T);
    return p;
}

}   // namespace

bool MotorRenderer::init(int width, int height, const std::string& root, std::string& err) {
    root_ = root;
    width_ = width;
    height_ = height;
    cudaDeviceProp prop{};
    if (cudaGetDeviceProperties(&prop, 0) != cudaSuccess) {
        err = "CUDA device missing";
        return false;
    }
    deviceName = prop.name;
    CUDA_CHECK(cudaSetDevice(0));
    CUDA_CHECK(cudaFree(nullptr));
    CUDA_CHECK(cudaStreamCreateWithFlags(reinterpret_cast<cudaStream_t*>(&stream_), cudaStreamNonBlocking));
    for (auto& e : ev_) CUDA_CHECK(cudaEventCreate(&e));
    OPTIX_CHECK(optixInit());
    OptixDeviceContextOptions o{};
    o.logCallbackFunction = optixLog;
    o.logCallbackLevel = 4;
    OPTIX_CHECK(optixDeviceContextCreate(nullptr, &o, &context_));
    params = {};
    params.layout = unsigned(sizeof(MotorParams));
    params.width = unsigned(width);
    params.height = unsigned(height);
    const size_t n = size_t(width) * height;
    CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&params.hdr), n * sizeof(float4)));
    CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&params.output), n * sizeof(uchar4)));
    CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&params.pick), n * sizeof(unsigned int)));
    CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&params.value), n * sizeof(float)));
    CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&params.depth), n * sizeof(float)));
    CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&dSegs_), kMaxSegs * sizeof(MSeg)));
    CUDA_CHECK(cudaMemset(params.output, 0, n * sizeof(uchar4)));
    CUDA_CHECK(cudaMemset(params.pick, 0xFF, n * sizeof(unsigned int)));
    int lw = width / 2, lh = height / 2;
    for (int k = 0; k < kLevels; ++k) {
        CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&levels_[k]), size_t(std::max(lw, 1)) * std::max(lh, 1) * sizeof(float4)));
        CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&glare_[k]), size_t(std::max(lw, 1)) * std::max(lh, 1) * sizeof(float4)));
        lw /= 2;
        lh /= 2;
    }
    CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&dParams_), sizeof(MotorParams)));
    CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&params.badCount), sizeof(unsigned int)));
    CUDA_CHECK(cudaMemset(params.badCount, 0, sizeof(unsigned int)));
    CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&params.probe), MT_PROBE * sizeof(float)));
    // the studio's irradiance: the half that is read, the half a pass writes
    const size_t room = size_t(12) * MT_ROOM_N * MT_ROOM_N * sizeof(float4);
    CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&params.roomE), room));
    CUDA_CHECK(cudaMemset(params.roomE, 0, room));
    params.spp = 1;
    params.bounces = 4;
    params.footScale = 0.7f;
    params.roomGain = 1.0f;
    params.phaseLevel = 1.0f;
    return true;
}

bool MotorRenderer::compile(std::string& log) {
    const std::string srcPath = root_ + "/src/scenes/motor/device/motor.cu";
    const std::string src = readText(srcPath);
    if (src.empty()) {
        log = "cannot read " + srcPath;
        return false;
    }
    nvrtcProgram prog;
    if (nvrtcCreateProgram(&prog, src.c_str(), "motor.cu", 0, nullptr, nullptr) != NVRTC_SUCCESS) {
        log = "nvrtcCreateProgram failed";
        return false;
    }
    const std::string inc[] = {"-I" + root_ + "/src", "-I" + root_ + "/third_party/optix/include", "-I" + root_ + "/third_party/cuda/include"};
    std::vector<const char*> opts = {"--std=c++17", "-arch=compute_89", "--use_fast_math", "--relocatable-device-code=true", "--optix-ir", "-lineinfo", "-D__x86_64"};
    for (const auto& s : inc) opts.push_back(s.c_str());
    if (words.on()) opts.push_back("-DMT_WORDS");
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
    pco.traversableGraphFlags = OPTIX_TRAVERSABLE_GRAPH_FLAG_ALLOW_SINGLE_LEVEL_INSTANCING;
    pco.numPayloadValues = 0;
    pco.numAttributeValues = 2;
    pco.exceptionFlags = OPTIX_EXCEPTION_FLAG_NONE;
    pco.pipelineLaunchParamsVariableName = "params";
    pco.pipelineLaunchParamsSizeInBytes = sizeof(MotorParams);
    pco.usesPrimitiveTypeFlags = OPTIX_PRIMITIVE_TYPE_FLAGS_TRIANGLE;
    char olog[8192];
    size_t olen = sizeof(olog);
    OptixModule module = nullptr;
    OptixResult r = optixModuleCreate(context_, &mco, &pco, ir.data(), ir.size(), olog, &olen, &module);
    if (r != OPTIX_SUCCESS) {
        log = std::string("optixModuleCreate: ") + optixGetErrorString(r) + "\n" + olog;
        return false;
    }
    std::vector<const char*> rg = {"__raygen__render", "__raygen__room", "__raygen__final", "__raygen__probe", "__raygen__lines"};
    if (words.on()) rg.insert(rg.end(), {"__raygen__wordlight", "__raygen__words"});
    std::vector<OptixProgramGroupDesc> d(rg.size() + 2);
    for (auto& x : d) std::memset(&x, 0, sizeof(x));
    for (size_t i = 0; i < rg.size(); ++i) {
        d[i].kind = OPTIX_PROGRAM_GROUP_KIND_RAYGEN;
        d[i].raygen.module = module;
        d[i].raygen.entryFunctionName = rg[i];
    }
    d[rg.size()].kind = OPTIX_PROGRAM_GROUP_KIND_MISS;       // traversal only: no programs
    d[rg.size() + 1].kind = OPTIX_PROGRAM_GROUP_KIND_HITGROUP;
    std::vector<OptixProgramGroup> groups(d.size());
    OptixProgramGroupOptions go{};
    olen = sizeof(olog);
    r = optixProgramGroupCreate(context_, d.data(), unsigned(d.size()), &go, olog, &olen, groups.data());
    if (r != OPTIX_SUCCESS) {
        log = std::string("optixProgramGroupCreate: ") + optixGetErrorString(r) + "\n" + olog;
        return false;
    }
    OptixPipelineLinkOptions lo{};
    lo.maxTraceDepth = 1;
    OptixPipeline pipeline = nullptr;
    olen = sizeof(olog);
    r = optixPipelineCreate(context_, &pco, &lo, groups.data(), unsigned(groups.size()), olog, &olen, &pipeline);
    if (r != OPTIX_SUCCESS) {
        log = std::string("optixPipelineCreate: ") + optixGetErrorString(r) + "\n" + olog;
        return false;
    }
    OPTIX_CHECK(optixPipelineSetStackSizeFromCallDepths(pipeline, 1, 0, 0, 0, 2));
    CUDA_CHECK(cudaDeviceSynchronize());
    if (pipeline_) optixPipelineDestroy(pipeline_);
    for (auto g : groups_) optixProgramGroupDestroy(g);
    if (module_) optixModuleDestroy(module_);
    pipeline_ = pipeline;
    groups_ = groups;
    module_ = module;
    auto record = [&](OptixProgramGroup g, CUdeviceptr& dst) {
        Record rec;
        OPTIX_CHECK(optixSbtRecordPackHeader(g, &rec));
        if (!dst) CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&dst), sizeof(Record)));
        CUDA_CHECK(cudaMemcpy(reinterpret_cast<void*>(dst), &rec, sizeof(Record), cudaMemcpyHostToDevice));
    };
    record(groups_[0], rgRender_);
    record(groups_[1], rgRoom_);
    record(groups_[2], rgFinal_);
    record(groups_[3], rgProbe_);
    record(groups_[4], rgLines_);
    if (words.on()) record(groups_[5], rgWordLight_), record(groups_[6], rgWords_);
    record(groups_[rg.size()], miss_);
    record(groups_[rg.size() + 1], hit_);
    sbt_ = {};
    sbt_.missRecordBase = miss_;
    sbt_.missRecordStrideInBytes = sizeof(Record);
    sbt_.missRecordCount = 1;
    sbt_.hitgroupRecordBase = hit_;
    sbt_.hitgroupRecordStrideInBytes = sizeof(Record);
    sbt_.hitgroupRecordCount = 1;
    log = nvlog;
    return true;
}

int MotorRenderer::addPart(const MotorMeshCPU& m) {
    PartGpu g;
    g.tris = unsigned(m.idx.size());
    g.rec.verts = unsigned(m.pos.size());
    g.rec.pos = toDevice(m.pos, owned_, &geomBytes);
    g.rec.nrm = toDevice(m.nrm, owned_, &geomBytes);
    g.rec.uv = toDevice(m.uv, owned_, &geomBytes);
    g.rec.idx = toDevice(m.idx, owned_, &geomBytes);
    g.rec.face = toDevice(m.face, owned_, &geomBytes);
    g.rec.faces = toDevice(m.faces, owned_, &geomBytes);
    g.rec.keys = m.keys > 1 ? m.keys : 0;
    if (g.rec.keys) {
        g.rec.keyPos = toDevice(m.keyPos, owned_, &geomBytes);
        g.rec.keyNrm = toDevice(m.keyNrm, owned_, &geomBytes);
    }
    if (g.rec.keys) {
        // the loose vertices the GAS is refitted from; they start as key 0
        const size_t n = m.pos.size() * sizeof(float3);
        g.keyPos = m.keyPos;
        CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&g.livePos), n));
        CUDA_CHECK(cudaMallocHost(reinterpret_cast<void**>(&g.hostPos), n));
        CUDA_CHECK(cudaMemcpy(g.livePos, m.keyPos.data(), n, cudaMemcpyHostToDevice));
        g.keyBuilt = 0.0f;
    }
    const std::vector<CUdeviceptr> vb = {CUdeviceptr(g.rec.keys ? g.livePos : g.rec.pos)};
    OptixBuildInput bi{};
    bi.type = OPTIX_BUILD_INPUT_TYPE_TRIANGLES;
    bi.triangleArray.vertexFormat = OPTIX_VERTEX_FORMAT_FLOAT3;
    bi.triangleArray.vertexStrideInBytes = sizeof(float3);
    bi.triangleArray.numVertices = unsigned(m.pos.size());
    bi.triangleArray.vertexBuffers = vb.data();
    bi.triangleArray.indexFormat = OPTIX_INDICES_FORMAT_UNSIGNED_INT3;
    bi.triangleArray.indexStrideInBytes = sizeof(uint3);
    bi.triangleArray.numIndexTriplets = g.tris;
    bi.triangleArray.indexBuffer = CUdeviceptr(g.rec.idx);
    const unsigned int flags = OPTIX_GEOMETRY_FLAG_DISABLE_ANYHIT;
    bi.triangleArray.flags = &flags;
    bi.triangleArray.numSbtRecords = 1;
    OptixAccelBuildOptions ao{};
    ao.buildFlags = OPTIX_BUILD_FLAG_PREFER_FAST_TRACE | (g.rec.keys ? OPTIX_BUILD_FLAG_ALLOW_UPDATE : OPTIX_BUILD_FLAG_ALLOW_COMPACTION);
    ao.operation = OPTIX_BUILD_OPERATION_BUILD;
    OptixAccelBufferSizes sizes{};
    OPTIX_CHECK(optixAccelComputeMemoryUsage(context_, &ao, &bi, 1, &sizes));
    void *temp = nullptr, *out = nullptr;
    size_t* comp = nullptr;
    if (g.rec.keys) {
        g.outBytes = sizes.outputSizeInBytes;
        g.tempBytes = std::max(sizes.tempSizeInBytes, sizes.tempUpdateSizeInBytes);
        CUDA_CHECK(cudaMalloc(&g.out, g.outBytes));
        CUDA_CHECK(cudaMalloc(&g.temp, g.tempBytes));
        OPTIX_CHECK(optixAccelBuild(context_, nullptr, &ao, &bi, 1, CUdeviceptr(g.temp), g.tempBytes, CUdeviceptr(g.out), g.outBytes, &g.gas, nullptr, 0));
        CUDA_CHECK(cudaDeviceSynchronize());
        owned_.insert(owned_.end(), {g.livePos, g.out, g.temp});
        gasBytes += g.outBytes + g.tempBytes;
        triangles += g.tris;
        parts_.push_back(std::move(g));
        return int(parts_.size()) - 1;
    }
    CUDA_CHECK(cudaMalloc(&temp, sizes.tempSizeInBytes));
    CUDA_CHECK(cudaMalloc(&out, sizes.outputSizeInBytes));
    CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&comp), sizeof(size_t)));
    OptixAccelEmitDesc emit{};
    emit.type = OPTIX_PROPERTY_TYPE_COMPACTED_SIZE;
    emit.result = CUdeviceptr(comp);
    OPTIX_CHECK(optixAccelBuild(context_, nullptr, &ao, &bi, 1, CUdeviceptr(temp), sizes.tempSizeInBytes, CUdeviceptr(out), sizes.outputSizeInBytes, &g.gas, &emit, 1));
    CUDA_CHECK(cudaDeviceSynchronize());
    size_t cs = 0;
    CUDA_CHECK(cudaMemcpy(&cs, comp, sizeof(size_t), cudaMemcpyDeviceToHost));
    cudaFree(temp);
    cudaFree(comp);
    if (cs < sizes.outputSizeInBytes) {
        void* small = nullptr;
        CUDA_CHECK(cudaMalloc(&small, cs));
        OPTIX_CHECK(optixAccelCompact(context_, nullptr, g.gas, CUdeviceptr(small), cs, &g.gas));
        CUDA_CHECK(cudaDeviceSynchronize());
        cudaFree(out);
        out = small;
        gasBytes += cs;
    } else {
        gasBytes += sizes.outputSizeInBytes;
    }
    owned_.push_back(out);
    triangles += g.tris;
    parts_.push_back(g);
    return int(parts_.size()) - 1;
}

void MotorRenderer::refit(PartGpu& p, float key) {
    if (!p.rec.keys || key == p.keyBuilt) return;
    const size_t n = p.rec.verts;
    const int i = std::clamp(int(key), 0, p.rec.keys - 2);
    const float t = key - float(i);
    const float3 *a = p.keyPos.data() + size_t(i) * n, *b = a + n;
    const cudaStream_t s = cudaStream_t(stream_);
    CUDA_CHECK(cudaStreamSynchronize(s));   // the last frame's copy out of the pinned buffer is done
    for (size_t k = 0; k < n; ++k) p.hostPos[k] = a[k] + (b[k] - a[k]) * t;
    CUDA_CHECK(cudaMemcpyAsync(p.livePos, p.hostPos, n * sizeof(float3), cudaMemcpyHostToDevice, s));
    const CUdeviceptr vb = CUdeviceptr(p.livePos);
    OptixBuildInput bi{};
    bi.type = OPTIX_BUILD_INPUT_TYPE_TRIANGLES;
    bi.triangleArray.vertexFormat = OPTIX_VERTEX_FORMAT_FLOAT3;
    bi.triangleArray.vertexStrideInBytes = sizeof(float3);
    bi.triangleArray.numVertices = p.rec.verts;
    bi.triangleArray.vertexBuffers = &vb;
    bi.triangleArray.indexFormat = OPTIX_INDICES_FORMAT_UNSIGNED_INT3;
    bi.triangleArray.indexStrideInBytes = sizeof(uint3);
    bi.triangleArray.numIndexTriplets = p.tris;
    bi.triangleArray.indexBuffer = CUdeviceptr(p.rec.idx);
    const unsigned int flags = OPTIX_GEOMETRY_FLAG_DISABLE_ANYHIT;
    bi.triangleArray.flags = &flags;
    bi.triangleArray.numSbtRecords = 1;
    // built anew at the twist's two ends (where the wheel rests, the tightest boxes), refitted on the way
    const bool rest = key <= 0.0f || key >= float(p.rec.keys - 1);
    OptixAccelBuildOptions ao{};
    ao.buildFlags = OPTIX_BUILD_FLAG_PREFER_FAST_TRACE | OPTIX_BUILD_FLAG_ALLOW_UPDATE;
    ao.operation = rest ? OPTIX_BUILD_OPERATION_BUILD : OPTIX_BUILD_OPERATION_UPDATE;
    OPTIX_CHECK(optixAccelBuild(context_, stream_, &ao, &bi, 1, CUdeviceptr(p.temp), p.tempBytes, CUdeviceptr(p.out), p.outBytes, &p.gas, nullptr, 0));
    p.keyBuilt = key;
}

void MotorRenderer::setMaterials(const std::vector<MMaterial>& m) {
    if (!dMaterials_) dMaterials_ = toDevice(m, owned_);
    else CUDA_CHECK(cudaMemcpy(dMaterials_, m.data(), m.size() * sizeof(MMaterial), cudaMemcpyHostToDevice));
    params.materials = dMaterials_;
}

void MotorRenderer::setLights(const std::vector<MLight>& l) {
    params.nLights = int(std::min<size_t>(l.size(), MT_MAX_LIGHTS));
    for (int i = 0; i < params.nLights; ++i) {
        MLight& x = params.lights[i];
        x = l[size_t(i)];
        x.n = normalize(cross(x.u, x.v));
        x.area = 4.0f * length(cross(x.u, x.v));
        x.power = (0.2126f * x.le.x + 0.7152f * x.le.y + 0.0722f * x.le.z) * x.area * (1.0f - 0.45f * x.soft);
    }
}

void MotorRenderer::place(const std::vector<MotorInstance>& all) {
    const size_t n = all.size();
    if (parts_.size() != dPartsN_) {
        std::vector<MPart> recs;
        for (const auto& p : parts_) recs.push_back(p.rec);
        dParts_ = toDevice(recs, owned_);
        dPartsN_ = parts_.size();
        params.parts = dParts_;
    }
    if (n > instCap_) {
        CUDA_CHECK(cudaDeviceSynchronize());
        cudaFree(dInst_);
        cudaFree(dRec_);
        if (hInst_) cudaFreeHost(hInst_);
        if (hRec_) cudaFreeHost(hRec_);
        instCap_ = n + n / 4 + 64;
        CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&dInst_), instCap_ * sizeof(OptixInstance)));
        CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&dRec_), instCap_ * sizeof(MInst)));
        CUDA_CHECK(cudaMallocHost(reinterpret_cast<void**>(&hInst_), instCap_ * sizeof(OptixInstance)));
        CUDA_CHECK(cudaMallocHost(reinterpret_cast<void**>(&hRec_), instCap_ * sizeof(MInst)));
    }
    for (const MotorInstance& a : all) refit(parts_[size_t(a.part)], a.key);   // (a part's copies share one key)
    instancedTriangles = 0;
    for (size_t i = 0; i < n; ++i) {
        const MotorInstance& a = all[i];
        const PartGpu& p = parts_[size_t(a.part)];
        OptixInstance& o = hInst_[i];
        std::memset(&o, 0, sizeof(o));
        std::memcpy(o.transform, a.now.data(), sizeof(o.transform));
        o.instanceId = unsigned(i);
        o.visibilityMask = a.hidden ? 0u : a.stage || a.whole ? 2u : a.bends && !a.outer ? 4u : 1u;
        o.flags = OPTIX_INSTANCE_FLAG_NONE;
        o.traversableHandle = p.gas;
        MInst& r = hRec_[i];
        r = {};
        r.part = a.part;
        r.flags = (a.hidden ? MI_HIDDEN : 0u) | (a.bends ? MI_BENDS : 0u) | (a.outer ? MI_OUTER : 0u) | (a.stage ? MI_STAGE : 0u) | a.how;
        std::memcpy(r.now, a.now.data(), sizeof(r.now));
        std::memcpy(r.last, a.last.data(), sizeof(r.last));
        r.key = a.key;
        r.keyLast = a.keyLast;
        std::memcpy(r.field, a.field.data(), sizeof(r.field));
        r.role = a.role;
        r.skew = a.skew;
        r.phase = a.phase;
        r.sense = a.sense;
        r.tag = a.tag;
        r.group = a.part;
        r.heat = a.heat;
        if (!a.hidden) instancedTriangles += p.tris;
    }
    const cudaStream_t s = cudaStream_t(stream_);
    CUDA_CHECK(cudaMemcpyAsync(dInst_, hInst_, n * sizeof(OptixInstance), cudaMemcpyHostToDevice, s));
    CUDA_CHECK(cudaMemcpyAsync(dRec_, hRec_, n * sizeof(MInst), cudaMemcpyHostToDevice, s));
    OptixBuildInput bi{};
    bi.type = OPTIX_BUILD_INPUT_TYPE_INSTANCES;
    bi.instanceArray.instances = CUdeviceptr(dInst_);
    bi.instanceArray.numInstances = unsigned(n);
    OptixAccelBuildOptions ao{};
    ao.buildFlags = OPTIX_BUILD_FLAG_PREFER_FAST_TRACE;
    ao.operation = OPTIX_BUILD_OPERATION_BUILD;
    OptixAccelBufferSizes sizes{};
    OPTIX_CHECK(optixAccelComputeMemoryUsage(context_, &ao, &bi, 1, &sizes));
    if (sizes.tempSizeInBytes > iasTempB_ || sizes.outputSizeInBytes > iasOutB_) {
        CUDA_CHECK(cudaDeviceSynchronize());
        cudaFree(iasTemp_);
        cudaFree(iasOut_);
        iasTempB_ = sizes.tempSizeInBytes * 3 / 2;
        iasOutB_ = sizes.outputSizeInBytes * 3 / 2;
        CUDA_CHECK(cudaMalloc(&iasTemp_, iasTempB_));
        CUDA_CHECK(cudaMalloc(&iasOut_, iasOutB_));
    }
    OptixTraversableHandle h = 0;
    OPTIX_CHECK(optixAccelBuild(context_, stream_, &ao, &bi, 1, CUdeviceptr(iasTemp_), iasTempB_, CUdeviceptr(iasOut_), iasOutB_, &h, nullptr, 0));
    params.handle = h;
    params.insts = dRec_;
}

void MotorRenderer::launch(CUdeviceptr rg, unsigned int w, unsigned int h, unsigned int d) {
    CUDA_CHECK(cudaMemcpyAsync(dParams_, &params, sizeof(MotorParams), cudaMemcpyHostToDevice, cudaStream_t(stream_)));
    OptixShaderBindingTable s = sbt_;
    s.raygenRecord = rg;
    OPTIX_CHECK(optixLaunch(pipeline_, stream_, CUdeviceptr(dParams_), sizeof(MotorParams), &s, w, h, d));
}

void MotorRenderer::bakeRoom(int passes) {
    const int keep = params.accumulated;
    const float gain = params.roomGain;
    params.roomGain = 1.0f;   // (the passes read what the one before wrote, in the lamps' own measure)
    const size_t half = size_t(6) * MT_ROOM_N * MT_ROOM_N;
    for (int k = 0; k < passes; ++k) {
        params.accumulated = k;
        launch(rgRoom_, MT_ROOM_N, MT_ROOM_N, 6);
        CUDA_CHECK(cudaStreamSynchronize(cudaStream_t(stream_)));
        CUDA_CHECK(cudaMemcpy(params.roomE, params.roomE + half, half * sizeof(float4), cudaMemcpyDeviceToDevice));
    }
    params.accumulated = keep;
    params.roomGain = gain;
}

void MotorRenderer::freePlanes() {
    for (auto& p : planes_) {
        if (p.surf) cudaDestroySurfaceObject(p.surf);
        if (p.tex) cudaDestroyTextureObject(p.tex);
        if (p.arr) cudaFreeArray(p.arr);
        p = {};
    }
}

bool MotorRenderer::enableDlss(bool on) {
    if (on == dlssOn_) return true;
    CUDA_CHECK(cudaStreamSynchronize(cudaStream_t(stream_)));
    dlssOn_ = false;
    params.dlss = 0;
    dlss_.release();
    freePlanes();
    if (!on) return true;
    const cudaChannelFormatDesc f4 = cudaCreateChannelDesc<float4>(), f2 = cudaCreateChannelDesc<float2>(), f1 = cudaCreateChannelDesc<float>();
    const cudaChannelFormatDesc fmt[kPlanes] = {f4, f4, f4, f4, f1, f1, f2, f1, f4};
    for (int k = 0; k < kPlanes; ++k) {
        Plane& p = planes_[k];
        if (cudaMallocArray(&p.arr, &fmt[k], size_t(width_), size_t(height_), cudaArraySurfaceLoadStore) != cudaSuccess) {
            cudaGetLastError();
            freePlanes();
            dlssError = "no memory for DLSS";
            return false;
        }
        cudaResourceDesc rd{};
        rd.resType = cudaResourceTypeArray;
        rd.res.array.array = p.arr;
        cudaTextureDesc td{};
        td.addressMode[0] = td.addressMode[1] = cudaAddressModeClamp;
        td.filterMode = cudaFilterModePoint;
        td.readMode = cudaReadModeElementType;
        CUDA_CHECK(cudaCreateTextureObject(&p.tex, &rd, &td, nullptr));
        CUDA_CHECK(cudaCreateSurfaceObject(&p.surf, &rd));
    }
    if (!dlss_.init(width_, height_, stream_)) {
        dlssError = dlss_.error;
        freePlanes();
        return false;
    }
    dlssError.clear();
    params.gColor = planes_[0].surf;
    params.gAlbedo = planes_[1].surf;
    params.gSpecular = planes_[2].surf;
    params.gNormal = planes_[3].surf;
    params.gRough = planes_[4].surf;
    params.gDepth = planes_[5].surf;
    params.gMotion = planes_[6].surf;
    params.gHitT = planes_[7].surf;
    params.dlss = 1;
    dlssOn_ = true;
    return true;
}

void MotorRenderer::render() {
    const cudaStream_t s = cudaStream_t(stream_);
    if (!params.dlss && !params.accum) {
        CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&params.accum), size_t(width_) * height_ * sizeof(float4)));
        owned_.push_back(params.accum);
    }
    const bool worded = words.on() && words.prepare(context_, s, params);
    if (worded) {
        CUDA_CHECK(cudaEventRecord(ev_[4], s));
        launch(rgWordLight_, unsigned(params.wordLightN), 1, 1);
        CUDA_CHECK(cudaEventRecord(ev_[5], s));
    }
    CUDA_CHECK(cudaEventRecord(ev_[0], s));
    launch(rgRender_, params.width, params.height, 1);
    CUDA_CHECK(cudaEventRecord(ev_[1], s));
    if (dlssOn_ && params.dlss) {
        OrmanDlssFrame& f = dlssFrame;
        f.color = planes_[0].tex;
        f.albedo = planes_[1].tex;
        f.specular = planes_[2].tex;
        f.normal = planes_[3].tex;
        f.rough = planes_[4].tex;
        f.depth = planes_[5].tex;
        f.motion = planes_[6].tex;
        f.hitT = planes_[7].tex;
        f.output = planes_[8].surf;
        // NGX does not run in our stream's order: the guides finished before it reads them, its picture before the copy
        CUDA_CHECK(cudaStreamSynchronize(s));
        const bool ok = dlss_.evaluate(f);
        CUDA_CHECK(cudaDeviceSynchronize());
        if (ok)
            CUDA_CHECK(cudaMemcpy2DFromArrayAsync(params.hdr, size_t(width_) * sizeof(float4), planes_[8].arr, 0, 0, size_t(width_) * sizeof(float4), size_t(height_),
                                                  cudaMemcpyDeviceToDevice, s));
        else dlssError = dlss_.error;
        f.reset = false;
    }
    if (params.nSegs > 0) launch(rgLines_, params.width, params.height, 1);
    CUDA_CHECK(cudaEventRecord(ev_[2], s));
    if (params.bloomStrength > 0.0f) {
        launchBloom(params.hdr, width_, height_, levels_, glare_, kLevels, s);
        params.bloom = glare_[0];
    } else {
        params.bloom = nullptr;
    }
    // the words, after the glare: a pale letter throws none
    int ww = 0, wh = 0;
    if (worded && wordsSeen) CUDA_CHECK(cudaEventRecord(ev_[6], s));
    const bool laid = worded && wordsSeen && words.lay(s, params, ww, wh);
    if (laid) {
        launch(rgWords_, unsigned(ww), unsigned(wh), 1);
        std::swap(params.hdr, params.wordHdr);
        CUDA_CHECK(cudaEventRecord(ev_[7], s));
    }
    launch(rgFinal_, params.width, params.height, 1);
    if (laid) std::swap(params.hdr, params.wordHdr);
    CUDA_CHECK(cudaEventRecord(ev_[3], s));
    CUDA_CHECK(cudaEventSynchronize(ev_[3]));
    if (worded) {
        float light = 0.0f, over = 0.0f;
        cudaEventElapsedTime(&light, ev_[4], ev_[5]);
        if (laid) cudaEventElapsedTime(&over, ev_[6], ev_[7]);
        wordMs = light + over;
    }
    cudaEventElapsedTime(&renderMs, ev_[0], ev_[1]);
    cudaEventElapsedTime(&dlssMs, ev_[1], ev_[2]);
    cudaEventElapsedTime(&displayMs, ev_[2], ev_[3]);
    CUDA_CHECK(cudaMemcpy(&badSamples, params.badCount, sizeof(unsigned int), cudaMemcpyDeviceToHost));
    CUDA_CHECK(cudaMemsetAsync(params.badCount, 0, sizeof(unsigned int), s));
}

void MotorRenderer::download(std::vector<unsigned char>& rgba) const {
    rgba.resize(size_t(width_) * height_ * 4);
    cudaMemcpy(rgba.data(), params.output, rgba.size(), cudaMemcpyDeviceToHost);
}

unsigned int MotorRenderer::pickAt(int x, int y) const {
    unsigned int v = 0xFFFFFFFFu;
    if (x < 0 || y < 0 || x >= width_ || y >= height_ || !params.pick) return v;
    cudaMemcpy(&v, params.pick + size_t(y) * width_ + x, sizeof(v), cudaMemcpyDeviceToHost);
    return v;
}

void MotorRenderer::setLines(const std::vector<MSeg>& l) {
    params.nSegs = int(std::min<size_t>(l.size(), kMaxSegs));
    params.segs = dSegs_;
    if (params.nSegs) CUDA_CHECK(cudaMemcpy(dSegs_, l.data(), size_t(params.nSegs) * sizeof(MSeg), cudaMemcpyHostToDevice));
}
float MotorRenderer::valueAt(int x, int y) const {
    float v = -1.0f;
    if (x >= 0 && y >= 0 && x < width_ && y < height_) cudaMemcpy(&v, params.value + size_t(y) * width_ + x, sizeof(v), cudaMemcpyDeviceToHost);
    return v;
}

cudaTextureObject_t MotorRenderer::loadRaster(const std::string& path, size_t offsetTexels, int w, int h, int layers) {
    std::ifstream in(path, std::ios::binary);
    if (!in) return 0;
    const size_t n = size_t(w) * h * std::max(layers, 1);
    std::vector<unsigned short> three(n * 3), four(n * 4, 0);
    in.seekg(std::streamoff(offsetTexels * 6));
    in.read(reinterpret_cast<char*>(three.data()), std::streamsize(three.size() * 2));
    if (!in) {
        std::fprintf(stderr, "motor: short file: %s\n", path.c_str());
        return 0;
    }
    for (size_t i = 0; i < n; ++i)
        for (int k = 0; k < 3; ++k) four[i * 4 + size_t(k)] = three[i * 3 + size_t(k)];
    const cudaChannelFormatDesc f = cudaCreateChannelDesc(16, 16, 16, 16, cudaChannelFormatKindFloat);
    cudaArray_t arr = nullptr;
    const cudaExtent ext = make_cudaExtent(size_t(w), size_t(h), size_t(layers));   // (depth 0: a plain 2D one)
    CUDA_CHECK(cudaMalloc3DArray(&arr, &f, ext));
    cudaMemcpy3DParms c{};
    c.srcPtr = make_cudaPitchedPtr(four.data(), size_t(w) * 8, size_t(w), size_t(h));
    c.dstArray = arr;
    c.extent = make_cudaExtent(size_t(w), size_t(h), size_t(std::max(layers, 1)));
    c.kind = cudaMemcpyHostToDevice;
    CUDA_CHECK(cudaMemcpy3D(&c));
    cudaResourceDesc rd{};
    rd.resType = cudaResourceTypeArray;
    rd.res.array.array = arr;
    cudaTextureDesc td{};
    td.addressMode[0] = td.addressMode[1] = td.addressMode[2] = cudaAddressModeClamp;
    td.filterMode = cudaFilterModeLinear;
    td.readMode = cudaReadModeElementType;
    cudaTextureObject_t t = 0;
    CUDA_CHECK(cudaCreateTextureObject(&t, &rd, &td, nullptr));
    arrays_.push_back(arr);
    textures_.push_back(t);
    return t;
}

void MotorRenderer::setHeat(const std::vector<MHeat>& bodies) {
    params.nHeat = 0;
    params.heatTex = 0;
    if (bodies.empty()) return;
    const cudaChannelFormatDesc f = cudaCreateChannelDesc<float>();
    CUDA_CHECK(cudaMalloc3DArray(&heatArr_, &f, make_cudaExtent(kHeatW, kHeatH, bodies.size()), cudaArrayLayered));
    arrays_.push_back(heatArr_);
    cudaResourceDesc rd{};
    rd.resType = cudaResourceTypeArray;
    rd.res.array.array = heatArr_;
    cudaTextureDesc td{};
    td.addressMode[0] = td.addressMode[1] = td.addressMode[2] = cudaAddressModeClamp;
    td.filterMode = cudaFilterModeLinear;
    td.readMode = cudaReadModeElementType;
    cudaTextureObject_t t = 0;
    CUDA_CHECK(cudaCreateTextureObject(&t, &rd, &td, nullptr));
    textures_.push_back(t);
    params.heat = toDevice(bodies, owned_);
    params.nHeat = int(bodies.size());
    params.heatTex = t;
}
void MotorRenderer::setBend(const std::vector<float2>& v, int rows, int modes) {
    params.nBend = 0;
    params.bendTex = 0;
    if (modes <= 0 || rows < 2 || v.size() < size_t(64) * rows * modes) return;
    const cudaChannelFormatDesc f = cudaCreateChannelDesc<float2>();
    const cudaExtent ext = make_cudaExtent(64, size_t(rows), size_t(modes));
    cudaArray_t arr = nullptr;
    CUDA_CHECK(cudaMalloc3DArray(&arr, &f, ext, cudaArrayLayered));
    arrays_.push_back(arr);
    cudaMemcpy3DParms m{};
    m.srcPtr = make_cudaPitchedPtr(const_cast<float2*>(v.data()), 64 * sizeof(float2), 64, size_t(rows));
    m.dstArray = arr;
    m.extent = ext;
    m.kind = cudaMemcpyHostToDevice;
    CUDA_CHECK(cudaMemcpy3D(&m));
    cudaResourceDesc rd{};
    rd.resType = cudaResourceTypeArray;
    rd.res.array.array = arr;
    cudaTextureDesc td{};
    td.addressMode[0] = td.addressMode[1] = td.addressMode[2] = cudaAddressModeClamp;
    td.filterMode = cudaFilterModeLinear;
    td.readMode = cudaReadModeElementType;
    cudaTextureObject_t t = 0;
    CUDA_CHECK(cudaCreateTextureObject(&t, &rd, &td, nullptr));
    textures_.push_back(t);
    params.bendTex = t;
    params.nBend = modes;
}
void MotorRenderer::updateHeat(const std::vector<float>& c) {
    if (!heatArr_ || c.size() < size_t(kHeatW) * kHeatH * size_t(params.nHeat)) return;
    cudaMemcpy3DParms m{};
    m.srcPtr = make_cudaPitchedPtr(const_cast<float*>(c.data()), kHeatW * sizeof(float), kHeatW, kHeatH);
    m.dstArray = heatArr_;
    m.extent = make_cudaExtent(kHeatW, kHeatH, size_t(params.nHeat));
    m.kind = cudaMemcpyHostToDevice;
    CUDA_CHECK(cudaMemcpy3D(&m));
}

float3 MotorRenderer::probeDirection(int i) {
    const float z = 1.0f - (2.0f * i + 1.0f) / MT_PROBE, r = std::sqrt(std::max(0.0f, 1.0f - z * z)), phi = 2.399963f * i;
    return make_float3(r * std::cos(phi), z, r * std::sin(phi));
}
void MotorRenderer::probe(std::vector<float>& d) {
    d.assign(MT_PROBE, 5000.0f);
    if (!params.handle) return;
    launch(rgProbe_, MT_PROBE, 1, 1);
    CUDA_CHECK(cudaStreamSynchronize(cudaStream_t(stream_)));
    CUDA_CHECK(cudaMemcpy(d.data(), params.probe, MT_PROBE * sizeof(float), cudaMemcpyDeviceToHost));
}

void MotorRenderer::release() {
    if (!context_) return;
    cudaDeviceSynchronize();
    dlss_.release();
    freePlanes();
    dlssOn_ = false;
    words.release();
    for (auto& p : parts_)
        if (p.hostPos) cudaFreeHost(p.hostPos);
    for (void* p : owned_) cudaFree(p);
    owned_.clear();
    parts_.clear();
    cudaFree(dInst_);
    cudaFree(dRec_);
    if (hInst_) cudaFreeHost(hInst_);
    if (hRec_) cudaFreeHost(hRec_);
    cudaFree(iasTemp_);
    cudaFree(iasOut_);
    for (int k = 0; k < kLevels; ++k) {
        cudaFree(levels_[k]);
        cudaFree(glare_[k]);
    }
    cudaFree(params.hdr);
    cudaFree(params.output);
    cudaFree(params.pick);
    cudaFree(params.value);
    cudaFree(params.depth);
    cudaFree(dSegs_);
    for (auto t : textures_) cudaDestroyTextureObject(t);
    for (auto a : arrays_) cudaFreeArray(a);
    cudaFree(params.badCount);
    cudaFree(params.probe);
    cudaFree(params.roomE);
    cudaFree(dParams_);
    for (CUdeviceptr p : {rgRender_, rgRoom_, rgFinal_, rgProbe_, rgLines_, rgWordLight_, rgWords_, miss_, hit_}) cudaFree(reinterpret_cast<void*>(p));
    if (pipeline_) optixPipelineDestroy(pipeline_);
    for (auto g : groups_) optixProgramGroupDestroy(g);
    if (module_) optixModuleDestroy(module_);
    optixDeviceContextDestroy(context_);
    for (auto& e : ev_) cudaEventDestroy(e);
    cudaStreamDestroy(cudaStream_t(stream_));
    *this = MotorRenderer();
}
