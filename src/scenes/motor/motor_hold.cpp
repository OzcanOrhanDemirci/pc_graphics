#include "scenes/motor/motor_hold.h"

#include "core/json.h"

#include <algorithm>
#include <cmath>

namespace {

using app::L;

constexpr double kSlow = 150.0, kLarge = 50.0;          // the torque turning round: how much slower and larger it is seen
constexpr double kSlowSwing = 300.0, kLargeSwing = 2000.0;   // .. and the swing while pulling away
constexpr double kHalf = 46.0;                          // ms from one turn round to the next
constexpr double kRpmPerKmh = 72.34;                    // the car's gearing (RUNNING.md, "The load")
constexpr double kTop = 5000.0, kUp = 15.0, kRest = 1.5;     // rpm reached, seconds of watching it takes, and it stays there

ui::Color ink(float a) { return ui::hex(0xF2EFE9, a); }
ui::Color hot(float a) { return ui::hex(0xFF7A3C, a); }
ui::Color paint(float a) { return ui::hex(0xF5B63A, a); }

std::string whole(double v) { return theme::thousands((unsigned long long)(std::llround(std::max(v, 0.0)))); }
double tens(double v) { return std::round(v / 10.0) * 10.0; }

// a cut face's hatching: lines at 45 degrees (dir +1 or -1) through a rectangle, their pattern fixed to `from`
void hatch(const ui::Rect& r, float dir, float step, float from, float width, ui::Color c) {
    const float lo = dir > 0 ? r.x - (r.y + r.h) : r.x + r.y, hi = dir > 0 ? r.x + r.w - r.y : r.x + r.w + r.y + r.h;
    for (float k = std::ceil((lo - from) / step) * step + from; k < hi; k += step) {
        // x = k + dir * y
        float y0 = r.y, y1 = r.y + r.h, x0 = k + dir * y0, x1 = k + dir * y1;
        const auto clip = [&](float& x, float& y) {
            const float in = std::clamp(x, r.x, r.x + r.w);
            y += (in - x) / dir;
            x = in;
        };
        clip(x0, y0);
        clip(x1, y1);
        if (y1 > y0 + 0.5f) ui::line(x0, y0, x1, y1, width, c);
    }
}
void outline(std::initializer_list<float> xy, float width, ui::Color c) {
    std::vector<float> p(xy);
    p.push_back(p[0]);
    p.push_back(p[1]);
    ui::polyline(p.data(), int(p.size() / 2), width, c);
}
void head(float x, float y, float dx, float dy, float size, ui::Color c) {   // an arrow's, its point at (x, y)
    const float l = std::max(std::hypot(dx, dy), 1e-4f), ux = dx / l, uy = dy / l;
    const float p[6] = {x, y, x - ux * size - uy * size * 0.52f, y - uy * size + ux * size * 0.52f, x - ux * size + uy * size * 0.52f, y - uy * size - ux * size * 0.52f};
    ui::fill(p, 3, c);
}

}   // namespace

