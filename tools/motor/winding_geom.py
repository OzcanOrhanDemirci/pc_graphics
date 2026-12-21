"""Scene "motor": the hairpin winding in three dimensions, from the table in winding.py.

How a wire is made here. Every layer of the end windings lies on a *shell*, a surface of revolution r(zeta) (zeta: the
distance from the core's middle, the same formula at both ends). A leg's centre line is integrated along its true length
s from two angles: phi, the wire's angle from the axial direction inside the shell (bends over the wire's wide side, the
tool's radius), and psi, its climb out of the shell (the crown's step from one layer to the next, a bend over the flat
side). The flat of the wire always lies on its shell. So nothing is a chord, every bend has the radius of a tool, and
the wire's length is known: that is what lets the weld ends be untwisted without stretching the copper (vertex keys).

    python tools/motor/winding_geom.py [names...]     builds all parts, or the named groups (pins, welds, jumpers, liner,
                                                      leads, lacing), then proves the clearances
"""
import json
import sys
from functools import lru_cache
from math import acos, asin, atan2, ceil, cos, degrees, hypot, pi, radians, sin, sqrt, tan
from pathlib import Path

import numpy as np
from numba import njit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dims as D                                                                      # noqa: E402
import pmesh as M                                                                     # noqa: E402
import winding as W                                                                   # noqa: E402

GEN = M.GEN
SLOT = 2 * pi / D.SLOTS                                 # a slot pitch, radians
HALF = D.STACK_L / 2                                    # 70: the core's end faces

# ------------------------------------------------------------------------------------------------ numbers of the design
WI, HI, RI = D.WIRE_WI, D.WIRE_HI, D.WIRE_R + D.WIRE_INS          # insulated: 3.84 x 2.84, corners 0.72
WB, HB, RB = D.WIRE_W, D.WIRE_H, D.WIRE_R                         # bare: 3.60 x 2.60, corners 0.60
EXIT = 74.5                      # the wire runs straight out of the liner's cuff (74.0) to here, then bends
R_EDGE = 5.76                    # bend over the wide side, centre line: inside radius 3.84, one wire width
RAMP = 0.14                      # share of a bend's length in which its curvature builds up, and again at its end

# weld end (-z)
WELD_PITCH = 3.50                # radial pitch of the layers where they are welded: the legs are spread before twisting
WELD_R0 = 75.70                  # "layer 0", the jumpers; layer l stands at WELD_R0 + l * WELD_PITCH
WELD_BEND_END = 96.6             # zeta where the second bend ends and the straight, axial end begins
WELD_END = 103.4                 # zeta of the cut ends, all flush
STRIP = 6.6                      # length stripped of its film by laser
PINCH_GAP = 0.02                 # what stays between two partner ends when the welding fixture has pressed them together

# crown (+z)
CROWN_PITCH = 3.30               # radial pitch of the layers in the crown
CROWN_APEX = 94.4                # zeta of the centre line at the top of every head
CROWN_STEEP = radians(48.0)      # phi of the leg's last stretch before the head (the legs run at about 65)
STEEP_LEN = 2.6                  # its length
R_HEAD = 6.2                     # the head's bend over the wide side
R_STEP = 4.7                     # the step's two bends over the flat side
R_REV = 9.0                      # the bend from the leg into the steep stretch

KEYS = 25                        # twisted .. straight


def slot_r(l):
    return D.layer_radius(l)


# ---------------------------------------------------------------------------------------------------- shells and tracks
@njit(cache=True)
def _flare(z, z0, L):
    """0 .. 1 with two continuous derivatives, and its slope."""
    t = (z - z0) / L
    if t <= 0:
        return 0.0, 0.0
    if t >= 1:
        return 1.0, 0.0
    return t * t * t * (10 + t * (-15 + 6 * t)), 30 * t * t * (1 - t) * (1 - t) / L


@njit(cache=True)
def _run(ds, phi, psi, z0, r_slot, spread, fz0, fL, zout, rout, tout, bout, oout):
    """Integrates one leg. phi, psi are given at the 2n+1 half steps of n steps of length ds."""
    n = (len(phi) - 1) // 2
    z, th, off = z0, 0.0, 0.0                    # off: height over the layer's own shell, along its normal
    for i in range(n + 1):
        f, g = _flare(z, fz0, fL)
        be = np.arctan(spread * g)
        zout[i], rout[i], tout[i], bout[i], oout[i] = z, r_slot + spread * f, th, be, off
        if i == n:
            break
        # midpoint rule on the shell's meridian; the offset is measured along the normal, so the shell's own radius rules
        r = r_slot + spread * f + off * np.cos(be)
        a, b = phi[2 * i], psi[2 * i]
        zm = z + 0.5 * ds * np.cos(b) * np.cos(a) * np.cos(be)
        om = off + 0.5 * ds * np.sin(b)
        f, g = _flare(zm, fz0, fL)
        be = np.arctan(spread * g)
        r = r_slot + spread * f + om * np.cos(be)
        a, b = phi[2 * i + 1], psi[2 * i + 1]
        z += ds * np.cos(b) * np.cos(a) * np.cos(be)
        th += ds * np.cos(b) * np.sin(a) / r
        off += ds * np.sin(b)


def bend_len(angle, R):
    """Length of a bend whose curvature ramps up and down (cosine) over RAMP of it at each end and is 1/R between."""
    return abs(angle) * R / (1 - RAMP)


def bend(t):
    """Share of a bend's angle that is turned at the share t of its length."""
    t = np.clip(t, 0, 1)
    q, k = RAMP, 1 / (1 - RAMP)
    ramp = lambda x: 0.5 * (x - q / pi * np.sin(pi * x / q))                # integral of (1 - cos(pi x / q)) / 2
    return k * np.where(t < q, ramp(t), np.where(t > 1 - q, (1 - q) - ramp(1 - t), 0.5 * q + (t - q)))


