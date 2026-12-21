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
  * The magnet is not glued as far as the strength goes: it can press on the pocket's walls and on the shoulder at its
    outer end, never pull, and it slides without friction. Which nodes touch is found by iteration (active set).
  * The shaft is pressed in with the diametral interference FIT; it too can only press. With the speed the bore grows
    away from the shaft; the solution shows when the fit lets go.

WHAT SCALES  stress and displacement of the spin alone go with the speed squared, exactly, because the magnet's contact
has no clearance to close (the same nodes touch at every speed). The press fit's part is the other way round: constant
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
  stress.json       the numbers, each marked computed, assumed or published.
"""
import json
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

GEN = Path(__file__).resolve().parents[2] / "assets" / "motor" / "gen"
STEEL = dict(E=200e3, nu=0.29, rho=7600e-12)                      # N, mm, t: MPa, t/mm3
MAGNET = dict(E=160e3, nu=0.24, rho=7550e-12)
SHAFT = dict(E=206e3, nu=0.29, rho=7850e-12)
FIT = 0.080                                                       # diametral interference, mm (see fit() below)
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
        on = np.ones(len(touch), bool)
        s = self.K.diagonal().mean()                              # scaled so that the saddle point stays well conditioned
        for it in range(60):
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
            on = new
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
            shoulder = abs(s - s1) < 2e-3
            if min(s - s0, r["mag_s"] + r["mag_w"] - s) < r["mag_edge"] and not (shoulder and t < 0):
                continue                                          # the magnet's broken edges do not touch
            if abs(t - nt) < 2e-3:
                self.touch_mag.append((N2[k], N1[k], tuple(nrm), 0.0))       # the pole piece's wall
            elif abs(t + nt) < 2e-3:
                self.touch_mag.append((N2[k], N1[k], tuple(-nrm), 0.0))      # the inner wall
            elif abs(s - s1) < 2e-3:
                self.touch_mag.append((N2[k], N1[k], tuple(leg), 0.0))       # the shoulder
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
        F = fc[0] + fm[0]                                         # along the d axis, N per mm of stack
        # it is held along x by half the post in tension and by the bridge, which leans phi off the tangent
        area = r["post"] / 2 + r["bridge"] * sin(radians(phi))
        return dict(force_N_per_mm=float(F), cap_mm2=cap.area, magnet_mm2=mag.area, mean_MPa=float(F / area),
                    section_mm=area)


if __name__ == "__main__":
    t = time.time()
    R = Rotor()
    print(R.mesh.quality(), round(time.time() - t, 1), "s")
    for rpm, fit in ((18000, None), (21600, None), (0, FIT), (18000, FIT), (21600, FIT)):
        t = time.time()
        u, S, o = R.run(rpm, fit)
        print(rpm, fit, {k: (round(v["von_mises"]), round(v["x"], 1), round(v["y"], 1)) for k, v in o["peak"].items()},
              {k: (round(v, 4) if isinstance(v, float) else v) for k, v in o.items() if k not in ("peak", "rpm")}, round(time.time() - t, 1), "s")
    print("by hand", R.section_forces(18000))
