"""Scene "motor": the triangle meshes our solvers stand on (field.py, stress.py, verify.py).

A small generator of our own: outlines in, second-order triangles out, graded by a size field, with nodes exactly on the
outlines and curved edges along arcs. It works on half of a symmetric cell; mirror() and ring_copies() make the whole
one, so two cut faces of a periodic sector carry the same nodes by construction, and the mesh itself favours no
direction of rotation (a mesh that does shows up as a false cogging torque).

    m = make(lines, regions, size)             # lines: shapely LineStrings, regions: [(polygon, id)], first match wins
    m = mirror(m, 0.0)                         # about the ray at 0 degrees
    m.P (n,2) nodes, m.T (k,6) corners a b c then the middles of ab bc ca, m.R (k,) region ids

Method: the outlines are cut at junctions and corners and seeded by the size field; Delaunay triangulation (Qhull, from
scipy); triangles too large for the size field get their circumcentre as a new node, never inside the diametral circle
of an outline's segment (Chew, Ruppert), so the outlines stay in the triangulation; then the free nodes are smoothed.
"""
from dataclasses import dataclass

import numpy as np
import shapely
from scipy.spatial import Delaunay, cKDTree
from shapely.geometry import LineString
from shapely.ops import linemerge


@dataclass
class Mesh:
    P: np.ndarray            # nodes, corners first
    T: np.ndarray            # (k, 6)
    R: np.ndarray            # region id of each triangle
    nc: int                  # how many of the nodes are corners

    def quality(self):
        a = _angles(self.P, self.T[:, :3])
        return dict(triangles=len(self.T), nodes=len(self.P), min_angle=float(np.degrees(a.min())),
                    under_25=int((np.degrees(a.min(1)) < 25).sum()))


# ------------------------------------------------------------------------------------------------------ the size field
class Size:
    """h(x) = the smallest of h_i + grade * distance to source i, and hmax. Sources are point clouds with one size each."""

    def __init__(self, hmax, grade=0.28):
        self.hmax, self.grade, self.src, self.caps = hmax, grade, {}, []

    def add(self, what, h, step=None):
        """what: a shapely geometry or an array of points that wants elements of size h."""
        if hasattr(what, "geom_type"):
            what = sample(what, (step or h * 0.5))
        what = np.asarray(what, float).reshape(-1, 2)
        key = round(float(np.exp(np.round(np.log(h) / 0.08) * 0.08)), 6)       # few distinct sizes: few search trees
        self.src.setdefault(key, []).append(what)
        self._trees = None
        return self

    def cap(self, polygon, h):
        """No element larger than h inside the polygon."""
        self.caps.append((polygon, h))
        return self.add(polygon.boundary, h)

    _trees = None

    def __call__(self, x):
        x = np.asarray(x, float).reshape(-1, 2)
        if self._trees is None:
            self._trees = [(h, cKDTree(np.concatenate(p))) for h, p in sorted(self.src.items())]
        out = np.full(len(x), float(self.hmax))
        for h, t in self._trees:
            reach = (out.max() - h) / self.grade
            if reach <= 0:
                break
            d, _ = t.query(x, distance_upper_bound=reach)
            out = np.minimum(out, h + self.grade * d)
        for poly, h in self.caps:
            m = shapely.contains_xy(poly, x[:, 0], x[:, 1])
            out[m] = np.minimum(out[m], h)
        return out


def sample(geom, step):
    pts = []
    for g in getattr(geom, "geoms", [geom]):
        if g.geom_type == "Polygon":
            pts += [sample(g.boundary, step)]
        elif g.geom_type == "Point":
            pts += [np.array([[g.x, g.y]])]
        else:
            n = max(1, int(np.ceil(g.length / step)))
            pts += [shapely.get_coordinates(shapely.line_interpolate_point(g, np.linspace(0, g.length, n + 1)))]
    return np.concatenate(pts)


