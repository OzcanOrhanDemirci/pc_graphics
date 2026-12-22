// Scene 14 "Motor" at work: the car that loads it, the current the drive gives for a torque, every loss, and the heat
// those losses leave in a network of nodes made from the motor's dimensions. Host only, no GPU: `--run-test` steps it
// without a window. The files come from tools/motor (run_map.json, run_thermal.json, run_vibration.json/.bin); whatever
// is missing is left out and says so by having no value (NaN).
//
// Two clocks. What is slow (speed, torque, temperature) lives on the motor's own time, which runs true while the speed
// changes and hurries once it is steady. What is fast (turning, currents, trembling) is looked at in slow motion: the
// angle shown advances by the speed over `slow`, as under a stroboscope.
#pragma once
#include "core/json.h"

#include <map>
#include <string>
#include <vector>

struct RunDuty {
    std::string id, name[2], what[2];   // Turkish, English: "Otoyol", "130 km/sa, düz yol"
    double kmh = 0.0, grade = 0.0, trailerKg = 0.0, trailerCdA = 0.0;
    double benchRpm = 0.0;              // > 0: on a test bench that holds this speed, the motor at all it can give
    double scaleTop = 180.0;            // C, what the temperature's colours reach to at least on this road
};

// a table over torque (rows) and speed (columns), read between its points
struct RunTable {
    const std::vector<double>*rpm = nullptr, *torque = nullptr;
    std::vector<double> v;              // [torque][rpm]
    bool nearest = false;               // a name and not a size (the loudest order): the nearest entry's, never between two
    double at(double rpmNow, double torqueNow) const;
    bool empty() const { return v.empty(); }
};

// the heat: nodes with a capacity, conductances between them, the coolant's stream, nodes held at a temperature
class RunHeat {
public:
    struct Domain {
        std::string name;
        std::vector<double> r, z;       // the grid (mm), in the assembled motor
        int first = 0;
    };
    struct Probe {
        std::vector<int> nodes;
        bool mean = false;
    };
    struct Limit {
        std::string name, probe, kind;
        double T = 0.0;
        std::vector<double> amps, at;   // a limit that depends on the current (a magnet bears more when less opposes it)
        bool cuts = true;               // the drive gives less before it; false: a rating to be compared with
        std::string text[2];
        double now(double ampsNow) const;
    };
    std::vector<Domain> domains;
    std::vector<std::pair<std::string, std::string>> parts;   // a part's name pattern -> its domain
    std::map<std::string, Probe> probes;
    std::vector<Limit> limits;
    std::vector<double> T;
    double cooling = 0.0, stored = 0.0;   // W carried off by the held nodes, W going into the metal (the last step's)
    int sweeps = 0;

    bool load(const std::string& path, std::string& err);
    bool ok() const { return !T.empty(); }
    int domainOf(const std::string& partId) const;            // -1: none
    // one step of h seconds; watts: each source's name with its power
    void step(double h, double rpm, const std::map<std::string, double>& watts);
    void settle(double rpm, const std::map<std::string, double>& watts);   // as warm as it gets
    // the same worked out directly, for any losses at this speed (the network is linear in them): out[0] every node's
    // temperature without any loss, out[1 + k] what one watt of names[k] adds to it. False: it has no answer
    bool settled(double rpm, const std::vector<std::string>& names, std::vector<std::vector<double>>& out) const;
    double probe(const std::string& name) const { return probe(name, T); }   // NaN: unknown
    double probe(const std::string& name, const std::vector<double>& at) const;

private:
    struct Link {
        int to;
        double G;                                             // W/K, constant
        int law;                                              // -1, or the speed law that multiplies it
        bool from;                                            // a stream that arrives here from `to` (one way)
    };
    struct Law {
        std::vector<double> rpm, value;
    };
    std::vector<double> C_, q_, old_;
    std::vector<int> start_;                                  // each node's links: start_[i] .. start_[i + 1]
    std::vector<Link> links_;
    std::vector<char> held_;
    std::vector<Law> laws_;
    std::map<std::string, std::vector<std::pair<int, double>>> sources_;
    void solve(double h, double rpm, const std::map<std::string, double>& watts, int most, double close);
};

