// Scene 2 "Fener": the command-line tools (the live scene is fener_live.cpp, inside the application).
// Every frame is final: the shot is baked once at a fixed sampling, each frame adds the beams and the sea (no
// accumulation, no temporal filter), so a headless frame is exactly what the window shows at that moment.
//
//   pc_graphics.exe --scene fener --headless --out captures/x                one frame, PNG (--view, --time)
//   pc_graphics.exe --scene fener --headless --live N --out captures/x      N frames at 30 fps: timings + two frames
//   pc_graphics.exe --scene fener --loop N --seconds T --out captures/x
//            a seamless loop: N frames over T seconds, out/frame_0000.png ...; the waves are rounded to periods that
//            divide T (water.loop), the lamp is left to the settings (two beams: the picture repeats every
//            lamp.period / 2 s)
//   pc_graphics.exe --scene fener --map captures/harita.png                  top-down map (islands, forest, A, B)
//   pc_graphics.exe --scene fener --kararlilik --view A|B --kare N --out captures/kararlilik/fener_a
//            steadiness and sharpness (Koy PLAN §9): N frames of a shot as the window draws them and, at the same
//            moments, the reference: the same method baked far finer (ref.* in the settings: 64 sub-samples, 1024
//            fog samples per pixel ...); then python tools/kararlilik.py <out>. --hiz fps (time step, 41)
//   options: --view A|B, --time t (seconds: beam angle, waves), --width W, --height H, --set key=value
//            (--set ref.s=64 ... --set bake.s=64 renders the window's frames at the reference's sampling)
#include "scenes/fener/fener_app.h"
#include "core/gpu_stats.h"

#include <ctime>

static std::string stamp() {
    std::time_t t = std::time(nullptr);
    char b[64];
    std::strftime(b, sizeof(b), "%Y%m%d_%H%M%S", std::localtime(&t));
    return b;
}

static void printTimes(const FenerTimes& t) {
    std::printf("passes: waves %.2f  mirror %.2f  pyramid %.2f  sea %.2f  compose %.2f  glow %.2f  final %.2f  = %.2f ms\n", t.waves,
                t.mirror, t.pyramid, t.sea, t.compose, t.glow, t.final, t.total());
}

