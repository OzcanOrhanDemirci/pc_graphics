#include "scenes/motor/motor_app.h"

#include "core/image_io.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>

namespace {

double nowMs() { return std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now().time_since_epoch()).count(); }

// the materials as the light meets them (tools/motor/pmesh.py's order). Metals: reflectance facing the surface from
// measured optical constants, lowered where a skin of oxide, varnish or soot covers them; f82 is the tint near grazing
const char* const kMaterialNames[M_COUNT] = {"al_cast", "al_wrought", "steel", "steel_bearing", "ceramic", "esteel", "copper_wire", "copper", "tin", "magnet", "pa66", "pps", "aramid",
                                             "rubber_black", "rubber_green", "hv_orange", "zinc_flake", "black_oxide", "stainless", "epoxy", "granite", "paint_yellow", "label"};

std::vector<MMaterial> materials(const Config& cfg) {
    const float3 one = make_float3(1, 1, 1), none = make_float3(0, 0, 0);
    std::vector<MMaterial> m(M_COUNT);
    auto metal = [&](int k, float3 f0, float3 f82, float rough) {
        m[size_t(k)] = {f0, f82, none, rough, 0.0f, 0.1f, one};
    };
    auto plain = [&](int k, float f0, float3 albedo, float rough) {
        m[size_t(k)] = {make_float3(f0, f0, f0), one, albedo, rough, 0.0f, 0.1f, one};
    };
    metal(M_AL_CAST, make_float3(0.60f, 0.605f, 0.615f), make_float3(0.93f, 0.94f, 0.95f), 0.34f);
    metal(M_AL_WROUGHT, make_float3(0.84f, 0.85f, 0.865f), make_float3(0.95f, 0.96f, 0.97f), 0.13f);
    metal(M_STEEL, make_float3(0.55f, 0.55f, 0.555f), make_float3(0.88f, 0.88f, 0.89f), 0.12f);
    metal(M_STEEL_BEARING, make_float3(0.60f, 0.60f, 0.60f), make_float3(0.90f, 0.90f, 0.91f), 0.05f);
    m[M_CERAMIC] = {make_float3(0.105f, 0.105f, 0.105f), one, make_float3(0.012f, 0.012f, 0.013f), 0.035f, 0.0f, 0.1f, one};
    metal(M_ESTEEL, make_float3(0.40f, 0.415f, 0.43f), make_float3(0.86f, 0.87f, 0.88f), 0.24f);
    // copper under a clear amber film: the film takes the blue, its own surface mirrors the lamps
    m[M_COPPER_WIRE] = {make_float3(0.92f, 0.60f, 0.47f), make_float3(0.97f, 0.93f, 0.90f), none, 0.20f, 0.052f, 0.055f, make_float3(0.95f, 0.80f, 0.56f)};
    metal(M_COPPER, make_float3(0.90f, 0.60f, 0.49f), make_float3(0.97f, 0.93f, 0.90f), 0.20f);
    metal(M_TIN, make_float3(0.72f, 0.71f, 0.69f), make_float3(0.93f, 0.93f, 0.93f), 0.24f);
    metal(M_MAGNET, make_float3(0.27f, 0.265f, 0.26f), make_float3(0.85f, 0.85f, 0.85f), 0.27f);
    plain(M_PA66_GF, 0.045f, make_float3(0.018f, 0.018f, 0.019f), 0.26f);
    plain(M_PPS, 0.05f, make_float3(0.21f, 0.125f, 0.062f), 0.30f);
    plain(M_ARAMID, 0.04f, make_float3(0.66f, 0.565f, 0.40f), 0.42f);
    plain(M_RUBBER_BLACK, 0.042f, make_float3(0.020f, 0.020f, 0.021f), 0.36f);
    plain(M_RUBBER_GREEN, 0.042f, make_float3(0.045f, 0.13f, 0.075f), 0.30f);
    plain(M_HV_ORANGE, 0.045f, make_float3(0.86f, 0.235f, 0.018f), 0.26f);
    metal(M_ZINC_FLAKE, make_float3(0.47f, 0.48f, 0.49f), make_float3(0.9f, 0.9f, 0.9f), 0.36f);
    metal(M_BLACK_OXIDE, make_float3(0.085f, 0.085f, 0.09f), make_float3(0.9f, 0.9f, 0.9f), 0.26f);
    metal(M_STAINLESS, make_float3(0.61f, 0.595f, 0.575f), make_float3(0.90f, 0.90f, 0.90f), 0.16f);
    m[M_EPOXY] = {make_float3(0.045f, 0.045f, 0.045f), one, make_float3(0.24f, 0.13f, 0.045f), 0.10f, 0.0f, 0.1f, one};
    m[M_GRANITE] = {make_float3(0.045f, 0.045f, 0.045f), one, make_float3(0.026f, 0.027f, 0.029f), 0.055f, 0.0f, 0.1f, one};
    plain(M_PAINT_YELLOW, 0.045f, make_float3(0.80f, 0.55f, 0.03f), 0.30f);
    plain(M_LABEL, 0.045f, make_float3(0.72f, 0.72f, 0.70f), 0.35f);
    // the settings file may retune any of them (mat.steel.rough = 0.05), so the look is tried with F5
    for (int k = 0; k < M_COUNT; ++k) {
        const std::string n = std::string("mat.") + kMaterialNames[k] + ".";
        MMaterial& x = m[size_t(k)];
        x.f0 = cfg.v3(n + "f0", x.f0);
        x.f82 = cfg.v3(n + "f82", x.f82);
        x.albedo = cfg.v3(n + "albedo", x.albedo);
        x.film = cfg.v3(n + "film", x.film);
        x.rough = cfg.f(n + "rough", x.rough);
        x.coat = cfg.f(n + "coat", x.coat);
        x.coatRough = cfg.f(n + "coatrough", x.coatRough);
    }
    return m;
}

}   // namespace