class Leg:
    """One end of a wire from the slot's mouth outwards: the centre line on a fine grid of its length s, with frames.
    dirn: +1 the leg turns towards +theta, -1 towards -theta. end: +1 the crown, -1 the weld end."""

    def __init__(self, s, phi, psi, r_slot, spread, fz0, fL):
        n = (len(s) - 1) // 2
        ds = (s[-1] - s[0]) / n
        z, r, t, b, o = (np.empty(n + 1) for _ in range(5))
        _run(ds, phi, psi, EXIT, r_slot, spread, fz0, fL, z, r, t, b, o)
        self.s, self.zeta, self.rs, self.th, self.beta, self.off = s[::2], z, r, t, b, o
        self.phi, self.psi, self.L = phi[::2], psi[::2], s[-1]

    @property
    def end(self):
        return self.zeta[-1], self.th[-1]

    def frames(self, s, theta0, dirn, side):
        """Centre, tangent (outwards along the leg), flat normal, at lengths s."""
        g = lambda a: np.interp(s, self.s, a)
        z, rs, th, be, off, ph, ps = map(g, (self.zeta, self.rs, self.th, self.beta, self.off, self.phi, self.psi))
        r = rs + off * np.cos(be)
        z = z - off * np.sin(be)
        a = theta0 + dirn * th
        er = np.stack([np.cos(a), np.sin(a), 0 * a], 1)
        et = np.stack([-np.sin(a), np.cos(a), 0 * a], 1) * dirn
        ez = np.zeros_like(er)
        ez[:, 2] = side
        cb, sb = np.cos(be)[:, None], np.sin(be)[:, None]
        tm, nn = cb * ez + sb * er, cb * er - sb * ez
        cp, sp = np.cos(ps)[:, None], np.sin(ps)[:, None]
        along = np.cos(ph)[:, None] * tm + np.sin(ph)[:, None] * et
        return er * r[:, None] + ez * z[:, None], cp * along + sp * nn, cp * nn - sp * along


GRID = 0.02                      # mm, the integration grid


def _grid(L):
    n = max(8, int(ceil(L / GRID)))
    return np.linspace(0, L, 2 * n + 1)


def _solve2(fun, x, target, lim=(0.06, 3.0)):
    """Newton for an angle and a length, finite differences, steps held to `lim`."""
    x = np.array(x, float)
    for _ in range(60):
        f = np.array(fun(*x)) - target
        if abs(f).max() < 1e-7:
            return x
        J = np.empty((2, 2))
        for k in range(2):
            h = np.zeros(2)
            h[k] = 1e-5
            J[:, k] = (np.array(fun(*(x + h))) - target - f) / 1e-5
        x = x - np.clip(np.linalg.solve(J, f), -np.array(lim), np.array(lim))
    raise RuntimeError(f"no solution {x} {f}")


# ------------------------------------------------------------------------------------------------------- the weld end
def weld_r(l):
    return WELD_R0 + l * WELD_PITCH


def weld_flare(l):
    """Where a layer leaves its slot's radius for the welding radius: the outer layers first, so that the shells fan out
    and never press on one another. (start, length)"""
    return 74.3 + 0.42 * (6 - l), 13.5


def _weld_leg(l, phi0, K, spread):
    s = _grid(K)
    Lb = bend_len(phi0, R_EDGE)
    phi = phi0 * np.minimum(bend(s / Lb) if Lb > 0 else 0 * s, bend((K - s) / Lb) if Lb > 0 else 0 * s) if Lb > 1e-9 else 0 * s
    return Leg(s, phi, 0 * s, slot_r(l), spread, *weld_flare(l))


@lru_cache(maxsize=None)
def weld_design(l):
    """(phi0, K): the leg's angle and its length from the slot's mouth to the straight end, for the finished twist."""
    sp = weld_r(l) - slot_r(l)

    def f(p, k):
        return _weld_leg(l, p, k, sp).end
    p, k = _solve2(f, (1.10, 40.0), np.array([WELD_BEND_END, W.TWIST * SLOT]))
    return float(p), float(k)


@lru_cache(maxsize=None)
def weld_leg(l, tau):
    """The leg at untwist tau: 0 twisted and welded, 1 straight. The length K is the same in all of them."""
    p0, K = weld_design(l)
    sp = (weld_r(l) - slot_r(l)) * float(spread_left(tau))
    want = W.TWIST * SLOT * (1 - tau)
    if want < 1e-12:
        return _weld_leg(l, 0.0, K, sp)
    lo, hi = 0.0, p0 * 1.02
    for _ in range(60):                                       # the twist grows with phi
        mid = 0.5 * (lo + hi)
        if _weld_leg(l, mid, K, sp).end[1] < want:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-10:
            break
    return _weld_leg(l, 0.5 * (lo + hi), K, sp)


def spread_left(tau):
    """The spread between the layers closes in the second half of the untwisting."""
    t = np.clip((tau - 0.45) / 0.55, 0, 1)
    return 1 - t * t * (3 - 2 * t)


def pinch_left(tau):
    """The fixture's pinch springs back as soon as the weld is cut."""
    t = np.clip(tau / 0.12, 0, 1)
    return 1 - t * t * (3 - 2 * t)


# ----------------------------------------------------------------------------------------------------------- the crown
def crown_r(l):
    return slot_r(1) + (l - 1) * CROWN_PITCH


def crown_flare(l):
    return 74.3 + 0.2 * (6 - l), 9.0


def _step_half():
    """Half of the step between two layers: (length, largest climb angle) for bends of R_STEP with ramps."""
    lo, hi = 0.05, 1.5
    for _ in range(60):
        m = 0.5 * (lo + hi)
        L = bend_len(m, R_STEP)
        t = np.linspace(0, 1, 2001)
        rise = np.trapezoid(np.sin(m * bend(t)), t) * L
        lo, hi = (m, hi) if rise < CROWN_PITCH / 2 else (lo, m)
    return bend_len(m, R_STEP), m


def _crown_leg(l, phi1, ell, step, rise):
    """From the slot's mouth to the top of the head. rise +1: an odd layer climbing outwards, -1: an even one inwards."""
    L1, L2, L3 = bend_len(phi1, R_EDGE), bend_len(phi1 - CROWN_STEEP, R_REV), bend_len(pi / 2 - CROWN_STEEP, R_HEAD) * HEAD_HALF
    b1, b2, b3, b4 = L1 + ell, L1 + ell + L2, L1 + ell + L2 + STEEP_LEN, L1 + ell + L2 + STEEP_LEN + L3
    s = _grid(b4)
    phi = phi1 * bend(s / L1) - (phi1 - CROWN_STEEP) * bend((s - b1) / L2) + (pi / 2 - CROWN_STEEP) * _head((s - b3) / L3)
    Ls, pm = step
    psi = rise * pm * bend((s - (b4 - Ls)) / Ls)
    return Leg(s, phi, psi, slot_r(l), crown_r(l) - slot_r(l), *crown_flare(l))


