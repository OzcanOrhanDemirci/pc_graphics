// Scene 2 "Fener" inside the application: two fixed shots across the fog (A "Pencere", B "Yücelik"), a hard cut
// between them (Space or B).
#include "app/scene.h"
#include "app/theme.h"
#include "scenes/fener/fener_app.h"

#define GLFW_INCLUDE_NONE
#include <GLFW/glfw3.h>

#include <cuda_runtime.h>

namespace {

using app::L;

class FenerLive : public app::Scene {
public:
    static app::SceneInfo describe() {
        app::SceneInfo i;
        i.id = "fener";
        i.number = "02";
        i.title = L("Fener", "Lighthouse");
        i.subtitle = L("Gece sisinde dönen bir fener huzmesi", "A lighthouse beam turning in the night fog");
        i.description = L("Sisli bir gecede bir fener döner; huzmeleri sisi yarar, kara köknarlar onlara karşı kararır. "
                          "İki sabit kadraj var, uzaktan pencere ve yücelik; Boşluk ikisi arasında keser.",
                          "On a foggy night a lighthouse turns. Its beams cut through the fog, and black firs stand dark against "
                          "them. There are two fixed shots, the window and the lookout; Space cuts between them.");
        i.details = {
            {L("Siste tek saçılmalı ışık", "Single scattering in the fog"),
             L("Sis, yoğunluğu yükseklikle azalan bir ortam olarak hesaplanır. Her pikselin bakış ışınları sisin içinde ilerler; "
               "fenerin ışığı piksel başına 256 sabit noktada, ayınki 1024 noktada toplanır. Her noktanın lambayı ve ayı görüp "
               "görmediği açılışta bir kez gölge ışınıyla bulunur; huzme bu yüzden ağaçların ve kulenin ardında kesilir. Noktalar, "
               "ışının lambaya en yakın geçtiği yerde sıklaşan eşit açılı örneklemeyle yerleşir.",
               "The fog is a medium whose density falls with height. Each pixel's view rays march through it and gather the "
               "lamp's light at 256 fixed points per pixel and the moon's at 1024. Whether each point sees the lamp and the moon "
               "is found once, at load, with a shadow ray; that is why the beams stop behind the trees and the tower. "
               "Equi-angular sampling crowds the points where the ray passes closest to the light.")},
            {L("Sabit kadraj, pişmiş ışık", "Fixed shots, baked light"),
             L("Kamera ve fener yerinden kıpırdamaz, yalnız huzme döner. Bu yüzden hareket etmeyen her şey (ay ışığı ve gölgeleri, "
               "sisin parıltısı, ışının hangi noktasının huzmeyi gördüğü) sahne açılırken iki kadraj için bir "
               "kez, piksel başına 16 sabit alt örnekle hesaplanıp saklanır. Her karede yalnız dönen huzme ve dalgalar eklenir. "
               "Kareden kareye değişen rastgele sayı, birikim ve TAA yok: her kare kendi başına temizdir.",
               "The camera and the lighthouse never move; only the beam turns. So everything that does not move (the moonlight "
               "and its shadows, the fog's glow, which points along each ray see the beam) is computed once "
               "for both shots when the scene opens, with 16 fixed sub-samples per pixel, and kept. Each frame adds only the "
               "turning beam and the waves. There are no per-frame random numbers, no accumulation and no TAA: every frame is "
               "clean on its own.")},
            {L("Sanat için fizikten sapmalar", "Departures from physics, for art"),
             L("Gerçek siste huzme ileriye, yanına göre yaklaşık 100 kat güçlü saçılır; kamera huzmenin içine girince bütün sis "
               "düz beyaza döner. Burada bu oran yaklaşık 5'e indirildi ve huzmenin sisteki parlaklığına yumuşak bir tavan kondu. "
               "Ay diski 0,55° (gerçeği 0,26°). Zayıf, aşağı eğik bir ışık lobu ormanı ve denizi süpürür. Fenerin camlığı ve "
               "balkonu lambayı gölgelemez: gerçek mercek geniştir, noktadan bakınca çerçevesi sise çizgiler çiziyordu.",
               "In real fog the beam scatters about 100 times more forwards than sideways, and with the camera inside the beam "
               "all the fog turns flat white. Here that ratio is brought down to about 5, and the beam's brightness in the fog "
               "has a soft ceiling. The moon's disc is 0.55° (the real one 0.26°). A faint lobe tilted downwards sweeps the "
               "forest and the sea. The lantern's frame and gallery cast no shadow from the lamp: a real lens is wide, and "
               "seen from a point the frame drew lines into the fog.")},
            {L("Pozlama ve renk", "Exposure and colour"),
             L("Her kadrajın pozlaması sabittir; huzme geçerken görüntü kararıp açılmaz. Renk RGB'de hesaplanır (tayfsal değil), "
               "ACES eğrisiyle ekrana indirilir, siyahlara hafif soğuk bir ton eklenir. 8 bitlik ekranda bant oluşmasın diye her "
               "piksele sabit, çok az mavi gürültü katılır.",
               "Each shot has a fixed exposure; the picture does not pump as the beam passes. Colour is computed in RGB (not "
               "spectral), brought to the screen with the ACES curve, with a slight cold tint in the blacks. A fixed trace of blue "
               "noise in every pixel keeps an 8-bit screen free of banding.")},
            {L("Adalar, deniz ve orman", "Islands, sea and forest"),
             L("İki ada, yükseklik fonksiyonlarından üretilen ağlardır. Deniz düz bir yüzeydir; dalgaları Tessendorf'un FFT "
               "yöntemiyle üç ölçekte hesaplanır, her alt örnekte yalnız eğimleri okunur; ayın yolu ve fenerin izi sakin ve kırışık "
               "sularda parça parça kırılır. Orman üç gerçek köknar modelinin (PlantCatalog, CC BY 4.0) on binlerce kopyasıdır; "
               "modeller yalnız biçim ve kenar verir, iğneler sahnenin neredeyse siyahını alır. Işın izleme donanımı aynı ağları "
               "yeniden kullanarak on altı milyardan fazla üçgeni taşır.",
               "The two islands are meshes generated from height functions. The sea is a flat surface; its waves come from "
               "Tessendorf's FFT method at three scales, and only their slopes are read in each sub-sample; the moon's path and "
               "the lamp's streak break up on calm and ruffled water. The forest is tens of thousands of copies of three real "
               "fir models (PlantCatalog, CC BY 4.0), used only for their form and edges; the needles take the scene's "
               "near-black. The ray-tracing hardware reuses the same meshes to carry more than sixteen billion triangles.")}};
        i.tags = {L("Hacimsel ışık", "Volumetric light"), L("Pişmiş ışık", "Baked light"),
                  L("İki sabit kadraj", "Two fixed shots")};
        i.image = "assets/gallery/fener.jpg";
        i.accent = 0x86B3DA;
        i.keys = {{L("Sahne", "Scene"),
                   {{L("Boşluk|B", "Space|B"), L("Öbür kadraja kes", "Cut to the other shot")}, {"P", L("Zamanı durdur / sürdür", "Pause / resume time")},
                    {"←|→", L("Zamanı 1 sn geri / ileri al", "Time 1 s back / forward")}, {"↑|↓", L("Pozlama ±0,25 EV", "Exposure ±0.25 EV")},
                    {"1|2|3|4|5", L("Son, yüzey, sis, derinlik, normal", "Final, surface, fog, depth, normal")}}}};
        i.reloadable = true;
        return i;
    }
    static std::unique_ptr<app::Scene> make() { return std::make_unique<FenerLive>(); }