float3 MotorCam::forward() const { return make_float3(-std::sin(yaw) * std::cos(pitch), std::sin(pitch), -std::cos(yaw) * std::cos(pitch)); }
void MotorCam::lookAt(float3 at) {
    const float3 d = normalize(at - eye);
    pitch = std::asin(std::clamp(d.y, -1.0f, 1.0f));
    yaw = std::atan2(-d.x, -d.z);
}

void MotorApp::loadConfig() {
    cfg = Config();
    cfg.load(root + "/scenes/motor.cfg");
    for (const auto& o : overrides) {
        const size_t e = o.find('=');
        if (e != std::string::npos) cfg.set(o.substr(0, e), o.substr(e + 1));
    }
}

bool MotorApp::initRenderer(std::string& err) {
    if (!R.init(width, height, root, err)) return false;
    std::string log;
    if (!R.compile(log)) {
        err = log;
        return false;
    }
    return true;
}

bool MotorApp::loadParts(std::string& err) {
    const auto dir = cfg.values.find("parts.dir");   // (another folder: trying a surface out)
    if (!listParts(dir != cfg.values.end() ? dir->second : root + "/assets/motor/gen", parts, err)) return false;
    // the motor's axis level, the drive end to the right: world x = z, y = y + height, z = -x
    const float H = cfg.f("axis.height", 1150.0f);
    toWorld_ = {0, 0, 1, 0, 0, 1, 0, H, -1, 0, 0, 0};
    if (!seq.load(root + "/scenes/motor_sequence.json", err)) return false;
    std::vector<MotorPartInfo> good;
    for (auto& p : parts) {
        MotorMeshCPU m;
        std::string e;
        if (!readMesh(p.file, m, e)) {
            std::fprintf(stderr, "motor: %s\n", e.c_str());   // a part being written again: the others still show
            continue;
        }
        if (p.id == "stator_sheet") {
            // the last sheets of the core's drive end, one copy each, lying where they lie in the stack: they open like a
            // fan at the last step
            p.places.clear();
            for (int i = 0; i < 16; ++i) p.places.push_back(translation34(make_float3(0, 0, 70.0f - 0.28f * float(i + 1))));
        }
        const int k = R.addPart(m);

        for (size_t c = 0; c < p.places.size(); ++c) {
            MotorInstance i;
            i.part = k;
            i.tag = int(c);
            i.stage = p.world;
            i.now = i.last = p.world ? p.places[c] : mulMat(toWorld_, p.places[c]);
            // where its field was computed: the stator's frame, or the rotor's without the pack's own turn
            const Mat34& at = p.places[c];
            const float3 mid = (p.lo + p.hi) * 0.5f;
            const float z = at[8] * mid.x + at[9] * mid.y + at[10] * mid.z + at[11];
            const int pack = std::clamp(int((z + 70.0f) / 35.0f), 0, 3);
            i.field = at;
            if (p.id == "stator_core" || p.id == "stator_sheet") i.role = 1;
            else if (p.id == "rotor_pack" || p.id == "rotor_sheet_s" || p.id.rfind("magnet", 0) == 0) {
                i.role = p.id.rfind("magnet", 0) == 0 ? 3 : 2;
                i.skew = (float(pack) - 1.5f) * 1.875f * 0.0174533f;
                i.field = mulMat(rotation34(make_float3(0, 0, 1), -i.skew, make_float3(0, 0, 0)), at);
            }
            const Json& ph = p.meta["phase"];
            if (p.group == "winding" && c < ph.items.size()) {
                const std::string n = ph[c].text();
                i.role = n.empty() ? 0 : 4;
                i.phase = n.find('V') != std::string::npos ? 1 : n.find('W') != std::string::npos ? 2 : 0;
                i.sense = p.meta.has("sense") ? float(p.meta["sense"][c].number(1.0)) : n.find('-') != std::string::npos ? -1.0f : 1.0f;
            }
            insts.push_back(i);
            instPart.push_back(int(good.size()));
            instCopy.push_back(int(c));
        }
        good.push_back(std::move(p));
    }
    parts = std::move(good);
    seq.link(parts);
    return !parts.empty();
}

