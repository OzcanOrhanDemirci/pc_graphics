"""Scene "motor": the motor at work, second half: the heat. A network of temperatures generated from dims.py, solved here and,
frame by frame, by the scene.

    python tools/motor/thermal.py                assets/motor/gen/run_thermal.json, then every duty: after the pull-away, settled,
                                                 what limits, and the torque the motor could hold for ever at each speed
    python tools/motor/thermal.py --sens         every uncertain value to the ends of its published range: which one moves what
    python tools/motor/thermal.py --check        the checks, into docs/motor/dogrulama_isi.json

run_map.py's losses go in. RUNNING.md is the agreement on the files.

THE NETWORK. Every body that is round is cut into rings over its radius and its length ("domain": a tensor grid of nodes, the
outermost nodes on the body's surfaces); a node stands for its ring's whole circumference, so a tooth and the copper beside it
are two domains at one place. Between nodes stand conductances: metal by its section, contacts and films by their area. What
turns the rotor's air changes with the speed ("laws"). The coolant is a row of nodes along its helix, each fed by the one
before it. Copper losses follow the temperature of the very node they arise in.

What a number is worth: every value with a spread in the literature stands in P below with its range and its source; the
middle of the range is used, none is tuned to an outcome. --sens tells what the range does to the hottest spot.
"""
import json
import os
import sys
import time
from collections import defaultdict
from math import cos, exp, log, pi, radians, sin, sqrt, tanh
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMBA_NUM_THREADS"):
    os.environ.setdefault(_v, "2")

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spl

import dims as D
import field as F
import run_map as R
from em_export import dump

GEN = F.GEN
LAYERS = [D.layer_radius(k) for k in range(1, D.LAYERS + 1)]

# ------------------------------------------------------------------------------------------------- values with a spread
# name: (value used, low, high, unit, source)
P = dict(
    k_sheet=(22.0, 20.6, 23.0, "W/mK", "measured, four motor steels: Cousineau, Bennion et al., Int. J. Heat Mass Transfer 129, 2019 (OSTI 1476248), table 2"),
    r_sheets=(2.25e-4, 1.7e-4, 2.8e-4, "m2K/W", "between two sheets, measured at 138 to 552 kPa: the same paper, fig. 8"),
    r_shrink=(3.0e-4, 2.0e-4, 4.5e-4, "m2K/W", "stator to aluminium jacket: measured 1.5 to 2.5e-4 at 5.5 to 9.7 MPa, their model taken to this fit's 2 to 4 MPa: "
              "Cousineau et al., J. Thermal Sci. Eng. Appl. 10, 2018 (OSTI 1437928)"),
    k_enamel=(0.22, 0.17, 0.26, "W/mK", "polyimide and PEEK wire films, makers' data"),
    k_liner=(0.18, 0.13, 0.25, "W/mK", "0.18 measured on the Leaf motor's liner (OSTI 1860480, table 2); dry aramid paper 0.13 to 0.14, resin-soaked more"),
    k_fill=(0.12, 0.03, 0.30, "W/mK", "what fills the 0.03 mm of play on either side of the liner: air alone 0.03, resin alone 0.3. Liner and play together then pass 580 W/m2K; measured: "
            "some 1500 on flat-wire motorettes (Salimath, Chalmers, 2021), 260 on the Leaf's stranded winding (OSTI 1860480)"),
    h_end=(1.0, 0.5, 1.6, "-", "factor on the air film in the end spaces, h = 15 + 6 v^0.9 (after Boglietti and Cavagnino, as tabled in Altair Flow Simulator's manual, Motor End Space); "
           "v a quarter of the rotor's rim speed, for a rotor without fan blades"),
    nu_gap=(1.0, 0.8, 1.4, "-", "factor on Becker and Kaye's heat transfer in the gap, measured on smooth cylinders; the slots' mouths add to it"),
    r_rotor_shaft=(2.0e-4, 1.0e-4, 5.0e-4, "m2K/W", "shrink fit of the packs on the shaft; the measured stator fit as a guide"),
    bearing=(1.0, 0.5, 2.0, "-", "factor on the bearings' conductance"),
    h_out=(8.0, 5.0, 12.0, "W/m2K", "the housing in still air: natural convection and radiation of cast aluminium"),
    h_coolant=(1.0, 0.85, 1.2, "-", "factor on Gnielinski's film in the helical channel"),
    oil=(0.25, 0.1, 0.5, "-", "how much of the shaft's end the gearbox's oil wets: share of the film on a cylinder turning in oil"),
)

# plain material data: conductivity W/mK, density kg/m3, specific heat J/kgK
CU, AL, CAST, SHAFT, RING, CERAMIC, NDFEB = (385.0, 8940.0, 390.0), (172.0, 2700.0, 900.0), (130.0, 2680.0, 910.0), (42.0, 7850.0, 475.0), \
    (42.0, 7810.0, 475.0), (25.0, 3230.0, 800.0), (8.0, 7550.0, 460.0)
SHEET_CP = 463.0
COOLANT = dict(name="water and ethylene glycol 50/50 by volume at 65 C", rho=1043.0, cp=3525.0, k=0.405, mu=1.15e-3, flow_l_min=10.0)
HALL_C = 25.0
OIL_C = 80.0                                                                  # the gearbox's oil on the far side of the seal, assumed
LAW_RPM = np.arange(0, D.MAX_RPM + 1, 1000)


def card_mass(part, back):
    """Mass of a part (all copies), kg, from its card; back: the value the parts gave, if they are not there."""
    try:
        d = json.loads((GEN / f"{part}.json").read_text(encoding="utf-8"))
        return float(d["mass_g"]) * (len(d["instances"]) if d.get("instances") else 1) * 1e-3
    except (OSError, KeyError, ValueError):
        return back


# ------------------------------------------------------------------------------------------------------------- the network
def edges_of(x):
    """The borders of the rings round nodes at x."""
    x = np.asarray(x, float)
    return np.r_[x[0], 0.5 * (x[1:] + x[:-1]), x[-1]]


class Net:
    def __init__(self):
        self.domains, self.ix, self.C = [], {}, []
        self.G, self.Gr, self.laws, self.flow, self.fixed = defaultdict(float), defaultdict(float), [], [], []
        self.src = defaultdict(lambda: defaultdict(float))
        self.probes, self.parts = {}, []

    def domain(self, name, r, z):
        r, z = np.atleast_1d(np.asarray(r, float)), np.atleast_1d(np.asarray(z, float))
        first = len(self.C)
        self.C += [0.0] * (len(r) * len(z))
        self.domains.append(dict(name=name, r=r, z=z, first=first))
        self.ix[name] = first + np.arange(len(r) * len(z)).reshape(len(z), len(r))
        return self.ix[name]

    def edge(self, a, b, g):
        if g > 0 and a != b:
            self.G[(min(int(a), int(b)), max(int(a), int(b)))] += float(g)

    def law(self, name, f):
        for i, l in enumerate(self.laws):
            if l["name"] == name:
                return i
        self.laws.append(dict(name=name, rpm=LAW_RPM, value=np.array([float(f(n)) for n in LAW_RPM])))
        return len(self.laws) - 1

    def edge_rpm(self, a, b, scale, law):
        if scale > 0:
            self.Gr[(min(int(a), int(b)), max(int(a), int(b)), law)] += float(scale)

    def body(self, name, r, z, mat, share=lambda r: 1.0, kr=None, kz=None, stretch=None):
        """A round body: rings over r and z. share(r): how much of the circumference is metal; stretch(z): path length per
        length of axis. Conductances and heat capacity from its material."""
        ix = self.domain(name, r, z)
        r, z = np.atleast_1d(np.asarray(r, float)), np.atleast_1d(np.asarray(z, float))
        k, rho, cp = mat
        kr, kz = kr or (lambda x: k), k if kz is None else kz
        rb, zb = edges_of(r), edges_of(z)
        fine = lambda a, b: np.linspace(a, b, 41)
        A = np.array([np.trapezoid([2 * pi * x * share(x) for x in fine(a, b)], fine(a, b)) for a, b in zip(rb[:-1], rb[1:])]) * 1e-6
        dz = np.diff(zb) * 1e-3
        for j in range(len(z)):
            for i in range(len(r)):
                self.C[ix[j, i]] += rho * cp * A[i] * dz[j]
            for i in range(len(r) - 1):
                x = fine(r[i], r[i + 1])
                self.edge(ix[j, i], ix[j, i + 1], dz[j] * 1e0 / np.trapezoid([1 / (2 * pi * y * share(y) * kr(y)) for y in x], x))
        for j in range(len(z) - 1):
            for i in range(len(r)):
                self.edge(ix[j, i], ix[j + 1, i], kz * A[i] / ((z[j + 1] - z[j]) * 1e-3))
        return ix

    def heat(self, loss, nodes, weights=None):
        n = np.asarray(nodes).ravel()
        w = np.ones(len(n)) if weights is None else np.broadcast_to(weights, np.shape(nodes)).ravel()
        for a, b in zip(n, w / w.sum()):
            self.src[loss][int(a)] += float(b)

    def probe(self, name, nodes, how="mean", weights=None):
        self.probes[name] = dict(nodes=np.asarray(nodes).ravel(), how=how)

    # ------------------------------------------------------------------------------------------------------ and its solution
    def freeze(self):
        """Arrays for the solver."""
        n = len(self.C)
        self.n = n
        self.c = np.array(self.C)
        g = np.array([(a, b, v) for (a, b), v in self.G.items()])
        self.ea, self.eb, self.eg = g[:, 0].astype(int), g[:, 1].astype(int), g[:, 2]
        h = np.array([(a, b, l, v) for (a, b, l), v in self.Gr.items()]).reshape(-1, 4)
        self.ra, self.rb, self.rl, self.rs = h[:, 0].astype(int), h[:, 1].astype(int), h[:, 2].astype(int), h[:, 3]
        self.fix = np.array([i for i, _, _ in self.fixed])
        self.fixT = np.array([t for _, t, _ in self.fixed], float)
        self.free = np.setdiff1d(np.arange(n), self.fix)
        self.names = list(self.src)
        self.S = sp.csc_matrix((np.concatenate([list(v.values()) for v in self.src.values()]),
                                (np.concatenate([list(v) for v in self.src.values()]), np.repeat(np.arange(len(self.src)), [len(v) for v in self.src.values()]))),
                               shape=(n, len(self.src)))
        self.K0 = self._k(self.ea, self.eb, self.eg)
        f = [(b, b, w) for a, b, w in self.flow] + [(b, a, -w) for a, b, w in self.flow]
        self.K0 = self.K0 + sp.csc_matrix(([v for _, _, v in f], ([i for i, _, _ in f], [j for _, j, _ in f])), shape=(n, n))
        self.copper = np.array([k.startswith("cu_") for k in self.names])
        return self

    def _k(self, a, b, g):
        n = self.n
        return sp.csc_matrix((np.r_[g, g, -g, -g], (np.r_[a, b, a, b], np.r_[a, b, b, a])), shape=(n, n))

    def matrix(self, rpm):
        """K: heat leaving a node = K T."""
        if not self.laws:
            return self.K0
        v = np.array([np.interp(rpm, l["rpm"], l["value"]) for l in self.laws])
        return self.K0 + self._k(self.ra, self.rb, self.rs * v[self.rl])

    def heat_at(self, loss, dc, T):
        """W into every node. loss: name -> W at the reference temperature; dc: the direct current part of the copper's."""
        q = self.S @ np.array([0.0 if c else loss.get(k, 0.0) for k, c in zip(self.names, self.copper)])
        r = (1 + R.ALPHA_CU * (T - 20)) / (1 + R.ALPHA_CU * (D.COPPER_C - 20))
        d = self.S @ np.array([dc.get(k, 0.0) if c else 0.0 for k, c in zip(self.names, self.copper)])
        a = self.S @ np.array([loss.get(k, 0.0) - dc.get(k, 0.0) if c else 0.0 for k, c in zip(self.names, self.copper)])
        return q + d * r + a / r

    def steady(self, rpm, loss, dc, T=None, tol=1e-4):
        """The temperatures that stay. The copper's losses follow them, so a few rounds; None if they run away."""
        K = self.matrix(rpm)
        T = np.full(self.n, 80.0) if T is None else T.copy()
        T[self.fix] = self.fixT
        f = self.free
        lu = spl.splu(K[f][:, f].tocsc())
        back = K[f][:, self.fix] @ self.fixT
        for _ in range(200):
            new = lu.solve(self.heat_at(loss, dc, T)[f] - back)
            e = np.abs(new - T[f]).max()
            T[f] = new
            if e < tol:
                return T
            if T.max() > 2000:
                return None
        return T

    def march(self, T, rpm, loss, dc, dt, steps):
        """Backward Euler, the scene's own way of stepping: the copper's losses at the temperature before the step."""
        f = self.free
        T = T.copy()
        K = self.matrix(rpm)
        lu = spl.splu((K[f][:, f] + sp.diags(self.c[f] / dt)).tocsc())
        back = K[f][:, self.fix] @ self.fixT
        for _ in range(steps):
            T[f] = lu.solve(self.c[f] / dt * T[f] + self.heat_at(loss, dc, T)[f] - back)
        return T

    def read(self, T):
        return {k: float(T[p["nodes"]].max() if p["how"] == "max" else T[p["nodes"]].mean()) for k, p in self.probes.items()}


