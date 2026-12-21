"""Scene "motor": the hairpin winding in three dimensions, from the table in winding.py.

How a wire is made here. Every layer of the end windings lies on a *shell*, a surface of revolution r(zeta) (zeta: the
distance from the core's middle, the same formula at both ends). A leg's centre line is integrated along its true length
s from two angles: phi, the wire's angle from the axial direction inside the shell (bends over the wire's wide side, the
tool's radius), and psi, its climb out of the shell (the crown's step from one layer to the next, a bend over the flat
side). The flat of the wire always lies on its shell. So nothing is a chord, every bend has the radius of a tool, and
the wire's length is known: that is what lets the weld ends be untwisted without stretching the copper (vertex keys).

    python tools/motor/winding_geom.py [names...]     builds everything and proves the clearances (about 3 minutes), or only
                                                      the named groups: pins welds liner jumpers leads star sensor prove
                                                      (label: only the numbers in the metadata, which every run writes last)
"""
import json
import sys
from functools import lru_cache
from math import acos, atan2, ceil, cos, degrees, hypot, pi, radians, sin, sqrt, tan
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
EXIT = 73.0                      # a leg's own length s begins here, still straight in the liner
LEAD_IN = 1.5                    # and this much further, just outside the paper (74.0), its bend over the wide side begins
R_EDGE = 5.76                    # bend over the wide side, centre line: inside radius 3.84, one wire width
RAMP = 0.14                      # share of a bend's length in which its curvature builds up, and again at its end

# weld end (-z)
WELD_PITCH = 3.75                # radial pitch of the layers where they are welded: the legs are spread before twisting, so
                                 # that the three rings of joints stand 7.5 apart (1.44 times a pair's thickness; 1.45 .. 1.7 on real ones)
WELD_R0 = 75.50                  # "layer 0", the jumpers; layer l stands at WELD_R0 + l * WELD_PITCH
WELD_BEND_END = 96.6             # zeta where the second bend ends and the straight, axial end begins
WELD_END = 103.4                 # zeta of the cut ends, all flush
STRIP = 8.4                      # length stripped of its film by laser: the straight end and the last of the bend
PINCH_GAP = 0.02                 # what stays between two partner ends when the welding fixture has pressed them together

# crown (+z)
CROWN_PITCH = 3.30               # radial pitch of the layers in the crown
CROWN_APEX = 94.4                # zeta of the centre line at the top of every head
CROWN_STEEP = radians(48.0)      # phi of the leg's last stretch before the head (the legs run at about 65)
STEEP_LEN = 2.6                  # its length
R_HEAD = 6.2                     # the head's bend over the wide side
R_STEP = 4.7                     # the step's two bends over the flat side
R_REV = 9.0                      # the bend from the leg into the steep stretch

KEYS = 33                        # twisted .. straight


def slot_r(l):
    return D.layer_radius(l)


# ---------------------------------------------------------------------------------------------------- shells and tracks
SH0, SHD, SHN = 70.0, 0.005, 6001                        # a shell's table: zeta 70 .. 100


@njit(cache=True)
def _look(z, tab, slope):
    q = (z - SH0) / SHD
    if q <= 0:
        return tab[0], 0.0
    if q >= SHN - 1:
        return tab[-1], 0.0
    i = int(q)
    f = q - i
    return tab[i] + f * (tab[i + 1] - tab[i]), slope[i] + f * (slope[i + 1] - slope[i])


@njit(cache=True)
def _run(ds, phi, psi, z0, tab, slope, zout, rout, tout, bout, oout):
    """Integrates one leg. phi, psi are given at the 2n+1 half steps of n steps of length ds."""
    n = (len(phi) - 1) // 2
    z, th, off = z0, 0.0, 0.0                    # off: height over the layer's own shell, along its normal
    for i in range(n + 1):
        f, g = _look(z, tab, slope)
        be = np.arctan(g)
        zout[i], rout[i], tout[i], bout[i], oout[i] = z, f, th, be, off
        if i == n:
            break
        a, b = phi[2 * i], psi[2 * i]
        zm = z + 0.5 * ds * np.cos(b) * np.cos(a) * np.cos(be)
        om = off + 0.5 * ds * np.sin(b)
        f, g = _look(zm, tab, slope)
        be = np.arctan(g)
        r = f + om * np.cos(be)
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

    def __init__(self, s, phi, psi, shell):
        n = (len(s) - 1) // 2
        ds = (s[-1] - s[0]) / n
        z, r, t, b, o = (np.empty(n + 1) for _ in range(5))
        _run(ds, phi, psi, EXIT, *shell, z, r, t, b, o)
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


FAN_Z = (73.8, 92.4)             # the spreading bends: the first about a centre outside at this zeta, the second inside at that
FAN_R = (4.8, 4.4)               # centre-line radii of the outermost layer in the first and of the innermost in the second
FAN_FIRST = (75.2, 16.0)         # layer 1 has no neighbour inside and is spread sooner: that leaves the room for the jumpers


