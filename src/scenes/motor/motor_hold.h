// Scene 14 "Motor", what holds the stator against its own torque: before, the tips of two set screws in holes a little wider than
// they are; now a flange clamped between two faces. One section, the old hold in its left half and the new one in its right, at the
// same moment and enlarged alike: when the torque turns round, and while the car pulls away. The numbers are tools/motor/hold.py's.
#pragma once
#include "app/theme.h"
#include "ui/ui.h"

#include <functional>
#include <string>
#include <vector>

class MotorHold {
public:
    enum { kTurnsRound = 0, kPullsAway = 1 };
    bool load(const std::string& file);
    bool ok() const { return !way_.empty() && !rpm_.empty(); }
    void begin(int what);                               // from its first moment
    void go(float dt);                                  // dt seconds of watching
    void at(int what, float seconds);                   // there at once, for a picture
    int what() const { return what_; }

    float angle(int half) const;                        // how far each half's stator stands turned, as seen (radians, forwards positive)
    double turning() const;                             // radians a second of watching the rotor is seen to turn
    std::string name() const, note() const, small() const;

    // everything drawn over the picture. at: a point of the section (mm from the axis, degrees from the right, upwards) in window
    // pixels; under: what the block on the left must end above
    using Place = std::function<void(float r, float deg, float& x, float& y)>;
    void draw(const ui::Rect& view, const theme::Scale& S, float under, const Place& at) const;

    static constexpr float kMark[2] = {0.61f, 2.44f};   // the lines of paint over the joint, from the upright on either side (radians)

private:
    int what_ = kTurnsRound;
    double t_ = 0.0;                                    // seconds of watching since the beginning
    double phase_[2] = {0.0, 0.0};                      // the swing's, before and after
    // the torque turned round, in time: on the stator (Nm), the way at the screws' radius (um), the force on one screw (N)
    double step_ = 0.05;                                // ms
    std::vector<float> torque_, way_, force_, wayNow_;
    double play_ = 0.0, arm_ = 0.0, blow_ = 0.0, steady_ = 0.0, ramp_ = 0.0;   // mm, mm, N, N, ms
    // at full torque: the sleeve's swing to one side by speed (um)
    std::vector<float> rpm_, swing_[2];
    double worst_[2] = {0.0, 0.0}, worstRpm_[2] = {0.0, 0.0}, meets_[2] = {0.0, 0.0}, stiffer_ = 0.0;
    double full_ = 0.0;                                 // Nm

    double moment(bool& back) const;                    // ms into the turn round now going on; back: from braking to driving
    float read(const std::vector<float>& v, double ms) const;
    double speed() const;                               // rpm
    float swing(int half, double rpm) const;
    void drawing(const ui::Rect& r, const theme::Scale& S, int half) const;
    void curve(const ui::Rect& r, const theme::Scale& S, int half) const;
};
