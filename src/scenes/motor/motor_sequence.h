// Scene 14 "Motor": the take-apart sequence (scenes/motor_sequence.json). The wheel turns one number, u: 0 the motor
// together, 1, 2, 3 .. the end of each step. A move carries a part (or some of its copies) along a line while u runs
// from its start to its end, eased; moves add up, so a part leaves with its assembly first and by itself later. The
// file also holds the steps' names, the winding's twist and the guided eye's stations. A move may say how it is eased
// ("ease": soft, linear, out, in, inout, with "p" its steepness), turn the part about a fixed point ("turn"), and, on
// what the rotor carries, be counted in the rotor's own space ("with_rotor": 1), so that outwards stays outwards as it turns.
// The windows of "keys", "shown" and "apart_at" may be followed by a second one: the way back.
#pragma once
#include "scenes/motor/motor_parts.h"

#include <string>
#include <vector>

struct SeqStage {
    std::string name[2], note[2];
};
struct SeqView {
    float u = 0.0f;
    float3 eye{0, 0, 0}, at{0, 0, 0};
};

class MotorSequence {
public:
    std::vector<SeqStage> stages;
    std::vector<SeqView> views;
    float apartAt = 7.6f, togetherAt = 1e30f;    // between these the stator stands free of its housing

    bool load(const std::string& path, std::string& err);
    float end() const { return float(stages.size()); }
    // copy c of part p at u, turned by `angle` (radians) if it is one of the rotor's: the motor's own space.
    // hidden: not there at this u
    Mat34 place(const MotorPartInfo& p, int c, float u, double angle, bool& hidden) const;
    // a part that changes its shape (a wire untwisting, a liner's cuffs closing): how far it has, 0 .. 1
    float shape(int part, float u) const;
    void view(float u, float3& eye, float3& at) const;
    bool turns(int part) const { return part >= 0 && size_t(part) < turn_.size() && turn_[size_t(part)] != 0.0; }
    void link(const std::vector<MotorPartInfo>& parts);   // which moves concern which part

private:
    struct Move {
        std::string part;
        float u0 = 0, u1 = 1;
        float3 by{0, 0, 0};
        float spin = 0.0f;                       // turns about its own axis (along z, or along `by`)
        float stagger = 0.0f;                    // the copies start one after another over this much of u
        float out = 0.0f;                        // and move away from the machine's axis by this
        int groupSize = 0;                       // every so many copies ..
        float3 byGroup{0, 0, 0};                 // .. go this much further
        bool withRotor = false;                  // `by` and `out` turn with the part
        int first = 0, last = 1 << 30;           // the copies it concerns
        int ease = 0;                            // 0 soft, 1 linear, 2 out, 3 in, 4 in and out
        float power = 3.0f;                      // how steep out, in and inout are
        struct Turn {                            // a turn about a fixed point of the assembled motor, after the turning
            float3 axis{0, 0, 1}, about{0, 0, 0};   // and before the shifts
            float deg = 0.0f;
        };
        std::vector<Turn> turns;
        float eased(float x) const;
    };
    struct Rule {
        std::string part;
        float value[4] = {0, 0, 1e30f, 1e30f};
    };
    std::vector<Move> moves_;
    std::vector<Rule> turning_, rolling_, hide_, keys_;
    std::vector<std::vector<int>> of_;           // part -> its moves
    std::vector<double> turn_, roll_;            // part -> its share of the rotor's turning; and about its own middle
    std::vector<std::vector<int>> hideOf_;
    std::vector<int> keyOf_;                     // part -> its rule in keys_, or -1
    std::vector<std::string> ids_;
};
