#include "scenes/motor/motor_sequence.h"

#include <algorithm>
#include <cmath>

namespace {

float ease(float x) {
    x = std::clamp(x, 0.0f, 1.0f);
    return x * x * x * (x * (x * 6.0f - 15.0f) + 10.0f);
}
float3 v3(const Json& j) { return make_float3(float(j[size_t(0)].number()), float(j[size_t(1)].number()), float(j[size_t(2)].number())); }
// a rule's name: a part's id, an id's beginning with *, or group:<name>
bool matches(const std::string& rule, const MotorPartInfo& p) {
    if (rule.rfind("group:", 0) == 0) return p.group == rule.substr(6);
    if (!rule.empty() && rule.back() == '*') return p.id.compare(0, rule.size() - 1, rule, 0, rule.size() - 1) == 0;
    return p.id == rule;
}

}   // namespace

// soft as before; out leaves at once and lands long, in the other way round, inout both, steeper with the power
float MotorSequence::Move::eased(float x) const {
    x = std::clamp(x, 0.0f, 1.0f);
    switch (ease) {
    case 1: return x;
    case 2: return 1.0f - std::pow(1.0f - x, power);
    case 3: return std::pow(x, power);
    case 4: return x < 0.5f ? 0.5f * std::pow(2.0f * x, power) : 1.0f - 0.5f * std::pow(2.0f - 2.0f * x, power);
    default: return ::ease(x);
    }
}

bool MotorSequence::load(const std::string& path, std::string& err) {
    Json j;
    if (!Json::load(path, j, &err)) return false;
    *this = MotorSequence();
    for (const Json& s : j["stages"].items) {
        SeqStage g;
        g.name[0] = s["tr"].text();
        g.name[1] = s["en"].text();
        g.note[0] = s["note_tr"].text();
        g.note[1] = s["note_en"].text();
        stages.push_back(g);
    }
    for (const Json& v : j["views"].items) views.push_back({float(v["u"].number()), v3(v["eye"]), v3(v["at"])});
    const Json& free = j["apart_at"];
    apartAt = float(free.type == Json::Type::Array ? free[size_t(0)].number(7.6) : free.number(7.6));
    if (free.type == Json::Type::Array) togetherAt = float(free[size_t(1)].number(1e30));
    for (const Json& m : j["moves"].items) {
        Move a;
        a.u0 = float(m["at"][size_t(0)].number());
        a.u1 = float(m["at"][size_t(1)].number(a.u0 + 1.0));
        a.by = v3(m["by"]);
        a.spin = float(m["spin"].number());
        a.stagger = float(m["stagger"].number());
        a.out = float(m["out"].number());
        a.groupSize = int(m["group_size"].number());
        a.withRotor = m["with_rotor"].number() > 0.5;
        a.byGroup = v3(m["by_group"]);
        if (m.has("copies")) {
            a.first = int(m["copies"][size_t(0)].number());
            a.last = int(m["copies"][size_t(1)].number());
        }
        const std::string e = m["ease"].text();
        a.ease = e == "linear" ? 1 : e == "out" ? 2 : e == "in" ? 3 : e == "inout" ? 4 : 0;
        a.power = std::max(0.05f, float(m["p"].number(3.0)));
        // one turn, or several in the order they stand
        const Json& t = m["turn"];
        const auto turn = [&](const Json& x) {
            Move::Turn r;
            if (x.has("axis")) r.axis = v3(x["axis"]);
            if (x.has("about")) r.about = v3(x["about"]);
            r.deg = float(x["deg"].number());
            if (length(r.axis) > 1e-6f && r.deg != 0.0f) a.turns.push_back(r);
        };
        if (t.type == Json::Type::Array)
            for (const Json& x : t.items) turn(x);
        else if (t.type == Json::Type::Object) turn(t);
        // one move may name several parts
        std::vector<std::string> names;
        if (m["part"].type == Json::Type::Array)
            for (const Json& n : m["part"].items) names.push_back(n.text());
        else names.push_back(m["part"].text());
        for (const std::string& n : names) {
            a.part = n;
            moves_.push_back(a);
        }
    }
    auto rules = [&](const char* key, std::vector<Rule>& out) {
        for (const auto& [name, v] : j[key].fields) {
            Rule r;
            r.part = name;
            r.value[0] = v.type == Json::Type::Array ? float(v[size_t(0)].number()) : float(v.number());
            r.value[1] = v.type == Json::Type::Array ? float(v[size_t(1)].number()) : 0.0f;
            if (v.type == Json::Type::Array && v.items.size() >= 4) r.value[2] = float(v[size_t(2)].number()), r.value[3] = float(v[size_t(3)].number());
            out.push_back(r);
        }
    };
    rules("turning", turning_);
    rules("rolling", rolling_);
    rules("shown", hide_);
    rules("keys", keys_);
    return !stages.empty();
}