# --------------------------------------------------------------------------------------------------------- the outlines
class Curve:
    """A smooth piece of outline: a fine polyline with its arc length."""

    def __init__(self, c):
        self.c = c
        self.s = np.r_[0.0, np.cumsum(np.hypot(*np.diff(c, axis=0).T))]
        self.L = self.s[-1]

    def at(self, s):
        return np.stack([np.interp(s, self.s, self.c[:, 0]), np.interp(s, self.s, self.c[:, 1])], -1)

    def radius(self):
        """Local radius of curvature at the inner vertices (inf where straight)."""
        d = np.diff(self.c, axis=0)
        L = np.hypot(*d.T)
        a = np.arctan2(d[:, 1], d[:, 0])
        t = np.abs(np.angle(np.exp(1j * np.diff(a))))
        return np.where(t > 1e-5, 0.5 * (L[1:] + L[:-1]) / np.maximum(t, 1e-12), np.inf)


def curves(lines, corner_deg=18.0, grid=1e-6):
    net = shapely.unary_union(shapely.MultiLineString([l for l in lines]), grid_size=grid)
    net = linemerge(net) if net.geom_type != "LineString" else net
    out = []
    for g in getattr(net, "geoms", [net]):
        c = np.asarray(g.coords)
        keep = np.r_[True, np.hypot(*np.diff(c, axis=0).T) > 2 * grid]
        c = c[keep]
        closed = np.hypot(*(c[0] - c[-1])) < 5 * grid
        d = np.diff(c, axis=0)
        a = np.arctan2(d[:, 1], d[:, 0])
        turn = np.abs(np.degrees(np.angle(np.exp(1j * np.diff(a)))))
        cut = list(np.nonzero(turn > corner_deg)[0] + 1)
        if closed:
            last = abs(np.degrees(np.angle(np.exp(1j * (a[0] - a[-1])))))
            if last <= corner_deg and cut:                       # start the ring at one of its corners
                k = cut[0]
                c = np.concatenate([c[k:-1], c[:k + 1]])
                cut = [q - k for q in cut[1:]]
            elif last <= corner_deg and not cut:                 # a smooth ring: two halves
                cut = [len(c) // 2]
        for i, j in zip([0] + cut, cut + [len(c) - 1]):
            if j > i:
                out.append(Curve(c[i:j + 1]))
    return out


def _seed(cv, size, max_turn):
    """Nodes along a curve, as close together as the size field asks for (at most max_turn degrees apart on an arc)."""
    n = max(8, int(cv.L / 0.02)) if cv.L < 40 else 2000
    s = np.linspace(0, cv.L, n + 1)
    h = size(cv.at(s))
    m = np.r_[0.0, np.cumsum(0.5 * (1 / h[1:] + 1 / h[:-1]) * np.diff(s))]
    k = max(1, int(np.ceil(m[-1] - 0.25)))
    d = np.diff(cv.c, axis=0)
    a = np.unwrap(np.arctan2(d[:, 1], d[:, 0]))
    k = max(k, int(np.ceil(np.degrees(np.abs(np.diff(a)).sum()) / max_turn)))
    return np.interp(np.linspace(0, m[-1], k + 1), m, s)


# ------------------------------------------------------------------------------------------------------- triangulating
def _circum(P, T):
    a, b, c = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    ab, ac = b - a, c - a
    d = 2 * (ab[:, 0] * ac[:, 1] - ab[:, 1] * ac[:, 0])
    d = np.where(np.abs(d) < 1e-30, 1e-30, d)
    l1, l2 = (ab ** 2).sum(1), (ac ** 2).sum(1)
    u = np.stack([ac[:, 1] * l1 - ab[:, 1] * l2, ab[:, 0] * l2 - ac[:, 0] * l1], 1) / d[:, None]
    return a + u, np.hypot(*u.T)


def _angles(P, T):
    p = P[T]
    e = np.roll(p, -1, 1) - p
    f = np.roll(p, 1, 1) - p
    c = (e * f).sum(2) / np.maximum(np.linalg.norm(e, axis=2) * np.linalg.norm(f, axis=2), 1e-30)
    return np.arccos(np.clip(c, -1, 1))


def _delaunay(Q):
    """Triangles without the flat ones Qhull leaves along a straight outer edge (its nodes are collinear to 1e-6 only)."""
    T = Delaunay(Q, qhull_options="Qbb Qc Qz Q12").simplices
    p = Q[T]
    e = np.roll(p, -1, 1) - p
    area2 = np.abs(e[:, 0, 0] * e[:, 1, 1] - e[:, 0, 1] * e[:, 1, 0])
    return T[area2 > 4e-5 * np.sqrt((e ** 2).sum(2).max(1))]              # height above 0.04 um


def _classify(x, regions):
    r = np.full(len(x), -1)
    for poly, i in regions:
        left = r < 0
        if left.any():
            m = shapely.contains_xy(poly, x[left, 0], x[left, 1])
            r[np.nonzero(left)[0][m]] = i
    return r


def _edges(T):
    e = np.sort(np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]), 1)
    return np.unique(e, axis=0)