# ------------------------------------------------------------------------------------------------------------ films of air
def nu_gap(rpm, t=100.0):
    """Nusselt number (on twice the gap) between the cylinders: Becker and Kaye, Trans. ASME J. Heat Transfer 84, 1962, 97."""
    rho, mu, k = R.air(t)
    w, g, rm = rpm * 2 * pi / 60, D.AIR_GAP * 1e-3, (F.RO + F.RS) / 2e3
    Ta = w ** 2 * rm * g ** 3 * (rho / mu) ** 2
    return max(2.0, 0.128 * Ta ** 0.367 if Ta < 1e4 else 0.409 * Ta ** 0.241)


def h_gap(rpm):
    """W/m2K between the rotor's skin and the bore; 7 of it is radiation between two varnished faces."""
    return nu_gap(rpm) * R.air(100.0)[2] / (2e-3 * D.AIR_GAP) + 7.0


def h_space(rpm):
    """Film at what stands still in the end space: h = 15 + 6 v^0.9, v the air's speed there, a quarter of the rotor's rim."""
    return 15.0 + 6.0 * (0.25 * rpm * 2 * pi / 60 * F.RO * 1e-3) ** 0.9


def h_disc(rpm, r=D.END_PLATE_OD / 2e3, t=90.0):
    """Film at a turning disc, mean over its face; still air: 6 W/m2K."""
    rho, mu, k = R.air(t)
    Re = rho * rpm * 2 * pi / 60 * r * r / mu
    return max(6.0, 0.4 * Re ** 0.5 * k / r if Re < 2.4e5 else 0.015 * Re ** 0.8 * k / r)


def h_shaft(rpm, r=15e-3, t=60.0):
    """Film at a turning shaft in free air: Nu = 0.133 Re^(2/3) Pr^(1/3) on the diameter (Kays and Bjorklund)."""
    rho, mu, k = R.air(t)
    Re = rho * rpm * 2 * pi / 60 * r * 2 * r / mu
    return max(8.0, 0.133 * Re ** (2 / 3) * 0.7 ** (1 / 3) * k / (2 * r))


def h_oil(rpm, r=15e-3):
    """The same law in a thin gear oil at 80 C: 10 mm2/s, 0.13 W/mK, Pr 130."""
    Re = rpm * 2 * pi / 60 * r * 2 * r / 10e-6
    return max(60.0, 0.133 * Re ** (2 / 3) * 130 ** (1 / 3) * 0.13 / (2 * r))


def ball_bearing(balls, dw, dm, B):
    """W/K from ring to ring over the speed: the air and grease between them, and each contact, which passes its heat in the
    time a ball rolls over it. Half of the way (one ring to the balls) has twice this."""
    a, b = 0.35e-3, 0.06e-3                                                    # half axes of a contact under this preload, m
    still = 0.03 * pi * dm * 1e-3 * B * 1e-3 / 0.3e-3                          # Staton's equivalent gap of 0.3 mm

    def g(rpm):
        U = rpm * 2 * pi / 60 * dm * 1e-3 / 4                                  # the rolling speed
        one = pi * a * b / (1 / (1.13 * sqrt(42 * 7810 * 475 * U / (2 * b)) + 1e-9) + 1 / (1.13 * sqrt(25 * 3230 * 800 * U / (2 * b)) + 1e-9)) if U else 0.0
        return still + balls * one / 2
    return g


# ------------------------------------------------------------------------------------------------------------- the motor
Z = np.array([-70, -65, -58, -50, -40, -30, -20, -10, 0, 10, 20, 30, 40, 50, 58, 65, 70], float)
CROWN, WELDS = 96.3, 103.4


def stator(N, v, z, ends=True):
    """Teeth and yoke, the winding's copper layer by layer and the liner between them. ends=False: a slice of the core."""
    from types import SimpleNamespace
    dz = np.diff(edges_of(z)) * 1e-3
    a_cu = R.BAR_AREA * 1e-6
    # -------------------------------------------------------------------------------- the stator's sheets: teeth and yoke
    sf = D.STACK_FACTOR
    def tooth(r):
        w = D.SLOT_OPEN_W if r < 74.7 else np.interp(r, [74.7, D.SLOT_TOP_R], [D.SLOT_OPEN_W, D.SLOT_W]) if r < D.SLOT_TOP_R else D.SLOT_W if r < D.SLOT_BOTTOM_R else 0.0
        return 1 - D.SLOTS * w / (2 * pi * r)
    kz = D.STACK_L / D.SHEETS * 1e-3 / (D.SHEET_T * 1e-3 / v["k_sheet"] + v["r_sheets"])
    rs = np.r_[F.RS, LAYERS, 95.0, 98.5, 102.0, 106.0, D.STATOR_OD / 2]
    st = N.body("stator_iron", rs, z, (v["k_sheet"] * sf, F.NO27_DENSITY * sf, SHEET_CP), tooth, kz=kz)
    nl = len(LAYERS)

    # ------------------------------------------------------------------------------------------------- the winding's copper
    de, nde = R.copper_ends()
    zw = np.r_[-WELDS, -96.0, -88.0, -79.0, z, 77.0, 84.0, 90.5, CROWN] if ends else np.asarray(z, float)
    zbw = edges_of(zw)
    s_de, s_nde = de / (CROWN - 70), nde / (WELDS - 70)
    path = (lambda a, b: max(0, min(b, 70) - max(a, -70)) + s_de * max(0, b - max(a, 70)) + s_nde * max(0, min(b, -70) - a)) if ends else (lambda a, b: b - a)
    w = N.domain("winding", LAYERS, zw)
    j0 = 4 if ends else 0                                                     # where the stack's first z stands in zw
    for j in range(len(zw)):
        for l in range(nl):
            N.C[w[j, l]] += D.SLOTS * a_cu * path(zbw[j], zbw[j + 1]) * 1e-3 * CU[1] * CU[2] * 1.03         # 3 % for the film
            if j + 1 < len(zw):
                N.edge(w[j, l], w[j + 1, l], D.SLOTS * CU[0] * a_cu / (path(zw[j], zw[j + 1]) * 1e-3))
    for j, l in [(j, l) for j in (0, len(zw) - 1) for l in (0, 2, 4) if ends]:   # the crown's bend, the welds
        N.edge(w[j, l], w[j, l + 1], D.SLOTS * CU[0] * a_cu / 6e-3)
    film, play, lin = D.WIRE_INS * 1e-3 / v["k_enamel"], 0.03e-3 / v["k_fill"], D.LINER_T * 1e-3 / v["k_liner"]
    # the liner between copper and tooth, a node for each layer
    zl = np.r_[-74.0, z, 74.0] if ends else np.r_[z[0] - 1e-3, z, z[-1] + 1e-3]
    li = N.domain("liner", LAYERS, zl)
    m_l = card_mass("liner", 0.0826)
    side = 2 * (D.WIRE_H + D.WIRE_INS) * 1e-3 * D.SLOTS                          # m2 per m of stack: both sides of every bar
    wide = (D.WIRE_W + D.WIRE_INS) * 1e-3 * D.SLOTS
    for j in range(len(zl)):
        for l in range(nl):
            N.C[li[j, l]] += m_l * 1300 / li.size
            if j + 1 < len(zl):
                N.edge(li[j, l], li[j + 1, l], 0.18 * D.SLOTS * 2 * D.LINER_T * 1e-3 * 2.9e-3 / ((zl[j + 1] - zl[j]) * 1e-3))
    for l in range(nl):
        N.edge(li[0, l], w[j0, l], side * 2e-3 / (film + play + lin / 2))
        N.edge(li[-1, l], w[j0 + len(z) - 1, l], side * 2e-3 / (film + play + lin / 2))
    for j in range(len(z)):
        c = j0 + j
        for l in range(nl):
            N.edge(w[c, l], li[j + 1, l], side * dz[j] / (film + play + lin / 2))
            N.edge(li[j + 1, l], st[j, l + 1], side * dz[j] / (play + lin / 2))
            if l + 1 < nl:
                N.edge(w[c, l], w[c, l + 1], wide * dz[j] / (2 * film + 0.07e-3 / v["k_fill"]))
        N.edge(w[c, nl - 1], st[j, nl + 1], wide * dz[j] / (film + 2 * play + lin + 0.75e-3 / v["k_sheet"]))    # the slot's bottom
        N.edge(w[c, 0], st[j, 0], wide * 0.7 * dz[j] / (film + 2 * play + 2 * lin))                       # its lips, liner lapped
    return SimpleNamespace(st=st, w=w, li=li, zw=zw, zbw=zbw, path=path, j0=j0, rs=rs, tooth=tooth, kz=kz)


def rotor_sheets(N, v, z):
    """The packs and their magnets. Round the lightening holes and past the magnets' pockets heat does not go straight out:
    AROUND is what the sheet's own two-dimensional solution leaves of each ring's conductance (check_rotor solves it again)."""
    rr = np.array([24.0, 28.0, 32.5, 37.0, 41.5, 46.0, 51.0, 55.5, 60.0, 64.5, 69.0, F.RO])
    rx = np.array([24, 32, 32.6, 36, 39, 42, 45.5, 46.2, 56, 57, 58, 59, 60, 61, 63, 65, 67, 69, 70, 71, 72, 73.2])
    fx = np.array([1, 1, .50, .391, .36, .334, .40, 1, 1, .90, .77, .68, .61, .565, .59, .70, .65, .714, .746, .82, 1, 1])      # share of iron on the round
    share, sf = lambda r: float(np.interp(r, rx, fx)), D.STACK_FACTOR
    kr = lambda r: v["k_sheet"] * sf * AROUND[int(np.clip(np.searchsorted(rr, r, side="right") - 1, 0, len(rr) - 2))]
    kz = D.STACK_L / D.SHEETS * 1e-3 / (D.SHEET_T * 1e-3 / v["k_sheet"] + v["r_sheets"])
    ro = N.body("rotor_iron", rr, z, (v["k_sheet"] * sf, F.NO27_DENSITY * sf, SHEET_CP), share, kr=kr, kz=kz)
    mg = N.domain("magnet", [59.4, 62.4, 65.9], z)
    dz = np.diff(edges_of(z)) * 1e-3
    for j in range(len(z)):
        for i, (lo, hi) in enumerate(((7, 9), (7, 10), (8, 10))):
            N.C[mg[j, i]] += card_mass("magnet", 1.085) * NDFEB[2] / 3 * dz[j] / 0.14
            g = 16 * 13e-3 / 3 * dz[j] / (0.1e-3 / 0.2 + 2.5e-3 / NDFEB[0])
            N.edge(mg[j, i], ro[j, lo], g)
            N.edge(mg[j, i], ro[j, hi], g)
    return ro, mg, rr, share


AROUND = [1.0, 0.95, 0.72, 1.0, 0.67, 0.89, 0.86, 0.79, 0.295, 0.303, 1.0]


