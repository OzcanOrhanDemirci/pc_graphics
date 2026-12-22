"""Scene "motor": the rotor sheet under its own spin. Linear-elastic plane stress by finite elements, our own code.

    python tools/motor/stress.py                 solves 18,000 rpm and 1.2 times that, prints what an engineer asks
    python tools/motor/stress.py --export        also writes stress.bin, stress_18000.bin and stress.json
    python tools/motor/stress.py --curve         the bridge's thickness against stress (and torque, from field.py)

The model: half a pole of the sheet (0 to 22.5 degrees; the load is symmetric about the d and the q axis, so the cut
faces may not move across themselves), the magnet and the shaft's section, second-order triangles.

WHAT IS ASSUMED
  * One sheet by itself, plane stress. The varnish and the neighbouring sheets carry nothing.
  * Steel: E 200 GPa, Poisson 0.29, 7600 kg/m3; it stays elastic (a peak above yield is reported as such, not
    redistributed). Magnet: E 160 GPa, Poisson 0.24, 7550 kg/m3. Values usual for these materials.
  * The magnet is not glued as far as the strength goes: it can press on the pole piece's wall and on the shoulder at
    its outer end, never pull, and it slides without friction. The adhesive's 0.2 mm is a clearance on the other side.
    Which nodes touch is found by iteration (active set).
  * The shaft is pressed in with the diametral interference FIT; it too can only press. With the speed the bore grows
    away from the shaft; the solution shows when the fit lets go.

WHAT SCALES  stress and displacement of the spin alone go with the speed squared, exactly, because the magnet's contact
closes no clearance on the way (the same nodes touch at every speed). The press fit's part is the other way round: constant
while the shaft is in touch, gone when it lifts off. So the files carry the two parts apart, and their sum is right up
to the speed where the fit lets go (stress.json: fit.lift_off_rpm).

FILES in assets/motor/gen (little endian)
  stress.bin        "ESTR", u32 version = 1, u32 nv, u32 nt, u32 parts = 2; f32 xy[nv][2] mm (rotor frame, half a pole,
                    0 to 22.5 degrees; the other half is its mirror image about the d axis, then 8 poles), u32 tri[nt][3],
                    u8 region[nt] padded to 4 (1 steel, 2 magnet); then for part 0 (spin at 18,000 rpm) and part 1 (the
                    press fit at rest): f32 u[nv][2] mm, f32 s[nv][4] = sxx, syy, sxy, von Mises in MPa.
  stress_18000.bin  a raster for the renderer: float16 [512 radius][512 angle][3] = von Mises MPa, radial and tangential
                    displacement in micrometres, spin and fit together at 18,000 rpm; radius 24.0 .. 73.2 mm, angle
                    0 .. 45 degrees from +x in the rotor's frame, texel centres at (i + 0.5) / 512; steel only, its
                    values carried 8 texels out over the pockets.
  stress_t_fit.bin, stress_t_18000.bin   the same raster with sxx, syy, sxy in MPa (rotor frame): the press fit alone at rest,
                    and fit and spin together at 18,000 rpm. At another speed n: fit + (n / 18000)^2 (full - fit),
                    component by component, von Mises afterwards; right up to stress.json: blend.valid_to_rpm.
  stress.json       the numbers, each marked computed, assumed or published.
"""
import json
import os
import struct
import sys
import time
from math import cos, pi, radians, sin
from pathlib import Path

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spl
from shapely.geometry import LineString

import dims as D
import lamination as L
from em_fem import geometry
from em_mesh import Size, arc_line, make, wedge

GEN = Path(os.environ.get("MOTOR_GEN") or Path(__file__).resolve().parents[2] / "assets" / "motor" / "gen")
STEEL = dict(E=200e3, nu=0.29, rho=7600e-12)                      # N, mm, t: MPa, t/mm3
MAGNET = dict(E=160e3, nu=0.24, rho=7550e-12)
SHAFT = dict(E=206e3, nu=0.29, rho=7850e-12)
FIT = 0.066                                                       # diametral interference, mm: nominal of the matched pair (FIT_TEXT)
FIT_TEXT = dict(
    en="48 H7/u6, matched pair: the seat is ground to the measured bore for 56 to 76 um of interference (66 nominal). 56 still holds at 1.2 x 18,000 rpm; "
       "H7/u6 as it falls (45 to 86) would let go near 19,400 rpm at its loosest, H7/x6 (72 to 113) would take the lightening hole's corner past yield at its tightest",
    tr="48 H7/u6, eşlenmiş çift: oturma yüzeyi ölçülen deliğe göre taşlanır, sıkılık 56 ile 76 µm arasında (anma 66). 56 µm, 18.000'in 1,2 katında da tutar; "
       "seçilmeden H7/u6 (45-86) en gevşeğinde 19.400 d/dk'ya yakın bırakır, H7/x6 (72-113) en sıkısında hafifletme deliğinin köşesini akmanın üstüne çıkarır")
