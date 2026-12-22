#include "scenes/motor/motor_run.h"

#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <limits>
#include <thread>

namespace {

const double kNone = std::numeric_limits<double>::quiet_NaN();

// the car (RUNNING.md, "The load"): all assumed, of the class such a motor drives
const double kMass = 1850.0, kRotating = 1.05, kRoll = 0.010, kCdA = 0.57, kAir = 1.2, kWheel = 0.330, kGear = 9.0, kGearEff = 0.97, kG = 9.81;
const double kBrake = 2.5;             // m/s2, the most it slows by
const double kSlew = 1400.0;           // Nm a second: how quickly the drive changes the torque
const double kCutBack = 0.3, kGiveBack = 2.0, kSlack = 8.0;   // s, s; K it must have cooled before more is given again
const double kMaxRate = 60.0, kWarmest = 6.0;   // the motor's clock at most; kelvins a second of watching

std::vector<double> numbers(const Json& j) {
    std::vector<double> v;
    v.reserve(j.items.size());
    for (const Json& x : j.items) v.push_back(x.number(kNone));
    return v;
}
double along(const std::vector<double>& x, const std::vector<double>& y, double at) {
    if (x.empty() || y.size() < x.size()) return kNone;
    if (at <= x.front()) return y.front();
    if (at >= x.back()) return y[x.size() - 1];
    const size_t k = size_t(std::upper_bound(x.begin(), x.end(), at) - x.begin()) - 1;
    const double t = (at - x[k]) / std::max(1e-12, x[k + 1] - x[k]);
    return y[k] + (y[k + 1] - y[k]) * t;
}
RunTable table(const Json& j, const std::vector<double>& rpm, const std::vector<double>& torque) {
    RunTable t;
    t.rpm = &rpm;
    t.torque = &torque;
    if (j.items.size() != torque.size()) return RunTable();
    for (const Json& row : j.items) {
        if (row.items.size() != rpm.size()) return RunTable();
        for (const Json& x : row.items) t.v.push_back(x.number(0.0));
    }
    return t;
}
bool fits(const std::string& rule, const std::string& id) {
    if (!rule.empty() && rule.back() == '*') return id.compare(0, rule.size() - 1, rule, 0, rule.size() - 1) == 0;
    return id == rule;
}

// a formula, worked out as it is read
struct Reader {
    const char* p;
    const MotorRun& run;
    bool bad = false;
    void skip() {
        while (*p == ' ') ++p;
    }
    bool take(char c) {
        skip();
        if (*p != c) return false;
        ++p;
        return true;
    }
    double sum() {
        double v = product();
        for (;;) {
            if (take('+')) v += product();
            else if (take('-')) v -= product();
            else return v;
        }
    }
    double product() {
        double v = sign();
        for (;;) {
            if (take('*')) v *= sign();
            else if (take('/')) v /= sign();
            else return v;
        }
    }
    double sign() {
        if (take('-')) return -sign();
        if (take('+')) return sign();
        const double v = atom();
        return take('^') ? std::pow(v, sign()) : v;
    }
    double atom() {
        skip();
        if (take('(')) {
            const double v = sum();
            if (!take(')')) bad = true;
            return v;
        }
        if ((*p >= '0' && *p <= '9') || *p == '.') {
            char* e = nullptr;
            const double v = std::strtod(p, &e);
            p = e;
            return v;
        }
        const char* s = p;
        while ((*p >= 'a' && *p <= 'z') || (*p >= 'A' && *p <= 'Z') || (*p >= '0' && *p <= '9') || *p == '_' || *p == '.') ++p;
        const std::string name(s, size_t(p - s));
        if (name.empty()) {
            bad = true;
            return kNone;
        }
        if (take('(')) {
            std::vector<double> a = {sum()};
            while (take(',')) a.push_back(sum());
            if (!take(')')) bad = true;
            if (name == "abs") return std::fabs(a[0]);
            if (name == "sqrt") return std::sqrt(a[0]);
            if (name == "min") return *std::min_element(a.begin(), a.end());
            if (name == "max") return *std::max_element(a.begin(), a.end());
            bad = true;
            return kNone;
        }
        return run.value(name);
    }
};

}   // namespace

double RunTable::at(double r, double t) const {
    if (v.empty()) return kNone;
    const auto place = [](const std::vector<double>& x, double at, size_t& k, double& f) {
        if (at <= x.front() || x.size() < 2) {
            k = 0;
            f = 0.0;
        } else if (at >= x.back()) {
            k = x.size() - 2;
            f = 1.0;
        } else {
            k = size_t(std::upper_bound(x.begin(), x.end(), at) - x.begin()) - 1;
            f = (at - x[k]) / std::max(1e-12, x[k + 1] - x[k]);
        }
    };
    size_t i, j;
    double a, b;
    place(*rpm, r, i, a);
    place(*torque, t, j, b);
    const size_t n = rpm->size(), i1 = std::min(i + 1, n - 1), j1 = std::min(j + 1, torque->size() - 1);
    if (nearest) a = a < 0.5 ? 0.0 : 1.0, b = b < 0.5 ? 0.0 : 1.0;
    return (v[j * n + i] * (1 - a) + v[j * n + i1] * a) * (1 - b) + (v[j1 * n + i] * (1 - a) + v[j1 * n + i1] * a) * b;
}

