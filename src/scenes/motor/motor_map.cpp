#include "scenes/motor/motor_map.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <unordered_map>

namespace {

using app::L;

constexpr double kPerRpm = 0.10471975511965977;         // rad/s
constexpr float kRpm = 18000.0f, kNm = 410.0f;          // what the axes reach to
constexpr int kNx = 241, kNy = 329;                     // 75 rpm, 2.5 Nm
constexpr float kLevels[] = {80, 85, 90, 92, 94, 95, 96, 96.5f};
constexpr int kLevelCount = int(sizeof(kLevels) / sizeof(kLevels[0]));
constexpr float kRoom = kRpm * 1.015f;                  // a little air after the last speed

// one hue from the panel's own dark to near white, even steps in lightness; a step for each line, so that the last per cents,
// which are the ones that matter, are as far apart to the eye as the first ten
constexpr unsigned kRamp[] = {0x111C1B, 0x12302E, 0x134442, 0x175B58, 0x207470, 0x338F8A, 0x4FABA6, 0x7BC9C4, 0xBBE7E3};

float step(float eff) {                                 // 0 below the first line .. 8 above the last
    if (eff <= kLevels[0]) return std::max(0.0f, 1.0f - (kLevels[0] - eff) / 20.0f);
    for (int i = 1; i < kLevelCount; ++i)
        if (eff < kLevels[i]) return float(i) + (eff - kLevels[i - 1]) / (kLevels[i] - kLevels[i - 1]);
    return float(kLevelCount);
}
void colour(float eff, float c[4]) {
    const float s = std::clamp(step(eff), 0.0f, float(kLevelCount));
    const int k = std::min(int(s), kLevelCount - 1);
    const float f = s - float(k);
    for (int i = 0; i < 3; ++i) {
        const float a = float((kRamp[k] >> (16 - 8 * i)) & 255u), b = float((kRamp[k + 1] >> (16 - 8 * i)) & 255u);
        c[i] = a + (b - a) * f;
    }
    c[3] = std::clamp((eff - 35.0f) / 45.0f, 0.0f, 1.0f);   // where next to nothing comes out, the panel itself
}

// between the second and third of four uneven points: a cubic with the slope each inner point has among its neighbours
double cubic(const double x[4], const double y[4], double at) {
    const double h = x[2] - x[1], s = (y[2] - y[1]) / h;
    const auto slope = [](double x0, double x1, double x2, double y0, double y1, double y2) {
        const double a = x1 - x0, b = x2 - x1;
        return a <= 0.0 ? (y2 - y1) / b : b <= 0.0 ? (y1 - y0) / a : ((y1 - y0) / a * b + (y2 - y1) / b * a) / (a + b);
    };
    const double m1 = x[0] < x[1] ? slope(x[0], x[1], x[2], y[0], y[1], y[2]) : s, m2 = x[3] > x[2] ? slope(x[1], x[2], x[3], y[1], y[2], y[3]) : s;
    const double t = (at - x[1]) / h, t2 = t * t, t3 = t2 * t;
    return (2 * t3 - 3 * t2 + 1) * y[1] + (t3 - 2 * t2 + t) * h * m1 + (3 * t2 - 2 * t3) * y[2] + (t3 - t2) * h * m2;
}
size_t before(const std::vector<double>& x, double at) {   // the interval at stands in
    const size_t k = size_t(std::upper_bound(x.begin(), x.end(), at) - x.begin());
    return std::clamp<size_t>(k, 1, x.size() - 1) - 1;
}
double linear(const std::vector<double>& x, const std::vector<double>& y, double at) {
    if (at <= x.front()) return y.front();
    if (at >= x.back()) return y.back();
    const size_t k = before(x, at);
    return y[k] + (y[k + 1] - y[k]) * (at - x[k]) / (x[k + 1] - x[k]);
}
std::string whole(double v) {
    const std::string s = theme::thousands((unsigned long long)(std::llround(std::fabs(v))));
    return v < -0.5 ? "\xE2\x88\x92" + s : s;               // (a true minus sign)
}
std::string percent(double v, int digits) { return app::lang() == app::Lang::TR ? "%" + theme::num(v, digits) : theme::num(v, digits) + "%"; }

}   // namespace

ui::Color MotorMap::shade(double eff) {
    float c[4];
    colour(float(eff), c);
    return {c[0] / 255.0f, c[1] / 255.0f, c[2] / 255.0f, 1.0f};
}