# the head's bend is symmetric about its top, so its first half has a ramp only at its beginning
HEAD_HALF = (1 - RAMP) / (1 - RAMP / 2)


def _head(t):
    """Half a bend: curvature ramps up at the start and is full at the top."""
    t = np.clip(t, 0, 1)
    q = RAMP
    k = 1 / (1 - q / 2)
    return k * np.where(t < q, 0.5 * (t - q / pi * np.sin(pi * t / q)), 0.5 * q + (t - q))


@lru_cache(maxsize=None)
def crown_leg(l):
    step, rise = _step_half(), (1 if l % 2 else -1)

    def f(p, e):
        return _crown_leg(l, p, e, step, rise).end
    p, e = _solve2(f, (1.13, 14.0), np.array([CROWN_APEX, W.TWIST * SLOT]))
    leg = _crown_leg(l, float(p), float(e), step, rise)
    leg.phi1, leg.ell = float(p), float(e)
    return leg


# ------------------------------------------------------------------------------------------------------- whole wires
class Track:
    """A wire's centre line with its frame: C centre, T along the wire, N across its flat side (outwards), B = N x T."""

    def __init__(self, C, T, N, s):
        N = N - (N * T).sum(1)[:, None] * T
        self.C, self.T, self.s = C, T / np.linalg.norm(T, axis=1)[:, None], s
        self.N = N / np.linalg.norm(N, axis=1)[:, None]
        self.B = np.cross(self.N, self.T)

    def turned(self, ang):
        c, s = cos(ang), sin(ang)
        R = np.array([[c, s, 0], [-s, c, 0], [0, 0, 1.0]])
        t = Track.__new__(Track)
        t.C, t.T, t.N, t.B, t.s = self.C @ R, self.T @ R, self.N @ R, self.B @ R, self.s
        return t

    def cut(self, s0, s1):
        k = (self.s >= s0 - 1e-9) & (self.s <= s1 + 1e-9)
        t = Track.__new__(Track)
        t.C, t.T, t.N, t.B, t.s = self.C[k], self.T[k], self.N[k], self.B[k], self.s[k]
        return t


def pinch(l, opened):
    """Radial shift of a layer's straight end towards the partner it is welded to."""
    d = (WELD_PITCH - HB - PINCH_GAP) / 2
    return d * (1 if (l % 2 == 1) != opened else -1)


def weld_part(l, tau, opened, s, theta0):
    """Frames of a weld-end leg at lengths s from the slot's mouth (the straight end included). s = K + 7 is the cut."""
    leg = weld_leg(l, tau)
    dirn = -1 if l % 2 else 1
    K = leg.L
    C, T, N = leg.frames(np.minimum(s, K), theta0, dirn, -1)
    over = np.maximum(s - K, 0.0)
    C[:, 2] -= over
    # the pinch: a soft S over the last of the second bend and the first of the straight end
    a, b = K - 4.0, K + 1.6
    t = np.clip((s - a) / (b - a), 0, 1)
    d = pinch(l, opened) * float(pinch_left(tau))
    w, dw = t * t * (3 - 2 * t), 6 * t * (1 - t) / (b - a)
    C = C + N * (d * w)[:, None]
    T = T + N * (d * dw)[:, None]
    return C, T / np.linalg.norm(T, axis=1)[:, None], N


END = WELD_END - WELD_BEND_END              # the straight end


def pin_track(pair, kind="standard", tau=0.0, rings=None):
    """The whole hairpin whose leg `a` stands in slot 0: from the cut end of leg a through the crown to that of leg b.
    rings: lengths along the wire, or None for a fine even sampling. Returns (Track, marks)."""
    la, lb = 2 * pair - 1, 2 * pair
    Ka, Kb = weld_design(la)[1] + END, weld_design(lb)[1] + END
    ca, cb = crown_leg(la), crown_leg(lb)
    m = [0, Ka, Ka + 2 * EXIT, Ka + 2 * EXIT + ca.L, Ka + 2 * EXIT + ca.L + cb.L,
         Ka + 4 * EXIT + ca.L + cb.L, Ka + 4 * EXIT + ca.L + cb.L + Kb]
    s = np.arange(0, m[-1] + 0.2, 0.4) if rings is None else np.asarray(rings, float)
    s = np.clip(s, 0, m[-1])
    C, T, N = np.empty((len(s), 3)), np.empty((len(s), 3)), np.empty((len(s), 3))
    part = np.clip(np.searchsorted(m, s, side="right") - 1, 0, 5)
    tb = W.SPAN * SLOT
    for i in range(6):
        k = part == i
        if not k.any():
            continue
        q = s[k]
        if i == 0:
            c, t, n = weld_part(la, tau, kind == "open_a", m[1] - q, 0.0)
            t = -t
        elif i == 1 or i == 4:
            a, l = (0.0, la) if i == 1 else (tb, lb)
            z = -EXIT + (q - m[1]) if i == 1 else EXIT - (q - m[4])
            er = np.array([cos(a), sin(a), 0])
            c = er * slot_r(l) + np.outer(z, [0, 0, 1.0])
            t = np.tile([0, 0, 1.0 if i == 1 else -1.0], (len(q), 1))
            n = np.tile(er, (len(q), 1))
        elif i == 2:
            c, t, n = ca.frames(q - m[2], 0.0, 1, 1)
        elif i == 3:
            c, t, n = cb.frames(m[4] - q, tb, -1, 1)
            t = -t
        else:
            c, t, n = weld_part(lb, tau, kind == "open_b", q - m[5], tb)
        C[k], T[k], N[k] = c, t, n
    return Track(C, T, N, s), m