void MotorApp::applyLook() {
    R.setMaterials(materials(cfg));
    MotorParams& p = R.params;
    p.spp = std::clamp(cfg.i("spp", 2), 1, 64);
    p.bounces = std::clamp(cfg.i("bounces", 4), 1, 12);
    p.sorting = cfg.i("sorting", 1);
    p.footScale = cfg.f("foot", 0.7f);
    p.bloomStrength = cfg.f("bloom", 0.03f);
    p.vignette = cfg.f("vignette", 0.1f);
    p.saturation = cfg.f("saturation", 1.1f);
    p.contrast = cfg.f("contrast", 1.1f);
    p.ambient = cfg.v3("ambient", make_float3(0.1f, 0.1f, 0.1f));
    p.debug = cfg.i("debug", 0);
    p.roomLo = cfg.v3("room.lo", make_float3(-5000, 0, -3500));
    p.roomHi = cfg.v3("room.hi", make_float3(5000, 3400, 4400));
    const float3 walls = cfg.v3("room.walls", make_float3(0.12f, 0.12f, 0.12f));
    for (int k = 0; k < 6; ++k) p.roomAlbedo[k] = walls;
    p.roomAlbedo[2] = cfg.v3("room.floor", make_float3(0.2f, 0.2f, 0.2f));
    p.roomAlbedo[3] = cfg.v3("room.ceiling", walls);
    std::vector<MLight> ls;
    for (const char* n : {"key", "line1", "line2", "wall", "left1", "left2", "right1", "right2", "front1", "front2", "a", "b"}) {
        const std::string k = std::string("light.") + n + ".";
        const float3 le = cfg.v3(k + "le", make_float3(0, 0, 0));
        if (le.x + le.y + le.z <= 0.0f) continue;
        MLight l{};
        l.c = cfg.v3(k + "c", make_float3(0, 2500, 0));
        l.u = cfg.v3(k + "u", make_float3(500, 0, 0));
        l.v = cfg.v3(k + "v", make_float3(0, 0, 500));
        l.le = le;
        l.soft = cfg.f(k + "soft", 0.5f);
        ls.push_back(l);
    }
    R.setLights(ls);
}

void MotorApp::loadPhysics() {
    const std::string dir = root + "/assets/motor/gen/";
    Json::load(dir + "field.json", fieldInfo);
    Json::load(dir + "stress.json", stressInfo);
    Json::load(root + "/docs/motor/dogrulama.json", checks);
    const size_t layer = size_t(30) * 512 * 512;
    for (const char* n : {"a000", "a100", "a200", "a300", "a400", "a500", "w120", "w180"}) {
        Load l;
        l.name = n;
        for (const Json& r : fieldInfo["files"].items)
            if (r["name"].text() == n) {
                l.amps = float(r["current_rms_A"].number());
                l.torque = float(r["torque_avg_Nm"].number());
            }
        if (n[0] == 'w') l.rpm = 100.0f * float(std::atof(n + 1));   // the speed it is solved for, the field weakened
        const std::string f = dir + "field_" + n + ".bin";
        if (!std::filesystem::exists(f)) continue;
        for (int k = 0; k < 3; ++k) l.tex[k] = R.loadRaster(f, layer * size_t(k), 512, 512, 30);
        if (!l.tex[0]) continue;
        loads.push_back(l);
    }
    loadNow = 0;
    for (size_t k = 0; k < loads.size(); ++k)
        if (loads[k].name == "a500") loadNow = int(k);
    R.params.stressFitTex = R.loadRaster(dir + "stress_t_fit.bin", 0, 512, 512, 0);
    R.params.stressTex = R.params.stressFitTex ? R.loadRaster(dir + "stress_t_18000.bin", 0, 512, 512, 0) : 0;
    if (!R.params.stressTex) {
        R.params.stressFitTex = 0;
        R.params.stressTex = R.loadRaster(dir + "stress_18000.bin", 0, 512, 512, 0);
    }
    MotorParams& p = R.params;
    for (int k = 0; k < 4; ++k) p.packSkew[k] = (float(k) - 1.5f) * 1.875f * 0.0174533f;
}