def build(p=None):
    """The motor's network. p: values that replace P's."""
    v = {k: x[0] for k, x in P.items()}
    v.update(p or {})
    N = Net()
    dz = np.diff(edges_of(Z)) * 1e-3
    hall = N.domain("hall", [200], [0])[0, 0]
    N.C[hall] = 1e9
    N.fixed.append((hall, HALL_C, "the hall's air"))

    G = stator(N, v, Z)
    st, w, li, zw, zbw, path, j0, rs, tooth, kz = (getattr(G, k) for k in "st w li zw zbw path j0 rs tooth kz".split())
    nl = len(LAYERS)

    # ---------------------------------------------------------------------------------- the sleeve, its channel, the coolant
    q = COOLANT["flow_l_min"] / 60e3
    sec = (D.CHANNEL_W * D.CHANNEL_DEPTH - (4 - pi) / 2 * 1.5 ** 2) * 1e-6
    dh = 4 * sec / (2 * (D.CHANNEL_W + D.CHANNEL_DEPTH) * 1e-3)
    Re = COOLANT["rho"] * q / sec * dh / COOLANT["mu"]
    Pr = COOLANT["mu"] * COOLANT["cp"] / COOLANT["k"]
    fr = (0.79 * log(Re) - 1.64) ** -2
    curve = 1 + 3.6 * (1 - dh / 0.234) * (dh / 0.234) ** 0.8
    h_c = fr / 8 * (Re - 1000) * Pr / (1 + 12.7 * sqrt(fr / 8) * (Pr ** (2 / 3) - 1)) * COOLANT["k"] / dh * curve * v["h_coolant"]
    N.coolant = dict(h=h_c, Re=Re, Pr=Pr, speed=q / sec, heat_W_per_K=q * COOLANT["rho"] * COOLANT["cp"])
    pitch = D.CHANNEL_W + D.CHANNEL_RIB
    z0, z1 = D.COOLANT_PORTS[0]["z"], D.COOLANT_PORTS[1]["z"]
    cover = lambda z: max(0.0, min(z + D.CHANNEL_W / 2, z1) - max(z - D.CHANNEL_W / 2, z0)) / pitch      # share of the round that is channel at z
    zs = np.r_[-84.0, -77.0, Z, 77.0, 84.0]
    ri, rm, ro = D.SLEEVE_ID / 2, D.SLEEVE_OD / 2 - D.CHANNEL_DEPTH, D.SLEEVE_OD / 2
    rsl = np.array([ri, rm, ro])
    sl = N.domain("sleeve", rsl, zs)
    zbs = edges_of(zs)
    for j in range(len(zs)):
        d = (zbs[j + 1] - zbs[j]) * 1e-3
        c = np.mean([cover(z) for z in np.linspace(zbs[j], zbs[j + 1], 21)])
        ring = lambda a, b: pi * (b * b - a * a) * 1e-6
        N.C[sl[j, 0]] += AL[1] * AL[2] * ring(ri, (ri + rm) / 2) * d
        N.C[sl[j, 1]] += AL[1] * AL[2] * (ring((ri + rm) / 2, rm) + ring(rm, (rm + ro) / 2) * (1 - c)) * d
        N.C[sl[j, 2]] += AL[1] * AL[2] * ring((rm + ro) / 2, ro) * (1 - c) * d
        N.edge(sl[j, 0], sl[j, 1], 2 * pi * AL[0] * d / log(rm / ri))
        N.edge(sl[j, 1], sl[j, 2], 2 * pi * AL[0] * d * max(1 - c, 0.05) / log(ro / rm))
        if j + 1 < len(zs):
            c2 = cover((zs[j] + zs[j + 1]) / 2)
            l = (zs[j + 1] - zs[j]) * 1e-3
            N.edge(sl[j, 0], sl[j + 1, 0], AL[0] * ring(ri, (ri + rm) / 2) / l)
            N.edge(sl[j, 1], sl[j + 1, 1], AL[0] * (ring((ri + rm) / 2, rm) + ring(rm, (rm + ro) / 2) * (1 - c2) * 0.3) / l)
            N.edge(sl[j, 2], sl[j + 1, 2], AL[0] * ring((rm + ro) / 2, ro) * (1 - c2) * 0.3 / l)
    for j in range(len(Z)):
        N.edge(st[j, -1], sl[j + 2, 0], 2 * pi * ri * 1e-3 * 0.97 * dz[j] / v["r_shrink"])                  # 3 % are weld grooves
    # the coolant, one node for each ring of the sleeve it runs through
    run = [j for j in range(len(zs)) if cover(np.clip(zs[j], z0, z1)) > 0 and abs(zs[j]) <= 58.5]
    zc = zs[run]
    co = N.domain("coolant", [0.5 * (rm + ro)], zc)[:, 0]
    inlet = N.domain("coolant_inlet", [0.5 * (rm + ro)], [z0])[0, 0]
    N.C[inlet] = 1e9
    N.fixed.append((inlet, D.COOLANT_C, "coolant at the inlet"))
    zbc = np.r_[z0 - 6.5, 0.5 * (zc[1:] + zc[:-1]), z1 + 6.5]
    vol = sec * (z1 - z0) / pitch * 2 * pi * 0.117
    ho_z = np.r_[-114.0, -100.0, zs, 100.0, 114.0]
    ho = N.domain("housing", [D.HOUSING_ID / 2, D.HOUSING_ID / 2 + D.HOUSING_WALL], ho_z)
    for i, j in enumerate(run):
        a, b = zbc[i], zbc[i + 1]
        x = np.linspace(a, b, 41)
        c = np.trapezoid([cover(t) for t in x], x) * 1e-3                       # m of axis times share of the round
        N.C[co[i]] += COOLANT["rho"] * COOLANT["cp"] * vol * c / ((z1 - z0) * 1e-3 * D.CHANNEL_W / pitch)
        floor = 2 * pi * rm * 1e-3 * c
        N.edge(co[i], sl[j, 1], h_c * floor * (1 + 0.93 * D.CHANNEL_DEPTH / D.CHANNEL_W))
        N.edge(co[i], sl[j, 2], h_c * floor * 0.93 * D.CHANNEL_DEPTH / D.CHANNEL_W)
        N.edge(co[i], ho[j + 2, 0], h_c * 2 * pi * ro * 1e-3 * c)
        N.flow.append((inlet if i == 0 else co[i - 1], co[i], N.coolant["heat_W_per_K"]))

    # --------------------------------------------------------------------------------------- the housing and the two shields
    m_h = card_mass("housing", 4.649) + card_mass("terminal_cover", 0.117) + card_mass("bolt_de", 0.157) + card_mass("bolt_nde", 0.157)
    zbh = edges_of(ho_z)
    A_out = 0.33                                                              # m2 of outer skin with ribs, box and feet, from the housing's own surface
    for j in range(len(ho_z)):
        s = (zbh[j + 1] - zbh[j]) / (ho_z[-1] - ho_z[0])
        N.C[ho[j, 0]] += 0.45 * m_h * CAST[2] * s
        N.C[ho[j, 1]] += 0.55 * m_h * CAST[2] * s
        d = (zbh[j + 1] - zbh[j]) * 1e-3
        N.edge(ho[j, 0], ho[j, 1], 2 * pi * CAST[0] * d / log(1 + D.HOUSING_WALL / 120))
        N.edge(ho[j, 1], hall, v["h_out"] * A_out * s)
        if j + 1 < len(ho_z):
            for i in (0, 1):
                N.edge(ho[j, i], ho[j + 1, i], CAST[0] * pi * (0.1255 ** 2 - 0.12 ** 2) * (0.5 if i == 0 else 0.75) / ((ho_z[j + 1] - ho_z[j]) * 1e-3))
        if 2 <= j < 2 + len(zs):
            k = j - 2
            c = np.mean([cover(z) for z in np.linspace(zbs[k], zbs[k + 1], 21)])
            wet = abs(zs[k]) < 70
            N.edge(sl[k, 2], ho[j, 0], 2 * pi * 0.12 * d * (1 - c) * (0.40 / 0.055e-3 if wet else 0.029 / 0.055e-3))
    shields = {}
    for s, name, r0, mass in ((1, "shield_de", 36.0, 1.243), (-1, "shield_nde", 31.0, 1.093)):
        r = np.array([r0, 45.0, 60.0, 80.0, 100.0, 122.0, 139.0])
        t = lambda x: 24.0 if x < 45 else 6.5 if x < 120 else 10.0               # its wall with the ribs, mm
        sh = N.domain(name, r, [s * 118.0])[0]
        rb = edges_of(r)
        vols = np.array([np.trapezoid([2 * pi * x * t(x) for x in np.linspace(a, b, 41)], np.linspace(a, b, 41)) for a, b in zip(rb[:-1], rb[1:])])
        for i in range(len(r)):
            N.C[sh[i]] += card_mass(name, mass) * CAST[2] * vols[i] / vols.sum()
            N.edge(sh[i], hall, v["h_out"] * pi * (rb[i + 1] ** 2 - rb[i] ** 2) * 1e-6)
            if i + 1 < len(r):
                x = np.linspace(r[i], r[i + 1], 41)
                N.edge(sh[i], sh[i + 1], 1e-3 / np.trapezoid([1 / (2 * pi * y * t(y) * CAST[0]) for y in x], x))
        end = ho[-1 if s > 0 else 0]
        for i, k in ((0, 5), (1, 6)):
            N.edge(end[i], sh[k], 0.5 * 0.0067 * 7000)                         # the bolted faces: 163 kN on 67 cm2, a film of sealant
        shields[s] = sh

    # --------------------------------------------------------------------------------- the rotor: sheets, magnets, discs, shaft
    ro_, mg, rr, share = rotor_sheets(N, v, Z)
    discs = {}
    for s, name, mass in ((1, "end_plate_de", 0.238), (-1, "end_plate_nde", 0.237)):
        r = np.array([24.0, 36.0, 48.0, 60.0, 71.5])
        zz = [70.0, 78.0] if s > 0 else [-78.0, -70.0]
        ep = N.body(name, r, zz, AL)
        inner = ep[0] if s > 0 else ep[1]
        rb = edges_of(r)
        for i in range(len(r)):                                              # clamped with 28 kN on the packs' ends
            near = np.argsort(np.abs(rr - r[i]))[:2]
            for q_ in near:
                N.edge(inner[i], ro_[-1 if s > 0 else 0, q_], pi * (rb[i + 1] ** 2 - rb[i] ** 2) * 1e-6 * share(r[i]) / 2 / 3e-4)
        discs[s] = ep
    zsh = np.r_[-131.0, -122.0, -114.0, -105.0, -96.0, -90.0, -83.0, -76.0, Z, 76.0, 83.0, 89.0, 95.0, 104.0, 111.0, 115.0, 119.0, 126.0, 136.0, 147.0, 158.0]
    sh = N.domain("shaft", [12.0], zsh)[:, 0]
    dia = lambda z: next((d for a, b, d, _ in D.SHAFT if a <= z <= b), 30.0)
    sect = lambda z: pi / 4 * (dia(z) ** 2 - (D.SHAFT_BORE ** 2 if z > 10 else 0)) * 1e-6
    zb = edges_of(zsh)
    for j in range(len(zsh)):
        x = np.linspace(zb[j], zb[j + 1], 41)
        N.C[sh[j]] += SHAFT[1] * SHAFT[2] * np.trapezoid([sect(t) for t in x], x) * 1e-3
        if j + 1 < len(zsh):
            x = np.linspace(zsh[j], zsh[j + 1], 41)
            N.edge(sh[j], sh[j + 1], SHAFT[0] / (np.trapezoid([1 / sect(t) for t in x], x) * 1e-3))
    s0 = 8
    for j in range(len(Z)):
        N.edge(ro_[j, 0], sh[s0 + j], 2 * pi * 0.024 * dz[j] / (v["r_rotor_shaft"] + 0.012 / SHAFT[0] / 2))
    at = lambda z: int(sh[np.argmin(np.abs(zsh - z))])
    N.edge(discs[1][0, 0], at(76), 2 * pi * 0.024 * 0.008 / 3e-4)
    N.edge(discs[-1][1, 0], at(-76), 2 * pi * 0.024 * 0.008 / 3e-4)
    N.edge(discs[1][1, 0], at(83), pi * (0.028 ** 2 - 0.024 ** 2) / 2e-4)       # the shoulder of 56 mm
    N.edge(discs[-1][0, 0], at(-83), pi * (0.0325 ** 2 - 0.024 ** 2) / 2e-4)    # the nut

    # ------------------------------------------------------------------------------------------------- the air gap, the rims
    l_gap = N.law("air gap film", h_gap)
    for j in range(len(Z)):
        N.edge_rpm(ro_[j, -1], st[j, 0], 2 * pi * (F.RO + F.RS) / 2e3 * dz[j] * v["nu_gap"], l_gap)

    # ------------------------------------------------------------------------------------------------------ the end spaces
    l_sp, l_di = N.law("end space film", lambda n: v["h_end"] * h_space(n)), N.law("turning disc film", h_disc)
    airs = {}
    for s, name in ((1, "air_de"), (-1, "air_nde")):
        a = N.domain(name, [80.0], [s * 92.0])[0, 0]
        N.C[a] += 1.5
        airs[s] = a
        e = range(j0 + len(Z), len(zw)) if s > 0 else range(0, j0)
        for j in e:
            L_ = path(zbw[j], zbw[j + 1]) * 1e-3
            for l in range(nl):
                open_ = 0.85 if l in (0, nl - 1) else 0.45                     # the inner layers stand behind one another
                N.edge_rpm(a, w[j, l], D.SLOTS * L_ * 2 * (D.WIRE_WI + D.WIRE_HI) * 1e-3 * open_, l_sp)
        rb = edges_of(discs[s][0] * 0 + np.array([24.0, 36.0, 48.0, 60.0, 71.5]))
        face = discs[s][1 if s > 0 else 0]
        for i in range(5):
            N.edge_rpm(a, face[i], pi * (rb[i + 1] ** 2 - rb[i] ** 2) * 1e-6 + (2 * pi * 0.0715 * 0.008 if i == 4 else 0), l_di)
        N.edge_rpm(a, at(s * 83), 2 * pi * 0.027 * 0.02, l_di)
        rows = st[-1 if s > 0 else 0]
        rb = edges_of(rs)
        for i in range(1, len(rs)):
            N.edge_rpm(a, rows[i], pi * (rb[i + 1] ** 2 - rb[i] ** 2) * 1e-6 * tooth(rs[i]) * 0.8, l_sp)
        for j in ((-2, -1) if s > 0 else (0, 1)):
            N.edge_rpm(a, sl[j, 0], 2 * pi * 0.11 * 0.007, l_sp)
            N.edge_rpm(a, ho[j, 0], 2 * pi * 0.12 * 0.014, l_sp)
        rb = edges_of([36.0 if s > 0 else 31.0, 45.0, 60.0, 80.0, 100.0, 122.0, 139.0])
        for i in range(5):
            N.edge_rpm(a, shields[s][i], pi * (rb[i + 1] ** 2 - rb[i] ** 2) * 1e-6 * 1.2, l_sp)

    # ------------------------------------------------------------------------------------------- bearings, seal, spline end
    for s, tag, b, ring_i, ball, ring_o in ((1, "de", D.BEARING_DE, 0.0853, 0.0209, 0.1339), (-1, "nde", D.BEARING_NDE, 0.0610, 0.0131, 0.0950)):
        zz = 0.5 * (b["z0"] + b["z1"])
        i = N.domain(f"bearing_{tag}_inner", [b["d"] / 2 + 3], [zz])[0, 0]
        m = N.domain(f"bearing_{tag}_ball", [b["pcd"] / 2], [zz])[0, 0]
        o = N.domain(f"bearing_{tag}_outer", [b["D"] / 2 - 3], [zz])[0, 0]
        N.C[i], N.C[m], N.C[o] = ring_i * RING[2], ball * CERAMIC[2] + 0.004 * 1700, ring_o * RING[2]
        g = N.law(f"bearing {b['name']}", ball_bearing(b["balls"], b["ball_d"], b["pcd"], b["B"]))
        N.edge_rpm(i, m, 2 * v["bearing"], g)
        N.edge_rpm(m, o, 2 * v["bearing"], g)
        seat = 2 * pi * b["d"] / 2e3 * b["B"] * 1e-3
        for z in ((95.0, 104.0) if s > 0 else (-96.0, -105.0)):
            N.edge(i, at(z), seat / 2 / (1.5e-4 + b["d"] / 2e3 / 2 / SHAFT[0]))
        # the outer ring slides in its seat: a gap of some 20 um, wider warm, one side touching; its face on the shoulder
        N.edge(o, shields[s][0], 2 * pi * b["D"] / 2e3 * b["B"] * 1e-3 * 1500 + (0.0006 * 3000 if s > 0 else 0))
        N.edge_rpm(airs[s], o, 0.0015, l_sp)
        N.edge_rpm(airs[s], i, 0.0015, l_di)
        N.heat(f"bearing_{tag}", [i, m, o], [0.25, 0.5, 0.25])
        for k, n in zip(("inner", "ball", "outer"), (i, m, o)):
            N.probe(f"bearing_{tag}_{k}", [n])
    # the lip: 0.2 mm of contact round a shaft: the heat spreads into steel from a line, a little leaves through the rubber
    lip = N.domain("seal", [17.45], [115.0])[0, 0]
    N.C[lip] = 0.25
    N.edge(lip, at(115.0), 2 * pi * 0.01745 * pi * SHAFT[0] / log(8e-3 / 0.1e-3))
    N.edge(lip, shields[1][0], 0.25)
    oil = N.domain("gearbox_oil", [40.0], [150.0])[0, 0]
    N.C[oil] = 1e9
    N.fixed.append((oil, OIL_C, "the gearbox's oil"))
    l_s, l_o = N.law("turning shaft film", h_shaft), N.law("shaft end in oil", h_oil)
    N.edge_rpm(at(115.0), oil, 2 * pi * 0.01745 * 0.006, l_o)                     # beside the lip the oil stands on the shaft
    for j, z in enumerate(zsh):
        a = pi * dia(z) * 1e-3 * (zb[j + 1] - zb[j]) * 1e-3
        if z > 117:
            N.edge_rpm(sh[j], oil, a * v["oil"], l_o)
        elif z < -110:
            N.edge_rpm(sh[j], airs[-1], a, l_s)

    # ----------------------------------------------------------------------------------------- resolver, leads, cable, sensor
    rot = N.domain("resolver_rotor", [18.0], [-118.5])[0, 0]
    N.C[rot] = card_mass("resolver_rotor", 0.062) * 465
    N.edge(rot, at(-122.0), 1.5)
    N.edge(rot, at(-114.0), 1.5)
    sta = N.domain("resolver_stator", [32.0], [-118.5])[0, 0]
    N.C[sta] = card_mass("resolver_stator", 0.112) * 500
    N.edge(sta, shields[-1][0], 2 * pi * 0.04 * 0.009 * 1500)
    N.edge(sta, rot, 0.04)
    N.edge_rpm(airs[-1], rot, 0.003, l_di)
    N.edge(sta, airs[-1], 0.04)
    le = N.domain("leads", [100.0], [-97.0])[0, 0]
    te = N.domain("terminals", [135.0], [-80.0])[0, 0]
    ca = N.domain("cable", [150.0], [-140.0])[0, 0]
    N.C[le] = (0.067 + 0.012) * 400
    N.C[te] = 0.098 * 390 + 0.04 * 480 + 0.076 * 1000
    N.C[ca] = 0.42 * 320
    N.edge(w[1, nl - 1], le, 3 * CU[0] * 25e-6 / 0.045)
    N.edge(le, te, 3 * CU[0] * 37e-6 / 0.045)
    N.edge(te, ca, 3 * CU[0] * 50e-6 / 0.10)
    N.edge(te, ho[1, 1], 0.6)                                                  # the block of PPS on its four lands
    N.edge_rpm(airs[-1], le, 0.009, l_sp)
    N.edge(ca, hall, 0.42 * 0.53)
    r_ = R.leads(1.0)
    N.heat("cu_leads", [le, te, ca], [0.30, 0.27, 0.43])
    ntc = N.domain("sensor", [97.0], [-93.5])[0, 0]
    N.C[ntc] = 0.6
    N.edge(ntc, w[1, nl - 1], 0.05)
    N.edge_rpm(airs[-1], ntc, 1.5e-4, l_sp)

    # ----------------------------------------------------------------------------------------------------- where losses arise
    for l in range(nl):
        N.heat(f"cu_slot_{l + 1}", w[j0:j0 + len(Z), l], dz)
    for name, a, b in (("cu_end_de", 70.0, CROWN), ("cu_end_nde", -WELDS, -70.0)):
        share_ = np.array([max(0.0, min(zbw[j + 1], b) - max(zbw[j], a)) for j in range(len(zw))])
        N.heat(name, w, np.repeat(share_[:, None], nl, 1))
    o = R.drawn()
    rc = np.linspace(74, 110, 73)
    rc = 0.5 * (rc[1:] + rc[:-1])
    hs = o["r_stator_none"] / o["r_stator_none"].sum() + o["r_stator_some"] / o["r_stator_some"].sum()
    for name, m in (("fe_teeth", rc < D.SLOT_BOTTOM_R), ("fe_yoke", rc >= D.SLOT_BOTTOM_R)):
        N.heat(name, st, dz[:, None] * spread(rs, rc[m], hs[m])[None])
    rc = np.linspace(24, 73.2, 83)
    rc = 0.5 * (rc[1:] + rc[:-1])
    N.heat("fe_rotor", ro_, dz[:, None] * spread(rr, rc, o["r_rotor_none"] / o["r_rotor_none"].sum() + o["r_rotor_some"] / o["r_rotor_some"].sum())[None])
    N.heat("magnets", mg, np.repeat(dz[:, None], 3, 1))
    # the ripple's loss: in teeth and yoke where the field's own falls, in the rotor's sheets near the gap, in the magnets, and in the bars
    # by em_ripple.py's shares: most in those nearest the gap
    for name, m in (("pwm_teeth", rs < D.SLOT_BOTTOM_R), ("pwm_yoke", rs >= D.SLOT_BOTTOM_R)):
        N.heat(name, st[:, m], np.repeat(dz[:, None], m.sum(), 1) * rs[m][None])
    N.heat("pwm_rotor", ro_[:, -2:], np.repeat(dz[:, None], 2, 1))
    N.heat("pwm_magnets", mg, np.repeat(dz[:, None], 3, 1))
    N.heat("pwm_copper", w[j0:j0 + len(Z), :], dz[:, None] * np.array(json.loads((GEN / "run_map.json").read_text(encoding="utf-8"))["pwm_copper_by_layer"])[None])
    N.heat("gap_air", np.r_[ro_[:, -1], st[:, 0]], np.r_[dz, dz])
    N.heat("end_air", [airs[1], airs[-1]])
    N.heat("seal", [lip])
    N.heat("resolver", [sta])

    # ------------------------------------------------------------------------------------------------------- the names to read
    mid = slice(j0, j0 + len(Z))
    N.probe("winding_hot", w, "max")
    N.probe("winding_slot", w[mid])
    N.probe("winding_end_de", w[j0 + len(Z):])
    N.probe("winding_end_nde", w[:j0])
    N.probe("ntc", [ntc])
    N.probe("liner", li[1:-1])
    N.probe("tooth", st[:, 1:nl + 1])
    N.probe("yoke", st[:, nl + 1:])
    N.probe("sleeve", sl)
    N.probe("housing", ho)
    N.probe("shield_de", shields[1])
    N.probe("shield_nde", shields[-1])
    N.probe("seal_lip", [lip])
    N.probe("shaft", sh[s0:s0 + len(Z)])
    N.probe("shaft_spline", sh[-4:])
    N.probe("rotor_iron", ro_)
    N.probe("magnet", mg)
    N.probe("magnet_hot", mg, "max")
    N.probe("end_plate_de", discs[1])
    N.probe("end_plate_nde", discs[-1])
    N.probe("resolver_rotor", [rot])
    N.probe("resolver_stator", [sta])
    N.probe("terminals", [te])
    N.probe("leads", [le])
    N.probe("cable", [ca])
    N.probe("coolant_in", [inlet])
    N.probe("coolant_out", [co[-1]])
    N.probe("air", [airs[1], airs[-1]])
    N.probe("hall", [hall])
    return N.freeze()


