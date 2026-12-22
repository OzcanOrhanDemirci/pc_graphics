"""Scene "motor": how far the solvers can be trusted. Runs the checks an engineer would ask for and writes
docs/motor/dogrulama.json, which the scene shows as it is.

    python tools/motor/verify.py                 all checks that need no stored states, then the file
    python tools/motor/verify.py spm tube ...    only those named

Rule of this file: a check is never tuned to pass. Where we differ from a measurement the difference stands there, with
its likely causes.

  spm       the field of a slotless surface-magnet machine against the exact series solution (Zhu and Howe 1993)
  tube      a current in a saturated steel tube against the exact field: Newton, the B-H curve, its slope beyond the data
  prius     the 2004 Toyota Prius motor against the torque Oak Ridge measured on it (em_prius.py)
  motor     our motor: the torque routes against one another, other meshes, a calculation by hand
  disc      a spinning ring against the closed formula, for the stress solver
  sheet     the rotor sheet on three meshes, and by hand
"""
import json
import sys
import time
from math import pi, radians, sin, sqrt
from pathlib import Path

import numpy as np

import dims as D
import em_fem as E
import em_mesh as M
import field as F
import lamination as L
from em_export import dump

OUT = Path(__file__).resolve().parents[2] / "docs" / "motor" / "dogrulama.json"
MU0 = E.MU0


def entry(id, tr, en, value, reference, unit, error_pct, ref_kind, source, expl_tr, expl_en, **more):
    """One check. value: ours (computed); reference: what it is held against, and of what kind (exact, published
    measurement, computed another way, calculated by hand)."""
    return dict(id=id, name=dict(tr=tr, en=en), value=value, value_kind="computed", reference=reference, reference_kind=ref_kind,
                unit=unit, error_pct=error_pct, source=source, text=dict(tr=expl_tr, en=expl_en), **more)


# ------------------------------------------------------------------------------------------- the field: exact solutions
def zhu_howe(theta, r, p, Rr, Rm, Rs, Br, mur, nmax=400):
    """Radial and tangential flux density in the air gap of a slotless machine with radially magnetised surface
    magnets of full pole width on an inner rotor, iron infinitely permeable. Z. Q. Zhu, D. Howe, E. Bolte and
    B. Ackermann, IEEE Trans. Magn. 29(1), 124-135, 1993."""
    br, bt = np.zeros_like(theta), np.zeros_like(theta)
    for n in range(1, 2 * nmax, 2):
        m = n * p
        Mn = 2 * Br / MU0 * sin(n * pi / 2) / (n * pi / 2)
        a = (m - 1) + 2 * (Rr / Rm) ** (m + 1) - (m + 1) * (Rr / Rm) ** (2 * m)
        d = (mur + 1) / mur * (1 - (Rr / Rs) ** (2 * m)) - (mur - 1) / mur * ((Rm / Rs) ** (2 * m) - (Rr / Rm) ** (2 * m))
        c = MU0 * Mn / mur * m / (m * m - 1) * a / d
        u, v = (r / Rs) ** (m - 1) * (Rm / Rs) ** (m + 1), (Rm / r) ** (m + 1)
        br += c * (u + v) * np.cos(m * theta)
        bt += c * (v - u) * np.sin(m * theta)
    return br, bt


