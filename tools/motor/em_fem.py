"""Scene "motor": the solver of the magnetic field. 2D nonlinear magnetostatics by finite elements, all our own code.

Unknown: the vector potential's axial part A (Wb/m); B = (dA/dy, -dA/dx). Second-order triangles with curved edges
(em_mesh.py). One pole is meshed; its two cut faces carry A and -A. Stator and rotor have separate meshes in their own
frames, which end on two circles inside the air gap; the thin ring between them holds no elements. There the field is
the exact solution of Laplace's equation, a Fourier series, and it joins the two meshes at any rotor angle without
remeshing (the "macro element" of Abdel-Razek et al., IEEE Trans. Magn. 18(2), 1982). What that buys:

  * the discrete energy is a smooth function of the rotor's angle, so the torque below is its exact derivative and no
    mesh noise reaches the cogging torque;
  * any angle, any skew, no interpolation.

Saturation: H(B) of the sheet as a C1 curve, Newton's method with the consistent tangent. Lamination: the stack is iron
and varnish side by side, both feel the same H in the plane, so B_stack = k J(H) + mu0 H with the stacking factor k.

Torque, two routes: the energy's derivative in the ring (equal to Maxwell's stress there), and Arkkio's volume integral
of the stress over the element layers on either side, which uses other numbers of the same solution. A third, over a
whole period, comes from the flux linkages (field.py).
"""
import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spl
from numba import njit
from scipy.interpolate import PchipInterpolator

MU0 = 4e-7 * np.pi
NU0 = 1.0 / MU0


# ------------------------------------------------------------------------------------------------------- the materials
class Steel:
    """A sheet's magnetisation curve. H (A/m) and J (T) as measured; beyond the last point the law of approach to
    saturation J = Js - c / H, whose two constants come from the last two measured points, so that dB/dH tends to mu0."""

    DB, BMAX = 0.0025, 5.0

    def __init__(self, H, J, stack=1.0, name="", source=""):
        H, J = np.asarray(H, float), np.asarray(J, float)
        self.name, self.source, self.stack, self.Hm, self.Jm = name, source, stack, H, J
        self.c = (J[-1] - J[-2]) / (1 / H[-2] - 1 / H[-1])
        self.Js = J[-1] + self.c / H[-1]
        ext = np.array([1.6, 2.5, 4.0, 7.0, 12.0, 25.0, 60.0, 150.0, 500.0]) * H[-1]
        h = np.r_[H[H > 0], ext]
        j = np.r_[J[H > 0], self.Js - self.c / ext]
        f = PchipInterpolator(j, np.log(h))
        lo = j[0]                                           # below the first point: straight to the origin (constant mu)
        g = np.unique(np.r_[np.linspace(lo, J[-1], 1500), self.Js - self.c / np.geomspace(H[-1], ext[-1], 1500)])
        hg = np.exp(f(g))
        b = stack * g + MU0 * hg
        b0 = np.linspace(0, b[0], 60)[:-1]
        F = PchipInterpolator(np.r_[b0, b], np.r_[b0 / b[0] * hg[0], hg])
        n = int(round(self.BMAX / self.DB)) + 1
        x = np.arange(n) * self.DB
        top = x > b[-1]
        self.tabH = np.where(top, hg[-1] + (x - b[-1]) * NU0, F(np.minimum(x, b[-1])))
        self.tabD = np.where(top, NU0, np.maximum(F.derivative()(np.minimum(x, b[-1])), 1.0))
        d = self.DB
        cell = d * 0.5 * (self.tabH[1:] + self.tabH[:-1]) + d * d / 12 * (self.tabD[:-1] - self.tabD[1:])
        self.tabW = np.r_[0.0, np.cumsum(cell)]

    def H(self, b):
        """Field strength for a flux density averaged over the stack."""
        b = np.asarray(b, float)
        out = np.empty(b.size)
        _curve_many(b.ravel(), self.tabH, self.tabD, self.DB, out)
        return out.reshape(b.shape)

    def in_iron(self, b):
        """Flux density in the iron itself (the varnish carries almost none of it)."""
        h = self.H(b)
        return (b - MU0 * h * (1 - self.stack)) / self.stack