def _smooth(r, width=1.2):
    k = int(width / SHD) | 1
    w = np.hanning(k + 2)[1:-1]
    return np.convolve(np.pad(r, k // 2, mode="edge"), w / w.sum(), mode="valid")


@lru_cache(maxsize=None)
def _shell_table(l, crown):
    """r(zeta) of a layer's shell in an end winding. Weld end: as a stack of flat bars bends, about common centres, so that
    neighbouring layers part evenly and never press on one another."""
    z = SH0 + SHD * np.arange(SHN)
    r0 = slot_r(l)
    if crown:
        t = np.clip((z - 74.2 - 0.2 * (6 - l)) / 12.0, 0, 1)
        return r0 + (crown_r(l) - r0) * t ** 3 * (10 + t * (-15 + 6 * t))
    r1 = weld_r(l)
    if l == 1:
        t = np.clip((z - FAN_FIRST[0]) / FAN_FIRST[1], 0, 1)
        return r0 + (r1 - r0) * t ** 3 * (10 + t * (-15 + 6 * t))
    ca, cb = slot_r(6) + FAN_R[0], weld_r(1) - FAN_R[1]                      # radii of the two centres
    V, H = FAN_Z[1] - FAN_Z[0], ca - cb
    ra, rb = ca - r0, r1 - cb
    # the straight cone between touches both circles: H cos b + V sin b = ra + rb
    A = hypot(H, V)
    be = atan2(V, H) - acos(min(1.0, (ra + rb) / A))
    assert (ra + rb) <= A, "the spread is too steep"
    za, zb = FAN_Z[0] + ra * sin(be), FAN_Z[1] - rb * sin(be)
    r = np.where(z < FAN_Z[0], r0, np.where(z < za, ca - np.sqrt(np.maximum(ra ** 2 - (z - FAN_Z[0]) ** 2, 0)),
        np.where(z < zb, ca - ra * cos(be) + (z - za) * tan(be), np.where(z < FAN_Z[1], cb + np.sqrt(np.maximum(rb ** 2 - (FAN_Z[1] - z) ** 2, 0)), r1))))
    return _smooth(r)


def shell(l, crown=False, left=1.0):
    """(r, slope) tables; left: how much of the spread is still there."""
    r = _shell_table(l, crown)
    r = slot_r(l) + left * (r - slot_r(l))
    return r, np.gradient(r, SHD)


def _weld_leg(l, phi0, K, sh):
    s = _grid(K)
    Lb = bend_len(phi0, R_EDGE)
    phi = phi0 * np.minimum(bend((s - LEAD_IN) / Lb), bend((K - s) / Lb)) if Lb > 1e-9 else 0 * s
    return Leg(s, phi, 0 * s, sh)


@lru_cache(maxsize=None)
def weld_design(l):
    """(phi0, K): the leg's angle and its length from the slot's mouth to the straight end, for the finished twist."""
    sh = shell(l)

    def f(p, k):
        return _weld_leg(l, p, k, sh).end
    p, k = _solve2(f, (1.10, 42.0), np.array([WELD_BEND_END, W.TWIST * SLOT]))
    return float(p), float(k)


@lru_cache(maxsize=None)
def weld_leg(l, tau):
    """The leg at untwist tau: 0 twisted and welded, 1 straight. The length K is the same in all of them. The steps of tau
    are even in the bend's angle, not in the twist: a leg that lies flat turns fastest when the twist begins to open.
    Every layer has the same twist at the same tau, as the rings of the twisting tool give it."""
    p0, K = weld_design(l)
    sp = shell(l, left=float(spread_left(tau)))
    want = twist_at(tau)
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


@lru_cache(maxsize=None)
def twist_at(tau):
    """The twist angle that is left at tau, from the bend angle of a middle layer going evenly to zero."""
    if tau <= 0:
        return W.TWIST * SLOT
    p0, K = weld_design(4)
    return float(_weld_leg(4, p0 * (1 - tau), K, shell(4, left=float(spread_left(tau)))).end[1]) if tau < 1 else 0.0


def spread_left(tau):
    """The spread between the layers closes while the legs come upright."""
    t = np.clip((tau - 0.25) / 0.75, 0, 1)
    return 1 - t * t * (3 - 2 * t)


def pinch_left(tau):
    """The fixture's pinch springs back as soon as the weld is cut."""
    t = np.clip(tau / 0.25, 0, 1)
    return 1 - t * t * (3 - 2 * t)


# ----------------------------------------------------------------------------------------------------------- the crown
def crown_r(l):
    return slot_r(1) + (l - 1) * CROWN_PITCH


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


def _crown_leg(l, phi1, ell, step, rise, sh):
    """From the slot's mouth to the top of the head. rise +1: an odd layer climbing outwards, -1: an even one inwards."""
    L1, L2, L3 = bend_len(phi1, R_EDGE), bend_len(phi1 - CROWN_STEEP, R_REV), bend_len(pi / 2 - CROWN_STEEP, R_HEAD) * HEAD_HALF
    b1 = LEAD_IN + L1 + ell
    b2, b3, b4 = b1 + L2, b1 + L2 + STEEP_LEN, b1 + L2 + STEEP_LEN + L3
    s = _grid(b4)
    phi = phi1 * bend((s - LEAD_IN) / L1) - (phi1 - CROWN_STEEP) * bend((s - b1) / L2) + (pi / 2 - CROWN_STEEP) * _head((s - b3) / L3)
    Ls, pm = step
    psi = rise * pm * bend((s - (b4 - Ls)) / Ls)
    return Leg(s, phi, psi, sh)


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
    step, rise, sh = _step_half(), (1 if l % 2 else -1), shell(l, crown=True)

    def f(p, e):
        return _crown_leg(l, p, e, step, rise, sh).end
    p, e = _solve2(f, (1.13, 14.0), np.array([CROWN_APEX, W.TWIST * SLOT]))
    leg = _crown_leg(l, float(p), float(e), step, rise, sh)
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
    # the pinch: a soft S round the film's end; most of it where the film is already gone, or the two films would touch
    a, b = K - 4.4, K + 1.4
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

    def tube(self, s, sec, face, sec1=None, s1=None, u=None):
        """Rings at s of section sec; with sec1/s1 a single band from section sec at s[0] to sec1 at s1 (a film's edge).
        u: the first texture coordinate, millimetres along the wire unless given (stripped ends: distance from the weld)."""
        P, _, v = sec
        k = len(P)
        if sec1 is None:
            m = len(s)
            for i, tau in enumerate(self.taus):
                X, n, _ = self._rings(s, tau, sec)
                X = np.concatenate([X, X[:, :1]], 1).reshape(-1, 3)
                n = np.concatenate([n, n[:, :1]], 1).reshape(-1, 3)
                self.VN[i].append((X, n))
            u = np.repeat(s if u is None else np.asarray(u, float), k + 1)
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
RHO_CU, RHO_PI = 8.94, 1.42      # g/cm3
A_CU = WB * HB - (4 - pi) * RB ** 2
A_PI = WI * HI - (4 - pi) * RI ** 2 - A_CU


# A stripped end: laser-roughened copper (dimple mm, depth um); the third number says that uv.x is the distance from the
# weld in mm, for the heat tint that fades from the bead (violet, blue, green, gold, then plain copper within some 3 mm).
BARE_FACE = (0.05, 2.0, 1.0)


def wire_faces(p):
    return dict(film=p.face(M.COPPER_WIRE, M.WIRE), bare=p.face(M.COPPER, M.BLASTED, params=BARE_FACE),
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
    q = pick(b, L)
    w.tube(q, BARE, f["bare"], u=L - q)
    w.cap(L, BARE, f["cut"], 1)
    w.into(p)
    return w


PIN_NAMES = ("pin_a", "pin_b", "pin_c")
KIND_ID = dict(standard="", open_a="_o1", open_b="_o2")
GROUP_W = dict(group="winding")
COPPER_NAME = dict(tr="Oksijensiz bakır Cu-OF, 3,60 × 2,60 mm, 0,12 mm poliimid emaye", en="Oxygen-free copper Cu-OF, 3.60 × 2.60 mm, 0.12 mm polyimide enamel")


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
                note=dict(tr="Bütün 144 toka tam kutup adımlıdır (6 oluk); her biri, yolunun 48 seri iletkeninden ikisidir. Kaynak uçları açılınca üç taç ayrı ayrı dışarı kayar.",
                          en="All 144 pins span a full pole pitch (6 slots); each is two of the 48 conductors its path has in series. Once the weld ends are untwisted, the three crowns slide out one by one."),
                slots=[q["a"]["slot"] for q in mine], slots_b=[q["b"]["slot"] for q in mine], layers=[2 * pair - 1, 2 * pair],
                phase=[q["phase"] for q in mine], path=[q["path"] for q in mine], series=[q["series"] for q in mine],
                end_type=kind, keys_meaning="0 twisted and welded .. last: straight; even steps of the bend angle, the same twist in all layers" if keys > 1 else None)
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
    a, b = HB + PINCH_GAP / 2 + g.uniform(0.02, 0.12), WB / 2 + g.uniform(0.28, 0.42)        # half axes of its bulge: 5.3 x 4.3
    top, hb = g.uniform(1.80, 2.06), g.uniform(0.22, 0.38)
    na = 112
    fi = np.linspace(0, 2 * pi, na, endpoint=False)
    n = g.uniform(2.35, 2.65)                                                       # nearly an oval seen from above
    c, q = np.cos(fi), np.sin(fi)
    ray = (abs(c / a) ** n + abs(q / b) ** n) ** (-1 / n)
    oval = (abs(c / a) ** 2 + abs(q / b) ** 2) ** -0.5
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
        R.append((ray + (oval - ray) * sin(t) ** 1.5) * cos(t))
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
            material=dict(tr="Oksijensiz bakır Cu-OF, erimiş ve donmuş", en="Oxygen-free copper Cu-OF, remelted"), density=RHO_CU,
            mass_g=round(p.volume() * RHO_CU / 1000, 3),
            process=dict(tr="Lazerle, eksenel yönden, ek metal olmadan; ölçüler tipik (varsayım)",
                         en="Laser, from the axial direction, no filler; dimensions typical (assumption)"),
            fit=dict(tr="İki soyulmuş tel ucu fikstürde yan yana sıkılır ve tepeden kaynatılır",
                     en="Two stripped wire ends are clamped side by side and fused from the top"),
            note=dict(tr="Motorda 156 kaynak var; akım her fazda 2 × 48 iletkeni bunlarla dolaşır. Birçok üretici üstlerini epoksiyle kaplar, bazısı böyle bırakır; burada bakır görünsün diye çıplak.",
                      en="156 joints; through them the current runs 2 x 48 conductors in each phase. Many makers coat them with epoxy, some leave them like this; here they are bare so that the copper can be seen."),
            rows=[j["row"] for j, _ in mine], layers=[j["layers"] for j, _ in mine], kind=[j["kind"] for j, _ in mine],
            phase=[j["phase"] for j, _ in mine], path=[j["path"] for j, _ in mine])
        print(f"  weld_{b + 1}: {len(mine)} joints, {info['triangles']} triangles, inverted {info['inverted']}, height "
              f"{-info['lo'][2]:.2f}, {info['volume_mm3']:.1f} mm3", flush=True)


# ------------------------------------------------------------------------------------------------------------- jumpers
JUMP_GAP = 0.35                  # between the two nested jumpers
JUMP_END = 6.6                   # the short one's straight end
R_JUMP = 5.2                     # their bends' centre-line radius


def _jumper_line(span):
    """Unrolled centre line of a jumper on the cylinder of layer 0: (s, x along the bore, zeta, heading), on a fine grid.
    heading: 0 outwards (away from the core), pi / 2 along +theta."""
    Lb = bend_len(pi / 2, R_JUMP)
    t = np.linspace(0, 1, 4001)
    reach = np.trapezoid(np.cos(pi / 2 * bend(t)), t) * Lb                    # what a square bend takes along either leg
    over = np.trapezoid(np.sin(pi / 2 * bend(t)), t) * Lb
    L0 = JUMP_END + (WI + JUMP_GAP if span == 7 else 0.0)                       # the long one runs outside the short one
    mid = span * SLOT * WELD_R0 - 2 * over
    L = 2 * L0 + 2 * Lb + mid
    s = np.linspace(0, L, int(L / GRID) | 1)
    head = pi - pi / 2 * bend((s - L0) / Lb) - pi / 2 * bend((s - L0 - Lb - mid) / Lb)
    x = np.concatenate([[0], np.cumsum(0.5 * (np.sin(head[1:]) + np.sin(head[:-1])) * np.diff(s))])
    z = WELD_END + np.concatenate([[0], np.cumsum(0.5 * (np.cos(head[1:]) + np.cos(head[:-1])) * np.diff(s))])
    return s, x, z, head


@lru_cache(maxsize=None)
def _jumper_cache(span):
    return _jumper_line(span)


def jumper_track(span, s):
    """Frames of a jumper whose first end stands at row 0, its second at row `span`."""
    S0, X, Z, Hd = _jumper_cache(span)
    x, z, h = (np.interp(s, S0, a) for a in (X, Z, Hd))
    L = S0[-1]
    e = np.minimum(s, L - s)                                                  # length from the nearer end
    a, b = STRIP + 2.6, STRIP - 3.2
    t = np.clip((a - e) / (a - b), 0, 1)
    d = pinch(0, True)
    w, dw = t * t * (3 - 2 * t), 6 * t * (1 - t) / (a - b) * np.where(s < L / 2, -1, 1)
    r = WELD_R0 + d * w
    th = x / WELD_R0
    er = np.stack([np.cos(th), np.sin(th), 0 * th], 1)
    et = np.stack([-np.sin(th), np.cos(th), 0 * th], 1)
    C = er * r[:, None]
    C[:, 2] = -z
    T = et * np.sin(h)[:, None]
    T[:, 2] = -np.cos(h)
    T = T + er * (d * dw)[:, None]
    return Track(C, T / np.linalg.norm(T, axis=1)[:, None], er, np.asarray(s, float))


def build_jumpers():
    for span in (5, 7):
        mine = [j for j in W.jumpers() if abs(j["span"]) == span]
        fn = lambda s, tau, span=span: jumper_track(span, s)
        L = _jumper_cache(span)[0][-1]
        p = M.Part(f"jumper_{span}", tr=f"Dönüş köprüsü, {span} oluk", en=f"Reversal jumper, {span} slots")
        rings = ring_places(fn, 0, L, must=(STRIP, L - STRIP))
        stripped_wire(p, fn, L, rings)
        first = [j["rows"][0] if j["span"] > 0 else j["rows"][1] for j in mine]
        info = p.save(
            instances=[M.rot_z(r * 360 / D.SLOTS) for r in first], **GROUP_W, material=COPPER_NAME, density=RHO_CU,
            mass_g=round((A_CU * L * RHO_CU + A_PI * (L - 2 * STRIP) * RHO_PI) / 1000, 2), copper_g=round(A_CU * L * RHO_CU / 1000, 2),
            length_mm=round(L, 2),
            process=dict(tr="Aynı yassı telden bükülür, iki ucu 1. katmanın uçlarına lazerle kaynatılır", en="Bent from the same flat wire, both ends laser-welded to ends of layer 1"),
            fit=dict(tr="Deliğin 74,0 mm yarıçapının dışında kalır", en="Stays outside the bore radius of 74.0 mm"),
            note=dict(tr="Akım dıştan içe altı katmanı dolaşıp buraya gelir; köprü onu faz kuşağının öbür oluğuna geçirir ve geri yollar. İki yol böylece tam eşit olur.",
                      en="The current has spiralled in through six layers when it gets here; the jumper moves it to the other slot of the phase belt and sends it back. That makes the two paths exactly equal."),
            phase=[j["phase"] for j in mine], path=[j["path"] for j in mine], rows=[list(j["rows"]) for j in mine])
        print(f"  jumper_{span}: {len(mine)} pieces, length {L:.1f}, {info['triangles']} triangles, inverted {info['inverted']}, "
              f"z {info['lo'][2]} .. {info['hi'][2]}", flush=True)


# -------------------------------------------------------------------------------------------------------------- liners
LINER_GAP = 0.03                 # to the steel; as much stays to the wire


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
    zz = np.array([-ze, -HALF, 0.0, HALF, ze])
    s = np.concatenate([[0], np.cumsum(np.linalg.norm(d, axis=1))])
    p = M.Part("liner", tr="Oluk yalıtımı", en="Slot liner")
    f = p.face(M.ARAMID, M.PAPER, axis=(1, 0, 0), xdir=(0, 0, 1), params=(D.LINER_T,))
    cutf = p.face(M.ARAMID, M.PAPER, axis=(0, 0, 1), xdir=(1, 0, 0), params=(D.LINER_T,))
    Vs, Ns, Us, Ts, Fs, nv = [], [], [], [], [], 0
    for side, Q in ((1, out), (-1, inn)):
        X = np.broadcast_to(Q[None], (len(zz), *Q.shape))
        V = np.concatenate([X, np.broadcast_to(zz[:, None, None], (len(zz), len(Q), 1))], 2)
        N = np.concatenate([np.broadcast_to(n[None], X.shape), np.zeros((len(zz), len(Q), 1))], 2) * side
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
    g = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
    flip = np.einsum("ij,ij->i", g, N[T[:, 0]] + N[T[:, 1]] + N[T[:, 2]]) < 0
    T[flip] = T[flip][:, ::-1]
    p.add(V, N, T, np.concatenate(Fs), np.concatenate(Us))
    info = p.save(
        instances=[M.rot_z(k * 360 / D.SLOTS) for k in range(D.SLOTS)], group="winding",
        material=dict(tr="Aramid kâğıt lamine, 0,22 mm", en="Aramid paper laminate, 0.22 mm"), density=1.15,
        mass_g=round(p.volume() * 1.15 / 1000, 2),
        process=dict(tr="Şeritten katlanır, oluğa eksenel itilir; uçları düz çıkar", en="Folded from strip, pushed in axially; its ends stand out straight"),
        fit=dict(tr="Çekirdekten iki uçta 4 mm taşar; çelikle ve telle arasında 0,03 mm", en="Stands 4 mm out of the core at both ends; 0.03 mm to steel and to wire"),
        note=dict(tr="Bakırla sac arasındaki tek duvar: 800 V'un tamamını bu 0,22 mm kâğıt ve telin emayesi tutar. Kenarları oluk ağzında üst üste biner.",
                  en="The only wall between copper and steel: these 0.22 mm and the wire's enamel hold the full 800 V. Its edges overlap at the slot opening."),
        slots=list(range(D.SLOTS)))
    print(f"  liner: 48 pieces, {info['triangles']} triangles, inverted {info['inverted']}, z {info['lo'][2]} .. {info['hi'][2]}")


# --------------------------------------------------------------------------------------- phase bars and the star bar
# Stamped from 2.5 mm copper sheet, bent, powder-coated; only what is welded (the fingers' last 6.6 mm) and what is bolted
# (the lug's upper face) stays bare. A finger stands beside the end of layer 6 like a seventh layer, so that all 156 joints
# of the motor are one and the same laser weld. The star bar is a comb rolled onto the fingers' own cylinder, close to the
# core; the three phase bars are flat plates one storey further out, between it and the welds.
BAR_T = 2.5
COAT = 0.30
FING_W = WB                                                  # a finger is as wide as the bare wire
FING_R = weld_r(6) + (WELD_PITCH - HB - PINCH_GAP) / 2 + HB / 2 + PINCH_GAP + BAR_T / 2       # its middle radius
FING_RC = FING_R + 0.50                                      # and of its coated part: the bare tip steps in to the wire
FING_END = STRIP - 0.4                                       # bare length
BEND = 3.2                                                   # middle radius of the plates' bends: 1.95 inside
PLATE_Z = 88.6                                               # zeta of the phase bars' middle plane
PLATE_R = (FING_RC + BAR_T / 2 + COAT + 1.2, 114.4)          # their band (bare copper)
STAR_Z = (75.6, 84.6)                                        # the star bar's band (bare copper)
LUG = dict(w=14.0, z=(90.5, 104.2), hole=6.6)
NECK, NECK_IN = 1.4, 3.8                                     # the coated neck behind the lug: length past the bend, inner half width
LEAD_OF = dict(U=D.LEAD_X[0], V=D.LEAD_X[1], W=D.LEAD_X[2])


def _round_poly(P, radii, tol=0.004):
    """A closed polygon (counter-clockwise) with its corners rounded to the given radii (0: sharp)."""
    P = np.asarray(P, float)
    n, out = len(P), []
    for i in range(n):
        a, b, c = P[i - 1], P[i], P[(i + 1) % n]
        r = radii[i]
        u, v = a - b, c - b
        lu, lv = np.linalg.norm(u), np.linalg.norm(v)
        u, v = u / lu, v / lv
        ang = acos(float(np.clip(u @ v, -1, 1)))
        if r <= 0 or ang > pi - 0.02:
            out.append(b)
            continue
        d = min(r / tan(ang / 2), 0.49 * lu, 0.49 * lv)
        r = d * tan(ang / 2)
        m = b + (u + v) / np.linalg.norm(u + v) * hypot(d, r)
        p0, p1 = b + u * d, b + v * d
        a0, a1 = atan2(*(p0 - m)[::-1]), atan2(*(p1 - m)[::-1])
        da = (a1 - a0 + pi) % (2 * pi) - pi
        k = max(2, int(ceil(abs(da) / (2 * acos(max(1 - tol / max(r, 1e-6), 0.5))))))
        out += [m + r * np.array([cos(t), sin(t)]) for t in a0 + da * np.linspace(0, 1, k + 1)]
    return np.array(out)


def _rim(P, edge):
    """Corner geometry of a closed outline: points, the normals of the sides before and after, the mitre, the rim inside."""
    e = np.roll(P, -1, 0) - P
    e /= np.linalg.norm(e, axis=1)[:, None]
    q = np.roll(e, 1, 0)
    n1, n0 = np.stack([e[:, 1], -e[:, 0]], 1), np.stack([q[:, 1], -q[:, 0]], 1)
    cosa = (n0 * n1).sum(1)
    m = n0 + n1
    m /= np.linalg.norm(m, axis=1)[:, None]
    mit = 1 / np.sqrt(np.clip((1 + cosa) / 2, 0.25, 1))
    return n0, n1, cosa, m, mit, P - m * (mit * edge)[:, None]


def _net(rings, edge, pts):
    """A Delaunay net of the broad face whose edges include the whole rim: sides that are missing get a point in their
    middle until none is. Returns the (refined) outlines, the net's points and its triangles."""
    from scipy.spatial import Delaunay
    from shapely import contains_xy
    from shapely.geometry import Polygon as SP
    for _ in range(14):
        tops = [_rim(P, edge)[5] for P in rings]
        region = SP(tops[0], tops[1:])
        rim = np.concatenate(tops)
        A = np.concatenate([rim, pts])
        tri = Delaunay(A).simplices
        c = A[tri].mean(1)
        tri = tri[contains_xy(region, c[:, 0], c[:, 1])]
        x = A[tri]
        ar = (x[:, 1, 0] - x[:, 0, 0]) * (x[:, 2, 1] - x[:, 0, 1]) - (x[:, 1, 1] - x[:, 0, 1]) * (x[:, 2, 0] - x[:, 0, 0])
        tri = tri[abs(ar) > 1e-12]
        have = set(map(tuple, np.sort(np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), 1).tolist()))
        out, base, missing = [], 0, 0
        for P in rings:
            k, Q = len(P), []
            for i in range(k):
                Q.append(P[i])
                j = (i + 1) % k
                if (min(base + i, base + j), max(base + i, base + j)) not in have:
                    Q.append((P[i] + P[j]) / 2)
                    missing += 1
            out.append(np.array(Q))
            base += k
        if not missing:
            break
        rings = out
    got = float(abs(ar).sum() / 2)
    assert not missing and abs(got - region.area) < 1e-3 * region.area, ("a broad face is not closed", missing, got, region.area)
    return rings, A, tri


