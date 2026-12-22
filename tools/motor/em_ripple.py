"""Scene "motor": what the inverter's ripple costs. A motor on an inverter is not fed a sine but pulses; their mean over a pulse is
the sine, and the rest, the ripple, drives eddy currents in the sheets, the magnets and the copper that no sinusoidal calculation knows.

    python tools/motor/em_ripple.py              both motors' answers over their current planes, solved once and stored, in short

THE METHOD
  * About a solved state (its saturation, its rotor angle) the ripple is small, so the field's answer to it is linear: the steel keeps the
    slope of its curve at every point, the magnets and, where they are solid, the copper bars carry eddy currents of their own, and the
    sheets' eddy currents enter as a complex permeability, the exact solution of a plate in an alternating field along it.
  * The solution is of the plane; the magnets are short. Their share is corrected by the exact currents of a w x l piece (short()): ours, 13 x 17.5 mm,
    lose 11 to 15 % less at 5 to 20 kHz than the usual factor on the conductivity alone would say.
  * A voltage fixes the flux, not the current: v = jw L(w) i, with the 2 x 2 complex matrix L(w) of the d and q axis. What flows in as
    power is what is lost; the same loss summed over the field's own places must agree (a check, below 1e-6 here).
  * A ripple of V volts (rms, a phase, all its frequencies together) turns past the rotor's axes, so half of it lies on each: loss = c V^2,
    c in W/V^2. A plate's eddy loss at a given voltage does not depend on the frequency, B being V/f, until its own field shuts it out;
    c is therefore given at several frequencies, and shows how little a switching frequency nobody published matters.
  * To that the sheet's excess loss, (f B)^1.5, and the small loops' hysteresis, f B^a, by em_loss.py's fit to the maker's table (which ends at
    2 to 2.5 kHz: past that the fit is carried on), so parts grow with V^1.5 and V^a. Neither gets the build factor: punching and shrinking
    harden the steel against its loops, they do not thicken the sheet.

THE RIPPLE'S SIZE
  * Two levels, U volts between them, pulses centred in their period (space-vector modulation). Between two terminals a mean voltage v is made
    of pulses as high as U, so its mean square is U |v|: over a turn U (2/pi) sqrt 3 V1 (V1: the phase's peak), and a third of that in a
    phase. ripple() is this less the sine's own; spectrum() says how much of it lies about the switching frequency, about twice it, and so on.
"""
import os
from math import cos, pi, radians, sin, sqrt

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMBA_NUM_THREADS"):
    os.environ.setdefault(_v, "2")

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spl

from numba import njit

from em_fem import _curve

MU0 = 4e-7 * pi


@njit(cache=True)
def _slopes(b, tH, tD, d):
    """H and dH/dB of a steel's curve at many flux densities."""
    H, D = np.empty(len(b)), np.empty(len(b))
    for i in range(len(b)):
        H[i], D[i] = _curve(b[i], tH, tD, d)
    return H, D


GROUPS = 12                                                               # about 1, 2, 3 .. times the switching frequency; the last holds all above
SOLVED = 1e3 * np.array([2.5, 5.0, 10.0, 20.0, 40.0, 80.0])               # Hz the field is solved at; between and beyond them along the slope


def ripple(U, V1_rms):
    """The ripple's rms a phase, V, of a two-level inverter on U volts that makes a phase voltage of V1_rms: closed formula."""
    pk = np.minimum(np.asarray(V1_rms, float) * sqrt(2), U * 2 / pi)
    return np.sqrt(np.maximum(np.minimum(U * 2 / pi * sqrt(3) * pk / 3, 2 / 9 * U * U) - pk ** 2 / 2, 0.0))


