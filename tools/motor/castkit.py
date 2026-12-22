"""Scene "motor": the casting kit. How a die casting becomes a mesh here:

1. The cast body is a signed distance field, a compiled function f(x, y, z) in millimetres (negative inside), because
   every root and edge of a casting is rounded and ribs melt into walls: `union`, `cut`, `meet` blend with a true radius.
2. `mesh_field` samples it only in the blocks its surface passes through (marching cubes on a hashed grid), puts every
   vertex back on the true surface and takes the normal from the gradient; `decimate` then takes out every vertex the
   surface does not need, asking the field itself whether the new triangles still lie on it (distance and normal).
3. Machining is solid geometry with exact cutters (`Cutters`: turned profiles, milled planes, drilled and tapped holes
   with a real thread), subtracted with manifold3d. So a machined cylinder is a cylinder, and meets the cast skin at a
   real edge. Every triangle remembers the surface that made it (`Surf`), which becomes its face in the mesh file.
4. `break_edges` runs along every sharp edge the cuts left and takes a small chamfer off, as the deburring brush does.

Memory stays low on purpose: nothing is ever sampled as one dense array.
"""
import ast
import inspect
import math
import textwrap
import time

import numba as nb
import numpy as np
from manifold3d import Manifold, Mesh64, OpType
from numba import njit, prange, types

nb.set_num_threads(min(10, nb.get_num_threads()))
B = 16                                      # cells along a block's edge
SAFE = 2.3                                  # how steep a field may get where several blends pile up (1: a true distance)

T0 = time.time()


def log(*a):
    print(f"[{time.time() - T0:6.1f}s]", *a, flush=True)


# ------------------------------------------------------------------------------------------------ the field's operators
@njit(inline="always")
def union(a, b, r):
    """a or b, their root filled with radius r."""
    if a >= r or b >= r:
        return a if a < b else b
    ua, ub = r - a, r - b
    m = a if a < b else b
    return (r if r > m else m) - math.sqrt(ua * ua + ub * ub)


@njit(inline="always")
def meet(a, b, r):
    """a and b, their edge rounded with radius r."""
    return -union(-a, -b, r)


@njit(inline="always")
def cut(a, b, r):
    """a without b, the edge rounded with radius r."""
    return -union(-a, b, r)


@njit(inline="always")
def box2(x, y, hx, hy, r):
    """A rectangle with corner radius r (half sizes), true distance."""
    qx, qy = abs(x) - hx + r, abs(y) - hy + r
    mx, my = max(qx, 0.0), max(qy, 0.0)
    return min(max(qx, qy), 0.0) + math.sqrt(mx * mx + my * my) - r


@njit(inline="always")
def seg2(x, y, ax, ay, bx, by):
    """Distance to a segment in the plane."""
    ex, ey = bx - ax, by - ay
    px, py = x - ax, y - ay
    t = (px * ex + py * ey) / (ex * ex + ey * ey)
    t = 0.0 if t < 0 else (1.0 if t > 1 else t)
    dx, dy = px - t * ex, py - t * ey
    return math.sqrt(dx * dx + dy * dy)


@njit(inline="always")
def swept(u, v, uc, vc, r, tan_draft):
    """A round boss as a slide forms it: a circle of radius r at (uc, vc), carried along -v (into the wall) and growing
    with the draft."""
    du = abs(u - uc)
    if v >= vc:
        return math.sqrt(du * du + (v - vc) ** 2) - r
    return du - r - (vc - v) * tan_draft


@njit(inline="always")
def smoothstep(a, b, x):
    t = (x - a) / (b - a)
    t = 0.0 if t < 0 else (1.0 if t > 1 else t)
    return t * t * (3 - 2 * t)


class _Bake(ast.NodeTransformer):
    """Turns what a field reads from the tables of dimensions (PORT["x"], D.FEET[0]["z"]) into plain numbers, which is
    all the compiler understands."""

    def __init__(self, names):
        self.names = names

    def _try(self, node):
        root = node
        while isinstance(root, (ast.Subscript, ast.Attribute, ast.Call)):
            root = root.value if not isinstance(root, ast.Call) else root.func
        if isinstance(root, ast.Name) and root.id in self.names:
            try:
                v = eval(compile(ast.Expression(ast.fix_missing_locations(node)), "", "eval"), self.names)
            except Exception:
                return None
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                return ast.copy_location(ast.Constant(v), node)
        return None

    def visit_Subscript(self, node):
        return self._try(node) or self.generic_visit(node)

    def visit_Attribute(self, node):
        return self._try(node) or self.generic_visit(node)


def _baked(fn):
    g = fn.__globals__
    src = textwrap.dedent(inspect.getsource(fn))
    tree = ast.parse(src)
    tree.body[0].decorator_list = []
    local = set(fn.__code__.co_varnames)
    names = {k: v for k, v in g.items() if k not in local}
    tree = ast.fix_missing_locations(_Bake(names).visit(tree))
    out = {}
    exec(compile(tree, fn.__code__.co_filename, "exec"), g, out)
    return out[fn.__name__]


def field(fn):
    """Compiles a field. Not cached: its numbers come from other modules, which numba's cache would not notice."""
    return njit(fastmath=True, error_model="numpy")(_baked(fn))


def helper(fn):
    """A piece used by fields."""
    return njit(inline="always", fastmath=True, error_model="numpy")(_baked(fn))


# ------------------------------------------------------------------------------------------------ marching cubes
def _tables():
    """The 256 cases, derived instead of typed: on every face the runs of inside corners are cut off one by one, so two
    neighbouring cells always agree and the surface is closed. Edge id: axis * 4 + the two other bits."""
    def eid(a, b):
        ax = {1: 0, 2: 1, 4: 2}[a ^ b]
        lo = min(a, b)
        o = [k for k in range(3) if k != ax]
        return ax * 4 + ((lo >> o[0]) & 1) + 2 * ((lo >> o[1]) & 1)
    faces = []
    for ax in range(3):
        u, v = [(1, 2), (2, 0), (0, 1)][ax]
        for side in (0, 1):
            c = [(side << ax) | (i << u) | (j << v) for i, j in ((0, 0), (1, 0), (1, 1), (0, 1))]
            faces.append(c if side else c[::-1])          # counter-clockwise seen from outside
    tab = -np.ones((256, 30), np.int8)
    cnt = np.zeros(256, np.int8)
    for case in range(256):
        nxt = {}
        for c in faces:
            s = [(case >> k) & 1 for k in c]
            for i in range(4):
                if s[i] and not s[i - 1]:                 # a run of inside corners begins at i
                    j = i
                    while s[(j + 1) % 4]:
                        j += 1
                    nxt[eid(c[j % 4], c[(j + 1) % 4])] = eid(c[i - 1], c[i])
        tris = []
        while nxt:
            a = next(iter(nxt))
            loop = [a]
            b = nxt.pop(a)
            while b != a:
                loop.append(b)
                b = nxt.pop(b)
            for i in range(1, len(loop) - 1):
                tris += [loop[0], loop[i + 1], loop[i]]
        tab[case, :len(tris)] = tris
        cnt[case] = len(tris) // 3
    return tab, cnt


MC_TAB, MC_CNT = _tables()


@njit(parallel=True, fastmath=True)
def _coarse(f, lo, h, nb3):
    """The value at every block's centre."""
    nx, ny, nz = nb3
    out = np.empty((nx, ny, nz), np.float32)
    s = B * h
    for i in prange(nx):
        for j in range(ny):
            for k in range(nz):
                out[i, j, k] = f(lo[0] + (i + 0.5) * s, lo[1] + (j + 0.5) * s, lo[2] + (k + 0.5) * s)
    return out


@njit(parallel=True, fastmath=False)
def _eval_blocks(f, blocks, lo, h, out):
    """Samples of the blocks (17 a side); inside a block only the 4-cell cubes near the surface are sampled."""
    lim = SAFE * 2 * h * math.sqrt(3.0)
    for b in prange(len(blocks)):
        gx, gy, gz = blocks[b, 0] * B, blocks[b, 1] * B, blocks[b, 2] * B      # whole numbers: a shared node is the
        o = out[b]                                                              # same number in every block
        done = np.zeros((B + 1, B + 1, B + 1), np.uint8)
        cen = np.empty((4, 4, 4), np.float64)
        for i in range(4):
            for j in range(4):
                for k in range(4):
                    v = f(lo[0] + (gx + i * 4 + 2) * h, lo[1] + (gy + j * 4 + 2) * h, lo[2] + (gz + k * 4 + 2) * h)
                    cen[i, j, k] = v
                    if abs(v) <= lim:
                        for a in range(i * 4, i * 4 + 5):
                            for c in range(j * 4, j * 4 + 5):
                                for d in range(k * 4, k * 4 + 5):
                                    if not done[a, c, d]:
                                        done[a, c, d] = 1
                                        o[a, c, d] = f(lo[0] + (gx + a) * h, lo[1] + (gy + c) * h, lo[2] + (gz + d) * h)
        for i in range(4):
            for j in range(4):
                for k in range(4):
                    v = cen[i, j, k]
                    if abs(v) > lim:
                        for a in range(i * 4, i * 4 + 5):
                            for c in range(j * 4, j * 4 + 5):
                                for d in range(k * 4, k * 4 + 5):
                                    if not done[a, c, d]:
                                        done[a, c, d] = 1
                                        o[a, c, d] = v


