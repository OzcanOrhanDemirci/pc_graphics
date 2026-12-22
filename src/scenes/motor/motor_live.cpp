// Scene 14 "Motor" inside the application. The wheel takes the motor apart and puts it back; the mouse looks and W A S D
// move the eye, slower the nearer it is to something, so the same keys cross the hall and creep along a weld. Until the
// first step the eye is led (the sequence's own stations); a click glides to the piece in the middle of the view. A piece
// looked at from close by takes the eye along when the wheel moves it. One button runs the motor (MotorRun): whatever
// state the wheel has left it in, every piece answers where it lies, and the wheel goes on working meanwhile.
#include "app/scene.h"
#include "app/theme.h"
#include "scenes/motor/motor_app.h"
#include "scenes/motor/motor_map.h"

#define GLFW_INCLUDE_NONE
#include <GLFW/glfw3.h>

#include <windows.h>
#include <GL/gl.h>
#include <cuda_gl_interop.h>
#include <cuda_runtime.h>

#include <algorithm>
#include <cmath>

namespace {

using app::L;

const float kFov = 34.0f, kZoomFov = 13.0f;
const float3 kFirstEye = make_float3(2650.0f, 2150.0f, 2950.0f), kFirstAt = make_float3(-150.0f, 700.0f, -900.0f);
const float kIntro = 15.0f;          // the opening's length (s)
const float kOpen = 4.42f;            // the rear end open, the rotor still turning in its place
const float kHead = 38.0f;            // nothing comes nearer to the eye than this (mm)

class MotorLive : public app::Scene {
public:
    static app::SceneInfo describe() {
        app::SceneInfo i;
        i.id = "motor";
        i.number = "14";
        i.title = L("Motor", "Motor");
        i.subtitle = L("Elektrikli bir arabayı yürüten motor, parça parça", "The motor that drives an electric car, piece by piece");
        i.description = L("Kendi tasarımımız, hiç üretilmedi. Fare tekerleği onu bir ustanın söktüğü sırayla parçalarına ayırır, Boşluk tuşu hangi hâldeyse öyle "
                          "çalıştırır: parçalar döner, titrer, ısınır. Alan, gerilme, ısı ve titreşim hesaplanıp metalin üstünde gösterilir.",
                          "Our own design, never built. The mouse wheel takes it apart in the order a mechanic would, Space runs it in whatever state it is: the "
                          "pieces turn, vibrate and warm. Field, stress, heat and vibration are computed and shown on the metal.");
        i.details = {
            {L("Ölçüden kurulan parçalar", "Parts built from dimensions"),
             L("Hazır model yok: her parça ölçülerinden kodla kurulur. Rulman ölçüleri, cıvatalar ve kama dişleri standartlardan gelir, "
               "geri kalanı kendi tasarımımızdır. Hiçbir üreticinin motoru değildir ve hiç üretilmedi.",
               "There is no ready-made model: every part is built in code from its dimensions. Bearings, bolts and the spline follow their standards, "
               "the rest is our own design. It is no manufacturer's motor and was never built.")},
            {L("Takım izleri", "Tool marks"),
             L("Bir yüzey doku resmi taşımaz, nasıl işlendiğini bilir: tornanın ilerlemesini, takımın uç yarıçapını, frezenin yolunu. İz, bakılan "
               "noktada bunlardan hesaplanır ve pikselin kapladığı alana göre süzülür; ne kadar yaklaşılırsa yaklaşılsın keskin kalır.",
               "A surface carries no picture of itself; it knows how it was machined: the lathe's feed, the tool's nose radius, the mill's path. The "
               "mark is computed from these at the point looked at and filtered to the pixel's reach, so it stays sharp however close the eye comes.")},
            {L("Alan ve gerilme", "Field and stress"),
             L("Motorun manyetik alanı ve dönen rotor sacının gerilmesi kendi yazdığımız sonlu elemanlarla çözüldü. Tepe tork 350 Nm, 500 A etkin akımda. "
               "Mıknatısların üstündeki ince köprüde 18.000 d/dk'da 318 MPa; çelik oda sıcaklığında 420'de kalıcı uzamaya başlar, sıcakta daha erken. "
               "Alan o köprüyü istemez, merkezkaç kuvveti ister.",
               "The motor's magnetic field and the stress in the spinning rotor sheet are solved with finite elements we wrote ourselves. Peak torque 350 Nm, "
               "at 500 A rms. In the thin bridge over the magnets 318 MPa at 18,000 rpm; at room temperature the steel starts to stretch for good at 420, sooner when hot. "
               "The field wants that bridge gone, the centrifugal force wants it there.")},
            {L("Çalışan motor", "The motor at work"),
             L("Bir arabayı dört yolda yürütür, beşincide test tezgâhında tam yükte çalışır. Her kayıp yeriyle hesaplanır, yaklaşık 900 düğümlü bir ısı ağı "
               "her karede ilerler, rotorun her dişi ne kadar çektiği ve demirin ne kadar esnediği bulunur. Tepe gücü 226 kW'tır: tam yükte sargı yirmi saniyede "
               "sınırına yaklaşır, motorun elektroniği gücü kısar. Durmadan verebildiği en çok 98 kW'tır. Römorklu yokuş gerçek bir yol değil, bizim seçtiğimiz "
               "bir sınama yüküdür.",
               "It drives a car along four roads and in the fifth runs on a test bench at full load. Every loss is computed at its place, a heat network of some 900 "
               "nodes moves on with every frame, and the rotor's pull on each tooth and the iron's answer are found. Its peak power is 226 kW: at full load the winding "
               "nears its limit in twenty seconds and the motor's electronics cut the power. What it can hold for ever is 98 kW at most. The hill with a trailer is "
               "no real road but a test load we chose.")},
            {L("Ne kadar doğru?", "How right is it?"),
             L("Kendi motorumuz ölçülmedi, yöntem ölçülmüş motorlara uygulandı. 2004 Prius (Oak Ridge, 2007 düzeltmesi): kilitli rotorda tepe tork, hiçbir şey "
               "ayarlanmadan ortalama %8,9 yüksek; mıknatısın gücü ölçülen gerilimden alınınca fark ortalama %1,7. 2012 Leaf, ölçülen kayıplarıyla: 80 kW'ta bir saat sonra "
               "en sıcak yer 136 °C, bizde 130. Verimi Prius'ta ağır yükte 1,0, hafif yükte 6,5 puan fazla buluyoruz. Bütün karşılaştırmalar ve varsayımlar sahnede 0 tuşundadır.",
               "Our own motor was never measured; the method was put to motors that were. The 2004 Prius (Oak Ridge, 2007 revision): peak torque with the rotor locked "
               "8.9% high on average with nothing adjusted, 1.7% off with the magnets' strength taken from the measured voltage. The 2012 Leaf, with its measured losses: "
               "136 °C at the hottest place after an hour at 80 kW, ours 130. The Prius's efficiency comes out 1.0 points too high at heavy load and 6.5 at light load. All comparisons and assumptions are behind key 0 in the scene.")},
            {L("Hareket eden parçada ışık", "Light on parts that move"),
             L("Parçalar hareket ettiği için üstlerine ışık pişirilmez. Her karede ışık yolları OptiX ile yeniden izlenir, kareleri NVIDIA DLSS Ray "
               "Reconstruction birleştirir. Salonun kendi ışığı açılışta bir kez hesaplanır.",
               "Because the parts move, no light is baked onto them. The light paths are traced again every frame with OptiX and NVIDIA DLSS Ray "
               "Reconstruction combines the frames. The hall's own light is computed once at the start.")},
            {L("Teşekkür", "Credits"),
             L("Prius ve Leaf ölçümleri: Oak Ridge Ulusal Laboratuvarı ve NREL. Sacın mıknatıslanma eğrisi: thyssenkrupp Steel ürün bilgisi. NVIDIA DLSS (NVIDIA RTX SDK).",
               "Prius and Leaf measurements: Oak Ridge National Laboratory and NREL. The sheet's magnetisation curve: thyssenkrupp Steel product information. NVIDIA DLSS (NVIDIA RTX SDK).")}};
        i.tags = {L("Mühendislik", "Engineering"), L("Yol izleme", "Path tracing"), L("Sonlu elemanlar", "Finite elements")};
        i.image = "assets/gallery/motor.jpg";
        i.accent = 0xD98A4E;
        i.keys = {{L("Sökme ve takma", "Apart and together"),
                   {{L("Tekerlek", "Wheel"), L("Parçalarına ayır, geri topla", "Take apart, put back")},
                    {"←|→", L("Önceki, sonraki adım", "Previous, next step")},
                    {L("Boşluk", "Space"), L("Motoru çalıştır, durdur; parçalar nerede olursa olsun", "Run the motor, stop it, wherever its pieces are")},
                    {"Y", L("Yol: şehir, otoyol, yokuş, son hız, tam yük", "Road: town, motorway, hill, top speed, full load")},
                    {"PgUp|PgDn", L("Ağır çekim: daha yavaş, daha hızlı", "Slow motion: slower, faster")},
                    {"V", L("Verim haritası: elektriğin ne kadarı harekete dönüşüyor", "Efficiency map: how much of the electricity becomes motion")},
                    {"1|2|3|4|5", L("Metal, manyetik alan, gerilme, sıcaklık, titreşim", "Metal, magnetic field, stress, temperature, vibration")},
                    {"6", L("Statorun tutuşu, önce ve sonra: frene geçerken, kalkarken", "The stator's hold, before and after: braking, pulling away")},
                    {"0", L("Hesabın doğrulaması ve varsayımları", "The computation's checks and assumptions")},
                    {"X", L("Kesit: eksene dik, eksen boyunca, çeyrek, yok", "Section: across, along, a quarter, none")},
                    {"R", L("Başa dön", "Back to the start")}}},
                  {L("Bakış", "Looking"),
                   {{L("Fare", "Mouse"), L("Etrafa bak", "Look around")},
                    {"W|A|S|D", L("Yürü; yaklaştıkça yavaşlar", "Move; slower the nearer you are")},
                    {"E|Q", L("Yüksel, alçal", "Up, down")},
                    {"Shift", L("Basılı tutup hızlan", "Hold to go faster")},
                    {L("Sol tık", "Left click"), L("Ortadaki parçaya yaklaş", "Go to the piece in the middle")},
                    {L("Sağ tık", "Right click"), L("Basılı tutup dürbün", "Hold for the glass")},
                    {"Tab", L("İmleci panel için bırak, geri al", "Free the cursor for the panel, back")},
                    {"↑|↓", L("Pozlamayı artır, azalt", "Exposure up, down")}}}};
        i.reloadable = true;
        return i;
    }
    static std::unique_ptr<app::Scene> make() { return std::make_unique<MotorLive>(); }
    const app::SceneInfo& info() const override { return info_; }

    void load(app::Host& host, app::LoadState& st) override {
        std::string err;
        switch (st.step) {
        case 0:
            st.label = L("Çizim programı derleniyor", "Compiling the renderer");
            st.fraction = 0.05f;
            ++st.step;
            return;
        case 1:
            a_.root = host.root();
            a_.overrides = host.overrides();
            a_.loadConfig();
            if (!a_.initRenderer(err)) {
                st.error = err;
                return;
            }
            st.label = L("Parçalar yükleniyor", "Loading the parts");
            st.fraction = 0.3f;
            ++st.step;
            return;
        case 2:
            if (!a_.loadParts(err)) {
                st.error = err;
                return;
            }
            st.label = L("Salonun ışığı hesaplanıyor", "Computing the hall's light");
            st.fraction = 0.9f;
            ++st.step;
            return;
        default:
            a_.applyLook();
            a_.loadPhysics();
            map_.make(a_.run);
            for (const Json& page : a_.checks)
                for (const Json& c : page["checks"].items) {
                    if (c["id"].text() != "prius_map_loss") continue;
                    const double heavy = c["regions"]["heavy_gt_200Nm"]["eff_pts"]["mean"].number(), light = c["regions"]["light_le_40Nm"]["eff_pts"]["mean"].number(),
                                 rest = c["left_at_light_load"]["up_to_3900_rpm_Nm"][1].number();
                    const auto enNum = [](double v) { return std::to_string(std::round(v * 10.0) / 10.0).substr(0, 3); };
                    const auto trNum = [&](double v) {
                        std::string s = enNum(v);
                        std::replace(s.begin(), s.end(), '.', ',');
                        return s;
                    };
                    map_.note[0] = "Hafif yükte iyimser: aynı yöntem, ölçülmüş bir Prius motorunun verimini ağır yükte " + trNum(heavy) + ", hafif yükte " + trNum(light) + " puan fazla buldu. Eksik kalan, " + trNum(rest) +
                                   " Nm'lik bir sürtünme gibi 3.900 d/dk'ya kadar her hızda aynı; nedenini bilmiyoruz. Motorun elektroniği saniyede 10.000 kez açıp kapıyor sayıldı (0 tuşu).";
                    map_.note[1] = "It flatters at light load: the same method put a measured Prius motor's efficiency " + enNum(heavy) + " points too high at heavy load and " + enNum(light) + " at light load. What is missing acts like a drag of " +
                                   enNum(rest) + " Nm at every speed up to 3,900 rpm; we do not know its cause. The drive is taken to switch 10,000 times a second (key 0).";
                }
            a_.pose(0.0f, 0.0f, true);
            a_.bakeRoom();
            if (!a_.setDlss(true)) std::fprintf(stderr, "motor: DLSS-RR: %s\n", a_.R.dlssError.c_str());
            cudaMallocHost(reinterpret_cast<void**>(&pinned_), size_t(a_.width) * a_.height * sizeof(uchar4));
            home();
            a_.render(0.0f);
            std::printf("%s\n", a_.summary().c_str());
            st.fraction = 1.0f;
            st.done = true;
        }
    }

