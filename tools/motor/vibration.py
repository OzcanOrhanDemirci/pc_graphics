"""Scene "motor": what trembles while the motor runs, and by how much.

    python tools/motor/vibration.py              everything: run_vibration.json and .bin, then the numbers an engineer asks for
    python tools/motor/vibration.py --check      docs/motor/dogrulama_titresim.json (vibration_check() and what it holds against)
    python tools/motor/vibration.py --read       reads the files back and rebuilds one displacement from them
    --hold before                                the same with the stator held by two set screws, the hold the flange is compared with: run_vibration_before.*

It needs the solved field states (field.py, em_night.py; $MOTOR_WORK is their folder) and takes the current for a speed and
a torque from run_map.json (run_map.py); without that file it finds the least current itself. How firmly the stator is held
against turning it takes from run_hold.json (hold.py).

THE WAY FROM THE FIELD TO THE TREMBLING
  1. Force. Maxwell's stress of the solved field, turned into forces on the mesh's own nodes by the principle of virtual
     work: f_n = - integral of (H (B . grad N_n) - w' grad N_n), w' the co-energy density. Whatever stands on the iron's
     surface or in the copper comes out where it acts, and their moment is the solver's torque. Each of the four packs
     at its own angle, then averaged along the stack: the average is what drives the plane.
  2. Order. At a steady speed the picture repeats every two slots (15 degrees) of the rotor's way: the force on cell c is
     cell 0's of an angle 15 c earlier, so only the orders k = 8, 16, 24 .. a turn exist. Order k goes round the ring
     with the pattern numbers k + 24 j: 8 for k = 8 and 16 and 32, but 0 for 24, 48, 72. Those let the whole ring breathe.
  3. Answer. One cell of two slots, second-order triangles on the true outline; what stands at one side stands at the
     other with the phase -k 15 degrees (cyclic symmetry), so the cell is the whole ring. Harmonic, damped, for every
     order at every speed.

WHAT STANDS IN THE PLANE, each part with its own length along the axis
  sheet, copper, the insulation between them, the sleeve's wall, the ribs its channel leaves, the water, the housing's barrel.
  * The core is shrunk into the sleeve with 3.4 MPa or more; the trembling's pull across the joint is some 0.05 MPa: joined.
  * The sleeve only slides into the housing, 0.05 to 0.17 mm free on the diameter. What passes the radial motion on is the
    water: at these frequencies it has no time to flow away along its 4.7 m, so it carries pressure like a fluid in a closed
    vessel (Helmholtz's equation: it can be squeezed and it can be pushed round the ring, but it cannot shear). In the film
    over the ribs it is held the same way. So the housing breathes with the stator, and turns without it.
  * Along the ring the stator's hold is a spring between sleeve and housing with the hold's own frequency and loss, as hold.py
    works them out on the real sections: the flange clamped by the shield's ten bolts, or two set screws to compare it with.
    It meets the uniform turning only. A pattern with waves round the ring has died away before it reaches the flange, 30 mm
    beyond the stack: there the o-rings are all that joins the two.

WHAT THE PLANE CANNOT CARRY, and is therefore not claimed
  shapes that change along the axis: the housing's own modes with its feet, ribs, box and end shields, the end windings' own
  modes, and what the skew leaves over: the four packs' forces of order 48 cancel in the average, but they still pull the
  stack into a shape that changes along its length. The housing's numbers are those of a plain ring, an estimate.
"""
import json
import os
import struct
import sys
import time
from functools import lru_cache
from math import asin, cos, degrees, hypot, pi, radians, sin, sqrt
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMBA_NUM_THREADS"):
    os.environ.setdefault(_v, "2")

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spl
from scipy.interpolate import RectBivariateSpline
from scipy.spatial import cKDTree
from shapely.geometry import LineString, box

import dims as D
import em_fem as E
import field as F
import lamination as L
from em_mesh import Size, arc_line, make, mirror, ring_copies, wedge

if os.environ.get("MOTOR_WORK"):
    F.WORK = Path(os.environ["MOTOR_WORK"]) / "states"
GEN = F.GEN
DOC = Path(__file__).resolve().parents[2] / "docs" / "motor" / "dogrulama_titresim.json"

CELL = 15.0                                                       # degrees: two slots
CELLS = 24
ORDERS = np.arange(8, 97, 8)
RS, RY = D.STATOR_ID / 2, D.STATOR_OD / 2
R_FLOOR, R_BORE = D.SLEEVE_OD / 2 - D.CHANNEL_DEPTH, D.HOUSING_ID / 2
R_SLEEVE = 239.93 / 2                                             # the sleeve as it is turned (machined.py)

# ---------------------------------------------------------------------------------------------------- what it is made of
# N, mm, t: MPa, t/mm3. `length`: how much of it stands along the axis over the stack, mm.
_pitch = D.CHANNEL_W + D.CHANNEL_RIB
_band = D.CHANNEL_Z[1] - D.CHANNEL_Z[0]
WET = _band * D.CHANNEL_W / _pitch                                # mm of the axis that are open channel
SEALED = 2 * (D.ORING_Z[1] - 2.0)                                 # mm between the o-rings: there the pressure acts on both walls
_wall = -2 * D.SLEEVE_Z[0]                                         # what of the sleeve goes along with the stack: as far beyond it at the drive end as at the other. The rest, towards the flange, the housing holds
SHEET, COPPER, FILL, WALL, RIBS, HOUSING, VOID = 1, 2, 3, 4, 5, 6, 9
MATERIALS = {
    SHEET: dict(name="sheet", E=200e3, nu=0.29, rho=7600e-12, length=D.STACK_L * D.STACK_FACTOR, loss=0.02),
    COPPER: dict(name="copper", E=115e3, nu=0.34, rho=8940e-12 * 9.05 / (D.WIRE_W * D.WIRE_H), length=D.STACK_L, loss=0.01),
    FILL: dict(name="insulation", E=0.1e3, nu=0.35, rho=1350e-12, length=D.STACK_L, loss=0.20, strain=True),
    WALL: dict(name="sleeve wall", E=70e3, nu=0.33, rho=2700e-12, length=_wall, loss=0.01),
    RIBS: dict(name="sleeve ribs", E=70e3, nu=0.33, rho=2700e-12, length=_wall - WET - 3.2, loss=0.01),
    HOUSING: dict(name="housing", E=72e3, nu=0.33, rho=2680e-12, length=D.STACK_L, loss=0.03)}       # bolted, on gaskets
ENDS = 5.76 / 3.26                                                # copper of the whole winding over what lies in the slots: the end windings hang on
                                                                  # thin bars; in the slow modes they go along, at the breathing's 6 kHz they stay behind
HOUSING_T = 7.7                                                   # mm: the barrel's 5.5 with its ribs spread out (median over the stack)
# 50/50 water and glycol at 65 C; speed of sound 1600 m/s. drag: the loss factor of its motion. Over the ribs the film is 35 um thin, three
# and a half times the depth viscosity reaches at 4 kHz: there the loss factor is about 0.6, and an eighth of the motion is there (by hand)
WATER = dict(rho=1047e-12, K=2680.0, loss=0.01, drag=0.08)
# along the ring, where the hold is not asked: the two o-rings, spring (N mm/rad) and loss factor
ORINGS = 2 * 17.0 * 2 * pi * R_BORE ** 3 * (1 + 0.3j)             # 17 N/mm along the ring for a mm of ring
HELD = 1e4                                                        # the frame itself is bolted to a bench or a gearbox: its uniform turning is held, this many
                                                                  # times stiffer than the stator's own hold in it
X_FILL = 75.0                                                     # the slot's mouth inside this radius is open


@lru_cache(maxsize=2)
def hold(kind):
    """How the stator is held against turning in the housing. "after": the sleeve's flange, clamped by the shield's ten bolts; "before": the tips of two set
    screws, which it is compared with. From run_hold.json: k, what the whole hold gives (Nm/rad); loss, what of a swing it swallows; hz, the stator's own
    frequency in it; J, what turns with it (kg m2). The torque passes at n places, arm mm from the axis; force: the name of what one of them carries."""
    d = json.loads((GEN / "run_hold.json").read_text(encoding="utf-8"))
    place = dict(after=dict(n=D.SHIELD_BOLTS, arm=D.SHIELD_BOLT_PCD / 2, force="bolt_friction_N"), before=dict(n=2, arm=d["strike"]["radius_mm"], force="dog_N"))[kind]
    return dict(kind=kind, k=d[kind]["k_Nm_per_rad"], loss=d[kind]["loss_factor"], hz=d[kind]["natural_hz"][0], J=d[kind]["inertia_kg_m2"], **place)


# ------------------------------------------------------------------------------------------------------------- the forces
class Pull:
    """Magnetic forces on the stator's nodes from the solved states of field.py, by order, for one cell of two slots."""

    STEPS = 90                                                    # half a degree each: 45 degrees, order 8's whole turn

    def __init__(self, motor=None):
        self.motor = motor or F.Motor(1.0)
        M = self.M = self.motor.M
        self.el = np.nonzero(~M.isr)[0]
        T = M.T[self.el]
        self.gx, self.gy, self.w = M.gx[self.el], M.gy[self.el], M.w[self.el]
        self.steel = M.kind[self.el] >= 0
        P = M.P * 1e3
        # the pole's three cells: element e of cell j is element e of cell 0 turned by 15 j degrees
        c = M.xq[self.el].mean(1) * 1e3
        a = np.degrees(np.arctan2(c[:, 1], c[:, 0])) % 45.0
        r = np.hypot(*c.T)
        which = np.floor(a / CELL).astype(int)
        base = np.nonzero(which == 0)[0]
        b = a[base]
        ref = np.c_[r[base] * np.cos(np.radians(b)), r[base] * np.sin(np.radians(b))]
        self.cells, self.turn = [], []
        for j in range(3):
            i = np.nonzero(which == j)[0]
            q = np.radians(a[i] - CELL * j)
            d, k = cKDTree(np.c_[r[i] * np.cos(q), r[i] * np.sin(q)]).query(ref)
            assert d.max() < 1e-6 and len(np.unique(k)) == len(base), "the pole's cells are not copies"
            self.cells.append(i[k])
        # the nodes of cell 0, by place (an element of cell j may have its corners in another order: match by place)
        self.nodes, self.slot_of = None, []
        for j in range(3):
            e = self.cells[j]
            x = P[T[e]]
            ang = np.degrees(np.arctan2(x[..., 1], x[..., 0]))
            mid = a[e][:, None]
            ang = mid + (ang - mid + 22.5) % 45.0 - 22.5 - CELL * j           # into 0 .. 15, sides included
            rr = np.hypot(x[..., 0], x[..., 1])
            y = np.stack([rr * np.cos(np.radians(ang)), rr * np.sin(np.radians(ang))], -1).reshape(-1, 2)
            if self.nodes is None:
                key = np.round(y, 5)
                _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
                self.nodes = y[first]
                self.slot_of.append(inv.reshape(-1))
                tree = cKDTree(self.nodes)
            else:
                d, k = tree.query(y)
                assert d.max() < 1e-5
                self.slot_of.append(k)
        # who carries a force: the iron's nodes, and those of the conductors
        n = len(self.nodes)
        reg = M.reg[self.el][self.cells[0]]
        s0 = self.slot_of[0].reshape(-1, 6)
        self.iron, self.copper = np.zeros(n, bool), np.zeros(n, bool)
        self.iron[s0[reg == 11]] = True
        self.copper[s0[reg >= 100]] = True
        self.copper &= ~self.iron
        self.bar = np.zeros(n, int)                               # 10 * (slot 0 .. 2) + layer
        for e, i in enumerate(reg):
            if i >= 100:
                sl = int(round(np.degrees(np.arctan2(*self.nodes[s0[e]].mean(0)[::-1])) / 7.5))
                self.bar[s0[e]] = 10 * sl + i % 100
        self.T = T

    def elements(self, u):
        """N per metre of stack on the six nodes of each stator element."""
        A = self.M.full(np.asarray(u, float))[self.T]
        bx, by = np.einsum("eqi,ei->eq", self.gy, A), -np.einsum("eqi,ei->eq", self.gx, A)
        nu = np.full(bx.shape, E.NU0)
        co = 0.5 * E.NU0 * (bx * bx + by * by)
        s, b = F.steel_stack, np.hypot(bx, by)[self.steel]
        h = s.H(b)
        nu[self.steel] = h / np.maximum(b, 1e-12)
        co[self.steel] = h * b - _stored(s, b)
        bg = bx[..., None] * self.gx + by[..., None] * self.gy
        f = [-np.einsum("eq,eqi->ei", self.w, (nu * bb)[..., None] * bg - co[..., None] * g) for bb, g in ((bx, self.gx), (by, self.gy))]
        return np.stack(f, -1)

    def turn_of(self, us):
        """The forces on cell 0's nodes, polar parts, N for the whole stack, at 90 rotor angles of half a degree."""
        n = len(self.nodes)
        out = np.zeros((self.STEPS, n, 2))
        S = len(us)
        assert S * 3 == self.STEPS
        ang = np.arctan2(self.nodes[:, 1], self.nodes[:, 0])
        for s, u in enumerate(us):
            f = self.elements(u)
            for j in range(3):                                    # cell j now is cell 0 of 15 j degrees ago
                g = f[self.cells[j]].reshape(-1, 2)
                x = self.M.P[self.T[self.cells[j]]].reshape(-1, 2)
                e = x / np.hypot(*x.T)[:, None]
                p = np.stack([(g * e).sum(1), g[:, 1] * e[:, 0] - g[:, 0] * e[:, 1]], 1)
                k = (s - S * j) % self.STEPS
                for d in (0, 1):
                    out[k, :, d] = np.bincount(self.slot_of[j], p[:, d], n) * self.M.L
        return out

    def orders(self, us, top=144):
        """Complex amplitudes by order 0, 8, 16 .. top: f(th) = f0 + Re sum f_k exp(i k th)."""
        f = self.turn_of(us)
        c = np.fft.fft(f, axis=0) / self.STEPS                    # exp(-2 pi i j s / 90), th = s / 2 degrees: order 8 j
        n = top // 8 + 1
        c = c[:n].copy()
        c[1:] *= 2
        return c