double MotorMap::read(const std::vector<double>& v, double rpm, double nm) const {
    const std::vector<double>&x = sheet_.rpm, &y = sheet_.torque;
    const size_t nx = x.size(), i = before(x, rpm), j = before(y, nm);
    rpm = std::clamp(rpm, x.front(), x.back());
    nm = std::clamp(nm, y.front(), y.back());
    double xs[4], across[4];
    for (int a = 0; a < 4; ++a) {
        const size_t c = size_t(std::clamp<long long>((long long)(i) + a - 1, 0, (long long)(nx) - 1));
        double ys[4], vs[4];
        for (int b = 0; b < 4; ++b) {
            const size_t r = size_t(std::clamp<long long>((long long)(j) + b - 1, 0, (long long)(y.size()) - 1));
            ys[b] = y[r];
            vs[b] = v[r * nx + c];
        }
        xs[a] = x[c];
        across[a] = cubic(ys, vs, nm);
    }
    return cubic(xs, across, rpm);
}

double MotorMap::efficiency(double rpm, double nm, double* loss) const {
    const double w = std::max(rpm, 1.0) * kPerRpm;
    double gap = nm;
    for (int k = 0; k < 2; ++k) gap = nm + std::max(0.0, read(sheet_.eaten, rpm, gap)) / std::max(w, 60.0);
    const double lost = std::max(0.0, read(sheet_.loss, rpm, gap)), p = std::fabs(nm) * w;
    if (loss) *loss = lost;
    if (p < 1e-6) return 0.0;
    return nm > 0.0 ? 100.0 * p / (p + lost) : std::max(0.0, 100.0 * (1.0 - lost / p));
}
// flat to the corner, then a curve through the computed speeds
double MotorMap::limit(const std::vector<double>& y, double rpm) const {
    const std::vector<double>& x = sheet_.rpm;
    if (rpm < flatTo_ + 500.0 || rpm >= x.back()) return linear(x, y, rpm);
    const size_t k = before(x, rpm), e = std::min(k + 2, x.size() - 1);
    const double xs[4] = {x[k - 1], x[k], x[k + 1], x[e]}, ys[4] = {y[k - 1], y[k], y[k + 1], y[e]};
    return cubic(xs, ys, rpm);
}
double MotorMap::most(double rpm) const { return limit(most_, rpm); }
double MotorMap::least(double rpm) const { return limit(least_, rpm); }
bool MotorMap::inside(float rpm, float nm) const { return rpm >= 0.0f && rpm <= kRpm && nm <= most(rpm) && nm >= least(rpm); }

float MotorMap::seen(float rpm, float nm) const {
    const float x = std::clamp(rpm / kRpm, 0.0f, 1.0f) * (kNx - 1), y = std::clamp(0.5f + 0.5f * nm / kNm, 0.0f, 1.0f) * (kNy - 1);
    const int i = std::min(int(x), kNx - 2), j = std::min(int(y), kNy - 2);
    const float a = x - float(i), b = y - float(j);
    const float* p = &eff_[size_t(j) * kNx + size_t(i)];
    return (p[0] * (1 - a) + p[1] * a) * (1 - b) + (p[kNx] * (1 - a) + p[kNx + 1] * a) * b;
}

