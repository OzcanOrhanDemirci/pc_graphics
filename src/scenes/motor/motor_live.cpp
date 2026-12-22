// Scene 14 "Motor" inside the application. The wheel takes the motor apart and puts it back; the mouse looks and W A S D
// move the eye, slower the nearer it is to something, so the same keys cross the hall and creep along a weld. Until the
// first step the eye is led (the sequence's own stations); a click glides to the piece in the middle of the view. A piece
// looked at from close by takes the eye along when the wheel moves it.
#include "app/scene.h"
#include "app/theme.h"
#include "scenes/motor/motor_app.h"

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
        i.description = L("Fare tekerleği motoru bir ustanın söktüğü sırayla parçalarına ayırır, daha da çevirince fabrikanın üretim hattını tersine "
                          "yürütür. Her parçaya bir karıştan bakılır; içindeki manyetik alan ve gerilme hesaplanıp metalin üstünde gösterilir.",
                          "The mouse wheel takes the motor apart in the order a mechanic would and, turned further, runs the factory line backwards. "
                          "Any piece can be looked at from a hand's breadth; the magnetic field and the stress inside it are computed and shown on the metal.");
        i.details = {
            {L("Ölçüden kurulan parçalar", "Parts built from dimensions"),
             L("Hazır model yok: her parça ölçülerinden kodla kurulur. Rulman ölçüleri, cıvatalar ve kama dişleri standartlardan gelir, "
               "geri kalanı kendi tasarımımızdır. Hiçbir üreticinin motoru değildir.",
               "There is no ready-made model: every part is built in code from its dimensions. Bearings, bolts and the spline follow their standards, "
               "the rest is our own design. It is no manufacturer's motor.")},
            {L("Takım izleri", "Tool marks"),
             L("Bir yüzey doku resmi taşımaz, nasıl işlendiğini bilir: tornanın ilerlemesini, takımın uç yarıçapını, frezenin yolunu. İz, bakılan "
               "noktada bunlardan hesaplanır ve pikselin kapladığı alana göre süzülür; ne kadar yaklaşılırsa yaklaşılsın keskin kalır.",
               "A surface carries no picture of itself; it knows how it was machined: the lathe's feed, the tool's nose radius, the mill's path. The "
               "mark is computed from these at the point looked at and filtered to the pixel's reach, so it stays sharp however close the eye comes.")},
            {L("Alan ve gerilme", "Field and stress"),
             L("Motorun manyetik alanı ve dönen rotor sacının gerilmesi kendi yazdığımız sonlu elemanlarla çözüldü. 500 A'de 350 Nm; 18.000 d/dk'da "
               "mıknatısların üstündeki ince köprüde 318 MPa, çelik 420'de akar. Alan o köprüyü istemez, merkezkaç kuvveti ister.",
               "The motor's magnetic field and the stress in the spinning rotor sheet are solved with finite elements we wrote ourselves. 350 Nm at 500 A; "
               "318 MPa at 18,000 rpm in the thin bridge over the magnets, where the steel yields at 420. The field wants that bridge gone, the centrifugal force wants it there.")},
            {L("Ne kadar doğru?", "How right is it?"),
             L("Aynı çözücü, ölçülmüş bir motora, 2004 Prius'unkine uygulandı: hiçbir şey ayarlanmadan tepe tork ortalama %8,9 yüksek çıktı. Bütün "
               "karşılaştırmalar ve varsayımlar sahnede 4 tuşundadır; kartlardaki her sayının kaynağı yanında yazar.",
               "The same solver was put to a measured motor, that of the 2004 Prius: with nothing adjusted, its peak torque came out 8.9% high on average. All "
               "comparisons and assumptions are behind key 4 in the scene, and every number on a card says where it comes from.")},
            {L("Hareket eden parçada ışık", "Light on parts that move"),
             L("Parçalar hareket ettiği için üstlerine ışık pişirilmez. Her karede ışık yolları OptiX ile yeniden izlenir, kareleri NVIDIA DLSS Ray "
               "Reconstruction birleştirir. Salonun kendi ışığı açılışta bir kez hesaplanır.",
               "Because the parts move, no light is baked onto them. The light paths are traced again every frame with OptiX and NVIDIA DLSS Ray "
               "Reconstruction combines the frames. The hall's own light is computed once at the start.")},
            {L("Teşekkür", "Credits"),
             L("Prius ölçümleri: Oak Ridge Ulusal Laboratuvarı. Sacın mıknatıslanma eğrisi: thyssenkrupp Steel ürün bilgisi. NVIDIA DLSS (NVIDIA RTX SDK).",
               "Prius measurements: Oak Ridge National Laboratory. The sheet's magnetisation curve: thyssenkrupp Steel product information. NVIDIA DLSS (NVIDIA RTX SDK).")}};
        i.tags = {L("Mühendislik", "Engineering"), L("Yol izleme", "Path tracing"), L("Sonlu elemanlar", "Finite elements")};
        i.image = "assets/gallery/motor.jpg";
        i.accent = 0xD98A4E;
        i.keys = {{L("Sökme ve takma", "Apart and together"),
                   {{L("Tekerlek", "Wheel"), L("Parçalarına ayır, geri topla", "Take apart, put back")},
                    {"←|→", L("Önceki, sonraki adım", "Previous, next step")},
                    {L("Boşluk", "Space"), L("Motoru çalıştır, durdur", "Run the motor, stop it")},
                    {"1|2|3", L("Metal, manyetik alan, gerilme", "Metal, magnetic field, stress")},
                    {"4", L("Hesabın doğrulaması ve varsayımları", "The computation's checks and assumptions")},
                    {"X", L("Kesit: eksene dik, eksen boyunca, yok", "Section: across, along, none")},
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
    }
    bool hasField() const { return !a_.loads.empty(); }
    bool hasStress() const { return a_.R.params.stressTex != 0; }
    void setView(int k) {
        if ((k == 1 && !hasField()) || (k == 2 && !hasStress())) return;
        a_.R.params.view = k;
        // a closed motor shows nothing of either: the wheel goes where it can be seen, the eye with it, if it is still led
        if (k == 1 && u_ < 4.2f && want_ < 4.2f) {
            want_ = 0.0f;                    // together and running, cut open across the axis
            a_.cut = 1;
            a_.cutAt = 17.5f;
        }
        if (k != 1 && a_.cut) a_.cut = 0;
        if (k == 2 && u_ < 6.9f && want_ < 6.9f) want_ = 7.0f;
    }

    void home() {
        want_ = 0.0f;
        a_.cut = 0;
        a_.R.params.view = 0;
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
            if (e.id == "run") running_ = !running_;
            if (e.id == "checks") showChecks_ = !showChecks_;
            if (e.id == "view" && e.item >= 0) setView(e.item);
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
        if (in.pressed(GLFW_KEY_X)) setCut((a_.cut + 1) % 3);
        if (in.pressed(GLFW_KEY_4)) showChecks_ = !showChecks_;
        for (int k = 0; k < 3; ++k)
            if (in.pressed(GLFW_KEY_1 + k)) setView(k);
        if (in.pressed(GLFW_KEY_UP)) a_.exposureEv += 0.25f;
        if (in.pressed(GLFW_KEY_DOWN)) a_.exposureEv -= 0.25f;
        if (in.pressed(GLFW_KEY_SPACE)) running_ = !running_;
        if (in.pressed(GLFW_KEY_RIGHT)) want_ = std::min(end, std::floor(want_ + 1.001f));
        if (in.pressed(GLFW_KEY_LEFT)) want_ = std::max(0.0f, std::ceil(want_ - 1.001f));

        // the wheel: a notch is an eighth of a step (held Shift: a half); the parts follow it with a little weight
        if (in.scroll != 0.0f) {
            want_ = std::clamp(want_ - in.scroll * (in.shift ? 0.5f : 0.14f), 0.0f, end);
            sinceWheel_ = 0.0f;
        }
        sinceWheel_ += dt;
        const float before = u_;
        u_ += (want_ - u_) * (1.0f - std::exp(-dt * 5.5f));
        if (std::fabs(want_ - u_) < 1e-4f) u_ = want_;

        // the rotor: in slow motion, only while it sits in its bearings
        const float can = 1.0f - std::clamp((u_ - 4.42f) / 0.06f, 0.0f, 1.0f);
        const float goal = running_ ? 0.85f * can : 0.0f;             // radians a second
        spin_ += (goal - spin_) * (1.0f - std::exp(-dt * 1.6f));
        angle_ += spin_ * dt;
        if (angle_ > 6.2831853f * 1000.0f) angle_ = 0.0f;
        a_.wheelAngle = angle_ / 9.0f;                                // the gearbox's ratio
        const float car = std::clamp(1.0f - u_ * 0.8f, 0.0f, 1.0f);
        a_.carShown += (car - a_.carShown) * (1.0f - std::exp(-dt * 4.0f));

        a_.pose(u_, angle_);
        move(host, in, dt, u_ != before);
        a_.render(dt);
        seen_ = a_.R.pickAt(a_.width / 2, a_.height / 2);
        value_ = a_.R.params.view ? a_.R.valueAt(a_.width / 2, a_.height / 2) : -1.0f;
        const int part = seen_ < a_.insts.size() ? a_.instPart[seen_] : -1;
        if (part != aimed_) {
            aimed_ = part;
            aimedFor_ = 0.0f;
        }
        aimedFor_ += dt;
        if (aimed_ >= 0 && !a_.parts[size_t(aimed_)].world && aimedFor_ > 0.18f) card_ = aimed_;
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
            const float shown = a_.cut == 1 && u_ < 0.3f ? 1.0f : a_.R.params.view == 2 ? 1.0f - std::clamp(std::fabs(u_ - 7.0f) / 0.2f, 0.0f, 1.0f) : 0.0f;
            showing_ += (shown - showing_) * (1.0f - std::exp(-dt * 2.0f));
            if (showing_ > 0.001f) {
                const bool field = u_ < 5.5f;
                const float3 e2 = field ? make_float3(420.0f, 1205.0f, 150.0f) : make_float3(515.0f, 1262.0f, 690.0f), a2 = field ? make_float3(17.0f, 1150.0f, 0.0f) : make_float3(250.0f, 1175.0f, 325.0f);
                e += (e2 - e) * showing_;
                at += (a2 - at) * showing_;
            }
            const bool asked = wheelMoves || !in.pressedKeys.empty() || in.leftClicked || !in.events.empty();
            if (intro_ < kIntro && asked) {
                if (in.events.empty() && !in.pressed(GLFW_KEY_X) && !in.pressed(GLFW_KEY_2) && !in.pressed(GLFW_KEY_3)) a_.cut = 0, a_.R.params.view = 0;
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
        if (look_) ui::circle(cx, o.view.y + 0.5f * o.view.h, S(2.2f), ui::hex(0xFFFFFF, 0.55f));
        // the step: its number, its name, one sentence on what holds the part
        const int k = stage();
        std::string head, name, note;
        if (k < 0) {
            name = L("Elektrikli arabayı yürüten motor", "The motor that drives an electric car");
            note = intro_ < 6.0f ? L("Arka aksta, iki tekerleğin arasında durur.", "It sits on the rear axle, between the two wheels.") : L("Fare tekerleğini çevir: parçalarına ayrılır.", "Turn the mouse wheel: it comes apart.");
        } else {
            head = std::to_string(k + 1) + " / " + std::to_string(a_.seq.stages.size());
            name = a_.seq.stages[size_t(k)].name[lang];
            note = a_.seq.stages[size_t(k)].note[lang];
        }
        // what is shown says itself: the field with the motor running, the stress at speed
        const int v = a_.R.params.view;
        if (v == 1 && a_.loadNow >= 0 && a_.loadNow < int(a_.loads.size())) {
            const MotorApp::Load& l = a_.loads[size_t(a_.loadNow)];
            const double nm = l.torque, kw = a_.fieldInfo["rating"]["peak_power_kW"].number(), at = a_.fieldInfo["rating"]["peak_power_rpm"].number();
            head.clear();
            name = L("Motorun içi, çalışırken", "Inside the motor, running");
            if (l.amps < 1.0f) note = L("Akım yokken yalnız mıknatısların alanı. İki çizgi arasından hep aynı miktar akı geçer.", "No current: the magnets' field alone. The same flux passes between any two lines.");
            else if (l.rpm > 0.0f)
                note = L("Bu hızda gerilim yetmez: akım, mıknatısın alanını zayıflatacak açıda verilir. ", "At this speed the voltage no longer suffices: the current is given at an angle that weakens the magnets' field. ") + theme::num(l.amps, 0) + " A, " + theme::num(nm, 0) + L(" Nm (hesabımız).", " Nm (computed).");
            else {
                note = L("Bakırdaki akım dönen bir alan kurar, rotor onu izler: ", "The current in the copper sets up a turning field and the rotor follows it: ") + theme::num(l.amps, 0) + L(" A'de ", " A, ") + theme::num(nm, 0) + " Nm";
                if (l.name == "a500" && kw > 0.0) note += L(", en çok ", ", at most ") + theme::num(kw, 0) + " kW" + (at > 0 ? L(" (", " (at ") + theme::thousands((unsigned long long)(at)) + L(" d/dk'da)", " rpm)") : "");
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
                   theme::num(bridgeAt(a_.rpm), 0) + L(" MPa; çeliğin akma sınırı ", " MPa; the steel yields at ") + theme::num(a_.stressInfo["yield_MPa"]["minimum"].number(), 0) + ".";
        }
        const float fade = v ? 1.0f : k < 0 ? 1.0f : std::clamp(1.6f - 0.1f * sinceWheel_, 0.55f, 1.0f);
        const ui::TextStyle ts = theme::serif(S, 34.0f, ui::withAlpha(theme::text(), fade)), ns = theme::body(S, ui::withAlpha(theme::text(), 0.74f * fade)),
                            hs = theme::mono(S, 16.0f, ui::withAlpha(ui::hex(info_.accent), fade));
        const float w = std::min(S(980.0f), o.view.w * 0.5f);
        const float nh = ui::measureWrapped(w, note, ns, 1.35f), y = bottom - S(64.0f) - nh;
        const float tw = ui::measure(name, ts), hw = head.empty() ? 0.0f : ui::measure(head, hs) + S(18.0f);
        ui::rectGradient({o.view.x, bottom - S(260.0f), o.view.w, S(260.0f)}, ui::hex(0x000000, 0.0f), ui::hex(0x000000, 0.42f * fade));
        const float x0 = cx - 0.5f * (tw + hw);
        if (!head.empty()) ui::text(x0, y - S(46.0f) + ui::ascent(ts) - ui::ascent(hs), head, hs);
        ui::text(x0 + hw, y - S(46.0f), name, ts);
        const float nw = std::min(w, ui::measure(note, ns));
        ui::textWrapped(cx - 0.5f * nw, y + S(8.0f), w, note, ns, 1.35f);
        card(o, S, lang);
        scale(o, S);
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
            return theme::num(v, a >= 100 ? 0 : a >= 10 ? 1 : a >= 1 ? 2 : 3);
        };
        // what was measured first, then another's solver, then exact solutions; our own second routes in a line each
        std::vector<Json> rows = a_.checks["checks"].items;
        const auto rank = [](const Json& r) {
            const std::string k = r["reference_kind"].text();
            return k.find("measur") != std::string::npos ? 0 : r["id"].text() == "independent" ? 1 : k == "exact solution" ? 2 : k == "calculated by hand" ? 3 : 4;
        };
        std::stable_sort(rows.begin(), rows.end(), [&](const Json& a, const Json& b) { return rank(a) < rank(b); });
        std::vector<std::string> as;
        for (const Json* j : {&a_.fieldInfo, &a_.stressInfo})
            for (const Json& a : (*j)["assumptions"][lk].items) as.push_back(a.text());
        const auto kind = [&](const std::string& k, const std::string& r_id) {
            return r_id == "independent" ? L("başkasının çözücüsü", "another's solver") : k == "exact solution" ? L("kesin çözüm", "exact solution") : k == "measured" || k.find("measur") != std::string::npos ? L("ölçüm, yayımlanmış", "measured, published") : k == "published" ? L("yayımlanmış", "published") : k == "computed" || k == "computed another way" ? L("bizim ikinci yolumuz", "our second route") : k == "calculated by hand" ? L("elle hesap", "by hand") : k;
        };
        float h = pad + S(76.0f);
        std::vector<float> rh;
        for (const Json& r : rows) {
            const float a = rank(r) == 4 ? S(37.0f) : S(26.0f) + ui::measureWrapped(cName - S(20.0f), r["text"][lk].text(), txt, 1.22f) + S(15.0f);
            rh.push_back(a);
            h += a;
        }
        float ah = 0.0f;
        for (const std::string& a : as) ah += ui::measureWrapped(inner, "•  " + a, txt, 1.3f) + S(3.0f);
        h += (as.empty() ? 0.0f : S(44.0f) + ah) + pad;
        const float x = o.view.x + 0.5f * (o.view.w - w), y = std::max(o.view.y + S(40.0f), o.view.y + 0.5f * (o.view.h - h));
        ui::shadow({x, y, w, h}, S(20.0f), S(50.0f), theme::shadowColor());
        ui::panel({x, y, w, h}, ui::hex(0x0E1013, 0.93f), theme::glassBorder(), S(20.0f));
        float yy = y + pad;
        ui::text(x + pad, yy, L("Hesap ne kadar doğru?", "How right is the computation?"), title);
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
            const std::string unit = r["unit"].text().empty() ? "" : " " + r["unit"].text();
            if (!r["value"].isNull()) ui::text(x1, t, fmt(r["value"].number()) + unit, num);
            if (!r["reference"].isNull()) ui::text(x2, t, fmt(r["reference"].number()) + unit, num);
            if (!r["error_pct"].isNull()) {
                const double e = std::fabs(r["error_pct"].number());
                ui::TextStyle en = num;
                en.color = e < 1.0 ? ui::hex(0x9CC79A) : e < 6.0 ? ui::hex(info_.accent) : ui::hex(0xE5764A);
                ui::text(x3 + S(26.0f), t, (app::lang() == app::Lang::TR ? "%" : "") + (e < 0.005 ? std::string("0") : theme::num(e, e < 1 ? 2 : 1)) + (app::lang() == app::Lang::TR ? "" : "%"), en);
            }
            const float sx = x4 + S(22.0f), sw = x + pad + inner - sx;
            const float kh = ui::textWrapped(sx, t + S(2.0f), sw, kind(r["reference_kind"].text(), r["id"].text()), txt, 1.25f);
            if (!brief) ui::textWrapped(sx, t + S(4.0f) + kh, sw, r["source"].text(), src, 1.25f, 2);
            yy += rh[i];
        }
        if (!as.empty()) {
            ui::rect({x + pad, yy, inner, 1.0f}, theme::hairline());
            ui::text(x + pad, yy + S(14.0f), L("Varsaydıklarımız", "What we assumed"), cap);
            yy += S(42.0f);
            for (const std::string& a : as) yy += ui::textWrapped(x + pad, yy, inner, "•  " + a, txt, 1.3f) + S(3.0f);
        }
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
        const float top = v == 1 ? a_.R.params.bTop : a_.R.params.sTop;
        const std::string unit = v == 1 ? "T" : "MPa";
        const float w = S(20.0f), h = S(360.0f), x = o.view.x + S(52.0f), y = o.view.y + S(232.0f);   // clear of the panel below
        const int n = 84;
        for (int i = 0; i < n; ++i) {
            const float t = 1.0f - (i + 0.5f) / n;
            ui::rect({x, y + h * i / n, w, h / n + 1.0f}, heat(t));
        }
        ui::stroke({x, y, w, h}, ui::hex(0xFFFFFF, 0.25f), 0.0f, 1.0f);
        const ui::TextStyle tick = theme::mono(S, 15.0f, theme::muted()), title = theme::small(S, theme::text());
        const int steps = v == 1 ? int(top / 0.5f) : int(top / 100.0f);
        for (int i = 0; i <= steps; ++i) {
            const float q = v == 1 ? 0.5f * i : 100.0f * i, yy = y + h * (1.0f - q / top);
            ui::rect({x + w, yy - 0.5f, S(7.0f), 1.0f}, ui::hex(0xFFFFFF, 0.5f));
            ui::text(x + w + S(13.0f), yy - S(10.0f), theme::num(q, v == 1 ? 1 : 0) + (i == steps ? " " + unit : ""), tick);
        }
        ui::text(x + w + S(13.0f), y - S(8.0f), "> " + theme::num(top, v == 1 ? 1 : 0), tick);
        if (v == 2) {
            // where this steel yields
            const float sy = float(a_.stressInfo["yield_MPa"]["minimum"].number()), yy = y + h * (1.0f - sy / top);
            ui::rect({x - S(6.0f), yy - 1.0f, w + S(12.0f), 2.0f}, ui::hex(0xFFFFFF, 0.95f));
            ui::text(x + w + S(60.0f), yy - S(10.0f), L("akma ", "yield ") + theme::num(sy, 0), theme::small(S, theme::text()));
        }
        ui::text(x, y - S(58.0f), v == 1 ? L("Akı yoğunluğu |B|", "Flux density |B|") : L("Von Mises gerilmesi", "Von Mises stress"), title);
        ui::text(x, y - S(33.0f), v == 1 ? L("bizim hesabımız, 2B sonlu elemanlar", "our computation, 2D finite elements") : L("bizim hesabımız, düzlem gerilme", "our computation, plane stress"),
                 theme::small(S, theme::faint()));
        if (u_ > 4.3f || v == 2) {
            const std::string t = v == 1 ? L("Alan, motor topluyken hesaplandı", "Computed for the motor together") : theme::thousands((unsigned long long)(a_.rpm)) + L(" d/dk'da", " rpm");
            ui::text(x, y + h + S(16.0f), t, theme::small(S, theme::faint()));
        }
        if (value_ >= 0.0f && look_) {
            const std::string t = theme::num(value_, v == 1 ? 2 : 0) + " " + unit;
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
        if (!p.material[lang].empty()) rows.push_back({L("Malzeme", "Material"), p.material[lang]});
        if (!p.process[lang].empty()) rows.push_back({L("Yapılışı", "Made by"), p.process[lang]});
        if (!p.fit[lang].empty()) rows.push_back({L("Oturuşu", "Fit"), p.fit[lang]});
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
        for (const Json& d : p.meta["data"].items) {
            if (nums.size() >= 6) break;
            const std::string src = d["source"].text();
            const std::string from = src == "standard" ? L("standart", "standard") : src == "computed" ? L("hesabımız", "computed") : src == "published" ? L("yayımlanmış", "published") : L("varsayım", "assumed");
            const ui::Color col = src == "standard" ? ui::hex(0x8FB6D8) : src == "computed" ? ui::hex(info_.accent) : src == "published" ? ui::hex(0x9CC79A) : ui::hex(0xB9AFA0);
            nums.push_back({d["name"][lk].text(), d["value"][lk].text(), from, col});
        }
        const ui::TextStyle small{ui::Font::Sans, S(14.5f), ui::withAlpha(theme::text(), 0.62f * al), 0.0f, false}, val = theme::mono(S, 14.5f, ui::withAlpha(theme::text(), 0.92f * al));
        float h = pad + ui::measureWrapped(inner, p.name[lang], title, 1.2f) + S(10.0f);
        for (const Number& q : nums) h += ui::measureWrapped(inner, q.name, small, 1.25f) + ui::measureWrapped(inner - S(92.0f), q.value, val, 1.25f) + S(9.0f);
        if (!nums.empty()) h += S(8.0f);
        for (const Row& r : rows) h += S(20.0f) + ui::measureWrapped(inner, r.text, txt, 1.32f) + S(12.0f);
        if (!p.note[lang].empty()) h += S(8.0f) + ui::measureWrapped(inner, p.note[lang], note, 1.38f);
        h += pad;
        const float x = o.view.x + o.view.w - w - S(40.0f);
        const float y = std::max(o.view.y + S(150.0f), o.view.y + 0.5f * (o.view.h - h));
        const ui::Rect r{x, y, w, h};
        ui::shadow(r, S(18.0f), S(34.0f), ui::withAlpha(theme::shadowColor(), 0.7f * al));
        ui::panel(r, ui::withAlpha(theme::glass(), al), ui::withAlpha(theme::glassBorder(), al), S(18.0f));
        float yy = y + pad;
        yy += ui::textWrapped(x + pad, yy, inner, p.name[lang], title, 1.2f) + S(10.0f);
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
        if (!p.note[lang].empty()) ui::textWrapped(x + pad, yy + S(8.0f), inner, p.note[lang], note, 1.38f);
    }

    void status(app::Status& s) override {
        using theme::num;
        s.chips.push_back({std::to_string(a_.insts.size()) + L(" parça", " pieces"), true});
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
        if (hasField() || hasStress()) {
            app::Control v;
            v.kind = app::Control::Kind::Choice;
            v.id = "view";
            v.title = L("Göster", "Show");
            v.items = {L("Metal", "Metal"), L("Manyetik alan", "Magnetic field")};
            if (hasStress()) v.items.push_back(L("Gerilme", "Stress"));
            v.active = a_.R.params.view;
            v.section = true;
            s.controls.push_back(v);
            if (a_.R.params.view == 1 && a_.loads.size() > 1) {
                app::Control q;
                q.kind = app::Control::Kind::Choice;
                q.id = "amps";
                q.title = L("Akım, A", "Current, A");
                for (const auto& l : a_.loads) q.items.push_back(l.rpm > 0 ? theme::thousands((unsigned long long)(l.rpm)) + L(" d/dk", " rpm") : num(l.amps, 0));
                q.active = a_.loadNow;
                s.controls.push_back(q);
            }
            if (a_.R.params.view == 2 && a_.R.params.stressFitTex) {   // (another speed needs the fit and the spin apart)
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
        if (!a_.checks["checks"].items.empty()) {
            app::Control d;
            d.kind = app::Control::Kind::Button;
            d.id = "checks";
            d.text = showChecks_ ? L("Doğrulamayı kapat", "Close the checks") : L("Hesap ne kadar doğru?", "How right is it?");
            d.keys = "4";
            s.controls.push_back(d);
        }
        app::Control k3;
        k3.kind = app::Control::Kind::Choice;
        k3.id = "cut";
        k3.title = L("Kesit", "Section");
        k3.items = {L("Yok", "None"), L("Eksene dik", "Across"), L("Eksen boyunca", "Along")};
        k3.active = a_.cut;
        s.controls.push_back(k3);
        if (a_.cut) {
            app::Control q;
            q.kind = app::Control::Kind::Slider;
            q.id = "cutat";
            q.title = L("Yeri", "Place");
            q.value = a_.cut == 1 ? (a_.cutAt + 112.0f) / 224.0f : (a_.cutAt + 120.0f) / 240.0f;
            q.text = num(a_.cutAt, 0) + " mm";
            s.controls.push_back(q);
        }
        app::Control b;
        b.kind = app::Control::Kind::Button;
        b.id = "run";
        b.text = running_ ? L("Motoru durdur", "Stop the motor") : L("Motoru çalıştır", "Run the motor");
        b.keys = L("Boşluk", "Space");
        b.strong = !running_;
        b.enabled = u_ < 4.45f;
        s.controls.push_back(b);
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
    float intro_ = 0.0f, showing_ = 0.0f;
    float want_ = 0.0f, u_ = 0.0f, sinceWheel_ = 0.0f;   // the wheel's place, the parts' place behind it
    bool running_ = true;                                // it turns from the first moment
    float spin_ = 0.0f, angle_ = 0.0f;
    bool led_ = true, gliding_ = false;
    float3 at_{0, 1150, 0}, glideDir_{0, 0, 1}, vel_{0, 0, 0};
    int glideTo_ = -1, anchor_ = -1;
    float anchorFar_ = 1e9f, lookX_ = 0.0f, lookY_ = 0.0f, zoom_ = 0.0f, near_ = 1000.0f;
    std::vector<float> probe_;
    unsigned int seen_ = 0xFFFFFFFFu;
    int aimed_ = -1, card_ = -1;
    bool showChecks_ = false;
    float aimedFor_ = 0.0f, cardAlpha_ = 0.0f, value_ = -1.0f;
};

}   // namespace

namespace motor {
app::SceneInfo info() { return MotorLive::describe(); }
std::unique_ptr<app::Scene> make() { return MotorLive::make(); }
int cli(int argc, char** argv) { return runMotorCli(argc, argv); }
}   // namespace motor