def _stored(s, b):
    """Stored energy density of the sheet at b (the integral of H dB), as em_fem.py keeps it."""
    d = s.DB
    k = np.minimum((b / d).astype(int), len(s.tabH) - 2)
    t = b / d - k
    h0, h1, m0, m1 = s.tabH[k], s.tabH[k + 1], s.tabD[k] * d, s.tabD[k + 1] * d
    t2, t3, t4 = t * t, t ** 3, t ** 4
    return s.tabW[k] + d * (h0 * (t - t3 + t4 / 2) + m0 * (t2 / 2 - 2 * t3 / 3 + t4 / 4) + h1 * (t3 - t4 / 2) + m1 * (t4 / 4 - t3 / 3))


# ----------------------------------------------------------------------------------------------------------- the structure
def cell_mesh(f=1.0, r_out=None):
    """Two slot pitches from slot 0's axis (0 degrees) to slot 2's (15), from the bore to the housing's outside."""
    r_out = r_out or R_BORE + HOUSING_T
    half, tol = 180.0 / D.SLOTS, 2e-4
    slot = L._slot0(tol, bore_margin=0.3).difference(wedge(50, RS, -20, 20))
    cell = wedge(RS, r_out, 0, half)
    out = slot.exterior.intersection(cell)
    lines = [cell.exterior, *[arc_line(r, 0, half) for r in (RY, R_FLOOR, R_BORE)],
             *[g for g in getattr(out, "geoms", [out]) if g.geom_type == "LineString" and g.length > 1e-3]]
    regions, w = [], D.WIRE_W / 2
    for k in range(1, D.LAYERS + 1):
        c = D.layer_radius(k)
        a, b = c - D.WIRE_H / 2, c + D.WIRE_H / 2
        regions.append((box(a, -w, b, w), COPPER))
        lines.append(LineString([(a, 0), (a, w), (b, w), (b, 0)]))
    hw = D.SLOT_OPEN_W / 2 + (D.SLOT_W - D.SLOT_OPEN_W) / 2 * (X_FILL - RS - D.SLOT_LIP) / (D.SLOT_TOP_R - RS - D.SLOT_LIP)
    lines.append(LineString([(X_FILL, 0), (X_FILL, hw)]))
    regions += [(slot.intersection(box(0, -9, X_FILL, 9)), VOID), (slot, FILL), (wedge(R_BORE, r_out, 0, half), HOUSING),
                (wedge(R_FLOOR, R_BORE, 0, half), RIBS), (wedge(RY, R_FLOOR, 0, half), WALL), (cell, SHEET)]
    sz = Size(3.0 * f, grade=0.35).cap(slot, 0.9 * f)
    sz.add(LineString([(RS, D.SLOT_OPEN_W / 2), (RS + D.SLOT_LIP, D.SLOT_OPEN_W / 2)]), 0.35 * f)
    sz.cap(wedge(RS, D.SLOT_BOTTOM_R, 0, half), 1.6 * f)
    return ring_copies(mirror(make(lines, regions, sz, max_turn=40), half), 2 * half, 2)


def _place(P, T, elements, x, near=16):
    """For each point: an element of `elements` that holds it (or is nearest to doing so) and the six shape values there."""
    X = P[T[elements][:, :3]]
    k = cKDTree(X.mean(1)).query(x, k=min(near, len(elements)))[1].reshape(len(x), -1)
    a, b, c = (X[k][:, :, i] for i in range(3))
    d = x[:, None]
    det = (b - a)[..., 0] * (c - a)[..., 1] - (b - a)[..., 1] * (c - a)[..., 0]
    u = ((d - a)[..., 0] * (c - a)[..., 1] - (d - a)[..., 1] * (c - a)[..., 0]) / det
    v = ((b - a)[..., 0] * (d - a)[..., 1] - (b - a)[..., 1] * (d - a)[..., 0]) / det
    miss = np.maximum(np.maximum(-u, -v), u + v - 1)
    q = np.argmin(miss, 1)
    r = np.arange(len(x))
    return elements[k[r, q]], E.shape6(u[r, q], v[r, q])[0], miss[r, q]


class Ring:
    """The stator in its frame, one cell with a phase between its sides."""

    def __init__(self, f=1.0, materials=None, water=True, housing=True, sleeve=True, copper=True, twist=True, mesh=None, held="after"):
        self.mat = {k: dict(v) for k, v in MATERIALS.items()}
        for k, v in (materials or {}).items():
            self.mat[k].update(v)
        m = self.mesh = mesh or cell_mesh(f)
        keep = [SHEET] + [COPPER, FILL] * copper + [WALL, RIBS] * sleeve + [HOUSING] * (housing and sleeve)
        self.regions = keep
        # the housing touches nothing but water: its nodes are its own
        body = np.where(m.R == HOUSING, 1, 0)
        solid = np.isin(m.R, keep)
        key = body[solid][:, None] * len(m.P) + m.T[solid]
        u, inv = np.unique(key.ravel(), return_inverse=True)
        self.P, self.T, self.R = m.P[u % len(m.P)], inv.reshape(-1, 6), m.R[solid]
        self.body = u // len(m.P)
        self.n = n = len(self.P)
        self.r, self.a = np.hypot(*self.P.T), np.degrees(np.arctan2(self.P[:, 1], self.P[:, 0]))
        self._solid()
        self.water = bool(water and housing and sleeve)
        self.nw = 0
        if self.water:
            self._water(m)
        self.springs = bool(twist and housing and sleeve)
        self._sides()
        self.hold = hold(held) if self.springs else None
        if self.springs:
            self._hold()

    # -------------------------------------------------------------------------------------------------------- matrices
    def _solid(self):
        n = self.n
        N, gx, gy, w, xq = E.geometry(self.P, self.T)
        k = len(self.T)
        B = np.zeros((*w.shape, 3, 12))
        B[:, :, 0, 0::2], B[:, :, 1, 1::2], B[:, :, 2, 0::2], B[:, :, 2, 1::2] = gx, gy, gy, gx
        C, rho = np.zeros((k, 3, 3), complex), np.zeros(k)
        for i in np.unique(self.R):
            m = self.mat[i]
            Em, nu = m["E"], m["nu"]
            if m.get("strain"):                                   # a thin layer held between stiff faces along the axis
                Em, nu = Em / (1 - nu * nu), nu / (1 - nu)
            c = Em / (1 - nu * nu) * m["length"] * (1 + 1j * m["loss"])
            C[self.R == i] = c * np.array([[1, nu, 0], [nu, 1, 0], [0, 0, (1 - nu) / 2]])
            rho[self.R == i] = m["rho"] * m["length"]
        ke = np.einsum("eq,eqai,eab,eqbj->eij", w, B, C, B, optimize=True)
        nn = np.einsum("eq,qi,qj,e->eij", w, N, N, rho, optimize=True)
        me = np.zeros((k, 12, 12))
        me[:, 0::2, 0::2] = me[:, 1::2, 1::2] = nn
        # polar components at every node
        c, s = np.cos(np.radians(self.a))[self.T], np.sin(np.radians(self.a))[self.T]
        Q = np.zeros((k, 12, 12))
        for i in range(6):
            Q[:, 2 * i, 2 * i], Q[:, 2 * i, 2 * i + 1], Q[:, 2 * i + 1, 2 * i], Q[:, 2 * i + 1, 2 * i + 1] = c[:, i], -s[:, i], s[:, i], c[:, i]
        ke, me = (np.einsum("eji,ejk,ekl->eil", Q, x, Q, optimize=True) for x in (ke, me))
        ed = np.stack([2 * self.T, 2 * self.T + 1], 2).reshape(k, 12)
        ij = (np.repeat(ed, 12, 1).ravel(), np.tile(ed, (1, 12)).ravel())
        self.K, self.M = (sp.csc_matrix((x.ravel(), ij), shape=(2 * n, 2 * n)) for x in (ke, me))
        self.weight = np.bincount(self.T.ravel(), np.einsum("eq,qi,e->ei", w, N, rho).ravel(), n)

    def _edges(self, T, r, P=None):
        """Element edges (end, middle, end) that lie on a circle, with their three weights for a line integral."""
        P = self.P if P is None else P
        on = np.abs(np.hypot(*P.T) - r) < 1e-4
        e = np.concatenate([T[on[T[:, a]] & on[T[:, m]] & on[T[:, b]]][:, [a, m, b]] for a, m, b in ((0, 3, 1), (1, 4, 2), (2, 5, 0))])
        t = np.arctan2(P[e][..., 1], P[e][..., 0])
        long = np.abs(t[:, 2] - t[:, 0])
        assert abs(np.degrees(long).sum() % CELL) < 1e-3 or abs(np.degrees(long).sum() % CELL - CELL) < 1e-3, ("the circle is not covered", r, np.degrees(long).sum())
        return e, r * long                                        # arc lengths

    MASS3 = np.array([[4, 2, -1], [2, 16, 2], [-1, 2, 4]]) / 30.0  # integral of N_i N_j over a second-order edge of length 1

    def _water(self, m):
        """Pressure in the channel: Helmholtz's equation in the plane, WET mm of it along the axis; it presses on the housing and
        on the rib's tops all over the sealed length, on the channel's floor over its width."""
        T = m.T[m.R == RIBS]
        u, inv = np.unique(T.ravel(), return_inverse=True)
        self.Pw, self.Tw = m.P[u], inv.reshape(-1, 6)
        self.nw = nw = len(u)
        N, gx, gy, w, _ = E.geometry(self.Pw, self.Tw)
        h = np.einsum("eq,eqi,eqj->eij", w, gx, gx) + np.einsum("eq,eqi,eqj->eij", w, gy, gy)
        q = np.einsum("eq,qi,qj->eij", w, N, N)
        ij = (np.repeat(self.Tw, 6, 1).ravel(), np.tile(self.Tw, (1, 6)).ravel())
        g = 1 + 1j * WATER["loss"]
        self.H = sp.csc_matrix((h.ravel() * WET / WATER["rho"] * (1 + 1j * WATER["drag"]), ij), shape=(nw, nw))
        self.Q = sp.csc_matrix((q.ravel() * WET / (WATER["K"] * g), ij), shape=(nw, nw))
        rows, cols, vals = [], [], []
        ew, _ = self._edges(self.Tw, R_BORE, self.Pw)
        ef, _ = self._edges(self.Tw, R_FLOOR, self.Pw)
        for body, r, edges, length in ((1, R_BORE, ew, SEALED), (0, R_BORE, ew, -(SEALED - WET)), (0, R_FLOOR, ef, -WET)):
            at = np.nonzero(self.body == body)[0]
            d, k = cKDTree(self.P[at]).query(self.Pw[edges].reshape(-1, 2))
            assert d.max() < 1e-6
            node = at[k].reshape(-1, 3)
            t = np.arctan2(self.Pw[edges][..., 1], self.Pw[edges][..., 0])
            s = r * np.abs(t[:, 2] - t[:, 0])
            v = s[:, None, None] * self.MASS3 * length
            rows.append(np.repeat(2 * node, 3, 1).ravel())         # radial freedom of the wall
            cols.append(np.tile(edges, (1, 3)).ravel())
            vals.append(v.ravel())
        self.C = sp.csc_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(2 * self.n, nw)).astype(complex)

    def _sides(self):
        """Pairs of nodes on the cell's two sides."""
        def pairs(P, tag):
            a, r = np.degrees(np.arctan2(P[:, 1], P[:, 0])), np.hypot(*P.T)
            lo, hi = np.nonzero(np.abs(a) * r < 1e-3)[0], np.nonzero(np.abs(a - CELL) * r < 1e-3)[0]
            lo, hi = lo[np.lexsort((r[lo], tag[lo]))], hi[np.lexsort((r[hi], tag[hi]))]
            assert len(lo) == len(hi) and np.abs(r[lo] - r[hi]).max() < 1e-5
            return lo, hi
        lo, hi = pairs(self.P, self.body)
        self.lo, self.hi = [np.concatenate([2 * x, 2 * x + 1]) for x in (lo, hi)]
        if self.nw:
            lo, hi = pairs(self.Pw, np.zeros(self.nw, int))
            self.lo, self.hi = np.concatenate([self.lo, 2 * self.n + lo]), np.concatenate([self.hi, 2 * self.n + hi])
        N = 2 * self.n + self.nw
        self.free = np.setdiff1d(np.arange(N), self.hi)
        self.at = np.full(N, -1)
        self.at[self.free] = np.arange(len(self.free))

    def tie(self, k):
        """Every freedom of the cell from those left when the side at 15 degrees follows the side at 0 with exp(-i k 15 deg)."""
        N = 2 * self.n + self.nw
        p = np.exp(-1j * radians(k * CELL))
        i, j = np.concatenate([self.free, self.hi]), np.concatenate([np.arange(len(self.free)), self.at[self.lo]])
        return sp.csc_matrix((np.concatenate([np.ones(len(self.free), complex), np.full(len(self.hi), p)]), (i, j)), shape=(N, len(self.free)))

    def _hold(self):
        """What the uniform turning meets: spring, the hold's (N mm/rad), and extra, the inertia the plane has not (t mm2): the end windings, the sleeve's
        ends, and that the real stack also twists along its length. So much that the stator's own frequency in the hold is the one hold.py finds."""
        h, inside = self.hold, self.body == 0
        k, w2 = 1e3 * h["k"], (2 * pi * h["hz"]) ** 2
        self.spring, self.extra = k * (1 + 1j * h["loss"]), k / w2 - CELLS * float((self.weight[inside] * self.r[inside] ** 2).sum())
        f = natural(self, 0, 6)[0]                                # the plane gives a little too, half a percent of the frequency: that comes off
        self.extra += k * (1 / w2 - 1 / (2 * pi * f[np.abs(f - h["hz"]).argmin()]) ** 2)

    def around(self, k):
        """The springs along the ring between sleeve and housing, the hold's for a uniform twist (k a multiple of 24) and the o-rings' for the
        rest, and the inertia that turns with the stator beyond the plane."""
        n, N = self.n, 2 * self.n + self.nw
        Z = sp.csc_matrix((N, N), dtype=complex)
        if not self.springs:
            return Z, Z
        el = self.T[self.R == RIBS]
        es, s = self._edges(el, R_BORE)
        eh, sh = self._edges(self.T[self.R == HOUSING], R_BORE)
        es, eh = es[np.argsort(self.a[es[:, 1]])], eh[np.argsort(self.a[eh[:, 1]])]
        # torsional stiffness spread over the circumference: k_theta = integral of kt r^2 r dphi
        kt, more = (x / (2 * pi * R_BORE ** 3) for x in ((self.spring, self.extra) if k % CELLS == 0 else (ORINGS, 0.0)))
        s = np.sort(s)[:, None, None] * 0 + (R_BORE * radians(CELL) / len(es))
        v = (s * self.MASS3 * kt)
        rows, cols, vals = [], [], []
        for a, b, sg in ((es, es, 1), (eh, eh, 1), (es, eh, -1), (eh, es, -1)):
            rows.append(np.repeat(2 * a + 1, 3, 1).ravel())
            cols.append(np.tile(2 * b + 1, (1, 3)).ravel())
            vals.append((sg * v).ravel())
        K = sp.csc_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(N, N))
        if k % CELLS == 0:                                        # the frame as a whole does not turn; what hangs on the stator beyond the plane does
            Z = sp.csc_matrix(((s * self.MASS3 * more).astype(complex).ravel(), (np.repeat(2 * es + 1, 3, 1).ravel(), np.tile(2 * es + 1, (1, 3)).ravel())), shape=(N, N))
            K = K + sp.csc_matrix(((HELD * abs(kt) * s * self.MASS3).astype(complex).ravel(), (np.repeat(2 * eh + 1, 3, 1).ravel(), np.tile(2 * eh + 1, (1, 3)).ravel())), shape=(N, N))
        return K, Z

    def system(self, k):
        """A(w) = K0 - w^2 M0 + H0 / w^2 on the freedoms that are left, for order k's phase."""
        n, nw = self.n, self.nw
        Ks, Ms = self.around(k)
        if nw:
            K = sp.bmat([[self.K, -self.C], [-self.C.T, -self.Q]], format="csc")
            M = sp.bmat([[self.M.astype(complex), None], [None, sp.csc_matrix((nw, nw), dtype=complex)]], format="csc")
            H = sp.bmat([[sp.csc_matrix((2 * n, 2 * n), dtype=complex), None], [None, self.H]], format="csc")
        else:
            K, M, H = self.K, self.M.astype(complex), sp.csc_matrix((2 * n, 2 * n), dtype=complex)
        T = self.tie(k)
        t = T.conj().T
        return T, (t @ (K + Ks) @ T).tocsc(), (t @ (M + Ms) @ T).tocsc(), (t @ H @ T).tocsc()

    def solve(self, k, hz, f, parts=None):
        """Displacements (polar, mm) of the cell's nodes for loads f (freedoms, loads), N, at a frequency."""
        T, K, M, H = parts or self.system(k)
        w2 = (2 * pi * max(hz, 1e-3)) ** 2
        lu = spl.splu((K - w2 * M + H / w2).tocsc())
        return T @ lu.solve(np.asarray(T.conj().T @ f, complex))

    # ----------------------------------------------------------------------------------------------------- loads in, motion out
    def carrier(self, x, regions):
        """A sparse map that hands forces (polar) at points x to the nodes of the elements they stand in."""
        el = np.nonzero(np.isin(self.R, regions))[0]
        e, N, miss = _place(self.P, self.T, el, x)
        assert miss.max() < 0.08, ("a force stands outside", float(miss.max()))
        a = np.degrees(np.arctan2(x[:, 1], x[:, 0]))
        node = self.T[e]
        d = np.radians(a[:, None] - self.a[node])                 # the point's polar axes seen from each node's
        i = np.arange(len(x))[:, None] * np.ones(6, int)
        c, s = np.cos(d) * N, np.sin(d) * N
        r = np.concatenate([2 * node, 2 * node, 2 * node + 1, 2 * node + 1]).ravel()
        q = np.concatenate([2 * i, 2 * i + 1, 2 * i, 2 * i + 1]).ravel()
        return sp.csr_matrix((np.concatenate([c, -s, s, c]).ravel(), (r, q)), shape=(2 * self.n + self.nw, 2 * len(x)))

    def reader(self, x, regions):
        """A sparse map from the freedoms to the displacements (polar) at points x."""
        return self.carrier(x, regions).T.tocsr()