def spm():
    p, Rr, Rm, Rs, Br, mur = 4, 30.0, 35.0, 36.0, 1.2, 1.05
    half, ra, rb = 180.0 / p / 2, 35.35, 35.65
    sz = M.Size(3.0).add(M.arc_line(Rm, 0, half), 0.25).add(M.arc_line(ra, 0, half), 0.25)
    mr = M.mirror(M.make([M.wedge(12, ra, 0, half).exterior, M.arc_line(Rr, 0, half), M.arc_line(Rm, 0, half)],
                         [(M.wedge(12, Rr, 0, half), 1), (M.wedge(Rr, Rm, 0, half), 2), (M.wedge(Rm, ra, 0, half), 3)], sz), 0.0)
    sz = M.Size(3.0).add(M.arc_line(Rs, 0, half), 0.25).add(M.arc_line(rb, 0, half), 0.25)
    ms = M.mirror(M.make([M.wedge(rb, 45, 0, half).exterior, M.arc_line(Rs, 0, half)],
                         [(M.wedge(rb, Rs, 0, half), 1), (M.wedge(Rs, 45, 0, half), 2)], sz), 0.0)
    iron, air = dict(kind="linear", nu=E.NU0 * 1e-7), dict(kind="linear")
    mag = dict(kind="linear", nu=E.NU0 / mur, m=lambda x: x / np.linalg.norm(x, axis=-1, keepdims=True) * Br / (MU0 * mur))
    S, R = E.Side(ms, 2 * half, -half, rb, 45.0), E.Side(mr, 2 * half, -half, ra, 12.0)
    K = E.Machine(S, R, lambda s, i: {("r", 1): iron, ("r", 2): mag, ("s", 2): iron}.get((s, i), air), p, 100.0)
    u = K.solve(0.0, np.zeros(K.n), tol=1e-6)
    th = np.linspace(-half, half, 1441)
    t = np.radians(th)
    a, b = K.coefficients(u, 0.0)
    r, n = 35.5e-3, K.orders
    d = np.log(K.rb / K.ra)
    c = a * np.sinh(n * np.log(K.rb / r)) / np.sinh(n * d) + b * np.sinh(n * np.log(r / K.ra)) / np.sinh(n * d)
    br = ((-1j * n * np.exp(-1j * np.outer(t, n))) @ c).real / r
    ref, _ = zhu_howe(t, 35.5, p, Rr, Rm, Rs, Br, mur)
    b1, r1 = (float(2 * np.trapezoid(x * np.cos(p * t), t) / (2 * radians(half))) for x in (br, ref))
    inner = np.abs(th) < 0.9 * half
    rms = float(np.sqrt(np.mean((br - ref)[inner] ** 2) / np.mean(ref[inner] ** 2)))
    return entry("spm", "Oluksuz yüzey mıknatıslı makine", "Slotless surface-magnet machine", b1, r1, "T", 100 * (b1 / r1 - 1), "exact solution",
                 "Zhu, Howe, Bolte, Ackermann, IEEE Trans. Magn. 29(1), 124-135, 1993, https://doi.org/10.1109/20.195557",
                 f"Kâğıt üstünde kesin çözümü olan bir makinede hava aralığı alanının temel bileşeni; bütün eğri boyunca fark %{max(100 * rms, 0.01):.2f}'in altında".replace(".", ","),
                 f"The air-gap field's fundamental in a machine whose exact solution is known; along the whole curve the difference stays under {max(100 * rms, 0.01):.2f} %",
                 curve=dict(angle_deg=th[::16], ours_T=br[::16], exact_T=ref[::16]))


