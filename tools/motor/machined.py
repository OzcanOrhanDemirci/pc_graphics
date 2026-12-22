"""Scene "motor": what comes off a lathe, a mill and a grinder.

    shaft                          threads as real helices, DIN 5480 involute spline, grinding undercuts, tab slots
    sleeve                         the cooling sleeve with its milled helical channel, o-ring grooves and the flange that holds the stator
    end_plate_de, end_plate_nde    balancing discs
    stack_nut, stack_washer        M45x1.5 nut and its tab washer
    resolver_nut, resolver_washer  M24x1.5 likewise

Run alone: python tools/motor/machined.py [part ...]

The first half of the file is the workshop bought.py uses too: solids are built from analytic pieces (a turned outline,
a thread's helicoid, an outline sunk along a profile) and cut with Manifold; every vertex carries the exact normal of
the surface it came from and every triangle the face it belongs to, through all the cuts.
"""
import json
import sys
from math import acos, asin, atan, atan2, ceil, cos, degrees, hypot, pi, radians, sin, sqrt, tan

import manifold3d as mf
import numpy as np

import dims as D
import lamination as LAM
from cores import A_ALU, A_STEEL, E_ALU, PACK_FIT, comma, coolant_path, core_in_sleeve, num, peak_torque, thousands
from pmesh import (AL_WROUGHT, BLACK_OXIDE, BORED, COATED, CUT_EDGE, DRILLED, FACE_MILLED, GEN, GROUND, PLAIN, ROLLED_THREAD,
                   STEEL, TURNED, Part, load, rot_z)

RHO_STEEL, RHO_ALU = 7.85, 2.70


# ================================================================================================ the workshop
class Finish:
    """How a surface was made. on(part, dr, dz) gives the face id for a stretch of a turned outline running in that
    direction: the lathe's marks need to know whether the tool went along the axis, across it or down a cone."""

    def __init__(self, material, process, *params, origin=(0, 0, 0), axis=(0, 0, 1), xdir=(1, 0, 0)):
        self.material, self.process, self.params = material, process, params
        self.origin, self.axis, self.xdir = origin, axis, xdir

    def on(self, part, dr=0.0, dz=1.0):
        p = tuple(self.params)
        if self.process in (TURNED, BORED):
            L = hypot(dr, dz) or 1.0
            a, b = round(dz / L, 3), round(dr / L, 3)
            if a < 0 or (a == 0 and b < 0):
                a, b = -a, -b
            mode = 0 if b == 0 else (1 if a == 0 else 2)
            p = (*p[:3], float(mode), a, b) if mode == 2 else (*p[:3], float(mode))
        key = (self.material, self.process, p, tuple(self.origin), tuple(self.axis), tuple(self.xdir))
        bag = part.__dict__.setdefault("_finish", {})
        if key not in bag:
            bag[key] = part.face(self.material, self.process, origin=self.origin, axis=self.axis, xdir=self.xdir, params=p)
        return bag[key]


FACE_OF = {}                  # Manifold's id of a run of triangles -> the part's face it belongs to


def solid(V, N, T, F):
    """Triangles with exact vertex normals and a face id each, closed by position -> a Manifold."""
    V, N, T, F = np.asarray(V, float), np.asarray(N, float), np.asarray(T, np.int64), np.asarray(F, np.int64)
    key = np.round(V * 1e7).astype(np.int64)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    rep = first[inv.ravel()]
    R = rep[T]
    ok = (R[:, 0] != R[:, 1]) & (R[:, 1] != R[:, 2]) & (R[:, 2] != R[:, 0])
    T, F = T[ok], F[ok]
    o = np.argsort(F, kind="stable")
    T, F = T[o], F[o]
    faces, start = np.unique(F, return_index=True)
    first_id = mf.Manifold.reserve_ids(len(faces))
    ids = np.arange(first_id, first_id + len(faces), dtype=np.uint32)
    FACE_OF.update(zip(ids.tolist(), faces.tolist()))
    k = np.arange(len(V))
    d = rep != k
    mesh = mf.Mesh64(np.c_[V, N], T.astype(np.uint64), merge_from_vert=k[d].astype(np.uint64),
                     merge_to_vert=rep[d].astype(np.uint64), run_index=(np.r_[start, len(T)] * 3).astype(np.uint64),
                     run_original_id=ids, run_flags=np.full(len(faces), 2, np.uint8))
    m = mf.Manifold(mesh)
    assert m.status() == mf.Error.NoError, m.status()
    assert m.volume() > 0, ("inside out", m.volume())
    return m


def emit(part, m, keep=None):
    """Writes a Manifold's triangles into the part, face by face; the solid itself is kept for the fits' check."""
    assert m.status() == mf.Error.NoError, m.status()
    part.__dict__.setdefault("bodies", []).append(m)
    g = m.to_mesh64()
    P, T = np.asarray(g.vert_properties), np.asarray(g.tri_verts).astype(np.int64)
    P = np.c_[P[:, :3].astype(np.float32).astype(float), P[:, 3:6]]      # judged as the file will hold them
    ri = np.asarray(g.run_index).astype(np.int64) // 3
    by = {}
    for k, oid in enumerate(np.asarray(g.run_original_id).tolist()):
        by.setdefault(FACE_OF[oid], []).append(T[ri[k]:ri[k + 1]])
    for f, ts in sorted(by.items()):
        t = np.concatenate(ts)
        a, b, c = P[t[:, 0], :3], P[t[:, 1], :3], P[t[:, 2], :3]
        g = np.cross(b - a, c - a)
        A = np.linalg.norm(g, axis=1)
        wide = A / np.maximum(np.maximum(np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1)), 1e-12)
        s = np.einsum("ij,ij->i", g, P[t[:, 0], 3:6] + P[t[:, 1], 3:6] + P[t[:, 2], 3:6])
        # a cut leaves needles a few nanometres wide whose own direction is noise: those that point the wrong way go
        t = t[(A > 1e-10) & ~((s <= 0) & (wide < 1e-3))]
        if len(t) == 0:
            continue
        u, inv = np.unique(t, return_inverse=True)
        n = P[u, 3:6]
        n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
        part.add(P[u, :3], n, inv.reshape(-1, 3), f)
    return part


def orient(V, N, T):
    """Turns each triangle so that it agrees with its normals."""
    g = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
    s = np.einsum("ij,ij->i", g, N[T[:, 0]] + N[T[:, 1]] + N[T[:, 2]]) < 0
    return np.where(s[:, None], T[:, ::-1], T)


def divisions(r, tol=0.003, least=48):
    """Even number of chords round a circle of radius r."""
    return max(least, 2 * int(ceil(pi / (2 * acos(1 - tol / r)))))


# ------------------------------------------------------------------------------------------------ turned outlines
class R:                                      # corner treatments of an outline
    def __init__(self, r, finish=None): self.r, self.finish = r, finish


class C:
    def __init__(self, c, finish=None): self.c, self.finish = c, finish


def outline(corners, closed=True, tol=0.0015):
    """corners: (r, z, treatment, finish of the stretch that leaves this corner). Treatment: None, R(radius), C(leg).
    Returns the stretches [(points, normals, finish, (dr, dz))]; the outside is on the left of the walk: the outer
    surface is walked towards -z."""
    P = np.array([[c[0], c[1]] for c in corners], float)
    k = len(P)
    ends = {}
    pieces = []
    # radii that would run into each other on a short stretch share it
    need = np.zeros(k)
    for i, (_, _, tr, _) in enumerate(corners):
        if tr is None or (not closed and i in (0, k - 1)):
            continue
        a, b = P[i - 1] - P[i], P[(i + 1) % k] - P[i]
        half = 0.5 * acos(np.clip(a @ b / np.linalg.norm(a) / np.linalg.norm(b), -1, 1))
        need[i] = tr.c if isinstance(tr, C) else tr.r / tan(half)
    share = np.ones(k)
    for i in range(k):
        j = (i + 1) % k
        L, t = np.linalg.norm(P[j] - P[i]), need[i] + need[j]
        if t > L > 0:
            for q in (i, j):
                if isinstance(corners[q][2], R):
                    fixed = need[i] + need[j] - need[q] if not isinstance(corners[i + j - q if i + j - q < k else 0][2], R) else 0.0
                    share[q] = min(share[q], 0.998 * (L - fixed) / (t - fixed))
    corners = [(r, z, R(tr.r * share[i], tr.finish) if isinstance(tr, R) and share[i] < 1 else tr, fin) for i, (r, z, tr, fin) in enumerate(corners)]
    for i, (r, z, tr, fin) in enumerate(corners):
        p = P[i]
        if tr is None or (not closed and i in (0, k - 1)):
            ends[i] = (p, p, None)
            continue
        a, b = P[i - 1] - p, P[(i + 1) % k] - p
        la, lb = np.linalg.norm(a), np.linalg.norm(b)
        a, b = a / la, b / lb
        if isinstance(tr, C):
            q0, q1 = p + a * tr.c, p + b * tr.c
            assert tr.c < la + 1e-9 and tr.c < lb + 1e-9, ("chamfer too long", corners[i][:2], tr.c, la, lb)
            d = (q1 - q0) / np.linalg.norm(q1 - q0)
            n = np.array([-d[1], d[0]])
            ends[i] = (q0, q1, (np.stack([q0, q1]), np.stack([n, n]), tr.finish or fin, tuple(d)))
        else:
            half = 0.5 * acos(np.clip(a @ b, -1, 1))
            t = tr.r / tan(half)
            assert t < la + 1e-9 and t < lb + 1e-9, ("radius too long", corners[i][:2], tr.r, t, la, lb)
            q0, q1 = p + a * t, p + b * t
            m = (a + b) / np.linalg.norm(a + b)
            c = p + m * tr.r / sin(half)
            a0 = atan2(q0[1] - c[1], q0[0] - c[0])
            sweep = (atan2(q1[1] - c[1], q1[0] - c[0]) - a0 + pi) % (2 * pi) - pi
            n = max(2, int(ceil(abs(sweep) / (2 * acos(max(1 - tol / tr.r, 0.5))))))
            th = a0 + np.linspace(0, sweep, n + 1)
            pts = c + tr.r * np.stack([np.cos(th), np.sin(th)], 1)
            pts[0], pts[-1] = q0, q1
            nn = (pts - c) / tr.r
            if sweep > 0:                               # the walk turns left: a hollow corner, its normal points in
                nn = -nn
            d = (q1 - q0) / np.linalg.norm(q1 - q0)
            ends[i] = (q0, q1, (pts, nn, tr.finish or fin, tuple(d)))
    for i in range(k):
        if ends[i][2] is not None:
            pieces.append(ends[i][2])
        if i == k - 1 and not closed:
            break
        j = (i + 1) % k
        p, q = ends[i][1], ends[j][0]
        L = np.linalg.norm(q - p)
        if L < 1e-9 or corners[i][3] is None:
            continue
        d = (q - p) / L
        n = np.array([-d[1], d[0]])
        pieces.append((np.stack([p, q]), np.stack([n, n]), corners[i][3], tuple(d)))
    return pieces


def turn(part, pieces, m, phase=0.0, soup=False):
    """Revolves an outline's stretches about z with m chords. soup=True returns (V, N, T, F) instead of a solid."""
    th = phase + np.linspace(0, 2 * pi, m, endpoint=False)
    c, s = np.cos(th), np.sin(th)
    VV, NN, TT, FF, base = [], [], [], [], 0
    for pts, nn, fin, (dr, dz) in pieces:
        k = len(pts)
        V = np.stack([np.outer(c, pts[:, 0]), np.outer(s, pts[:, 0]), np.tile(pts[:, 1], (m, 1))], 2).reshape(-1, 3)
        N = np.stack([np.outer(c, nn[:, 0]), np.outer(s, nn[:, 0]), np.tile(nn[:, 1], (m, 1))], 2).reshape(-1, 3)
        i, j = np.meshgrid(np.arange(m), np.arange(k - 1), indexing="ij")
        a, b = (i * k + j).ravel(), (((i + 1) % m) * k + j).ravel()
        T = np.concatenate([np.stack([a, b, b + 1], 1), np.stack([a, b + 1, a + 1], 1)])
        T = orient(V, N, T)
        f = fin if isinstance(fin, (int, np.integer)) else fin.on(part, dr, dz)
        VV.append(V), NN.append(N), TT.append(T + base), FF.append(np.full(len(T), f))
        base += len(V)
    out = np.concatenate(VV), np.concatenate(NN), np.concatenate(TT), np.concatenate(FF)
    return out if soup else solid(*out)


def bar(part, r, z0, z1, f, m, r_in=0.0):
    """A plain cylinder or tube, for cutters."""
    c = [(r, z1, None, f), (r, z0, None, f), (r_in, z0, None, f if r_in > 0 else None), (r_in, z1, None, f)]
    return turn(part, outline(c), m)