// ------------------------------------------------------------------------------------------------------- the heat
bool RunHeat::load(const std::string& path, std::string& err) {
    Json j;
    if (!Json::load(path, j, &err)) return false;
    *this = RunHeat();
    C_ = numbers(j["C"]);
    const int n = int(C_.size());
    if (n == 0) {
        err = "no nodes in " + path;
        return false;
    }
    for (const Json& d : j["domains"].items) {
        Domain x;
        x.name = d["name"].text();
        x.r = numbers(d["r"]);
        x.z = numbers(d["z"]);
        x.first = int(d["first"].number());
        if (x.r.empty() || x.z.empty() || x.first < 0 || x.first + int(x.r.size() * x.z.size()) > n) {
            err = "domain " + x.name + " past the nodes: " + path;
            return false;
        }
        domains.push_back(x);
    }
    for (const auto& [name, v] : j["parts"].fields) parts.push_back({name, v.text()});
    // the longest pattern first: a part's own name before a family's
    std::stable_sort(parts.begin(), parts.end(), [](const auto& a, const auto& b) { return a.first.size() > b.first.size(); });
    std::map<std::string, int> lawOf;
    for (const Json& l : j["laws"].items) {
        lawOf[l["name"].text()] = int(laws_.size());
        laws_.push_back({numbers(l["rpm"]), numbers(l["value"])});
    }
    std::vector<std::vector<Link>> of(static_cast<size_t>(n));
    const auto inside = [&](int a) { return a >= 0 && a < n; };
    const auto lawIndex = [&](const Json& l) {
        if (l.type == Json::Type::Number) return int(l.num);
        const auto it = lawOf.find(l.text());
        return it == lawOf.end() ? -1 : it->second;
    };
    for (const char* key : {"edges", "edges_rpm"})
        for (const Json& e : j[key].items) {
            const int a = int(e[size_t(0)].number(-1)), b = int(e[size_t(1)].number(-1));
            if (!inside(a) || !inside(b)) {
                err = "an edge past the nodes: " + path;
                return false;
            }
            const int law = e.items.size() > 3 ? lawIndex(e[size_t(3)]) : -1;
            of[size_t(a)].push_back({b, e[size_t(2)].number(), law, false});
            of[size_t(b)].push_back({a, e[size_t(2)].number(), law, false});
        }
    for (const Json& e : j["flow"].items) {
        const int a = int(e[size_t(0)].number(-1)), b = int(e[size_t(1)].number(-1));
        if (!inside(a) || !inside(b)) {
            err = "a stream past the nodes: " + path;
            return false;
        }
        of[size_t(b)].push_back({a, e[size_t(2)].number(), e.items.size() > 3 ? lawIndex(e[size_t(3)]) : -1, true});
    }
    start_.assign(size_t(n) + 1, 0);
    for (int i = 0; i < n; ++i) {
        start_[size_t(i)] = int(links_.size());
        links_.insert(links_.end(), of[size_t(i)].begin(), of[size_t(i)].end());
    }
    start_[size_t(n)] = int(links_.size());
    held_.assign(size_t(n), 0);
    T.assign(size_t(n), 65.0);
    for (const Json& f : j["fixed"].items) {
        const int k = int(f["node"].number(-1));
        if (!inside(k)) continue;
        held_[size_t(k)] = 1;
        T[size_t(k)] = f["T"].number(25.0);
    }
    for (const auto& [name, v] : j["sources"].fields)
        for (const Json& s : v.items) {
            const int k = int(s[size_t(0)].number(-1));
            if (inside(k)) sources_[name].push_back({k, s[size_t(1)].number()});
        }
    for (const auto& [name, v] : j["probes"].fields) {
        Probe p;
        const Json& list = v.type == Json::Type::Array ? v : v["nodes"];
        for (const Json& k : list.items)
            if (inside(int(k.number(-1)))) p.nodes.push_back(int(k.number()));
        if (v.has("node") && inside(int(v["node"].number(-1)))) p.nodes.push_back(int(v["node"].number()));
        p.mean = v["how"].text() == "mean";
        probes[name] = p;
    }
    for (const char* key : {"limits", "ratings"})
      for (const auto& [name, v] : j[key].fields) {
        Limit l;
        l.cuts = key[0] == 'l';
        l.amps = numbers(v["by_current"]["I_rms"]);
        l.at = numbers(v["by_current"]["T"]);
        l.name = name;
        l.probe = v["probe"].text(name);
        l.kind = v["kind"].text();
        l.T = v["T"].number(0.0);
        l.text[0] = v["tr"].text();
        l.text[1] = v["en"].text();
        if (l.T > 0.0) limits.push_back(l);
    }
    q_.assign(size_t(n), 0.0);
    old_ = T;
    return true;
}

double RunHeat::Limit::now(double a) const {
    const double t = at.empty() ? T : along(amps, at, a);
    return std::isfinite(t) ? t : T;
}

int RunHeat::domainOf(const std::string& id) const {
    for (const auto& [rule, name] : parts)
        if (fits(rule, id))
            for (size_t d = 0; d < domains.size(); ++d)
                if (domains[d].name == name) return int(d);
    return -1;
}

double RunHeat::probe(const std::string& name, const std::vector<double>& at) const {
    const auto it = probes.find(name);
    if (it == probes.end() || it->second.nodes.empty()) return kNone;
    double most = -1e30, sum = 0.0;
    for (int k : it->second.nodes) {
        most = std::max(most, at[size_t(k)]);
        sum += at[size_t(k)];
    }
    return it->second.mean ? sum / double(it->second.nodes.size()) : most;
}

// backward Euler: every node's new temperature from its neighbours' new ones, swept forwards and backwards until it holds
void RunHeat::solve(double h, double rpm, const std::map<std::string, double>& watts, int most, double close) {
    const int n = int(T.size());
    std::fill(q_.begin(), q_.end(), 0.0);
    for (const auto& [name, w] : watts) {
        const auto it = sources_.find(name);
        if (it != sources_.end())
            for (const auto& [k, share] : it->second) q_[size_t(k)] += share * w;
    }
    std::vector<double> law(laws_.size() + 1, 1.0);
    for (size_t k = 0; k < laws_.size(); ++k) law[k + 1] = along(laws_[k].rpm, laws_[k].value, rpm);
    old_ = T;
    const double over = 1.0;
    for (sweeps = 0; sweeps < most; ++sweeps) {
        double worst = 0.0;
        for (int s = 0; s < n; ++s) {
            const int i = (sweeps & 1) ? n - 1 - s : s;
            if (held_[size_t(i)]) continue;
            const double c = h > 0.0 ? C_[size_t(i)] / h : 0.0;
            double up = c * old_[size_t(i)] + q_[size_t(i)], down = c;
            for (int k = start_[size_t(i)]; k < start_[size_t(i) + 1]; ++k) {
                const Link& l = links_[size_t(k)];
                const double g = l.G * law[size_t(l.law + 1)];
                up += g * T[size_t(l.to)];
                down += g;
            }
            if (down <= 0.0) continue;
            const double d = up / down - T[size_t(i)];
            T[size_t(i)] += over * d;
            worst = std::max(worst, std::fabs(d));
        }
        if (worst < close) break;
    }
    // what the held nodes took, and what the metal kept
    cooling = 0.0;
    stored = 0.0;
    for (int i = 0; i < n; ++i) {
        if (!held_[size_t(i)]) {
            if (h > 0.0) stored += C_[size_t(i)] * (T[size_t(i)] - old_[size_t(i)]) / h;
            for (int k = start_[size_t(i)]; k < start_[size_t(i) + 1]; ++k) {
                const Link& l = links_[size_t(k)];
                if (!l.from && held_[size_t(l.to)]) cooling += l.G * law[size_t(l.law + 1)] * (T[size_t(i)] - T[size_t(l.to)]);
                if (l.from) cooling += 0.0;   // (a stream's heat leaves with its last node: counted below)
            }
        }
    }
    // a stream carries off what it gained: every one-way link brings W (T_from - T_here) into its node
    for (int i = 0; i < n; ++i)
        for (int k = start_[size_t(i)]; k < start_[size_t(i) + 1]; ++k) {
            const Link& l = links_[size_t(k)];
            if (l.from && !held_[size_t(i)]) cooling += l.G * law[size_t(l.law + 1)] * (T[size_t(i)] - T[size_t(l.to)]);
        }
}
void RunHeat::step(double h, double rpm, const std::map<std::string, double>& watts) {
    if (ok() && h > 0.0) solve(h, rpm, watts, 80, 2e-4);
}
void RunHeat::settle(double rpm, const std::map<std::string, double>& watts) {
    if (!ok()) return;
    // long steps first, then none: the far ends of the shaft are slow to hear of the coolant
    for (int k = 0; k < 60; ++k) solve(600.0, rpm, watts, 400, 1e-5);
}