@njit(cache=True, inline="always")
def _curve(b, tH, tD, d):
    """H and dH/dB at b: cubic Hermite on an even grid."""
    k = int(b / d)
    n = len(tH) - 2
    if k > n:
        return tH[n + 1] + (b - (n + 1) * d) * 795774.7154594767, 795774.7154594767
    t = b / d - k
    h0, h1, m0, m1 = tH[k], tH[k + 1], tD[k] * d, tD[k + 1] * d
    t2 = t * t
    H = h0 * (1 + 2 * t) * (1 - t) ** 2 + m0 * t * (1 - t) ** 2 + h1 * t2 * (3 - 2 * t) + m1 * t2 * (t - 1)
    D = (h0 * (6 * t2 - 6 * t) + m0 * (3 * t2 - 4 * t + 1) + h1 * (6 * t - 6 * t2) + m1 * (3 * t2 - 2 * t)) / d
    return H, D


@njit(cache=True)
def _curve_many(b, tH, tD, d, out):
    for i in range(len(b)):
        out[i] = _curve(b[i], tH, tD, d)[0]


@njit(cache=True, inline="always")
def _energy(b, tH, tD, tW, d):
    k = min(int(b / d), len(tH) - 2)
    t = b / d - k
    h0, h1, m0, m1 = tH[k], tH[k + 1], tD[k] * d, tD[k + 1] * d
    t2, t3, t4 = t * t, t ** 3, t ** 4
    return tW[k] + d * (h0 * (t - t3 + t4 / 2) + m0 * (t2 / 2 - 2 * t3 / 3 + t4 / 4) + h1 * (t3 - t4 / 2) + m1 * (t4 / 4 - t3 / 3))


# ------------------------------------------------------------------------------------------------------------- elements
# six points, exact to degree 4
_a1, _a2 = 0.445948490915965, 0.091576213509771
_w1, _w2 = 0.223381589678011 / 2, 0.109951743655322 / 2
QP = np.array([[_a1, _a1], [1 - 2 * _a1, _a1], [_a1, 1 - 2 * _a1], [_a2, _a2], [1 - 2 * _a2, _a2], [_a2, 1 - 2 * _a2]])
QW = np.array([_w1] * 3 + [_w2] * 3)


def shape6(x, y):
    """Values and derivatives of the six shape functions at reference points (corners a b c, middles ab bc ca)."""
    l = 1 - x - y
    N = np.stack([l * (2 * l - 1), x * (2 * x - 1), y * (2 * y - 1), 4 * l * x, 4 * x * y, 4 * y * l], -1)
    dx = np.stack([1 - 4 * l, 4 * x - 1, 0 * x, 4 * (l - x), 4 * y, -4 * y], -1)
    dy = np.stack([1 - 4 * l, 0 * x, 4 * y - 1, -4 * x, 4 * x, 4 * (l - y)], -1)
    return N, dx, dy


def geometry(P, T, qp=QP, qw=QW):
    """Shape function gradients and weights at the integration points of (curved) six-node triangles."""
    N, dx, dy = shape6(qp[:, 0], qp[:, 1])
    X = P[T]                                                              # k, 6, 2
    J11, J12 = np.einsum("qi,ki->kq", dx, X[:, :, 0]), np.einsum("qi,ki->kq", dx, X[:, :, 1])
    J21, J22 = np.einsum("qi,ki->kq", dy, X[:, :, 0]), np.einsum("qi,ki->kq", dy, X[:, :, 1])
    det = J11 * J22 - J12 * J21
    assert (det > 0).all(), ("folded element", float(det.min()))
    gx = (J22[..., None] * dx[None] - J12[..., None] * dy[None]) / det[..., None]
    gy = (-J21[..., None] * dx[None] + J11[..., None] * dy[None]) / det[..., None]
    return N, gx, gy, det * qw[None], np.einsum("qi,kid->kqd", N, X)