void MotorMap::make(const MotorRun& run) {
    eff_.clear();
    sheet_ = run.sheet();
    if (sheet_.rpm.size() < 4 || sheet_.torque.size() < 4) return;
    // outside the limits the tables repeat the limit's own loss; for lines that arrive there smoothly they go on as they came
    const size_t nx = sheet_.rpm.size(), ny = sheet_.torque.size();
    const std::vector<double>& y = sheet_.torque;
    for (std::vector<double>* v : {&sheet_.loss, &sheet_.eaten})
        for (size_t i = 0; i < nx; ++i)
            for (int side = 0; side < 2; ++side) {
                const double edge = side ? sheet_.least[i] : sheet_.most[i], sign = side ? -1.0 : 1.0;
                const auto beyond = [&](size_t j) { return sign * y[j] > sign * edge + 0.01; };
                size_t in = side ? ny - 1 : 0, first = ny;       // the last row but one inside, and the first outside
                for (size_t n = 0; n < ny; ++n) {
                    const size_t j = side ? ny - 1 - n : n;
                    if (beyond(j)) {
                        first = j;
                        break;
                    }
                    if (sign * y[j] < sign * edge - 6.0) in = j;
                }
                if (first == ny) continue;
                const double at = (*v)[first * nx + i], slope = (at - (*v)[in * nx + i]) / (edge - y[in]);
                for (size_t j = 0; j < ny; ++j)
                    if (beyond(j)) (*v)[j * nx + i] = at + slope * (y[j] - edge);
            }
    most_.clear();
    least_.clear();
    flatTo_ = 0.0f;
    for (size_t i = 0; i < sheet_.rpm.size(); ++i) {
        const double w = std::max(sheet_.rpm[i] * kPerRpm, 60.0);
        most_.push_back(sheet_.most[i] - read(sheet_.eaten, sheet_.rpm[i], sheet_.most[i]) / w);
        least_.push_back(sheet_.least[i] - read(sheet_.eaten, sheet_.rpm[i], sheet_.least[i]) / w);
        if (sheet_.most[i] > 0.985 * sheet_.most[0]) flatTo_ = float(sheet_.rpm[i]);
    }
    std::vector<float> e(size_t(kNx) * kNy, 0.0f);
    best_ = Best();
    for (int j = 0; j < kNy; ++j)
        for (int i = 0; i < kNx; ++i) {
            const double r = double(kRpm) * i / (kNx - 1), t = double(kNm) * (2.0 * j / (kNy - 1) - 1.0);
            const double v = efficiency(std::max(r, 5.0), t);
            e[size_t(j) * kNx + size_t(i)] = float(v);
            if (v > best_.eff && t > 0.0 && t <= most(r)) best_ = {r, t, v};
        }
    eff_ = std::move(e);
    lasting_ = run.lasting();
    roads_.clear();
    for (const RunDuty& d : run.duties) {
        double r, t;
        run.steadyPlace(d, r, t);
        roads_.push_back({float(r), float(t)});
    }
    trace();
    place();
    fieldW_ = fieldH_ = 0;
}

// the lines of equal efficiency: each cell of the field that a level passes through gives a piece of it, the pieces are
// joined through the cells' shared sides, and what lies outside the motor's limits is cut away
void MotorMap::trace() {
    lines_.clear();
    const auto X = [](float i) { return kRpm * i / (kNx - 1); };
    const auto Y = [](float j) { return kNm * (2.0f * j / (kNy - 1) - 1.0f); };
    for (int level = 0; level < kLevelCount; ++level) {
        const float q = kLevels[level];
        std::unordered_map<int, std::array<int, 2>> meets;   // a cell's side -> the sides it is joined to
        std::unordered_map<int, std::array<float, 2>> at;
        const auto side = [&](int i, int j, bool up) {       // the crossing between (i, j) and its neighbour to the right or above
            const float a = eff_[size_t(j) * kNx + size_t(i)], b = up ? eff_[size_t(j + 1) * kNx + size_t(i)] : eff_[size_t(j) * kNx + size_t(i) + 1];
            const int id = 2 * (j * kNx + i) + (up ? 1 : 0);
            const float f = (q - a) / (b - a);
            at[id] = up ? std::array<float, 2>{X(float(i)), Y(float(j) + f)} : std::array<float, 2>{X(float(i) + f), Y(float(j))};
            return id;
        };
        const auto join = [&](int a, int b) {
            for (const auto& [from, to] : {std::pair<int, int>{a, b}, {b, a}}) {
                auto& m = meets.try_emplace(from, std::array<int, 2>{-1, -1}).first->second;
                (m[0] < 0 ? m[0] : m[1]) = to;
            }
        };
        for (int j = 0; j + 1 < kNy; ++j)
            for (int i = 0; i + 1 < kNx; ++i) {
                const float* p = &eff_[size_t(j) * kNx + size_t(i)];
                const bool a = p[0] >= q, b = p[1] >= q, c = p[kNx + 1] >= q, d = p[kNx] >= q;
                int s[4], n = 0;
                if (a != b) s[n++] = side(i, j, false);
                if (b != c) s[n++] = side(i + 1, j, true);
                if (c != d) s[n++] = side(i, j + 1, false);
                if (d != a) s[n++] = side(i, j, true);
                if (n >= 2) join(s[0], s[1]);
                if (n == 4) join(s[2], s[3]);
            }
        std::unordered_map<int, bool> done;
        const auto walk = [&](int from) {
            std::vector<float> xy;
            int now = from, was = -1;
            while (now >= 0 && !done[now]) {
                done[now] = true;
                xy.push_back(at[now][0]);
                xy.push_back(at[now][1]);
                const auto& m = meets[now];
                const int next = m[0] != was && m[0] >= 0 && !done[m[0]] ? m[0] : m[1];
                was = now;
                now = next;
            }
            if (now == from && xy.size() > 4) {               // (it closes on itself)
                xy.push_back(xy[0]);
                xy.push_back(xy[1]);
            }
            // only what lies inside the limits, cut where it leaves them
            std::vector<float> piece;
            const auto keep = [&] {
                float len = 0.0f;
                for (size_t k = 2; k + 1 < piece.size(); k += 2) len += std::hypot((piece[k] - piece[k - 2]) / kRpm, (piece[k + 1] - piece[k - 1]) / (2.0f * kNm));
                if (len > 0.03f) lines_.push_back({level, piece});
                piece.clear();
            };
            const auto edge = [&](float x0, float y0, float x1, float y1) {   // from inside (0) to outside (1)
                float lo = 0.0f, hi = 1.0f;
                for (int k = 0; k < 14; ++k) {
                    const float m = 0.5f * (lo + hi);
                    (inside(x0 + (x1 - x0) * m, y0 + (y1 - y0) * m) ? lo : hi) = m;
                }
                piece.push_back(x0 + (x1 - x0) * lo);
                piece.push_back(y0 + (y1 - y0) * lo);
            };
            for (size_t k = 0; k + 1 < xy.size(); k += 2) {
                const bool in = inside(xy[k], xy[k + 1]);
                if (k >= 2) {
                    const bool was_ = inside(xy[k - 2], xy[k - 1]);
                    if (!was_ && in) edge(xy[k], xy[k + 1], xy[k - 2], xy[k - 1]);
                    if (was_ && !in) {
                        edge(xy[k - 2], xy[k - 1], xy[k], xy[k + 1]);
                        keep();
                    }
                }
                if (in) {
                    piece.push_back(xy[k]);
                    piece.push_back(xy[k + 1]);
                }
            }
            keep();
        };
        for (const auto& [id, m] : meets)
            if (m[1] < 0 && !done[id]) walk(id);               // the open ones from an end
        for (const auto& [id, m] : meets)
            if (!done[id]) walk(id);
    }
}