// every node's balance at once, by elimination: some nine hundred equations, half a second's work spread over the loading
bool RunHeat::settled(double rpm, const std::vector<std::string>& names, std::vector<std::vector<double>>& out) const {
    const size_t n = T.size(), m = names.size() + 1;
    if (!n) return false;
    std::vector<double> A(n * n, 0.0), B(n * m, 0.0);
    std::vector<double> law(laws_.size() + 1, 1.0);
    for (size_t k = 0; k < laws_.size(); ++k) law[k + 1] = along(laws_[k].rpm, laws_[k].value, rpm);
    for (size_t i = 0; i < n; ++i) {
        double down = 0.0;
        if (!held_[i])
            for (int k = start_[i]; k < start_[i + 1]; ++k) {
                const Link& l = links_[size_t(k)];
                const double g = l.G * law[size_t(l.law + 1)];
                A[i * n + size_t(l.to)] -= g;
                down += g;
            }
        if (down > 0.0) A[i * n + i] += down;
        else {
            A[i * n + i] = 1.0;                               // (held, or joined to nothing: as warm as it stands)
            B[i * m] = T[i];
        }
    }
    for (size_t k = 1; k < m; ++k) {
        const auto it = sources_.find(names[k - 1]);
        if (it == sources_.end()) continue;
        for (const auto& [i, share] : it->second)
            if (!held_[size_t(i)]) B[size_t(i) * m + k] += share;
    }
    std::vector<size_t> row(n);
    for (size_t i = 0; i < n; ++i) row[i] = i;
    for (size_t c = 0; c < n; ++c) {
        size_t best = c;
        for (size_t i = c + 1; i < n; ++i)
            if (std::fabs(A[row[i] * n + c]) > std::fabs(A[row[best] * n + c])) best = i;
        std::swap(row[c], row[best]);
        const double* p = &A[row[c] * n];
        const double *pb = &B[row[c] * m], d = p[c];
        if (std::fabs(d) < 1e-14) return false;
        for (size_t i = c + 1; i < n; ++i) {
            double* q = &A[row[i] * n];
            const double f = q[c] / d;
            if (f == 0.0) continue;
            for (size_t j = c + 1; j < n; ++j) q[j] -= f * p[j];
            double* qb = &B[row[i] * m];
            for (size_t j = 0; j < m; ++j) qb[j] -= f * pb[j];
        }
    }
    out.assign(m, std::vector<double>(n, 0.0));
    for (size_t k = 0; k < m; ++k)
        for (size_t c = n; c-- > 0;) {
            const double* p = &A[row[c] * n];
            double b = B[row[c] * m + k];
            for (size_t j = c + 1; j < n; ++j) b -= p[j] * out[k][j];
            out[k][c] = b / p[c];
        }
    return true;
}

