// Scene 2 "Fener": the state of a run (the world, the light pipeline, the two fixed shots A and B, each baked once).
// Shared by the live scene in the application (fener_live.cpp) and the command-line tools (fener_app.cpp).
#pragma once
#include "core/image_io.h"
#include "scenes/fener/fener_renderer.h"
#include "scenes/orman/orman_assets.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <filesystem>
#include <sstream>
#include <string>
#include <vector>

#ifndef PROJECT_ROOT
#define PROJECT_ROOT "."
#endif

inline double fnow() {
    using namespace std::chrono;
    return duration<double>(steady_clock::now().time_since_epoch()).count();
}

struct FenerApp {
    FenerRenderer renderer;
    Config cfg;
    FenerScene scene;
    OrmanAssets trees;          // the modelled conifers (assets/fener/cc0), read once: F5 keeps them
    bool treesRead = false;
    std::string root = PROJECT_ROOT;
    unsigned int width = 2560, height = 1440;
    std::vector<std::string> overrides;
    int view = 0;
    float ev[2] = {3.34f, 3.50f};   // exposure of each shot (fixed: no eye adaptation)
    std::vector<uchar4> pixels;

    void loadConfig() {
        cfg = Config();
        cfg.load(root + "/scenes/fener.cfg");
        for (const auto& o : overrides) {
            const size_t eq = o.find('=');
            if (eq != std::string::npos) cfg.set(o.substr(0, eq), o.substr(eq + 1));
        }
    }
    // the fixed sampling; the reference of tools/kararlilik.py is the same method, finer (sampling(true))
    FenerSampling sampling(bool reference = false) const {
        FenerSampling s;
        const std::string k = reference ? "ref." : "bake.";
        s.S = unsigned(cfg.i(k + "s", reference ? 64 : 16));
        s.nv = unsigned(cfg.i(k + "nv", reference ? 1024 : 256));
        s.nm = unsigned(cfg.i(k + "nm", reference ? 4096 : 1024));
        s.nsky = unsigned(cfg.i(k + "nsky", reference ? 48 : 16));
        s.nwin = unsigned(cfg.i(k + "nwin", reference ? 48 : 16));
        s.nvm = unsigned(cfg.i(k + "nvm", reference ? 512 : 128));
        s.nmm = unsigned(cfg.i(k + "nmm", reference ? 1024 : 256));
        return s;
    }
    void applyConfig() {
        FenerParams& p = renderer.params();
        const float D2R = 3.14159265f / 180.0f;
        p.moonDir = normalize(cfg.v3("moon.dir", make_float3(-0.15f, 0.30f, 1.0f)));
        p.moonCosMax = std::cos(cfg.f("moon.radius_deg", 0.55f) * D2R);
        p.moonE = cfg.v3("moon.E", make_float3(0.040f, 0.046f, 0.056f));
        p.moonDisc = cfg.v3("moon.disc", make_float3(0.24f, 0.25f, 0.26f));
        p.lampI = cfg.f("lamp.I", 9.0e5f);
        p.beamW = cfg.f("lamp.beam_w_deg", 3.2f) * D2R;
        p.beamWv = cfg.f("lamp.beam_wv_deg", 3.5f) * D2R;
        p.beamTilt = cfg.f("lamp.beam_tilt_deg", -1.5f) * D2R;
        p.spillK = cfg.f("lamp.spill_k", 0.02f);
        p.spillWv = cfg.f("lamp.spill_wv_deg", 12.0f) * D2R;
        p.spillTilt = cfg.f("lamp.spill_tilt_deg", -15.0f) * D2R;
        p.lampLeak = cfg.f("lamp.leak", 900.0f);
        p.lampSurfK = cfg.f("lamp.surface_k", 0.15f);
        p.lampConeR = cfg.f("trees.lamp_radius", 0.75f);   // art: the lens, as a shadow ray's cone through a crown sees it
        p.lampGlassBase = cfg.f("lamp.glass_base", 0.5f);
        p.lampGlassK = cfg.f("lamp.glass_k", 60.0f);
        p.lampColor = cfg.v3("lamp.color", make_float3(1.0f, 0.97f, 0.92f));
        p.lampClear = cfg.f("lamp.clear_m", 2.7f);
        p.winRadiance = cfg.v3("window.radiance", make_float3(0.9f, 0.36f, 0.10f));
        p.fogRho0 = cfg.f("fog.rho0", 1.0f / 520.0f);
        p.fogH = cfg.f("fog.height", 55.0f);
        p.fogHaze = cfg.f("fog.haze", 1.0f / 22000.0f);
        p.fogHazeH = cfg.f("fog.haze_height", 2000.0f);
        p.mistDensity = cfg.f("mist.density", 0.0f);
        p.mistHeight = cfg.f("mist.height", 60.0f);
        p.mistTop = cfg.f("mist.top", 150.0f);
        p.mistTopVar = cfg.f("mist.top_var", 100.0f);
        p.mistR0 = cfg.f("mist.r0_km", 3.5f) * 1000.0f;
        p.mistR1 = cfg.f("mist.r1_km", 5.5f) * 1000.0f;
        p.mistNoise = cfg.f("mist.noise", 0.6f);
        p.mistScale = cfg.f("mist.scale", 900.0f);
        p.fogGround = cfg.f("fog.ground", 1.0f / 160.0f);
        p.fogGroundH = cfg.f("fog.ground_height", 7.0f);
        p.farAoM = cfg.f("far.ao_m", 1200.0f);
        p.farKeyDir = normalize(cfg.v3("far.key_dir", make_float3(0.0f, 1.0f, -0.6f)));
        p.farKeyK = cfg.f("far.key", 0.0f);
        p.farKeySoft = cfg.f("far.key_soft_deg", 8.0f) * D2R;
        p.farSnow = cfg.v3("mat.snow", make_float3(0.30f, 0.32f, 0.36f));
        p.snowFrom = cfg.f("snow.from", 600.0f);
        p.snowFade = cfg.f("snow.fade", 60.0f);
        p.snowVar = cfg.f("snow.var", 150.0f);
        p.snowScale = cfg.f("snow.scale", 700.0f);
        p.snowNy0 = cfg.f("snow.ny0", 0.55f);
        p.snowNy1 = cfg.f("snow.ny1", 0.75f);
        p.fogAmbient = cfg.v3("fog.ambient", make_float3(0.0025f, 0.0030f, 0.0035f));
        p.fogAmbientHalo = cfg.f("fog.halo", 0.25f);
        p.fogAmbientG = cfg.f("fog.halo_g", 0.75f);
        p.nightSky = cfg.v3("sky.night", make_float3(0.0010f, 0.0014f, 0.0022f));
        p.waterDeep = cfg.v3("water.deep", make_float3(0.0004f, 0.0008f, 0.0010f));
        p.moonGlintK = cfg.f("water.moon_glint", 13.0f);
        p.lampGlintK = cfg.f("water.lamp_glint", 2000.0f);
        p.waterFresnelPow = cfg.f("water.fresnel_pow", 1.0f);
        p.seaTailVar = cfg.f("sea.tail_var", 0.0005f);
        p.seaSlickScale = cfg.f("sea.slick_scale", 120.0f);
        p.seaSlickMin = cfg.f("sea.slick_min", 0.3f);
        p.seaSlickMax = cfg.f("sea.slick_max", 1.2f);
        p.mirrorRoughK = cfg.f("mirror.rough_k", 2.5f);
        p.volBeamScale = cfg.f("volume.beam_scale", 2.6f);
        p.volBeamCap = cfg.f("volume.beam_cap", 0.09f);
        p.volMoonScale = cfg.f("volume.moon_scale", 1.0f);
        p.moonAureole = cfg.f("moon.aureole", 0.0f);
        p.moonAureoleG = cfg.f("moon.aureole_g", 0.9f);
        p.beamPhaseG = cfg.f("volume.beam_g", 0.15f);
        p.beamPhaseHalo = cfg.f("volume.beam_halo", 0.15f);
        ev[0] = cfg.f("view.A.ev", 3.34f);
        ev[1] = cfg.f("view.B.ev", 3.50f);
        p.glowWideK = cfg.f("display.glow_wide", 0.05f);
        p.glowNarrowK = cfg.f("display.glow_narrow", 0.45f);
        p.glowThreshold = cfg.f("display.glow_threshold", 1.5f);
        p.vignette = cfg.f("display.vignette", 0.28f);
        p.gradeLift = cfg.v3("grade.lift", make_float3(0.004f, 0.006f, 0.009f));
        renderer.setMirror(cfg.f("mirror.el_max_deg", 48.0f) * D2R, cfg.f("mirror.margin_deg", 20.0f) * D2R);
        renderer.setSampling(sampling());
        renderer.setSea(seaSettings());
    }
    // the waves (fener_sea.h); --loop rounds their periods to the loop's length (water.loop) instead of sea.loop
    FenerSeaSettings seaSettings() const {
        FenerSeaSettings s;
        const float3 patch = cfg.v3("sea.patch", make_float3(256.0f, 37.3f, 6.1f));
        s.N = cfg.i("sea.n", 512);
        s.patch[0] = patch.x;
        s.patch[1] = patch.y;
        s.patch[2] = patch.z;
        s.minWave = cfg.f("sea.min_wave", 0.03f);
        s.wind = cfg.f("sea.wind", 4.0f);
        s.windDirDeg = cfg.f("sea.wind_dir_deg", -90.0f);
        s.fetchKm = cfg.f("sea.fetch_km", 2.0f);
        s.gamma = cfg.f("sea.gamma", 3.3f);
        s.spread = cfg.f("sea.spread", 6.0f);
        s.amplitude = cfg.f("sea.amplitude", 1.0f);
        s.swellHeight = cfg.f("sea.swell_height", 0.0f);
        s.swellLength = cfg.f("sea.swell_length", 60.0f);
        s.swellDirDeg = cfg.f("sea.swell_dir_deg", -80.0f);
        s.choppy = cfg.f("sea.choppy", 1.0f);
        const float loop = cfg.f("water.loop", 0.0f);
        s.loopSeconds = loop > 0.0f ? loop : cfg.f("sea.loop", 56.0f);
        s.seed = unsigned(cfg.i("sea.seed", 11));
        return s;
    }
    // The conifers named in trees.models (fetched by assets/fener/fetch.py; the Sketchfab ones need SKETCHFAB_TOKEN).
    // Without them the scene builds its procedural spruces.
    void loadTrees() {
        if (treesRead) return;
        treesRead = true;
        const double t0 = fnow();
        trees.root = root + "/assets/fener/cc0";
        trees.colourOnly = true;   // at night, as silhouettes, normal and gloss maps add nothing
        trees.albedoMeans = true;  // a needle's albedo is mat.needle times its texture's luminance over this mean
        auto it = cfg.values.find("trees.models");
        std::istringstream ss(it != cfg.values.end() ? it->second : std::string());
        std::string id;
        while (ss >> id) trees.loadModel(id, false, true, 1 << 20);
        size_t tris = 0;
        for (const auto& p : trees.protos) tris += p.triangles();
        if (!trees.protos.empty())
            std::printf("trees: %zu models, %zu triangles, %.0f MB textures (%.1f s)\n", trees.protos.size(), tris,
                        trees.textureBytes() / 1048576.0, fnow() - t0);
        for (const auto& m : trees.missing)
            std::printf("trees: %s missing (python assets/fener/fetch.py); the procedural spruces stand in\n", m.c_str());
    }
    void rebuildScene() {   // the baked shots go with the old world: bake() them again
        const double t0 = fnow();
        loadTrees();
        scene = buildFenerScene(cfg, trees.protos.empty() ? nullptr : &trees);
        renderer.uploadScene(scene);
        std::printf("scene: %zu meshes, %zu instances, %zu triangles drawn, %.0f MB acceleration structures (%.1f s)\n",
                    scene.meshes.size(), scene.instances.size(), scene.triangles(), renderer.gasBytes() / 1048576.0, fnow() - t0);
    }
    // Bake one shot (0 A, 1 B): its light that does not move, at the fixed sampling.
    void bake(int v) {
        FCamera c;
        fenerCamera(scene.views[v], width, height, c);
        const double s = renderer.bakeView(v, c, std::pow(2.0f, ev[v]));
        const FenerParams& p = renderer.params();
        std::printf("baked %s: %.2f s (S %u, fog %u + moon %u samples per pixel), %.0f MB baked, %.0f MB frame buffers\n",
                    scene.views[v].name.c_str(), s, p.S, p.nv, p.nm, renderer.bakedBytes() / 1048576.0, renderer.frameBytes() / 1048576.0);
    }
    void setView(int v) {
        view = (v % int(scene.views.size()) + int(scene.views.size())) % int(scene.views.size());
        renderer.useView(view);
    }
    void setEv(float e) {   // the exposure of the shot in use
        ev[view] = e;
        renderer.setExposure(view, std::pow(2.0f, e));
        renderer.useView(view);
    }
    bool compile() {
        std::string log;
        const double t0 = fnow();
        const bool ok = renderer.compileDevice(log);
        std::printf("%s fener programs (%.1f s)\n", ok ? "compiled" : "COMPILE FAILED:", fnow() - t0);
        if (!log.empty() && (!ok || log.size() > 2)) std::printf("%s\n", log.c_str());
        return ok;
    }
    void loadBlueNoise() {
        int w = 0, h = 0;
        std::vector<unsigned char> g;
        if (readPNGGray(root + "/assets/bluenoise128.png", w, h, g) && w == 128 && h == 128) {
            std::vector<float> f(g.size());
            for (size_t i = 0; i < g.size(); ++i) f[i] = (g[i] + 0.5f) / 256.0f;
            float* d = nullptr;
            cudaMalloc(&d, f.size() * sizeof(float));
            cudaMemcpy(d, f.data(), f.size() * sizeof(float), cudaMemcpyHostToDevice);
            renderer.params().blueNoise = d;
        } else {
            std::printf("blue noise texture missing\n");
        }
    }
    // the lamp turns; the sea moves; everything is a function of t
    void setTime(float t) {
        FenerParams& p = renderer.params();
        p.time = t;
        const float period = cfg.f("lamp.period", 14.0f);
        p.lampPhi = cfg.f("lamp.phi0_deg", 38.0f) * 3.14159265f / 180.0f + 2.0f * 3.14159265f * t / period * cfg.f("lamp.direction", 1.0f);
    }
    void frame() { renderer.renderFrame(); }
    void save(const std::string& prefix) {
        std::filesystem::create_directories(std::filesystem::path(prefix).parent_path());
        renderer.download(pixels);
        writePNG(prefix + ".png", int(width), int(height), reinterpret_cast<const unsigned char*>(pixels.data()));
        std::printf("saved %s.png\n", prefix.c_str());
    }
};

// the command line: --headless (one frame), --live N, --loop N, --kararlilik, --map (see fener_app.cpp)
int runFenerCli(int argc, char** argv);