// one number on each line, above and below: where it stands furthest from the other numbers and from the roads' names
void MotorMap::place() {
    labels_.clear();
    std::vector<std::array<float, 2>> taken;
    for (const auto& q : roads_)                                 // (a road's name takes the room beside its place)
        for (float k : {0.0f, 0.5f, 1.0f}) taken.push_back({q[0] + (q[0] > 15000.0f ? -1600.0f : 1700.0f) * k, q[1] > 300.0f ? q[1] - 30.0f * k : q[1] + 26.0f * k});
    if (lasting_.size() > 3)
        for (float r : {800.0f, 1800.0f, 2900.0f, 3900.0f}) taken.push_back({r, float(lasting_[0].nm[0]) + 30.0f});   // (and so does the dashed line's)
    const auto apart = [](float r0, float t0, float r1, float t1) { return std::hypot((r0 - r1) / kRpm * 1.55f, (t0 - t1) / (2.0f * kNm)); };
    for (int half = 0; half < 2; ++half)
        for (int level = kLevelCount - 1; level >= 0; --level) {
            float best = -1.0f, r = 0.0f, t = 0.0f;
            for (const Line& l : lines_) {
                if (l.level != level) continue;
                for (size_t k = 0; k + 1 < l.xy.size(); k += 2) {
                    const float x = l.xy[k], y = l.xy[k + 1];
                    if ((half ? -y : y) < 14.0f || x > 0.965f * kRpm || x < 0.03f * kRpm) continue;
                    float edge = 1e9f;                           // (its own width clear of the edge, where that falls away too)
                    for (float q : {x - 420.0f, x, x + 420.0f}) edge = std::min(edge, float(half ? y - least(q) : most(q) - y));
                    if (edge < 24.0f) continue;
                    float d = 0.16f;
                    for (const auto& q : taken) d = std::min(d, apart(x, y, q[0], q[1]));
                    d += 0.02f * x / kRpm;                       // (all else alike, to the right, where the lines lie wide apart)
                    if (d > best) best = d, r = x, t = y;
                }
            }
            if (best < 0.045f) continue;                         // no room for it: its neighbours' numbers say enough
            taken.push_back({r, t});
            labels_.push_back({level, r, t});
        }
}