def tube():
    """2000 A in the axis of a steel tube, radii 10 to 30 mm: H = I / (2 pi r) exactly, whatever the steel does. What is
    compared is the flux in the tube, the integral of B(H(r)) over r, saturated inside (31.8 kA/m), less so outside."""
    from scipy.integrate import quad
    st, I = E.Steel(F.NO27_H, F.NO27_J, 1.0), 2000.0
    r0, r1, r2 = 5.0, 10.0, 30.0
    exact_B = lambda r: np.interp(I / (2 * pi * r), st.tabH, np.arange(len(st.tabH)) * st.DB)
    ref = quad(lambda r: exact_B(r * 1e-3), r1, r2, epsabs=1e-10, limit=400)[0] * 1e-3
    # a 45 degree sector, no antiperiodicity needed: the solver's own element routines on one mesh
    m = M.make([M.wedge(r0, r2, 0, 22.5).exterior, M.arc_line(r1, 0, 22.5)], [(M.wedge(r0, r1, 0, 22.5), 1), (M.wedge(r1, r2, 0, 22.5), 2)],
               M.Size(1.2).add(M.arc_line(r1, 0, 22.5), 0.5))
    P = m.P * 1e-3
    _, gx, gy, w, _ = E.geometry(P, m.T)
    r = np.hypot(*m.P.T)
    dof = np.full(len(P), -1)
    free = np.abs(r - r2) > 1e-4
    dof[free] = np.arange(free.sum())
    n = int(free.sum())
    import scipy.sparse as sp
    import scipy.sparse.linalg as spl
    # the inner circle carries the whole current: a uniform tangential H there, load I / (2 pi) per radian
    F0 = np.zeros(len(P))
    on = np.abs(r - r0) < 1e-4
    T = m.T
    for a, k, b in ((0, 3, 1), (1, 4, 2), (2, 5, 0)):
        for e in T[on[T[:, a]] & on[T[:, k]] & on[T[:, b]]]:
            i, j, c = e[a], e[b], e[k]
            dt = abs(np.arctan2(P[i, 1], P[i, 0]) - np.arctan2(P[j, 1], P[j, 0]))
            for q, f in ((i, 1 / 6), (c, 4 / 6), (j, 1 / 6)):
                F0[q] += I / (2 * pi) * dt * f
    A = np.zeros(len(P))
    air, iron = np.nonzero(m.R == 1)[0], np.nonzero(m.R == 2)[0]
    k = E.NU0 * (np.einsum("eq,eqi,eqj->eij", w[air], gx[air], gx[air]) + np.einsum("eq,eqi,eqj->eij", w[air], gy[air], gy[air]))
    ij = lambda t: (np.repeat(dof[T[t]], 6, 1).ravel(), np.tile(dof[T[t]], (1, 6)).ravel())
    (i0, j0), (i1, j1) = ij(air), ij(iron)
    for it in range(80):
        data, res = np.zeros(len(i1)), np.zeros(n)
        pos = np.arange(len(i1)).reshape(-1, 6, 6)
        E._steel(A, T[iron].astype(np.int64), gx[iron], gy[iron], w[iron], st.tabH, st.tabD, st.DB, dof, np.ones(len(P)), pos, data, res)
        np.add.at(res, dof[T[air]].ravel()[dof[T[air]].ravel() >= 0], np.einsum("eij,ej->ei", k, A[T[air]]).ravel()[dof[T[air]].ravel() >= 0])
        res -= F0[free]
        o0, o1 = (i0 >= 0) & (j0 >= 0), (i1 >= 0) & (j1 >= 0)
        K = sp.csc_matrix((np.r_[k.ravel()[o0], data[o1]], (np.r_[i0[o0], i1[o1]], np.r_[j0[o0], j1[o1]])), shape=(n, n))
        du = spl.spsolve(K, -res)
        A[free] += du * (1.0 if it > 6 else 0.5)
        if np.abs(du).max() < 1e-13:
            break
    at = np.abs(r - r1) < 1e-4
    val = float(A[at].mean())
    return entry("tube", "Doymuş çelik boru", "Saturated steel tube", 1e3 * val, 1e3 * ref, "mWb/m", 100 * (val / ref - 1), "exact solution",
                 "Ampère: H = I / 2πr", "Eksenindeki 2000 A ile doyuma giren bir borunun akısı: çeliğin eğrisini ve doymanın çözümünü sınar",
                 "The flux of a tube driven into saturation by 2000 A in its axis: tests the steel's curve and the nonlinear solution", iterations=it + 1,
                 B_inner_T=float(exact_B(r1 * 1e-3)), B_outer_T=float(exact_B(r2 * 1e-3)))


# ---------------------------------------------------------------------------------------------------------- our motor
def motor():
    """From the stored states of 500 A at the best angle."""
    import em_night as W
    best = (W.store("best") or {}).get("500")
    d = F.load_point(500, best) if best else None
    if d is None:
        return []
    out = []
    T, ark, lam = d["T"], d["arkkio"], d["Tdq"]
    dev = 100 * float(np.abs(ark[:, 1] / T - 1).max())
    out.append(entry("route_stress", "Tork: enerjiden ve gerilme integralinden", "Torque: from the energy and from the stress integral",
                     float(T.mean()), float(ark.mean()), "Nm", 100 * float(T.mean() / ark.mean() - 1), "computed another way",
                     "Arkkio 1987, https://urn.fi/urn:nbn:fi:tkk-001267",
                     f"Aralıktaki enerjinin türevi ile Arkkio'nun hacim integrali; otuz rotor konumunda en büyük fark % {dev:.3f}".replace(".", ","),
                     f"The derivative of the gap's energy against Arkkio's volume integral; largest difference over thirty rotor positions {dev:.3f} %"))
    out.append(entry("route_linkage", "Tork: alandan ve sargının akısından", "Torque: from the field and from the winding's flux",
                     float(T.mean()), float(lam.mean()), "Nm", 100 * float(T.mean() / lam.mean() - 1), "computed another way",
                     "Enerji korunumu: ortalama tork = (3/2) p (ψd iq - ψq id)",
                     "Bir çevrim boyunca hava aralığından geçen güç, sargıya giren güce eşit olmalı; iki sayı çözümün başka yerlerinden gelir",
                     "Over a cycle the power through the air gap must equal the power into the winding; the two numbers come from different places of the solution"))
    # the co-energy's slope at frozen currents, at one position
    m = F.Motor(1.0)
    th, h = 4.0, 0.05
    i, _ = m.currents(th, 500, best)
    f = m.load(i)
    u0, r0 = m.solve(th, 500, best, u0=d["u"][8].astype(float))
    w = [m.M.coenergy(m.M.solve(th + s * h, f, u0=u0), th + s * h, f) for s in (-1, 1)]
    Tc = float((w[1] - w[0]) / (2 * radians(h)))
    out.append(entry("route_coenergy", "Tork: koenerjinin eğimi", "Torque: the slope of the co-energy", r0["T"], Tc, "Nm", 100 * (r0["T"] / Tc - 1),
                     "computed another way", "Sanal iş ilkesi", "Akımlar dondurulup rotor 0,1° döndürüldüğünde depolanan koenerjinin değişimi, tek bir konumda",
                     "Change of the stored co-energy when the rotor turns 0.1 degree at frozen currents, at one position"))
    # other meshes
    fs = [f for f in (1.6, 1.25, 1.0, 0.8, 0.65) if F.load_point(500, best, f) is not None]
    if len(fs) > 1:
        v = {f: float(F.load_point(500, best, f)["T"].mean()) for f in fs}
        fine = min(fs)
        out.append(entry("mesh", "Tork: ağ sıklığı", "Torque: mesh density", v[1.0], v[fine], "Nm", 100 * (v[1.0] / v[fine] - 1), "computed another way",
                         f"ağ boyutu çarpanı {', '.join(map(str, fs))}", "Aynı nokta daha seyrek ve daha sık ağlarda: sayı ağdan bağımsız olmalı",
                         "The same point on coarser and finer meshes: the number must not depend on the mesh", table=[dict(size=f, torque_Nm=v[f]) for f in fs]))
    out += by_hand(d)
    return out


