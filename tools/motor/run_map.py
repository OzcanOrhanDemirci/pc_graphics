"""Scene "motor": the motor at work, first half: for every speed and torque the current, its angle and every loss by its place.

    python tools/motor/run_map.py                assets/motor/gen/run_map.json, from the solved states (field.py)
    python tools/motor/run_map.py --check        the checks of this file, into docs/motor/dogrulama_isi.json

$MOTOR_WORK (or --work <folder>) is the folder field.py's states stand in; what is drawn from them once is kept there in
<geometry>_heat_*.npz. thermal.py takes these losses on to the temperatures. RUNNING.md is the agreement both files keep.

WHERE EACH LOSS COMES FROM
  fe_teeth, fe_yoke, fe_rotor   em_loss.py's three terms, element by element, split at the slot's bottom; now averaged over
        the four skewed packs, each at its own current angle. The factor for punching and shrinking is em_loss.BUILD.
  cu_slot_1 .. 6   direct current part, and the eddy currents each bar carries because the field in the slot changes. The
        field is the solved one: its vector potential over a bar, step by step round a full electrical turn, is split into
        its harmonics; what a harmonic drives in a solid bar is sigma/2 w^2 |A - mean A|^2 integrated over the bar, times
        the exact one-dimensional reduction for a bar no longer thin against the skin depth. So the slot's own leakage
        (Dowell 1966), the flux that enters by the slot opening and the rotor's passing poles are all in it.
  cu_end_de, cu_end_nde, cu_leads   direct current part and the skin effect of a bar alone: outside the iron no wall
        gathers the field, and the neighbours' field is some fifteen times smaller than at the top of a slot.
  magnets   the solved field's harmonics in the rotor's frame, across each magnet's width; the eddy currents of a plate
        13 x 17.4 mm in closed form (double sine series), first resistance limited, then with their own field acting
        back, which is what the table holds. A magnet touches no other: 128 of them.
  bearing_de, bearing_nde   SKF's friction model (grease, deep groove) with the wave spring's preload and the rotor's weight.
  seal   a rubber lip on 35 mm: ISO/TR 14179-1's torque for fluoro-rubber lips.
  gap_air, end_air   the drag NASA measured on a cylinder in a housing of this very gap ratio and Reynolds number (TM X-52851,
        1970); a disc in a casing, Daily and Nece 1960.
  resolver   what excites it.
  pwm_teeth .. pwm_copper   what the ripple of the inverter's switching adds in each place, computed: the solved field's answer to
        the pulses of a two-level inverter on 800 V (em_ripple.py). Its switching frequency is assumed.
  LEFT OUT: eddy currents the end windings' field drives in the housing and shields, contact resistances of the terminals.

The current at a point is the one of least total loss that gives the torque inside 500 A and 800 V, as a well tuned drive
would choose it from its own table. Torque here is the torque at the air gap, as in field_tables.json; at the shaft it is
less by (fe_rotor + magnets + bearings + seal + air) / w.
"""
import json
import os
import sys
import time
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMBA_NUM_THREADS"):
    os.environ.setdefault(_v, "2")

import numpy as np

import dims as D
import em_loss as EL
import em_ripple as RP
import em_tables as T
import field as F
import lamination as L
from em_export import dump

if "--work" in sys.argv:
    os.environ["MOTOR_WORK"] = sys.argv[sys.argv.index("--work") + 1]
WORK = Path(os.environ.get("MOTOR_WORK", F.ROOT / "cache" / "motor"))
F.WORK = WORK / "states"
CHECKS = F.ROOT / "docs" / "motor" / "dogrulama_isi.json"

MU0 = 4e-7 * pi
P2 = F.P2
RPM = np.arange(0, D.MAX_RPM + 1, 500)
TORQUE = np.array(sorted({s * t for t in [0, 2.5, 5, 7.5, *range(10, 351, 10)] for s in (-1, 1)}))
SLOT_LAYERS = [f"cu_slot_{k}" for k in range(1, D.LAYERS + 1)]
CU = SLOT_LAYERS + ["cu_end_de", "cu_end_nde", "cu_leads"]
FE = ["fe_teeth", "fe_yoke", "fe_rotor"]
PWM = ["pwm_teeth", "pwm_yoke", "pwm_rotor", "pwm_magnets", "pwm_copper"]     # what the inverter's ripple adds to each (em_ripple.py)
MECH = ["bearing_de", "bearing_nde", "seal", "gap_air", "end_air", "resolver"]

# ------------------------------------------------------------------------------------------------------- what is assumed
RHO_MAGNET = 1.5e-6                      # ohm m, sintered NdFeB across the alignment: 1.4 to 1.6 in the makers' data sheets
BAR_AREA = D.WIRE_W * D.WIRE_H - (4 - pi) * D.WIRE_R ** 2                     # mm2
ALPHA_CU = 0.00393                       # per K at 20 C


def rho_cu(t=D.COPPER_C):
    return 1.724e-8 * (1 + ALPHA_CU * (t - 20))


# ---------------------------------------------------------------------------------------------------- the bar's functions
def G(x):
    """Bar in an alternating field along its broad side: loss per area = H0^2 / (sigma delta) G(h / delta)."""
    x = np.asarray(x, float)
    y = np.maximum(x, 1e-6)
    return np.where(x < 0.05, y ** 3 / 6, (np.sinh(y) - np.sin(y)) / (np.cosh(y) + np.cos(y)))


def reduction(x):
    """What the eddy currents' own field leaves of the thin bar's loss: 1 for a thin bar, 6 G(x) / x^3."""
    x = np.maximum(np.asarray(x, float), 1e-3)
    return np.where(x < 0.05, 1.0, 6 * G(x) / x ** 3)


def skin(x):
    """AC over DC resistance of a bar in a slot whose only field is its own."""
    x = np.maximum(np.asarray(x, float), 1e-3)
    return np.where(x < 0.05, 1.0, x / 2 * (np.sinh(x) + np.sin(x)) / (np.cosh(x) - np.cos(x)))


def delta(f, rho, mur=1.0):
    return np.sqrt(rho / (pi * np.maximum(f, 1e-9) * MU0 * mur)) * 1e3         # mm