def plate(part, poly, t, face, edge=0.35, holes=(), bend=None, inside=None, steps=4):
    """A sheet-metal body from its flat outline: poly (k,2), middle plane w = 0, thickness t, all edges rounded by `edge`.
    bend(X (m,3) as (x, y, w), N) -> the same points and normals after bending; inside(points) says where the broad faces
    need points of their own to follow a bend. Holes: closed outlines."""
    from shapely import contains_xy, distance, points
    from shapely.geometry import Polygon as SP
    rings = [np.asarray(poly, float)] + [np.asarray(h, float) for h in holes]
    for i, P in enumerate(rings):
        if SP(P).exterior.is_ccw != (i == 0):
            P = P[::-1]
        keep = [0]                                                                # no sides shorter than 0.05 mm
        for j in range(1, len(P)):
            if np.linalg.norm(P[j] - P[keep[-1]]) > 0.05:
                keep.append(j)
        if np.linalg.norm(P[keep[-1]] - P[0]) <= 0.05:
            keep.pop()
        rings[i] = P[keep]
    pts = np.zeros((0, 2))
    if inside is not None:
        region = SP(_rim(rings[0], edge)[5], [_rim(q, edge)[5] for q in rings[1:]])
        x0, y0, x1, y1 = region.bounds
        g = 0.55
        gx, gy = np.meshgrid(np.arange(x0 + g / 2, x1, g), np.arange(y0 + g / 2, y1, g))
        pts = np.stack([gx.ravel(), gy.ravel()], 1)
        pts = pts[inside(pts)]
        pts = pts[contains_xy(region, pts[:, 0], pts[:, 1])]
        pts = pts[distance(points(pts), region.boundary) > 0.3]
    rings, A, tri = _net(rings, edge, pts)
    V, N, T, nv = [], [], [], 0
    a = np.linspace(-pi / 2, pi / 2, 2 * steps + 1)
    off = np.concatenate([-edge * (1 - np.cos(a[:steps + 1])), -edge * (1 - np.cos(a[steps:]))])
    off[0] = off[-1] = -edge
    ww = np.concatenate([-(t / 2 - edge) + edge * np.sin(a[:steps + 1]), (t / 2 - edge) + edge * np.sin(a[steps:])])
    ang = np.concatenate([a[:steps + 1], a[steps:]])
    for P in rings:
        n0, n1, cosa, m, mit, _ = _rim(P, edge)
        split = cosa < cos(radians(20))                                           # real corners keep their two normals
        idx, nor = [], []
        for i in range(len(P)):
            if split[i]:
                idx += [i, i]
                nor += [n0[i], n1[i]]
            else:
                idx.append(i)
                nor.append(m[i])
        idx, nor = np.array(idx), np.array(nor)
        k, h = len(idx), len(off)
        X, Y = np.empty((h, k, 3)), np.empty((h, k, 3))
        X[:, :, :2] = P[idx][None] + (m[idx] * mit[idx][:, None])[None] * off[:, None, None]
        X[:, :, 2] = ww[:, None]
        Y[:, :, :2] = nor[None] * np.cos(ang)[:, None, None]
        Y[:, :, 2] = np.sin(ang)[:, None]
        i, j = np.meshgrid(np.arange(h - 1), np.arange(k), indexing="ij")
        a_, b_ = (i * k + j).ravel(), (i * k + (j + 1) % k).ravel()
        T.append(np.concatenate([np.stack([a_, b_, b_ + k], 1), np.stack([a_, b_ + k, a_ + k], 1)]) + nv)
        V.append(X.reshape(-1, 3)), N.append(Y.reshape(-1, 3))
        nv += h * k
    for sg in (1, -1):
        V.append(np.c_[A, np.full(len(A), sg * t / 2)])
        N.append(np.tile([0, 0, float(sg)], (len(A), 1)))
        T.append(tri + nv)
        nv += len(A)
    V, N, T = np.concatenate(V), np.concatenate(N), np.concatenate(T)
    uv = V[:, :2].copy()
    if bend is not None:
        V, N = bend(V, N)
    g_ = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
    flip = np.einsum("ij,ij->i", g_, N[T[:, 0]] + N[T[:, 1]] + N[T[:, 2]]) < 0
    T[flip] = T[flip][:, ::-1]
    part.add(V, N, T, face, uv)


def _dense(P, step=0.45, where=None, coarse=2.5):
    """The outline with points on its long edges, so that they can bend: `step` apart where `where` says so."""
    out = []
    for a, b in zip(P, np.roll(P, -1, 0)):
        d = np.linalg.norm(b - a)
        q = a + (b - a) * np.linspace(0, 1, max(1, int(ceil(d / step))), endpoint=False)[:, None]
        if where is not None and len(q) > 1:
            k = where(q)
            far = np.arange(len(q)) % max(1, int(coarse / step)) == 0
            q = q[k | far]
        out.append(q)
    return np.concatenate(out)


def _bend_down(q, w, R):
    """Folds a flat strip: q beyond the bend's start, w above the middle plane; a quarter turn of middle radius R towards +w.
    Returns (how far it goes on, how far it has risen) and the turned angle."""
    a = np.clip(q / R, 0, pi / 2)
    past = np.maximum(q - R * pi / 2, 0)
    go = np.where(q <= 0, q, (R - w) * np.sin(a))
    up = np.where(q <= 0, w, R - (R - w) * np.cos(a) + past)
    return go, up, np.where(q <= 0, 0, a)


def phase_bar(ph):
    """The flat outline of a phase bar's copper in the plane zeta = PLATE_Z, seen from outside (-z), and its bends.
    Here x is the machine's x, y its y; w grows outwards (towards -z)."""
    op = W.open_rows()
    rows = sorted(r for r, o in op.items() if o["phase"] == ph and o["end"] == "phase")
    return rows, LEAD_OF[ph]


def _bar_outline(ph, grow):
    """Outline (grown by the coat), with its fingers and its lug's neck laid flat; the lug itself is wider and bare."""
    from shapely.geometry import Point, Polygon as SP, box
    from shapely.ops import unary_union
    from shapely import affinity
    rows, x0 = phase_bar(ph)
    ri, ro = PLATE_R
    a = [radians(r * 360 / D.SLOTS) for r in rows]
    top = D.LEAD_Y - BAR_T / 2 - BEND                                          # where the lug's bend begins (middle plane)
    neck_len = BEND * pi / 2 + NECK + 3.0                                      # cut off square where the coat ends
    hw, side = LUG["w"] / 2, {"U": -1, "V": 0, "W": 1}[ph]
    ring = Point(0, 0).buffer(ro, quad_segs=180).difference(Point(0, 0).buffer(ri, quad_segs=180))
    turn = lambda g, t: affinity.rotate(g, degrees(t), origin=(0, 0))
    # the bar ends flush with its outermost finger
    if side:
        outer = a[0] if side > 0 else a[1]
        xn = (x0 - side * NECK_IN, x0 + side * hw)
        # everything between that finger's far flank and the neck's inner edge
        lim = turn(box(-300, -FING_W / 2, 300, 300) if side > 0 else box(-300, -300, 300, FING_W / 2), outer)
        body = ring.intersection(lim).intersection(box(min(xn[0], side * 300), 0, max(xn[0], side * 300), top))
        neck = box(min(xn), 90, max(xn), top + neck_len).difference(Point(0, 0).buffer(ri + 0.3, quad_segs=180))
    else:
        lim = turn(box(-300, -FING_W / 2, 300, 300), a[0])
        body = ring.intersection(lim).intersection(box(-hw, 60, 60, 107.2))
        neck = box(-hw, 90, hw, top + neck_len).difference(Point(0, 0).buffer(ri, quad_segs=180))
    body = unary_union([body, neck])
    body = body.buffer(-1.3, quad_segs=24).buffer(2.6, quad_segs=24).buffer(-1.3, quad_segs=24)
    start = FING_RC + BEND
    flen = BEND * pi / 2 + (WELD_END - FING_END - (PLATE_Z + BEND))
    fingers = []
    for t in a:
        fingers.append(turn(box(start - flen, -FING_W / 2, ri + 1.6, FING_W / 2), t))
        for q in (1, -1):                                                      # bend reliefs beside the finger, not at the bar's end
            flush = (side and t == outer and q == -side) or (not side and t == a[0] and q == -1)
            if not flush:
                body = body.difference(turn(box(ri - 3, min(q * FING_W / 2, q * (FING_W / 2 + 1.5)), ri + 1.1,
                                                max(q * FING_W / 2, q * (FING_W / 2 + 1.5))), t))
            else:
                fingers.append(turn(box(ri - 0.5, min(0, q * FING_W / 2), ri + 4, max(0, q * FING_W / 2)), t))
    shape = unary_union([body, *fingers])
    shape = shape.buffer(-0.25, quad_segs=10).buffer(0.5, quad_segs=10).buffer(-0.25, quad_segs=10)
    if grow:
        shape = shape.buffer(grow - 0.65, quad_segs=14).buffer(0.65, quad_segs=14)       # the coat rounds every outward corner
    assert shape.geom_type == "Polygon" and not shape.interiors, (ph, shape.geom_type)
    return shape.simplify(0.003), a, x0, top


