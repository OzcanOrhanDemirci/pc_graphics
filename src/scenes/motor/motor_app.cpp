#include "scenes/motor/motor_app.h"

#include "core/image_io.h"
#include "scenes/motor/motor_map.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <sstream>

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
    if (!seq.load(sequenceFile.empty() ? root + "/scenes/motor_sequence.json" : sequenceFile, err)) return false;
    // the sign each slot carries its phase's current with
    std::vector<float> belts;
    {
        Json w;
        std::string e;
        if (Json::load(root + "/assets/motor/gen/winding.json", w, &e))
            for (const Json& b : w["belts"].items) belts.push_back(float(b["sign"].number(1.0)));
    }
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
            for (int i = 0; i < std::clamp(cfg.i("fan.sheets", 16), 1, 400); ++i) p.places.push_back(translation34(make_float3(0, 0, 70.0f - 0.28f * float(i + 1))));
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
                if (p.id == "rotor_pack") i.how |= MI_BARREL;
                i.role = p.id.rfind("magnet", 0) == 0 ? 3 : 2;
                i.skew = (float(pack) - 1.5f) * 1.875f * 0.0174533f;
                i.field = mulMat(rotation34(make_float3(0, 0, 1), -i.skew, make_float3(0, 0, 0)), at);
            }
            const Json& ph = p.meta["phase"];
            const std::string n = ph.type == Json::Type::String ? ph.text() : c < ph.items.size() ? ph[c].text() : "";
            if ((p.group == "winding" || p.group == "welds") && !n.empty()) {
                i.role = 4;
                i.phase = n.find('V') != std::string::npos ? 1 : n.find('W') != std::string::npos ? 2 : 0;
                i.sense = 1.0f;                                       // (a lead: into the motor)
                // which way its slot carries the phase's current (the belts of winding.py): +U -W +V -U +W -V round the bore
                const auto belt = [&](int slot) { return slot >= 0 && slot < int(belts.size()) ? belts[size_t(slot)] : 1.0f; };
                const Json &slots = p.meta["slots"], &layers = p.meta["layers"], &rows = p.meta["rows"];
                if (p.id.compare(0, 4, "pin_") == 0 && c < slots.items.size()) {
                    i.sense = belt(int(slots[c].number(0)));
                    i.how |= MI_LEGS;
                } else if (p.id.compare(0, 5, "weld_") == 0 && c < rows.items.size() && c < layers.items.size()) {
                    // the bar on the side of the weld's own -x: outside when that axis points inwards. A leg is twisted by half its span
                    const bool inwards = at[0] * at[3] + at[4] * at[7] < 0.0f;
                    const int layer = int(layers[c][0].number(1)) + (inwards ? 1 : 0), leg = std::min(layer, 6), row = int(rows[c].number(0));
                    i.sense = belt((row + (leg % 2 ? 3 : 45)) % 48) * (layer > 6 ? -1.0f : 1.0f);
                    i.how |= MI_TIPS;
                }
            }
            // from the leads outwards the three phases stand side by side: U, V, W along the motor's x
            if (p.id == "phase_link") i.role = 5;
            if (p.id == "hv_cable") {
                i.role = 4;
                i.phase = at[3] < -10.0f ? 0 : at[3] > 10.0f ? 2 : 1;
                i.sense = 1.0f;
                i.how |= MI_ROD;
            }
            insts.push_back(i);
            instPart.push_back(int(good.size()));
            instCopy.push_back(int(c));
        }
        good.push_back(std::move(p));
    }
    parts = std::move(good);
    seq.link(parts);
    // the motor's own parts, as a parts list counts them: not the plinth, nor the copies that take a part's place while it is taken
    // apart, nor the weld seams; a stack by its sheets, and a mesh that holds several parts ("pieces": the three phase links) by those
    pieces = sheets = 0;
    for (const MotorPartInfo& q : parts) {
        if (q.world || q.group == "welds" || q.id == "stator_weld") continue;
        int in = int(q.meta["stack"]["count"].number(0));
        for (const Json& s : q.meta["stacks"].items) in += int(s["count"].number(0));
        for (size_t c = 0; c < q.places.size(); ++c) {
            bool hidden = false;
            seq.place(q, int(c), 0.0f, 0.0, hidden);
            if (hidden) continue;
            if (in > 0) sheets += in;
            else pieces += std::max(1, int(q.meta["pieces"].number(1)));
        }
    }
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
    R.words.exposure = std::exp2(cfg.f("exposure", 0.0f));
    R.words.share = cfg.f("words.lamps", 0.6f);
    p.ambient = cfg.v3("ambient", make_float3(0.1f, 0.1f, 0.1f));
    p.debug = cfg.i("debug", 0);
    p.roomLo = cfg.v3("room.lo", make_float3(-5000, 0, -3500));
    p.roomHi = cfg.v3("room.hi", make_float3(5000, 3400, 4400));
    const float3 walls = cfg.v3("room.walls", make_float3(0.12f, 0.12f, 0.12f));
    for (int k = 0; k < 6; ++k) p.roomAlbedo[k] = walls;
    p.roomAlbedo[2] = cfg.v3("room.floor", make_float3(0.2f, 0.2f, 0.2f));
    p.roomAlbedo[3] = cfg.v3("room.ceiling", walls);
    std::vector<MLight> ls;
    std::vector<std::string> names;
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
        names.push_back(n);
    }
    R.setLights(ls);
    lampNames = names;
    lampBase_ = R.words.lamps = ls;
    lampBaked_.assign(ls.size(), 1.0f);
    ambientBase_ = p.ambient;
}

void MotorApp::dim(float all, const std::vector<float>& each, bool bakeAnyway) {
    const auto light = [&](float k) {
        std::vector<MLight> l = lampBase_;
        for (size_t i = 0; i < l.size(); ++i) l[i].le = l[i].le * std::max(1e-4f, k * (i < each.size() ? each[i] : 1.0f));
        R.setLights(l);
    };
    bool other = bakeAnyway;
    for (size_t i = 0; i < lampBase_.size(); ++i)
        if (std::fabs((i < each.size() ? each[i] : 1.0f) - lampBaked_[i]) > 0.004f) other = true;
    if (other) {
        light(1.0f);
        bakeRoom();
        for (size_t i = 0; i < lampBase_.size(); ++i) lampBaked_[i] = i < each.size() ? each[i] : 1.0f;
    }
    light(all);
    R.params.roomGain = all;
    R.params.ambient = ambientBase_ * all;
}

// a track's channel at a frame: one value for the whole film, or one a frame (the last holds on)
static double laidNumber(const Json& v, int f, double none) {
    return v.type == Json::Type::Array && !v.items.empty() ? v[std::min(size_t(f), v.items.size() - 1)].number(none) : v.number(none);
}
static bool laidRow(const Json& v, int f, int m, float* to) {
    if (v.type != Json::Type::Array || v.items.empty()) return false;
    const Json& x = v[size_t(0)].type == Json::Type::Array ? v[std::min(size_t(f), v.items.size() - 1)] : v;
    if (int(x.items.size()) < m) return false;
    for (int i = 0; i < m; ++i) to[i] = float(x[size_t(i)].number());
    return true;
}

void MotorApp::say(const Json& channels, int f) {
    const Mat34 bench = translation34(make_float3(0, -benchDown, 0)), motor = mulMat(stand, toWorld_);
    for (size_t k = 0; k < R.words.all.size(); ++k) {
        const MotorWordInfo& o = R.words.all[k];
        MotorWordNow& w = R.words.now[k];
        w.show = 0.0f;
        if (!channels.has(o.id)) continue;
        const Json& c = channels[o.id];
        w.show = std::clamp(float(laidNumber(c["show"], f, 1.0)), 0.0f, 1.0f);
        w.reveal = std::clamp(float(laidNumber(c["reveal"], f, 1.0)), 0.0f, 1.0f);
        w.key = std::clamp(float(laidNumber(c["key"], f, 0.0)), 0.0f, 1.0f);
        w.light = std::max(0.0f, float(laidNumber(c["light"], f, o.light)));
        float v[12];
        Mat34 at = o.place;
        if (laidRow(c["place"], f, 12, v)) std::copy(v, v + 12, at.begin());
        w.place = o.in == "motor" ? mulMat(motor, at) : o.in == "bench" ? mulMat(bench, at) : at;
        w.color = laidRow(c["color"], f, 3, v) ? make_float3(v[0], v[1], v[2]) : o.color;
    }
}