# ------------------------------------------------------------------------------------------------- from the solved states
class Read:
    """Draws from one solved state what the losses need: iron by place, the bars' field spectra, the magnets' spectra."""

    ORDERS = 45                                                               # harmonics kept of the bars' field

    def __init__(self):
        self.motor = F.Motor(1.0)
        M = self.M = self.motor.M
        self.fe = EL.Iron(self.motor, EL.fit())
        c = np.hypot(*(M.xq[self.fe.st].mean(1)).T) * 1e3
        self.tooth = c < D.SLOT_BOTTOM_R
        self.r_st, self.r_ro = c, np.hypot(*(M.xq[self.fe.ro].mean(1)).T) * 1e3
        self.bars = [[np.nonzero(~M.isr & (M.reg == 100 * (k + 1) + l))[0] for l in range(1, D.LAYERS + 1)] for k in range(6)]
        a = np.radians(7.5 * np.arange(6))
        self.place = []                                                       # radial and tangential place in the bar, m
        for k in range(6):
            row = []
            for l in range(D.LAYERS):
                x = M.xq[self.bars[k][l]].reshape(-1, 2)
                w = M.w[self.bars[k][l]].ravel()
                r = x @ [cos(a[k]), sin(a[k])] - D.layer_radius(l + 1) * 1e-3
                t = x @ [-sin(a[k]), cos(a[k])]
                row.append((w, r, t))
            self.place.append(row)
        # the two magnets of the pole: the direction of magnetisation, the width's coordinate from one edge
        self.mag = []
        s = radians(L.ROTOR["tilt"])
        for reg, ax in ((2, (cos(s), -sin(s))), (7, (cos(s), sin(s)))):
            e = np.nonzero(M.isr & (M.reg == reg))[0]
            x, w = M.xq[e].reshape(-1, 2), M.w[e].ravel()
            ax = np.array(ax)
            wd = np.array([-ax[1], ax[0]])
            u, v = x @ wd, x @ ax
            self.mag.append((e, w, ax, wd, u - (w @ u) / w.sum() + L.ROTOR["mag_w"] * 5e-4, v - (w @ v) / w.sum() + L.ROTOR["mag_t"] * 5e-4))

    def iron(self, us):
        """W at 1 Hz electrical: [teeth, yoke, rotor][hysteresis, classical, excess], and each element's share."""
        fe, M = self.fe, self.M
        keep = []
        old = fe._loss
        fe._loss = lambda B, turns, mass: (keep.append(self._density(B, turns)), [0.0, 0.0, 0.0])[1]
        try:
            fe.terms(us)
        finally:
            fe._loss = old
        rotor, stator = keep
        mr, ms = fe.mass(fe.ro), fe.mass(fe.st)
        t = self.tooth
        return np.array([(stator[:, t] * ms[t]).sum(1), (stator[:, ~t] * ms[~t]).sum(1), (rotor * mr).sum(1)]), stator * ms, rotor * mr

    def _density(self, B, turns):
        """em_loss.Iron._loss, before it is summed: W/kg of each element at 1 Hz."""
        n, k = len(B), self.fe.k
        dB = (np.roll(B, -1, 0) - np.roll(B, 1, 0)) * n / 2 * turns
        d2 = (dB ** 2).sum(2)
        ac = B - B.mean(0) if turns != 1 else B
        amp = np.sqrt((ac ** 2).sum(2)).max(0)
        return np.array([k["kh"] * turns * amp ** (k["a"] + k["a1"] * amp), k["kc"] / (2 * pi ** 2) * d2.mean(0),
                         k["ke"] / 8.763 * (d2 ** 0.75).mean(0)])

    def slots(self, us):
        """For every layer and harmonic of the electrical turn: |dA/dr|^2, |dA/dt|^2 over the bar and the integral of what
        neither explains, mean of the six slots (peak values)."""
        M = self.M
        n = len(us)
        A = np.array([M.full(np.asarray(u, float)) for u in us])
        out = np.zeros((D.LAYERS, self.ORDERS, 3))
        for l in range(D.LAYERS):
            a = np.array([np.einsum("qi,sei->seq", M.N, A[:, M.T[self.bars[k][l]]]).reshape(n, -1) for k in range(6)])
            for s in range(6):
                full = np.concatenate([(-1) ** ((s - 2 * j) // 6) * a[(s - 2 * j) % 6] for j in range(6)])
                w, r, t = self.place[s][l]
                c = np.fft.rfft(full, axis=0)[1:self.ORDERS + 1] / len(full) * 2
                c = c - (c @ w)[:, None] / w.sum()
                g1, g2 = c @ (w * r) / (w @ r ** 2), c @ (w * t) / (w @ t ** 2)
                rest = c - np.outer(g1, r) - np.outer(g2, t)
                out[l] += np.stack([np.abs(g1) ** 2, np.abs(g2) ** 2, np.abs(rest) ** 2 @ w], 1) / 6
        return out

    MODES = 24

    def magnets(self, us):
        """Sine modes of the field through each magnet, across its width and across its thickness, for every harmonic of
        the 15 degree period in the rotor's frame: |b|^2 [two directions][harmonic][mode], mean of the pole's two; and the
        lowest flux density along the magnetisation anywhere in them at any step."""
        M = self.M
        out, low = np.zeros((2, len(us) // 2, self.MODES)), 9.0
        m = np.arange(1, self.MODES + 1)
        for e, w, ax, wd, u, v in self.mag:
            A = np.array([M.full(np.asarray(x, float))[M.T[e]] for x in us])
            bx, by = np.einsum("eqi,sei->seq", M.gy[e], A).reshape(len(us), -1), -np.einsum("eqi,sei->seq", M.gx[e], A).reshape(len(us), -1)
            for d, (b, x, size) in enumerate(((bx * ax[0] + by * ax[1], u, L.ROTOR["mag_w"] * 1e-3), (bx * wd[0] + by * wd[1], v, L.ROTOR["mag_t"] * 1e-3))):
                c = np.fft.rfft(b, axis=0)[1:len(us) // 2 + 1] / len(us) * 2
                S = np.sin(np.outer(x, m) * pi / size) * w[:, None] * 2 / w.sum()
                out[d] += np.abs(c @ S) ** 2 / 2
                if d == 0:
                    low = min(low, float(np.quantile(b, 0.002)))
        return out, low


def drawn(log=print):
    """Everything the states hold for us, once: arrays over (I, gamma) of the solved grid."""
    f = WORK / f"{F.geometry_key()}_heat_states.npz"
    if f.exists():
        return dict(np.load(f))
    r = Read()
    Is, gs = [0] + list(F.CURRENTS), list(F.GAMMAS)
    o = dict(iron=np.zeros((len(Is), len(gs), 3, 3)), slots=np.zeros((len(Is), len(gs), D.LAYERS, r.ORDERS, 3)),
             magnets=np.zeros((len(Is), len(gs), 2, F.STEPS // 2, r.MODES)), low=np.zeros((len(Is), len(gs))))
    for a, I in enumerate(Is):
        for b, g in enumerate(gs):
            if a == 0 and b:
                for k in o:
                    o[k][0, b] = o[k][0, 0]
                continue
            us = F.load_point(I, g if a else 0)["u"]
            o["iron"][a, b], st, ro = r.iron(us)
            o["slots"][a, b] = r.slots(us)
            o["magnets"][a, b], o["low"][a, b] = r.magnets(us)
        log("states read", I, "A")
    # where in the teeth, the yoke and the rotor the iron loses it: shares over the radius, no load and 200 A at 40 degrees,
    # at 600 Hz (a middle speed): the thermal network spreads the three losses by them
    f0 = 600.0
    for name, (I, g) in dict(none=(0, 0), some=(200, 40)).items():
        _, st, ro = r.iron(F.load_point(I, g)["u"])
        w = np.array([f0, f0 ** 2, f0 ** 1.5])
        o[f"r_stator_{name}"] = np.histogram(r.r_st, np.linspace(74, 110, 73), weights=w @ st)[0]
        o[f"r_rotor_{name}"] = np.histogram(r.r_ro, np.linspace(24, 73.2, 83), weights=w @ ro)[0]
    WORK.mkdir(parents=True, exist_ok=True)
    np.savez(f, **o)
    return o


# ------------------------------------------------------------------------------------------------- losses over the current
def bar_eddy(spec, hz, t_cu=D.COPPER_C):
    """Eddy loss of a layer, W for the whole stack and all 48 slots, from its field's spectrum [.., harmonic, 3]."""
    rho, n = rho_cu(t_cu), np.arange(1, spec.shape[-2] + 1)
    w = 2 * pi * hz * n
    d = delta(hz * n, rho)
    h, b = D.WIRE_H, D.WIRE_W
    corner = 4 * (1 - pi / 4) * D.WIRE_R ** 2                                  # what the round corners take off, mm2
    off = 0.2234 * D.WIRE_R                                                   # its centre from the bar's faces
    I1 = (b * h ** 3 / 12 - corner * (h / 2 - off) ** 2) * 1e-12
    I2 = (h * b ** 3 / 12 - corner * (b / 2 - off) ** 2) * 1e-12
    p = w ** 2 / (2 * rho) * (spec[..., 0] * I1 * reduction(h / d) + spec[..., 1] * I2 * reduction(b / d) + spec[..., 2])
    return p.sum(-1) * D.STACK_L * 1e-3 * D.SLOTS


def magnet_eddy(spec, hz, reaction=True, length=None, rho=RHO_MAGNET):
    """All 128 magnets, W, from |b|^2 [.., two directions, harmonic, mode] at an electrical frequency."""
    lz = (D.PACK_L / D.MAGNETS_PER_POCKET_PACK - 0.1 if length is None else length) * 1e-3
    n = 128 * (D.PACK_L / D.MAGNETS_PER_POCKET_PACK - 0.1) * 1e-3 / lz
    tot = 0.0
    m = np.arange(1, spec.shape[-1] + 1)
    w = 2 * pi * hz * 6 * np.arange(1, spec.shape[-2] + 1)[:, None]
    for d, (size, thick) in enumerate(((L.ROTOR["mag_w"], L.ROTOR["mag_t"]), (L.ROTOR["mag_t"], L.ROTOR["mag_w"]))):
        a, t = size * 1e-3, thick * 1e-3
        k = m * pi / a
        # the eddy currents' own field: they are a sheet of ampere-turns t thick between iron faces, the most it can be
        q = np.sqrt(k ** 2 + (1j * w * MU0 * F.MAGNET_MUR / rho if reaction else 0))
        # stream function psi = c (1 - cosh(q y) / cosh(q l / 2)) sin(k x), c = -j w b / (rho q^2)
        c2 = (w / rho) ** 2 / np.abs(q) ** 4
        y, wy = np.polynomial.legendre.leggauss(24)
        y, wy = y * lz / 2, wy * lz / 2
        e = np.exp(np.clip(-(lz / 2 - np.abs(y))[:, None, None] * q.real[None], -700, 0)) * np.exp(-1j * (lz / 2 - np.abs(y))[:, None, None] * q.imag[None])
        ch = e * (1 + np.exp(-2 * np.abs(y)[:, None, None] * q[None])) / (1 + np.exp(-lz * q))[None]
        sh = e * (1 - np.exp(-2 * np.abs(y)[:, None, None] * q[None])) / (1 + np.exp(-lz * q))[None]
        J = k ** 2 * np.einsum("y,yhm->hm", wy, np.abs(1 - ch) ** 2) + np.abs(q) ** 2 * np.einsum("y,yhm->hm", wy, np.abs(sh) ** 2)
        tot = tot + (spec[..., d, :, :] * (0.5 * rho * t * c2 * J * a / 2)).sum((-1, -2))
    return tot * n


class Plane:
    """A quantity over the current plane from its values on the solved grid: spline in (I, gamma), mirrored at gamma = 90
    (generating), and the mean of the four skewed packs, each at its own current angle."""

    def __init__(self, m, v, odd=False):
        from scipy.interpolate import RectBivariateSpline
        g = np.asarray(m.gs, float)
        k = g < 90 - 1e-9
        gg = np.r_[g, 180 - g[k][::-1]]
        vv = np.concatenate([v, (-1 if odd else 1) * v[:, k][:, ::-1]], 1)
        self.f = RectBivariateSpline(m.Is, gg, vv, kx=3, ky=3)

    def one(self, I, g):
        return self.f(I, np.clip(g, -10, 190), grid=False)

    def __call__(self, I, g):
        return sum(self.one(I, g - P2 * a) for a in D.SKEW) / len(D.SKEW)


class Drive:
    """Torque and linkages of the skewed motor over the whole current plane, motoring and generating."""

    def __init__(self):
        self.m = m = T.Maps()
        self.ld, self.lq, self.T = Plane(m, m.ld), Plane(m, m.lq, odd=True), Plane(m, m.T, odd=True)

    def linkages(self, I, g):
        d = q = t = 0.0
        for a in D.SKEW:
            e = P2 * a
            u, v = T.rotate(self.ld.one(I, g - e), self.lq.one(I, g - e), radians(e))
            d, q, t = d + u / 4, q + v / 4, t + self.T.one(I, g - e) / 4
        return d, q, t


# ------------------------------------------------------------------------------------------------------------ what turns
def bearing(rpm, d, B, radial_N, axial_N, nu, C0):
    """SKF's friction torque of a deep groove ball bearing, N mm (SKF, Rolling bearings catalogue, "Bearing friction, power
    loss and starting torque"): rolling, reduced by inlet heating and by starvation, and sliding; grease, no rubbing seal.
    nu: the grease's oil at the bearing's temperature, mm2/s. Constants of the 62 series."""
    n = max(rpm, 1e-6)
    dm = 0.5 * (d + B)
    R1, R2, S1, S2 = 3.9e-7, 1.7, 3.23e-3, 36.5
    a = radians(24.6 * (max(axial_N, 1e-3) / C0) ** 0.24)
    Grr = R1 * dm ** 1.96 * (radial_N + R2 / sin(a) * axial_N) ** 0.54
    ish = 1 / (1 + 1.84e-9 * (n * dm) ** 1.28 * nu ** 0.64)
    rs = np.exp(-6e-8 * nu * n * (d + B) * sqrt(3.1 / (2 * (B - d))))
    Mrr = ish * rs * Grr * (nu * n) ** 0.6
    Gsl = S1 * dm ** -0.145 * (radial_N ** 5 + S2 * dm ** 1.5 / sin(a) * axial_N ** 4) ** (1 / 3)
    bl = np.exp(-2.6e-8 * (n * nu) ** 1.4 * dm)
    return Mrr + Gsl * (bl * 0.12 + (1 - bl) * 0.04)


def air(t):
    """Density, viscosity, conductivity of air at 1 bar."""
    k = t + 273.15
    return 353.0 / k, 1.716e-5 * (k / 273.15) ** 1.5 * (273.15 + 110.4) / (k + 110.4), 0.0241 * (k / 273.15) ** 0.86


# a smooth cylinder in a housing with a gap of 0.0094 of its radius (ours: 0.0109), in air, measured: Reynolds number on the
# gap, drag coefficient x 1000. Gorland, Kempke, Lumannick, NASA TM X-52851, 1970, table I
WINDAGE = ([351, 703, 1070, 1419, 1775, 2120, 2494, 2843, 3193, 3583, 3943, 4313, 4661, 5012, 5365, 5712, 6113, 6469, 6938, 7374, 7788, 8224, 8623, 9203, 9742, 10271,
            10810, 11247, 12096, 13100, 14268, 15437, 17370, 18989, 20149, 21208],
           [9.209, 5.732, 4.950, 4.500, 3.952, 3.779, 3.277, 3.222, 3.111, 2.956, 2.877, 2.770, 2.724, 2.669, 2.603, 2.556, 2.522, 2.494, 2.447, 2.445, 2.412, 2.393, 2.383,
            2.394, 2.375, 2.373, 2.361, 2.337, 2.331, 2.321, 2.292, 2.278, 2.243, 2.207, 2.133, 2.052])


def gap_drag(rpm, t=90.0):
    """W lost to the air in the gap: the drag coefficient NASA measured at this gap and Reynolds number; below their first
    point the laminar flow between two walls, 2 / Re."""
    w = rpm * 2 * pi / 60
    if w == 0:
        return 0.0
    rho, mu, _ = air(t)
    r, g, l = D.ROTOR_OD / 2e3, D.AIR_GAP * 1e-3, D.STACK_L * 1e-3
    Re = rho * w * r * g / mu
    c = np.exp(np.interp(np.log(Re), np.log(WINDAGE[0]), np.log(np.array(WINDAGE[1]) * 1e-3))) if Re > 351 else max(9.209e-3 * (351 / Re) ** 0.7, 2 / Re)
    return float(pi * c * rho * w ** 3 * r ** 4 * l)


def end_drag(rpm, t=90.0):
    """W lost to the air by the two balancing discs' faces and rims, each in a casing, and by the nut and shaft: Daily and
    Nece, Trans. ASME J. Basic Eng. 82, 1960, 217, turbulent with separate layers: Cm = 0.0510 (s/r)^0.1 / Re^0.2 a face."""
    w = rpm * 2 * pi / 60
    if w == 0:
        return 0.0
    rho, mu, _ = air(t)
    r = D.END_PLATE_OD / 2e3
    Re = rho * w * r * r / mu
    s = 0.15                                                                  # the space beside the disc over its radius
    cm = min(2 * pi / Re / s, 9.0) if Re < 5e3 else 1.85 * s ** 0.1 / Re ** 0.5 if Re < 1.5e5 else 0.0510 * s ** 0.1 / Re ** 0.2
    face = cm / 2 * rho * w ** 3 * r ** 5                                    # Cm of one face: torque / (rho w^2 r^5 / 2)
    rim = 0.0325 * 2 * pi / 2 * rho * w ** 3 * r ** 4 * D.END_PLATE_T * 1e-3 / Re ** 0.2 * 2
    return 2 * (face + rim)


ROTOR_KG = 16.0
SEAL_NM_PER_MM = 3.737e-3                                                    # ISO/TR 14179-1:2001: a fluoro-rubber lip on a shaft of d mm drags with this times d
PRELOAD = 250.0                                                              # N, the wave spring (its card)
GREASE = 12.0                                                                 # mm2/s at the bearing's temperature
SWITCHING_HZ = 10000.0                                                       # assumed: inverters for 800 V switch at 10 to 20 kHz


def mechanical(rpm):
    w = rpm * 2 * pi / 60
    # the rotor's weight on the two seats, its centre of mass near z = 0
    a, b = 0.5 * (D.BEARING_DE["z0"] + D.BEARING_DE["z1"]), -0.5 * (D.BEARING_NDE["z0"] + D.BEARING_NDE["z1"])
    Fd, Fn = ROTOR_KG * 9.81 * b / (a + b), ROTOR_KG * 9.81 * a / (a + b)
    de = bearing(rpm, D.BEARING_DE["d"], D.BEARING_DE["D"], Fd, PRELOAD, GREASE, 15300) * 1e-3 * w
    nde = bearing(rpm, D.BEARING_NDE["d"], D.BEARING_NDE["D"], Fn, PRELOAD, GREASE, 11200) * 1e-3 * w
    seal = SEAL_NM_PER_MM * D.SEAL["d"] * w
    return dict(bearing_de=de, bearing_nde=nde, seal=seal, gap_air=gap_drag(rpm), end_air=end_drag(rpm), resolver=0.3)


# --------------------------------------------------------------------------------------------------------- copper outside
def copper_ends():
    """Length of copper outside the core per slot conductor at either end, mm, from the hairpins' own surfaces: the volume
    beyond the core's faces over the wire's section. Without the parts: the values they gave."""
    try:
        import pmesh
        vol, whole = {1: 0.0, -1: 0.0}, 0.0
        for f in sorted(F.GEN.glob("pin_*.json")) + sorted(F.GEN.glob("jumper_*.json")):
            d = json.loads(f.read_text(encoding="utf-8"))
            n = len(d["instances"]) if d.get("instances") else 1
            m = pmesh.load(f.stem, F.GEN)
            v, t = m["V"].astype(float), m["T"].astype(int)
            whole += n * float(d["length_mm"])
            for s in (1, -1):
                vol[s] += n * abs(_beyond(v * [1, 1, s], t, D.STACK_L / 2))
        a = vol[1] / (vol[1] + vol[-1])
        out = whole / (D.SLOTS * D.LAYERS) - D.STACK_L
        return out * a, out * (1 - a)
    except (OSError, ValueError, KeyError, AssertionError, ZeroDivisionError):
        return 47.0, 55.8


def _beyond(v, t, z0):
    """Volume of a closed surface above z = z0: the flux of (0, 0, z - z0) through the part of it that lies there."""
    p = v[t]
    n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])[:, 2] / 2                # area projected on the plane, signed
    h = p[:, :, 2] - z0
    up = (h > 0).sum(1)
    tot = float((n[up == 3] * h[up == 3].mean(1)).sum())
    for k in np.nonzero((up == 1) | (up == 2))[0]:
        a = h[k]
        one = int(np.argmax(a)) if up[k] == 1 else int(np.argmin(a))
        i, j = (one + 1) % 3, (one + 2) % 3
        s = (a[one] / (a[one] - a[i])) * (a[one] / (a[one] - a[j]))             # the corner's triangle as a share of the whole
        if up[k] == 1:
            tot += n[k] * s * a[one] / 3
        else:
            tot += n[k] * (a.mean() - s * a[one] / 3)
    return tot


# the copper between the winding and the cable, for one phase, millimetres and mm2: the lead's band, the link's bar and
# post, the length of cable that is shown. The star bar belongs to the winding's non-drive end.
def leads(I2, t=D.COPPER_C):
    r = rho_cu(t)
    mass = {}
    for k in ("lead_u", "lead_v", "lead_w", "phase_link", "star_bar"):
        try:
            d = json.loads((F.GEN / f"{k}.json").read_text(encoding="utf-8"))
            mass[k] = float(d.get("copper_g") or d["mass_g"])
        except (OSError, KeyError, ValueError):
            mass[k] = dict(lead_u=27.4, lead_v=9.0, lead_w=30.6, phase_link=97.9, star_bar=88.4)[k]
    # a band of 25 mm2 that carries the phase's current: resistance times I^2 = rho V / A^2 I^2; half of a lead's length are
    # its two fingers with half the current each (a quarter of the heat for the same copper, twice the copper)
    lead = r * (mass["lead_u"] + mass["lead_v"] + mass["lead_w"]) / 8.94 * 1e-6 / (25e-6) ** 2 * 0.75
    link = r * mass["phase_link"] / 8.96 * 1e-6 / (37e-6 * 79e-6) * 0.9
    cable = 3 * r * 0.14 / 50e-6
    star = r * mass["star_bar"] / 8.94 * 1e-6 / (25e-6) ** 2 * 0.4              # the currents meet along it: on average 0.4 I^2
    return dict(cu_leads=(lead + link + cable) * I2, star=star * I2)


def direct(t=D.COPPER_C):
    """W per A^2 (phase, rms) of every copper loss with direct current."""
    de, nde = copper_ends()
    one = rho_cu(t) / (BAR_AREA * 1e-6) / D.PARALLEL ** 2
    o = {k: one * D.SLOTS * D.STACK_L * 1e-3 for k in SLOT_LAYERS}
    x = leads(1.0, t)
    o.update(cu_end_de=one * D.SLOTS * D.LAYERS * de * 1e-3, cu_end_nde=one * D.SLOTS * D.LAYERS * nde * 1e-3 + x["star"], cu_leads=x["cu_leads"])
    return o


# --------------------------------------------------------------------------------------------------------------- the table
def _spread(x, y, few, X, Y):
    """A plane known at some points of a grid, straight between them (x falls)."""
    row = np.array([np.interp(Y, y, r) for r in few])
    return np.array([np.interp(-X, -x, c) for c in row.T]).T


def tables(log=print):
    """Every loss over the current plane, then for each speed and torque the current of least loss."""
    o = drawn(log)
    dr = Drive()
    m = dr.m
    dc = direct()
    R = T.resistance()[0] + leads(1.0)["star"] / 3
    vmax = D.V_DC / sqrt(3)
    amax = D.I_MAX_RMS * sqrt(2)
    iron = [[Plane(m, o["iron"][:, :, p, t]) for t in range(3)] for p in range(3)]
    names = CU + FE + ["magnets"] + PWM
    nT, nR = len(TORQUE), len(RPM)
    out = {k: np.zeros((nT, nR)) for k in ["I_rms", "gamma_deg", "V_peak", "torque"] + names}
    tmax, tmin = np.zeros(nR), np.zeros(nR)
    # the current plane, id from 0 to the limit, iq both ways
    idg = -np.linspace(0, amax, 354)
    iqg = np.linspace(-amax, amax, 709)
    ID, IQ = np.meshgrid(idg, iqg, indexing="ij")
    I = np.hypot(ID, IQ) / sqrt(2)
    g = np.degrees(np.arctan2(-ID, IQ))                                        # 0 on +q, 90 on -d, 180 on -q
    inside = I <= D.I_MAX_RMS * (1 + 1e-6)
    Ic = np.minimum(I, D.I_MAX_RMS)
    ld, lq, Tq = dr.linkages(Ic, g)
    slot_dc = {k: dc[k] * Ic ** 2 for k in CU}
    fe_terms = np.array([[iron[p][t](Ic, g) for t in range(3)] for p in range(3)])
    # the ripple's answer changes slowly over the plane: read at every sixth point of it
    rp = RP.plane("ours", RP.SOLVED, log=log)
    cost, some = RP.Cost(rp["hz"], SWITCHING_HZ, EL.fit()["a"]), (slice(None, None, 6), slice(None, None, 6))
    answer = np.stack([np.stack([Plane(m, rp["answer"][:, :, f, k])(Ic[some], g[some]) for k in range(rp["answer"].shape[-1])], -1) for f in range(len(rp["hz"]))], -2)
    layers = np.zeros(D.LAYERS)
    for j, rpm in enumerate(RPM):
        w, hz = rpm * 2 * pi / 60, rpm * P2 / 60
        L_ = {}
        if hz > 0:
            ed = np.stack([bar_eddy(o["slots"][:, :, l], hz) for l in range(D.LAYERS)])
            mg = magnet_eddy(o["magnets"], hz)
        x = D.WIRE_H / delta(hz, rho_cu())
        for l, k in enumerate(SLOT_LAYERS):
            L_[k] = slot_dc[k] + (np.maximum(Plane(m, ed[l])(Ic, g), 0) if hz else 0)
        for k in ("cu_end_de", "cu_end_nde", "cu_leads"):
            L_[k] = slot_dc[k] * (float(skin(x)) if k != "cu_leads" else 1.0)
        for p, k in enumerate(FE):
            L_[k] = EL.BUILD * np.maximum(fe_terms[p][0] * hz + fe_terms[p][1] * hz ** 2 + fe_terms[p][2] * hz ** 1.5, 0)
        L_["magnets"] = np.maximum(Plane(m, mg)(Ic, g), 0) if hz else 0 * Ic
        v = np.hypot(R * ID - w * P2 * lq, R * IQ + w * P2 * ld)
        few = cost(answer, RP.ripple(D.V_DC, np.minimum(v[some], vmax) / sqrt(2)), np.minimum(v[some], vmax) / D.V_DC)
        for k, name in zip(PWM, RP.PLACES):
            L_[k] = _spread(idg[some[0]], iqg[some[1]], few[name], idg, iqg)
        layers += few["layers"].reshape(-1, D.LAYERS).sum(0)
        tot = sum(L_.values())
        ok = inside & (v <= vmax)
        up, dn = np.where(ok, Tq, -1e9), np.where(ok, Tq, 1e9)
        tmax[j], tmin[j] = up.max(), dn.min()
        fields = np.stack([L_[k] for k in names])
        for i, t in enumerate(TORQUE):
            t = float(np.clip(t, tmin[j] * 0.9995, tmax[j] * 0.9995))
            # along iq at each id the torque rises: where it passes t, looked for from the side of no current (beyond the
            # limit's circle the plane repeats the circle's own torque, which would be met first from the far side)
            a = np.argmax(Tq >= t, 1) if t >= 0 else len(iqg) - np.argmax(Tq[:, ::-1] <= t, 1)
            a = np.clip(a, 1, len(iqg) - 1)
            k = np.arange(len(idg))
            s = np.clip((t - Tq[k, a - 1]) / (Tq[k, a] - Tq[k, a - 1]), 0, 1)
            mix = lambda y: y[..., k, a - 1] * (1 - s) + y[..., k, a] * s
            iq = mix(np.broadcast_to(iqg, Tq.shape))
            good = (np.hypot(idg, iq) <= amax * (1 + 1e-4)) & (mix(v) <= vmax * (1 + 1e-4)) & (np.abs(mix(Tq) - t) < 0.5)
            c = np.where(good, mix(tot), np.inf)
            q = int(np.argmin(c))
            if not np.isfinite(c[q]):
                e = np.abs(np.where(ok, Tq, 1e9) - t)
                a0, b0 = np.unravel_index(np.argmin(e), e.shape)
                i_d, i_q, f = idg[a0], iqg[b0], fields[:, a0, b0]
            else:
                # the vertex of the parabola through the least and its neighbours, where all three are allowed
                z = float(q)
                if 0 < q < len(idg) - 1 and np.isfinite(c[q - 1:q + 2]).all():
                    den = c[q - 1] - 2 * c[q] + c[q + 1]
                    z += float(np.clip(0.5 * (c[q - 1] - c[q + 1]) / den, -0.5, 0.5)) if den > 0 else 0.0
                else:
                    # the least stands at a limit: go on to where it is reached, between this point and the forbidden one
                    vq, aq = mix(v), np.hypot(idg, iq)
                    for n in (q - 1, q + 1):
                        if 0 <= n < len(idg) and not np.isfinite(c[n]) and mix(tot)[n] < c[q]:
                            f_ = [(m_ - y[q]) / (y[n] - y[q]) for y, m_ in ((vq, vmax), (aq, amax)) if y[n] > m_ >= y[q]]
                            z = q + (n - q) * float(np.clip(min(f_), 0, 1)) if f_ else z
                at = lambda y: np.interp(z, k, y)
                i_d, i_q = at(idg), at(iq)
                f = np.array([at(y) for y in mix(fields)])
            # without current the angle has no meaning: 90 lies between motoring's and generating's
            out["I_rms"][i, j], out["gamma_deg"][i, j] = np.hypot(i_d, i_q) / sqrt(2), np.degrees(np.arctan2(-i_d, i_q)) if t or i_d else 90.0
            out["torque"][i, j] = t
            for kk, val in zip(names, f):
                out[kk][i, j] = val
        log(f"{rpm:6d} rpm: torque {tmin[j]:7.1f} .. {tmax[j]:6.1f} Nm")
    return dict(tab=out, tmax=tmax, tmin=tmin, dc=dc, names=names, R=R, low=o["low"], Is=m.Is, gs=m.gs, layers=layers / layers.sum())


KIND = dict(
    I_rms="computed", gamma_deg="computed", copper="computed", iron="computed from published loss data, build factor assumed",
    magnets="computed, resistivity assumed", bearings="published friction model (SKF), loads computed, grease assumed",
    seal="published formula (ISO/TR 14179-1)", air="published measurement (NASA TM X-52851) and formula (Daily and Nece 1960)", resolver="assumed",
    pwm="computed: the field's answer to the ripple of a two-level inverter (em_ripple.py); switching frequency assumed")


def write(log=print):
    t0 = time.time()
    r = tables(log)
    tab = r["tab"]
    mech = [mechanical(float(n)) for n in RPM]
    dump(F.GEN / "run_map.json", dict(
        what="the motor at work: for every speed and torque the current and each loss by its place (RUNNING.md)",
        rpm=RPM, torque_Nm=TORQUE, torque_is="at the air gap; at the shaft less by (fe_rotor + magnets + the losses of loss_rpm_W except resolver) / w; what the ripple costs (pwm_*) comes from the electric side",
        max_torque_Nm=r["tmax"], min_torque_Nm=r["tmin"],
        I_rms=tab["I_rms"], gamma_deg=tab["gamma_deg"], loss_W={k: tab[k] for k in r["names"]},
        loss_rpm_W={k: [m[k] for m in mech] for k in MECH},
        reference=dict(
            copper_C=D.COPPER_C, magnet_C=D.MAGNET_C, alpha_per_K=ALPHA_CU, alpha_at_C=20.0,
            dc_W_per_A2=r["dc"],
            copper_rule="r = (1 + alpha (T - 20)) / (1 + alpha (copper_C - 20)); dc = dc_W_per_A2 * I_rms^2; loss(T) = dc * r + (loss - dc) / r",
            phase_resistance_ohm=r["R"], air_C=90.0, grease_mm2_s=GREASE, iron="independent of temperature here"),
        limits=dict(V_dc=D.V_DC, I_rms=D.I_MAX_RMS), switching_Hz=SWITCHING_HZ, pwm_copper_by_layer=r["layers"],
        left_out=dict(en="eddy currents of the end windings' field in housing and shields, contact resistances of the terminals",
                      tr="sargı başlarının alanının gövde ve kapaklarda sürdüğü girdap akımları, bağlantıların temas dirençleri"),
        kind=KIND, build_factor=EL.BUILD, geometry=F.geometry_key()))
    log("run_map.json", round(time.time() - t0, 1), "s")
    return r


# --------------------------------------------------------------------------------------------------------------- the duties
DUTIES = dict(sehir=(3617, 9), otoyol=(9405, 24), yokus=(5787, 153), sonhiz=(18000, 69), tamyuk=(6300, 348))


def table_at(d, rpm, torque):
    """The file read back: every number at a speed and torque (bilinear), as the scene does it."""
    x, y = np.asarray(d["rpm"], float), np.asarray(d["torque_Nm"], float)
    j = int(np.clip(np.searchsorted(x, rpm) - 1, 0, len(x) - 2))
    i = int(np.clip(np.searchsorted(y, torque) - 1, 0, len(y) - 2))
    a, b = np.clip((rpm - x[j]) / (x[j + 1] - x[j]), 0, 1), np.clip((torque - y[i]) / (y[i + 1] - y[i]), 0, 1)

    def at(t):
        t = np.asarray(t, float)
        return float((t[i, j] * (1 - a) + t[i, j + 1] * a) * (1 - b) + (t[i + 1, j] * (1 - a) + t[i + 1, j + 1] * a) * b)
    o = dict(I_rms=at(d["I_rms"]), gamma=at(d["gamma_deg"]), loss={k: at(v) for k, v in d["loss_W"].items()})
    o["loss"].update({k: float(np.interp(rpm, x, v)) for k, v in d["loss_rpm_W"].items()})
    return o


def show(log=print):
    d = json.loads((F.GEN / "run_map.json").read_text(encoding="utf-8"))
    for n, (rpm, t) in DUTIES.items():
        o = table_at(d, rpm, t)
        w = rpm * 2 * pi / 60
        s = sum(o["loss"].values())
        dragged = sum(o["loss"][k] for k in ("fe_rotor", "magnets", "bearing_de", "bearing_nde", "seal", "gap_air", "end_air"))
        out = t * w - dragged
        log(f"{n:8s} {rpm:6d} rpm {t:5.0f} Nm  I {o['I_rms']:5.1f} A at {o['gamma']:4.1f} deg  loss {s:7.0f} W  shaft {out / 1e3:6.1f} kW  eff {100 * out / (out + s):5.1f} %")
        log("         ", "  ".join(f"{k} {v:.0f}" for k, v in o["loss"].items()))


# --------------------------------------------------------------------------------------------------------------- the checks
class SlotFE:
    """The slot's eddy currents solved: the mesh of field.py's slot, copper bars that carry a given total current, harmonic
    by harmonic; what the static solution lacks is the field of the eddy currents themselves, and the iron's walls, being
    easy for the flux, let no more of it along them."""

    def __init__(self):
        import scipy.sparse as sp
        self.r = r = Read()
        M = r.M
        c = M.xq.mean(1)
        th = np.degrees(np.arctan2(c[:, 1], c[:, 0]))
        E = [np.nonzero(~M.isr & ((M.reg == 12) | ((M.reg > 100 * (s + 1)) & (M.reg < 100 * (s + 1) + 7))) & (np.abs(th - 7.5 * s) < 3.75))[0] for s in range(6)]
        n0, inv = np.unique(M.T[E[0]], return_inverse=True)
        inv = inv.reshape(-1, 6)
        at = np.zeros((len(n0), 2), int)
        for j in range(6):
            at[inv[:, j]] = np.c_[np.arange(len(inv)), np.full(len(inv), j)]
        self.nodes = [M.T[E[s]][at[:, 0], at[:, 1]] for s in range(6)]
        e, n = E[0], len(n0)
        ij = lambda t: (np.repeat(t, 6, 1).ravel(), np.tile(t, (1, 6)).ravel())
        k = np.einsum("eq,eqi,eqj->eij", M.w[e], M.gx[e], M.gx[e]) + np.einsum("eq,eqi,eqj->eij", M.w[e], M.gy[e], M.gy[e])
        self.K = sp.csc_matrix((k.ravel() / MU0, ij(inv)), shape=(n, n))
        self.P = []
        for l in range(D.LAYERS):
            q = M.reg[e] == 101 + l
            m = sp.csc_matrix((np.einsum("eq,qi,qj->eij", M.w[e][q], M.N, M.N).ravel(), ij(inv[q])), shape=(n, n))
            w = np.asarray(m.sum(1)).ravel()
            self.P.append(sp.csc_matrix(m - sp.csc_matrix(np.outer(w, w) / w.sum())))

    def loss(self, us, hz):
        import scipy.sparse as sp
        import scipy.sparse.linalg as spl
        A = np.array([self.r.M.full(np.asarray(u, float)) for u in us])
        a = np.array([A[:, self.nodes[k]] for k in range(6)])
        n = self.r.ORDERS
        C = np.array([np.fft.rfft(np.concatenate([(-1) ** ((s - 2 * j) // 6) * a[(s - 2 * j) % 6] for j in range(6)]), axis=0)[1:n + 1] / (6 * len(us)) * 2 for s in range(6)])
        s, out, whole = 1 / rho_cu(), np.zeros(D.LAYERS), sum(self.P)
        for i in range(n):
            w = 2 * pi * hz * (i + 1)
            X = C[:, i].T
            X = X + spl.splu(sp.csc_matrix(self.K + 1j * w * s * whole + 1e-9 / MU0 * sp.eye(len(X)))).solve(-1j * w * s * (whole @ X))
            for l in range(D.LAYERS):
                out[l] += 0.5 * w * w * s * np.einsum("is,is->s", X.conj(), self.P[l] @ X).real.mean()
        return out * D.STACK_L * 1e-3 * D.SLOTS


def check_slot():
    """The closed form of bar_eddy against the slot solved by finite elements (both with sharp corners, as the mesh has them)."""
    from verify import entry
    fe, keep, rows = SlotFE(), D.WIRE_R, []
    for I, g, rpm in ((100, 30, 9000), (200, 40, 6000), (500, 50, 6000), (300, 70, 10000), (200, 70, 18000)):
        us, hz = F.load_point(I, g)["u"], rpm * P2 / 60
        a = fe.loss(us, hz)
        D.WIRE_R = 1e-9
        b = bar_eddy(fe.r.slots(us), hz)
        D.WIRE_R = keep
        rows.append(dict(current_A=I, angle_deg=g, rpm=rpm, ours_W=b, elements_W=a, error_pct=100 * float(b.sum() / a.sum() - 1), layer1_error_pct=100 * float(b[0] / a[0] - 1)))
    r = rows[-1]
    worst = max(abs(x["layer1_error_pct"]) for x in rows)
    return [entry("slot_eddy", "Oluktaki çubuklarda girdap kaybı", "Eddy current loss in the slot's bars", float(np.sum(r["ours_W"])), float(np.sum(r["elements_W"])), "W", r["error_pct"], "computed another way",
                  "zaman-harmonik sonlu elemanlar, bizim ağımız", f"200 A, 18.000 d/dk; formülümüz, oluğun alanı girdap akımlarıyla birlikte çözülerek sınandı. Beş çalışma noktasında, en çok ısınan katmanda bile fark en fazla %{f'{worst:.1f}'.replace('.', ',')}",
                  f"200 A, 18,000 rpm: our closed form against the slot's field solved with its eddy currents. Over five operating points, even in the layer that suffers most, at most {worst:.1f} % apart", table=rows)]


# Cogent M270-35A, "Electrical steel, non oriented, fully processed", 2002, p. 24-26: typical loss, W/kg, from 0.1 T in steps of 0.1
M270 = {100: [.04, .16, .34, .55, .80, 1.08, 1.38, 1.73, 2.10, 2.51, 2.98, 3.51, 4.15, 4.97, 5.92], 200: [.09, .37, .79, 1.31, 1.91, 2.61, 3.39, 4.26, 5.23, 6.30, 7.51, 8.88, 10.5, 12.5, 14.9],
        400: [.21, .92, 1.99, 3.33, 4.94, 6.84, 9.00, 11.4, 14.2, 17.3, 20.9, 24.9, 29.5, 35.4, 41.8], 1000: [.99, 3.67, 7.63, 12.7, 18.9, 26.4, 35.4, 46.0, 58.4, 73.0, 90.1],
        2500: [4.10, 14.9, 30.7, 52.0, 79.1, 113, 156, 209, 274, 353]}
# ORNL/TM-2004/185 rev. 2007, fig. 15, "rotor": what the 2004 Prius motor's own rotor adds to the drag without current, W (+-15)
PRIUS_RPM = [500, 1000, 1500, 2000, 2500, 3000, 3500, 4000, 4500, 5000, 5500, 6000]
PRIUS_W = [20, 30, 65, 100, 130, 160, 210, 240, 300, 330, 410, 470]


def check_iron():
    """The iron's loss without current in the motor Oak Ridge measured, by the very steps used for ours: the maker's table of
    its sheet fitted, the field solved round a turn, the three terms, the same factor for the building."""
    from types import SimpleNamespace

    import em_prius as PR
    from verify import entry
    ps, kc = EL.PS, EL.KC
    EL.PS = {f: ([round(0.1 * (i + 1), 1) for i in range(len(v))], v) for f, v in M270.items()}
    EL.KC = pi ** 2 * 0.35e-3 ** 2 / (6 * 0.52e-6 * 7650)
    k = EL.fit()
    EL.PS, EL.KC = ps, kc
    f = np.array(PRIUS_RPM) * P2 / 60
    out = {}
    for name, magnet in (("measured voltage", 0.8597), ("magnets as catalogued", 1.0)):                  # em_prius.calibrate(): the voltage it measured
        m = PR.Prius(1.3, magnet=magnet)
        us, u = [], None
        for s in range(30):
            u = m.M.solve(s * 0.5, np.zeros(m.M.n), u0=u)
            us.append(u)
        keep, F.steel_stack = F.steel_stack, m.M.steels[0]
        fe = EL.Iron(SimpleNamespace(M=m.M), k)
        fe.mass = lambda e: m.M.w[e].sum(1) * m.M.L * m.M.cells * PR.STACKING * 7650
        t = fe.terms(us).sum(0)
        F.steel_stack = keep
        out[name] = EL.BUILD * (t[0] * f + t[1] * f ** 2 + t[2] * f ** 1.5)
    v = out["measured voltage"]
    mean = float(np.mean(100 * (v / PRIUS_W - 1)))
    return [entry("iron_prius", "Demir kaybı: ölçülmüş bir motorda", "Iron loss: in a measured motor", float(v[-1]), PRIUS_W[-1], "W", 100 * float(v[-1] / PRIUS_W[-1] - 1), "published measurement",
                  "ORNL/TM-2004/185 rev. 2007, Fig. 15, https://www.osti.gov/servlets/purl/921782",
                  f"2004 Toyota Prius motoru akımsız dönerken, 6000 d/dk; mıknatıs gücü ölçülen gerilimden alındı. On iki hızın ortalamasında ölçümden %{-mean:.0f} az. Mıknatıs katalogdaki gibi alınırsa {out['magnets as catalogued'][-1]:.0f} W çıkar: ölçüm ikisinin arasında",
                  f"The 2004 Toyota Prius motor turning without current, 6000 rpm; magnet strength from the measured voltage. Over twelve speeds {-mean:.0f} % low on average. With the magnets as catalogued it is {out['magnets as catalogued'][-1]:.0f} W: the measurement lies between the two",
                  curve=dict(rpm=PRIUS_RPM, measured_W=PRIUS_W, ours_W=v, ours_catalogue_magnets_W=out["magnets as catalogued"]), sheet_fit=k, build_factor=EL.BUILD)]


def check_magnets():
    """The closed form of magnet_eddy on one piece in a uniform field, against the same plate on a fine grid; and whether the
    magnets' eddy currents are limited by resistance alone."""
    import scipy.sparse as sp
    import scipy.sparse.linalg as spl
    from verify import entry
    a, l, t, f, B = L.ROTOR["mag_w"] * 1e-3, (D.PACK_L / D.MAGNETS_PER_POCKET_PACK - 0.1) * 1e-3, L.ROTOR["mag_t"] * 1e-3, 7200.0, 0.01
    m, w = np.arange(1, 25), 2 * pi * f
    spec = np.zeros((2, 1, 24))
    spec[0, 0] = np.where(m % 2 == 1, 4 * B / (m * pi), 0) ** 2
    v = float(magnet_eddy(spec, f / 6)) / 128
    n1, n2 = 131, 175
    h1, h2 = a / (n1 + 1), l / (n2 + 1)
    d = lambda n, h: sp.diags([np.ones(n - 1), -2 * np.ones(n), np.ones(n - 1)], [-1, 0, 1]) / h ** 2
    lap = sp.kron(sp.eye(n2), d(n1, h1)) + sp.kron(d(n2, h2), sp.eye(n1))
    psi = spl.spsolve((lap - 1j * w * MU0 * F.MAGNET_MUR / RHO_MAGNET * sp.eye(n1 * n2)).tocsc(), np.full(n1 * n2, 1j * w * B / RHO_MAGNET))
    ref = float(-0.5 * RHO_MAGNET * t * (psi.conj() * (lap @ psi)).real.sum() * h1 * h2)
    s = drawn()["magnets"][2, 8]                                               # 200 A at 70 degrees, 18,000 rpm
    free, held, long_ = (float(magnet_eddy(s, 1200.0, r, length=x)) for r, x in ((True, None), (False, None), (True, 139.0)))
    return [entry("magnet_eddy", "Mıknatısta girdap kaybı", "Eddy current loss in a magnet", v, ref, "W", 100 * (v / ref - 1), "computed another way", "aynı levha ince bir ızgarada",
                  f"13 × 17,4 mm'lik tek parça, 7200 Hz'de 10 mT; kapalı formülümüz ile ızgarada çözümü. 18.000 d/dk'da, saf sinüs akımla, akımların kendi alanı kaybı %{100 * (1 - free / held):.0f} azaltır; bütün mıknatıslar {free:.0f} W, eksen boyunca bölünmeseler {long_:.0f} W olurdu",
                  f"One piece of 13 × 17.4 mm, 10 mT at 7200 Hz: our closed form against a solution on a grid. At 18,000 rpm and with a pure sine the currents' own field takes {100 * (1 - free / held):.0f} % off; all magnets lose {free:.0f} W, undivided along the axis they would lose {long_:.0f} W")]


def check_seal():
    from verify import entry
    v = SEAL_NM_PER_MM * (90 + 55)
    return [entry("seal_friction", "Keçenin sürtünme torku", "The lip seal's friction torque", v, 0.58, "Nm", 100 * (v / 0.58 - 1), "published measurement",
                  "Knauder, Allmaier, Sander, Sams, Measurement of the Crankshaft Seals Friction Losses, 2019, https://engrxiv.org/preprint/view/873",
                  "Kullandığımız formül (ISO/TR 14179-1) bir otomobil motorunun iki krank keçesinde (90 ve 55 mm, floro-kauçuk); 2000 d/dk üstünde ölçülen tork hızdan bağımsız, 0,56-0,60 Nm",
                  "The formula we use (ISO/TR 14179-1) on the two crankshaft seals of a car engine (90 and 55 mm, fluoro-rubber); measured above 2000 rpm: 0.56 to 0.60 Nm, whatever the speed")]


def check_efficiency():
    """Our map's best point against the best region of the Leaf's measured map: machines of one class, not the same one."""
    from verify import entry
    d = json.loads((F.GEN / "run_map.json").read_text(encoding="utf-8"))
    n, t = np.array(d["rpm"], float), np.array(d["torque_Nm"])[:, None]
    w = n * 2 * pi / 60
    mech = {k: np.array(v) for k, v in d["loss_rpm_W"].items()}
    loss = sum(np.array(v) for v in d["loss_W"].values()) + sum(mech.values())
    out = t * w - np.array(d["loss_W"]["fe_rotor"]) - np.array(d["loss_W"]["magnets"]) - sum(v for k, v in mech.items() if k != "resolver")
    e = np.where((t > 0) & (t <= np.array(d["max_torque_Nm"]) * 1.001) & (out > 0), 100 * out / np.maximum(out + loss, 1e-9), np.nan)
    i, j = np.unravel_index(np.nanargmax(e), e.shape)
    v = float(e[i, j])
    return [entry("efficiency_leaf", "En iyi verim: aynı sınıftan ölçülmüş bir motorla", "Best efficiency: beside a measured motor of the class", v, 97.0, "%", 100 * (v / 97.0 - 1), "published measurement",
                  "ORNL, T. Burress, APE006, 2013, p. 11, https://www.energy.gov/sites/prod/files/2014/03/f13/ape006_burress_2013_o.pdf",
                  f"Bizimki {n[j]:.0f} d/dk ve {t[i, 0]:.0f} Nm'de; Leaf motorunda ölçülen en iyi bölge 5000-9000 d/dk arasında %97'nin biraz üstü. Aynı motor değil: bu yalnız doğru yerde olduğumuzu gösterir; evirici dalgasının payı ikisinde de var",
                  f"Ours at {n[j]:.0f} rpm and {t[i, 0]:.0f} Nm; the best region measured on the Leaf's motor is a little over 97 % between 5000 and 9000 rpm. Not the same machine: it only shows we stand in the right place; both hold the inverter's ripple")]


ORDER = ["leaf_80kW", "leaf_50kW", "leaf_warming", "leaf_ends", "leaf_bore", "leaf_flow", "efficiency_leaf", "iron_prius", "seal_friction", "slot_eddy", "magnet_eddy", "section", "rotor_sheet", "launch", "balance", "cylinder", "cooling"]


def store(entries, log=print):
    """Into docs/motor/dogrulama_isi.json, beside the rows that are there."""
    old = json.loads(CHECKS.read_text(encoding="utf-8")) if CHECKS.exists() else dict(checks=[])
    have = {c["id"]: c for c in old["checks"]}
    for c in entries:
        have[c["id"]] = c
        log("check", c["id"], f"{c['value']:.5g} against {c['reference']:.5g} {c['unit']} -> {c['error_pct']:.2f} %")
    rank = {k: i for i, k in enumerate(ORDER)}
    dump(CHECKS, dict(
        title=dict(tr="Çalışan motorun kayıpları ve ısısı ne kadar doğru?", en="How right are the running motor's losses and heat?"),
        what=dict(tr="Her satırda bizim sayımız, karşılaştırılan sayı ve aradaki fark", en="In each row our number, the number it is held against, and the difference"),
        kinds=dict(value="computed", reference="see reference_kind"), geometry=F.geometry_key(), assumptions=ASSUMED,
        checks=sorted(have.values(), key=lambda c: rank.get(c["id"], 99))))


ASSUMED = dict(
    tr=["Soğutma suyu: yarı yarıya su ve glikol, girişte 65 °C, dakikada 10 litre; salon havası 25 °C",
        "Keçenin öbür yanında dişli kutusunun yağı var, 80 °C; keçe kuru çalışsa yanardı",
        "Sargı reçineyle doyurulmuş; telle demir arasındaki ince boşlukta reçine ve hava karışık (0,12 W/mK)",
        "Sacların preste kesilmesi ve gömleğin sıkması demir kaybını 1,3 katına çıkarır",
        "Eviricinin akımdaki dalgası hesaplandı, frekansı 10 kHz sayıldı. 16 kHz olsa mıknatıslar römorklu yokuşta sınırına 1,4 kat geç varır, o yol yine orada biter",
        "Akım, istenen torku en az toplam kayıpla verecek açıda (800 V ve 500 A içinde)",
        "Her halka çevresi boyunca tek sıcaklıkta; suyun ısınması gömlek boyunca izlenir",
        "Literatürde aralığı olan her değer aralığın ortasından alındı, hiçbiri sonuca göre ayarlanmadı"],
    en=["Coolant: water and glycol half and half, 65 °C at the inlet, 10 litres a minute; the hall's air 25 °C",
        "Beyond the seal stands the gearbox's oil at 80 °C; a lip running dry would burn",
        "The winding is soaked in resin; in the thin play between wire and iron resin and air are mixed (0.12 W/mK)",
        "Punching the sheets and the sleeve's grip raise the iron's loss 1.3 times",
        "The ripple the inverter leaves in the current is computed, its frequency taken as 10 kHz. At 16 kHz the magnets would take 1.4 times as long to reach their limit on the hill with the trailer, and that road would still end there",
        "The current stands at the angle that gives the torque for the least total loss (within 800 V and 500 A)",
        "Each ring has one temperature round its circumference; the coolant's warming is followed along the sleeve",
        "Every value with a range in the literature is taken from the middle of it, none is fitted to an outcome"])


if __name__ == "__main__":
    if "--show" in sys.argv:
        show()
    elif "--check" in sys.argv:
        for c in (check_slot, check_iron, check_magnets, check_seal, check_efficiency):
            store(c())
    else:
        write()
        show()