def spread(nodes, x, y):
    """Weights of a histogram (x, y) carried to nodes: each part to its two neighbours."""
    o = np.zeros(len(nodes))
    for a, b in zip(x, y):
        i = int(np.clip(np.searchsorted(nodes, a) - 1, 0, len(nodes) - 2))
        t = np.clip((a - nodes[i]) / (nodes[i + 1] - nodes[i]), 0, 1)
        o[i] += b * (1 - t)
        o[i + 1] += b * t
    return o


# which domain paints a part: the longest pattern that matches
PARTS = dict([
    ("pin_*", "winding"), ("weld_*", "winding"), ("jumper_*", "winding"), ("star_bar", "winding"), ("sensor_connector*", "housing"), ("sensor_*", "winding"), ("liner", "liner"),
    ("lead_*", "leads"), ("phase_link", "terminals"), ("link_*", "terminals"), ("terminal_block", "terminals"), ("terminal_nut", "terminals"),
    ("terminal_screw", "terminals"), ("window_frame", "terminals"), ("hv_cable", "cable"), ("hv_gland", "housing"), ("gland_screw", "housing"),
    ("stator_*", "stator_iron"), ("sleeve", "sleeve"), ("oring_sleeve", "sleeve"), ("coolant_port", "coolant"),
    ("housing", "housing"), ("terminal_cover", "housing"), ("oring_terminal", "housing"), ("bolt_terminal", "housing"), ("drain_plug", "housing"),
    ("vent_plug", "housing"), ("lv_connector", "resolver_stator"), ("shield_de", "shield_de"), ("bolt_de", "shield_de"), ("dowel_*", "shield_de"),
    ("shield_nde", "shield_nde"), ("bolt_nde", "shield_nde"), ("wave_spring", "shield_nde"), ("resolver_cover", "shield_nde"), ("bolt_resolver", "shield_nde"),
    ("oring_resolver", "shield_nde"), ("resolver_screw", "resolver_stator"), ("resolver_stator", "resolver_stator"), ("resolver_rotor", "resolver_rotor"),
    ("resolver_nut", "shaft"), ("resolver_washer", "shaft"), ("shaft", "shaft"), ("stack_nut", "shaft"), ("stack_washer", "shaft"),
    ("rotor_*", "rotor_iron"), ("magnet", "magnet"), ("end_plate_de", "end_plate_de"), ("end_plate_nde", "end_plate_nde"),
    ("bearing_de_inner", "bearing_de_inner"), ("bearing_de_ball", "bearing_de_ball"), ("bearing_de_cage", "bearing_de_ball"), ("bearing_de_*", "bearing_de_outer"),
    ("bearing_nde_inner", "bearing_nde_inner"), ("bearing_nde_ball", "bearing_nde_ball"), ("bearing_nde_cage", "bearing_nde_ball"), ("bearing_nde_*", "bearing_nde_outer"),
    ("seal_de", "seal"), ("*", "hall")])



