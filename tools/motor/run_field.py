"""Scene "motor" at work: the field solved at the points where the duties of RUNNING.md hold the motor.

The pictures of field.py stand at round currents (100 .. 500 A, each at its best angle, and the two weakened points of the
speed limit). A car on the motorway asks for none of these: about a tenth of the peak torque, the current pushed forward to
hold the voltage down. Here each duty's own current and angle are read from run_map.json at the torque its road asks of the
field (the shaft's, and what the rotor, the bearings and the air eat before it), solved as a single slice over the 30
rotor steps, and written beside the others: assets/motor/gen/run_field_<duty>.bin (em_export.py's form) and run_field.json.

    MOTOR_STATES=<folder of solved states> python run_field.py [sehir otoyol yokus sonhiz]
"""
import json
import os
import sys
import time
from math import atan, cos, pi, sin
from pathlib import Path

import numpy as np

import em_export as X
import field as F

if os.environ.get("MOTOR_STATES"):
    F.WORK = Path(os.environ["MOTOR_STATES"])

# the load (RUNNING.md): speed km/h, grade, trailer kg, trailer drag area m2; the top speed is where the pull runs out
DUTIES = dict(sehir=(50, 0.0, 0, 0.0), otoyol=(130, 0.0, 0, 0.0), yokus=(80, 0.10, 1500, 0.9), sonhiz=(None, 0.0, 0, 0.0))
MASS, ROLL, CDA, AIR, WHEEL, GEAR, GEAR_EFF, G = 1850.0, 0.010, 0.57, 1.2, 0.330, 9.0, 0.97, 9.81
EATEN = ("bearing_de", "bearing_nde", "seal", "gap_air", "end_air")
RPM_PER_KMH = GEAR / (3.6 * 2 * pi * WHEEL) * 60


class Map:
    def __init__(self, path):
        self.d = json.loads(Path(path).read_text(encoding="utf-8"))
        self.rpm, self.t = np.array(self.d["rpm"], float), np.array(self.d["torque_Nm"], float)

    def at(self, table, rpm, torque):
        a = np.array([np.interp(rpm, self.rpm, row) for row in np.asarray(table, float)])
        return float(np.interp(torque, self.t, a))

    def by_rpm(self, row, rpm):
        return float(np.interp(rpm, self.rpm, row))

    def eaten(self, rpm, torque):
        """Torque the field gives and the shaft does not get."""
        w = rpm * pi / 30
        p = sum(self.at(self.d["loss_W"][k], rpm, torque) for k in ("fe_rotor", "magnets"))
        p += sum(self.by_rpm(self.d["loss_rpm_W"][k], rpm) for k in EATEN)
        return p / w


def road(kmh, grade, kg, cda):
    """The shaft's torque that holds this speed."""
    v, m, a = kmh / 3.6, MASS + kg, atan(grade)
    f = m * G * (ROLL * cos(a) + sin(a)) + 0.5 * AIR * (CDA + cda) * v * v
    return f * WHEEL / (GEAR * GEAR_EFF)


def point(m, duty):
    kmh, grade, kg, cda = DUTIES[duty]
    if kmh is None:
        lo, hi = 150.0, 18000.0 / RPM_PER_KMH
        for _ in range(60):
            kmh = 0.5 * (lo + hi)
            rpm = kmh * RPM_PER_KMH
            most = m.by_rpm(m.d["max_torque_Nm"], rpm)
            lo, hi = (kmh, hi) if most - m.eaten(rpm, most) > road(kmh, grade, kg, cda) else (lo, kmh)
    rpm = kmh * RPM_PER_KMH
    shaft = road(kmh, grade, kg, cda)
    gap = shaft
    for _ in range(20):
        gap = shaft + m.eaten(rpm, gap)
    return dict(name=duty, kmh=round(kmh, 1), rpm=round(rpm), shaft_torque_Nm=round(shaft, 2), torque_Nm=round(gap, 2),
                current_rms_A=round(m.at(m.d["I_rms"], rpm, gap), 1), current_angle_deg=round(m.at(m.d["gamma_deg"], rpm, gap), 2))


def main(names):
    m = Map(F.GEN / "run_map.json")
    out = F.GEN / "run_field.json"
    kept = {r["name"]: r for r in (json.loads(out.read_text(encoding="utf-8"))["files"] if out.exists() else [])}
    motor = pic = None
    for n in names:
        r = point(m, n)
        print(r, flush=True)
        t = time.time()
        if motor is None:
            motor = F.Motor()
            pic = X.Pictures(motor)
        F.solve_point(motor, r["current_rms_A"], r["current_angle_deg"], packs=False)
        d = F.load_point(r["current_rms_A"], r["current_angle_deg"])
        r["torque_solved_Nm"] = round(float(np.mean(d["T"])), 2)
        tmp = F.WORK / "rasters"
        tmp.mkdir(parents=True, exist_ok=True)
        f = X.write_rasters(pic, n, d["u"], tmp)
        to = F.GEN / f"run_field_{n}.bin"
        part = to.with_suffix(".tmp")
        part.write_bytes(f.read_bytes())
        part.replace(to)
        f.unlink()
        r["file"] = to.name
        kept[n] = r
        text = json.dumps(dict(what="the field at the duties of RUNNING.md, one slice without skew", geometry=F.geometry_key(), files=[kept[k] for k in DUTIES if k in kept]), indent=1)
        t2 = out.with_suffix(".tmp")
        t2.write_text(text + "\n", encoding="utf-8", newline="\n")
        t2.replace(out)
        print(f"  {n}: slice torque {r['torque_solved_Nm']} Nm, {time.time() - t:.0f} s", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:] or list(DUTIES))
