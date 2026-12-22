#include "scenes/motor/motor_words.h"

#include <optix.h>
#include <optix_stubs.h>

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>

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

// ------------------------------------------------------------------------------------------------ the file
bool readWords(const std::string& path, std::vector<MotorWordInfo>& out, std::string& error) {
    out.clear();
    std::ifstream in(path, std::ios::binary);
    char magic[4] = {};
    unsigned int h[2] = {};            // version, the JSON's length
    in.read(magic, 4);
    in.read(reinterpret_cast<char*>(h), sizeof(h));
    if (!in || std::memcmp(magic, "MWRD", 4) != 0 || h[0] != 1) {
        error = "not a words file (tools/motor/words.py): " + path;
        return false;
    }
    std::string text(h[1], '\0');
    in.read(text.data(), std::streamsize(text.size()));
    const std::streamoff blob = in.tellg();
    Json j;
    if (!in || !Json::parse(text, j, &error)) return false;
    for (const Json& o : j["objects"].items) {
        MotorWordInfo w;
        w.id = o["id"].text();
        w.in = o["in"].text("world");
        for (size_t k = 0; k < 12 && o["place"].size() == 12; ++k) w.place[k] = float(o["place"][k].number());
        if (o["color"].size() == 3) w.color = make_float3(float(o["color"][size_t(0)].number()), float(o["color"][size_t(1)].number()), float(o["color"][size_t(2)].number()));
        w.light = float(o["light"].number(w.light));
        w.lit = float(o["lit"].number(w.lit));
        w.soft = float(o["soft"].number(w.soft));
        w.sides = int(o["sides"].number(1.0));
        const size_t nv = size_t(o["verts"].number()), nt = size_t(o["tris"].number());
        const int keys = std::clamp(int(o["keys"].number(1.0)), 1, 2);
        in.seekg(blob + std::streamoff(o["at"].number()));
        for (int k = 0; k < keys; ++k) {
            w.pos[k].resize(nv);
            in.read(reinterpret_cast<char*>(w.pos[k].data()), std::streamsize(nv * 8));
        }
        w.s.resize(nv);
        in.read(reinterpret_cast<char*>(w.s.data()), std::streamsize(nv * 4));
        if (o["shaded"].number(0.0) > 0.0) {
            w.shade.resize(nv);
            in.read(reinterpret_cast<char*>(w.shade.data()), std::streamsize(nv * 4));
        }
        w.idx.resize(nt);
        in.read(reinterpret_cast<char*>(w.idx.data()), std::streamsize(nt * 12));
        if (!in || std::any_of(w.idx.begin(), w.idx.end(), [&](const uint3& t) { return t.x >= nv || t.y >= nv || t.z >= nv; })) {
            error = "short or broken words file: " + path + " (" + w.id + ")";
            return false;
        }
        w.lo = make_float2(1e30f, 1e30f);
        w.hi = make_float2(-1e30f, -1e30f);
        for (int k = 0; k < keys; ++k)
            for (const float2& q : w.pos[k]) {
                w.lo = make_float2(std::min(w.lo.x, q.x), std::min(w.lo.y, q.y));
                w.hi = make_float2(std::max(w.hi.x, q.x), std::max(w.hi.y, q.y));
            }
        out.push_back(std::move(w));
    }
    if (out.empty()) error = "no objects in " + path;
    return !out.empty();
}