// ------------------------------------------------------------------------------------------------------- the motor
bool MotorRun::load(const std::string& root, const std::string& dir) {
    missing.clear();
    duties.clear();
    const auto duty_ = [&](const char* id, const char* tr, const char* en, const char* whatTr, const char* whatEn, double kmh, double grade, double kg, double cda, double bench) {
        RunDuty d;
        d.id = id;
        d.name[0] = tr;
        d.name[1] = en;
        d.what[0] = whatTr;
        d.what[1] = whatEn;
        d.kmh = kmh;
        d.grade = grade;
        d.trailerKg = kg;
        d.trailerCdA = cda;
        d.benchRpm = bench;
        d.scaleTop = bench > 0 || grade > 0 || kmh > 200 ? 180.0 : kmh > 100 ? 120.0 : 100.0;
        duties.push_back(d);
    };
    duty_("sehir", "Şehir", "Town", "50 km/sa, düz yol", "50 km/h, level road", 50, 0, 0, 0, 0);
    duty_("otoyol", "Otoyol", "Motorway", "130 km/sa, düz yol", "130 km/h, level road", 130, 0, 0, 0, 0);
    duty_("yokus", "Yokuş, römorkla", "Hill, with a trailer", "80 km/sa, %10 yokuş, 1.500 kg römork", "80 km/h, 10% grade, a 1,500 kg trailer", 80, 0.10, 1500, 0.9, 0);
    duty_("sonhiz", "Son hız", "Top speed", "gaz sonuna kadar, düz yol", "flat out, level road", 248.83, 0, 0, 0, 0);
    duty_("tamyuk", "Tam yük", "Full load", "test tezgâhında, verebildiği en büyük güçle", "on a test bench, at all the power it can give", 0, 0, 0, 0, 6300);
    duty = std::clamp(duty, 0, int(duties.size()) - 1);

    std::string err;
    Json m;
    tables_.clear();
    byRpm_.clear();
    copper_.clear();
    mapRpm_.clear();
    if (Json::load(dir + "run_map.json", m, &err)) {
        mapRpm_ = numbers(m["rpm"]);
        mapTorque_ = numbers(m["torque_Nm"]);
        maxTorque_ = numbers(m["max_torque_Nm"]);
        minTorque_ = numbers(m["min_torque_Nm"]);
        tables_["I_rms"] = table(m["I_rms"], mapRpm_, mapTorque_);
        tables_["gamma_deg"] = table(m["gamma_deg"], mapRpm_, mapTorque_);
        for (const auto& [name, v] : m["loss_W"].fields) tables_["loss." + name] = table(v, mapRpm_, mapTorque_);
        for (const auto& [name, v] : m["loss_rpm_W"].fields) byRpm_[name] = numbers(v);
        // how a copper loss follows its temperature: the direct-current part grows with the resistance, the eddies' falls
        const Json& ref = m["reference"];
        const double refC = ref["copper_C"].number(120.0), alpha = ref["alpha_per_K"].number(0.00393);
        for (const auto& [name, v] : m["loss_W"].fields) {
            if (name.compare(0, 3, "cu_") != 0) continue;
            CopperLaw c;
            c.refC = refC;
            c.alpha = alpha;
            c.dc = ref["dc_W_per_A2"][name].number(0.0);
            c.probe = name == "cu_end_de" ? "winding_end_de" : name == "cu_end_nde" ? "winding_end_nde" : name == "cu_leads" ? "leads" : "winding_slot";
            copper_[name] = c;
        }
        if (tables_["I_rms"].empty() || maxTorque_.size() != mapRpm_.size()) {
            missing += "run_map.json: uneven tables; ";
            mapRpm_.clear();
            tables_.clear();
        }
    } else missing += "run_map.json; ";
    if (!heat.load(dir + "run_thermal.json", err)) {
        missing += "run_thermal.json; ";
        heat = RunHeat();
    }
    vibration = Json();
    vibrationData.clear();
    nModes_ = 0;
    forceAt_ = 0;
    if (Json::load(dir + "run_vibration.json", vibration, &err)) {
        vibRpm_ = numbers(vibration["rpm"]);
        vibTorque_ = numbers(vibration["torque_Nm"]);
        for (const auto& [name, v] : vibration["points"].fields) {
            const Json& t = v.type == Json::Type::Array ? v : v["value"];
            RunTable x = table(t, vibRpm_, vibTorque_);
            for (const Json& n : vibration["nearest"].items) x.nearest = x.nearest || n.text() == name;
            if (!x.empty()) tables_[name] = x;
        }
        std::ifstream in(dir + "run_vibration.bin", std::ios::binary | std::ios::ate);
        if (in) {
            vibrationData.resize(size_t(in.tellg()) / 4);
            in.seekg(0);
            in.read(reinterpret_cast<char*>(vibrationData.data()), std::streamsize(vibrationData.size() * 4));
        }
        orders_ = numbers(vibration["orders"]);
        shapeR_ = numbers(vibration["r_mm"]);
        shapePhi_ = numbers(vibration["phi_deg"]);
        const Json &sh = vibration["tables"]["shape"], &am = vibration["tables"]["amplitude"];
        nModes_ = std::min(16, int(sh["shape"][size_t(0)].number(0)));
        shapeAt_ = size_t(sh["offset"].number(0));
        amplitudeAt_ = size_t(am["offset"].number(0));
        const Json& tf = vibration["tooth_force"];
        forceAt_ = tf.has("offset") && size_t(tf["offset"].number(0)) + vibRpm_.size() * vibTorque_.size() * (orders_.size() + 1) * 8 <= vibrationData.size() ? size_t(tf["offset"].number(0)) : 0;
        const size_t all = size_t(sh["shape"][size_t(0)].number(0));
        if (nModes_ > 0 && (shapeAt_ + all * shapeR_.size() * shapePhi_.size() * 2 > vibrationData.size() ||
                            amplitudeAt_ + vibRpm_.size() * vibTorque_.size() * orders_.size() * all * 2 > vibrationData.size())) {
            missing += "run_vibration.bin (short); ";
            nModes_ = 0;
        }
    } else missing += "run_vibration.json; ";
    stressRpm_.assign(4, {});
    Json s;
    if (Json::load(root + "/assets/motor/gen/stress.json", s, &err)) {
        for (const Json& r : s["by_rpm"].items) {
            const char* k[4] = {"rpm", "bridge", "bore", "fit_pressure"};
            for (int i = 0; i < 4; ++i) stressRpm_[size_t(i)].push_back(r[k[i]].number());
        }
        yield_ = s["yield_MPa"]["minimum"].number(420.0);
    }
    for (double r = 500.0; r <= 18000.0; r += 50.0) {
        greatest_[0] = std::max(greatest_[0], maxTorque(r) * r / 9.5492966);
        greatest_[1] = std::max(greatest_[1], -minTorque(r) * r / 9.5492966);
    }
    reset();
    return !mapRpm_.empty();
}

void MotorRun::reset() {
    on_ = false;
    steady_ = true;
    omega_ = torque_ = drag_ = amps_ = gamma_ = accel_ = time_ = warming_ = 0.0;
    rate_ = heldBack_ = 1.0;
    short_ = 0.0;
    setOut();
    heldBy_.clear();
    watts_.clear();
    if (heat.ok()) {
        heat.settle(0.0, {});
        const double c = heat.probe("coolant_in");
        restT_ = std::isfinite(c) ? c : 65.0;
    }
}

void MotorRun::cool() {
    if (heat.ok()) heat.settle(0.0, {});
    trueTime();
    heldBack_ = 1.0;
    heldBy_.clear();
}

double MotorRun::maxTorque(double r) const {
    const double t = along(mapRpm_, maxTorque_, r);
    if (std::isfinite(t)) return t;
    return r < 6300.0 ? 348.0 : 348.0 * 6300.0 / std::max(r, 1.0);   // (the map not there yet)
}

// It is the power that is cut and not the torque: a hill asks nearly the same torque at every speed, so a car whose torque
// falls below it would only slow until it nearly stood, while one whose power is cut slows to the speed that power climbs at
double MotorRun::allowed(double r, double share, bool back) const {
    const double most = share * greatest_[back ? 1 : 0] / std::max(r / 9.5492966, 1e-3);
    return back ? std::max(minTorque(r), -most) : std::min(maxTorque(r), most);
}

double MotorRun::peakPower(double& atRpm) const {
    double best = 0.0;
    for (double r = 500.0; r <= 18000.0; r += 50.0) {
        const double t = maxTorque(r), w = r / 9.5492966;
        double eaten = 0.0;
        for (const char* k : {"loss.fe_rotor", "loss.magnets"}) {
            const auto it = tables_.find(k);
            if (it != tables_.end()) eaten += it->second.at(r, t);
        }
        for (const char* k : {"bearing_de", "bearing_nde", "seal", "gap_air", "end_air"}) {
            const auto it = byRpm_.find(k);
            if (it != byRpm_.end()) eaten += along(mapRpm_, it->second, r);
        }
        const double kw = (t * w - eaten) * 1e-3;
        if (kw > best) best = kw, atRpm = r;
    }
    return best;
}

MotorRun::Sheet MotorRun::sheet() const {
    Sheet s;
    if (mapRpm_.empty() || tables_.find("I_rms") == tables_.end()) return s;
    s.rpm = mapRpm_;
    s.torque = mapTorque_;
    s.amps = tables_.at("I_rms").v;
    s.loss.assign(s.amps.size(), 0.0);
    s.eaten.assign(s.amps.size(), 0.0);
    const size_t n = mapRpm_.size();
    for (const auto& [name, t] : tables_) {
        if (name.compare(0, 5, "loss.") != 0) continue;
        const bool eats = name == "loss.fe_rotor" || name == "loss.magnets";
        for (size_t i = 0; i < s.loss.size(); ++i) {
            s.loss[i] += t.v[i];
            if (eats) s.eaten[i] += t.v[i];
        }
    }
    for (const auto& [name, v] : byRpm_)
        for (size_t i = 0; i < s.loss.size(); ++i) {
            s.loss[i] += v[i % n];
            if (name != "resolver") s.eaten[i] += v[i % n];
        }
    for (double r : mapRpm_) {
        s.most.push_back(maxTorque(r));
        s.least.push_back(minTorque(r));
    }
    if (!copper_.empty()) s.copperC = copper_.begin()->second.refC;
    return s;
}

