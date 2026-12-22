"""Scene "motor": one operating point of our motor in a solver that is not ours.

NGSolve with its mesher Netgen (J. Schoeberl and others, TU Wien, LGPL, https://ngsolve.org, `pip install ngsolve`):
its own mesh, its own elements, its own Newton, the whole machine at once instead of one pole, the gap
meshed through instead of our series, the glue under the magnets as a real layer instead of our smeared one. It gets
from us nothing but a file of plain numbers: the outlines as line segments with the material on either side, the
magnetisation table, the currents.

    python tools/motor/em_independent.py --make <job.json>           (our Python) writes the job and our own answer
    python em_independent.py --solve <job.json> <out.json>           (a Python that has ngsolve)
    python tools/motor/em_independent.py --entry <out.json>          (our Python) the row of dogrulama.json
"""
import json
import sys
import time
from math import cos, pi, radians, sin

STEEL, SHAFT, POCKET, GAP, HOLE, SLOT, MAGNET, COPPER = 1, 2, 3, 4, 5, 6, 10, 100      # region ids; magnets 10.., conductors 100..


def make(path, theta=4.0, I=500.0):
    import numpy as np
    import shapely
    from shapely import affinity
    from shapely.geometry import MultiLineString, box

    import dims as D
    import em_night as W
    import field as F
    import lamination as L
    from winding import belt

    g = W.store("best")["500"]
    tol = 0.002
    turn = lambda p: affinity.rotate(p, theta, origin=(0, 0))
    ring = lambda r: L._circle(r, tol)
    slots = [L._turn(L._slot0(0.03, bore_margin=0.3), D.slot_angle(k)).difference(ring(F.RS)) for k in range(D.SLOTS)]
    pockets = [turn(L.pocket(j, s, 0.03)) for j in range(D.POLES) for s in (1, -1)]
    holes = [turn(L._turn(L._hole0(0.05), j * 45.0)) for j in range(D.POLES)]
    mags = L.magnets()
    bars, cur = [], []
    i, _ = F.Motor.currents(theta, I, g)
    for k in range(D.SLOTS):
        p, s = belt(k)
        for l in range(1, D.LAYERS + 1):
            c = D.layer_radius(l)
            bars.append(L._turn(box(c - D.WIRE_H / 2, -D.WIRE_W / 2, c + D.WIRE_H / 2, D.WIRE_W / 2), D.slot_angle(k)))
            cur.append(s * i[p] / D.PARALLEL / (D.WIRE_W * D.WIRE_H * 1e-6))                 # A/m2
    order = [(b, COPPER + n) for n, b in enumerate(bars)] + [(turn(m["polygon"]), MAGNET + n) for n, m in enumerate(mags)]
    order += [(p, POCKET) for p in pockets] + [(p, HOLE) for p in holes] + [(p, SLOT) for p in slots]
    order += [(ring(F.SHAFT_IN), 0), (ring(D.ROTOR_ID / 2), SHAFT), (ring(F.RO), STEEL), (ring(F.RS), GAP), (ring(D.STATOR_OD / 2), STEEL)]
    net = shapely.unary_union(MultiLineString([q.exterior.coords for q, _ in order]), grid_size=1e-6)
    seg = np.concatenate([np.stack([c[:-1], c[1:]], 1) for c in (np.asarray(x.coords) for x in net.geoms)])
    d = seg[:, 1] - seg[:, 0]
    mid, nrm = seg.mean(1), np.stack([-d[:, 1], d[:, 0]], 1) / np.hypot(*d.T)[:, None]

    def region(x):
        r = np.full(len(x), -1)
        for poly, k in order:
            left = np.nonzero(r < 0)[0]
            r[left[shapely.contains_xy(poly, x[left, 0], x[left, 1])]] = k
        return np.where(r < 0, 0, r)
    left, right = region(mid + 5e-5 * nrm), region(mid - 5e-5 * nrm)
    keep = left != right
    pts, inv = np.unique(np.round(seg[keep].reshape(-1, 2), 6), axis=0, return_inverse=True)
    b = np.r_[np.arange(0, 2.4, 0.02), np.arange(2.4, 4.0, 0.1)]
    st, sh = F.steel_stack, F.steel_solid
    m = F.Motor(1.0)
    _, r = m.solve(theta, I, g)
    json.dump(dict(points=pts.tolist(), segments=np.c_[inv.reshape(-1, 2), left[keep], right[keep]].tolist(), B=b.tolist(),
                   H=st.H(b).tolist(), H_shaft=sh.H(b).tolist(), current_density=cur,
                   magnet=[dict(m=(F.MAGNET_BR * np.array([cos(radians(theta)) * q["dir"][0] - sin(radians(theta)) * q["dir"][1],
                                                          sin(radians(theta)) * q["dir"][0] + cos(radians(theta)) * q["dir"][1]])).tolist()) for q in mags],
                   mur=F.MAGNET_MUR, length_m=D.STACK_L * 1e-3, gap=[F.RO, F.RS], ours=dict(torque_Nm=r["T"], linkage_Wb=r["lam"]),
                   theta=theta, I=I, gamma=g, conductors=[[belt(k)[0], belt(k)[1]] for k in range(D.SLOTS) for _ in range(D.LAYERS)],
                   parallel=D.PARALLEL, bar_mm2=D.WIRE_W * D.WIRE_H), open(path, "w"))
    print("job:", len(pts), "points,", int(keep.sum()), "segments; ours", r["T"], "Nm")