float3 radianceShown(float3 seen, float exposure, float contrast, float saturation) {
    const float want[3] = {std::clamp(seen.x, 2e-5f, 0.96f), std::clamp(seen.y, 2e-5f, 0.96f), std::clamp(seen.z, 2e-5f, 0.96f)};
    double x[3];                       // the logarithms of what the curve is given
    for (int k = 0; k < 3; ++k) x[k] = std::log(double(want[k]));
    float got[3];
    const auto off = [&](const double* a, double* r) {
        const float3 d = developed(make_float3(float(std::exp(a[0])), float(std::exp(a[1])), float(std::exp(a[2]))), contrast, saturation);
        const float v[3] = {d.x, d.y, d.z};
        double sum = 0.0;
        for (int k = 0; k < 3; ++k) got[k] = v[k], r[k] = std::cbrt(double(std::max(v[k], 0.0f))) - std::cbrt(double(want[k])), sum += r[k] * r[k];
        return sum;
    };
    double r[3], best = off(x, r), damp = 1e-3;
    for (int turn = 0; turn < 20; ++turn) {   // a colour the curve has clipped to nothing gives no slope to go by: it is lifted first
        bool low = false;
        off(x, r);
        for (int k = 0; k < 3; ++k)
            if (got[k] < 0.3f * want[k] - 1e-5f && x[k] < 3.0) x[k] += std::log(std::min(1.5 * std::sqrt((want[k] + 1e-4) / (got[k] + 1e-4)), 8.0)), low = true;
        best = off(x, r);
        if (!low) break;
    }
    for (int turn = 0; turn < 60 && best > 1e-13; ++turn) {
        double J[3][3], A[3][4];       // a damped Newton step (Levenberg and Marquardt)
        for (int k = 0; k < 3; ++k) {
            double y[3] = {x[0], x[1], x[2]}, q[3];
            y[k] += 1e-2;
            off(y, q);
            for (int i = 0; i < 3; ++i) J[i][k] = (q[i] - r[i]) / 1e-2;
        }
        for (int i = 0; i < 3; ++i) {
            A[i][3] = 0.0;
            for (int k = 0; k < 3; ++k) {
                A[i][k] = i == k ? damp : 0.0;
                for (int m = 0; m < 3; ++m) A[i][k] += J[m][i] * J[m][k];
                A[i][3] -= J[k][i] * r[k];
            }
        }
        for (int i = 0; i < 3; ++i)
            for (int m = 0; m < 3; ++m) {
                if (m == i) continue;
                const double f = A[m][i] / A[i][i];
                for (int k = i; k < 4; ++k) A[m][k] -= f * A[i][k];
            }
        double y[3], q[3];
        for (int k = 0; k < 3; ++k) y[k] = std::clamp(x[k] + std::clamp(A[k][3] / A[k][k], -1.5, 1.5), -14.0, 4.0);
        const double e = off(y, q);
        if (e < best) {
            best = e;
            for (int k = 0; k < 3; ++k) x[k] = y[k], r[k] = q[k];
            damp = std::max(damp * 0.2, 1e-9);
        } else damp *= 8.0;
    }
    return make_float3(float(std::exp(x[0])), float(std::exp(x[1])), float(std::exp(x[2]))) * (1.0f / exposure);
}

// a colour in more and more light, each step the radiance that the screen shows as so much of it
const MotorWords::Tones& MotorWords::tones(float3 color, const MotorParams& p) {
    const float3 by = make_float3(exposure, p.contrast, p.saturation);
    for (const Tones& t : known_)
        if (std::memcmp(&t.color, &color, sizeof(color)) == 0 && std::memcmp(&t.exposed, &by, sizeof(by)) == 0) return t;
    if (known_.size() > 256) known_.clear();   // (a film that changes a colour in every frame)
    Tones t;
    t.color = color;
    t.exposed = by;
    t.tone[0] = make_float3(0, 0, 0);
    for (int i = 1; i < MT_WORD_TONES; ++i) t.tone[i] = radianceShown(color * (MT_WORD_MOST * float(i) / float(MT_WORD_TONES - 1)), exposure, p.contrast, p.saturation);
    known_.push_back(t);
    return known_.back();
}

