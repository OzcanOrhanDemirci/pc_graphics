"""Scene "motor": the magnetic field of our motor, solved, and its files for the renderer.

    python tools/motor/field.py --quick          a small complete export (0 A, and 500 A at the best angle)
    python tools/motor/field.py --sweep          every operating point (resumable; em_night.py runs it unattended)
    python tools/motor/field.py --pack           writes the files from what has been solved so far
    python tools/motor/field.py --read           reads them back and checks a value

Solver: em_fem.py (2D nonlinear magnetostatics, second-order elements), mesh: em_mesh.py, outlines: lamination.py.

WHAT IS ASSUMED
  * Two dimensions: end windings and the field at the stack's ends are left out. The four packs of the skew do not
    exchange flux along the axis; each is a 2D slice.
  * Static: no eddy currents in magnets and copper; the sheet's curve is the 50 Hz magnetisation curve.
  * The steel: thyssenkrupp powercore traction 027-140Y420 (NO27 class), typical J(H) of its product information,
    August 2025; beyond 1.8 T the law of approach to saturation. Cut edges are as good as the sheet (punching would
    cost a few per cent of permeability in a strip a millimetre wide).
  * The magnet: a sintered NdFeB of the N45UH class at 100 C, a straight demagnetisation line, uniform.
  * Conductors carry the same current in every layer, spread evenly. Phase currents are pure sines.
  * Flux stays inside the stator's outer edge (A = 0 there); weld grooves and the index nick are left out.

THE MACHINE'S SYMMETRY, so that one pole and 15 degrees are enough
  * Turned by 45 degrees the field changes sign: copy j of the pole's mesh, turned by 45 j degrees, carries (-1)^j A and
    (-1)^j B (B turned with it).
  * Turned by 15 degrees (two slots, 60 electrical degrees) with the currents moved along, the stator's field is the same
    picture turned by 15 degrees and the rotor's, seen by the rotor, does not change. So for a rotor angle th:
    k = floor(th / 15), s = th - 15 k in [0, 15): draw the rotor's mesh turned by th with the rotor state of s, and
    the stator's mesh turned by 15 k with the stator state of s. The slots coincide again; no node moves elsewhere.
  * A pack k of the skewed rotor stands SKEW[k] further. Its slice is the unskewed solution at rotor angle th + SKEW[k]
    and, because the currents belong to th, at the current angle gamma - 4 SKEW[k] degrees (4 pole pairs). The states
    are solved for gamma from -10 to 90 so that every pack finds its neighbours; interpolate linearly between two
    gammas and between two rotor steps (0.5 degree).

CURRENTS  phases U, V, W (winding.py), positive towards +z. Rotor angle th: pole 0's d axis from +x. Electrical angle
    e = 4 (th - 11.25 deg): the d axis on phase U's axis at e = 0.  i_d = -I sqrt2 sin gamma, i_q = I sqrt2 cos gamma,
    i_U = i_d cos e - i_q sin e = I sqrt2 cos(e + 90 deg + gamma); V 120 degrees later, W 240. A conductor carries half
    (two parallel paths). gamma is counted from the q axis towards -d (field weakening).

FILES in assets/motor/gen (little endian). The rasters the renderer reads, field_<name>.bin, and the readers of all of
them are in em_export.py, field.json and the tables in em_tables.py, the losses in em_loss.py.
  field_mesh.bin   "EMSH", u32 version = 1, then twice (stator, rotor): u32 nv, u32 nt, f32 xy[nv][2] in mm (stator in the
                   machine's frame, rotor in its own: d axis on +x), u32 tri[nt][3] counter-clockwise, u8 region[nt] padded
                   to 4 bytes, u32 key[nv] (the region a vertex belongs to). Vertices are doubled where materials meet.
                   Regions: 1 steel, 2 magnet, 3 air in the pockets and lightening holes, 4 air gap, 5 shaft,
                   6 slot (insulation, opening), 10 + layer (1..6) a conductor. Conductors: slot = the nearest slot axis.
  field_states.bin "ESTA", u32 version = 1, u32 states, u32 steps (30), u32 nv_stator, u32 nv_rotor, f32 scale_A, f32 scale_B,
                   then per state f32 I_rms, f32 gamma; then, state by state, step by step (0.5 degree each):
                   i16 A[nv], i16 Bx[nv], i16 By[nv] for the stator, then for the rotor (its B in its own frame).
                   A (Wb/m) = value * scale_A, B (T) = value * scale_B. B in the sheets is the iron's own.
  field_tables.json torque against angle for each pack and for the skewed rotor, averages, ripple, flux linkages, the
                   no-load voltage, the torque-speed envelope, losses, the definitions above; each group says whether it
                   is computed by us, assumed or published.
"""
import json
import os
import struct
import sys
import time
from functools import lru_cache
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