# ----------------------------------------------------------------------------------------------- what the magnets bear
HCJ20, HCJ_K, SQUARE = 1910.0, -0.0051, 0.92    # kA/m, per K: N45UH in Arnold's catalogue (Br 1.35 T, -0.12 %/K, class 180 C); the knee at 0.92 HcJ


def knee(t):
    """Flux density below which a magnet of this grade begins to lose strength for good, T."""
    br = F.MAGNET_BR20 * (1 + F.MAGNET_ALPHA * (t - 20))
    return br - F.MAGNET_MUR * R.MU0 * SQUARE * HCJ20 * 1e3 * (1 + HCJ_K * (t - 20))


def magnet_limits():
    """Temperature at which the weakest corner of a magnet (0.2 % of its section) reaches the knee, for every current the drive
    uses at its own angle: the lowest flux density of the solved field at 100 C, the worst of the four packs, carried to other
    temperatures with Br. Returns the currents, the temperatures and the lowest flux densities."""
    o = R.drawn()
    d = json.loads((GEN / "run_map.json").read_text(encoding="utf-8"))
    m = R.T.Maps()
    f = R.Plane(m, o["low"])
    I, g = np.array(d["I_rms"]).ravel(), np.array(d["gamma_deg"]).ravel()
    g = np.where(g > 90, 180 - g, g)
    low = np.min([f.one(I, g - F.P2 * a) for a in D.SKEW], 0)
    share = o["low"][0, 0] / F.MAGNET_BR
    t = np.linspace(20, 260, 2401)
    T_ = np.array([t[np.argmax(knee(t) >= b + share * F.MAGNET_BR20 * F.MAGNET_ALPHA * (t - D.MAGNET_C))] for b in low])
    at = np.arange(0, D.I_MAX_RMS + 1, 50.0)
    near = [np.abs(I - i) <= 26 for i in at]
    worst = np.minimum.accumulate([T_[n].min() for n in near])                  # more current never bears more
    return at, worst, np.array([low[n].min() for n in near])


def limits():
    """What the drive cuts the torque back for."""
    I, T_, low = magnet_limits()
    return dict(
        winding=dict(probe="winding_hot", T=180.0, kind="assumed", tr="sargı", en="winding", source="thermal class 180 (H) of enamel, liner and resin, IEC 60085"),
        magnet=dict(probe="magnet_hot", T=round(float(T_[-1])), kind="computed", tr="mıknatıslar", en="magnets", lowest_B_T=float(low[-1]),
                    by_current=dict(I_rms=I, T=np.round(T_, 1)),
                    source=f"at 500 A the weakest corner of a magnet stands at {low[-1]:.2f} T (our field at 100 C); an N45UH magnet (HcJ 1910 kA/m, -0.51 %/K, Arnold's catalogue) "
                           "begins to lose strength there at this temperature; with less current it bears more (by_current)"))


# what a part stands lastingly; nothing the torque is cut back for
RATINGS = dict(
    seal=dict(probe="seal_lip", T=200.0, kind="published", tr="keçenin dudağı", en="seal lip", source="FKM, seal makers' catalogues"),
    bearing_de=dict(probe="bearing_de_inner", T=150.0, kind="assumed", tr="ön rulman", en="front bearing", source="lasting temperature of a high-speed ester grease"),
    bearing_nde=dict(probe="bearing_nde_inner", T=150.0, kind="assumed", tr="arka rulman", en="rear bearing", source="lasting temperature of a high-speed ester grease"))
LIMITS = {}


# ------------------------------------------------------------------------------------------------------------- the car's work
class Map:
    """run_map.json read as the scene reads it."""

    def __init__(self):
        self.d = json.loads((GEN / "run_map.json").read_text(encoding="utf-8"))
        self.rpm, self.t = np.array(self.d["rpm"], float), np.array(self.d["torque_Nm"], float)
        self.L = {k: np.array(v) for k, v in self.d["loss_W"].items()}
        self.I = np.array(self.d["I_rms"])
        self.M = {k: np.array(v) for k, v in self.d["loss_rpm_W"].items()}
        self.dc = self.d["reference"]["dc_W_per_A2"]
        self.top = np.array(self.d["max_torque_Nm"])

    def at(self, rpm, torque):
        x, y = self.rpm, self.t
        j, i = int(np.clip(np.searchsorted(x, rpm) - 1, 0, len(x) - 2)), int(np.clip(np.searchsorted(y, torque) - 1, 0, len(y) - 2))
        a, b = min(max((rpm - x[j]) / (x[j + 1] - x[j]), 0), 1), min(max((torque - y[i]) / (y[i + 1] - y[i]), 0), 1)
        f = lambda t: (t[i, j] * (1 - a) + t[i, j + 1] * a) * (1 - b) + (t[i + 1, j] * (1 - a) + t[i + 1, j + 1] * a) * b
        I = f(self.I)
        loss = {k: float(f(v)) for k, v in self.L.items()}
        loss.update({k: float(np.interp(rpm, x, v)) for k, v in self.M.items()})
        dc = {k: min(c * I * I, loss[k]) for k, c in self.dc.items()}
        return loss, dc, float(I)

    def limit(self, rpm):
        return float(np.interp(rpm, self.rpm, self.top))


CAR = dict(mass=1850.0, turning=1.05, roll=0.010, drag=0.57, rho=1.2, wheel=0.33, gear=9.0, eff=0.97)


def road(rpm, grade=0.0, trailer=0.0, trailer_drag=0.0):
    """Torque the road asks at the motor, Nm."""
    v = rpm * 2 * pi / 60 / CAR["gear"] * CAR["wheel"]
    m = CAR["mass"] + trailer
    s = grade / sqrt(1 + grade ** 2)
    F_ = m * 9.81 * (s + CAR["roll"] * sqrt(1 - s * s)) + 0.5 * CAR["rho"] * (CAR["drag"] + trailer_drag) * v * v
    return F_ * CAR["wheel"] / CAR["gear"] / CAR["eff"]


ROADS = dict(sehir={}, otoyol={}, yokus=dict(grade=0.10, trailer=1500.0, trailer_drag=0.9), sonhiz={}, tamyuk={})


def pull_away(N, m, rpm_to, T, dt=0.1, **r):
    """From rest at the torque limit to a speed; the car's own acceleration. Temperatures, seconds."""
    rpm, t = 0.0, 0.0
    M = (CAR["mass"] * CAR["turning"] + r.get("trailer", 0.0)) * (CAR["wheel"] / CAR["gear"]) ** 2 / CAR["eff"]
    f = N.free
    while rpm < rpm_to and t < 120:
        tq = m.limit(rpm)
        loss, dc, _ = m.at(rpm, tq)
        K = N.matrix(rpm)
        T[f] = spl.spsolve((K[f][:, f] + sp.diags(N.c[f] / dt)).tocsc(), N.c[f] / dt * T[f] + N.heat_at(loss, dc, T)[f] - K[f][:, N.fix] @ N.fixT)
        rpm += (tq - road(rpm, **r)) / M * dt * 60 / (2 * pi)
        t += dt
    return T, t


def limit_at(k, I):
    """A limit's temperature; the magnets' depends on the current."""
    b = LIMITS[k].get("by_current")
    return float(np.interp(I, b["I_rms"], b["T"])) if b else LIMITS[k]["T"]


def shares(N, T, I):
    """How far every limit is used up at a current, counted from the coolant's temperature."""
    q = N.read(T)
    return {k: (q[l["probe"]] - D.COOLANT_C) / (limit_at(k, I) - D.COOLANT_C) for k, l in LIMITS.items()}


def continuous(N, m, rpm):
    """The torque the motor holds for ever at a speed: the largest whose settled temperatures stay inside every limit."""
    def used(t):
        loss, dc, I = m.at(rpm, t)
        T = N.steady(rpm, loss, dc)
        return None if T is None else shares(N, T, I)
    ok = lambda s: s is not None and max(s.values()) <= 1.0
    lo, hi = 0.0, m.limit(rpm)
    if ok(used(hi)):
        return hi, None
    if ok(used(0.0)):
        for _ in range(14):
            c = 0.5 * (lo + hi)
            lo, hi = (c, hi) if ok(used(c)) else (lo, c)
    s = used(lo)
    return lo, max(s, key=s.get)


def report(N, log=print):
    """Every duty in numbers."""
    m = Map()
    out = {}
    cold = np.full(N.n, HALL_C)
    cold[N.fix] = N.fixT
    idle = N.steady(0, {}, {})
    for n, (rpm, tq) in R.DUTIES.items():
        T1, t1 = pull_away(N, m, rpm, idle.copy(), **ROADS[n])
        loss, dc, I = m.at(rpm, tq)
        T2 = N.steady(rpm, loss, dc)
        a, b = N.read(T1), (N.read(T2) if T2 is not None else None)
        out[n] = dict(rpm=rpm, torque=tq, I=I, loss=sum(loss.values()), pull_away_s=t1, after_pull_away=a, settled=b)
        log(f"{n:8s} {rpm} rpm {tq} Nm: pull-away {t1:.1f} s, winding {a['winding_hot']:.0f} C; settled: " +
            ("no settling, the copper runs away" if b is None else "  ".join(f"{k} {b[k]:.0f}" for k in (
                "winding_hot", "winding_slot", "winding_end_de", "winding_end_nde", "ntc", "tooth", "yoke", "sleeve", "coolant_out", "housing", "rotor_iron", "magnet_hot",
                "shaft", "bearing_de_inner", "bearing_nde_inner", "seal_lip", "air", "leads", "cable"))))
    return out


def write(N, log=print):
    t = lambda x: np.asarray(x)
    d = dict(
        what="the motor's temperatures as a network (RUNNING.md): C dT/dt = sum G (Tother - T) + sources; made by tools/motor/thermal.py",
        units="J/K, W/K, C, mm; node = first + iz * len(r) + ir",
        step="stiff: the small bodies (air, coolant, sleeve) answer in hundredths of a second; step it implicitly (backward Euler)",
        domains=[dict(name=x["name"], r=x["r"], z=x["z"], first=x["first"]) for x in N.domains],
        C=N.c, edges=[[int(a), int(b), float(g)] for a, b, g in zip(N.ea, N.eb, N.eg)],
        edges_rpm=[[int(a), int(b), float(s), N.laws[int(l)]["name"]] for a, b, s, l in zip(N.ra, N.rb, N.rs, N.rl)],
        laws=[dict(name=l["name"], rpm=l["rpm"], value=l["value"]) for l in N.laws],
        flow=[[int(a), int(b), float(g)] for a, b, g in N.flow],
        fixed=[dict(node=int(i), T=float(T), name=n) for i, T, n in N.fixed],
        sources={k: [[int(a), float(b)] for a, b in v.items()] for k, v in N.src.items()},
        copper_follows="each copper loss at each node by that node's own temperature: run_map.json, reference.copper_rule",
        parts=PARTS,
        probes={k: dict(nodes=v["nodes"], how=v["how"]) for k, v in N.probes.items()},
        limits=LIMITS, ratings=RATINGS,
        values={k: dict(value=x[0], low=x[1], high=x[2], unit=x[3], source=x[4]) for k, x in P.items()},
        coolant=dict(COOLANT, **N.coolant), geometry=F.geometry_key())
    dump(GEN / "run_thermal.json", d)
    log("run_thermal.json", len(N.c), "nodes", len(N.ea) + len(N.ra), "edges", len(N.flow), "flow")