// the light the scene's lamps, all of them on and nothing in their way, throw on a small plane: on its front, or on the brighter of two
float MotorWords::daylight(float3 at, float3 n, int sides) const {
    float side[2] = {0.0f, 0.0f};
    const int G = 12;
    const auto rim = [](float x, float soft) { return soft > 0.0f ? smoothstepf(0.0f, soft, 1.0f - std::fabs(x)) : 1.0f; };
    for (const MLight& l : lamps) {
        const float3 out = normalize(cross(l.u, l.v));
        const float each = luminance709(l.le) * 4.0f * length(cross(l.u, l.v)) / float(G * G);
        for (int k = 0; k < G * G; ++k) {
            const float a = (float(k % G) + 0.5f) / G * 2.0f - 1.0f, b = (float(k / G) + 0.5f) / G * 2.0f - 1.0f;
            const float3 q = l.c + l.u * a + l.v * b - at;
            const float r2 = dot(q, q), cs = dot(q, n), cl = -dot(q, out);
            if (cl > 0.0f) side[cs > 0.0f ? 0 : 1] += each * rim(a, l.soft) * rim(b, l.soft) * std::fabs(cs) * cl / (r2 * r2);
        }
    }
    return sides > 1 ? std::max(side[0], side[1]) : side[0];
}

// ------------------------------------------------------------------------------------------------ to the card
template <class T> void MotorWords::Buffer<T>::hold(size_t need, cudaStream_t s) {
    if (need <= n) return;
    CUDA_CHECK(cudaStreamSynchronize(s));
    cudaFree(p);
    n = need + need / 4 + 16;
    CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&p), n * sizeof(T)));
}
template <class T> void MotorWords::Buffer<T>::fill(const std::vector<T>& v, cudaStream_t s) {
    hold(v.size(), s);
    if (!v.empty()) CUDA_CHECK(cudaMemcpyAsync(p, v.data(), v.size() * sizeof(T), cudaMemcpyHostToDevice, s));
}
template <class T> void MotorWords::Buffer<T>::free() {
    cudaFree(p);
    p = nullptr;
    n = 0;
}

bool MotorWords::read(const std::string& path, std::string& error) {
    if (!readWords(path, all, error)) return false;
    now.assign(all.size(), MotorWordNow());
    triangles = 0;
    for (const auto& w : all) triangles += w.idx.size();
    return true;
}

// an object's shape between its two keys, and the structure rays find it by
void MotorWords::shape(OptixDeviceContext context, cudaStream_t s, size_t i, float key) {
    const MotorWordInfo& w = all[i];
    Gpu& g = gpu_[i];
    if (w.pos[1].empty()) key = 0.0f;
    if (g.key == key) return;
    const size_t n = w.s.size();
    if (!g.idx) {
        CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&g.idx), w.idx.size() * sizeof(uint3)));
        CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&g.s), n * sizeof(float)));
        CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&g.pos), n * sizeof(float3)));
        CUDA_CHECK(cudaMemcpyAsync(g.idx, w.idx.data(), w.idx.size() * sizeof(uint3), cudaMemcpyHostToDevice, s));
        CUDA_CHECK(cudaMemcpyAsync(g.s, w.s.data(), n * sizeof(float), cudaMemcpyHostToDevice, s));
        if (!w.shade.empty()) {
            CUDA_CHECK(cudaMalloc(reinterpret_cast<void**>(&g.shade), n * sizeof(float)));
            CUDA_CHECK(cudaMemcpyAsync(g.shade, w.shade.data(), n * sizeof(float), cudaMemcpyHostToDevice, s));
        }
    }
    g.at = w.pos[0];
    if (key != 0.0f)
        for (size_t k = 0; k < n; ++k) g.at[k] = g.at[k] + (w.pos[1][k] - w.pos[0][k]) * key;
    std::vector<float3> flat(n);
    for (size_t k = 0; k < n; ++k) flat[k] = make_float3(g.at[k].x, g.at[k].y, 0.0f);
    CUDA_CHECK(cudaMemcpyAsync(g.pos, flat.data(), n * sizeof(float3), cudaMemcpyHostToDevice, s));
    const CUdeviceptr vb = CUdeviceptr(g.pos);
    const unsigned int flags = OPTIX_GEOMETRY_FLAG_DISABLE_ANYHIT;
    OptixBuildInput bi{};
    bi.type = OPTIX_BUILD_INPUT_TYPE_TRIANGLES;
    bi.triangleArray.vertexFormat = OPTIX_VERTEX_FORMAT_FLOAT3;
    bi.triangleArray.vertexStrideInBytes = sizeof(float3);
    bi.triangleArray.numVertices = unsigned(n);
    bi.triangleArray.vertexBuffers = &vb;
    bi.triangleArray.indexFormat = OPTIX_INDICES_FORMAT_UNSIGNED_INT3;
    bi.triangleArray.indexStrideInBytes = sizeof(uint3);
    bi.triangleArray.numIndexTriplets = unsigned(w.idx.size());
    bi.triangleArray.indexBuffer = CUdeviceptr(g.idx);
    bi.triangleArray.flags = &flags;
    bi.triangleArray.numSbtRecords = 1;
    OptixAccelBuildOptions ao{};
    ao.buildFlags = OPTIX_BUILD_FLAG_PREFER_FAST_TRACE;
    ao.operation = OPTIX_BUILD_OPERATION_BUILD;
    if (!g.out) {
        OptixAccelBufferSizes sizes{};
        OPTIX_CHECK(optixAccelComputeMemoryUsage(context, &ao, &bi, 1, &sizes));
        g.outBytes = sizes.outputSizeInBytes;
        g.tempBytes = sizes.tempSizeInBytes;
        CUDA_CHECK(cudaMalloc(&g.out, g.outBytes));
        CUDA_CHECK(cudaMalloc(&g.temp, g.tempBytes));
    }
    OPTIX_CHECK(optixAccelBuild(context, s, &ao, &bi, 1, CUdeviceptr(g.temp), g.tempBytes, CUdeviceptr(g.out), g.outBytes, &g.gas, nullptr, 0));
    g.key = key;
}