class MotorRun {
public:
    std::vector<RunDuty> duties;
    int duty = 2;                       // the first one: the hill, where something is seen to suffer
    double slow = 500.0;                // asked: how many times slower the turning is shown
    std::string missing;                // what could not be read

    bool load(const std::string& root, const std::string& dir);   // dir: where the run_ files lie
    // (whatever the button changes is seen in true time from its first instant, however far the clock had hurried)
    void start() { on_ = true, trueTime(), setOut(); }
    void stop() { on_ = false, trueTime(); }
    void take(int road) {
        if (road == duty || road < 0 || road >= int(duties.size())) return;
        duty = road;
        trueTime();
        setOut();
    }
    void reset();                       // standing, at the coolant's temperature
    void cool();                        // as it runs, but at the coolant's temperature
    bool on() const { return on_; }
    // something still goes on in it: it turns, or it is warmer than it was at rest
    bool turning() const { return omega_ > 0.05; }
    void step(double dt);               // dt seconds of watching

    double rpm() const { return omega_ * 9.5492966; }
    double kmh() const { return rpm() / kRpmPerKmh; }
    double torque() const { return torque_; }        // at the shaft (Nm)
    double amps() const { return amps_; }
    double gamma() const { return gamma_; }          // electrical degrees from the q axis towards -d
    double angle() const { return angle_; }          // the rotor's, as shown (radians)
    double rate() const { return rate_; }            // the motor's clock against ours
    double slowNow() const { return slowNow_; }
    // what is shown, set from outside (a film whose turning is laid down beforehand): the angle and how many times slowed
    void show(double angle, double slowed) {
        angle_ = angle;
        slowNow_ = slowed;
    }
    double time() const { return time_; }            // the motor's own seconds since it was started
    bool steady() const { return steady_; }
    bool braking() const { return torque_ < -0.5; }
    double heldBack() const { return heldBack_; }    // the share of its greatest power it may give: less than 1 near a temperature's limit
    const std::string& heldBy() const { return heldBy_; }
    bool cutBack() const { return on_ && heldBack_ < 0.97 && short_ > 0.5; }   // and it is less than the road asks for
    // how long this road was borne before the power was first cut back below what it asks (the motor's own seconds; 0: it has
    // not been), and how far up it had led by then (m)
    double lasted() const { return lasted_; }
    double climbed() const { return climbed_; }
    // the current of phase k (0 U, 1 V, 2 W) at the angle shown, over the 500 A rating's peak
    double phase(int k) const;

    RunHeat heat;
    // the trembling (run_vibration.json), read by the renderer too
    Json vibration;
    std::vector<float> vibrationData;
    bool trembles() const { return nModes_ > 0; }
    int modes() const { return nModes_; }
    // the shapes on an even raster: 64 across a cell x rows over the radius, (radial, tangential) in micrometres: `inner`
    // rows as far as the sleeve's wall (r[0] .. r[1]), then `outer` rows from the housing's bore (r[2] .. r[3])
    void shapes(int inner, int outer, std::vector<float>& pairs, float r[4]) const;
    // the pull on tooth k (its middle at 3.75 + 7.5 k degrees) at the angle shown, N over the whole stack: outwards, along the turn
    bool pull(int k, double& radial, double& along) const;
    // how much of each shape every one of the 24 cells takes at the angle shown (cells x stride)
    void sway(float* q, int stride) const;