def sensitivity(log=print):
    """Every uncertain value to the two ends of its range, one at a time: what the hill's hottest copper, the motorway's and the
    top speed's hottest magnet, and the torque the motor holds at 3000 rpm make of it."""
    m = Map()

    def look(N, iron=1.0):
        o = []
        plain = m.at

        def at(rpm, t):
            loss, dc, I = plain(rpm, t)
            return {k: x * (iron if k.startswith("fe_") else 1.0) for k, x in loss.items()}, dc, I
        m.at = at
        try:
            return measure(N, o)
        finally:
            m.at = plain

    def measure(N, o):
        for duty, probe in (("yokus", "winding_hot"), ("yokus", "magnet_hot"), ("otoyol", "magnet_hot")):
            loss, dc, _ = m.at(*R.DUTIES[duty])
            o.append(N.read(N.steady(R.DUTIES[duty][0], loss, dc))[probe])
        loss, dc, _ = m.at(18000, 45)
        T = N.steady(18000, loss, dc)
        return np.array(o + [N.read(T)["magnet_hot"], continuous(N, m, 3000)[0]])
    base = look(build())
    log("base: hill winding %.0f, hill magnets %.0f, motorway magnets %.0f, 18000 rpm 45 Nm magnets %.0f C; for ever at 3000 rpm %.0f Nm" % tuple(base))
    rows = {}
    for k, x in P.items():
        rows[k] = [(look(build({k: e})) - base).round(2).tolist() for e in x[1:3]]
        log(f"{k:15s} {x[1]:.3g} .. {x[2]:.3g} (used {x[0]:.3g}):", "  ".join(f"{a:+.1f} / {b:+.1f}" for a, b in zip(*rows[k])))
    rows["iron loss"] = [(look(build(), f / R.EL.BUILD) - base).round(2).tolist() for f in (1.0, 1.6)]
    log(f"{'iron loss':15s} 1 .. 1.6 (used {R.EL.BUILD}):", "  ".join(f"{a:+.1f} / {b:+.1f}" for a, b in zip(*rows["iron loss"])))
    return dict(columns=["hill, winding K", "hill, magnets K", "motorway, magnets K", "18000 rpm 45 Nm, magnets K", "torque for ever at 3000 rpm, Nm"], base=base, rows=rows)


# --------------------------------------------------------------------------------------------------------------- the checks
def comma(x):
    """A number as Turkish writes it."""
    return x.replace(".", ",")


def film(q_l_min, w, h, Dm):
    """Coolant's film in a channel w x h bent round a diameter Dm, W/m2K: Gnielinski, laminar below Re 2300."""
    q, A, dh = q_l_min / 60e3, w * h, 2 * w * h / (w + h)
    Re, Pr = COOLANT["rho"] * q / A * dh / COOLANT["mu"], COOLANT["mu"] * COOLANT["cp"] / COOLANT["k"]
    f = (0.79 * log(max(Re, 2300)) - 1.64) ** -2
    Nu = 3.66 * 1.3 if Re < 2300 else f / 8 * (Re - 1000) * Pr / (1 + 12.7 * sqrt(f / 8) * (Pr ** (2 / 3) - 1))
    return Nu * COOLANT["k"] / dh * (1 + 3.6 * (1 - dh / Dm) * (dh / Dm) ** 0.8)


# The 2012 Nissan Leaf's motor, water jacketed, 48 slots and 8 poles like ours, 80 kW. Sizes: ORNL (Miller, DOE review APE051,
# 2013; Burress, APE006, 2013); slot, wire and coil: R. Yang, McMaster University thesis, 2016, table 3.1 and fig. 3.12; jacket,
# the winding's own conductivity and its contacts, all measured: NREL (Moreno, Bennion, FY15 report, NREL/MP-5400-64941; OSTI
# 1860480, table 2). The steel, the contact to the jacket, the films are P's: the method's own.
LEAF = dict(slots=48, bore=65.48, od=99.06, stack=151.38, slot_r=(66.4, 86.44), slot_w=(2.74, 5.36), copper_mm2=47.51, end_mm=50.0, out=(29.15, 12.35),
            k_slot=0.99, wire_liner=1645.0, liner_iron=556.0, liner_mm=0.25, liner_k=0.18, jacket_r=(99.06, 105.4, 117.9, 125.0), channels=(-46.0, 0.0, 46.0),
            channel=(35.0, 12.5), k_jacket=167.0, R20=5.67e-3)


def leaf(flow=10.0, rpm=0.0, p=None):
    """The Leaf's stator, jacket and coolant as a network of the same pieces; with a speed also its rotor (one body), the
    gap and the end spaces."""
    v = {k: x[0] for k, x in P.items()}
    v.update(p or {})
    N, L, S = Net(), LEAF, LEAF["slots"]
    half = L["stack"] / 2
    z = np.array([-half, -68, -58, -46, -34, -22, -11, 0, 11, 22, 34, 46, 58, 68, half])
    dz = np.diff(edges_of(z)) * 1e-3
    (r1, r2), th = L["slot_r"], (L["slot_r"][1] - L["slot_r"][0]) / 5
    wide = lambda r: float(np.interp(r, [r1, r2], L["slot_w"]))
    ly = np.linspace(r1 + th / 2, r2 - th / 2, 5)
    st = N.body("stator_iron", np.r_[L["bore"], ly, 88.5, 92.0, 95.5, L["od"]], z, (v["k_sheet"] * 0.97, 7600 * 0.97, SHEET_CP),
                lambda r: 1 - S * (2.85 if r < r1 else wide(r) if r < r2 else 0) / (2 * pi * r), kz=1.7)
    zw = np.r_[-half - 29.15, -half - 19, -half - 9, z, half + 4, half + 8, half + 12.35]
    zb = edges_of(zw)
    path = lambda a, b: (max(0, min(b, half) - max(a, -half)) + L["end_mm"] / 12.35 * max(0, b - max(a, half)) + L["end_mm"] / 29.15 * max(0, min(b, -half) - a)) * 1e-3
    c, a_cu, j0 = N.domain("winding", ly, zw), L["copper_mm2"] / 5 * 1e-6, 3
    for j in range(len(zw)):
        for l in range(5):
            N.C[c[j, l]] += S * a_cu * path(zb[j], zb[j + 1]) * CU[1] * CU[2] * 1.1
            if j + 1 < len(zw):
                N.edge(c[j, l], c[j + 1, l], S * CU[0] * a_cu / path(zw[j], zw[j + 1]))
            if l < 4 and j0 <= j < j0 + len(z):
                N.edge(c[j, l], c[j, l + 1], S * L["k_slot"] * wide((ly[l] + ly[l + 1]) / 2) * dz[j - j0] / th)
            elif l < 4:
                N.edge(c[j, l], c[j, l + 1], 0.76 * 2 * pi * 76.5 * (zb[j + 1] - zb[j]) * 1e-3 / (1.2 * th))
    r = 1 / L["wire_liner"] + L["liner_mm"] * 1e-3 / L["liner_k"] + 1 / L["liner_iron"]
    for j in range(len(z)):
        for l in range(5):
            N.edge(c[j0 + j, l], st[j, l + 1], 2 * S * th * 1e-3 * dz[j] / (wide(ly[l]) * 1e-3 / (6 * L["k_slot"]) + r))
        N.edge(c[j0 + j, 4], st[j, 6], S * wide(r2 - 1) * 1e-3 * dz[j] / (th * 0.5e-3 / L["k_slot"] + r + 2e-3 / v["k_sheet"]))
    zj = np.r_[-105.0, -90.0, z, 90.0, 105.0]
    ja, bj, (a0, a1, a2, a3), ka = N.domain("jacket", L["jacket_r"], zj), edges_of(zj), L["jacket_r"], L["k_jacket"]
    ring = lambda a, b: pi * (b * b - a * a) * 1e-6
    shells = ((a0, (a0 + a1) / 2), ((a0 + a1) / 2, a1), (a2, (a2 + a3) / 2), ((a2 + a3) / 2, a3))
    h = film(flow, L["channel"][0] * 1e-3, L["channel"][1] * 1e-3, 0.2233) * v["h_coolant"]
    inlet = N.domain("coolant_inlet", [111.0], [-70.0])[0, 0]
    N.C[inlet] = 1e9
    N.fixed.append((inlet, D.COOLANT_C, "inlet"))
    N.water, last = [], inlet
    for j in range(len(zj)):
        d = (bj[j + 1] - bj[j]) * 1e-3
        cv = float(np.mean([any(abs(x - q) < L["channel"][0] / 2 for q in L["channels"]) for x in np.linspace(bj[j], bj[j + 1], 41)]))
        for i, (a, b) in enumerate(shells):
            N.C[ja[j, i]] += AL[1] * AL[2] * ring(a, b) * d
            if j + 1 < len(zj):
                N.edge(ja[j, i], ja[j + 1, i], ka * ring(a, b) / ((zj[j + 1] - zj[j]) * 1e-3))
        N.C[ja[j, 1]] += AL[1] * AL[2] * ring(a1, a2) * d * (1 - cv)
        N.edge(ja[j, 0], ja[j, 1], 2 * pi * ka * d / log(a1 / a0))
        N.edge(ja[j, 1], ja[j, 2], 2 * pi * ka * d * (1 - cv) / log(a2 / a1))
        N.edge(ja[j, 2], ja[j, 3], 2 * pi * ka * d / log(a3 / a2))
        if cv:
            q = N.domain(f"coolant_{j}", [111.0], [zj[j]])[0, 0]
            N.C[q] = COOLANT["rho"] * COOLANT["cp"] * ring(a1, a2) * d * cv
            side = 0.85 * L["channel"][1] / L["channel"][0]
            N.edge(q, ja[j, 1], h * 2 * pi * a1 * 1e-3 * d * cv * (1 + side))
            N.edge(q, ja[j, 2], h * 2 * pi * a2 * 1e-3 * d * cv * (1 + side))
            N.flow.append((last, q, flow / 60e3 * COOLANT["rho"] * COOLANT["cp"]))
            N.water.append(q)
            last = q
    for j in range(len(z)):
        N.edge(st[j, -1], ja[j + 2, 0], 2 * pi * a0 * 1e-3 * dz[j] / v["r_shrink"])
    N.heat("copper", c, np.repeat([[path(zb[j], zb[j + 1])] for j in range(len(zw))], 5, 1))
    N.heat("teeth", st[:, 1:6], np.repeat(dz[:, None], 5, 1))
    N.heat("yoke", st[:, 6:], np.repeat(dz[:, None], 4, 1))
    if rpm:
        ro = N.domain("rotor", [40.0], [0.0])[0, 0]
        N.C[ro] = 16.4 * 465
        w, g, rm = rpm * 2 * pi / 60, 0.495e-3, 65.2e-3
        rho, mu, k = R.air(100.0)
        Ta = w ** 2 * rm * g ** 3 * (rho / mu) ** 2
        hg = max(2.0, 0.128 * Ta ** 0.367 if Ta < 1e4 else 0.409 * Ta ** 0.241) * k / (2 * g) + 7
        for j in range(len(z)):
            N.edge(ro, st[j, 0], hg * 2 * pi * rm * dz[j])
        he = v["h_end"] * (15 + 6 * (0.25 * w * rm) ** 0.9)
        for s, rows, out, end in ((1, c[-3:], L["out"][1], ja[-1]), (-1, c[:3], L["out"][0], ja[0])):
            air_ = N.domain(f"air{s}", [80.0], [s * 95.0])[0, 0]
            N.C[air_] = 1.0
            A = 2 * pi * 0.0765 * (0.020 + 2e-3 * out)                          # the end winding as a ring of round section
            for a in rows.ravel():
                N.edge(air_, a, he * A / rows.size)
            N.edge(air_, end[0], he * (2 * pi * 0.099 * 0.029 + pi * 0.099 ** 2))
            N.edge(air_, ro, he * pi * 0.065 ** 2)
        N.heat("rotor", [ro])
    N.probe("ends", np.r_[c[:3].ravel(), c[-3:].ravel()])
    N.probe("bore", st[:, 0])
    N.probe("bore_middle", st[7, 0])
    N.probe("jacket", ja[:, 3])
    N.probe("hot", c, "max")
    return N.freeze()


def settle(N, watts):
    """Settled temperatures for fixed losses."""
    f = N.free
    T = np.zeros(N.n)
    T[N.fix] = N.fixT
    K = N.matrix(0)
    q = N.S @ np.array([watts.get(k, 0.0) for k in N.names])
    T[f] = spl.spsolve(K[f][:, f].tocsc(), q[f] - K[f][:, N.fix] @ N.fixT)
    return T