void MotorApp::loadPhysics() {
    const std::string dir = root + "/assets/motor/gen/";
    Json::load(dir + "field.json", fieldInfo);
    Json::load(dir + "stress.json", stressInfo);
    checks.clear();
    for (const char* n : {"dogrulama", "dogrulama_isi", "dogrulama_verim", "dogrulama_titresim", "dogrulama_tutus"}) {
        Json c;
        if (Json::load(root + "/docs/motor/" + n + ".json", c) && !c["checks"].items.empty()) checks.push_back(std::move(c));
    }
    if (!hold.load(dir + "run_hold.json")) std::fprintf(stderr, "motor: run_hold.json yok ya da eksik\n");
    const size_t layer = size_t(30) * 512 * 512;
    for (const char* n : {"a000", "a100", "a200", "a300", "a400", "a500", "w120", "w180"}) {
        Load l;
        l.name = n;
        for (const Json& r : fieldInfo["files"].items)
            if (r["name"].text() == n) {
                l.amps = float(r["current_rms_A"].number());
                l.torque = float(r["torque_avg_Nm"].number());
                l.gamma = float(r["current_angle_deg"].number(50.0));
            }
        if (n[0] == 'w') l.rpm = 100.0f * float(std::atof(n + 1));   // the speed it is solved for, the field weakened
        const std::string f = dir + "field_" + n + ".bin";
        if (!std::filesystem::exists(f)) continue;
        for (int k = 0; k < 3; ++k) l.tex[k] = R.loadRaster(f, layer * size_t(k), 512, 512, 30);
        if (!l.tex[0]) continue;
        loads.push_back(l);
    }
    // the same at the points where the duties hold the motor (run_field.py)
    Json duties;
    if (Json::load(dir + "run_field.json", duties))
        for (const Json& r : duties["files"].items) {
            Load l;
            l.name = r["name"].text();
            l.amps = float(r["current_rms_A"].number());
            l.torque = float(r["torque_Nm"].number());
            l.rpm = float(r["rpm"].number());
            l.gamma = float(r["current_angle_deg"].number());
            l.own = true;
            const std::string f = dir + r["file"].text();
            if (!std::filesystem::exists(f)) continue;
            for (int k = 0; k < 3; ++k) l.tex[k] = R.loadRaster(f, layer * size_t(k), 512, 512, 30);
            if (l.tex[0]) loads.push_back(l);
        }
    loadNow = 0;
    for (size_t k = 0; k < loads.size(); ++k)
        if (loads[k].name == "a500") loadNow = loadShown = loadWas = int(k);
    R.params.stressFitTex = R.loadRaster(dir + "stress_t_fit.bin", 0, 512, 512, 0);
    R.params.stressTex = R.params.stressFitTex ? R.loadRaster(dir + "stress_t_18000.bin", 0, 512, 512, 0) : 0;
    if (!R.params.stressTex) {
        R.params.stressFitTex = 0;
        R.params.stressTex = R.loadRaster(dir + "stress_18000.bin", 0, 512, 512, 0);
    }
    MotorParams& p = R.params;
    for (int k = 0; k < 4; ++k) p.packSkew[k] = (float(k) - 1.5f) * 1.875f * 0.0174533f;

    // the motor at work: the car, the losses, the heat; each part takes its temperatures from its body in the network
    const auto rd = cfg.values.find("run.dir");   // (another folder: trying a computation out)
    if (!run.load(root, rd != cfg.values.end() ? rd->second + "/" : dir)) std::fprintf(stderr, "motor: at work without %s\n", run.missing.c_str());
    std::vector<MHeat> bodies;
    for (const RunHeat::Domain& d : run.heat.domains) {
        const auto scale = [](const std::vector<double>& x, int n) { return x.size() > 1 && x.back() > x.front() ? float((n - 1) / (x.back() - x.front())) : 0.0f; };
        bodies.push_back({float(d.r.front()), scale(d.r, MotorRenderer::kHeatW), float(d.z.front()), scale(d.z, MotorRenderer::kHeatH)});
    }
    R.setHeat(bodies);
    if (run.trembles()) {
        std::vector<float> v;
        float r[4];
        const int in = 144, out = 24;
        run.shapes(in, out, v, r);
        std::vector<float2> pairs(v.size() / 2);
        for (size_t i = 0; i < pairs.size(); ++i) pairs[i] = make_float2(v[2 * i], v[2 * i + 1]);
        R.setBend(pairs, in + out, run.modes());
        p.bendIn = in;
        p.bendR0 = r[0];
        p.bendRs = float(in - 1) / (r[1] - r[0]);
        p.bendJ = r[2];
        p.bendOs = float(out - 1) / std::max(r[3] - r[2], 1e-3f);
        // the largest any shape gets: how many of them this instant needs
        shapeMost_.assign(size_t(run.modes()), 0.0f);
        for (size_t i = 0; i < pairs.size(); ++i) {
            float& most = shapeMost_[i / (size_t(64) * size_t(in + out))];
            most = std::max(most, std::hypot(pairs[i].x, pairs[i].y));
        }
    }
    for (size_t i = 0; i < insts.size(); ++i) {
        const MotorPartInfo& part = parts[size_t(instPart[i])];
        insts[i].bends = !part.world && !seq.turns(instPart[i]);
        insts[i].outer = part.group != "stator" && part.group != "winding" && part.group != "welds" && part.id.rfind("oring_sleeve", 0) != 0;
    }
    for (size_t i = 0; i < insts.size(); ++i) insts[i].heat = run.heat.domainOf(parts[size_t(instPart[i])].id);
    warmTexels();
    std::string err;
    runningOf.assign(parts.size(), -1);
    if (Json::load(root + "/scenes/motor_running.json", running, &err)) {
        const std::vector<Json>& list = running["parts"].items.empty() ? running.items : running["parts"].items;
        for (size_t k = 0; k < parts.size(); ++k)
            for (size_t e = 0; e < list.size() && runningOf[k] < 0; ++e)
                for (const Json& rule : list[e]["part"].items) {
                    const std::string n = rule.text(), &id = parts[k].id;
                    if (n == id || (!n.empty() && n.back() == '*' && id.compare(0, n.size() - 1, n, 0, n.size() - 1) == 0)) {
                        runningOf[k] = int(e);
                        break;
                    }
                }
    }
}

// the network's temperatures, laid out evenly for the card: a layer a body
void MotorApp::warmTexels() {
    const int W = MotorRenderer::kHeatW, H = MotorRenderer::kHeatH;
    const auto& ds = run.heat.domains;
    if (ds.empty()) return;
    heatTexels_.resize(ds.size() * size_t(W) * H);
    const auto place = [](const std::vector<double>& x, int i, int n, size_t& k, double& f) {
        const double at = x.front() + (x.back() - x.front()) * i / double(n - 1);
        k = 0;
        while (k + 2 < x.size() && x[k + 1] <= at) ++k;
        f = x.size() > 1 ? std::clamp((at - x[k]) / std::max(1e-9, x[k + 1] - x[k]), 0.0, 1.0) : 0.0;
    };
    for (size_t d = 0; d < ds.size(); ++d) {
        const size_t nr = ds[d].r.size(), nz = ds[d].z.size();
        const double* T = run.heat.T.data() + ds[d].first;
        for (int j = 0; j < H; ++j) {
            size_t kz;
            double fz;
            place(ds[d].z, j, H, kz, fz);
            const size_t kz1 = std::min(kz + 1, nz - 1);
            for (int i = 0; i < W; ++i) {
                size_t kr;
                double fr;
                place(ds[d].r, i, W, kr, fr);
                const size_t kr1 = std::min(kr + 1, nr - 1);
                heatTexels_[(d * H + size_t(j)) * W + size_t(i)] =
                    float((T[kz * nr + kr] * (1 - fr) + T[kz * nr + kr1] * fr) * (1 - fz) + (T[kz1 * nr + kr] * (1 - fr) + T[kz1 * nr + kr1] * fr) * fz);
            }
        }
    }
    R.updateHeat(heatTexels_);
}