YIELD_MIN, YIELD_TYP, TENSILE = 420.0, 450.0, 572.0               # thyssenkrupp powercore traction 027-140Y420, MPa
YIELD_SOURCE = "thyssenkrupp Steel, powercore traction 027-140Y420, product information, August 2025, p. 2"


def omega(rpm):
    return rpm * 2 * pi / 60


class Plane:
    """A plane-stress model on a mesh whose bodies are separate where they only touch."""

    def __init__(self, P, T, body, mats):
        """body: material key of each triangle; nodes shared by two bodies are doubled here."""
        keys = np.unique(body)
        self.P0, Tn, Ps, self.node = P, np.empty_like(T), [], {}
        n = 0
        for k in keys:
            m = body == k
            u, inv = np.unique(T[m], return_inverse=True)
            Tn[m] = inv.reshape(-1, 6) + n
            self.node[k] = dict(zip(u.tolist(), range(n, n + len(u))))
            Ps.append(P[u])
            n += len(u)
        self.P, self.T, self.body, self.n = np.concatenate(Ps), Tn, body, n
        N, gx, gy, w, xq = geometry(self.P, self.T)
        self.N, self.w, self.xq = N, w, xq
        k, q = gx.shape[0], gx.shape[1]
        B = np.zeros((k, q, 3, 12))
        B[:, :, 0, 0::2], B[:, :, 1, 1::2] = gx, gy
        B[:, :, 2, 0::2], B[:, :, 2, 1::2] = gy, gx
        C = np.zeros((k, 3, 3))
        rho = np.zeros(k)
        for key in keys:
            m = mats[key]
            c = m["E"] / (1 - m["nu"] ** 2)
            C[body == key] = c * np.array([[1, m["nu"], 0], [m["nu"], 1, 0], [0, 0, (1 - m["nu"]) / 2]])
            rho[body == key] = m["rho"]
        self.C = C
        K = np.einsum("eq,eqai,eab,eqbj->eij", w, B, C, B, optimize=True)
        self.edof = np.stack([2 * self.T, 2 * self.T + 1], 2).reshape(k, 12)
        i, j = np.repeat(self.edof, 12, 1).ravel(), np.tile(self.edof, (1, 12)).ravel()
        self.K = sp.csc_matrix((K.ravel(), (i, j)), shape=(2 * n, 2 * n))
        # the spin's body force per unit omega^2
        f = np.einsum("eq,qi,eqd,e->eid", w, N, xq, rho)
        self.spin = np.bincount(self.edof.ravel(), f.reshape(k, 12).ravel(), 2 * n)
        self.mass = (w.sum(1) * rho)

    def solve(self, F, equal, touch):
        """equal: rows (node, direction) with u . d = 0. touch: rows (a, b, normal, gap): (u_b - u_a) . n + gap >= 0,
        pushing b along n. Returns the displacements, the contact forces and which rows touch."""
        n = 2 * self.n
        ri, rj, rv = [], [], []
        for r, (a, d) in enumerate(equal):
            ri += [r, r]
            rj += [2 * a, 2 * a + 1]
            rv += [d[0], d[1]]
        E = sp.csr_matrix((rv, (ri, rj)), shape=(len(equal), n))
        ri, rj, rv = [], [], []
        for r, (a, b, d, g) in enumerate(touch):
            ri += [r] * 4
            rj += [2 * b, 2 * b + 1, 2 * a, 2 * a + 1]
            rv += [d[0], d[1], -d[0], -d[1]]
        G = sp.csr_matrix((rv, (ri, rj)), shape=(len(touch), n))
        g0 = np.array([t[3] for t in touch]) if touch else np.zeros(0)
        on = g0 <= 0                                              # start from what touches before the load
        s = self.K.diagonal().mean()                              # scaled so that the saddle point stays well conditioned
        for it in range(120):
            A = sp.vstack([E, G[on]]).tocsr() * s
            KK = sp.bmat([[self.K, A.T], [A, None]], format="csc")
            x = spl.splu(KK, permc_spec="COLAMD").solve(np.r_[F, np.zeros(len(equal)), -g0[on] * s])
            u = x[:n]
            lam = np.zeros(len(touch))
            lam[on] = -x[n + len(equal):] * s                     # force pushing b along n
            gap = G @ u + g0
            new = np.where(on, lam > 0, gap < -1e-10)
            if (new == on).all():
                break
            if it > 12:                                           # it goes round in circles: from here one row at a time
                miss = np.where(on, -lam / max(np.abs(lam).max(), 1e-30), -gap / max(np.abs(gap).max(), 1e-30)) * (new != on)
                k = int(np.argmax(miss))
                new = on.copy()
                new[k] = not on[k]
            on = new
        else:
            raise RuntimeError("the contact did not settle")
        self.contact_rounds = it + 1
        return u, lam, on

    def stress(self, u, only=None):
        """Stress at the nodes (sxx, syy, sxy, von Mises), averaged within each body."""
        corners = np.array([[0, 0], [1, 0], [0, 1], [0.5, 0], [0.5, 0.5], [0, 0.5]], float)
        _, gx, gy, _, _ = geometry(self.P, self.T, corners, np.ones(6))
        ue = u[self.edof]
        ex, ey = np.einsum("eqi,ei->eq", gx, ue[:, 0::2]), np.einsum("eqi,ei->eq", gy, ue[:, 1::2])
        gxy = np.einsum("eqi,ei->eq", gy, ue[:, 0::2]) + np.einsum("eqi,ei->eq", gx, ue[:, 1::2])
        s = np.einsum("eab,eqb->eqa", self.C, np.stack([ex, ey, gxy], -1))
        a = np.repeat(self.w.sum(1), 6)
        k = self.T.ravel()
        W = np.bincount(k, a, self.n)
        S = np.stack([np.bincount(k, a * s[..., i].ravel(), self.n) / W for i in range(3)], 1)
        vm = np.sqrt(S[:, 0] ** 2 - S[:, 0] * S[:, 1] + S[:, 1] ** 2 + 3 * S[:, 2] ** 2)
        return np.c_[S, vm]