# NREL/MP-5400-64941, fig. I-3: K/W from the winding's ends (mean of both sides) and from the bore's middle to the coolant,
# 530 W of direct current, against the flow in l/min
NREL_FLOW, NREL_ENDS, NREL_BORE = [1.8, 4.0, 8.1, 10.0, 12.0], [0.0575, 0.0500, 0.0489, 0.0479, 0.0475], [0.0348, 0.0267, 0.0263, 0.0254, 0.0248]
# ORNL, Burress, APE006, 2013, p. 11-12: at 7000 rpm, coolant 65 C, held for 30 to 60 minutes; the hottest thermocouple, and the
# motor's measured efficiency there
ORNL_RUN = {50: (109.0, 96.4), 60: (117.0, 96.9), 70: (126.0, 97.05), 80: (136.0, 97.1)}


# the same chart in time, read off its picture (+-2 K, +-0.4 min): minutes after the step from rest to 50 kW, hottest thermocouple
ORNL_WARMING = ([1.0, 2.2, 3.4, 4.7, 10.6, 13.0, 19.0, 27.5, 39.4, 51.5], [77.4, 82.9, 87.9, 91.7, 102.6, 104.1, 105.1, 106.9, 108.3, 109.3])


def leaf_running(kw, p=None, flow=10.0, power_factor=0.95, minutes=None):
    """The Leaf at 7000 rpm: the measured loss, split: copper from the current the 375 V allow, the rest four fifths iron of the
    stator, 13 % rotor, 7 % bearings (which do not reach the stator). minutes: the hottest place at these times after the
    step from the coolant's temperature, instead of the settled one."""
    eff = ORNL_RUN[kw][1]
    total = kw * 1e3 * (100 / eff - 1)
    I = (kw * 1e3 + total) / (3 * 375 / sqrt(3) / sqrt(2) * power_factor)
    N = leaf(flow, 7000.0, p)
    T_cu = 120.0
    for _ in range(20):
        cu = min(3 * LEAF["R20"] * (1 + R.ALPHA_CU * (T_cu - 20)) * I * I, total)
        rest = total - cu
        T = settle(N, dict(copper=cu, teeth=0.8 * 0.6 * rest, yoke=0.8 * 0.4 * rest, rotor=0.13 * rest))
        T_cu = float(T[N.ix["winding"]].mean())
    if minutes is not None:
        f, K, dt = N.free, N.matrix(0), 2.0
        q = N.S @ np.array([dict(copper=cu, teeth=0.48 * rest, yoke=0.32 * rest, rotor=0.13 * rest).get(k, 0.0) for k in N.names])
        lu, T, out, t = spl.splu((K[f][:, f] + sp.diags(N.c[f] / dt)).tocsc()), settle(N, {}), [], 0.0
        for m in minutes:
            while t < m * 60:
                T[f] = lu.solve(N.c[f] / dt * T[f] + q[f] - K[f][:, N.fix] @ N.fixT)
                t += dt
            out.append(N.read(T)["hot"])
        return out
    return N.read(T)["hot"], total, cu, I


def check_leaf():
    from verify import entry
    ref = D.COOLANT_C
    N = leaf(10.0)
    T = settle(N, dict(copper=567.0))
    q, water = N.read(T), float(T[N.water].mean())
    nrel = "NREL/MP-5400-64941 (2016), https://www.nrel.gov/docs/fy16osti/64941.pdf; OSTI 1860480, Fig. 9, https://www.osti.gov/servlets/purl/1860480"
    ends, bore = q["ends"] - water, q["bore"] - water
    base = "2012 Nissan Leaf motoru (su gömlekli, 48 oluk, 8 kutup); sargısına 567 W doğru akım, 65 °C su, 10 l/dk"
    base_en = "The 2012 Nissan Leaf motor (water jacket, 48 slots, 8 poles); 567 W of direct current in its winding, coolant at 65 °C, 10 l/min"
    o = [entry("leaf_ends", "Leaf motoru: sargı başının suya göre ısınması", "Leaf motor: how much its end winding warms over the coolant", ends, 91.4 - ref, "K", 100 * (ends / (91.4 - ref) - 1),
               "published measurement", nrel, base + ". Yöntemimiz o motorun yayımlanmış ölçülerine uygulandı; sargısının iletkenliği ve kâğıdının teması da ölçülmüş değerler",
               base_en + ". Our method on that motor's published sizes; its winding's conductivity and its liner's contact are measured values too"),
         entry("leaf_bore", "Leaf motoru: diş uçlarının suya göre ısınması", "Leaf motor: how much its tooth tips warm over the coolant", bore, 79.2 - ref, "K", 100 * (bore / (79.2 - ref) - 1),
               "published measurement", nrel, base + ": sac, gömleğe sıkı geçme ve su filmi, hepsi bizim değerlerimizle",
               base_en + ": sheets, the fit in the jacket and the coolant's film, all with our own values")]
    rows = []
    for f, a, b in zip(NREL_FLOW, NREL_ENDS, NREL_BORE):
        M = leaf(f)
        t = settle(M, dict(copper=530.0))
        r, w = M.read(t), float(t[M.water].mean())
        rows.append(dict(flow_l_min=f, ours_ends_K_W=(r["ends"] - w) / 530, measured_ends_K_W=a, ours_bore_K_W=(r["bore_middle"] - w) / 530, measured_bore_K_W=b))
    e = [100 * (x["ours_ends_K_W"] / x["measured_ends_K_W"] - 1) for x in rows]
    o.append(entry("leaf_flow", "Leaf motoru: sargı başından suya ısıl direnç, 10 l/dk", "Leaf motor: thermal resistance from end winding to coolant, 10 l/min", rows[3]["ours_ends_K_W"], rows[3]["measured_ends_K_W"], "K/W",
                   e[3], "published measurement", nrel, f"Debi 4 ile 12 l/dk arasındayken ölçümden en çok %{-min(e[1:]):.0f} uzak; 1,8 l/dk'da akış laminere döner, formülümüz su filmini olduğundan zayıf sayar (%{e[0]:.0f} fazla direnç)",
                   f"From 4 to 12 l/min at most {-min(e[1:]):.0f} % from the measurement; at 1.8 l/min the flow turns laminar and our formula makes the coolant's film too weak ({e[0]:.0f} % too much resistance)", table=rows))
    src = "ORNL, T. Burress, Benchmarking State-of-the-Art Technologies, APE006, 2013, p. 11-12, https://www.energy.gov/sites/prod/files/2014/03/f13/ape006_burress_2013_o.pdf"
    run = [dict(zip(("power_kW", "ours_C", "measured_C", "loss_W", "copper_W", "current_A"), (k, *(lambda a: (a[0], ORNL_RUN[k][0], *a[1:]))(leaf_running(k))))) for k in ORNL_RUN]
    lo, hi = leaf_running(80, power_factor=1.0)[0], leaf_running(80, power_factor=0.9)[0]
    d = [x["ours_C"] - x["measured_C"] for x in run]
    for k in (80, 50):
        x = next(x for x in run if x["power_kW"] == k)
        o.append(entry(f"leaf_{k}kW", f"Leaf motoru çalışırken, {k} kW: en sıcak yerin suya göre ısınması", f"Leaf motor at work, {k} kW: its hottest place over the coolant", x["ours_C"] - ref, x["measured_C"] - ref, "K",
                       100 * ((x["ours_C"] - ref) / (x["measured_C"] - ref) - 1), "published measurement", src,
                       f"7000 d/dk'da bir saat tutulmuş, 65 °C su; kayıp ölçülen verimden, bakırla demire bölünüşü bizim varsayımımız. Ölçülen {x['measured_C']:.0f} °C, bizimki {x['ours_C']:.0f} °C; dört güçte {-max(d):.0f} ile {-min(d):.0f} derece düşük",
                       f"Held for an hour at 7000 rpm, coolant 65 °C; the loss from the measured efficiency, its split between copper and iron assumed. Measured {x['measured_C']:.0f} °C, ours {x['ours_C']:.0f} °C; over four powers {-max(d):.0f} to {-min(d):.0f} K low",
                       table=run, split=f"power factor 1.0 to 0.9 moves the 80 kW point from {lo:.0f} to {hi:.0f} C"))
    t, meas = ORNL_WARMING
    ours = leaf_running(50, minutes=t)
    far = max(abs(a - b) for a, b in zip(ours, meas))
    o.append(entry("leaf_warming", "Leaf motoru: 50 kW'a geçince 5 dakikada ısınması", "Leaf motor: its warming in the 5 minutes after the step to 50 kW", ours[3] - ref, meas[3] - ref, "K", 100 * ((ours[3] - ref) / (meas[3] - ref) - 1),
                   "published measurement", src, f"Isı sığalarını sınar: bir saat boyunca ölçülen eğriden en çok {far:.0f} derece ayrılıyoruz. Güç kesilince ölçülen soğuma bizimkinden yavaş (yarı yola 3,7 dakika, bizde 2,1); motorun o sırada dönüp dönmediği raporda yazmıyor",
                   f"Tests the heat capacities: over the hour we stay within {far:.0f} K of the measured curve. After the power is cut the measured cooling is slower than ours (half way in 3.7 minutes, ours 2.1); the report does not say whether the motor was still turning",
                   curve=dict(minutes=t, measured_C=meas, ours_C=ours)))
    return o


def check_exact():
    """The network's own arithmetic: a hollow cylinder that makes heat, and one that cools; then the whole motor's balance."""
    from verify import entry
    k, ri, ro, h, q = 22.0, 0.040, 0.110, 800.0, 1.0e6                          # W/mK, m, W/m2K, W/m3
    N = Net()
    r = np.linspace(ri, ro, 12) * 1e3
    b = N.body("ring", r, [0.0, 50.0, 100.0], (k, 7600.0, 463.0))
    w = N.domain("water", [120.0], [0.0])[0, 0]
    N.C[w] = 1e9
    N.fixed.append((w, 65.0, "water"))
    dz, rb = np.diff(edges_of([0.0, 50.0, 100.0])) * 1e-3, edges_of(r) * 1e-3
    for j in range(3):
        N.edge(b[j, -1], w, h * 2 * pi * ro * dz[j])
    vol = np.pi * np.diff(rb ** 2)[None] * dz[:, None]
    N.heat("heat", b, vol)
    N.probe("inner", b[:, 0])
    N.freeze()
    T = settle(N, dict(heat=q * vol.sum()))
    exact = lambda x: 65 + q * (ro ** 2 - ri ** 2) / (2 * ro * h) + q / (4 * k) * (ro ** 2 - x ** 2) - q * ri ** 2 / (2 * k) * log(ro / x)
    v, e = N.read(T)["inner"] - 65, exact(ri) - 65
    o = [entry("cylinder", "Isı üreten boru, kararlı hâl", "A tube that makes heat, settled", v, e, "K", 100 * (v / e - 1), "exact solution", "Fourier: k (1/r) d/dr(r dT/dr) + q = 0",
               "Ağımızın kesin çözümü bilinen bir problemi: içi yalıtılmış, dışı soğutulan, her yerinde ısı üreten çelik boru, 12 halka", "Our network on a problem whose exact solution is known: a steel tube, insulated inside, cooled outside, making heat everywhere; 12 rings")]
    # a plate cooling from both faces: Fourier's series; the network stepped as the scene steps it
    L, h2, dt = 0.010, 2000.0, 0.05
    M = Net()
    big = 1e4
    rr = np.linspace(big, big + L * 1e3, 16)
    p = M.body("plate", rr, [0.0, 1.0], (k, 7600.0, 463.0))
    s = M.domain("bath", [big - 5], [0.0])[0, 0]
    M.C[s] = 1e9
    M.fixed.append((s, 0.0, "bath"))
    M.probe("middle", p[:, 0])
    for j in range(2):
        M.edge(p[j, -1], s, h2 * 2 * pi * rr[-1] * 1e-3 * 0.5e-3)
    M.heat("cu_none", p)
    M.freeze()
    T = np.full(M.n, 100.0)
    T[s] = 0.0
    n = 200
    T = M.march(T, 0, {}, {}, dt, n)
    a, Bi, t = k / (7600.0 * 463.0), h2 * L / k, n * dt
    from scipy.optimize import brentq
    z = [brentq(lambda x: x * np.tan(x) - Bi, i * pi + 1e-9, i * pi + pi / 2 - 1e-9) for i in range(12)]
    e = 100 * sum(4 * sin(x) / (2 * x + sin(2 * x)) * exp(-x * x * a * t / L ** 2) for x in z)
    v = M.read(T)["middle"]
    o.append(entry("cooling", "Soğuyan levha, zamanla", "A plate cooling, in time", v, e, "K", 100 * (v / e - 1), "exact solution", "Fourier serisi, Bi = %.2f" % Bi,
                   "100 K sıcak çelik levhanın ortası 10 s sonra; sahnenin de kullandığı geri Euler adımıyla, 0,05 s", "The middle of a steel plate 100 K hot, after 10 s; with the backward Euler step the scene uses, 0.05 s"))
    # the whole motor, uphill: what goes in must come out
    N, m = build(), Map()
    rpm, tq = R.DUTIES["yokus"]
    loss, dc, _ = m.at(rpm, tq)
    T = N.steady(rpm, loss, dc, tol=1e-8)
    into = float(N.heat_at(loss, dc, T).sum())
    water = N.flow[-1][2] * (T[N.flow[-1][1]] - D.COOLANT_C)
    hall, oil = (-float((N.matrix(rpm)[N.ix[k][0, 0]] @ T).item()) for k in ("hall", "gearbox_oil"))
    total = water + hall + oil
    o.append(entry("balance", "Motorun ısı dengesi, yokuşta", "The motor's heat balance, uphill", total, into, "W", 100 * (total / into - 1), "exact solution", "Enerji korunumu",
                   f"Kayıpların toplamı, çıkan ısıya eşit olmalı: suya {water:.0f} W, dişli kutusunun yağına {oil:.0f} W, salonun havasına {hall:.0f} W",
                   f"The losses' sum must equal the heat that leaves: {water:.0f} W with the coolant, {oil:.0f} W into the gearbox's oil, {hall:.0f} W into the hall's air"))
    return o