    void setCut(int k) {
        a_.cut = k;
        a_.cutAt = k == 1 ? 17.5f : 0.0f;
        a_.quarter = 0.0f;
        ownCut_ = false;
        noWindow_ = k == 0;
    }
    // Shut, a running motor shows nothing of itself: a quarter of all that stands still is taken away, as on a showroom's
    // cutaway, and the rotor is seen turning whole in it. It closes when the wheel opens the motor, or when he wants none
    void window(float dt) {
        const bool live = a_.working() || a_.runShown > 0.05f;
        const bool wants = live && !noWindow_ && a_.R.params.view == 0 && intro_ >= kIntro && std::max(u_, want_) < 0.3f && (a_.cut == 0 || (a_.cut == 3 && ownCut_));
        if (wants && a_.cut == 0) {
            a_.cut = 3;
            a_.quarter = 0.0f;
            ownCut_ = true;
            sinceCut_ = 0.0f;
        }
        sinceCut_ += dt;
        // what swings most is named once it has for a while: a speed passed in half a second would only flash its name
        swingFor_ = a_.swingOf == swingSaid_ ? 0.0f : swingFor_ + dt;
        if (swingFor_ > 1.5f || !a_.run.turning()) swingSaid_ = a_.swingOf, swingFor_ = 0.0f;
        if (a_.cut != 3) return;
        const float goal = ownCut_ && !wants ? 0.0f : 1.0f;
        a_.quarter += (goal - a_.quarter) * (1.0f - std::exp(-dt * (goal > 0.5f ? 2.2f : 5.0f)));
        if (goal < 0.5f && a_.quarter < 0.02f) {
            a_.cut = 0;
            ownCut_ = false;
        }
    }
    // the motor at work: started, the road he chose; its own time goes on whatever the wheel does meanwhile
    void toggleRun() {
        MotorRun& r = a_.run;
        if (intro_ < kIntro) endIntro();
        if (r.on()) r.stop();
        else {
            r.start();
            noWindow_ = false;
        }
        if (holds()) setView(0);
        sinceWheel_ = 1e3f;
        sinceRead_ = 1e3f;                                            // (the sentence below answers in this same frame)
    }
    bool holds() const { return a_.R.params.view == 5; }
    void endIntro() {
        intro_ = kIntro;
        a_.cut = 0;
        a_.R.params.view = 0;
    }
    bool hasHeat() const { return a_.run.heat.ok(); }
    void slower(float by) {
        double& s = a_.R.params.view == 4 ? slowTremble_ : slowTurn_;
        s = std::clamp(s * by, 100.0, 20000.0);
    }
    bool hasField() const { return !a_.loads.empty(); }
    bool hasStress() const { return a_.R.params.stressTex != 0; }
    void setView(int k) {
        if ((k == 1 && !hasField()) || (k == 2 && !hasStress()) || (k == 3 && !hasHeat()) || (k == 4 && !a_.run.trembles()) || (k == 5 && !a_.hold.ok()) || k > 5) return;
        a_.R.params.view = k;
        if (k == 5) {
            // the hold before and after: the motor together, cut across the axis and met straight from the drive end; the road waits
            endWalk();
            want_ = 0.0f;
            showMap_ = false;
            a_.cut = 1;
            a_.cutAt = 17.5f;
            ownCut_ = true;
            a_.hold.begin(a_.hold.what());
            return;
        }
        // a closed motor shows nothing of its inside: it is cut open where the wheel has left it, across the axis for the
        // field and the stress of the sheets, along it for the heat on its way out. The cut goes with the view that made it
        if (ownCut_) a_.cut = 0;
        ownCut_ = false;
        const bool shut = std::max(u_, want_) < 4.2f;
        if (k == 2 && !a_.working() && u_ < 6.9f && want_ < 6.9f) want_ = 7.0f;   // standing: the rotor's own face, laid open
        else if (k > 0 && shut && !a_.cut) {
            a_.cut = k == 3 ? 2 : 1;
            a_.cutAt = k == 3 ? 0.0f : 17.5f;
            ownCut_ = true;
        }
    }

    void setMoment(int m) {                                           // of the hold; the eye comes back to it from wherever it looks
        endWalk();
        a_.hold.begin(m);
    }
    void home() {
        want_ = 0.0f;
        a_.cut = 0;
        ownCut_ = false;
        a_.R.params.view = 0;
        endWalk();
    }
    void endWalk() {                                                  // the eye is led again, looking where it is led
        led_ = true;
        gliding_ = false;
        lookX_ = lookY_ = 0.0f;
        vel_ = make_float3(0, 0, 0);
    }

    void frame(app::Host& host, const app::Input& in) override {
        const float dt = float(std::min(0.1, in.dt));
        if (!started_) {
            host.pace(0.0f);
            host.captureMouse(look_);
            started_ = true;
            a_.cam.eye = kFirstEye;
            at_ = kFirstAt;
            a_.cam.lookAt(at_);
        }
        const float end = a_.seq.end();
        for (const auto& e : in.events) {
            if (e.id == "apart") {
                want_ = e.value * end;
                led_ = led_ || length(vel_) < 1.0f;
            }
            if (e.id == "run") toggleRun();
            if (e.id == "map") showMap_ = !showMap_;
            if (e.id == "duty" && e.item >= 0) a_.run.take(std::min(e.item, int(a_.run.duties.size()) - 1));
            if (e.id == "slow") (a_.R.params.view == 4 ? slowTremble_ : slowTurn_) = tidy(100.0 * std::pow(200.0, double(e.value)));
            if (e.id == "checks") showChecks_ = showChecks_ < int(a_.checks.size()) ? showChecks_ + 1 : 0;
            if (e.id == "view" && e.item >= 0) setView(e.item);
            if (e.id == "moment" && e.item >= 0) setMoment(e.item);
            if (e.id == "cut" && e.item >= 0) setCut(e.item);
            if (e.id == "cutat") a_.cutAt = a_.cut == 1 ? -112.0f + 224.0f * e.value : -120.0f + 240.0f * e.value;
            if (e.id == "amps" && e.item >= 0) a_.loadNow = std::min(e.item, int(a_.loads.size()) - 1);
            if (e.id == "rpm") a_.rpm = std::round(e.value * 21600.0f / 200.0f) * 200.0f;
        }
        if (in.pressed(GLFW_KEY_TAB)) {
            look_ = !look_;
            host.captureMouse(look_);
        }
        if (in.pressed(GLFW_KEY_R)) home();
        if (in.pressed(GLFW_KEY_V) && map_.ok()) showMap_ = !showMap_;
        if (in.pressed(GLFW_KEY_X)) setCut((a_.cut + 1) % 4);
        if (in.pressed(GLFW_KEY_0)) showChecks_ = showChecks_ < int(a_.checks.size()) ? showChecks_ + 1 : 0;
        for (int k = 0; k < 6; ++k)
            if (in.pressed(GLFW_KEY_1 + k)) {
                if (k == 5 && holds()) setMoment(1 - a_.hold.what());   // (once more: its other moment)
                else setView(k);
            }
        if (in.pressed(GLFW_KEY_Y) && !a_.run.duties.empty()) a_.run.take((a_.run.duty + 1) % int(a_.run.duties.size()));
        if (in.pressed(GLFW_KEY_PAGE_UP)) slower(2.0f);
        if (in.pressed(GLFW_KEY_PAGE_DOWN)) slower(0.5f);
        if (in.pressed(GLFW_KEY_UP)) a_.exposureEv += 0.25f;
        if (in.pressed(GLFW_KEY_DOWN)) a_.exposureEv -= 0.25f;
        if (in.pressed(GLFW_KEY_SPACE)) toggleRun();
        if (in.pressed(GLFW_KEY_RIGHT)) want_ = std::min(end, std::floor(want_ + 1.001f)), sinceWheel_ = 0.0f;
        if (in.pressed(GLFW_KEY_LEFT)) want_ = std::max(0.0f, std::ceil(want_ - 1.001f)), sinceWheel_ = 0.0f;

        // the wheel: a notch is an eighth of a step (held Shift: a half); the parts follow it with a little weight
        if (in.scroll != 0.0f) {
            want_ = std::clamp(want_ - in.scroll * (in.shift ? 0.5f : 0.14f), 0.0f, end);
            sinceWheel_ = 0.0f;
        }
        if (holds() && want_ > 0.0f) setView(0);                      // (the halves are the motor's together: the wheel leaves them)
        sinceWheel_ += dt;
        const float before = u_;
        u_ += (want_ - u_) * (1.0f - std::exp(-dt * 5.5f));
        if (std::fabs(want_ - u_) < 1e-4f) u_ = want_;

        // the opening turns it by itself, a film of it running; after that the button does, wherever the pieces lie
        const float goal = intro_ < kIntro && !a_.working() ? 0.85f : 0.0f;             // radians a second
        spin_ += (goal - spin_) * (1.0f - std::exp(-dt * 1.6f));
        a_.run.slow = a_.R.params.view == 4 ? slowTremble_ : slowTurn_;
        const double was = a_.run.angle();
        if (!holds()) a_.work(dt);
        else if (u_ < 0.02f) a_.hold.go(dt);
        double by = holds() ? a_.hold.turning() * dt : a_.run.angle() - was;
        if (by < 0.0) by = 0.0;                                       // (its count begins anew after nine thousand turns)
        angle_ += spin_ * dt + by;
        if (angle_ > 6.283185307179586 * 9000.0) angle_ -= 6.283185307179586 * 9000.0;
        a_.wheelAngle = float(std::fmod(angle_, 6.283185307179586 * 9.0) / 9.0);        // the gearbox's ratio
        const float car = holds() ? 0.0f : std::clamp(1.0f - u_ * 0.8f, 0.0f, 1.0f);
        a_.carShown += (car - a_.carShown) * (1.0f - std::exp(-dt * 4.0f));

        window(dt);
        a_.pose(u_, angle_);
        map_.follow(a_.run, dt);
        mapIn_ += ((showMap_ ? 1.0f : 0.0f) - mapIn_) * (1.0f - std::exp(-dt * 4.0f));
        cursor_[0] = in.mouseX;
        cursor_[1] = in.mouseY;
        move(host, in, dt, u_ != before);
        // the numbers on the screen are read, not watched: renewed four times a second
        sinceRead_ += dt;
        if (sinceRead_ > 0.25f) {
            sinceRead_ = 0.0f;
            readOut();
        }
        a_.render(dt);
        seen_ = a_.R.pickAt(a_.width / 2, a_.height / 2);
        value_ = a_.R.params.view ? a_.R.valueAt(a_.width / 2, a_.height / 2) : -1.0f;
        const int part = seen_ < a_.insts.size() ? a_.instPart[seen_] : -1;
        if (part != aimed_) {
            aimed_ = part;
            aimedFor_ = 0.0f;
        }
        aimedFor_ += dt;
        if (aimed_ >= 0 && !a_.parts[size_t(aimed_)].world && aimedFor_ > 0.18f && card_ != aimed_) {
            card_ = aimed_;
            readOut();   // (a new card opens with its live numbers, not with the ones for a motor at rest)
        }
        const bool show = aimed_ >= 0 && !a_.parts[size_t(aimed_)].world;
        cardAlpha_ += ((show ? 1.0f : 0.0f) - cardAlpha_) * (1.0f - std::exp(-dt * (show ? 9.0f : 3.0f)));
        present();
    }