def solve(path, out):
    import ngsolve as ng
    from netgen.geom2d import SplineGeometry
    t0 = time.time()
    J = json.load(open(path))
    geo = SplineGeometry()
    ids = {k: n + 1 for n, k in enumerate(sorted(({s[2] for s in J["segments"]} | {s[3] for s in J["segments"]}) - {0}))}
    p = [geo.AppendPoint(x, y) for x, y in J["points"]]                    # in millimetres: B = 1000 curl A, areas 1e-6 m2
    for a, b, l, r in J["segments"]:
        geo.Append(["line", p[a], p[b]], leftdomain=ids.get(l, 0), rightdomain=ids.get(r, 0), bc="zero" if l == 0 or r == 0 else "in")
    size = {STEEL: 2.5, SHAFT: 4.0, POCKET: 0.3, GAP: 0.4, HOLE: 2.0, SLOT: 0.5}
    for k, n in ids.items():
        geo.SetMaterial(n, f"r{k}")
        geo.SetDomainMaxH(n, size.get(k, 1.0 if k >= COPPER else 1.2))
    mesh = ng.Mesh(geo.GenerateMesh(maxh=4.0, grading=0.25))
    print("mesh", mesh.ne, "triangles", round(time.time() - t0, 1), "s", flush=True)
    nu0 = 1 / (4e-7 * pi)
    V = ng.H1(mesh, order=2, dirichlet="zero")
    print("unknowns", V.ndof, flush=True)
    u, gf = V.TrialFunction(), ng.GridFunction(V)
    gu, mm2 = 1e3 * ng.grad(u), 1e-6
    absB = ng.sqrt(gu * gu + 1e-12)
    table = lambda H: ng.BSpline(2, [0] + list(J["B"]), list(H)).Integrate()
    a = ng.BilinearForm(V, symmetric=True)
    a += ng.Variation(mm2 * table(J["H"])(absB) * ng.dx(f"r{STEEL}"))
    a += ng.Variation(mm2 * table(J["H_shaft"])(absB) * ng.dx(f"r{SHAFT}"))
    a += ng.Variation(mm2 * 0.5 * nu0 * gu * gu * ng.dx(f"r{POCKET}|r{GAP}|r{HOLE}|r{SLOT}|" + "|".join(f"r{k}" for k in ids if k >= COPPER)))
    B = ng.CoefficientFunction((gu[1], -gu[0]))
    for n, q in enumerate(J["magnet"]):
        br = ng.CoefficientFunction(tuple(q["m"]))
        a += ng.Variation(mm2 * nu0 / J["mur"] * (0.5 * B * B - B * br) * ng.dx(f"r{MAGNET + n}"))
    for n, j in enumerate(J["current_density"]):
        a += ng.Variation(-mm2 * j * u * ng.dx(f"r{COPPER + n}"))
    res, w = gf.vec.CreateVector(), gf.vec.CreateVector()
    e0 = a.Energy(gf.vec)
    for it in range(60):
        a.Apply(gf.vec, res)
        a.AssembleLinearization(gf.vec)
        w.data = a.mat.Inverse(V.FreeDofs(), inverse="sparsecholesky") * res
        dec = abs(ng.InnerProduct(w, res))
        step, old = 1.0, gf.vec.CreateVector()
        old.data = gf.vec
        while True:                                                       # the energy must fall
            gf.vec.data = old - step * w
            e = a.Energy(gf.vec)
            if e <= e0 + 1e-12 * abs(e0) or step < 1e-4:
                break
            step /= 2
        e0 = e
        if dec < 1e-12 * max(abs(e0), 1e-9):
            break
    x, y = ng.x, ng.y
    r = ng.sqrt(x * x + y * y)
    G = 1e3 * ng.grad(gf)
    Br, Bt = (G[1] * x - G[0] * y) / r, (-G[1] * y - G[0] * x) / r
    r1, r2 = J["gap"]
    T = mm2 * J["length_m"] * nu0 / (r2 - r1) * ng.Integrate(r * Br * Bt * ng.dx(f"r{GAP}", bonus_intorder=4), mesh)
    lam = dict(U=0.0, V=0.0, W=0.0)
    for n, (ph, s) in enumerate(J["conductors"]):
        lam[ph] += s * J["length_m"] * ng.Integrate(gf * ng.dx(f"r{COPPER + n}"), mesh) / J["bar_mm2"] / J["parallel"]
    o = dict(torque_Nm=T, linkage_Wb=[lam[k] for k in "UVW"], triangles=mesh.ne, unknowns=V.ndof, iterations=it + 1, seconds=round(time.time() - t0, 1),
             ngsolve=ng.__version__, ours=J["ours"], theta=J["theta"], I=J["I"], gamma=J["gamma"])
    json.dump(o, open(out, "w"), indent=1)
    print(json.dumps(o))


