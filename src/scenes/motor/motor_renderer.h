// Scene 14 "Motor": the OptiX side. One GAS a part (its triangles compacted; a winding's twist as motion keys, so
// that the wheel's place in it is only the rays' time and nothing is rebuilt), one IAS over all the copies, built
// again every frame because the wheel moves them. A frame: the render launch (guides and light paths), DLSS Ray
// Reconstruction, the glare pyramid, the display launch. The capture path adds passes up instead of DLSS.
#pragma once
#include "scenes/motor/motor_parts.h"
#include "scenes/motor/motor_shared.h"
#include "scenes/orman/orman_dlss.h"

#include <cuda_runtime.h>
#include <optix.h>

#include <string>
#include <vector>

struct MotorInstance {        // one copy on its way to the picture
    int part = 0;
    Mat34 now, last;
    float key = 0.0f, keyLast = 0.0f;
    int tag = 0;
    bool hidden = false;
    bool stage = false;       // the bench: it shades the studio's own light too
};

class MotorRenderer {
public:
    MotorParams params{};
    std::string deviceName;
    size_t gasBytes = 0, geomBytes = 0;
    unsigned long long triangles = 0, instancedTriangles = 0;
    float renderMs = 0.0f, dlssMs = 0.0f, displayMs = 0.0f, iasMs = 0.0f;
    unsigned int badSamples = 0;
    std::string dlssError;
    OrmanDlssFrame dlssFrame{};

    bool init(int width, int height, const std::string& root, std::string& err);
    bool compile(std::string& log);
    // a part's surface to the card; its number. keyTime: when in the rays' time its keys run (0..1 of the twist)
    int addPart(const MotorMeshCPU& m, float keyBegin, float keyEnd);
    void setMaterials(const std::vector<MMaterial>& m);
    void setLights(const std::vector<MLight>& l);
    void bakeRoom(int passes);                    // after the bench's instances are placed
    void place(const std::vector<MotorInstance>& all);   // the IAS and the copies' records
    bool enableDlss(bool on);
    bool dlssOn() const { return dlssOn_; }
    void render();
    int keysOf(int part) const { return parts_[size_t(part)].rec.keys; }
    void download(std::vector<unsigned char>& rgba) const;
    unsigned int pickAt(int x, int y) const;
    void probe(std::vector<float>& d);            // how near the parts are to the eye, all round it
    static float3 probeDirection(int i);
    void release();
    int width() const { return width_; }
    int height() const { return height_; }

private:
    struct PartGpu {
        MPart rec{};
        OptixTraversableHandle gas = 0;
        unsigned int tris = 0;
    };
    std::string root_;
    int width_ = 0, height_ = 0;
    CUstream stream_ = nullptr;
    OptixDeviceContext context_ = nullptr;
    OptixModule module_ = nullptr;
    OptixPipeline pipeline_ = nullptr;
    std::vector<OptixProgramGroup> groups_;
    CUdeviceptr rgRender_ = 0, rgRoom_ = 0, rgFinal_ = 0, rgProbe_ = 0, miss_ = 0, hit_ = 0;
    OptixShaderBindingTable sbt_{};
    MotorParams* dParams_ = nullptr;
    cudaEvent_t ev_[4] = {};
    std::vector<void*> owned_;
    std::vector<PartGpu> parts_;
    MPart* dParts_ = nullptr;
    size_t dPartsN_ = 0;
    MMaterial* dMaterials_ = nullptr;
    // the instances' buffers, grown when needed
    size_t instCap_ = 0;
    OptixInstance* dInst_ = nullptr;
    MInst* dRec_ = nullptr;
    OptixInstance* hInst_ = nullptr;   // pinned
    MInst* hRec_ = nullptr;
    void *iasTemp_ = nullptr, *iasOut_ = nullptr;
    size_t iasTempB_ = 0, iasOutB_ = 0;
    static const int kLevels = 6;
    float4* levels_[kLevels] = {};
    float4* glare_[kLevels] = {};
    struct Plane {
        cudaArray_t arr = nullptr;
        cudaSurfaceObject_t surf = 0;
        cudaTextureObject_t tex = 0;
    };
    static const int kPlanes = 9;
    Plane planes_[kPlanes];
    OrmanDlss dlss_;
    bool dlssOn_ = false;

    void launch(CUdeviceptr rg, unsigned int w, unsigned int h, unsigned int d);
    void freePlanes();
};