def spectrum(m, pulses=60, fine=400):
    """Shares of the ripple's square in the groups about 1, 2, 3 .. times the switching frequency, and the ripple's rms over U, for a phase
    voltage of m U (peak): the pulses drawn over one turn and taken apart."""
    n = pulses * fine
    t = np.arange(n) / n
    v = np.array([m * np.cos(2 * pi * (t - k / 3)) for k in range(3)])
    v = v - (v.max(0) + v.min(0)) / 2                                     # the zero sequence of centred pulses
    tri = np.abs(2 * ((t * pulses) % 1.0) - 1) - 0.5                      # -0.5 .. 0.5
    s = (v > tri).astype(float)
    a = s[0] - s.mean(0)
    c = 2 * np.abs(np.fft.rfft(a)[1:]) ** 2 / n ** 2                      # mean square of every order
    k = np.arange(1, len(c) + 1) / pulses
    rest = k > 0.5
    g = [c[rest & (k > i + 0.5) & (k <= i + 1.5)].sum() if i < GROUPS - 1 else c[rest & (k > i + 0.5)].sum() for i in range(GROUPS)]
    return np.array(g) / sum(g), sqrt(sum(g))


def plate(nu, w, d, rho):
    """A sheet's complex reluctivity: a plate of thickness d (m) and resistivity rho with its eddy currents, seen from outside."""
    z = (1 + 1j) * d / 2 * np.sqrt(w / (2 * rho * nu))
    return nu * np.where(np.abs(z) < 1e-3, 1 + z ** 2 / 3, z / np.tanh(z))


PLACES = ("teeth", "yoke", "rotor", "magnets", "bars")


def short(w, l, hz, rho, mur):
    """What a magnet w wide and l long loses, over what the solution in the plane gives it. There its currents run along it without end and only
    the conductivity is lowered, by l^2 / (l^2 + w^2); in the piece itself they turn round within w x l. Both exact, in the field between
    iron faces, the currents' own field counted."""
    m = np.arange(1, 400, 2)
    k2 = (m[:, None] * pi / w) ** 2 + (m[None, :] * pi / l) ** 2
    out = []
    for f in np.atleast_1d(hz):
        j = 2j * pi * f * MU0 * mur / rho
        z = w / 2 * np.sqrt(j * l * l / (l * l + w * w))
        out.append(np.imag(64 / pi ** 4 * (j / (j + k2) / (m[:, None] ** 2 * m[None, :] ** 2)).sum()) / np.imag(1 - np.tanh(z) / z))
    return np.array(out)


class Cost:
    """The loss of a ripple at a switching frequency, from a plane's stored answers: how the pulses' groups share it, and the three laws."""

    def __init__(self, solved_hz, switching_hz, loops_exponent):
        self.a = loops_exponent
        self.ms = np.linspace(0.01, 2 / pi, 48)
        self.share = np.array([spectrum(m)[0] for m in self.ms])
        k = np.log(switching_hz * np.arange(1, GROUPS + 1))
        x = np.log(np.asarray(solved_hz, float))
        i = np.clip(np.searchsorted(x, k, "right") - 1, 0, len(x) - 2)
        f = (k - x[i]) / (x[i + 1] - x[i])
        self.i, self.f = i, f

    def __call__(self, answer, V, m):
        """answer[..., solved frequency, 17] at the points, the ripple's rms V and the phase's peak over U: {place: W}, "layers" the bars' own."""
        V, m = np.asarray(V, float), np.clip(np.asarray(m, float), self.ms[0], self.ms[-1])
        w = np.stack([np.interp(m, self.ms, self.share[:, k]) for k in range(GROUPS)], -1)
        y = np.log(np.maximum(answer, 1e-15))
        g = np.exp(y[..., self.i, :] * (1 - self.f)[:, None] + y[..., self.i + 1, :] * self.f[:, None])        # [..., group, 17]
        v2 = (g[..., :11] * w[..., None]).sum(-2) * V[..., None] ** 2
        ex = (g[..., 11:14] * w[..., None]).sum(-2) * V[..., None] ** 1.5
        lo = (g[..., 14:17] * w[..., None] ** (self.a / 2)).sum(-2) * V[..., None] ** self.a
        out = {k: v2[..., i] + (ex[..., i] + lo[..., i] if i < 3 else 0.0) for i, k in enumerate(PLACES)}
        out["layers"] = v2[..., 5:11]
        return out