    const app::SceneInfo& info() const override { return info_; }

    void load(app::Host& host, app::LoadState& st) override {
        switch (st.step) {
        case 0:
            st.label = L("Hacimsel ışık programları derleniyor", "Compiling the volumetric light programs");
            st.fraction = 0.05f;
            ++st.step;
            return;
        case 1: {
            f_.root = host.root();
            f_.overrides = host.overrides();
            f_.loadConfig();
            f_.renderer.init(f_.width, f_.height, f_.root, unsigned(f_.cfg.i("mirror.width", 2688)), unsigned(f_.cfg.i("mirror.height", 1152)));
            if (!f_.compile()) { st.error = L("Işın izleme programları derlenemedi (ayrıntı konsolda).", "The ray-tracing programs did not compile (see the console)."); return; }
            st.label = L("Adalar, orman ve fener kuruluyor", "Building the islands, the forest and the lighthouse");
            st.fraction = 0.3f;
            ++st.step;
            return;
        }
        case 2:
            f_.loadBlueNoise();
            f_.applyConfig();
            f_.rebuildScene();
            t_ = f_.cfg.f("time", 0.0f);
            st.label = L("Uzak kadrajın ışığı pişiriliyor", "Baking the light of the far shot");
            st.fraction = 0.45f;
            ++st.step;
            return;
        case 3:
            f_.bake(0);
            st.label = L("Yücelik kadrajının ışığı pişiriliyor", "Baking the light of the lookout");
            st.fraction = 0.7f;
            ++st.step;
            return;
        case 4:
            f_.bake(1);
            f_.setView(0);
            st.fraction = 0.95f;
            ++st.step;
            return;
        default:
            cudaMallocHost(reinterpret_cast<void**>(&pinned_), size_t(f_.width) * f_.height * sizeof(uchar4));
            f_.setTime(float(t_));
            f_.frame();
            st.fraction = 1.0f;
            st.done = true;
            return;
        }
    }