import numpy as np
from shapely.geometry import LineString, MultiLineString

import dims as D
import lamination as L
from em_fem import MU0, Machine, Side, Steel, magnet
from em_mesh import Size, arc_line, make, mirror, ray, ring_copies, wedge
from winding import belt

ROOT = Path(__file__).resolve().parents[2]
GEN = Path(os.environ.get("MOTOR_GEN") or ROOT / "assets" / "motor" / "gen")

# ------------------------------------------------------------------------------------------------- published materials
# thyssenkrupp Steel, powercore traction 027-140Y420, product information, issue August 2025, p. 4: typical values, 50 Hz,
# mean of 0 and 90 degrees. https://www.thyssenkrupp-steel.com (publications, product information, powercore NO)
NO27_J = [0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8]
NO27_H = [60, 66, 74, 83, 95, 112, 139, 188, 301, 700, 1991, 4420, 7996, 13239]
NO27_DENSITY = 7600.0                                    # kg/m3, same source
# Magnet: Br 1.35 T at 20 C (N45UH class, typical), -0.12 %/K, recoil permeability 1.05
MAGNET_BR20, MAGNET_ALPHA, MAGNET_MUR = 1.35, -0.0012, 1.05
MAGNET_BR = MAGNET_BR20 * (1 + MAGNET_ALPHA * (D.MAGNET_C - 20))

P2 = D.POLES // 2                                        # pole pairs
RO, RS = D.ROTOR_OD / 2, D.STATOR_ID / 2
GAP_A, GAP_B = RO + 0.25, RS - 0.25                      # the two circles between which the air gap is a Fourier series
SHAFT_IN = 10.0                                          # the shaft is meshed down to here; A = 0 inside
THETA_U = 4.5 * 7.5 - 22.5                               # phase U's axis: +U in slots 4 and 5, -U six slots on
STEPS = 30                                               # rotor steps of 0.5 degree in the 15 degree period
S_STEEL, S_MAG, S_AIR, S_GAP, S_SHAFT, S_SLOT = 1, 2, 3, 4, 5, 6

steel_stack = Steel(NO27_H, NO27_J, D.STACK_FACTOR, "powercore traction 027-140Y420", "thyssenkrupp Steel, Aug 2025")
steel_solid = Steel(NO27_H, NO27_J, 1.0, "shaft")