void MotorSequence::link(const std::vector<MotorPartInfo>& parts) {
    of_.assign(parts.size(), {});
    hideOf_.assign(parts.size(), {});
    turn_.assign(parts.size(), 0.0);
    roll_.assign(parts.size(), 0.0);
    keyOf_.assign(parts.size(), -1);
    ids_.clear();
    for (size_t p = 0; p < parts.size(); ++p) {
        ids_.push_back(parts[p].id);
        for (size_t m = 0; m < moves_.size(); ++m)
            if (matches(moves_[m].part, parts[p])) of_[p].push_back(int(m));
        for (const Rule& r : turning_)
            if (matches(r.part, parts[p])) turn_[p] = std::round(double(r.value[0]) * 1000.0) / 1000.0;
        for (const Rule& r : rolling_)
            if (matches(r.part, parts[p])) roll_[p] = std::round(double(r.value[0]) * 1000.0) / 1000.0;
        for (size_t r = 0; r < keys_.size(); ++r)
            if (matches(keys_[r].part, parts[p])) keyOf_[p] = int(r);
        for (size_t h = 0; h < hide_.size(); ++h)
            if (matches(hide_[h].part, parts[p])) hideOf_[p].push_back(int(h));
    }
}

float MotorSequence::shape(int part, float u) const {
    if (part < 0 || size_t(part) >= keyOf_.size() || keyOf_[size_t(part)] < 0) return 0.0f;
    const Rule& r = keys_[size_t(keyOf_[size_t(part)])];
    const float back = r.value[2] < 1e29f ? ease((u - r.value[2]) / std::max(1e-3f, r.value[3] - r.value[2])) : 0.0f;
    return ease((u - r.value[0]) / std::max(1e-3f, r.value[1] - r.value[0])) * (1.0f - back);
}

Mat34 MotorSequence::place(const MotorPartInfo& p, int c, float u, double angle, bool& hidden) const {
    size_t k = 0;
    while (k < ids_.size() && ids_[k] != p.id) ++k;
    hidden = false;
    const Mat34& base = p.places[size_t(c)];
    if (k >= ids_.size()) return base;
    for (int h : hideOf_[k])
        if (const float* v = hide_[size_t(h)].value; (u < v[0] || u > v[1]) && (u < v[2] || u > v[3])) hidden = true;
    // the copy's own middle: what it turns about, and which way is out
    const float3 m = (p.lo + p.hi) * 0.5f;
    const float3 mid = make_float3(base[0] * m.x + base[1] * m.y + base[2] * m.z + base[3], base[4] * m.x + base[5] * m.y + base[6] * m.z + base[7],
                                   base[8] * m.x + base[9] * m.y + base[10] * m.z + base[11]);
    float3 off = make_float3(0, 0, 0);
    Mat34 place = base;
    std::vector<std::pair<const Move::Turn*, float>> turns;   // (applied after the turning, before the shifts)
    const int n = std::max(1, int(p.places.size()));
    for (int i : of_[k]) {
        const Move& a = moves_[size_t(i)];
        if (c < a.first || c > a.last) continue;
        const int first = a.first, count = std::min(a.last, n - 1) - first + 1;
        const float late = a.stagger > 0.0f && count > 1 ? a.stagger * float(c - first) / float(count - 1) : 0.0f;
        const float len = std::max(1e-3f, a.u1 - a.u0 - a.stagger);
        const float e = a.eased((u - a.u0 - late) / len);
        if (e == 0.0f) continue;
        for (const Move::Turn& t : a.turns) turns.push_back({&t, e});
        float3 by = a.by;
        if (a.groupSize > 0) by += a.byGroup * float(c / a.groupSize);
        const float r = std::sqrt(mid.x * mid.x + mid.y * mid.y);
        if (a.out != 0.0f && r > 1e-3f) by += make_float3(mid.x / r, mid.y / r, 0.0f) * a.out;
        if (a.withRotor && turn_[k] != 0.0 && angle != 0.0) {
            const float at = float(std::remainder(angle * turn_[k], 6.283185307179586)), cs = std::cos(at), sn = std::sin(at);
            by = make_float3(cs * by.x - sn * by.y, sn * by.x + cs * by.y, by.z);
        }
        off += by * e;
        if (a.spin != 0.0f) {
            const float3 ax = std::fabs(by.z) >= std::max(std::fabs(by.x), std::fabs(by.y)) ? make_float3(0, 0, 1) : normalize(by);
            place = mulMat(rotation34(ax, a.spin * 6.2831853f * e, mid), place);
        }
    }
    // a ball rolls about its own middle, then all that turns goes round the motor's axis (the angle taken whole turns off
    // in double: after a long run a float would let the rim tremble)
    const auto turned = [&](double share) { return float(std::remainder(angle * share, 6.283185307179586)); };
    if (roll_[k] != 0.0 && angle != 0.0) place = mulMat(rotation34(make_float3(0, 0, 1), turned(roll_[k]), mid), place);
    if (turn_[k] != 0.0 && angle != 0.0) place = mulMat(rotation34(make_float3(0, 0, 1), turned(turn_[k]), make_float3(0, 0, 0)), place);
    for (const auto& [t, e] : turns) place = mulMat(rotation34(normalize(t->axis), t->deg * 0.017453292f * e, t->about), place);
    place[3] += off.x;
    place[7] += off.y;
    place[11] += off.z;
    return place;
}

void MotorSequence::view(float u, float3& eye, float3& at) const {
    if (views.empty()) return;
    size_t k = 0;
    while (k + 1 < views.size() && views[k + 1].u <= u) ++k;
    if (k + 1 >= views.size()) {
        eye = views.back().eye;
        at = views.back().at;
        return;
    }
    const float t = ease((u - views[k].u) / std::max(1e-4f, views[k + 1].u - views[k].u));
    eye = views[k].eye + (views[k + 1].eye - views[k].eye) * t;
    at = views[k].at + (views[k + 1].at - views[k].at) * t;
}