    void move(app::Host&, const app::Input& in, float dt, bool wheelMoves) {
        MotorCam& c = a_.cam;
        const float zoom = in.rightDown ? 1.0f : 0.0f;
        zoom_ += (zoom - zoom_) * (1.0f - std::exp(-dt * 10.0f));
        c.fovY = kFov + (kZoomFov - kFov) * zoom_;
        const float sens = 0.0021f * (c.fovY / kFov);
        auto key = [&](int k) { return in.isDown(k) ? 1.0f : 0.0f; };
        const float fwd = key(GLFW_KEY_W) - key(GLFW_KEY_S), right = key(GLFW_KEY_D) - key(GLFW_KEY_A), rise = key(GLFW_KEY_E) - key(GLFW_KEY_Q);
        const bool walking = fwd != 0.0f || right != 0.0f || rise != 0.0f;
        // (the first frames' difference is the cursor being caught, not a look)
        const bool settled = in.now > 0.35;
        const float mx = look_ && settled ? in.mouseDX * sens : 0.0f, my = look_ && settled ? in.mouseDY * sens : 0.0f;

        // a click: the piece in the middle (or under the free cursor), seen from the side the eye is on
        if (in.leftClicked) {
            unsigned int id = seen_;
            if (!look_ && in.view.w > 0) id = a_.R.pickAt(int((in.mouseX - in.view.x) / in.view.w * a_.width), int((in.mouseY - in.view.y) / in.view.h * a_.height));
            if (id < a_.insts.size() && !a_.parts[size_t(a_.instPart[id])].world) {
                glideTo_ = int(id);
                glideDir_ = normalize(c.eye - a_.partMiddle(int(id)));
                gliding_ = true;
                led_ = false;
            }
        }
        if (walking) {
            led_ = false;
            gliding_ = false;
        }

        if (led_) {
            // led: the sequence's stations, the mouse looking about from there; the look returns when the wheel turns
            float3 e, at;
            a_.seq.view(u_, e, at);
            // the led eye goes up to what is shown: the open end with the rotor in it, or the rotor's own face
            const float shown = a_.cut && a_.cut != 3 && u_ < 0.3f ? 1.0f : a_.R.params.view == 2 ? 1.0f - std::clamp(std::fabs(u_ - 7.0f) / 0.2f, 0.0f, 1.0f) : 0.0f;
            showing_ += (shown - showing_) * (1.0f - std::exp(-dt * 2.0f));
            const float turning = ((a_.working() && !a_.cut) || (a_.cut == 3 && ownCut_)) && intro_ >= kIntro ? 1.0f - std::clamp((std::max(u_, want_) - 0.02f) / 0.35f, 0.0f, 1.0f) : 0.0f;
            toShaft_ += (turning - toShaft_) * (1.0f - std::exp(-dt * 1.3f));
            if (toShaft_ > 0.001f) {
                // round the front at the motor's height, not through it
                const float w = toShaft_ * toShaft_ * (3.0f - 2.0f * toShaft_);
                const float3 mid = make_float3(20.0f, 1150.0f, 0.0f), c0 = e - mid, c1 = make_float3(452.0f, 1372.0f, 684.0f) - mid;
                const float a0 = std::atan2(c0.z, c0.x), a1 = std::atan2(c1.z, c1.x), r0 = std::hypot(c0.x, c0.z), r1 = std::hypot(c1.x, c1.z);
                const float ang = a0 + (a1 - a0) * w, rr = r0 + (r1 - r0) * w;
                e = mid + make_float3(rr * std::cos(ang), c0.y + (c1.y - c0.y) * w, rr * std::sin(ang));
                at += (make_float3(-8.0f, 1150.0f, 24.0f) - at) * w;
            }
            if (showing_ > 0.001f) {
                const bool field = u_ < 5.5f;
                float3 e2 = field ? make_float3(420.0f, 1205.0f, 150.0f) : make_float3(515.0f, 1262.0f, 690.0f), a2 = field ? make_float3(17.0f, 1150.0f, 0.0f) : make_float3(250.0f, 1175.0f, 325.0f);
                if (field && a_.cut == 2) e2 = make_float3(-60.0f, 1240.0f, 640.0f), a2 = make_float3(5.0f, 1150.0f, 0.0f);   // along the axis: from the side
                if (holds()) e2 = make_float3(638.0f, 1130.0f, 0.0f), a2 = make_float3(17.5f, 1130.0f, 0.0f);   // straight on: both halves alike
                e += (e2 - e) * showing_;
                at += (a2 - at) * showing_;
            }
            if (mapIn_ > 0.001f) {
                // the map takes the left of the picture: the motor moves over to the right of it, and a little away
                const float dist = length(at - e), open = std::clamp(u_ / 6.0f, 0.0f, 1.0f);
                const float3 f = (at - e) * (1.0f / std::max(dist, 1.0f)), rt = normalize(cross(f, make_float3(0.0f, 1.0f, 0.0f)));
                at -= rt * (dist * 0.205f * mapIn_);
                e -= f * (dist * (0.06f + 0.24f * showing_ + 0.30f * open) * mapIn_);
            }
            const bool asked = wheelMoves || !in.pressedKeys.empty() || in.leftClicked || !in.events.empty();
            if (intro_ < kIntro && asked) {
                if (in.events.empty() && !in.pressed(GLFW_KEY_X) && !in.pressed(GLFW_KEY_2) && !in.pressed(GLFW_KEY_3) && !in.pressed(GLFW_KEY_4) && !in.pressed(GLFW_KEY_5) && !in.pressed(GLFW_KEY_6)) a_.cut = 0, a_.R.params.view = 0;
                intro_ = kIntro;
            }
            float k = 1.0f - std::exp(-dt * 4.0f);
            if (intro_ < kIntro) {
                // the opening tells what it is before anything is asked: the car, then down to its motor, cut open and
                // running, then closed again and round to the side it is taken apart from. The wheel or a step ends it
                intro_ += dt;
                const auto part = [&](float t0, float t1) {
                    const float x = std::clamp((intro_ - t0) / (t1 - t0), 0.0f, 1.0f);
                    return x * x * x * (x * (x * 6.0f - 15.0f) + 10.0f);
                };
                const float3 near0 = make_float3(560.0f, 1290.0f, 400.0f), near1 = make_float3(420.0f, 1212.0f, 190.0f), mid = make_float3(17.0f, 1150.0f, 0.0f);
                if (intro_ < 11.2f) {
                    const float w = part(2.4f, 6.2f), in = part(6.6f, 11.6f);
                    e = kFirstEye + (near0 + (near1 - near0) * in - kFirstEye) * w;
                    at = kFirstAt + (mid - kFirstAt) * w;
                } else {
                    // round the front, at the motor's height
                    const float w = part(11.2f, kIntro);
                    const float3 c0 = near1 - mid, c1 = e - mid;
                    const float a0 = std::atan2(c0.z, c0.x), a1 = std::atan2(c1.z, c1.x), r0 = std::hypot(c0.x, c0.z), r1 = std::hypot(c1.x, c1.z);
                    const float ang = a0 + (a1 - a0) * w, rr = r0 + (r1 - r0) * w + 160.0f * std::sin(3.14159f * w);
                    e = mid + make_float3(rr * std::cos(ang), c0.y + (c1.y - c0.y) * w, rr * std::sin(ang));
                    at = mid + (at - mid) * w;
                }
                const bool open = intro_ > 5.6f && intro_ < 12.6f;
                a_.cut = open ? 1 : 0;
                a_.R.params.view = open ? 1 : 0;
                a_.cutAt = 165.0f - 147.5f * (part(5.6f, 7.4f) - part(11.0f, 12.6f));
                k = 1.0f;
            }
            c.eye += (e - c.eye) * k;
            at_ += (at - at_) * k;
            lookX_ -= mx;
            lookY_ = std::clamp(lookY_ - my, -1.2f, 1.2f);
            if (wheelMoves) {
                const float back = std::exp(-dt * 1.2f);
                lookX_ *= back;
                lookY_ *= back;
            }
            c.lookAt(at_);
            c.yaw += lookX_;
            c.pitch = std::clamp(c.pitch + lookY_, -1.5f, 1.5f);
            vel_ = make_float3(0, 0, 0);
        } else if (gliding_) {
            const float3 m = a_.partMiddle(glideTo_);
            const float r = a_.partRadius(glideTo_);
            const float3 e = m + glideDir_ * std::max(1.9f * r + 40.0f, 90.0f);
            const float k = 1.0f - std::exp(-dt * 3.2f);
            c.eye += (e - c.eye) * k;
            MotorCam to = c;
            to.lookAt(m);
            float dy = to.yaw - c.yaw;
            dy -= 6.2831853f * std::round(dy / 6.2831853f);
            c.yaw += dy * k - mx;
            c.pitch += (to.pitch - c.pitch) * k - my;
            if (length(e - c.eye) < 2.0f && std::fabs(dy) < 0.004f) gliding_ = false;
            vel_ = make_float3(0, 0, 0);
        } else {
            c.yaw -= mx;
            c.pitch = std::clamp(c.pitch - my, -1.5f, 1.5f);
            const float3 f = c.forward(), rt = normalize(cross(f, make_float3(0, 1, 0)));
            float3 want = f * fwd + rt * right + make_float3(0, rise, 0);
            const float wl = length(want);
            if (wl > 1.0f) want = want * (1.0f / wl);
            // slower the nearer something is: across the hall in a few steps, along a weld by millimetres
            const float speed = std::clamp(1.15f * (near_ - 0.6f * kHead), 26.0f, 1500.0f) * (in.shift ? 2.6f : 1.0f);
            want = want * speed;
            vel_ += (want - vel_) * (1.0f - std::exp(-dt * 9.0f));
            c.eye += vel_ * dt;
            // a piece watched from close by takes the eye along when the wheel moves it
            if (wheelMoves && anchor_ >= 0 && anchor_ < int(a_.insts.size())) {
                const MotorInstance& x = a_.insts[size_t(anchor_)];
                const float w = 1.0f - std::clamp((anchorFar_ - 420.0f) / 500.0f, 0.0f, 1.0f);
                c.eye += make_float3(x.now[3] - x.last[3], x.now[7] - x.last[7], x.now[11] - x.last[11]) * w;
            }
        }
        // the hall's walls, and nothing passes through a part
        const float3 lo = a_.R.params.roomLo, hi = a_.R.params.roomHi;
        c.eye.x = std::clamp(c.eye.x, lo.x + 250.0f, hi.x - 250.0f);
        c.eye.y = std::clamp(c.eye.y, 120.0f, hi.y - 420.0f);
        c.eye.z = std::clamp(c.eye.z, lo.z + 250.0f, hi.z - 420.0f);
        a_.R.params.eye = c.eye;
        a_.R.probe(probe_);
        near_ = 5000.0f;
        float3 push = make_float3(0, 0, 0);
        for (int i = 0; i < MT_PROBE; ++i) {
            const float d = probe_[size_t(i)];
            near_ = std::min(near_, d);
            if (d < kHead) push += MotorRenderer::probeDirection(i) * -(kHead - d);
        }
        const float pl = length(push);
        if (pl > 0.0f) c.eye += push * (std::min(pl, kHead - near_) / pl);
        if (seen_ < a_.insts.size() && !a_.parts[size_t(a_.instPart[seen_])].world) {
            anchor_ = int(seen_);
            anchorFar_ = std::max(0.0f, length(a_.partMiddle(anchor_) - c.eye) - a_.partRadius(anchor_));
        }
    }

