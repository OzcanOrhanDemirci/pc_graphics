"""Scene "motor": losses and the efficiency map, from the solved field states and published loss data.

    python tools/motor/em_loss.py                fits the sheet's losses, works through the stored grid, prints the map

  * Iron: Bertotti's three terms, P = kh f B^a + kc f^2 B^2 + ke (f B)^1.5 W/kg. kc is the classical eddy-current term
    from the sheet's thickness and resistivity; kh, a and ke are fitted to the maker's table (75 values, 50 to 2000 Hz,
    0.2 to 1.8 T). In the machine B is not a sine: every element's B(t) over a full turn of the field is put together
    from the 30 solved steps and the symmetry; the eddy terms use its time derivative, the hysteresis term its largest
    value. BUILD multiplies the result for punching and the shrink fit: an assumption.
  * Copper: the phase resistance at 120 C, and for the part in the slots Dowell's closed formula for the crowding of the
    current in six bars one above the other (P. L. Dowell, Proc. IEE 113(8), 1387-1394, 1966). The ends count as DC.
  * Left out, and said so: eddy currents in the magnets (they are cut into 17.5 mm pieces against them), bearings, seal
    and windage, the inverter's ripple. So this is the electromagnetic efficiency, better than a dynamometer would read.
"""
from math import cos, cosh, pi, sin, sinh, sqrt

import numpy as np

import dims as D
import em_tables as T
import field as F

# powercore traction 027-140Y420, product information August 2025, p. 4-5: f (Hz), J (T), PS (W/kg), typical
_J = lambda a, n: [round(a + 0.1 * i, 1) for i in range(n)]
PS = {50: (_J(0.5, 14), [0.32, 0.42, 0.54, 0.67, 0.82, 0.98, 1.16, 1.37, 1.63, 1.96, 2.29, 2.54, 2.73, 2.90]),
      200: (_J(0.5, 11), [1.63, 2.22, 2.87, 3.59, 4.38, 5.25, 6.23, 7.37, 8.76, 10.52, 12.29]),
      400: (_J(0.2, 13), [0.77, 1.64, 2.74, 4.05, 5.54, 7.22, 9.09, 11.19, 13.52, 16.14, 19.15, 22.73, 27.21]),
      500: (_J(0.2, 14), [1.03, 2.22, 3.71, 5.49, 7.54, 9.85, 12.45, 15.36, 18.62, 22.30, 26.51, 31.54, 37.72, 44.17]),
      1000: (_J(0.2, 13), [2.81, 5.98, 10.00, 14.84, 20.51, 27.05, 34.53, 43.17, 53.04, 64.45, 77.59, 92.65, 110.48]),
      2000: (_J(0.2, 10), [7.99, 16.92, 28.29, 42.26, 58.97, 78.80, 102.05, 129.67, 162.14, 200.40])}
RHO_SHEET = 0.59e-6                                                          # ohm m, assumed: usual for 3 % Si with Al
KC = pi ** 2 * (D.SHEET_T * 1e-3) ** 2 / (6 * RHO_SHEET * F.NO27_DENSITY)
BUILD = 1.3                                                                  # assumed


def fit():
    from scipy.optimize import least_squares
    f = np.concatenate([[k] * len(v[0]) for k, v in PS.items()]).astype(float)
    b, p = (np.concatenate([v[i] for v in PS.values()]) for i in (0, 1))
    model = lambda x: x[0] * f * b ** (x[1] + x[3] * b) + KC * f ** 2 * b ** 2 + x[2] * (f * b) ** 1.5
    r = least_squares(lambda x: model(x) / p - 1, [0.015, 1.7, 1e-4, 0.0], bounds=([0, 1.0, 0, 0], [0.1, 3.0, 0.01, 2.0]))
    e = model(r.x) / p - 1
    return dict(kh=r.x[0], a=r.x[1], ke=r.x[2], a1=r.x[3], kc=KC, points=len(p), rms_error_pct=float(100 * np.sqrt(np.mean(e ** 2))), worst_pct=float(100 * np.abs(e).max()))