def by_hand(d):
    """Two numbers a designer gets on paper."""
    r = L.ROTOR
    out = []
    # the no-load flux: magnet's load line against the gap, bridges and post taken as saturated leaks
    Bs, ks = 2.0, D.STACK_FACTOR
    w, t = 2 * r["mag_w"], r["mag_t"]
    leak = Bs * ks * (r["post"] + 2 * r["bridge"])
    Pm, Rg = w / (t / F.MAGNET_MUR + 2 * r["glue"]), (F.RO + F.RS) / 2
    so, g, tau = D.SLOT_OPEN_W, D.AIR_GAP, 2 * pi * F.RS / D.SLOTS
    kc = tau / (tau - so * (so / g) / (5 + so / g))                                 # Carter's factor
    arc = radians(2 * r["bar_phi0"]) * Rg
    phi = (F.MAGNET_BR * w * t / F.MAGNET_MUR / (t / F.MAGNET_MUR + 2 * r["glue"]) - leak) / (1 + Pm * g * kc / arc)
    B = phi / arc
    B1 = 4 / pi * B * sin(radians(2 * r["bar_phi0"]) * F.P2 / 2)
    kw = 0.9659
    N = 24
    psi = N * kw * B1 * 2 * Rg * 1e-3 * D.STACK_L * 1e-3 / F.P2
    z = F.load_point(0, 0)
    if z is not None:
        v = float(z["ld"].mean())
        out.append(entry("hand_flux", "Mıknatıs akısı, elle", "Magnet flux, by hand", v, psi, "Wb", 100 * (v / psi - 1), "calculated by hand",
                         "Mıknatısın yük doğrusu, Carter katsayısı, köprüler 2,0 T'da doymuş kaçak", "Kâğıt üstünde mıknatıs devresi; demirin kendi direncini saymaz, bu yüzden biraz yüksek çıkar",
                         "The magnet circuit on paper; it leaves out the iron's own reluctance, so it comes out a little high"))
    # the torque: electric loading times the flux the teeth can carry
    A = D.SLOTS * D.LAYERS * D.I_MAX_RMS / D.PARALLEL / (2 * pi * F.RS * 1e-3)
    tooth = 2 * (D.SLOT_TOP_R * sin(pi / D.SLOTS) - D.SLOT_W / 2)
    Bg = 1.95 * ks * tooth / tau
    lq = N * kw * Bg * 2 * Rg * 1e-3 * D.STACK_L * 1e-3 / F.P2
    Th = 1.5 * F.P2 * lq * D.I_MAX_RMS * sqrt(2) * sin(radians(float(d["gamma"])))
    v = float(d["T"].mean())
    out.append(entry("hand_torque", "Tork, elle", "Torque, by hand", v, Th, "Nm", 100 * (v / Th - 1), "calculated by hand",
                     "Elektrik yüklemesi x dişlerin taşıyabildiği akı", f"Çevrede {A / 1e3:.0f} kA/m akım ile dişler 1,95 T'dayken aralıktan geçen akının çarpımı; kabaca aynı yerde olmalı",
                     f"{A / 1e3:.0f} kA/m of current round the bore times the flux that passes when the teeth stand at 1.95 T; it should land in the same place", electric_loading_kA_m=A / 1e3))
    return out