# ------------------------------------------------------------------------------------------------------------ the meshes
def rotor_mesh(f=1.0, fine_bridge=0.30):
    """Pole 0 from -22.5 to 22.5 degrees, the shaft and the rotor's half of the gap. f scales the element size."""
    half, tol = 180.0 / D.POLES, 2e-4
    r = L.ROTOR
    pocket, hole = L._pocket_pair(tol)[0], L._hole0(tol)
    cell = wedge(SHAFT_IN, GAP_A, 0, half)
    s0, s1, n = r["mag_s"], r["mag_s"] + r["mag_w"], r["mag_t"] / 2 + 1.5
    mag = L._leg_poly([(s0, -n), (s1, -n), (s1, n), (s0, n)]).intersection(pocket)
    ends = MultiLineString([[L._leg(s, -n), L._leg(s, n)] for s in (s0, s1)]).intersection(pocket)
    rim = arc_line(RO, 0, half)
    lines = [cell.exterior, rim, arc_line(D.ROTOR_ID / 2, 0, half), pocket.exterior, *ends.geoms]
    h = hole.exterior.intersection(cell)
    lines += list(getattr(h, "geoms", [h]))
    regions = [(mag, 2), (pocket, 3), (hole, 4), (wedge(SHAFT_IN, D.ROTOR_ID / 2, 0, half), 5),
               (wedge(RO, GAP_A, 0, half), 6), (cell, 1)]
    b0, b1 = r["bar_phi0"] - 1.2, min(r["bar_phi1"] + 1.2, half)
    sz = Size(4.0 * f, grade=0.30)
    sz.add(arc_line(GAP_A, 0, half), 0.46 * f).add(rim, 0.46 * f)
    sz.add(arc_line(RO - r["bridge"] / 2, b0, b1), fine_bridge * f)
    sz.add(LineString([(L.ROTOR["apex"] - 3, r["post"] / 2), (L.ROTOR["apex"] + 5.5, r["post"] / 2)]), 0.5 * f)
    sz.cap(pocket, 1.3 * f).add(pocket.exterior, 0.9 * f)
    m = make(lines, regions, sz, max_turn=30)
    return mirror(m, 0.0, ids={2: 7})