def entry(out):
    import verify as V
    o = json.load(open(out))
    a, b = o["ours"]["torque_Nm"], o["torque_Nm"]
    dl = max(abs(x - y) for x, y in zip(o["ours"]["linkage_Wb"], o["linkage_Wb"])) / max(abs(x) for x in o["linkage_Wb"])
    return V.entry("independent", "Bağımsız çözücü: NGSolve", "An independent solver: NGSolve", a, b, "Nm", 100 * (a / b - 1), "computed another way",
                   f"NGSolve {o['ngsolve']}, TU Wien, https://ngsolve.org",
                   "Aynı anın torku, bizim yazmadığımız açık bir çözücüde. Çizim ve malzeme ikisinde de bizim: çözücümüzü sınar, motoru değil. Akı bağlarında en büyük fark %" + f"{100 * dl:.2f}".replace(".", ","),
                   f"The torque of the same instant in an open solver we did not write. Drawing and materials are ours in both: it tests our solver, not the motor. Largest difference in the flux linkages {100 * dl:.2f} %",
                   operating_point=dict(I_rms_A=o["I"], gamma_deg=o["gamma"], theta_deg=o["theta"]))


if __name__ == "__main__":
    if "--make" in sys.argv:
        make(sys.argv[-1])
    elif "--solve" in sys.argv:
        solve(sys.argv[-2], sys.argv[-1])
    else:
        print(json.dumps(entry(sys.argv[-1]), ensure_ascii=False, indent=1))