// a hatchback of no make, 4.5 m long, its driven rear axle through the motor: the roof line and the belt line of both
// sides, the glass, four wheels with their spokes, the rear pair turning with the motor through its gears
void MotorApp::drawCar() {
    std::vector<MSeg> out;
    const MotorParams& p = R.params;
    const float glow = cfg.f("car.lines", 0.55f) * carShown;
    if (glow > 0.002f) {
        const float3 warm = make_float3(1.0f, 0.66f, 0.40f), cool = make_float3(0.55f, 0.72f, 1.0f);
        const auto seg = [&](float3 a, float3 b, float k, float px, float3 col) {
            float3 q[2] = {a - p.eye, b - p.eye};
            float z[2] = {dot(q[0], p.W), dot(q[1], p.W)};
            const float zn = 60.0f;
            if (z[0] < zn && z[1] < zn) return;
            for (int i = 0; i < 2; ++i)
                if (z[i] < zn) {
                    const float t = (zn - z[i]) / (z[1 - i] - z[i]);
                    q[i] = q[i] + (q[1 - i] - q[i]) * t;
                    z[i] = zn;
                }
            MSeg s{};
            float2 v[2];
            for (int i = 0; i < 2; ++i)
                v[i] = make_float2((dot(q[i], p.U) / (dot(p.U, p.U) * z[i]) + 1.0f) * 0.5f * float(width), (1.0f - dot(q[i], p.V) / (dot(p.V, p.V) * z[i])) * 0.5f * float(height));
            s.a = v[0];
            s.b = v[1];
            s.za = z[0];
            s.zb = z[1];
            s.width = px * float(height) / 1440.0f;
            s.color = col * (glow * k);
            out.push_back(s);
        };
        // a smooth line through points (Catmull-Rom)
        const auto curve = [&](const std::vector<float3>& c, float k, float px, float3 col, int steps) {
            const int n = int(c.size());
            float3 last = c[0];
            for (int i = 0; i + 1 < n; ++i) {
                const float3 a = c[size_t(std::max(i - 1, 0))], b = c[size_t(i)], d = c[size_t(i + 1)], e = c[size_t(std::min(i + 2, n - 1))];
                for (int j = 1; j <= steps; ++j) {
                    const float t = float(j) / float(steps), t2 = t * t, t3 = t2 * t;
                    const float3 v = (b * 2.0f + (d - a) * t + (a * 2.0f - b * 5.0f + d * 4.0f - e) * t2 + (b * 3.0f - a - d * 3.0f + e) * t3) * 0.5f;
                    seg(last, v, k, px, col);
                    last = v;
                }
            }
        };
        for (int side = -1; side <= 1; side += 2) {
            const auto P = [&](float x, float y, float z) { return make_float3(float(side) * x, y, z); };
            curve({P(700, 330, 880), P(800, 560, 900), P(800, 860, 860), P(735, 985, 760), P(640, 1220, 470), P(575, 1395, 60), P(560, 1452, -520), P(575, 1430, -1080), P(690, 1190, -1640),
                   P(800, 985, -2130), P(780, 900, -2800), P(700, 790, -3370), P(620, 640, -3600), P(610, 330, -3570)}, 1.0f, 2.3f, warm, 5);
            curve({P(860, 850, 780), P(915, 900, 100), P(925, 915, -1000), P(905, 900, -2100), P(860, 820, -2900), P(720, 690, -3480)}, 0.7f, 1.8f, warm, 4);
            curve({P(905, 330, -430), P(915, 290, -1400), P(905, 330, -2370)}, 0.6f, 1.6f, warm, 4);
            curve({P(700, 1080, 560), P(640, 1310, 60), P(620, 1370, -520), P(640, 1335, -1040), P(790, 1010, -1830), P(850, 960, -900), P(840, 985, 200), P(700, 1080, 560)}, 0.5f, 1.4f, warm, 4);
        }
        for (const float3& c : {make_float3(735, 985, 760), make_float3(575, 1395, 60), make_float3(575, 1430, -1080), make_float3(800, 985, -2130)})
            curve({make_float3(-c.x, c.y, c.z), make_float3(0, c.y + 22.0f, c.z + (c.z > -500 ? 40.0f : -60.0f)), c}, 0.55f, 1.5f, warm, 5);
        curve({make_float3(-620, 640, -3600), make_float3(0, 660, -3740), make_float3(620, 640, -3600)}, 0.7f, 1.8f, warm, 6);
        curve({make_float3(-800, 700, 890), make_float3(0, 720, 960), make_float3(800, 700, 890)}, 0.7f, 1.8f, warm, 6);
        for (int k = 0; k < 4; ++k) {
            const float x = (k & 1) ? 905.0f : -905.0f, z = (k & 2) ? -2800.0f : 0.0f;
            const bool driven = !(k & 2);
            const float ang = wheelAngle, on = driven ? 1.0f : 0.5f;
            for (const float r : {330.0f, 222.0f})
                for (int i = 0; i < 28; ++i) {
                    const float a = 0.2243995f * i, b = 0.2243995f * (i + 1);
                    seg(make_float3(x, 330 + r * std::cos(a), z + r * std::sin(a)), make_float3(x, 330 + r * std::cos(b), z + r * std::sin(b)), on * (r > 300 ? 1.1f : 0.6f), driven ? 2.6f : 1.8f, warm);
                }
            for (int i = 0; i < 5; ++i) {
                const float a = 1.2566371f * i - (driven ? ang : 0.0f);
                seg(make_float3(x, 330 + 40 * std::cos(a), z + 40 * std::sin(a)), make_float3(x, 330 + 222 * std::cos(a), z + 222 * std::sin(a)), on * 0.9f, driven ? 2.6f : 1.6f, warm);
            }
        }
        // the way the torque goes: down from the motor to the axle, out to the driven wheels
        for (int side = -1; side <= 1; side += 2) {
            seg(make_float3(side * 235.0f, 330, 0), make_float3(side * 905.0f, 330, 0), 1.0f, 2.6f, cool);
            for (int i = 0; i < 3; ++i) {
                // marks running outwards, as fast as the shaft turns
                float f = std::fmod(wheelAngle * 0.55f + i / 3.0f, 1.0f);
                if (f < 0) f += 1.0f;
                const float x = 235.0f + 640.0f * f;
                seg(make_float3(side * x, 330, 0), make_float3(side * (x + 34.0f), 330, 0), 3.2f, 4.5f, cool);
            }
        }
    }
    R.setLines(out);
}

