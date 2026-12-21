// Scene 14 "Motor": one run's state, shared by the live scene and the command-line tools (--scene motor --headless).
#pragma once
#include "core/config.h"
#include "scenes/motor/motor_parts.h"
#include "scenes/motor/motor_renderer.h"
#include "scenes/motor/motor_sequence.h"

#include <string>
#include <vector>

struct MotorCam {
    float3 eye{-300, 1420, 1250};
    float yaw = 0.0f;         // 0 looks along -z, grows to the left (radians)
    float pitch = 0.0f;       // up positive
    float fovY = 34.0f;
    void lookAt(float3 at);
    float3 forward() const;
};

class MotorApp {
public:
    std::string root;
    std::vector<std::string> overrides;
    Config cfg;
    int width = 2560, height = 1440;
    MotorCam cam;
    MotorRenderer R;
    std::vector<MotorPartInfo> parts;
    std::vector<MotorInstance> insts;
    // the computed field: one entry an operating point (assets/motor/gen/field.json)
    struct Load {
        std::string name;
        float amps = 0.0f, torque = 0.0f, rpm = 0.0f;   // rpm: 0 below the base speed
        cudaTextureObject_t tex[3] = {0, 0, 0};
        std::vector<float> phase[3], torqueAt;   // against the rotor's step
    };
    std::vector<Load> loads;
    int loadNow = 0;                       // the operating point shown
    // the section: 0 none, 1 across the axis at cutAt, 2 along the axis (the near half taken away), cutAt its depth (mm)
    int cut = 0;
    float cutAt = 17.5f;
    float rpm = 18000.0f;                  // the stress is shown at this speed
    Json fieldInfo, stressInfo, checks;
    void loadPhysics();
    void drawCar();                        // the car round the motor, in lines of light
    std::vector<int> instPart, instCopy;   // of each instance: its part, its number among the copies
    float exposureEv = 0.0f;
    float wheelAngle = 0.0f;               // the car's wheels, turned with the motor through its gears
    float carShown = 1.0f;                 // the car's outline: there while the motor is together

    void loadConfig();
    bool initRenderer(std::string& err);
    bool loadParts(std::string& err);      // reads every part's surface and gives it to the card
    void applyLook();                      // materials, lights, display settings from cfg
    void bakeRoom();
    MotorSequence seq;
    // the take-apart sequence at u (0 together .. seq.end() apart), the rotor turned by angle (radians): every copy's place
    void pose(float u, float angle, bool jump = false);
    float3 partMiddle(int instance) const;   // in the world, now
    float partRadius(int instance) const;
    void render(float dt);
    bool setDlss(bool on);
    void restartHistory() { havePrev_ = false; }
    bool save(const std::string& pathNoExt);
    std::string summary() const;
    void release();

private:
    Mat34 toWorld_ = identity34();
    unsigned int frame_ = 0;
    bool havePrev_ = false;
    float3 prevEye_{0, 0, 0}, prevU_{0, 0, 0}, prevV_{0, 0, 0}, prevW_{0, 0, 1};
};

int runMotorCli(int argc, char** argv);