# --------------------------------------------------------------------------------------------------------- clearances
@njit(cache=True, fastmath=True)
def _gap(P, C, T, N, B, hx, hy, rc, stop):
    """Smallest signed distance from points P to a swept rounded rectangle, the point it happens at and the place along."""
    best, ib, jb = 1e9, -1, -1
    n = len(C)
    for i in range(len(P)):
        p0, p1, p2 = P[i, 0], P[i, 1], P[i, 2]
        d2, j = 1e18, 0
        for k in range(0, n, 4):
            a, b, c = p0 - C[k, 0], p1 - C[k, 1], p2 - C[k, 2]
            q = a * a + b * b + c * c
            if q < d2:
                d2, j = q, k
        if d2 > stop * stop:
            continue
        for k in range(max(0, j - 4), min(n, j + 5)):
            a, b, c = p0 - C[k, 0], p1 - C[k, 1], p2 - C[k, 2]
            q = a * a + b * b + c * c
            if q < d2:
                d2, j = q, k
        # foot on one of the two segments beside node j
        for e in (-1, 0):
            u, v = j + e, j + e + 1
            if u < 0 or v >= n:
                continue
            s0, s1, s2 = C[v, 0] - C[u, 0], C[v, 1] - C[u, 1], C[v, 2] - C[u, 2]
            L2 = s0 * s0 + s1 * s1 + s2 * s2
            if L2 < 1e-14:
                continue
            t = ((p0 - C[u, 0]) * s0 + (p1 - C[u, 1]) * s1 + (p2 - C[u, 2]) * s2) / L2
            over = 0.0
            if t < 0:
                if u == 0:
                    over = -t * np.sqrt(L2)
                t = 0.0
            elif t > 1:
                if v == n - 1:
                    over = (t - 1) * np.sqrt(L2)
                t = 1.0
            x = y = 0.0
            for m in range(3):
                d = (p0, p1, p2)[m] - (C[u, m] + t * (C[v, m] - C[u, m]))
                x += d * (B[u, m] + t * (B[v, m] - B[u, m]))
                y += d * (N[u, m] + t * (N[v, m] - N[u, m]))
            qx, qy = abs(x) - (hx - rc), abs(y) - (hy - rc)
            ax, ay = max(qx, 0.0), max(qy, 0.0)
            g = np.sqrt(ax * ax + ay * ay) + min(max(qx, qy), 0.0) - rc
            if over > 0:
                g = np.sqrt(max(g, 0.0) ** 2 + over * over)
            if g < best:
                best, ib, jb = g, i, u
    return best, ib, jb


def section(w, h, r, q=5):
    """A rounded rectangle, counter-clockwise in (x: width, y: thickness): points, normals, arc length round it."""
    a = np.linspace(0, pi / 2, q + 1)
    P, Nn = [], []
    for k, (cx, cy) in enumerate([(1, 1), (-1, 1), (-1, -1), (1, -1)]):
        b = a + k * pi / 2
        Nn.append(np.stack([np.cos(b), np.sin(b)], 1))
        P.append(np.array([cx * (w / 2 - r), cy * (h / 2 - r)]) + r * Nn[-1])
    P, Nn = np.concatenate(P), np.concatenate(Nn)
    v = np.concatenate([[0], np.cumsum(np.linalg.norm(np.roll(P, -1, 0) - P, axis=1))])
    return P, Nn, v


def skin(track, w=WI, h=HI, r=RI, flat=5):
    """Sample points on a wire's surface, for the clearance checks (extra points on the flats)."""
    P, _, _ = section(w, h, r, 4)
    Q = [P[i] + (P[(i + 1) % len(P)] - P[i]) * f for i in range(len(P)) for f in
         (np.linspace(0, 1, flat, endpoint=False) if np.linalg.norm(P[(i + 1) % len(P)] - P[i]) > 0.5 else [0.0])]
    Q = np.array(Q)
    X = track.C[:, None] + Q[None, :, :1] * track.B[:, None] + Q[None, :, 1:] * track.N[:, None]
    return X.reshape(-1, 3)


def gap(a, b, sa=(WI, HI, RI), sb=(WI, HI, RI), stop=9.0):
    """Clearance between two tracks (negative: they cut into each other) and where."""
    pa, pb = skin(a, *sa), skin(b, *sb)
    g1, i1, _ = _gap(pa, b.C, b.T, b.N, b.B, sb[0] / 2, sb[1] / 2, sb[2], stop)
    g2, i2, _ = _gap(pb, a.C, a.T, a.N, a.B, sa[0] / 2, sa[1] / 2, sa[2], stop)
    return (g1, pa[i1]) if g1 <= g2 else (g2, pb[i2])


# ------------------------------------------------------------------------------------------------------------- meshes
CHORD = 0.008                    # mm, largest chord error along a wire


def ring_places(fn, s0, s1, taus=(0.0,), must=(), reach=2.0, longest=6.0):
    """Lengths along a wire where its rings stand: dense where it bends (in any of the states `taus`)."""
    s = np.linspace(s0, s1, max(16, int((s1 - s0) / 0.05)))
    k = np.zeros(len(s))
    for t in taus:
        T = fn(s, t).T
        k = np.maximum(k, np.linalg.norm(np.gradient(T, s, axis=0), axis=1))
    k = np.convolve(np.pad(k, 6, mode="edge"), np.ones(13) / 13, mode="valid")
    step = np.minimum(np.sqrt(8 * CHORD / np.maximum(k * (1 + k * reach), 1e-9)), longest)
    n = np.concatenate([[0], np.cumsum(0.5 * (1 / step[1:] + 1 / step[:-1]) * np.diff(s))])
    out, marks = [], sorted({s0, s1, *[m for m in must if s0 < m < s1]})
    for a, b in zip(marks[:-1], marks[1:]):
        na, nb = np.interp([a, b], s, n)
        out.append(np.interp(np.linspace(na, nb, max(1, int(ceil(nb - na))) + 1), n, s)[:-1])
    return np.concatenate([*out, [s1]])