def _spread(c, score, h):
    """The best candidates that keep 0.85 h from one another."""
    order = np.argsort(-score)
    t = cKDTree(c)
    free = np.ones(len(c), bool)
    keep = []
    near = t.query_ball_point(c, 0.85 * h)
    for i in order:
        if free[i]:
            keep.append(i)
            free[near[i]] = False
    return np.array(keep, int)


def make(lines, regions, size, max_turn=24.0, curvature=True, smooth=12, verbose=False):
    """The mesh of everything the regions cover. lines must hold every region's outline."""
    for p, _ in regions:
        shapely.prepare(p)
    cv = [c for c in curves(lines) if c.L > 3e-4]                         # crumbs of overlapping lines are no outline
    if curvature:
        for c in cv:                                                     # arcs ask for elements that follow them
            r = c.radius()
            m = np.isfinite(r) & (r < 60)
            if m.any():
                r = np.convolve(np.pad(r[m], 2, mode="edge"), np.ones(5) / 5, "valid") if m.sum() > 5 else r[m]
                want = np.maximum(np.radians(max_turn) * r, 0.02)
                p = c.c[1:-1][np.isfinite(c.radius()) & (c.radius() < 60)]
                for h in np.unique(np.round(want, 3)):
                    size.add(p[np.round(want, 3) == h], float(h))
    # nodes on the outlines; the curves' ends are shared
    pts, segs = [], []                                                   # segs: node, node, curve, s, s
    ends = {}

    def node(x):
        k = (round(x[0] * 4e3), round(x[1] * 4e3))                         # ends within a quarter of a micrometre are one node
        for dx in (0, -1, 1):
            for dy in (0, -1, 1):
                if (k[0] + dx, k[1] + dy) in ends:
                    return ends[(k[0] + dx, k[1] + dy)]
        pts.append(x)
        ends[k] = len(pts) - 1
        return len(pts) - 1

    for ic, c in enumerate(cv):
        s = _seed(c, size, max_turn)
        x = c.at(s)
        ids = [node(x[0])]
        for q in x[1:-1]:
            pts.append(q)
            ids.append(len(pts) - 1)
        ids.append(node(x[-1]))
        segs += [(ids[i], ids[i + 1], ic, s[i], s[i + 1]) for i in range(len(s) - 1)]

    P = np.array(pts)
    fixed = len(P)
    free = np.zeros((0, 2))
    for it in range(80):
        Q = np.concatenate([P, free])
        T = _delaunay(Q)
        # an outline segment that is not an edge of the triangulation is halved on its curve
        E = _edges(T)
        key = E[:, 0] * len(Q) + E[:, 1]
        sg = np.array([(min(a, b), max(a, b)) for a, b, *_ in segs])
        there = np.isin(sg[:, 0] * len(Q) + sg[:, 1], key)
        if not there.all():
            if len(P) > 60000 or it > 60:
                raise ValueError("the outlines do not settle: two of them run closer than a segment can resolve")
            add = []
            new = []
            for ok, g in zip(there, segs):
                if ok:
                    new.append(g)
                    continue
                a, b, ic, s0, s1 = g
                sm = 0.5 * (s0 + s1)
                add.append(cv[ic].at(sm))
                n = len(P) + len(add) - 1
                new += [(a, n, ic, s0, sm), (n, b, ic, sm, s1)]
            P = np.concatenate([P, np.array(add)])
            segs = new
            # free nodes that now crowd an outline leave
            if len(free):
                free = free[~_crowded(free, P, segs)]
            continue
        mid = Q[T].mean(1)
        reg = _classify(mid, regions)
        Ti = T[reg >= 0]
        cc, rad = _circum(Q, Ti)
        h = size(cc)
        score = rad / (h / np.sqrt(3.0))
        small = np.degrees(_angles(Q, Ti).min(1)) < 24
        cand = (score > 1.22) | (small & (score > 0.85))
        cand &= _classify(cc, regions) >= 0
        if cand.any():
            cc, sc, hh = cc[cand], score[cand], h[cand]
            ok = ~_crowded(cc, P, segs)
            cc, sc, hh = cc[ok], sc[ok], hh[ok]
            if len(cc):
                k = _spread(cc, sc, hh)
                free = np.concatenate([free, cc[k]])
                continue
        break
    if verbose:
        print("  refined in", it, "rounds:", len(P), "+", len(free))
    # smoothing: each free node towards the size-weighted centre of its triangles
    nb = len(P)
    for k in range(smooth):
        Q = np.concatenate([P, free])
        T = _delaunay(Q)
        T = T[_classify(Q[T].mean(1), regions) >= 0]
        a = 0.5 * np.abs(np.cross(np.c_[Q[T[:, 1]] - Q[T[:, 0]], np.zeros(len(T))],
                                  np.c_[Q[T[:, 2]] - Q[T[:, 0]], np.zeros(len(T))])[:, 2])
        c = Q[T].mean(1)
        w = a / size(c) ** 2.5
        W = np.bincount(T.ravel(), np.repeat(w, 3), len(Q))
        X = np.stack([np.bincount(T.ravel(), np.repeat(w * c[:, d], 3), len(Q)) for d in (0, 1)], 1)
        new = X[nb:] / np.maximum(W[nb:, None], 1e-30)
        new = free + 0.8 * (new - free)
        bad = _crowded(new, P, segs) | (W[nb:] <= 0)
        new[bad] = free[bad]
        old, free = free, new
        Q2 = np.concatenate([P, free])
        E = _edges(_delaunay(Q2))
        sg = np.array([(min(a_, b_), max(a_, b_)) for a_, b_, *_ in segs])
        if not np.isin(sg[:, 0] * len(Q2) + sg[:, 1], E[:, 0] * len(Q2) + E[:, 1]).all():
            free = old
            break
    Q = np.concatenate([P, free])
    T = _delaunay(Q)
    R = _classify(Q[T].mean(1), regions)
    T, R = T[R >= 0], R[R >= 0]
    area = np.cross(np.c_[Q[T[:, 1]] - Q[T[:, 0]], np.zeros(len(T))], np.c_[Q[T[:, 2]] - Q[T[:, 0]], np.zeros(len(T))])[:, 2]
    T[area < 0] = T[area < 0][:, [0, 2, 1]]
    # no holes: an edge with one triangle only is a piece of an outline
    e = np.sort(np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]), 1)
    u, count = np.unique(e[:, 0] * len(Q) + e[:, 1], return_counts=True)
    sg = np.array([min(a, b) * len(Q) + max(a, b) for a, b, *_ in segs])
    lone = u[(count == 1) & ~np.isin(u, sg)]
    assert len(lone) == 0 and count.max() == 2, ("the mesh has a hole at", Q[lone // len(Q)][:3].tolist())
    used, inv = np.unique(T, return_inverse=True)
    back = np.full(len(Q), -1)
    back[used] = np.arange(len(used))
    segs = [(back[a], back[b], ic, s0, s1) for a, b, ic, s0, s1 in segs if back[a] >= 0 and back[b] >= 0]
    return _second_order(Q[used], inv.reshape(-1, 3), R, cv, segs)


def _crowded(x, P, segs):
    """True where a point lies in (or almost in) the diametral circle of an outline's segment."""
    s = np.array([(a, b) for a, b, *_ in segs])
    m, r = 0.5 * (P[s[:, 0]] + P[s[:, 1]]), 0.5 * np.hypot(*(P[s[:, 0]] - P[s[:, 1]]).T)
    out = np.zeros(len(x), bool)
    order = np.argsort(r)                                                 # by size classes, each with its own radius
    k = 0
    while k < len(order):
        r0 = r[order[k]]
        j = k + np.searchsorted(r[order[k:]], 1.5 * r0, side="right")
        idx = order[k:j]
        d, i = cKDTree(m[idx]).query(x, k=min(4, len(idx)))
        d, i = d.reshape(len(x), -1), i.reshape(len(x), -1)
        out |= (d < 1.12 * r[idx][i]).any(1)
        k = j
    return out


def _second_order(P, T, R, cv, segs):
    """Adds a node in the middle of every edge; on an outline it sits on the true curve, not on the chord."""
    e = np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]])
    es = np.sort(e, 1)
    u, inv = np.unique(es[:, 0] * len(P) + es[:, 1], return_inverse=True)
    a, b = u // len(P), u % len(P)
    mid = 0.5 * (P[a] + P[b])
    where = {int(k): i for i, k in enumerate(u)}
    for p, q, ic, s0, s1 in segs:
        k = where.get(int(min(p, q) * len(P) + max(p, q)))
        if k is not None:
            mid[k] = cv[ic].at(0.5 * (s0 + s1))
    n = len(P)
    k = inv.reshape(3, -1).T + n
    return Mesh(np.concatenate([P, mid]), np.c_[T, k], R, n)