bool MotorHold::load(const std::string& file) {
    Json h;
    if (!Json::load(file, h)) return false;
    const Json &s = h["strike"], &b = h["before"], &a = h["after"];
    const auto list = [](const Json& j) {
        std::vector<float> v;
        for (const Json& x : j.items) v.push_back(float(x.number()));
        return v;
    };
    const std::vector<float> t = list(s["t_ms"]);
    torque_ = list(s["torque_Nm"]);
    way_ = list(s["angle_um"]);
    force_ = list(s["force_N"]);
    wayNow_ = list(s["after_angle_um"]);
    if (t.size() < 100 || way_.size() != t.size() || torque_.size() != t.size() || force_.size() != t.size() || wayNow_.size() != t.size()) {
        way_.clear();
        return false;
    }
    step_ = t[1] - t[0];
    play_ = s["play_mm"].number();
    arm_ = s["radius_mm"].number(117.56);
    blow_ = s["first_blow_N"].number();
    steady_ = s["steady_N"].number();
    ramp_ = s["ramp_ms"].number();
    // the last of the ringing, past where it was solved: every swing a sixth smaller than the one before it, as they were till then
    const size_t period = size_t(std::lround(2.0 / step_)), all = size_t(kHalf / step_) + 2;
    const float rest = -way_.front(), restF = -force_.front();
    while (way_.size() < all) {
        const size_t k = way_.size() - period;
        way_.push_back(rest + 0.84f * (way_[k] - rest));
        force_.push_back(restF + 0.84f * (force_[k] - restF));
        torque_.push_back(torque_.back());
        wayNow_.push_back(-wayNow_.front());
    }
    rpm_ = list(h["rpm"]);
    const std::vector<float> torques = list(h["torque_Nm"]);
    full_ = h["points"]["full_Nm"].number(350.0);
    size_t row = 0;
    for (size_t k = 0; k < torques.size(); ++k)
        if (std::fabs(torques[k] - full_) < std::fabs(torques[row] - full_)) row = k;
    const Json* side[2] = {&b, &a};
    for (int k = 0; k < 2; ++k) {
        swing_[k] = list((*side[k])["swing_um"]["sleeve"][row]);
        worst_[k] = (*side[k])["points"]["full_torque"]["worst_um"].number();
        worstRpm_[k] = (*side[k])["points"]["full_torque"]["worst_rpm"].number();
        meets_[k] = (*side[k])["meets_rpm"]["24"].number();
        if (swing_[k].size() != rpm_.size()) {
            rpm_.clear();
            return false;
        }
    }
    stiffer_ = a["k_Nm_per_rad"].number() / std::max(b["k_Nm_per_rad"].number(), 1.0);
    return ok();
}

void MotorHold::begin(int what) {
    what_ = what;
    t_ = -1.6;                                          // (the eye is still on its way)
    phase_[0] = phase_[1] = 0.0;
}
void MotorHold::go(float dt) {
    t_ += dt;
    if (what_ == kTurnsRound) {
        t_ = std::fmod(t_, 2.0 * kHalf * 1e-3 * kSlow);
        return;
    }
    t_ = std::fmod(t_, kUp + kRest);
    // the teeth's pull swings 24 and 48 times a turn; at each speed the one nearer to the hold's own frequency is what shakes it
    for (int k = 0; k < 2; ++k) phase_[k] = std::fmod(phase_[k] + 6.283185307179586 * (speed() < 0.75 * meets_[k] ? 48.0 : 24.0) * speed() / 60.0 / kSlowSwing * dt, 6.283185307179586);
}
void MotorHold::at(int what, float seconds) {
    begin(what);
    t_ = 0.0;
    for (float left = seconds; left > 0.0f; left -= 1.0f / 60.0f) go(std::min(left, 1.0f / 60.0f));
}

double MotorHold::moment(bool& back) const {
    const double ms = t_ * 1e3 / kSlow;
    back = ms >= kHalf;
    return back ? ms - kHalf : ms;
}
float MotorHold::read(const std::vector<float>& v, double ms) const {
    const double x = std::clamp(ms / step_, 0.0, double(v.size()) - 1.001);
    const size_t k = size_t(x);
    return v[k] + (v[k + 1] - v[k]) * float(x - double(k));
}
double MotorHold::speed() const { return kTop * std::clamp(t_ / kUp, 0.0, 1.0); }
float MotorHold::swing(int half, double rpm) const {
    const size_t k = std::clamp<size_t>(size_t(std::upper_bound(rpm_.begin(), rpm_.end(), float(rpm)) - rpm_.begin()), 1, rpm_.size() - 1);
    const float f = (float(rpm) - rpm_[k - 1]) / (rpm_[k] - rpm_[k - 1]);
    return swing_[half][k - 1] + (swing_[half][k] - swing_[half][k - 1]) * f;
}