def _bend_zone(a, top, x0):
    """Where a phase bar's outline needs points close together: in its bends."""
    start = FING_RC + BEND

    def dense(P):
        k = (P[:, 1] > top - 0.6) & (P[:, 1] < top + BEND * pi / 2 + 0.6)
        for t in a:
            rad, lat = P[:, 0] * cos(t) + P[:, 1] * sin(t), -P[:, 0] * sin(t) + P[:, 1] * cos(t)
            k |= (abs(lat) < 3) & (rad < start + 0.6) & (rad > start - BEND * pi / 2 - 0.6)
        return k
    return dense


def _bar_bend(a, x0, top):
    """The bends of a phase bar: fingers inwards and outwards along the axis, the lug's quarter turn to face up."""
    start = FING_RC + BEND
    hw = LUG["w"] / 2 + 1.0

    def bend(V, N):
        V, N = V.copy(), N.copy()
        X, Y, w = V[:, 0].copy(), V[:, 1].copy(), V[:, 2].copy()
        out = np.stack([X, Y, -(PLATE_Z + w)], 1)
        nn = np.stack([N[:, 0], N[:, 1], -N[:, 2]], 1)
        for t in a:
            c, s_ = cos(t), sin(t)
            rad, lat = X * c + Y * s_, -X * s_ + Y * c
            k = (abs(lat) < FING_W / 2 + 0.8) & (rad < start)
            go, up, ang = _bend_down(start - rad[k], w[k], BEND)
            r2 = start - go
            out[k] = np.stack([r2 * c - lat[k] * s_, r2 * s_ + lat[k] * c, -(PLATE_Z + up)], 1)
            nr, nl, nw = N[k, 0] * c + N[k, 1] * s_, -N[k, 0] * s_ + N[k, 1] * c, N[k, 2]
            ca, sa = np.cos(ang), np.sin(ang)
            # inwards (-r) turns into outwards along the axis (+w)
            n_in, n_up = -nr, nw
            m_in, m_up = n_in * ca - n_up * sa, n_in * sa + n_up * ca
            nn[k] = np.stack([-m_in * c - nl * s_, -m_in * s_ + nl * c, -m_up], 1)
        k = (Y > top) & (abs(X - x0) < hw)
        go, up, ang = _bend_down(Y[k] - top, w[k], BEND)
        out[k] = np.stack([X[k], top + go, -(PLATE_Z + up)], 1)
        ca, sa = np.cos(ang), np.sin(ang)
        ny, nw = N[k, 1], N[k, 2]
        nn[k] = np.stack([N[k, 0], ny * ca - nw * sa, -(ny * sa + nw * ca)], 1)
        nn /= np.linalg.norm(nn, axis=1)[:, None]
        return out, nn
    return bend


def _circle(c, r, n=96):
    a = np.linspace(0, 2 * pi, n, endpoint=False)
    return np.stack([c[0] + r * np.cos(a), c[1] + r * np.sin(a)], 1)


def _lathe(p, origin, axis, prof, face):
    """A small turned body about an axis: prof = [(r, h), ...] walked with the outside on the left; sharp corners."""
    ax = np.asarray(axis, float)
    u = np.cross(ax, [0.0, 0.0, 1.0] if abs(ax[2]) < 0.9 else [1.0, 0, 0])
    u /= np.linalg.norm(u)
    v = np.cross(ax, u)
    n = 72
    t = np.linspace(0, 2 * pi, n + 1)
    ring = np.cos(t)[:, None] * u + np.sin(t)[:, None] * v
    for (r0, h0), (r1, h1) in zip(prof[:-1], prof[1:]):
        d = np.array([r1 - r0, h1 - h0])
        if np.linalg.norm(d) < 1e-9:
            continue
        m = np.array([d[1], -d[0]]) / np.linalg.norm(d)
        a = origin + ring * r0 + ax * h0
        b = origin + ring * r1 + ax * h1
        nn = ring * m[0] + ax * m[1]
        V = np.concatenate([a, b])
        i = np.arange(n)
        T = np.concatenate([np.stack([i, i + 1, i + n + 2], 1), np.stack([i, i + n + 2, i + n + 1], 1)])
        N = np.concatenate([nn, nn])
        g = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
        f = np.einsum("ij,ij->i", g, N[T[:, 0]]) < 0
        T[f] = T[f][:, ::-1]
        T = T[np.linalg.norm(np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]]), axis=1) > 1e-10]
        p.add(V, N, T, face)


def _finger_tip(p, row, faces, base=1.2):
    """The bare end of a finger, straight along the axis beside the end of layer 6, from inside the coat to the cut."""
    t = radians(row * 360 / D.SLOTS)
    er, et = np.array([cos(t), sin(t), 0]), np.array([-sin(t), cos(t), 0])
    z0, z1 = WELD_END - FING_END - base, WELD_END

    def fn(s, tau):
        n = len(s)
        q = np.clip((np.asarray(s, float) - base - 0.1) / 2.6, 0, 1)
        d, dd = (FING_R - FING_RC) * q * q * (3 - 2 * q), (FING_R - FING_RC) * 6 * q * (1 - q) / 2.6
        C = er * (FING_RC + d)[:, None] + np.outer(-(z0 + s), [0, 0, 1.0])
        T = np.tile([0, 0, -1.0], (n, 1)) + er * dd[:, None]
        return Track(C, T / np.linalg.norm(T, axis=1)[:, None], np.tile(er, (n, 1)), np.asarray(s, float))
    w = Wire(fn)
    sec = section(FING_W, BAR_T, 0.35, 4)
    w.cap(0.0, sec, faces["bare"], -1)
    q = np.concatenate([[0], base + 0.1 + np.linspace(0, 2.6, 9), [z1 - z0]])
    w.tube(q, sec, faces["bare"], u=z1 - z0 - q)
    w.cap(z1 - z0, sec, faces["cut"], 1)
    w.into(p)


BAR_META = dict(material=dict(tr="Cu-OF bakır sac 2,5 mm, turuncu epoksi toz kaplı, pabuçlar kalaylı", en="Cu-OF copper sheet 2.5 mm, orange epoxy powder coat, lugs tinned"),
                density=RHO_CU, process=dict(tr="Sacdan kesilir, bükülür, kaplanır; parmakları lazerle kaynatılır", en="Stamped, bent, coated; its fingers are laser-welded"))


def build_leads():
    for ph in "UVW":
        rows, x0 = phase_bar(ph)
        p = M.Part(f"lead_{ph.lower()}", tr=f"{ph} fazı çıkış barası", en=f"Phase {ph} lead")
        coat = p.face(M.HV_ORANGE, M.COATED, params=(0.35,))
        bare = p.face(M.COPPER, M.BLASTED, params=BARE_FACE)
        cut = p.face(M.COPPER, M.FACE_MILLED, axis=(0, 0, -1), xdir=(1, 0, 0), params=(6.0, 0.05, 2.0, 1.6))
        tin = p.face(M.TIN, M.PLATED, axis=(0, 1, 0), xdir=(1, 0, 0), params=(0.4,))
        shape, a, x0, top = _bar_outline(ph, COAT)
        # the coat: the whole bar but the lug's bare end
        from shapely.geometry import box
        flat_edge = top + BEND * pi / 2 + NECK                                   # the coat ends just after the lug's bend
        coated = shape.difference(box(-200, flat_edge, 200, 300))
        zone = _bend_zone(a, top, x0)
        plate(p, _dense(np.array(coated.exterior.coords)[:-1], where=zone), BAR_T + 2 * COAT, coat, edge=0.42, bend=_bar_bend(a, x0, top), inside=zone)
        for r in rows:
            _finger_tip(p, r, dict(bare=bare, cut=cut))
        # the lug: horizontal, tinned, clearance hole, clinch nut under it
        hw, z0, z1 = LUG["w"] / 2, PLATE_Z + BEND + NECK - 0.8, LUG["z"][1]
        P = _round_poly([(x0 - hw, z0), (x0 + hw, z0), (x0 + hw, z1), (x0 - hw, z1)], [1.2, 1.2, 3.2, 3.2])
        yc = D.LEAD_Y - BAR_T / 2

        def lay(V, N):
            return np.stack([V[:, 0], yc + V[:, 2], -V[:, 1]], 1), np.stack([N[:, 0], N[:, 2], -N[:, 1]], 1)
        plate(p, P, BAR_T, tin, edge=0.25, holes=[_circle((x0, -D.LEAD_Z), LUG["hole"] / 2)], bend=lay)
        c = np.array([x0, D.LEAD_Y - BAR_T, D.LEAD_Z])
        # clinch nut M6 under the bar's coat (it stands close to the next phase's welds): collar in the sheet, body 11 across,
        # thread core 5.0; its axis looks down
        _lathe(p, c, (0, -1, 0), [(2.5, -1.4), (3.3, -1.4), (3.3, 0.0), (5.5, 0.0), (5.5, 3.7), (4.9, 4.3), (2.9, 4.3)], coat)
        _lathe(p, c, (0, -1, 0), [(2.9, 4.3), (2.5, 4.0), (2.5, -1.4)], p.face(M.STEEL, M.ROLLED_THREAD, origin=c, axis=(0, -1, 0), params=(1.0,)))
        from shapely.geometry import Polygon as SP
        bare_shape = _bar_outline(ph, 0.0)[0].difference(box(-200, flat_edge, 200, 300))
        cu = (bare_shape.area + 2 * FING_W * FING_END + SP(P).area - pi * LUG["hole"] ** 2 / 4) * BAR_T
        info = p.save(**GROUP_W, **BAR_META, mass_g=round(cu * RHO_CU / 1000 + (coated.area * (BAR_T + 2 * COAT) - bare_shape.area * BAR_T) * 1.5 / 1000 + 3.1, 1),
                      copper_g=round(cu * RHO_CU / 1000, 1),
                      fit=dict(tr="Pabuç M6 pres somunlu; bağlantı bakırı üstten pencereden cıvatalanır (9 Nm, varsayım)",
                               en="Lug with an M6 clinch nut; the link is bolted on from above through the window (9 Nm, assumption)"),
                      note=dict(tr="Fazın iki paralel yolunu burada birleştirir: 500 A'in yarısı bir parmaktan, yarısı ötekinden girer. Muhafazaya değmeden stator ile birlikte dışarı kayar.",
                                en="Joins the phase's two parallel paths: half of the 500 A enters through each finger. It stays inside the housing's bore, so the stator can slide out with it."),
                      phase=ph, rows=rows, lug=dict(centre=[x0, D.LEAD_Y, D.LEAD_Z], normal=[0, 1, 0], hole=LUG["hole"], thread="M6"))
        r = np.hypot(p.arrays()[0][:, 0], p.arrays()[0][:, 1])
        print(f"  lead_{ph.lower()}: rows {rows}, {info['triangles']} triangles, inverted {info['inverted']}, z {info['lo'][2]} .. {info['hi'][2]}, "
              f"radius {r.min():.2f} .. {r.max():.2f}, copper {cu * RHO_CU / 1000:.1f} g", flush=True)