    void present() {
        if (!tex_) {
            glGenTextures(1, &tex_);
            glBindTexture(GL_TEXTURE_2D, tex_);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, 0x812F);   // GL_CLAMP_TO_EDGE
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, 0x812F);
            glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, a_.width, a_.height, 0, GL_RGBA, GL_UNSIGNED_BYTE, nullptr);
            glBindTexture(GL_TEXTURE_2D, 0);
            if (cudaGraphicsGLRegisterImage(&res_, tex_, GL_TEXTURE_2D, cudaGraphicsRegisterFlagsWriteDiscard) != cudaSuccess) {
                cudaGetLastError();
                res_ = nullptr;
            }
        }
        texReady_ = false;
        if (res_ && cudaGraphicsMapResources(1, &res_, 0) == cudaSuccess) {
            cudaArray_t arr = nullptr;
            cudaGraphicsSubResourceGetMappedArray(&arr, res_, 0, 0);
            cudaMemcpy2DToArray(arr, 0, 0, a_.R.params.output, size_t(a_.width) * sizeof(uchar4), size_t(a_.width) * sizeof(uchar4), a_.height, cudaMemcpyDeviceToDevice);
            cudaGraphicsUnmapResources(1, &res_, 0);
            texReady_ = true;
        }
    }
    const void* image(int& w, int& h) override {
        w = a_.width;
        h = a_.height;
        cudaMemcpy(pinned_, a_.R.params.output, size_t(a_.width) * a_.height * sizeof(uchar4), cudaMemcpyDeviceToHost);
        return pinned_;
    }
    unsigned texture(int& w, int& h) override {
        if (!texReady_) return 0;
        w = a_.width;
        h = a_.height;
        return tex_;
    }

    int stage() const { return std::clamp(int(std::ceil(u_ - 0.02f)) - 1, -1, int(a_.seq.stages.size()) - 1); }

    void overlay(const app::Overlay& o) override {
        if (!o.hud) return;
        const theme::Scale S{o.scale};
        const int lang = app::lang() == app::Lang::TR ? 0 : 1;
        const float cx = o.view.x + 0.5f * o.view.w, bottom = o.view.y + o.view.h;
        if (showChecks_) {
            checks(o, S, lang);
            return;
        }
        if (look_ && !holds()) ui::circle(cx, o.view.y + 0.5f * o.view.h, S(2.2f), ui::hex(0xFFFFFF, 0.55f));
        // the step: its number, its name, one sentence on what holds the part
        const int k = stage();
        std::string head, name, note, second;
        if (k < 0) {
            name = L("Bir elektrikli araba motoru", "An electric car's motor");
            note = intro_ < 6.0f ? L("Kendi tasarımımız, hiç üretilmedi. Ön aksta, iki tekerleğin arasında durur.", "Our own design, never built. It sits on the front axle, between the two wheels.")
                                 : L("Boşluk tuşu motoru çalıştırır. Fare tekerleği onu parçalarına ayırır; çalışırken de.", "Space runs the motor. The mouse wheel takes it apart, also while it runs.");
        } else {
            head = std::to_string(k + 1) + " / " + std::to_string(a_.seq.stages.size());
            name = a_.seq.stages[size_t(k)].name[lang];
            note = a_.seq.stages[size_t(k)].note[lang];
        }
        // what is shown says itself: the field with the motor running, the stress at speed
        const int v = a_.R.params.view;
        // the motor at work says what it does and what it costs; for a while after the wheel has moved, the step is named
        // (one that stands and cools carries no current: the field and the stress keep the sentence of what they show)
        const bool tells = v != 5 && (a_.working() || (a_.runShown > 0.02f && sinceWheel_ > 5.0f && v != 1 && v != 2));
        if (v == 5) {
            head.clear();
            name = a_.hold.name();
            note = a_.hold.note();
            second = a_.hold.small();
        } else if (tells && (sinceWheel_ > 5.0f || k < 0)) {
            head.clear();
            name = runName_;
            note = runNote_;
            second = runClock_;
        } else if (tells) {
            // (the step's own name and sentence, above)
        } else if (v == 1 && a_.loadNow >= 0 && a_.loadNow < int(a_.loads.size())) {
            const MotorApp::Load& l = a_.loads[size_t(a_.loadNow)];
            double at = 0.0;
            const double nm = l.torque, kw = a_.run.peakPower(at);   // (at the shaft, as everywhere else on the screen)
            head.clear();
            name = L("Motorun içi, çalışırken", "Inside the motor, running");
            if (l.amps < 1.0f) note = L("Akım yokken yalnız mıknatısların alanı. İki çizgi arasından hep aynı miktar akı geçer.", "No current: the magnets' field alone. The same flux passes between any two lines.");
            else if (l.rpm > 0.0f)
                note = L("Bu hızda gerilim yetmez: akım, mıknatısın alanını zayıflatacak açıda verilir. ", "At this speed the voltage no longer suffices: the current is given at an angle that weakens the magnets' field. ") + theme::num(l.amps, 0) + " A, " + theme::num(nm, 0) + L(" Nm (hesabımız).", " Nm (computed).");
            else {
                // (the greatest current is a peak, held for seconds: it says so, and what the motor can give without end beside it)
                const double ever = lastingPower();
                const bool peak = l.name == "a500" && kw > 0.0;
                note = L("Bakırdaki akım dönen bir alan kurar, rotor onunla birlikte döner", "The current in the copper sets up a turning field and the rotor turns in step with it") +
                       (peak ? L(". Tepede ", ". At the peak ") : std::string(": ")) + theme::num(l.amps, 0) + (peak ? L(" A etkin akımla ", " A rms give ") : L(" A'de ", " A, ")) + theme::num(nm, 0) + " Nm";
                if (peak) note += L(" ve ", " and ") + theme::num(kw, 0) + " kW" + (at > 0 ? L(" (dakikada ", " (at ") + theme::thousands((unsigned long long)(std::round(at / 100.0) * 100.0)) + L(" turda)", " rpm)") : "");
                if (peak && ever > 0.0) note += L("; durmadan en çok ", "; without end at most ") + theme::num(ever, 0) + " kW";
                const double mag = a_.fieldInfo["torque_shares"]["magnet_Nm"].number(), rel = a_.fieldInfo["torque_shares"]["reluctance_Nm"].number();
                if (l.name == "a500" && mag > 0 && rel > 0)
                    note += L(". Torkun ", ". Of the torque ") + theme::num(mag, 0) + L(" Nm'si mıknatısların, ", " Nm are the magnets' and ") + theme::num(rel, 0) + L(" Nm'si çeliğin biçiminin işi (hesabımız).", " Nm the steel's shape (computed).");
                else note += L(" (hesabımız).", " (computed).");
            }
        } else if (v == 2) {
            const double q = a_.R.params.stressScale;
            head.clear();
            name = L("Rotor sacındaki gerilme", "Stress in the rotor's sheet");
            (void)q;
            note = L("Dış kenardaki ince köprü: manyetik alan onu istemez, merkezkaç kuvveti ister. Köprüde ", "The thin bridge at the rim: the field would rather have none, the centrifugal force needs it. In the bridge ") +
                   theme::num(bridgeAt(a_.rpm), 0) + L(" MPa. Sac oda sıcaklığında ", " MPa. At room temperature the sheet starts to stretch for good at ") + theme::num(a_.stressInfo["yield_MPa"]["minimum"].number(), 0) +
                   L("'de kalıcı uzamaya başlar; sıcak rotorda daha erken, hesap bunu katmaz.", "; in a hot rotor sooner, which is not in the calculation.");
        }
        const float fade = v || tells ? 1.0f : k < 0 ? 1.0f : std::clamp(1.6f - 0.1f * sinceWheel_, 0.55f, 1.0f);
        const ui::TextStyle ts = theme::serif(S, 34.0f, ui::withAlpha(theme::text(), fade)), ns = theme::body(S, ui::withAlpha(theme::text(), 0.74f * fade)),
                            hs = theme::mono(S, 16.0f, ui::withAlpha(ui::hex(info_.accent), fade));
        float w = std::min(S(second.empty() ? 980.0f : v == 5 ? 1160.0f : 1180.0f), o.view.w * 0.52f);
        for (const ui::Rect& p : o.panels)   // (centred, and clear of the panel at the left)
            if (p.x < o.view.x + 0.3f * o.view.w && p.y + p.h > bottom - S(200.0f)) w = std::min(w, 2.0f * (cx - p.x - p.w - S(28.0f)));
        w = std::max(w, S(480.0f));
        const float n1 = ui::measureWrapped(w, note, ns, 1.35f), nh = n1 + (second.empty() ? 0.0f : ui::measureWrapped(w, second, ns, 1.35f) + S(2.0f)), y = bottom - S(64.0f) - nh;
        const float tw = ui::measure(name, ts), hw = head.empty() ? 0.0f : ui::measure(head, hs) + S(18.0f);
        // (a section holds bright metal right behind the words: more shade there)
        ui::rectGradient({o.view.x, bottom - S(300.0f), o.view.w, S(300.0f)}, ui::hex(0x000000, 0.0f), ui::hex(0x000000, (a_.cut == 1 || a_.cut == 2 ? 0.86f : a_.working() ? 0.66f : 0.50f) * fade));
        const float x0 = cx - 0.5f * (tw + hw);
        if (!head.empty()) ui::text(x0, y - S(46.0f) + ui::ascent(ts) - ui::ascent(hs), head, hs);
        ui::text(x0 + hw, y - S(46.0f), name, ts);
        const float nw = std::min(w, ui::measure(note, ns));
        ui::textWrapped(cx - 0.5f * nw, y + S(8.0f), w, note, ns, 1.35f);
        if (!second.empty()) {
            const ui::TextStyle fs = theme::body(S, ui::withAlpha(theme::text(), 0.52f * fade));
            ui::textWrapped(cx - 0.5f * std::min(w, ui::measure(second, fs)), y + S(10.0f) + n1, w, second, fs, 1.35f);
        }
        if (v == 5) {
            float under = bottom;
            for (const ui::Rect& p : o.panels)
                if (p.x < o.view.x + 0.3f * o.view.w && p.y > o.view.y + 0.3f * o.view.h) under = p.y;
            a_.hold.draw(o.view, S, under, [&](float r, float deg, float& px, float& py) {
                const MotorParams& q = a_.R.params;
                const float a = deg * 0.0174533f;
                const float3 e = make_float3(a_.cutAt, q.axisAt.y + r * std::sin(a), q.axisAt.z - r * std::cos(a)) - q.eye;
                const float z = std::max(dot(e, q.W), 1.0f);
                px = o.view.x + (dot(e, q.U) / (dot(q.U, q.U) * z) + 1.0f) * 0.5f * o.view.w;
                py = o.view.y + (1.0f - dot(e, q.V) / (dot(q.V, q.V) * z)) * 0.5f * o.view.h;
            });
            return;
        }
        if (!mapOver()) card(o, S, lang);
        scale(o, S);
        legend(o, S);
        if (mapIn_ > 0.01f) {
            // from the top of the picture down to the panel of the controls
            float top = o.view.y + S(36.0f), under = o.view.y + 0.52f * o.view.h;
            for (const ui::Rect& p : o.panels)
                if (p.x < o.view.x + 0.3f * o.view.w && p.y > o.view.y + 0.3f * o.view.h) under = p.y - S(16.0f);
            const float h = std::max(S(560.0f), under - top);
            map_.draw({o.view.x + S(36.0f), top, std::min(S(940.0f), 0.42f * o.view.w), h}, S, a_.run, mapIn_, look_ ? nullptr : cursor_);
        }
    }
    // the map covers the left of the picture: what stood there moves to the right, where the card is otherwise
    bool mapOver() const { return mapIn_ > 0.35f; }
    float keyX(const app::Overlay& o, const theme::Scale& S) const { return mapOver() ? o.view.x + o.view.w - S(400.0f) : o.view.x + S(52.0f); }

    // a number as it is said: thousands apart, no more places than it needs
    static std::string say(double v, int digits) {
        if (!std::isfinite(v)) return "?";
        if (std::fabs(v) < 0.5 * std::pow(10.0, -digits)) v = 0.0;   // (no minus before a nought)
        if (digits == 0 && std::fabs(v) >= 1000.0) return (v < 0 ? "-" : "") + theme::thousands((unsigned long long)(std::llround(std::fabs(v))));
        return theme::num(v, digits);
    }
    static double tidyUp(double v) {
        const double p = std::pow(10.0, std::floor(std::log10(std::max(v, 1.0))) - 1.0);
        return std::round(v / p) * p;
    }
    static double tidy(double v) {   // two leading figures
        const double p = std::pow(10.0, std::floor(std::log10(v)) - 1.0);
        return std::clamp(std::round(v / p) * p, 100.0, 20000.0);
    }
    // what the running motor says at the bottom of the picture: what it does, the two clocks, what suffers most
    void readOut() {
        const MotorRun& r = a_.run;
        const int lang = app::lang() == app::Lang::TR ? 0 : 1;
        if (r.duties.empty()) return;
        const RunDuty& d = r.duties[size_t(r.duty)];
        const bool bench = d.benchRpm > 0.0;
        const std::string kmh = say(r.kmh(), 0) + L(" km/sa", " km/h");
        const double target = bench ? d.benchRpm / MotorRun::kRpmPerKmh : d.kmh;
        if (!a_.working()) runName_ = L("Durdu, soğuyor", "Standing, cooling down");
        else if (!r.on()) runName_ = bench ? L("Duruyor", "Coming to rest") : L("Frende: motor şimdi üreteç, ", "Braking: the motor is a generator now, ") + kmh;
        else if (!r.steady() && r.kmh() < target) runName_ = bench ? L("Tezgâhta hızlanıyor", "Gathering speed on the bench") : L("Kalkıyor, ", "Pulling away, ") + kmh;
        else runName_ = bench ? d.name[lang] + ", " + d.what[lang] : d.grade > 0.0 ? L("Sınama yokuşu: %10, römorkla, ", "Test hill: 10% with a trailer, ") + kmh : d.name[lang] + ", " + kmh;
        // first what it means, in words; the figures and the two clocks in a quieter line under it
        std::string s, figures;
        if (a_.working()) {
            const double kw = r.value("kW"), loss = r.value("loss");
            figures = lang ? say(std::round(r.rpm() / 10.0) * 10.0, 0) + " rpm, " + say(std::fabs(r.torque()), 0) + " Nm of torque. "
                           : "Dakikada " + say(std::round(r.rpm() / 10.0) * 10.0, 0) + " tur, " + say(std::fabs(r.torque()), 0) + " Nm tork. ";
            const std::string lost = loss < 950.0 ? say(std::round(loss / 10.0) * 10.0, 0) + " W" : say(loss * 1e-3, 1) + " kW", power = say(std::fabs(kw), std::fabs(kw) < 10.0 ? 1 : 0) + " kW";
            if (a_.R.params.view == 0 && std::isfinite(loss) && std::fabs(kw) > 0.5)
                s = r.braking() ? L("Frenden ", "It takes ") + power + L(" geri alıyor, ", " back from the brake and loses ") + lost + L(" ısıya gidiyor. ", " as heat. ")
                                : L("Milden ", "The shaft gives ") + power + L(" (", " (") + say(kw * 1.35962, 0) + L(" beygir) çıkıyor, ", " metric hp) and ") + lost + L(" ısıya gidiyor. ", " go as heat. ");
        }
        const auto big = [&](std::string t) {   // (as a sentence begins; none of the names starts with an i or a ı)
            if (!t.empty()) t[0] = char(std::toupper((unsigned char)t[0]));
            return t;
        };
        // (a magnet bears more when less current opposes it: its limit moves with the load, and says so)
        const auto limit = [&](const MotorRun::Strain& q) {
            return (q.byCurrent && r.amps() > 1.0 ? L("bu akımda sınırı ", "limit at this current ") : L("sınırı ", "limit ")) + say(q.limit, 0);
        };
        const auto warm = [&](const MotorRun::Strain& q) {
            return q.name[lang] + ", " + say(q.value, 0) + " °C" + (q.limit > 0.0 ? " (" + limit(q) + ")" : std::string());
        };
        const bool cut = r.cutBack();
        if (cut) {
            const MotorRun::Strain h = r.holding();
            if (h.share > 0.0 && d.grade > 0.0 && r.lasted() > 90.0) {
                // a hill it bore for many minutes, till its heat ended it: one sentence for whoever has never heard of a motor's limits,
                // and nothing before it (the power goes to the quieter line)
                const std::string min = say(std::round(r.lasted() / 60.0), 0), up = say(std::round(r.climbed() / 100.0) * 100.0, 0), now = say(std::round(r.kmh()), 0);
                const bool rotor = h.id == "magnet";     // (they lie inside it, out of sight)
                s = lang ? "The car climbed " + up + " metres in " + min + " minutes, then " + h.name[1] + (rotor ? " in the rotor" : "") + " grew too hot: the motor's electronics cut the power to protect " + (rotor ? "them" : "it") + ", now " + now + " km/h. "
                         : "Araba " + min + " dakikada " + up + " metre tırmandı, sonra " + (rotor ? "rotordaki " : "") + h.name[0] + " çok ısındı: motorun elektroniği " + (rotor ? "onları" : "onu") + " korumak için gücü kıstı, hız saatte " + now + " kilometreye indi. ";
                figures = std::string(L("Bu yokuş gerçek bir yol değil, bizim seçtiğimiz bir sınama yükü. ", "This hill is no real road but a test load we chose. ")) +
                          (lang ? say(std::round(r.rpm() / 10.0) * 10.0, 0) + " rpm, " + say(std::fabs(r.torque()), 0) + " Nm, " : "Dakikada " + say(std::round(r.rpm() / 10.0) * 10.0, 0) + " tur, " + say(std::fabs(r.torque()), 0) + " Nm tork, ") +
                          say(r.value("kW"), 0) + " kW; " + h.name[lang] + " " + say(h.value, 0) + " °C (" + limit(h) + "). ";
            } else if (h.share > 0.0)
                s += big(h.name[lang]) + " " + say(h.value, 0) + " °C, " + limit(h) + L(": motorun elektroniği gücü kısıyor. ", ": the motor's electronics cut the power back. ");
        }
        // a view of its own says what it shows; the metal says what is nearest its limit
        const int v = a_.R.params.view;
        const double bridge = r.value("stress.bridge"), bore = r.value("stress.bore"), pull = r.value("force.tooth_pull_N") + r.value("force.tooth_pull_swing_N");
        const double sway = std::max({r.value("vib.tooth_sway"), r.value("vib.tooth_radial"), r.value("vib.sleeve")});
        const MotorRun::Strain w = r.worst();
        if (v == 1 && r.rpm() > 20.0)
            s += r.braking() ? L("Frende rotor öne geçer, alan onu geri çeker.", "Braking, the rotor runs ahead and the field pulls it back.")
                             : L("Bakırdaki akım dönen bir alan kurar, rotor onunla birlikte döner.", "The current in the copper sets up a turning field and the rotor turns in step with it.");
        else if (v == 2 && std::isfinite(bridge) && std::isfinite(bore))
            // two strains that are not one: the tight fit's, there at rest already, and the spin's, which grows with the square of the speed
            s += L("Rotor mile sıkı geçtiği için dururken de gergindir: göbeğindeki parlak halka ", "The rotor sits tight on the shaft and is strained at rest already: the bright ring at its bore ") + say(bore, 0) +
                 L(" MPa. Dönüş, dış kenardaki ince köprüyü ", " MPa. The spin has taken the thin bridge at the rim from ") + say(r.value("stress.bridge_rest"), 0) + L("'dan ", " to ") + say(bridge, 0) +
                 L(" MPa'ya çıkardı; sac oda sıcaklığında 420'de kalıcı uzamaya başlar, sıcakta daha erken.", " MPa; at room temperature the sheet starts to stretch for good at 420, sooner when hot.");
        else if (v == 3 && hasHeat()) {
            // where the heat arises is another place on every road: said from the losses of this moment
            struct From {
                double w;
                const char *tr, *en;
            } from[3] = {{r.value("loss_copper"), "bakırda", "the copper"}, {r.value("loss_iron"), "saclarda ve mıknatıslarda", "the steel sheets and the magnets"}, {r.value("loss_rubbing"), "rulmanlarla keçenin sürtünmesinde", "the rubbing of bearings and seal"}};
            std::sort(from, from + 3, [](const From& x, const From& y) { return x.w > y.w; });
            if (a_.working() && std::isfinite(from[0].w) && from[0].w > 1.0) {
                s += L("Isı en çok ", "Most of the heat arises in ") + std::string(lang ? from[0].en : from[0].tr);
                if (from[1].w > 0.4 * from[0].w) s += L(", sonra ", ", then in ") + std::string(lang ? from[1].en : from[1].tr);
                s += L(" doğuyor, dıştaki su kanalına akıyor. ", ", and flows to the water channel outside. ");
            }
            if (!cut) s += L("En sıcak yer: ", "The hottest place: ") + warm(r.hottest()) + ".";
            else if (r.holding().id == "magnet") s += L("Rotora su değmiyor: en zor soğuyan yer mıknatıslar.", "No water reaches the rotor, so the magnets cool the slowest.");
        } else if (v == 4 && std::isfinite(sway) && sway > 1e-4) {
            if (a_.cut == 1 && std::isfinite(pull)) s += L("Oklar, rotorun dişleri nasıl çektiği; en uzunu ", "The arrows are the rotor's pull on the teeth; the longest ") + (lang ? say(std::round(pull / 10.0) * 10.0, 0) + " N. " : say(tidyUp(pull / 9.80665), 0) + " kilogramlık bir ağırlık gibi. ");
            s += (a_.cut == 1 && std::isfinite(pull) ? L("Bu çekiş demiri ", "It bends the iron by ") : L("Rotorun çekişi demiri ", "The rotor's pull bends the iron by ")) + say(sway, sway < 0.095 ? 3 : 2) + L(" µm esnetiyor; bir saç teli bunun ", " µm; a hair is ") + say(tidyUp(70.0 / sway), 0) + L(" katı kalınlıkta.", " times as thick.");
        } else if (cut) {
            // (said above: what it is cut back for)
        } else if (a_.working() && w.share < 0.25) {
            // nothing has come near a limit yet: what will, or that nothing does
            s += r.amps() > 100.0 && !r.braking() ? L("Bakırdan ", "The copper carries ") + say(r.amps(), 0) + L(" amper geçiyor: ilk ısınacak yer o.", " amperes: it will be the first to warm.")
                                                  : L("Bu yükte hiçbir yeri sınırına yaklaşmıyor.", "At this load nothing in it comes near its limit.");
        } else if (a_.working())
            s += L("Sınırına en yakın: ", "Nearest its limit: ") + warm(w) + ".";
        else if (r.hottest().share > 0.0)
            s += L("En sıcak yer: ", "The hottest place: ") + warm(r.hottest()) + ".";
        runNote_ = s;
        s = figures;
        const bool turns = r.rpm() > 20.0;
        const std::string n = say(tidy(r.slowNow()), 0), fast = r.rate() < 9.95 ? say(r.rate(), 1) : say(std::round(r.rate()), 0);
        if (turns && r.rate() > 1.05) s += L("Dönüşü ", "The turning is slowed ") + n + L(" kat yavaş, ısınmayı ", " times, the warming hurried ") + fast + L(" kat hızlı izliyorsun. ", " times. ");
        else if (turns) s += L("Dönüşü ", "You see the turning ") + n + L(" kat yavaş, ısınmayı gerçek hızında izliyorsun. ", " times slowed and the warming in true time. ");
        else if (r.rate() > 1.05) s += L("Soğumayı ", "You see the cooling ") + fast + L(" kat hızlı izliyorsun. ", " times hurried. ");
        if (a_.cut == 3 && ownCut_ && a_.runShown > 0.05f && sinceCut_ < 9.0f) s += L("İçi görünsün diye duran parçalardan bir çeyrek kesildi. ", "A quarter of what stands still is cut away to show the inside. ");
        else if (a_.working() && cardAlpha_ < 0.1f && look_ && !showMap_ && u_ <= 4.6f) s += L("Bir parçanın ne yaşadığını okumak için ona bak.", "Look at a piece to read what it goes through.");
        if (u_ > 4.6f && a_.working()) s += L("Her parça, takılıyken yaşayacağını yaşıyor.", "Every piece goes through what it would in the assembled motor.");
        runClock_ = s;
        // the card's live numbers
        cardLive_.clear();
        cardSay_.clear();
        if (card_ >= 0 && card_ < int(a_.runningOf.size()) && a_.runningOf[size_t(card_)] >= 0) {
            const std::vector<Json>& list = a_.running["parts"].items.empty() ? a_.running.items : a_.running["parts"].items;
            const Json& e = list[size_t(a_.runningOf[size_t(card_)])];
            const char* lk = lang ? "en" : "tr";
            bool whole = true;
            // (another sentence where the first would read nought: the first of them whose condition holds, that is, is above nought)
            std::string t = e[lk].text();
            for (size_t i = e["instead"].items.size(); i-- > 0;)
                if (r.eval(e["instead"][i]["when"].text()) > 0.0) t = e["instead"][i][lk].text();
            for (size_t i = 0; i < t.size();) {
                if (t[i] != '{') {
                    cardSay_ += t[i++];
                    continue;
                }
                const size_t end = t.find('}', i), bar = t.find('|', i);
                if (end == std::string::npos) break;
                const bool digits = bar != std::string::npos && bar < end;
                const double q = r.eval(t.substr(i + 1, (digits ? bar : end) - i - 1));
                whole = whole && std::isfinite(q);
                cardSay_ += say(q, digits ? std::atoi(t.c_str() + bar + 1) : 0);
                i = end + 1;
            }
            if (!whole) cardSay_.clear();   // a number it leans on is not there: better nothing
            for (const Json& q : e["live"].items) {
                const double x = r.eval(q["q"].text());
                if (!std::isfinite(x)) continue;
                const std::string unit = q["unit"].type == Json::Type::Object ? q["unit"][lk].text() : q["unit"].text();
                cardLive_.push_back({q[lk].text(), (q.has("sign") && x > 0.5 ? "+" : "") + say(x, int(q["digits"].number(0))) + (unit.empty() ? "" : unit == "%" && lang == 0 ? "" : " " + unit), q["src"].text()});
                if (unit == "%" && lang == 0) cardLive_.back().value = "%" + cardLive_.back().value;
            }
        }
        cardRead_ = card_;
    }
    // the keys to the colours stand on the panels' own dark glass: the hall's white lamp passes behind them
    void backing(const theme::Scale& S, float x, float y, float w, float h, float al = 1.0f) {
        ui::panel({x - S(20.0f), y - S(16.0f), w + S(40.0f), h + S(32.0f)}, ui::withAlpha(theme::glass(), 0.62f * al), ui::withAlpha(theme::glassBorder(), al), S(16.0f));
    }
    // what the light on the running metal means
    void legend(const app::Overlay& o, const theme::Scale& S) {
        if (a_.R.params.view != 0 || a_.runShown < 0.05f) return;
        const int lang = app::lang() == app::Lang::TR ? 0 : 1;
        const float al = std::min(1.0f, a_.runShown), x = mapOver() ? o.view.x + o.view.w - S(keyW_ + 58.0f) : keyX(o, S);
        float y = o.view.y + S(mapOver() ? 232.0f : 190.0f);
        const ui::TextStyle t = theme::small(S, ui::withAlpha(theme::text(), 0.72f * al)), f = theme::small(S, ui::withAlpha(theme::text(), 0.95f * al));
        struct Row {
            ui::Color c;
            std::string a, b;
        };
        std::vector<Row> rows;
        const auto row = [&](ui::Color c, const std::string& a, const std::string& b) { rows.push_back({c, a, b}); };
        if (a_.run.amps() > 1.0) row(ui::hex(0x4FA9FF), L("mavi ışık: akım, telde ileri geri", "blue light: current, to and fro in the wire"), L("her fazda ", "") + say(a_.run.amps(), 0) + L(" A", " A a phase"));
        const MotorRun::Strain hot = a_.run.hottest();
        if (hot.share > 0.0) row(ui::hex(0xE8402A), L("kızıl ışık: ısınan yer", "red light: where it warms"), L("en sıcağı ", "hottest ") + hot.name[lang] + ", " + say(hot.value, 0) + " °C");
        // (the trembling only where it is large enough in the picture to be seen: what is said must be there)
        const float mm = 2.0f * std::tan(0.5f * a_.cam.fovY * 0.0174533f) * std::max(1.0f, length(a_.cam.eye - make_float3(0.0f, 1150.0f, 0.0f))) / float(std::max(a_.height, 1));
        if (a_.enlarged > 1.0f && a_.run.turning() && a_.swings[swingSaid_] * a_.enlarged * 1e-3f > 0.8f * mm) {
            static const char* const kWhat[4][2] = {{"gövde titriyor", "the housing vibrates"}, {"dişler titriyor", "the teeth vibrate"}, {"gömlek titriyor", "the sleeve vibrates"}, {"stator tutulduğu yerde sallanıyor", "the stator swings in its hold"}};
            const float um = a_.swings[swingSaid_];
            row(ui::hex(0xD9DDE3), kWhat[swingSaid_][lang], say(um, um < 0.0095f ? 3 : 2) + L(" µm, ", " µm, enlarged ") + say(tidyUp(a_.enlarged), 0) + L(" kat büyütüldü", " times"));
        }
        if (rows.empty()) return;
        float w = 0.0f;
        for (const Row& q : rows) w = std::max(w, S(48.0f) + ui::measure(q.a, t) + ui::measure(q.b, f));
        keyW_ = std::max(w / S(1.0f), keyW_);   // (the numbers in it change: it grows, and does not breathe with them)
        backing(S, x, y, S(keyW_), S(27.0f) * float(rows.size()) - S(8.0f), al);
        for (const Row& q : rows) {
            ui::rect({x, y + S(5.0f), S(26.0f), S(9.0f)}, ui::withAlpha(q.c, al), S(4.0f));
            ui::text(x + S(38.0f), y - S(1.0f), q.a, t);
            ui::text(x + S(38.0f) + ui::measure(q.a, t) + S(10.0f), y - S(1.0f), q.b, f);
            y += S(27.0f);
        }
    }

    // how far the computation can be trusted: each check with our number, what it is held against, the difference as it
    // came out and the source; under them what was assumed
    void checks(const app::Overlay& o, const theme::Scale& S, int lang) {
        const char* lk = lang ? "en" : "tr";
        const float w = std::min(S(1420.0f), o.view.w - S(120.0f)), pad = S(30.0f), inner = w - 2 * pad, cName = inner * 0.50f, cNum = inner * 0.125f;
        const ui::TextStyle title = theme::serif(S, 30.0f), cap = theme::caption(S, theme::faint()), name = theme::bodyStrong(S), txt = theme::small(S, ui::withAlpha(theme::text(), 0.66f)),
                            num = theme::mono(S, 18.0f), src{ui::Font::Sans, S(14.0f), theme::faint(), 0.0f, false};
        const auto fmt = [](double v) {
            const double a = std::fabs(v);
            return say(v, a >= 100 ? 0 : a >= 10 ? 1 : a >= 1 ? 2 : 3);
        };
        // what was measured first, then another's solver, then exact solutions; our own second routes in a line each
        const Json& page = a_.checks[size_t(std::clamp(showChecks_ - 1, 0, int(a_.checks.size()) - 1))];
        std::vector<Json> rows = page["checks"].items;
        const auto rank = [](const Json& r) {
            const std::string k = r["reference_kind"].text();
            return k.find("measur") != std::string::npos ? 0 : r["id"].text() == "independent" ? 1 : k == "exact solution" ? 2 : k == "calculated by hand" ? 3 : 4;
        };
        std::stable_sort(rows.begin(), rows.end(), [&](const Json& a, const Json& b) { return rank(a) < rank(b); });
        std::vector<std::string> as;
        if (showChecks_ == 1)
            for (const Json* j : {&a_.fieldInfo, &a_.stressInfo})
                for (const Json& a : (*j)["assumptions"][lk].items) as.push_back(a.text());
        else
            for (const Json& a : page["assumptions"][lk].items) as.push_back(a.text());
        const auto kind = [&](const std::string& k, const std::string& r_id) {
            return r_id == "independent" ? L("başkasının çözücüsü", "another's solver") : k == "exact solution" ? L("kesin çözüm", "exact solution") : k == "measured" || k.find("measur") != std::string::npos ? L("ölçüm, yayımlanmış", "measured, published") : k == "published" ? L("yayımlanmış", "published") : k == "computed" || k == "computed another way" ? L("bizim ikinci yolumuz", "our second route") : k == "calculated by hand" ? L("elle hesap", "by hand") : k;
        };
        // the source as it stands on the screen: a link is for the file, here it would run out of its column
        const auto source = [&](const Json& r) {
            std::string from = r["source"].type == Json::Type::Object ? r["source"][lk].text() : r["source"].text();
            for (size_t u = from.find("http"); u != std::string::npos; u = from.find("http")) {
                const size_t e = from.find_first_of(" ;)", u);
                from.erase(u, e == std::string::npos ? std::string::npos : e - u + 1);
            }
            while (!from.empty() && (from.back() == ' ' || from.back() == ',' || from.back() == ';' || from.back() == ':')) from.pop_back();
            return from;
        };
        const float sw = inner - (cName + 2.0f * cNum + inner * 0.10f + S(22.0f));   // (the last column, where it stands)
        float h = pad + S(76.0f);
        std::vector<float> rh;
        for (const Json& r : rows) {
            const float line = ui::measureWrapped(1e6f, "x", src, 1.25f),
                        last = S(13.0f) + ui::measureWrapped(sw, kind(r["reference_kind"].text(), r["id"].text()), txt, 1.25f) + std::min(ui::measureWrapped(sw, source(r), src, 1.25f), 2.0f * line);
            const float a = rank(r) == 4 ? S(37.0f) : std::max(last, S(26.0f) + ui::measureWrapped(cName - S(20.0f), r["text"][lk].text(), txt, 1.22f)) + S(15.0f);
            rh.push_back(a);
            h += a;
        }
        float ah = 0.0f;
        for (const std::string& a : as) ah += ui::measureWrapped(inner, "•  " + a, txt, 1.3f) + S(3.0f);
        h += (as.empty() ? 0.0f : S(44.0f) + ah) + pad;
        // the efficiency's page shows every measured point beside ours, in the map's own colours
        const Json& dots = page["map"];
        const float dotsH = dots.isNull() ? 0.0f : S(352.0f);
        h += dotsH;
        // too tall for the screen: the whole page a little smaller
        const float room = o.view.h - 60.0f * o.scale;
        if (h > room && S(1.0f) > 0.62f * o.scale) {
            checks(o, theme::Scale{S(1.0f) * std::max(0.6f, 0.995f * room / h)}, lang);
            return;
        }
        // in the middle, but clear of the scene's own panel
        float x = o.view.x + 0.5f * (o.view.w - w);
        for (const ui::Rect& p : o.panels)
            if (p.x < o.view.x + 0.3f * o.view.w && p.y + p.h > o.view.y + 0.5f * o.view.h) x = std::max(x, p.x + p.w + 22.0f * o.scale);
        x = std::min(x, o.view.x + o.view.w - w - 20.0f * o.scale);
        const float y = std::max(o.view.y + 30.0f * o.scale, o.view.y + 0.5f * (o.view.h - h));
        ui::shadow({x, y, w, h}, S(20.0f), S(50.0f), theme::shadowColor());
        ui::panel({x, y, w, h}, ui::hex(0x0E1013, 0.93f), theme::glassBorder(), S(20.0f));
        float yy = y + pad;
        const std::string t = showChecks_ == 1 ? L("Alan ve gerilme hesabı ne kadar doğru?", "How right are the field and the stress?") : showChecks_ == 2 ? L("Çalışan motorun kayıpları ve ısısı ne kadar doğru?", "How right are the running motor's losses and heat?")
                                                                                                                                   : L("Titreşim hesabı ne kadar doğru?", "How right is the vibration?");
        ui::text(x + pad, yy, page["title"][lk].text(t), title);
        if (a_.checks.size() > 1) {
            const std::string n = std::to_string(showChecks_) + " / " + std::to_string(a_.checks.size()) + (showChecks_ < int(a_.checks.size()) ? L("   0: sonraki", "   0: next") : L("   0: kapat", "   0: close"));
            ui::text(x + pad + inner - ui::measure(n, cap), yy + S(10.0f), n, cap);
        }
        const float x1 = x + pad + cName, x2 = x1 + cNum, x3 = x2 + cNum, x4 = x3 + inner * 0.10f;
        yy += S(50.0f);
        ui::text(x1, yy, L("Bizim", "Ours"), cap);
        ui::text(x2, yy, L("Karşılaştırılan", "Held against"), cap);
        ui::text(x3 + S(26.0f), yy, L("Fark", "Off by"), cap);
        yy += S(26.0f);
        for (size_t i = 0; i < rows.size(); ++i) {
            const Json& r = rows[i];
            ui::rect({x + pad, yy, inner, 1.0f}, theme::hairline());
            const float t = yy + S(9.0f);
            ui::text(x + pad, t, r["name"][lk].text(), name);
            const bool brief = rank(r) == 4;
            if (!brief) ui::textWrapped(x + pad, t + S(26.0f), cName - S(20.0f), r["text"][lk].text(), txt, 1.22f);
            const std::string unit = r["unit"].text().empty() ? "" : r["unit"].text() == "um" ? " µm" : " " + r["unit"].text();
            // (a stiffness of a hundred million has three figures that are known, not nine)
            const auto sized = [&](double v) { return unit == " %" && lang == 0 ? "%" + fmt(v) : unit == " Nm/rad" && std::fabs(v) >= 1e6 ? fmt(v * 1e-6) + " MNm/rad" : fmt(v) + unit; };
            if (!r["value"].isNull()) ui::text(x1, t, sized(r["value"].number()), num);
            if (!r["reference"].isNull()) ui::text(x2, t, sized(r["reference"].number()), num);
            if (!r["error_pct"].isNull()) {
                const double e = std::fabs(r["error_pct"].number());
                ui::TextStyle en = num;
                en.color = e < 1.0 ? ui::hex(0x9CC79A) : e < 6.0 ? ui::hex(info_.accent) : ui::hex(0xE5764A);
                ui::text(x3 + S(26.0f), t, std::string(e < 0.005 ? "<" : "") + (app::lang() == app::Lang::TR ? "%" : "") + theme::num(std::max(e, 0.01), e < 1 ? 2 : 1) + (app::lang() == app::Lang::TR ? "" : "%"), en);
            }
            const float sx = x4 + S(22.0f);
            const float kh = ui::textWrapped(sx, t + S(2.0f), sw, kind(r["reference_kind"].text(), r["id"].text()), txt, 1.25f);
            if (!brief) ui::textWrapped(sx, t + S(4.0f) + kh, sw, source(r), src, 1.25f, 2);
            yy += rh[i];
        }
        if (dotsH > 0.0f) {
            ui::rect({x + pad, yy, inner, 1.0f}, theme::hairline());
            const auto &rpm = dots["rpm"].items, &nm = dots["torque_Nm"].items;
            const float gap = S(56.0f), dw = 0.5f * (inner - gap), top = yy + S(48.0f), dh = dotsH - S(100.0f);
            for (int side = 0; side < 2; ++side) {
                const auto& e = dots[side ? "ours_eff" : "measured_eff"].items;
                const float dx = x + pad + float(side) * (dw + gap) + S(44.0f), pw = dw - S(44.0f);
                double best = 0.0;
                for (const Json& q : e) best = std::max(best, q.number());
                const std::string say_ = lang ? theme::num(best, 1) + "%" : "%" + theme::num(best, 1);
                ui::text(dx, yy + S(14.0f), side ? L("Aynı noktalar, bizim yöntemimizle", "The same points by our method") : L("Oak Ridge'in ölçtüğü 428 nokta; açık renk: az kayıp", "The 428 points Oak Ridge measured; pale: little is lost"), name);
                const std::string b = L("en iyisi ", "best ") + say_;
                ui::text(dx + pw - ui::measure(b, txt), yy + S(17.0f), b, txt);
                const auto X = [&](double r) { return dx + pw * float(r / 6200.0); };
                const auto Y = [&](double t) { return top + dh * (1.0f - float(t / 400.0)); };
                for (int t = 0; t <= 400; t += 100) {
                    ui::rect({dx, Y(t) - 0.5f, pw, 1.0f}, ui::hex(0xFFFFFF, t ? 0.06f : 0.22f));
                    if (t == 400) ui::text(dx - S(8.0f) - ui::measure("Nm", src), Y(t) - S(26.0f), "Nm", src);
                    ui::text(dx - S(8.0f) - ui::measure(std::to_string(t), src), Y(t) - S(8.0f), std::to_string(t), src);
                }
                for (int r = 0; r <= 6000; r += 2000) {
                    const std::string q = say(r, 0) + (r == 6000 ? L(" d/dk", " rpm") : "");
                    ui::text(X(r) - (r == 6000 ? ui::measure(q, src) - S(20.0f) : 0.5f * ui::measure(q, src)), top + dh + S(8.0f), q, src);
                }
                for (size_t i = 0; i < e.size(); ++i) ui::circle(X(rpm[i].number()), Y(nm[i].number()), S(5.2f), MotorMap::shade(e[i].number()));
            }
            yy += dotsH;
        }
        if (!as.empty()) {
            ui::rect({x + pad, yy, inner, 1.0f}, theme::hairline());
            ui::text(x + pad, yy + S(14.0f), L("Varsaydıklarımız", "What we assumed"), cap);
            yy += S(42.0f);
            for (const std::string& a : as) yy += ui::textWrapped(x + pad, yy, inner, "•  " + a, txt, 1.3f) + S(3.0f);
        }
    }

    // the greatest power the motor can give without end: the map's dashed line (kW, at the shaft)
    double lastingPower() const {
        double most = 0.0;
        for (const MotorRun::Lasting& q : map_.lasting()) most = std::max(most, q.nm[0] * q.rpm / 9549.2966);
        return most;
    }
    // the bridge's peak at a speed, between the solved ones
    double bridgeAt(double rpm) const {
        const auto& rows = a_.stressInfo["by_rpm"].items;
        for (size_t i = 0; i + 1 < rows.size(); ++i) {
            const double a = rows[i]["rpm"].number(), b = rows[i + 1]["rpm"].number();
            if (rpm >= a && rpm <= b && b > a) return rows[i]["bridge"].number() + (rows[i + 1]["bridge"].number() - rows[i]["bridge"].number()) * (rpm - a) / (b - a);
        }
        return a_.stressInfo["peak_MPa"]["bridge"].number();
    }
    // the colours' meaning, and the number at the middle of the view
    void scale(const app::Overlay& o, const theme::Scale& S) {
        const int v = a_.R.params.view;
        if (!v) return;
        if (v == 4) {
            sway(o, S);
            return;
        }
        const float top = v == 1 ? a_.R.params.bTop : v == 3 ? a_.R.params.heatHi : a_.R.params.sTop, low = v == 3 ? a_.R.params.heatLo : 0.0f;
        const std::string unit = v == 1 ? "T" : v == 3 ? "°C" : "MPa";
        const float w = S(20.0f), h = S(v == 1 ? 290.0f : 360.0f), x = keyX(o, S), y = o.view.y + S(mapOver() ? 296.0f : 232.0f);   // clear of the panel below
        const ui::TextStyle tick = theme::mono(S, 15.0f, theme::muted()), title = theme::small(S, theme::text());
        const std::string head = v == 1 ? L("Manyetik alanın gücü", "Strength of the magnetic field") : v == 3 ? L("Sıcaklık", "Temperature") : L("Sac ne kadar zorlanıyor (von Mises)", "Stress in the sheet (von Mises)"),
                          ours = v == 1 ? L("bizim hesabımız, 2B sonlu elemanlar", "our computation, 2D finite elements") : v == 3 ? L("bizim hesabımız, ısı ağı", "our computation, a heat network") : L("bizim hesabımız, düzlem gerilme", "our computation, plane stress");
        // (what stands under it: the operating point solved for, or the speed the stress belongs to)
        std::string under;
        if (v == 1 && a_.working() && a_.loadShown < int(a_.loads.size())) {
            const MotorApp::Load& l = a_.loads[size_t(a_.loadShown)];
            under = L("gösterilen çözüm: ", "the solution shown: ") + say(l.amps, 0) + L(" A, hava aralığında ", " A, in the air gap ") + (a_.flipShown && l.torque > 0.0 ? "-" : "") + say(l.torque, 0) + " Nm";
        } else if (v != 3 && (u_ > 4.3f || v == 2))
            under = v == 1 ? L("Alan, motor topluyken hesaplandı", "Computed for the motor together") : theme::thousands((unsigned long long)(a_.rpm)) + L(" d/dk'da", " rpm");
        const ui::TextStyle faint = theme::small(S, theme::faint());
        const float mark = v == 3 ? S(96.0f) + ui::measure(L("sargının sınırı", "the winding's limit"), title) : v == 2 ? S(80.0f) + ui::measure(L("akma ", "yield ") + std::string("420"), title) : 0.0f;
        backing(S, x, y - S(58.0f), std::max({ui::measure(head, title), ui::measure(ours, faint), under.empty() ? 0.0f : S(250.0f), mark}), h + S(58.0f) + (under.empty() ? S(4.0f) : S(36.0f)));
        const int n = 84;
        for (int i = 0; i < n; ++i) {
            const float t = 1.0f - (i + 0.5f) / n;
            ui::rect({x, y + h * i / n, w, h / n + 1.0f}, heat(t));
        }
        ui::stroke({x, y, w, h}, ui::hex(0xFFFFFF, 0.25f), 0.0f, 1.0f);
        const float every = v == 1 ? 0.5f : v == 3 ? 10.0f : 100.0f;
        const int steps = int((top - low) / every + 0.001f);
        for (int i = 0; i <= steps; ++i) {
            const float q = low + every * i, yy = y + h * (1.0f - (q - low) / (top - low));
            ui::rect({x + w, yy - 0.5f, S(7.0f), 1.0f}, ui::hex(0xFFFFFF, 0.5f));
            // (a place warmer than the colours reach carries the top one: the scale says so)
            const bool over = v == 3 && i == steps && a_.run.hottest().value > top + 0.5;
            ui::text(x + w + S(13.0f), yy - S(10.0f), (over ? "≥ " : "") + theme::num(q, v == 1 ? 1 : 0) + (i == steps ? " " + unit : ""), tick);
        }
        if ((top - low - steps * every) / (top - low) * h > S(17.0f)) ui::text(x + w + S(13.0f), y - S(8.0f), "> " + theme::num(v == 3 ? std::round(top) : top, v == 1 ? 1 : 0), tick);
        if (v == 2) {
            // where this steel yields
            const float sy = float(a_.stressInfo["yield_MPa"]["minimum"].number()), yy = y + h * (1.0f - sy / top);
            ui::rect({x - S(6.0f), yy - 1.0f, w + S(12.0f), 2.0f}, ui::hex(0xFFFFFF, 0.95f));
            ui::text(x + w + S(60.0f), yy - S(10.0f), L("akma ", "yield ") + theme::num(sy, 0), theme::small(S, theme::text()));
        }
        ui::text(x, y - S(58.0f), head, title);
        ui::text(x, y - S(33.0f), ours, faint);
        if (v == 3) {
            const double tl = a_.run.value("limit.winding");
            if (std::isfinite(tl) && tl <= top + 0.5) {
                const float yy = y + h * (1.0f - float(tl - low) / (top - low));
                ui::rect({x - S(6.0f), yy - 1.0f, w + S(12.0f), 2.0f}, ui::hex(0xFFFFFF, 0.95f));
                ui::text(x + w + S(76.0f), yy - S(10.0f), L("sargının sınırı", "the winding's limit"), theme::small(S, theme::text()));
            }
        }
        if (!under.empty()) ui::text(x, y + h + S(16.0f), under, faint);
        if (v == 1) {
            // the copper's own colours: which way the current runs in it. In the section across the axis the eye meets it from the drive end
            const float ky = y + h + S(66.0f), across = a_.cut == 1 ? 1.0f : 0.0f;
            const std::string to = across > 0.0f ? L("akım sana doğru", "current towards you") : L("akım bir yöne", "current one way"), from = across > 0.0f ? L("akım öteye", "current away from you") : L("akım öbür yöne", "current the other way");
            backing(S, x, ky, std::max(ui::measure(to, title), ui::measure(from, title)) + S(38.0f), S(74.0f));
            const std::pair<ui::Color, std::string> rows[] = {{ui::hex(0xF08A3C), to}, {ui::hex(0x7F8FF0), from}, {ui::hex(0x5B5654), L("o an az akım", "little at this instant")}};
            for (int i = 0; i < 3; ++i) {
                ui::rect({x, ky + S(27.0f * i + 5.0f), S(26.0f), S(9.0f)}, rows[i].first, S(4.0f));
                ui::text(x + S(38.0f), ky + S(27.0f * i - 1.0f), rows[i].second, title);
            }
        }
        if (value_ >= 0.0f && look_) {
            const std::string t = theme::num(value_, v == 1 ? 2 : v == 3 ? 1 : 0) + " " + unit;
            const ui::TextStyle ms = theme::mono(S, 21.0f, theme::text());
            const float mx = o.view.x + 0.5f * o.view.w + S(16.0f), my = o.view.y + 0.5f * o.view.h - S(34.0f), tw = ui::measure(t, ms);
            ui::rect({mx - S(8.0f), my - S(4.0f), tw + S(16.0f), S(32.0f)}, ui::hex(0x101216, 0.72f), S(8.0f));
            ui::text(mx, my, t, ms);
        }
    }
    // the trembling's: two colours about nought, micrometres as they are, and how much the picture enlarges them
    void sway(const app::Overlay& o, const theme::Scale& S) {
        const float top = a_.R.params.bendTop, w = S(20.0f), h = S(300.0f), x = keyX(o, S), y = o.view.y + S(mapOver() ? 326.0f : 262.0f);
        const ui::TextStyle tick = theme::mono(S, 15.0f, theme::muted()), title = theme::small(S, theme::text()), faint = theme::small(S, theme::faint());
        backing(S, x, y - S(88.0f), ui::measure(L("Titreşim: ortalama yerinden ne kadar oynuyor", "Vibration: how far it leaves its mean place"), title), h + S(96.0f));
        const int n = 90;
        for (int i = 0; i < n; ++i) {
            const float k = 1.0f - 2.0f * (i + 0.5f) / n, a = std::pow(std::fabs(k), 0.62f);
            const float to[3] = {k > 0 ? 1.0f : 0.29f, 0.62f, k > 0 ? 0.24f : 1.0f};
            ui::rect({x, y + h * i / n, w, h / n + 1.0f}, {0.24f + (to[0] - 0.24f) * a, 0.25f + (to[1] - 0.25f) * a, 0.26f + (to[2] - 0.26f) * a, 1.0f});
        }
        ui::stroke({x, y, w, h}, ui::hex(0xFFFFFF, 0.25f), 0.0f, 1.0f);
        for (int i = -2; i <= 2; ++i) {
            const float yy = y + h * (0.5f - 0.25f * i);
            ui::rect({x + w, yy - 0.5f, S(7.0f), 1.0f}, ui::hex(0xFFFFFF, 0.5f));
            ui::text(x + w + S(13.0f), yy - S(10.0f), (i > 0 ? "+" : "") + theme::num(0.5 * i * top, 2) + (i == 2 ? " µm" : ""), tick);
        }
        ui::text(x + w + S(100.0f), y - S(10.0f), L("dışarı doğru", "outwards"), faint);
        ui::text(x + w + S(100.0f), y + h - S(10.0f), L("içeri doğru", "inwards"), faint);
        ui::text(x, y - S(88.0f), L("Titreşim: ortalama yerinden ne kadar oynuyor", "Vibration: how far it leaves its mean place"), title);
        ui::text(x, y - S(63.0f), L("bizim hesabımız, 2B esneklik", "our computation, 2D elasticity"), faint);
        ui::text(x, y - S(38.0f), a_.run.turning() ? L("resimde ", "enlarged ") + say(tidyUp(a_.enlarged), 0) + L(" kat büyütülmüş", " times in the picture") : L("motor duruyor", "the motor stands"), title);
        if (value_ >= 0.0f && look_ && a_.run.turning()) {
            const std::string t = theme::num(value_, value_ < 0.095f ? 3 : 2) + " µm";
            const ui::TextStyle ms = theme::mono(S, 21.0f, theme::text());
            const float mx = o.view.x + 0.5f * o.view.w + S(16.0f), my = o.view.y + 0.5f * o.view.h - S(34.0f), tw = ui::measure(t, ms);
            ui::rect({mx - S(8.0f), my - S(4.0f), tw + S(16.0f), S(32.0f)}, ui::hex(0x101216, 0.72f), S(8.0f));
            ui::text(mx, my, t, ms);
        }
    }
    static ui::Color heat(float t) {
        t = 0.04f + 0.94f * t;
        const double c[7][3] = {{0.0002189403691192265, 0.001651004631001012, -0.01948089843709184}, {0.1065134194856116, 0.5639564367884091, 3.932712388889277},
                                {11.60249308247187, -3.972853965665698, -15.9423941062914},         {-41.70399613139459, 17.43639888205313, 44.35414519872813},
                                {77.162935699427, -33.40235894210092, -81.80730925738993},          {-71.31942824499214, 32.62606426397723, 73.20951985803202},
                                {25.13112622477341, -12.24266895238567, -23.07032500287172}};
        double v[3];
        for (int k = 0; k < 3; ++k) {
            v[k] = c[6][k];
            for (int i = 5; i >= 0; --i) v[k] = v[k] * t + c[i][k];
        }
        return {float(std::clamp(v[0], 0.0, 1.0)), float(std::clamp(v[1], 0.0, 1.0)), float(std::clamp(v[2], 0.0, 1.0)), 1.0f};
    }

    // the piece looked at: what it is, what it is made of and how, how it sits, what it weighs
    void card(const app::Overlay& o, const theme::Scale& S, int lang) {
        if (card_ < 0 || cardAlpha_ < 0.02f || card_ >= int(a_.parts.size())) return;
        const MotorPartInfo& p = a_.parts[size_t(card_)];
        const float al = cardAlpha_, w = S(430.0f), pad = S(24.0f), inner = w - 2 * pad;
        const ui::TextStyle title = theme::serif(S, 27.0f, ui::withAlpha(theme::text(), al)), cap = theme::caption(S, ui::withAlpha(theme::faint(), al)),
                            txt = theme::small(S, ui::withAlpha(theme::text(), 0.84f * al)), note = theme::small(S, ui::withAlpha(theme::text(), 0.66f * al));
        struct Row {
            std::string cap, text;
        };
        std::vector<Row> rows;
        // while the motor runs the card answers what the piece goes through, live; how it is made waits until it stands
        const bool live = a_.working() && cardRead_ == card_ && (!cardSay_.empty() || !cardLive_.empty());
        if (!p.material[lang].empty()) rows.push_back({L("Malzeme", "Material"), p.material[lang]});
        if (!live && !p.process[lang].empty()) rows.push_back({L("Yapılışı", "Made by"), p.process[lang]});
        if (!live && !p.fit[lang].empty()) rows.push_back({L("Oturuşu", "Fit"), p.fit[lang]});
        if (p.massG > 0.0f) {
            std::string m = p.massG >= 1000.0f ? theme::num(p.massG / 1000.0, 2) + " kg" : theme::num(p.massG, p.massG < 10.0f ? 1 : 0) + " g";
            if (p.places.size() > 1) m = std::to_string(p.places.size()) + " × " + m;
            rows.push_back({L("Kütle", "Mass"), m});
        }
        // numbers, each marked with where it comes from: a standard, our own computation, an assumption
        struct Number {
            std::string name, value, from;
            ui::Color col;
        };
        std::vector<Number> nums;
        const char* lk = lang ? "en" : "tr";
        const auto number = [&](const std::string& what, const std::string& value, const std::string& src) {
            const std::string from = src == "standard" ? L("standart", "standard") : src == "computed" ? L("hesabımız", "computed") : src == "published" ? L("yayımlanmış", "published") : L("varsayım", "assumed");
            const ui::Color col = src == "standard" ? ui::hex(0x8FB6D8) : src == "computed" ? ui::hex(info_.accent) : src == "published" ? ui::hex(0x9CC79A) : ui::hex(0xB9AFA0);
            nums.push_back({what, value, from, col});
        };
        if (live)
            for (const Live& q : cardLive_) number(q.what, q.value, q.src);
        else
            for (const Json& d : p.meta["data"].items) {
                if (nums.size() >= 6) break;
                number(d["name"][lk].text(), d["value"][lk].text(), d["source"].text());
            }
        const std::string& tale = live ? cardSay_ : p.note[lang];
        const ui::TextStyle says = live ? theme::body(S, ui::withAlpha(theme::text(), 0.95f * al)) : note;
        const ui::TextStyle small{ui::Font::Sans, S(14.5f), ui::withAlpha(theme::text(), 0.62f * al), 0.0f, false}, val = theme::mono(S, 14.5f, ui::withAlpha(theme::text(), 0.92f * al));
        float h = pad + ui::measureWrapped(inner, p.name[lang], title, 1.2f) + S(10.0f);
        for (const Number& q : nums) h += ui::measureWrapped(inner, q.name, small, 1.25f) + ui::measureWrapped(inner - S(92.0f), q.value, val, 1.25f) + S(9.0f);
        if (!nums.empty()) h += S(8.0f);
        for (const Row& r : rows) h += S(20.0f) + ui::measureWrapped(inner, r.text, txt, 1.32f) + S(12.0f);
        if (!tale.empty()) h += S(8.0f) + ui::measureWrapped(inner, tale, says, 1.38f) + (live ? S(38.0f) : 0.0f);
        h += pad;
        const float x = o.view.x + o.view.w - w - S(40.0f);
        const float y = std::max(o.view.y + S(150.0f), o.view.y + 0.5f * (o.view.h - h));
        const ui::Rect r{x, y, w, h};
        ui::shadow(r, S(18.0f), S(34.0f), ui::withAlpha(theme::shadowColor(), 0.7f * al));
        ui::panel(r, ui::withAlpha(theme::glass(), al), ui::withAlpha(theme::glassBorder(), al), S(18.0f));
        float yy = y + pad;
        yy += ui::textWrapped(x + pad, yy, inner, p.name[lang], title, 1.2f) + S(10.0f);
        if (live && !tale.empty()) {
            ui::text(x + pad, yy + S(2.0f), L("Çalışırken buna ne oluyor?", "What happens to it at work?"), theme::caption(S, ui::withAlpha(ui::hex(info_.accent), al)));
            yy += S(26.0f);
            yy += ui::textWrapped(x + pad, yy, inner, tale, says, 1.38f) + S(20.0f);
        }
        for (const Row& q : rows) {
            ui::text(x + pad, yy, q.cap, cap);
            yy += S(20.0f);
            yy += ui::textWrapped(x + pad, yy, inner, q.text, txt, 1.32f) + S(12.0f);
        }
        if (!nums.empty()) {
            ui::rect({x + pad, yy, inner, 1.0f}, ui::withAlpha(theme::hairline(), al));
            yy += S(8.0f);
            for (const Number& q : nums) {
                yy += ui::textWrapped(x + pad, yy, inner, q.name, small, 1.25f);
                const ui::TextStyle tag{ui::Font::SansMedium, S(12.5f), ui::withAlpha(q.col, al), 0.0f, false};
                ui::text(x + pad + inner - ui::measure(q.from, tag), yy + S(1.5f), q.from, tag);
                yy += ui::textWrapped(x + pad, yy, inner - S(92.0f), q.value, val, 1.25f) + S(9.0f);
            }
        }
        if (!live && !tale.empty()) ui::textWrapped(x + pad, yy + S(8.0f), inner, tale, says, 1.38f);
    }

    // the panel's rows that every state has: what is shown, how far to trust it
    void shows(app::Status& s) const {
        app::Control v;
        v.kind = app::Control::Kind::Choice;
        v.id = "view";
        v.title = L("Göster", "Show");
        v.items = {L("Metal", "Metal"), L("Manyetik alan", "Magnetic field")};
        if (hasStress()) v.items.push_back(L("Gerilme", "Stress"));
        if (hasStress() && hasHeat()) v.items.push_back(L("Sıcaklık", "Temperature"));
        if (hasStress() && hasHeat() && a_.run.trembles()) v.items.push_back(L("Titreşim", "Vibration"));
        if (hasStress() && hasHeat() && a_.run.trembles() && a_.hold.ok()) v.items.push_back(L("Tutuş", "Hold"));
        v.active = a_.R.params.view;
        v.section = true;
        s.controls.push_back(v);
    }
    void asks(app::Status& s) const {
        if (a_.checks.empty()) return;
        app::Control d;
        d.kind = app::Control::Kind::Button;
        d.id = "checks";
        d.text = !showChecks_ ? L("Hesap ne kadar doğru?", "How right is it?") : showChecks_ < int(a_.checks.size()) ? L("Sonraki doğrulama", "The next checks") : L("Doğrulamayı kapat", "Close the checks");
        d.keys = "0";
        s.controls.push_back(d);
    }
    void status(app::Status& s) override {
        using theme::num;
        s.chips.push_back({std::to_string(a_.pieces) + L(" parça, ", " parts, ") + theme::thousands((unsigned long long)(a_.sheets)) + L(" sac", " sheets"), true});
        s.chips.push_back({num(double(a_.R.instancedTriangles) / 1e6, 1) + L(" milyon üçgen", " million triangles")});
        s.metrics.push_back({L("Kare", "Frame"), num(a_.R.renderMs + a_.R.dlssMs + a_.R.displayMs, 1) + " ms"});
        app::Control c;
        c.kind = app::Control::Kind::Slider;
        c.id = "apart";
        c.title = L("Söküm", "Apart");
        c.value = a_.seq.end() > 0 ? want_ / a_.seq.end() : 0.0f;
        const int k = stage();
        c.text = k < 0 ? L("toplu", "together") : std::to_string(k + 1) + " / " + std::to_string(a_.seq.stages.size());
        s.controls.push_back(c);
        if (holds()) {
            // (the road waits: only what belongs to the hold)
            shows(s);
            app::Control m;
            m.kind = app::Control::Kind::Choice;
            m.id = "moment";
            m.title = L("An", "Moment");
            m.items = {L("Frene geçerken", "Turning to braking"), L("Kalkarken", "Pulling away")};
            m.active = a_.hold.what();
            s.controls.push_back(m);
            asks(s);
            return;
        }
        // the motor at work: the button, the road, how slow the turning is seen
        app::Control b;
        b.kind = app::Control::Kind::Button;
        b.id = "run";
        b.text = a_.run.on() ? L("Durdur", "Stop") : L("Çalıştır", "Run");
        b.keys = L("Boşluk", "Space");
        b.strong = !a_.run.on();
        s.controls.push_back(b);
        app::Control y;
        y.kind = app::Control::Kind::Choice;
        y.id = "duty";
        y.title = L("Yol", "Road");
        const char* shortTr[] = {"Şehir", "Otoyol", "Yokuş", "Son hız", "Tam yük"};
        const char* shortEn[] = {"Town", "Motorway", "Hill", "Top speed", "Full load"};
        for (size_t i = 0; i < a_.run.duties.size() && i < 5; ++i) y.items.push_back(L(shortTr[i], shortEn[i]));
        y.active = a_.run.duty;
        s.controls.push_back(y);
        app::Control z;
        z.kind = app::Control::Kind::Slider;
        z.id = "slow";
        z.title = L("Ağır çekim", "Slow motion");
        const double slow = a_.R.params.view == 4 ? slowTremble_ : slowTurn_;
        z.value = float(std::log(slow / 100.0) / std::log(200.0));
        z.mark = float(std::log(5.0) / std::log(200.0));
        z.text = say(slow, 0) + L(" kat", " times");
        s.controls.push_back(z);
        if (hasField() || hasStress()) {
            shows(s);
            if (a_.R.params.view == 1 && a_.loads.size() > 1 && !a_.working()) {   // (running, the drive gives the current)
                app::Control q;
                q.kind = app::Control::Kind::Choice;
                q.id = "amps";
                q.title = L("Akım, A", "Current, A");
                for (const auto& l : a_.loads)
                    if (!l.own) q.items.push_back(l.rpm > 0 ? theme::thousands((unsigned long long)(l.rpm)) + L(" d/dk", " rpm") : num(l.amps, 0));
                q.active = a_.loadNow;
                s.controls.push_back(q);
            }
            if (a_.R.params.view == 2 && a_.R.params.stressFitTex && !a_.working()) {   // (another speed needs the fit and the spin apart)
                app::Control q;
                q.kind = app::Control::Kind::Slider;
                q.id = "rpm";
                q.title = L("Devir", "Speed");
                q.value = a_.rpm / 21600.0f;
                q.mark = 18000.0f / 21600.0f;
                q.text = theme::thousands((unsigned long long)(a_.rpm)) + L(" d/dk", " rpm");
                s.controls.push_back(q);
            }
        }
        if (map_.ok()) {
            app::Control m;
            m.kind = app::Control::Kind::Button;
            m.id = "map";
            m.text = showMap_ ? L("Haritayı kapat", "Close the map") : L("Verim haritası", "Efficiency map");
            m.keys = "V";
            s.controls.push_back(m);
        }
        asks(s);
        app::Control k3;
        k3.kind = app::Control::Kind::Choice;
        k3.id = "cut";
        k3.title = L("Kesit", "Section");
        k3.items = {L("Yok", "None"), L("Eksene dik", "Across"), L("Eksen boyunca", "Along"), L("Çeyrek", "Quarter")};
        k3.active = a_.cut;
        s.controls.push_back(k3);
        if (a_.cut == 1 || a_.cut == 2) {
            app::Control q;
            q.kind = app::Control::Kind::Slider;
            q.id = "cutat";
            q.title = L("Yeri", "Place");
            q.value = a_.cut == 1 ? (a_.cutAt + 112.0f) / 224.0f : (a_.cutAt + 120.0f) / 240.0f;
            q.text = num(a_.cutAt, 0) + " mm";
            s.controls.push_back(q);
        }
    }

    void screenshot(app::Host& host) override {
        a_.save(host.capturePath());
        host.toast(L("Ekran görüntüsü kaydedildi", "Screenshot saved"));
    }
    void reload(app::Host& host) override {
        a_.loadConfig();
        std::string err;
        if (!a_.R.compile(err)) {
            host.toast(L("Derleme hatası: ", "Compile error: ") + err.substr(0, 200));
            std::fprintf(stderr, "%s\n", err.c_str());
            return;
        }
        a_.applyLook();
        if (a_.seq.load(a_.root + "/scenes/motor_sequence.json", err)) a_.seq.link(a_.parts);
        a_.bakeRoom();
        a_.R.dlssFrame.reset = true;
        host.toast(L("Ayarlar ve programlar yeniden yüklendi", "Settings and programs reloaded"));
    }
    void unload() override {
        if (res_) cudaGraphicsUnregisterResource(res_);
        res_ = nullptr;
        if (tex_ && glfwGetCurrentContext()) glDeleteTextures(1, &tex_);
        if (glfwGetCurrentContext()) map_.release();
        tex_ = 0;
        texReady_ = false;
        a_.release();
        if (pinned_) cudaFreeHost(pinned_);
        pinned_ = nullptr;
    }
    ~MotorLive() override { unload(); }