float MotorHold::angle(int half) const {
    if (!ok()) return 0.0f;
    if (what_ == kPullsAway) return float(swing(half, speed()) * 1e-3 / arm_ * kLargeSwing * std::sin(phase_[half]));
    // against where it stands while the motor drives, where the line of paint was drawn: the stator is pushed back when the rotor is
    // driven forwards. (Turned back again, it goes the same way in the mirror)
    bool back = false;
    const double ms = moment(back);
    const std::vector<float>& v = half ? wayNow_ : way_;
    const double from = v.front(), way = back ? -read(v, ms) : read(v, ms);
    return float(-(way - from) * 1e-3 / arm_ * kLarge);
}
double MotorHold::turning() const { return what_ == kPullsAway ? speed() * 0.10471975511965977 / kSlowSwing : 0.0; }

std::string MotorHold::name() const {
    if (what_ == kPullsAway) return L("Hızlanıyor, dakikada ", "Speeding up, ") + whole(tens(speed())) + L(" tur", " rpm");
    bool back = false;
    const double ms = moment(back), T = (back ? -1.0 : 1.0) * read(torque_, ms);
    if (T > 0.985 * full_) return L("Motor çekiyor, ", "The motor drives, ") + whole(full_) + " Nm";
    if (T < -0.985 * full_) return L("Motor frenliyor, ", "The motor brakes, ") + whole(full_) + " Nm";
    return back ? L("Tam frenden tam gaza", "From full braking to full driving") : L("Tam gazdan tam frene", "From full driving to full braking");
}
std::string MotorHold::note() const {
    if (what_ == kPullsAway)
        return L("Motorun torku bir turda 24 ve 48 kez dalgalanır. Bu dalga statorun kendi sallanma hızına denk gelince bütün stator sallanır: iki yarıda ayrı devirlerde.",
                 "The motor's torque ripples 24 and 48 times a turn. Where that meets the stator's own rate of swing all of it shakes, each half at its own rpm.");
    return L("Motor rotoru hangi torkla çevirirse statorunu da o torkla geriye iter (siyah ok). Stator iki yarıda da gömleğine sıkı geçmedir; gömleği tutan değişti.",
             "Whatever torque turns the rotor pushes the stator back (black arrow). In both halves the stator is shrunk into its sleeve; what holds the sleeve has changed.");
}
std::string MotorHold::small() const {
    const std::string slow = what_ == kPullsAway ? whole(kSlowSwing) : whole(kSlow), large = what_ == kPullsAway ? whole(kLargeSwing) : whole(kLarge);
    const std::string only = what_ == kPullsAway ? L("Yalnız hesap, ölçülmedi; sönüm varsayım, motor şanzımana bağlı sayıldı.", "Computed, not measured; damping assumed, motor taken as bolted to its gearbox.")
                                                 : L("Yalnız hesap, ölçülmedi; motor şanzımana bağlı sayıldı.", "Computed, not measured; motor taken as bolted to its gearbox.");
    if (what_ == kPullsAway) return L("Hareket ", "Movement ") + slow + L(" kat yavaş, ", " times slower, ") + large + L(" kat büyük; mikrometre milimetrenin binde biri. ", " times larger. ") + only;
    return L("Hareket ", "Movement ") + slow + L(" kat yavaş, ", " times slower, ") + large + L(" kat büyük. ", " times larger. ") + only +
           L(" BMW i3'ün statorunu da böyle bir flanş tutar (Oak Ridge, 2016).", " The BMW i3 has such a flange (ORNL, 2016).");
}