class Rotor:
    """Half a pole of the sheet with its magnet and the shaft."""

    def __init__(self, f=1.0, fine=0.16):
        half, tol = 180.0 / D.POLES, 5e-5
        r = L.ROTOR
        Ro, Ri = D.ROTOR_OD / 2, D.ROTOR_ID / 2
        pocket, hole = L._pocket_pair(tol)[0], L._hole0(tol)
        cell = wedge(D.SHAFT_BORE / 2, Ro, 0, half)
        s0, s1 = r["mag_s"], r["mag_s"] + r["mag_w"] + r["end_play"]
        n = r["mag_t"] / 2 + 1.5
        mag = L._leg_poly([(s0, -n), (s1, -n), (s1, n), (s0, n)]).intersection(pocket)
        ends = [LineString([L._leg(s, -n), L._leg(s, n)]).intersection(pocket.buffer(1e-7)) for s in (s0, s1)]
        ends = [g for e in ends for g in getattr(e, "geoms", [e]) if g.length > 0.05]
        shaft = wedge(D.SHAFT_BORE / 2, Ri, 0, half)
        h = hole.exterior.intersection(cell)
        lines = [cell.exterior, arc_line(Ri, 0, half), pocket.exterior, *ends, *getattr(h, "geoms", [h])]
        steel = wedge(Ri, Ro, 0, half).difference(pocket).difference(hole)
        sz = Size(3.0 * f, grade=0.22)
        b0, b1 = r["bar_phi0"] - 1.5, min(r["bar_phi1"] + 1.5, half)
        sz.add(arc_line(Ro - r["bridge"], b0, b1), fine * f).add(arc_line(Ro, b0, b1), fine * 1.3 * f)
        x0 = L.ROTOR["apex"]
        sz.add(LineString([(x0 - 2.5, r["post"] / 2), (x0 + 5.5, r["post"] / 2)]), fine * 1.5 * f)
        sz.add(pocket.exterior, 0.55 * f).add(hole.exterior, 1.0 * f).cap(mag, 1.3 * f)
        m = make(lines, [(mag, 2), (shaft, 3), (steel, 1)], sz, max_turn=16)
        self.mesh = m
        self.fe = fe = Plane(m.P, m.T, m.R, {1: STEEL, 2: MAGNET, 3: SHAFT})
        ang = radians(half)
        q = np.array([-sin(ang), cos(ang)])
        self.equal = []
        for i, p in enumerate(fe.P):
            if abs(p[1]) < 2e-5:
                self.equal.append((i, (0.0, 1.0)))
            elif abs(p @ q) < 2e-5:
                self.equal.append((i, tuple(q)))
        # where bodies meet: magnet (2) in the sheet (1), sheet on the shaft (3)
        a = radians(r["tilt"])
        nrm, leg = np.array([cos(a), -sin(a)]), np.array([sin(a), cos(a)])
        N1, N2, N3 = fe.node[1], fe.node[2], fe.node[3]
        self.touch_mag, self.touch_fit = [], []
        nt = r["mag_t"] / 2 + r["glue"]
        for k in set(N1) & set(N2):
            x = m.P[k] - np.array([x0, 0.0])
            s, t = x @ leg, x @ nrm
            shoulder, e = abs(s - s1) < 2e-3, r["mag_edge"]
            if (t < e - r["mag_t"] / 2 or t > 0) if shoulder else min(s - s0, r["mag_s"] + r["mag_w"] - s) < e:
                continue                                          # the magnet's broken edges do not touch
            if abs(t - nt) < 2e-3:
                self.touch_mag.append((N2[k], N1[k], tuple(nrm), 0.0))       # the pole piece's wall
            elif abs(t + nt) < 2e-3:
                self.touch_mag.append((N2[k], N1[k], tuple(-nrm), 2 * r["glue"]))      # the inner wall, a clearance away
            elif abs(s - s1) < 2e-3:
                self.touch_mag.append((N2[k], N1[k], tuple(leg), 0.0))       # the shoulder
        if not any(abs(np.dot(t[2], leg)) > 0.9 for t in self.touch_mag):
            raise ValueError("no shoulder is left to hold the magnet")
        for k in set(N1) & set(N3):
            p = m.P[k] / np.hypot(*m.P[k])
            self.touch_fit.append((N3[k], N1[k], tuple(p)))

    def run(self, rpm, fit=FIT):
        """Displacements (mm), nodal stress (MPa), and the numbers. fit: diametral interference, None: no shaft in it."""
        fe = self.fe
        F = fe.spin * omega(rpm) ** 2
        touch = list(self.touch_mag)
        nm = len(touch)
        eq = list(self.equal)
        if fit is None:                                           # the shaft hangs on nothing: hold it still
            eq += [(i, (cos(0.2), sin(0.2))) for i in list(self.fe.node[3].values())[:1]]
            touch += [(a, b, n, 1.0) for a, b, n in self.touch_fit]
        else:
            touch += [(a, b, n, -fit / 2) for a, b, n in self.touch_fit]
        u, lam, on = fe.solve(F, eq, touch)
        S = fe.stress(u)
        U = u.reshape(-1, 2)
        st = np.zeros(fe.n, bool)
        st[list(fe.node[1].values())] = True
        rr = np.hypot(*fe.P.T)
        th = np.degrees(np.arctan2(fe.P[:, 1], fe.P[:, 0]))
        er = fe.P / rr[:, None]
        ur = (U * er).sum(1)
        r = L.ROTOR
        Ro = D.ROTOR_OD / 2
        zone = dict(bridge=st & (rr > Ro - r["bridge"] - 1.2) & (th > r["bar_phi0"] - 2) & (th < r["bar_phi1"] + 2),
                    post=st & (np.abs(fe.P[:, 1]) < r["post"] / 2 + 1.2) & (rr > r["apex"] - 4) & (rr < r["apex"] + 8),
                    hole=st & (rr > r["hole_ri"] - 2) & (rr < r["hole_ro"] + 1.5), bore=st & (rr < D.ROTOR_ID / 2 + 1.0), all=st)
        peak = {}
        for k, m in zone.items():
            i = np.nonzero(m)[0][np.argmax(S[m, 3])]
            peak[k] = dict(von_mises=float(S[i, 3]), x=float(fe.P[i, 0]), y=float(fe.P[i, 1]))
        rim = st & (np.abs(rr - Ro) < 1e-3)
        fitN = float(lam[nm:].sum()) if fit is not None else 0.0
        out = dict(rpm=rpm, peak=peak, rim_growth=float(ur[rim].max()), rim_growth_min=float(ur[rim].min()),
                   bore_growth=float(ur[st & (np.abs(rr - D.ROTOR_ID / 2) < 1e-3)].mean()),
                   magnet_force=float(lam[:nm].sum()), touching=int(on[:nm].sum()), of=nm,
                   fit_nodes=int(on[nm:].sum()), fit_of=len(self.touch_fit),
                   fit_pressure=fitN / (D.ROTOR_ID / 2 * radians(22.5)), rounds=fe.contact_rounds)
        return u, S, out

    def section_forces(self, rpm):
        """The hand calculation: what the bridge and the post hold is the pole piece and the magnet, turned about the
        axis. Half a pole: mass times radius of its centre, per millimetre of length."""
        from shapely.geometry import box
        r = L.ROTOR
        Ro = D.ROTOR_OD / 2
        # the pole piece: steel outside the pocket, from the d axis to the middle of the bridge
        pocket = L._pocket_pair(1e-3)[0]
        phi = 0.5 * (r["bar_phi0"] + r["bar_phi1"])
        x1 = r["apex"] + r["mag_t"] / 2 / cos(radians(r["tilt"]))
        above = L._leg_poly([(-40, 0), (60, 0), (60, 60), (-40, 60)]).intersection(box(x1 - 6, 0, 200, 100))
        cap = wedge(30, Ro, 0, phi).difference(pocket).intersection(above).intersection(box(L._leg(r["mag_s"], 0)[0], 0, 200, 100))
        mag = L._magnet(0, 1)["polygon"]
        w2 = omega(rpm) ** 2
        fc = cap.area * STEEL["rho"] * w2 * np.array(cap.centroid.coords[0])
        fm = mag.area * MAGNET["rho"] * w2 * np.array(mag.centroid.coords[0])
        a = radians(r["tilt"])
        nrm = np.array([cos(a), -sin(a)])
        # the magnet presses square on the pole piece's wall; its push along the leg goes into the shoulder, not here
        F = fc[0] + (fm @ nrm) * nrm[0]                           # along the d axis, N per mm of stack
        # it is held along x by half the post in tension and by the bridge, which leans phi off the tangent
        area = r["post"] / 2 + r["bridge"] * sin(radians(phi))
        return dict(force_N_per_mm=float(F), cap_mm2=cap.area, magnet_mm2=mag.area, mean_MPa=float(F / area),
                    section_mm=area)