# ------------------------------------------------------------------------------------------------ outlines sunk along z
class Shape:
    """A closed smooth outline: points, unit outward normals, counter-clockwise."""

    def __init__(self, p, n):
        self.p, self.n = np.asarray(p, float), np.asarray(n, float)

    @staticmethod
    def circle(r, x=0.0, y=0.0, tol=0.002, least=32):
        m = divisions(r, tol, least)
        t = np.linspace(0, 2 * pi, m, endpoint=False)
        n = np.stack([np.cos(t), np.sin(t)], 1)
        return Shape(n * r + [x, y], n)

    @staticmethod
    def rounded(points, radii, tol=0.0015):
        """A polygon (counter-clockwise corners) with rounded corners."""
        P = np.asarray(points, float)
        k = len(P)
        radii = np.broadcast_to(radii, (k,))
        pp, nn = [], []
        for i in range(k):
            p, a, b = P[i], P[i - 1] - P[i], P[(i + 1) % k] - P[i]
            a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
            half = 0.5 * acos(np.clip(a @ b, -1, 1))
            r = radii[i]
            t = r / tan(half)
            c = p + (a + b) / np.linalg.norm(a + b) * r / sin(half)
            q0, q1 = p + a * t, p + b * t
            a0 = atan2(q0[1] - c[1], q0[0] - c[0])
            sw = (atan2(q1[1] - c[1], q1[0] - c[0]) - a0 + pi) % (2 * pi) - pi
            n = max(2, int(ceil(abs(sw) / (2 * acos(max(1 - tol / r, 0.5))))))
            th = a0 + np.linspace(0, sw, n + 1)
            u = np.stack([np.cos(th), np.sin(th)], 1)
            pp.append(c + r * u)
            nn.append(u if sw > 0 else -u)
        return Shape(np.concatenate(pp), np.concatenate(nn))

    @staticmethod
    def of(polygon):
        """From a shapely polygon whose corners are all rounded finely."""
        from shapely.geometry.polygon import orient as so
        p = np.asarray(so(polygon, 1.0).exterior.coords)[:-1]
        keep, last = [], None                           # the rounding leaves points a hair apart: one of them is enough
        for q in p:
            if last is None or abs(q - last).max() > 4e-3:
                keep.append(q)
                last = q
        if len(keep) > 3 and abs(keep[0] - keep[-1]).max() <= 4e-3:
            keep.pop()
        p = np.array(keep)
        e = np.roll(p, -1, 0) - p
        L = np.linalg.norm(e, axis=1)
        p, e, L = p[L > 1e-7], e[L > 1e-7], L[L > 1e-7]
        n = np.stack([e[:, 1], -e[:, 0]], 1) / L[:, None]
        n = n + np.roll(n, 1, 0)
        return Shape(p, n / np.linalg.norm(n, axis=1, keepdims=True))

    def fit_for(self, offsets):
        """The same outline with the points merged that would pass each other when it is offset by one of `offsets`."""
        p, n = self.p, self.n
        for _ in range(400):
            e = np.roll(p, -1, 0) - p
            bad = np.zeros(len(p), bool)
            for d in offsets:
                q = p + n * d
                g = np.roll(q, -1, 0) - q
                bad |= (np.einsum("ij,ij->i", e, g) <= 0) | (np.hypot(*g.T) < 5e-4)
            if not bad.any():
                break
            i = int(np.nonzero(bad)[0][0])
            j = (i + 1) % len(p)
            m = n[i] + n[j]
            p, n = p.copy(), n.copy()
            p[i], n[i] = 0.5 * (p[i] + p[j]), m / np.linalg.norm(m)
            p, n = np.delete(p, j, 0), np.delete(n, j, 0)
        return Shape(p, n)

    def moved(self, x=0.0, y=0.0, deg=0.0):
        c, s = cos(radians(deg)), sin(radians(deg))
        M = np.array([[c, -s], [s, c]])
        return Shape(self.p @ M.T + [x, y], self.n @ M.T)


def sink(shape, levels, f_floor, f_top=None):
    """A solid between offsets of an outline: levels = [(offset, z, face)], each joined to the next by a ruled strip that
    belongs to the first one's face; an offset is measured along the outline's normals. Consecutive levels of one fillet
    can pass 'smooth' normals: (offset, z, face, (nd, nz)) with the normal's outward and axial share at that level. A face
    may be a function of the shape that gives one for every stretch of the outline, where the cutter's way needs its own."""
    shape = shape.fit_for(sorted({float(q[0]) for q in levels}))
    k = len(shape.p)
    VV, NN, TT, FF, base = [], [], [], [], 0
    i = np.arange(k)
    j = (i + 1) % k
    up = levels[-1][1] > levels[0][1]
    for a, b in zip(levels[:-1], levels[1:]):
        d = np.array([b[0] - a[0], b[1] - a[1]], float)
        L = np.linalg.norm(d)
        if L < 1e-12:
            continue
        d /= L
        flat = (d[1], -d[0]) if up else (-d[1], d[0])
        na = a[3] if len(a) > 3 and a[3] is not None else flat
        nb = b[3] if len(b) > 3 and b[3] is not None and len(a) > 3 and a[3] is not None else flat
        V = np.concatenate([np.c_[shape.p + shape.n * q[0], np.full(k, q[1])] for q in (a, b)])
        N = np.concatenate([np.c_[shape.n * q[0], np.full(k, q[1])] for q in (na, nb)])
        N /= np.linalg.norm(N, axis=1, keepdims=True)
        T = np.concatenate([np.stack([i, j, j + k], 1), np.stack([i, j + k, i + k], 1)])
        f = a[2](shape) if callable(a[2]) else np.full(k, a[2])
        VV.append(V), NN.append(N), TT.append(orient(V, N, T) + base), FF.append(np.tile(f, 2))
        base += 2 * k
    for q, f, last in ((levels[0], f_top if f_top is not None else f_floor, False), (levels[-1], f_floor, True)):
        p = shape.p + shape.n * q[0]
        tri = np.asarray(mf.triangulate([p]), np.int64)
        nz = 1.0 if (up == last) else -1.0
        V, N = np.c_[p, np.full(k, q[1])], np.tile([0, 0, nz], (k, 1))
        VV.append(V), NN.append(N), TT.append(orient(V, N, tri) + base), FF.append(np.full(len(tri), f))
        base += k
    return solid(np.concatenate(VV), np.concatenate(NN), np.concatenate(TT), np.concatenate(FF))


def fillet_levels(offset, z, r, f, steps=6, inward=True):
    """Levels of a floor fillet of radius r that ends on the floor z: the wall stands at `offset` above it (cutting
    downwards, from +z to the floor)."""
    t = np.linspace(0, pi / 2, steps + 1)
    return [(offset - r * (1 - cos(a)), z + r * (1 - sin(a)), f, (cos(a), -sin(a))) for a in t]


def edge_break(pts, n1, n2, c, face, closed=False):
    """The cutter that breaks an edge: pts along the edge, n1 and n2 the outward normals of the two surfaces that meet
    there, c the chamfer's leg on each. Its flat face joins the two lines c away from the edge."""
    p, n1, n2 = np.asarray(pts, float), np.asarray(n1, float), np.asarray(n2, float)
    k = len(p)
    tan_ = np.roll(p, -1, 0) - np.roll(p, 1, 0) if closed else np.gradient(p, axis=0)
    tan_ /= np.linalg.norm(tan_, axis=1, keepdims=True)
    # directions inside each surface, away from the edge, into the material
    t1 = np.cross(n1, tan_)
    t1 *= -np.sign(np.einsum("ij,ij->i", t1, n2))[:, None]
    t2 = np.cross(n2, tan_)
    t2 *= -np.sign(np.einsum("ij,ij->i", t2, n1))[:, None]
    t1 /= np.linalg.norm(t1, axis=1, keepdims=True)
    t2 /= np.linalg.norm(t2, axis=1, keepdims=True)
    e = 0.6 * c
    a, b = p + c * t1, p + c * t2
    d = p + 2 * c * (n1 + n2)
    nf = np.cross(b - a, tan_)
    nf *= -np.sign(np.einsum("ij,ij->i", nf, n1 + n2))[:, None]          # of the cutter, pointing into the material
    nf /= np.linalg.norm(nf, axis=1, keepdims=True)
    u = (a - b) / np.linalg.norm(a - b, axis=1, keepdims=True)
    A, B = a + u * e, b - u * e
    ring = np.stack([A, B, d], 1)                                        # a triangle along the edge
    m = k if closed else k - 1
    VV, NN, TT, base = [], [], [], 0
    for s in range(3):
        q0, q1 = ring[:, s], ring[:, (s + 1) % 3]
        nn = np.cross(q1 - q0, tan_)
        ln = np.linalg.norm(nn, axis=1, keepdims=True)
        nn = nn / ln
        mid = ring.mean(1)
        nn *= np.sign(np.einsum("ij,ij->i", nn, 0.5 * (q0 + q1) - mid))[:, None]
        V = np.stack([q0, q1], 1).reshape(-1, 3)
        N = np.repeat(nf if s == 0 else nn, 2, 0)
        i = np.arange(m)
        j = (i + 1) % k
        T = np.concatenate([np.stack([2 * i, 2 * i + 1, 2 * j + 1], 1), np.stack([2 * i, 2 * j + 1, 2 * j], 1)])
        VV.append(V), NN.append(N), TT.append(orient(V, N, T) + base)
        base += 2 * k
    if not closed:
        for i, sg in ((0, -1.0), (k - 1, 1.0)):
            V, N = ring[i], np.tile(tan_[i] * sg, (3, 1))
            VV.append(V), NN.append(N), TT.append(orient(V, N, np.array([[0, 1, 2]])) + base)
            base += 3
    T = np.concatenate(TT)
    return solid(np.concatenate(VV), np.concatenate(NN), T, np.full(len(T), face))


# ------------------------------------------------------------------------------------------------ threads
def thread_profile(d, P, crest_over=0.05, internal=False, root=6):
    """One pitch of a 60 degree ISO thread's axial section, from the middle of a groove to the next: (z, r) points and
    their (nz, nr) normals, in smooth stretches. The flanks run on past the major diameter by crest_over * P, so that
    the turned blank (or the hole) makes the crests, as in the workshop."""
    H = sqrt(3) / 2 * P
    r2 = d / 2 - 0.375 * H                             # pitch line
    t30 = tan(radians(30))
    if not internal:
        rho = H / 6                                    # ISO 68-1 / 965-1: root rounded to H/6 at most, d3 = d - 1.22687 P
        r3 = d / 2 - 1.226869 * P / 2
        ca = np.linspace(-60, 60, 2 * root + 1)
        a = np.radians(ca)
        arc = np.stack([rho * np.sin(a), r3 + rho - rho * np.cos(a)], 1)
        narc = np.stack([-np.sin(a), np.cos(a)], 1)
        top = d / 2 + crest_over * P
        zf = P / 4 + (top - r2) * t30                  # half the groove's width up there
        right = np.array([arc[-1], [zf, top]])
        left = np.array([[-zf, top], arc[0]])
        nr, nl = np.array([-cos(radians(30)), 0.5]), np.array([cos(radians(30)), 0.5])
        flat = np.array([[zf, top], [P - zf, top]])
        return [(left, np.tile(nl, (2, 1)), "flank"), (arc, narc, "root"), (right, np.tile(nr, (2, 1)), "flank"),
                (flat, np.tile([0, 1.0], (2, 1)), "crest")]
    raise NotImplementedError