void MotorRun::steadyPlace(const RunDuty& d, double& r, double& nm) const {
    if (d.benchRpm > 0.0) {
        r = d.benchRpm;
        nm = maxTorque(r);
        return;
    }
    r = d.kmh * kRpmPerKmh;
    nm = std::min(resistance(d.kmh / 3.6, d) * kWheel / (kGear * kGearEff), maxTorque(r));
}

std::vector<MotorRun::Lasting> MotorRun::lasting(double every) const {
    std::vector<Lasting> all;
    if (!heat.ok() || mapRpm_.empty()) return all;
    for (double r = 0.0; r <= mapRpm_.back() + 1.0; r += every) all.push_back({r});
    std::vector<std::string> names;
    for (const auto& [name, t] : tables_)
        if (name.compare(0, 5, "loss.") == 0) names.push_back(name.substr(5));
    for (const auto& [name, v] : byRpm_) names.push_back(name);
    const RunTable& I = tables_.at("I_rms");
    const auto one = [&](Lasting& l) {
        std::vector<std::vector<double>> part;
        if (!heat.settled(l.rpm, names, part)) return;
        const double r = l.rpm, w = std::max(r / 9.5492966, 60.0);
        std::vector<double> T(part[0].size()), watts(names.size());
        // how much more torque than this the drive would allow, were it given without end; `by`: the limit that takes the most
        const auto room = [&](double t, bool back, std::string& by) {
            const double amps = I.at(r, t);
            T = part[0];
            for (int turn = 0; turn < 40; ++turn) {            // the copper's loss and its temperature, until they agree
                const std::vector<double> was = T;
                for (size_t k = 0; k < names.size(); ++k) {
                    const auto tab = tables_.find("loss." + names[k]);
                    double W = tab != tables_.end() ? std::max(0.0, tab->second.at(r, t)) : r > 1.0 ? std::max(0.0, along(mapRpm_, byRpm_.at(names[k]), r)) : 0.0;
                    const auto c = copper_.find(names[k]);
                    if (c != copper_.end()) W = ofCopper(names[k], W, amps, turn ? std::min(heat.probe(c->second.probe, was), 400.0) : 120.0);
                    watts[k] = W;
                }
                T = part[0];
                for (size_t k = 0; k < names.size(); ++k)
                    for (size_t i = 0; i < T.size(); ++i) T[i] += watts[k] * part[k + 1][i];
                double d = 0.0;
                for (size_t i = 0; i < T.size(); ++i) d = std::max(d, std::fabs(T[i] - was[i]));
                if (turn && d < 0.01) break;
            }
            double left = 1.0;
            for (const RunHeat::Limit& q : heat.limits) {
                const double at = heat.probe(q.probe, T);
                if (!q.cuts || !std::isfinite(at)) continue;
                const double k = std::clamp((q.now(amps) - at) / 10.0, 0.0, 1.0);
                if (k < left) left = k, by = q.name;
            }
            return std::fabs(allowed(r, left, back)) - std::fabs(t);
        };
        for (int side = 0; side < 2; ++side) {
            const double top = side ? minTorque(r) : maxTorque(r);
            std::string by, none;
            double lo = 0.0, hi = 1.0;
            if (room(top * 0.999, side == 1, by) < 0.0) {
                for (int k = 0; k < 16; ++k) {
                    const double mid = 0.5 * (lo + hi);
                    (room(top * mid, side == 1, by) >= 0.0 ? lo : hi) = mid;
                }
                l.by[side] = by;
            } else lo = 1.0;
            const double t = top * lo;
            double eaten = 0.0;
            for (const char* k : {"loss.fe_rotor", "loss.magnets"}) eaten += tables_.at(k).at(r, t);
            for (const char* k : {"bearing_de", "bearing_nde", "seal", "gap_air", "end_air"})
                if (byRpm_.count(k)) eaten += r > 1.0 ? along(mapRpm_, byRpm_.at(k), r) : 0.0;
            l.nm[side] = t - eaten / w;
        }
    };
    std::atomic<size_t> next{0};
    std::vector<std::thread> hands;
    for (int k = 0; k < 6; ++k)
        hands.emplace_back([&] {
            for (size_t i = next++; i < all.size(); i = next++) one(all[i]);
        });
    for (std::thread& h : hands) h.join();
    return all;
}

double MotorRun::minTorque(double r) const {
    const double t = along(mapRpm_, minTorque_, r);
    return std::isfinite(t) ? t : -maxTorque(r);
}

double MotorRun::resistance(double v, const RunDuty& d) const {
    const double m = kMass + d.trailerKg, a = std::atan(d.grade);
    return m * kG * (kRoll * std::cos(a) + std::sin(a)) + 0.5 * kAir * (kCdA + d.trailerCdA) * v * v;
}

double MotorRun::ofCopper(const std::string& name, double w, double amps, double T) const {
    const auto c = copper_.find(name);
    if (c == copper_.end()) return w;
    const CopperLaw& l = c->second;
    if (!std::isfinite(T)) T = l.refC;
    const double k = (1.0 + l.alpha * (T - 20.0)) / (1.0 + l.alpha * (l.refC - 20.0));
    const double dc = l.dc > 0.0 ? std::min(w, l.dc * amps * amps) : w;
    return dc * k + (w - dc) / k;
}
void MotorRun::losses() {
    const double r = rpm(), t = gapTorque();
    const RunTable& I = tables_["I_rms"];
    const double amps = r > 1.0 || std::fabs(torque_) > 0.5 ? (I.empty() ? 0.0 : I.at(r, t)) : 0.0;
    for (const auto& [name, tab] : tables_)
        if (name.compare(0, 5, "loss.") == 0) {
            const std::string k = name.substr(5);
            double w = r > 1.0 || std::fabs(t) > 0.5 ? std::max(0.0, tab.at(r, t)) : 0.0;
            const auto c = copper_.find(k);
            if (c != copper_.end() && w > 0.0) w = ofCopper(k, w, amps, heat.ok() ? heat.probe(c->second.probe) : kNone);
            watts_[k] = w;
        }
    for (const auto& [name, v] : byRpm_) watts_[name] = r > 1.0 ? std::max(0.0, along(mapRpm_, v, r)) : 0.0;
    // what the rotor and its bearings eat never reaches the shaft
    double eaten = 0.0;
    for (const char* k : {"fe_rotor", "magnets", "bearing_de", "bearing_nde", "seal", "gap_air", "end_air"}) {
        const auto it = watts_.find(k);
        if (it != watts_.end()) eaten += it->second;
    }
    drag_ = eaten / std::max(omega_, 60.0);
}