class Wire:
    """Builds one swept body with caps out of pieces of different section and face, in every key at once."""

    def __init__(self, fn, taus=(0.0,)):
        self.fn, self.taus = fn, taus
        self.VN = [[] for _ in taus]
        self.UV, self.T, self.F, self.nv = [], [], [], 0

    def _rings(self, s, tau, sec):
        P, Nn, _ = sec
        e = 0.004
        t = self.fn(s, tau)
        a, b = self.fn(s - e, tau), self.fn(s + e, tau)
        h = np.maximum(b.s - a.s, 1e-6)[:, None]
        dB, dN = (b.B - a.B) / h, (b.N - a.N) / h
        dC = (b.C - a.C) / h
        x, y = P[None, :, :1], P[None, :, 1:]
        X = t.C[:, None] + x * t.B[:, None] + y * t.N[:, None]
        n = Nn[None, :, :1] * t.B[:, None] + Nn[None, :, 1:] * t.N[:, None]
        along = dC[:, None] + x * dB[:, None] + y * dN[:, None]              # the surface's direction along the wire
        n = n - along * ((n * along).sum(2) / (along * along).sum(2))[..., None]
        return X, n / np.linalg.norm(n, axis=2)[..., None], t

    def tube(self, s, sec, face, sec1=None, s1=None):
        """Rings at s of section sec; with sec1/s1 a single band from section sec at s[0] to sec1 at s1 (a film's edge)."""
        P, _, v = sec
        k = len(P)
        if sec1 is None:
            m = len(s)
            for i, tau in enumerate(self.taus):
                X, n, _ = self._rings(s, tau, sec)
                X = np.concatenate([X, X[:, :1]], 1).reshape(-1, 3)
                n = np.concatenate([n, n[:, :1]], 1).reshape(-1, 3)
                self.VN[i].append((X, n))
            u = np.repeat(s, k + 1)
        else:
            m, s = 2, np.array([s[0], s1])
            for i, tau in enumerate(self.taus):
                X0, n0, t0 = self._rings(s[:1], tau, sec)
                X1, n1, t1 = self._rings(s[1:], tau, sec1)
                X = np.concatenate([X0, X1])
                e = X[1] - X[0]
                q = n0[0] - e * ((n0[0] * e).sum(1) / (e * e).sum(1))[:, None]
                q /= np.linalg.norm(q, axis=1)[:, None]
                X = np.concatenate([X, X[:, :1]], 1).reshape(-1, 3)
                q = np.concatenate([q, q[:1]])
                self.VN[i].append((X, np.concatenate([q, q])))
            u = np.repeat(s, k + 1)
        self.UV.append(np.stack([u, np.tile(v, m)], 1))
        i, j = np.meshgrid(np.arange(m - 1), np.arange(k), indexing="ij")
        a = (i * (k + 1) + j).ravel()
        b = a + k + 1
        t = np.concatenate([np.stack([a, a + 1, b + 1], 1), np.stack([a, b + 1, b], 1)])
        self._tri(t, face, m * (k + 1))

    def cap(self, s, sec, face, sign):
        P, _, _ = sec
        k = len(P)
        for i, tau in enumerate(self.taus):
            t = self.fn(np.array([s]), tau)
            X = t.C + P[:, :1] * t.B + P[:, 1:] * t.N
            X = np.concatenate([X, t.C])
            self.VN[i].append((X, np.repeat(sign * t.T, k + 1, 0)))
        self.UV.append(np.concatenate([P, [[0, 0]]]) + 10.0)
        j = np.arange(k)
        self._tri(np.stack([np.full(k, k), j, (j + 1) % k], 1), face, k + 1)

    def _tri(self, t, face, nv):
        self.T.append((t + self.nv, face))
        self.nv += nv

    def into(self, part):
        VN = [(np.concatenate([v for v, _ in L]), np.concatenate([n for _, n in L])) for L in self.VN]
        V, N = VN[0]
        base = part.nv
        T = np.concatenate([t for t, _ in self.T])
        F = np.concatenate([np.full(len(t), f) for t, f in self.T])
        g = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
        flip = np.einsum("ij,ij->i", g, N[T[:, 0]] + N[T[:, 1]] + N[T[:, 2]]) < 0
        T[flip] = T[flip][:, ::-1]
        part.add(V, N, T, F, np.concatenate(self.UV))
        if len(self.taus) > 1:
            assert base == 0, "one keyed body a part"
            part.keys = VN


INSUL, BARE = section(WI, HI, RI), section(WB, HB, RB)
FILM_EDGE = 0.09                 # the film ends in a short slope where the laser stopped
RHO_CU, RHO_PI = 8.93, 1.42      # g/cm3
A_CU = WB * HB - (4 - pi) * RB ** 2
A_PI = WI * HI - (4 - pi) * RI ** 2 - A_CU


def wire_faces(p):
    return dict(film=p.face(M.COPPER_WIRE, M.WIRE), bare=p.face(M.COPPER, M.BLASTED, params=(0.05, 2.0)),
                cut=p.face(M.COPPER, M.FACE_MILLED, axis=(0, 0, -1), xdir=(1, 0, 0), params=(6.0, 0.05, 2.0, 1.6)))


def stripped_wire(p, fn, L, rings, taus=(0.0,), strip0=STRIP, strip1=STRIP):
    """The usual body: bare end, film, bare end."""
    f = wire_faces(p)
    w = Wire(fn, taus)
    a, b = strip0, L - strip1
    pick = lambda lo, hi: np.unique(np.round(np.concatenate([[lo], rings[(rings > lo + 0.02) & (rings < hi - 0.02)], [hi]]), 6))
    w.cap(0.0, BARE, f["cut"], -1)
    w.tube(pick(0.0, a), BARE, f["bare"])
    w.tube([a], BARE, f["film"], INSUL, a + FILM_EDGE)
    w.tube(pick(a + FILM_EDGE, b - FILM_EDGE), INSUL, f["film"])
    w.tube([b - FILM_EDGE], INSUL, f["film"], BARE, b)
    w.tube(pick(b, L), BARE, f["bare"])
    w.cap(L, BARE, f["cut"], 1)
    w.into(p)
    return w


PIN_NAMES = ("pin_a", "pin_b", "pin_c")
KIND_ID = dict(standard="", open_a="_o1", open_b="_o2")
GROUP_W = dict(group="winding")
COPPER_NAME = dict(tr="Cu-ETP bakır, 3,60 × 2,60 mm, 0,12 mm poliimid emaye", en="Cu-ETP copper, 3.60 x 2.60 mm, 0.12 mm polyimide enamel")


def taus(n=KEYS):
    return np.linspace(0, 1, n)