def build_star():
    """The neutral: a comb rolled on the fingers' cylinder, six straight fingers."""
    from shapely.geometry import Polygon as SP, box
    from shapely.ops import unary_union
    op = W.open_rows()
    rows = [r if r < 36 else r - D.SLOTS for r, o in op.items() if o["end"] == "neutral"]
    rows.sort()
    u = lambda r: FING_RC * radians(r * 360 / D.SLOTS)
    x0, x1 = u(rows[0]) - 4.2, u(rows[-1]) + 4.2

    def outline(grow):
        body = box(x0, STAR_Z[0], x1, STAR_Z[1]).buffer(-2.0).buffer(2.0, quad_segs=16)
        f = [box(u(r) - FING_W / 2, STAR_Z[1] - 2, u(r) + FING_W / 2, WELD_END) for r in rows]
        s_ = unary_union([body, *f])
        s_ = s_.buffer(1.6, quad_segs=16).buffer(-1.6, quad_segs=16)                # fillets at the fingers' roots
        return s_.buffer(grow - 0.65, quad_segs=14).buffer(0.65, quad_segs=14).simplify(0.002) if grow else s_
    p = M.Part("star_bar", tr="Yıldız barası", en="Star bar")
    coat = p.face(M.HV_ORANGE, M.COATED, params=(0.35,))
    bare = p.face(M.COPPER, M.BLASTED, params=BARE_FACE)
    cut = p.face(M.COPPER, M.FACE_MILLED, axis=(0, 0, -1), xdir=(1, 0, 0), params=(6.0, 0.05, 2.0, 1.6))

    def roll(V, N):
        t, r = V[:, 0] / FING_RC, FING_RC + V[:, 2]
        c, s_ = np.cos(t), np.sin(t)
        return (np.stack([r * c, r * s_, -V[:, 1]], 1),
                np.stack([-N[:, 0] * s_ + N[:, 2] * c, N[:, 0] * c + N[:, 2] * s_, -N[:, 1]], 1))
    g = outline(COAT)
    g = g.difference(box(-1000, WELD_END - FING_END, 1000, 200))
    plate(p, _dense(np.array(g.exterior.coords)[:-1], 1.2), BAR_T + 2 * COAT, coat, edge=0.42, bend=roll)
    for r in rows:
        _finger_tip(p, r, dict(bare=bare, cut=cut))
    cu = outline(0).area * BAR_T
    meta = dict(BAR_META, material=dict(tr="Cu-OF bakır sac 2,5 mm, turuncu epoksi toz kaplı", en="Cu-OF copper sheet 2.5 mm, orange epoxy powder coat"))
    info = p.save(**GROUP_W, **meta, mass_g=round(cu * RHO_CU / 1000 + (g.area * (BAR_T + 2 * COAT) - (cu - 6 * FING_W * FING_END * BAR_T)) * 1.5 / 1000, 1),
                  copper_g=round(cu * RHO_CU / 1000, 1),
                  fit=dict(tr="Altı parmağı 6. katmanın uçlarına kaynaklı; dışarıya bağlantısı yok", en="Its six fingers are welded to ends of layer 6; no connection to the outside"),
                  note=dict(tr="Üç fazın altı yolu burada buluşur: yıldız noktası. Dengeli çalışmada üç akımın toplamı her an sıfırdır, dışarıya bir tel gerekmez.",
                            en="The six paths of the three phases meet here: the star point. In balanced running their sum is zero at every instant, so no wire has to leave."),
                  rows=[r % D.SLOTS for r in rows])
    print(f"  star_bar: rows {rows}, {info['triangles']} triangles, inverted {info['inverted']}, z {info['lo'][2]} .. {info['hi'][2]}, "
          f"copper {cu * RHO_CU / 1000:.1f} g", flush=True)


# ------------------------------------------------------------------------------------------------- the temperature sensor
# An NTC bead dipped in epoxy lies on the outer legs of the weld end, in a moulded clip that grips the star bar; its two
# leads run in a sleeve to a small plug under the housing's sensor port. The plug ends inside the bore, as the lugs do.
SENSOR = dict(angle=172.0, z=90.9, port=degrees(atan2(38.0, -133.0)), port_z=93.0, plug=(108.5, 116.8))


def _curve_track(P, n=400):
    """A track along a smooth curve through points P, its frame carried along without twist."""
    from scipy.interpolate import CubicSpline
    P = np.asarray(P, float)
    u = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))])
    c = CubicSpline(u, P, bc_type="natural")
    t = np.linspace(0, u[-1], n)
    C = c(t)
    T = c(t, 1)
    T /= np.linalg.norm(T, axis=1)[:, None]
    N = np.empty_like(T)
    k = np.array([0, 0, 1.0]) if abs(T[0, 2]) < 0.9 else np.array([1.0, 0, 0])
    N[0] = k - (k @ T[0]) * T[0]
    N[0] /= np.linalg.norm(N[0])
    for i in range(1, n):
        v = N[i - 1] - (N[i - 1] @ T[i]) * T[i]
        N[i] = v / np.linalg.norm(v)
    s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(C, axis=0), axis=1))])

    def fn(q, tau=0.0):
        g = lambda A: np.stack([np.interp(q, s, A[:, k]) for k in range(3)], 1)
        return Track(g(C), g(T), g(N), np.asarray(q, float))
    return fn, s[-1]


def _tube(p, P, d, face, q=6, caps=True):
    fn, L = _curve_track(P)
    w = Wire(fn)
    sec = section(d, d, d / 2 - 1e-4, q)
    if caps:
        w.cap(0.0, sec, face, -1)
    w.tube(ring_places(fn, 0, L, reach=d / 2, longest=3.0), sec, face)
    if caps:
        w.cap(L, sec, face, 1)
    w.into(p)


def _solid(p, f, box_, edge, face, place):
    """Meshes the inside (f < 0) of a distance function of (t, z, w) and puts it in place; normals from its gradient."""
    from manifold3d import Manifold
    m = Manifold.level_set(lambda x, y, z: -f(x, y, z), list(box_), edge, 0.0, 0.002).to_mesh()
    V, T = np.asarray(m.vert_properties, float)[:, :3], np.asarray(m.tri_verts).astype(int)
    e = 2e-3
    G = np.array([[(f(*(v + d)) - f(*(v - d))) for d in np.eye(3) * e] for v in V])
    G /= np.maximum(np.linalg.norm(G, axis=1), 1e-12)[:, None]
    X, N = place(V, G)
    g = np.cross(X[T[:, 1]] - X[T[:, 0]], X[T[:, 2]] - X[T[:, 0]])
    flip = np.einsum("ij,ij->i", g, N[T[:, 0]] + N[T[:, 1]] + N[T[:, 2]]) < 0
    T[flip] = T[flip][:, ::-1]
    p.add(X, N, T, face)


def _rbox(x, y, z, a, b, r):
    """Distance to a box from corner a to corner b with edges rounded by r."""
    q = [abs(v - (u0 + u1) / 2) - (u1 - u0) / 2 + r for v, u0, u1 in zip((x, y, z), a, b)]
    out = sqrt(sum(max(v, 0.0) ** 2 for v in q))
    return out + min(max(q), 0.0) - r


def _smax(a, b, k):
    h = max(k - abs(a - b), 0.0) / k
    return max(a, b) + h * h * k * 0.25


def _smin(a, b, k):
    return -_smax(-a, -b, k)


