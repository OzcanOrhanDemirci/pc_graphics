// Scene 14 "Motor": a film's words on the host: the file tools/motor/words.py writes, what a frame makes of every object in it, and
// their way to the card: as geometry for what mirrors them, and thrown onto the picture triangle by triangle for the eye.
#pragma once
#include "scenes/motor/motor_parts.h"
#include "scenes/motor/motor_shared.h"

#include <cuda_runtime.h>
#include <optix_types.h>

#include <string>
#include <vector>

// a triangle of a word on the picture
struct WordTri {
    float2 p[3];              // pixels
    float q[3], s[3], d[3];   // one over its depth; its place in the drawing and its density, times that
    float lo, hi;             // the places in the drawing it spans
};
struct WordTile {             // the part of the picture, at most 16 x 16 pixels, that one thread adds a triangle to
    int tri;
    short x, y, w, h;
};
struct WordEye {
    float3 eye, U, V, W;
    float width, height;
};
// one word's coverage, added up and laid over its page (motor_words.cu); rect: x, y, w, h
void launchWord(const WordTri* tris, const WordTile* tiles, int n, int* cover, int4 rect, const MWord& w, const MPage& P, const float4* grid, const WordEye& E, float4* layer, cudaStream_t stream);

// an object as the file has it
struct MotorWordInfo {
    std::string id, in;                // in: "world", "bench" (it sinks with it) or "motor" (its own space, as its parts are modelled)
    Mat34 place = identity34();
    float3 color{0.888f, 0.863f, 0.815f};   // as it is to be seen at full light: linear light on the screen
    float light = 0.3f, lit = 1.0f, soft = 0.02f;
    int sides = 1;
    std::vector<float2> pos[2];        // one shape or two of the same triangles
    std::vector<float> s, shade;       // shade: empty, or the inlay's density at each corner
    std::vector<uint3> idx;
    float2 lo{0, 0}, hi{0, 0};         // over both
};
// .. and as a frame wants it
struct MotorWordNow {
    float show = 0.0f, reveal = 1.0f, key = 0.0f, light = 0.3f;
    float3 color{0, 0, 0};             // on the screen, at full light
    Mat34 place = identity34();        // in the world
};
bool readWords(const std::string& path, std::vector<MotorWordInfo>& out, std::string& error);
// the radiance the screen shows as `seen` (linear light) at this exposure: the display's curve, backwards
float3 radianceShown(float3 seen, float exposure, float contrast, float saturation);

class MotorWords {
public:
    std::vector<MotorWordInfo> all;
    std::vector<MotorWordNow> now;     // one for each of them
    float pitch = 5.0f;                // the light's grid (mm)
    float exposure = 1.0f;             // the scene's own, at which the colours are meant
    std::vector<MLight> lamps;         // the scene's, as they are when nobody turns them down
    float share = 0.7f;                // .. and the share of full light they make then
    size_t triangles = 0;

    bool read(const std::string& path, std::string& error);
    bool on() const { return !all.empty(); }
    // what is shown now to the card, as geometry and as pages whose light is to be computed; false: nothing is
    bool prepare(OptixDeviceContext context, cudaStream_t s, MotorParams& p);
    // the pages' layers as the eye sees them, and the part of the picture they take (params.word*); false: none of it is in sight
    bool lay(cudaStream_t s, MotorParams& p, int& w, int& h);
    void release();

private:
    struct Gpu {
        uint3* idx = nullptr;
        float *s = nullptr, *shade = nullptr;
        float3* pos = nullptr;
        void *out = nullptr, *temp = nullptr;
        size_t outBytes = 0, tempBytes = 0;
        OptixTraversableHandle gas = 0;
        float key = -1.0f;
        std::vector<float2> at;        // the shape at that key
    };
    template <class T> struct Buffer {
        T* p = nullptr;
        size_t n = 0;
        void hold(size_t need, cudaStream_t s);
        void fill(const std::vector<T>& v, cudaStream_t s);
        void free();
    };
    void shape(OptixDeviceContext context, cudaStream_t s, size_t i, float key);
    struct Tones {
        float3 color, exposed, tone[MT_WORD_TONES];   // (exposed: exposure, contrast, saturation)
    };
    const Tones& tones(float3 color, const MotorParams& p);
    std::vector<Tones> known_;
    float daylight(float3 at, float3 n, int sides) const;
    std::vector<Gpu> gpu_;
    std::vector<int> shown_;           // the objects there are, in the file's order (the later ones lie over the earlier)
    std::vector<MWord> words_;
    std::vector<MPage> pages_;
    std::vector<WordTri> tris_;
    std::vector<WordTile> tiles_;
    Buffer<MWord> dWords_;
    Buffer<MPage> dPages_;
    Buffer<OptixInstance> dInst_;
    Buffer<WordTri> dTris_;
    Buffer<WordTile> dTiles_;
    Buffer<int> cover_;
    Buffer<float4> light_, layer_, hdr_;
    Buffer<float3> taps_;
    Buffer<char> iasTemp_, iasOut_;
};