def raster(R, u, S, n=512):
    """[radius][angle][von Mises MPa, u_r um, u_theta um]; the second half of the 45 degrees mirrors the first."""
    from em_export import _fill
    from scipy.ndimage import distance_transform_edt
    fe = R.fe
    r0, r1 = D.ROTOR_ID / 2, D.ROTOR_OD / 2
    r = r0 + (np.arange(n) + 0.5) / n * (r1 - r0)
    deg = (np.arange(n) + 0.5) / n * 45.0
    half = deg < 22.5
    tri, a, b = np.full((n, half.sum()), -1, np.int64), np.zeros((n, half.sum())), np.zeros((n, half.sum()))
    _fill(fe.P, fe.T, np.nonzero(fe.body == 1)[0], r, np.radians(deg[half]), tri, a, b)
    hit = tri >= 0
    l = 1 - a - b
    w = np.stack([l * (2 * l - 1), a * (2 * a - 1), b * (2 * b - 1), 4 * l * a, 4 * a * b, 4 * b * l], -1)
    U = u.reshape(-1, 2)
    e = fe.P / np.hypot(*fe.P.T)[:, None]
    v = np.stack([S[:, 3], (U * e).sum(1) * 1e3, (U[:, 1] * e[:, 0] - U[:, 0] * e[:, 1]) * 1e3], 1)
    out = np.where(hit[..., None], (v[fe.T[np.maximum(tri, 0)]] * w[..., None]).sum(2), 0.0)
    i, j = distance_transform_edt(~hit, return_distances=False, return_indices=True)
    out = out[i, j]
    m = out[:, ::-1].copy()
    m[..., 2] *= -1
    return np.concatenate([out, m], 1)