def build_sensor():
    R0 = weld_r(6) + HI / 2                                                  # the outer faces of layer 6: w = 0
    th = radians(SENSOR["angle"])
    zc = SENSOR["z"]
    tab = _shell_table(6, False)
    wires = lambda z: tab[int(np.clip((z - SH0) / SHD, 0, SHN - 1))] + HI / 2 - R0

    def place(V, G):
        a, r = th + V[:, 0] / R0, R0 + V[:, 2]
        c, s_ = np.cos(a), np.sin(a)
        X = np.stack([r * c, r * s_, -V[:, 1]], 1)
        N = np.stack([-G[:, 0] * s_ + G[:, 2] * c, G[:, 0] * c + G[:, 2] * s_, -G[:, 1]], 1)
        return X, N
    w_in, w_out = FING_RC - BAR_T / 2 - COAT - R0, FING_RC + BAR_T / 2 + COAT - R0            # the star bar's two faces
    back = STAR_Z[1] + COAT                                                                  # and its outer edge

    def clip(t, z, w):
        # the frame: two rails that hold the bead, a foot with a square eye
        d = _rbox(t, z, w, (-8.4, zc - 3.75, 0.30), (9.4, zc + 3.75, 2.9), 0.45)
        half = 2.05 + 0.55 * max(0.0, min(1.0, (-t - 1.0) / 6.0))
        hole = _rbox(t, z, w, (-12.0, zc - half, -3.0), (4.7, zc + half, 6.0), 0.8)
        eye = _rbox(t, z, w, (6.0, zc - 1.1, -3.0), (8.2, zc + 1.1, 6.0), 0.25)
        d = _smax(_smax(d, -hole, 0.25), -eye, 0.25)
        # the grip: a U over the star bar's edge
        u = _rbox(t, z, w, (-5.2, back - 6.4, w_in - 1.35), (5.2, zc - 3.0, w_out + 1.35), 0.40)
        gap_ = _rbox(t, z, w, (-9.0, back - 12.0, w_in - 0.04), (9.0, back + 0.03, w_out + 0.04), 0.35)
        d = _smin(d, _smax(u, -gap_, 0.25), 0.8)
        return _smax(d, -(w - wires(z) - 0.25), 0.2)
    p = M.Part("sensor_clip", tr="Sıcaklık sensörü klipsi", en="Clip of the temperature sensor")
    f = p.face(M.PPS, M.MOULDED, params=(0.12, 2.0))
    _solid(p, clip, (-9.6, back - 7.2, w_in - 2.2, 10.2, zc + 4.6, w_out + 2.0), 0.26, f, place)
    info = p.save(**GROUP_W, material=dict(tr="PPS-GF40, enjeksiyon", en="PPS-GF40, moulded"), density=1.65, mass_g=round(p.volume() * 1.65 / 1000, 2),
                  process=dict(tr="Enjeksiyonla kalıplanır", en="Injection-moulded"),
                  fit=dict(tr="Yıldız barasının kenarına geçer, sensörü 6. katmanın tellerine bastırır", en="Grips the star bar's edge and holds the bead against the wires of layer 6"),
                  note=dict(tr="Sensör tele değmezse gösterdiği sıcaklık geç ve düşük kalır; klips bu teması sağlar.",
                            en="A sensor that does not touch the wire reads late and low; the clip keeps it in contact."),
                  data=[num("Yeri", "Place", ("kaynak ucu, 6. katman", "weld end, layer 6"), "assumption", "kaynak ucu, dış katman; sensör yuvasına en yakın yer", "the outer layer, nearest to the housing's sensor port")])
    print(f"  sensor_clip: {info['triangles']} triangles, inverted {info['inverted']}, volume {info['volume_mm3']:.0f} mm3")

    q = M.Part("sensor_ntc", tr="Sargı sıcaklık sensörü (NTC)", en="Winding temperature sensor (NTC)")
    bead = q.face(M.CERAMIC, M.PLAIN)
    lead = q.face(M.ARAMID, M.MOULDED, params=(0.2, 1.0))
    sleeve = q.face(M.ARAMID, M.MOULDED, params=(0.35, 3.0))
    plug = q.face(M.PA66_GF, M.MOULDED, params=(0.12, 2.0))
    # the bead: a drop, thick towards its foot, thin where the leads leave
    x = np.linspace(0, 1, 60)
    L0, L1 = -7.6, 4.3
    prof = 1.92 * np.sqrt(np.clip(1 - (2 * x ** 0.86 - 1) ** 2, 0, 1)) * (0.80 + 0.20 * np.sin(pi * x)) + 0.62 * np.exp(-(x / 0.05) ** 2) * 0
    prof = np.maximum(prof, np.where(x < 0.1, 0.72 * np.sqrt(np.clip(x / 0.02, 0, 1)), 0))
    a = np.linspace(0, 2 * pi, 49)
    tt = L0 + (L1 - L0) * x
    wob = 1 + 0.02 * np.sin(2 * a + 0.7)[None] * np.sin(5 * x)[:, None]
    P = np.stack([np.repeat(tt[:, None], 49, 1), zc + prof[:, None] * np.cos(a) * wob, 1.95 + prof[:, None] * np.sin(a) * wob], 2)
    du, dv = np.gradient(P, axis=0), np.gradient(P, axis=1)
    dv[:, 0] = dv[:, -1] = P[:, 1] - P[:, -2]
    N = np.cross(du, dv)
    N[0], N[-1] = [-1, 0, 0], [1, 0, 0]
    N /= np.maximum(np.linalg.norm(N, axis=2), 1e-12)[..., None]
    if (N[30] * (P[30] - [tt[30], zc, 1.95])).sum() < 0:
        N[1:-1] *= -1
    i, j = np.meshgrid(np.arange(59), np.arange(48), indexing="ij")
    k = (i * 49 + j).ravel()
    T = np.concatenate([np.stack([k, k + 1, k + 50], 1), np.stack([k, k + 50, k + 49], 1)])
    X, NN = place(P.reshape(-1, 3), N.reshape(-1, 3))
    g = np.cross(X[T[:, 1]] - X[T[:, 0]], X[T[:, 2]] - X[T[:, 0]])
    flip = np.einsum("ij,ij->i", g, NN[T[:, 0]] + NN[T[:, 1]] + NN[T[:, 2]]) < 0
    T[flip] = T[flip][:, ::-1]
    T = T[np.linalg.norm(np.cross(X[T[:, 1]] - X[T[:, 0]], X[T[:, 2]] - X[T[:, 0]]), axis=1) > 1e-9]
    q.add(X, NN, T, bead)
    # the leads and their sleeve
    at = lambda t, z, w: place(np.array([[t, z, w]]), np.zeros((1, 3)))[0][0]
    tp = R0 * (radians(SENSOR["port"]) - th)
    r1 = SENSOR["plug"][0] - R0
    for e in (-0.52, 0.52):
        _tube(q, [at(L0 + 0.5, zc + 0.6 * e, 1.95), at(L0 - 1.2, zc + e, 2.0), at(L0 - 3.4, zc + e, 2.15)], 0.92, lead)
    path = [at(L0 - 2.6, zc, 2.1), at(L0 - 4.4, zc + 0.05, 2.35), at(tp + 2.5, zc + 0.9, 4.6), at(tp + 0.3, SENSOR["port_z"] - 0.2, 8.0), at(tp, SENSOR["port_z"], r1 + 1.2)]
    _tube(q, path, 2.7, sleeve, q=8)

    def plug_f(t, z, r):
        zz = z - SENSOR["port_z"]
        d = _rbox(t, zz, r, (-3.6, -4.6, SENSOR["plug"][0]), (3.6, 4.6, SENSOR["plug"][1]), 0.55)
        rib = _rbox(t, zz, r, (-1.1, 4.2, SENSOR["plug"][0] + 1.4), (1.1, 5.7, SENSOR["plug"][1] - 0.6), 0.3)       # the latch
        ear = _rbox(t, zz, r, (-1.9, 4.2, SENSOR["plug"][0] + 1.4), (1.9, 5.3, SENSOR["plug"][0] + 2.8), 0.3)
        d = _smin(_smin(d, rib, 0.3), ear, 0.3)
        for e in (-2.1, 2.1):                                                # two contact holes in its face
            d = _smax(d, -_rbox(t, zz - e, r, (-0.8, -0.8, SENSOR["plug"][1] - 3.0), (0.8, 0.8, SENSOR["plug"][1] + 3.0), 0.2), 0.15)
        return d
    tha = radians(SENSOR["port"])
    er, et = np.array([cos(tha), sin(tha), 0]), np.array([-sin(tha), cos(tha), 0])
    out = lambda V, G: (V[:, :1] * et + V[:, 2:] * er - V[:, 1:2] * [0, 0, 1.0], G[:, :1] * et + G[:, 2:] * er - G[:, 1:2] * [0, 0, 1.0])
    _solid(q, plug_f, (-4.6, SENSOR["port_z"] - 5.6, SENSOR["plug"][0] - 0.9, 4.6, SENSOR["port_z"] + 6.6, SENSOR["plug"][1] + 0.9), 0.30, plug, out)
    C = q.arrays()[0]
    info = q.save(**GROUP_W, material=dict(tr="NTC, epoksiye daldırılmış; cam elyaf kılıf, PA66 fiş", en="NTC dipped in epoxy; glass-fibre sleeve, PA66 plug"), density=1.6,
                  mass_g=round(q.volume() * 1.6 / 1000, 2),
                  process=dict(tr="Hazır alınır, klipse oturtulur", en="Bought, laid into its clip"),
                  fit=dict(tr="6. katmanın tellerine yaslanır; fişi muhafazadaki sensör yuvasının altında biter", en="Lies on the wires of layer 6; its plug ends under the housing's sensor port"),
                  note=dict(tr="Motoru koruyan sayı buradan gelir: sargı ısınınca evirici akımı kısar. Fiş deliğin içinde kalır, yoksa stator kaymazdı.",
                            en="The number that protects the motor comes from here: when the winding gets hot, the inverter cuts the current. The plug stays inside the bore, or the stator could not slide."),
                  data=[num("Direnç, 25 °C", "Resistance at 25 °C", "10 kΩ", "assumption", "yaygın NTC değeri; seçim bizim", "a common NTC value; our choice"),
                        num("Yalıtım sınıfı", "Insulation class", "200 °C", "assumption", "telin 240 sınıfı emayesinin altında uyarır", "warns below the limit of the class 240 enamel")])
    print(f"  sensor_ntc: {info['triangles']} triangles, inverted {info['inverted']}, radius up to {np.hypot(C[:, 0], C[:, 1]).max():.2f}")


# ------------------------------------------------------------------------------------------------------------ the proof
class Piece:
    """A stretch of a wire for the clearance check."""

    def __init__(self, track, sec, **tag):
        self.t, self.sec, self.tag = track, sec, tag
        self.lo, self.hi = track.C.min(0) - 2.2, track.C.max(0) + 2.2


FILM, NAKED = (WI, HI, RI), (WB, HB, RB)


def _pieces(tau=0.0, end="both", pins=None):
    """Every wire of the winding cut into its crown, its two weld-end legs (film) and its two stripped ends."""
    out, cache = [], {}
    for q in W.table()["pins"]:
        if pins and not pins(q):
            continue
        key = (q["pair"], q["type"])
        if key not in cache:
            tr, m = pin_track(q["pair"], q["type"], tau)
            L = m[-1]
            g = m[1] + EXIT - HALF, m[2] - (EXIT - HALF)                          # where the wire passes the core's faces
            h = m[4] + EXIT - HALF, m[5] - (EXIT - HALF)
            cache[key] = [(tr.cut(g[1], h[0]), FILM, "crown", None), (tr.cut(STRIP, g[0]), FILM, "leg", 2 * q["pair"] - 1),
                          (tr.cut(h[1], L - STRIP), FILM, "leg", 2 * q["pair"]), (tr.cut(0, STRIP), NAKED, "bare", 2 * q["pair"] - 1),
                          (tr.cut(L - STRIP, L), NAKED, "bare", 2 * q["pair"])]
        for tr, sec, part, layer in cache[key]:
            if (end == "crown" and part != "crown") or (end == "weld" and part == "crown"):
                continue
            row = q["a"]["row"] if layer and layer % 2 else q["b"]["row"]
            out.append(Piece(tr.turned(q["a"]["slot"] * SLOT), sec, part=part, layer=layer, pair=q["pair"], pin=q["id"], row=row, phase=q["phase"]))
    if tau == 0.0 and end != "crown":
        for i, j in enumerate(W.jumpers()):
            sp = abs(j["span"])
            L = _jumper_cache(sp)[0][-1]
            tr = jumper_track(sp, np.arange(0, L + 0.2, 0.4).clip(0, L))
            r0 = j["rows"][0] if j["span"] > 0 else j["rows"][1]
            for a, b, sec, part, row in ((STRIP, L - STRIP, FILM, "jumper", None), (0, STRIP, NAKED, "bare", r0), (L - STRIP, L, NAKED, "bare", r0 + sp)):
                out.append(Piece(tr.cut(a, b).turned(r0 * SLOT), sec, part=part, layer=0, pair=0, pin=1000 + i, row=row and row % D.SLOTS if row is not None else None, phase=j["phase"]))
    return out


def _all_gaps(P, reach=2.5):
    """Clearance of every pair of pieces of different wires that come near each other."""
    lo, hi = np.array([q.lo for q in P]), np.array([q.hi for q in P])
    out = []
    for i, a in enumerate(P):
        near = np.nonzero((lo[i + 1:] <= hi[i]).all(1) & (hi[i + 1:] >= lo[i]).all(1))[0] + i + 1
        for j in near:
            b = P[j]
            if a.tag["pin"] == b.tag["pin"]:
                continue
            g, at = gap(a.t, b.t, a.sec, b.sec, stop=reach + 4.5)
            if g < reach:
                out.append((float(g), at, a.tag, b.tag))
    return out


def _joined(a, b):
    """The two ends of one joint."""
    if a["part"] != "bare" or b["part"] != "bare" or a["row"] != b["row"]:
        return False
    l = tuple(sorted((a["layer"], b["layer"])))
    return any(w["row"] == a["row"] and w["layers"] == l for w in W.welds())


def _cloud(pid, faces=None, step=0.35):
    """Points spread over a part's surface (in every instance), with normals left out: for distances to the bars."""
    d = M.load(pid)
    info = json.loads((GEN / f"{pid}.json").read_text(encoding="utf-8"))
    V, T = d["V"].astype(float), d["T"].astype(int)
    if faces is not None:
        mats = np.array([f[0] for f in d["faces"]])
        T = T[np.isin(mats[d["TF"]], faces)]
    a, b, c = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]
    e = np.maximum(np.maximum(np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1)), np.linalg.norm(a - c, axis=1))
    out = [V[np.unique(T)]]
    for n in range(2, 60):                                                      # long triangles get a net of points
        k = np.ceil(e / step).astype(int) == n
        if k.any():
            i, j = np.meshgrid(np.arange(n + 1), np.arange(n + 1), indexing="ij")
            m = i + j <= n
            u, v = i[m] / n, j[m] / n
            out.append((a[k][:, None] * (1 - u - v)[None, :, None] + b[k][:, None] * u[None, :, None] + c[k][:, None] * v[None, :, None]).reshape(-1, 3))
    X = np.concatenate(out)
    inst = info["instances"]
    return X if inst is None else [X @ np.array(q).reshape(3, 4)[:, :3].T + np.array(q).reshape(3, 4)[:, 3] for q in inst], info