class Answer:
    """One machine's answer to small voltages of high frequency.

    sheets: {(is_rotor, region): dict(d thickness mm, rho, stack, density, ke)}; solids: [dict(e elements, sigma, line: None | the phase's
    share of its current)] (magnets carry none); F: phase -> load vector of an ampere (strands), or None when the bars are among the solids;
    per: how many amperes of the phase go through one bar; angle(theta): the electrical angle the currents belong to, radians."""

    def __init__(self, M, sheets, solids, F, angle, per=1.0, most_mur=None):
        self.M, self.sheets, self.solids, self.F, self.angle, self.per, self.most = M, sheets, solids, F, angle, per, most_mur
        self.names = ("a", "b", "c")
        for s in solids:
            e = s["e"]
            m = np.einsum("eq,qi,qj->eij", M.w[e], M.N, M.N)
            g = np.einsum("eq,qi->ei", M.w[e], M.N)
            sg = M.sgn[M.T[e]]
            s["mass"], s["pos"] = m * sg[:, :, None] * sg[:, None, :], M.pos[e].ravel()
            d = M.dof[M.T[e]].ravel()
            s["g"] = np.bincount(d[d >= 0], (g * sg).ravel()[d >= 0], M.n)
            s["S"] = float(M.w[e].sum())

    def linear(self, u, theta_deg):
        """What does not change with the frequency at a state: the matrix without the steel, the steel's slope at every point."""
        M = self.M
        X = M._cross(radians(theta_deg))
        base = M.data0.astype(complex)
        np.add.at(base, M.bpos[2], X.ravel())
        np.add.at(base, M.bpos[3], X.T.ravel())
        self.base, self.th, A = base, theta_deg, M.full(u)
        self.steel = []
        for t, st in enumerate(M.steels):
            for r in (True, False):
                for reg in np.unique(M.reg[(M.kind == t) & (M.isr == r)]):
                    e = np.nonzero((M.kind == t) & (M.isr == r) & (M.reg == reg))[0]
                    a = A[M.T[e]]
                    bx, by = np.einsum("eqi,ei->eq", M.gy[e], a), -np.einsum("eqi,ei->eq", M.gx[e], a)
                    b = np.maximum(np.hypot(bx, by), 1e-9)
                    H, D = (v.reshape(b.shape) for v in _slopes(b.ravel(), st.tabH, st.tabD, st.DB))
                    along, across = D, H / b                             # the slope along the field, and across it
                    if self.most:
                        along, across = np.maximum(along, 1 / (MU0 * self.most)), np.maximum(across, 1 / (MU0 * self.most))
                    self.steel.append((e, bx / b, by / b, along, across, self.sheets.get((r, int(reg)))))

    def at(self, hz, split=False):
        """The complex inductance matrix [d, q] (H) at a frequency, the loss for one volt of ripple, and where it falls."""
        M, w = self.M, 2 * pi * hz
        data = self.base.copy()
        parts = []
        for e, tx, ty, along, across, sheet in self.steel:
            if sheet:                                                     # the sheets' own reluctivity, then the stack's again
                f = sheet["stack"]
                along, across = (plate(x * f, w, sheet["d"] * 1e-3, sheet["rho"]) / f for x in (along, across))
            gx, gy, W = M.gx[e], M.gy[e], M.w[e]
            # B = (dA/dy, -dA/dx): its share along the working field and across it
            p, q = gy * tx[..., None] - gx * ty[..., None], -gy * ty[..., None] - gx * tx[..., None]
            k = np.einsum("eq,eqi,eqj->eij", W * along, p, p) + np.einsum("eq,eqi,eqj->eij", W * across, q, q)
            s = M.sgn[M.T[e]]
            pos = M.pos[e].ravel()
            np.add.at(data, pos[pos >= 0], (k * s[:, :, None] * s[:, None, :]).ravel()[pos >= 0])
            parts.append((e, p, q, along, across, sheet))
        for s in self.solids:
            np.add.at(data, s["pos"][s["pos"] >= 0], (1j * w * s["sigma"] * s["mass"]).ravel()[s["pos"] >= 0])
        K = sp.csc_matrix((data, M.indices, M.indptr), shape=(M.n, M.n))
        G = sp.csc_matrix(np.array([-1j * w * s["sigma"] * s["g"] for s in self.solids]).T)
        C = sp.diags([1j * w * s["sigma"] * s["S"] for s in self.solids])
        lu = spl.splu(sp.bmat([[K, G], [G.T, C]], format="csc"), permc_spec="COLAMD")
        el = self.angle(self.th)
        dq = np.array([[cos(el - k * 2 * pi / 3) for k in range(3)], [-sin(el - k * 2 * pi / 3) for k in range(3)]])   # an ampere of d, of q
        rhs = np.zeros((M.n + len(self.solids), 2), complex)
        link = np.zeros((3, M.n + len(self.solids)))                      # what a phase links, Wb per metre and cell
        for k, name in enumerate(self.names):
            if self.F is not None:
                rhs[:M.n] += np.outer(self.F[k], dq[:, k])
                link[k, :M.n] = self.F[k]
            for j, s in enumerate(self.solids):
                if s.get("phase") == k:
                    rhs[M.n + j] += s["sense"] * dq[:, k] / self.per
                    link[k, M.n + j] = s["sense"] / self.per
        x = lu.solve(rhs)
        lam = M.cells * M.L * (link @ x)
        L = np.array([2 / 3 * dq[i] @ lam for i in range(2)])             # [linked by d or q][ampere of d or q]
        Y = np.linalg.inv(1j * w * L)
        c = 1.5 * float(np.trace(Y).real)                                 # W for one volt rms a phase, turning past both axes
        if not split:
            return L, c
        out = {k: 0.0 for k in PLACES}
        out["layers"] = np.zeros(max([s.get("layer", 0) for s in self.solids] + [1]))
        k = M.cells * M.L
        exc = {}
        for axis in range(2):
            y = x @ (Y[:, axis] * sqrt(2))                                # one volt rms: its peak on this axis
            A = np.where(M.dof >= 0, y[np.maximum(M.dof, 0)] * M.sgn, 0.0)
            for n, (e, p, q, along, across, sheet) in enumerate(parts):
                a = A[M.T[e]]
                bp, bq = np.abs(np.einsum("eqi,ei->eq", p, a)) ** 2, np.abs(np.einsum("eqi,ei->eq", q, a)) ** 2
                loss = 0.5 * w * (M.w[e] * (np.imag(along) * bp + np.imag(across) * bq)).sum(1) * k
                if sheet:
                    for name, m in sheet["places"].items():
                        out[name] += float(loss[m].sum())
                    exc[n] = exc.get(n, 0.0) + (bp + bq)
            for j, s in enumerate(self.solids):
                a = np.einsum("qi,ei->eq", M.N, A[M.T[s["e"]]]) - y[M.n + j]
                p = float(0.5 * s["sigma"] * w * w * (M.w[s["e"]] * np.abs(a) ** 2).sum() * k)
                out["bars" if "phase" in s else "magnets"] += p
                if "layer" in s:
                    out["layers"][s["layer"] - 1] += p
        out["excess"], out["loops"] = np.zeros(3), np.zeros(3)            # teeth, yoke, rotor: with V^1.5, with V^a
        for n, b2 in exc.items():
            e, sheet = parts[n][0], parts[n][5]
            b, kg = np.sqrt(b2) / sheet["stack"], M.w[e] * k * sheet["stack"] * sheet["density"]
            x, h = (kg * sheet["ke"] * (hz * b) ** 1.5).sum(1), (kg * sheet["kh"] * hz * b ** sheet["a"]).sum(1)
            for i, name in enumerate(PLACES[:3]):
                if name in sheet["places"]:
                    out["excess"][i] += float(x[sheet["places"][name]].sum())
                    out["loops"][i] += float(h[sheet["places"][name]].sum())
        return L, c, out


