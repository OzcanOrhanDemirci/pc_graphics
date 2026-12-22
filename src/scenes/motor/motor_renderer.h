// Scene 14 "Motor": the OptiX side. One GAS a part, its triangles compacted; a wire that untwists keeps a loose one
// that is refitted between its two nearest keys while the twist moves (as motion keys, with the twist as the rays'
// time, every ray paid for it: 178 ms a frame close to the winding against 20). One IAS over all the copies, built
// again every frame because the wheel moves them. A frame: the render launch (guides and light paths), DLSS Ray
// Reconstruction, the glare pyramid, the display launch. The capture path adds passes up instead of DLSS.
#pragma once
#include "scenes/motor/motor_parts.h"
#include "scenes/motor/motor_shared.h"
#include "scenes/motor/motor_words.h"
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
    Mat34 field = identity34();
    int role = 0, phase = 0;
    float skew = 0.0f, sense = 0.0f;
    int heat = -1;            // its body in the heat network
    bool bends = false, outer = false;   // it trembles with the stator; on the housing's side
    bool stage = false;       // the bench: it shades the studio's own light too
    bool whole = false;       // the section leaves it as it is
    unsigned int how = 0;     // MI_LEGS, MI_TIPS, MI_BARREL
};

class MotorRenderer {
public:
    MotorParams params{};
    std::string deviceName;
    size_t gasBytes = 0, geomBytes = 0;
    unsigned long long triangles = 0, instancedTriangles = 0;
    float renderMs = 0.0f, dlssMs = 0.0f, displayMs = 0.0f, iasMs = 0.0f;
    // a film's words: their file is read before compile(), which then takes them into the program (without them it is as it always was).
    // wordsSeen false: only in what mirrors them (frames nobody keeps)
    MotorWords words;
    bool wordsSeen = true;
    float wordMs = 0.0f;      // their light and their laying over the picture
    unsigned int badSamples = 0;
    std::string dlssError;
    OrmanDlssFrame dlssFrame{};

    bool init(int width, int height, const std::string& root, std::string& err);
    bool compile(std::string& log);
    // a part's surface to the card; its number
    int addPart(const MotorMeshCPU& m);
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
    float valueAt(int x, int y) const;            // the quantity shown at a pixel (< 0: none)
    // a raster of half floats (three a texel) to a texture; 0: the file is missing
    cudaTextureObject_t loadRaster(const std::string& path, size_t offsetTexels, int w, int h, int layers);
    void setLines(const std::vector<MSeg>& l);
    // the temperatures: a layer of kHeatW x kHeatH texels a body, refreshed as the motor warms
    static const int kHeatW = 32, kHeatH = 96;
    void setHeat(const std::vector<MHeat>& bodies);
    void updateHeat(const std::vector<float>& celsius);
    // the trembling's shapes: a layer of 64 (over one cell, both sides included) x rows (over the radius) pairs a shape
    void setBend(const std::vector<float2>& shapes, int rows, int modes);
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
        // a wire between two of its keys: its vertices laid out again and its GAS refitted when the twist moves
        std::vector<float3> keyPos;
        float3 *hostPos = nullptr, *livePos = nullptr;   // pinned, and on the card
        void *out = nullptr, *temp = nullptr;
        size_t outBytes = 0, tempBytes = 0;
        float keyBuilt = -1.0f;
    };
    void refit(PartGpu& p, float key);
    std::string root_;
    int width_ = 0, height_ = 0;
    CUstream stream_ = nullptr;
    OptixDeviceContext context_ = nullptr;
    OptixModule module_ = nullptr;
    OptixPipeline pipeline_ = nullptr;
    std::vector<OptixProgramGroup> groups_;
    CUdeviceptr rgRender_ = 0, rgRoom_ = 0, rgFinal_ = 0, rgProbe_ = 0, rgLines_ = 0, rgWordLight_ = 0, rgWords_ = 0, miss_ = 0, hit_ = 0;
    OptixShaderBindingTable sbt_{};
    MotorParams* dParams_ = nullptr;
    cudaEvent_t ev_[8] = {};
    std::vector<void*> owned_;
    std::vector<cudaArray_t> arrays_;
    std::vector<cudaTextureObject_t> textures_;
    std::vector<PartGpu> parts_;
    MPart* dParts_ = nullptr;
    size_t dPartsN_ = 0;
    MMaterial* dMaterials_ = nullptr;
    MSeg* dSegs_ = nullptr;
    static const int kMaxSegs = 1024;
    cudaArray_t heatArr_ = nullptr;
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
