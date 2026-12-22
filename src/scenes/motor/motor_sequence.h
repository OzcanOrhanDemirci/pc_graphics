// Scene 14 "Motor": the take-apart sequence (scenes/motor_sequence.json). The wheel turns one number, u: 0 the motor
// together, 1, 2, 3 .. the end of each step. A move carries a part (or some of its copies) along a line while u runs
// from its start to its end, eased; moves add up, so a part leaves with its assembly first and by itself later. The
// file also holds the steps' names, the winding's twist and the guided eye's stations.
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
        int first = 0, last = 1 << 30;           // the copies it concerns
    };
    struct Rule {
        std::string part;
        float value[2] = {0, 0};
    };
    std::vector<Move> moves_;
    std::vector<Rule> turning_, rolling_, hide_, keys_;
    std::vector<std::vector<int>> of_;           // part -> its moves
    std::vector<double> turn_, roll_;            // part -> its share of the rotor's turning; and about its own middle
    std::vector<std::vector<int>> hideOf_;
    std::vector<int> keyOf_;                     // part -> its rule in keys_, or -1
    std::vector<std::string> ids_;
};