@njit(cache=True, fastmath=True)
def _steel(A, conn, gx, gy, w, tH, tD, d, dof, sgn, pos, data, res):
    """Adds the steel elements' tangent to data and their internal force to res."""
    for e in range(conn.shape[0]):
        a = np.empty(6)
        for i in range(6):
            a[i] = A[conn[e, i]]
        fe = np.zeros(6)
        ke = np.zeros((6, 6))
        for q in range(gx.shape[1]):
            bx = by = 0.0
            for i in range(6):
                bx += gx[e, q, i] * a[i]
                by += gy[e, q, i] * a[i]
            b2 = bx * bx + by * by
            b = np.sqrt(b2)
            if b < 1e-9:
                nu, dn = tD[0], 0.0
            else:
                H, D = _curve(b, tH, tD, d)
                nu = H / b
                dn = (D - nu) / b2
            W = w[e, q]
            for i in range(6):
                gi = gx[e, q, i] * bx + gy[e, q, i] * by
                fe[i] += W * nu * gi
                for j in range(i, 6):
                    gj = gx[e, q, j] * bx + gy[e, q, j] * by
                    ke[i, j] += W * (nu * (gx[e, q, i] * gx[e, q, j] + gy[e, q, i] * gy[e, q, j]) + dn * gi * gj)
        for i in range(6):
            di = dof[conn[e, i]]
            if di < 0:
                continue
            res[di] += sgn[conn[e, i]] * fe[i]
            for j in range(6):
                k = pos[e, i, j]
                if k >= 0:
                    data[k] += sgn[conn[e, i]] * sgn[conn[e, j]] * (ke[i, j] if j >= i else ke[j, i])


@njit(cache=True)
def _steel_energy(A, conn, gx, gy, w, tH, tD, tW, d):
    s = 0.0
    for e in range(conn.shape[0]):
        for q in range(gx.shape[1]):
            bx = by = 0.0
            for i in range(6):
                bx += gx[e, q, i] * A[conn[e, i]]
                by += gy[e, q, i] * A[conn[e, i]]
            s += w[e, q] * _energy(np.sqrt(bx * bx + by * by), tH, tD, tW, d)
    return s


# ----------------------------------------------------------------------------------------------------- the ring's series
def _trace(theta0, theta1, n):
    """Integrals over one element's edge of its three shape functions (first end, middle, second end) times
    exp(i n theta), for every order n."""
    c, w = 0.5 * (theta0 + theta1), 0.5 * (theta1 - theta0)
    x = n * w
    small = np.abs(x) < 0.05
    xs = np.where(small, 1.0, x)
    I0 = np.where(small, 2 - x ** 2 / 3 + x ** 4 / 60, 2 * np.sin(xs) / xs)
    I1 = np.where(small, 2 * x / 3 - x ** 3 / 15, 2 * (np.sin(xs) - xs * np.cos(xs)) / xs ** 2)       # times i
    I2 = np.where(small, 2 / 3 - x ** 2 / 5 + x ** 4 / 84, 2 * ((xs ** 2 - 2) * np.sin(xs) + 2 * xs * np.cos(xs)) / xs ** 3)
    f = w * np.exp(1j * n * c)
    return f * 0.5 * (I2 - 1j * I1), f * (I0 - I2), f * 0.5 * (I2 + 1j * I1)


class Side:
    """One of the two meshes: which of its nodes are unknowns, and its circle in the gap."""

    def __init__(self, mesh, pole_deg, start_deg, r_gap, r_zero, antiperiodic=True):
        P = mesh.P
        r, th = np.hypot(*P.T), np.degrees(np.arctan2(P[:, 1], P[:, 0]))
        th = (th - start_deg + 180.0) % 360.0 - 180.0
        th[r < 1e-9] = 0.0
        n = len(P)
        self.mesh, self.start, self.pole = mesh, start_deg, pole_deg
        dof, sgn = np.arange(n), np.ones(n)
        lo, hi = np.nonzero(np.abs(th) * r < 6e-4)[0], np.nonzero(np.abs(th - pole_deg) * r < 6e-4)[0]
        lo, hi = lo[np.argsort(r[lo])], hi[np.argsort(r[hi])]
        assert len(lo) == len(hi) and np.abs(r[lo] - r[hi]).max() < 1e-4, ("the cut faces do not match", len(lo), len(hi))
        dof[hi] = lo
        sgn[hi] = -1.0 if antiperiodic else 1.0
        for rz in np.atleast_1d(r_zero):
            dof[np.abs(r - rz) < 1e-4] = -1
        keep = np.unique(dof[dof >= 0])
        new = np.full(n, -1)
        new[keep] = np.arange(len(keep))
        self.dof = np.where(dof >= 0, new[np.maximum(dof, 0)], -1)
        self.sgn, self.n = sgn, len(keep)
        # the circle: element edges whose three nodes lie on it
        T = mesh.T
        on = np.abs(r - r_gap) < 1e-4
        ed = [T[on[T[:, a]] & on[T[:, m]] & on[T[:, b]]][:, [a, m, b]] for a, m, b in ((0, 3, 1), (1, 4, 2), (2, 5, 0))]
        ed = np.concatenate(ed)
        t = np.radians(th[ed] + start_deg)
        flip = t[:, 0] > t[:, 2]
        ed[flip], t[flip] = ed[flip][:, ::-1], t[flip][:, ::-1]
        k = np.argsort(t[:, 0])
        self.edges, self.edge_t, self.r_gap = ed[k], t[k], r_gap
        cover = np.degrees((self.edge_t[:, 2] - self.edge_t[:, 0]).sum())
        assert abs(cover - pole_deg) < 1e-4, ("the gap circle is not covered", cover)