void MotorApp::bakeRoom() { R.bakeRoom(cfg.i("room.passes", 5)); }

void MotorApp::pose(float u, float angle, bool jump) {
    for (size_t i = 0; i < insts.size(); ++i) {
        MotorInstance& x = insts[i];
        const MotorPartInfo& p = parts[size_t(instPart[i])];
        x.last = x.now;
        x.keyLast = x.key;
        if (!p.world) {
            bool hidden = false;
            x.now = mulMat(toWorld_, seq.place(p, instCopy[i], u, angle, hidden));
            x.hidden = hidden;
            if (R.keysOf(x.part) > 1) x.key = seq.shape(instPart[i], u) * float(R.keysOf(x.part) - 1);
        }
        if (jump) {
            x.last = x.now;
            x.keyLast = x.key;
        }
    }
    // the currents follow the rotor: four turns of theirs for one of its (four pole pairs), U, V, W a third apart; how far
    // ahead of the rotor's d axis they run is the operating point's own angle (field.json)
    R.params.rotorAngle = angle;
    const float lead = float(fieldInfo["phase_lead_deg"].number(90.0)) * 0.0174533f;
    for (int k = 0; k < 3; ++k) R.params.phaseNow[k] = std::cos(4.0f * angle + lead - 2.0943951f * float(k)) * (loadNow >= 0 && loadNow < int(loads.size()) ? loads[size_t(loadNow)].amps / 500.0f : 1.0f);
    R.place(insts);
}

float3 MotorApp::partMiddle(int i) const {
    const MotorInstance& x = insts[size_t(i)];
    const MotorPartInfo& p = parts[size_t(instPart[size_t(i)])];
    const float3 m = (p.lo + p.hi) * 0.5f;
    return make_float3(x.now[0] * m.x + x.now[1] * m.y + x.now[2] * m.z + x.now[3], x.now[4] * m.x + x.now[5] * m.y + x.now[6] * m.z + x.now[7],
                       x.now[8] * m.x + x.now[9] * m.y + x.now[10] * m.z + x.now[11]);
}
float MotorApp::partRadius(int i) const {
    const MotorPartInfo& p = parts[size_t(instPart[size_t(i)])];
    return 0.5f * length(p.hi - p.lo);
}