// the field in the very pixels it is shown in
void MotorMap::paint(int w, int h) {
    std::vector<unsigned char> px(size_t(w) * size_t(h) * 4, 0);
    for (int x = 0; x < w; ++x) {
        const float r = (float(x) + 0.5f) / float(w) * kRoom;
        if (r > kRpm) continue;
        const float up = float(most(r)), down = float(least(r)), perPx = 2.0f * kNm / float(h);
        // how steep the limit is here: its edge is as soft everywhere, measured across it
        const float r2 = std::min(r + kRoom / float(w), kRpm), su = float(most(r2) - up) / perPx, sd = float(least(r2) - down) / perPx;
        for (int y = 0; y < h; ++y) {
            const float t = kNm * (1.0f - 2.0f * (float(y) + 0.5f) / float(h));
            const float in = std::min((up - t) / perPx / std::sqrt(1.0f + su * su), (t - down) / perPx / std::sqrt(1.0f + sd * sd));
            if (in <= -0.5f) continue;
            float c[4];
            colour(seen(r, t), c);
            unsigned char* p = &px[(size_t(y) * size_t(w) + size_t(x)) * 4];
            for (int k = 0; k < 3; ++k) p[k] = (unsigned char)(std::lround(std::clamp(c[k], 0.0f, 255.0f)));
            p[3] = (unsigned char)(std::lround(255.0f * c[3] * std::clamp(in + 0.5f, 0.0f, 1.0f)));
        }
    }
    if (!field_.valid() || fieldW_ != w || fieldH_ != h) {
        ui::freeImage(field_);
        field_ = ui::createImage(w, h);
    }
    ui::updateImage(field_, px.data(), w, h);
    fieldW_ = w;
    fieldH_ = h;
}

void MotorMap::follow(const MotorRun& run, float dt) {
    // the trail holds the way of the last twelve seconds of watching; standing still, it runs out
    sinceTrail_ += dt;
    if (sinceTrail_ < 0.05f) return;
    sinceTrail_ = 0.0f;
    if (run.turning() || run.on()) {
        trail_.push_back(float(run.rpm()));
        trail_.push_back(float(run.torque()));
    } else if (trail_.size() >= 2) trail_.erase(trail_.begin(), trail_.begin() + 2);
    while (trail_.size() > 480) trail_.erase(trail_.begin(), trail_.begin() + 2);
}