bool MotorWords::prepare(OptixDeviceContext context, cudaStream_t s, MotorParams& p) {
    p.words = 0;
    p.nPages = p.wordsStand = 0;
    shown_.clear();
    for (size_t i = 0; i < all.size(); ++i)
        if (now[i].show > 1e-4f && now[i].reveal > 0.0f && !all[i].idx.empty()) shown_.push_back(int(i));
    if (shown_.empty()) return false;
    gpu_.resize(all.size());
    words_.clear();
    pages_.clear();
    std::vector<float2> hi;            // the pages' far corners
    std::vector<OptixInstance> inst;
    for (const int i : shown_) {
        const MotorWordInfo& a = all[size_t(i)];
        const MotorWordNow& f = now[size_t(i)];
        shape(context, s, size_t(i), std::clamp(f.key, 0.0f, 1.0f));
        // words that lie in one plane share its light. (A trembling wall moves in the picture and not in the hall: what is fixed to
        // the motor may be passed by it a little)
        const float slack = a.in == "motor" ? 1.0f : 0.02f;
        const Mat34& m = f.place;
        size_t k = 0;
        float2 lo2{0, 0}, hi2{0, 0};
        const auto within = [&](const MPage& P) {
            float most = 0.0f;
            lo2 = make_float2(1e30f, 1e30f);
            hi2 = make_float2(-1e30f, -1e30f);
            for (int c = 0; c < 4; ++c) {
                const float x = c & 1 ? a.hi.x : a.lo.x, y = c & 2 ? a.hi.y : a.lo.y;
                const float3 q = make_float3(m[0] * x + m[1] * y + m[3] - P.to[3], m[4] * x + m[5] * y + m[7] - P.to[7], m[8] * x + m[9] * y + m[11] - P.to[11]);
                const float u = P.to[0] * q.x + P.to[4] * q.y + P.to[8] * q.z, v = P.to[1] * q.x + P.to[5] * q.y + P.to[9] * q.z;
                lo2 = make_float2(std::min(lo2.x, u), std::min(lo2.y, v));
                hi2 = make_float2(std::max(hi2.x, u), std::max(hi2.y, v));
                most = std::max(most, std::fabs(P.to[2] * q.x + P.to[6] * q.y + P.to[10] * q.z));
            }
            return most < 1.0f && P.to[2] * m[2] + P.to[6] * m[6] + P.to[10] * m[10] > 0.9f && P.sides == a.sides && P.slack == slack;
        };
        while (k < pages_.size() && !within(pages_[k])) ++k;
        if (k == pages_.size()) {
            MPage P{};
            std::memcpy(P.to, m.data(), sizeof(P.to));
            // (measured from the plane's point nearest to the hall's origin, not from this word: its grid must not shift as words come and go)
            const float off = m[2] * m[3] + m[6] * m[7] + m[10] * m[11];
            for (int c = 0; c < 3; ++c) P.to[c * 4 + 3] = m[size_t(c * 4 + 2)] * off;
            P.sides = a.sides;
            P.slack = slack;
            within(P);
            P.lo = lo2;
            pages_.push_back(P);
            hi.push_back(hi2);
        } else {
            pages_[k].lo = make_float2(std::min(pages_[k].lo.x, lo2.x), std::min(pages_[k].lo.y, lo2.y));
            hi[k] = make_float2(std::max(hi[k].x, hi2.x), std::max(hi[k].y, hi2.y));
        }
        MWord w{};
        w.idx = gpu_[size_t(i)].idx;
        w.s = gpu_[size_t(i)].s;
        w.shade = gpu_[size_t(i)].shade;
        std::memcpy(w.to, m.data(), sizeof(w.to));
        std::memcpy(w.tone, tones(f.color, p).tone, sizeof(w.tone));
        w.light = f.light;
        // the lamps' share, the same on every face of the plinth while all of them shine: a word turned away from them, or in a shadow, or
        // under lamps turned down has less
        const float cx = 0.5f * (a.lo.x + a.hi.x), cy = 0.5f * (a.lo.y + a.hi.y);
        w.lit = a.lit * share / std::clamp(daylight(make_float3(m[0] * cx + m[1] * cy + m[3], m[4] * cx + m[5] * cy + m[7], m[8] * cx + m[9] * cy + m[11]), make_float3(m[2], m[6], m[10]), a.sides), 0.5f, 3.0f);
        w.show = std::min(f.show, 1.0f);
        w.reveal = std::min(f.reveal, 1.0f);
        w.soft = a.soft;
        w.sides = a.sides;
        w.page = int(k);
        if (a.sides > 1) p.wordsStand = 1;
        OptixInstance o{};
        std::memcpy(o.transform, m.data(), sizeof(o.transform));
        o.instanceId = unsigned(words_.size());
        o.visibilityMask = 1u;
        o.traversableHandle = gpu_[size_t(i)].gas;
        inst.push_back(o);
        words_.push_back(w);
    }
    int cells = 0;
    for (size_t k = 0; k < pages_.size(); ++k) {
        MPage& P = pages_[k];
        P.pitch = pitch;
        while ((hi[k].x - P.lo.x) * (hi[k].y - P.lo.y) > 20000.0f * P.pitch * P.pitch) P.pitch *= 2.0f;
        P.lo = make_float2((std::floor(P.lo.x / P.pitch) - 1.0f) * P.pitch, (std::floor(P.lo.y / P.pitch) - 1.0f) * P.pitch);
        P.nx = int(std::ceil((hi[k].x - P.lo.x) / P.pitch)) + 2;
        P.ny = int(std::ceil((hi[k].y - P.lo.y) / P.pitch)) + 2;
        P.at = cells;
        cells += P.nx * P.ny * std::max(P.sides, 1);
    }
    light_.hold(size_t(cells), s);
    dWords_.fill(words_, s);
    dPages_.fill(pages_, s);
    dInst_.fill(inst, s);
    OptixBuildInput bi{};
    bi.type = OPTIX_BUILD_INPUT_TYPE_INSTANCES;
    bi.instanceArray.instances = CUdeviceptr(dInst_.p);
    bi.instanceArray.numInstances = unsigned(inst.size());
    OptixAccelBuildOptions ao{};
    ao.buildFlags = OPTIX_BUILD_FLAG_PREFER_FAST_TRACE;
    ao.operation = OPTIX_BUILD_OPERATION_BUILD;
    OptixAccelBufferSizes sizes{};
    OPTIX_CHECK(optixAccelComputeMemoryUsage(context, &ao, &bi, 1, &sizes));
    iasTemp_.hold(sizes.tempSizeInBytes, s);
    iasOut_.hold(sizes.outputSizeInBytes, s);
    OPTIX_CHECK(optixAccelBuild(context, s, &ao, &bi, 1, CUdeviceptr(iasTemp_.p), iasTemp_.n, CUdeviceptr(iasOut_.p), iasOut_.n, &p.words, nullptr, 0));
    p.word = dWords_.p;
    p.page = dPages_.p;
    p.nPages = int(pages_.size());
    p.wordLight = light_.p;
    p.wordLightN = cells;
    return true;
}

