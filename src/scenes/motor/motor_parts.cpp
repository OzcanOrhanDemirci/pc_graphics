#include "scenes/motor/motor_parts.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>

namespace fs = std::filesystem;

Mat34 identity34() { return {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0}; }
Mat34 translation34(float3 t) { return {1, 0, 0, t.x, 0, 1, 0, t.y, 0, 0, 1, t.z}; }
Mat34 mulMat(const Mat34& a, const Mat34& b) {
    Mat34 r;
    for (int i = 0; i < 3; ++i)
        for (int j = 0; j < 4; ++j)
            r[size_t(i * 4 + j)] = a[size_t(i * 4)] * b[size_t(j)] + a[size_t(i * 4 + 1)] * b[size_t(4 + j)] + a[size_t(i * 4 + 2)] * b[size_t(8 + j)] +
                                   (j == 3 ? a[size_t(i * 4 + 3)] : 0.0f);
    return r;
}
Mat34 rotation34(float3 k, float angle, float3 c) {
    k = normalize(k);
    const float s = std::sin(angle), q = std::cos(angle), v = 1.0f - q;
    Mat34 m = {q + k.x * k.x * v, k.x * k.y * v - k.z * s, k.x * k.z * v + k.y * s, 0,
               k.y * k.x * v + k.z * s, q + k.y * k.y * v, k.y * k.z * v - k.x * s, 0,
               k.z * k.x * v - k.y * s, k.z * k.y * v + k.x * s, q + k.z * k.z * v, 0};
    m[3] = c.x - (m[0] * c.x + m[1] * c.y + m[2] * c.z);
    m[7] = c.y - (m[4] * c.x + m[5] * c.y + m[6] * c.z);
    m[11] = c.z - (m[8] * c.x + m[9] * c.y + m[10] * c.z);
    return m;
}

unsigned int octEncode(float3 n) {
    const float s = 1.0f / (std::fabs(n.x) + std::fabs(n.y) + std::fabs(n.z) + 1e-30f);
    float x = n.x * s, y = n.y * s;
    if (n.z < 0.0f) {
        const float ox = x, oy = y;
        x = (1.0f - std::fabs(oy)) * (ox >= 0.0f ? 1.0f : -1.0f);
        y = (1.0f - std::fabs(ox)) * (oy >= 0.0f ? 1.0f : -1.0f);
    }
    const auto q = [](float v) { return unsigned(static_cast<unsigned short>(short(std::lround(std::clamp(v, -1.0f, 1.0f) * 32767.0f)))); };
    return q(x) | (q(y) << 16);
}

bool readMesh(const std::string& path, MotorMeshCPU& m, std::string& error) {
    std::ifstream in(fs::path(path), std::ios::binary);
    if (!in) {
        error = "cannot read " + path;
        return false;
    }
    char magic[4];
    unsigned int h[6];   // version, vertices, triangles, faces, flags, keys
    in.read(magic, 4);
    in.read(reinterpret_cast<char*>(h), sizeof(h));
    if (!in || std::memcmp(magic, "PMSH", 4) != 0 || h[0] != 1) {
        error = "not a PMSH 1 file: " + path;
        return false;
    }
    const size_t nv = h[1], nt = h[2], nf = h[3], nk = h[5];
    m = {};
    m.pos.resize(nv);
    in.read(reinterpret_cast<char*>(m.pos.data()), std::streamsize(nv * 12));
    std::vector<float3> n(nv);
    in.read(reinterpret_cast<char*>(n.data()), std::streamsize(nv * 12));
    m.nrm.resize(nv);
    for (size_t i = 0; i < nv; ++i) m.nrm[i] = octEncode(n[i]);
    m.uv.resize(nv);
    in.read(reinterpret_cast<char*>(m.uv.data()), std::streamsize(nv * 8));
    if (std::none_of(m.uv.begin(), m.uv.end(), [](float2 a) { return a.x != 0.0f || a.y != 0.0f; })) m.uv = {};
    m.idx.resize(nt);
    in.read(reinterpret_cast<char*>(m.idx.data()), std::streamsize(nt * 12));
    std::vector<unsigned int> f(nt);
    in.read(reinterpret_cast<char*>(f.data()), std::streamsize(nt * 4));
    m.face.resize(nt);
    for (size_t i = 0; i < nt; ++i) m.face[i] = static_cast<unsigned short>(f[i]);
    static_assert(sizeof(MFace) == 72, "pmesh.py's face record");
    m.faces.resize(nf);
    in.read(reinterpret_cast<char*>(m.faces.data()), std::streamsize(nf * sizeof(MFace)));
    m.keys = int(nk);
    for (size_t k = 0; k < nk; ++k) {
        const size_t at = m.keyPos.size();
        m.keyPos.resize(at + nv);
        in.read(reinterpret_cast<char*>(m.keyPos.data() + at), std::streamsize(nv * 12));
        in.read(reinterpret_cast<char*>(n.data()), std::streamsize(nv * 12));
        for (size_t i = 0; i < nv; ++i) m.keyNrm.push_back(octEncode(n[i]));
    }
    if (!in) {
        error = "short file: " + path;
        return false;
    }
    for (const uint3& t : m.idx)
        if (t.x >= nv || t.y >= nv || t.z >= nv) {
            error = "index past the vertices: " + path;
            return false;
        }
    for (unsigned short k : m.face)
        if (k >= nf) {
            error = "face past the table: " + path;
            return false;
        }
    return true;
}

bool listParts(const std::string& dir, std::vector<MotorPartInfo>& out, std::string& error) {
    out.clear();
    std::error_code ec;
    std::vector<fs::path> files;
    for (const auto& e : fs::directory_iterator(fs::path(dir), ec))
        if (e.path().extension() == ".pmsh") files.push_back(e.path());
    std::sort(files.begin(), files.end());
    for (const fs::path& f : files) {
        MotorPartInfo p;
        p.id = f.stem().string();
        if (p.id.empty() || p.id[0] == '_') continue;
        p.file = f.string();
        fs::path jf = f;
        jf.replace_extension(".json");
        std::string err;
        if (!Json::load(jf.string(), p.meta, &err)) std::fprintf(stderr, "motor: %s: %s\n", p.id.c_str(), err.c_str());
        const Json& j = p.meta;
        p.group = j["group"].text();
        const char* lang[2] = {"tr", "en"};
        for (int k = 0; k < 2; ++k) {
            p.name[k] = j["name"][lang[k]].text(p.id);
            p.material[k] = j["material"][lang[k]].text();
            p.process[k] = j["process"][lang[k]].text();
            p.fit[k] = j["fit"][lang[k]].text();
            p.note[k] = j["note"][lang[k]].text();
        }
        p.massG = float(j["mass_g"].number());
        p.world = j["space"].text() == "world";
        for (const Json& m : j["instances"].items) {
            Mat34 a = identity34();
            for (size_t k = 0; k < 12 && k < m.items.size(); ++k) a[k] = float(m.items[k].number());
            p.places.push_back(a);
        }
        if (p.places.empty()) p.places.push_back(identity34());
        const Json &lo = j["mesh_info"]["lo"], &hi = j["mesh_info"]["hi"];
        p.lo = make_float3(float(lo[size_t(0)].number()), float(lo[size_t(1)].number()), float(lo[size_t(2)].number()));
        p.hi = make_float3(float(hi[size_t(0)].number()), float(hi[size_t(1)].number()), float(hi[size_t(2)].number()));
        out.push_back(std::move(p));
    }
    if (out.empty()) {
        error = "no parts in " + dir + " (python tools/motor/build.py makes them)";
        return false;
    }
    return true;
}