    // a named value (RUNNING.md, "Names the formulas may use"); NaN when it is not known
    double value(const std::string& name) const;
    // the tables as the map of efficiency needs them, at the reference temperatures: at every [torque at the gap][rpm] all
    // that is lost and the part of it the rotor and its bearings eat before the shaft (W); the current; the most torque each way
    struct Sheet {
        std::vector<double> rpm, torque, loss, eaten, amps, most, least;
        double copperC = 120.0;
    };
    Sheet sheet() const;
    // the torque the shaft gives (0) and takes back (1) without end at a speed, the drive holding every part below its limit
    // by its own rule, and which limit stops it ("": none, the current or the voltage come first)
    struct Lasting {
        double rpm = 0.0, nm[2] = {0.0, 0.0};
        std::string by[2];
    };
    std::vector<Lasting> lasting(double every = 1000.0) const;
    // a road's steady place: the speed, and what the shaft gives there
    void steadyPlace(const RunDuty& d, double& rpm, double& nm) const;
    // the most the shaft gives at the reference temperatures (kW), and the speed it gives it at
    double peakPower(double& atRpm) const;
    // a formula over those names: + - * / ^, brackets, min max abs sqrt; NaN when it cannot be worked out
    double eval(const std::string& formula) const;

    // what is nearest its own limit now
    struct Strain {
        std::string id, name[2], unit;
        double value = 0.0, limit = 0.0, share = 0.0;   // (limit 0: none known)
        bool byCurrent = false;                         // the limit is the one at this current: another at another
    };
    Strain worst() const;
    Strain holding() const;             // the limit the power is cut back for (share 0: none)
    // the warmest of all that is painted by its temperature: its name in a sentence and how warm
    Strain hottest() const;

    // the coolant's temperature the motor rests at, and the load that keeps the present speed (Nm)
    double restT() const { return restT_; }
    static constexpr double kRpmPerKmh = 72.34;

private:
    bool on_ = false, steady_ = true;
    double omega_ = 0.0, torque_ = 0.0, drag_ = 0.0, amps_ = 0.0, gamma_ = 0.0, angle_ = 0.0;
    double rate_ = 1.0, slowNow_ = 500.0, time_ = 0.0, accel_ = 0.0, heldBack_ = 1.0, warming_ = 0.0;
    double restT_ = 65.0, short_ = 0.0;
    double since_ = 0.0, height_ = 0.0, lasted_ = 0.0, climbed_ = 0.0;
    std::string heldBy_;
    std::vector<double> mapRpm_, mapTorque_, maxTorque_, minTorque_, vibRpm_, vibTorque_;
    double greatest_[2] = {0.0, 0.0};                         // W at the air gap: the most it gives, the most it takes back
    std::map<std::string, RunTable> tables_;                  // I_rms, gamma_deg, loss.<name>, vib.<name>, force.<name>
    std::map<std::string, std::vector<double>> byRpm_;        // the losses that follow the speed alone
    std::map<std::string, double> watts_;                     // every loss now
    struct CopperLaw {
        double refC = 120.0, alpha = 0.00393;
        double dc = 0.0;                                      // the direct current's part: W for each ampere squared
        std::string probe;
    };
    std::map<std::string, CopperLaw> copper_;
    int nModes_ = 0;
    std::vector<double> orders_, shapeR_, shapePhi_;
    size_t shapeAt_ = 0, amplitudeAt_ = 0, forceAt_ = 0;      // in vibrationData
    std::vector<std::vector<double>> stressRpm_;              // rpm, bridge, bore, fit pressure
    double yield_ = 420.0;

    void trueTime() { rate_ = 1.0, warming_ = 0.0; }
    void setOut() { since_ = height_ = lasted_ = climbed_ = 0.0; }
    Strain strain(const RunHeat::Limit& l) const;
    double maxTorque(double rpm) const, minTorque(double rpm) const;   // at the air gap
    double allowed(double rpm, double share, bool back) const;         // the same, when the drive leaves a share of the greatest power
    double gapTorque() const { return torque_ + drag_; }      // the field's own: the shaft gets it less the rotor's losses
    double resistance(double v, const RunDuty& d) const;      // the road's, N
    void work(double h);                                      // h seconds of the motor's time
    void losses();
    double ofCopper(const std::string& name, double W, double amps, double T) const;   // a copper loss of the tables, at T
};