# --------------------------------------------------------------------------------------------------- the operating points
class Duty:
    """The current and its angle for a speed and a torque: run_map.json, or the least current inside 800 V and 500 A."""

    def __init__(self):
        p = GEN / "run_map.json"
        self.source = "run_map.json"
        if p.exists():
            d = json.loads(p.read_text(encoding="utf-8"))
            self.rpm, self.torque = np.array(d["rpm"], float), np.array(d["torque_Nm"], float)
            self.I, self.g = np.array(d["I_rms"], float), np.array(d["gamma_deg"], float)
            self.top = np.array(d["max_torque_Nm"], float)
        else:
            self.source = "least current, found here (run_map.json was not there yet)"
            self._own()

    def _own(self):
        import em_tables as T
        m = T.Maps()
        R, _ = T.resistance()
        self.rpm, self.torque = np.arange(0, D.MAX_RPM + 1, 500.0), np.arange(-350, 351, 10.0)
        I, g = np.meshgrid(np.linspace(0, D.I_MAX_RMS, 201), np.linspace(1.25, 78.75, 156), indexing="ij")
        ld, lq, Tq = m.skewed(I, g)
        i_d, i_q = -I * sqrt(2) * np.sin(np.radians(g)), I * sqrt(2) * np.cos(np.radians(g))
        self.I, self.g = np.zeros((len(self.torque), len(self.rpm))), np.zeros((len(self.torque), len(self.rpm)))
        self.top = np.zeros(len(self.rpm))
        half = np.nonzero(self.torque >= 0)[0]
        for j, n in enumerate(self.rpm):
            w = n * 2 * pi / 60 * F.P2
            ok = np.hypot(R * i_d - w * lq, R * i_q + w * ld) <= D.V_DC / sqrt(3)
            self.top[j] = Tq[ok].max()
            for i in half:
                t = min(self.torque[i], self.top[j] - 1e-6)
                a, b = np.nonzero((Tq[:-1] < t) & (Tq[1:] >= t))
                if t <= 0 or not len(a):
                    k = np.argmin(np.where(ok & (Tq <= max(t, 0) + 1), I, 1e9))
                    self.I[i, j], self.g[i, j] = I.flat[k], g.flat[k]
                    continue
                s = (t - Tq[a, b]) / (Tq[a + 1, b] - Tq[a, b])
                cur = np.where(ok[a + 1, b], I[a, b] + s * (I[a + 1, b] - I[a, b]), 1e9)
                q = int(np.argmin(cur))
                self.I[i, j], self.g[i, j] = cur[q], g[a[q], b[q]]
            for i in half:                                        # the generator is the mirror picture
                k = len(self.torque) - 1 - i
                if k != i:
                    self.I[k, j], self.g[k, j] = self.I[i, j], 180.0 - self.g[i, j]

    def at(self, rpm, torque):
        """I rms and gamma at every pair (rows torque, columns rpm). Its two parts are interpolated, not amplitude and angle:
        those jump at zero torque."""
        rpm, torque = np.atleast_1d(np.asarray(rpm, float)), np.atleast_1d(np.asarray(torque, float))
        g = np.radians(self.g)
        both = []
        for tab in (self.I * np.sin(g), self.I * np.cos(g)):
            v = np.array([np.interp(torque, self.torque, tab[:, j]) for j in range(len(self.rpm))])       # [rpm][torque]
            both.append(np.array([np.interp(rpm, self.rpm, v[:, i]) for i in range(len(torque))]))
        return np.hypot(*both), np.degrees(np.arctan2(*both))

    def limit(self, rpm):
        return np.interp(rpm, self.rpm, self.top)


# --------------------------------------------------------------------------------------- the forces for any current at once
class Loads:
    """The skewed machine's forces by order as smooth functions of (I, gamma): a few load shapes and their coefficients."""

    def __init__(self, pull, ring, tol=1e-4, log=print):
        self.p, self.ring = pull, ring
        regions = [SHEET, COPPER] if COPPER in ring.regions else [SHEET]
        who = pull.iron | (pull.copper if COPPER in ring.regions else False)
        self.idx = np.nonzero(who)[0]
        x = pull.nodes[self.idx]
        iron = pull.iron[self.idx]
        A = sp.lil_matrix((2 * ring.n + ring.nw, 2 * len(x)))
        both = np.stack([2 * np.arange(len(x)), 2 * np.arange(len(x)) + 1], 1)
        A = A.tocsc()
        for m, reg in ((iron, [SHEET]), (~iron, [COPPER, FILL])):
            if m.any() and reg[0] in regions:
                B = ring.carrier(x[m], reg)
                S = sp.csr_matrix((np.ones(2 * m.sum()), (np.arange(2 * m.sum()), both[m].ravel())), shape=(2 * m.sum(), 2 * len(x)))
                A = A + (B @ S).tocsc()
        self.A = A.tocsc()
        # the mirror about the cell's middle, 7.5 degrees: which node becomes which
        q = np.radians(CELL) - np.arctan2(pull.nodes[:, 1], pull.nodes[:, 0])
        r = np.hypot(*pull.nodes.T)
        d, self.mir = cKDTree(pull.nodes).query(np.c_[r * np.cos(q), r * np.sin(q)])
        assert d.max() < 2e-4, "the cell is not its own mirror image"
        self._states(log)

    def _states(self, log):
        p = self.p
        self.Is = np.r_[0.0, F.CURRENTS]
        self.gs = np.arange(F.GAMMAS[0], 180 - F.GAMMAS[0] + 1, 10.0)
        g0 = list(F.GAMMAS)
        no = len(ORDERS) + 1
        raw = np.zeros((len(self.Is), len(self.gs), no, len(p.nodes), 2), np.complex64)
        z = p.orders(F.load_point(0, 0)["u"], ORDERS[-1])
        raw[0, :] = z[None]
        t = time.time()
        for a, I in enumerate(F.CURRENTS):
            for b, g in enumerate(g0):
                c = p.orders(F.load_point(I, g)["u"], ORDERS[-1])
                raw[a + 1, b] = c
                k = int(np.argmin(np.abs(self.gs - (180 - g))))
                if g != 90:
                    raw[a + 1, k] = self.mirror(c)
        log(f"forces of {len(F.CURRENTS) * len(g0) + 1} states by order, {time.time() - t:.0f} s")
        self.raw = raw

    def mirror(self, c):
        """The generator's forces from the motor's: seen in a mirror along the cell, turning the other way."""
        m = np.conj(c[:, self.mir])
        m = m * np.exp(-1j * np.radians(CELL * 8 * np.arange(len(c))))[:, None, None]
        m[..., 1] *= -1
        return m

    def split(self, tol=2e-4, most=12):
        """Per order: load shapes on the ring's freedoms (columns) and splines of their coefficients over (I, gamma). The shapes that hold most of the force
        are the teeth's own; what turns, squeezes or bends the whole ring is a small remainder of them and would be lost with the shapes left out. So
        the resultants of the longest patterns round the ring, radial and tangential, are kept exactly, each by a load of its own on the teeth's tips."""
        self.shapes, self.coef = [], []
        nI, ng = len(self.Is), len(self.gs)
        x = self.p.nodes[self.idx]
        r_, a = np.hypot(*x.T), np.arctan2(x[:, 1], x[:, 0])
        tip = self.p.iron[self.idx] & (r_ < RS + 0.1)
        for q in range(len(ORDERS) + 1):
            X = self.raw[:, :, q][:, :, self.idx].reshape(nI * ng, -1)
            U, s, Vh = np.linalg.svd(X, full_matrices=False)
            r = int(min(most, max(1, (s > tol * max(s[0], 1e-30)).sum())))
            c, V = U[:, :r] * s[:r], Vh[:r].T.astype(complex)
            long = [m for m in range(-8 * q % CELLS - CELLS, CELLS, CELLS) if abs(m) < CELLS]
            sums, own = np.zeros((2, 2 * len(long), 2 * len(x)), complex)
            for i, m in enumerate(long):
                for d in (0, 1):                                  # radial forces, tangential moments
                    sums[2 * i + d, d::2] = np.exp(-1j * m * a) * (r_ / RS) ** d
                    own[2 * i + d, d::2] = np.exp(1j * m * a) * tip
            lost = (X - c @ V.T) @ sums.T
            c, V = np.c_[c, lost @ np.linalg.inv(own @ sums.T)], np.c_[V, own.T]
            c = c.reshape(nI, ng, -1)
            self.shapes.append(self.A @ V)
            self.coef.append([[RectBivariateSpline(self.Is, self.gs, f(c[..., j]), kx=3, ky=3) for f in (np.real, np.imag)] for j in range(c.shape[-1])])

    def at(self, q, I, g):
        """Coefficients (points, shapes) of order index q (0: the mean) for the four skewed packs together."""
        I, g = np.asarray(I, float).ravel(), np.asarray(g, float).ravel()
        k = 8 * q
        out = np.zeros((len(I), len(self.coef[q])), complex)
        for a in D.SKEW:                                          # a pack ahead by a sees the current at gamma - 4 a
            ga = np.clip(g - F.P2 * a, self.gs[0], self.gs[-1])
            w = np.exp(1j * radians(k * a)) / len(D.SKEW)
            for j, (re, im) in enumerate(self.coef[q]):
                out[:, j] += w * (re(I, ga, grid=False) + 1j * im(I, ga, grid=False))
        return out