def helicoid(d, P, z0, z1, m, face, crest_over=0.05, right_hand=True):
    """A long threaded rod {r < thread(z, theta)} over z0..z1 as a solid; its ends are blunt and meant to lie outside
    whatever it is cut with."""
    prof = thread_profile(d, P, crest_over)
    zp, rp, nz, nr = [], [], [], []
    for pts, nn, _ in prof:
        zp.append(pts[:, 0]), rp.append(pts[:, 1]), nz.append(nn[:, 0]), nr.append(nn[:, 1])
    J = sum(len(q) for q in zp)
    zp, rp, nz, nr = map(np.concatenate, (zp, rp, nz, nr))
    K = int(ceil((z1 - z0) / P)) + 5
    core = rp.min() - 0.3 * P
    Z = (zp[None, :] + P * np.arange(-2, K - 2)[:, None]).ravel() + z0
    Rr, Nz, Nr = np.tile(rp, K), np.tile(nz, K), np.tile(nr, K)
    th = np.linspace(0, 2 * pi, m + 1)
    lead = (P if right_hand else -P) / (2 * pi)
    c, s = np.cos(th), np.sin(th)
    c[-1], s[-1] = c[0], s[0]
    zz = Z[None, :] + lead * th[:, None] - (0 if right_hand else -P)
    lo, hi = zz <= z0, zz >= z1
    rr = np.where(lo | hi, core, Rr[None, :])
    zz = np.clip(zz, z0, z1)
    # exact normal of the helicoid: d/dtheta x d/ds with s along the section
    tr, tz = -Nz, Nr                                   # the section's direction from its normal: along (dz, dr) = (Nr, -Nz)
    nx = rr * c[:, None] * tz[None, :] - lead * tr[None, :] * s[:, None]
    ny = rr * s[:, None] * tz[None, :] + lead * tr[None, :] * c[:, None]
    nw = -rr * tr[None, :]
    N = np.stack([nx, ny, nw], 2)
    L = np.linalg.norm(N, axis=2, keepdims=True)
    N = N / np.where(L > 0, L, 1)
    N = np.where((lo | hi)[..., None], np.stack([np.tile(c[:, None], (1, len(Z))), np.tile(s[:, None], (1, len(Z))), 0 * zz], 2), N)
    V = np.stack([rr * c[:, None], rr * s[:, None], zz], 2)
    n = len(Z)
    i, j = np.meshgrid(np.arange(m), np.arange(n - 1), indexing="ij")
    a = (i * n + j).ravel()
    T = np.concatenate([np.stack([a, a + n, a + n + 1], 1), np.stack([a, a + n + 1, a + 1], 1)])
    VV, NN = V.reshape(-1, 3), N.reshape(-1, 3)
    # the two blunt ends: discs at z0 and z1 on the core's circle
    TT, FF = [T], [np.full(len(T), face)]
    for zc, sg in ((z0, -1.0), (z1, 1.0)):
        b = len(VV)
        ring = np.stack([core * c[:-1], core * s[:-1], np.full(m, zc)], 1)
        VV = np.concatenate([VV, ring, [[0, 0, zc]]])
        NN = np.concatenate([NN, np.tile([0, 0, sg], (m + 1, 1))])
        q = np.arange(m)
        t = np.stack([q, (q + 1) % m, np.full(m, m)], 1)
        TT.append((t if sg > 0 else t[:, ::-1]) + b), FF.append(np.full(m, face))
    return solid(VV, NN, np.concatenate(TT), np.concatenate(FF))


def thread_cutter(part, d, P, z0, z1, m, face, right_hand=True):
    """What the threading tool takes away round a blank between z0 and z1 (both outside the threaded length or in an
    undercut)."""
    rod = helicoid(d, P, z0 - 2 * P, z1 + 2 * P, m, face, right_hand=right_hand)
    tube = bar(part, d / 2 + 2 * P, z0, z1, face, m, r_in=d / 2 - 0.75 * P)
    return tube - rod


# ------------------------------------------------------------------------------------------------ the involute spline
def spline_numbers():
    """DIN 5480 W30 x 1.25 x 30 x 22 x 8f, cold rolled: the reference diameter 30 is not the tip's. The root fillet is as
    large as the hub's tips (diameter 27.5) leave room for."""
    dB, mod, z, al = 30.0, 1.25, 22, radians(30)
    xm = (dB - mod * z - 1.1 * mod) / 2                # addendum modification x * m
    return dict(dB=dB, m=mod, z=z, alpha=al, xm=xm, d=mod * z, db=mod * z * cos(al), da=mod * z + 2 * xm + 0.9 * mod,
                df=mod * z + 2 * xm - 2 * 0.65 * mod, rho=0.40, s=mod * pi / 2 + 2 * xm * tan(al), allow=0.030)


def spline_outline(tip_r=0.15, n_flank=14):
    """One period and the whole outline: (points, normals), counter-clockwise, exact involute flanks, rounded tips, a
    root fillet tangent to flank and root circle."""
    q = spline_numbers()
    rb, ra, rf, r = q["db"] / 2, q["da"] / 2, q["df"] / 2, q["d"] / 2
    inv = lambda a: tan(a) - a
    s = q["s"] - q["allow"]
    half0 = s / (2 * r) + inv(q["alpha"])              # half the tooth's angle on the base circle

    def flank(rad):                                    # right-hand flank (theta > 0 side) at a radius: point, normal
        a = acos(rb / rad)
        th = half0 - inv(a)
        p = np.array([rad * cos(th), rad * sin(th)])
        n_dir = th - a + pi / 2                        # the normal is tangent to the base circle
        return p, np.array([cos(n_dir), sin(n_dir)])

    def solve(f, lo, hi):
        flo = f(lo)
        for _ in range(80):
            mid = 0.5 * (lo + hi)
            if (f(mid) > 0) == (flo > 0):
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi)
    # tip rounding: a circle inside the tooth touching flank and tip circle
    g = lambda rad: np.linalg.norm(flank(rad)[0] - tip_r * flank(rad)[1]) - (ra - tip_r)
    rt = solve(g, rf + 0.3, ra)
    pt, nt = flank(rt)
    ct = pt - tip_r * nt
    # root fillet: a circle in the space touching flank and root circle
    rho = q["rho"]
    h = lambda rad: np.linalg.norm(flank(rad)[0] + rho * flank(rad)[1]) - (rf + rho)
    lo = max(rb + 1e-4, rf + 1e-3)
    rr = solve(h, lo, ra - 0.05)
    pr, nr = flank(rr)
    cr = pr + rho * nr
    ang = lambda v: atan2(v[1], v[0])
    P, N = [], []
    # from the tooth's middle outwards over the right half (theta >= 0), then mirrored
    a_tip = ang(ct)
    for t in np.linspace(0, a_tip, 5)[:-1]:
        P.append([ra * cos(t), ra * sin(t)]), N.append([cos(t), sin(t)])
    a1 = ang(nt)
    for t in np.linspace(a_tip, a1, 7)[:-1]:
        u = np.array([cos(t), sin(t)])
        P.append(ct + tip_r * u), N.append(u)
    for rad in np.linspace(rt, rr, n_flank)[:-1]:
        p, n = flank(rad)
        P.append(p), N.append(n)
    a0, a2 = ang(-nr), ang(-cr / np.linalg.norm(cr))
    sw = (a2 - a0 + pi) % (2 * pi) - pi
    for t in a0 + np.linspace(0, sw, 11):
        u = np.array([cos(t), sin(t)])
        P.append(cr + rho * u), N.append(-u)
    a_root = ang(cr)
    step = pi / q["z"]
    if step - a_root > 1e-6:
        for t in np.linspace(a_root, step, 4)[1:]:
            P.append([rf * cos(t), rf * sin(t)]), N.append([cos(t), sin(t)])
    P, N = np.array(P), np.array(N)
    assert a_root <= step + 1e-9, "root fillets overlap"
    left = P[::-1] * [1, -1], N[::-1] * [1, -1]
    one_p, one_n = np.concatenate([left[0][:-1], P[:-1]]), np.concatenate([left[1][:-1], N[:-1]])
    allp, alln = [], []
    for k in range(q["z"]):
        c, s_ = cos(2 * step * k), sin(2 * step * k)
        M = np.array([[c, -s_], [s_, c]])
        allp.append(one_p @ M.T), alln.append(one_n @ M.T)
    return np.concatenate(allp), np.concatenate(alln), dict(form_r=rr, tip_r=rt, **q)


def check_spline():
    """The flank's tooth thickness measured back at the pitch circle, and the over-pins size an inspector would take."""
    P, N, q = spline_outline()
    r = q["d"] / 2
    ang = np.degrees(np.arctan2(P[:, 1], P[:, 0]))
    rad = np.hypot(*P.T)
    one = (abs(ang) < 180 / q["z"]) & (ang > 0)
    o = np.argsort(rad[one])
    th = np.interp(r, rad[one][o], ang[one][o])
    s = 2 * radians(th) * r
    # measurement over pins DM = 2.5 mm on 22 teeth (even): two pins opposite each other
    dm = 2.5
    a, target = 0.6, (q["s"] - q["allow"]) / q["d"] + tan(q["alpha"]) - q["alpha"] + dm / q["db"] - pi / q["z"]
    for _ in range(60):
        a -= (tan(a) - a - target) / tan(a) ** 2
    return dict(tooth_mm=s, want=q["s"] - q["allow"], over_pins=q["db"] / cos(a) + dm, pin=dm)


# ================================================================================================ the shaft
SHAFT_DIV = 192               # chords round the shaft: 0.004 mm at its thickest


def station(what):
    for z0, z1, d, name in D.SHAFT:
        if what in name:
            return z0, z1, d
    raise KeyError(what)


def slot_tool(width, r_floor, z_open, z_mid, fins, r_top, corner=0.3):
    """An end-milled slot along the shaft on its +y side: from z_open (outside the shaft) to a round end centred at
    z_mid, floor at r_floor. fins: the faces of wall and floor."""
    w = width / 2
    sg = 1 if z_mid > z_open else -1
    L = abs(z_mid - z_open)
    shp = Shape.rounded([(w, 0), (w, L + w), (-w, L + w), (-w, 0)], [0.4, w - 1e-4, w - 1e-4, 0.4])
    wall, floor = fins
    lv = [(0.0, r_top, wall), *fillet_levels(0.0, r_floor, corner, wall, 5)]
    m = sink(shp, lv, floor)
    # local (x, along, up) -> machine: x -> x, up -> y, along -> z (sg)
    M = np.array([[1.0 if sg < 0 else -1.0, 0, 0, 0], [0, 0, 1, 0], [0, sg, 0, z_open]])
    if np.linalg.det(M[:, :3]) < 0:
        M[0, 0] *= -1
    return m.transform(M)


def slot_edge(w, r, z_mid, z_from, face, c=0.2):
    """Breaks the rim of a slot (half width w, round end centred at z_mid) where it runs out on the seat of radius r."""
    up = z_mid > z_from
    t = np.linspace(0, pi, 41)
    x, z = w * np.cos(t), z_mid + (1 if up else -1) * w * np.sin(t)
    nx, nz = -np.cos(t), -(1 if up else -1) * np.sin(t)
    if (up and z_from < z_mid) or (not up and z_from > z_mid):
        x, z = np.r_[w, x, -w], np.r_[z_from, z, z_from]
        nx, nz = np.r_[-1, nx, 1], np.r_[0, nz, 0]
    else:                                              # only the part of the round end that lies on this seat
        keep = (z > z_from) if up else (z < z_from)
        x, z, nx, nz = x[keep], z[keep], nx[keep], nz[keep]
    y = np.sqrt(r * r - x * x)
    pts = np.stack([x, y, z], 1)
    return edge_break(pts, np.stack([x / r, y / r, 0 * x], 1), np.stack([nx, 0 * nx, nz], 1), c, face)


TAB_SLOT = dict(stack=dict(width=7.0, depth=3.0), resolver=dict(width=5.0, depth=2.5))      # both on +y: milled in one setting