// h seconds of the motor's own time
void MotorRun::work(double h) {
    const RunDuty& d = duties[size_t(duty)];
    const double r = rpm(), v = r / kRpmPerKmh / 3.6, m = (kMass + d.trailerKg) * kRotating;
    const double most = std::max(0.0, allowed(r, heldBack_, false) - drag_), least = std::min(0.0, allowed(r, heldBack_, true) + drag_);
    double want = 0.0, a = 0.0;
    if (d.benchRpm > 0.0) {
        // the bench holds the speed, the motor pulls against it with all it has
        const double goal = on_ ? d.benchRpm : 0.0, da = std::clamp((goal - r) * 2.0, -2600.0, 2600.0);
        want = on_ && r > 0.9 * goal ? most : on_ ? std::min(30.0, most) : 0.0;
        short_ = on_ && r > 0.9 * goal ? 1.0 : 0.0;
        omega_ += da * h / 9.5492966;
        if (!on_ && r < 12.0) omega_ = 0.0;
        a = da / kRpmPerKmh / 3.6;
        torque_ += std::clamp(want - torque_, -kSlew * h, kSlew * h * 0.35);
    } else {
        const double goal = on_ ? d.kmh / 3.6 : 0.0, res = resistance(v, d);
        a = std::clamp((goal - v) * 0.8, -kBrake, 50.0);
        if (v <= 0.0 && !on_) a = 0.0;
        const double F = m * a + (v > 0.0 || on_ ? res : 0.0);
        want = F >= 0.0 ? F * kWheel / (kGear * kGearEff) : F * kWheel * kGearEff / kGear;
        // near standing the wheels' own brakes take over; a car that is to stop is never pulled on, a hill stops it by itself
        if (want < 0.0) want *= std::clamp((v * 3.6 - 3.0) / 9.0, 0.0, 1.0);
        else if (!on_) want = 0.0;
        short_ += ((want > most + 0.5 || want < least - 0.5 ? 1.0 : 0.0) - short_) * (1.0 - std::exp(-h));
        want = std::clamp(want, least, most);
        torque_ += std::clamp(want - torque_, -kSlew * h, kSlew * h);
        const double pull = torque_ >= 0.0 ? torque_ * kGear * kGearEff / kWheel : torque_ * kGear / (kGearEff * kWheel);
        double got = (pull - (v > 0.0 || pull > res ? res : pull)) / m;
        if (a < 0.0) got = std::min(got, std::max(a, got - 8.0));   // the brakes add what the motor does not hold
        a = got;
        omega_ += got * h * 3.6 * kRpmPerKmh / 9.5492966;
        if (omega_ < 0.0 || (!on_ && v < 0.05)) omega_ = 0.0;
        // (the steps are long while the clock hurries: never past the speed it is after)
        const double top = goal * 3.6 * kRpmPerKmh / 9.5492966;
        if (on_ && got > 0.0 && omega_ > top && v <= goal) omega_ = top;
    }
    if (omega_ <= 0.0 && !on_) torque_ = 0.0;
    omega_ = std::min(omega_, 18000.0 / 9.5492966);
    accel_ = a;
}

void MotorRun::step(double dt) {
    dt = std::clamp(dt, 0.0, 0.1);
    if (dt <= 0.0 || duties.empty()) return;
    slowNow_ *= std::exp(std::log(std::max(slow, 1.0) / slowNow_) * (1.0 - std::exp(-dt * 3.5)));

    // the clock: true while the speed changes, then faster and faster, but nothing warms quicker than can be followed
    const double calm = 1.0 - std::clamp((std::fabs(accel_) - 0.03) / 0.25, 0.0, 1.0);
    double aim = 1.0 + (kMaxRate - 1.0) * calm * calm;
    if (warming_ > 1e-6) aim = std::min(aim, std::max(1.0, kWarmest / warming_));
    rate_ *= std::exp(std::log(aim / rate_) * (1.0 - std::exp(-dt * (aim > rate_ ? 0.9 : 8.0))));
    steady_ = std::fabs(accel_) < 0.05;

    const double h = dt * rate_, before = time_;
    const int n = std::max(1, int(std::ceil(h / 0.04)));
    for (int k = 0; k < std::min(n, 40); ++k) work(h / std::min(n, 40));
    time_ = on_ || omega_ > 0.0 ? before + h : time_;
    losses();
    const RunTable &I = tables_["I_rms"], &g = tables_["gamma_deg"];
    const bool live = omega_ > 0.0 || std::fabs(torque_) > 0.5;
    amps_ = live && !I.empty() ? I.at(rpm(), gapTorque()) : 0.0;
    gamma_ = live && !g.empty() ? g.at(rpm(), gapTorque()) : 45.0;

    if (heat.ok()) {
        std::map<std::string, double> was;
        for (const auto& [name, p] : heat.probes) was[name] = heat.probe(name);
        heat.step(h, rpm(), watts_);
        double w = 0.0;
        for (const auto& [name, T0] : was) {
            const double d = (heat.probe(name) - T0) / h;
            if (std::isfinite(d) && name != "air" && name.compare(0, 7, "coolant") != 0) w = std::max(w, std::fabs(d));
        }
        warming_ += (w - warming_) * (1.0 - std::exp(-dt * 6.0));
        // near a limit the drive gives less: all of it until ten kelvins before, nothing at the limit itself
        const auto share = [&](const RunHeat::Limit& l, double T) {
            if (l.amps.empty() || I.empty()) return std::clamp((l.now(amps_) - T) / 10.0, 0.0, 1.0);
            // this limit falls as the current rises: the share is the one that leaves room for the current it draws itself.
            // (Asked at the current of the step before, the two would chase each other)
            const double r = std::max(rpm(), 1.0);
            double lo = 0.0, hi = 1.0;
            for (int i = 0; i < 22; ++i) {
                const double mid = i ? 0.5 * (lo + hi) : 1.0;
                if (std::clamp((l.now(I.at(r, allowed(r, mid, false))) - T) / 10.0, 0.0, 1.0) >= mid) lo = mid;
                else hi = mid;
            }
            return lo;
        };
        double hold = 1.0, give = 1.0;
        std::string by;
        for (const RunHeat::Limit& l : heat.limits) {
            const double T = heat.probe(l.probe);
            if (!l.cuts || !std::isfinite(T)) continue;
            const double k = share(l, T);
            if (k < hold) {
                hold = k;
                by = l.name;
            }
            give = std::min(give, share(l, T + kSlack));
        }
        // it cuts at once and gives back only when the place has cooled by some kelvins: else the power would hunt up and down
        // while the heat evens out inside the winding
        if (hold < heldBack_) heldBack_ += (hold - heldBack_) * (1.0 - std::exp(-h / kCutBack));
        else if (give > heldBack_) heldBack_ += (give - heldBack_) * (1.0 - std::exp(-h / kGiveBack));
        heldBy_ = heldBack_ < 0.985 ? (by.empty() ? heldBy_ : by) : "";
    }
    if (on_) {
        const double g = duties[size_t(duty)].grade;
        since_ += h;
        height_ += kmh() / 3.6 * h * g / std::sqrt(1.0 + g * g);
        if (lasted_ <= 0.0 && cutBack()) lasted_ = since_, climbed_ = height_;
    }
    angle_ += omega_ * dt / slowNow_;
    if (angle_ > 6.283185307179586 * 9000.0) angle_ -= 6.283185307179586 * 9000.0;   // (whole turns of the cages, the balls and the car's wheels too)
}