void MotorApp::render(float dt) {
    MotorParams& p = R.params;
    const float3 f = cam.forward();
    const float3 r = normalize(cross(f, make_float3(0, 1, 0)));
    const float3 u = cross(r, f);
    const float th = std::tan(0.5f * cam.fovY * 0.0174533f), aspect = float(width) / float(height);
    p.eye = cam.eye;
    p.W = f;
    p.U = r * (th * aspect);
    p.V = u * th;
    p.pixelAngle = 2.0f * th / float(height);
    p.exposure = std::exp2(cfg.f("exposure", 0.0f) + exposureEv);
    p.wheelAngle = wheelAngle;
    p.cut = cut;
    p.cutN = cut == 1 ? make_float3(1, 0, 0) : make_float3(0, 0, 1);
    p.cutD = cutAt;
    p.bTop = cfg.f("field.top", 2.1f);
    p.sTop = cfg.f("stress.top", 450.0f);
    p.lineStep = cfg.f("field.lines", 2.2f);
    p.stressScale = (rpm / 18000.0f) * (rpm / 18000.0f);
    for (int k = 0; k < 3; ++k) p.fieldTex[k] = loadNow >= 0 && loadNow < int(loads.size()) ? loads[size_t(loadNow)].tex[k] : 0;
    p.carGlow = cfg.f("car.glow", 0.5f) * carShown;
    const unsigned int ph = frame_ % MT_PHASES;
    auto halton = [](unsigned int i, unsigned int b) {
        float g = 1.0f, v = 0.0f;
        for (; i > 0; i /= b) {
            g /= float(b);
            v += g * float(i % b);
        }
        return v;
    };
    p.frame = frame_++;
    if (p.dlss) {
        p.jitter = make_float2(halton(ph + 1, 2) - 0.5f, halton(ph + 1, 3) - 0.5f);
        const bool jump = !havePrev_ || length(p.eye - prevEye_) > 600.0f || dot(p.W, prevW_) < 0.8f;
        if (jump) {
            prevEye_ = p.eye;
            prevU_ = p.U;
            prevV_ = p.V;
            prevW_ = p.W;
        }
        p.prevEye = prevEye_;
        p.prevU = prevU_;
        p.prevV = prevV_;
        p.prevW = prevW_;
        OrmanDlssFrame& fr = R.dlssFrame;
        // DLSS's jitter is the picture's shift: the opposite of where the sample sits
        fr.jitterX = -p.jitter.x;
        fr.jitterY = -p.jitter.y;
        fr.reset = fr.reset || jump;
        fr.frameMs = dt > 0.0f ? dt * 1000.0f : 16.7f;
        const float3 w = p.W, e = p.eye;
        const float m[16] = {r.x, u.x, w.x, 0, r.y, u.y, w.y, 0, r.z, u.z, w.z, 0, -dot(r, e), -dot(u, e), -dot(w, e), 1};
        const float zn = 1.0f, zf = 1e5f;
        const float c[16] = {1.0f / length(p.U), 0, 0, 0, 0, 1.0f / length(p.V), 0, 0, 0, 0, zf / (zf - zn), 1, 0, 0, -zn * zf / (zf - zn), 0};
        for (int k = 0; k < 16; ++k) {
            fr.worldToView[k] = m[k];
            fr.viewToClip[k] = c[k];
        }
    } else {
        // the capture path: every pass at its own point of a Gaussian about the pixel (its reconstruction filter)
        const float a = halton(p.frame + 1, 2), b = halton(p.frame + 1, 3);
        const float rad = 0.45f * std::sqrt(-2.0f * std::log(std::max(a, 1e-6f))), ang = 6.2831853f * b;
        p.jitter = make_float2(std::clamp(rad * std::cos(ang), -1.5f, 1.5f), std::clamp(rad * std::sin(ang), -1.5f, 1.5f));
    }
    drawCar();
    R.render();
    prevEye_ = p.eye;
    prevU_ = p.U;
    prevV_ = p.V;
    prevW_ = p.W;
    havePrev_ = true;
}

bool MotorApp::setDlss(bool on) {
    const bool ok = R.enableDlss(on);
    frame_ = 0;
    havePrev_ = false;
    R.dlssFrame.reset = true;
    return ok && on;
}

bool MotorApp::save(const std::string& pathNoExt) {
    std::vector<unsigned char> px;
    R.download(px);
    return writePNG(pathNoExt + ".png", width, height, px.data());
}