class Iron:
    """For a solved point: the three loss terms of stator and rotor, W at 1 Hz electrical, each with its own law."""

    def __init__(self, motor, k):
        self.M, self.k = motor.M, k
        M = self.M
        self.st, self.ro = np.nonzero(~M.isr & (M.reg == 11))[0], np.nonzero(M.isr & (M.reg == 1))[0]
        self.mass = lambda e: M.w[e].sum(1) * M.L * M.cells * D.STACK_FACTOR * F.NO27_DENSITY
        # two slots further round (15 degrees) stands the element whose past is this one's future
        n = len(self.st) // 6
        c = M.xq[self.st].mean(1)
        th = np.degrees(np.arctan2(c[:, 1], c[:, 0])) + 3.75
        slot = np.floor(th / 7.5 + 1e-9).astype(int)
        order = np.lexsort((np.round(np.hypot(*c.T) * 1e6), slot))
        # the six slot pitches are copies made in the same order, so element i of pitch s is element i of pitch 0
        self.by = [np.nonzero(slot == s)[0] for s in range(6)]
        assert len({len(b) for b in self.by}) == 1 and order is not None and n == len(self.by[0])
        a = np.radians(7.5 * np.arange(6))
        ref = c[self.by[0]]
        for s in range(6):
            R = np.array([[cos(a[s]), -sin(a[s])], [sin(a[s]), cos(a[s])]])
            assert np.abs(ref @ R.T - c[self.by[s]]).max() < 1e-7, "the slot pitches are not copies"

    def terms(self, us):
        M, k = self.M, self.k
        iron = F.steel_stack.in_iron
        def field(u, e):
            A = M.full(np.asarray(u, float))[M.T[e]]
            b = np.stack([np.einsum("eqi,ei->eq", M.gy[e], A).mean(1), -np.einsum("eqi,ei->eq", M.gx[e], A).mean(1)], 1)
            m = np.hypot(*b.T)
            return b * (iron(m) / np.maximum(m, 1e-9))[:, None]
        out = []
        # rotor: its own frame, 15 degrees are the whole period (six per electrical turn)
        B = np.array([field(u, self.ro) for u in us])
        out.append(self._loss(B, 6.0, self.mass(self.ro)))
        # stator: radial and tangential parts; 15 degrees later a point sees what the point two slots back saw
        B = np.array([field(u, self.st) for u in us])
        a = np.radians(7.5 * np.arange(6))
        loc = np.zeros_like(B)
        for s in range(6):
            c, d = cos(a[s]), sin(a[s])
            b = B[:, self.by[s]]
            loc[:, self.by[s]] = np.stack([c * b[..., 0] + d * b[..., 1], -d * b[..., 0] + c * b[..., 1]], -1)
        full = np.zeros((6 * len(us), len(self.st), 2))
        for s in range(6):
            for j in range(6):
                q = s - 2 * j                                               # two slots back a period; a pole back: minus
                full[j * len(us):(j + 1) * len(us), self.by[s]] = (-1) ** (q // 6) * loc[:, self.by[q % 6]]
        out.append(self._loss(full, 1.0, self.mass(self.st)))
        return np.array(out)                                               # [rotor, stator][hysteresis, classical, excess]

    def _loss(self, B, turns, mass):
        """B[steps][elements][2] over a period lasting 1/turns of an electrical turn; the terms at 1 Hz electrical."""
        n, k = len(B), self.k
        dB = (np.roll(B, -1, 0) - np.roll(B, 1, 0)) * n / 2 * turns         # T per electrical turn = T/s at 1 Hz
        d2 = (dB ** 2).sum(2)
        ac = B - B.mean(0) if turns != 1 else B
        amp = np.sqrt((ac ** 2).sum(2)).max(0)
        h = k["kh"] * turns * amp ** (k["a"] + k["a1"] * amp)
        c = k["kc"] / (2 * pi ** 2) * d2.mean(0)                            # equals kc B^2 for a sine at 1 Hz
        e = k["ke"] / 8.763 * (d2 ** 0.75).mean(0)                          # 8.763 = (2 pi)^1.5 times the mean of |cos|^1.5
        return [float((x * mass).sum()) for x in (h, c, e)]


def dowell(hz):
    """AC over DC resistance of six bars in a slot (Dowell): skin effect of each, and the field of those below it."""
    d = sqrt(T.RHO_CU / (pi * hz * 4e-7 * pi)) * 1e3 if hz > 0 else 1e9
    x = D.WIRE_H / d * sqrt(D.WIRE_W / D.SLOT_W)
    if x < 1e-2:
        return 1.0
    a = x * (sinh(2 * x) + sin(2 * x)) / (cosh(2 * x) - cos(2 * x))
    b = 2 * x * (sinh(x) - sin(x)) / (cosh(x) + cos(x))
    return a + (D.LAYERS ** 2 - 1) / 3 * b


def losses(log=print):
    """The fit, the loss terms over the grid, the efficiency map. Stored for the tables."""
    from scipy.interpolate import RectBivariateSpline
    k = fit()
    log("sheet loss fit", {a: float(f"{b:.4g}") for a, b in k.items()})
    motor = F.Motor(1.0)
    fe = Iron(motor, k)
    m = T.Maps()
    P = np.zeros((len(m.Is), len(m.gs), 2, 3))
    P[0, :] = fe.terms(F.load_point(0, 0)["u"])
    for a, I in enumerate(F.CURRENTS):
        for b, g in enumerate(m.gs):
            P[a + 1, b] = fe.terms(F.load_point(I, g)["u"])
        log("iron losses", I, "A")
    R, end = T.resistance()
    slot = D.STACK_L / (D.STACK_L + end)
    I, g = np.meshgrid(np.linspace(0, D.I_MAX_RMS, 126), np.linspace(1.25, 78.75, 156), indexing="ij")
    ld, lq, Tq = m.skewed(I, g)
    i_d, i_q = -I * sqrt(2) * np.sin(np.radians(g)), I * sqrt(2) * np.cos(np.radians(g))
    terms = [[RectBivariateSpline(m.Is, m.gs, P[:, :, r, t], kx=2, ky=2)(I, g, grid=False) for t in range(3)] for r in range(2)]
    iron1 = [terms[0][t] + terms[1][t] for t in range(3)]
    speeds, torques = np.arange(500, D.MAX_RPM + 1, 500), np.arange(10, 361, 10)
    eff = np.full((len(torques), len(speeds)), np.nan)
    cu, ir, cur = eff.copy(), eff.copy(), eff.copy()
    for j, n in enumerate(speeds):
        w = n * 2 * pi / 60
        f = w * F.P2 / (2 * pi)
        Rac = R * (slot * dowell(f) + 1 - slot)
        pfe = BUILD * (iron1[0] * f + iron1[1] * f * f + iron1[2] * f ** 1.5)
        pcu = 3 * Rac * I * I
        v = np.hypot(R * i_d - w * F.P2 * lq, R * i_q + w * F.P2 * ld)
        ok = v <= D.V_DC / sqrt(3)
        tot = np.where(ok, pfe + pcu, np.inf)
        # along every current angle the torque grows with the current: where it passes the wanted torque, take the loss
        for i, t in enumerate(torques):
            up = (Tq[:-1] < t) & (Tq[1:] >= t)
            a, b = np.nonzero(up)
            if not len(a):
                continue
            s = (t - Tq[a, b]) / (Tq[a + 1, b] - Tq[a, b])
            loss = tot[a, b] * (1 - s) + tot[a + 1, b] * s
            q = int(np.argmin(loss))
            if np.isfinite(loss[q]):
                mix = lambda y: float(y[a[q], b[q]] * (1 - s[q]) + y[a[q] + 1, b[q]] * s[q])
                eff[i, j], cu[i, j], ir[i, j], cur[i, j] = 100 * t * w / (t * w + loss[q]), mix(pcu), mix(pfe), mix(I)
    i, j = np.unravel_index(np.nanargmax(eff), eff.shape)
    none = lambda y: [[None if not np.isfinite(v) else round(float(v), 3) for v in r] for r in y]
    return dict(kind="computed from published loss data", sheet_fit=k, build_factor=dict(value=BUILD, kind="assumed"), resistance_dc_ohm=R,
                ac_factor={str(n): dowell(n * F.P2 / 60) for n in (3000, 6000, 9000, 12000, 15000, 18000)},
                left_out=dict(en="magnet eddy currents, bearings, seal, windage, inverter ripple", tr="mıknatıs girdap akımları, rulmanlar, keçe, hava sürtünmesi, evirici dalgası"),
                rpm=speeds.tolist(), torque_Nm=torques.tolist(), efficiency_pct=none(eff), copper_W=none(cu), iron_W=none(ir), current_rms_A=none(cur),
                best=dict(efficiency_pct=float(eff[i, j]), rpm=int(speeds[j]), torque_Nm=int(torques[i])))


if __name__ == "__main__":
    import em_night as W
    o = losses(W.log)
    W.store("losses", o)
    print("best", o["best"], "ac factor", o["ac_factor"])
    e = np.array([[np.nan if v is None else v for v in r] for r in o["efficiency_pct"]])
    for i in range(len(e) - 1, -1, -5):
        print(o["torque_Nm"][i], np.round(e[i, 1::4], 1).tolist())