// how it is held, in lines. Before: across the axis at a screw, whose tip stands in a hole of the sleeve with play round it.
// Now: along the axis at a bolt, the sleeve and its flange one piece between the housing and the end shield
void MotorHold::drawing(const ui::Rect& r, const theme::Scale& S, int half) const {
    const float w = S(2.0f), thin = S(1.1f), step = S(11.0f);
    const ui::TextStyle tag = theme::small(S, ink(0.92f)), faint = theme::small(S, ink(0.80f));
    const ui::Color body = ui::hex(0x2B2E34), stator = ui::hex(0x6B6458), screw = ui::hex(0x454A52), line = ink(0.75f), grain = ink(0.16f), grainS = ui::hex(0x15130F, 0.42f);
    const auto label = [&](float x, float y, const std::string& s, const ui::TextStyle& t, ui::Color under) {
        const float tw = ui::measure(s, t);
        ui::rect({x - S(7.0f), y - S(3.0f), tw + S(14.0f), S(25.0f)}, under, S(5.0f));
        ui::text(x, y, s, t);
    };
    if (half == 0) {
        bool back = false;
        const double ms = moment(back), sign = back ? -1.0 : 1.0;
        // the drawing's own scale: the tip 7 mm across, the play drawn many times too wide, or there would be nothing to see
        const float mm = S(8.4f), gap = S(30.0f), um = gap / float(play_ * 1e3), mid = r.x + 0.5f * r.w, joint = r.y + 0.47f * r.h;
        const float way = float(sign * read(way_, ms)) * um, force = float(sign * read(force_, ms));   // (outwards is up: the stator pushed back goes to the right)
        const float past = std::copysign(std::max(std::fabs(way) - 0.5f * gap, 0.0f), way);   // the tip gives by this much
        const float dog = 7.0f * mm, hole = dog + gap, deep = S(52.0f), tip = S(44.0f), shank = 10.0f * mm, top = r.y, low = r.y + r.h;
        // the housing, and the screw through it
        const ui::Rect hl{r.x, top, mid - 0.5f * shank - r.x, joint - top}, hr{mid + 0.5f * shank, top, r.x + r.w - mid - 0.5f * shank, joint - top};
        for (const ui::Rect& q : {hl, hr}) {
            ui::rect(q, body);
            hatch(q, 1.0f, step, 0.0f, thin, grain);
        }
        ui::rect({mid - 0.5f * shank, top, shank, joint - top}, screw);
        for (float y = top + S(8.0f); y < joint - S(6.0f); y += S(9.0f)) ui::line(mid - 0.5f * shank, y + S(3.0f), mid + 0.5f * shank, y - S(3.0f), thin, ink(0.22f));
        // the sleeve, moving with the stator: left and right of the hole, and under it
        const float ys = joint + S(3.0f), xl = mid + way - 0.5f * hole, xr = mid + way + 0.5f * hole;
        const ui::Rect a{r.x, ys, xl - r.x, low - ys}, b{xr, ys, r.x + r.w - xr, low - ys}, c{xl, ys + deep, xr - xl, low - ys - deep};
        for (const ui::Rect& q : {a, b, c}) {
            ui::rect({q.x, q.y, q.w + 0.6f, q.h}, stator);
            hatch(q, -1.0f, step, way, thin, grainS);
        }
        const float edge[12] = {r.x, ys, xl, ys, xl, ys + deep, xr, ys + deep, xr, ys, r.x + r.w, ys};
        ui::polyline(edge, 6, w, line);
        // the tip: held at the top, its end pushed aside
        const float d[8] = {mid - 0.5f * dog, joint, mid + 0.5f * dog, joint, mid + 0.5f * dog + past, joint + tip, mid - 0.5f * dog + past, joint + tip};
        ui::fill(d, 4, screw);
        const float side[16] = {r.x, joint, mid - 0.5f * shank, joint, mid - 0.5f * dog, joint, mid - 0.5f * dog + past, joint + tip, mid + 0.5f * dog + past, joint + tip, mid + 0.5f * dog, joint, mid + 0.5f * shank, joint, r.x + r.w, joint};
        ui::polyline(side, 8, w, line);
        for (const float x : {mid - 0.5f * shank, mid + 0.5f * shank}) ui::line(x, top, x, joint, w, line);
        // where they touch, as bright as the force between them
        const float push = std::fabs(force) / std::max(float(blow_), 1.0f);
        if (push > 0.02f) {
            const float s = way > 0.0f ? -1.0f : 1.0f, x = mid + s * 0.5f * dog + past, k = std::clamp(push, 0.0f, 1.0f);
            for (int i = 3; i >= 0; --i) ui::line(x, ys + S(2.0f), x, joint + tip - S(2.0f), S(4.0f + 9.0f * i * k), hot((i ? 0.16f : 0.95f) * (0.25f + 0.75f * k)));
            if (k > 0.45f)
                for (int i = -1; i <= 1; ++i) {
                    const float g = 0.55f * i, x0 = x + s * S(12.0f), y0 = ys + 0.42f * tip, l = S(26.0f) * (k - 0.45f) / 0.55f;
                    ui::line(x0 + s * std::cos(g) * S(5.0f), y0 + std::sin(g) * S(14.0f), x0 + s * (std::cos(g) * (S(5.0f) + l)), y0 + std::sin(g) * (S(14.0f) + l), w, hot(k));
                }
        }
        label(r.x + S(12.0f), top + S(10.0f), L("gövde", "housing"), tag, ui::withAlpha(body, 0.9f));
        label(r.x + S(12.0f), low - S(32.0f), L("stator gömleği", "stator sleeve"), tag, ui::withAlpha(stator, 0.95f));
        label(mid - 0.5f * ui::measure(L("vida", "screw"), tag), top + S(10.0f), L("vida", "screw"), tag, ui::withAlpha(screw, 0.95f));
        const std::string play = L("boşluk ", "play ") + theme::num(play_, 2) + " mm";
        label(mid + S(4.0f) - 0.5f * ui::measure(play, tag), low - S(32.0f), play, theme::small(S, paint(1.0f)), ui::withAlpha(ui::hex(0x3A352C), 0.95f));
        return;
    }
    // millimetres along the axis (the drive end to the right) and from it
    const float mm = std::min(r.w / 72.0f, r.h / 39.5f);
    const auto X = [&](float z) { return r.x + (z - 69.0f) * mm; };
    const auto Y = [&](float q) { return r.y + r.h - (q - 104.5f) * mm; };
    const auto box = [&](float z0, float z1, float r0, float r1) { return ui::Rect{X(z0), Y(r1), X(z1) - X(z0), Y(r0) - Y(r1)}; };
    // the housing below the bolt's thread and above it; the sleeve with its flange; the shield
    for (const ui::Rect& q : {box(69, 100, 120.4f, 126), box(69, 100, 134, 140), box(69, 84, 126, 134)}) {
        ui::rect(q, body);
        hatch(q, 1.0f, step, 0.0f, thin, grain);
    }
    for (const ui::Rect& q : {box(69, 107, 110, 120), box(100, 114, 120, 126), box(100, 114, 134, 140)}) {
        ui::rect({q.x, q.y, q.w + 0.6f, q.h + 0.6f}, stator);
        hatch(q, -1.0f, step, 0.0f, thin, grainS);
    }
    for (const ui::Rect& q : {box(114, 124, 104.5f, 126), box(114, 124, 134, 140), box(108, 114, 112, 119.6f)}) {
        ui::rect({q.x - 0.6f, q.y, q.w + 0.6f, q.h}, body);
        hatch(q, 1.0f, step, 0.0f, thin, grain);
    }
    // the bolt: in the housing its thread, its head pressing on the shield
    ui::rect(box(84, 126, 126, 134), screw);
    for (float z = 86.0f; z < 99.0f; z += 1.25f) ui::line(X(z), Y(126), X(z + 0.6f), Y(134), thin, ink(0.26f));
    ui::rect(box(124, 125.6f, 122.5f, 137.5f), ui::hex(0x5B6068));
    ui::rect(box(125.6f, 133.6f, 123.5f, 136.5f), screw, S(3.0f));
    outline({X(84), Y(126), X(84), Y(134), X(124), Y(134), X(124), Y(126)}, thin, ink(0.5f));
    ui::stroke(box(124, 125.6f, 122.5f, 137.5f), line, 0.0f, thin);
    ui::stroke(box(125.6f, 133.6f, 123.5f, 136.5f), line, S(3.0f), w);
    outline({X(69), Y(110), X(107), Y(110), X(107), Y(120), X(114), Y(120), X(114), Y(140), X(100), Y(140), X(100), Y(120), X(69), Y(120)}, w, line);
    const float face[4] = {X(124), Y(104.5f), X(124), Y(140)};
    ui::polyline(face, 2, w, line);
    ui::line(X(78), Y(130), X(139), Y(130), thin, ink(0.40f), S(14.0f), S(5.0f));
    // the two faces pressed on it
    for (const float z : {100.0f, 114.0f}) {
        ui::line(X(z), Y(120.5f), X(z), Y(140), S(3.4f), paint(0.95f));
        const float s = z < 107.0f ? 1.0f : -1.0f;
        for (const float q : {123.0f, 137.0f}) {
            ui::line(X(z) - s * S(27.0f), Y(q), X(z) - s * S(9.0f), Y(q), w, paint(0.95f));
            head(X(z) - s * S(3.0f), Y(q), s, 0.0f, S(11.0f), paint(0.95f));
        }
    }
    label(X(69) + S(8.0f), Y(139), L("gövde", "housing"), tag, ui::withAlpha(body, 0.9f));
    label(X(69) + S(8.0f), Y(116.7f), L("stator gömleği", "stator sleeve"), tag, ui::withAlpha(stator, 0.95f));
    label(X(116.0f), Y(110.6f), L("kapak", "shield"), tag, ui::withAlpha(body, 0.9f));
    label(X(126.6f), Y(121.6f), L("cıvata", "bolt"), faint, ui::hex(0x101216, 0.0f));
}

