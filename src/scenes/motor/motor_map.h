// Scene 14 "Motor", the efficiency map: how much of the electricity becomes motion (and, braking, how much of the motion
// becomes electricity) at every speed and torque the motor can hold, the limits round it, and the running motor's own point
// walking over it. The numbers are those the running motor lives by (MotorRun's tables), at their reference temperatures.
#pragma once
#include "app/theme.h"
#include "scenes/motor/motor_run.h"
#include "ui/ui.h"

#include <array>
#include <deque>
#include <string>
#include <vector>

class MotorMap {
public:
    void make(const MotorRun& run);                     // the field, its lines and limits: no drawing, for the loading thread
    bool ok() const { return !eff_.empty(); }
    void follow(const MotorRun& run, float dt);         // the point's trail
    // drawn into r (window pixels); cursor: the free mouse over the picture, or null
    void draw(const ui::Rect& r, const theme::Scale& S, const MotorRun& run, float alpha, const float* cursor);
    void release() { ui::freeImage(field_); }

    // per cent at a speed (rpm) and a torque at the shaft (Nm, negative when it brakes); the loss there (W)
    double efficiency(double rpm, double nm, double* loss = nullptr) const;
    double most(double rpm) const, least(double rpm) const;   // the shaft's torque at the current's and the voltage's limit
    static ui::Color shade(double eff);                 // the field's colour for a per cent
    struct Best {
        double rpm = 0.0, nm = 0.0, eff = 0.0;
    };
    Best best() const { return best_; }
    const std::vector<MotorRun::Lasting>& lasting() const { return lasting_; }
    std::string note[2];                                // the last line under it: how far the same method was off on a measured motor

private:
    struct Line {
        int level;
        std::vector<float> xy;                          // rpm, Nm, one after the other
    };
    struct Label {
        int level;
        float rpm, nm;
    };
    MotorRun::Sheet sheet_;
    std::vector<std::array<float, 2>> roads_;           // where the roads' names stand
    std::vector<float> eff_;                            // [kNy][kNx], per cent; also a little outside the limits, for the lines' sake
    std::vector<Line> lines_;
    std::vector<Label> labels_;
    std::vector<MotorRun::Lasting> lasting_;
    std::vector<double> most_, least_;                  // at the shaft, for each of the sheet's speeds
    Best best_;
    float flatTo_ = 0.0f;                               // rpm: as far as here the current sets the limit, then the voltage
    ui::Image field_;
    int fieldW_ = 0, fieldH_ = 0;
    std::deque<float> trail_;                           // rpm, Nm
    float sinceTrail_ = 0.0f;

    double read(const std::vector<double>& v, double rpm, double nm) const;
    double limit(const std::vector<double>& y, double rpm) const;
    float seen(float rpm, float nm) const;              // eff_, read between its points
    bool inside(float rpm, float nm) const;
    void trace();
    void place();
    void paint(int w, int h);
};