namespace {
void between(const std::vector<double>& x, double at, size_t& k, double& f) {
    k = 0;
    if (x.size() > 2) k = std::min(x.size() - 2, size_t(std::max<std::ptrdiff_t>(0, std::upper_bound(x.begin(), x.end(), at) - x.begin() - 1)));
    f = x.size() > 1 ? std::clamp((at - x[k]) / std::max(1e-9, x[k + 1] - x[k]), 0.0, 1.0) : 0.0;
}
}   // namespace

void MotorRun::shapes(int inner, int outer, std::vector<float>& out, float r[4]) const {
    out.clear();
    if (!nModes_ || shapeR_.size() < 4 || shapePhi_.size() < 2) return;
    const size_t nr = shapeR_.size(), np = shapePhi_.size();
    // the joint: two rows a hair apart near the sleeve's wall
    size_t joint = nr - 2;
    for (size_t k = 0; k + 1 < nr; ++k)
        if (shapeR_[k] > 116.0 && shapeR_[k + 1] - shapeR_[k] < 0.2) joint = k;
    r[0] = float(shapeR_.front());
    r[1] = float(shapeR_[joint]);
    r[2] = float(shapeR_[joint + 1]);
    r[3] = float(shapeR_.back());
    for (int m = 0; m < nModes_; ++m)
        for (int j = 0; j < inner + outer; ++j) {
            const double at = j < inner ? r[0] + (r[1] - r[0]) * double(j) / double(inner - 1) : r[2] + (r[3] - r[2]) * double(j - inner) / double(std::max(outer - 1, 1));
            size_t a;
            double fa;
            between(shapeR_, at, a, fa);
            if (j == inner - 1) a = joint - 1, fa = 1.0;
            if (j == inner) a = joint + 1 < nr - 1 ? joint + 1 : joint, fa = joint + 1 < nr - 1 ? 0.0 : 1.0;
            for (int i = 0; i < 64; ++i) {
                size_t b;
                double fb;
                between(shapePhi_, shapePhi_.front() + (shapePhi_.back() - shapePhi_.front()) * double(i) / 63.0, b, fb);
                for (size_t c = 0; c < 2; ++c) {
                    const auto v = [&](size_t x, size_t y) { return double(vibrationData[shapeAt_ + ((size_t(m) * nr + x) * np + y) * 2 + c]); };
                    out.push_back(float((v(a, b) * (1 - fb) + v(a, b + 1) * fb) * (1 - fa) + (v(a + 1, b) * (1 - fb) + v(a + 1, b + 1) * fb) * fa));
                }
            }
        }
}
bool MotorRun::pull(int k, double& radial, double& along) const {
    radial = along = 0.0;
    if (!forceAt_ || omega_ <= 0.0) return false;
    const size_t nt = vibTorque_.size(), nk = orders_.size() + 1, tooth = size_t(k & 1);
    size_t i, j;
    double fi, fj;
    between(vibRpm_, rpm(), i, fi);
    between(vibTorque_, gapTorque(), j, fj);
    const double at = angle_ - 0.2617993877991494 * double(k / 2);
    for (size_t o = 0; o < nk; ++o) {
        const double e = o ? std::remainder(orders_[o - 1] * at, 6.283185307179586) : 0.0, c = std::cos(e), s = std::sin(e);
        for (size_t d = 0; d < 2; ++d) {
            const auto v = [&](size_t x, size_t y, size_t p) { return double(vibrationData[forceAt_ + (((x * nt + y) * nk + o) * 2 + tooth) * 4 + d * 2 + p]); };
            double a[2];
            for (size_t p = 0; p < 2; ++p) a[p] = (v(i, j, p) * (1 - fi) + v(i + 1, j, p) * fi) * (1 - fj) + (v(i, j + 1, p) * (1 - fi) + v(i + 1, j + 1, p) * fi) * fj;
            (d ? along : radial) += a[0] * c - a[1] * s;
        }
    }
    return true;
}
void MotorRun::sway(float* q, int stride) const {
    std::fill(q, q + 24 * stride, 0.0f);
    if (!nModes_ || omega_ <= 0.0) return;
    // the amplitudes at this speed and torque, between the solved ones
    const size_t nr = vibRpm_.size(), nt = vibTorque_.size(), nk = orders_.size(), nm = size_t(vibration["tables"]["amplitude"]["shape"][size_t(3)].number(nModes_));
    size_t i, j;
    double fi, fj;
    between(vibRpm_, rpm(), i, fi);
    between(vibTorque_, gapTorque(), j, fj);
    const size_t i1 = std::min(i + 1, nr - 1), j1 = std::min(j + 1, nt - 1);
    for (size_t k = 0; k < nk; ++k) {
        double cs[24], sn[24];
        for (int cell = 0; cell < 24; ++cell) {
            const double e = std::remainder(orders_[k] * (angle_ - 0.2617993877991494 * cell), 6.283185307179586);
            cs[cell] = std::cos(e);
            sn[cell] = std::sin(e);
        }
        for (int m = 0; m < nModes_; ++m) {
            double a[2];
            for (size_t c = 0; c < 2; ++c) {
                const auto v = [&](size_t x, size_t y) { return double(vibrationData[amplitudeAt_ + (((x * nt + y) * nk + k) * nm + size_t(m)) * 2 + c]); };
                a[c] = (v(i, j) * (1 - fi) + v(i1, j) * fi) * (1 - fj) + (v(i, j1) * (1 - fi) + v(i1, j1) * fi) * fj;
            }
            for (int cell = 0; cell < 24; ++cell) q[cell * stride + m] += float(a[0] * cs[cell] - a[1] * sn[cell]);
        }
    }
}

double MotorRun::phase(int k) const {
    const double deg = 0.017453292519943295;
    return amps_ / 500.0 * std::cos(4.0 * angle_ - 45.0 * deg + (90.0 + gamma_) * deg - 2.0943951023931953 * k);
}