def shaft():
    p = Part("shaft", tr="Mil", en="Shaft")
    T = Finish(STEEL, TURNED, 0.12, 0.8, 1.6)                   # finish turning
    Tf = Finish(STEEL, TURNED, 0.10, 0.4, 1.6)                  # faces, grooves
    Gs = Finish(STEEL, GROUND, 0.0, 0.4, 6.0)                   # bearing seats
    Gp = Finish(STEEL, GROUND, 0.0, 0.25, 3.0)                  # seal surface: plunge ground, no lead
    Gl = Finish(STEEL, GROUND, 0.0, 0.8, 8.0)                   # lamination seat
    B = Finish(STEEL, DRILLED, 0.15, 3.2)
    K = Finish(STEEL, TURNED, 0.05, 0.4, 0.8)                   # centres
    H = Finish(BLACK_OXIDE, TURNED, 0.15, 0.8, 3.2)             # turned before hardening and not touched since: its dark skin
    st = {n: station(n) for n in ("M24", "resolver rotor", "relief", "30 k5", "M45", "lamination seat", "stack shoulder", "35 k5", "seal", "runout", "DIN 5480")}
    z = {k: v[:2] for k, v in st.items()}
    rad = {k: v[2] / 2 for k, v in st.items()}
    q = spline_numbers()
    rg = min(rad["runout"], q["df"] / 2 - 0.2)                  # the relief must lie under the spline's root
    sh_n = [s for s in D.SHAFT if s[3] == "bearing shoulder"]
    r36, r42 = sh_n[0][2] / 2, sh_n[1][2] / 2
    zl, ze = z["M24"][0], z["DIN 5480"][1]
    rb = D.SHAFT_BORE / 2
    g24, g45 = (24 - 2.3) / 2, (45 - 2.3) / 2                   # DIN 76-1, P 1.5: groove 2.3 under the thread
    c = []
    # from the drive end down the outside
    c += [(q["da"] / 2, ze, C(1.6), T), (q["da"] / 2, z["DIN 5480"][0], None, Tf),
          (rg, z["DIN 5480"][0] - (q["da"] / 2 - rg) * tan(radians(30)), R(0.8), Tf),
          (rg, z["runout"][0], R(1.0), Tf)]
    rs = rad["seal"]
    c += [(rs - 1.25, z["seal"][1], C(0.3), T), (rs, z["seal"][1] - 1.25 / tan(radians(20)), R(1.5), Gp)]
    r35 = rad["35 k5"]
    c += [(rs, z["35 k5"][1], None, Tf), (r35, z["35 k5"][1] - 0.6, None, Gs)]
    zd = z["35 k5"][0]                                          # DIN 509 F0.8 x 0.3: 15 degrees down, 0.3 deep, 0.2 into the shoulder
    c += [(r35, zd + 2.5, None, Tf), (r35 - 0.3, zd + 2.5 - 0.3 / tan(radians(15)), R(0.8), Tf), (r35 - 0.3, zd - 0.2, R(0.8), Tf)]
    c += [(r35 + 1.9, zd, None, Gs), (r42, z["35 k5"][0], C(0.5, Tf), H), (r42, z["stack shoulder"][1], R(1.5, H), H),
          (rad["stack shoulder"], z["stack shoulder"][1], C(0.8, H), H), (rad["stack shoulder"], z["stack shoulder"][0], C(0.6, Tf), Tf)]
    r48 = rad["lamination seat"]
    zs = z["stack shoulder"][0]
    c += [(r48 + 1.9, zs, None, Tf), (r48 - 0.3, zs + 0.2, R(0.8), Tf), (r48 - 0.3, zs - 2.5 + 0.3 / tan(radians(15)), R(0.8), Tf), (r48, zs - 2.5, None, Gl)]
    zn = z["lamination seat"][0]
    c += [(r48, zn + 1.6, R(0.6), T), (r48 - 0.5, zn, None, Tf)]
    c += [(g45, zn, R(0.6), Tf), (g45, zn - 2.6 + (22.5 - g45) * tan(radians(30)), R(0.6), Tf), (22.5, zn - 2.6, None, T),
          (22.5, z["M45"][0], C(1.25), Tf)]
    c += [(r36, z["M45"][0], R(1.0, H), H), (r36, z["30 k5"][1], C(0.5, Tf), Gs)]
    r30 = rad["30 k5"]
    zb = z["30 k5"][1]
    c += [(r30 + 1.7, zb, None, Tf), (r30 - 0.3, zb + 0.2, R(0.6), Tf), (r30 - 0.3, zb - 2.5 + 0.3 / tan(radians(15)), R(0.6), Tf), (r30, zb - 2.5, None, Gs),
          (r30, z["30 k5"][0] + 1.0, None, T), (rad["relief"], z["30 k5"][0], None, H), (rad["relief"], z["relief"][0], C(0.4, Tf), Tf)]
    r26 = rad["resolver rotor"]
    zr = z["resolver rotor"][1]
    c += [(r26 + 0.7, zr, None, Tf), (r26 - 0.2, zr + 0.1, R(0.6), Tf), (r26 - 0.2, zr - 2.0 + 0.2 / tan(radians(15)), R(0.6), Tf), (r26, zr - 2.0, None, Gs)]
    zq = z["resolver rotor"][0]
    c += [(r26, zq, C(0.6), Tf), (g24, zq, R(0.4), Tf), (g24, zq - 2.0 + (12 - g24) * tan(radians(30)), R(0.4), Tf), (12.0, zq - 2.0, None, T), (12.0, zl, C(1.25), Tf)]
    # NDE centre, DIN 332 form B 4 x 8.5: protecting countersink, 60 degree cone, pilot
    c += [(6.25, zl, None, K), (4.25, zl + 2.0 / tan(radians(60)), None, K), (2.0, zl + 2.0 / tan(radians(60)) + 2.25 / tan(radians(30)), None, B),
          (2.0, zl + 8.6, None, B), (0.0, zl + 8.6 + 2.0 / tan(radians(59)), None, None)]
    # the bore from the drive end: drill point, bore, 60 degree centre, protecting countersink
    z0 = 10.0
    c += [(0.0, z0 - rb / tan(radians(59)), None, B), (rb, z0, None, Finish(STEEL, DRILLED, 0.20, 3.2)),
          (rb, ze - 1.2 / tan(radians(60)) - 2.0 / tan(radians(30)), None, K), (rb + 2.0, ze - 1.2 / tan(radians(60)), None, K),
          (rb + 3.2, ze, None, Tf)]
    m = SHAFT_DIV
    body = turn(p, outline(c), m)
    th = p.face(STEEL, ROLLED_THREAD)
    zu = z["M45"][1] - 1.2
    body = body - thread_cutter(p, 45.0, 1.5, z["M45"][0] - 1.0, zu, m, th)
    body = body - thread_cutter(p, 24.0, 1.5, zl - 1.0, zq - 0.9, m, th)
    # the spline: everything outside the involute outline goes, from the relief to beyond the end
    P, N, _ = spline_outline()
    fs = p.face(STEEL, ROLLED_THREAD, axis=(0, 0, 1), params=(1.0,))
    teeth = sink(Shape(P, N), [(0.0, ze + 2.0, fs), (0.0, z["runout"][0] + 1.5, fs)], fs)
    ring = bar(p, 16.0, z["runout"][0] + 1.6, ze + 1.0, fs, m)
    body = body - (ring - teeth)
    # slots for the washers' inner tabs; the resolver's one also carries its rotor's key
    slots = []
    for name, thr, zo, zm in (("stack", 22.5, z["M45"][0] - 2.0, zn - 1.5), ("resolver", 12.0, zl - 2.0, D.RESOLVER["z1"] - 1.0)):
        s = TAB_SLOT[name]
        wall = p.face(STEEL, FACE_MILLED, origin=(0, 0, zo), axis=(1, 0, 0), xdir=(0, 0, 1), params=(s["width"] / 2, 0.06, s["width"], 3.2))
        floor = p.face(STEEL, FACE_MILLED, origin=(0, thr - s["depth"], zo), axis=(0, 1, 0), xdir=(0, 0, 1), params=(s["width"] / 2, 0.08, s["width"], 3.2))
        slots.append(slot_tool(s["width"], thr - s["depth"], zo, zm, (wall, floor), thr + 6.0))
        slots.append(slot_edge(s["width"] / 2, r48 if name == "stack" else r26, zm,
                               zn + 1.4 if name == "stack" else zq + 0.4, Tf.on(p, 1, 1)))
    body = mf.Manifold.batch_boolean([body, *slots], mf.OpType.Subtract)
    emit(p, body)
    return p, body


def shaft_checks():
    q = spline_numbers()
    T = peak_torque()["T"]
    f = 2 * T * 1000 / (q["d"] * q["z"] * (q["da"] - 27.5) / 2 * 26.0 * 0.75)
    d, b = 26.6, D.SHAFT_BORE
    tau = T * 1000 / (pi / 16 * (d ** 4 - b ** 4) / d)
    return dict(flank_MPa=f, neck_MPa=tau, T=T)


# ================================================================================================ the cooling sleeve
SLEEVE = dict(od=239.93,          # 240 f7 (-0.050/-0.096): its middle, so that the clearance in the housing is there
              groove_d=235.10, groove_w=4.0, floor_r=1.5, port_r=7.75, edge=0.3, pull=(60.0, 180.0, 300.0), vent_d=8.0,
              recess_d=240.036,   # 240 H8 (+0.072/0): its middle
              inside=0.15)        # the flange's outline stays so far inside the housing's, and the shield's so far inside the flange's: an even step at both joints


def channel_cutter(part, m, faces):
    """The end mill's path sunk into the sleeve: a straight slot on the unrolled cylinder, a round pocket under each
    port. faces: (edge, wall, floor(k) -> id of the k-th stretch of the floor, floor stretch in mm of path)."""
    c = coolant_path()
    R0 = D.SLEEVE_OD / 2
    f_edge, f_wall, f_floor, stretch = faces
    wide = R0 * radians(c["turn"])
    L, beta = hypot(wide, c["dz"]), atan2(c["dz"], wide)
    hw, rp, rj = D.CHANNEL_W / 2, SLEEVE["port_r"], 3.0
    uc = sqrt((rp + rj) ** 2 - (hw + rj) ** 2)
    a1 = atan2(hw + rj, uc)
    # upper half of the outline (u along the path, v across it) from the tip at the first port to the last one's
    A, step = [], 2 * acos(1 - 0.003 / rp)
    for a in np.linspace(pi, a1, int(ceil((pi - a1) / step)) + 1):
        A.append((rp * cos(a), rp * sin(a), cos(a), sin(a)))
    b0 = a1 + pi
    for a in np.linspace(b0, 1.5 * pi, 9)[1:]:
        A.append((uc + rj * cos(a), hw + rj + rj * sin(a), -cos(a), -sin(a)))
    A = np.array(A)
    n = int(ceil((L - 2 * uc) / (R0 * 2 * pi / m)))
    U = np.linspace(uc, L - uc, n + 1)[1:-1]
    B = np.stack([U, np.full(len(U), hw), np.zeros(len(U)), np.ones(len(U))], 1)
    E = A[::-1] * [-1, 1, -1, 1] + [L, 0, 0, 0]
    S = np.concatenate([A, B, E])
    # the section from above the surface down to the floor: (offset, depth, normal's share across, down)
    dp, rc, e = D.CHANNEL_DEPTH, SLEEVE["floor_r"], SLEEVE["edge"]
    over = 0.8
    lv = [(e + over, -over), (0.0, e), (0.0, dp - rc)] + [(-rc * (1 - cos(t)), dp - rc * (1 - sin(t))) for t in np.linspace(0, pi / 2, 7)[1:]]
    down = lambda t: (cos(t), sin(t))                          # the normal's share across the channel and into the depth
    ph = [None, None, 0.0, *np.linspace(0, pi / 2, 7)[1:]]
    cb, sb = cos(beta), sin(beta)

    def place(d, w, sg):
        u, v = S[:, 0] + d * S[:, 2], sg * (S[:, 1] + d * S[:, 3])
        x, z = u * cb - v * sb, c["z0"] + u * sb + v * cb
        th = radians(c["angle0"]) + x / R0
        return np.stack([(R0 - w) * np.cos(th), (R0 - w) * np.sin(th), z], 1), th

    def normal(across, dn, w, th, sg):
        nx, nz = S[:, 2] * cb - sg * S[:, 3] * sb, S[:, 2] * sb + sg * S[:, 3] * cb
        nz = nz * (R0 - w) / R0
        q = np.hypot(nx, nz)
        nx, nz = across * nx / q, across * nz / q
        return np.stack([-np.sin(th) * nx - dn * np.cos(th), np.cos(th) * nx - dn * np.sin(th), nz], 1)
    VV, NN, TT, FF, base = [], [], [], [], 0
    k = len(S)
    i = np.arange(k - 1)

    def strip(Pa, Pb, Na, Nb, f):
        nonlocal base
        V, N = np.concatenate([Pa, Pb]), np.concatenate([Na, Nb])
        T = np.concatenate([np.stack([i, i + 1, i + 1 + k], 1), np.stack([i, i + 1 + k, i + k], 1)])
        VV.append(V), NN.append(N), TT.append(orient(V, N, T) + base)
        FF.append(np.broadcast_to(f if np.ndim(f) == 0 else np.concatenate([f, f]), (2 * (k - 1),)))
        base += 2 * k
    q2 = sqrt(0.5)
    for sg in (1, -1):
        for a in range(len(lv) - 1):
            (d0, w0), (d1, w1) = lv[a], lv[a + 1]
            P0, th0 = place(d0, w0, sg)
            P1, th1 = place(d1, w1, sg)
            if a == 0:
                N0, N1 = normal(q2, q2, w0, th0, sg), normal(q2, q2, w1, th1, sg)
            elif a == 1:
                N0, N1 = normal(1, 0, w0, th0, sg), normal(1, 0, w1, th1, sg)
            else:
                N0, N1 = normal(*down(ph[a]), w0, th0, sg), normal(*down(ph[a + 1]), w1, th1, sg)
            strip(P0, P1, N0, N1, f_edge if a == 0 else f_wall)
    # the top (in the air) and the floor join the two sides
    (d, w) = lv[0]
    (Pa, ta), (Pb, tb) = place(d, w, 1), place(d, w, -1)
    rad = lambda t, s: np.stack([s * np.cos(t), s * np.sin(t), 0 * t], 1)
    strip(Pa, Pb, rad(ta, 1), rad(tb, 1), f_edge)
    (d, w) = lv[-1]
    (Pa, ta), (Pb, tb) = place(d, w, 1), place(d, w, -1)
    mid = 0.5 * (S[:-1, 0] + S[1:, 0])
    sec = np.floor(mid / stretch).astype(int)
    ids = np.array([f_floor(q) for q in range(sec.min(), sec.max() + 1)])
    strip(Pa, Pb, rad(ta, -1), rad(tb, -1), ids[sec - sec.min()])
    return solid(np.concatenate(VV), np.concatenate(NN), np.concatenate(TT), np.concatenate(FF)), dict(L=L, beta=beta, **c)