void MotorMap::draw(const ui::Rect& r, const theme::Scale& S, const MotorRun& run, float alpha, const float* cursor) {
    if (!ok() || alpha < 0.01f) return;
    const auto ink = [&](float a) { return ui::withAlpha(theme::text(), a * alpha); };
    const auto dark = [&](float a) { return ui::withAlpha(ui::hex(0x0B1211), a * alpha); };
    const auto accent = [&](float a) { return ui::withAlpha(ui::hex(0xF09A4E), a * alpha); };
    ui::panel(r, ui::withAlpha(ui::hex(0x101216), 0.86f * alpha), ui::withAlpha(theme::glassBorder(), theme::glassBorder().a * alpha), S(18.0f));

    const int lang = app::lang() == app::Lang::TR ? 0 : 1;
    const float noteH = note[lang].empty() ? 0.0f : ui::measureWrapped(r.w - S(56.0f), note[lang], theme::small(S), 1.3f) + S(12.0f);
    const float pad = S(28.0f), x0 = r.x + pad + S(46.0f), x1 = r.x + r.w - pad, y0 = r.y + pad + S(78.0f), y1 = r.y + r.h - pad - S(80.0f) - noteH;
    const float w = x1 - x0, h = y1 - y0;
    const auto X = [&](double rpm) { return x0 + w * float(rpm) / kRoom; };
    const auto Y = [&](double nm) { return y0 + h * (0.5f - 0.5f * float(nm) / kNm); };
    const ui::TextStyle title = theme::serif(S, 30.0f, ink(1.0f)), small = theme::small(S, ink(0.66f)), faint = theme::small(S, ink(0.42f)), tick = theme::mono(S, 14.0f, ink(0.62f)),
                        tickFaint = theme::mono(S, 13.0f, ink(0.38f)), name = theme::small(S, ink(0.95f));

    // the head: what it shows, and what the motor does this moment
    const bool live = run.turning() && std::fabs(run.torque() * run.rpm()) > 100.0;
    const double eff = live ? run.value("eff") : 0.0;
    ui::text(r.x + pad, r.y + pad - S(8.0f), L("Verim haritası", "Efficiency map"), title);
    ui::text(r.x + pad, r.y + pad + S(34.0f), L("Elektriğin yüzde kaçı harekete dönüşüyor; açık renk: az kayıp", "How many per cent of the electricity become motion; pale: little is lost"), small);
    if (live && std::isfinite(eff)) {
        const std::string v = percent(eff, 1), what = run.torque() < 0.0 ? L("geri kazanıyor", "won back") : L("şu an", "now");
        const ui::TextStyle big = theme::mono(S, 34.0f, ink(1.0f));
        const float bw = ui::measure(v, big);
        ui::text(x1 - bw, r.y + pad - S(10.0f), v, big);
        ui::circle(x1 - bw - S(20.0f), r.y + pad + S(13.0f), S(6.5f), accent(1.0f));
        ui::text(x1 - ui::measure(what, faint), r.y + pad + S(34.0f), what, faint);
    }

    // the axes: the car's speed for everyone, the motor's own under it
    for (int t = -300; t <= 300; t += 100) {
        ui::rect({x0, Y(t) - 0.5f, w, 1.0f}, ui::hex(0xFFFFFF, (t ? 0.07f : 0.30f) * alpha));
        const std::string s = whole(t);
        ui::text(x0 - S(10.0f) - ui::measure(s, tick), Y(t) - S(10.0f), s, tick);
    }
    ui::text(r.x + pad, y0 - S(16.0f), L("tork, Nm", "torque, Nm"), faint);
    for (int k = 0; k <= 200; k += 50) {
        const float x = X(k * MotorRun::kRpmPerKmh);
        ui::rect({x - 0.5f, y0, 1.0f, h}, ui::hex(0xFFFFFF, 0.05f * alpha));
        const std::string s = std::to_string(k) + (k == 200 ? L(" km/sa", " km/h") : "");
        ui::text(x - 0.5f * ui::measure(std::to_string(k), tick), y1 + S(8.0f), s, tick);
    }
    for (int k = 0; k <= 18000; k += 3000) {
        const std::string s = k ? theme::thousands((unsigned long long)k) : "0";
        const float tw = ui::measure(s, tickFaint);
        if (k == 18000) ui::text(X(k) - tw - S(4.0f) - ui::measure(L(" d/dk", " rpm"), tickFaint), y1 + S(30.0f), s + L(" d/dk", " rpm"), tickFaint);
        else ui::text(X(k) - 0.5f * tw, y1 + S(30.0f), s, tickFaint);
    }

    // the field
    const int pw = std::max(8, int(std::lround(w))), ph = std::max(8, int(std::lround(h)));
    if (pw != fieldW_ || ph != fieldH_) paint(pw, ph);
    ui::imageClear(field_, {x0, y0, w, h}, alpha);
    std::vector<float> xy;
    for (const Line& l : lines_) {
        xy.clear();
        for (size_t k = 0; k + 1 < l.xy.size(); k += 2) {
            xy.push_back(X(l.xy[k]));
            xy.push_back(Y(l.xy[k + 1]));
        }
        ui::polyline(xy.data(), int(xy.size() / 2), S(1.3f), l.level < 3 ? ink(0.34f) : dark(0.55f));
    }

    // the limits: solid what the drive can never pass, dashed what it can hold without end
    for (int side = 0; side < 2; ++side) {
        xy.clear();
        const float at0 = X(0.0), at1 = X(kRpm);
        for (float x = at0; x < at1; x += S(3.0f)) {
            const double rpm = (x - x0) / w * kRoom;
            xy.push_back(x);
            xy.push_back(Y(side ? least(rpm) : most(rpm)));
        }
        xy.push_back(at1);
        xy.push_back(Y(side ? least(kRpm) : most(kRpm)));
        xy.push_back(at1);
        xy.push_back(Y(0.0));
        ui::polyline(xy.data(), int(xy.size() / 2), S(2.0f), ink(0.92f));
        if (lasting_.size() < 2) continue;
        xy.clear();
        std::vector<float> under;
        for (const MotorRun::Lasting& q : lasting_) {
            const double lim = side ? least(q.rpm) : most(q.rpm), nm = side ? std::max(q.nm[1], lim) : std::min(q.nm[0], lim);
            xy.push_back(X(q.rpm));
            xy.push_back(Y(nm));
        }
        ui::polyline(xy.data(), int(xy.size() / 2), S(4.0f), dark(0.40f));
        ui::polyline(xy.data(), int(xy.size() / 2), S(2.0f), ink(0.95f), S(9.0f), S(6.0f));
    }

    const auto tag = [&](float cx, float cy, const std::string& s, const ui::TextStyle& st, float a) {
        const float tw = ui::measure(s, st), th = ui::lineHeight(st);
        ui::rect({cx - 0.5f * tw - S(7.0f), cy - 0.5f * th - S(2.0f), tw + S(14.0f), th + S(4.0f)}, dark(a), S(6.0f));
        ui::text(cx - 0.5f * tw, cy - 0.5f * th, s, st);
    };
    for (const Label& l : labels_) {
        const float q = kLevels[l.level];
        float c[4];
        colour(q, c);
        const ui::TextStyle st = theme::mono(S, 14.0f, l.level < 4 ? ink(0.92f) : dark(0.95f));
        const std::string s = theme::num(q, q > std::floor(q) ? 1 : 0);
        const float tw = ui::measure(s, st), th = ui::lineHeight(st), x = X(l.rpm), y = Y(l.nm);
        ui::rect({x - 0.5f * tw - S(3.0f), y - 0.5f * th, tw + S(6.0f), th}, {c[0] / 255.0f, c[1] / 255.0f, c[2] / 255.0f, 0.96f * alpha}, S(4.0f));
        ui::text(x - 0.5f * tw, y - 0.5f * th, s, st);
    }
    // what the limits are, beside them
    ui::text(X(500.0), Y(most(500.0)) - S(24.0f), L("akımın sınırı, 500 A etkin", "the current's limit, 500 A rms"), faint);
    {
        const double rpm = std::min(16000.0, double(flatTo_) * 1.55);
        ui::text(X(rpm) + S(12.0f), Y(most(rpm)) - S(24.0f), L("gerilimin sınırı, 800 V", "the voltage's limit, 800 V"), faint);
    }
    if (lasting_.size() > 3) {
        size_t k = lasting_.size() / 2;
        for (size_t i = 0; i < lasting_.size(); ++i)
            if (lasting_[i].rpm >= 2000.0) {
                k = i;
                break;
            }
        // (over the line where it stands highest and not on it: the motor's own point comes to rest there)
        tag(X(lasting_[k].rpm) + S(18.0f), Y(lasting_[0].nm[0]) - S(17.0f), L("durmadan verebildiği", "what it can hold for ever"), theme::small(S, ink(0.92f)), 0.66f);
    }
    ui::text(x1 - S(6.0f) - ui::measure(L("aşağısı fren: motor üreteç olur", "below: braking, a generator"), faint), y1 - S(28.0f),
             L("aşağısı fren: motor üreteç olur", "below: braking, a generator"), faint);

    // the five roads
    for (size_t k = 0; k < run.duties.size(); ++k) {
        const RunDuty& d = run.duties[k];
        double rpm, nm;
        run.steadyPlace(d, rpm, nm);
        nm = std::min(nm, most(rpm));
        const float x = X(rpm), y = Y(nm);
        const bool now = int(k) == run.duty;
        ui::circle(x, y, S(6.0f), dark(0.85f));
        ui::circle(x, y, S(4.0f), now ? accent(1.0f) : ink(0.95f));
        const std::string& s = d.name[lang];
        const float tw = ui::measure(s, name);
        const bool left = x + tw + S(24.0f) > x1;
        tag(left ? x - 0.5f * tw - S(16.0f) : x + 0.5f * tw + S(16.0f), nm > 300.0 ? y + S(18.0f) : y - S(17.0f), s, theme::small(S, ink(now ? 1.0f : 0.80f)), 0.66f);
    }

    // the motor's own way, and itself
    const int n = int(trail_.size() / 2);
    for (int pass = 0; pass < 2; ++pass)
        for (int k = 0; k + 1 < n; k += 6) {
            xy.clear();
            for (int i = k; i <= std::min(k + 6, n - 1); ++i) {
                xy.push_back(X(trail_[size_t(2 * i)]));
                xy.push_back(Y(trail_[size_t(2 * i + 1)]));
            }
            float len = 0.0f;
            for (size_t i = 2; i + 1 < xy.size(); i += 2) len += std::hypot(xy[i] - xy[i - 2], xy[i + 1] - xy[i - 1]);
            if (len < 0.5f) continue;
            const float a = std::pow(float(k + 6) / float(std::max(n, 7)), 1.5f);
            ui::polyline(xy.data(), int(xy.size() / 2), S(pass ? 3.0f : 6.0f), pass ? accent(std::min(1.0f, a)) : dark(0.45f * std::min(1.0f, a)));
        }
    // cut back, it stands elsewhere than its road asks: from the one to the other
    if (run.cutBack()) {
        double rpm, nm;
        run.steadyPlace(run.duties[size_t(run.duty)], rpm, nm);
        const float ax = X(rpm), ay = Y(std::min(nm, most(rpm))), bx = X(run.rpm()), by = Y(run.torque()), d = std::hypot(bx - ax, by - ay);
        if (d > S(44.0f)) {
            const float ux = (bx - ax) / d, uy = (by - ay) / d, sx = ax + ux * S(11.0f), sy = ay + uy * S(11.0f), ex = bx - ux * S(17.0f), ey = by - uy * S(17.0f), k = S(8.0f);
            for (int pass = 0; pass < 2; ++pass) {
                const ui::Color c = pass ? accent(1.0f) : dark(0.55f);
                const float wide = S(pass ? 2.0f : 5.0f);
                ui::line(sx, sy, ex, ey, wide, c);
                ui::line(ex, ey, ex - (ux + 0.6f * uy) * k, ey - (uy - 0.6f * ux) * k, wide, c);
                ui::line(ex, ey, ex - (ux - 0.6f * uy) * k, ey - (uy + 0.6f * ux) * k, wide, c);
            }
        }
    }
    if (run.turning() || run.on()) {
        const float x = X(run.rpm()), y = Y(run.torque());
        ui::circle(x, y, S(13.0f), dark(0.70f));
        ui::circle(x, y, S(9.5f), ink(1.0f));
        ui::circle(x, y, S(7.0f), accent(1.0f));
    }

    if (noteH > 0.0f) ui::textWrapped(r.x + pad, y1 + S(60.0f), r.w - 2.0f * pad, note[lang], small, 1.3f);
    ui::text(r.x + pad, y1 + S(60.0f) + noteH,
             L("Bizim hesabımız; yalnız motor, elektroniğinin kaybı hariç. Sargı ", "Our computation; the motor alone, its electronics' loss left out. Winding at ") + theme::num(sheet_.copperC, 0) +
                 L(" °C'deyken; nokta şu anki sıcaklığıyla.", " °C; the point as it is now."), faint);

    // under the free cursor: what the motor would do there
    if (cursor && cursor[0] >= x0 && cursor[0] <= X(kRpm) && cursor[1] >= y0 && cursor[1] <= y1) {
        const double rpm = (cursor[0] - x0) / w * kRoom, nm = kNm * (1.0 - 2.0 * (cursor[1] - y0) / h);
        if (inside(float(rpm), float(nm)) && rpm > 50.0) {
            double loss = 0.0;
            const double e = efficiency(rpm, nm, &loss);
            const std::string a = percent(e, 1), b = whole(rpm / MotorRun::kRpmPerKmh) + L(" km/sa, ", " km/h, ") + whole(nm) + " Nm",
                              c = theme::num(std::fabs(nm) * rpm * kPerRpm * 1e-3, 0) + " kW, " + (loss < 950.0 ? whole(std::round(loss / 10.0) * 10.0) + " W" : theme::num(loss * 1e-3, 1) + " kW") + L(" ısı", " of heat");
            const ui::TextStyle big = theme::mono(S, 19.0f, ink(1.0f));
            const float tw = std::max({ui::measure(a, big), ui::measure(b, small), ui::measure(c, small)}) + S(28.0f), th = S(88.0f);
            const float tx = cursor[0] + S(18.0f) + tw > r.x + r.w ? cursor[0] - S(18.0f) - tw : cursor[0] + S(18.0f), ty = std::clamp(cursor[1] - 0.5f * th, r.y + S(6.0f), r.y + r.h - th - S(6.0f));
            ui::panel({tx, ty, tw, th}, ui::withAlpha(ui::hex(0x101216), 0.94f * alpha), ui::hex(0xFFFFFF, 0.16f * alpha), S(10.0f));
            ui::text(tx + S(14.0f), ty + S(9.0f), a, big);
            ui::text(tx + S(14.0f), ty + S(36.0f), b, small);
            ui::text(tx + S(14.0f), ty + S(58.0f), c, small);
        }
    }
}