def tensor_raster(R, S, n=512):
    """[radius][angle][sxx, syy, sxy] MPa in the rotor's frame, 0 to 45 degrees: the half beyond the q axis is the mirror
    image, tensor and all."""
    out = np.zeros((n, n, 3))
    for k in range(3):                                            # the scalar raster, one component at a time
        out[..., k] = raster(R, np.zeros(2 * R.fe.n), np.c_[np.zeros((R.fe.n, 3)), S[:, k]], n)[..., 0]
    h = n // 2
    a = radians(45.0)                                             # twice the q axis' angle
    M = np.array([[cos(a), sin(a)], [sin(a), -cos(a)]])
    t = out[:, h:]
    s = np.stack([np.stack([t[..., 0], t[..., 2]], -1), np.stack([t[..., 2], t[..., 1]], -1)], -2)
    s = M @ s @ M.T
    out[:, h:] = np.stack([s[..., 0, 0], s[..., 1, 1], s[..., 0, 1]], -1)
    return out


def by_speed(R, fit, rpms):
    """Real solutions over the speed, and how far the blend fit + (n / 18000)^2 (full - fit) is from them."""
    a, b = R.run(0.0, fit), R.run(float(D.MAX_RPM), fit)
    vm = lambda s: np.sqrt(s[:, 0] ** 2 - s[:, 0] * s[:, 1] + s[:, 1] ** 2 + 3 * s[:, 2] ** 2)
    steel = np.array(sorted(R.fe.node[1].values()))
    rows = []
    for n in rpms:
        u, s, o = R.run(float(n), fit)
        q = vm(a[1] + (n / D.MAX_RPM) ** 2 * (b[1] - a[1]))
        d = np.abs(q - s[:, 3])[steel]
        rows.append(dict(rpm=float(n), **{k: o["peak"][k]["von_mises"] for k in ("bridge", "post", "hole", "bore")}, highest=o["peak"]["all"]["von_mises"],
                         fit_pressure=o["fit_pressure"], fit_touching=o["fit_nodes"] / o["fit_of"], rim_growth_um=1e3 * o["rim_growth"],
                         blend_error_MPa=float(d.max()), blend_error_at_peak_MPa=float(q[steel].max() - s[steel, 3].max())))
    return rows