def radial(m, angle, z):
    """Takes a tool modelled along +z (its z the distance from the machine's axis) to stand radially at an angle."""
    a = radians(angle)
    e, t = (cos(a), sin(a), 0.0), (-sin(a), cos(a), 0.0)
    M = np.array([[t[0], 0, e[0], 0], [t[1], 0, e[1], 0], [0, 1, 0, z]], float)
    if np.linalg.det(M[:, :3]) < 0:
        M[:, 0] *= -1
    return m.transform(M)


def tapped(part, d, P, top, depth, m, f_thread, f_cone, drill_extra=2.5):
    """The solid a drill, a countersink and a tap take out of a face at z = top, going down: cut it from the body."""
    d1 = d - 1.0825 * P
    r1, z1 = d1 / 2, top - depth - drill_extra * P
    core = turn(part, outline([(r1 + (d / 2 + 0.15 - r1) + 1.0, top + 1.0, None, f_cone), (r1, top - (d / 2 + 0.15 - r1), None, f_cone),
                               (r1, z1, None, f_cone), (0.0, z1 - r1 / tan(radians(59)), None, None), (0.0, top + 1.0, None, f_cone)]), m)
    rod = helicoid(d, P, top - depth - 3 * P, top + 0.8, m, f_thread, crest_over=0.0) ^ bar(part, d, top - depth, top + 2.0, f_thread, m)
    return core + rod


def coolant(flow=10.0):
    """What 50/50 water and glycol does in the channel at 65 C (rho 1047 kg/m3, 1.3 mPa s, 3500 J/kg K, 0.41 W/m K)."""
    rho, mu, cp, lam = 1047.0, 1.3e-3, 3500.0, 0.41
    c = coolant_path()
    w, h, rc = D.CHANNEL_W, D.CHANNEL_DEPTH, SLEEVE["floor_r"]
    A = (w * h - 2 * (1 - pi / 4) * rc * rc) * 1e-6
    U = (2 * w + 2 * h - 2 * (2 - pi / 2) * rc) * 1e-3
    dh, v = 4 * A / U, flow / 60000 / A
    Re, Pr = rho * v * dh / mu, cp * mu / lam
    L, Dm = radians(c["turn"]) * (D.SLEEVE_OD - h) / 2000, (D.SLEEVE_OD - h) / 1000
    f = (-1.8 * np.log10(6.9 / Re + (6e-6 / dh / 3.7) ** 1.11)) ** -2           # Haaland, 6 um roughness
    f *= max(1.0, (Re * (dh / Dm) ** 2) ** 0.05)                                # a coil's surcharge (Ito)
    dp = (f * L / dh + 2.5) * rho * v * v / 2                                   # 2.5: the two turns at the ports
    Nu = 0.023 * Re ** 0.8 * Pr ** 0.4 * (1 + 3.5 * dh / Dm)                    # Dittus-Boelter with the coil's factor
    alpha = Nu * lam / dh
    return dict(A_mm2=A * 1e6, dh_mm=dh * 1e3, v=v, Re=Re, L=L, dp_bar=dp / 1e5, alpha=alpha, wet_m2=L * (w + 2 * h) * 1e-3,
                dT_per_kW=1000 / (rho * flow / 60000 * cp), litres=A * L * 1e3, flow=flow)


def flange_outline(inside, tol=0.0015):
    """The outline of the housing's end face, `inside` of it: points and normals from the casting's own distance function,
    as far apart as a chord error of `tol` allows."""
    from castings import R_EDGE, outline_housing as f
    e = 1e-4
    grad = lambda q: np.array([f(q[0] + e, q[1]) - f(q[0] - e, q[1]), f(q[0], q[1] + e) - f(q[0], q[1] - e)])

    def onto(q):
        for _ in range(6):
            g = grad(q)
            g /= np.linalg.norm(g)
            q = q - (f(*q) + inside) * g
        return q, g
    a = radians(D.SHIELD_BOLT_ANGLE0 + 180.0 / D.SHIELD_BOLTS)               # between two bolts: the plain ring
    q, n = onto(R_EDGE * np.array([cos(a), sin(a)]))
    P, N, ds, way = [q], [n], 0.5, 0.0
    while way < 2 * pi:
        while True:
            q1, n1 = onto(q + ds * np.array([-n[1], n[0]]))
            if np.linalg.norm(q1 - q) * acos(min(1.0, n @ n1)) / 8 <= tol:
                break
            ds *= 0.7
        way += atan2(q[0] * q1[1] - q[1] * q1[0], q @ q1)
        q, n = q1, n1
        P.append(q), N.append(n)
        ds = min(1.3 * ds, 5.0)
    return Shape(np.array(P[:-1]), np.array(N[:-1]))


def sleeve():
    from castings import VENT
    p = Part("sleeve", tr="Soğutma gömleği", en="Cooling sleeve")
    T = Finish(AL_WROUGHT, TURNED, 0.16, 0.8, 1.6)
    Tf = Finish(AL_WROUGHT, TURNED, 0.12, 0.4, 1.6)
    Tg = Finish(AL_WROUGHT, TURNED, 0.06, 0.4, 0.8)               # o-ring grooves
    Bo = Finish(AL_WROUGHT, BORED, 0.12, 0.8, 1.6)
    ro, ri = SLEEVE["od"] / 2, D.SLEEVE_ID / 2
    z0, z1 = D.SLEEVE_Z
    fl = D.SLEEVE_FLANGE
    f0, f1 = fl["z"]
    rs, blank = SLEEVE["recess_d"] / 2, 145.0
    assert abs(f1 - fl["recess"] - z1) < 1e-9, "the tube ends on the floor of the flange's recess"
    rg, w = SLEEVE["groove_d"] / 2, SLEEVE["groove_w"] / 2
    c = [(blank, f1, None, T), (blank, f0, None, Tf), (ro, f0, R(0.6), T)]
    for zg in (D.ORING_Z[1], D.ORING_Z[0]):
        c += [(ro, zg + w, R(0.2), Tg), (rg, zg + w, R(0.4), Tg), (rg, zg - w, R(0.4), Tg), (ro, zg - w, R(0.2), T)]
    c += [(ro, z0 + 1.0 / tan(radians(20)), R(1.0), Tf), (ro - 1.0, z0, C(0.3), Tf),
          (ri + 0.9, z0, C(0.3), Bo), (ri, z0 + 0.9 / tan(radians(15)), R(2.0), Bo), (ri, z1 - 0.9 / tan(radians(15)), R(2.0), Bo), (ri + 0.9, z1, C(0.3), Tf),
          (rs, z1, R(0.4), Bo), (rs, f1, C(0.5), Tf)]
    m = 408
    body = turn(p, outline(c), m)
    # the channel: each stretch of its floor has the frame the cutter ran in there, whole feeds long
    path = coolant_path()
    R0, rf = D.SLEEVE_OD / 2, D.SLEEVE_OD / 2 - D.CHANNEL_DEPTH
    feed = 0.30
    stretch = 70 * feed * R0 / rf
    edge = Tf.on(p, 1, 1)
    wall = p.face(AL_WROUGHT, TURNED, params=(0.10, 0.4, 1.6, 1.0))
    wide = R0 * radians(path["turn"])
    beta = atan2(path["dz"], wide)

    def floor(k):
        th0 = radians(path["angle0"]) + k * stretch * cos(beta) / R0
        thm = th0 + 0.5 * stretch * cos(beta) / R0
        o = (rf * cos(th0), rf * sin(th0), path["z0"] + k * stretch * sin(beta))
        t = np.array([-sin(thm) * cos(beta), cos(thm) * cos(beta), sin(beta)])
        return p.face(AL_WROUGHT, FACE_MILLED, origin=o, axis=(cos(thm), sin(thm), 0), xdir=t, params=(D.CHANNEL_W / 2, feed, D.CHANNEL_W, 1.6), seed=77)
    cut, info = channel_cutter(p, m, (edge, wall, floor, stretch))
    tools = [cut]
    # the flange is turned round and then milled to the housing's outline by the side of an end mill, 0.3 mm a turn: its marks
    # stand upright, and each stretch of the outline has the frame the mill ran in there
    fw = p.face(AL_WROUGHT, PLAIN)

    def milled(shape):
        q, n = shape.p, shape.n
        step = np.linalg.norm(np.roll(q, -1, 0) - q, axis=1)
        bend = np.arccos(np.clip(np.einsum("ij,ij->i", n, np.roll(n, -1, 0)), -1, 1))
        out, first, run, turned = np.zeros(len(q), int), 0, 0.0, 0.0
        for i in range(len(q)):
            run, turned = run + step[i], turned + bend[i]
            if run > 25.0 or turned > radians(30) or i == len(q) - 1:
                k = (first + i + 1) // 2 % len(q)
                out[first:i + 1] = p.face(AL_WROUGHT, FACE_MILLED, origin=(*q[k], (f0 + f1) / 2), axis=(*n[k], 0), xdir=(-n[k][1], n[k][0], 0), params=(400.0, 0.3, 2000.0, 1.6), seed=78)
                first, run, turned = i + 1, 0.0, 0.0
        return out
    b = 0.4
    inside = sink(flange_outline(SLEEVE["inside"]), [(-b - 1.0, f1 + 1.0, fw), (0.0, f1 - b, milled), (0.0, f0 + b, fw), (-b - 1.0, f0 - 1.0, fw)], fw)
    tools.append(bar(p, blank + 2, f0 - 1.0, f1 + 1.0, fw, 96, r_in=122.0) - inside)
    # the shield's bolts pass through it
    for k in range(D.SHIELD_BOLTS):
        a = D.SHIELD_BOLT_ANGLE0 + 360.0 / D.SHIELD_BOLTS * k
        o = (D.SHIELD_BOLT_PCD / 2 * cos(radians(a)), D.SHIELD_BOLT_PCD / 2 * sin(radians(a)), 0.0)
        close = a in fl["close"]
        r, ch = (fl["close_d"] if close else fl["hole_d"]) / 2, 0.3 if close else 0.5
        fh = Finish(AL_WROUGHT, BORED, 0.10, 0.4, 0.8, origin=o) if close else Finish(AL_WROUGHT, DRILLED, 0.16, 3.2, origin=o)
        fc = Finish(AL_WROUGHT, TURNED, 0.08, 0.4, 1.6, origin=o)
        tools.append(turn(p, outline([(r + ch + 1.0, f1 + 1.0, None, fc), (r, f1 - ch, None, fh), (r, f0 + ch, None, fc), (r + ch + 1.0, f0 - 1.0, None, fc),
                                      (0.0, f0 - 1.0, None, None), (0.0, f1 + 1.0, None, fc)]), 64).translate(o))
    # the inside breathes through the plug on top of the housing: a hole lines up with it
    r, o, up = SLEEVE["vent_d"] / 2, (VENT["x"], 0.0, VENT["z"]), (0.0, 1.0, 0.0)
    fh, fc = Finish(AL_WROUGHT, DRILLED, 0.12, 3.2, origin=o, axis=up), Finish(AL_WROUGHT, TURNED, 0.08, 0.4, 1.6, origin=o, axis=up)
    tools.append(radial(turn(p, outline([(r + 1.5, ro + 1.1, None, fc), (r, ro - 0.4, None, fh), (r, ri + 0.2, None, fc), (r + 1.2, ri - 1.0, None, fc),
                                         (0.0, ri - 1.0, None, None), (0.0, ro + 1.1, None, fc)]), 64), 90.0, VENT["z"]))
    # three M6 threads in the drive end face to pull the stator out of the housing again
    th = p.face(AL_WROUGHT, ROLLED_THREAD)
    for a in SLEEVE["pull"]:
        fh = Finish(AL_WROUGHT, DRILLED, 0.1, 3.2, origin=(115 * cos(radians(a)), 115 * sin(radians(a)), 0))
        tools.append(tapped(p, 6.0, 1.0, z1, 9.0, 40, th, fh).translate((115 * cos(radians(a)), 115 * sin(radians(a)), 0)))
    body = mf.Manifold.batch_boolean([body, *tools], mf.OpType.Subtract)
    emit(p, body)
    return p, body, info


# ================================================================================================ balancing discs
PLATE = dict(hub_r=31.0, rim_r=57.0, web=7.0, corner=5.0, pocket=4.5, foot=1.5, drill_d=9.0, drill_r=64.4,
             # what the balancing machine asked for: (degrees, depth to the shoulder of the drill), our assumption
             de=((63.0, 4.1), (81.0, 2.2)), nde=((231.0, 4.6), (246.0, 4.6), (261.0, 1.8)))