def check_rotor():
    """The rotor sheet's own heat flow in two dimensions, from the rim to the shaft past holes, pockets and magnets, against
    the network's rings."""
    import em_fem as E
    import lamination as L
    from verify import entry
    v = {k: x[0] for k, x in P.items()}
    ks = v["k_sheet"] * D.STACK_FACTOR
    m = F.rotor_mesh(1.0)
    on = np.isin(m.R, (1, 2, 3, 4, 7))
    X, T, reg = m.P * 1e-3, m.T[on], m.R[on]
    Ns, gx, gy, w, xq = E.geometry(X, T)
    r = np.hypot(*xq.mean(1).T) * 1e3
    k = np.zeros((len(T), 2, 2))
    k[reg == 1], k[np.isin(reg, (3, 4))] = np.eye(2) * ks, np.eye(2) * 0.03
    a = radians(L.ROTOR["tilt"])
    for i, ax in ((2, (cos(a), -sin(a))), (7, (cos(a), sin(a)))):                # a magnet between its two films of glue
        k[reg == i] = np.eye(2) * NDFEB[0] + np.outer(ax, ax) * (5.2 / (5.0 / NDFEB[0] + 0.2 / 0.2) - NDFEB[0])
    g = np.stack([gx, gy], -1)
    n = len(X)
    K = sp.csc_matrix((np.einsum("eq,eqia,eab,eqjb->eij", w, g, k, g).ravel(), (np.repeat(T, 6, 1).ravel(), np.tile(T, (1, 6)).ravel())), shape=(n, n))
    rim = (reg == 1) & (r > 72.2)
    f = np.zeros(n)
    np.add.at(f, T[rim].ravel(), np.einsum("eq,qi->ei", w[rim], Ns).ravel() / (8 * w[rim].sum()))
    used = np.unique(T)
    free = used[np.abs(np.hypot(*X[used].T) * 1e3 - D.ROTOR_ID / 2) > 1e-3]
    u = np.zeros(n)
    u[free] = spl.spsolve(K[free][:, free], f[free])
    at = (reg == 1) & (r > 72.8)
    exact = float((np.einsum("qi,ei->eq", Ns, u[T[at]]) * w[at]).sum() / w[at].sum())
    N = Net()
    ro, mg, _, _ = rotor_sheets(N, v, [0.0, 1000.0])
    N.fixed += [(int(i), 0.0, "shaft") for i in ro[:, 0]]
    N.heat("rim", ro[:, -1])
    N.freeze()
    t = float(settle(N, dict(rim=1.0))[ro[:, -1]].mean())
    s = 600 / 0.14
    return [entry("rotor_sheet", "Rotor sacında ısı yolu", "The way of heat through the rotor's sheet", t * s, exact * s, "K", 100 * (t / exact - 1), "computed another way", "iki boyutlu sonlu elemanlar, bizim ağımız",
                  "600 W rotorun kenarından mile gitseydi kenar milden bu kadar sıcak olurdu: mıknatıs yuvalarının ve deliklerin çevresinden dolaşan ısı, ağın halkalarıyla ve sacın kendisinde çözülerek",
                  "If 600 W went from the rotor's rim to the shaft the rim would be this much hotter: heat finding its way round pockets and holes, by the network's rings and solved on the sheet itself")]


def check_section():
    """A slot, its bars and its share of iron, solved in two dimensions on the field's own mesh, against the network's slice."""
    import em_fem as E
    from verify import entry
    # one filling for everything between copper and iron, so that both can say it exactly: what our film, liner and play make
    v = {k: x[0] for k, x in P.items()}
    k_ = (2 * D.WIRE_INS + 2 * D.LINER_T + 0.12) / 2 / (D.WIRE_INS / v["k_enamel"] + 0.06 / v["k_fill"] + D.LINER_T / v["k_liner"])
    v.update(k_enamel=k_, k_fill=k_, k_liner=k_)
    ks = v["k_sheet"] * D.STACK_FACTOR
    m = F.stator_mesh(1.0)
    deg = np.degrees(np.arctan2(*m.P[m.T[:, :3]].mean(1).T[::-1]))
    on = (np.abs(deg) < 3.75) & (m.R != 13)
    X, T, reg = m.P * 1e-3, m.T[on], m.R[on]
    Ns, gx, gy, w, xq = E.geometry(X, T)
    bars = (reg > 100) & (reg < 107)
    k = np.where(reg == 11, ks, np.where(bars, CU[0], k_))
    n = len(X)
    K = sp.csc_matrix(((np.einsum("eq,e,eqi,eqj->eij", w, k, gx, gx) + np.einsum("eq,e,eqi,eqj->eij", w, k, gy, gy)).ravel(),
                       (np.repeat(T, 6, 1).ravel(), np.tile(T, (1, 6)).ravel())), shape=(n, n))
    # the hill's losses in the core, W per metre and slot: bars by layer, teeth, yoke; the outer edge held at 0
    loss, _, _ = Map().at(*R.DUTIES["yokus"])
    per = 1 / (D.SLOTS * D.STACK_L * 1e-3)
    r = np.hypot(*xq.mean(1).T) * 1e3
    groups = [(reg == 101 + l, loss[f"cu_slot_{l + 1}"] * per) for l in range(D.LAYERS)] + [((reg == 11) & (r < D.SLOT_BOTTOM_R), loss["fe_teeth"] * per), ((reg == 11) & (r >= D.SLOT_BOTTOM_R), loss["fe_yoke"] * per)]
    f = np.zeros(n)
    for g, q in groups:
        np.add.at(f, T[g].ravel(), (np.einsum("eq,qi->ei", w[g], Ns) * q / w[g].sum()).ravel())
    used = np.unique(T)
    free = used[np.abs(np.hypot(*X[used].T) * 1e3 - D.STATOR_OD / 2) > 1e-3]
    u = np.zeros(n)
    u[free] = spl.spsolve(K[free][:, free], f[free])
    mean = lambda g: float((np.einsum("qi,ei->eq", Ns, u[T[g]]) * w[g]).sum() / w[g].sum())
    sheet = [mean(reg == 101 + l) for l in range(D.LAYERS)] + [mean((reg == 11) & (r < D.SLOT_BOTTOM_R))]
    N = Net()
    G = stator(N, v, [0.0, 1000.0], ends=False)
    N.fixed += [(int(i), 0.0, "edge") for i in G.st[:, -1]]
    for l in range(D.LAYERS):
        N.heat(f"b{l}", G.w[:, l])
    # iron: evenly by its section, as in the solution beside it
    rb = edges_of(G.rs)
    area = np.array([np.trapezoid([2 * pi * x * G.tooth(x) for x in np.linspace(a, b, 41)], np.linspace(a, b, 41)) for a, b in zip(rb[:-1], rb[1:])])
    t = np.arange(len(G.rs)) <= D.LAYERS
    N.heat("teeth", G.st[:, t], np.repeat(area[t][None], 2, 0))
    N.heat("yoke", G.st[:, ~t], np.repeat(area[~t][None], 2, 0))
    N.freeze()
    q = {f"b{l}": groups[l][1] * D.SLOTS for l in range(D.LAYERS)}
    q.update(teeth=groups[-2][1] * D.SLOTS, yoke=groups[-1][1] * D.SLOTS)
    T_ = settle(N, q)
    net = [float(T_[G.w[:, l]].mean()) for l in range(D.LAYERS)] + [float((T_[G.st[:, t]] * area[t]).sum() / area[t].sum() / 2)]
    h = int(np.argmax(sheet[:-1]))
    e = [100 * (a / b - 1) for a, b in zip(net, sheet)]
    return [entry("section", "Olukta en sıcak bakır, kesitte", "The slot's hottest copper, in section", net[h], sheet[h], "K", e[h], "computed another way", "iki boyutlu sonlu elemanlar, bizim ağımız",
                  f"Yokuşta, paketin ortasından bir dilim: bakırın sacın dış kenarından ne kadar sıcak olduğu, ağın halkalarıyla ve kesitin kendisinde çözülerek. Altı katmanda ve dişte fark en çok %{comma(f'{max(map(abs, e)):.1f}')}",
                  f"Uphill, a slice from the middle of the core: how much hotter the copper is than the sheets' outer edge, by the network's rings and solved on the section itself. In the six layers and the tooth at most {max(map(abs, e)):.1f} % apart",
                  table=dict(what=[f"layer {l + 1}" for l in range(D.LAYERS)] + ["tooth"], ours_K=net, elements_K=sheet))]


def check_launch():
    """500 A for a moment: the copper by hand and in the network."""
    from verify import entry
    N, m = build(), Map()
    T = N.steady(0, {}, {})
    T0 = T.copy()
    loss, dc, I = m.at(3000.0, m.limit(3000.0))
    T = N.march(T, 3000.0, loss, dc, 0.02, 25)
    w = N.ix["winding"]
    c = N.c[w]
    v = float(((T - T0)[w] * c).sum() / c.sum() / 0.5)
    J = D.I_MAX_RMS / D.PARALLEL / (R.BAR_AREA * 1e-6)
    x = sum(loss[k] for k in R.CU if k != "cu_leads") / sum(dc[k] for k in R.CU if k != "cu_leads")
    hand = R.rho_cu(65.0) * J * J * x / (CU[1] * CU[2])
    return [entry("launch", "Kalkışta bakırın ısınma hızı", "How fast the copper warms at launch", v, hand, "K/s", 100 * (v / hand - 1), "calculated by hand", "ρ J² / (c γ)",
                  f"500 A, 3000 d/dk, ilk yarım saniye; elle: {comma(f'{J / 1e6:.1f}')} A/mm², alternatif akım kaybı {comma(f'{x:.2f}')} katına çıkarıyor, hiç ısı kaçmıyor. Ağda emaye de ısınır, ısının bir kısmı da demire geçer",
                  f"500 A, 3000 rpm, the first half second; by hand: {J / 1e6:.1f} A/mm² and alternating current's factor {x:.2f}, no heat escaping. In the network the enamel warms too and some heat has already passed into the iron")]


if __name__ == "__main__":
    LIMITS.update(limits())
    if "--check" in sys.argv:
        for c in (check_exact, check_leaf, check_section, check_rotor, check_launch):
            R.store(c())
        raise SystemExit
    if "--sens" in sys.argv:
        sensitivity()
        raise SystemExit
    print({k: v["T"] for k, v in LIMITS.items()})
    N = build()
    print("nodes", N.n, "edges", len(N.ea), "+", len(N.ra), "coolant", {k: round(float(x), 2) for k, x in N.coolant.items()})
    if "--dry" not in sys.argv:
        write(N)
    report(N)
    m = Map()
    for n in range(0, 18001, 1500):
        t, why = continuous(N, m, n)
        print(f"{n:6d} rpm: for ever {t:5.0f} Nm of {m.limit(n):.0f} ({why})")