class Machine:
    """Stator and rotor joined by the ring. Lengths in mm outside, SI inside. poles: how many times the cell repeats."""

    def __init__(self, stator, rotor, materials, pole_pairs, length_mm, harmonics=None, antiperiodic=True):
        """materials(side, region id) -> dict(kind="steel", curve=Steel) | dict(kind="linear", nu=(2,2) tensor or
        number, m=(2,) nu * Br or a function of the points (.., 2) in mm) where side is "s" or "r"."""
        self.S, self.Rt, self.p, self.L = stator, rotor, pole_pairs, length_mm * 1e-3
        self.tau = np.radians(stator.pole)
        self.cells = 2 * np.pi / self.tau
        mr, ms = rotor.mesh, stator.mesh
        self.nr = len(mr.P)
        self.P = np.concatenate([mr.P, ms.P]) * 1e-3
        self.T = np.concatenate([mr.T, ms.T + self.nr])
        self.reg = np.concatenate([mr.R, ms.R])
        self.isr = np.arange(len(self.T)) < len(mr.T)
        self.dof = np.concatenate([rotor.dof, np.where(stator.dof >= 0, stator.dof + rotor.n, -1)])
        self.sgn = np.concatenate([rotor.sgn, stator.sgn])
        self.n = rotor.n + stator.n
        N, gx, gy, w, xq = geometry(self.P, self.T)
        self.N, self.gx, self.gy, self.w, self.xq = N, gx, gy, w, xq
        # materials
        self.steels, lin = [], np.zeros((len(self.T), 2, 2))
        self.kind = np.full(len(self.T), -1)                              # -1 linear, else index of the steel
        self.mvec = np.zeros((*w.shape, 2))
        for r in (True, False):
            for i in np.unique(self.reg[self.isr == r]):
                m = (self.isr == r) & (self.reg == i)
                d = materials("r" if r else "s", int(i))
                if d["kind"] == "steel":
                    if d["curve"] not in self.steels:
                        self.steels.append(d["curve"])
                    self.kind[m] = self.steels.index(d["curve"])
                else:
                    nu = d.get("nu", NU0)
                    lin[m] = np.eye(2) * nu if np.isscalar(nu) else np.asarray(nu)
                    v = d.get("m", (0, 0))
                    self.mvec[m] = v(xq[m] * 1e3) if callable(v) else v
        self.lin = lin
        self._ring(harmonics)
        self._pattern()
        self.F_m = self._magnet_load()
        self.scale = max(np.abs(self.F_m).max(), 1e-12)

    # ---------------------------------------------------------------------------------------------------- the air gap
    def _ring(self, harmonics):
        a, b = self.Rt, self.S
        self.ra, self.rb = a.r_gap * 1e-3, b.r_gap * 1e-3
        base = np.pi / self.tau                                           # antiperiodic over tau: odd multiples of this
        K = harmonics or int(1.6 * max(len(a.edges), len(b.edges)))
        self.orders = base * (2 * np.arange(1, K + 1) - 1)
        d = np.log(self.rb / self.ra)
        x = self.orders * d
        self.g_self = NU0 * self.tau / 2 * self.orders / np.tanh(x)
        self.g_cross = NU0 * self.tau / 2 * self.orders / np.sinh(np.minimum(x, 700))

        def project(side, off):
            cols = np.unique(side.dof[side.edges.ravel()])
            cols = cols[cols >= 0]
            where = np.full(side.n, -1)
            where[cols] = np.arange(len(cols))
            M = np.zeros((K, len(cols)), complex)
            for e, t in zip(side.edges, side.edge_t):
                for node, val in zip(e, _trace(t[0], t[2], self.orders)):
                    if side.dof[node] >= 0:
                        M[:, where[side.dof[node]]] += 2 / self.tau * side.sgn[node] * val
            return cols + off, M                                          # rows: cos part (real) and sin part (imag)
        self.ca, self.Ma = project(a, 0)
        self.cb, self.Mb = project(b, a.n)
        self.Kaa = (self.Ma.conj().T * self.g_self @ self.Ma).real
        self.Kbb = (self.Mb.conj().T * self.g_self @ self.Mb).real

    def _cross(self, theta):
        """The rotor-stator block at a rotor angle (radians)."""
        rot = np.exp(1j * self.orders * theta)
        return -((self.Ma * rot[:, None]).conj().T * self.g_cross @ self.Mb).real

    def coefficients(self, u, theta):
        """Fourier coefficients (cos + i sin) of A on both circles, in the stator's frame."""
        return (self.Ma @ u[self.ca]) * np.exp(1j * self.orders * theta), self.Mb @ u[self.cb]

    # --------------------------------------------------------------------------------------------------- the equations
    def _pattern(self):
        """The sparse matrix once and for all: element entries, plus the dense blocks of the ring."""
        rows, cols = [], []
        D = self.dof[self.T]
        i, j = np.repeat(D, 6, 1).ravel(), np.tile(D, (1, 6)).ravel()
        ok = (i >= 0) & (j >= 0)
        blocks = [(self.ca, self.ca), (self.cb, self.cb), (self.ca, self.cb), (self.cb, self.ca)]
        rows = [i[ok]] + [np.repeat(r, len(c)) for r, c in blocks]
        cols = [j[ok]] + [np.tile(c, len(r)) for r, c in blocks]
        key = np.concatenate(cols).astype(np.int64) * self.n + np.concatenate(rows)
        u, inv = np.unique(key, return_inverse=True)
        self.indices = (u % self.n).astype(np.int32)
        self.indptr = np.searchsorted(u // self.n, np.arange(self.n + 1)).astype(np.int32)
        pos = np.full(len(i), -1, np.int64)
        pos[ok] = inv[:ok.sum()]
        self.pos = pos.reshape(-1, 6, 6)
        self.bpos, k = [], int(ok.sum())
        for r, c in blocks:
            self.bpos.append(inv[k:k + len(r) * len(c)])
            k += len(r) * len(c)
        # the part that never changes: linear materials and the ring's own blocks
        m = self.kind < 0
        gx, gy, w, L = self.gx[m], self.gy[m], self.w[m], self.lin[m]
        # with B = (dA/dy, -dA/dx) the tensor acts on the curl
        cx, cy = gy, -gx
        k = (np.einsum("eq,eqi,eqj->eij", w, cx, cx) * L[:, 0, 0, None, None] + np.einsum("eq,eqi,eqj->eij", w, cy, cy) * L[:, 1, 1, None, None]
             + np.einsum("eq,eqi,eqj->eij", w, cx, cy) * L[:, 0, 1, None, None] + np.einsum("eq,eqi,eqj->eij", w, cy, cx) * L[:, 1, 0, None, None])
        s = self.sgn[self.T[m]]
        k = k * s[:, :, None] * s[:, None, :]
        data = np.zeros(len(u))
        q = self.pos[m].ravel()
        np.add.at(data, q[q >= 0], k.ravel()[q >= 0])
        np.add.at(data, self.bpos[0], self.Kaa.ravel())
        np.add.at(data, self.bpos[1], self.Kbb.ravel())
        self.data0 = data
        # an ordering that keeps the factors thin, found once and reused
        K = sp.csc_matrix((np.where(data == 0, 1.0, data), self.indices, self.indptr), shape=(self.n, self.n))
        self.sets = []
        for t in range(len(self.steels)):
            m = np.nonzero(self.kind == t)[0]
            self.sets.append((self.T[m].astype(np.int64), self.gx[m], self.gy[m], self.w[m], self.pos[m]))

    def _magnet_load(self):
        """The magnets' right-hand side: integral of (nu Br) . curl w."""
        f = (np.einsum("eq,eqi,eq->ei", self.w, self.gy, self.mvec[..., 0])
             - np.einsum("eq,eqi,eq->ei", self.w, self.gx, self.mvec[..., 1]))
        return self._gather(f)

    def _gather(self, fe):
        d = self.dof[self.T].ravel()
        v = (fe * self.sgn[self.T]).ravel()
        return np.bincount(d[d >= 0], v[d >= 0], self.n)

    def coil(self, weight):
        """Load vector of 1 A turn density pattern: weight(k,) in 1/m2 per element (turns per area, signed)."""
        return self._gather(np.einsum("eq,qi,e->ei", self.w, self.N, weight))

    def full(self, u):
        """Nodal A of both meshes from the unknowns."""
        return np.where(self.dof >= 0, u[np.maximum(self.dof, 0)] * self.sgn, 0.0)

    def solve(self, theta_deg, F_i, u0=None, tol=1e-9, itmax=60, verbose=False):
        """The field at a rotor angle (degrees) for a current load vector. Returns the unknowns and the iterations."""
        X = self._cross(np.radians(theta_deg))
        base = self.data0.copy()
        np.add.at(base, self.bpos[2], X.ravel())
        np.add.at(base, self.bpos[3], X.T.ravel())
        K0 = sp.csc_matrix((base, self.indices, self.indptr), shape=(self.n, self.n))
        F = self.F_m + F_i
        ref = np.linalg.norm(F)
        u = np.zeros(self.n) if u0 is None else u0.copy()

        def system(u):
            data, res = base.copy(), np.zeros(self.n)
            A = self.full(u)
            for st, (c, gx, gy, w, pos) in zip(self.steels, self.sets):
                _steel(A, c, gx, gy, w, st.tabH, st.tabD, st.DB, self.dof, self.sgn, pos, data, res)
            return data, res + K0 @ u - F
        data, R = system(u)
        r0 = np.linalg.norm(R)
        for it in range(itmax):
            lu = spl.splu(sp.csc_matrix((data, self.indices, self.indptr), shape=(self.n, self.n)), permc_spec="MMD_AT_PLUS_A",
                          diag_pivot_thresh=0.0, options=dict(SymmetricMode=True))
            du = -lu.solve(R)
            step = 1.0
            for _ in range(12):                                           # shorten a step that does not help
                data, R1 = system(u + step * du)
                r1 = np.linalg.norm(R1)
                if r1 < (1 - 0.2 * step) * r0 or r1 < tol * ref:
                    break
                step *= 0.5
            u = u + step * du
            R, r0 = R1, r1
            if verbose:
                print("   ", it, "step", step, "residual", r0 / ref)
            if r0 < tol * ref:
                break
        self.last = dict(iterations=it + 1, residual=r0 / ref)
        return u

    # ----------------------------------------------------------------------------------------------------- what follows
    def torque_ring(self, u, theta_deg):
        """Nm, whole machine: the derivative of the ring's energy with the rotor's angle."""
        a, b = self.coefficients(u, np.radians(theta_deg))
        return self.cells * self.L * float((self.g_cross * self.orders * (b.imag * a.real - b.real * a.imag)).sum())

    def torque_arkkio(self, u, regions):
        """Nm by Arkkio's method over the elements of air-gap layers: [(is_rotor, region id, r_in mm, r_out mm)]."""
        A = self.full(u)
        out = []
        for r, i, r1, r2 in regions:
            m = (self.isr == r) & (self.reg == i)
            a = A[self.T[m]]
            ax, ay = np.einsum("eqi,ei->eq", self.gx[m], a), np.einsum("eqi,ei->eq", self.gy[m], a)
            x, y = self.xq[m][..., 0], self.xq[m][..., 1]
            rr = np.hypot(x, y)
            Br, Bt = (ay * x - ax * y) / rr, (-ay * y - ax * x) / rr
            out.append(self.cells * self.L / (MU0 * (r2 - r1) * 1e-3) * float((self.w[m] * rr * Br * Bt).sum()))
        return out

    def coenergy(self, u, theta_deg, F_i):
        """J, whole machine: integral of A J minus the stored energy (magnets counted from remanence)."""
        A = self.full(u)
        W = 0.0
        for st, (c, gx, gy, w, pos) in zip(self.steels, self.sets):
            W += _steel_energy(A, c, gx, gy, w, st.tabH, st.tabD, st.tabW, st.DB)
        m = self.kind < 0
        a = A[self.T[m]]
        bx, by = np.einsum("eqi,ei->eq", self.gy[m], a), -np.einsum("eqi,ei->eq", self.gx[m], a)
        L = self.lin[m]
        W += float((self.w[m] * 0.5 * (L[:, 0, 0, None] * bx * bx + L[:, 1, 1, None] * by * by
                                       + (L[:, 0, 1] + L[:, 1, 0])[:, None] * bx * by)).sum())
        W -= float(self.F_m @ u)
        ca, cb = self.coefficients(u, np.radians(theta_deg))
        W += float((0.5 * self.g_self * (np.abs(ca) ** 2 + np.abs(cb) ** 2) - self.g_cross * (ca * cb.conj()).real).sum())
        return self.cells * self.L * (float(F_i @ u) - W)

    def B_elements(self, u, qp=None):
        """Flux density at reference points of every element: (k, q, 2). Default: the six integration points."""
        A = self.full(u)[self.T]
        gx, gy = (self.gx, self.gy) if qp is None else geometry(self.P, self.T, qp, np.ones(len(qp)))[1:3]
        return np.stack([np.einsum("eqi,ei->eq", gy, A), -np.einsum("eqi,ei->eq", gx, A)], -1)

    def nodal(self, u, groups):
        """A and B at the nodes, B averaged only among elements of one group (a material region), so it may jump from
        one group to the next. groups: (k,) integer per element. Returns (nodes of each duplicated vertex, A, B, conn)."""
        A = self.full(u)
        corners = np.array([[0, 0], [1, 0], [0, 1], [0.5, 0], [0.5, 0.5], [0, 0.5]], float)
        if not hasattr(self, "_nodal") or self._nodal[0] is not groups:
            key = groups[:, None].astype(np.int64) * len(self.P) + self.T
            u_, inv = np.unique(key.ravel(), return_inverse=True)
            _, gx, gy, _, _ = geometry(self.P, self.T, corners, np.ones(6))
            area = np.repeat(self.w.sum(1), 6)
            self._nodal = (groups, u_ % len(self.P), u_ // len(self.P), inv.reshape(-1, 6), gx, gy, area,
                           np.bincount(inv.ravel(), area))
        _, node, grp, conn, gx, gy, area, W = self._nodal
        a = A[self.T]
        bx = np.einsum("eqi,ei->eq", gy, a).ravel()
        by = -np.einsum("eqi,ei->eq", gx, a).ravel()
        k = conn.ravel()
        B = np.stack([np.bincount(k, area * bx) / W, np.bincount(k, area * by) / W], 1)
        return node, A[node], B, conn


def magnet(Br, mur, direction, thickness=1.0, glue=0.0):
    """A magnet (and the glue in series with it, smeared over the pocket's height). Along its axis the two reluctances
    add, across it the two permeances: a tensor nu, and nu * Br. direction: unit vector of the magnetisation."""
    d = np.asarray(direction, float)
    d = d / np.linalg.norm(d)
    t = thickness + glue
    nu_n = (thickness / mur + glue) / t * NU0
    nu_t = NU0 * t / (thickness * mur + glue)
    n, q = np.outer(d, d), np.outer([-d[1], d[0]], [-d[1], d[0]])
    # H_n = nu_n (B_n - Br_eff) with nu_n Br_eff = Br thickness / (mur mu0 t)
    return dict(kind="linear", nu=nu_n * n + nu_t * q, m=d * Br * thickness / (mur * t) * NU0)