@njit(fastmath=False)
def _extract(vals, blocks, lo, h, dims, tab, cnt, hk, hv, V, T, nv, nt):
    """Marching cubes on evaluated blocks; a vertex is found again by the key of its grid edge."""
    mask = len(hk) - 1
    ny, nz = dims[1] * B + 1, dims[2] * B + 1
    for b in range(len(blocks)):
        o = vals[b]
        bx, by, bz = blocks[b, 0] * B, blocks[b, 1] * B, blocks[b, 2] * B
        for i in range(B):
            for j in range(B):
                for k in range(B):
                    c = 0
                    for m in range(8):
                        if o[i + (m & 1), j + ((m >> 1) & 1), k + (m >> 2)] < 0:
                            c |= 1 << m
                    n = cnt[c]
                    if n == 0:
                        continue
                    for t in range(3 * n):
                        e = tab[c, t]
                        ax = e >> 2
                        q0, q1 = e & 1, (e >> 1) & 1
                        if ax == 0:
                            di, dj, dk = 0, q0, q1
                        elif ax == 1:
                            di, dj, dk = q0, 0, q1
                        else:
                            di, dj, dk = q0, q1, 0
                        gi, gj, gk = bx + i + di, by + j + dj, bz + k + dk
                        key = ((np.int64(gi) * ny + gj) * nz + gk) * 3 + ax + 1
                        s = (key * np.int64(0x9E3779B97F4A7C1)) >> 20 & mask
                        while hk[s] != 0 and hk[s] != key:
                            s = (s + 1) & mask
                        if hk[s] == 0:
                            hk[s] = key
                            hv[s] = nv
                            v0 = o[i + di, j + dj, k + dk]
                            v1 = o[i + di + (ax == 0), j + dj + (ax == 1), k + dk + (ax == 2)]
                            w = v0 / (v0 - v1)
                            w = min(max(w, 0.03), 0.97)
                            V[nv, 0] = lo[0] + (gi + (w if ax == 0 else 0.0)) * h
                            V[nv, 1] = lo[1] + (gj + (w if ax == 1 else 0.0)) * h
                            V[nv, 2] = lo[2] + (gk + (w if ax == 2 else 0.0)) * h
                            nv += 1
                        T[nt + t // 3, t % 3] = hv[s]
                    nt += n
    return nv, nt


@njit(inline="always")
def _grad(f, x, y, z, e):
    return ((f(x + e, y, z) - f(x - e, y, z)) / (2 * e), (f(x, y + e, z) - f(x, y - e, z)) / (2 * e),
            (f(x, y, z + e) - f(x, y, z - e)) / (2 * e))


@njit(parallel=True, fastmath=True)
def project(f, V, N, iters, step_max, eps):
    """Newton steps onto f = 0, then the normal. Returns the largest |f| left."""
    n = len(V)
    worst = np.zeros(nb.get_num_threads())
    for i in prange(n):
        x, y, z = float(V[i, 0]), float(V[i, 1]), float(V[i, 2])
        for _ in range(iters):
            v = f(x, y, z)
            gx, gy, gz = _grad(f, x, y, z, 1e-3)
            g2 = gx * gx + gy * gy + gz * gz + 1e-12
            s = -v / g2
            ln = abs(s) * math.sqrt(g2)
            if ln > step_max:
                s *= step_max / ln
            x += s * gx
            y += s * gy
            z += s * gz
        gx, gy, gz = _grad(f, x, y, z, eps)
        ln = math.sqrt(gx * gx + gy * gy + gz * gz) + 1e-20
        N[i, 0], N[i, 1], N[i, 2] = gx / ln, gy / ln, gz / ln
        V[i, 0], V[i, 1], V[i, 2] = x, y, z
        t = nb.get_thread_id()
        r = abs(f(x, y, z)) / ln
        if r > worst[t]:
            worst[t] = r
    return worst.max()


def mesh_field(f, lo, hi, h, name="", chunk=256):
    """The surface f = 0 inside lo..hi, sampled every h mm. Returns V (f32), N (f32), T (i32), closed and on the surface."""
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    lo = lo - h * 0.371                                        # off the round numbers the shapes are drawn with
    dims = np.ceil((hi - lo) / (B * h)).astype(np.int64)
    c = _coarse(f, lo, h, (int(dims[0]), int(dims[1]), int(dims[2])))
    blocks = np.argwhere(np.abs(c) <= SAFE * B * h * math.sqrt(3.0) / 2).astype(np.int32)
    del c
    cap_v, cap_t = len(blocks) * 260 + 10000, len(blocks) * 520 + 20000
    V, T = np.empty((cap_v, 3), np.float32), np.empty((cap_t, 3), np.int32)
    size = 1 << int(math.ceil(math.log2(cap_v * 1.6)))
    hk, hv = np.zeros(size, np.int64), np.empty(size, np.int32)
    nv = nt = 0
    vals = np.empty((chunk, B + 1, B + 1, B + 1), np.float32)
    for s in range(0, len(blocks), chunk):
        bl = blocks[s:s + chunk]
        _eval_blocks(f, bl, lo, h, vals)
        if nv + len(bl) * 1500 > len(V):                       # cannot happen for thin surfaces, but then it grows
            V = np.concatenate([V, np.empty((len(V) // 2, 3), np.float32)])
        if nt + len(bl) * 3000 > len(T):
            T = np.concatenate([T, np.empty((len(T) // 2, 3), np.int32)])
        if nv * 10 > size * 8:
            raise MemoryError("the edge table is full")
        nv, nt = _extract(vals, bl, lo, h, dims, MC_TAB, MC_CNT, hk, hv, V, T, nv, nt)
    del hk, hv, vals
    V, T = V[:nv].copy(), T[:nt].copy()
    N = np.empty_like(V)
    err = project(f, V, N, 5, 0.6 * h, 0.004)
    if open_edges(T, nv):
        a, b = T[:, [0, 1, 2]].ravel().astype(np.int64), T[:, [1, 2, 0]].ravel().astype(np.int64)
        lost = ~np.isin(a * nv + b, b * nv + a)
        cell, cnt = np.unique(np.round(V[a[lost]] / 10).astype(int) * 10, axis=0, return_counts=True)
        o = np.argsort(-cnt)[:20]
        raise AssertionError(f"{name}: the surface is not closed at {[(cell[i].tolist(), int(cnt[i])) for i in o]}")
    log(name, f"field meshed at {h} mm: {len(blocks)} blocks, {nv} vertices, {nt} triangles, off the surface by {err:.5f} mm at most")
    return V, N, T


@njit
def _open_edges(T, off, inc):
    bad = 0
    for v in range(len(off) - 1):
        for q in range(off[v], off[v + 1]):
            t = inc[q]
            for c in range(3):
                if T[t, c] == v:
                    w = T[t, (c + 1) % 3]
                    m = 0
                    for r in range(off[v], off[v + 1]):
                        s = inc[r]
                        for d in range(3):
                            if T[s, d] == w and T[s, (d + 1) % 3] == v:
                                m += 1
                    if m != 1:
                        bad += 1
    return bad


def open_edges(T, nv):
    """How many half edges have no single partner (0: a closed manifold)."""
    off, inc = _csr(T, nv)
    return int(_open_edges(T, off, inc))


# ------------------------------------------------------------------------------------------------ taking out what is flat
@njit
def _csr(T, nv):
    off = np.zeros(nv + 1, np.int32)
    for t in range(len(T)):
        for c in range(3):
            off[T[t, c] + 1] += 1
    for v in range(nv):
        off[v + 1] += off[v]
    pos = off[:-1].copy()
    inc = np.empty(3 * len(T), np.int32)
    for t in range(len(T)):
        for c in range(3):
            v = T[t, c]
            inc[pos[v]] = t
            pos[v] += 1
    return off, inc


MAXK = 14


@njit(inline="always")
def _d2(V, a, b):
    x = float(V[a, 0]) - V[b, 0]
    y = float(V[a, 1]) - V[b, 1]
    z = float(V[a, 2]) - V[b, 2]
    return x * x + y * y + z * z


@njit(parallel=True, fastmath=True)
def _collapse_pass(f, V, N, T, off, inc, order, rstart, region, length, lmax, tol, cosn, qmin, alive):
    """One sweep: removes vertices onto a neighbour where the new fan lies on the field within tol and its interpolated
    normals agree with the field's. Regions run in parallel; a vertex whose ring leaves its region waits for a sweep with
    other regions. Returns the number removed."""
    nreg = len(rstart) - 1
    removed = np.zeros(nreg, np.int64)
    lock = np.zeros(len(V), np.uint8)
    L2, LM2 = length * length, lmax * lmax
    for g in prange(nreg):
        ring = np.empty(MAXK + 2, np.int32)
        nxt = np.empty((MAXK + 2, 2), np.int32)
        score = np.empty(MAXK + 2, np.float64)
        for oi in range(rstart[g], rstart[g + 1]):
            v = order[oi]
            if lock[v]:
                continue
            k = off[v + 1] - off[v]
            if k > MAXK or k < 3:
                continue
            ok = True
            for q in range(k):                                  # the ring's edges, in order round v
                t = inc[off[v] + q]
                if T[t, 0] == v:
                    a, b = T[t, 1], T[t, 2]
                elif T[t, 1] == v:
                    a, b = T[t, 2], T[t, 0]
                else:
                    a, b = T[t, 0], T[t, 1]
                if lock[a] or lock[b] or region[a] != g or region[b] != g:
                    ok = False
                    break
                nxt[q, 0], nxt[q, 1] = a, b
            if not ok:
                continue
            cur = nxt[0, 1]
            ring[0] = nxt[0, 0]
            m = 1
            while cur != ring[0] and m <= k:
                ring[m] = cur
                m += 1
                found = False
                for q in range(k):
                    if nxt[q, 0] == cur:
                        cur = nxt[q, 1]
                        found = True
                        break
                if not found:
                    ok = False
                    break
            if not ok or m != k:
                continue
            # the present worst angle round v: a collapse may not make things worse than this if they are already bad
            now = 1.0
            for i in range(k):
                now = min(now, _quality(V, v, ring[i], ring[(i + 1) % k]))
            need = min(qmin, now)
            for j in range(k):                                  # candidates, scored by shape
                score[j] = -1.0
                w = ring[j]
                if _d2(V, v, w) > L2:
                    continue
                q = 1.0
                for i in range(1, k - 1):
                    a, b = ring[(j + i) % k], ring[(j + i + 1) % k]
                    if i > 1 and _d2(V, w, a) > LM2:
                        q = -1.0
                        break
                    q = min(q, _quality(V, w, a, b))
                    if q < need or not _faces(V, N, w, a, b):
                        q = -1.0
                        break
                if q >= 0:
                    score[j] = q
            for _try in range(3):
                j = -1
                best = 0.0
                for i in range(k):
                    if score[i] > best:
                        best, j = score[i], i
                if j < 0:
                    break
                score[j] = -1.0
                w = ring[j]
                good = True
                for q in range(off[w], off[w + 1]):             # no edge from w to the ring's far side already
                    t = inc[q]
                    for c in range(3):
                        x = T[t, c]
                        if x == w or x == v:
                            continue
                        for i in range(2, k - 1):
                            if ring[(j + i) % k] == x:
                                good = False
                if not good:
                    continue
                for i in range(1, k - 1):
                    a, b = ring[(j + i) % k], ring[(j + i + 1) % k]
                    if not _on(f, V, N, w, a, b, tol, cosn):
                        good = False
                        break
                    if i > 1 and not _on(f, V, N, w, a, a, tol, cosn):
                        good = False
                        break
                if not good:
                    continue
                for q in range(off[v], off[v + 1]):
                    t = inc[q]
                    has = T[t, 0] == w or T[t, 1] == w or T[t, 2] == w
                    if has:
                        alive[t] = 0
                    else:
                        for c in range(3):
                            if T[t, c] == v:
                                T[t, c] = w
                lock[v] = 1
                for i in range(k):
                    lock[ring[i]] = 1
                removed[g] += 1
                break
    return removed.sum()


@njit(inline="always")
def _quality(V, a, b, c):
    """1 for an equilateral triangle, 0 for a sliver."""
    ux, uy, uz = float(V[b, 0]) - V[a, 0], float(V[b, 1]) - V[a, 1], float(V[b, 2]) - V[a, 2]
    vx, vy, vz = float(V[c, 0]) - V[a, 0], float(V[c, 1]) - V[a, 1], float(V[c, 2]) - V[a, 2]
    cx, cy, cz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    ar = math.sqrt(cx * cx + cy * cy + cz * cz)
    s = _d2(V, a, b) + _d2(V, a, c) + _d2(V, b, c)
    return 3.4641016 * ar / (s + 1e-30)


@njit(inline="always")
def _faces(V, N, a, b, c):
    """The flat triangle looks the way its corners' normals look (within about 30 degrees)."""
    ux, uy, uz = float(V[b, 0]) - V[a, 0], float(V[b, 1]) - V[a, 1], float(V[b, 2]) - V[a, 2]
    vx, vy, vz = float(V[c, 0]) - V[a, 0], float(V[c, 1]) - V[a, 1], float(V[c, 2]) - V[a, 2]
    cx, cy, cz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    ln = math.sqrt(cx * cx + cy * cy + cz * cz)
    lim = 0.86 * ln
    return (cx * N[a, 0] + cy * N[a, 1] + cz * N[a, 2] > lim and cx * N[b, 0] + cy * N[b, 1] + cz * N[b, 2] > lim
            and cx * N[c, 0] + cy * N[c, 1] + cz * N[c, 2] > lim)


@njit(inline="always")
def _on(f, V, N, a, b, c, tol, cosn):
    """The middle of a triangle (or of an edge: c = b) against the field: distance and normal."""
    if b == c:
        x, y, z = 0.5 * (float(V[a, 0]) + V[b, 0]), 0.5 * (float(V[a, 1]) + V[b, 1]), 0.5 * (float(V[a, 2]) + V[b, 2])
        nx, ny, nz = N[a, 0] + N[b, 0], N[a, 1] + N[b, 1], N[a, 2] + N[b, 2]
    else:
        x = (float(V[a, 0]) + V[b, 0] + V[c, 0]) / 3
        y = (float(V[a, 1]) + V[b, 1] + V[c, 1]) / 3
        z = (float(V[a, 2]) + V[b, 2] + V[c, 2]) / 3
        nx, ny, nz = N[a, 0] + N[b, 0] + N[c, 0], N[a, 1] + N[b, 1] + N[c, 1], N[a, 2] + N[b, 2] + N[c, 2]
    if abs(f(x, y, z)) > tol:
        return False
    e = 0.004
    gx, gy, gz = _grad(f, x, y, z, e)
    ln = math.sqrt((gx * gx + gy * gy + gz * gz) * (nx * nx + ny * ny + nz * nz)) + 1e-30
    return (gx * nx + gy * ny + gz * nz) / ln > cosn


def decimate(f, V, N, T, tol=0.008, ndev=2.0, lmax=6.0, h=0.4, passes=26, qmin=0.30, name=""):
    """Takes out what the surface does not need. The vertices left are on the true surface with their true normals."""
    cosn = math.cos(math.radians(ndev))
    rng = np.random.default_rng(7)
    size = 14.0
    n0 = len(T)
    lo = V.min(0)
    for p in range(passes):
        length = min(lmax, h * 0.8 * 1.28 ** p)
        off, inc = _csr(T, len(V))
        shift = rng.random(3) * size
        q = np.floor((V - lo + shift) / size).astype(np.int32)
        d = q.max(0) + 1
        key = (q[:, 0] * d[1] + q[:, 1]) * d[2] + q[:, 2]
        order = np.argsort(key, kind="stable").astype(np.int32)
        ks = key[order]
        starts = np.flatnonzero(np.r_[True, ks[1:] != ks[:-1]])
        region = np.empty(len(V), np.int32)
        region[order] = np.repeat(np.arange(len(starts), dtype=np.int32), np.diff(np.r_[starts, len(V)]))
        rstart = np.r_[starts, len(V)].astype(np.int64)
        alive = np.ones(len(T), np.uint8)
        n = _collapse_pass(f, V, N, T, off, inc, order, rstart, region, length, lmax, tol, cosn, qmin, alive)
        T = T[alive > 0]
        used = np.zeros(len(V), bool)
        used[T.ravel()] = True
        new = np.cumsum(used, dtype=np.int32) - 1
        V, N, T = V[used], N[used], new[T]
        if length >= lmax and n < len(V) * 0.004:
            break
    log(name, f"decimated {n0} -> {len(T)} triangles in {p + 1} sweeps (within {tol} mm and {ndev} degrees)")
    return V, N, T


# ------------------------------------------------------------------------------------------------ surfaces and solids
class Surf:
    """One surface: how it was made (for the mesh file) and, where it is analytic, its distance and normal."""

    def __init__(self, material, process, origin=(0, 0, 0), axis=(0, 0, 1), xdir=(1, 0, 0), params=(), kind="free",
                 data=(), brk=None):
        self.args = (material, process, origin, axis, xdir, params)
        self.kind, self.data, self.brk = kind, data, brk        # brk: the edge break where it meets others (None: usual)


class Book:
    """All the surfaces of a part; a triangle carries an index into it."""

    def __init__(self):
        self.s = []

    def add(self, *a, **k):
        self.s.append(Surf(*a, **k))
        return len(self.s) - 1


_EPS = 1e-9


def frame(axis, x=None):
    """A right-handed frame whose third row is the axis."""
    w = np.asarray(axis, float)
    w = w / np.linalg.norm(w)
    if x is None:
        x = (1.0, 0, 0) if abs(w[0]) < 0.9 else (0, 1.0, 0)
    u = np.asarray(x, float) - np.dot(x, w) * w
    u /= np.linalg.norm(u)
    return np.stack([u, np.cross(w, u), w])


def solid(V, N, T, tags, flip):
    """A manifold3d solid from triangles that keep their own normals and surface tags. flip: it is a cutter, so the
    normals it leaves on the part point into it."""
    V = np.asarray(V, np.float64)
    N = np.asarray(N, np.float64) * (-1.0 if flip else 1.0)
    T = np.asarray(T, np.uint64)
    # vertices split for their normals are one point for the topology
    q = np.round(V * 1e6).astype(np.int64)
    _, first, inv = np.unique(q, axis=0, return_index=True, return_inverse=True)
    inv = np.asarray(inv).reshape(-1)
    to = first[inv]
    ids = np.arange(len(V))
    mv = to != ids
    m = Mesh64(vert_properties=np.hstack([V, N]), tri_verts=T, merge_from_vert=ids[mv].astype(np.uint64),
               merge_to_vert=to[mv].astype(np.uint64), face_id=np.asarray(tags, np.uint64))
    s = Manifold(m)
    if s.status().name != "NoError" or s.is_empty():
        raise ValueError(f"not a solid: {s.status()}")
    return s


def unsolid(s):
    """Back to arrays: V, N (unit), T, tags."""
    m = s.to_mesh64()
    p = np.asarray(m.vert_properties)
    T = np.asarray(m.tri_verts).astype(np.int64)
    N = p[:, 3:6].copy()
    N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)
    return p[:, :3].copy(), N, T, np.asarray(m.face_id).astype(np.int64)


# ------------------------------------------------------------------------------------------------ cutters
def revolved(profile, origin, axis, tol=0.003, min_seg=24, x=None):
    """A closed profile [(r, h, tag, (n0, n1) or None)] turned round an axis: the edge from point i to i + 1 makes the
    surface `tag`. The profile runs so that the solid is on its left seen with r to the right and h up (counter-clockwise).
    Points with r = 0 lie on the axis. Returns V, N (outward), T, tags."""
    F = frame(axis, x)
    pts = [(float(p[0]), float(p[1])) for p in profile]
    rmax = max(p[0] for p in pts)
    m = max(min_seg, int(math.ceil(2 * math.pi / (2 * math.acos(max(1 - tol / rmax, 0.2))))))
    m = int(math.ceil(m / 4) * 4)
    th = np.arange(m) * 2 * math.pi / m
    c, s = np.cos(th), np.sin(th)
    Vs, Ns, Ts, Gs = [], [], [], []
    nv = 0
    for i in range(len(pts)):
        (r0, h0), (r1, h1) = pts[i], pts[(i + 1) % len(pts)]
        tag = profile[i][2]
        if r0 <= _EPS and r1 <= _EPS:
            continue
        L = math.hypot(r1 - r0, h1 - h0)
        if L < 1e-12:
            continue
        n = ((h1 - h0) / L, -(r1 - r0) / L)                     # right-hand side of the walk: outward
        n0, n1 = profile[i][3] if len(profile[i]) > 3 and profile[i][3] is not None else (n, n)
        def ringof(r, h, nn):
            if r <= _EPS:
                loc = np.zeros((m, 3)); loc[:, 2] = h
            else:
                loc = np.stack([r * c, r * s, np.full(m, h)], 1)
            return loc, np.stack([nn[0] * c, nn[0] * s, np.full(m, nn[1])], 1)
        a, na = ringof(r0, h0, n0)
        b, nbb = ringof(r1, h1, n1)
        j = np.arange(m)
        k = (j + 1) % m
        t = []
        if r0 > _EPS:
            t.append(np.stack([j, k, m + (k if r1 > _EPS else j)], 1))
        if r1 > _EPS:
            t.append(np.stack([j, m + k, m + j], 1))
        t = np.concatenate(t)
        Vs += [a, b]
        Ns += [na, nbb]
        Ts.append(t + nv)
        Gs.append(np.full(len(t), tag))
        nv += 2 * m
    V = np.concatenate(Vs) @ F + np.asarray(origin, float)
    N = np.concatenate(Ns) @ F
    return V, N, np.concatenate(Ts), np.concatenate(Gs)


def prism(poly, origin, axis, h0, h1, tag_side, tag_top, tag_bottom, x=None):
    """A polygon (k, 2), counter-clockwise, in the frame of `axis` (its u along x), from h0 to h1 along the axis."""
    from trimesh.creation import triangulate_polygon
    from shapely.geometry import Polygon
    F = frame(axis, x)
    poly = np.asarray(poly, float)
    area = 0.5 * np.sum(poly[:, 0] * np.roll(poly[:, 1], -1) - poly[:, 1] * np.roll(poly[:, 0], -1))
    if area < 0:
        poly = poly[::-1]
    k = len(poly)
    vt, ft = triangulate_polygon(Polygon(poly), engine="manifold")
    vt, ft = np.asarray(vt)[:, :2], np.asarray(ft)
    d = np.linalg.norm(vt[:, None] - poly[None], axis=2)        # its vertices are ours, in some order
    ft = d.argmin(1)[ft]
    a, b, c = poly[ft[:, 0]], poly[ft[:, 1]], poly[ft[:, 2]]
    cw = ((b - a)[:, 0] * (c - a)[:, 1] - (b - a)[:, 1] * (c - a)[:, 0]) < 0
    ft[cw] = ft[cw][:, ::-1]
    top = np.c_[poly, np.full(k, h1)]
    bot = np.c_[poly, np.full(k, h0)]
    V, N, T, G = [top, bot], [np.tile([0, 0, 1.0], (k, 1)), np.tile([0, 0, -1.0], (k, 1))], [ft, ft[:, ::-1] + k], \
        [np.full(len(ft), tag_top), np.full(len(ft), tag_bottom)]
    q = np.roll(poly, -1, 0)
    e = q - poly
    n = np.stack([e[:, 1], -e[:, 0]], 1) / np.linalg.norm(e, axis=1, keepdims=True)
    prev, nxt = np.roll(n, 1, 0), np.roll(n, -1, 0)
    sm0 = np.einsum("ij,ij->i", n, prev) > 0.9
    sm1 = np.roll(sm0, -1)
    na = np.where(sm0[:, None], n + prev, n)
    nb_ = np.where(sm1[:, None], n + nxt, n)
    na /= np.linalg.norm(na, axis=1, keepdims=True)
    nb_ /= np.linalg.norm(nb_, axis=1, keepdims=True)
    z = np.zeros(k)
    base = 2 * k
    V += [np.c_[poly, z + h0], np.c_[q, z + h0], np.c_[q, z + h1], np.c_[poly, z + h1]]
    N += [np.c_[na, z], np.c_[nb_, z], np.c_[nb_, z], np.c_[na, z]]
    i = np.arange(k) + base
    T += [np.stack([i, i + k, i + 2 * k], 1), np.stack([i, i + 2 * k, i + 3 * k], 1)]
    G += [np.full(2 * k, tag_side)]
    V = np.concatenate(V) @ F + np.asarray(origin, float)
    return V, np.concatenate(N) @ F, np.concatenate(T), np.concatenate(G)


def rounded_rect(hx, hy, r, cx=0.0, cy=0.0, tol=0.004):
    n = max(3, int(math.ceil((math.pi / 2) / (2 * math.acos(max(1 - tol / r, 0.5))))))
    a = np.linspace(0, math.pi / 2, n + 1)
    out = []
    for k, (sx, sy) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1))):
        b = a + k * math.pi / 2
        out.append(np.stack([cx + sx * (hx - r) + r * np.cos(b), cy + sy * (hy - r) + r * np.sin(b)], 1))
    return np.concatenate(out)


class Cutters:
    """The tools a machining centre would use on one part. Everything is collected and subtracted in one go."""

    def __init__(self, book, material, mirror=False):
        self.book, self.mat, self.solids = book, material, []
        self.mirror = mirror                                    # the part is modelled mirrored in z and turned back at the
                                                                # end, so its threads are cut left-handed here

    # -- the raw move
    def _add(self, arrays):
        self.solids.append(solid(*arrays, flip=True))

    # -- surfaces
    def _turned(self, origin, axis, feed=0.15, nose=0.8, ra=1.6, mode=0, p4=0.0, p5=0.0, bored=False, **k):
        import pmesh as P
        return self.book.add(self.mat, P.BORED if bored else P.TURNED, origin, axis, params=(feed, nose, ra, mode, p4, p5), **k)

    def plane(self, poly, origin, axis, depth, x=None, cutter_r=31.5, feed=0.6, step=45.0, ra=1.6, xdir=None, brk=None):
        """A milled plane: everything of the part above it, inside the polygon, goes. origin: a point of the plane;
        axis: its outward normal; depth: how far up the cutter reaches."""
        import pmesh as P
        F = frame(axis, x)
        t = self.book.add(self.mat, P.FACE_MILLED, origin, axis, F[0] if xdir is None else xdir,
                          (cutter_r, feed, step, ra), kind="plane", data=(origin, axis), brk=brk)
        w = self.book.add(self.mat, P.PLAIN)
        self._add(prism(poly, origin, axis, 0.0, depth, w, w, t, x))
        return t

    def face(self, origin, axis, r, depth, cutter_r=40.0, feed=1.2, ra=1.6, path_r=0.0, step=0.0, xdir=(1, 0, 0), r_in=0.0, brk=None):
        """A round milled face (or a ring, r_in): as `plane`; path_r: the cutter's centre runs round the axis at this
        radius (params[4]), 0: straight along xdir."""
        import pmesh as P
        t = self.book.add(self.mat, P.FACE_MILLED, origin, axis, xdir, (cutter_r, feed, step, ra, path_r), kind="plane",
                          data=(origin, axis), brk=brk)
        w = self.book.add(self.mat, P.PLAIN)
        self._add(revolved([(r_in, 0, t), (r, 0, w), (r, depth, w), (r_in, depth, w)], origin, axis))
        return t

    def spotface(self, origin, axis, r, depth=6.0, feed=0.12, ra=1.6, brk=None):
        """A round seat made by plunging: rings round its axis."""
        import pmesh as P
        t = self._turned(origin, axis, feed, 0.4, ra, 1, kind="plane", data=(origin, axis), brk=brk)
        w = self.book.add(self.mat, P.TURNED, origin, axis, params=(feed, 0.4, ra, 0))
        self._add(revolved([(0, 0, t), (r, 0, w), (r, depth, w), (0, depth, w)], origin, axis))
        return t

    def turned(self, profile, origin=(0, 0, 0), axis=(0, 0, 1), tol=0.003):
        """A turned or bored region: profile [(r, h, tag)] as in `revolved`; the solid is what the tool takes away."""
        self._add(revolved(profile, origin, axis, tol))

    def bore(self, origin, axis, r, depth, cham=0.4, cham_h=None, bottom="flat", feed=0.1, nose=0.4, ra=0.8, over=3.0,
             drilled=False, tol=0.003, brk=None):
        """A plain hole from a face inwards (against the axis): lead-in chamfer (cham wide, cham_h deep), wall, bottom."""
        import pmesh as P
        o = tuple(origin)
        if drilled:
            w = self.book.add(self.mat, P.DRILLED, o, axis, params=(feed, ra), kind="cyl", data=(o, axis, r), brk=brk)
        else:
            w = self._turned(o, axis, feed, nose, ra, 0, kind="cyl", data=(o, axis, r), bored=True, brk=brk)
        ch = cham if cham_h is None else cham_h
        k = self._turned(o, axis, 0.08, 0.4, 1.6, 2, ch / math.hypot(cham, ch), cham / math.hypot(cham, ch)) if cham > 0 else w
        e = self._turned(o, axis, 0.08, 0.4, 1.6, 1, kind="plane", data=(np.asarray(o, float) - np.asarray(axis, float) * depth, axis))
        prof = []
        if bottom == "flat":
            prof += [(0, -depth, e), (r, -depth, w)]
        else:                                                   # a drill's 118 degree point
            prof += [(0, -depth - r / math.tan(math.radians(59)), w), (r, -depth, w)]
        if cham > 0:
            slope = cham / ch
            prof += [(r, -ch, k), (r + cham + over * slope, over, k), (0, over, k)]
        else:
            prof += [(r, over, w), (0, over, w)]
        self._add(revolved(prof, o, axis, tol))
        return w

    def tapped(self, origin, axis, th, major=None, through=None, seg=56, brk=None, start=0.0, play=0.0):
        """A tapped hole: countersink, a real helical thread, the core hole below it with the drill's point.
        th: dict(thread, pitch, minor, core, drill, depth, csk). through: the drill goes on to this depth instead. brk: how
        far the edge is broken where the core hole comes out. start: where round the axis (radians, from frame(axis)) a
        groove's middle comes by half a pitch below the face; play: how far each flank stands off the nominal one."""
        import pmesh as P
        o = tuple(origin)
        major_r = (float(th["thread"][1:].split("x")[0]) if major is None else major) / 2
        minor_r, core_r, csk_r = th["minor"] / 2, th["core"] / 2, th["csk"] / 2
        pitch = th["pitch"]
        t_thr = self.book.add(self.mat, P.ROLLED_THREAD, o, axis, params=(pitch,), kind="free", brk=0.0)
        t_dri = self.book.add(self.mat, P.DRILLED, o, axis, params=(0.16, 3.2), kind="cyl", data=(o, axis, core_r), brk=brk)
        t_csk = self._turned(o, axis, 0.08, 0.4, 1.6, 2, 0.7071, 0.7071)
        depth_thread, drill = th["depth"], through if through is not None else th["drill"]
        zc = csk_r - core_r                                      # the 90 degree countersink ends here
        h0, h1 = 0.4 * pitch, -depth_thread                      # the thread runs out through it, as the tap does
        # the wall is a grid whose rows follow the helix: five to a pitch, along the crests, flanks and roots (60 degree
        # flanks, the root an eighth of the pitch wide). One turn on, a row has become the fifth next.
        flank, half = (major_r - core_r) / math.sqrt(3.0) / pitch, 1 / 16 + play / pitch
        ph = np.array([0.0, 0.5 - half - flank, 0.5 - half, 0.5 + half, 0.5 + half + flank])
        turns = int(math.ceil((h0 - h1) / pitch)) + 2
        lines = np.concatenate([ph + q for q in range(-turns - 1, 2)])
        deep = np.tile(np.array([0.0, 0.0, 1.0, 1.0, 0.0]), turns + 3)
        k = len(lines)
        lev = np.arange(seg) / seg
        H = (lines[None, :] + lev[:, None]) * pitch
        a = 2 * math.pi * lev
        ids = np.empty((seg + 1, k), np.int64)
        pts = []
        cs, sn = np.cos(a + start), np.sin(a + start)
        for c in range(seg):
            for q in range(k):
                if (H[c, q] <= h1 + 1e-6 and q > 0) or (H[c, q] >= h0 - 1e-6 and q > 0 and H[c, q - 1] >= h0 - 1e-6):
                    ids[c, q] = ids[c, q - 1]                    # beyond the thread's ends: one point for all rows
                    continue
                h = min(max(H[c, q], h1), h0)
                fade = min(max((h0 - h) / (0.35 * pitch), 0), 1) * min(max((h - h1) / (1.2 * pitch), 0), 1)
                r = core_r + (major_r - core_r) * deep[q] * fade
                ids[c, q] = len(pts)
                pts.append((r * cs[c], r * sn[c], h))
        ids[seg, :k - 5] = ids[0, 5:]
        ids[seg, k - 5:] = ids[0, k - 1]
        n = len(pts)
        ring = np.stack([cs, sn], 1)
        low = np.c_[core_r * ring, np.full(seg, -drill)]
        Vv = np.concatenate([np.array(pts), low, [[0, 0, -drill - core_r / math.tan(math.radians(59))]], [[0, 0, h0]]])
        i_low, i_tip, i_cap = n, n + seg, n + seg + 1
        T, tg = [], []
        j = np.arange(seg)
        jn = (j + 1) % seg

        def quads(a0, a1, b1, b0, tag):                          # a: lower edge, b: upper edge
            for tri in (np.stack([a0, a1, b1], 1), np.stack([a0, b1, b0], 1)):
                real = (tri[:, 0] != tri[:, 1]) & (tri[:, 1] != tri[:, 2]) & (tri[:, 0] != tri[:, 2])
                T.append(tri[real]); tg.append(np.full(real.sum(), tag))
        for q in range(k - 1):
            quads(ids[:-1, q], ids[1:, q], ids[1:, q + 1], ids[:-1, q + 1], t_thr)
        bot, top = ids[:-1, 0], ids[:-1, k - 1]
        quads(i_low + j, i_low + jn, bot[jn], bot, t_dri)
        T.append(np.stack([i_low + jn, i_low + j, np.full(seg, i_tip)], 1)); tg.append(np.full(seg, t_dri))
        T.append(np.stack([top, top[jn], np.full(seg, i_cap)], 1)); tg.append(np.full(seg, t_csk))
        T, tg = np.concatenate(T), np.concatenate(tg)
        if self.mirror:
            Vv[:, 1] *= -1
            T = T[:, ::-1]
        F = frame(axis)
        V, N, T = flat_split(Vv @ F + np.asarray(o, float), T, 28.0, tg)
        self._add((V, N, T, tg))
        self._add(revolved([(0, -zc - 0.3, t_csk), (core_r - 0.3, -zc - 0.3, t_csk), (csk_r + 2.0, 2.0, t_csk), (0, 2.0, t_csk)], o, axis))
        return t_thr

    def through(self, origin, axis, r, length, cham0=0.5, cham1=0.5, feed=0.16, ra=3.2, over=3.0):
        """A drilled hole through a plate, from the face at `origin` against the axis, both rims chamfered."""
        import pmesh as P
        o = tuple(origin)
        w = self.book.add(self.mat, P.DRILLED, o, axis, params=(feed, ra), kind="free")
        k = self._turned(o, axis, 0.08, 0.4, 1.6, 2, 0.7071, 0.7071)
        L = length
        self._add(revolved([(0, -L - over, k), (r + cham1 + over, -L - over, k), (r, -L + cham1, w), (r, -cham0, k),
                            (r + cham0 + over, over, k), (0, over, k)], o, axis))
        return w

    def union(self):
        return Manifold.batch_boolean(self.solids, OpType.Add)


def flat_split(V, T, crease_deg, tags=None):
    """Splits vertices where neighbouring triangles turn by more than the crease (or change tag) and gives each corner
    the area-weighted normal of its smooth neighbours. For small made-up meshes (cutters), not for the castings."""
    V, T = np.asarray(V, float), np.asarray(T)
    fn = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
    ar = np.linalg.norm(fn, axis=1, keepdims=True)
    u = fn / np.maximum(ar, 1e-300)
    corner = T.ravel()
    tri = np.repeat(np.arange(len(T)), 3)
    order = np.argsort(corner, kind="stable")
    cs, ts = corner[order], tri[order]
    n_out = np.empty((len(corner), 3))
    lim = math.cos(math.radians(crease_deg))
    tg = np.zeros(len(T), int) if tags is None else np.asarray(tags)
    _corner_normals(cs, ts, order, fn, u, ar[:, 0], tg, lim, n_out)
    q = np.concatenate([corner[:, None], np.round(n_out * 1e4).astype(np.int64)], 1)
    _, first, inv = np.unique(q, axis=0, return_index=True, return_inverse=True)
    return V[corner[first]], n_out[first], np.asarray(inv).reshape(-1, 3)


@njit
def _corner_normals(cs, ts, order, fn, u, ar, tg, lim, out):
    n = len(cs)
    i = 0
    while i < n:
        j = i
        while j < n and cs[j] == cs[i]:
            j += 1
        for a in range(i, j):
            ta = ts[a]
            sx = sy = sz = 0.0
            for b in range(i, j):
                tb = ts[b]
                if tg[tb] == tg[ta] and (ta == tb or u[ta, 0] * u[tb, 0] + u[ta, 1] * u[tb, 1] + u[ta, 2] * u[tb, 2] > lim):
                    sx += fn[tb, 0]
                    sy += fn[tb, 1]
                    sz += fn[tb, 2]
            ln = math.sqrt(sx * sx + sy * sy + sz * sz)
            if ln < 1e-300:
                sx, sy, sz, ln = u[ta, 0], u[ta, 1], u[ta, 2], 1.0
            o = order[a]
            out[o, 0], out[o, 1], out[o, 2] = sx / ln, sy / ln, sz / ln
        i = j


# ------------------------------------------------------------------------------------------------ the deburring brush
def _surface(book, tag, f_vec):
    """Distance and normal of a surface as numpy functions; None when it has no simple form."""
    s = book.s[tag]
    if s.kind == "cast":
        return f_vec
    if s.kind == "plane":
        o, a = np.asarray(s.data[0], float), np.asarray(s.data[1], float)
        a = a / np.linalg.norm(a)
        return lambda p: ((p - o) @ a, np.broadcast_to(a, p.shape).copy())
    if s.kind == "cyl":                                          # a hole: the metal is outside the radius
        o, a, r = np.asarray(s.data[0], float), np.asarray(s.data[1], float), s.data[2]
        a = a / np.linalg.norm(a)

        def g(p):
            q = p - o
            q = q - (q @ a)[:, None] * a
            d = np.linalg.norm(q, axis=1)
            return r - d, -q / np.maximum(d, 1e-12)[:, None]
        return g
    return None


@njit(parallel=True)
def _field_vec(f, P, out):
    for i in prange(len(P)):
        x, y, z = P[i, 0], P[i, 1], P[i, 2]
        out[i, 0] = f(x, y, z)
        g = _grad(f, x, y, z, 2e-3)
        out[i, 1], out[i, 2], out[i, 3] = g


def field_normals(f, P):
    out = np.empty((len(P), 4))
    _field_vec(f, np.ascontiguousarray(P, np.float64), out)
    n = out[:, 1:]
    ln = np.linalg.norm(n, axis=1)
    return out[:, 0] / np.maximum(ln, 1e-9), n / np.maximum(ln, 1e-9)[:, None]


def _chains(E):
    """Directed edges (k, 2) joined to polylines: list of (index array, closed)."""
    nxt, indeg = {}, {}
    for a, b in E:
        nxt.setdefault(int(a), []).append(int(b))
        indeg[int(b)] = indeg.get(int(b), 0) + 1
    out = []
    starts = [a for a in nxt if indeg.get(a, 0) == 0] + list(nxt)
    for a in starts:
        while nxt.get(a):
            ch = [a]
            c = a
            while nxt.get(c):
                c = nxt[c].pop()
                ch.append(c)
                if c == a:
                    break
            out.append((np.array(ch[:-1]) if ch[-1] == a and len(ch) > 2 else np.array(ch), ch[-1] == a and len(ch) > 2))
    return out


def _runs(x, mask, closed, least):
    """Stretches of a sampled loop where mask holds, each at least `least` points long."""
    n = len(x)
    if closed and mask.all():
        return [(x, True)]
    if not mask.any():
        return []
    if closed:
        s = int(np.flatnonzero(~mask)[0])
        x, mask = np.roll(x, -s, 0), np.roll(mask, -s)
    e = np.flatnonzero(np.diff(np.r_[0, mask.astype(int), 0]))
    return [(x[a:b], False) for a, b in zip(e[::2], e[1::2]) if b - a >= least]


def _tube(x, closed, sa, sb, c, step, book, ga, tag_brk, tubes, name):
    """One stretch of an edge: a three-sided cutter along it that takes c off either face."""
    import pmesh as P
    for _ in range(5):                                          # onto both surfaces
        d1, n1 = sa(x)
        d2, n2 = sb(x)
        cc = np.einsum("ij,ij->i", n1, n2)
        det = np.maximum(1 - cc * cc, 0.1)
        l1, l2 = (d1 - cc * d2) / det, (d2 - cc * d1) / det
        st = l1[:, None] * n1 + l2[:, None] * n2
        ln = np.linalg.norm(st, axis=1, keepdims=True)
        x = x - st * np.minimum(1, 0.1 / np.maximum(ln, 1e-9))
    n1, n2 = sa(x)[1], sb(x)[1]
    cc = np.einsum("ij,ij->i", n1, n2)
    # the edge's direction from the faces themselves (steadier than differences), turned the way the chain runs
    tn = np.cross(n1, n2)
    tn /= np.maximum(np.linalg.norm(tn, axis=1, keepdims=True), 1e-9)
    run = np.roll(x, -1, 0) - np.roll(x, 1, 0) if closed else np.gradient(x, axis=0)
    tn *= np.sign(np.einsum("ij,ij->i", tn, run))[:, None]
    e_a, e_b = np.cross(n1, tn), np.cross(tn, n2)               # from the edge into each face
    m = len(x)
    ang = np.degrees(np.arccos(np.clip(cc, -1, 1)))
    w = c * np.clip((ang - 24) / 20, 0, 1)
    if not closed:
        q = np.minimum(np.arange(m), np.arange(m)[::-1]) * step
        w = w * np.clip(q / 1.0, 0, 1)
    if w.max() < 0.02:
        return 0
    if tag_brk.get("t") is None:
        tag_brk["t"] = book.add(book.s[ga].args[0], P.PLAIN, kind="free")
    tg = tag_brk["t"]
    dr = _unit_rows(e_a - e_b)
    bis = _unit_rows(n1 + n2)
    lift = (0.03 * np.clip(1 - w / 0.03, 0, 1))[:, None] * bis
    over = 0.12
    A = x + w[:, None] * e_a + over * dr + lift
    Bp = x + w[:, None] * e_b - over * dr + lift
    for q, sf in ((A, sa), (Bp, sb)):                           # both rims must stand clear of the metal
        d, n = sf(q)
        q += np.maximum(0.02 - d, 0)[:, None] * n
    O = x + (0.3 + 0.6 * w[:, None]) * bis
    Vt = np.concatenate([A, Bp, O])
    i = np.arange(m if closed else m - 1)
    j = (i + 1) % m

    def strip(p0, p1):
        return np.concatenate([np.stack([p0 + i, p1 + i, p1 + j], 1), np.stack([p0 + i, p1 + j, p0 + j], 1)])
    T3 = [strip(0, m), strip(m, 2 * m), strip(2 * m, 0)]
    if not closed:
        T3 += [np.array([[0, 2 * m, m]]), np.array([[m - 1, 2 * m - 1, 3 * m - 1]])]
    Tt = np.concatenate(T3)
    if np.einsum("ij,ij->i", Vt[Tt[:, 0]], np.cross(Vt[Tt[:, 1]], Vt[Tt[:, 2]])).sum() < 0:
        Tt = Tt[:, ::-1]
    # the normals this cutter leaves: each face's own at its rim, turning to the other's across the chamfer
    Nn = np.concatenate([-_unit_rows(n1 + 0.35 * bis), -_unit_rows(n2 + 0.35 * bis), bis])
    try:
        tubes.append(solid(Vt, Nn, Tt, np.full(len(Tt), tg), flip=True))
        return 1
    except ValueError as err:
        log(name, "edge skipped", len(x), err)
        return 0


def break_edges(s, book, f, width=0.25, step=0.45, rule=None, name=""):
    """Takes a small chamfer off every sharp outer edge between two surfaces that have a simple form (planes, bores, the
    cast skin). The chamfer's normals turn from one face's to the other's, as a brushed edge does.
    rule(tag_a, tag_b) -> width in mm, or None for the usual one, 0 for none."""
    V, N, T, G = unsolid(s)
    q = np.round(V * 2e5).astype(np.int64)
    _, pid = np.unique(q, axis=0, return_inverse=True)
    pid = np.asarray(pid).reshape(-1)
    pos = np.zeros((pid.max() + 1, 3))
    pos[pid] = V
    a = pid[T[:, [0, 1, 2]]].ravel()
    b = pid[T[:, [1, 2, 0]]].ravel()
    t = np.repeat(np.arange(len(T)), 3)
    lo, hi = np.minimum(a, b), np.maximum(a, b)
    key = lo * (pid.max() + 1) + hi
    o = np.argsort(key, kind="stable")
    k = key[o]
    pair = np.flatnonzero(k[1:] == k[:-1])
    e1, e2 = o[pair], o[pair + 1]
    dif = G[t[e1]] != G[t[e2]]
    e1, e2 = e1[dif], e2[dif]
    g1, g2 = G[t[e1]], G[t[e2]]
    swap = g1 > g2
    e1, e2 = np.where(swap, e2, e1), np.where(swap, e1, e2)      # e1 always on the smaller tag
    g1, g2 = G[t[e1]], G[t[e2]]
    fv = lambda p: field_normals(f, p)
    tubes, made = [], 0
    pairs = np.unique(np.stack([g1, g2], 1), axis=0)
    tag_brk = {}
    for ga, gb in pairs:
        sa, sb = _surface(book, ga, fv), _surface(book, gb, fv)
        if sa is None or sb is None:
            continue
        c = rule(ga, gb) if rule else None
        if c is None:
            c = min([x for x in (book.s[ga].brk, book.s[gb].brk) if x is not None], default=width)
        if c <= 0:
            continue
        m = (g1 == ga) & (g2 == gb)
        E = np.stack([a[e1[m]], b[e1[m]]], 1)                    # runs with surface a on its left
        for ch, closed in _chains(E):
            p = pos[ch]
            if closed:
                p = np.vstack([p, p[:1]])
            L = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
            if L[-1] < 1.5:
                continue
            n = max(8, int(math.ceil(L[-1] / step)))
            sample = np.linspace(0, L[-1], n + 1)
            if closed:
                sample = sample[:-1]
            x0 = np.stack([np.interp(sample, L, p[:, i]) for i in range(3)], 1)
            # only where the two faces really meet at an edge: where they run into each other smoothly there is nothing
            # to break. Such stretches split the loop into runs.
            n1, n2 = sa(x0)[1], sb(x0)[1]
            t0 = np.roll(x0, -1, 0) - np.roll(x0, 1, 0) if closed else np.gradient(x0, axis=0)
            t0 /= np.maximum(np.linalg.norm(t0, axis=1, keepdims=True), 1e-12)
            sharp = (np.einsum("ij,ij->i", n1, n2) < 0.9) & (np.einsum("ij,ij->i", np.cross(n1, t0), n2) < -0.2)
            for x, whole in _runs(x0, sharp, closed, max(4, int(1.2 / step))):
                made += _tube(x, whole, sa, sb, c, step, book, ga, tag_brk, tubes, name)
    if not tubes:
        return s
    out = s - Manifold.batch_boolean(tubes, OpType.Add)
    log(name, f"{made} edges broken")
    return out


def _unit_rows(a):
    return a / np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-12)


# ------------------------------------------------------------------------------------------------ what the die leaves
def _arc(cx, cy, rx, ry, a0, a1):
    n = max(3, int(abs(a1 - a0) / 15) + 1)
    a = np.radians(np.linspace(a0, a1, n))
    return [(cx + rx * math.cos(t), cy + ry * math.sin(t)) for t in a]


def _font():
    """A single-stroke alphabet, as an engraving cutter writes it into a die: capital height 1, round ends."""
    dot = lambda x, y: [(x, y), (x + 0.004, y)]
    o = lambda cx, cy, rx, ry: _arc(cx, cy, rx, ry, 90, 450)
    s = [_arc(0.3, 0.745, 0.27, 0.255, 25, 180) + _arc(0.3, 0.745, 0.27, 0.225, 195, 270) + _arc(0.3, 0.26, 0.3, 0.26, 90, -155)]
    g = [_arc(0.34, 0.5, 0.34, 0.5, 50, 335) + [(0.66, 0.45), (0.4, 0.45)]]
    c = [_arc(0.34, 0.5, 0.34, 0.5, 50, 310)]
    u = [[(0, 1), (0, 0.3)] + _arc(0.3, 0.3, 0.3, 0.3, 180, 360) + [(0.6, 1)]]
    p = [(0, 0), (0, 1), (0.32, 1)] + _arc(0.32, 0.73, 0.27, 0.27, 90, -90) + [(0, 0.46)]
    six = [(0.45, 1), (0.28, 0.86), (0.12, 0.64), (0.02, 0.38)]
    F = {
        "A": [[(0, 0), (0.32, 1), (0.64, 0)], [(0.11, 0.33), (0.53, 0.33)]],
        "B": [[(0, 0), (0, 1), (0.32, 1)] + _arc(0.32, 0.76, 0.24, 0.24, 90, -90) + [(0, 0.52)], [(0.32, 0.52)] + _arc(0.34, 0.26, 0.26, 0.26, 90, -90) + [(0, 0)]],
        "C": c, "D": [[(0, 0), (0, 1), (0.26, 1)] + _arc(0.26, 0.5, 0.36, 0.5, 90, -90) + [(0, 0)]],
        "E": [[(0.54, 1), (0, 1), (0, 0), (0.54, 0)], [(0, 0.52), (0.44, 0.52)]], "F": [[(0.54, 1), (0, 1), (0, 0)], [(0, 0.52), (0.44, 0.52)]],
        "G": g, "H": [[(0, 0), (0, 1)], [(0.6, 0), (0.6, 1)], [(0, 0.52), (0.6, 0.52)]], "I": [[(0, 0), (0, 1)]],
        "J": [[(0.4, 1), (0.4, 0.22)] + _arc(0.2, 0.22, 0.2, 0.22, 0, -170)], "K": [[(0, 0), (0, 1)], [(0.56, 1), (0, 0.4)], [(0.19, 0.6), (0.58, 0)]],
        "L": [[(0, 1), (0, 0), (0.5, 0)]], "M": [[(0, 0), (0, 1), (0.37, 0.35), (0.74, 1), (0.74, 0)]], "N": [[(0, 0), (0, 1), (0.6, 0), (0.6, 1)]],
        "O": [o(0.35, 0.5, 0.35, 0.5)], "P": [p], "Q": [o(0.35, 0.5, 0.35, 0.5), [(0.42, 0.24), (0.7, -0.04)]], "R": [p, [(0.3, 0.46), (0.6, 0)]],
        "S": s, "T": [[(0, 1), (0.6, 1)], [(0.3, 1), (0.3, 0)]], "U": u, "V": [[(0, 1), (0.31, 0), (0.62, 1)]],
        "W": [[(0, 1), (0.21, 0), (0.43, 0.78), (0.65, 0), (0.86, 1)]], "X": [[(0, 0), (0.6, 1)], [(0, 1), (0.6, 0)]],
        "Y": [[(0, 1), (0.31, 0.45), (0.62, 1)], [(0.31, 0.45), (0.31, 0)]], "Z": [[(0, 1), (0.58, 1), (0, 0), (0.58, 0)]],
        "l": [[(0, 0), (0, 1)]], "i": [[(0, 0), (0, 0.68)], dot(0, 0.95)],
        "g": [o(0.24, 0.36, 0.24, 0.33), [(0.48, 0.69), (0.48, -0.08)] + _arc(0.24, -0.08, 0.24, 0.2, 0, -155)],
        "0": [o(0.29, 0.5, 0.29, 0.5)], "1": [[(0.02, 0.78), (0.26, 1), (0.26, 0)]],
        "2": [_arc(0.29, 0.71, 0.29, 0.29, 165, -35) + [(0, 0), (0.58, 0)]],
        "3": [_arc(0.28, 0.76, 0.25, 0.24, 150, -90), _arc(0.28, 0.265, 0.29, 0.265, 90, -150)],
        "4": [[(0.42, 0), (0.42, 1), (0, 0.29), (0.6, 0.29)]], "5": [[(0.52, 1), (0.08, 1), (0.04, 0.53)] + _arc(0.27, 0.32, 0.29, 0.32, 125, -145)],
        "6": [o(0.29, 0.31, 0.29, 0.31), six], "7": [[(0, 1), (0.56, 1), (0.19, 0)]], "8": [o(0.29, 0.765, 0.235, 0.235), o(0.29, 0.265, 0.29, 0.265)],
        "9": [o(0.29, 0.69, 0.29, 0.31), [(0.58 - x, 1 - y) for x, y in six]],
        "-": [[(0.04, 0.46), (0.36, 0.46)]], ".": [dot(0, 0)], ":": [dot(0, 0.1), dot(0, 0.6)], ">": [[(0, 0.86), (0.5, 0.5), (0, 0.14)]],
        "<": [[(0.5, 0.86), (0, 0.5), (0.5, 0.14)]], "/": [[(0, -0.05), (0.42, 1.05)]], "+": [[(0, 0.46), (0.5, 0.46)], [(0.25, 0.21), (0.25, 0.71)]],
    }
    F["İ"] = F["I"] + [dot(0, 1.25)]
    F["Ü"] = u + [dot(0.16, 1.25), dot(0.44, 1.25)]
    F["Ö"] = F["O"] + [dot(0.21, 1.25), dot(0.49, 1.25)]
    F["Ğ"] = g + [_arc(0.34, 1.33, 0.15, 0.13, 200, 340)]
    F["Ş"] = s + [[(0.3, 0), (0.27, -0.12), (0.37, -0.19), (0.24, -0.28)]]
    F["Ç"] = c + [[(0.34, 0), (0.31, -0.12), (0.41, -0.19), (0.28, -0.28)]]
    return F


FONT = _font()


@njit(parallel=True, fastmath=True)
def _mark_field(f, P, seg, poly, O, A, C, w, H, draft, sunk, out):
    """The solid of one mark at world points P: strokes (or a filled outline) seen along the die's pull, standing H above
    the cast skin and following it (h = the skin's own distance), flanks drafted; sunk: the tool that presses it in."""
    for i in prange(len(P)):
        x, y, z = P[i, 0], P[i, 1], P[i, 2]
        a = (x - O[0]) * A[0] + (y - O[1]) * A[1] + (z - O[2]) * A[2]
        b = (x - O[0]) * C[0] + (y - O[1]) * C[1] + (z - O[2]) * C[2]
        d = 1e9
        inside = False
        for k in range(len(seg)):
            d = min(d, seg2(a, b, seg[k, 0], seg[k, 1], seg[k, 2], seg[k, 3]))
            if poly and (seg[k, 1] > b) != (seg[k, 3] > b):
                if a < seg[k, 0] + (b - seg[k, 1]) * (seg[k, 2] - seg[k, 0]) / (seg[k, 3] - seg[k, 1]):
                    inside = not inside
        d = (-d if inside else d) if poly else d - 0.5 * w
        h = f(x, y, z)
        if sunk:
            out[i] = max(meet(d - (h + H) * draft, -h - H, 0.08), h - 0.6)
        else:
            out[i] = max(meet(d + h * draft, h - H, 0.13), -h - 0.4)


@njit
def _extract_dense(v, tab, cnt):
    """Marching cubes on one small dense grid: vertices in grid units."""
    nx, ny, nz = v.shape
    ids = -np.ones((nx, ny, nz, 3), np.int32)
    V, T = [], []
    n = 0
    for i in range(nx - 1):
        for j in range(ny - 1):
            for k in range(nz - 1):
                c = 0
                for m in range(8):
                    if v[i + (m & 1), j + ((m >> 1) & 1), k + (m >> 2)] < 0:
                        c |= 1 << m
                for t in range(cnt[c]):
                    tri = [0, 0, 0]
                    for q in range(3):
                        e = tab[c, 3 * t + q]
                        ax = e >> 2
                        q0, q1 = e & 1, (e >> 1) & 1
                        if ax == 0:
                            p = (i, j + q0, k + q1)
                        elif ax == 1:
                            p = (i + q0, j, k + q1)
                        else:
                            p = (i + q0, j + q1, k)
                        if ids[p[0], p[1], p[2], ax] < 0:
                            v0 = v[p]
                            v1 = v[p[0] + (ax == 0), p[1] + (ax == 1), p[2] + (ax == 2)]
                            s = min(max(v0 / (v0 - v1), 0.02), 0.98)
                            V.append((p[0] + (s if ax == 0 else 0.0), p[1] + (s if ax == 1 else 0.0), p[2] + (s if ax == 2 else 0.0)))
                            ids[p[0], p[1], p[2], ax] = n
                            n += 1
                        tri[q] = ids[p[0], p[1], p[2], ax]
                    T.append((tri[0], tri[1], tri[2]))
    return V, T


def data_matrix(text):
    """ECC 200 (ISO/IEC 16022), square, ASCII encodation: a boolean grid, dark = True, row 0 on top."""
    cw, i = [], 0
    while i < len(text):
        if text[i:i + 2].isdigit() and len(text[i:i + 2]) == 2:
            cw.append(130 + int(text[i:i + 2]))
            i += 2
        else:
            cw.append(ord(text[i]) + 1)
            i += 1
    n, data, ecc = next(q for q in ((10, 3, 5), (12, 5, 7), (14, 8, 10), (16, 12, 12), (18, 18, 14), (20, 22, 18), (22, 30, 20), (24, 36, 24),
                                    (26, 44, 28)) if q[1] >= len(cw))
    if len(cw) < data:
        cw.append(129)
    while len(cw) < data:
        r = 129 + (149 * (len(cw) + 1)) % 253 + 1
        cw.append(r if r <= 254 else r - 254)
    exp, lg, x = [0] * 512, [0] * 256, 1
    for k in range(255):
        exp[k], lg[x] = x, k
        x <<= 1
        if x > 255:
            x ^= 0x12D
    for k in range(255, 512):
        exp[k] = exp[k - 255]
    mul = lambda a, b: exp[lg[a] + lg[b]] if a and b else 0
    gen = [1]
    for k in range(1, ecc + 1):
        nxt = gen + [0]
        for j, g in enumerate(gen):
            nxt[j + 1] ^= mul(g, exp[k])
        gen = nxt
    rem = cw + [0] * ecc
    for k in range(data):
        f = rem[k]
        for j in range(1, ecc + 1):
            rem[k + j] ^= mul(gen[j], f)
    code = cw + rem[data:]
    m = n - 2
    a = [[0] * m for _ in range(m)]

    def bit(r, c, p, b):
        if r < 0:
            r, c = r + m, c + 4 - ((m + 4) % 8)
        if c < 0:
            c, r = c + m, r + 4 - ((m + 4) % 8)
        a[r][c] = (p << 3) + b

    def block(r, c, p):
        for k, (dr, dc) in enumerate(((0, 0), (0, -1), (0, -2), (-1, 0), (-1, -1), (-1, -2), (-2, -1), (-2, -2))):
            bit(r + dr, c + dc, p, k)

    def corner(q, p):
        for k, (r, c) in enumerate(q):
            bit(r % m, c % m, p, 7 - k)
    p, r, c = 1, 4, 0
    while True:
        if r == m and c == 0:
            corner(((-1, 0), (-1, 1), (-1, 2), (0, -2), (0, -1), (1, -1), (2, -1), (3, -1)), p); p += 1
        if r == m - 2 and c == 0 and m % 4:
            corner(((-3, 0), (-2, 0), (-1, 0), (0, -4), (0, -3), (0, -2), (0, -1), (1, -1)), p); p += 1
        if r == m - 2 and c == 0 and m % 8 == 4:
            corner(((-3, 0), (-2, 0), (-1, 0), (0, -2), (0, -1), (1, -1), (2, -1), (3, -1)), p); p += 1
        if r == m + 4 and c == 2 and m % 8 == 0:
            corner(((-1, 0), (-1, -1), (0, -3), (0, -2), (0, -1), (1, -3), (1, -2), (1, -1)), p); p += 1
        while True:
            if r < m and c >= 0 and not a[r][c]:
                block(r, c, p); p += 1
            r, c = r - 2, c + 2
            if not (r >= 0 and c < m):
                break
        r, c = r + 1, c + 3
        while True:
            if r >= 0 and c < m and not a[r][c]:
                block(r, c, p); p += 1
            r, c = r + 2, c - 2
            if not (r < m and c >= 0):
                break
        r, c = r + 3, c + 1
        if not (r < m or c < m):
            break
    if not a[m - 1][m - 1]:
        a[m - 1][m - 1] = a[m - 2][m - 2] = 1
    g = np.zeros((n, n), bool)
    g[:, 0] = g[-1, :] = True
    g[0, ::2] = True
    g[1::2, -1] = True
    for i in range(m):
        for j in range(m):
            v = a[i][j]
            g[i + 1, j + 1] = v == 1 or (v > 7 and code[(v >> 3) - 1] >> (v & 7) & 1)
    return g


class Marks:
    """Lettering, date insert, box grid, ejector pins, the traces of the die's joints: raised (or sunk) on the cast skin."""

    def __init__(self, f, book, material, process, params):
        self.f, self.book = f, book
        self.tag = book.add(material, process, params=params)
        self.up, self.down, self.n = [], [], 0

    def _solid(self, segs, frame3, w, H, poly=False, sunk=False, draft=0.25, step=0.12, simplify=0.004):
        O, A, C, N = (np.asarray(q, float) for q in frame3)
        A, C, N = A / np.linalg.norm(A), C / np.linalg.norm(C), N / np.linalg.norm(N)
        seg = np.asarray(segs, float).reshape(-1, 4)
        r = (0.0 if poly else w / 2) + 0.3
        lo = np.minimum(seg[:, :2], seg[:, 2:]).min(0) - r
        hi = np.maximum(seg[:, :2], seg[:, 2:]).max(0) + r
        # where the skin lies under the mark, along the pull
        ga, gb = np.meshgrid(np.linspace(lo[0], hi[0], 7), np.linspace(lo[1], hi[1], 7), indexing="ij")
        q = O + ga.reshape(-1, 1) * A + gb.reshape(-1, 1) * C
        t = np.zeros(len(q))
        for _ in range(12):
            d, n = field_normals(self.f, q + t[:, None] * N)
            t -= d / np.clip(n @ N, 0.35, None)
        z0, z1 = t.min() - (0.7 if not sunk else H + 0.3), t.max() + (H + 0.3 if not sunk else 0.9)
        n3 = [int(math.ceil((b - a) / step)) + 1 for a, b in ((lo[0], hi[0]), (lo[1], hi[1]), (z0, z1))]
        i, j, k = np.meshgrid(*[np.arange(m) for m in n3], indexing="ij")
        base = O + lo[0] * A + lo[1] * C + z0 * N
        P = base + step * (i.reshape(-1, 1) * A + j.reshape(-1, 1) * C + k.reshape(-1, 1) * N)
        out = np.empty(len(P))
        args = (seg, poly, O, A, C, float(w), float(H), float(draft), sunk)
        _mark_field(self.f, P, *args, out)
        v = out.reshape(n3)
        assert min(v[0].min(), v[-1].min(), v[:, 0].min(), v[:, -1].min(), v[:, :, 0].min(), v[:, :, -1].min()) > 0, "mark cut off by its grid"
        V, T = _extract_dense(v, MC_TAB, MC_CNT)
        V, T = np.array(V), np.array(T)
        W = base + step * (V[:, :1] * A + V[:, 1:2] * C + V[:, 2:] * N)
        if np.dot(np.cross(A, C), N) < 0:
            T = T[:, ::-1]
        g = np.empty_like(W)
        e = 0.03
        for ax in range(3):
            a, b = np.empty(len(W)), np.empty(len(W))
            dx = np.zeros(3)
            dx[ax] = e
            _mark_field(self.f, W + dx, *args, a)
            _mark_field(self.f, W - dx, *args, b)
            g[:, ax] = a - b
        s = solid(W, _unit_rows(g), T, np.full(len(T), self.tag), flip=sunk)
        (self.down if sunk else self.up).append(s.simplify(simplify))
        self.n += 1

    def glyphs(self, s, size, w_ratio=0.16):
        """Yields (segments, x of the glyph's left side) and at last the width."""
        x, out = 0.0, []
        for ch in s:
            if ch == " ":
                x += 0.5
                continue
            lines = FONT[ch]
            seg = [(p[0], p[1], q[0], q[1]) for ln in lines for p, q in zip(ln, ln[1:])]
            wd = max(max(p[0] for p in ln) for ln in lines)
            out.append((np.array(seg, float), x, wd))
            x += wd + 0.32
        return out, x - 0.32

    def text(self, s, at, read, up, out, size, H=0.45, w=None, align=0.5):
        """A line of raised letters: `size` = capital height; `at` = the middle of its base line (align 0: its start)."""
        gl, width = self.glyphs(s, size)
        w = w or max(0.3, 0.17 * size)
        R, U = np.asarray(read, float), np.asarray(up, float)
        for seg, x, wd in gl:
            O = np.asarray(at, float) + R * size * (x - align * width)
            self._solid(seg * size, (O, R, U, out), w, H)

    def arc_text(self, s, radius, angle, size, out=(0, 0, 1), H=0.45, w=None, top=True, mirror=1.0, centre=(0, 0), z=0.0):
        """Letters round the z axis; angle: the middle of the line. top: read from outside with their heads outwards.
        mirror -1: the part is turned over at the end, so the line is written mirrored here."""
        gl, width = self.glyphs(s, size)
        w = w or max(0.3, 0.17 * size)
        for seg, x, wd in gl:
            off = (x + wd / 2 - width / 2) * size / radius
            a = math.radians(angle) - (off if top else -off) * mirror
            er = np.array([math.cos(a), math.sin(a), 0.0])
            et = np.array([math.sin(a), -math.cos(a), 0.0]) * mirror
            if not top:
                er, et = -er, -et
            p = np.array([centre[0], centre[1], z]) + (er if top else -er) * radius
            sg = seg.copy()
            sg[:, [0, 2]] -= wd / 2
            self._solid(sg * size, (p, et, er, out), w, H)

    def lines(self, segs, frame3, w=0.35, H=0.25, **k):
        self._solid(np.asarray(segs, float), frame3, w, H, **k)

    def ring(self, frame3, r, w=0.35, H=0.25, **k):
        p = np.array(_arc(0, 0, r, r, 0, 360))
        a = np.linspace(0, 2 * math.pi, 49)
        p = np.stack([r * np.cos(a), r * np.sin(a)], 1)
        self._solid(np.hstack([p[:-1], p[1:]]), frame3, w, H, **k)

    def pin(self, frame3, d, H=0.2, sunk=True):
        """The print of an ejector pin."""
        self._solid(np.array([[0, 0, 0.004, 0]]), frame3, d, H, sunk=sunk, draft=0.05, step=0.16)

    def shape(self, pts, frame3, H=0.5):
        p = np.asarray(pts, float)
        self._solid(np.hstack([p, np.roll(p, -1, 0)]), frame3, 0.0, H, poly=True)

    def date(self, O, A, C, N, r=8.0, month=12, year="26", H=0.3):
        """The date insert: the months round the rim, the year in the middle, the arrow on the month."""
        fr = (O, A, C, N)
        A_, C_, O_ = (np.asarray(q, float) for q in (A, C, O))
        self.ring(fr, r, 0.35, 0.18)
        self.ring(fr, r * 0.53, 0.3, 0.18)
        for m in range(1, 13):
            a = math.radians(90 - 30 * m)
            s = str(m)
            gl, width = self.glyphs(s, 1)
            size = 0.2 * r
            segs = np.concatenate([g * size + np.array([x * size, 0, x * size, 0]) for g, x, _ in gl])
            segs -= np.array([width / 2, 0.5, width / 2, 0.5]) * size
            c = np.array([math.cos(a), math.sin(a)]) * r * 0.765
            self._solid(segs + np.tile(c, 2), fr, 0.3, H)
        a = math.radians(90 - 30 * month)
        d, n = np.array([math.cos(a), math.sin(a)]), np.array([-math.sin(a), math.cos(a)])
        tip, tail = d * r * 0.47, -d * r * 0.42
        self.lines([[*tail, *tip], [*tip, *(tip - d * 1.5 + n * 0.9)], [*tip, *(tip - d * 1.5 - n * 0.9)]], fr, 0.38, H)
        for ch, sx in zip(year, (-1, 1)):
            seg = FONT[ch]
            size = 0.3 * r
            sg = np.array([(p[0], p[1], q[0], q[1]) for ln in seg for p, q in zip(ln, ln[1:])]) * size
            self._solid(sg + np.tile([sx * 0.27 * r - 0.29 * size, -0.5 * size], 2), fr, 0.36, H)

    def seam(self, angle, z0, z1, r0, r1, w=0.34, H=0.13, seed=1):
        """The trimmed flash along the joint of two slides: where the plane through the z axis at `angle` cuts the skin
        between r0 and r1, a thin uneven ridge."""
        from skimage.measure import find_contours
        c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        st = 0.2
        zz, rr = np.arange(z0, z1, st), np.arange(r0, r1, st)
        gz, gr = np.meshgrid(zz, rr, indexing="ij")
        P = np.stack([gr.ravel() * c, gr.ravel() * s, gz.ravel()], 1)
        v = field_normals(self.f, P)[0].reshape(gz.shape)
        k = max(find_contours(v, 0.0), key=len)
        p2 = np.stack([z0 + k[:, 0] * st, r0 + k[:, 1] * st], 1)
        L = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p2, axis=0), axis=1))]
        n = int(L[-1] / 0.35)
        q = np.stack([np.interp(np.linspace(0, L[-1], n), L, p2[:, i]) for i in range(2)], 1)
        P = np.stack([q[:, 1] * c, q[:, 1] * s, q[:, 0]], 1)
        for _ in range(3):
            d, nn = field_normals(self.f, P)
            P -= d[:, None] * nn
        side = np.array([-s, c, 0.0])
        rng = np.random.default_rng(seed)
        at = np.arange(0, n * 0.35 + 3, 1.3)
        rough = np.interp(np.arange(n) * 0.35, at, rng.random(len(at)))
        hh, ww = H * (0.45 + 0.8 * rough), 0.5 * w * (0.8 + 0.4 * rough)
        cols = [P - 0.25 * nn - 1.2 * ww[:, None] * side, P - 0.25 * nn + 1.2 * ww[:, None] * side,
                P + hh[:, None] * nn + ww[:, None] * 0.7 * side, P + hh[:, None] * nn - ww[:, None] * 0.7 * side]
        V = np.concatenate(cols)
        i = np.arange(n - 1)
        T = []
        for a in range(4):
            b = (a + 1) % 4
            T += [np.stack([a * n + i, b * n + i, b * n + i + 1], 1), np.stack([a * n + i, b * n + i + 1, a * n + i + 1], 1)]
        e = n - 1
        T += [np.array([[0, 2 * n, n], [0, 3 * n, 2 * n]]), np.array([[e, n + e, 2 * n + e], [e, 2 * n + e, 3 * n + e]])]
        T = np.concatenate(T)
        if np.einsum("ij,ij->i", V[T[:, 0]], np.cross(V[T[:, 1]], V[T[:, 2]])).sum() < 0:
            T = T[:, ::-1]
        V, N, T = flat_split(V, T, 35.0)
        self.up.append(solid(V, N, T, np.full(len(T), self.tag), flip=False))
        self.n += 1

    def printed(self, shape, frame3, tag, H=0.012):
        """A laser marking: a shapely shape laid on a flat piece of skin, a hair proud of it, in its own surface."""
        from manifold3d import CrossSection
        from shapely.geometry.polygon import orient
        O, A, C, N = (np.asarray(q, float) for q in frame3)
        rings = []
        for g in getattr(shape, "geoms", [shape]):
            g = orient(g, 1.0)                                  # outlines counter-clockwise, holes clockwise
            rings.append(np.asarray(g.exterior.coords)[:-1])
            rings += [np.asarray(h.coords)[:-1] for h in g.interiors]
        m = CrossSection([np.asarray(r, float) for r in rings]).extrude(0.2 + H).to_mesh64()
        V, T = np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts).astype(np.int64)
        W = O + V[:, :1] * A + V[:, 1:2] * C + (V[:, 2:] - 0.2) * N
        if np.dot(np.cross(A, C), N) < 0:
            T = T[:, ::-1]
        V, N_, T = flat_split(W, T, 25.0)
        self.up.append(solid(V, N_, T, np.full(len(T), tag), flip=False))
        self.n += 1

    def strokes_of(self, s, size, w):
        """A line of text as a shapely shape, its base line starting at the origin."""
        from shapely.geometry import LineString
        from shapely.ops import unary_union
        gl, _ = self.glyphs(s, size)
        return unary_union([LineString([(a * size + x * size, b * size), (c * size + x * size, d * size)]).buffer(w / 2, 6)
                            for g, x, _w in gl for a, b, c, d in g])

    def onto(self, body):
        if self.up:
            body = body + Manifold.batch_boolean(self.up, OpType.Add)
        if self.down:
            body = body - Manifold.batch_boolean(self.down, OpType.Add)
        return body