# ------------------------------------------------------------------------------------------------------------- strength
def disc():
    """A ring of the rotor's size, 48 to 146.4 mm, spinning at 18,000 rpm: Timoshenko's formula for its bore."""
    import stress as S
    a, b, nu = D.ROTOR_ID / 2, D.ROTOR_OD / 2, S.STEEL["nu"]
    m = M.make([M.wedge(a, b, 0, 22.5).exterior], [(M.wedge(a, b, 0, 22.5), 1)], M.Size(2.0).add(M.arc_line(a, 0, 22.5), 0.8))
    fe = S.Plane(m.P, m.T, m.R, {1: S.STEEL})
    q = np.array([-sin(radians(22.5)), np.cos(radians(22.5))])
    eq = [(i, (0.0, 1.0)) for i, p in enumerate(fe.P) if abs(p[1]) < 2e-5] + [(i, tuple(q)) for i, p in enumerate(fe.P) if abs(p @ q) < 2e-5]
    w = S.omega(D.MAX_RPM)
    u, _, _ = fe.solve(fe.spin * w * w, eq, [])
    s = fe.stress(u)
    i = int(np.argmin(np.abs(np.hypot(*fe.P.T) - a) + np.abs(fe.P[:, 1])))
    v = float(s[i, 1])
    ref = S.STEEL["rho"] * w * w / 4 * ((3 + nu) * b * b + (1 - nu) * a * a)
    ub = float(u[2 * i])
    ref_u = ref * a / S.STEEL["E"]
    return entry("disc", "Dönen halka", "Spinning ring", v, ref, "MPa", 100 * (v / ref - 1), "exact solution", "Timoshenko, Goodier, Theory of Elasticity, art. 32",
                 f"Rotorun boyunda delikli diskin 18.000 d/dk'da delik kenarındaki çevre gerilmesi; delik büyümesi {1e3 * ub:.2f} µm, formül {1e3 * ref_u:.2f} µm".replace(".", ",").replace("18,000", "18.000"),
                 f"Hoop stress at the bore of a plain ring of the rotor's size at 18,000 rpm; bore growth {1e3 * ub:.2f} µm, by the formula {1e3 * ref_u:.2f} µm")


def sheet():
    """The rotor sheet: three meshes, and the pole piece's pull over the steel that holds it."""
    import stress as S
    rows = []
    for f, fine in ((1.4, 0.20), (1.0, 0.15), (0.7, 0.11)):
        R = S.Rotor(f, fine)
        _, _, o = R.run(D.MAX_RPM, None)
        rows.append(dict(size_at_bridge_mm=fine, nodes=len(R.mesh.P), bridge_MPa=o["peak"]["bridge"]["von_mises"], post_MPa=o["peak"]["post"]["von_mises"]))
    a, b = rows[1]["bridge_MPa"], rows[2]["bridge_MPa"]
    out = [entry("sheet_mesh", "Köprüdeki gerilme, yalnız dönüşten: ağ sıklığı", "Stress in the bridge, from the spin alone: mesh density", a, b, "MPa", 100 * (a / b - 1), "computed another way",
                 "üç ağ", "Köprünün dibindeki en büyük gerilme üç ağda aynı kalmalı", "The peak at the bridge's root must stay the same on three meshes", table=rows)]
    # by hand: the mean stress in the post's and the bridge's section against the load, from the solution itself
    h = R.section_forces(D.MAX_RPM)
    u, s, _ = R.run(D.MAX_RPM, None)
    fe, r = R.fe, L.ROTOR
    # force carried across the post at its narrowest, and across the bridge at its middle: integrate the FE stress from
    # the pocket's true edge on
    from shapely.geometry import LineString
    pocket = L._pocket_pair(1e-3)[0]
    free = lambda p, q: next(np.asarray(g.coords) for g in _parts(LineString([p, q]).difference(pocket)) if np.allclose(g.coords[-1], q) or np.allclose(g.coords[0], q))
    x0 = r["apex"] + r["post"] / 2 * np.tan(radians(r["tilt"]))
    cut = free((x0, 6.0), (x0, 0.0))
    y = np.linspace(1e-6, np.abs(cut[:, 1]).max() - 1e-5, 81)
    sx = _sample(fe, s[:, 0], np.c_[np.full(81, x0), y])
    Fp = float(np.trapezoid(sx, y))
    ph = radians(0.5 * (r["bar_phi0"] + r["bar_phi1"]))
    e = np.array([np.cos(ph), sin(ph)])
    cut = free(tuple(62.0 * e), tuple((D.ROTOR_OD / 2 - 1e-4) * e))
    rr = np.linspace(np.hypot(*cut.T).min() + 1e-5, D.ROTOR_OD / 2 - 1e-4, 81)
    pt = rr[:, None] * e
    st = np.stack([_sample(fe, s[:, k], pt) for k in range(3)], 1)
    n = np.array([-sin(ph), np.cos(ph)])
    tx = st[:, 0] * n[0] + st[:, 2] * n[1]
    Fb = float(-np.trapezoid(tx, rr))
    out.append(entry("sheet_hand", "Yarım kutup parçasını tutan kuvvet", "The force that holds half a pole piece", Fp + Fb, h["force_N_per_mm"], "N/mm", 100 * ((Fp + Fb) / h["force_N_per_mm"] - 1),
                     "calculated by hand", "kütle x yarıçap x ω²", "Orta direk ile köprünün kesitlerinde gerilmenin toplamı, kutup parçası ile mıknatısın merkezkaç kuvvetine eşit olmalı",
                     "The stress summed over the post's and the bridge's sections must equal the centrifugal force of pole piece and magnet", post_N_per_mm=Fp, bridge_N_per_mm=Fb))
    return out