# ------------------------------------------------------------------------------------------------------- symmetric cells
def _weld(P, T, R, tol=1e-5):
    """Joins nodes that coincide (the seam of a copy)."""
    t = cKDTree(P)
    pairs = t.query_pairs(tol, output_type="ndarray")
    root = np.arange(len(P))
    for a, b in pairs:
        ra, rb = root[a], root[b]
        while root[ra] != ra:
            ra = root[ra]
        while root[rb] != rb:
            rb = root[rb]
        root[max(ra, rb)] = min(ra, rb)
    for i in range(len(root)):
        while root[root[i]] != root[i]:
            root[i] = root[root[i]]
    T = root[T]
    corner = np.zeros(len(P), bool)
    corner[T[:, :3]] = True
    used = np.zeros(len(P), bool)
    used[T] = True
    order = np.r_[np.nonzero(used & corner)[0], np.nonzero(used & ~corner)[0]]
    back = np.full(len(P), -1)
    back[order] = np.arange(len(order))
    return Mesh(P[order], back[T], R, int((used & corner).sum()))


def mirror(m, deg, ids=None):
    """The cell and its mirror image about the ray at `deg`. ids: region id -> its id in the image."""
    a = np.radians(deg)
    n = np.array([-np.sin(a), np.cos(a)])
    P = m.P.copy()
    d = P @ n
    on = np.abs(d) < 2e-5
    P[on] -= d[on, None] * n                                              # the seam lies exactly on the ray
    Q = P - 2 * (P @ n)[:, None] * n
    T = m.T[:, [0, 2, 1, 5, 4, 3]] + len(P)
    R = m.R if ids is None else np.array([ids.get(int(i), int(i)) for i in m.R])
    return _weld(np.concatenate([P, Q]), np.concatenate([m.T, T]), np.concatenate([m.R, R]))