void MotorApp::work(float dt) {
    if (dt <= 0.0f) return;
    run.step(dt);
    // what shows on the metal: the light of the currents with the motor, its warmth as long as anything in it is still warm
    const MotorRun::Strain hot = run.hottest();
    const bool alive = working() || (hot.share > 0.0 && hot.value > run.restT() + 3.0);
    runShown += ((alive ? 1.0f : 0.0f) - runShown) * (1.0f - std::exp(-dt * 2.5f));
    if (runShown < 0.002f && !alive) runShown = 0.0f;
    heatAge_ += dt;
    if (heatAge_ > 0.05f) {
        heatAge_ = 0.0f;
        warmTexels();
    }
    loadFade = std::max(0.0f, loadFade - dt / 0.6f);
    const int before = loadShown;
    const bool flipped = flipShown;
    if (working()) {
        rpm = float(run.rpm());
        // the solved picture nearest to what the drive gives now (kept until another is clearly nearer)
        int best = loadShown;
        float least = 1e9f;
        // braking is the mirror picture of driving: the same current at the angle on the q axis's other side
        const bool back = run.braking();
        const float gamma = float(back ? 180.0 - run.gamma() : run.gamma());
        for (size_t k = 0; k < loads.size(); ++k) {
            const float d = std::fabs(loads[k].amps - float(run.amps())) / 500.0f + (loads[k].amps > 1.0f ? std::fabs(loads[k].gamma - gamma) / 180.0f : 0.0f) - (int(k) == loadShown ? 0.03f : 0.0f);
            if (d < least) {
                least = d;
                best = int(k);
            }
        }
        if ((best == loadShown && back == flipShown) || loadFade <= 0.0f) loadShown = best, flipShown = back;   // (one change at a time)
    } else loadShown = loadNow, flipShown = false;
    if (loadShown != before || flipShown != flipped) {
        loadWas = before;
        flipWas = flipped;
        loadFade = 1.0f;
    }
}

// a hatchback of no make, 4.5 m long, its driven front axle through the motor: the roof line and the belt line of both
// sides, the glass, four wheels with their spokes, the front pair turning with the motor through its gears. It comes towards
// +z: two stages of gears turn the wheels the way the rotor turns (the points below are measured from the rear axle)
void MotorApp::drawCar() {
    std::vector<MSeg> out;
    const MotorParams& p = R.params;
    const float glow = cfg.f("car.lines", 0.55f) * carShown;
    const bool pulls = p.view == 4 && cut == 1 && runShown > 0.05f && run.turning() && !apart_;
    if (glow > 0.002f || pulls) {
        const float3 warm = make_float3(1.0f, 0.66f, 0.40f), cool = make_float3(0.55f, 0.72f, 1.0f);
        const auto line = [&](float3 a, float3 b, float k, float px, float3 col) {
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
            s.color = col * (std::max(glow, 1e-3f) * k);
            out.push_back(s);
        };
        const auto seg = [&](float3 a, float3 b, float k, float px, float3 col) {
            a.z = -2800.0f - a.z;
            b.z = -2800.0f - b.z;
            line(a, b, k, px, col);
        };
        if (pulls) {
            // what the field pulls each tooth with at this instant: a needle ending at the tooth's tip, as long as the force
            const float perN = cfg.f("tremble.newton", 0.05f), H = cfg.f("axis.height", 1150.0f), x = cutAt + 0.4f, k = runShown / std::max(glow, 1e-3f);
            const auto at = [&](float r, float t, float ang) {
                const float3 q = make_float3(x, H + r * std::sin(ang) + t * std::cos(ang), -(r * std::cos(ang) - t * std::sin(ang)));
                return make_float3(stand[0] * q.x + stand[1] * q.y + stand[2] * q.z + stand[3], stand[4] * q.x + stand[5] * q.y + stand[6] * q.z + stand[7],
                                   stand[8] * q.x + stand[9] * q.y + stand[10] * q.z + stand[11]);
            };
            for (int i = 0; i < 48; ++i) {
                double fr, ft;
                if (!run.pull(i, fr, ft)) break;
                const float a = (3.75f + 7.5f * float(i)) * 0.0174533f, l = float(std::hypot(fr, ft)) * perN;
                if (l < 0.6f) continue;
                const float ur = float(fr / std::hypot(fr, ft)), ut = float(ft / std::hypot(fr, ft)), tip = 76.0f, head = std::min(2.6f, 0.45f * l);
                const float3 white = make_float3(1.0f, 0.95f, 0.86f);
                line(at(tip - ur * l, -ut * l, a), at(tip, 0.0f, a), 1.5f * k, 2.6f, white);
                for (int s = -1; s <= 1; s += 2) line(at(tip - ur * head - ut * head * 0.5f * s, -ut * head + ur * head * 0.5f * s, a), at(tip, 0.0f, a), 1.5f * k, 2.4f, white);
            }
        }
        if (glow <= 0.002f) {
            R.setLines(out);
            return;
        }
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
            const bool driven = (k & 2) != 0;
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
            line(make_float3(side * 235.0f, 330, 0), make_float3(side * 905.0f, 330, 0), 1.0f, 2.6f, cool);
            for (int i = 0; i < 3; ++i) {
                // marks running outwards, as fast as the shaft turns
                float f = std::fmod(wheelAngle * 0.55f + i / 3.0f, 1.0f);
                if (f < 0) f += 1.0f;
                const float x = 235.0f + 640.0f * f;
                line(make_float3(side * x, 330, 0), make_float3(side * (x + 34.0f), 330, 0), 3.2f, 4.5f, cool);
            }
        }
    }
    R.setLines(out);
}

void MotorApp::bakeRoom() { R.bakeRoom(cfg.i("room.passes", 5)); }

float MotorApp::enlargement() const {
    if (enlarge > 0.0f) return enlarge;
    // millimetres seen for a swing of 0.05 um; in a section the teeth may come up to the rotor in the picture, not into it: the
    // 0.8 mm air gap is the most they move
    const float seen = cut ? cfg.f("tremble.cut", 0.46f) : apart_ ? cfg.f("tremble.apart", 0.55f) : cfg.f("tremble.closed", 0.60f);
    const float a = std::max(swing, 1e-5f), most = cfg.f("tremble.most", 20000.0f);
    const float mm = seen * std::pow(a / 0.05f, 0.4f);
    return std::min(most, (cut ? std::min(mm, 0.8f) : mm) / (a * 1e-3f));
}