private:
    app::SceneInfo info_ = describe();
    MotorApp a_;
    uchar4* pinned_ = nullptr;
    GLuint tex_ = 0;
    cudaGraphicsResource_t res_ = nullptr;
    bool texReady_ = false, started_ = false, look_ = true;
    float intro_ = 0.0f, showing_ = 0.0f, toShaft_ = 0.0f;
    float want_ = 0.0f, u_ = 0.0f, sinceWheel_ = 0.0f;   // the wheel's place, the parts' place behind it
    float spin_ = 0.0f;                                  // the opening's own turning
    double angle_ = 0.0;                                 // the rotor's, as shown
    double slowTurn_ = 500.0, slowTremble_ = 1000.0;     // how many times slowed: the turning, the trembling
    float keyW_ = 0.0f;                                  // the width of the key to the light on the running metal
    bool ownCut_ = false;                                // the section a view or the running made for itself
    float sinceCut_ = 0.0f;                              // seconds since the running motor was cut open
    int swingSaid_ = 0;                                  // what the legend names as swinging, and for how long another has
    float swingFor_ = 0.0f;
    bool noWindow_ = false;                              // he has closed the quarter the running opens
    struct Live {
        std::string what, value, src;
    };
    std::string runName_, runNote_, runClock_, cardSay_;
    std::vector<Live> cardLive_;
    MotorMap map_;                                       // the map of efficiency, opened over the left of the picture
    bool showMap_ = false;
    float mapIn_ = 0.0f, cursor_[2] = {0.0f, 0.0f};
    int cardRead_ = -1;
    float sinceRead_ = 1.0f;
    bool led_ = true, gliding_ = false;
    float3 at_{0, 1150, 0}, glideDir_{0, 0, 1}, vel_{0, 0, 0};
    int glideTo_ = -1, anchor_ = -1;
    float anchorFar_ = 1e9f, lookX_ = 0.0f, lookY_ = 0.0f, zoom_ = 0.0f, near_ = 1000.0f;
    std::vector<float> probe_;
    unsigned int seen_ = 0xFFFFFFFFu;
    int aimed_ = -1, card_ = -1;
    int showChecks_ = 0;                                 // the page of them on the screen, 0: none
    float aimedFor_ = 0.0f, cardAlpha_ = 0.0f, value_ = -1.0f;
};

}   // namespace

namespace motor {
app::SceneInfo info() { return MotorLive::describe(); }
std::unique_ptr<app::Scene> make() { return MotorLive::make(); }
int cli(int argc, char** argv) { return runMotorCli(argc, argv); }
}   // namespace motor