def build_pins(keys=KEYS, only=None):
    table = W.table()
    done = {}
    for pair in (1, 2, 3):
        for kind in ("standard", "open_a", "open_b"):
            pid = PIN_NAMES[pair - 1] + KIND_ID[kind]
            if only and pid not in only:
                continue
            fn = lambda s, tau, pair=pair, kind=kind: pin_track(pair, kind, tau, s)[0]
            _, m = pin_track(pair, kind, 0.0, [0.0])
            L = m[-1]
            zone = (0.0, 0.35, 0.6, 0.8, 0.95) if keys > 1 else (0.0,)
            rings = np.concatenate([
                ring_places(fn, 0, m[1], zone, must=(STRIP,)), ring_places(fn, m[1], m[2], longest=60)[1:],
                ring_places(fn, m[2], m[4], must=(m[3],))[1:], ring_places(fn, m[4], m[5], longest=60)[1:],
                ring_places(fn, m[5], L, zone, must=(L - STRIP,))[1:]])
            p = M.Part(pid, tr=f"Saç tokası iletken, katman {2 * pair - 1}-{2 * pair}", en=f"Hairpin, layers {2 * pair - 1}-{2 * pair}")
            stripped_wire(p, fn, L, rings, taus(keys) if keys > 1 else (0.0,))
            mine = [q for q in table["pins"] if q["pair"] == pair and q["type"] == kind]
            info = p.save(
                instances=[M.rot_z(q["a"]["slot"] * 360 / D.SLOTS) for q in mine], **GROUP_W, material=COPPER_NAME, density=RHO_CU,
                mass_g=round((A_CU * L * RHO_CU + A_PI * (L - 2 * STRIP) * RHO_PI) / 1000, 2),
                copper_g=round(A_CU * L * RHO_CU / 1000, 2), length_mm=round(L, 2),
                process=dict(tr="Yassı emaye telden bükülür, eksenel yerleştirilir; kaynak uçları üç oluk burulur, lazerle soyulur ve kaynatılır",
                             en="Bent from flat enamelled wire, inserted axially; the weld ends are twisted three slots, laser-stripped and welded"),
                fit=dict(tr="Olukta teğetsel 0,06 mm, katmanlar arası 0,07 mm boşluk", en="0.06 mm a side in the lined slot, 0.07 mm between layers"),
                note=dict(tr="Bütün 144 toka tam kutup adımlıdır (6 oluk); her biri iki katman arasında bir voltu değil, sarımın 48 seri iletkeninden ikisini taşır.",
                          en="All 144 pins span a full pole pitch (6 slots); each is two of the 48 conductors its path has in series."),
                slots=[q["a"]["slot"] for q in mine], slots_b=[q["b"]["slot"] for q in mine], layers=[2 * pair - 1, 2 * pair],
                phase=[q["phase"] for q in mine], path=[q["path"] for q in mine], series=[q["series"] for q in mine],
                end_type=kind, keys_meaning="0 twisted and welded .. last: straight, evenly spaced in the twist angle" if keys > 1 else None)
            done[pid] = (info, len(mine), L)
            print(f"  {pid}: {len(mine)} pieces, length {L:.2f} mm, {len(rings)} rings, {info['triangles']} triangles, inverted "
                  f"{info['inverted']}, z {info['lo'][2]} .. {info['hi'][2]}", flush=True)
    return done


# -------------------------------------------------------------------------------------------------------------- welds
BEADS = 6                        # different beads; each also stands turned by half a turn: twelve faces for 156 joints


def _bead(seed):
    """A bead in its own frame: x along the joint (the two ends side by side), y across, z = -h (h: out of the cut face).
    A dome of remelted copper about as wide as the pair; at the four corners the bars' own edges stay visible, on the
    flanks the melt has run down, deepest over the seam."""
    g = np.random.default_rng(seed)
    a, b = HB + PINCH_GAP / 2 + g.uniform(0.10, 0.20), WB / 2 + g.uniform(0.14, 0.24)        # half axes of its bulge
    top, hb = g.uniform(1.35, 1.75), g.uniform(0.16, 0.30)
    na = 112
    fi = np.linspace(0, 2 * pi, na, endpoint=False)
    n = g.uniform(2.9, 3.4)
    c, q = np.cos(fi), np.sin(fi)
    ray = (abs(c / a) ** n + abs(q / b) ** n) ** (-1 / n)
    ray *= 1 + sum(g.uniform(-0.012, 0.012) * np.cos(k * fi + g.uniform(0, 6.3)) for k in (1, 2, 3, 5))
    # the bars' outline along the same direction
    ax, ay, r = HB + PINCH_GAP / 2, WB / 2, RB
    lo, hi = np.zeros(na), np.full(na, 6.0)
    for _ in range(40):
        m = 0.5 * (lo + hi)
        x, y = abs(m * c), abs(m * q)
        dx, dy = x - (ax - r), y - (ay - r)
        inside = np.where((dx > 0) & (dy > 0), np.hypot(np.maximum(dx, 0), np.maximum(dy, 0)) < r, (x < ax) & (y < ay))
        lo, hi = np.where(inside, m, lo), np.where(inside, hi, m)
    wire = lo - 0.025
    ray = np.where(ray > wire + 0.025, ray, ray)
    foot = np.minimum(ray, wire)
    over = np.clip((ray - wire) / 0.08, 0, 1)
    sag = g.uniform(-0.18, 0.18)
    seam = np.exp(-(ray * c / g.uniform(0.85, 1.15)) ** 2)                          # the flanks near the joint of the two bars
    deep = over * (0.34 + g.uniform(0.55, 0.85) * seam * (abs(q) > 0.5) + sag * np.cos(fi) + 0.10 * np.sin(2 * fi + g.uniform(0, 6)))
    deep = np.maximum(deep, 0.0) + 0.01
    k1, k2 = 9, 46
    u = np.linspace(0, pi / 2, k1)
    v = np.linspace(0, pi / 2, k2)[1:]
    cx, cy = g.uniform(-0.45, 0.45), g.uniform(-0.18, 0.18)
    R, H = [], []
    for t in u:                                                                    # under the overhang
        R.append(foot + (ray - foot) * sin(t))
        H.append(hb - (hb + deep) * cos(t))
    w0, ph = g.uniform(0.21, 0.27), g.uniform(0, 6.3)
    for t in v:                                                                    # the dome
        R.append(ray * cos(t))
        H.append(np.full(na, hb + (top - hb) * sin(t) ** g.uniform(0.96, 0.98)))
    R, H = np.array(R), np.array(H)
    X, Y = R * c, R * q
    sh = np.clip(1 - R / ray, 0, 1) ** 1.3
    X, Y = X + cx * sh, Y + cy * sh                                                 # its top is never quite in the middle
    H = H * (1 + g.uniform(-0.035, 0.035) * X + g.uniform(-0.05, 0.05) * Y * (H > 0))
    # ripples left by the melt's edge as it froze towards the middle: strongest at the rim, a few microns high
    rho = np.hypot((X - cx) / a, (Y - cy) / b)
    amp = 0.0065 * np.clip((rho - 0.35) / 0.5, 0, 1) * np.clip((H - 0.15) / 0.35, 0, 1)
    H = H + amp * np.sin(2 * pi * rho * a / w0 + ph + 0.8 * np.sin(2 * fi)[None])
    P = np.stack([X, Y, -H], 2)
    m = len(P) - 1                                                                 # the last ring is the top point
    V = np.concatenate([P[:m].reshape(-1, 3), P[m].mean(0)[None], [[0, 0, 0.55]]])
    i, j = np.meshgrid(np.arange(m - 1), np.arange(na), indexing="ij")
    A, B2 = (i * na + j).ravel(), (i * na + (j + 1) % na).ravel()
    T = np.concatenate([np.stack([A, B2, B2 + na], 1), np.stack([A, B2 + na, A + na], 1)])
    j = np.arange(na)
    tip, base = m * na, m * na + 1
    T = np.concatenate([T, np.stack([(m - 1) * na + j, (m - 1) * na + (j + 1) % na, np.full(na, tip)], 1)])
    under = np.stack([(j + 1) % na, j, np.full(na, base)], 1)
    vol = np.einsum("ij,ij->i", V[T[:, 0]], np.cross(V[T[:, 1]], V[T[:, 2]])).sum()
    if vol < 0:
        T, under = T[:, ::-1], under[:, ::-1]
    N = np.zeros_like(V)
    f = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
    for k in range(3):
        np.add.at(N, T[:, k], f)
    N[base] = [0, 0, 1]
    N /= np.maximum(np.linalg.norm(N, axis=1), 1e-12)[:, None]
    uv = np.stack([np.concatenate([(rho[:m] * a).ravel(), [0, 0]]), np.concatenate([np.tile(fi * 2.2, m), [0, 0]])], 1)
    return V, N, T, under, uv


