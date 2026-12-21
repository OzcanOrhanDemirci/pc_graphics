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
    float twistFrom = 0.0f, twistTo = 0.0f;      // when the winding untwists

    bool load(const std::string& path, std::string& err);
    float end() const { return float(stages.size()); }
    // copy c of part p at u, turned by `angle` (radians) if it is one of the rotor's: the motor's own space.
    // hidden: not there at this u
    Mat34 place(const MotorPartInfo& p, int c, float u, float angle, bool& hidden) const;
    float twist(float u) const;                  // 0 as welded .. 1 straight
    // when in the twist's course this part's own turn comes (the pairs of layers one after another)
    void keyWindow(const std::string& id, float& a, float& b) const;
    void view(float u, float3& eye, float3& at) const;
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
    std::vector<Rule> turning_, hide_, keys_;
    std::vector<std::vector<int>> of_;           // part -> its moves
    std::vector<float> turn_;                    // part -> its share of the rotor's turning
    std::vector<std::vector<int>> hideOf_;
    std::vector<std::string> ids_;
};