std::string MotorApp::summary() const {
    char b[512];
    std::snprintf(b, sizeof(b), "motor: %zu parca, %zu kopya, %.2f M ucgen (kopyalarla %.1f M), GAS %.0f MB, geometri %.0f MB", parts.size(), insts.size(),
                  double(R.triangles) / 1e6, double(R.instancedTriangles) / 1e6, double(R.gasBytes) / 1048576.0, double(R.geomBytes) / 1048576.0);
    return b;
}

void MotorApp::release() {
    R.release();
    insts.clear();
    parts.clear();
    instPart.clear();
    instCopy.clear();
}

// --------------------------------------------------------------------------------------------------- command line
// a film from the live path: shots in a JSON file, each with where the wheel, the eye and the rotor go; frames as PNG.
// DUR (a file beside the frames) stops it between two of them; frames already there are kept
static int film(MotorApp& a, const std::string& file, const std::string& out) {
    Json j;
    std::string err;
    if (!Json::load(file, j, &err)) {
        std::fprintf(stderr, "%s\n", err.c_str());
        return 1;
    }
    namespace fs = std::filesystem;
    fs::create_directories(out);
    const double fps = j["fps"].number(30.0);
    auto v3 = [](const Json& v) { return make_float3(float(v[size_t(0)].number()), float(v[size_t(1)].number()), float(v[size_t(2)].number())); };
    auto soft = [](float x) { return x * x * (3.0f - 2.0f * x); };
    if (!a.setDlss(true)) return 1;
    a.R.params.spp = j["spp"].type == Json::Type::Number ? int(j["spp"].number()) : 16;
    int frame = 0;
    float angle = 0.0f;
    for (const Json& s : j["shots"].items) {
        const int n = std::max(1, int(s["seconds"].number(4.0) * fps + 0.5));
        const auto& eyes = s["eye"].items;
        const auto& ats = s["at"].items;
        const float u0 = float(s["u"][size_t(0)].number()), u1 = float(s["u"][size_t(1)].number(u0));
        const float f0 = s.has("fov") ? float(s["fov"][size_t(0)].number(34)) : 34.0f, f1 = s.has("fov") ? float(s["fov"][size_t(1)].number(34)) : 34.0f;
        const float run = float(s["run"].number(0.0));
        a.R.params.view = int(s["view"].number(0));
        a.cut = int(s["cut"].number(0));
        const float c0 = float(s["cut_at"][size_t(0)].number(17.5)), c1 = float(s["cut_at"][size_t(1)].number(c0));
        a.R.dlssFrame.reset = true;
        a.restartHistory();
        const int warm = 10;   // the history gathered before the first frame counts
        for (int k = -warm; k < n; ++k) {
            const float x = n > 1 ? float(std::max(k, 0)) / float(n - 1) : 0.0f, e = s["linear"].flag ? x : soft(x);
            const float at = e * float(eyes.size() - 1);
            const size_t i = std::min(size_t(at), eyes.size() > 1 ? eyes.size() - 2 : 0), i2 = std::min(i + 1, eyes.size() - 1);
            const float t = at - float(i);
            a.cam.eye = v3(eyes[i]) + (v3(eyes[i2]) - v3(eyes[i])) * t;
            const float3 l0 = v3(ats[std::min(i, ats.size() - 1)]), l1 = v3(ats[std::min(i2, ats.size() - 1)]);
            a.cam.lookAt(l0 + (l1 - l0) * t);
            a.cam.fovY = f0 + (f1 - f0) * e;
            a.cutAt = c0 + (c1 - c0) * e;
            const float u = u0 + (u1 - u0) * e;
            if (k > 0) angle += run / float(fps);
            a.wheelAngle = angle / 9.0f;
            a.carShown = std::clamp(1.0f - u * 0.8f, 0.0f, 1.0f);
            a.pose(u, angle, k == -warm);
            char b[32];
            std::snprintf(b, sizeof(b), "/kare_%05d", frame);
            a.render(1.0f / float(fps));
            if (k < 0) continue;
            a.save(out + b);
            ++frame;
            if (fs::exists(out + "/DUR")) {
                std::printf("durduruldu: %d kare\n", frame);
                return 0;
            }
        }
        std::printf("cekim bitti: %d kare\n", frame);
    }
    return 0;
}