def first_gap(R, fit, lo=6000.0, hi=40000.0):
    """The speed at which the first piece of the bore leaves the shaft."""
    for _ in range(12):
        mid = 0.5 * (lo + hi)
        o = R.run(mid, fit)[2]
        lo, hi = (mid, hi) if o["fit_nodes"] == o["fit_of"] else (lo, mid)
    return 0.5 * (lo + hi)


def lift_off(R, fit, lo=6000.0, hi=40000.0):
    """The speed at which the bore lets go of the shaft everywhere: the fit's force on the bore has gone to zero."""
    for _ in range(12):
        mid = 0.5 * (lo + hi)
        if R.run(mid, fit)[2]["fit_pressure"] > 1e-3:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def export(bridge=None, post=None, f=0.8, folder=GEN):
    """stress.bin, stress_18000.bin, stress.json."""
    from em_export import dump
    R = Rotor(f, 0.13)
    fe = R.fe
    folder.mkdir(parents=True, exist_ok=True)
    over = D.MAX_RPM * D.OVERSPEED
    res = {}
    for name, rpm, fit in (("spin", D.MAX_RPM, None), ("spin_over", over, None), ("fit", 0, FIT), ("run", D.MAX_RPM, FIT), ("run_over", over, FIT)):
        res[name] = R.run(rpm, fit)
    x = raster(R, *res["run"][:2])
    x.astype("<f2").tofile(folder / "stress_18000.bin")
    for name, k in (("stress_t_fit.bin", "fit"), ("stress_t_18000.bin", "run")):
        tensor_raster(R, res[k][1]).astype("<f2").tofile(folder / name)
    rows = by_speed(R, FIT, np.arange(0, 21601, 1200))
    gap1 = first_gap(R, FIT)
    keep = fe.body != 3
    ids, inv = np.unique(np.concatenate([fe.T[keep][:, [0, 3, 5]], fe.T[keep][:, [3, 1, 4]], fe.T[keep][:, [5, 4, 2]], fe.T[keep][:, [3, 4, 5]]]),
                         return_inverse=True)
    reg = np.tile(fe.body[keep], 4).astype(np.uint8)
    with open(folder / "stress.bin", "wb") as h:
        h.write(b"ESTR" + struct.pack("<IIII", 1, len(ids), len(reg), 2))
        h.write(fe.P[ids].astype("<f4").tobytes())
        h.write(inv.reshape(-1, 3).astype("<u4").tobytes())
        h.write(reg.tobytes() + b"\0" * (-len(reg) % 4))
        for k in ("spin", "fit"):
            u, S, _ = res[k]
            h.write(u.reshape(-1, 2)[ids].astype("<f4").tobytes())
            h.write(S[ids].astype("<f4").tobytes())
    hand = R.section_forces(D.MAX_RPM)
    lo = lift_off(R, FIT)
    peak = lambda k: res[k][2]["peak"]
    worst = lambda k: max(peak(k)["all"]["von_mises"], 1e-9)
    growth = lambda k: 1e3 * res[k][2]["rim_growth"]
    out = dict(
        what="the rotor sheet at speed: linear-elastic plane stress, second-order finite elements, magnets in one-sided contact",
        speed_rpm=D.MAX_RPM, overspeed_rpm=over, tip_speed_m_s=pi * D.ROTOR_OD / 1e3 * D.MAX_RPM / 60,
        peak_MPa={k: v["von_mises"] for k, v in peak("run").items()}, peak_at_mm={k: [v["x"], v["y"]] for k, v in peak("run").items()},
        peak_overspeed_MPa={k: v["von_mises"] for k, v in peak("run_over").items()},
        spin_only=dict(peak_MPa={k: v["von_mises"] for k, v in peak("spin").items()}, peak_overspeed_MPa={k: v["von_mises"] for k, v in peak("spin_over").items()},
                       note="these go with the speed squared exactly"),
        press_fit_only=dict(peak_MPa={k: v["von_mises"] for k, v in peak("fit").items()}, pressure_MPa=res["fit"][2]["fit_pressure"]),
        yield_MPa=dict(minimum=YIELD_MIN, typical=YIELD_TYP, tensile=TENSILE, source=YIELD_SOURCE, kind="published"),
        assumptions=dict(
            tr=[f"gerilme: sac esnek, düzlem gerilme; 18.000 d/dk'da en çok {worst('run'):.0f} MPa. Sınır {YIELD_MIN:.0f} MPa, oda sıcaklığında sacın kalıcı uzamaya başladığı en düşük değerdir, koptuğu değer değil ({TENSILE:.0f})",
                "rotorun ısısı bu sınırda yok: benzer saclar 120 °C'de sınırlarının %7-17'sini yitiriyor (Materials 2024, 17, 1936), bizim rotorumuz son hızda daha da ısınır",
                f"1,2 kat hızda köprü oda sıcaklığında bile sınırdadır ({peak('run_over')['bridge']['von_mises']:.0f} MPa): aşırı hız deneyi için pay yok"],
            en=[f"stress: the sheet elastic, plane stress; {worst('run'):.0f} MPa at most at 18,000 rpm. The limit, {YIELD_MIN:.0f} MPa, is the least at which the sheet starts to stretch for good at room temperature, not where it breaks ({TENSILE:.0f})",
                "the rotor's heat is not in that limit: sheets of the kind lose 7 to 17 % of theirs by 120 °C (Materials 2024, 17, 1936), and our rotor gets hotter still at top speed",
                f"at 1.2 times the speed the bridge stands at the limit even at room temperature ({peak('run_over')['bridge']['von_mises']:.0f} MPa): nothing left for an overspeed test"]),
        safety=dict(at_max_speed=YIELD_MIN / worst("run"), at_overspeed=YIELD_MIN / worst("run_over"),
                    bridge_at_max_speed=YIELD_MIN / peak("run")["bridge"]["von_mises"], bridge_at_overspeed=YIELD_MIN / peak("run_over")["bridge"]["von_mises"],
                    against="the minimum yield strength, peak of the elastic field"),
        rim_growth_um=growth("run"), rim_growth_overspeed_um=growth("run_over"), rim_growth_by_the_fit_um=growth("fit"),
        gap_closes_pct=100 * res["run"][2]["rim_growth"] / D.AIR_GAP,
        by_rpm=rows,
        blend=dict(formula="s(n) = fit + (n / 18000)^2 (full - fit), component by component, von Mises afterwards", files=["stress_t_fit.bin", "stress_t_18000.bin"],
                   valid_to_rpm=gap1, largest_error_below_MPa=max(r["blend_error_MPa"] for r in rows if r["rpm"] < gap1),
                   why=dict(en="linear as long as the whole bore stays on the shaft and the magnets touch where they touch at 18,000 rpm; past valid_to_rpm the bore "
                               "begins to leave the shaft and the fit's part fades", tr="Delik bütünüyle mile bastığı ve mıknatıslar 18.000 d/dk'daki yerlerinden dokunduğu sürece "
                               "doğrusaldır; valid_to_rpm üstünde delik milden ayrılmaya başlar ve geçmenin payı söner")),
        fit=dict(choice=FIT_TEXT, diametral_interference_um=FIT * 1e3, allowed_um=[56.0, 76.0], pressure_at_rest_MPa=res["fit"][2]["fit_pressure"], pressure_at_max_speed_MPa=res["run"][2]["fit_pressure"],
                 pressure_at_overspeed_MPa=res["run_over"][2]["fit_pressure"], lift_off_rpm=lo,
                 torque_capacity_at_max_speed_Nm=0.12 * res["run"][2]["fit_pressure"] * 1e6 * pi * (D.ROTOR_ID / 1e3) ** 2 / 2 * D.STACK_L / 1e3 * D.STACK_FACTOR,
                 friction=dict(value=0.12, kind="assumed")),
        hand_calculation=dict(**hand, text="pole piece and magnet times radius times omega squared, over half the post and the bridge's share"),
        geometry={k: L.ROTOR[k] for k in ("bridge", "post", "bar_r", "post_r", "mag_w", "mag_t")}, mesh=R.mesh.quality(),
        materials=dict(sheet=dict(E_GPa=STEEL["E"] / 1e3, nu=STEEL["nu"], density=7600, kind="assumed (density published)"),
                       magnet=dict(E_GPa=MAGNET["E"] / 1e3, nu=MAGNET["nu"], density=7550, kind="assumed")),
        raster=dict(file="stress_18000.bin", type="float16 little endian", layout=[512, 512, 3], values=["von Mises MPa", "u_r um", "u_theta um"],
                    r_mm=[D.ROTOR_ID / 2, D.ROTOR_OD / 2], angle_deg=[0, 45], state="spin and press fit together at 18,000 rpm"),
        kind=dict(peak_MPa="computed", peak_overspeed_MPa="computed", spin_only="computed", press_fit_only="computed", safety="computed", rim_growth_um="computed",
                  fit="computed (interference chosen by us)", by_rpm="computed", blend="computed", hand_calculation="computed", bridge_curve="computed", post_curve="computed"))
    if bridge:
        out["bridge_curve"] = [dict(bridge_mm=b["change"]["bridge"], torque_Nm=b["torque_Nm"], psi_m_Wb=b["psi_m_Wb"], stress_max_speed_MPa=b["stress_max"]["bridge"],
                                    stress_overspeed_MPa=b["stress_over"]["bridge"], post_overspeed_MPa=b["stress_over"]["post"]) for b in bridge]
        out["bridge_chosen_mm"] = L.ROTOR["bridge"]
        out["curves_note"] = dict(en="the spin alone, without the press fit (at overspeed the fit adds about 10 MPa in the bridge); torque of a single slice at 500 A, each point at its own best angle",
                                  tr="yalnız dönme, sıkı geçme hariç (aşırı hızda geçme köprüye yaklaşık 10 MPa ekler); tork tek dilimin, 500 A'da, her nokta kendi en iyi açısında")
    if post:
        out["post_curve"] = [dict(post_mm=b["change"]["post"], torque_Nm=b["torque_Nm"], psi_m_Wb=b["psi_m_Wb"], stress_max_speed_MPa=b["stress_max"]["post"],
                                  stress_overspeed_MPa=b["stress_over"]["post"], bridge_overspeed_MPa=b["stress_over"]["bridge"]) for b in post]
        out["post_chosen_mm"] = L.ROTOR["post"]
    dump(folder / "stress.json", out)
    return out