// how far each swings at each speed: its own curve, the other's behind it, and where the speed stands now
void MotorHold::curve(const ui::Rect& r, const theme::Scale& S, int half) const {
    const float x0 = r.x + S(38.0f), x1 = r.x + r.w - S(6.0f), y0 = r.y + S(26.0f), y1 = r.y + r.h - S(30.0f);
    const auto X = [&](double rpm) { return x0 + (x1 - x0) * float(rpm / kTop); };
    const auto Y = [&](double um) { return y1 - (y1 - y0) * float(um / 5.0); };
    const ui::TextStyle tick = theme::mono(S, 14.0f, ink(0.55f)), faint = theme::small(S, ink(0.50f));
    for (int k = 0; k <= 5; ++k) {
        ui::rect({x0, Y(k) - 0.5f, x1 - x0, 1.0f}, ui::hex(0xFFFFFF, k ? 0.07f : 0.30f));
        const std::string s = std::to_string(k);
        ui::text(x0 - S(10.0f) - ui::measure(s, tick), Y(k) - S(10.0f), s, tick);
    }
    for (int k = 0; k <= 5000; k += 1000) {
        const std::string s = k ? theme::thousands((unsigned long long)k) : "0";
        const float tw = ui::measure(s, tick);
        ui::text(std::min(X(k) - 0.5f * tw, x1 - tw), y1 + S(8.0f), s, tick);
    }
    ui::text(r.x, r.y - S(4.0f), L("sallanma, µm", "swing, µm"), faint);
    const std::string per = L("dakikada tur", "rpm");
    ui::text(x1 - ui::measure(per, faint), r.y - S(4.0f), per, faint);
    std::vector<float> xy;
    const auto trace = [&](int k, double to, float width, ui::Color c) {
        xy.clear();
        for (size_t i = 0; i < rpm_.size() && rpm_[i] <= to; ++i) {
            xy.push_back(X(rpm_[i]));
            xy.push_back(Y(swing_[k][i]));
        }
        if (xy.size() >= 4) ui::polyline(xy.data(), int(xy.size() / 2), width, c);
    };
    const ui::Color own = half ? ui::hex(0x8FD3C8) : ui::hex(0xFF9A62);
    trace(1 - half, kTop, S(1.4f), ink(0.26f));
    const std::string other = half ? L("önce", "before") : L("sonra", "after");   // the other half's curve, named at its peak
    ui::text(X(worstRpm_[1 - half]) + S(12.0f), Y(worst_[1 - half]) - S(4.0f), other, theme::small(S, ink(0.50f)));
    trace(half, kTop, S(1.6f), ui::withAlpha(own, 0.45f));
    trace(half, speed(), S(3.0f), own);
    const float px = X(speed()), py = Y(swing(half, speed()));
    ui::rect({px - 0.5f, y0, 1.0f, y1 - y0}, ink(0.25f));
    ui::circle(px, py, S(6.5f), own);
}