double MotorRun::value(const std::string& n) const {
    if (n == "rpm") return rpm();
    if (n == "w") return omega_;
    if (n == "torque") return torque_;
    if (n == "kW") return torque_ * omega_ * 1e-3;
    if (n == "amps") return amps_;
    if (n == "amps_peak") return amps_ * std::sqrt(2.0);
    if (n == "hz") return rpm() / 15.0;
    if (n == "kmh") return kmh();
    if (n == "on") return on_ || omega_ > 0.0 ? 1.0 : 0.0;
    if (n == "t") return time_;
    if (n == "N") return slowNow_;
    if (n == "loss") {
        double s = 0.0;
        for (const auto& [name, w] : watts_) s += w;
        return watts_.empty() ? kNone : s;
    }
    // the losses by where they arise: copper, sheets and magnets, rubbing and stirred air
    if (n == "loss_copper" || n == "loss_iron" || n == "loss_rubbing") {
        double s = 0.0;
        for (const auto& [name, w] : watts_) {
            const char* k = name.compare(0, 3, "cu_") == 0 || name == "pwm_copper" ? "loss_copper" : name.compare(0, 3, "fe_") == 0 || name == "magnets" || name.compare(0, 4, "pwm_") == 0 ? "loss_iron" : name == "resolver" ? "" : "loss_rubbing";
            if (n == k) s += w;
        }
        return watts_.empty() ? kNone : s;
    }
    if (n == "kW_in") return torque_ * omega_ * 1e-3 + value("loss") * 1e-3;
    if (n == "eff") {
        const double p = torque_ * omega_, l = value("loss");
        if (!(std::fabs(p) > 1.0)) return kNone;
        return p > 0.0 ? 100.0 * p / (p + l) : std::max(0.0, 100.0 * (1.0 - l / -p));
    }
    if (n.compare(0, 5, "loss.") == 0) {
        const auto it = watts_.find(n.substr(5));
        return it == watts_.end() ? kNone : it->second;
    }
    if (n.compare(0, 2, "T.") == 0) return heat.ok() ? heat.probe(n.substr(2)) : kNone;
    if (n.compare(0, 6, "limit.") == 0) {
        for (const RunHeat::Limit& l : heat.limits)
            if (l.name == n.substr(6)) return l.now(amps_);
        return kNone;
    }
    if (n == "stress.bridge") return along(stressRpm_[0], stressRpm_[1], rpm());
    if (n == "stress.bore") return along(stressRpm_[0], stressRpm_[2], rpm());
    if (n == "stress.bridge_rest") return along(stressRpm_[0], stressRpm_[1], 0.0);
    if (n == "fit.pressure") return along(stressRpm_[0], stressRpm_[3], rpm());
    const auto it = tables_.find(n);
    return it == tables_.end() ? kNone : it->second.at(rpm(), gapTorque());
}

double MotorRun::eval(const std::string& f) const {
    Reader r{f.c_str(), *this};
    const double v = r.sum();
    r.skip();
    return r.bad || *r.p ? kNone : v;
}

MotorRun::Strain MotorRun::strain(const RunHeat::Limit& l) const {
    static const std::map<std::string, std::pair<const char*, const char*>> kNames = {
        {"winding", {"bakır sargı", "the copper winding"}}, {"magnet", {"mıknatıslar", "the magnets"}}, {"seal", {"keçenin dudağı", "the seal's lip"}}, {"seal_lip", {"keçenin dudağı", "the seal's lip"}},
        {"bearing_de", {"tahrik tarafındaki rulman", "the drive-end bearing"}}, {"bearing_nde", {"arkadaki rulman", "the rear bearing"}}};
    const auto it = kNames.find(l.name);
    Strain s;
    s.id = l.name;
    s.name[0] = it != kNames.end() ? it->second.first : !l.text[0].empty() ? l.text[0] : l.name;
    s.name[1] = it != kNames.end() ? it->second.second : !l.text[1].empty() ? l.text[1] : l.name;
    s.unit = "°C";
    s.value = heat.probe(l.probe);
    s.limit = l.now(amps_);
    s.byCurrent = !l.amps.empty();
    if (std::isfinite(s.value) && s.limit > restT_) s.share = std::max(0.0, (s.value - restT_) / (s.limit - restT_));
    return s;
}

// (the sheet's bridge is not in it: the tight fit strains it at rest already, and nothing it does here brings it near its yield)
MotorRun::Strain MotorRun::worst() const {
    Strain best;
    for (const RunHeat::Limit& l : heat.limits) {
        const Strain s = strain(l);
        if (s.share > best.share) best = s;
    }
    return best;
}

MotorRun::Strain MotorRun::holding() const {
    for (const RunHeat::Limit& l : heat.limits)
        if (l.name == heldBy_) return strain(l);
    return Strain();
}

MotorRun::Strain MotorRun::hottest() const {
    static const struct {
        const char *probe, *tr, *en;
    } kPlaces[] = {{"winding_hot", "bakır sargı", "the copper winding"}, {"magnet_hot", "mıknatıslar", "the magnets"}, {"seal_lip", "keçenin dudağı", "the seal's lip"},
                   {"shaft", "mil", "the shaft"}, {"rotor_iron", "rotorun sacı", "the rotor's sheet"}, {"tooth", "statorun dişleri", "the stator's teeth"},
                   {"bearing_de_ball", "tahrik tarafındaki bilyeler", "the drive-end bearing's balls"}, {"bearing_de_inner", "tahrik tarafındaki rulman", "the drive-end bearing"},
                   {"bearing_nde_ball", "arkadaki bilyeler", "the rear bearing's balls"}, {"bearing_nde_inner", "arkadaki rulman", "the rear bearing"},
                   {"end_plate_de", "rotorun ön diski", "the rotor's front disc"}, {"end_plate_nde", "rotorun arka diski", "the rotor's rear disc"},
                   {"resolver_rotor", "resolver rotoru", "the resolver's rotor"}, {"leads", "sargının uçları", "the winding's leads"}, {"terminals", "faz bağlantıları", "the phase links"}};
    Strain best;
    best.value = -1e9;
    for (const auto& p : kPlaces) {
        const double T = heat.probe(p.probe);
        if (!std::isfinite(T) || T <= best.value) continue;
        best.id = p.probe;
        best.name[0] = p.tr;
        best.name[1] = p.en;
        best.value = T;
    }
    best.unit = "°C";
    for (const RunHeat::Limit& l : heat.limits)
        if (l.probe == best.id) best.limit = l.now(amps_), best.byCurrent = !l.amps.empty();
    best.share = best.value > restT_ ? 1.0 : 0.0;
    return best;
}