def ring_copies(m, step_deg, n, ids=None):
    """n copies turned by step_deg one after the other. ids(region, copy) -> region id."""
    Ps, Ts, Rs = [], [], []
    for k in range(n):
        a = np.radians(k * step_deg)
        c, s = np.cos(a), np.sin(a)
        Ps.append(m.P @ np.array([[c, s], [-s, c]]))
        Ts.append(m.T + k * len(m.P))
        Rs.append(m.R if ids is None else np.array([ids(int(i), k) for i in m.R]))
    return _weld(np.concatenate(Ps), np.concatenate(Ts), np.concatenate(Rs))


def wedge(r0, r1, a0, a1, tol=1e-5):
    """The ring sector r0..r1, a0..a1 degrees, as a polygon with finely sampled arcs."""
    from shapely.geometry import Polygon
    from lamination import _arc
    outer = _arc((0, 0), r1, a0, a1, tol)
    inner = _arc((0, 0), r0, a1, a0, tol) if r0 > 0 else np.zeros((1, 2))
    return Polygon(np.concatenate([outer, inner]))


def arc_line(r, a0, a1, tol=1e-5):
    from lamination import _arc
    return LineString(_arc((0, 0), r, a0, a1, tol))


def _arc_points(r, a0, a1, tol=1e-5):
    from lamination import _arc
    return _arc((0, 0), r, a0, a1, tol)