# ------------------------------------------------------------------------------------------------ into the mesh file
def to_part(part, s, book, f, cast_tags, mirror=False):
    """Writes the solid into a pmesh.Part: one face for each surface; the cast skin's normals fresh from the field."""
    V, N, T, G = unsolid(s)
    ids = {}
    for g in np.unique(G):
        sf = book.s[g]
        m, p, o, a, x, pr = sf.args
        if mirror:
            o, a, x = (np.asarray(q, float) * (1, 1, -1) for q in (o, a, x))
        ids[g] = part.face(m, p, o, a, x, pr)
    cast = np.isin(G, list(cast_tags))
    cv = np.unique(T[cast])
    if len(cv):
        d, n = field_normals(f, V[cv])
        good = (np.abs(d) < 0.05) & (np.einsum("ij,ij->i", n, N[cv]) > 0.5)
        N[cv[good]] = n[good]
    # a sliver whose corners' normals disagree with it is flat anyway: give it its own
    lut = np.zeros(max(ids) + 1, np.int64)
    for g, i in ids.items():
        lut[g] = i
    keep = (T[:, 0] != T[:, 1]) & (T[:, 1] != T[:, 2]) & (T[:, 0] != T[:, 2])      # slivers stay: they keep it closed
    T, G = T[keep], G[keep]
    if mirror:
        V, N, T = V * (1, 1, -1), N * (1, 1, -1), T[:, ::-1]
    part.add(V, N, T, lut[G])
    return part
