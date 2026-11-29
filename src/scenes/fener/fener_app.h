// Scene 2 "Fener": the state of a run (the world, the real-time light pipeline, the two fixed views A and B).
// Shared by the live scene in the application (fener_live.cpp) and the command-line tools (fener_app.cpp).
#pragma once
#include "core/image_io.h"
#include "scenes/fener/fener_renderer.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <filesystem>
#include <string>
#include <vector>

#ifndef PROJECT_ROOT
#define PROJECT_ROOT "."
#endif

inline double fnow() {
    using namespace std::chrono;
    return duration<double>(steady_clock::now().time_since_epoch()).count();
}
inline float halton(unsigned int i, unsigned int b) {
    float f = 1.0f, r = 0.0f;
    while (i > 0) { f /= float(b); r += f * float(i % b); i /= b; }
    return r;
}

struct FenerApp {
    FenerRenderer renderer;
    Config cfg;
    FenerScene scene;
    std::string root = PROJECT_ROOT;
    unsigned int width = 2560, height = 1440;
    std::vector<std::string> overrides;
    int view = 0;
    float ev = 0.0f;
    bool still = false;          // progressive accumulation at a frozen time (headless stills)
    std::vector<uchar4> pixels;

    void loadConfig() {
        cfg = Config();
        cfg.load(root + "/scenes/fener.cfg");
        for (const auto& o : overrides) {
            const size_t eq = o.find('=');
            if (eq != std::string::npos) cfg.set(o.substr(0, eq), o.substr(eq + 1));
        }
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
        p.lampGlassBase = cfg.f("lamp.glass_base", 0.5f);
        p.lampGlassK = cfg.f("lamp.glass_k", 60.0f);
        p.lampColor = cfg.v3("lamp.color", make_float3(1.0f, 0.97f, 0.92f));
        p.winRadiance = cfg.v3("window.radiance", make_float3(0.9f, 0.36f, 0.10f));
        p.fogRho0 = cfg.f("fog.rho0", 1.0f / 520.0f);
        p.fogH = cfg.f("fog.height", 55.0f);
        p.fogHaze = cfg.f("fog.haze", 1.0f / 22000.0f);
        p.fogGround = cfg.f("fog.ground", 1.0f / 160.0f);
        p.fogGroundH = cfg.f("fog.ground_height", 7.0f);
        p.fogAmbient = cfg.v3("fog.ambient", make_float3(0.0025f, 0.0030f, 0.0035f));
        p.fogAmbientHalo = cfg.f("fog.halo", 0.25f);
        p.fogAmbientG = cfg.f("fog.halo_g", 0.75f);
        p.nightSky = cfg.v3("sky.night", make_float3(0.0010f, 0.0014f, 0.0022f));
        p.waterDeep = cfg.v3("water.deep", make_float3(0.0004f, 0.0008f, 0.0010f));
        p.moonGlintK = cfg.f("water.moon_glint", 13.0f);
        p.waveLoop = cfg.f("water.loop", 0.0f);
        p.volLampSamples = cfg.i("volume.lamp_samples", 8);
        p.volMoonSamples = cfg.i("volume.moon_samples", 4);
        p.volBeamScale = cfg.f("volume.beam_scale", 2.6f);
        p.volBeamCap = cfg.f("volume.beam_cap", 0.09f);
        p.volMoonScale = cfg.f("volume.moon_scale", 1.0f);
        p.beamPhaseG = cfg.f("volume.beam_g", 0.15f);
        p.beamPhaseHalo = cfg.f("volume.beam_halo", 0.15f);
        ev = cfg.f("display.ev", 3.39f);
        p.exposure = std::pow(2.0f, ev);
        p.glowWideK = cfg.f("display.glow_wide", 0.05f);
        p.glowNarrowK = cfg.f("display.glow_narrow", 0.45f);
        p.glowThreshold = cfg.f("display.glow_threshold", 1.5f);
        p.vignette = cfg.f("display.vignette", 0.28f);
        p.taaAlpha = still ? 0.0f : cfg.f("display.taa_alpha", 0.10f);
    }
    void rebuildScene() {
        const double t0 = fnow();
        scene = buildFenerScene(cfg);
        renderer.uploadScene(scene);
        std::printf("scene: %zu meshes, %zu instances, %zu triangles drawn (%.1f s)\n", scene.meshes.size(), scene.instances.size(),
                    scene.triangles(), fnow() - t0);
        setView(view);
    }
    // The eye adapts: under the canopy the exposure opens, partly (the forest must stay darker than the open views).
    // display.adapt_ref is the metered log2 luminance of the open views, so A and B keep display.ev.
    float evAdapt = 0.0f;
    void adaptExposure(float dt, bool instant) {
        const float k = cfg.f("display.adapt", 0.6f);
        float target = k * (cfg.f("display.adapt_ref", -8.0f) - renderer.meteredLog2());
        target = std::min(std::max(target, cfg.f("display.adapt_min", -1.0f)), cfg.f("display.adapt_max", 3.0f));
        evAdapt = instant ? target : evAdapt + (target - evAdapt) * (1.0f - std::exp(-dt / cfg.f("display.adapt_seconds", 1.5f)));
        renderer.params().exposure = std::pow(2.0f, ev + evAdapt);
    }
    void setView(int v) {
        view = (v % int(scene.views.size()) + int(scene.views.size())) % int(scene.views.size());
        fenerCamera(scene.views[view], width, height, renderer.params().cam);
        renderer.resetHistory();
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
    void frame(unsigned int k) {
        FCamera& c = renderer.params().cam;
        const unsigned int n = still ? 64u : 16u;
        c.jitter = make_float2(halton(k % n + 1, 2) - 0.5f, halton(k % n + 1, 3) - 0.5f);
        renderer.renderFrame();
    }
    void save(const std::string& prefix) {
        std::filesystem::create_directories(std::filesystem::path(prefix).parent_path());
        renderer.download(pixels);
        writePNG(prefix + ".png", int(width), int(height), reinterpret_cast<const unsigned char*>(pixels.data()));
        std::printf("saved %s.png\n", prefix.c_str());
    }
};

// the command line: --headless --frames N, --live N, --loop N, --kararlilik, --map (see fener_app.cpp)
int runFenerCli(int argc, char** argv);