def end_plate(side):
    """Modelled with its outer face up (+z) and turned over for the non-drive end."""
    de = side == "de"
    p = Part(f"end_plate_{side}", tr="Balans diski (" + ("tahrik tarafı)" if de else "tahrik karşısı)"),
             en="Balancing disc (" + ("drive end)" if de else "non-drive end)"))
    t = D.END_PLATE_T
    zi = D.STACK_L / 2                                          # its inner face, on the stack
    T = Finish(AL_WROUGHT, TURNED, 0.12, 0.8, 1.6)
    Tf = Finish(AL_WROUGHT, TURNED, 0.10, 0.4, 1.6)
    Bo = Finish(AL_WROUGHT, BORED, 0.08, 0.4, 0.8)
    ro, ri = D.END_PLATE_OD / 2, D.ROTOR_ID / 2
    c = [(ro, zi + t, C(1.0), T), (ro, zi, C(0.8), Tf), (ri, zi, C(1.0), Bo), (ri, zi + t, C(1.0), Tf)]
    m = 320
    body = turn(p, outline(c), m)
    from shapely import affinity
    from shapely.geometry import Point, box
    ring = Point(0, 0).buffer(PLATE["rim_r"], 180).difference(Point(0, 0).buffer(PLATE["hub_r"], 180))
    w = PLATE["web"] / 2
    q = 22.5
    sector = ring.intersection(box(-100, w, 100, 100)).intersection(affinity.rotate(box(-100, -100, 100, -w), 45, origin=(0, 0)))
    r = PLATE["corner"]
    sector = sector.buffer(-r, quad_segs=24).buffer(r, quad_segs=24)
    base = Shape.of(sector)
    skew = D.SKEW[-1] if de else -D.SKEW[0]                      # its webs stand over the spokes of the pack it lies on
    edge = Tf.on(p, 1, 1)
    wall = p.face(AL_WROUGHT, PLAIN)
    tools = []
    top, zf = zi + t, zi + t - PLATE["pocket"]
    for k in range(D.POLES):
        a = radians(k * 45 + q + skew)
        x = np.array([-sin(a), cos(a), 0.0])
        o = np.array([44 * cos(a), 44 * sin(a), zf])
        floor = p.face(AL_WROUGHT, FACE_MILLED, origin=o, axis=(0, 0, 1), xdir=x, params=(5.0, 0.25, 6.0, 1.6))
        shp = base.moved(deg=k * 45 + skew)
        tools.append(sink(shp, [(0.4 + 1.0, top + 1.0, edge), (0.0, top - 0.4, wall), *fillet_levels(0.0, zf, PLATE["foot"], wall, 6)], floor))
    removed = 0.0
    U = np.zeros(2)
    rd = PLATE["drill_d"] / 2
    for ang, deep in PLATE["de" if de else "nde"]:
        a = radians(ang if de else -ang)                        # turned over below, about the x axis
        x, y = PLATE["drill_r"] * cos(a), PLATE["drill_r"] * sin(a)
        f = Finish(AL_WROUGHT, DRILLED, 0.12, 3.2, origin=(x, y, 0))
        h = turn(p, outline([(rd + 0.15 + 1.0, top + 1.0, None, f), (rd, top - 0.15, None, f), (rd, top - deep, None, f),
                             (0.0, top - deep - rd / tan(radians(59)), None, None), (0.0, top + 1.0, None, f)]), 64)
        tools.append(h.translate((x, y, 0)))
        v = pi * rd * rd * (deep + rd / tan(radians(59)) / 3)
        removed += v
        U += np.array([cos(radians(ang)), sin(radians(ang))]) * v * RHO_ALU / 1000 * PLATE["drill_r"]
    body = mf.Manifold.batch_boolean([body, *tools], mf.OpType.Subtract)
    if not de:                                                  # over onto the other end: half a turn about x
        body = body.rotate((180.0, 0.0, 0.0))
        fix_frames(p, lambda v: np.array([v[0], -v[1], -v[2]]))
    emit(p, body)
    return p, body, dict(unbalance=float(np.linalg.norm(U)), at=degrees(atan2(U[1], U[0])), removed_g=removed * RHO_ALU / 1000)


def fix_frames(p, f):
    """Carries the faces' frames through the same motion as the solid (f turns a vector; origins are vectors here)."""
    p.faces = [(m, pr, tuple(f(np.array(o)).tolist()), tuple(f(np.array(a)).tolist()), tuple(f(np.array(x)).tolist()), q, s)
               for m, pr, o, a, x, q, s in p.faces]


# ================================================================================================ nuts and tab washers
NUTS = dict(
    # M45 x 1.5: KM 9 of DIN 981 in all but its thickness (8 instead of 11: the shaft's thread is 10 long)
    stack=dict(d=45.0, P=1.5, od=65.0, face=56.0, h=8.0, slot=6.0, deep=2.5, z=-D.STACK_L / 2 - D.END_PLATE_T, phase=-92.0,
               t=1.25, bore=45.3, teeth=17, tip=69.0, tab=6.0, tab_r=20.0, tw=5.8),
    # M24 x 1.5 has no size in DIN 981: ours, after the same drawing
    resolver=dict(d=24.0, P=1.5, od=36.0, face=31.0, h=5.0, slot=4.5, deep=2.0, z=-124.3, phase=-135.0,
                  t=1.0, bore=24.3, teeth=11, tip=41.0, tab=4.6, tab_r=9.9, tw=4.2))


def slotted_nut(which):
    n = NUTS[which]
    names = dict(stack=("stack_nut", "Mil somunu, M45×1,5", "Shaft nut, M45×1.5"), resolver=("resolver_nut", "Resolver somunu, M24×1,5", "Resolver nut, M24×1.5"))[which]
    p = Part(names[0], tr=names[1], en=names[2])
    T = Finish(BLACK_OXIDE, TURNED, 0.12, 0.4, 1.6)
    ro, rf, rb = n["od"] / 2, n["face"] / 2, n["d"] / 2 - 0.5413 * n["P"]
    z1 = n["z"] - n["t"]                                       # its seat on the washer; it reaches towards -z
    z0 = z1 - n["h"]
    drop = (ro - rf) * tan(radians(30))
    c = [(rf, z1, R(0.3), T), (ro, z1 - drop, R(0.4), T), (ro, z0 + 0.6 * drop, R(0.4), T), (ro - 0.6 * (ro - rf), z0, R(0.3), T)]
    lead = n["d"] / 2 + 0.25 - rb
    c += [(rb + lead, z0, None, T), (rb, z0 + lead, None, T), (rb, z1 - lead, None, T), (rb + lead, z1, None, T)]
    m = divisions(ro, 0.003)
    body = turn(p, outline(c), m)
    th = p.face(BLACK_OXIDE, ROLLED_THREAD)
    # the same helix as the shaft's, opened by 0.1 on diameter (6H on 6g)
    k = int(ceil((n["phase"] - z0) / n["P"])) + 1
    body = body - helicoid(n["d"] + 0.10, n["P"], n["phase"] - k * n["P"], z1 + 1.5, m, th, crest_over=0.0)
    wall = p.face(BLACK_OXIDE, PLAIN)
    tools = []
    a0 = nut_turn(which)
    for i in range(4):
        w = n["slot"] / 2
        shp = Shape.rounded([(ro - n["deep"], -w), (ro + 3, -w), (ro + 3, w), (ro - n["deep"], w)], [0.5, 0.4, 0.4, 0.5])
        tools.append(sink(shp, [(0.0, z1 + 1, wall), (0.0, z0 - 1, wall)], wall).rotate((0, 0, a0 + 90 * i)))
        for s in (-1, 1):                                       # the slot's rims on the outside, broken
            y = np.full(12, s * w)
            x = np.sqrt((ro) ** 2 - w * w)
            z = np.linspace(z0 + 0.6 * drop - 0.2, z1 - drop + 0.2, 12)
            pts = np.stack([np.full(12, x), y, z], 1)
            tools.append(edge_break(pts, np.tile([x / ro, s * w / ro, 0], (12, 1)), np.tile([0, -s, 0.0], (12, 1)), 0.25, T.on(p, 1, 1)).rotate((0, 0, a0 + 90 * i)))
    body = mf.Manifold.batch_boolean([body, *tools], mf.OpType.Subtract)
    emit(p, body)
    return p, body


def nut_turn(which):
    """The nut is tightened until one of its slots stands over a tooth of the washer: that tooth's angle."""
    n = NUTS[which]
    return 90.0 + 360.0 / n["teeth"] * round(n["teeth"] / 8)


def bent_strip(path, t, w0, w1, f_flat, f_cut):
    """A strip of sheet (thickness t, width w0 at its start to w1 at its end) along a path [(r, z)] in the plane y = 0:
    points of its middle surface."""
    P = np.asarray(path, float)
    d = np.gradient(P, axis=0)
    d /= np.linalg.norm(d, axis=1, keepdims=True)
    n = np.stack([-d[:, 1], d[:, 0]], 1)
    k = len(P)
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    w = (w0 + (w1 - w0) * s / s[-1]) / 2
    a, b = P + n * t / 2, P - n * t / 2
    c3 = lambda q, y: np.stack([q[:, 0], y, q[:, 1]], 1)
    n3 = np.stack([n[:, 0], 0 * s, n[:, 1]], 1)
    lay = [(a, w, a, -w, n3, f_flat), (b, w, b, -w, -n3, f_flat), (a, w, b, w, np.tile([0, 1.0, 0], (k, 1)), f_cut), (a, -w, b, -w, np.tile([0, -1.0, 0], (k, 1)), f_cut)]
    VV, NN, TT, FF, base = [], [], [], [], 0
    i = np.arange(k - 1)
    for q0, y0, q1, y1, nn, f in lay:
        V, N = np.concatenate([c3(q0, y0), c3(q1, y1)]), np.concatenate([nn, nn])
        T = np.concatenate([np.stack([i, i + 1, i + 1 + k], 1), np.stack([i, i + 1 + k, i + k], 1)])
        VV.append(V), NN.append(N), TT.append(orient(V, N, T) + base), FF.append(np.full(len(T), f))
        base += 2 * k
    for e, sg in ((0, -1.0), (k - 1, 1.0)):
        V = np.array([[a[e, 0], w[e], a[e, 1]], [a[e, 0], -w[e], a[e, 1]], [b[e, 0], -w[e], b[e, 1]], [b[e, 0], w[e], b[e, 1]]])
        N = np.tile([sg * d[e, 0], 0, sg * d[e, 1]], (4, 1))
        VV.append(V), NN.append(N), TT.append(orient(V, N, np.array([[0, 1, 2], [0, 2, 3]])) + base), FF.append(np.full(2, f_cut))
        base += 4
    return solid(np.concatenate(VV), np.concatenate(NN), np.concatenate(TT), np.concatenate(FF))


def tab_washer(which):
    n = NUTS[which]
    names = dict(stack=("stack_washer", "Somunun emniyet sacı", "Tab washer of the shaft nut"), resolver=("resolver_washer", "Resolver somununun emniyet sacı", "Tab washer of the resolver nut"))[which]
    p = Part(names[0], tr=names[1], en=names[2])
    t, z1 = n["t"], n["z"]
    flat = p.face(BLACK_OXIDE, COATED, params=(0.05,))
    cut = p.face(BLACK_OXIDE, CUT_EDGE, params=(t, 1.0))
    from shapely.geometry import Point, box
    rf, rb = n["face"] / 2, n["bore"] / 2
    ring = Point(0, 0).buffer(rf - 0.4, 64).difference(Point(0, 0).buffer(rb, 64))
    w = n["tab"] / 2
    ring = ring.union(box(-w, n["tab_r"], w, rb + 1.0)).buffer(0.4, 8).buffer(-0.4, 8)
    ring = ring.buffer(-0.2, 8).buffer(0.2, 8)
    import shapely
    ring = shapely.geometry.polygon.orient(ring, 1.0)
    out, inn = Shape.of(shapely.geometry.Polygon(ring.exterior)), Shape.of(shapely.geometry.Polygon(ring.interiors[0]))
    lv = [(0.0, z1, cut), (0.0, z1 - t, cut)]
    body = sink(out, lv, flat) - sink(inn, [(0.0, z1 + 1, cut), (0.0, z1 - t - 1, cut)], cut)
    teeth = []
    zm = z1 - t / 2
    bent = round(n["teeth"] / 8)
    a25 = radians(25)
    for i in range(n["teeth"]):
        ang = 90.0 + 360.0 / n["teeth"] * i
        r0 = rf - 1.2
        if i == bent:                                           # knocked down into the nut's slot
            rv = n["od"] / 2 - n["deep"] + 0.12 + t / 2          # middle surface of the upright part
            rho = 1.0 + t / 2 - 0.35
            th = np.linspace(0, pi / 2, 9)
            path = [(r0, zm)] + [(rv - rho + rho * sin(u), zm - rho + rho * cos(u)) for u in th] + [(rv, zm - rho - 0.62 * n["h"])]
        else:
            rho = 2.0
            th = np.linspace(0, a25, 5)
            rs = rf + 0.15                                      # the bend starts outside the nut's seat
            path = [(r0, zm)] + [(rs + rho * sin(u), zm - rho + rho * cos(u)) for u in th]
            L = (n["tip"] / 2 - path[-1][0]) / cos(a25)
            path += [(path[-1][0] + L * cos(a25), path[-1][1] - L * sin(a25))]
        teeth.append(bent_strip(path, t, n["tw"] * 1.12, n["tw"], flat, cut).rotate((0, 0, ang)))
    body = mf.Manifold.batch_boolean([body, *teeth], mf.OpType.Add)
    emit(p, body)
    return p, body