// how far every cell of the ring stands off its place at this instant, and the bodies the eye may just miss
void MotorApp::tremble(bool jump) {
    MotorParams& p = R.params;
    const bool on = run.trembles() && !shapeMost_.empty() && run.turning() && p.view != 5;
    if (on) {
        // what trembles where the eye can see it: the housing's wall when it is shut, else the teeth and the stator's twist too
        const auto of = [&](const char* n) {
            const double v = run.value(n);
            return std::isfinite(v) ? float(std::fabs(v)) : 0.0f;
        };
        const float each[] = {of("vib.housing"), std::max(of("vib.tooth_tangential"), of("vib.tooth_radial")), of("vib.sleeve"), of("vib.stator_twist_um")};
        float a = each[0];
        swingOf = 0;
        for (int k = 0; k < 4; ++k) {
            swings[k] += (each[k] - swings[k]) * (jump ? 1.0f : 0.15f);
            if ((cut || apart_) && each[k] > a) a = each[k], swingOf = k;
        }
        swing += (a - swing) * (jump ? 1.0f : 0.15f);
    }
    const float want = on ? enlargement() : 0.0f;
    enlarged += (want - enlarged) * (jump ? 1.0f : 0.12f);
    if (std::fabs(want - enlarged) < 0.002f * std::max(want, 1.0f)) enlarged = want;
    std::memcpy(p.bendLast, p.bend, sizeof(p.bend));
    p.bendScaleLast = p.bendScale;
    p.bendScale = enlarged * 1e-3f;
    p.nBend = 0;
    if (on) {
        run.sway(p.bend, MT_MODES);
        // the shapes stand in the order of their weight: those that no longer show are left out
        float all = 0.0f, left = 0.0f, w[MT_MODES] = {};
        for (int m = 0; m < run.modes(); ++m) {
            for (int c = 0; c < MT_CELLS; ++c) w[m] = std::max(w[m], std::fabs(p.bend[c * MT_MODES + m]));
            all += w[m] *= shapeMost_[size_t(m)];
        }
        p.nBend = run.modes();
        while (p.nBend > 1 && left + w[p.nBend - 1] < 0.02f * all) left += w[--p.nBend];
    }
    if (jump) {
        std::memcpy(p.bendLast, p.bend, sizeof(p.bend));
        p.bendScaleLast = p.bendScale;
    }
    p.bendZ0 = 66.0f;
    p.bendZ1 = 112.0f;
    // the colours' ends in round steps, kept until the swing has clearly left them
    static const float steps[] = {0.005f, 0.01f, 0.02f, 0.05f, 0.1f, 0.2f, 0.5f, 1.0f, 2.0f, 5.0f, 10.0f};
    if (p.bendTop <= 0.0f || swing > p.bendTop || swing < 0.3f * p.bendTop)
        for (float s : steps) {
            p.bendTop = s;
            if (s >= 1.15f * swing) break;
        }
    p.nBodies = 0;
    struct Kind {
        const char* id;
        float z0, z1, r0, r1;
        int outer;
    };
    static const Kind kinds[] = {{"housing", -116, 116, 119.9f, 178, 1}, {"sleeve", -86, 86, 112, 124, 0}, {"stator_core", -72, 72, 106, 114, 0}, {"shield_de", 88, 128, 110, 142, 1}, {"shield_nde", -126, -88, 110, 142, 1}};
    for (const Kind& k : kinds)
        for (size_t i = 0; i < insts.size(); ++i)
            if (parts[size_t(instPart[i])].id == k.id && !insts[i].hidden && p.nBodies < MT_BODIES) {
                MBody& b = p.bodies[p.nBodies++];
                std::memcpy(b.to, insts[i].now.data(), sizeof(b.to));
                b.z0 = k.z0;
                b.z1 = k.z1;
                b.r0 = k.r0;
                b.r1 = k.r1;
                b.outer = k.outer;
                break;
            }
}