void MotorHold::draw(const ui::Rect& view, const theme::Scale& S, float under, const Place& at) const {
    if (!ok()) return;
    const bool turns = what_ == kTurnsRound;
    float x = 0.0f, y = 0.0f, x2 = 0.0f, y2 = 0.0f;
    std::vector<float> xy;
    const auto along = [&](float r, float d0, float d1, float width, ui::Color c) {
        xy.clear();
        const int n = std::max(2, int(std::fabs(d1 - d0) / 1.5f) + 2);
        for (int i = 0; i < n; ++i) {
            at(r, d0 + (d1 - d0) * float(i) / float(n - 1), x, y);
            xy.push_back(x);
            xy.push_back(y);
        }
        ui::polyline(xy.data(), n, width, c);
    };

    // the upright between before and after
    ui::rectGradient({view.x, view.y, view.w, S(170.0f)}, ui::hex(0x000000, 0.62f), ui::hex(0x000000, 0.0f));
    at(133.0f, 90.0f, x, y);
    at(133.0f, -90.0f, x2, y2);
    ui::rectGradient({x - S(0.8f), view.y + S(34.0f), S(1.6f), y - view.y - S(34.0f)}, ink(0.35f), ink(0.85f));
    ui::line(x, y, x2, y2, S(3.0f), ink(0.92f));
    const ui::TextStyle side = theme::serif(S, 40.0f, ink(1.0f));
    const std::string before = L("Önce", "Before"), after = L("Sonra", "After");
    ui::text(x - S(26.0f) - ui::measure(before, side), view.y + S(38.0f), before, side);
    ui::text(x + S(26.0f), view.y + S(38.0f), after, side);

    {
        // what the line of paint over the joint says, beside the one at the upper left
        const ui::TextStyle says = theme::small(S, paint(0.95f));
        const std::string line[2] = {L("Sarı çizgi kırılınca", "Where the yellow line"), L("stator kaymış demektir", "breaks, the stator has moved")};
        at(138.0f, 180.0f - (90.0f - kMark[0] * 57.29578f), x, y);
        for (int i = 0; i < 2; ++i) ui::text(x - ui::measure(line[i], says) - S(10.0f), y - S(44.0f) + i * S(25.0f), line[i], says);
    }
    if (turns) {
        // the push on the stator, the same in both halves: an arrow on its own iron, as long as the torque is great
        bool back = false;
        const double ms = moment(back), sign = back ? -1.0 : 1.0;
        const float T = float(sign * read(torque_, ms) / full_), reach = 27.0f * std::fabs(T), way = T > 0.0f ? -1.0f : 1.0f;
        for (int half = 0; half < 2; ++half) {
            if (reach < 1.0f) break;
            const float mid = (half ? 0.0f : 180.0f) + angle(half) * 57.29578f, to = mid + way * reach;
            along(102.5f, mid - way * reach, to - way * 2.6f, S(9.0f), ui::hex(0x101216, 0.88f));
            at(102.5f, to + way * 1.4f, x, y);
            at(102.5f, to - way * 1.4f, x2, y2);
            head(x, y, x - x2, y - y2, S(27.0f), ui::hex(0x101216, 0.88f));
        }
        // a strike: the joint lights up where the stator has run into its hold
        const float force = std::fabs(read(force_, ms)), k = std::clamp((force - float(steady_) * 1.25f) / std::max(float(blow_ - steady_ * 1.25), 1.0f), 0.0f, 1.0f);
        if (k > 0.0f)
            for (int i = 2; i >= 0; --i) along(120.2f, 96.0f, 264.0f, S(3.0f + 9.0f * i), hot(k * (i ? 0.22f : 0.95f)));
    }

    // a block beside each half: how it is held, and one number
    const int lang = app::lang() == app::Lang::TR ? 0 : 1;
    const float w = S(470.0f), pad = S(26.0f), inner = w - 2.0f * pad, top = view.y + S(196.0f), art = S(232.0f);
    const ui::TextStyle title = theme::serif(S, 28.0f), big = theme::serif(S, 38.0f), text = theme::small(S, ink(0.74f));
    struct Words {
        std::string name, number, says;
    } words[2];
    const std::string kg = theme::num(tens(blow_ / 9.80665), 0);
    words[0].name = L("Dönmesini iki vida ucu önlüyor", "Two screw tips stop it turning");
    words[1].name = L("Dönmesini bir flanş önlüyor", "A flange stops it turning");
    if (turns) {
        words[0].number = lang ? "A blow like " + kg + " kilograms" : kg + " kilogramlık darbe";
        // (the blow is that of one change: full driving to full braking within the assumed time. A slower one strikes less, hold.py)
        const std::string ms = theme::num(ramp_, 0), kN = theme::num(blow_ * 1e-3, 1);
        words[0].says = lang ? "The tip stands loose in its hole. When full driving turns to full braking within " + ms + " milliseconds (assumed), the sleeve crosses the play and hits each screw with " + kN + " kN; a slower change strikes less."
                             : "Vidanın ucuyla deliği arasında boşluk var. Tam gazdan tam frene " + ms + " milisaniyede (varsayım) geçilirse gömlek boşluğu aşıp iki vidanın her birine " + kN + " kN ile vuruyor; yavaş geçişte darbe küçülür.";
        words[1].number = L("Yerinden oynamıyor", "It stays where it is");
        words[1].says = L("On cıvata flanşı gövdeyle kapağın arasında sıkıyor: boşluk yok, vuracak yer de yok. Aynı geçişte yalnız ", "Ten bolts clamp the flange between housing and shield: no play, nothing to strike. In the same change it gives by only ") +
                        theme::num(2e-3 * std::fabs(wayNow_.front()), 3) + L(" mm esniyor.", " mm.");
    } else {
        for (int k = 0; k < 2; ++k)
            words[k].number = (lang ? "At worst " : "En çok ") + theme::num(worst_[k], 1) + L(" mikrometre", " micrometres");
        const auto where = [&](int k) {
            return L("Dakikada ", "At ") + whole(tens(worstRpm_[k])) + L(" turda, saatte ", " rpm, ") + whole(worstRpm_[k] / kRpmPerKmh) + L(" kilometrede", " km/h");
        };
        words[0].says = where(0) + L(": tam gazla her kalkışta buradan geçilir.", ": passed at every start with the pedal down.");
        words[1].says = where(1) + L(". Bu tutuş ", ". This hold is ") + theme::num(std::round(stiffer_), 0) + L(" kat sert: en çok bu hızda sallanır, boyu öbürünün yarısını bulmaz.", " times as stiff: it shakes most at this speed, and less than half as far.");
    }
    float h = 0.0f;
    for (const Words& q : words) h = std::max(h, pad + S(46.0f) + art + S(22.0f) + S(50.0f) + ui::measureWrapped(inner, q.says, text, 1.35f) + pad - S(4.0f));
    const float y0 = std::max(view.y + S(24.0f), std::min(top, under - h - S(16.0f)));
    for (int k = 0; k < 2; ++k) {
        const float bx = k ? view.x + view.w - S(48.0f) - w : view.x + S(48.0f);
        ui::panel({bx, k ? top : y0, w, h}, ui::withAlpha(theme::glass(), 0.80f), theme::glassBorder(), S(18.0f));
        const float tx = bx + pad;
        float ty = (k ? top : y0) + pad - S(6.0f);
        ui::text(tx, ty, words[k].name, title);
        ty += S(52.0f);
        const ui::Rect box{tx, ty, inner, art};
        if (turns) {
            ui::scissor(&box);
            drawing(box, S, k);
            ui::scissor(nullptr);
        } else curve(box, S, k);
        ty += art + S(18.0f);
        ui::text(tx, ty, words[k].number, big);
        ui::textWrapped(tx, ty + S(52.0f), inner, words[k].says, text, 1.35f);
    }
}