# ================================================================================================ what is said of them
STD, CALC, OURS = "standard", "computed", "assumption"
M_SHAFT = dict(tr="42CrMo4 +QT, ıslah çeliği; keçe yüzeyi indüksiyonla yaklaşık 55 HRC'ye sertleştirilmiş (varsayım)", en="42CrMo4 +QT, quenched and tempered; seal track induction hardened to about 55 HRC (assumption)")
M_ALU = dict(tr="EN AW-6082 T6", en="EN AW-6082 T6")
PACKS_KG = LAM.rotor_sheet().area * D.STACK_L * D.STACK_FACTOR * 7.60e-6
MAGNETS_KG = sum(m["polygon"].area for m in LAM.magnets()) * D.STACK_L * 7.55e-6
ROTOR_KG = 2.98 + PACKS_KG + MAGNETS_KG + 0.48 + 0.35      # shaft, packs, magnets, discs, nuts with washers and inner rings


def critical_speed(k_bearing=1.0e8):
    """First bending speed of the rotor on its bearings (Euler-Bernoulli beam of the shaft's stations; packs, magnets and
    discs as mass only; no gyroscopic stiffening): rev/min. k_bearing: radial stiffness of a preloaded bearing, N/m."""
    from scipy.linalg import eigh
    z = np.unique(np.concatenate([np.arange(-131.0, 158.1, 2.0), [-100.0, 99.5]])) / 1000
    n = len(z)
    K, M = np.zeros((2 * n, 2 * n)), np.zeros((2 * n, 2 * n))
    for i in range(n - 1):
        l, zm = z[i + 1] - z[i], 500 * (z[i] + z[i + 1])
        d = next(s[2] for s in D.SHAFT if s[0] <= zm <= s[1]) / 1000
        b = D.SHAFT_BORE / 1000 if zm > 10 else 0.0
        A, I = pi / 4 * (d * d - b * b), pi / 64 * (d ** 4 - b ** 4)
        mu = 7850 * A + ((PACKS_KG + MAGNETS_KG + 0.48) / 0.156 if abs(zm) < 78 else 0.0)
        e = 2.1e11 * I / l ** 3
        k = e * np.array([[12, 6 * l, -12, 6 * l], [6 * l, 4 * l * l, -6 * l, 2 * l * l], [-12, -6 * l, 12, -6 * l], [6 * l, 2 * l * l, -6 * l, 4 * l * l]])
        m = mu * l / 420 * np.array([[156, 22 * l, 54, -13 * l], [22 * l, 4 * l * l, 13 * l, -3 * l * l], [54, 13 * l, 156, -22 * l], [-13 * l, -3 * l * l, -22 * l, 4 * l * l]])
        q = slice(2 * i, 2 * i + 4)
        K[q, q] += k
        M[q, q] += m
    for zb in (-0.100, 0.0995):
        i = 2 * int(np.argmin(abs(z - zb)))
        K[i, i] += k_bearing
    w = np.sqrt(eigh(K, M, eigvals_only=True, subset_by_index=[0, 3]))
    return w * 60 / (2 * pi)


def nut_load(T, d, P, dk, mu=0.12):
    """Axial load in N of a nut tightened to T Nm (thread and washer at the same friction)."""
    d2 = d - 0.6495 * P
    return 2000 * T / (d2 * tan(atan(P / (pi * d2)) + atan(mu / cos(radians(30)))) + mu * dk)


STACK_NM = 180.0                                       # Nm on the shaft nut (ours)


def stack_load():
    """What the shaft nut clamps packs and discs with, N: one number for every card that names it."""
    n = NUTS["stack"]
    return nut_load(STACK_NM, n["d"], n["P"], dk=(n["d"] + n["face"]) / 2)


def save_shaft(p):
    i = p.check()
    q, ch, cs = spline_numbers(), shaft_checks(), critical_speed()
    return p.save(
        group="rotor", density=RHO_STEEL, mass_g=round(i["volume_mm3"] * RHO_STEEL / 1000, 1), material=M_SHAFT,
        process=dict(tr="Merkezler arasında tornalanır; kama dişleri soğuk haddelenir; keçe yüzeyi indüksiyonla sertleştirilir; rulman yerleri, sac paketi yeri ve keçe yüzeyi taşlanır; emniyet sacı kanalları frezelenir",
                     en="Turned between centres; the spline is cold rolled; the seal track is induction hardened; bearing seats, lamination seat and seal track are ground; the slots for the tab washers are milled"),
        fit=dict(tr=f"Rulman yerleri 35 k5 ve 30 k5, sac paketi yeri 48 {PACK_FIT['shaft']} (ISO 286-2); kama dişi DIN 5480 W30×1,25×30×22×8f",
                 en=f"Bearing seats 35 k5 and 30 k5, lamination seat 48 {PACK_FIT['shaft']} (ISO 286-2); spline DIN 5480 W30×1.25×30×22×8f"),
        note=dict(tr="Rotorun torkunu kama dişleriyle dişli kutusuna verir. Taşlanan her yerin dibinde küçük bir oyuk (DIN 509) vardır: taş omza kadar gider ve rulmanın yuvarlak köşesi omza tam oturur.",
                  en="Takes the rotor's torque to the gearbox through its spline. At the foot of every ground seat there is a small undercut (DIN 509): the wheel can run up to the shoulder, and the bearing's rounded corner sits flat against it."),
        data=[num("İlk eğilme kritik hızı", "First bending critical speed", f"{thousands(cs[0], -3)} rpm", CALC, "kiriş modeli, rulman rijitliği 100 N/µm (varsayım)", "beam model, bearing stiffness 100 N/µm (assumed)"),
              num("Motorun en büyük torku", "The motor's peak torque", f"{ch['T']:.0f} Nm", CALC, "500 A'de, dönük dört paketle; iki boyutlu alan çözümü", "at 500 A, with the four skewed packs; two-dimensional field solution"),
              num(f"En ince kesitte kayma gerilmesi, {ch['T']:.0f} Nm", f"Shear stress in the thinnest section, {ch['T']:.0f} Nm", f"{ch['neck_MPa']:.0f} MPa", CALC, "Ø26,6 dış, Ø14 delik; çentik etkisi hariç", "26.6 outside, 14 bore; without the notch effect"),
              num(f"Kama dişinde yüzey basıncı, {ch['T']:.0f} Nm", f"Pressure on the spline's flanks, {ch['T']:.0f} Nm", f"{ch['flank_MPa']:.0f} MPa", CALC, "26 mm boy, dişlerin %75'i taşıyor", "26 mm long, 75 % of the teeth carrying"),
              num("Rulman yerleri", "Bearing seats", "35 k5 (+0.002/+0.013), 30 k5 (+0.002/+0.011 mm)", STD, "ISO 286-2"),
              num("Sac paketi yeri", "Lamination seat", f"48 {PACK_FIT['shaft']} (+{PACK_FIT['ei']:.3f}/+{PACK_FIT['es']:.3f} mm)", STD, "ISO 286-2"),
              num("Kama dişi baş çapı", "Spline tip diameter", f"{q['da']:.2f} mm", STD, "DIN 5480-1 (30 mm anma çapıdır)", "DIN 5480-1 (30 is the reference diameter)"),
              num("Taşlama oyukları", "Undercuts", "F0.8×0.3, F0.6×0.3", STD, "DIN 509"),
              num("Diş altı oyukları", "Thread undercuts", "Ø21.7, Ø42.7", STD, "DIN 76-1, adım 1,5", "DIN 76-1, pitch 1.5"),
              num("Keçe yüzeyinin sertliği", "Hardness of the seal track", ("yaklaşık 55 HRC", "about 55 HRC"), OURS, "indüksiyonla; dudak ıslah edilmiş çeliği bu hızda oyar, keçe üreticileri en az 45 HRC ister", "by induction; at this speed the lip would wear a groove into quenched and tempered steel, and seal makers ask for 45 HRC or more"),
              num("Keçe altındaki yüzey hızı, 18 000 d/dk", "Surface speed under the seal at 18 000 rpm", f"{pi * station('seal')[2] / 1000 * 300:.0f} m/s", CALC, comma(f"π × {station('seal')[2]:g} mm × 300 d/s"), f"π × {station('seal')[2]:g} mm × 300 rev/s")])


def stator_hold():
    """How the shield's ten bolts hold the stator by its flange (run_hold.json, hold.py). Every card that says so reads it here:
    Nm at which the faces slip, expected and with the weakest clamping (friction 0.12); one bolt's preload, N (least, usual, most)
    and what of it clamps the faces once they have settled; Hz of the stator turning in its hold; um the faces may slide in a dead short."""
    h = dict(slips=2372.3, slips_least=1253.4, preload=(12538.9, 16979.8, 24986.4), clamp=15206.9, hz=1337.9, before_hz=497.4, slide_um=14.1)      # the solution of 2026-12-22
    f = GEN / "run_hold.json"
    if f.exists():
        d = json.loads(f.read_text(encoding="utf-8"))
        j = d["after"]["joint"]
        h = dict(slips=j["slip_Nm"]["usual_expected"], slips_least=j["slip_Nm"]["usual_least"], preload=tuple(j["preload_N"][k] for k in ("least", "usual", "most")),
                 clamp=j["clamp_N"]["usual_room"], hz=d["after"]["natural_hz"][0], before_hz=d["before"]["natural_hz"][0], slide_um=d["short_circuit"]["faces_slide_um"]["usual_least"])
    return h


def save_sleeve(p, info):
    i, f, w, h, T = p.check(), core_in_sleeve(), coolant(), stator_hold(), peak_torque()["T"]
    return p.save(
        group="stator", density=RHO_ALU, mass_g=round(i["volume_mm3"] * RHO_ALU / 1000, 1), material=dict(tr="EN AW-6082 T6 boru", en="EN AW-6082 T6 tube"),
        process=dict(tr="Kalın etli borudan flanşıyla tek parça tornalanır; flanşın çevresi ve soğutma kanalı dört eksenli tezgâhta frezelenir (kanal Ø13 parmak freze, R1,5 köşeli)",
                     en="Turned from thick-walled tube in one piece with its flange; the flange's outline and the channel are milled on a four-axis machine (channel: 13 mm end mill, 1.5 corner radius)"),
        fit=dict(tr=comma(f"İçine stator paketi sıkı geçer (Ø220 H7/u6, girişim {f['lo']:.3f}–{f['hi']:.3f} mm); kendisi gövdeye boşlukla girer (Ø240 H8/f7), suyu iki o-ring tutar. Flanşı gövde ile ön kapak arasında on M8 ile sıkılır; iki deliği dardır (Ø8,1 H9), statorun açısını onlar verir"),
                 en=f"The stator core is shrunk into it (220 H7/u6, {f['lo']:.3f}–{f['hi']:.3f} mm); the sleeve itself slides into the housing (240 H8/f7) and seals on two o-rings. Its flange is clamped between the housing and the drive-end shield by ten M8; two of the holes are close to their bolts (8.1 H9) and give the stator's angle"),
        note=dict(tr=f"Statorun ısısını suya, torkunu kapağa verir. Neden flanş? İki vidanın ucuyla tutulan bir stator iki noktaya dayanır, yumuşak bir yaya asılı gibi sallanır ve tork hızla yön değiştirince boşluğunu aşıp vidalara çarpar. Flanşı ise on cıvata iki yüzün arasında sıkar: boşluk kalmaz. Seri üretimde de böyle yapılır (BMW i3; Oak Ridge, FY2016 raporu, s. 200). En kötü kısa devrede, cıvatalar en zayıf sıkılmışken, yüzler {h['slide_um']:.0f} µm kayabilir.",
                  en=f"Hands the stator's heat to the coolant and its torque to the shield. Why a flange? A stator held by the tips of two screws rests on two points, swings as on a soft spring and, when the torque turns round fast, crosses its play and knocks. Ten bolts clamp the flange between two faces, and no play is left. Series motors do it so (BMW i3; Oak Ridge, FY2016 report, p. 200). In the worst short circuit, with the weakest clamping, the faces may slide {h['slide_um']:.0f} µm."),
        data=[num("Flanşın kaymadan tuttuğu tork", "Torque the flange holds without slipping", f"{round(h['slips'], -2):.0f} Nm", CALC,
                  f"on M8, yüzlerde sürtünme 0,12 (varsayım); en zayıf sıkmayla {round(h['slips_least'], -1):.0f} Nm. Motorun en büyük torku {T:.0f} Nm", f"ten M8, friction 0.12 between the faces (assumed); {round(h['slips_least'], -1):.0f} Nm with the weakest clamping. The motor's peak torque is {T:.0f} Nm"),
              num("Statorun eksen çevresindeki kendi salınımı", "The stator's own swing about its axis", f"{round(h['hz'], -1):.0f} Hz", CALC, f"motor dişli kutusuna bağlı sayıldı; iki vidayla {round(h['before_hz'], -1):.0f} Hz olurdu", f"the motor taken as bolted to its gearbox; with two screws it would be {round(h['before_hz'], -1):.0f} Hz"),
              num("Basınç kaybı", "Pressure loss", f"{w['dp_bar']:.2f} bar", CALC, "Haaland sürtünmesi, bobin eki ve iki dönüş", "Haaland friction, coil surcharge and two turns"),
              num("Isı geçiş katsayısı", "Heat transfer coefficient", f"{thousands(w['alpha'], -2)} W/m²K", CALC, "Dittus-Boelter, helis ekiyle", "Dittus-Boelter with the coil's factor"),
              num("Debi", "Flow", f"{w['flow']:.0f} l/min", OURS, "50/50 su-glikol", "50/50 water-glycol"),
              num("Suyun hızı", "Speed of the coolant", f"{w['v']:.1f} m/s", CALC, "debi / kesit", "flow / section"),
              num("O-ringlerin ezilmesi", "Squeeze of the o-rings", "14–22 %", CALC, "3,0 ± 0,09 mm kordon, Ø235,1 kanal, Ø240 H8", "3.0 ± 0.09 mm cord, 235.1 groove, 240 H8"),
              num("Kanal kesiti", "Channel section", f"{D.CHANNEL_W:g} × {D.CHANNEL_DEPTH:g} mm", OURS),
              num("Kanalın boyu", "Length of the channel", f"{w['L']:.2f} m", CALC, f"{info['turn'] / 360:.2f} tur".replace(".", ","), f"{info['turn'] / 360:.2f} turns"),
              num("Helis adımı", "Pitch of the helix", f"{info['pitch']:.2f} mm", CALC, "iki bağlantının yerinden", "from where the two ports are"),
              num("Reynolds sayısı", "Reynolds number", thousands(w["Re"], -2), CALC, "50/50 su-glikol, 65 °C", "50/50 water-glycol, 65 °C"),
              num("Çektirme dişleri", "Pulling threads", "3 × M6", OURS)],
        channel=dict(angle0=info["angle0"], z0=info["z0"], turn=info["turn"], dz=info["dz"], pitch=info["pitch"], rib=info["rib"], width=D.CHANNEL_W, depth=D.CHANNEL_DEPTH))