int runFenerCli(int argc, char** argv) {
    FenerApp app;
    bool headless = false;
    int live = 0;
    int pview = 0;   // 1 surface only, 2 fog only, 3 depth, 4 normals
    int stab = 0;
    int loopFrames = 0;
    float loopSeconds = 0.0f;
    float stabFps = 41.0f;
    float t0 = -1.0f;
    std::string out, viewName, mapOut;
    for (int i = 1; i < argc; ++i) {
        const std::string a = argv[i];
        auto next = [&]() { return i + 1 < argc ? std::string(argv[++i]) : std::string(); };
        if (a == "--scene") next();
        else if (a == "--headless") headless = true;
        else if (a == "--live") live = std::stoi(next());
        else if (a == "--pview") pview = std::stoi(next());
        else if (a == "--out") out = next();
        else if (a == "--view") viewName = next();
        else if (a == "--time") t0 = std::stof(next());
        else if (a == "--width") app.width = unsigned(std::stoi(next()));
        else if (a == "--height") app.height = unsigned(std::stoi(next()));
        else if (a == "--set") app.overrides.push_back(next());
        else if (a == "--root") app.root = next();
        else if (a == "--map") mapOut = next();
        else if (a == "--kararlilik") { headless = true; stab = stab > 0 ? stab : 120; }
        else if (a == "--kare") stab = std::stoi(next());
        else if (a == "--hiz") stabFps = std::stof(next());
        else if (a == "--loop") { loopFrames = std::stoi(next()); headless = true; }
        else if (a == "--seconds") loopSeconds = std::stof(next());
        else { std::printf("unknown option %s\n", a.c_str()); return 2; }
    }
    if (!headless && mapOut.empty()) {
        std::printf("fener: --headless (one frame, --live, --loop, --kararlilik) or --map (the live scene opens from the application)\n");
        return 2;
    }
    if (loopFrames > 0 && loopSeconds <= 0.0f) {
        std::printf("fener: --loop needs --seconds\n");
        return 2;
    }
    if (loopFrames > 0) app.overrides.push_back("water.loop=" + std::to_string(loopSeconds));
    app.loadConfig();
    app.renderer.init(app.width, app.height, app.root, unsigned(app.cfg.i("mirror.width", 2688)), unsigned(app.cfg.i("mirror.height", 1152)));
    std::printf("GPU: %s\n", app.renderer.deviceName().c_str());
    if (!app.compile()) return 1;
    gpuStatsInit();
    app.loadBlueNoise();
    app.applyConfig();
    app.rebuildScene();
    if (!mapOut.empty()) {
        const bool ok = fenerMap(app.scene, app.cfg, mapOut);
        std::printf("%s %s\n", ok ? "map" : "MAP FAILED", mapOut.c_str());
        app.renderer.shutdown();
        return ok ? 0 : 1;
    }
    const int v = viewName == "B" ? 1 : 0;
    app.bake(v);
    app.setView(v);
    if (t0 < 0.0f) t0 = app.cfg.f("time", 0.0f);
    int rc = 0;
    app.renderer.params().view = pview;
    if (loopFrames > 0) {
        const std::string o = out.empty() ? app.root + "/captures/fener_loop_" + stamp() : out;
        std::filesystem::create_directories(o);
        const double s0 = fnow();
        for (int n = 0; n < loopFrames; ++n) {
            app.setTime(t0 + loopSeconds * float(n) / float(loopFrames));
            app.frame();
            char nm[32];
            std::snprintf(nm, sizeof(nm), "/frame_%04d", n);
            app.save(o + nm);
        }
        std::printf("loop: %d frames over %.2f s, %.1f s\n", loopFrames, loopSeconds, fnow() - s0);
    } else if (stab > 0) {
        // Koy PLAN §9: the frames of a shot as the window draws them and, at the same moments, the reference
        const std::string stabPath = v == 1 ? "b" : "a";
        const std::string o = out.empty() ? app.root + "/captures/kararlilik/fener_" + stabPath : out;
        std::filesystem::create_directories(o);
        setPNGCompression(1);   // hundreds of frames: fast zlib, bigger files
        const float dt = 1.0f / stabFps;
        double sum = 0.0;
        for (int k = 0; k < stab; ++k) {   // pass 1: as the window draws it
            app.setTime(t0 + k * dt);
            const double s = fnow();
            app.frame();
            sum += fnow() - s;
            char nm[32];
            std::snprintf(nm, sizeof(nm), "/live_%04d", k);
            app.save(o + nm);
        }
        std::printf("kararlilik fener %s: %d canli kare, %.2f ms/kare\n", stabPath.c_str(), stab, 1000.0 * sum / stab);
        app.renderer.setSampling(app.sampling(true));   // pass 2: the reference, the same method far finer
        app.bake(v);
        app.setView(v);
        for (int k = 0; k < stab; ++k) {
            app.setTime(t0 + k * dt);
            app.frame();
            char nm[32];
            std::snprintf(nm, sizeof(nm), "/ref_%04d", k);
            app.save(o + nm);
        }
        std::printf("kararlilik fener %s: %d referans (S %u, fog %u) -> %s\n", stabPath.c_str(), stab, app.renderer.params().S,
                    app.renderer.params().nv, o.c_str());
    } else if (live > 0) {
        const std::string o = out.empty() ? app.root + "/captures/fener_live_" + stamp() : out;
        double sum = 0;
        for (int k = 0; k < live; ++k) {
            app.setTime(t0 + k / 30.0f);
            const double s = fnow();
            app.frame();
            if (k >= 5) sum += fnow() - s;
            if (k == live / 2 || k == live - 1) app.save(o + "_f" + std::to_string(k));
        }
        std::printf("live %ux%u: %.2f ms/frame wall (%.1f fps)\n", app.width, app.height, 1000.0 * sum / std::max(1, live - 5),
                    std::max(1, live - 5) / sum);
        printTimes(app.renderer.times());
    } else {
        app.setTime(t0);
        app.frame();
        app.frame();   // the second is timed without OptiX's lazy first-launch work
        printTimes(app.renderer.times());
        app.save(out.empty() ? app.root + "/captures/fener_" + stamp() : out);
    }
    gpuStatsShutdown();
    app.renderer.shutdown();
    return rc;
}