def stator_mesh(f=1.0):
    """Slots 0 to 5 with their teeth, -3.75 to 41.25 degrees, and the stator's half of the gap."""
    half, tol, Ro = 180.0 / D.SLOTS, 2e-4, D.STATOR_OD / 2
    slot = L._slot0(tol, bore_margin=0.3).difference(wedge(50, RS, -20, 20))
    cell = wedge(GAP_B, Ro, 0, half)
    outline = slot.exterior.intersection(cell)
    lines = [cell.exterior, arc_line(RS, 0, half), *getattr(outline, "geoms", [outline])]
    regions = []
    for k in range(1, D.LAYERS + 1):
        c = D.layer_radius(k)
        a, b = c - D.WIRE_H / 2, c + D.WIRE_H / 2
        w = D.WIRE_W / 2
        from shapely.geometry import box
        regions.append((box(a, -w, b, w), k))
        lines.append(LineString([(a, 0), (a, w), (b, w), (b, 0)]))
    regions += [(slot, 12), (wedge(GAP_B, RS, 0, half), 13), (cell, 11)]
    sz = Size(3.2 * f, grade=0.30)
    sz.add(arc_line(GAP_B, 0, half), 0.46 * f).add(arc_line(RS, 0, half), 0.40 * f)
    sz.add(LineString([(RS, D.SLOT_OPEN_W / 2), (RS + D.SLOT_LIP, D.SLOT_OPEN_W / 2)]), 0.28 * f)
    sz.cap(slot, 1.0 * f)
    sz.cap(wedge(RS, D.SLOT_BOTTOM_R, 0, half), 1.35 * f)
    m = mirror(make(lines, regions, sz, max_turn=30), 0.0)
    return ring_copies(m, 2 * half, D.SLOTS // D.POLES, ids=lambda i, k: 100 * (k + 1) + i if i <= D.LAYERS else i)


class Motor:
    """Our motor at one mesh density: solve(theta, I_rms, gamma) and what follows from it."""

    def __init__(self, f=1.0, br=None, verbose=False, harmonics=None):
        t = time.time()
        r = L.ROTOR
        br = MAGNET_BR if br is None else br
        ms, mr = stator_mesh(f), rotor_mesh(f)
        a = radians(r["tilt"])
        axis = {2: (cos(a), -sin(a)), 7: (cos(a), sin(a))}
        mats = {("r", i): magnet(br, MAGNET_MUR, d, r["mag_t"], 2 * r["glue"]) for i, d in axis.items()}
        air, st = dict(kind="linear"), dict(kind="steel", curve=steel_stack)
        mats.update({("r", 1): st, ("r", 5): dict(kind="steel", curve=steel_solid), ("s", 11): st})
        half = 180.0 / D.POLES
        S = Side(ms, 2 * half, -180.0 / D.SLOTS, GAP_B, D.STATOR_OD / 2)
        R = Side(mr, 2 * half, -half, GAP_A, SHAFT_IN)
        self.M = Machine(S, R, lambda s, i: mats.get((s, i), air), P2, D.STACK_L, harmonics)
        M = self.M
        self.br = br
        # one ampere of phase current, as a load; the same vector reads the phase's flux linkage from the solution
        self.F = {}
        area = M.w.sum(1)
        for ph in "UVW":
            w = np.zeros(len(M.T))
            for k in range(D.SLOTS // D.POLES):
                p, s = belt(k)
                if p == ph:
                    for l in range(1, D.LAYERS + 1):
                        m = ~M.isr & (M.reg == 100 * (k + 1) + l)
                        w[m] = s / area[m].sum() / D.PARALLEL
            self.F[ph] = M.coil(w)
        self.layers = [(True, 6, RO, GAP_A), (False, 13, GAP_B, RS)]
        self.guess = {}
        if verbose:
            q = (mr.quality(), ms.quality())
            print(f"mesh f={f}: nodes {len(mr.P)} + {len(ms.P)}, triangles {len(mr.T)} + {len(ms.T)}, smallest angle "
                  f"{q[0]['min_angle']:.1f} / {q[1]['min_angle']:.1f}, unknowns {M.n}, {time.time() - t:.1f} s")

    @staticmethod
    def currents(theta, I, gamma):
        """Phase currents (A, instantaneous) and (i_d, i_q) at a rotor angle, degrees."""
        e, g = radians(P2 * (theta - THETA_U)), radians(gamma)
        d, q = -I * sqrt(2) * sin(g), I * sqrt(2) * cos(g)
        return {p: d * cos(e - k * 2 * pi / 3) - q * sin(e - k * 2 * pi / 3) for k, p in enumerate("UVW")}, (d, q)

    def load(self, i):
        return sum(self.F[p] * i[p] for p in "UVW")

    def solve(self, theta, I, gamma, theta_i=None, u0=None):
        """theta: where the rotor stands; theta_i: the angle the currents belong to (a skewed pack), default the same."""
        i, (d, q) = self.currents(theta if theta_i is None else theta_i, I, gamma)
        F = self.load(i)
        u = self.M.solve(theta, F, u0=u0)
        M = self.M
        k = M.cells * M.L
        lam = {p: k * float(self.F[p] @ u) for p in "UVW"}
        e = radians(P2 * ((theta if theta_i is None else theta_i) - THETA_U))
        ld = 2 / 3 * sum(lam[p] * cos(e - j * 2 * pi / 3) for j, p in enumerate("UVW"))
        lq = -2 / 3 * sum(lam[p] * sin(e - j * 2 * pi / 3) for j, p in enumerate("UVW"))
        return u, dict(theta=theta, I=I, gamma=gamma, T=M.torque_ring(u, theta), lam=[lam[p] for p in "UVW"], ld=ld, lq=lq,
                       Tdq=1.5 * P2 * (ld * q - lq * d), i=[i[p] for p in "UVW"], its=M.last["iterations"])

    def arkkio(self, u):
        return self.M.torque_arkkio(u, self.layers)


# ----------------------------------------------------------------------------------------------------- solving and storing
WORK = ROOT / "cache" / "motor" / "states"                # solved states (git-ignored); em_night.py --work <folder> moves it
CURRENTS = (100, 200, 300, 400, 500)
GAMMAS = tuple(range(-10, 91, 10))


def geometry_key():
    """What the solved states belong to: they are thrown away in the mind if the sheets change."""
    import hashlib
    d = dict(L.ROTOR, br=MAGNET_BR, stack=D.STACK_L, slot=[D.SLOT_W, D.SLOT_TOP_R, D.SLOT_BOTTOM_R, D.SLOT_OPEN_W, D.SLOT_LIP],
             gap=D.AIR_GAP, wire=[D.WIRE_W, D.WIRE_H], factor=D.STACK_FACTOR)
    return hashlib.sha1(json.dumps(d, sort_keys=True).encode()).hexdigest()[:10]


def state_file(I, g, f=1.0):
    return WORK / geometry_key() / f"s_{I:05.1f}_{g:+06.2f}_f{f:.2f}.npz"


def skewed(motor, I, g, us, steps=STEPS, stop=None):
    """Torque and linkages of the four packs: each stands SKEW[k] further while the currents belong to the rotor."""
    T, lam = np.zeros((D.ROTOR_PACKS, steps)), np.zeros((D.ROTOR_PACKS, steps, 3))
    for k, a in enumerate(D.SKEW):
        u = us[int(round(a * 2)) % steps] if us is not None else None
        for s in range(steps):
            th = s * 15.0 / steps
            u, r = motor.solve(th + a, I, g, theta_i=th, u0=u)
            T[k, s], lam[k, s] = r["T"], r["lam"]
            if stop and stop():
                return None
    return T, lam


def solve_point(motor, I, g, f=1.0, packs=True, stop=None, steps=STEPS):
    """All rotor steps of one operating point, stored. Returns the file; does nothing if it is there already."""
    p = state_file(I, g, f)
    if p.exists():
        return p
    p.parent.mkdir(parents=True, exist_ok=True)
    us, rows, ark, co, u = [], [], [], [], None
    for s in range(steps):
        th = s * 15.0 / steps
        u, r = motor.solve(th, I, g, u0=u)
        us.append(u.astype(np.float32))
        rows.append(r)
        ark.append(motor.arkkio(u))
        co.append(motor.M.coenergy(u, th, motor.load(motor.currents(th, I, g)[0])))
        if stop and stop():
            return None
    d = dict(u=np.array(us), T=[r["T"] for r in rows], Tdq=[r["Tdq"] for r in rows], lam=[r["lam"] for r in rows],
             ld=[r["ld"] for r in rows], lq=[r["lq"] for r in rows], i=[r["i"] for r in rows], arkkio=ark, coenergy=co, I=I, gamma=g)
    if packs:
        q = skewed(motor, I, g, us, steps, stop)
        if q is None:
            return None
        d.update(Tpack=q[0], lampack=q[1])
    t = p.with_suffix(".tmp.npz")
    np.savez(t, **d)
    t.replace(p)
    return p


def add_packs(motor, I, g, f=1.0, stop=None):
    """The four packs' torque for a point that was solved as a single slice only."""
    p = state_file(I, g, f)
    d = dict(np.load(p))
    if "Tpack" not in d:
        q = skewed(motor, I, g, d["u"].astype(float), stop=stop)
        if q is None:
            return None
        d.update(Tpack=q[0], lampack=q[1])
        t = p.with_suffix(".tmp.npz")
        np.savez(t, **d)
        t.replace(p)
    return p


def load_point(I, g, f=1.0):
    p = state_file(I, g, f)
    return dict(np.load(p)) if p.exists() else None


def best_angle(motor, I, lo=20.0, hi=70.0):
    """The current angle of the largest mean torque: three angles, a parabola, once more around its top."""
    def mean(g):
        u, T = None, []
        for th in (0.0, 2.5, 5.0, 7.5, 10.0, 12.5):
            u, r = motor.solve(th, I, g, u0=u)
            T.append(r["T"])
        return float(np.mean(T))
    g = np.array([lo, 0.5 * (lo + hi), hi])
    t = np.array([mean(x) for x in g])
    for _ in range(3):
        c = np.polyfit(g, t, 2)
        n = float(np.clip(-c[1] / (2 * c[0]), lo, hi)) if c[0] < 0 else float(g[np.argmax(t)])
        if np.abs(g - n).min() < 1.0:
            break
        g, t = np.r_[g, n], np.r_[t, mean(n)]
        k = np.argsort(-t)[:3]
        g, t = g[k], t[k]
    return round(n, 1)


if __name__ == "__main__":
    import em_night
    em_night.main(sys.argv[1:])