// ------------------------------------------------------------------------------------------------ onto the picture
bool MotorWords::lay(cudaStream_t s, MotorParams& p, int& w, int& h) {
    const int W = int(p.width), H = int(p.height), kTile = 16;
    const double R = MT_WORD_R, nearest = 5.0;
    if (!taps_.n) {
        // where a pixel asks what stands before it: a (0, 2) sequence over the filter's square, every place with the filter's weight there
        std::vector<float3> t;
        for (unsigned int i = 0; i < MT_WORD_TAPS; ++i) {
            unsigned int x = 0, y = 0;
            for (unsigned int k = i, v = 1u << 31, b = 1u << 31; k; k >>= 1, v ^= v >> 1, b >>= 1)
                if (k & 1u) x |= b, y ^= v;
            const float a = (float((double(x) + 0.5 / MT_WORD_TAPS * 4294967296.0) / 4294967296.0) * 2.0f - 1.0f) * MT_WORD_R, c = (float((double(y) + 0.5 / MT_WORD_TAPS * 4294967296.0) / 4294967296.0) * 2.0f - 1.0f) * MT_WORD_R;
            t.push_back(make_float3(a, c, wordFilter(a) * wordFilter(c)));
        }
        taps_.fill(t, s);
    }
    p.wordTaps = taps_.p;
    struct Job {
        size_t word;
        int first, n, x0, y0, x1, y1;
    };
    std::vector<Job> jobs;
    std::vector<WordTri> corner;       // (a corner's place on the picture, one a vertex: p[0], q[0], s[0], d[0])
    tris_.clear();
    tiles_.clear();
    for (size_t k = 0; k < words_.size(); ++k) {
        const MWord& a = words_[k];
        const MotorWordInfo& info = all[size_t(shown_[k])];
        const std::vector<float2>& at = gpu_[size_t(shown_[k])].at;
        const float3 n = make_float3(a.to[2], a.to[6], a.to[10]);
        const double o[3] = {double(a.to[3]) - p.eye.x, double(a.to[7]) - p.eye.y, double(a.to[11]) - p.eye.z};
        if (a.sides < 2 && n.x * o[0] + n.y * o[1] + n.z * o[2] >= 0.0) continue;   // seen from behind
        // its plane to the picture: straight lines stay straight, so three corners are all there is to a triangle
        const auto along = [&](float3 v, double x, double y, double z) { return v.x * x + v.y * y + v.z * z; };
        const double uu = dot(p.U, p.U), vv = dot(p.V, p.V);
        double M[3][3];
        for (int c = 0; c < 3; ++c) {
            const double x = c < 2 ? a.to[c] : o[0], y = c < 2 ? a.to[4 + c] : o[1], z = c < 2 ? a.to[8 + c] : o[2];
            const double d = along(p.W, x, y, z);
            M[0][c] = (along(p.U, x, y, z) / uu + d) * 0.5 * W;
            M[1][c] = (d - along(p.V, x, y, z) / vv) * 0.5 * H;
            M[2][c] = d;
        }
        Job job{k, int(tiles_.size()), 0, W, H, 0, 0};
        const auto add = [&](const WordTri& t) {
            const double x0 = std::min({t.p[0].x, t.p[1].x, t.p[2].x}) - R, x1 = std::max({t.p[0].x, t.p[1].x, t.p[2].x}) + R;
            const double y0 = std::min({t.p[0].y, t.p[1].y, t.p[2].y}) - R, y1 = std::max({t.p[0].y, t.p[1].y, t.p[2].y}) + R;
            if (x1 <= 0.0 || y1 <= 0.0 || x0 >= W || y0 >= H) return;
            const int X0 = std::max(0, int(std::ceil(x0 - 0.5))), X1 = std::min(W - 1, int(std::floor(x1 - 0.5)));
            const int Y0 = std::max(0, int(std::ceil(y0 - 0.5))), Y1 = std::min(H - 1, int(std::floor(y1 - 0.5)));
            if (X0 > X1 || Y0 > Y1) return;
            const int id = int(tris_.size());
            const double area = (double(t.p[1].x) - t.p[0].x) * (double(t.p[2].y) - t.p[0].y) - (double(t.p[1].y) - t.p[0].y) * (double(t.p[2].x) - t.p[0].x);
            const bool one = X1 - X0 < kTile && Y1 - Y0 < kTile;
            bool any = false;
            for (int y = Y0; y <= Y1; y += kTile)
                for (int x = X0; x <= X1; x += kTile) {
                    const int xe = std::min(x + kTile - 1, X1), ye = std::min(y + kTile - 1, Y1);
                    bool out = false;   // (all of the tile past one of the edges)
                    for (int e = 0; e < 3 && !one && !out; ++e) {
                        const float2 b = t.p[e], c = t.p[(e + 1) % 3];
                        const double ex = (area > 0.0 ? 1.0 : -1.0) * (double(c.x) - b.x), ey = (area > 0.0 ? 1.0 : -1.0) * (double(c.y) - b.y);
                        const double fy = ex > 0.0 ? ye + 0.5 + R : y + 0.5 - R, fx = ey > 0.0 ? x + 0.5 - R : xe + 0.5 + R;
                        out = ex * (fy - b.y) - ey * (fx - b.x) < 0.0;
                    }
                    if (out) continue;
                    tiles_.push_back({id, short(x), short(y), short(xe - x + 1), short(ye - y + 1)});
                    any = true;
                }
            if (!any) return;
            tris_.push_back(t);
            job.x0 = std::min(job.x0, X0);
            job.y0 = std::min(job.y0, Y0);
            job.x1 = std::max(job.x1, X1 + 1);
            job.y1 = std::max(job.y1, Y1 + 1);
        };
        // a corner as the picture has it: its place there, one over its depth, its place in the drawing over it
        struct Seen {
            double x, y, z, s, d;
        };
        const auto put = [](WordTri& t, int c, const Seen& v) {
            t.p[c] = make_float2(float(v.x / v.z), float(v.y / v.z));
            t.q[c] = float(1.0 / v.z);
            t.s[c] = float(v.s / v.z);
            t.d[c] = float(v.d / v.z);
        };
        corner.resize(at.size());
        std::vector<Seen> seen(at.size());
        for (size_t i = 0; i < at.size(); ++i) {
            const double x = at[i].x, y = at[i].y;
            seen[i] = {M[0][0] * x + M[0][1] * y + M[0][2], M[1][0] * x + M[1][1] * y + M[1][2], M[2][0] * x + M[2][1] * y + M[2][2], info.s[i], info.shade.empty() ? 1.0 : info.shade[i]};
            if (seen[i].z > nearest) put(corner[i], 0, seen[i]);
        }
        const float past = a.reveal < 1.0f ? a.reveal * (1.0f + a.soft) + 0.05f : 2.0f;   // (what is not drawn yet is not thrown either)
        for (const uint3& v : info.idx) {
            const unsigned int id[3] = {v.x, v.y, v.z};
            WordTri t;
            t.lo = std::min({info.s[v.x], info.s[v.y], info.s[v.z]});
            t.hi = std::max({info.s[v.x], info.s[v.y], info.s[v.z]});
            if (t.lo > past) continue;
            const int before = int(seen[v.x].z > nearest) + int(seen[v.y].z > nearest) + int(seen[v.z].z > nearest);
            if (before == 3) {
                for (int c = 0; c < 3; ++c) t.p[c] = corner[id[c]].p[0], t.q[c] = corner[id[c]].q[0], t.s[c] = corner[id[c]].s[0], t.d[c] = corner[id[c]].d[0];
                add(t);
            } else if (before > 0) {
                // it runs past the eye: what is left of it before the eye, a triangle or two
                Seen cut[4];
                int m = 0;
                for (int c = 0; c < 3; ++c) {
                    const Seen &b = seen[id[c]], &e = seen[id[(c + 1) % 3]];
                    if (b.z > nearest) cut[m++] = b;
                    if ((b.z > nearest) != (e.z > nearest)) {
                        const double f = (nearest - b.z) / (e.z - b.z);
                        cut[m++] = {b.x + (e.x - b.x) * f, b.y + (e.y - b.y) * f, nearest, b.s + (e.s - b.s) * f, b.d + (e.d - b.d) * f};
                    }
                }
                for (int c = 1; c + 1 < m; ++c) {
                    put(t, 0, cut[0]);
                    put(t, 1, cut[c]);
                    put(t, 2, cut[c + 1]);
                    add(t);
                }
            }
        }
        job.n = int(tiles_.size()) - job.first;
        if (job.n) jobs.push_back(job);
    }
    if (jobs.empty()) return false;
    // each page's part of the picture, and the part all of them take
    std::vector<int4> box(pages_.size(), make_int4(W, H, 0, 0));
    size_t most = 0, total = 0;
    int4 whole = make_int4(W, H, 0, 0);
    const auto grow = [](int4& b, int x0, int y0, int x1, int y1) { b = make_int4(std::min(b.x, x0), std::min(b.y, y0), std::max(b.z, x1), std::max(b.w, y1)); };
    for (const Job& j : jobs) {
        grow(box[size_t(words_[j.word].page)], j.x0, j.y0, j.x1, j.y1);
        grow(whole, j.x0, j.y0, j.x1, j.y1);
        most = std::max(most, size_t(j.x1 - j.x0) * size_t(j.y1 - j.y0));
    }
    for (size_t k = 0; k < pages_.size(); ++k) {
        MPage& P = pages_[k];
        P.x = box[k].x;
        P.y = box[k].y;
        P.w = std::max(0, box[k].z - box[k].x);
        P.h = std::max(0, box[k].w - box[k].y);
        P.layer = int(total);
        total += size_t(P.w) * size_t(P.h);
    }
    cover_.hold(most, s);
    layer_.hold(total, s);
    hdr_.hold(size_t(W) * size_t(H), s);
    dTris_.fill(tris_, s);
    dTiles_.fill(tiles_, s);
    dPages_.fill(pages_, s);
    CUDA_CHECK(cudaMemsetAsync(layer_.p, 0, total * sizeof(float4), s));
    CUDA_CHECK(cudaMemcpyAsync(hdr_.p, p.hdr, size_t(W) * size_t(H) * sizeof(float4), cudaMemcpyDeviceToDevice, s));
    const WordEye E = {p.eye, p.U, p.V, p.W, float(W), float(H)};
    for (const Job& j : jobs)
        launchWord(dTris_.p, dTiles_.p + j.first, j.n, cover_.p, make_int4(j.x0, j.y0, j.x1 - j.x0, j.y1 - j.y0), words_[j.word], pages_[size_t(words_[j.word].page)], light_.p, E, layer_.p, s);
    CUDA_CHECK(cudaGetLastError());
    p.page = dPages_.p;
    p.wordLayer = layer_.p;
    p.wordHdr = hdr_.p;
    p.wordX = whole.x;
    p.wordY = whole.y;
    w = whole.z - whole.x;
    h = whole.w - whole.y;
    return true;
}

void MotorWords::release() {
    for (Gpu& g : gpu_)
        for (void* q : {static_cast<void*>(g.idx), static_cast<void*>(g.s), static_cast<void*>(g.shade), static_cast<void*>(g.pos), g.out, g.temp}) cudaFree(q);
    gpu_.clear();
    dWords_.free();
    dPages_.free();
    dInst_.free();
    dTris_.free();
    dTiles_.free();
    cover_.free();
    light_.free();
    layer_.free();
    hdr_.free();
    taps_.free();
    iasTemp_.free();
    iasOut_.free();
}