def _parts(g):
    return list(getattr(g, "geoms", [g]))


def _sample(fe, v, x):
    """A nodal field of the steel at some points."""
    from matplotlib.tri import LinearTriInterpolator, Triangulation
    t = fe.T[fe.body == 1]
    tri = np.concatenate([t[:, [0, 3, 5]], t[:, [3, 1, 4]], t[:, [5, 4, 2]], t[:, [3, 4, 5]]])
    q = np.asarray(LinearTriInterpolator(Triangulation(fe.P[:, 0], fe.P[:, 1], tri), v)(x[:, 0], x[:, 1]).filled(np.nan))
    if np.isnan(q).any():                                     # a point a hair outside the chord of a curved edge
        near = np.unique(t)
        for i in np.nonzero(np.isnan(q))[0]:
            q[i] = v[near[np.argmin(np.hypot(*(fe.P[near] - x[i]).T))]]
    return q


# ---------------------------------------------------------------------------------------------------------------- the file
def prius():
    import em_prius
    return em_prius.entries()


CHECKS = dict(spm=spm, tube=tube, prius=prius, motor=motor, disc=disc, sheet=sheet)


def write(names=None, log=print):
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else dict(checks=[])
    have = {c["id"]: c for c in old["checks"]}
    for n in names or CHECKS:
        t = time.time()
        try:
            r = CHECKS[n]()
        except ImportError as e:
            log("check", n, "not there yet:", e)
            continue
        for c in ([r] if isinstance(r, dict) else r):
            have[c["id"]] = c
            log("check", c["id"], round(c["value"], 5), "against", round(c["reference"], 5), c["unit"], "->", round(c["error_pct"], 3), "%", round(time.time() - t, 1), "s")
    order = ["spm", "tube", "prius_peak", "prius_curve", "prius_emf", "route_stress", "route_linkage", "route_coenergy", "mesh", "independent", "hand_flux", "hand_torque",
             "disc", "sheet_mesh", "sheet_hand"]
    rank = {k: i for i, k in enumerate(order)}
    dump(OUT, dict(what=dict(tr="Çözücülerimizin sınandığı sorular; her satırda bizim sayımız, karşılaştırılan sayı ve aradaki fark",
                             en="The questions our solvers were put to; in each row our number, the number it is held against, and the difference"),
                   kinds=dict(value="computed", reference="see reference_kind"), geometry=F.geometry_key(),
                   checks=sorted(have.values(), key=lambda c: rank.get(c["id"], 99))))


def night(stop, log):
    """What the unattended run calls when the sweep is through."""
    for n in CHECKS:
        if stop():
            return
        write([n], log)


if __name__ == "__main__":
    import os
    write(sys.argv[1:] or None)