# ------------------------------------------------------------------------------------------------------------ the answer
class Answer:
    """The ring's response to one order's load shapes over a range of frequencies, from a few direct solutions: a Galerkin
    projection on what they span. Displacements and pressures keep bases of their own."""

    def __init__(self, ring, k, F_, hz, log=None):
        self.ring, self.k = ring, k
        self.parts = T, K, M, H = ring.system(k)
        n = 2 * ring.n
        snaps = []
        for f in hz:
            snaps.append(self.direct(f, F_))
        X = np.concatenate(snaps, 1)
        X = X / np.maximum(np.abs(X[:n]).max(0), 1e-30)
        rows = ring.free
        red = X[rows]                                             # on the freedoms that are left
        iu = rows < n
        V = []
        for part in (iu, ~iu):
            if part.any():
                Y = np.where(part[:, None], red, 0)
                U, s, _ = np.linalg.svd(Y, full_matrices=False)
                V.append(U[:, s > 1e-9 * s[0]])
        V = np.concatenate(V, 1)
        self.V, h = V, V.conj().T
        self.Kr, self.Mr, self.Hr = h @ (K @ V), h @ (M @ V), h @ (H @ V)
        self.fr = h @ (T.conj().T @ F_)
        self.full = T @ V

    def direct(self, hz, F_):
        T, K, M, H = self.parts
        w2 = (2 * pi * max(hz, 1.0)) ** 2
        return T @ spl.splu((K - w2 * M + H / w2).tocsc()).solve(np.asarray(T.conj().T @ F_, complex))

    def at(self, hz):
        """Coefficients on self.full, (basis, loads)."""
        w2 = (2 * pi * max(hz, 1.0)) ** 2
        return np.linalg.solve(self.Kr - w2 * self.Mr + self.Hr / w2, self.fr)


def raster_axes():
    """Radii and angles of the shapes' raster. Uneven in r: a row on every edge of the copper, two at the joint between
    sleeve and housing, where the motion jumps."""
    r = [RS, 74.35, RS + D.SLOT_LIP, 75.1, D.SLOT_TOP_R]
    for k in range(1, D.LAYERS + 1):
        c = D.layer_radius(k)
        r += [c - D.WIRE_H / 2, c, c + D.WIRE_H / 2]
    r += [D.SLOT_BOTTOM_R, 94.6, 96.2, 98.5, 101.5, 105.0, 108.0, RY, 112.0, R_FLOOR, 117.0, R_SLEEVE, R_BORE, 122.5, 125.5, R_BORE + HOUSING_T]
    r = np.unique(np.round(r, 4))
    return r[np.r_[True, np.diff(r) > 0.03]], np.linspace(0, CELL, 121)


def raster_reader(ring, r, phi):
    """A sparse map from the ring's freedoms to (radial, tangential) at the raster's points: [nr][np][2]; and which points hang in
    the open mouth of a slot."""
    rr, pp = np.meshgrid(r, np.radians(phi), indexing="ij")
    x = np.stack([rr * np.cos(pp), rr * np.sin(pp)], -1)
    rows, open_ = [], np.zeros(rr.shape, bool)
    for i, ri in enumerate(r):
        reg = [SHEET, COPPER, FILL] if ri <= RY + 1e-6 else [WALL] if ri <= R_FLOOR + 1e-6 else [RIBS] if ri < R_BORE - 1e-6 else [HOUSING]
        el = np.nonzero(np.isin(ring.R, reg))[0]
        e, N, miss = _place(ring.P, ring.T, el, x[i], 24)
        open_[i] = miss > 0.02
        N = np.where(open_[i][:, None], 0, N)
        node = ring.T[e]
        d = np.radians(phi[:, None] - ring.a[node])
        c, s = np.cos(d) * N, np.sin(d) * N
        j = np.arange(len(phi))[:, None] * np.ones(6, int)
        rows.append(sp.csr_matrix((np.concatenate([c, s, -s, c]).ravel(),
                                   (np.concatenate([2 * j, 2 * j, 2 * j + 1, 2 * j + 1]).ravel(),
                                    np.concatenate([2 * node, 2 * node + 1, 2 * node, 2 * node + 1]).ravel())),
                                  shape=(2 * len(phi), 2 * ring.n + ring.nw)))
    return sp.vstack(rows).tocsr(), open_