def weld_matrix(row, layers, flip=False):
    """Takes a bead's own frame to the joint of two neighbouring layers at a weld row."""
    r = (weld_r(layers[0]) + weld_r(layers[1])) / 2
    t = radians(row * 360 / D.SLOTS)
    c, s = cos(t), sin(t)
    e = -1.0 if flip else 1.0
    return [e * c, -e * s, 0, r * c, e * s, e * c, 0, r * s, 0, 0, 1, -WELD_END]


def build_welds():
    joints = W.table()["welds"]
    g = np.random.default_rng(48)
    order = np.arange(len(joints)) % (2 * BEADS)
    # neighbours never show the same bead: shuffled inside every group of twelve
    for i in range(0, len(order), 2 * BEADS):
        g.shuffle(order[i:i + 2 * BEADS])
    for b in range(BEADS):
        mine = [(j, order[i] >= BEADS) for i, j in enumerate(joints) if order[i] % BEADS == b]
        p = M.Part(f"weld_{b + 1}", tr="Lazer kaynağı", en="Laser weld")
        f = p.face(M.COPPER, M.WELD)
        V, N, T, under, uv = _bead(100 + b)
        p.add(V, N, T, f, uv)
        p.add(V[under].reshape(-1, 3), np.repeat([[0, 0, 1.0]], 3 * len(under), 0), np.arange(3 * len(under)).reshape(-1, 3), f)
        info = p.save(
            instances=[weld_matrix(j["row"], j["layers"], fl) for j, fl in mine], group="welds",
            material=dict(tr="Cu-ETP bakır, erimiş ve donmuş", en="Cu-ETP copper, remelted"), density=RHO_CU,
            mass_g=round(p.volume() * RHO_CU / 1000, 3),
            process=dict(tr="Lazerle, eksenel yönden, ek metal olmadan; ölçüler tipik (varsayım)",
                         en="Laser, from the axial direction, no filler; dimensions typical (assumption)"),
            fit=dict(tr="İki soyulmuş tel ucu fikstürde yan yana sıkılır ve tepeden kaynatılır",
                     en="Two stripped wire ends are clamped side by side and fused from the top"),
            note=dict(tr="Motorda 156 kaynak var; akım her fazda 2 × 48 iletkeni bunlarla dolaşır. Seri motorda üstleri epoksiyle kaplanır, burada bakır görünsün diye çıplak.",
                      en="156 joints; through them the current runs 2 x 48 conductors in each phase. In a series motor they wear an epoxy coat; here they are bare so that the copper can be seen."),
            rows=[j["row"] for j, _ in mine], layers=[j["layers"] for j, _ in mine], kind=[j["kind"] for j, _ in mine],
            phase=[j["phase"] for j, _ in mine], path=[j["path"] for j, _ in mine])
        print(f"  weld_{b + 1}: {len(mine)} joints, {info['triangles']} triangles, inverted {info['inverted']}, height "
              f"{-info['lo'][2]:.2f}, {info['volume_mm3']:.1f} mm3", flush=True)


# -------------------------------------------------------------------------------------------------------------- liners
LINER_GAP = 0.03                 # to the steel; as much stays to the wire
CUFF = 0.42                      # how far the cuff opens at its edge
CUFF_L = 2.9                     # over this length


def liner_path():
    """The paper's middle line in slot 0's frame (x: radius, y: tangential), from its inner free edge at the opening
    round the slot to the outer one: closed at the bore side by an overlap that lies in the tooth tips' slope."""
    h = D.LINER_T / 2
    xw = D.SLOT_W / 2 - LINER_GAP - h                       # the walls
    rb = D.SLOT_BOTTOM_R - LINER_GAP - h                    # the slot's bottom
    ra, ro = D.SLOT_TOP_R + h, D.SLOT_TOP_R - 0.02 - h       # the inner and the outer flap at the opening
    pts = []

    def arc(cr, ct, r, a0, a1):
        n = max(5, int(ceil(abs(radians(a1 - a0)) / (2 * acos(1 - 0.0015 / (r + h))))))
        for a in np.radians(np.linspace(a0, a1, n + 1)):
            pts.append((cr + r * cos(a), ct + r * sin(a)))
    k = D.SLOT_CORNER_R - LINER_GAP - h + 0.02
    pts.append((ra, 1.45))                                  # free edge of the inner flap
    pts.append((ra, 0.3))
    arc(ra + 0.39, -xw + 0.39, 0.39, 180, 270)
    pts.append((84.0, -xw))
    arc(rb - k, -xw + k, k, -90, 0)
    arc(rb - k, xw - k, k, 0, 90)
    pts.append((84.0, xw))
    arc(ro + 0.51, xw - 0.51, 0.51, 90, 180)
    pts.append((ro, 0.0))
    pts.append((ro, -1.25))                                 # free edge of the outer flap, under the inner one
    return np.array(pts)