int runMotorCli(int argc, char** argv) {
    MotorApp a;
    a.root = PROJECT_ROOT;
    std::string out = "captures/motor/kare";
    float3 eye = make_float3(-420, 1430, 1150), at = make_float3(0, 1150, 0);
    float fov = 34.0f, s = 0.0f;
    int passes = 0, dlss = 48;
    float3 move = make_float3(0, 0, 0);
    int frames = 0;
    float angle = 0.0f, ds = 0.0f, da = 0.0f;
    bool guided = false;
    int view = 0;
    std::string filmFile;
    auto vec = [](const char* t) {
        float3 v{0, 0, 0};
        std::sscanf(t, "%f,%f,%f", &v.x, &v.y, &v.z);
        return v;
    };
    for (int i = 1; i < argc; ++i) {
        const std::string k = argv[i];
        const auto arg = [&]() { return i + 1 < argc ? argv[++i] : ""; };
        if (k == "--set") a.overrides.push_back(arg());
        else if (k == "--out") out = arg();
        else if (k == "--eye") eye = vec(arg());
        else if (k == "--at") at = vec(arg());
        else if (k == "--fov") fov = float(std::atof(arg()));
        else if (k == "--s") s = float(std::atof(arg()));
        else if (k == "--spp") passes = std::atoi(arg());
        else if (k == "--dlss") dlss = std::atoi(arg());
        else if (k == "--move") move = vec(arg());
        else if (k == "--angle") angle = float(std::atof(arg())) * 0.0174533f;
        else if (k == "--ds") ds = float(std::atof(arg()));
        else if (k == "--da") da = float(std::atof(arg())) * 0.0174533f;
        else if (k == "--view") view = std::atoi(arg());   // 1 the field, 2 the stress
        else if (k == "--film") filmFile = arg();
        else if (k == "--cut") a.cut = std::atoi(arg());
        else if (k == "--cutat") a.cutAt = float(std::atof(arg()));
        else if (k == "--guided") guided = true;   // the sequence's own eye at this place in it
        else if (k == "--frames") frames = std::atoi(arg());
        else if (k == "--size") {
            if (std::sscanf(arg(), "%dx%d", &a.width, &a.height) != 2) return 2;
        }
    }
    std::error_code ec;
    std::filesystem::create_directories(std::filesystem::path(out).parent_path(), ec);
    a.loadConfig();
    std::string err;
    const double t0 = nowMs();
    if (!a.initRenderer(err)) {
        std::fprintf(stderr, "%s\n", err.c_str());
        return 1;
    }
    const double t1 = nowMs();
    if (!a.loadParts(err)) {
        std::fprintf(stderr, "%s\n", err.c_str());
        return 1;
    }
    a.applyLook();
    a.loadPhysics();
    a.R.params.view = view;
    a.pose(s, angle, true);
    a.bakeRoom();
    const double t2 = nowMs();
    std::printf("%s\nprogram %.0f ms, parcalar ve salon %.0f ms\n", a.summary().c_str(), t1 - t0, t2 - t1);
    if (guided) a.seq.view(s, eye, at);
    a.carShown = std::clamp(1.0f - s, 0.0f, 1.0f);
    if (!filmFile.empty()) {
        setPNGCompression(1);
        const int r = film(a, filmFile, out);
        a.release();
        return r;
    }
    a.cam.eye = eye;
    a.cam.fovY = fov;
    a.cam.lookAt(at);
    if (passes > 0) {
        // the converged picture: `passes` passes added up
        const int per = a.R.params.spp;
        for (int k = 0; k < passes; ++k) {
            a.R.params.accumulated = k * per;
            a.render(0.0f);
        }
        std::printf("yakinsamis: %d gecis x %d ornek, gecis basina %.1f ms, bozuk %u\n", passes, per, a.R.renderMs, a.R.badSamples);
        a.save(out);
    } else {
        if (!a.setDlss(true)) {
            std::fprintf(stderr, "DLSS: %s\n", a.R.dlssError.c_str());
            return 1;
        }
        double sum = 0, sumD = 0;
        unsigned int bad = 0;
        const int n = std::max(dlss, 1);
        for (int k = 0; k < n; ++k) {
            a.pose(s, angle);
            a.render(1.0f / 60.0f);
            if (k >= n / 2) sum += a.R.renderMs, sumD += a.R.dlssMs;
            bad += a.R.badSamples;
        }
        std::printf("canli yol: %d kare, isin %.1f ms, DLSS %.1f ms, ekran %.1f ms, bozuk %u\n", n, sum / (n - n / 2), sumD / (n - n / 2), a.R.displayMs, bad);
        a.save(out);
        // the eye moving: a row of frames for the flicker tools
        for (int k = 0; k < frames; ++k) {
            a.cam.eye += move;
            s += ds;
            angle += da;
            a.pose(s, angle);
            a.render(1.0f / 60.0f);
            char b[64];
            std::snprintf(b, sizeof(b), "_%03d", k);
            a.save(out + b);
        }
    }
    a.release();
    return 0;
}