def save_plate(p, info, side):
    i = p.check()
    per = 9549 * 2.5 * ROTOR_KG / D.MAX_RPM / 2
    s1 = 2700 * (D.MAX_RPM * 2 * pi / 60) ** 2 / 4 * (3.33 * (D.END_PLATE_OD / 2000) ** 2 + 0.67 * (D.ROTOR_ID / 2000) ** 2) / 1e6
    F = stack_load()
    de = side == "de"
    # the aluminium disc on the steel shaft: joined warm, and what speed and warmth take from its fit
    T_join, T_run = 150.0, 100.0
    room = A_ALU * (T_join - 20) * D.ROTOR_ID - PACK_FIT["es"]
    spin, warm = s1 / E_ALU * D.ROTOR_ID, (A_ALU - A_STEEL) * (T_run - 20) * D.ROTOR_ID
    fit = f"{PACK_FIT['hole']}/{PACK_FIT['shaft']}"
    return p.save(
        group="rotor", density=RHO_ALU, mass_g=round(i["volume_mm3"] * RHO_ALU / 1000, 1), material=M_ALU,
        process=dict(tr="Tornalanır, sekiz cebi frezelenir; rotor tamamlandıktan sonra balans makinesinde kenarından delinir", en="Turned, its eight pockets milled; drilled at the rim on the balancing machine once the rotor is complete"),
        fit=dict(tr=("Somunun altında sac paketini milin omzuna karşı sıkar" if not de else "Milin Ø56 omzuna dayanır, sac paketini somuna karşı sıkar") + f"; mile {T_join:.0f} °C'ye ısıtılıp geçirilir, Ø48 {fit} (varsayım)",
                 en=("Under the nut, clamps the packs against the shaft's shoulder" if not de else "Bears on the shaft's 56 mm shoulder and clamps the packs against the nut") + f"; shrunk on at {T_join:.0f} °C, 48 {fit} (assumption)"),
        note=dict(tr="Mıknatısları yuvalarında eksenel tutar ve balans için malzeme verir. Alüminyumdur, çünkü çelik olsaydı mıknatısların akısı uçlardan kısa devre olurdu. Yüksek hızda ve sıcakta mildeki geçmesi gevşer; onu yerinde somunun sıkma kuvveti tutar.",
                  en="Keeps the magnets in their pockets along the axis and gives the balancing machine metal to take. It is aluminium because steel would short the magnets' flux at the ends. At high speed and warm its fit on the shaft goes slack; the nut's clamping force holds it in place."),
        data=[num("Alınan balanssızlık", "Unbalance taken out", f"{info['unbalance']:.0f} g·mm", CALC, f"{len(PLATE[side])} deliğin hacmi × yarıçap", f"volume of the {len(PLATE[side])} drillings × radius"),
              num("Bu düzlemde kalabilecek balanssızlık", "Unbalance allowed to remain in this plane", f"{per:.0f} g·mm", CALC, f"ISO 21940-11, G2,5; {ROTOR_KG:.0f} kg rotor, 18 000 d/dk", f"ISO 21940-11, G2.5; {ROTOR_KG:.0f} kg rotor, 18 000 rpm"),
              num("Merkezkaç gerilmesi, 18 000 d/dk", "Centrifugal stress at 18 000 rpm", f"{s1:.0f} MPa", CALC, "delikli disk formülü, cepler hariç; 6082-T6 akma sınırı 250 MPa (EN 755-2)", "disc with a bore, pockets left out; 6082-T6 yields at 250 MPa (EN 755-2)"),
              num("Geçirirken en az boşluk", "Least clearance while joining", f"{room:.2f} mm", CALC, comma(f"çapta: 23.4·10⁻⁶/K × 130 K × 48 mm − {PACK_FIT['es']:.3f} mm"), f"on diameter: 23.4e-6/K × 130 K × 48 mm − {PACK_FIT['es']:.3f} mm"),
              num("Geçmenin gevşemesi, 18 000 d/dk ve 100 °C", "What the fit loses at 18 000 rpm and 100 °C", f"{spin + warm:.3f} mm", CALC,
                  comma(f"çapta: merkezkaç {spin:.3f} + çelikten fazla genleşme {warm:.3f} mm; soğukta ve dururken girişim {PACK_FIT['ei'] - PACK_FIT['ES']:.3f}–{PACK_FIT['es']:.3f} mm"),
                  f"on diameter: rotation {spin:.3f} + more expansion than steel {warm:.3f} mm; the interference is {PACK_FIT['ei'] - PACK_FIT['ES']:.3f}–{PACK_FIT['es']:.3f} mm cold and at rest"),
              num("Sıkma kuvveti", "Clamping force", f"{F / 1000:.0f} kN", CALC, f"somunda {STACK_NM:.0f} Nm, sürtünme 0,12 (varsayım)", f"{STACK_NM:.0f} Nm on the nut, friction 0.12 (assumed)")])


def save_nut(p, which):
    i, n = p.check(), NUTS[which]
    st = which == "stack"
    T = int(STACK_NM) if st else 60
    F = stack_load() if st else nut_load(T, n["d"], n["P"], dk=(n["d"] + n["face"]) / 2)
    return p.save(
        group="rotor" if st else "sensor", density=RHO_STEEL, mass_g=round(i["volume_mm3"] * RHO_STEEL / 1000, 2),
        material=dict(tr="C45, brünir kaplama", en="C45, black oxide"),
        process=dict(tr="Çubuktan tornalanır, dört anahtar yuvası frezelenir", en="Turned from bar, four spanner slots milled"),
        fit=dict(tr=comma(f"M{n['d']:g}×{n['P']:g} – 6H/6g, {T} Nm (varsayım); emniyet sacının bir dişi yuvasına bükülür"), en=f"M{n['d']:g}×{n['P']:g} – 6H/6g, {T} Nm (assumption); one tooth of the tab washer is bent into its slot"),
        note=dict(tr="Dört sac paketini ve iki balans diskini milin omzuna karşı tek parça gibi sıkar." if st else "Resolver rotorunu milin omzuna sıkar. Rotorun açısı kayarsa evirici mıknatısların yerini yanlış bilir.",
                  en="Clamps the four packs and the two discs against the shaft's shoulder as one piece." if st else "Clamps the resolver's rotor to the shaft's shoulder: if its angle moved, the inverter would be wrong about where the magnets are."),
        data=[num("Diş", "Thread", f"M{n['d']:g}×{n['P']:g}", STD, "ISO 68-1 / ISO 965-1"),
              num("Sıkma kuvveti", "Clamping force", f"{F / 1000:.0f} kN", CALC, f"{T} Nm, sürtünme 0,12 (varsayım)", f"{T} Nm, friction 0.12 (assumed)"),
              num("Ölçüler", "Size", f"Ø{n['od']:g} × {n['h']:g} mm", STD if st else OURS, "DIN 981 KM 9'un dış ölçüsü; kalınlığı bizim: 11 yerine 8 mm" if st else "", "outside after DIN 981 KM 9; the thickness is ours: 8 instead of 11 mm" if st else "")])


def save_washer(p, which):
    i, n = p.check(), NUTS[which]
    st = which == "stack"
    return p.save(
        group="rotor" if st else "sensor", density=RHO_STEEL, mass_g=round(i["volume_mm3"] * RHO_STEEL / 1000, 2),
        material=dict(tr="DC04 sac, brünir kaplama", en="DC04 sheet, black oxide"), process=dict(tr="Sacdan kesilir, dişleri bükülür", en="Punched from sheet, its teeth bent"),
        fit=dict(tr="İç dili milin kanalına girer, dış dişlerinden biri somunun yuvasına bükülür", en="Its inner tab sits in the shaft's slot, one of its outer teeth is bent into the nut's"),
        note=dict(tr="Somunun kendiliğinden gevşemesini şekliyle engeller. Diş sayısı tek olduğu için dört yuvadan biri hep bir dişin yakınına gelir.",
                  en="Keeps the nut from working loose by its shape alone. The number of teeth is odd, so one of the four slots always comes close to a tooth."),
        data=[num("Kalınlık", "Thickness", f"{n['t']} mm", STD if st else OURS, "DIN 5406, MB 9" if st else ""),
              num("Dış diş sayısı", "Outer teeth", n["teeth"], STD if st else OURS, "DIN 5406, MB 9" if st else "")])


def overlap(*parts):
    """Volume shared by the solids of finished parts, mm3, pair by pair."""
    return {(a, b): (A ^ B).volume() for k, (a, A) in enumerate(parts) for b, B in parts[k + 1:]}


def main(which=()):
    B = {}
    todo = {"shaft": lambda: (lambda r: (save_shaft(r[0]), r))(shaft()),
            "sleeve": lambda: (lambda r: (save_sleeve(r[0], r[2]), r))(sleeve()),
            "end_plate_de": lambda: (lambda r: (save_plate(r[0], r[2], "de"), r))(end_plate("de")),
            "end_plate_nde": lambda: (lambda r: (save_plate(r[0], r[2], "nde"), r))(end_plate("nde")),
            "stack_nut": lambda: (lambda r: (save_nut(r[0], "stack"), r))(slotted_nut("stack")),
            "stack_washer": lambda: (lambda r: (save_washer(r[0], "stack"), r))(tab_washer("stack")),
            "resolver_nut": lambda: (lambda r: (save_nut(r[0], "resolver"), r))(slotted_nut("resolver")),
            "resolver_washer": lambda: (lambda r: (save_washer(r[0], "resolver"), r))(tab_washer("resolver"))}
    for name, f in todo.items():
        if which and name not in which:
            continue
        i, r = f()
        B[name] = r[1]
        print(f"{name:16s} {i['triangles']:7d} tri  {i['volume_mm3'] / 1000:8.2f} cm3  inverted {i['inverted']}  z {i['lo'][2]:.2f} .. {i['hi'][2]:.2f}")
    if len(B) > 1:
        print("shared volume, mm3:", {f"{a}/{b}": round(v, 4) for (a, b), v in overlap(*B.items()).items() if v > 1e-6} or "none")
    if not which:
        print("spline:", {k: round(v, 3) for k, v in check_spline().items()}, " critical speeds", critical_speed().round(-2).tolist())
        print("coolant:", {k: round(float(v), 3) for k, v in coolant().items()})


if __name__ == "__main__":
    main(sys.argv[1:])