def build_liner():
    P = liner_path()
    d = np.diff(P, axis=0)
    e = d / np.linalg.norm(d, axis=1)[:, None]
    t = np.concatenate([e[:1], e[:-1] + e[1:], e[-1:]])
    t /= np.linalg.norm(t, axis=1)[:, None]
    n = np.stack([t[:, 1], -t[:, 0]], 1)
    if (n * (P - [84.0, 0])).sum() < 0:
        n = -n                                              # towards the steel
    mit = 1 / np.concatenate([[1], np.clip((e[:-1] * e[1:]).sum(1), -1, 1) * 0.5 + 0.5, [1]]) ** 0.5
    h = D.LINER_T / 2
    out, inn = P + n * (h * mit)[:, None], P - n * (h * mit)[:, None]
    ze = HALF + D.LINER_OVERHANG
    zz = np.concatenate([ze - CUFF_L * (1 - np.linspace(0, 1, 9)), [40.0, 0.0]])
    zz = np.unique(np.concatenate([zz, -zz]))
    s = np.concatenate([[0], np.cumsum(np.linalg.norm(d, axis=1))])
    p = M.Part("liner", tr="Oluk yalıtımı", en="Slot liner")
    f = p.face(M.ARAMID, M.PAPER, axis=(1, 0, 0), xdir=(0, 0, 1), params=(D.LINER_T,))
    cutf = p.face(M.ARAMID, M.PAPER, axis=(0, 0, 1), xdir=(1, 0, 0), params=(D.LINER_T,))
    keys = []
    for openness in (1.0, 0.0):
        u = np.clip((abs(zz) - (ze - CUFF_L)) / CUFF_L, 0, 1)
        fl = CUFF * openness * u ** 2
        sl = CUFF * openness * 2 * u / CUFF_L * np.sign(zz)
        Vs, Ns, Us, Ts, Fs, nv = [], [], [], [], [], 0
        for side, Q in ((1, out), (-1, inn)):
            X = Q[None] + n[None] * fl[:, None, None]
            V = np.concatenate([X, np.broadcast_to(zz[:, None, None], (len(zz), len(Q), 1))], 2)
            N = np.concatenate([np.broadcast_to(n[None], X.shape), np.broadcast_to(-sl[:, None, None], (len(zz), len(Q), 1))], 2) * side
            N = N / np.linalg.norm(N, axis=2)[..., None]
            m = len(Q)
            i, j = np.meshgrid(np.arange(len(zz) - 1), np.arange(m - 1), indexing="ij")
            a = (i * m + j).ravel()
            Vs.append(V.reshape(-1, 3)); Ns.append(N.reshape(-1, 3))
            Us.append(np.stack([np.repeat(zz, m), np.tile(s, len(zz))], 1))
            Ts.append(np.concatenate([np.stack([a, a + 1, a + m + 1], 1), np.stack([a, a + m + 1, a + m], 1)]) + nv)
            Fs.append(np.full(len(Ts[-1]), f))
            nv += len(Vs[-1])
        m, a0, b0 = len(P), 0, len(zz) * len(P)
        VV = np.concatenate(Vs)
        for ring, sg in ((0, -1.0), (len(zz) - 1, 1.0)):                          # the two cut ends
            ia, ib = a0 + ring * m + np.arange(m), b0 + ring * m + np.arange(m)
            Vs.append(np.concatenate([VV[ia], VV[ib]]))
            Ns.append(np.tile([0, 0, sg], (2 * m, 1)))
            Us.append(np.concatenate([np.stack([s, 0 * s], 1), np.stack([s, 0 * s + D.LINER_T], 1)]))
            j = np.arange(m - 1)
            Ts.append(np.concatenate([np.stack([j, j + 1, j + m + 1], 1), np.stack([j, j + m + 1, j + m], 1)]) + nv)
            Fs.append(np.full(len(Ts[-1]), cutf))
            nv += 2 * m
        for col, sg in ((0, -1), (m - 1, 1)):                                     # the two long edges
            ia, ib = a0 + np.arange(len(zz)) * m + col, b0 + np.arange(len(zz)) * m + col
            Vs.append(np.concatenate([VV[ia], VV[ib]]))
            tt = np.array([*(t[col] * sg), 0.0])
            Ns.append(np.tile(tt, (2 * len(zz), 1)))
            Us.append(np.concatenate([np.stack([zz, 0 * zz], 1), np.stack([zz, 0 * zz + D.LINER_T], 1)]))
            j, q = np.arange(len(zz) - 1), len(zz)
            Ts.append(np.concatenate([np.stack([j, j + 1, j + q + 1], 1), np.stack([j, j + q + 1, j + q], 1)]) + nv)
            Fs.append(np.full(len(Ts[-1]), cutf))
            nv += 2 * q
        V, N, T = np.concatenate(Vs), np.concatenate(Ns), np.concatenate(Ts)
        if not keys:
            g = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
            flip = np.einsum("ij,ij->i", g, N[T[:, 0]] + N[T[:, 1]] + N[T[:, 2]]) < 0
            T[flip] = T[flip][:, ::-1]
            p.add(V, N, T, np.concatenate(Fs), np.concatenate(Us))
        keys.append((V, N))
    p.keys = keys
    info = p.save(
        instances=[M.rot_z(k * 360 / D.SLOTS) for k in range(D.SLOTS)], group="winding",
        material=dict(tr="Aramid kâğıt lamine, 0,22 mm", en="Aramid paper laminate, 0.22 mm"), density=1.15,
        mass_g=round(p.volume() * 1.15 / 1000, 2),
        process=dict(tr="Şeritten katlanır, oluğa eksenel itilir, uçları hafifçe açılır", en="Folded from strip, pushed in axially, its ends opened slightly"),
        fit=dict(tr="Çekirdekten iki uçta 4 mm taşar; çelikle ve telle arasında 0,03 mm", en="Stands 4 mm out of the core at both ends; 0.03 mm to steel and to wire"),
        note=dict(tr="Bakırla sac arasındaki tek duvar: 800 V'un tamamını bu 0,22 mm kâğıt ve telin emayesi tutar. Kenarları oluk ağzında üst üste biner.",
                  en="The only wall between copper and steel: these 0.22 mm and the wire's enamel hold the full 800 V. Its edges overlap at the slot opening."),
        slots=list(range(D.SLOTS)), keys_meaning="0 cuffs opened (in service), 1 cuffs closed, to slide out along the slot")
    print(f"  liner: 48 pieces, {info['triangles']} triangles, inverted {info['inverted']}, z {info['lo'][2]} .. {info['hi'][2]}")


GROUPS = dict(pins=build_pins, welds=build_welds, liner=build_liner)

if __name__ == "__main__":
    names = sys.argv[1:] or list(GROUPS)
    for n in names:
        print(n, flush=True)
        GROUPS[n]()