    void frame(app::Host& host, const app::Input& in) override {
        FenerParams& p = f_.renderer.params();
        if (in.pressed(GLFW_KEY_P)) { paused_ = !paused_; host.toast(paused_ ? L("Zaman durdu", "Time paused") : L("Zaman akıyor", "Time runs")); }
        if (in.pressed(GLFW_KEY_RIGHT)) t_ += 1.0;
        if (in.pressed(GLFW_KEY_LEFT)) t_ -= 1.0;
        if (in.pressed(GLFW_KEY_SPACE) || in.pressed(GLFW_KEY_B)) {   // a hard cut to the other shot
            f_.setView(f_.view + 1);
            host.toast(f_.view == 0 ? L("A · Pencere", "A · Window") : L("B · Yücelik", "B · Lookout"));
        }
        for (int v = 0; v < 5; ++v)
            if (in.pressed(GLFW_KEY_1 + v)) p.view = v;
        if (in.pressed(GLFW_KEY_UP)) f_.setEv(f_.ev[f_.view] + 0.25f);
        if (in.pressed(GLFW_KEY_DOWN)) f_.setEv(f_.ev[f_.view] - 0.25f);

        if (!paused_) t_ += in.dt;
        f_.setTime(float(t_));
        f_.frame();
        cudaMemcpy(pinned_, p.output, size_t(f_.width) * f_.height * sizeof(uchar4), cudaMemcpyDeviceToHost);
    }

    const void* image(int& w, int& h) override {
        w = int(f_.width);
        h = int(f_.height);
        return pinned_;
    }

    void status(app::Status& s) override {
        using theme::num;
        const FenerTimes& tm = f_.renderer.times();
        s.chips.push_back({f_.view == 0 ? L("A · Pencere", "A · Window") : L("B · Yücelik", "B · Lookout")});
        if (paused_) s.chips.push_back({L("Zaman durdu", "Time paused"), true});
        const char* views[] = {"", L("Yalnız yüzey", "Surface only"), L("Yalnız sis", "Fog only"), L("Derinlik", "Depth"), "Normal"};
        if (f_.renderer.params().view > 0 && f_.renderer.params().view < 5) s.chips.push_back({views[f_.renderer.params().view], true});
        s.metrics.push_back({L("Deniz", "Sea"), num(tm.water(), 1) + " ms"});
        s.metrics.push_back({L("Huzme ve sis", "Beams and fog"), num(tm.compose, 1) + " ms"});
        s.metrics.push_back({L("Parlama", "Glow"), num(tm.glow + tm.final, 1) + " ms"});
        s.metrics.push_back({L("Pozlama", "Exposure"), num(f_.ev[f_.view], 2) + " EV"});
    }

    void screenshot(app::Host& host) override {
        f_.save(host.capturePath());
        host.toast(L("Ekran görüntüsü kaydedildi", "Screenshot saved"));
    }

    void reload(app::Host& host) override {
        f_.loadConfig();
        if (f_.compile()) {
            f_.applyConfig();
            f_.rebuildScene();
            f_.bake(0);
            f_.bake(1);
            f_.setView(f_.view);
            host.toast(L("Ayarlar ve programlar yeniden yüklendi", "Settings and programs reloaded"));
        } else {
            host.toast(L("Derleme hatası: ayrıntı konsolda", "Compile error: see the console"));
        }
    }

    void unload() override {
        f_.renderer.shutdown();
        f_.trees.release();
        f_.treesRead = false;
        if (pinned_) cudaFreeHost(pinned_);
        pinned_ = nullptr;
    }

    ~FenerLive() override { unload(); }

private:
    app::SceneInfo info_ = describe();
    FenerApp f_;
    uchar4* pinned_ = nullptr;
    double t_ = 0.0;
    bool paused_ = false;
};

}   // namespace

namespace fener {
app::SceneInfo info() { return FenerLive::describe(); }
std::unique_ptr<app::Scene> make() { return FenerLive::make(); }
int cli(int argc, char** argv) { return runFenerCli(argc, argv); }
}   // namespace fener