def prove():
    from scipy.spatial import cKDTree
    res = {}
    say = lambda k, v, at=None, more="": (res.__setitem__(k, dict(mm=round(float(v), 3), at=None if at is None else [round(float(x), 1) for x in at], **({"note": more} if more else {}))),
                                          print(f"  {k:58s} {v:8.3f} mm" + ("" if at is None else f"  at {[round(float(x), 1) for x in at]}") + (f"  {more}" if more else ""), flush=True))
    slot_gap = D.layer_radius(2) - D.layer_radius(1) - HI
    print(f"clearances (surface to surface, insulated wire {WI:.2f} x {HI:.2f}; in the slot the layers are {slot_gap:.3f} mm apart)")
    # --- crown
    G = _all_gaps(_pieces(0.0, "crown"))
    z = lambda g: abs(g[1][2])
    low = min((g for g in G if z(g) < 77.5), key=lambda g: g[0])
    say("crown: least anywhere (stacked legs where they leave the slot)", low[0], low[1])
    for name, f in (("crown: between pins of one layer pair, clear of the slot's mouth", lambda g: g[2]["pair"] == g[3]["pair"]),
                    ("crown: between layer pairs, clear of the slot's mouth", lambda g: g[2]["pair"] != g[3]["pair"])):
        g = min((g for g in G if z(g) >= 77.5 and f(g)), key=lambda g: g[0])
        say(name, g[0], g[1])
    # --- weld end, assembled
    P = _pieces(0.0, "weld")
    G = _all_gaps(P)
    low = min((g for g in G if z(g) < 78 and g[2]["part"] == g[3]["part"] == "leg"), key=lambda g: g[0])
    say("weld end: least between legs at the slot's mouth", low[0], low[1])
    part = lambda g: {g[2]["part"], g[3]["part"]}
    for name, f in (("weld end: neighbouring legs of one layer", lambda g: part(g) == {"leg"} and g[2]["layer"] == g[3]["layer"]),
                    ("weld end: crossing legs of neighbouring layers", lambda g: part(g) == {"leg"} and g[2]["layer"] != g[3]["layer"] and z(g) >= 78),
                    ("weld end: jumper to any leg or jumper", lambda g: "jumper" in part(g) and "bare" not in part(g)),
                    ("weld end: stripped end to a foreign insulated wire", lambda g: "bare" in part(g) and len(part(g)) == 2),
                    ("weld end: stripped ends of one row, different joints", lambda g: part(g) == {"bare"} and g[2]["row"] == g[3]["row"] and not _joined(g[2], g[3]))):
        k = [g for g in G if f(g)]
        if k:
            g = min(k, key=lambda g: g[0])
            say(name, g[0], g[1])
    j = [g[0] for g in G if _joined(g[2], g[3])]
    say("weld end: the two ends of one joint, least", min(j), None, f"{len(j)} pin-to-pin and pin-to-jumper joints, most {max(j):.3f}")
    # --- while it is untwisted
    worst = (9, None, 0)
    for tau in (0.02, 0.06, 0.12, 0.2, 0.3, 0.4, 0.55, 0.7, 0.85, 0.95):
        Q = _pieces(tau, "weld", pins=lambda q: q["a"]["slot"] < 16)
        g = min((g for g in _all_gaps(Q, 1.0) if not _joined(g[2], g[3])), key=lambda g: g[0])
        worst = min(worst, (g[0], g[1], tau), key=lambda t: t[0])
    say("weld end: least at ten stages of the untwisting", worst[0], worst[1], f"at {worst[2] * 100:.0f} % of the way")
    # --- envelope
    rad = lambda X: np.hypot(X[:, 0], X[:, 1])
    S = [skin(q.t, *q.sec) for q in P] + [skin(q.t, *q.sec) for q in _pieces(0.0, "crown")]
    X = np.concatenate(S)
    say("bore: smallest radius of any wire beyond the core", rad(X).min(), None, "limit 74.0")
    f = [q for q in P if q.tag["part"] == "leg"]
    face = min(float((abs(skin(q.t, *q.sec)[:, 2])[np.abs(np.arctan2(*skin(q.t, *q.sec)[:, 1::-1].T) - np.arctan2(q.t.C[-1 if q.t.s[-1] - q.t.s[0] > 0 and q.tag["layer"] % 2 else 0][1], q.t.C[-1 if q.tag["layer"] % 2 else 0][0])) > 0.055] - HALF).min()) for q in f[:4])
    say("core: least height of a leg over the core's face beside its slot", face)
    # --- bars
    wires = [q for q in P if q.tag["part"] != "jumper" and (q.tag["layer"] or 0) >= 5]
    bars, clouds = ["lead_u", "lead_v", "lead_w", "star_bar"], {}
    for b in bars:
        clouds[b] = _cloud(b)[0]
        best = (9, None)
        for q in wires:
            if (clouds[b].min(0) > q.hi + 3).any() or (clouds[b].max(0) < q.lo - 3).any():
                continue
            k = ((clouds[b] > q.lo - 3) & (clouds[b] < q.hi + 3)).all(1)
            if q.tag["part"] == "bare" and q.tag["row"] in json.loads((GEN / f"{b}.json").read_text(encoding="utf-8"))["rows"]:
                continue                                                        # its own joint
            if k.any():
                g, i, _ = _gap(clouds[b][k], q.t.C, q.t.T, q.t.N, q.t.B, q.sec[0] / 2, q.sec[1] / 2, q.sec[2], 9.0)
                if g < best[0]:
                    best = (g, clouds[b][k][i])
        say(f"bars: {b} to any foreign wire", *best)
    for i, a in enumerate(bars):
        for b in bars[i + 1:]:
            d, k = cKDTree(clouds[b]).query(clouds[a])
            if d.min() < 12:
                say(f"bars: {a} to {b}", d.min(), clouds[a][d.argmin()])
    big = max(float(rad(c).max()) for c in clouds.values())
    say("bars: largest radius", big, None, f"limit {D.LEAD_REACH}")
    # --- bare metal: beads, stripped ends, bare tips and lugs, by phase
    naked = {ph: [] for ph in "UVW"}
    for q in P:
        if q.tag["part"] == "bare":
            naked[q.tag["phase"]].append(skin(q.t, *q.sec))
    star = []
    op = W.open_rows()
    zmax = 0.0
    for b in range(1, BEADS + 1):
        C, info = _cloud(f"weld_{b}")
        for c, ph in zip(C, info["phase"]):
            naked[ph].append(c)
            zmax = max(zmax, float(abs(c[:, 2]).max()))
    for ph in "UVW":
        naked[ph].append(_cloud(f"lead_{ph.lower()}", faces=(M.COPPER, M.TIN, M.ZINC_FLAKE))[0])
        naked[ph] = np.concatenate(naked[ph])
    say("axial: furthest point of the weld end", zmax, None, f"limit {D.ENDWIND_MAX}")
    say("axial: furthest point of the crown", abs(np.concatenate([skin(q.t, *q.sec) for q in _pieces(0.0, 'crown')])[:, 2]).max(), None, f"limit {D.ENDWIND_MAX}")
    for a, b in ("UV", "VW", "UW"):
        d, _ = cKDTree(naked[b][::2]).query(naked[a][::2])
        say(f"bare metal: phase {a} to phase {b}", d.min(), naked[a][::2][d.argmin()])
    A = np.concatenate(list(naked.values()))
    r, zz = rad(A), -A[:, 2]
    hous = np.minimum(np.where(zz > 84, 120.0 - r, 99), np.where(r < 120, np.hypot(np.maximum(110 - r, 0), zz - 84.0), 99))
    say("bare metal: to the sleeve and the housing's bore", hous.min(), A[hous.argmin()])
    say("bare metal: to the core's face", (zz - HALF).min(), A[(zz - HALF).argmin()])
    # --- keys
    err, tilt = 0.0, 0.0
    ts = taus()
    for pair in (1, 3):
        for a, b in zip(ts[:-1], ts[1:]):
            Q = [pin_track(pair, "standard", t)[0] for t in (a, b, (a + b) / 2)]
            X = [skin(q) for q in Q]
            err = max(err, float(np.linalg.norm((Q[0].C + Q[1].C) / 2 - Q[2].C, axis=1).max()))
            tilt = max(tilt, float(np.linalg.norm((X[0] + X[1]) / 2 - X[2], axis=1).max()))
    say("keys: centre line, error of a straight line between two keys", err, None, f"{KEYS} keys, limit 0.02")
    say("keys: the same on the wire's surface, where a bend's front passes", tilt)
    (GEN / "winding_check.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


# ------------------------------------------------------------------------------------------- what an engineer asks first
def num(tr, en, value, source, ref_tr="", ref_en=None):
    """One labelled number of the metadata: "standard" (the ref names it), "computed" (from what) or "assumption" (ours).
    Values and refs are written with a decimal point; the Turkish ones get their comma here."""
    import re
    comma = lambda x: re.sub(r"(\d[\d,–]*) %", r"%\1", re.sub(r"(?<=\d)\.(?=\d)", ",", x))
    vt, ve = value if isinstance(value, tuple) else (comma(str(value)), str(value))
    return dict(name=dict(tr=tr, en=en), value=dict(tr=vt, en=ve), source=source,
                ref=dict(tr=comma(ref_tr), en=ref_tr if ref_en is None else ref_en))


def _info(pid):
    return json.loads((GEN / f"{pid}.json").read_text(encoding="utf-8"))


def machine_numbers():
    """The winding's own numbers, from the parts as they were built."""
    import lamination as LAM
    slot = LAM.slot(0)
    from shapely.geometry import box
    inside = slot.intersection(box(D.STATOR_ID / 2 + D.SLOT_LIP, -9, 200, 9)).area      # without the opening's mouth
    pins, jumps = [f"{n}{k}" for n in PIN_NAMES for k in KIND_ID.values()], ["jumper_5", "jumper_7"]
    L = {p: _info(p)["length_mm"] for p in pins + jumps}
    each = sum(L[n] for n in PIN_NAMES) * 8                                             # 24 pins in a path, 8 of each pair
    path = {5: each + L["jumper_5"], 7: each + L["jumper_7"]}
    rho = 1 / 58.0                                                                      # ohm mm2 / m, IEC 60028
    bar = 0.095 / (2.5 * 10.0) + 0.07 / (2.5 * 9.0)                                     # the bars' share, m / mm2
    R20 = 1e3 * rho / sum(1 / (path[k] / 1000 / A_CU) for k in (5, 7))                   # the wires alone, as field_tables.json has it
    R_bar = 1e3 * rho * bar
    mass = sum(_info(p)["copper_g"] * len(_info(p)["instances"]) for p in pins + jumps)
    mass += sum(_info(p)["mass_g"] * len(_info(p)["instances"]) for p in (f"weld_{b + 1}" for b in range(BEADS)))
    mass += sum(_info(p)["copper_g"] for p in ("lead_u", "lead_v", "lead_w", "star_bar"))
    mean = sum(L[n] for n in PIN_NAMES) / 6
    return dict(fill=W.LAYERS * A_CU / inside, slot=inside, path=path, R20=R20, R120=R20 * (1 + 0.00393 * 100), R_bar=R_bar * (1 + 0.00393 * 100), copper_kg=mass / 1000,
                mean=mean, ends=1 - D.STACK_L / mean, J=D.I_MAX_RMS / D.PARALLEL / A_CU)


# What the cards say of the winding's parts: `label` writes these over what the builders saved, so a sentence is changed
# here and written with `python winding_geom.py label`, without building a mesh.
_PIN = dict(
    process=dict(tr="Uçları lazerle soyulmuş yassı emaye telden bükülür, oluğa eksenel sokulur; kaynak uçları üç oluk burulur ve lazerle kaynatılır",
                 en="Bent from flat enamelled wire whose ends are stripped by laser, pushed into the slot along the axis; the weld ends are twisted three slots and laser-welded"),
    note=dict(tr="Stator sargısının bir parçası: içinden geçen akım rotoru çeviren alanı kurar. 144 tokanın her biri 6 oluk, yani tam bir kutup adımı atlar ve yolunun 48 seri iletkeninden ikisidir. "
                 "Gerçek motorda sargı reçineyle doyurulur (emprenye): teller titreşmez, ısıları saca geçer. Burada bakır görünsün diye reçine gösterilmedi.",
              en="A piece of the stator's winding: the current in it makes the field that turns the rotor. Each of the 144 pins spans 6 slots, a full pole pitch, and is two of the 48 conductors its path has in series. "
                 "In a real motor the winding is impregnated with resin, against vibration and to carry its heat into the steel. It is left out here to show the copper."))
_LEAD = dict(
    note=dict(tr="Fazın iki paralel yolunu burada birleştirir: 500 A'lik akımın yarısı bir parmaktan, yarısı ötekinden girer. Gövdenin deliğinden dışarı taşmaz; böylece stator onunla birlikte kayıp çıkabilir.",
              en="Joins the phase's two parallel paths: half of the 500 A enters through each finger. It stays inside the housing's bore, so the stator can slide out with it."))
TEXTS = {**{f"pin_{n}{k}": _PIN for n in "abc" for k in ("", "_o1", "_o2")}, **{f"lead_{q}": _LEAD for q in "uvw"},
         **{f"weld_{k}": dict(note=dict(
             tr="İki telin ucunu tek iletken yapar; motorda böyle 156 kaynak var. Bazı üreticiler üstlerini ayrıca epoksiyle kaplar, bazıları yalnız emprenye reçinesiyle bırakır; burada bakır görünsün diye çıplak gösterildi.",
             en="Makes one conductor of two wire ends; the motor has 156 such joints. Some makers coat them with epoxy as well, others leave them with the impregnating resin alone; they are shown bare here so that the copper can be seen.")) for k in range(1, 7)},
         "liner": dict(fit=dict(tr="Sac paketinden iki uçta 4 mm taşar; çelikle ve telle arasında 0,03 mm", en="Stands 4 mm out of the core at both ends; 0.03 mm to steel and to wire"),
                       note=dict(tr="Bakırı sacdan yalıtır: 800 V'luk evirici gerilimini bu 0,22 mm'lik laminat ile telin emayesi birlikte tutar. Kenarları oluk ağzında üst üste biner.",
                                 en="Insulates the copper from the steel: this 0.22 mm laminate and the wire's enamel together hold the voltage of the 800 V inverter. Its edges overlap at the slot opening.")),
         "sensor_ntc": dict(fit=dict(tr="6. katmanın tellerine yaslanır; fişi gövdedeki sensör yuvasının altında biter", en="Lies on the wires of layer 6; its plug ends under the housing's sensor port"),
                            note=dict(tr="Sargının sıcaklığını ölçer; bakır fazla ısınınca evirici akımı kısar. Fişi gövdenin deliği içinde kalır, dışarı taşsaydı stator gövdeden çıkamazdı.",
                                      en="Measures the winding's temperature; when the copper gets too hot the inverter cuts the current back. Its plug stays inside the housing's bore; if it stuck out the stator could not leave the housing."),
                            data=[num("Direnç, 25 °C", "Resistance at 25 °C", "10 kΩ", "assumption", "yaygın NTC değeri; seçim bizim", "a common NTC value; our choice"),
                                  num("En yüksek çalışma sıcaklığı", "Highest working temperature", "200 °C", "assumption", "sargının 180 °C'lik ısıl sınıfının üstünde", "above the winding's thermal class of 180 °C")])}


def label():
    """Writes the `data` list and the TEXTS into every part's metadata."""
    m = machine_numbers()
    chk = json.loads((GEN / "winding_check.json").read_text(encoding="utf-8")) if (GEN / "winding_check.json").exists() else {}
    C, A_, S_ = "computed", "assumption", "standard"
    mm = lambda k: next((v["mm"] for n, v in chk.items() if n.startswith(k)), None)
    least = [mm("crown: between pins of one"), mm("crown: between layer pairs"), mm("weld end: neighbouring legs"), mm("weld end: crossing legs")]
    least = min(v for v in least if v is not None) if any(v is not None for v in least) else None
    wind = [num("İletken", "Conductor", f"{WB:.2f} × {HB:.2f} mm, R {RB:.1f}", A_, f"kesit {A_CU:.2f} mm²; emaye her yanda {D.WIRE_INS:.2f} mm, 240 sınıfı poliimid (IEC 60317-47)",
                f"section {A_CU:.2f} mm²; enamel {D.WIRE_INS:.2f} mm a side, class 240 polyimide (IEC 60317-47)"),
            num("Oluk doluluk oranı, bakır", "Slot fill, copper", f"{100 * m['fill']:.0f} %", C, f"6 × {A_CU:.2f} mm² / {m['slot']:.1f} mm² oluk", f"6 × {A_CU:.2f} mm² / {m['slot']:.1f} mm² of slot"),
            num("Faz başına seri sarım, paralel yol", "Turns in series a phase, parallel paths", ("24 sarım, 2 yol", "24 turns, 2 paths"), C, "48 iletken seri; her yol bütün katmanlardan ve iki oluktan eşit pay alır", "48 conductors in series; each path takes an equal share of every layer and of both slots"),
            num("Bakır kütlesi, bütün sarım", "Copper mass, whole winding", f"{m['copper_kg']:.2f} kg", C, "144 toka, 6 köprü, 156 kaynak, baralar", "144 pins, 6 jumpers, 156 welds, bars"),
            num("Faz direnci (DC), 20 / 120 °C", "Phase resistance (DC), 20 / 120 °C", f"{m['R20']:.1f} / {m['R120']:.1f} mΩ", C, f"yol {sum(m['path'].values()) / 2000:.2f} m; 58 MS/m, %0,393/K (IEC 60028); baralar ({m['R_bar']:.1f} mΩ) ve kaynaklar hariç",
                f"path {sum(m['path'].values()) / 2000:.2f} m; 58 MS/m, 0.393 %/K (IEC 60028); without the bars ({m['R_bar']:.1f} mΩ) and the welds")]
    if least is not None:
        side = mm("weld end: neighbouring legs")
        wind.append(num("Teller arasında en dar hava, oluk dışında", "Least air between wires outside the slots", f"{least:.2f} mm", C,
                        f"144 tokanın hepsi birbirine karşı ölçüldü; en dar yer taçta iki katmanın kesiştiği nokta, kaynak ucunda yan yana kollar {side:.2f} mm",
                        f"all 144 pins measured against each other; the narrowest is where two layers cross in the crown, legs side by side at the weld end {side:.2f} mm"))
    wind += [num("Akım yoğunluğu, 500 A", "Current density at 500 A", f"{m['J']:.1f} A/mm²", C, "faz akımı iki yola bölünür; kısa süreli tepe", "the phase current splits into two paths; short-time peak"),
             num("Ortalama iletken boyu", "Mean length of a conductor", f"{m['mean']:.0f} mm", C, f"sac paketinin dışında, sargı başlarında kalan pay %{100 * m['ends']:.0f}", f"{100 * m['ends']:.0f} % of it outside the core, in the end windings"),
             num("Büküm iç yarıçapı", "Bend, inside radius", f"{R_EDGE - WI / 2:.2f} mm", A_, "tel eninin bir katı", "one wire width"),
             num("Taç ve kaynak ucu, sac paketinin yüzünden", "Crown and weld end, from the core's face", f"{mm('axial: furthest point of the crown') - HALF if mm('axial: furthest point of the crown') else 0:.1f} / {mm('axial: furthest point of the weld') - HALF if mm('axial: furthest point of the weld') else 0:.1f} mm", C, "")]
    of = {}
    for i, n in enumerate(PIN_NAMES):
        for k in KIND_ID.values():
            L = _info(n + k)["length_mm"]
            of[n + k] = wind + [num("Bu tokanın açılmış boyu", "This pin's unrolled length", f"{L:.1f} mm", C, "eksen çizgisi boyunca; açılıp burulurken değişmez", "along its centre line; the same twisted and straight")]
    pairs = sum(len(w["layers"]) == 2 for w in W.table()["welds"])
    for b in range(BEADS):
        v = _info(f"weld_{b + 1}")
        of[f"weld_{b + 1}"] = [
            num("Kaynak sayısı", "Joints", f"{pairs}", C, "132 toka-toka, 12 köprü, 12 bara", "132 pin to pin, 12 jumpers, 12 bars"),
            num("Eriyik tepesi", "Height of the bead", f"{-v['mesh_info']['lo'][2]:.1f} mm", A_, "bu ölçüde tel için yayımlanan kaynaklarda 2,0 mm", "2.0 mm on published welds of wire this size"),
            num("Akım, 500 A faz akımında", "Current at 500 A phase current", "250 A", C, "iki paralel yol", "two parallel paths"),
            num("Aynı sıradaki kaynakların arası", "Between the joints of one row", f"{mm('weld end: stripped ends of one row') or 0:.1f} mm", C, "çıplak bakırdan çıplak bakıra", "bare copper to bare copper"),
            num("İki faz arasında çıplak bakır", "Bare copper between two phases", f"{min(v['mm'] for n, v in chk.items() if n.startswith('bare metal: phase')) if chk else 0:.1f} mm", C, "havada 4 kV darbeye 3,0 mm yeter (IEC 60664-1); yüzey kirlenmesine karşı çoğu üretici ayrıca kaplar", "3.0 mm of air are enough for a 4 kV impulse (IEC 60664-1); against dirt on the surfaces most makers add a coat")]
    for sp in (5, 7):
        of[f"jumper_{sp}"] = [num("Atladığı oluk", "Slots it spans", f"{sp}", C, "uzun olan kısa olanı dışından sarar", "the long one runs round the short one"),
                              num("Boyu", "Length", f"{_info(f'jumper_{sp}')['length_mm']:.1f} mm", C, "", ""),
                              num("En küçük yarıçapı", "Its smallest radius", f"{mm('bore: smallest') or 0:.2f} mm", C, "delik 74,0 mm", "the bore is 74.0 mm"),
                              num("Yollar arası gerilim farkı", "Voltage difference of the two paths", "0", C, "1..48 bütün alan harmoniklerinde", "for every field harmonic 1..48")]
    of["liner"] = [num("Kalınlık", "Thickness", f"{D.LINER_T:.2f} mm", A_, "aramid / poliimid / aramid lamine", "aramid / polyimide / aramid laminate"),
                   num("Sac paketinden taşma", "Overhang out of the core", f"{D.LINER_OVERHANG:.1f} mm", A_, "her iki uçta; kaçak yolunu uzatır", "at both ends; lengthens the creepage path"),
                   num("Kenarların üst üste binmesi", "Overlap of its edges", "2.7 mm", A_, "oluk ağzında, dişlerin eğiminde", "at the slot opening, in the slope of the tooth tips"),
                   num("Oluk kesitindeki payı", "Its share of the slot", f"{100 * 2 * (D.SLOT_W + D.SLOT_BOTTOM_R - D.SLOT_TOP_R) * D.LINER_T / m['slot']:.0f} %", C, "bu yüzden ince tutulur: ısı da buradan geçer", "the reason to keep it thin: the heat has to pass it too")]
    bar = [num("Sac kalınlığı", "Sheet", f"{BAR_T:.1f} mm", A_, "kaplama her yanda 0,3 mm epoksi", "0.3 mm of epoxy coat a side"),
           num("Bant kesiti", "Section of the band", f"{BAR_T * (PLATE_R[1] - PLATE_R[0]):.0f} mm²", C, f"500 A'de {500 / (BAR_T * (PLATE_R[1] - PLATE_R[0])):.0f} A/mm², telden az", f"{500 / (BAR_T * (PLATE_R[1] - PLATE_R[0])):.0f} A/mm² at 500 A, less than in the wire"),
           num("Cıvata", "Bolt", "M6", A_, "pres somuna, üstten sıkılır", "into a clinch nut, tightened from above"),
           num("En dış noktası", "Furthest point from the axis", f"{mm('bars: largest') or 0:.1f} mm", C, "gövdenin 120 mm yarıçaplı deliğinden kayar", "slides through the housing's bore, radius 120 mm")]
    for q in "uvw":
        of[f"lead_{q}"] = bar
    sec = BAR_T * (STAR_Z[1] - STAR_Z[0])
    of["star_bar"] = [bar[0], num("Kesit", "Section", f"{sec:.1f} mm²", C, f"500 A'de {500 / sec:.0f} A/mm²", f"{500 / sec:.0f} A/mm² at 500 A"),
                      num("Buluşan yol", "Paths that meet here", "6", C, "üç fazın ikişer paralel yolu", "two parallel paths of each phase")]
    n = 0
    for pid in sorted({*of, *TEXTS}):
        f = GEN / f"{pid}.json"
        if not f.exists():
            continue
        j = _info(pid)
        if pid in of:
            j["data"] = of[pid]
        j.update(TEXTS.get(pid, {}))
        f.write_text(json.dumps(j, ensure_ascii=False, indent=1), encoding="utf-8")
        n += 1
    print(f"labelled {n} parts: fill {100 * m['fill']:.1f} %, copper {m['copper_kg']:.3f} kg, R {m['R20']:.2f} / {m['R120']:.2f} mOhm, mean conductor "
          f"{m['mean']:.1f} mm, {m['J']:.1f} A/mm2, least gap {least}")
    return m


GROUPS = dict(pins=build_pins, welds=build_welds, liner=build_liner, jumpers=build_jumpers, leads=build_leads, star=build_star, sensor=build_sensor, prove=prove)

if __name__ == "__main__":
    names = sys.argv[1:] or list(GROUPS)
    for n in names:
        if n != "label":
            print(n, flush=True)
            GROUPS[n]()
    label()