void MotorApp::pose(float u, double angle, bool jump) {
    for (size_t i = 0; i < insts.size(); ++i) {
        MotorInstance& x = insts[i];
        const MotorPartInfo& p = parts[size_t(instPart[i])];
        x.last = x.now;
        x.keyLast = x.key;
        if (!p.world) {
            bool hidden = false;
            x.now = mulMat(stand, mulMat(toWorld_, seq.place(p, instCopy[i], u, angle, hidden)));
            x.hidden = hidden;
            x.whole = cut == 3 && seq.turns(instPart[i]);
            if (R.keysOf(x.part) > 1) x.key = seq.shape(instPart[i], u) * float(R.keysOf(x.part) - 1);
        } else {
            x.now = p.places[size_t(instCopy[i])];
            x.hidden = benchDown > 0.0f && x.now[7] + p.hi.y - benchDown < 1.0f;
            x.now[7] -= benchDown;
        }
        if (jump) {
            x.last = x.now;
            x.keyLast = x.key;
        }
    }
    apart_ = u > seq.apartAt && u < seq.togetherAt;
    // the currents follow the rotor: four turns of theirs for one of its (four pole pairs), U, V, W a third apart; how far
    // ahead of the rotor's d axis they run is the operating point's own angle (field.json)
    MotorParams& p = R.params;
    p.rotorTurned = jump ? 0.0f : float(std::remainder(angle - angleWas_, 6.283185307179586));
    angleWas_ = angle;
    p.rotorAngle = float(std::remainder(angle, 6.283185307179586));
    const bool live = working();
    const Load* l = loadShown >= 0 && loadShown < int(loads.size()) ? &loads[size_t(loadShown)] : nullptr;
    // U's axis lies at 11.25 degrees: at the angle gamma from the q axis the phase leads by 45 degrees and gamma
    const double lead = (45.0 + (live ? run.gamma() : l ? double(l->gamma) : 45.0)) * 0.017453292519943295;
    const float amps = live ? float(run.amps()) / 500.0f : l ? l->amps / 500.0f : 1.0f;
    p.phaseLevel = live ? std::sqrt(std::clamp(amps, 0.0f, 1.0f)) : amps;   // (a cruise takes a tenth of the peak: still to be seen)
    for (int k = 0; k < 3; ++k) {
        const double at = 4.0 * angle + lead - 2.0943951023931953 * k;
        p.phaseNow[k] = float(std::cos(at));
        p.phaseWay[k] = float(std::sin(at)) * (1.0f - p.phaseSteady);
    }
    p.bandLen = cfg.f("run.band", 26.0f);
    p.bandWay = cfg.f("run.bandway", 15.0f);
    p.running = runShown;
    tremble(jump);
    p.ampLevel = live ? std::clamp(amps * 60.0f, 0.0f, 1.0f) * (0.30f + 0.70f * std::pow(std::clamp(amps, 0.0f, 1.0f), 0.8f)) : 0.0f;
    // the square of the current beats eight times a turn; past five beats a second of watching only its mean is shown
    const double beats = live ? 8.0 * run.rpm() / 60.0 / run.slowNow() : 0.0;
    p.phaseSteady = float(std::clamp((beats - 4.0) / 3.0, 0.0, 1.0));
    // the temperature's colours: from under the coolant to a top that belongs to the road, so that a motor at its ease is no less
    // readable than one at its limit, and on the same road a part's colour only ever tells its own warming (a top that followed
    // the hottest made the rest turn colder colours while the copper warmed). A motor still hotter than its road's top keeps it up
    p.heatLo = cfg.f("heat.lo", 50.0f);
    const double hot = std::max(run.value("T.winding_hot"), run.value("T.magnet_hot"));
    if (std::isfinite(hot)) {
        const float least = run.duty >= 0 && run.duty < int(run.duties.size()) ? float(run.duties[size_t(run.duty)].scaleTop) : 180.0f;
        heatTop_ = std::max(heatTop_, least);
        while (hot > heatTop_ - 1.0f && heatTop_ < 200.0f) heatTop_ += 20.0f;
        while (heatTop_ > least && hot < heatTop_ - 45.0f) heatTop_ -= 20.0f;
    }
    p.heatHi += ((cfg.f("heat.hi", 0.0f) > 0.0f ? cfg.f("heat.hi", 0.0f) : heatTop_) - p.heatHi) * (jump || p.heatHi <= 0.0f ? 1.0f : 0.05f);
    p.warmLo = cfg.f("warm.lo", 68.0f);
    p.warmHi = cfg.f("warm.hi", 165.0f);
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
    const float3 r = normalize(cross(f, up));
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
    p.nCut = cut == 3 ? 2 : 1;
    // (beside a section and its colours a lamp would be the brightest thing there is to look at)
    const float lamp = (p.view > 0 || (scan && scanView > 0)) && (cut == 1 || cut == 2) ? cfg.f("lamp.section", 0.012f) : 1.0f;
    p.lampSeen = havePrev_ ? p.lampSeen + (lamp - p.lampSeen) * (1.0f - std::exp(-dt * 5.0f)) : lamp;
    if (lampLook >= 0.0f) p.lampSeen = lampLook;
    p.fieldOwn = cfg.f("field.own", 0.0f) > 0.5f ? 1 : 0;
    p.fieldGain = fieldGain;
    p.fieldOver = fieldOver;
    for (int k = 0; k < MT_RAMP; ++k) p.fieldRamp[k] = cfg.v3("field.ramp" + std::to_string(k), make_float3(1, 1, 1) * (float(k) / (MT_RAMP - 1)));
    p.ground = ground;
    p.groundGain = groundGain;
    p.groundHi = cfg.v3("ground.hi", make_float3(0.030f, 0.033f, 0.039f));
    p.groundLo = cfg.v3("ground.lo", make_float3(0.0022f, 0.0024f, 0.0028f));
    p.groundAt = cfg.f("ground.at", 200.0f) * 0.0174533f;
    const float3 mid = cfg.v3("ground.mid", make_float3(0.0f, 0.32f, 0.0f));
    p.groundMid = make_float2(mid.x, mid.y);
    p.groundReach = cfg.v3("ground.reach", make_float3(1.5f, 1.0f, 0.55f));
    p.cutN[0] = cut == 1 ? make_float3(1, 0, 0) : make_float3(0, 0, 1);
    p.cutD[0] = cutAt;
    if (cut == 3) {
        // between two half planes from the axis, measured from the front upwards: it opens downwards from the top one
        const float a1 = cfg.f("quarter.top", 90.0f) * 0.0174533f, a0 = a1 - (a1 - cfg.f("quarter.low", -15.0f) * 0.0174533f) * std::clamp(quarter, 0.001f, 1.0f), y = cfg.f("axis.height", 1150.0f);
        p.cutN[0] = make_float3(0.0f, std::cos(a0), -std::sin(a0));
        p.cutN[1] = make_float3(0.0f, -std::cos(a1), std::sin(a1));
        for (int k = 0; k < 2; ++k) p.cutD[k] = p.cutN[k].y * y;
    }
    for (int k = 0; k < p.nCut; ++k) {   // the section goes with the motor
        const float3 n = p.cutN[k];
        p.cutN[k] = make_float3(stand[0] * n.x + stand[1] * n.y + stand[2] * n.z, stand[4] * n.x + stand[5] * n.y + stand[6] * n.z, stand[8] * n.x + stand[9] * n.y + stand[10] * n.z);
        p.cutD[k] += p.cutN[k].x * stand[3] + p.cutN[k].y * stand[7] + p.cutN[k].z * stand[11];
    }
    p.scanOn = scan ? 1 : 0;
    p.view2 = scanView;
    p.scanN = scanN;
    p.scanD = scanD;
    p.scanLine = scanLine;
    p.hold = p.view == 5 && hold.ok() && cut == 1 ? 1 : 0;
    p.axisAt = make_float3(0.0f, cfg.f("axis.height", 1150.0f), 0.0f);
    for (int k = 0; k < 2; ++k) {
        const float now = hold.angle(k);
        p.holdWas[k] = havePrev_ ? p.holdNow[k] : now;
        p.holdNow[k] = now;
        p.holdMark[k] = MotorHold::kMark[k];
    }
    p.bTop = cfg.f("field.top", 2.1f);
    p.sTop = cfg.f("stress.top", 450.0f);
    p.lineStep = cfg.f("field.lines", 2.2f);
    p.stressScale = (rpm / 18000.0f) * (rpm / 18000.0f);
    for (int k = 0; k < 3; ++k) p.fieldTex[k] = loadShown >= 0 && loadShown < int(loads.size()) ? loads[size_t(loadShown)].tex[k] : 0;
    for (int k = 0; k < 3; ++k) p.fieldWas[k] = loadFade > 0.0f && loadWas >= 0 && loadWas < int(loads.size()) ? loads[size_t(loadWas)].tex[k] : 0;
    p.fieldMix = loadFade * loadFade * (3.0f - 2.0f * loadFade);
    p.fieldFlip = flipShown ? 1 : 0;
    p.fieldFlipWas = flipWas ? 1 : 0;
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
// what the motor does in a frame, for the words under the picture
static void tell(std::ofstream& to, const MotorApp& a, int frame, int shot, double now, double u) {
    to << "{\"frame\": " << frame << ", \"shot\": " << shot << ", \"t\": " << now << ", \"u\": " << u << ", \"kmh\": " << a.run.kmh() << ", \"rpm\": " << a.run.rpm() << ", \"torque\": " << a.run.torque()
       << ", \"kW\": " << a.run.value("kW") << ", \"loss\": " << a.run.value("loss") << ", \"amps\": " << a.run.amps() << ", \"winding\": " << a.run.value("T.winding_hot") << ", \"magnet\": " << a.run.value("T.magnet_hot")
       << ", \"slow\": " << a.run.slowNow() << ", \"rate\": " << a.run.rate() << ", \"cut_back\": " << (a.run.cutBack() ? 1 : 0) << ", \"on\": " << (a.run.on() ? 1 : 0) << ", \"enlarged\": " << a.enlarged << ", \"swing\": " << a.swing
       << ", \"swing_of\": " << a.swingOf << ", \"heat_lo\": " << a.R.params.heatLo << ", \"heat_hi\": " << a.R.params.heatHi << ", \"angle\": " << a.run.angle() << "}\n";
}

// a film from the live path: shots in a JSON file, each with where the wheel, the eye and the rotor go; frames as PNG.
// DUR (a file beside the frames) stops it between two of them; frames already there are kept. every > 1: a look at it, only
// each so many-th frame drawn (from a history of its own) while time goes on in the others
static int film(MotorApp& a, const std::string& file, const std::string& out, int every) {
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
    // an even pace, gathered over the first tenth of the way and lost over the last
    auto even = [](float x) {
        const float g = 0.1f, v = 1.0f / (1.0f - g);
        return x < g ? 0.5f * v * x * x / g : x > 1.0f - g ? 1.0f - 0.5f * v * (1.0f - x) * (1.0f - x) / g : v * (x - 0.5f * g);
    };
    float3 follow[4] = {};   // the led eye and what it looks at, and how fast both move: a spring, for the sequence's own leaps are the wheel's
    if (!a.setDlss(true)) return 1;
    a.R.params.spp = j["spp"].type == Json::Type::Number ? int(j["spp"].number()) : 16;
    int frame = 0, shot = 0;
    double angle = 0.0;
    std::ofstream told(out + "/sayilar.jsonl");   // what the motor does in each frame, for the words under the picture
    for (const Json& s : j["shots"].items) {
        // the motor at work in a shot: `duty` its road; `since` the seconds of watching already behind it, from cold; `press`
        // the moments, seconds into the shot, at which the button is pressed; `slow` how many times slowed, one number or two.
        // Without `duty` and `since` it goes on from the shot before
        for (size_t k = 0; k < a.run.duties.size(); ++k)
            if (a.run.duties[k].id == s["duty"].text()) a.run.take(int(k));
        const auto pair = [&](const char* k, double none, double& v0, double& v1) {
            const Json& v = s[k];
            v0 = v.type == Json::Type::Array ? v[size_t(0)].number(none) : v.number(none);
            v1 = v.type == Json::Type::Array ? v[size_t(1)].number(v0) : v0;
        };
        double slow0, slow1, open0, open1, in0, in1, from, to;
        pair("slow", a.run.slow, slow0, slow1);
        pair("quarter", 1.0, open0, open1);         // how far the quarter stands open, and between which seconds it moves
        pair("quarter_in", 0.0, in0, in1);
        pair("u_in", 0.0, from, to);                // between which seconds the parts move, at an even pace; without it over the whole shot
        if (s.has("since")) {
            a.run.stop();
            a.run.reset();
            a.run.slow = slow0;
            a.runShown = 0.0f;
            const int before = int(s["since"].number(0.0) * 60.0);
            if (before > 0) a.run.start();
            for (int k = 0; k < before; ++k) a.work(1.0f / 60.0f);
        }
        std::vector<double> presses;
        if (s["press"].type == Json::Type::Number) presses.push_back(s["press"].number());
        for (const Json& v : s["press"].items) presses.push_back(v.number());
        const int n = std::max(1, int(s["seconds"].number(4.0) * fps + 0.5));
        const auto& eyes = s["eye"].items;
        const auto& ats = s["at"].items;
        const float u0 = float(s["u"][size_t(0)].number()), u1 = float(s["u"][size_t(1)].number(u0));
        const float f0 = s.has("fov") ? float(s["fov"][size_t(0)].number(34)) : 34.0f, f1 = s.has("fov") ? float(s["fov"][size_t(1)].number(34)) : 34.0f;
        const float run = float(s["run"].number(0.0));
        a.R.params.view = int(s["view"].number(0));
        a.cut = int(s["cut"].number(0));
        const bool want3 = a.cut == 3;
        const float c0 = float(s["cut_at"][size_t(0)].number(17.5)), c1 = float(s["cut_at"][size_t(1)].number(c0));
        a.R.dlssFrame.reset = true;
        a.restartHistory();
        const int warm = 10;   // the history gathered before the first frame counts
        for (int k = -warm; k < n; ++k) {
            const float x = n > 1 ? float(std::max(k, 0)) / float(n - 1) : 0.0f, e = s["linear"].flag ? x : soft(x);
            const float at = e * float(eyes.size() - 1);
            const size_t i = std::min(size_t(at), eyes.size() > 1 ? eyes.size() - 2 : 0), i2 = std::min(i + 1, eyes.size() - 1);
            const float t = at - float(i);
            // through its stations on one smooth curve (Catmull and Rom's): no kink at a station
            const auto along = [&](const std::vector<Json>& p) {
                const auto q = [&](int m) { return v3(p[size_t(std::clamp(m, 0, int(p.size()) - 1))]); };
                const float3 p0 = q(int(i) - 1), p1 = q(int(i)), p2 = q(int(i2)), p3 = q(int(i2) + 1);
                return (p1 * 2.0f + (p2 - p0) * t + (p0 * 2.0f - p1 * 5.0f + p2 * 4.0f - p3) * (t * t) + (p1 * 3.0f - p0 - p2 * 3.0f + p3) * (t * t * t)) * 0.5f;
            };
            a.cam.eye = along(eyes);
            a.cam.lookAt(along(ats));
            a.cam.fovY = f0 + (f1 - f0) * e;
            a.cutAt = c0 + (c1 - c0) * e;
            const double now = std::max(k, 0) / fps;
            const float u = u0 + (u1 - u0) * (to > from ? even(float(std::clamp((now - from) / (to - from), 0.0, 1.0))) : e);
            if (s["guided"].flag) {   // the take-apart's own eye at this place in it
                float3 want[2];
                a.seq.view(u, want[0], want[1]);
                for (int m = 0; m < 2; ++m) {
                    if (k <= 0) follow[m] = want[m], follow[m + 2] = make_float3(0, 0, 0);
                    const float w = 4.2f, h = 1.0f / float(fps);
                    follow[m + 2] = follow[m + 2] + ((want[m] - follow[m]) * (w * w) - follow[m + 2] * (2.0f * w)) * h;
                    follow[m] = follow[m] + follow[m + 2] * h;
                }
                a.cam.eye = follow[0];
                a.cam.lookAt(follow[1]);
            }
            if (k >= 0) {
                for (double& p : presses)
                    if (now >= p) {
                        if (a.run.on()) a.run.stop();
                        else a.run.start();
                        p = 1e9;
                    }
                a.run.slow = slow0 * std::pow(slow1 / slow0, double(e));
                const double was = a.run.angle();
                a.work(1.0f / float(fps));
                angle += run / fps + std::max(0.0, a.run.angle() - was);
            }
            if (want3) {
                const double w = in1 > in0 ? std::clamp((now - in0) / (in1 - in0), 0.0, 1.0) : 1.0;
                a.quarter = float(open0 + (open1 - open0) * w * w * (3.0 - 2.0 * w));
                a.cut = a.quarter > 0.002f ? 3 : 0;
            }
            a.wheelAngle = float(angle / 9.0);
            a.carShown = std::clamp(1.0f - u * 0.8f, 0.0f, 1.0f);
            a.pose(u, angle, k == -warm);
            char b[32];
            std::snprintf(b, sizeof(b), "/kare_%05d", frame);
            if (every > 1) {
                if (k < 0) continue;
                if (frame % every) {
                    ++frame;
                    continue;
                }
                a.pose(u, angle, true);
                a.R.dlssFrame.reset = true;
                a.restartHistory();
                for (int h = 0; h < warm; ++h) a.render(1.0f / float(fps));
            }
            a.render(1.0f / float(fps));
            if (k < 0) continue;
            a.save(out + b);
            tell(told, a, frame, shot, now, u);
            ++frame;
            if (fs::exists(out + "/DUR")) {
                std::printf("durduruldu: %d kare\n", frame);
                return 0;
            }
        }
        std::printf("cekim bitti: %d kare\n", frame);
        ++shot;
    }
    return 0;
}

// a film laid down frame by frame (--track): where the eye is, how the motor stands, how fast its turning is seen and what the metal
// shows are worked out elsewhere and stand in the file for every frame; here they are only obeyed. A channel is one value for the
// whole film or one a frame. from, to: only those frames, all before them lived through without a picture; only: single frames
// as stills, each held until its history has settled
struct TrackAsk {
    std::string out;
    int from = 0, to = 1 << 30;
    std::vector<int> only;
    int hold = 40;
    bool blind = false;   // no pictures at all: the numbers alone, for checking a track without the card's time
};
static int track(MotorApp& a, const Json& j, const TrackAsk& ask) {
    namespace fs = std::filesystem;
    fs::create_directories(ask.out);
    const double fps = j["fps"].number(60.0), pi2 = 6.283185307179586;
    const Json& ch = j["channels"];
    const int n = int(j["frames"].number(1));
    const auto num = [&](const std::string& k, int f, double none) { return laidNumber(ch[k], f, none); };
    const auto row = [&](const std::string& k, int f, int m, float* to) { return laidRow(ch[k], f, m, to); };
    if (!a.setDlss(true)) return 1;
    a.R.params.spp = int(j["spp"].number(6));
    const int warm = 10, first = ask.only.empty() ? std::max(0, ask.from) : 0, last = ask.only.empty() ? std::min(n, ask.to) - 1 : *std::max_element(ask.only.begin(), ask.only.end());
    std::ofstream told(ask.out + "/sayilar" + (first > 0 ? "_" + std::to_string(first) : ask.only.empty() ? "" : "_tek") + ".jsonl");
    double angle = 0.0;
    bool begun = false;
    int drawn = 0;
    for (int f = 0; f <= last; ++f) {
        // the motor's own life goes on in every frame, drawn or not
        bool bake = false;
        for (const Json& e : j["events"].items) {
            if (int(e["frame"].number(-1)) != f) continue;
            for (size_t k = 0; k < a.run.duties.size(); ++k)
                if (a.run.duties[k].id == e["duty"].text()) a.run.take(int(k));
            if (e.has("since")) {
                a.run.stop();
                a.run.reset();
                a.runShown = 0.0f;
                const int before = int(e["since"].number() * 60.0);
                if (before > 0) a.run.start();
                for (int k = 0; k < before; ++k) a.work(1.0f / 60.0f);
            }
            if (e["cold"].flag) a.run.cool(), a.work(1.0f / 60.0f);   // at its speed and load, but as cold as before the start
            a.runShown = float(e["shown"].number(a.runShown));        // (a reset takes the light out of the wires: here it may stay)
            const std::string what = e["do"].text();
            if (what == "start" && !a.run.on()) a.run.start();
            if (what == "stop" && a.run.on()) a.run.stop();
            if (what == "rest") a.run.stop(), a.run.reset();   // at rest and cool at once: the film leaves the braking out
            bake = bake || what == "bake";
        }
        const double turns = num("turns", f, 0.0);
        // `pace`: how many times true the motor's own life runs (speed, load, warmth), 0: it is held as it is. Its turning is `turns` alone
        a.run.slow = turns > 1e-6 ? std::max(1.0, a.run.rpm() / 60.0 / turns) : 1e6;
        for (double left = num("pace", f, 1.0) / fps; left > 1e-6; left -= 1.0 / 60.0) a.work(float(std::min(left, 1.0 / 60.0)));
        angle = std::fmod(angle + pi2 * turns / fps, pi2 * 9000.0);
        a.run.show(angle, turns > 1e-6 ? std::max(1.0, a.run.rpm() / 60.0 / turns) : 1e6);
        a.wheelAngle = float(angle / 9.0);
        const float stress = float(num("stress_rpm", f, 0.0));
        if (stress > 0.0f) a.rpm = stress;
        const bool still = !ask.only.empty(), wanted = still ? std::find(ask.only.begin(), ask.only.end(), f) != ask.only.end() : f >= first;
        const float u = float(num("u", f, 0.0));
        if (ask.blind) {
            tell(told, a, f, 0, f / fps, u);
            continue;
        }
        if (still ? !wanted : f < first - warm) continue;

        float v[12];
        if (row("eye", f, 3, v)) a.cam.eye = make_float3(v[0], v[1], v[2]);
        if (row("at", f, 3, v)) a.cam.lookAt(make_float3(v[0], v[1], v[2]));
        if (row("up", f, 3, v)) a.up = make_float3(v[0], v[1], v[2]);
        a.cam.fovY = float(num("fov", f, 34.0));
        a.stand = identity34();
        if (row("motor", f, 12, v)) std::copy(v, v + 12, a.stand.begin());
        a.benchDown = float(num("bench", f, 0.0));
        a.carShown = std::clamp(float(num("car", f, 1.0)), 0.0f, 1.0f);
        a.R.params.view = int(num("view", f, 0.0));
        a.cut = int(num("cut", f, 0.0));
        a.cutAt = float(num("cut_at", f, 17.5));
        a.quarter = float(num("quarter", f, 1.0));
        if (a.cut == 3 && a.quarter <= 0.002f) a.cut = 0;
        a.scan = row("scan", f, 4, v) && num("scan_on", f, 1.0) > 0.5;
        a.scanView = int(num("view2", f, 0.0));
        a.scanN = make_float3(v[0], v[1], v[2]);
        a.scanD = v[3];
        a.scanLine = float(num("scan_line", f, 1.0));
        a.exposureEv = float(num("exposure", f, 0.0));
        a.lampLook = float(num("lamp_seen", f, -1.0));
        a.ground = std::clamp(float(num("ground", f, 0.0)), 0.0f, 1.0f);
        a.groundGain = std::max(0.0f, float(num("ground_gain", f, 1.0)));
        a.fieldGain = std::max(0.0f, float(num("field_gain", f, 1.0)));
        a.fieldOver = std::clamp(float(num("field_over", f, 1.0)), 0.0f, 1.0f);
        if (a.R.params.view == 5 && row("hold", f, 2, v)) a.hold.at(int(v[0]), v[1]);
        const bool cutIn = !begun || still || num("jump", f, 0.0) > 0.5;   // jump: a cut in the film, no history across it
        a.pose(u, angle, cutIn);
        std::vector<float> each;
        for (const std::string& l : a.lampNames) each.push_back(float(num("lamp." + l, f, 1.0)));
        a.dim(float(num("lamps", f, 1.0)), each, bake);
        a.say(j["words"]["channels"], f);
        a.R.wordsSeen = false;   // (only a frame that is kept has them laid over it)
        if (cutIn) {
            a.R.dlssFrame.reset = true;
            a.restartHistory();
            for (int k = 0; k < (still ? ask.hold : begun ? warm : 0); ++k) a.render(1.0f / float(fps));
        }
        begun = true;
        a.R.wordsSeen = wanted;
        a.render(1.0f / float(fps));
        if (!wanted) continue;
        char b[32];
        std::snprintf(b, sizeof(b), "/kare_%05d", f);
        a.save(ask.out + b);
        tell(told, a, f, 0, f / fps, u);
        ++drawn;
        if (fs::exists(ask.out + "/DUR")) {
            std::printf("durduruldu: %d kare\n", drawn);
            return 0;
        }
    }
    std::printf("cekim bitti: %d kare, isin %.1f ms, DLSS %.1f ms", drawn, a.R.renderMs, a.R.dlssMs);
    if (a.R.words.on()) std::printf(", yazi %.1f ms", a.R.wordMs);
    std::printf("\n");
    return 0;
}

// the map of efficiency without a card: its best place, the roads on it, what the heat lets it hold for ever
static int testMap(const std::string& root) {
    MotorRun r;
    r.load(root, root + "/assets/motor/gen/");
    MotorMap m;
    const auto t0 = std::chrono::steady_clock::now();
    m.make(r);
    if (!m.ok()) {
        std::printf("no map: %s\n", r.missing.c_str());
        return 1;
    }
    std::printf("made in %.2f s; best %.2f %% at %.0f rpm, %.0f Nm\n", std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count(), m.best().eff, m.best().rpm, m.best().nm);
    for (const RunDuty& d : r.duties) {
        double rpm, nm, loss = 0.0;
        r.steadyPlace(d, rpm, nm);
        const double e = m.efficiency(rpm, nm, &loss), back = m.efficiency(rpm, -nm);
        std::printf("%-8s %6.0f rpm %6.1f Nm  %5.2f %%  loss %6.0f W  braking as hard %5.2f %%\n", d.id.c_str(), rpm, nm, e, loss, back);
    }
    std::printf("   rpm   most  held for ever (Nm, kW, by)          least  held braking\n");
    for (const MotorRun::Lasting& l : m.lasting())
        std::printf("%6.0f %6.1f %6.1f %6.1f %-12s %6.1f %6.1f %6.1f %-12s\n", l.rpm, m.most(l.rpm), l.nm[0], l.nm[0] * l.rpm / 9549.3, l.by[0].c_str(), m.least(l.rpm), l.nm[1], l.nm[1] * l.rpm / 9549.3,
                    l.by[1].c_str());
    return 0;
}

// the motor at work without a card: each duty from standing, what it asks and how warm it gets, on standard output
static int testRun(const std::string& root) {
    MotorRun r;
    r.load(root, root + "/assets/motor/gen/");
    if (!r.missing.empty()) std::printf("missing: %s\n", r.missing.c_str());
    const char* probes[] = {"winding_hot", "winding_slot", "winding_end_nde", "tooth", "yoke", "sleeve", "housing", "magnet_hot", "shaft", "bearing_de_inner", "bearing_nde_inner", "seal_lip", "coolant_out"};
    std::printf("at rest:");
    for (const char* p : probes) std::printf(" %s %.1f", p, r.value(std::string("T.") + p));
    std::printf("\n");
    for (size_t k = 0; k < r.duties.size(); ++k) {
        r.reset();
        r.take(int(k));
        double watched = 0.0, quiet = 0.0, reached = -1.0, least = 1e9, back = 0.0;
        std::printf("\n%s (%s)\n", r.duties[k].id.c_str(), r.duties[k].what[1].c_str());
        // as he meets it: it has stood for a while when the button is pressed (its clock must not have run ahead)
        for (int i = 0; i < 60 * 12; ++i) r.step(1.0 / 60.0);
        r.start();
        for (int i = 0; i < 60; ++i) {
            r.step(1.0 / 60.0);
            if (i == 5 || i == 29 || i == 59) std::printf("  %.1f s after the button: %.1f km/h, clock x%.2f\n", (i + 1) / 60.0, r.kmh(), r.rate());
        }
        const auto line = [&](const char* when) {
            std::printf("  %-10s seen %6.1f s, own %7.0f s x%4.1f  %6.0f rpm %6.1f Nm %6.1f kW %5.0f A g %5.1f  loss %6.0f W eff %5.2f %%  held %.2f %s | cooling %6.0f stored %6.0f sweeps %d\n             ", when, watched, r.time(), r.rate(), r.rpm(), r.torque(),
                        r.value("kW"), r.amps(), r.gamma(), r.value("loss"), r.value("eff"), r.heldBack(), r.heldBy().c_str(), r.heat.cooling, r.heat.stored, r.heat.sweeps);
            for (const char* p : probes) std::printf(" %s %.1f", p, r.value(std::string("T.") + p));
            const MotorRun::Strain w = r.worst();
            std::printf(" | %s %.0f of %.0f\n", w.id.c_str(), w.value, w.limit);
        };
        const double t0 = nowMs();
        int steps = 0;
        double nextLine = 2.0;
        while (watched < 400.0) {
            const double before = r.value("T.winding_hot"), rotor = r.value("T.magnet_hot"), at = r.time();
            r.step(1.0 / 60.0);
            ++steps;
            watched += 1.0 / 60.0;
            // a drive that cuts back falls once and stays: how much of its power it ever gives back
            if (r.heldBack() < 0.97) least = std::min(least, r.value("kW")), back = std::max(back, r.value("kW") - least);
            if (reached < 0.0 && r.steady() && r.time() > 1.0) {
                reached = r.time();
                line("arrived");
            }
            if (watched >= nextLine) {
                if (nextLine < 100.0) line("");
                nextLine *= 2.2;
            }
            const double h = std::max(1e-9, r.time() - at);
            const double d = std::max(std::fabs(r.value("T.winding_hot") - before), std::fabs(r.value("T.magnet_hot") - rotor)) / h;
            quiet = d < 1e-4 || !std::isfinite(d) ? quiet + 1.0 / 60.0 : 0.0;
            if (quiet > 3.0) break;
        }
        line("settled");
        std::printf("  %.3f ms a frame", (nowMs() - t0) / steps);
        if (least < 1e8) std::printf("; cut back to %.1f kW, at most %.1f kW given back on the way", least, back);
        std::printf("\n");
        r.stop();
        for (int i = 0; i < 60 * 40 && r.turning(); ++i) r.step(1.0 / 60.0);
        line("stopped");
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
    double angle = 0.0;
    float ds = 0.0f, da = 0.0f;
    std::string runWhat;
    float runFor = 0.0f, runSlow = 500.0f;
    bool runTest = false;
    float runOut = 0.0f;
    bool guided = false;
    int view = 0;
    std::string filmFile, trackFile;
    int filmEvery = 1;
    TrackAsk ask;
    Json laid;
    int holdWhat = 0;
    float holdAt = 0.0f;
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
        else if (k == "--hold") {                          // the hold's halves: 0 the torque turns round, 1 pulling away; seconds of watching
            if (std::sscanf(arg(), "%d,%f", &holdWhat, &holdAt) < 1) return 2;
            view = 5;
        }
        else if (k == "--film") filmFile = arg();
        else if (k == "--track") trackFile = arg();
        else if (k == "--from") ask.from = std::atoi(arg());
        else if (k == "--to") ask.to = std::atoi(arg());
        else if (k == "--blind") ask.blind = true;
        else if (k == "--only") {
            std::stringstream l(arg());
            for (std::string x; std::getline(l, x, ',');) ask.only.push_back(std::atoi(x.c_str()));
        }
        else if (k == "--film-every") filmEvery = std::max(1, std::atoi(arg()));
        else if (k == "--run") {
            // the motor at work: a duty, seconds of watching before the picture, how slow the turning is seen
            char id[64] = "";
            if (std::sscanf(arg(), "%63[^,],%f,%f", id, &runFor, &runSlow) < 1) return 2;
            runWhat = id;
        } else if (k == "--stopped") runOut = float(std::atof(arg()));   // .. then the button once more, this many seconds seen
        else if (k == "--run-test") runTest = true;
        else if (k == "--map-test") return testMap(a.root);
        else if (k == "--cut") a.cut = std::atoi(arg());
        else if (k == "--cutat") a.cutAt = float(std::atof(arg()));
        else if (k == "--guided") guided = true;   // the sequence's own eye at this place in it
        else if (k == "--frames") frames = std::atoi(arg());
        else if (k == "--size") {
            if (std::sscanf(arg(), "%dx%d", &a.width, &a.height) != 2) return 2;
        }
    }
    if (runTest) return testRun(a.root);
    std::error_code ec;
    std::filesystem::create_directories(std::filesystem::path(out).parent_path(), ec);
    a.loadConfig();
    std::string err;
    if (!trackFile.empty()) {
        if (!Json::load(trackFile, laid, &err)) {
            std::fprintf(stderr, "%s\n", err.c_str());
            return 1;
        }
        const auto beside = [&](const std::string& q) { return std::filesystem::path(q).is_absolute() ? q : (std::filesystem::path(trackFile).parent_path() / q).string(); };
        const std::string q = laid["sequence"].text(), w = laid["words"]["file"].text();
        if (!q.empty()) a.sequenceFile = beside(q);
        if (!w.empty() && !a.R.words.read(beside(w), err)) {
            std::fprintf(stderr, "%s\n", err.c_str());
            return 1;
        }
    }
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
    if (view == 5) a.hold.at(holdWhat, holdAt);
    if (!runWhat.empty()) {
        for (size_t k = 0; k < a.run.duties.size(); ++k)
            if (a.run.duties[k].id == runWhat) a.run.take(int(k));
        a.run.slow = runSlow;
        a.run.start();
        for (int k = 0; k < int(runFor * 60.0f); ++k) a.work(1.0f / 60.0f);
        if (runOut > 0.0f) a.run.stop();
        for (int k = 0; k < int(runOut * 60.0f); ++k) a.work(1.0f / 60.0f);
        angle = a.run.angle();
    }
    a.pose(s, angle, true);
    a.bakeRoom();
    const double t2 = nowMs();
    std::printf("%s\nprogram %.0f ms, parcalar ve salon %.0f ms\n", a.summary().c_str(), t1 - t0, t2 - t1);
    if (guided) a.seq.view(s, eye, at);
    a.carShown = std::clamp(1.0f - s, 0.0f, 1.0f);
    if (!trackFile.empty()) {
        setPNGCompression(1);
        ask.out = out;
        const int r = track(a, laid, ask);
        a.release();
        return r;
    }
    if (!filmFile.empty()) {
        setPNGCompression(1);
        const int r = film(a, filmFile, out, filmEvery);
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
            if (!runWhat.empty()) {
                a.work(1.0f / 60.0f);
                angle = a.run.angle();
                a.wheelAngle = float(angle / 9.0);
            }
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
            if (!runWhat.empty()) {
                a.work(1.0f / 60.0f);
                angle = a.run.angle();
            }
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