def read(folder=GEN):
    """stress.bin back: xy, tri, region, and (u, s) of the spin and of the fit."""
    b = (Path(folder) / "stress.bin").read_bytes()
    assert b[:4] == b"ESTR"
    ver, nv, nt, parts = struct.unpack_from("<IIII", b, 4)
    o = 20
    xy = np.frombuffer(b, "<f4", nv * 2, o).reshape(-1, 2)
    o += nv * 8
    tri = np.frombuffer(b, "<u4", nt * 3, o).reshape(-1, 3)
    o += nt * 12
    reg = np.frombuffer(b, "u1", nt, o)
    o += nt + (-nt % 4)
    out = []
    for _ in range(parts):
        u = np.frombuffer(b, "<f4", nv * 2, o).reshape(-1, 2)
        o += nv * 8
        s = np.frombuffer(b, "<f4", nv * 4, o).reshape(-1, 4)
        o += nv * 16
        out.append((u, s))
    return xy, tri, reg, out


if __name__ == "__main__":
    if "--export" in sys.argv:
        o = export()
        print(json.dumps({k: o[k] for k in ("peak_MPa", "peak_overspeed_MPa", "safety", "rim_growth_um", "fit", "hand_calculation")}, indent=1))
        sys.exit()
    t = time.time()
    R = Rotor()
    print(R.mesh.quality(), round(time.time() - t, 1), "s")
    for rpm, fit in ((18000, None), (21600, None), (0, FIT), (18000, FIT), (21600, FIT)):
        t = time.time()
        u, S, o = R.run(rpm, fit)
        print(rpm, fit, {k: (round(v["von_mises"]), round(v["x"], 1), round(v["y"], 1)) for k, v in o["peak"].items()},
              {k: (round(v, 4) if isinstance(v, float) else v) for k, v in o.items() if k not in ("peak", "rpm")}, round(time.time() - t, 1), "s")
    print("by hand", R.section_forces(18000))