def across(open_, k):
    """A map on the raster that leaves its points alone but for those in a slot's mouth: they take the straight line between the
    two lips. The mouths at 0 and 15 degrees reach into the neighbour cell, whose motion differs by order k's phase."""
    nr, n = open_.shape
    p = np.exp(1j * radians(k * CELL))
    rows, cols, vals = [], [], []
    for i in range(nr):
        for j in range(n):
            if not open_[i, j]:
                put = [(j, 1.0)]
            else:
                lo, hi = j, j
                m = n - 1                                         # points a cell, the last one is the next cell's first
                while open_[i, lo % m]:
                    lo -= 1
                while open_[i, hi % m]:
                    hi += 1
                t = (j - lo) / (hi - lo)
                put = [(lo % m, (1 - t) * p ** (-(lo // m))), (hi % m, t * p ** (-(hi // m)))]
            for c, v in put:
                rows += [2 * (i * n + j), 2 * (i * n + j) + 1]
                cols += [2 * (i * n + c), 2 * (i * n + c) + 1]
                vals += [v, v]
    return sp.csr_matrix((np.array(vals, complex), (rows, cols)), shape=(2 * nr * n, 2 * nr * n))


# ------------------------------------------------------------------------------------------- every speed, every torque
def speeds():
    """rpm of the tables: close together where resonances of the higher orders are narrow in rpm, wider above."""
    return np.unique(np.r_[0, np.arange(25, 3000, 25), np.arange(3000, 9000, 50), np.arange(9000, D.MAX_RPM + 1, 75), D.MAX_RPM]).astype(float)


TORQUES = np.array([-350, -325, -300, -275, -250, -225, -200, -175, -150, -125, -100, -75, -50, -25, -10,
                    0, 10, 25, 50, 75, 100, 125, 150, 175, 200, 225, 250, 275, 300, 325, 350], float)


class Sweep:
    """Everything the files hold, worked out: the answer to every order at every speed and torque."""

    def __init__(self, ring=None, pull=None, duty=None, rpm=None, torque=None, log=print):
        t = time.time()
        self.ring = ring or Ring()
        self.pull = pull or Pull()
        self.loads = Loads(self.pull, self.ring, log=log)
        self.loads.split()
        self.duty = duty or Duty()
        self.rpm, self.torque = speeds() if rpm is None else np.asarray(rpm, float), TORQUES if torque is None else np.asarray(torque, float)
        self.I, self.g = self.duty.at(self.rpm, self.torque)     # [torque][rpm]
        self.r, self.phi = raster_axes()
        base, self.open = raster_reader(self.ring, self.r, self.phi)
        self.read = [across(self.open, k) @ base for k in ORDERS]
        self.full, self.Y, self.answers = [], [], []
        nn, nt = len(self.rpm), len(self.torque)
        for q, k in enumerate(ORDERS, start=1):
            c = self.loads.at(q, self.I, self.g).reshape(nt, nn, -1)
            top = k * D.MAX_RPM / 60
            hz = np.r_[60.0, 200.0, 450.0, 700.0, 1000.0, self.ring.hold["hz"], 1500.0, np.linspace(2000, top, int(np.clip(top / 1300, 3, 16)))]
            ans = Answer(self.ring, k, self.loads.shapes[q], np.unique(hz[hz <= top]))
            Y = np.array([c[:, j] @ ans.at(k * n / 60).T for j, n in enumerate(self.rpm)])                 # [rpm][torque][basis]
            self.answers.append(ans)
            self.full.append(ans.full)
            self.Y.append(Y)
            log(f"order {k}: {self.loads.shapes[q].shape[1]} load shapes, basis {ans.V.shape[1]}, {time.time() - t:.0f} s")

    def field(self, q, j=slice(None), i=slice(None)):
        """Raster displacement of order index q (mm, complex): [.., nr * np * 2]."""
        return self.Y[q][j, i] @ (self.read[q] @ self.full[q]).T

    def squeeze(self, most=16, log=print):
        """A few real shapes for all orders. The first is the stator's turning as a whole: near its own frequency it is larger than
        everything else, and it must not hide the rest. Orders whose phase between neighbouring cells is not zero come in complex
        pairs: both parts are kept together, so a truncated sum still fits its neighbour cell exactly."""
        nn, nt = len(self.rpm), len(self.torque)
        rr = np.repeat(self.r, len(self.phi))
        rigid = np.stack([np.zeros_like(rr), np.where(rr < R_BORE - 1e-6, rr / R_SLEEVE, 0)], 1).ravel()
        e0 = rigid / np.linalg.norm(rigid)
        size, W, spin = np.zeros(nn * nt), [], []
        for q, k in enumerate(ORDERS):
            B = self.read[q] @ self.full[q]
            Y = self.Y[q].reshape(-1, B.shape[1])
            spin.append(Y @ (e0 @ B) if k % CELLS == 0 else None)
            if k % CELLS == 0:
                B = B - np.outer(e0, e0 @ B)
            Q, R = np.linalg.qr(B)
            Z = Y @ R.T
            W.append((Q, Z))
            size += (np.abs(Z) ** 2).sum(1)
        w = 1 / np.sqrt(np.maximum(size, 1e-9 * size.max()))                                               # every operating point weighs the same
        best = None
        for turn in range(7):                                     # and those a common set of shapes serves badly weigh more the next time
            fam = {0: [], 1: []}
            for q, k in enumerate(ORDERS):
                Q, Z = W[q]
                U, s, _ = np.linalg.svd((Z * w[:, None]).T, full_matrices=False)
                X = (Q @ U[:, :16]) * s[:16]
                if k % CELLS == 0:
                    fam[0] += [X.real, X.imag]
                else:
                    fam[1].append(X if k % CELLS == 8 else X.conj())
            U0, s0, _ = np.linalg.svd(np.concatenate(fam[0], 1), full_matrices=False)
            U1, s1, _ = np.linalg.svd(np.concatenate(fam[1], 1), full_matrices=False)
            n0 = n1 = 0
            while 1 + n0 + 2 * n1 < most:                         # the most energy per real shape
                if 1 + n0 + 2 * n1 + 2 > most or s0[n0] ** 2 > s1[n1] ** 2 / 2:
                    n0 += 1
                else:
                    n1 += 1
            P0, P1 = U0[:, :n0], U1[:, :n1]
            left, co = np.zeros(nn * nt), []
            for q, k in enumerate(ORDERS):
                Q, Z = W[q]
                P = P0 if k % CELLS == 0 else P1 if k % CELLS == 8 else P1.conj()
                c = Z @ (P.conj().T @ Q).T
                co.append(c)
                left += (np.abs(Z) ** 2).sum(1) - (np.abs(c) ** 2).sum(1)
            e = np.sqrt(np.maximum(left, 0) / np.maximum(size, 1e-30))
            if best is None or e.max() < best[0]:
                best = (float(e.max()), float(np.median(e)), n0, n1, P0, P1, co)
            w = w * (0.35 + e / np.sqrt(np.mean(e ** 2)))
        worst, usual, n0, n1, P0, P1, co = best
        shape = np.concatenate([e0[:, None], P0, *[np.stack([P1[:, i].real, P1[:, i].imag], 1) for i in range(n1)]], 1)
        a = np.zeros((nn, nt, len(ORDERS), 1 + n0 + 2 * n1), complex)
        for q, k in enumerate(ORDERS):
            if k % CELLS == 0:
                a[:, :, q, 0] = spin[q].reshape(nn, nt)
                a[:, :, q, 1:1 + n0] = co[q].reshape(nn, nt, n0)
            else:
                c = co[q].reshape(nn, nt, n1)
                a[:, :, q, 1 + n0::2], a[:, :, q, 2 + n0::2] = c, (1j if k % CELLS == 8 else -1j) * c
        big = np.abs(shape).max(0)                                # a shape's largest displacement is 1; the amplitude carries the micrometres
        self.shape, self.a = (shape / big).T.reshape(-1, len(self.r), len(self.phi), 2), a * big * 1e3
        self.left_out = dict(worst_rms=worst, median_rms=usual, of="what is left when the stator's turning as a whole is taken off")
        log(f"the turning, {n0} shapes that repeat every cell and {n1} pairs that travel; left out of a point's motion: {100 * usual:.1f} % (median), {100 * worst:.1f} % at worst")

    # --------------------------------------------------------------------------------------------- the numbers with names
    def wave(self, rows, cols, comp, speed=False, minus=None):
        """Peak over the turn of the summed orders at raster points: [rpm][torque]. speed: of the velocity (mm/s)."""
        nr, np_ = len(self.r), len(self.phi)
        idx = np.array([(i * np_ + j) * 2 + comp for i in rows for j in cols])
        th = np.arange(180) / 180.0 * radians(45.0)
        out = np.zeros((len(self.rpm), len(self.torque)))
        sel = [m[idx] @ f for m, f in zip(self.read, self.full)]
        if minus is not None:
            sel = [s - m for s, m in zip(sel, minus)]
        for j, n in enumerate(self.rpm):
            d = 0.0
            for q, k in enumerate(ORDERS):
                u = self.Y[q][j] @ sel[q].T                        # [torque][points]
                if speed:
                    u = u * 1j * k * n * 2 * pi / 60
                d = d + (u[..., None] * np.exp(1j * k * th)).real
            out[j] = np.abs(d).max((1, 2))
        return out


# ------------------------------------------------------------------------------------------------------- natural frequencies
def natural(ring, m, count=12, near=300.0):
    """The undamped ring's natural frequencies (Hz) and motions (displacements of the cell's nodes) with m waves round it."""
    n, nw = ring.n, ring.nw
    Ks, Ms = ring.around(m)
    T = ring.tie(m)
    t = T.conj().T
    if nw:                                                        # in displacement and pressure, not symmetric: w2 B x = A x
        A = sp.bmat([[ring.K.real, -ring.C.real], [None, ring.H.real]], format="csc") + Ks.real
        B = sp.bmat([[ring.M, None], [ring.C.real.T, ring.Q.real]], format="csc") + Ms.real
    else:
        A, B = ring.K.real + Ks.real, ring.M + Ms.real
    A, B = (t @ A @ T).tocsc().astype(complex), (t @ B @ T).tocsc().astype(complex)
    s = -(2 * pi * near) ** 2                                     # below everything: nothing can be hit
    lu = spl.splu((A - s * B).tocsc())
    op = spl.LinearOperator(A.shape, matvec=lambda x: lu.solve(np.asarray(B @ x, complex)), dtype=complex)
    v, x = spl.eigs(op, k=count, which="LM", v0=np.ones(A.shape[0], complex), ncv=max(4 * count, 40))
    w2 = s + 1 / v
    f = np.sqrt(np.maximum(w2.real, 0)) / (2 * pi)
    i = np.argsort(f)
    return f[i], (T @ x[:, i])[:2 * n]


def breathing(ring, f, x):
    """Which of the natural motions without waves is the breathing: the largest share of radial motion that is the same all round."""
    w = ring.weight
    share = [abs((w * x[0::2, j]).sum()) ** 2 / (w.sum() * (w[:, None] * (np.abs(x[:, j].reshape(-1, 2)) ** 2)).sum()) for j in range(len(f))]
    return int(np.argmax(share)), share


# ------------------------------------------------------------------------------------------------------ the rest that moves
G_GRADE = 2.5e-3                                                  # m/s: ISO 21940-11, G 2.5
K_BEARING = 1.0e8                                                 # N/m, radial, a preloaded 6207 or 6206: assumed, as on the shaft's card


def orbit(rpm, k=K_BEARING):
    """The rotor's whirl from the unbalance G 2.5 leaves at 18,000 rpm, half in each balancing disc, both on one side: radius (um) in
    the middle of the stack and at the bearings, and the force on one bearing (N). The shaft as a beam, packs and magnets as mass."""
    import machined as T
    z = np.unique(np.concatenate([np.arange(-131.0, 158.1, 2.0), [-100.0, 99.5, -74.0, 74.0, 0.0]])) / 1000
    n = len(z)
    K, M = np.zeros((2 * n, 2 * n)), np.zeros((2 * n, 2 * n))
    packs = T.PACKS_KG + T.MAGNETS_KG + 0.48
    for i in range(n - 1):
        l, zm = z[i + 1] - z[i], 500 * (z[i] + z[i + 1])
        d = next(s[2] for s in D.SHAFT if s[0] <= zm <= s[1]) / 1000
        b = D.SHAFT_BORE / 1000 if zm > 10 else 0.0
        A, I = pi / 4 * (d * d - b * b), pi / 64 * (d ** 4 - b ** 4)
        mu = 7850 * A + (packs / 0.156 if abs(zm) < 78 else 0.0)
        e = 2.1e11 * I / l ** 3
        q = slice(2 * i, 2 * i + 4)
        K[q, q] += e * np.array([[12, 6 * l, -12, 6 * l], [6 * l, 4 * l * l, -6 * l, 2 * l * l], [-12, -6 * l, 12, -6 * l], [6 * l, 2 * l * l, -6 * l, 4 * l * l]])
        M[q, q] += mu * l / 420 * np.array([[156, 22 * l, 54, -13 * l], [22 * l, 4 * l * l, 13 * l, -3 * l * l], [54, 13 * l, 156, -22 * l], [-13 * l, -3 * l * l, -22 * l, 4 * l * l]])
    at = lambda x: 2 * int(np.argmin(np.abs(z - x / 1000)))
    for x in (-100.0, 99.5):
        K[at(x), at(x)] += k
    mass = float(M[0::2, 0::2].sum())
    U = mass * G_GRADE / (D.MAX_RPM * 2 * pi / 60)                # kg m: what the grade allows at full speed stays in the rotor at every speed
    out = dict(rpm=[], middle_um=[], bearing_um=[], bearing_N=[], force_N=[])
    for r in np.atleast_1d(rpm):
        w2 = (r * 2 * pi / 60) ** 2
        F_ = np.zeros(2 * n)
        F_[at(-74.0)] = F_[at(74.0)] = U / 2 * w2
        x = np.linalg.solve(K - w2 * M, F_)
        out["rpm"].append(float(r)), out["middle_um"].append(1e6 * float(x[at(0.0)])), out["force_N"].append(U * w2)
        b = max(abs(x[at(-100.0)]), abs(x[at(99.5)]))
        out["bearing_um"].append(1e6 * float(b)), out["bearing_N"].append(k * float(b))
    from scipy.linalg import eigh
    w = np.sqrt(eigh(K, M, eigvals_only=True, subset_by_index=[0, 2]))
    return {a: np.array(b) for a, b in out.items()}, dict(mass_kg=mass, unbalance_g_mm=U * 1e6, critical_rpm=(w * 60 / (2 * pi)).tolist())


def twist(ring=None, frame=None):
    """The stator turning as a whole on its hold in the housing: stiffness (Nm/rad), inertia (kg m2), frequency (Hz). frame: the inertia of
    what it is held in (kg m2), None for something that does not move."""
    h = (ring or Ring()).hold
    return dict(k_Nm_rad=h["k"], J_kg_m2=h["J"], hz=h["hz"] * sqrt(1 + (h["J"] / frame if frame else 0)))


def radiation(m, ka):
    """How well a cylinder of radius a radiates a wave pattern of m round it (infinitely long; Fahy and Gardonio 2007, ch. 3)."""
    from scipy.special import h1vp
    ka = np.maximum(ka, 0.01)
    return np.minimum(2 / (pi * ka) / np.minimum(np.abs(h1vp(int(abs(m)), ka)), 1e100) ** 2, 2.0)


def a_weight(f):
    """IEC 61672: the ear's A curve as a factor on amplitude."""
    f2 = np.maximum(f, 1e-3) ** 2
    ra = 12194.0 ** 2 * f2 ** 2 / ((f2 + 20.6 ** 2) * np.sqrt((f2 + 107.7 ** 2) * (f2 + 737.9 ** 2)) * (f2 + 12194.0 ** 2))
    return ra * 10 ** (2.0 / 20)


# -------------------------------------------------------------------------------------------------------------- the files
def functionals(S):
    """Sums of the nodal forces that have a name: the two teeth of the cell (radial, tangential) and the bars of its slots, by order,
    for every speed and torque: teeth [rpm][torque][order][2 teeth][2], bars [rpm][torque][order][12 bars][2], N, whole stack."""
    P, Lo = S.pull, S.loads
    a = np.degrees(np.arctan2(P.nodes[:, 1], P.nodes[:, 0]))
    nn, nt, no = len(S.rpm), len(S.torque), len(ORDERS) + 1
    raw = Lo.raw                                                  # [I][gamma][order][node][2]
    pick = []
    for j in (0, 1):                                              # nodes on the line between two pitches (slot axes, no iron tooth there) count half
        w = P.iron * ((a > 7.5 * j) & (a < 7.5 * (j + 1))) + 0.5 * P.iron * ((np.abs(a - 7.5 * j) < 1e-6) | (np.abs(a - 7.5 * (j + 1)) < 1e-6))
        pick.append([(w.astype(float), 0.0)])
    for sl in (0, 1):
        for l in range(1, D.LAYERS + 1):
            pick.append([((P.bar == 10 + l).astype(float), 0.0)] if sl else [((P.bar == l).astype(float) * P.copper, 0.0), ((P.bar == 20 + l).astype(float) * P.copper, radians(CELL))])
    out = np.zeros((nn, nt, no, len(pick), 2), complex)
    I, g = S.I.ravel(), S.g.ravel()
    for q in range(no):
        for i, terms in enumerate(pick):
            for d in (0, 1):
                v = sum((raw[:, :, q, :, d] @ w) * np.exp(1j * 8 * q * ph) for w, ph in terms)
                re, im = (RectBivariateSpline(Lo.Is, Lo.gs, f(v), kx=3, ky=3) for f in (np.real, np.imag))
                t = 0.0
                for b in D.SKEW:
                    ga = np.clip(g - F.P2 * b, Lo.gs[0], Lo.gs[-1])
                    t = t + np.exp(1j * radians(8 * q * b)) / len(D.SKEW) * (re(I, ga, grid=False) + 1j * im(I, ga, grid=False))
                out[:, :, q, i, d] = t.reshape(nt, nn).T
    return out[:, :, :, :2], out[:, :, :, 2:]


def over_turn(c, n=180):
    """The value over 45 degrees of the turn from its orders: c [.., order, ..] -> the same with th in the order's place."""
    th = np.arange(n) / n * radians(45.0)
    e = np.exp(1j * 8 * np.arange(c.shape[2])[:, None] * th)
    return np.einsum("jiq...,qt->jit...", c, e).real


def named(S, log=print):
    """The tables behind vib.* and force.*: [rpm][torque]."""
    r, phi = S.r, S.phi
    row = lambda x: int(np.argmin(np.abs(r - x)))
    teeth = [int(np.argmin(np.abs(phi - a))) for a in (3.75, 11.25)]
    some = list(range(0, len(phi) - 1, 5))
    um = 1e3
    # the stator's uniform turning, measured on the sleeve
    np_ = len(phi)
    ring_t = [(m[[(row(R_SLEEVE) * np_ + j) * 2 + 1 for j in range(0, np_ - 1)]] @ f).mean(0)[None] * (k % CELLS == 0) for k, m, f in zip(ORDERS, S.read, S.full)]
    vib = dict(tooth_radial=um * S.wave([0], teeth, 0), tooth_tangential=um * S.wave([0], teeth, 1), tooth_sway=um * S.wave([0], teeth, 1, minus=[m * RS / R_SLEEVE for m in ring_t]),
               yoke=um * S.wave([row(RY)], some, 0), sleeve=um * S.wave([row(R_SLEEVE)], some, 0), housing=um * S.wave([len(r) - 1], some, 0),
               housing_mm_s=S.wave([len(r) - 1], some, 0, speed=True))
    nn, nt = len(S.rpm), len(S.torque)
    # the stator's turning in its hold, and what one bolt's faces (or one screw's tip) carry of the torque and of its swing
    tw = np.stack([np.array([y @ m[0] for y in Y]) if k % CELLS == 0 else np.zeros((nn, nt), complex) for k, Y, m in zip(ORDERS, S.Y, ring_t)], 2)          # mm on the sleeve
    tw = np.concatenate([np.zeros((nn, nt, 1), complex), tw], 2)
    swing = np.abs(over_turn(tw)).max(2)
    vib["stator_twist_um"] = um * swing
    T = np.minimum(np.abs(S.torque)[None], S.duty.limit(S.rpm)[:, None])
    h = S.ring.hold
    carried = (T * 1e3 + abs(S.ring.spring) * swing / R_SLEEVE) / h["n"] / h["arm"]
    # the loudest order: A-weighted sound power of the housing as a plain cylinder
    c0, a0 = 343.0, r[-1] / 1e3
    p = np.radians(phi[:-1])
    loud = np.zeros((nn, nt, len(ORDERS)))
    for q, k in enumerate(ORDERS):
        A = S.read[q][[((len(r) - 1) * np_ + j) * 2 for j in range(np_ - 1)]] @ S.full[q]
        for j in range(-2, 3):
            m = -k + CELLS * round(k / CELLS) + CELLS * j
            v = np.abs(S.Y[q] @ (np.exp(-1j * m * p) @ A / len(p)))
            f = k * S.rpm / 60
            loud[:, :, q] += (v * (2 * pi * f * a_weight(f))[:, None]) ** 2 * radiation(m, 2 * pi * f / c0 * a0)[:, None]
    i = loud.argmax(2)
    vib["order"] = ORDERS[i].astype(float)
    vib["order_hz"] = vib["order"] * S.rpm[:, None] / 60
    ob, rotor = orbit(S.rpm)
    vib["rotor_um"] = np.repeat(ob["middle_um"][:, None], nt, 1)
    tooth, bars = functionals(S)
    t = over_turn(tooth)
    b = over_turn(bars)
    force = dict(tooth_pull_N=-tooth[:, :, 0, :, 0].real.mean(2), tooth_pull_swing_N=0.5 * (t[..., 0].max(2) - t[..., 0].min(2)).max(2), tooth_push_N=np.abs(t[..., 1]).max((2, 3)),
                 wire_N=np.hypot(b[..., 0], b[..., 1]).max((2, 3)), unbalance_N=np.repeat(ob["force_N"][:, None], nt, 1), **{h["force"]: carried})
    return vib, force, tooth, dict(rotor=rotor, orbit=ob, bars=bars)


def write(S, folder=GEN, log=print):
    """run_vibration.bin and .json (run_vibration_before.* for the hold compared with), each whole under another name first."""
    from em_export import dump
    name = "run_vibration" + ("" if S.ring.hold["kind"] == "after" else "_" + S.ring.hold["kind"])
    vib, force, tooth, more = named(S, log)
    c64 = lambda x: np.stack([x.real, x.imag], -1).astype("<f4")
    parts = dict(shape=S.shape.astype("<f4"), amplitude=c64(S.a), tooth_force=c64(tooth))
    tables, at, raw = {}, 0, b""
    for k, v in parts.items():
        tables[k] = dict(offset=at, shape=list(v.shape))
        raw += v.tobytes()
        at += v.size
    folder = Path(folder)
    tmp = folder / f"{name}.bin.tmp"
    tmp.write_bytes(raw)
    tight = lambda x: np.round(np.asarray(x, float).T, 5).tolist()
    pts = {f"vib.{k}": tight(v) for k, v in vib.items()} | {f"force.{k}": tight(v) for k, v in force.items()}
    d = dict(what="the trembling of the stator in its frame: magnetic forces by order, elastic answer of the plane, unbalance", orders=ORDERS.tolist(), modes=len(S.shape),
             rpm=S.rpm.tolist(), rpm_even=False, torque_Nm=S.torque.tolist(), torque_even=False, r_mm=S.r.tolist(), phi_deg=S.phi.tolist(), cell_deg=CELL,
             formula="d(r, p, c, th) = sum_m shape[m](r, p) * Re(sum_k amplitude[rpm][torque][k][m] * exp(i k (th - 15 deg * c))), micrometres, (radial, tangential); c = floor(phi / 15 deg), p = phi - 15 c",
             tables=dict(shape=tables["shape"], amplitude=tables["amplitude"]), layout=dict(shape="[modes][r][phi][radial, tangential]", amplitude="[rpm][torque][orders][modes][re, im]"),
             tooth_force=dict(**tables["tooth_force"], layout="[rpm][torque][order 0, 8, 16 ..][tooth 0 at 3.75 deg, tooth 1 at 11.25 deg][radial, tangential][re, im]", unit="N, whole stack",
                              formula="f(c, th) = f_0 + Re(sum_k f_k * exp(i k (th - 15 deg * c))); radial outwards, tangential towards +phi"),
             points=pts, nearest=["vib.order", "vib.order_hz"], operating_points=S.duty.source, left_out=S.left_out)
    d.update(more_of(S, more))
    j = folder / f"{name}.json.tmp"
    dump(j, d)
    tmp.replace(folder / f"{name}.bin")
    j.replace(folder / f"{name}.json")
    log("written:", folder / f"{name}.json", round((folder / f"{name}.json").stat().st_size / 1e6, 1), "MB,", f"{name}.bin", round(at * 4 / 1e6, 1), "MB")
    return d


ISLAM = dict(source="M. M. Islam, S. Marburg, Experimentelle Modalanalyse an monolithischen Statoren fuer Traktionsantriebe, DAGA 2021, 433-435, "
                    "https://pub.dega-akustik.de/DAGA_2021/data/articles/000328.pdf", bare_kg=16.5, wound_kg=21.9,
             bare_hz={"2": 735, "3": 1990, "4": 3642, "0": 6342}, wound_hz={"2": 691, "3": 1834, "4": 3739, "0": 5667},
             wound_damping_pct={"2": 0.589, "3": 1.847, "4": 1.486, "0": 1.120})
BARRI = dict(source="D. Barri et al., A Physical-Based Vibro-Acoustic Numerical Model of a Permanent Magnet Synchronous Motor, World Electr. Veh. J. 17, 216, 2026, "
                    "https://doi.org/10.3390/wevj17040216", winding_GPa=4.04, loss_factor=0.03, coolant="acoustic fluid between jacket and housing, 3 GPa")
HUANG = dict(source="C. Huang et al., Tangential Electromagnetic Force Array on the Vibration and Noise of Electric Axle, IEEE Access 11, 2023, 100001-100009, Table 1, Table 2, Fig. 2, "
                    "https://ira.lib.polyu.edu.hk/handle/10397/109645", wound_hz={"2": 688.2, "3": 1824.5}, od_mm=220, stack_mm=135)
ASSUMED = [
    dict(what=dict(tr="Oluktaki yalıtımın ve reçinenin rijitliği", en="Stiffness of the insulation and resin in the slot"), value="0.1 GPa",
         why=dict(tr="Böyle seçilince sargılı paketimizin eğilme frekansları, aynı çapta, aynı oluk ve kutup sayısında, firkete sargılı ölçülmüş bir statorun %5 yakınına düşer. Dişlerin ne kadar sallandığını en çok bu belirler: "
                     "0,5 GPa olsa (başka bir çalışmanın hesap değeri) dişler yarısından az sallanır, soluma frekansı %3 artar",
                  en="With it the bending frequencies of our wound stack fall within 5 % of those measured on a hairpin stator of the same diameter, slots and poles. It decides most how far the teeth sway: with 0.5 GPa (what another "
                     "work calculates with) they sway less than half as far, and the breathing frequency rises by 3 %"), source=HUANG["source"] + "; " + BARRI["source"]),
    dict(what=dict(tr="Sönüm", en="Damping"), value="loss factor 0.02 in the stack, 0.20 in the insulation, 0.01 in copper and sleeve, 0.03 in the bolted housing, 0.08 in the moving water",
         why=dict(tr="Sarılmış bir çekiş statorunda soluma için kritik sönümün %1,1'i, eğilme için %0,6-1,8'i ölçüldü; bu sayılarla bizimki %1,3 verir. Rezonansın yüksekliği sönümle ters orantılıdır: yarısı olsa titreşim iki katına çıkar",
                  en="On a wound traction stator 1.1 % of critical was measured for the breathing and 0.6 to 1.8 % in bending; with these numbers ours comes to 1.3 %. A resonance's height goes with one over the damping: at half of it "
                     "the trembling is twice as large"), source=ISLAM["source"]),
    dict(what=dict(tr="Gövde", en="Housing"), value="a plain ring 7.7 mm thick over the stack's length",
         why=dict(tr="Kaburgalı duvarın ortalaması. Suyun üstünde sekiz loblu bir kendi biçimi çıkar (3,8 kHz, 16. mertebe 14.000 d/dk yakınında): gerçek gövdede kaburgalar, ayaklar ve kapaklar bunu kaydırır ve böler. Ölçülmüş su gömlekli bir motorda da "
                     "gövdenin kutup sayısı kadar loblu biçimi bulundu",
                  en="The ribbed wall's average. On the water it has an eight-lobed mode of its own (3.8 kHz, order 16 near 14,000 rpm): in the real casting ribs, feet and shields shift and split it. On a measured water-jacketed motor the housing "
                     "was found to take as many lobes as the motor has poles"), source=BARRI["source"]),
    dict(what=dict(tr="Rulman rijitliği", en="Bearing stiffness"), value="100 N/um each", why=dict(tr="ön yüklü 6207 ve 6206, milin kartındaki varsayım", en="preloaded 6207 and 6206, as on the shaft's card"), source="assumed")]


def assumed(h):
    """ASSUMED with the stator's hold h in it."""
    after = h["kind"] == "after"
    return ASSUMED + [
        dict(what=dict(tr="Statorun gövdeye tutunuşu", en="The stator's hold in the housing"), value=f"{h['k']:.3g} Nm/rad, own frequency {h['hz']:.0f} Hz, loss factor {h['loss']:.3f}",
             why=dict(tr=("Gömleğin flanşı, kapağın on cıvatasıyla sıkılı" if after else "İki vidanın ucu, gömlekteki deliklerinde") + ". Gerçek kesitler üzerinde hesaplandı, motor dişli kutusuna bağlı sayıldı; ölçüm değil. Statorun bütün olarak hangi hızda salındığını bu belirler",
                      en=("The sleeve's flange, clamped by the shield's ten bolts" if after else "The tips of two screws in the sleeve's holes") + ". Computed on the real sections with the motor taken as bolted to its gearbox; not measured. It sets the speed at which "
                         "the stator swings as a whole"), source="hold.py, docs/motor/dogrulama_tutus.json")]


def damping_of(ring, m=0):
    """Share of critical damping of the breathing motion, from the energy lost in each material over a cycle."""
    f, x = natural(ring, m)
    j = breathing(ring, f, x)[0]
    u = x[:, j]
    lost, kept = (u.conj() @ (K @ u) for K in (ring.K.imag, ring.K.real))
    return float(f[j]), 0.5 * float(lost.real / kept.real)


def table_of_modes(mesh=None):
    """Natural frequencies with m waves round the ring: the bare stack, with its winding, and in the motor."""
    mesh = mesh or cell_mesh(1.0)
    kinds = dict(stack=dict(water=False, housing=False, sleeve=False, copper=False, twist=False), wound=dict(water=False, housing=False, sleeve=False, twist=False),
                 wound_with_ends=dict(water=False, housing=False, sleeve=False, twist=False, materials={COPPER: dict(rho=MATERIALS[COPPER]["rho"] * ENDS)}),
                 in_sleeve=dict(water=False, housing=False, twist=False), in_the_motor=dict())
    out, rings = {}, {}
    for k, kw in kinds.items():
        R = rings[k] = Ring(mesh=mesh, **kw)
        row = {}
        for m in (0, 2, 3, 4, 8):
            f, x = natural(R, m, 14)
            if m == 0:
                row["0"] = float(f[breathing(R, f, x)[0]])
            else:                                                 # the first whose stack bends (not the housing on its water, not a bar in its slot)
                w = np.where(np.isin(np.arange(R.n), np.unique(R.T[R.R == SHEET])), R.weight, 0)
                share = [(w[:, None] * np.abs(x[:, j].reshape(-1, 2)) ** 2).sum() / (R.weight[:, None] * np.abs(x[:, j].reshape(-1, 2)) ** 2).sum() for j in range(len(f))]
                good = [j for j in range(len(f)) if f[j] > 5 and share[j] > 0.35] or [int(np.argmax(np.where(f > 5, share, 0)))]
                row[str(m)] = float(f[good[0]])
        out[k] = row
        out[k + "_kg"] = 1e3 * CELLS * float(R.weight.sum())
    return out, rings


def more_of(S, more):
    """What stands beside the tables: natural frequencies, where the orders meet them, the rotor, the twist, what is assumed."""
    modes, rings = table_of_modes(S.ring.mesh)
    f0, zeta = damping_of(rings["in_the_motor"])
    wound_f, wound_z = damping_of(rings["wound"])
    tw, free = twist(S.ring), twist(S.ring, frame=0.11)
    o = more["orbit"]
    how = dict(after=("Stator, flanşı kapakla gövde arasında sıkılı olsa da bütün olarak yaylanır", "Clamped by its flange between housing and shield, the stator still springs as a whole"),
               before=("Stator, gövdeye yalnız iki vidanın ucuyla tutunduğu için bütün olarak da döner", "Held in the housing by the tips of two screws only, the stator also turns as a whole"))[S.ring.hold["kind"]]
    out = dict(natural_hz=dict(**modes, twist=tw["hz"], unit="Hz; key: waves round the ring, 0 the breathing"),
               breathing=dict(hz=f0, damping_pct=100 * zeta, meets_rpm={str(k): f0 * 60 / k for k in (24, 48, 72)}, wound_stack_alone=dict(hz=wound_f, damping_pct=100 * wound_z),
                              text=dict(tr="Bütün halka birden genişleyip daralır; ses yayan titreşim budur. 24. mertebe onu en üst hıza yakın, 48. mertebe orta hızda bulur; 48'i kademeli rotor paketleri ortalamada söndürür",
                                        en="The whole ring grows and shrinks at once: the motion that makes sound. Order 24 meets it near top speed, order 48 in the middle; the rotor's stepped packs cancel 48 in the average")),
               twist=dict(hz=tw["hz"], stiffness_Nm_rad=tw["k_Nm_rad"], inertia_kg_m2=tw["J_kg_m2"], meets_rpm={str(k): tw["hz"] * 60 / k for k in (24, 48)}, hz_if_the_frame_is_free=free["hz"],
                          text=dict(tr=how[0] + ": kendi frekansı hız aralığının içindedir ve hızlanırken geçilir. Aynı ölçülerde bir motorda 2.000 d/dk'da ölçülen ses sıçraması da böyle bir dönme biçiminden geliyordu (48. mertebe)",
                                    en=how[1] + "; its own frequency lies inside the speed range and is passed while gathering speed. The noise spike measured at 2,000 rpm on a motor of the same size came from such a twisting mode too (order 48)"),
                          source=HUANG["source"]),
               rotor=dict(**more["rotor"], grade="G2.5 at 18,000 rpm (ISO 21940-11)", bearing_N_per_um=K_BEARING / 1e6, orbit_um_at_18000=float(o["middle_um"][-1]), bearing_force_N_at_18000=float(o["bearing_N"][-1])),
               assumed=assumed(S.ring.hold), kind=dict(points="computed", natural_hz="computed", tooth_force="computed", damping="assumed", rotor="computed with an assumed bearing stiffness"),
               not_in_it=dict(en=["shapes that change along the axis, the housing's own modes with feet, ribs, box and end shields: the housing here is a plain ring, an estimate",
                                  "what the skew leaves over: the packs' forces of order 48 cancel in the average but pull the stack into a shape that changes along its length",
                                  "the inverter's ripple, eccentricity, magnetostriction, the end windings' own motion"],
                              tr=["eksen boyunca değişen biçimler, gövdenin ayakları, kaburgaları, kutusu ve kapaklarıyla kendi titreşimleri: buradaki gövde düz bir halkadır, tahmindir",
                                  "kademeli rotordan arta kalan: paketlerin 48. mertebe kuvvetleri ortalamada söner ama paketi boyunca değişen bir biçime çeker",
                                  "eviricinin dalgası, eksen kaçıklığı, manyetostriksiyon, sargı başlarının kendi hareketi"]))
    return out


def read(folder=GEN, name="run_vibration"):
    """The files as the scene reads them: the dictionary with shape, amplitude and tooth force as arrays."""
    d = json.loads((Path(folder) / f"{name}.json").read_text(encoding="utf-8"))
    raw = np.fromfile(Path(folder) / f"{name}.bin", "<f4")
    for k, t in (("shape", d["tables"]["shape"]), ("amplitude", d["tables"]["amplitude"]), ("force", d["tooth_force"])):
        n = int(np.prod(t["shape"]))
        a = raw[t["offset"]:t["offset"] + n].reshape(t["shape"])
        d["_" + k] = a if k == "shape" else a[..., 0] + 1j * a[..., 1]
    return d


def rebuild(d, rpm, torque, th, cell=0):
    """Displacements (um) on the raster at a rotor angle (degrees), from the files alone, as the scene does it."""
    R, T = np.array(d["rpm"]), np.array(d["torque_Nm"])
    j, i = (int(np.clip(np.searchsorted(x, v, side="right") - 1, 0, len(x) - 2)) for x, v in ((R, rpm), (T, torque)))
    s, t = (rpm - R[j]) / (R[j + 1] - R[j]), (torque - T[i]) / (T[i + 1] - T[i])
    A = d["_amplitude"]
    a = (A[j, i] * (1 - t) + A[j, i + 1] * t) * (1 - s) + (A[j + 1, i] * (1 - t) + A[j + 1, i + 1] * t) * s
    w = (a * np.exp(1j * np.radians(np.array(d["orders"]) * (th - CELL * cell)))[:, None]).real.sum(0)
    return np.tensordot(w, d["_shape"], 1)


def bend(d, xy, rpm, torque, th):
    """Points of the stator (mm, the machine's frame) and their displacement (mm) at a rotor angle, from the files."""
    r, a = np.hypot(*xy.T), np.degrees(np.arctan2(xy[:, 1], xy[:, 0])) % 360.0
    c = np.minimum(np.floor(a / CELL).astype(int), CELLS - 1)
    R, P = np.array(d["r_mm"]), np.array(d["phi_deg"])
    i = np.clip(np.searchsorted(R, r, side="right") - 1, 0, len(R) - 2)
    s = np.clip((r - R[i]) / (R[i + 1] - R[i]), 0, 1)[:, None]
    q = (a - CELL * c) / CELL * (len(P) - 1)
    j = np.clip(q.astype(int), 0, len(P) - 2)
    t = (q - j)[:, None]
    fields = np.stack([rebuild(d, rpm, torque, th, k) for k in range(CELLS)])
    u = ((fields[c, i, j] * (1 - t) + fields[c, i, j + 1] * t) * (1 - s) + (fields[c, i + 1, j] * (1 - t) + fields[c, i + 1, j + 1] * t) * s) * 1e-3
    e = np.radians(a)
    return np.stack([u[:, 0] * np.cos(e) - u[:, 1] * np.sin(e), u[:, 0] * np.sin(e) + u[:, 1] * np.cos(e)], 1)


def picture(d, path, points, th=0.0, most=2.5):
    """The ring bent, one panel for each (rpm, torque), enlarged until the largest displacement is `most` mm: for the eye."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import PolyCollection
    from shapely import affinity
    fine = lambda c: np.concatenate([np.linspace(a, b, max(2, int(np.hypot(*(b - a)) / 0.5) + 1))[:-1] for a, b in zip(c[:-1], c[1:])])
    sheet = L.stator_sheet(0.02)
    q = np.radians(np.linspace(0, 360, 1441))
    ring = lambda r: np.c_[r * np.cos(q), r * np.sin(q)]
    bars = [np.asarray(affinity.rotate(box(D.layer_radius(k) - D.WIRE_H / 2, -D.WIRE_W / 2, D.layer_radius(k) + D.WIRE_H / 2, D.WIRE_W / 2), D.slot_angle(s), origin=(0, 0)).exterior.coords)
            for s in range(D.SLOTS) for k in range(1, D.LAYERS + 1)]
    fig, ax = plt.subplots(2, len(points), figsize=(11 * len(points), 21), squeeze=False)
    for n, (rpm, torque) in enumerate(points):
        out = fine(np.asarray(sheet.exterior.coords))
        ins = [fine(np.asarray(h.coords)) for h in sheet.interiors]
        parts = [(out, "#8fa3b5"), *[(h, "#ffffff") for h in ins]] if len(ins) else [(out, "#8fa3b5")]
        big = max(np.abs(rebuild(d, rpm, torque, x)).max() for x in np.linspace(0, 45, 7)) * 1e-3
        f = most / big
        for a in ax[:, n]:
            move = lambda x: x + f * bend(d, x, rpm, torque, th)
            hs = np.concatenate([move(ring(d["r_mm"][-1])), move(ring(R_BORE))[::-1]])
            sl = np.concatenate([move(ring(R_SLEEVE)), move(ring(RY + 1e-3))[::-1]])
            a.add_collection(PolyCollection([hs], facecolors="#d8d2c4", edgecolors="k", linewidths=0.4))
            a.add_collection(PolyCollection([sl], facecolors="#c9dbe6", edgecolors="k", linewidths=0.4))
            for x, col in parts:
                a.add_collection(PolyCollection([move(x)], facecolors=col, edgecolors="k", linewidths=0.4))
            a.add_collection(PolyCollection([move(x) for x in bars], facecolors="#d08a4a", edgecolors="k", linewidths=0.3))
            a.plot(*ring(RY).T, "r:", lw=0.6)
            a.plot(*ring(RS).T, "r:", lw=0.6)
            a.set_aspect("equal")
            a.set_title(f"{rpm:.0f} rpm, {torque:.0f} Nm, enlarged {f:.0f} x, rotor angle {th:.1f} deg, largest {1e3 * big:.3f} um", fontsize=11)
        ax[0, n].set_xlim(-135, 135), ax[0, n].set_ylim(-135, 135)
        ax[1, n].set_xlim(68, 132), ax[1, n].set_ylim(-6, 58)
    fig.tight_layout()
    fig.savefig(path, dpi=60)
    plt.close(fig)


# -------------------------------------------------------------------------------------------------------------- the checks
def ring_exact(m, R, h, E_, nu, rho):
    """Natural frequency (Hz) of a plain ring in plane stress with m waves: m = 0 the breathing of a thick ring, from Bessel functions;
    m >= 2 the bending of a ring with shear and rotary inertia left out (Hoppe 1871, Love), good for thin rings."""
    if m == 0:
        from scipy.optimize import brentq
        from scipy.special import jv, yv
        a, b, c = R - h / 2, R + h / 2, sqrt(E_ / (1 - nu * nu) / rho)
        s = lambda f, r, k: k * f(0, k * r) - (1 - nu) / r * f(1, k * r)                                     # radial stress of J1 and Y1
        det = lambda k: s(jv, a, k) * s(yv, b, k) - s(jv, b, k) * s(yv, a, k)
        k0 = 1 / (R * sqrt(1 - nu * nu)) * (1 - nu * nu)
        k = np.linspace(0.6 / R, 1.4 / R, 400)
        v = np.array([det(x) for x in k])
        j = np.nonzero(v[:-1] * v[1:] < 0)[0][0]
        del k0
        return brentq(det, k[j], k[j + 1]) * c / (2 * pi)
    return m * (m * m - 1) / sqrt(m * m + 1) * sqrt(E_ * h * h / 12 / rho) / R ** 2 / (2 * pi)


def plain_ring(R, h, material, f=1.0):
    """The same solver on a plain ring."""
    half = 180.0 / D.SLOTS
    c = wedge(R - h / 2, R + h / 2, 0, half)
    m = ring_copies(mirror(make([c.exterior], [(c, SHEET)], Size(min(2.5, 0.45 * h) * f)), half), 2 * half, 2)
    return Ring(mesh=m, materials={SHEET: material}, water=False, housing=False, sleeve=False, copper=False, twist=False)


def tooth_by_hand():
    """How far one tooth's tip gives sideways under 1 N on its face, um: a beam of the tooth's own width from its root at the slot's bottom,
    bending and shear, and the root's own give (a half-plane under a moment: Weber and Banaschek's gear tooth, 5.2 M / (E b s^2))."""
    from scipy.integrate import quad
    E_, G, b = 200e3, 200e3 / 2.58, D.STACK_L * D.STACK_FACTOR
    x0, x1 = D.STATOR_ID / 2 + 0.35, D.SLOT_BOTTOM_R
    s = lambda r: 2 * (max(r, D.SLOT_TOP_R) * sin(pi / D.SLOTS) - D.SLOT_W / 2 * cos(pi / D.SLOTS))
    bend = quad(lambda r: (r - x0) ** 2 * 12 / (E_ * b * s(r) ** 3), x0, x1)[0]
    shear = quad(lambda r: 1.2 / (G * b * s(r)), x0, x1)[0]
    L_, s1 = x1 - x0, s(x1)
    root = (5.2 * L_ ** 2 / s1 ** 2 + 2 * 1.0 * L_ / s1 + 1.4 * (1 + 0.294)) / (E_ * b)
    return 1e3 * (bend + shear + root), 1e3 * bend, 1e3 * shear, 1e3 * root


def checks(log=print):
    """The rows of docs/motor/dogrulama_titresim.json."""
    from verify import entry
    out = []
    de = lambda x, n=1: f"{x:.{n}f}".replace(".", ",")
    # 1. the solver on a ring with an exact answer
    mat = dict(E=200e3, nu=0.29, rho=7600e-12, length=1.0, loss=0.0)
    R_, h = 101.75, 16.5
    ex = ring_exact(0, R_, h, 200e3, 0.29, 7600e-12)
    f, x = natural(plain_ring(R_, h, mat), 0, 6)
    v = float(f[breathing(plain_ring(R_, h, mat), f, x)[0]])
    out.append(entry("ring_breathing", "Düz halkanın soluması", "Breathing of a plain ring", v, ex, "Hz", 100 * (v / ex - 1), "exact solution", dict(tr="Rayleigh, Theory of Sound; düzlem gerilme, Bessel işlevleriyle", en="Rayleigh, Theory of Sound; plane stress, by Bessel functions"),
                     "Statorun sırtı kadar kalın (16,5 mm) düz bir çelik halkanın genişleyip daraldığı frekans; kesin çözümü vardır", "The frequency at which a plain steel ring as thick as the stator's back (16.5 mm) grows and shrinks; "
                     "its exact answer is known"))
    thin = 2.0
    ex = ring_exact(2, R_, thin, 200e3, 0.29, 7600e-12)
    v = float(natural(plain_ring(R_, thin, mat), 2, 4, near=20.0)[0][0])
    out.append(entry("ring_oval", "İnce halkanın ovalleşmesi", "Ovalling of a thin ring", v, ex, "Hz", 100 * (v / ex - 1), "exact solution", "Hoppe 1871; A. E. H. Love, Treatise on the Mathematical Theory of Elasticity, art. 293",
                     "2 mm kalınlığında bir halkanın iki dalgalı eğilme frekansı: hücre hesabının, yanları arasındaki faz ile bütün halkayı verdiğini sınar",
                     "The bending frequency with two waves of a ring 2 mm thick: tests that one cell with a phase between its sides stands for the whole ring"))
    # 2. meshes
    rows = []
    for size in (1.6, 1.0, 0.6):
        R = Ring(size)
        f, x = natural(R, 0, 10)
        rows.append(dict(size=size, nodes=R.n, breathing_hz=float(f[breathing(R, f, x)[0]]), oval_hz=float(natural(R, 2, 6)[0][0])))
        g = np.zeros((2 * R.n + R.nw, 1))
        top = np.nonzero((np.abs(R.r - RS) < 1e-6) & (np.abs(R.a - 3.75) < 2.5))[0]
        g[2 * top + 1, 0] = 1.0 / len(top)
        rows[-1]["tooth_um_per_100N"] = float(1e5 * np.abs(R.solve(8, 840.0, g)[2 * top + 1, 0]).mean())
    a, b = rows[1]["breathing_hz"], rows[2]["breathing_hz"]
    out.append(entry("mesh", "Ağ sıklığı", "Mesh density", a, b, "Hz", 100 * (a / b - 1), "computed another way", dict(tr="üç ağ", en="three meshes"), "Bütün motorun soluma frekansı üç ağda aynı kalmalı",
                     "The breathing frequency of the whole assembly must stay the same on three meshes", table=rows))
    # 3. forces: the nodal forces' moment against the solver's torque
    P = Pull()
    best = max((p for p in F.WORK.joinpath(F.geometry_key()).glob("s_500.0_*_f1.00.npz")), key=lambda p: float(np.load(p)["T"].mean()))
    d = dict(np.load(best))
    c = P.orders(d["u"], 96)
    r = np.hypot(*P.nodes.T)
    T = -CELLS * float((c[0, :, 1].real * r * (P.iron | P.copper)).sum()) * 1e-3
    ref = float(d["T"].mean())
    out.append(entry("force_torque", "Dişlerdeki kuvvetten tork", "Torque from the forces on the teeth", T, ref, "Nm", 100 * (T / ref - 1), "computed another way", "field.py",
                     "Dişlere ve bakıra düğüm düğüm verilen manyetik kuvvetlerin momenti, alan çözümünün torkuna eşit olmalı (500 A, tek dilim)",
                     "The moment of the magnetic forces handed node by node to teeth and copper must equal the field solution's torque (500 A, one slice)"))
    # 4. by hand: a bare tooth
    hand, *parts = tooth_by_hand()
    R = Ring(1.0, water=False, housing=False, sleeve=False, copper=False, twist=False)
    g = np.zeros((2 * R.n, 1))
    top = np.nonzero((np.abs(R.r - RS) < 1e-6) & (np.abs(R.a - 3.75) < 3.3))[0]
    g[2 * top + 1, 0] = 1.0 / len(top)
    u = R.solve(12, 50.0, g)[:, 0]                                # neighbours pushed against each other: the ring does not turn
    back = np.nonzero((np.abs(R.r - RY) < 1e-6) & (np.abs(R.a - 3.75) < 2))[0]
    v = 1e3 * float(np.abs(u[2 * top + 1].mean() - u[2 * back + 1].mean()))
    out.append(entry("tooth_hand", "Çıplak dişin yana esnemesi, elle", "A bare tooth's give sideways, by hand", 100 * v, 100 * hand, "µm", 100 * (v / hand - 1), "calculated by hand",
                     "Euler-Bernoulli kirişi, kayma, kökün esnemesi (Weber, Banaschek 1953)", "Sargısız dişin ucuna 100 N: dişi değişken kesitli bir kiriş sayan el hesabı. Oluktaki sargı aynı dişin esnemesini yarıya indirir",
                     "100 N on the tip of a tooth without winding: the tooth taken as a beam of its own width. The winding in the slots halves the same tooth's give", parts_um=[100 * x for x in parts]))
    # 5. measured stators of the class
    modes, _ = table_of_modes()
    ours, theirs = modes["wound_with_ends"], HUANG["wound_hz"]
    e = {m: 100 * (ours[m] / theirs[m] - 1) for m in theirs}
    out.append(entry("measured_twin", "Ölçülmüş stator: 48 oluk, 8 kutup, firkete sargı, 220 mm", "A measured stator: 48 slots, 8 poles, hairpins, 220 mm", ours["2"], theirs["2"], "Hz", e["2"], "published measurement", HUANG["source"],
                     f"Bizimkiyle aynı dış çapta, aynı oluk ve kutup sayısında, 135 mm boyunda (bizimki 140) sargılı bir statorun ovalleşme frekansı, çekiçle ölçülmüş; üç dalgada fark %{de(e['3'])}. Yalıtımın rijitliği bu iki sayıya bakılarak seçildi, "
                     "iç ölçüleri de yayımlanmamış: bu yüzden tam bir sınama değil, modelin aynı yerde durduğunun gösterilmesidir",
                     f"The ovalling frequency, measured with a hammer, of a wound stator with our outer diameter, slots and poles, 135 mm long (ours 140); with three waves the difference is {e['3']:.1f} %. The insulation's stiffness was chosen with "
                     "these two numbers in sight and the inner dimensions are not published: so this is no full test, it shows that the model stands in the same place",
                     table=[dict(waves=int(m), ours_hz=ours[m], measured_hz=theirs[m], error_pct=e[m]) for m in theirs]))
    for k, tr, en, ours, theirs in (("measured_bare", "Ölçülmüş çekiş statoru, sargısız", "A measured traction stator, bare", modes["stack"], ISLAM["bare_hz"]),
                                    ("measured_wound", "Ölçülmüş çekiş statoru, sargılı", "A measured traction stator, wound", modes["wound"], ISLAM["wound_hz"])):
        e = {m: 100 * (ours[m] / theirs[m] - 1) for m in ("2", "3", "4", "0")}
        kg = modes["stack_kg"] if k.endswith("bare") else modes["wound_kg"]
        out.append(entry(k, tr, en, ours["0"], float(theirs["0"]), "Hz", e["0"], "published measurement", ISLAM["source"],
                         f"Başka bir motorun, ölçüleri yayımlanmamış ama kütlesi bizimkine yakın ({de(ISLAM['bare_kg'] if k.endswith('bare') else ISLAM['wound_kg'])} kg; bizimki {de(kg)} kg) statoru; soluma frekansı. Eğilme biçimlerinde fark "
                         + ", ".join(f"{m} dalgada %{de(e[m])}" for m in ("2", "3", "4")) + ". Bir doğrulama değil, bir karşılaştırma: aynı sınıftan bir parçanın aynı yerde titrediğini gösterir",
                         f"Another motor's stator: its dimensions are not published, its mass is close to ours ({ISLAM['bare_kg'] if k.endswith('bare') else ISLAM['wound_kg']} kg; ours {kg:.1f} kg); breathing frequency. In bending the difference is "
                         + ", ".join(f"{e[m]:.1f} % with {m} waves" for m in ("2", "3", "4")) + ". Not a validation but a comparison: a part of the same class trembles in the same place",
                         table=[dict(waves=int(m), ours_hz=ours[m], measured_hz=theirs[m], error_pct=e[m]) for m in ("2", "3", "4", "0")]))
    for c_ in out:
        log("check", c_["id"], round(c_["value"], 4), "against", round(c_["reference"], 4), c_["unit"], "->", round(c_["error_pct"], 3), "%")
    return out


def write_checks(log=print):
    from em_export import dump
    from verify import entry
    rows = checks(log)
    h, d = hold("after"), read()                                  # what the tables say of the stator's own swing at full torque
    swing = np.array(d["points"]["vib.stator_twist_um"][int(np.argmax(d["torque_Nm"]))])
    top, at = float(swing.max()), d["rpm"][int(swing.argmax())]
    far = json.loads((GEN / "run_hold.json").read_text(encoding="utf-8"))["after"]["points"]["full_torque"]["worst_um"]
    rows.insert(4, entry("hold_swing", "Statorun tutuşunda salınması", "The stator's swing in its hold", top, far, "µm", 100 * (top / far - 1), "computed another way", "hold.py",
                         "Tam torkta, kendi frekansından geçerken. hold.py aynı salınımı gerçek kesitlerin burulmasından bulur ve gömleğin flanştan en uzak ucunu verir, orası en çok sallanır; buradaki sayı paket boyunun ortalamasıdır",
                         "At full torque, passing its own frequency. hold.py finds the same swing from the twist of the real sections and gives the sleeve's end farthest from the flange, which swings most; the number here is the average over the stack"))
    tr = lambda x, n=1: f"{x:,.{n}f}".translate(str.maketrans(",.", ".,"))
    dump(DOC, dict(title=dict(tr="Çalışan motorun titreşimi ne kadar doğru?", en="How right is the running motor's trembling?"),
                   what=dict(tr="Titreşim hesabının sınandığı sorular; her satırda bizim sayımız, karşılaştırılan sayı ve aradaki fark",
                             en="The questions the trembling's calculation was put to; in each row our number, the number it is held against, and the difference"),
                   kinds=dict(value="computed", reference="see reference_kind"), geometry=F.geometry_key(),
                   assumptions=dict(
                       tr=["Hesap eksene dik düzlemde: kapaklar, ayaklar, kutu, sargı başları ve eksen boyunca değişen biçimler yok; gövde düz bir halka sayıldı, sayısı tahmindir",
                           "Sönüm soluma için kritik sönümün %1,3'ü; ölçülmüş bir çekiş statorunda %1,1. Yarısı olsa rezonansta titreşim iki katına çıkar",
                           "Oluktaki yalıtımla reçine 0,1 GPa: ölçülmüş benzer bir statora bakılarak seçildi. Dişlerin ne kadar sallandığını en çok bu belirler",
                           "Gömlek gövdenin içinde kayar; gövdeyi titreten, aradaki suyun basıncıdır. O-ringlerin yaylığı bunun yanında çok küçüktür",
                           f"Statoru dönmeye karşı gömleğinin flanşı tutar, kapağın on cıvatasıyla sıkılı: {tr(h['k'] / 1e6)} milyon Nm/rad (hesap, ölçüm değil; dogrulama_tutus.json)",
                           f"Flanş da biraz esner, stator bütün olarak salınır: {tr(at, 0)} d/dk'dan geçerken, tam torkta {tr(top)} µm",
                           "Kuvvetler dört rotor paketinin ortalamasıdır: 48. mertebe ortalamada büyük ölçüde söner, paket boyunca kalan payı hesapta yok",
                           "Akım saf sinüs; eviricinin dalgası, eksen kaçıklığı ve sacın mıknatıslanınca uzaması yok. Rotorun balansı G2,5, rulmanlar 100 N/µm (varsayım)"],
                       en=["The calculation is in the plane across the axis: no end shields, feet, box, end windings, no shape that changes along the axis; the housing is a plain ring, its number an estimate",
                           "Damping for the breathing 1.3 % of critical; 1.1 % measured on a traction stator. At half of it the trembling at resonance is twice as large",
                           "Insulation and resin in the slot 0.1 GPa: chosen with a measured stator of the kind in sight. It decides most how far the teeth sway",
                           "The sleeve slides in the housing; what shakes the housing is the pressure of the water between them. The o-rings' springiness is very small beside it",
                           f"The sleeve's flange, clamped by the shield's ten bolts, keeps the stator from turning: {h['k'] / 1e6:.1f} million Nm/rad (computed, not measured; dogrulama_tutus.json)",
                           f"The flange gives a little too, and the stator swings as a whole: {top:.1f} µm at full torque as the motor passes {at:,.0f} rpm",
                           "The forces are the average of the rotor's four packs: order 48 largely cancels in it, and what is left of it along the stack is not in the calculation",
                           "The current is a pure sine; no inverter ripple, no eccentricity, no magnetostriction. Rotor balanced to G2.5, bearings 100 N/µm (assumed)"]),
                   checks=rows))


if __name__ == "__main__":
    kind = sys.argv[sys.argv.index("--hold") + 1] if "--hold" in sys.argv else "after"
    if "--check" in sys.argv:
        write_checks()
    elif "--read" in sys.argv:
        o = read(name="run_vibration" + ("" if kind == "after" else "_" + kind))
        print({k: v for k, v in o.items() if not k.startswith("_") and k not in ("points", "rpm", "torque_Nm", "r_mm", "phi_deg")})
    else:
        S_ = Sweep(Ring(held=kind))
        S_.squeeze()
        write(S_)