# ------------------------------------------------------------------------------------------------------------ the two motors
def ours(f=1.0, most_mur=None):
    """Our own motor, its bars solid."""
    import dims as D
    import em_loss as EL
    import field as F
    import lamination as LA
    import run_map as RM
    from winding import belt
    m = F.Motor(f)
    M = m.M
    fit = EL.fit()
    c = np.hypot(*(M.xq.mean(1)).T) * 1e3
    st, ro = np.nonzero(~M.isr & (M.reg == 11))[0], np.nonzero(M.isr & (M.reg == 1))[0]
    sheet = lambda places: dict(d=D.SHEET_T, rho=EL.RHO_SHEET, stack=D.STACK_FACTOR, density=F.NO27_DENSITY, ke=fit["ke"], kh=fit["kh"], a=fit["a"], places=places)
    sheets = {(False, 11): sheet(dict(teeth=c[st] < D.SLOT_BOTTOM_R, yoke=c[st] >= D.SLOT_BOTTOM_R)), (True, 1): sheet(dict(rotor=np.ones(len(ro), bool)))}
    wide, long_ = LA.ROTOR["mag_w"], D.PACK_L / D.MAGNETS_PER_POCKET_PACK
    solids = [dict(e=np.nonzero(M.isr & (M.reg == r))[0], sigma=1 / RM.RHO_MAGNET * long_ ** 2 / (long_ ** 2 + wide ** 2)) for r in (2, 7)]
    for k in range(D.SLOTS // D.POLES):
        p, s = belt(k)
        for l in range(1, D.LAYERS + 1):
            solids.append(dict(e=np.nonzero(~M.isr & (M.reg == 100 * (k + 1) + l))[0], sigma=1 / RM.rho_cu(D.COPPER_C), phase="UVW".index(p), sense=s, layer=l))
    return m, Answer(M, sheets, solids, None, lambda t: radians(F.P2 * (t - F.THETA_U)), per=D.PARALLEL, most_mur=most_mur)


def prius(f=1.3, magnet=0.8597, most_mur=None):
    """The 2004 Prius motor, its winding of strands, its magnets undivided."""
    import em_prius as PR
    import map_prius as MP
    m = PR.Prius(f, magnet=magnet)
    M = m.M
    fit = MP.fit_m270()
    c = np.hypot(*(M.xq.mean(1)).T) * 1e3
    st, ro = np.nonzero(~M.isr & (M.reg == 11))[0], np.nonzero(M.isr & (M.reg == 1))[0]
    sheet = lambda places: dict(d=0.35, rho=0.52e-6, stack=PR.STACKING, density=7650.0, ke=fit["ke"], kh=fit["kh"], a=fit["a"], places=places)
    low = PR.RS + PR.SLOT_DEPTH
    sheets = {(False, 11): sheet(dict(teeth=c[st] < low, yoke=c[st] >= low)), (True, 1): sheet(dict(rotor=np.ones(len(ro), bool)))}
    solids = [dict(e=np.nonzero(M.isr & (M.reg == r))[0], sigma=1 / MP.RHO_MAGNET * 83.1 ** 2 / (83.1 ** 2 + PR.MAG_W ** 2)) for r in (2, 7)]
    return m, Answer(M, sheets, solids, [m.F[p] for p in "abc"], lambda t: radians(MP.P2 * (t - PR.THETA_A)), most_mur=most_mur)


# ------------------------------------------------------------------------------------------------------- over the current plane
STEPS_OF = (0, 15)                                                        # the rotor's places looked at, of the 30 half degrees after which it repeats
_JOB = {}


def _begin(which, most):
    for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMBA_NUM_THREADS"):
        os.environ[v] = "2"
    _JOB.update(which=which, **dict(zip(("m", "a"), (prius if which == "prius" else ours)(most_mur=most))))


def _state(task):
    """The answer at one point of the current plane, mean of the rotor's places: [frequency][what grows with V^2 by place | the layers | V^1.5 | V^a]."""
    I, g, hz = task
    m, a, rows = _JOB["m"], _JOB["a"], []
    if _JOB["which"] == "ours":
        import field as F
        us = F.load_point(I, g if I else 0)["u"]
    else:
        import map_prius as MP
    for s in STEPS_OF:
        th = 0.5 * s
        if _JOB["which"] == "ours":
            u = np.asarray(us[s], float)
        else:
            cur, _ = MP.prius_currents(th, I, g)
            u = m.M.solve(th, sum(m.F[p] * cur[p] for p in "abc") if I else np.zeros(m.M.n))
        a.linear(u, th)
        row = []
        for f in hz:
            L, c, o = a.at(f, True)
            assert abs(sum(o[k] for k in PLACES) / c - 1) < 1e-6, "what flows in is not what is lost"
            row.append(np.r_[[o[k] for k in PLACES], np.resize(o["layers"], 6) * (o["bars"] > 0), o["excess"], o["loops"]])
        rows.append(row)
    return np.mean(rows, 0)


def _shortened(which, d):
    """The stored answers with the magnets' share brought to their true length."""
    import run_map as RM
    if which == "ours":
        import dims as D
        import field as F
        import lamination as LA
        k = short(LA.ROTOR["mag_w"] * 1e-3, D.PACK_L / D.MAGNETS_PER_POCKET_PACK * 1e-3, d["hz"], RM.RHO_MAGNET, F.MAGNET_MUR)
    else:
        import em_prius as PR
        k = short(PR.MAG_W * 1e-3, 83.1e-3, d["hz"], RM.RHO_MAGNET, 1.05)
    d["answer"] = d["answer"].copy()
    d["answer"][..., PLACES.index("magnets")] *= k
    return d


def plane(which, hz, most=None, workers=3, log=print):
    """Both axes of the current plane by the frequencies: solved once, kept beside the states."""
    import run_map as RM
    if which == "ours":
        import field as F
        Is, gs, key = [0] + list(F.CURRENTS), list(F.GAMMAS), F.geometry_key()
    else:
        import map_prius as MP
        Is, gs, key = list(MP.I_PK_GRID), list(MP.GAMMA_GRID), "prius"
    f = RM.WORK / f"{key}_ripple{'' if most is None else f'_{most:.0f}'}.npz"
    if f.exists():
        d = dict(np.load(f))
        if np.array_equal(d["hz"], hz):
            return _shortened(which, d)
    from concurrent.futures import ProcessPoolExecutor
    import time
    t0, tasks = time.time(), [(float(I) if which == "prius" else I, g, tuple(hz)) for I in Is for g in (gs if I else gs[:1])]
    out = np.zeros((len(Is), len(gs), len(hz), 17))
    with ProcessPoolExecutor(max_workers=workers, initializer=_begin, initargs=(which, most)) as ex:
        for (I, g, _), r in zip(tasks, ex.map(_state, tasks)):
            i = list(Is).index(I)
            out[i, gs.index(g) if I else slice(None)] = r
    log(which, "ripple:", len(tasks), "states", round(time.time() - t0), "s")
    d = dict(I=np.array(Is, float), gamma=np.array(gs, float), hz=np.array(hz, float), answer=out)
    np.savez(f, **d)
    return _shortened(which, d)


if __name__ == "__main__":
    for which in ("prius", "ours"):
        d = plane(which, SOLVED)
        for i in (0, 2, 4):
            j = len(d["gamma"]) // 2
            print(which, "I", d["I"][i], "gamma", d["gamma"][j], "W for a volt squared, x 1000, by frequency:", np.round(1e3 * d["answer"][i, j, :, :5].sum(1), 2))
    for m in (0.05, 0.15, 0.3, 0.45, 0.57):
        g, r = spectrum(m)
        print(f"phase voltage {m:.2f} U: ripple {r:.4f} U (formula {ripple(1.0, m / sqrt(2)):.4f}), its square about 1, 2, 3 .. times the switching frequency", np.round(g[:6], 3))
