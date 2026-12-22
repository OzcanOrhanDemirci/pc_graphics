// Scene 14 "Motor": one run's state, shared by the live scene and the command-line tools (--scene motor --headless).
#pragma once
#include "core/config.h"
#include "scenes/motor/motor_hold.h"
#include "scenes/motor/motor_parts.h"
#include "scenes/motor/motor_renderer.h"
#include "scenes/motor/motor_run.h"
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
    int pieces = 0, sheets = 0;            // the motor's own, as a parts list counts them: no weld seams, a stack by its sheets
    // the computed field: one entry an operating point (assets/motor/gen/field.json)
    struct Load {
        std::string name;
        float amps = 0.0f, torque = 0.0f, rpm = 0.0f;   // rpm: 0 below the base speed
        float gamma = 50.0f;                            // the current's angle from the q axis towards -d (electrical degrees)
        cudaTextureObject_t tex[3] = {0, 0, 0};
        bool own = false;                        // solved for one of the duties: shown while the motor runs, not offered
    };
    std::vector<Load> loads;
    int loadNow = 0;                       // the operating point asked for (the motor standing)
    int loadShown = 0;                     // the one shown: the nearest to what the motor does while it runs
    // the motor at work: what the button starts. runShown: how much of it shows on the metal (0 .. 1)
    MotorRun run;
    float runShown = 0.0f;
    int loadWas = 0;                       // the picture before it, fading out
    float loadFade = 0.0f;
    int swingOf = 0;                       // what swings most of what the eye can see: 0 the housing, 1 the teeth, 2 the sleeve, 3 the whole stator
    bool flipShown = false, flipWas = false;   // braking: the mirror picture
    Json running;                          // scenes/motor_running.json: what each part goes through, for its card
    std::vector<int> runningOf;            // part -> its entry there, or -1
    void work(float dt);                   // dt seconds of watching: the motor goes on, its heat and currents to the card
    bool working() const { return run.on() || run.turning(); }
    // the section: 0 none, 1 across the axis at cutAt, 2 along the axis (the near half taken away), cutAt its depth (mm);
    // 3 a quarter taken out of all that stands still, the turning parts whole in it: `quarter` is how far it stands open
    int cut = 0;
    float quarter = 1.0f;
    float cutAt = 17.5f;
    float rpm = 18000.0f;                  // the stress is shown at this speed
    Json fieldInfo, stressInfo;
    std::vector<Json> checks;              // docs/motor/dogrulama*.json: the field and stress, the heat, the trembling, the hold
    MotorHold hold;                        // view 5: how the stator is held, before and after
    void loadPhysics();
    void drawCar();                        // the car round the motor, in lines of light
    std::vector<int> instPart, instCopy;   // of each instance: its part, its number among the copies
    float exposureEv = 0.0f;
    // the trembling, enlarged this many times (0: it follows what trembles); shown now, gliding there. Real amplitudes run
    // from thousandths of a micrometre in town to several on a resonance: enlarged alike, one would be nothing or the
    // other a caricature. The picture's own swing grows with the true one, only less steeply, and the factor is on the screen
    float enlarge = 0.0f, enlarged = 0.0f, swing = 0.0f;   // swing: the true amplitude it follows (um)
    float swings[4] = {};                  // the true amplitudes of the four that swingOf tells apart (um)
    float enlargement() const;
    float wheelAngle = 0.0f;               // the car's wheels, turned with the motor through its gears
    float carShown = 1.0f;                 // the car's outline: there while the motor is together

    // a film's own hand on the scene (--track); by itself everything is as usual. `stand` moves the motor as one piece after its
    // usual place, the bench and the hall stay; `sequenceFile` is another take-apart than the scene's
    std::string sequenceFile;
    Mat34 stand = identity34();
    float3 up{0, 1, 0};
    float benchDown = 0.0f;                // the bench, sunk this far (mm); under the floor it is gone
    bool scan = false;                     // beyond the plane (scanN . p > scanD) the metal shows scanView
    int scanView = 0;
    float3 scanN{0, 1, 0};
    float scanD = 0.0f, scanLine = 0.0f;
    std::vector<std::string> lampNames;
    float ground = 0.0f, groundGain = 1.0f;   // a film's own ground instead of the hall (MotorParams::ground), and how much light it has
    float fieldGain = 1.0f, fieldOver = 1.0f; // .. and in its own look of the field (`field.own`) how strong that stands and how much of it lies over the metal
    float lampLook = -1.0f;                // how bright the lamps themselves stand in the eye, their light left as it is (< 0: as ever)
    // a film's words in this frame: what its track says of each object of the words file; one it does not name is not there
    void say(const Json& channels, int frame);
    // every lamp turned up or down together, and each by itself; the hall's own light follows (baked again for the second)
    void dim(float all, const std::vector<float>& each, bool bakeAnyway = false);

    void loadConfig();
    bool initRenderer(std::string& err);
    bool loadParts(std::string& err);      // reads every part's surface and gives it to the card
    void applyLook();                      // materials, lights, display settings from cfg
    void bakeRoom();
    MotorSequence seq;
    // the take-apart sequence at u (0 together .. seq.end() apart), the rotor turned by angle (radians): every copy's place
    void pose(float u, double angle, bool jump = false);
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
    std::vector<MLight> lampBase_;
    std::vector<float> lampBaked_;
    float3 ambientBase_{0, 0, 0};
    std::vector<float> heatTexels_, shapeMost_;
    float heatAge_ = 1e9f;
    void warmTexels();
    void tremble(bool jump);
    float heatTop_ = 100.0f;
    double angleWas_ = 0.0;
    bool apart_ = false;                   // the stator stands free of its housing
    unsigned int frame_ = 0;
    bool havePrev_ = false;
    float3 prevEye_{0, 0, 0}, prevU_{0, 0, 0}, prevV_{0, 0, 0}, prevW_{0, 0, 1};
};

int runMotorCli(int argc, char** argv);
