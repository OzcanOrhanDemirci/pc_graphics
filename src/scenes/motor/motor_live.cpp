// Scene 14 "Motor" inside the application.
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

class MotorLive : public app::Scene {
public:
    static app::SceneInfo describe() {
        app::SceneInfo i;
        i.id = "motor";
        i.number = "14";
        i.title = L("Motor", "Motor");
        i.subtitle = L("Elektrikli bir arabanın motoru, parça parça", "An electric car's motor, piece by piece");
        i.description = L("Elektrikli bir arabayı yürüten motor.", "The motor that drives an electric car.");
        i.image = "assets/gallery/motor.jpg";
        i.accent = 0xD98A4E;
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
            a_.pose(0.0f, true);
            a_.bakeRoom();
            a_.setDlss(true);
            cudaMallocHost(reinterpret_cast<void**>(&pinned_), size_t(a_.width) * a_.height * sizeof(uchar4));
            a_.cam.lookAt(make_float3(0, 1150, 0));
            a_.render(0.0f);
            std::printf("%s\n", a_.summary().c_str());
            st.fraction = 1.0f;
            st.done = true;
        }
    }
    void frame(app::Host& host, const app::Input& in) override {
        const float dt = float(std::min(0.1, in.dt));
        if (!started_) {
            host.pace(0.0f);
            started_ = true;
        }
        a_.pose(0.0f);
        a_.render(dt);
    }
    const void* image(int& w, int& h) override {
        w = a_.width;
        h = a_.height;
        cudaMemcpy(pinned_, a_.R.params.output, size_t(a_.width) * a_.height * sizeof(uchar4), cudaMemcpyDeviceToHost);
        return pinned_;
    }
    void status(app::Status& s) override { s.metrics.push_back({L("Kare", "Frame"), theme::num(a_.R.renderMs + a_.R.dlssMs + a_.R.displayMs, 1) + " ms"}); }
    void screenshot(app::Host& host) override { a_.save(host.capturePath()); }
    void unload() override {
        a_.release();
        if (pinned_) cudaFreeHost(pinned_);
        pinned_ = nullptr;
    }
    ~MotorLive() override { unload(); }

private:
    app::SceneInfo info_ = describe();
    MotorApp a_;
    uchar4* pinned_ = nullptr;
    bool started_ = false;
};

}   // namespace

namespace motor {
app::SceneInfo info() { return MotorLive::describe(); }
std::unique_ptr<app::Scene> make() { return MotorLive::make(); }
int cli(int argc, char** argv) { return runMotorCli(argc, argv); }
}   // namespace motor