def ray(r0, r1, deg):
    a = np.radians(deg)
    u = np.array([np.cos(a), np.sin(a)])
    return LineString([r0 * u, r1 * u])


def plot(ax, m, colours=None, lw=0.25):
    """The mesh drawn on a matplotlib axis, coloured by region."""
    from matplotlib.collections import PolyCollection
    v = m.P[m.T[:, [0, 3, 1, 4, 2, 5]]]
    ids = np.unique(m.R)
    import matplotlib
    cm = matplotlib.colormaps["tab20"]
    col = np.array([cm(i % 20) for i in range(len(ids))])[np.searchsorted(ids, m.R)]
    ax.add_collection(PolyCollection(v, facecolors=col, edgecolors="k", linewidths=lw, alpha=0.8))
    ax.set_aspect("equal")
    ax.autoscale()


if __name__ == "__main__":
    # self test: a ring sector with a hole, its area against the formula
    import time
    from shapely.geometry import Point
    t = time.time()
    ring, hole = wedge(20, 40, 0, 30), Point(29 * np.cos(np.radians(15)), 29 * np.sin(np.radians(15))).buffer(4, 256)
    sz = Size(3.0).add(hole.boundary, 0.4)
    m = make([ring.exterior, hole.exterior], [(hole, 2), (ring, 1)], sz, verbose=True)
    m = mirror(m, 0.0)
    ref = np.pi / 6 * (40 ** 2 - 20 ** 2)
    # exact area of curved second-order triangles: the corner triangle plus 2/3 of each edge's bulge
    p = m.P[m.T]
    tri = 0.5 * ((p[:, 1, 0] - p[:, 0, 0]) * (p[:, 2, 1] - p[:, 0, 1]) - (p[:, 1, 1] - p[:, 0, 1]) * (p[:, 2, 0] - p[:, 0, 0]))
    bulge = 0
    for i, j, k in ((0, 1, 3), (1, 2, 4), (2, 0, 5)):
        q = p[:, k] - 0.5 * (p[:, i] + p[:, j])
        e = p[:, j] - p[:, i]
        bulge = bulge + 2 / 3 * (q[:, 0] * e[:, 1] - q[:, 1] * e[:, 0])
    print(m.quality(), "area", round(float((tri + bulge).sum()), 5), "exact", round(ref, 5), round(time.time() - t, 2), "s")
