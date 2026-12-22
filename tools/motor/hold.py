"""Scene "motor": what holds the stator against its own torque, before and after.

before   the sleeve with the stator in it is kept from turning by the tips of two M10 dog-point set screws
after    the sleeve goes on to the drive end and ends in a flange that lies between housing and drive-end shield, clamped by the
         shield's ten M8 bolts: the way the 2016 BMW i3 holds a stator of the same build (Oak Ridge National Laboratory)

    python tools/motor/hold.py            everything: assets/motor/gen/run_hold.json and docs/motor/dogrulama_tutus.json
    python tools/motor/hold.py --say      the same, printed only

Steps: does the flange fit (fit), the twist of the real sections (Torsion), the dog in its hole and the flange between its
bolts in three dimensions (Solid), the swing at every speed and torque (swing), the clamped joint after VDI 2230 (joint), a short
circuit (short), the strike across the play when the torque turns round (strike), and what all this was held against (checks).

Units inside: N, mm, t (tonne), s, rad; so MPa, t/mm3, N mm/rad, t mm2. What goes out carries its unit in its name.
Kinds of numbers: computed here, published (with its source), assumed (said so).
"""
import json
import os
import sys
from math import atan2, cos, degrees, exp, hypot, pi, radians, sin, sqrt, tan
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMBA_NUM_THREADS"):
    os.environ.setdefault(_v, "2")
import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spl

import dims as D
import field as F

GEN = F.GEN
DOC = Path(__file__).resolve().parents[2] / "docs" / "motor" / "dogrulama_tutus.json"
if os.environ.get("MOTOR_WORK"):
    F.WORK = Path(os.environ["MOTOR_WORK"]) / "states"

# ---------------------------------------------------------------------------------------------------- what it is made of
G_OF = lambda E, nu: E / 2 / (1 + nu)
STEEL, SHEET, ALU, CAST = dict(E=205e3, nu=0.30, rho=7850e-12), dict(E=200e3, nu=0.29, rho=7600e-12), dict(E=70e3, nu=0.33, rho=2700e-12), dict(E=72e3, nu=0.33, rho=2680e-12)
G_ALU, G_CAST, G_SHEET = G_OF(70e3, 0.33), G_OF(72e3, 0.33), G_OF(200e3, 0.29) * D.STACK_FACTOR
G_BETWEEN = 11.6e3                                                # MPa, a wound hairpin stack sheared along its axis (Huang 2023)
TOOTH_UM = 0.4948                                                 # um a bare tooth's tip gives sideways under 100 N (vibration.py, dogrulama_titresim.json: tooth_hand)
R_TIP, R_SLOT, R_CORE, R_FLOOR = D.STATOR_ID / 2, D.SLOT_BOTTOM_R, D.STATOR_OD / 2, D.SLEEVE_OD / 2 - D.CHANNEL_DEPTH
R_SLEEVE, R_BORE, R_OUT = 239.93 / 2, D.HOUSING_ID / 2, D.HOUSING_OD / 2                   # the sleeve as it is turned (machined.py)
G_TOOTH = (1 / R_TIP ** 2 - 1 / R_SLOT ** 2) / (4 * pi * D.STACK_L) * D.SLOTS * R_TIP ** 2 * 100 / (TOOTH_UM * 1e-3)   # a ring as soft as 48 such teeth
LOSS = dict(stack=0.02, sleeve=0.01, housing=0.03, oring=0.30)    # as in vibration.py: loss factors
K_ORING = 17.0                                                    # N/mm along the ring for a mm of ring (vibration.py)
K_JOINT = (8.26e10, 2.04e11)                                      # N mm/rad: what the clamped faces give at the shield and at the housing, beyond plain rings (between_bolts)

# ------------------------------------------------------------------------------------------------------ the new parts
FLANGE = dict(t=D.SHIELD_FACE_Z[1] - D.HOUSING_Z[1],              # 14: z 100 .. 114, its outline the housing's own; held by the dogs, the housing goes on there instead
              root=D.SLEEVE_Z[1] - D.HOUSING_Z[1],                # 7: what is left of it under the shield's spigot, z 100 .. 107
              r_in=D.STATOR_OD / 2, bolt_l=40.0)


# ================================================================================================ twist of round bodies
def span(x):
    """The length each of the sorted places x stands for."""
    d = np.diff(x)
    return np.r_[d / 2, 0] + np.r_[0, d / 2]


def lines(marks, h):
    """Grid lines through every mark and nothing wider than h between two of them."""
    m = np.unique(np.round(np.asarray(marks, float), 6))
    out = [m[:1]]
    for a, b in zip(m[:-1], m[1:]):
        out.append(np.linspace(a, b, max(1, int(np.ceil((b - a) / h - 1e-9))) + 1)[1:])
    return np.concatenate(out)


class Torsion:
    """A body of revolution that twists: one unknown, the angle over (r, z), on rectangular cells. Each cell has its shear stiffness
    across the radius (g_r) and along the axis (g_z), its density and its loss factor; a cell without stiffness is air."""

    def __init__(self, r, z):
        self.r, self.z = np.asarray(r, float), np.asarray(z, float)
        s = (len(self.r) - 1, len(self.z) - 1)
        self.g_r, self.g_z, self.rho, self.loss = np.zeros(s), np.zeros(s), np.zeros(s), np.zeros(s)
        self.rm, self.zm = np.meshgrid((self.r[1:] + self.r[:-1]) / 2, (self.z[1:] + self.z[:-1]) / 2, indexing="ij")

    def box(self, r0, r1, z0, z1):
        return (self.rm > r0) & (self.rm < r1) & (self.zm > z0) & (self.zm < z1)

    def fill(self, where, g_r, g_z=None, rho=0.0, loss=0.0):
        g_z = g_r if g_z is None else g_z
        for a, v in ((self.g_r, g_r), (self.g_z, g_z), (self.rho, rho), (self.loss, loss)):
            a[where] = v[where] if np.ndim(v) else v
        return self

    def build(self):
        nr, nz = len(self.r), len(self.z)
        i, j = np.nonzero((self.g_r > 0) | (self.g_z > 0))
        q = np.stack([i * nz + j, (i + 1) * nz + j, i * nz + j + 1, (i + 1) * nz + j + 1], 1)
        r0, r1, h = self.r[i], self.r[i + 1], self.z[j + 1] - self.z[j]
        w = r1 - r0
        x, wx = np.polynomial.legendre.leggauss(4)
        x, wx = (x + 1) / 2, wx / 2
        rad = r0[:, None] + w[:, None] * x                        # integrals of r^3 N_a N_b and r^3 over the cell's width
        N = np.stack([1 - x, x])
        I = 2 * pi * np.einsum("q,eq,aq,bq->eab", wx, rad ** 3, N, N) * w[:, None, None]
        J = 2 * pi * (wx * rad ** 3).sum(1) / w
        dz = np.array([[1, -1], [-1, 1]]) / 1.0
        mz = np.array([[2, 1], [1, 2]]) / 6.0
        ke = lambda c_r, c_z: (np.einsum("e,ab,cd->ecadb", c_r * J * h, dz, mz) + np.einsum("e,eab,cd->ecadb", c_z / h, I, dz)).reshape(-1, 4, 4)
        me = np.einsum("e,eab,cd->ecadb", self.rho[i, j] * h, I, mz).reshape(-1, 4, 4)
        used, back = np.unique(q, return_inverse=True)
        q = back.reshape(q.shape)
        n = self.n = len(used)
        self.node = np.full(nr * nz, -1)
        self.node[used] = np.arange(n)
        self.nr, self.nz = self.r[used // nz], self.z[used % nz]
        put = lambda e: sp.csc_matrix((e.ravel(), (np.repeat(q, 4, 1).ravel(), np.tile(q, (1, 4)).ravel())), shape=(n, n))
        g, l = (self.g_r[i, j], self.g_z[i, j]), self.loss[i, j]
        self.K, self.H, self.M = put(ke(*g)), put(ke(g[0] * l, g[1] * l)), put(me)
        self.held = np.zeros(n, bool)
        return self

    def at(self, r0, r1, z0, z1, e=1e-6):
        """Nodes in a rectangle, its edges included."""
        return np.nonzero((self.nr > r0 - e) & (self.nr < r1 + e) & (self.nz > z0 - e) & (self.nz < z1 + e))[0]

    def hold(self, *boxes):
        for b in boxes:
            q = self.at(*b)
            assert len(q), ("nothing there to hold", b)
            self.held[q] = True
        return self

    def tie(self, name, a, b, weight, k, loss=0.0):
        """Springs between nodes a and the nodes b opposite them, k (N mm/rad) in all, shared out by weight."""
        assert len(a) == len(b) == len(weight) and len(a), "nodes that do not face one another"
        w = k * np.asarray(weight, float) / np.sum(weight)
        S = sp.csc_matrix((np.r_[w, w, -w, -w], (np.r_[a, b, a, b], np.r_[a, b, b, a])), shape=(self.n, self.n))
        self.K, self.H = (self.K + S).tocsc(), (self.H + loss * S).tocsc()
        self.ties = getattr(self, "ties", {}) | {name: (np.asarray(a), np.asarray(b), w)}
        return self

    def through(self, name, x):
        """The torque that passes the springs of that name when the nodes stand at the angles x."""
        a, b, w = self.ties[name]
        return w @ (x[a] - x[b])

    def pull(self, r, z0, z1, T=1.0):
        """A torque T spread evenly along the line r from z0 to z1: moments on the nodes."""
        q = self.at(r, r, z0, z1)
        q = q[np.argsort(self.nz[q])]
        d = np.diff(self.nz[q])
        f = np.zeros(self.n)
        f[q[:-1]] += d / 2
        f[q[1:]] += d / 2
        return f * T / (z1 - z0)

    def free(self):
        return np.nonzero(~self.held)[0]

    def still(self, f):
        """The angle under torques that do not change in time."""
        a = self.free()
        x = np.zeros((self.n,) + np.shape(f)[1:])
        x[a] = spl.splu(self.K[a][:, a]).solve(np.asarray(f, float)[a])
        return x

    def modes(self, count=24):
        """Natural frequencies (Hz) and shapes, scaled to unit modal inertia."""
        a = self.free()
        K, M = self.K[a][:, a], self.M[a][:, a]
        shift = -1e5
        w2, x = spl.eigsh(K, count, M, sigma=shift, which="LM")
        o = np.argsort(w2)
        X = np.zeros((self.n, count))
        X[a] = x[:, o]
        return np.sqrt(np.maximum(w2[o], 0)) / (2 * pi), X


# ------------------------------------------------------------------------------------------------------ the motor as such a body
R_LAND = (98.7, 119.6)                                            # the gearbox's land on the drive-end shield, z 126 (castings.py)
Z_FEET = (48.0, 76.0)                                             # the feet stand on the barrel here, both sides (castings.py: FEET_Z 62, radius 14)
END_COPPER = 5.76 - 3.26                                          # kg of copper outside the slots (vibration.py: ENDS)
K_FEET = 2.07e9                                                   # N mm/rad: the cast housing with its shields on four feet, in three dimensions (stand)
_share = {}


def share():
    """How much of the circle is metal at (r, z): the housing (r 120 .. 140) and the drive-end shield, sampled from the castings' own
    shape functions at 720 angles, with the faces the lathe turns."""
    if _share:
        return _share
    import numba as nb
    import castings as C

    @nb.njit
    def count(f, r, z, n):
        o = np.zeros((len(r), len(z)))
        for i in range(len(r)):
            for j in range(len(z)):
                c = 0
                for k in range(n):
                    a = 2 * np.pi * (k + 0.5) / n
                    c += f(r[i] * np.cos(a), r[i] * np.sin(a), z[j]) < 0
                o[i, j] = c / n
        return o
    r, z = np.arange(120.5, 140, 1.0), np.arange(-113.5, D.HOUSING_Z[1], 1.0)
    H = count(C.f_housing, r, z, 720)
    rs, zs = np.arange(74.5, 140, 1.0), np.arange(106.5, 126, 1.0)
    S = count(C.f_shield_de, rs, zs, 720)
    R, Z = np.meshgrid(rs, zs, indexing="ij")
    S[((R > 102.6) & (R < 120) & (Z < 108)) | ((R > 120) & (Z < 114))] = 0
    _share.update(r=r, z=z, H=H, rs=rs, zs=zs, S=S)
    return _share


def look(tab, r, z, R, Z):
    """The table's value at the cells' middles (nearest; 0 outside)."""
    i, j = np.round((R - r[0]) / (r[1] - r[0])).astype(int), np.round((Z - z[0]) / (z[1] - z[0])).astype(int)
    ok = (i >= 0) & (i < len(r)) & (j >= 0) & (j < len(z))
    out = np.zeros(R.shape)
    out[ok] = tab[i[ok], j[ok]]
    return out


def motor(kind, held="both", h=1.0, k_dog=None, k_joint=K_JOINT, g_between=G_BETWEEN, ribs=False, wall=0.0, loss_dog=0.03):
    """The motor as a twisting body. kind: "before" or "after". held: "face" (bolted to a gearbox at the drive-end shield's land), "feet" or
    "both". k_dog: what the two dogs together hold (N mm/rad), beyond what the round sections give anyway. k_joint: the same for the clamped faces at
    the shield and, after, at the housing. ribs: the castings' ribs count with their share of the circle (an upper bound), else only
    whole rings do. wall: added to the sleeve's wall under the channel (a trial)."""
    after = kind == "after"
    z_h = D.HOUSING_Z[1] + (0.0 if after else FLANGE["t"])        # the housing's drive-end face: without the flange it reaches as far as the shield
    zc = D.CHANNEL_Z[0] + np.arange(8) * (D.CHANNEL_W + D.CHANNEL_RIB)
    wet = [(a, min(a + D.CHANNEL_W, D.CHANNEL_Z[1])) for a in zc]
    lay = 0.02
    zs = [-126, -118, -114 - lay, -114, -104, -84, -70, -35, 0, 35, 70, 75, 82, 84, 96, z_h - lay, z_h, 107, 108, 114, 114 + lay, 118, 126, *np.ravel(wet), *(s * D.ORING_Z[1] + d for s in (-1, 1) for d in (-2, 2)),
          *(s * a for s in (-1, 1) for a in Z_FEET)]
    b = Torsion(lines([R_TIP, R_SLOT, R_CORE, R_FLOOR + wall, 117.55, R_SLEEVE, R_BORE, R_OUT, 127.8, 139, *R_LAND], h), lines(zs, h))
    R, Z = b.rm, b.zm
    # the stack, its winding, the winding's ends
    iron = pi * (R_SLOT ** 2 - R_TIP ** 2) - D.SLOTS * (D.SLOT_W * (D.SLOT_BOTTOM_R - D.SLOT_TOP_R) + 2.3)
    fill_t = (iron * D.STACK_FACTOR * SHEET["rho"] + 3.26e-3 / D.STACK_L + D.SLOTS * 27 * 1350e-12) / (pi * (R_SLOT ** 2 - R_TIP ** 2))
    b.fill(b.box(R_TIP, R_SLOT, -70, 70), G_TOOTH, g_between * iron / (pi * (R_SLOT ** 2 - R_TIP ** 2)), fill_t, LOSS["stack"])
    b.fill(b.box(R_SLOT, R_CORE, -70, 70), G_SHEET, g_between, SHEET["rho"] * D.STACK_FACTOR, LOSS["stack"])
    for z0, z1 in ((70, 96), (-104, -70)):                        # they go along with the stack: bars crossing one another, soaked in resin (assumed 3 GPa)
        b.fill(b.box(R_TIP, R_SLOT, z0, z1), 3e3, 3e3, END_COPPER * 1.1e-3 / 2 / (z1 - z0) / (pi * (R_SLOT ** 2 - R_TIP ** 2)), LOSS["stack"])
    # the sleeve
    al = dict(g_r=G_ALU, rho=ALU["rho"], loss=LOSS["sleeve"])
    b.fill(b.box(R_CORE, R_SLEEVE, -84, FLANGE["root"] + z_h if after else 84), **al)
    for z0, z1 in wet:
        b.fill(b.box(R_FLOOR + wall, 125, z0, z1) & (R < R_SLEEVE), 0.0)
    # the housing: a plain ring, and what stands on it where it goes all the way round
    s = share()
    ph = look(s["H"], s["r"], s["z"], R, Z if after else np.where(Z > 80, Z - FLANGE["t"], np.minimum(Z, 58.0)))      # its bosses hang on its face
    ph[(R < R_BORE) | (Z > z_h) | (Z < -114)] = 0
    ph[(R > R_BORE) & (R < R_OUT) & (Z < z_h) & (Z > -114)] = 1
    whole = lambda p: np.where((p > 0.97) | ribs, p, 1e-6)        # what does not go round is carried along and carries nothing itself
    m = ph > 0
    b.fill(m, G_CAST * ph, G_CAST * whole(ph), CAST["rho"] * ph, LOSS["housing"])
    # the shields; the one at the other end stands for the housing's inertia there, a mirror picture of this one
    for sg in (1, -1):
        ps = look(s["S"], s["rs"], s["zs"], R, sg * Z)
        ps[(sg * Z < 114) & (R > R_BORE - 0.04)] = 0
        m, rim = ps > 0, R > 119.6                                # lobes hang on the rim, ribs stand on the web
        b.fill(m, G_CAST * np.where(rim, ps, whole(ps)), G_CAST * np.where(rim, whole(ps), ps), CAST["rho"] * ps, LOSS["housing"])
    if after:                                                     # the flange: the housing's end in another body
        b.fill(b.box(R_SLEEVE, R_BORE, z_h, z_h + FLANGE["root"]), **al)
        p = look(s["H"], s["r"], s["z"], R, np.full(R.shape, z_h - 1.5))
        m = b.box(R_BORE, 139, z_h, 114)
        b.fill(m, G_ALU * p, G_ALU * whole(p), ALU["rho"] * p, LOSS["sleeve"])
    # between the clamped faces, and between sleeve and bore, there is nothing but springs
    for z0 in (114.0, -114.0 - lay, *((z_h - lay,) if after else ())):
        b.fill(b.box(R_BORE - 0.04, 140, z0, z0 + lay), 0.0)
    b.build()
    for name, z0, k in (("shield", 114.0, k_joint[0]), ("other end", -114.0 - lay, k_joint[0]), *((("housing", z_h - lay, k_joint[1]),) if after else ())):
        p, q = b.at(R_BORE, 127.8, z0, z0), b.at(R_BORE, 127.8, z0 + lay, z0 + lay)
        p, q = (x[np.isin(b.nr[x], np.intersect1d(b.nr[p], b.nr[q]))] for x in (p, q))
        b.tie(name, p, q, b.nr[p] ** 3 * span(b.nr[p]), k or 1e15, LOSS["housing"])
    across = lambda r0, z0, z1: (b.at(r0, r0, z0, z1), b.at(R_BORE, R_BORE, z0, z1))
    for sg in (-1, 1):
        p, q = across(117.55, sg * D.ORING_Z[1] - 1.9, sg * D.ORING_Z[1] + 1.9)
        b.tie("rubber" if sg > 0 else "rubber at the other end", p, q, span(b.nz[p]), K_ORING * 2 * pi * R_BORE ** 3, LOSS["oring"])
    if not after and k_dog:
        p, q = across(R_SLEEVE, 75, 82)
        b.tie("dogs", p, q, span(b.nz[p]), k_dog, loss_dog)
    if held in ("face", "both"):
        b.hold((*R_LAND, 126, 126))
    if held in ("feet", "both"):                                  # four feet at the bottom hold a round barrel softly: found in three dimensions (stand)
        q = np.concatenate([b.at(R_OUT, R_OUT, *sorted((sg * Z_FEET[0], sg * Z_FEET[1]))) for sg in (-1, 1)])
        w = K_FEET / len(q)
        S = sp.csc_matrix((np.full(len(q), w), (q, q)), shape=b.K.shape)
        b.K, b.H = (b.K + S).tocsc(), (b.H + LOSS["housing"] * S).tocsc()
    return b


def stiffness(b, T=1.0):
    """T over the stack's mean angle when T is spread evenly over the stack, N mm/rad; and the angle itself."""
    f = b.pull(R_SLOT, -70, 70, 1.0)                              # weights along the slots' bottom
    x = b.still(b.pull(R_TIP, -70, 70, T))
    return T / float(f @ x), x


def inertia(b, r1=R_SLEEVE, z0=-105, z1=101):
    """Of everything inside the bore, t mm2."""
    e = (b.rm < r1) & (b.zm < (107 if z1 > 84 else z1)) & (b.zm > z0)
    d4 = np.diff(b.r ** 4)[:, None] * np.diff(b.z)[None]
    return float((pi / 2 * b.rho * d4 * (e & (b.rho > 0))).sum())


# ================================================================================================ bodies in three dimensions
def stuff(E, nu, G=None, E_z=None, nu_z=None):
    """Stiffness matrix (xx, yy, zz, xy, yz, zx) of a material alike in every direction round the axis z: E, nu in the sheet, E_z along the axis,
    G when it is sheared along the axis."""
    E_z, nu_z = E_z or E, nu if nu_z is None else nu_z
    S = np.zeros((6, 6))
    S[0, 0] = S[1, 1] = 1 / E
    S[2, 2] = 1 / E_z
    S[0, 1] = S[1, 0] = -nu / E
    S[0, 2] = S[2, 0] = S[1, 2] = S[2, 1] = -nu_z / E_z
    S[3, 3] = 2 * (1 + nu) / E
    S[4, 4] = S[5, 5] = 1 / (G or E / 2 / (1 + nu))
    return np.linalg.inv(S)


class Solid:
    """Elastic bodies of eight-cornered bricks with three inner bending shapes (Wilson; Taylor's correction), so that a thin wall bends
    rightly. Every node moves along its own radius, round the ring and along the axis: so two sides of a sector that repeats are the same
    nodes. x: corners (elements, 8, 3) as radius, angle, z; t: their node numbers; mat: which stuff."""
    A = np.array([(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1), (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)], float)

    def __init__(self, x, t, mat, stuffs):
        self.t, self.n = np.asarray(t), int(np.max(t)) + 1
        x = np.asarray(x, float)
        self.pos = np.zeros((self.n, 3))
        self.pos[self.t.ravel()] = x.reshape(-1, 3)
        K = []
        for a in range(0, len(x), 4000):
            K.append(self._bricks(x[a:a + 4000], np.stack([stuffs[m] for m in np.asarray(mat)[a:a + 4000]])))
        K = np.concatenate(K)
        q = (3 * self.t[:, :, None] + np.arange(3)).reshape(len(x), 24)
        self.K = sp.csc_matrix((K.ravel(), (np.repeat(q, 24, 1).ravel(), np.tile(q, (1, 24)).ravel())), shape=(3 * self.n, 3 * self.n))
        self.K = (self.K + self.K.T) / 2
        self.fixed = np.zeros(3 * self.n, bool)
        self.lu = None

    @classmethod
    def cart(cls, X, C, strains=False):
        """Stiffness of bricks by their corners (e, 8, 3) in plain coordinates. strains: instead, for each of the eight inner points, what gives the
        strains there from corners and inner shapes, the volume it stands for, and the whole matrix before the inner shapes are taken out."""
        A, g = cls.A, 1 / sqrt(3)
        out, points = np.zeros((len(X), 33, 33)), []

        def grads(p):
            f = 1 + A * p
            return np.stack([A[:, 0] * f[:, 1] * f[:, 2], A[:, 1] * f[:, 0] * f[:, 2], A[:, 2] * f[:, 0] * f[:, 1]], 1) / 8          # (8, 3)
        J0 = np.einsum("ai,eaj->eij", grads(np.zeros(3)), X)
        d0, i0 = np.linalg.det(J0), np.linalg.inv(J0)
        assert (d0 > 0).all(), ("a brick inside out", int((d0 <= 0).sum()))
        for p in A * g:
            dn = grads(p)
            J = np.einsum("ai,eaj->eij", dn, X)
            d = np.linalg.det(J)
            assert (d > 0).all(), ("a brick folded", int((d <= 0).sum()))
            G = np.concatenate([np.einsum("eij,aj->eai", np.linalg.inv(J), dn), np.einsum("eij,aj->eai", i0, np.diag(-2 * p)) * (d0 / d)[:, None, None]], 1)       # (e, 11, 3)
            B = np.zeros((len(X), 6, 33))
            for a, (i, j) in enumerate(((0, 0), (1, 1), (2, 2), (0, 1), (1, 2), (2, 0))):
                B[:, a, i::3] = G[:, :, j]
                if i != j:
                    B[:, a, j::3] = G[:, :, i]
            out += np.einsum("eki,ekl,elj,e->eij", B, C, B, d, optimize=True)
            if strains:
                points.append((B, d))
        if strains:
            return np.stack([b for b, _ in points], 1), np.stack([d for _, d in points], 1), out
        return out[:, :24, :24] - out[:, :24, 24:] @ np.linalg.solve(out[:, 24:, 24:], out[:, 24:, :24])

    def _bricks(self, x, C):
        c, s = np.cos(x[..., 1]), np.sin(x[..., 1])
        k = self.cart(np.stack([x[..., 0] * c, x[..., 0] * s, x[..., 2]], -1), C)
        R = np.zeros((len(x), 24, 24))
        i = 3 * np.arange(8)
        R[:, i, i], R[:, i, i + 1], R[:, i + 1, i], R[:, i + 1, i + 1], R[:, i + 2, i + 2] = c, -s, s, c, 1
        return np.einsum("eji,ejk,ekl->eil", R, k, R, optimize=True)

    def near(self, r=None, phi=None, z=None, e=1e-6):
        """Nodes whose radius, angle, z lie in the ranges given."""
        ok = np.ones(self.n, bool)
        for v, w in zip(self.pos.T, (r, phi, z)):
            if w is not None:
                ok &= (v > np.min(w) - e) & (v < np.max(w) + e)
        return np.nonzero(ok)[0]

    def fix(self, nodes, ways=(0, 1, 2)):
        for w in ways:
            self.fixed[3 * np.asarray(nodes) + w] = True
        return self

    def solve(self, f):
        a = np.nonzero(~self.fixed)[0]
        if self.lu is None:
            self.lu = spl.splu(self.K[a][:, a], permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.0, options=dict(SymmetricMode=True))
        f = np.asarray(f, float)
        u = np.zeros(f.shape)
        u[a] = self.lu.solve(f[a])
        return u


# ================================================================================================ the dog in its hole
DOG = dict(r=3.43, end=115.12, root=120.07, thread_r=4.6, thread=(121.07, 131.1), chamfer=0.4,      # the screw: ISO 4028 M10 x 16
           hole=7.05 / 2, floor=D.SLEEVE_OD / 2 - D.STATOR_LOCK["depth"], edge=0.4, z=D.STATOR_LOCK["z"], boss=(11.3, 132.0))
DOG["touch"] = (DOG["end"] + DOG["chamfer"], R_BORE - DOG["edge"])                # from here to here the dog's flank meets the hole's
DOG["arm"] = sum(DOG["touch"]) / 2
CORE = stuff(200e3 * D.STACK_FACTOR, 0.29, G_BETWEEN, 180e3)      # the wound stack as Huang et al. 2023 take it, its sheets' own stiffness in the plane
STUFFS = [stuff(205e3, 0.30), stuff(70e3, 0.33), stuff(72e3, 0.33), CORE]


class Plan:
    """Quads of a strip (u along the ring, z) round a round hole or pin: a disc, a ring round it out to a square, and plain cells beyond."""

    def __init__(self, a, u, z, m=10, inner=2, outer=4, p=1.35):
        s = np.linspace(-1, 1, m + 1)
        th = pi / 4 * np.sign(s) * np.abs(s) ** p                 # closer together where the pin presses
        t = np.tan(th)
        k = np.concatenate([th[:-1] + q * pi / 2 for q in range(4)])
        self.angle = k
        C = np.stack([np.cos(k), np.sin(k)], 1)
        Q = C / np.abs(C).max(1)[:, None]
        n4 = 4 * m
        self.nodes, self.quads, self.tag = [], [], []             # nodes: (unit disc part, square part, plain part)
        add = lambda d, q, x: (self.nodes.append(np.hstack([np.broadcast_to(np.asarray(v, float), (len(x if x is not None else (d if d is not None else q)), 2)) for v in
                                                            (d if d is not None else 0, q if q is not None else 0, x if x is not None else 0)])), sum(len(n) for n in self.nodes) - len(self.nodes[-1]))[1]
        # the disc: a square in the middle, layers out to the circle
        g = np.stack(np.meshgrid(t, t, indexing="ij"), -1).reshape(-1, 2) * 0.58
        i0 = add(g, None, None)
        I = i0 + np.arange((m + 1) ** 2).reshape(m + 1, m + 1)
        self._cells(I, "disc")
        rim = np.concatenate([I[m, :-1], I[::-1, m][:-1], I[0, ::-1][:-1], I[:, 0][:-1]])                      # counter-clockwise from -45 degrees
        S = g[rim - i0]
        last = rim
        for l in range(1, inner + 1):
            w = l / inner
            j = add((1 - w) * S + w * C, None, None) + np.arange(n4)
            self._band(last, j, "disc")
            last = j
        self.pin = last                                           # nodes on the disc's edge
        # the ring from the hole's edge to the square
        j = add(C, None, None) + np.arange(n4)
        self.hole, last = j, j
        for l in range(1, outer + 1):
            w = (l / outer) ** 1.35
            j = add((1 - w) * C, w * Q * a, None) + np.arange(n4)
            self._band(last, j, "ring")
            last = j
        # plain cells beyond
        U, Z = np.unique(np.round(np.r_[u, t * a], 6)), np.unique(np.round(np.r_[z, t * a], 6))
        i1 = add(None, None, np.stack(np.meshgrid(U, Z, indexing="ij"), -1).reshape(-1, 2))
        I = i1 + np.arange(len(U) * len(Z)).reshape(len(U), len(Z))
        out = np.ones((len(U) - 1, len(Z) - 1), bool)
        um, zm = (U[1:] + U[:-1]) / 2, (Z[1:] + Z[:-1]) / 2
        out[np.ix_(np.abs(um) < a, np.abs(zm) < a)] = False
        self._cells(I, "plain", out)
        self.nodes, self.quads, self.tag = np.concatenate(self.nodes), np.concatenate(self.quads), np.concatenate(self.tag)
        self.a = a

    def _cells(self, I, tag, keep=None):
        q = np.stack([I[:-1, :-1], I[1:, :-1], I[1:, 1:], I[:-1, 1:]], -1)
        q = q.reshape(-1, 4) if keep is None else q[keep]
        self.quads.append(q), self.tag.append(np.full(len(q), tag))

    def _band(self, a, b, tag):
        q = np.stack([a, b, np.roll(b, -1), np.roll(a, -1)], 1)
        self.quads.append(q), self.tag.append(np.full(len(q), tag))

    def at(self, rho):
        """The nodes' places (u, z from the pin's axis) when the round has the radius rho."""
        n = self.nodes
        return n[:, :2] * rho + n[:, 2:4] + n[:, 4:6]


def raise_up(plan, levels, rho, stuff_of, z0, half):
    """Bricks: the plan's quads between radii `levels`; rho(tag, radius): the round's radius there; stuff_of(tag, u, z, r): number of the material or -1 for
    air, at the bricks' middles; half: the sector's half angle (it repeats beyond). Returns corners, materials, and (level, plan node) of every corner."""
    X, M, W = [], [], []
    for l in range(len(levels) - 1):
        r = levels[l:l + 2]
        for tag in ("disc", "ring", "plain"):
            q = plan.quads[plan.tag == tag]
            c = []
            for x in r:
                p = plan.at(rho(tag, x))
                e = np.arcsin(plan.a / x)
                ph = np.where(np.abs(p[:, 0]) <= plan.a + 1e-9, np.arcsin(np.clip(p[:, 0] / x, -1, 1)),
                              np.sign(p[:, 0]) * (e + (np.abs(p[:, 0]) - plan.a) / (plan.u_end - plan.a) * (half - e)))
                c.append(np.stack([np.full(len(p), x), ph, p[:, 1] + z0], 1)[q])
            x = np.concatenate(c, 1)                              # corners 0 .. 3 below, 4 .. 7 above: (u, z, r) turns the same way as (r, u, z)
            mid = plan.at(rho(tag, sum(r) / 2))[q].mean(1)
            m = stuff_of(tag, mid[:, 0], mid[:, 1] + z0, sum(r) / 2)
            k = m >= 0
            X.append(x[k]), M.append(m[k])
            W.append(np.concatenate([np.stack([np.full(q.shape, l + j), q], -1) for j in (0, 1)], 1)[k])
    return np.concatenate(X), np.concatenate(M), np.concatenate(W)


def weld(x, half):
    """Numbers for corners: the same place, or the same place a sector further, is the same node."""
    k = np.round(x.reshape(-1, 3), 5)
    k[np.abs(k[:, 1] + half) < 2e-5, 1] = round(half, 5)
    _, i = np.unique(k, axis=0, return_inverse=True)
    return i.reshape(x.shape[:2])


class Dog:
    """One of the two dogs against the flank of its hole: the sleeve on its core on one side, screw and housing on the other, each solved for
    a unit force at every place where they can touch; then the touching itself (no pull, no friction) for any play and any load."""

    def __init__(self, m=10, outer=4, log=print):
        half = pi / 2
        lv = np.linspace(*DOG["touch"], 7)
        lv[np.argmin(np.abs(lv - 117.55))] = 117.55               # the o-ring groove's floor
        self.levels = lv
        # the sleeve and its core
        u = np.array([7.5, 10.5, 15, 22, 32, 48, 70, 100, 140, 188.4])
        P = self.P = Plan(5.5, np.r_[-u, u], np.array([45, 49.23, 52.6, 57, 62, 65.5, 69, 70, 71]) - DOG["z"], m=m, outer=outer)
        P.u_end = 188.4
        lev = np.r_[93.5, 101.5, 110, 111.4, 112.8, 114, DOG["floor"], lv, R_SLEEVE]

        def what(tag, u, z, r):
            o = np.full(len(u), 1)
            if r < 110:
                o[:] = np.where(z < 70, 3, -1)
            if r > 114:
                o[(z < 62) & ((z > 52.6) | (z < 49.23))] = -1     # the channel, and one rib of it
            if r > 117.55:
                o[(z > 69) & (z < 73)] = -1
            if r > DOG["floor"] and tag == "disc":
                o[:] = -1
            return o
        self.sleeve = self._body(P, lev, lambda tag, r: DOG["hole"], what, half)
        S = self.sleeve
        S.fix(S.near(r=93.5))
        # the screw in the housing
        u = np.array([14, 18, 25, 35, 50, 75, 110, 150, 188.4])
        Q = self.Q = Plan(11.5, np.r_[-u, u], np.array([40, 50, 60, 95, 102.5, 108, 114]) - DOG["z"], m=m, outer=outer + 1)
        Q.u_end = 188.4
        lev = np.r_[DOG["end"], lv, R_BORE, DOG["thread"][0], 123.2, R_OUT, 127.8, 130.0, DOG["thread"][1], DOG["boss"][1]]

        def rho(tag, r):
            return DOG["thread_r"] if tag != "disc" or r > R_BORE + 0.5 else DOG["r"]

        def what(tag, u, z, r):
            o = np.full(len(u), -1)
            if tag == "disc":
                o[:] = 0 if r < DOG["thread"][1] else -1
            elif r > R_BORE:
                o[(r < R_OUT) | ((z > 102.5) & (r < 127.8)) | ((tag == "ring") & (np.hypot(u, z - DOG["z"]) < DOG["boss"][0]))] = 2
            return o
        self.screw = self._body(Q, lev, rho, what, half)
        H = self.screw
        far = np.r_[H.near(r=(R_BORE, 128), z=114), H.near(r=(R_BORE, 128), z=40)]
        H.fix(far)
        log(f"dog: sleeve {3 * S.n} and screw with housing {3 * H.n} freedoms")
        self._touch(log)

    @staticmethod
    def _body(plan, levels, rho, what, half):
        x, m, w = raise_up(plan, levels, rho, what, DOG["z"], half)
        t = weld(x, half)
        b = Solid(x, t, m, STUFFS)
        b.who = {}
        b.where = dict(zip(map(tuple, w.reshape(-1, 2)), t.ravel()))
        b.levels = levels
        return b

    def _touch(self, log):
        """Unit forces at the pairs of the flank |angle| < 90 degrees: C, the give of both bodies together, mm/N."""
        k = np.nonzero(np.abs((self.P.angle + pi) % (2 * pi) - pi) < radians(88))[0]
        self.th = np.tile(self.P.angle[k], len(self.levels))
        self.lv = np.repeat(np.arange(len(self.levels)), len(k))
        n = len(self.th)
        self.C = np.zeros((n, n))
        for b, plan, nodes, sign in ((self.sleeve, self.P, self.P.hole, 1), (self.screw, self.Q, self.Q.pin, -1)):
            f = np.zeros((3 * b.n, n))
            for i in range(n):
                l = int(np.argmin(np.abs(b.levels - self.levels[self.lv[i]])))
                q = b.where[(l, nodes[k[i % len(k)]])]
                ph, c, s = b.pos[q, 1], cos(self.th[i]), sin(self.th[i])
                f[3 * q:3 * q + 3, i] = (c * sin(ph), c * cos(ph), s)
            u = b.solve(f)
            self.C += f.T @ u
            b.f, b.u = f, u
        self.C = (self.C + self.C.T) / 2
        d = np.diff(np.r_[(self.levels[1:] + self.levels[:-1]) / 2])
        high = np.r_[(self.levels[1] - self.levels[0]) / 2, d, (self.levels[-1] - self.levels[-2]) / 2]
        turned = (self.P.angle[k] + pi) % (2 * pi) - pi
        wide, o = np.zeros(len(k)), np.argsort(turned)
        a = turned[o]
        e = np.r_[a[0], (a[1:] + a[:-1]) / 2, a[-1]]
        wide[o] = np.diff(e)
        self.area = high[self.lv] * np.tile(wide, len(self.levels)) * DOG["r"]
        # what the round ring alone would give under the same torque spread evenly: that part belongs to the twisting body
        give = 0.0
        for b, r0 in ((self.sleeve, R_SLEEVE), (self.screw, R_BORE)):
            q = b.near(r=r0, z=(73, 84))
            a = self._areas(b, r0, q)
            g = np.zeros(3 * b.n)
            g[3 * q + 1] = a * r0 / (a * r0 * r0).sum()           # one N mm
            v = b.solve(g)
            give += float((v[3 * q + 1] * a).sum() / (a * r0).sum())
        self.round = give * DOG["arm"] ** 2                       # mm at the dog for one N of the dog

    @staticmethod
    def _areas(b, r0, q):
        """The surface each of the nodes q on the cylinder r0 stands for."""
        t = b.t
        on = np.abs(b.pos[t][..., 0] - r0) < 1e-6
        e = np.nonzero(on.sum(1) == 4)[0]
        top = np.array([t[i][on[i]] for i in e])
        p = b.pos[top]
        ph = np.unwrap(p[..., 1] * 1.0, axis=1, period=pi)
        x, z = r0 * (ph - ph[:, :1]), p[..., 2]
        a = 0.5 * np.abs((x[:, 2] - x[:, 0]) * (z[:, 3] - z[:, 1]) - (x[:, 3] - x[:, 1]) * (z[:, 2] - z[:, 0]))
        w = np.bincount(top.ravel(), np.repeat(a / 4, 4), b.n)
        return w[q]

    def crush(self, ways, play, log=None, tol=2e-5, most=400):
        """Pressed to each of `ways` in turn (mm beyond first touch) with the sleeve's metal yielding round the hole: 6082-T6, Rp0.2 260 MPa (EN 755-2), a little
        hardening up to Rm 310. Rows: way, force N, how far the hole stays open once the force is gone (mm), largest plastic strain."""
        from scipy.optimize import nnls
        S, E, nu, y0, hard = self.sleeve, 70e3, 0.33, 260.0, 900.0
        mid = S.pos[S.t].mean(1)
        e = np.nonzero((np.abs(mid[:, 1]) * 118 < 7) & (mid[:, 0] > 112.8) & (mid[:, 2] > 73))[0]
        t = S.t[e]
        x = S.pos[t]
        c, s = np.cos(x[..., 1]), np.sin(x[..., 1])
        D_ = stuff(E, nu)
        B, vol, K = Solid.cart(np.stack([x[..., 0] * c, x[..., 0] * s, x[..., 2]], -1), np.broadcast_to(D_, (len(e), 6, 6)), strains=True)
        inner = np.linalg.solve(K[:, 24:, 24:], np.concatenate([K[:, 24:, :24], np.broadcast_to(np.eye(9), (len(e), 9, 9))], 2))
        a_u, a_f = inner[:, :, :24], inner[:, :, 24:]            # inner shapes: -a_u u + a_f f
        R = np.zeros((len(e), 24, 24))
        i = 3 * np.arange(8)
        R[:, i, i], R[:, i, i + 1], R[:, i + 1, i], R[:, i + 1, i + 1], R[:, i + 2, i + 2] = c, -s, s, c, 1
        q = (3 * t[:, :, None] + np.arange(3)).reshape(len(e), 24)
        BD = np.einsum("epki,kl,ep->epil", B, D_, vol, optimize=True)
        G = E / 2 / (1 + nu)
        L = np.linalg.cholesky(self.C + 1e-12 * np.trace(self.C) / len(self.C) * np.eye(len(self.C)))
        ep, bar = np.zeros((len(e), 8, 6)), np.zeros((len(e), 8))
        f, rows = S.f, []

        def load(ep):
            """What the plastic strain does to the sleeve as a load: displacements, and the inner shapes' own part."""
            g = np.einsum("epil,epl->ei", BD, ep, optimize=True)
            h = np.einsum("eji,ej->ei", R, g[:, :24] - np.einsum("eji,ej->ei", a_u, g[:, 24:]))
            F_ = np.zeros(3 * S.n)
            np.add.at(F_, q.ravel(), h.ravel())
            return S.solve(F_), np.einsum("eij,ej->ei", a_f, g[:, 24:])
        u_p, in_p = load(ep)
        for way in ways:
            ep0, bar0, now = ep.copy(), bar.copy(), ep.copy()
            old = None
            for it in range(most):
                b = way * np.cos(self.th) - play / 2 * (1 - np.cos(self.th)) - f.T @ u_p
                p, _ = nnls(L.T, np.linalg.solve(L, b), maxiter=20000)
                u = S.u @ p + u_p
                v = np.einsum("eij,ej->ei", R, u[q])
                a = -np.einsum("eij,ej->ei", a_u, v) + in_p
                eps = np.einsum("epki,ei->epk", B, np.concatenate([v, a], 1), optimize=True)
                sg = (eps - ep0) @ D_
                m = sg[..., :3].mean(-1, keepdims=True)
                dev = np.concatenate([sg[..., :3] - m, sg[..., 3:]], -1)
                eq = np.sqrt(1.5 * ((dev[..., :3] ** 2).sum(-1) + 2 * (dev[..., 3:] ** 2).sum(-1)))
                dg = np.maximum(eq - y0 - hard * bar0, 0) / (3 * G + hard)
                want = ep0 + (1.5 * dg / np.maximum(eq, 1e-9))[..., None] * dev * np.array([1, 1, 1, 2, 2, 2])
                now = now + 1.45 * (want - now)
                u_p, in_p = load(now)
                P_ = float((p * np.cos(self.th)).sum())
                if old is not None and abs(P_ - old) < tol * max(P_, 1.0) and np.abs(want - now).max() < 2e-5:
                    break
                old = P_
            ep, bar = now, bar0 + dg
            left = (f.T @ u_p + play / 2 * (1 - np.cos(self.th))) / np.cos(self.th)
            rows.append((way, P_, float(left.min()), float(bar.max()), it))
            if log:
                log(f"way {way:.4f} mm  force {P_:7.0f} N  stays open {1e3 * left.min():6.2f} um  plastic strain {bar.max():.4f}  ({it} rounds)")
        return np.array(rows)

    def stiff(self, T, play):
        """What the two dogs hold for a small swing about the torque T (N mm) that presses them, N mm/rad, without what the round ring gives anyway."""
        F0 = abs(T) / 2 / DOG["arm"]
        if not hasattr(self, "_w"):
            self._w = {}
        if play not in self._w:
            w = np.r_[0, np.geomspace(1e-4, 0.05, 28)]
            self._w[play] = w, np.array([0.0] + [self.press(x, play)[0] for x in w[1:]])
        w, F_ = self._w[play]
        x = np.interp(F0, F_, w)
        e = 0.12 * x
        k = (self.press(x + e, play)[0] - self.press(x - e, play)[0]) / (2 * e)
        return 2 * DOG["arm"] ** 2 / (1 / k - self.round)

    def press(self, way, play):
        """The dog pushed `way` mm beyond first touch; play: the difference of the diameters. Force along the ring (N) and the forces of the pairs."""
        from scipy.optimize import nnls
        if not hasattr(self, "_L"):
            self._L = np.linalg.cholesky(self.C + 1e-12 * np.trace(self.C) / len(self.C) * np.eye(len(self.C)))
        b = way * np.cos(self.th) - play / 2 * (1 - np.cos(self.th))
        p, _ = nnls(self._L.T, np.linalg.solve(self._L, b), maxiter=20000)
        return float((p * np.cos(self.th)).sum()), p


# ================================================================================================ the flange between its bolts
HEAD = dict(d_w=14.9, d_h=9.0, cone=0.45)                         # M8 flange head, EN 1662: what it presses on; the clearance hole; tangent of the pressure cone's angle after VDI 2230


def between_bolts(real=True, side="housing", h=2.6):
    """One bolt's share of the ring, 36 degrees that repeat: the sleeve's end with the flange, the housing's end, the shield's rim. real: the faces touch
    only where the bolts press them together, holes and lobes as they are; else plain rings, stuck together all round (as the twisting body has
    them). A torque goes in along the sleeve at z 72 and out through the housing (z 62) or the shield's land. Angle at z 72 for 1 N mm on the whole ring."""
    z_h, z_s, t = 114 - FLANGE["t"], 114.0, 1e-3
    half = pi / D.SHIELD_BOLTS
    r = lines([98.7, 102.4, 110, 112, R_SLEEVE, R_BORE, 120.7, R_OUT, 127.8, 130, 133, 136, 139], h)
    ph = np.linspace(-half, half, 2 * int(round(half * 128 / h)) + 1)
    z = np.unique(np.round(np.r_[lines([62, 72, 78, z_h - 11.5, z_h - 3, z_h], 3.6), z_h + t, lines([z_h + 3.5, 107, 108, 111, z_s - 0.6, z_s], 3.6), z_s + t, lines([118.2, 120.3, 122.6, 124, 126], 2.6)], 6))
    R, P, Z = np.meshgrid(r, ph, z, indexing="ij")
    c = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
    n = np.array(R.shape) - 1
    corner = lambda a: np.stack([a[i:n[0] + i, j:n[1] + j, k:n[2] + k].ravel() for i, j, k in c], 1)
    x = np.stack([corner(a) for a in (R, P, Z)], -1)
    rm, pm, zm = x.mean(1).T
    d = np.hypot(rm * np.cos(pm) - 130, rm * np.sin(pm))          # from the bolt's axis
    lobe = (d < 9) | ((np.abs(rm * np.sin(pm)) < 9) & (rm < 130))
    if not real:
        d, lobe = np.full(d.shape, 99.0), np.zeros(d.shape, bool)
    outline = (rm < 127.8) | lobe
    m = np.full(len(x), -1)
    m[(rm > 110) & (rm < R_SLEEVE) & (zm > 72) & (zm < 107)] = 1
    m[(rm > R_SLEEVE - 1e-3) & (rm < R_BORE) & (zm > z_h + t) & (zm < 107)] = 1
    m[(rm > R_BORE) & outline & (zm > z_h + t) & (zm < z_s) & (d > HEAD["d_h"] / 2)] = 1
    m[(rm > R_BORE) & (zm < z_h) & ((rm < R_OUT) | (outline & (zm > z_h - 11.5)) | (lobe & (rm < zm + FLANGE["t"] + 47)))] = 2
    sh = ((rm > 118) & outline & (zm > z_s + t) & (zm < np.where(lobe, 124, 122.6))) | ((rm < R_SLEEVE) & (zm > z_s + t) & (zm < 118.2) & ((rm > 112) | (rm < 102.4)))
    sh |= ((rm > 112) & (rm < 119.7) & (zm > 108)) | ((rm < 102.4) & (zm > 113.4)) | ((rm < 119.7) & (zm > 120.3))
    m[sh & (d > HEAD["d_h"] / 2)] = 2
    keep = m >= 0
    x, m = x[keep], m[keep]
    # which nodes of the two faces are one: those under the pressure
    y = x.copy()
    for z0, deep in ((z_h, D.SHIELD_T + FLANGE["t"]), (z_s, D.SHIELD_T)):
        on = np.abs(y[..., 2] - (z0 + t)) < 1e-6
        far = np.hypot(y[..., 0] * np.cos(y[..., 1]) - 130, y[..., 0] * np.sin(y[..., 1])) > HEAD["d_w"] / 2 + deep * HEAD["cone"]
        stuck = on & (y[..., 0] > 120.6) & (~far if real else True)
        y[stuck, 2] = z0
    b = Solid(y, weld(y, half), m, STUFFS)
    if side == "housing":
        b.fix(b.near(r=(R_BORE, 140), z=62))
    else:
        b.fix(b.near(r=(98.7, 119.7), z=126))
    q = b.near(r=(110, R_SLEEVE), z=72)
    f = np.zeros(3 * b.n)
    w = np.zeros(b.n)
    face = [np.abs(b.pos[b.t][:, :, 2] - 72) < 1e-6]
    e = np.nonzero((face[0].sum(1) == 4) & (b.pos[b.t][:, :, 0].max(1) < R_SLEEVE + 1e-6))[0]
    for i in e:
        k = b.t[i][face[0][i]]
        w[k] += (np.ptp(b.pos[k, 0]) * b.pos[k, 0].mean()) / 4
    f[3 * q + 1] = w[q] * b.pos[q, 0] / (w[q] * b.pos[q, 0] ** 2).sum() / D.SHIELD_BOLTS
    u = b.solve(f)
    b.u = u
    return float((u[3 * q + 1] * w[q]).sum() / (b.pos[q, 0] * w[q]).sum()), b


# ================================================================================================ the swing
ORDERS = np.array([24, 48, 72, 96])                               # what turns the whole ring one way at a time: only multiples of 24 do
PACK_Z = [(-70.0 + D.PACK_L * i, -70.0 + D.PACK_L * (i + 1)) for i in range(D.ROTOR_PACKS)]
HILL = 153.0                                                      # Nm: 80 km/h up a 10 % grade with a trailer (RUNNING.md, `yokus`)


def ripple():
    """The torque on the stator by order for a straight rotor over the whole stack, from the solved field states: currents, angles, orders (0 first), Nm."""
    p = F.WORK.parent / "hold_orders.npz"
    if not p.exists():
        import vibration as V
        P = V.Pull()
        r = np.hypot(*P.nodes.T) * (P.iron | P.copper)
        Is, gs = np.r_[0.0, F.CURRENTS], np.array(list(F.GAMMAS), float)
        k = np.r_[0, ORDERS]
        T = np.zeros((len(Is), len(gs), len(k)), complex)
        for a, I in enumerate(Is):
            for b, g in enumerate(gs):
                c = P.orders(F.load_point(I, g if I else 0)["u"], int(ORDERS[-1]))
                T[a, b] = (-V.CELLS * (c[:, :, 1] * r[None]).sum(1) * 1e-3)[k // 8]
        np.savez(p, I=Is, gamma=gs, k=k, T=T, geometry=F.geometry_key())
    d = np.load(p)
    assert str(d["geometry"]) == F.geometry_key(), "hold_orders.npz is of another motor: delete it"
    return d["I"], d["gamma"], d["T"]


class Pulls:
    """The exciting torque of each of the four packs at any speed and torque of the operating map."""

    def __init__(self):
        from scipy.interpolate import RectBivariateSpline as Spline
        import vibration as V
        I, g, T = ripple()
        k = g < 90                                                # the generator is the mirror picture: T_k(180 - g) = -conj T_k(g)
        G = np.r_[g, 180 - g[k][::-1]]
        T = np.concatenate([T, -np.conj(T[:, k][:, ::-1])], 1)
        self.s = [[Spline(I, G, f(T[:, :, q])) for f in (np.real, np.imag)] for q in range(T.shape[2])]
        self.lim = G[0], G[-1]
        self.duty = V.Duty()
        self.rpm, self.torque = V.speeds(), V.TORQUES

    def at(self, rpm, torque):
        """[rpm][torque][order][pack], Nm, complex; and the mean torque that comes with it."""
        I, g = (x.T for x in self.duty.at(rpm, torque))
        out, mean = np.zeros(I.shape + (len(ORDERS), D.ROTOR_PACKS), complex), np.zeros(I.shape)
        for i, a in enumerate(D.SKEW):                            # a pack ahead by a sees the current at gamma - 4 a (vibration.py: Loads.at)
            ga = np.clip(g - F.P2 * a, *self.lim)
            mean += self.s[0][0](I, ga, grid=False) / D.ROTOR_PACKS
            for q, k in enumerate(ORDERS):
                re, im = self.s[q + 1]
                out[:, :, q, i] = (re(I, ga, grid=False) + 1j * im(I, ga, grid=False)) * np.exp(1j * radians(k * a)) / D.ROTOR_PACKS
        return out, mean


class Answer:
    """How a hold swings under a torque of one N m on each pack, at any frequency."""

    def __init__(self, b, after, count=36):
        self.b, self.after = b, after
        self.hz, X = b.modes(count)
        f = np.stack([b.pull(R_TIP, *z, 1e3) for z in PACK_Z], 1)
        self.f, self.X = X.T @ f, X
        self.k = X.T @ (b.K @ X) + 1j * (X.T @ (b.H @ X))
        rest = b.still(f) - X @ (self.f / (2 * pi * self.hz[:, None]) ** 2)                  # what the modes left out give at rest
        z1 = 100 if after else 84
        self.sleeve, self.teeth = b.at(R_SLEEVE, R_SLEEVE, -84, z1), b.at(R_TIP, R_TIP, -70, 70)
        self.sleeve, self.teeth = (q[np.argsort(b.nz[q])][::4] for q in (self.sleeve, self.teeth))
        self.rows = np.r_[self.sleeve, self.teeth]
        gate = "shield" if after else "dogs"
        self.out = X[self.rows]
        if gate in b.ties:                                        # the last row: the torque through the hold, N mm
            self.out, rest = np.vstack([self.out, b.through(gate, X)]), np.vstack([rest[self.rows], b.through(gate, rest)])
        else:
            self.out, rest = np.vstack([self.out, 0 * X[:1]]), np.vstack([rest[self.rows], 0 * rest[:1]])
        self.rest = rest
        self.loss = np.imag(np.diag(self.k)) / np.real(np.diag(self.k))

    def at(self, hz):
        """[frequency][place][pack]: rad."""
        w2 = (2 * pi * np.asarray(hz, float)) ** 2
        A = self.k[None] - w2[:, None, None] * np.eye(len(self.hz))
        a = np.linalg.solve(A, np.broadcast_to(self.f, (len(w2),) + self.f.shape))
        return np.einsum("pm,wmq->wpq", self.out, a) + self.rest


def swing(answer, T, rpm):
    """From the packs' torques [rpm][torque][order][pack], Nm: the largest turning to one side, um, on the sleeve and at the teeth's tips, and the largest
    swing of the torque through the hold, Nm: [rpm][torque][these three]."""
    n = len(answer.sleeve)
    S = np.stack([np.einsum("rpq,rtq->rtp", answer.at(k * rpm / 60), T[:, :, i]) for i, k in enumerate(ORDERS)], 2)             # [rpm][torque][order][place]
    e = np.exp(1j * np.outer(np.arange(64) * 2 * pi / 64, ORDERS / 24))
    out = np.zeros(S.shape[:2] + (3,))
    for i in range(len(rpm)):
        a = np.abs(np.einsum("ak,tkp->tap", e, S[i]).real).max(1)
        out[i, :, 0], out[i, :, 1], out[i, :, 2] = a[:, :n].max(1) * R_SLEEVE * 1e3, a[:, n:-1].max(1) * R_TIP * 1e3, a[:, -1] * 1e-3
    return out, S


# ================================================================================================ the clamped joint
MU = dict(usual=0.12, low=0.05)                                   # between the faces: what is usually taken for aluminium, and the low end of what was measured (SOURCES)
JOINT = dict(n=D.SHIELD_BOLTS, arm=D.SHIELD_BOLT_PCD / 2, d=8.0, P=1.25, d2=7.188, d3=6.466, d_w=HEAD["d_w"], d_h=HEAD["d_h"], shank=18.0, length=FLANGE["bolt_l"],
             grip=D.SHIELD_T + FLANGE["t"], mu_bolt=(0.08, 0.12, 0.16), tool=0.05, embed=0.010, cast_Rm=240.0, thread_in_from=1.0,
             warm=100.0, cold=-40.0, room=20.0, a_steel=11.7e-6, a_cast=21.0e-6, a_wrought=23.4e-6)


def joint(torque=24.0, cls="10.9", j=JOINT):
    """The ten M8 after VDI 2230's steps: preload from the tightening torque with its scatter, what settling and cold take away and warmth adds, pressure
    under the head, the aluminium thread, and the torque at which the clamped faces would slip."""
    Rp, Rm = {"8.8": (640.0, 800.0), "10.9": (940.0, 1040.0)}[cls]
    ring = (j["d_w"] + j["d_h"]) / 4
    turn = lambda mu: 1 / (0.159 * j["P"] + 0.577 * j["d2"] * mu + ring * mu)
    F0 = {mu: torque * 1e3 * turn(mu) for mu in j["mu_bolt"]}
    lo, mid, hi = F0[j["mu_bolt"][2]] * (1 - j["tool"]), F0[j["mu_bolt"][1]], F0[j["mu_bolt"][0]] * (1 + j["tool"])
    E, A, A3 = STEEL["E"], pi / 4 * j["d"] ** 2, pi / 4 * j["d3"] ** 2
    give_bolt = 0.5 * j["d"] / (E * A) + j["shank"] / (E * A) + (j["grip"] - j["shank"]) / (E * A3) + 0.5 * j["d"] / (E * A3) + 0.33 * j["d"] / (CAST["E"] * A)
    D_A = 26.0                                                    # mm of flange round a bolt that is pressed (its width is 19, along the ring there is more)
    x = (j["grip"] * j["d_w"] / D_A ** 2) ** (1 / 3)
    A_pressed = pi / 4 * (j["d_w"] ** 2 - j["d_h"] ** 2) + pi / 8 * j["d_w"] * (D_A - j["d_w"]) * ((x + 1) ** 2 - 1)
    give_parts = j["grip"] / (CAST["E"] * A_pressed)
    give = give_bolt + give_parts
    settle = j["embed"] / give
    dl = lambda t: (D.SHIELD_T * (j["a_cast"] - j["a_steel"]) + FLANGE["t"] * (j["a_wrought"] - j["a_steel"])) * (t - j["room"])
    warm, cold = dl(j["warm"]) / give, dl(j["cold"]) / give
    least, usual, most = lo - settle + cold, mid - settle, hi + warm
    slip = lambda F_, mu: j["n"] * F_ * mu * j["arm"] * 1e-3
    A_head = pi / 4 * (j["d_w"] ** 2 - j["d_h"] ** 2)
    deep = j["length"] - j["grip"] - j["thread_in_from"]
    strip = pi * j["d"] * (deep - 0.8 * j["P"]) / j["P"] * (j["P"] / 2 + (j["d"] - j["d2"]) * tan(radians(30))) * 0.65 * j["cast_Rm"]
    As = pi / 4 * (j["d"] - 0.9382 * j["P"]) ** 2
    tau = lambda F_, mu: (0.159 * j["P"] + 0.577 * j["d2"] * mu) * F_ / (pi / 16 * ((j["d2"] + j["d3"]) / 2) ** 3)
    worst = max(sqrt((F_ / As) ** 2 + 3 * tau(F_, mu) ** 2) for mu, F_ in ((j["mu_bolt"][0], hi), (j["mu_bolt"][1], mid)))
    return dict(tightening_Nm=torque, bolt=f"M8x{j['length']:.0f}-{cls}", preload_N=dict(least=lo, usual=mid, most=hi), scatter=hi / lo, settling_um=1e3 * j["embed"], settling_N=settle, cold_N=cold, warm_N=warm,
                clamp_N=dict(least_cold=least, usual_room=usual, most_warm=most), bolt_give_mm_per_N=give_bolt, parts_give_mm_per_N=give_parts,
                slip_Nm={f"{k}_{w}": slip(F_, m) for k, m in MU.items() for w, F_ in (("least", least), ("expected", usual))},
                head_MPa=dict(usual=mid / A_head, most_warm=most / A_head), thread_engaged_mm=deep, thread_strips_N=strip, bolt_breaks_N=As * Rm, bolt_stress_MPa=worst, bolt_yields_MPa=Rp)


# ================================================================================================ the strike across the play
RUB = dict(load_N_mm=1.2 * 4.4482 / 25.4, wet_N_mm2=10.5 * 4.4482 / 25.4 ** 2, squeeze=0.18,      # an o-ring of 70 Shore A rubbing, squeezed by 18 %, at 2 bar (Parker, figures 5-9 and 5-10)
           metal_N=600.0, metal_mu=0.2)                           # the sleeve lies against the bore: its weight, and the pull of a rotor a little off centre (vibration.py's job); assumed friction


def rubbing():
    """Torque with which the two o-rings and the sleeve lying in the bore hold back the stator, N mm."""
    r = 237.5 / 2
    ring = RUB["load_N_mm"] * 2 * pi * r + RUB["wet_N_mm2"] * 2 * pi * r * (R_BORE - 117.55)
    return (2 * ring + RUB["metal_mu"] * RUB["metal_N"]) * R_BORE, ring


def _integrate():
    import numba as nb

    @nb.njit
    def run(T, dt, J, arm, play, xw, xF, k_o, T_o, loss, every, dogs):
        """One mass between two flanks, `play` apart. T: torque on the stator at every step. xw, xF: how far a dog is pushed past its first touch and the
        force of that; dogs: how many share it. Rubber and rubbing: a spring that slips at T_o. Way of the dog's flank (mm), speed, force on one dog, torque,
        rubbing force; energies."""
        n = len(T)
        out = np.zeros((n // every + 1, 5))
        flank = lambda x: np.interp(x, xw, xF) if x > 0 else 0.0
        lo, hi = 0.0, xw[-1]
        for _ in range(80):
            m = (lo + hi) / 2
            if dogs * flank(m) * arm < abs(T[0]):
                lo = m
            else:
                hi = m
        s, v = np.sign(T[0]) * (play / 2 + lo), 0.0
        so, j = s, 0
        m_ = J / arm ** 2
        work = lost = 0.0
        for i in range(n):
            x, g = abs(s) - play / 2, np.sign(s)
            F = flank(x)
            C = 0.0
            if x > 0:
                k = dogs * (flank(x + 2e-5) - F) / 2e-5
                C = loss * np.sqrt(k * m_) * v / dogs
                if g * C < -F:
                    C = -g * F
            fo = k_o * (s - so)
            if abs(fo) > T_o / arm:
                fo = np.sign(fo) * T_o / arm
                lost += abs(fo) * abs(s - fo / k_o - so)
                so = s - fo / k_o
            if i % every == 0:
                out[j] = s, v, g * F + C, T[i], fo
                j += 1
            v += (T[i] / arm - dogs * (g * F + C) - fo) / m_ * dt
            work += T[i] / arm * v * dt
            lost += dogs * C * v * dt
            s += v * dt
        return out[:j], work, lost, 0.5 * m_ * v * v
    return run


_run = None


class Strike:
    """The stator thrown from one flank of its two holes to the other."""

    def __init__(self, dog, inertia_, beyond, loss=0.07):
        self.dog, self.J, self.loss = dog, inertia_, loss
        self.give = 2 * DOG["arm"] ** 2 / beyond                  # mm at the dog for a N on each: all that gives beyond the dogs themselves
        self.curves = {}

    def curve(self, play):
        """How far a dog goes past its first touch, and its force: the hole, the screw, and what lies behind them."""
        if play not in self.curves:
            w = np.r_[0, np.geomspace(1e-4, 0.6, 60)]
            F_ = np.array([0.0] + [self.dog.press(x, play)[0] for x in w[1:]])
            self.curves[play] = (w - F_ * self.dog.round + F_ * self.give, F_)
        return self.curves[play]

    def under(self, T, dt, play, rub=1.0, every=10, dogs=2):
        """T: Nm at every step; dogs: 2 when both holes lie so well that the dogs share, 1 when one dog bears first and the sleeve leans on the bore. Returns t, way (mm at the dogs), speed (mm/s), force on one dog (N), torque (Nm), and the balance of energy."""
        global _run
        _run = _run or _integrate()
        xw, xF = self.curve(play)
        o, work, lost, kin = _run(np.asarray(T, float) * 1e3, dt, self.J, DOG["arm"], play, xw, xF, 2 * K_ORING * 2 * pi * R_BORE, max(rubbing()[0] * rub, 1.0), self.loss, every, dogs)
        s0, s1 = o[0, 0], o[-1, 0]
        E = lambda s: dogs * np.trapezoid(np.interp(np.linspace(0, max(abs(s) - play / 2, 0), 400), xw, xF), np.linspace(0, max(abs(s) - play / 2, 0), 400))
        return dict(t=np.arange(len(o)) * every * dt, way=o[:, 0], speed=o[:, 1], force=o[:, 2], torque=o[:, 3] * 1e-3, energy=dict(work=work, lost=lost, moving=kin, stored=E(s1) - E(s0) + o[-1, 4] ** 2 / (4 * K_ORING * 2 * pi * R_BORE)))

    def reversal(self, play, ramp, T0=350.0, T1=-350.0, rub=1.0, dt=2e-6, after=0.012, every=10, dogs=2):
        """The torque goes from T0 to T1 in `ramp` seconds; the first strike's speed and the greatest force on a dog before the ramp's own load takes over."""
        n = int((0.002 + ramp + after) / dt)
        t = np.arange(n) * dt
        r = self.under(T0 + (T1 - T0) * np.clip((t - 0.002) / ramp, 0, 1), dt, play, rub, every, dogs)
        g = np.sign(T1 - T0)
        hit = np.nonzero(g * r["way"] > play / 2)[0]
        if len(hit):
            i = hit[0]
            m = np.nonzero((r["t"] > r["t"][i]) & (g * r["way"] < play / 2 - 0.0005))[0]       # it springs off again
            e = m[0] if len(m) else min(i + int(3e-3 / dt / every), len(r["t"]) - 1)
            q = i + int(np.argmax(np.abs(r["force"][i:e + 1])))
            r.update(hit_s=float(r["t"][i]), hit_mm_s=float(abs(r["speed"][i])), hit_N=float(abs(r["force"][q])), hit_peak_s=float(r["t"][q]), hit_torque_Nm=float(r["torque"][q]))
        r["rest_N"] = abs(T1) * 1e3 / dogs / DOG["arm"]
        return r


# ================================================================================================ a short circuit
class Short:
    """Our motor's phases shorted at speed, all three or two of them, from its own flux linkages: solved for this up to 2,300 A, since a short drives the
    current past the drive's 707 A (peak). Rotor speed held; magnets that are weakened for good are not in it."""
    ID = np.array([-2300, -1800, -1400, -1050, -707, -450, -200, 0, 250, 600, 1100, 1800.0])
    IQ = np.array([0.0, 150, 350, 600, 900, 1300, 1800])
    R = 0.0154585                                                 # ohm a phase at 120 C (field_tables.json)

    def __init__(self):
        from scipy.interpolate import RectBivariateSpline as Spline
        p = F.WORK.parent / "hold_flux.npz"
        if not p.exists():                                        # about four minutes
            m = F.Motor(1.6)
            O = np.zeros((len(self.ID), len(self.IQ), 2))
            for a, d in enumerate(self.ID):
                for b, q in enumerate(self.IQ):
                    r = [m.solve(x, hypot(d, q) / sqrt(2), degrees(atan2(-d, q)))[1] for x in (0.7, 5.7, 10.7)]       # three places of the 15 degrees that repeat
                    O[a, b] = np.mean([(x["ld"], x["lq"]) for x in r], 0)
            np.savez(p, O=O, geometry=F.geometry_key())
        z = np.load(p)
        assert str(z["geometry"]) == F.geometry_key(), "hold_flux.npz is of another motor: delete it"
        O = z["O"]
        Q = np.r_[-self.IQ[1:][::-1], self.IQ]
        whole = lambda a, s: np.concatenate([s * a[:, 1:][:, ::-1], a], 1)
        fd, fq = Spline(self.ID, Q, whole(O[..., 0], 1)), Spline(self.ID, Q, whole(O[..., 1], -1))
        gd, gq = np.linspace(-2300, 1800, 83), np.linspace(-1800, 1800, 73)
        X, Y = np.meshgrid(gd, gq, indexing="ij")
        A, B = 0.0, 0.0
        for s in D.SKEW:                                          # the four packs together
            a = radians(F.P2 * s)
            x, y = np.clip(X * cos(a) + Y * sin(a), -2300, 1800), np.clip(-X * sin(a) + Y * cos(a), -1800, 1800)
            u, v = fd(x, y, grid=False), fq(x, y, grid=False)
            A, B = A + (u * cos(a) - v * sin(a)) / 4, B + (u * sin(a) + v * cos(a)) / 4
        self.d, self.q = Spline(gd, gq, A), Spline(gd, gq, B)

    def torque(self, i, j):
        return 1.5 * F.P2 * (self.d(i, j, grid=False) * j - self.q(i, j, grid=False) * i)

    def _currents(self, a, b, i, j):
        for _ in range(40):
            r = self.d(i, j, grid=False) - a, self.q(i, j, grid=False) - b
            if max(np.abs(r[0]).max(), np.abs(r[1]).max()) < 1e-7:
                break
            A, B, C, E = (f(i, j, x, 1 - x, grid=False) for f in (self.d, self.q) for x in (1, 0))
            det = A * E - B * C
            u, v = (E * r[0] - B * r[1]) / det, (A * r[1] - C * r[0]) / det
            m = np.maximum(1.0, np.maximum(np.abs(u), np.abs(v)) / 300)
            i, j = i - u / m, j - v / m
        return i, j

    def three(self, I, g, rpm, ms=30.0, dt=2e-5):
        """t (s) and torque (Nm) [case][step] after all three phases are shorted while the motor runs at `rpm` with I (A rms) at the angle g."""
        I, g, rpm = (np.atleast_1d(np.asarray(x, float)) for x in (I, g, rpm))
        i, j, w = -I * sqrt(2) * np.sin(np.radians(g)), I * sqrt(2) * np.cos(np.radians(g)), rpm * 2 * pi / 60 * F.P2
        a, b = self.d(i, j, grid=False), self.q(i, j, grid=False)
        T = np.zeros((len(I), int(ms * 1e-3 / dt)))
        for k in range(T.shape[1]):
            T[:, k] = self.torque(i, j)
            am, bm = a + dt / 2 * (-self.R * i + w * b), b + dt / 2 * (-self.R * j - w * a)
            i2, j2 = self._currents(am, bm, i, j)
            a, b = a + dt * (-self.R * i2 + w * bm), b + dt * (-self.R * j2 - w * am)
            i, j = self._currents(a, b, i2, j2)
        return np.arange(T.shape[1]) * dt, T

    def two(self, I, g, rpm, at, ms=30.0, dt=2e-5):
        """The same when two phases are shorted with each other at the electrical angle `at`, and the third carries nothing from then on."""
        I, g, rpm, at = np.broadcast_arrays(*(np.atleast_1d(np.asarray(x, float)) for x in (I, g, rpm, at)))
        i, j, w = -I * sqrt(2) * np.sin(np.radians(g)), I * sqrt(2) * np.cos(np.radians(g)), rpm * 2 * pi / 60 * F.P2
        L = sqrt(3) * (self.d(i, j, grid=False) * np.sin(at) + self.q(i, j, grid=False) * np.cos(at))
        c, x, T = 2 / sqrt(3), np.zeros(len(I)), np.zeros((len(I), int(ms * 1e-3 / dt)))
        for k in range(T.shape[1]):
            s, q = np.sin(at + w * k * dt), np.cos(at + w * k * dt)
            lo, hi = np.full(len(I), -1550.0), np.full(len(I), 1550.0)
            for _ in range(60):                                   # Newton, kept between two bounds: the linkage grows with the current
                u, v = c * x * s, c * x * q
                f = sqrt(3) * (self.d(u, v, grid=False) * s + self.q(u, v, grid=False) * q) - L
                if np.abs(f).max() < 1e-7:
                    break
                lo, hi = np.where(f < 0, x, lo), np.where(f > 0, x, hi)
                df = sqrt(3) * c * (self.d(u, v, 1, 0, grid=False) * s * s + (self.d(u, v, 0, 1, grid=False) + self.q(u, v, 1, 0, grid=False)) * s * q + self.q(u, v, 0, 1, grid=False) * q * q)
                y = x - f / np.maximum(df, 1e-6)
                x = np.where((y > lo) & (y < hi), y, (lo + hi) / 2)
            T[:, k] = self.torque(c * x * s, c * x * q)
            L = L - 2 * self.R * x * dt
        return np.arange(T.shape[1]) * dt, T


def shake(answer, t, T, dt=5e-6, row=-1):
    """Torques T [case][step at t], Nm, spread evenly over the stack, on a hold without play that was at rest under the first of them. Row -1: the torque through the
    hold (N mm); another row of `answer`: the angle there. [case][step]; each mode for itself, exact for a torque that runs straight from step to step."""
    s = np.arange(int(t[-1] / dt)) * dt
    y = np.stack([np.interp(s, t, x) for x in np.atleast_2d(T)])
    f, w, l = answer.f.mean(1), 2 * pi * answer.hz, answer.loss
    out = answer.rest[row].mean() * y
    for m in range(14):
        z = l[m] / 2
        wd = w[m] * sqrt(1 - z * z)
        A = np.array([[0, 1], [-w[m] ** 2, -2 * z * w[m]]])
        e, c, d = exp(-z * w[m] * dt), cos(wd * dt), sin(wd * dt)
        P = e * np.array([[c + z * w[m] / wd * d, d / wd], [-w[m] ** 2 / wd * d, c - z * w[m] / wd * d]])
        Ai, one, B = np.linalg.inv(A), np.eye(2), np.array([0.0, f[m]])
        g0, g1 = Ai @ (P - one) @ B, Ai @ (Ai @ (P - one) - one * dt) @ B / dt
        q = np.stack([f[m] * y[:, 0] / w[m] ** 2, 0 * y[:, 0]])
        for k in range(len(s)):
            out[:, k] += answer.out[row, m] * q[0]
            if k + 1 < len(s):
                q = P @ q + g0[:, None] * y[:, k] + g1[:, None] * (y[:, k + 1] - y[:, k])
    return s, out


def creep(answer, t, T, slips, dt=5e-6):
    """The same torque on one mass (the hold's first mode) whose clamped faces give way at `slips` Nm: how far they slide at most, um at the bolts."""
    y = np.interp(np.arange(int(t[-1] / dt)) * dt, t, T) * 1e3
    w = 2 * pi * answer.hz[0]
    k = (w / (answer.f.mean(1)[0] * 1e-3)) ** 2                   # N mm/rad of the first mode as the stack feels it
    J, c, lim = k / w ** 2, answer.loss[0] * k / w, slips * 1e3
    x, v, base, far = y[0] / k, 0.0, 0.0, 0.0
    for a in y:
        T_ = k * (x - base)
        if abs(T_) > lim:
            T_ = lim if T_ > 0 else -lim
            base = x - T_ / k
            far = max(far, abs(base))
        v += (a - T_ - c * v) / J * dt
        x += v * dt
    return far * JOINT["arm"] * 1e3


# ================================================================================================ what the motor stands on
def stand(h=4.0, log=print):
    """The cast housing with both shields and the stator's flange between, as the castings' shape functions draw them, in cubes of h mm (each as stiff as its share of metal): how far its drive end
    turns under a torque on that end, on its four feet alone and bolted to a gearbox by the shield's land alone. N mm/rad."""
    import numba as nb
    import castings as C
    x, y, z = np.arange(-143, 143 + h, h), np.arange(-150, 176, h), np.arange(-126, 126 + h / 2, h)

    @nb.njit(parallel=True)
    def fill(fh, fs, fl, z_h, x, y, z, h, n):
        o = np.zeros((len(x) - 1, len(y) - 1, len(z) - 1))
        for i in nb.prange(o.shape[0]):
            for j in range(o.shape[1]):
                for k in range(o.shape[2]):
                    if np.hypot(x[i] + h / 2, y[j] + h / 2) < 95 and abs(z[k] + h / 2) < 112:
                        continue
                    c = 0
                    for a in range(n ** 3):
                        X, Y, Z = x[i] + (a % n + 0.5) * h / n, y[j] + (a // n % n + 0.5) * h / n, z[k] + (a // n ** 2 + 0.5) * h / n
                        R, s = np.hypot(X, Y), abs(Z)
                        if s < 114:
                            c += (R >= 120 and (fl(X, Y) if Z > z_h else fh(X, Y, Z)) < 0) or (R < 120 and s > 108 and fs(X, Y, s) < 0)
                        elif s < 126:
                            c += fs(X, Y, s) < 0
                    o[i, j, k] = c / n ** 3
        return o

    @nb.njit(parallel=True, fastmath=True)
    def times(I, no, W, k0, c, v, o):
        for n in nb.prange(len(I)):
            i, j, k = I[n]
            s = np.zeros(3)
            for e in range(8):
                a, b, d = i - c[e, 0], j - c[e, 1], k - c[e, 2]
                w = W[a + 1, b + 1, d + 1]
                if w == 0:
                    continue
                for q in range(8):
                    m = no[a + c[q, 0], b + c[q, 1], d + c[q, 2]]
                    for g in range(3):
                        u = w * v[3 * m + g]
                        for f in range(3):
                            s[f] += k0[3 * e + f, 3 * q + g] * u
            o[3 * n:3 * n + 3] = s
    V = fill(C.f_housing, C.f_shield_de, C.outline_housing, D.HOUSING_Z[1], x, y, z, h, 3)
    V[V < 0.05] = 0
    c = np.array([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)])
    k0 = Solid.cart(c[None] * h, stuff(72e3, 0.33)[None])[0]
    n = np.array(V.shape)
    W = np.zeros(n + 2)
    W[1:-1, 1:-1, 1:-1] = V
    used = np.zeros(n + 1, bool)
    for a, b, d in c:
        used |= W[1 - a:n[0] + 2 - a, 1 - b:n[1] + 2 - b, 1 - d:n[2] + 2 - d] > 0
    no = -np.ones(used.shape, np.int64)
    no[used] = np.arange(used.sum())
    I = np.argwhere(used)
    P = np.c_[x[I[:, 0]], y[I[:, 1]], z[I[:, 2]]]
    N, r, ph = len(I), np.hypot(P[:, 0], P[:, 1]), np.arctan2(P[:, 1], P[:, 0])
    B = np.zeros((N, 3, 3))
    for e in range(8):
        a = I - c[e]
        B += W[a[:, 0] + 1, a[:, 1] + 1, a[:, 2] + 1][:, None, None] * k0[3 * e:3 * e + 3, 3 * e:3 * e + 3]
    B = np.linalg.inv(B)
    way = np.stack([-np.sin(ph), np.cos(ph), 0 * ph], 1)
    ring = np.nonzero((np.abs(P[:, 2] - 105) < 0.6 * h) & (r > 119.9) & (r < 126))[0]
    holds = dict(feet=np.nonzero((P[:, 1] < -149.9) & (np.hypot(np.abs(P[:, 0]) - 75, np.abs(P[:, 2]) - 62) < 14.5))[0], land=np.nonzero((P[:, 2] > 125.9) & (r > 98) & (r < 120))[0])
    out = {}
    for name, q in holds.items():
        free = np.ones((N, 3))
        free[q] = 0
        f = np.zeros((N, 3))
        f[ring] = way[ring] / r[ring].sum()
        u, g = np.zeros(3 * N), (free * f).ravel()
        pre = lambda v: (free * np.einsum("nab,nb->na", B, free * v.reshape(N, 3))).ravel()
        s = pre(g)
        p, rz, g0, o = s.copy(), g @ s, sqrt(g @ g), np.zeros(3 * N)
        for it in range(20000):
            times(I, no, W, k0, c, p, o)
            o *= free.ravel()
            a = rz / (p @ o)
            u += a * p
            g -= a * o
            if sqrt(g @ g) < 1e-5 * g0:
                break
            s = pre(g)
            rn = g @ s
            p, rz = s + rn / rz * p, rn
        turn = (way[ring] * u.reshape(N, 3)[ring]).sum() / r[ring].sum()
        out[name] = 1 / turn
        log(f"the housing held by its {name}: {1e-3 / turn:.3g} Nm/rad (cubes of {h} mm, {3 * N} freedoms, {it} rounds)")
    return out


# ================================================================================================ does the flange fit?
def fit():
    """The new parts' measures against what stands there: the winding, the leads, the shield's inner side, as their meshes are."""
    import pmesh as P

    def points(name):
        d = P.load(name)
        V = np.asarray(d["V"], float)
        j = json.loads((P.GEN / f"{name}.json").read_text(encoding="utf-8"))
        out = []
        for m in j.get("instances") or [np.eye(4)[:3].reshape(-1)]:
            M = np.array(m, float).reshape(3, 4)
            out.append(V @ M[:, :3].T + M[:, 3])
        return np.concatenate(out)
    rz = lambda v: (np.hypot(v[:, 0], v[:, 1]), v[:, 2])
    wire = np.concatenate([points(p.stem) for p in P.GEN.glob("pin_*.pmsh")])
    r, z = rz(wire)
    head = r[z > 71].max(), z.max()
    lead = max(rz(points(n))[0].max() for n in ("lead_u", "lead_v", "lead_w", "sensor_ntc", "star_bar", "jumper_5", "jumper_7"))
    sh = points("shield_de")
    rs, zs = rz(sh)
    low = zs[(rs > 100) & (rs < R_BORE)].min()
    from scipy.spatial import cKDTree
    crown = wire[z > 71][::3]
    to_shield = cKDTree(sh).query(crown)[0].min()
    z_h = 114 - FLANGE["t"]
    air = FLANGE["r_in"] - head[0]
    need = dict(basic_mm=5.5, at_5000_m_mm=5.5 * 1.48)
    area = lambda a, b: pi * (b * b - a * a)
    s = share()
    lobes = sum(2 * pi * q * s["H"][i, -2] for i, q in enumerate(s["r"]) if q > 127.8)
    longer = area(R_CORE, R_SLEEVE) * (z_h + FLANGE["root"] - 84) * ALU["rho"] * 1e3
    ring = (area(R_BORE, 127.8) + lobes) * FLANGE["t"]
    return dict(fits=bool(air > need["at_5000_m_mm"] and low - (z_h + FLANGE["root"]) > 0.5 and R_BORE - lead > 1.0),
                winding=dict(head_r_mm=head[0], head_z_mm=head[1], leads_r_mm=lead), air_to_sleeve_mm=air, air_to_shield_mm=to_shield, air_needed=need,
                shield_inside_starts_at_z_mm=low, gap_flange_to_spigot_mm=low - (z_h + FLANGE["root"]), leads_to_bore_mm=R_BORE - lead,
                measures=dict(housing_face_z_mm=z_h, flange_z_mm=[z_h, 114.0], flange_root_mm=FLANGE["root"], recess_for_the_spigot=dict(d_mm=240.0, deep_mm=FLANGE["t"] - FLANGE["root"], fit="H8"),
                              sleeve_goes_on=dict(from_z_mm=84.0, to_z_mm=z_h + FLANGE["root"], r_in_mm=R_CORE, r_out_mm=R_SLEEVE), flange_r_mm=[127.8, 139.0], bolts=f"10 x M8x{FLANGE['bolt_l']:.0f}, holes 9 mm on 260 mm",
                              thread_in_housing_mm=FLANGE["bolt_l"] - D.SHIELD_T - FLANGE["t"]),
                added_kg=longer + ring * (ALU["rho"] - CAST["rho"]) * 1e3 - 0.045, sleeve_with_flange_kg=2.2421 + longer + ring * ALU["rho"] * 1e3)


# ================================================================================================ everything together
PLAY = 2 * (DOG["hole"] - DOG["r"])                               # 0.19 mm: the hole 7.05, the dog 6.86
PLAYS = (0.05, 0.1, PLAY, 0.41)                                   # 0.41: the smallest dog ISO 4028 allows (7 h14: 6.64) in the same hole
RAMPS = (0.003, 0.010, 0.020, 0.050, 0.200)                       # s for the whole way from full driving to full braking torque
RAMP = 0.020
BEARS = 260.0 * 386.0 / 276.0                                     # MPa on the hole's face (force over 6.86 x 4.08 mm): a hole's own yield limit, from 6061-T6 put to 6082-T6's 260
SOURCES = dict(
    i3="Oak Ridge National Laboratory in: U.S. Department of Energy, Electric Drive Technologies, FY2016 Annual Progress Report, 2017, p. 200, fig. 4-8 (2016 BMW i3 taken apart), "
       "https://www.energy.gov/sites/prod/files/2017/08/f36/FY16%20EDT%20Annual%20Report_FINAL.pdf",
    huang="C. Huang et al., Tangential Electromagnetic Force Array on the Vibration and Noise of Electric Axle, IEEE Access 11, 2023, 100001-100009, https://doi.org/10.1109/ACCESS.2023.3314758: the stack's stiffness p. 100003, "
          "the spike at 2,000 rpm (order 48, 1,600 Hz) and the twisting mode behind it",
    bristol="A. Al Haddabi, S. Hoole, J. Booker, Towards Multi-physics Optimisation of Electrical Machine Housings, 2026, p. 13, fig. 11, https://doi.org/10.1007/978-981-95-6445-3_9: electrical steel on 6082-T6, 0.200 at 1 MPa, 0.046 at 5 MPa",
    vdi="VDI 2230 Part 1 (2015); friction between aluminium faces 0.19 to 0.41 dry, 0.07 to 0.12 oiled, as Bossard's sheet F.045 quotes it (read through a search engine on 22 Dec 2026, the sheet itself was off line)",
    wuerth="Wuerth Industrie Service, DINO, technical part, chapter 6, table of tightening factors after VDI 2230: torque wrench 1.6 to 2.0, "
           "https://prueflabor.wuerth-industrie.com/web/media/de/pictures/wuerthindustrie/technikportal/dinokapitel/Kapitel_06_DINO_techn_Teil.pdf",
    parker="Parker Hannifin, O-Ring Handbook ORD 5700, p. 5-8, figures 5-9 and 5-10, https://mfc.arizona.edu/sites/default/files/2022-02/parker_o-ring_handbook.pdf",
    iec="IEC 60664-1:2002 (as IS 15382 Part 1:2003), tables 1, 2 and A.2, https://law.resource.org/pub/in/bis/S05/is.15382.1.2003.pdf",
    asm="ASM data sheet 6061-T6: bearing yield 386 MPa, tensile yield 276 MPa, https://www.aerospacemetals.com/wp-content/uploads/2023/06/Aluminum-6061-T6-6061-T651.pdf",
    chalmers="M. Alatalo, T. Thiringer, Study of a permanent magnet motor for an electric car during three phase short circuit, Chalmers 2016:1, section 10, figures 16 and 17, "
             "https://publications.lib.chalmers.se/records/fulltext/248962/local_248962.pdf: at speed the torque swings as far as the torque before",
    delay="O. Klang, F. Lier, Electric Propulsion Active Drivetrain Oscillation Damper, Chalmers (with Volvo Cars), 2021, p. 5: takes 3 ms from the wanted torque to the motor's",
    ford="Ford Global Technologies, Vehicle torque shaping, US 11,220,177 B2, https://patents.google.com/patent/US11220177B2/en: a torque that turns round fast makes the gears knock, so the car shapes it",
    drexler="D. Drexler et al., Energies 19 (21), 5324, 2026, p. 27, https://doi.org/10.3390/en19215324: of 115 traction motors 84 % press the stator in, 16 % bolt it",
    iso4028="ISO 4028, M10: dog 7 mm, h14 (ISO 286-2: -0.36)", en755="EN 755-2, EN AW-6082 T6: Rp0.2 260, Rm 310 MPa", en1706="EN 1706, EN AC-AlSi10Mg(Fe) DF: Rm 240 MPa", iso898="ISO 898-1: 10.9 yields at 940, breaks at 1,040 MPa")


class Hold:
    """All of it, each step once."""

    def __init__(self, log=print):
        import vibration as V
        self.log = log
        self.dog = Dog(log=log)
        self.pulls = P = Pulls()
        self.rpm, self.torque, self.duty = P.rpm, P.torque, V.Duty()
        self.limit = self.duty.limit(P.rpm)
        T, self.mean = P.at(P.rpm, P.torque)
        self.T = T
        log("exciting torque ready")
        # after
        self.b_after = motor("after")
        self.k_after = stiffness(self.b_after)[0]
        self.after = Answer(self.b_after, True)
        self.s_after = swing(self.after, T, P.rpm)[0]
        # before: the dogs are stiffer the harder they are pressed, so each torque has its own
        self.s_before, self.k_before, self.before = np.zeros_like(self.s_after), [], []
        done = {}
        for j, x in enumerate(P.torque):
            a = abs(float(x))
            if a not in done:
                b = motor("before", k_dog=self.dog.stiff(a * 1e3, PLAY) if a else None)
                done[a] = stiffness(b)[0], Answer(b, False)
            self.k_before.append(done[a][0]), self.before.append(done[a][1])
            self.s_before[:, j:j + 1] = swing(done[a][1], T[:, j:j + 1], P.rpm)[0]
        self.full = int(np.argmin(np.abs(P.torque - 350)))
        self.J = inertia(motor("before", k_dog=1e9))
        self.beyond = stiffness(motor("before", k_dog=1e15))[0]
        self.strikes = Strike(self.dog, self.J, self.beyond, self.before[self.full].loss[0])
        log("swings ready")
        self.joint = joint()

    def hill(self, table, i=0):
        """A table's column at the hill's torque."""
        return np.array([np.interp(HILL, self.torque, row) for row in table[:, :, i]])

    def words(self, table, i=0):
        n, j = self.rpm, self.full
        at = lambda x, y: float(np.interp(x, n, y))
        out = {}
        for name, y in (("full_torque", table[:, j, i]), ("hill_153_Nm", self.hill(table, i))):
            w = int(y.argmax())
            out[name] = dict(worst_um=float(y[w]), worst_rpm=float(n[w]), at_1530_rpm_um=at(1530, y))
        return out

    def strike_cases(self):
        """Every play with every ramp; and how far the hole is open after such a blow."""
        rows = []
        for play in PLAYS:
            hits = [self.strikes.reversal(play, r) for r in RAMPS]
            top = max(h.get("hit_N", 0) for h in hits)
            ways = np.linspace(0.02, 1.25 * float(np.interp(top, *self.strikes.curve(play)[::-1])) + 0.01, 9)
            c = self.dog.crush(ways, play)
            for r, h in zip(RAMPS, hits):
                f = h.get("hit_N", 0.0)
                rows.append(dict(play_mm=play, ramp_ms=1e3 * r, speed_mm_s=h.get("hit_mm_s", 0.0), force_N=f, hole_MPa=f / (2 * DOG["r"] * (DOG["touch"][1] - DOG["touch"][0])),
                                 opens_um=max(0.0, 1e3 * float(np.interp(f, np.r_[0, c[:, 1]], np.r_[0, c[:, 2]]))), plastic_strain=float(np.interp(f, np.r_[0, c[:, 1]], np.r_[0, c[:, 3]]))))
        return rows

    def grows(self, play, ramp, blows=12):
        """The play after blow upon blow, each flank in turn: the hole gives until it bears the blow without giving more."""
        c = self.dog.crush(np.linspace(0.02, 0.2, 13), play)
        p, dent, out = play, 0.0, [play]
        for _ in range(blows):
            f = self.strikes.reversal(round(p, 4), ramp).get("hit_N", 0.0)
            dent = max(dent, float(np.interp(f, c[:, 1], c[:, 2])))
            p = play + 2 * max(dent, 0.0)
            out.append(p)
        return out

    def shorts(self):
        """All three phases, or two of them, shorted at every speed while the motor brakes with all it has (the worst start): largest torque, what the hold sees."""
        S = Short()
        n = np.r_[250, 500, 750, 1000, np.arange(1500, D.MAX_RPM + 1, 500)].astype(float)
        top = self.duty.limit(n) - 0.5
        at = [self.duty.at(x, -y) for x, y in zip(n, top)]
        I, g = np.array([a[0, 0] for a, _ in at]), np.array([b[0, 0] for _, b in at])
        t, T3 = S.three(I, g, n)
        turns = np.arange(0, 2 * pi, pi / 6)
        m = len(turns)
        _, T2 = S.two(np.repeat(I, m), np.repeat(g, m), np.repeat(n, m), np.tile(turns, len(n)))
        T2 = T2.reshape(len(n), m, -1)
        j3 = 1e-3 * np.abs(shake(self.after, t, T3, 1e-5)[1]).max(1)
        j2 = 1e-3 * np.abs(shake(self.after, t, T2.reshape(-1, T2.shape[-1]), 1e-5)[1]).max(1).reshape(len(n), m)
        s = np.arange(int(t[-1] / 2e-6)) * 2e-6
        hit = lambda T: float(np.abs(self.strikes.under(np.interp(s - 0.001, t, T, left=T[0]), 2e-6, PLAY)["force"]).max())
        slips = self.joint["slip_Nm"]
        slide = {k: max(max(creep(self.after, t, T3[i], v), creep(self.after, t, T2[i, int(j2[i].argmax())], v)) for i in range(len(n)) if max(j3[i], j2[i].max()) > v) if max(j3.max(), j2.max()) > v else 0.0
                 for k, v in slips.items()}
        return dict(rpm=n, before_the_short_Nm=-top, three_phases_Nm=np.abs(T3).max(1), two_phases_Nm=np.abs(T2).max((1, 2)), joint_three_Nm=j3, joint_two_Nm=j2.max(1),
                    screw_three_N=[hit(x) for x in T3], screw_two_N=[max(hit(x) for x in y[::2]) for y in T2], faces_slide_um=slide)


# ================================================================================================ held against what is known
def checks(h, log=print):
    """The rows of docs/motor/dogrulama_tutus.json."""
    from verify import entry
    out = []
    one = lambda a, b: 100 * (a / b - 1)
    exact, other = "exact solution", "computed another way"
    # 1. a tube, a disc, a tube's own note
    r0, r1, L, G, rho = 100.0, 110.0, 150.0, 26.3e3, 2.7e-9
    b = Torsion(lines([r0, r1], 2.0), lines([0, L], 5.0))
    b.fill(b.box(0, 999, -1, 999), G, rho=rho).build().hold((r0, r1, 0, 0))
    q = b.at(r0, r1, L, L)
    q = q[np.argsort(b.nr[q])]
    f, (x, w) = np.zeros(b.n), np.polynomial.legendre.leggauss(4)
    for i in range(len(q) - 1):
        for s, v in zip((x + 1) / 2, w / 2):
            a, c = b.nr[q[i]], b.nr[q[i + 1]]
            g = (a + s * (c - a)) ** 3 * v * (c - a)
            f[q[i]] += g * (1 - s)
            f[q[i + 1]] += g * s
    J = pi / 2 * (r1 ** 4 - r0 ** 4)
    v, ex = 1e6 * b.still(f * 1e6 / f.sum())[q].mean(), 1e12 * L / G / J
    out.append(entry("tube_twist", "Burulan boru", "A tube twisted", v, ex, "µrad", one(v, ex), exact, "Coulomb, Saint-Venant: T L / (G J)", "Bir ucu tutulan borunun 1.000 Nm altında dönme açısı; kesin çözümü vardır",
                     "The angle a tube held at one end turns under 1,000 Nm; its exact answer is known"))
    v, ex = b.modes(3)[0][0], sqrt(G / rho) / 4 / L
    out.append(entry("tube_note", "Borunun burulma titreşimi", "The tube's own twisting note", v, ex, "Hz", one(v, ex), exact, "c / 4 L", "Aynı borunun kendi başına burulup titrediği en alçak frekans", "The lowest frequency at which the same tube twists by itself"))
    b = Torsion(lines([50, 130], 1.0), lines([0, 5], 2.5))
    b.fill(b.box(0, 999, -1, 999), G).build().hold((130, 130, 0, 5))
    v, ex = 1e6 * b.still(b.pull(50, 0, 5, 1e6))[b.at(50, 50, 0, 5)].mean(), 1e12 / (4 * pi * G * 5) * (1 / 50 ** 2 - 1 / 130 ** 2)
    out.append(entry("disc_twist", "Kendi düzleminde burulan disk", "A disc twisted in its plane", v, ex, "µrad", one(v, ex), exact, "T / (4 pi G t) (1/r1² - 1/r2²)", "Flanş gibi, içinden döndürülüp dışından tutulan bir disk", "Turned at the inside and held at the rim, like the flange"))
    # 2. the bricks: a thin strip bent
    n = [2, 3, 13]
    g = [np.linspace(a, c, k) for (a, c), k in zip(((1e5, 1e5 + 2), (0, 5e-5), (0, 60)), n)]
    c8 = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
    corner = lambda a: np.stack([a[i:n[0] - 1 + i, j:n[1] - 1 + j, k:n[2] - 1 + k].ravel() for i, j, k in c8], 1)
    S = Solid(np.stack([corner(a) for a in np.meshgrid(*g, indexing="ij")], -1), corner(np.arange(int(np.prod(n))).reshape(n)), np.zeros(24, int), [stuff(205e3, 0.0)])
    S.fix(S.near(z=0))
    q, f = S.near(z=60), np.zeros(3 * S.n)
    f[3 * q] = 10 / len(q)
    v, ex = S.solve(f)[3 * q].mean(), 10 * 60 ** 3 / 3 / 205e3 / (5 * 8 / 12) + 10 * 60 / (5 / 6 * 10 * 205e3 / 2)
    out.append(entry("strip_bent", "Eğilen ince şerit", "A thin strip bent", v, ex, "mm", one(v, ex), exact, "Euler, Timoshenko", "Üç boyutlu hesap, kalınlığında tek tuğla olan bir şeridi doğru eğmeli: ince cidarlar buna dayanır",
                     "The three-dimensional solver must bend a strip with a single brick through its thickness rightly: the thin walls rest on that"))
    # 3. one mass thrown across a gap against a spring
    global _run
    _run = _run or _integrate()
    K, p, m, F0 = 8.0e4, 0.2, 7.5e-3, 1500.0                      # N/mm a dog, mm, t, N
    T = np.full(int(8e-3 / 5e-7), -2 * F0)
    T[0] = 1e-6
    o = _run(T, 5e-7, 2 * m, 1.0, p, np.array([0.0, 1.0]), np.array([0.0, K]), 1.0, 1e-9, 0.0, 1, 2)[0]
    v, ex = float(-o[:, 2].min()), K * (F0 + sqrt(F0 * F0 + 2 * K * F0 * p)) / K
    out.append(entry("thrown_mass", "Boşluğu geçip yaya çarpan kütle", "A mass thrown across a gap against a spring", v, ex, "N", one(v, ex), exact, dict(tr="enerji: k x²/2 = F (boşluk + x)", en="energy: k x²/2 = F (gap + x)"),
                     "Sabit kuvvetle 0,2 mm boşluğu geçip yaya çarpan kütlenin en büyük kuvveti; çarpma hesabının zaman adımlarını sınar", "The greatest force of a mass pushed evenly over a gap of 0.2 mm into a spring; tests the strike's steps in time"))
    # 4. energy in the strike itself
    r = h.strikes.reversal(PLAY, RAMP)
    e = r["energy"]
    a, c = e["work"], e["lost"] + e["moving"] + e["stored"]
    out.append(entry("strike_energy", "Çarpmada enerji hesabı", "The strike's energy", 1e-3 * c, 1e-3 * a, "J", one(c, a), other, dict(tr="torkun işi", en="work of the torque"), "Torkun yaptığı iş; sönene, esnemede kalana ve harekete dönüşene eşit olmalı",
                     "The torque's work must equal what is rubbed away, stored in the springs and still moving"))
    # 5. meshes
    rows = [dict(cell_mm=s, k_Nm_per_rad=1e-3 * stiffness(b := motor("after", h=s))[0], hz=float(b.modes(2)[0][0])) for s in (2.0, 1.0, 0.5)]
    out.append(entry("mesh_twist", "Ağ sıklığı: burulma", "Mesh: the twist", rows[1]["k_Nm_per_rad"], rows[2]["k_Nm_per_rad"], "Nm/rad", one(rows[1]["k_Nm_per_rad"], rows[2]["k_Nm_per_rad"]), other, dict(tr="üç ağ", en="three meshes"),
                     "Flanşlı tutuşun rijitliği üç ağda aynı kalmalı", "The flange hold's stiffness must stay the same on three meshes", table=rows))
    rows = []
    for m_, o_ in ((8, 3), (10, 4), (14, 6)):
        d = h.dog if m_ == 10 else Dog(m_, o_, log=lambda *_: None)
        w = np.linspace(0.005, 0.05, 12)
        P_ = [d.press(x, PLAY)[0] for x in w]
        x = float(np.interp(350e3 / 2 / DOG["arm"], P_, w))
        rows.append(dict(places_round_the_hole=4 * m_, N_per_um=1e-3 * 350e3 / 2 / DOG["arm"] / x, tangent_N_per_um=1e-3 * d.stiff(350e3, PLAY) / 2 / DOG["arm"] ** 2))
    out.append(entry("mesh_dog", "Ağ sıklığı: vida ucu", "Mesh: the dog in its hole", rows[1]["N_per_um"], rows[2]["N_per_um"], "N/µm", one(rows[1]["N_per_um"], rows[2]["N_per_um"]), other, dict(tr="üç ağ", en="three meshes"),
                     "Tam torkta vida ucunun ve deliğinin esnemesi üç ağda aynı kalmalı", "What dog and hole give at full torque must stay the same on three meshes", table=rows))
    out.append(entry("dog_by_hand", "Vida ucunun rijitliği, elle hesaba karşı", "The dog's stiffness against the hand's", rows[1]["N_per_um"], 100.0, "N/µm", one(rows[1]["N_per_um"], 100.0), "calculated by hand", "vibration.py",
                     "Titreşim hesabında elle 100 alınmıştı. Üç boyutlu hesap daha yumuşak buluyor, çünkü uç boşluklu delikte dar bir şeride basıyor", "The vibration's calculation took 100 by hand. In three dimensions it is softer, for in a loose hole the dog bears on a narrow strip"))
    rows = []
    for s in (3.2, 2.4):
        g = [between_bolts(real, side, s)[0] for side in ("shield", "housing") for real in (True, False)]
        rows.append(dict(cell_mm=s, shield_Nm_per_rad=1e-3 / (g[0] - g[1]), housing_Nm_per_rad=1e-3 / (g[2] - g[3])))
    v, ex = rows[1]["shield_Nm_per_rad"], 1e-3 * K_JOINT[0]
    out.append(entry("mesh_faces", "Cıvatalar arasında esneyen yüz", "What the clamped face gives between its bolts", v, ex, "Nm/rad", one(v, ex), other, dict(tr="hesapta kullanılan değer; iki ağ", en="the value the calculation uses; two meshes"),
                     "Yüzler yalnız cıvataların bastığı yerde birbirine değer sayıldı; arada esner. Bu esneme flanşlı tutuşun toplam esnemesinin dörtte biridir", "The faces are taken to touch only where the bolts press; between them they give. That is a quarter of all the flange hold gives", table=rows))
    b = motor("after", "none").hold((*R_LAND, 126, 126))
    q = b.at(R_CORE, R_SLEEVE, 72, 72)
    q = q[np.argsort(b.nr[q])]
    f = np.zeros(b.n)
    f[q] = b.nr[q] ** 3 * span(b.nr[q])
    f /= f.sum()
    v, ex = 1e-3 / float(f @ b.still(f)), 1e-3 / between_bolts(True, "shield", 2.4)[0]
    out.append(entry("rings_or_sector", "Flanş: halka hesabı, üç boyutlu dilime karşı", "The flange: rings against a sector in three dimensions", v, ex, "Nm/rad", one(v, ex), other, dict(tr="bir cıvatanın 36 derecelik dilimi, üç boyutlu", en="one bolt's 36 degrees in three dimensions"),
                     "Gömleğin ucundan kapağın şanzıman yüzüne kadar rijitlik, iki ayrı hesapla", "The stiffness from the sleeve's end to the shield's gearbox face, worked out in two ways"))
    # 6. the torque
    j = int(np.argmin(np.abs(h.rpm - 1500)))
    v, ex = float(h.mean[j, h.full]), float(h.torque[h.full])
    out.append(entry("mean_torque", "Dişlerdeki kuvvetten ortalama tork", "Mean torque from the forces on the teeth", v, ex, "Nm", one(v, ex), other, "run_map.py, field.py", "Statoru sallayan torkun okunduğu kuvvetler, ortalamada motorun torkunu vermeli",
                     "The forces the exciting torque is read from must give the motor's torque on average"))
    a = h.before[h.full]
    T24 = abs(h.T[j, h.full, 0].sum())
    k = float((2 * pi * a.hz[0] / (a.f.mean(1)[0] * 1e-3)) ** 2)
    v, ex = 1e-3 * float(h.s_before[:, h.full, 0].max()) / R_SLEEVE * 1e6, T24 * 1e3 / k / a.loss[0] * 1e6
    out.append(entry("resonance", "Rezonansta salınım, tek kütleye karşı", "The swing at resonance against one mass", v, ex, "µrad", one(v, ex), "calculated by hand", "T / (k η)", "24. mertebenin torku, tutuşun rijitliği ve sönümünden elle hesaplanan salınım; hesap ayrıca öteki mertebeleri ve paketin burulmasını içerir",
                     "The swing by hand from order 24's torque, the hold's stiffness and its damping; the calculation also has the other orders and the twist of the stack"))
    # 7. what it stands on
    s = stand(log=log)
    b = motor("before", "face", k_dog=1e15, k_joint=(None, None))
    q = b.at(R_BORE, R_OUT, 104, 106)
    f = np.zeros(b.n)
    f[q] = b.nr[q] ** 3 / (b.nr[q] ** 3).sum()
    v, ex = 1e-3 / float(f @ b.still(f)), 1e-3 * s["land"]
    out.append(entry("housing_ring", "Gövdenin ucu: halka hesabı, döküm biçimine karşı", "The housing's end: plain rings against the cast shape", v, ex, "Nm/rad", one(v, ex), other, dict(tr="üç boyutlu, döküm parçaların kendi biçimiyle", en="in three dimensions, the castings' own shape"),
                     "Burulma hesabı kaburgaları saymaz, o yüzden biraz yumuşak kalır", "The twisting body leaves the ribs out and so comes out a little softer", on_its_feet_Nm_per_rad=1e-3 * s["feet"],
                     table=[dict(cube_mm=4.0, feet_Nm_per_rad=1e-3 * s["feet"], land_Nm_per_rad=1e-3 * s["land"]), dict(cube_mm=2.75, feet_Nm_per_rad=2.068e6, land_Nm_per_rad=1.323e8)]))
    # 8. published
    S = h.short
    v = float(max(S["three_phases_Nm"]) / 349.5)
    out.append(entry("short_circuit", "Kısa devrede tork", "Torque in a short circuit", v, 1.0, "×", one(v, 1.0), other, SOURCES["chalmers"], "Üç faz birden kısa devre olunca tork, önceki torkun kaç katına çıkar? Benzer bir motorda (8 kutup, 48 oluk) “önceki kadar” bulunmuş. Sık söylenen 2-3 kat bu motor için doğru çıkmıyor",
                     "How many times the torque before does a short of all three phases reach? For a similar motor (8 poles, 48 slots) it was found to be “the same”. The two to three times often said are not borne out for this motor", two_phases=float(max(S["two_phases_Nm"]) / 349.5)))
    c = h.dog.crush(np.linspace(0.05, 0.3, 6), 0.01)
    lin = h.dog.press(0.1, 0.01)[0] / 0.1
    v = float(np.interp(0.02 * 2 * DOG["r"], c[:, 0] - c[:, 1] / lin, c[:, 1])) / (2 * DOG["r"] * (DOG["touch"][1] - DOG["touch"][0])) / 260.0
    out.append(entry("hole_yields", "Deliğin ezilme sınırı", "Where a hole yields", v, 386 / 276, "×", one(v, 386 / 276), "published measurement", SOURCES["asm"], "Delik çapının %2'si kadar kalıcı ezilmede yüzey basıncı, malzemenin akma sınırının kaç katı? Ölçüm kenara yakın, boydan boya bir delikte; bizimki kör ve her yanı dolu, o yüzden daha dayanıklı çıkıyor. Kartlarda ölçülen, düşük olan sayı kullanılır",
                     "Pressure in the hole when 2 % of its diameter stays crushed, in multiples of the metal's yield limit. Measured on a through hole near an edge; ours is blind with metal all round and so comes out stronger. The cards use the measured, lower number"))
    v = float(h.after.hz[0])
    out.append(entry("series_motor", "Seri bir motorda ölçülen burulma titreşimi", "A twisting note measured on a series motor", v, 1600.0, "Hz", one(v, 1600.0), "published measurement", SOURCES["huang"], "Aynı çapta bir araç motorunda ölçüldü. Ölçüleri hesabı tekrarlamaya yetmiyor; yalnız aynı mertebede olduğumuzu gösterir",
                     "Measured on a car's motor of the same diameter. Its measures do not suffice to repeat the calculation; it only shows that ours lies in the same range"))
    for e in out:
        log(f"{e['id']:16s} {e['value']:.5g} against {e['reference']:.5g} {e['unit']}  {e['error_pct']:+.2f} %")
    return out


# ================================================================================================ what goes out
ASSUMED = [
    dict(what=dict(tr="Motor nasıl bağlı", en="How the motor is held"), value="shield's gearbox face held fast, four feet as a spring of 2.07e6 Nm/rad",
         why=dict(tr="Araçta motor şanzımana tahrik yüzünden bağlanır. Yalnız dört ayağından tutulsa bütün motor ayaklarının üstünde 330-390 Hz'de döner ve iki tutuş arasındaki fark titreşimde silinir (darbede silinmez)",
                  en="In a car the drive-end face is bolted to the gearbox. Held by its four feet alone the whole motor turns on them at 330 to 390 Hz and in the trembling (not in the strike) the two holds hardly differ")),
    dict(what=dict(tr="Paketin eksen boyunca kayma rijitliği", en="The stack's stiffness when sheared along its axis"), value="11.6 GPa",
         why=dict(tr="Aynı çapta firkete sargılı bir statorun, titreşim ölçümüyle sınanan hesabında kullanılan değer. 3 GPa olsa flanşlı tutuşun frekansı %10 düşer, 20 GPa olsa %4 yükselir",
                  en="Used for a hairpin stator of the same diameter in a calculation held against a vibration test. With 3 GPa the flange hold's frequency falls by 10 %, with 20 GPa it rises by 4 %"), source=SOURCES["huang"]),
    dict(what=dict(tr="Sönüm", en="Damping"), value="loss factor 0.02 in the stack, 0.01 in the sleeve, 0.03 in castings and dogs, 0.30 in the o-rings",
         why=dict(tr="Titreşim hesabındaki değerler. Rezonansta salınım sönümle ters orantılı: yarısı olsa iki katı sallanır. Eski tutuşu O-ringler de söndürüyordu, yenisi onlara az yaslanır",
                  en="As in the vibration's calculation. The swing at resonance goes with one over the damping: at half of it twice as much. The o-rings also damp the old hold; the new one leans on them little")),
    dict(what=dict(tr="Torkun ne kadar çabuk ters döndüğü", en="How fast the torque turns round"), value="20 ms from +350 to -350 Nm; 3 to 200 ms also computed",
         why=dict(tr="Tam gazdan tam frene 20 ms alındı: vida başına 3,9 kN'luk darbe. 50 ms'de 2,6, 200 ms'de 1,6 kN olur, sürekli itiş 1,5 kN. Motorun kendisi isteneni 3 ms'de verir; aracın yazılımı dişliler vurmasın diye çoğu zaman daha yavaş geçirir",
                  en="Full driving to full braking taken as 20 ms: a blow of 3.9 kN on each screw. In 50 ms it is 2.6, in 200 ms 1.6 kN; the steady push is 1.5 kN. The motor itself follows within 3 ms; a car's software mostly takes longer so that the gears do not knock"), source=SOURCES["delay"] + "; " + SOURCES["ford"]),
    dict(what=dict(tr="Sıkılan yüzler arasındaki sürtünme", en="Friction between the clamped faces"), value="0.12, and 0.05 as the low check",
         why=dict(tr="Alüminyum yüzler için kuru 0,19-0,41, yağlı 0,07-0,12 verilir; 0,05, elektrik sacıyla alüminyum arasında 5 MPa'da ölçülen en düşük değerlere yakındır. Yüzlere sürülen silikon conta sürtünmeyi düşürür: cıvataların bastığı yere sürülmemeli",
                  en="0.19 to 0.41 dry and 0.07 to 0.12 oiled are given for aluminium faces; 0.05 is near the low end measured between electrical steel and aluminium at 5 MPa. A silicone gasket on the faces lowers it: keep it off where the bolts press"), source=SOURCES["vdi"] + "; " + SOURCES["bristol"]),
    dict(what=dict(tr="Oturma payı", en="Settling of the joint"), value="10 um", why=dict(tr="VDI 2230'un bu yüzeyler için kullanılan değeri; tablonun kendisi elimizde yoktu", en="What is used after VDI 2230 for such surfaces; the table itself was not at hand")),
    dict(what=dict(tr="İki vidanın yükü paylaşması", en="The two screws share the load"), value="evenly",
         why=dict(tr="Eski tutuşun lehine: delikler 0,07 mm kaçık olsa yükü tek vida taşır, sürekli yük iki katına, darbe bir buçuk katına çıkar", en="In the old hold's favour: with the holes 0.07 mm out of line one screw bears it all, twice the steady load and one and a half times the blow"))]
NOT_IN_IT = dict(
    en=["wear and fretting of the dogs' holes over many thousand blows, and the set screws working loose: named in no measurement we found", "the gearbox's own give; the rotor and its bearings", "magnets weakened by a short circuit", "the inverter's ripple",
        "sound: the swing is less than half as long but 2.7 times as quick, so its speed is much the same in both holds (14 and 16 mm/s)"],
    tr=["vida deliklerinin binlerce darbede aşınması ve tespit vidalarının gevşemesi: ölçülmüşünü bulamadık", "şanzımanın kendi esnemesi; rotor ve rulmanları", "kısa devrede zayıflayan mıknatıslar", "eviricinin dalgası",
        "ses: salınımın boyu yarıdan az, ama 2,7 kat sık; hızı iki tutuşta yakın (14 ve 16 mm/s)"])


def gather(h, log=print):
    """run_hold.json's content."""
    j, n, tq = h.full, h.rpm, h.torque
    tab = lambda s, i: np.round(s[:, :, i].T, 4)
    T = np.minimum(np.abs(tq)[None], h.limit[:, None])
    screw = T * 1e3 / 2 / DOG["arm"] + h.s_before[:, :, 2] * 1e3 / 2 / DOG["arm"]
    bolt = (T + h.s_after[:, :, 2]) * 1e3 / JOINT["n"] / JOINT["arm"]
    a, b = h.after, h.before[j]
    h.short = S = h.shorts()
    log("short circuits ready")
    slip = h.joint["slip_Nm"]
    w0, w1 = int(h.s_before[:, j, 0].argmax()), int(h.s_after[:, j, 0].argmax())
    loads = dict(peak_torque_Nm=350.0, peak_torque_with_its_swing_Nm=float((T + h.s_after[:, :, 2]).max()), three_phases_shorted_Nm=float(S["joint_three_Nm"].max()), two_phases_shorted_Nm=float(S["joint_two_Nm"].max()))
    safety = {f"friction_{MU[f]}": {w: {k: slip[f"{f}_{w}"] / v for k, v in loads.items()} for w in ("expected", "least")} for f in MU}
    cases = h.strike_cases()
    r, alone = h.strikes.reversal(PLAY, RAMP), h.strikes.reversal(PLAY, RAMP, dogs=1)
    row = int(np.argmin(np.abs(h.b_after.nz[a.sleeve] - DOG["z"])))
    t = np.arange(0, r["t"][-1], 5e-5)
    _, x = shake(a, r["t"], r["torque"], 1e-5, row)
    x = np.interp(t, np.arange(x.shape[1]) * 1e-5, x[0]) * DOG["arm"] * 1e3
    pick = lambda y: np.interp(t, r["t"], y)
    hole = 2 * DOG["r"] * (DOG["touch"][1] - DOG["touch"][0])
    c = h.dog.crush(np.linspace(0.01, 0.16, 16), PLAY)
    first = float(c[np.argmax(c[:, 3] > 2e-4), 1])
    opens = float(np.interp(0.001, c[:, 2], c[:, 1]))
    base = next(q for q in cases if q["play_mm"] == PLAY and abs(q["ramp_ms"] - 1e3 * RAMP) < 1e-6)
    return dict(
        what="what holds the stator against its torque: two set screws (before), a flange clamped by the shield's ten bolts (after)", geometry=F.geometry_key(),
        rpm=n, torque_Nm=tq, layout="tables are [torque][rpm]; swings are the largest way to one side", orders=ORDERS,
        before=dict(k_Nm_per_rad=1e-3 * h.k_before[j], k_by_torque_Nm_per_rad=1e-3 * np.array(h.k_before), dog_N_per_um=1e-3 * h.dog.stiff(350e3, PLAY) / 2 / DOG["arm"] ** 2, inertia_kg_m2=1e-3 * h.J, natural_hz=b.hz[:3],
                    natural_hz_by_torque=[x.hz[0] for x in h.before], loss_factor=b.loss[0], meets_rpm={"24": b.hz[0] * 2.5, "48": b.hz[0] * 1.25}, points=h.words(h.s_before),
                    swing_um=dict(sleeve=tab(h.s_before, 0), teeth=tab(h.s_before, 1)), hold_swing_Nm=tab(h.s_before, 2), screw_N=np.round(screw.T, 1), play_mm=PLAY,
                    hole=dict(first_yields_N=first, opens_by_1_um_N=opens, bears_MPa=BEARS, bears_N=BEARS * hole), sources=[SOURCES[k] for k in ("iso4028", "en755", "asm", "huang")]),
        after=dict(k_Nm_per_rad=1e-3 * h.k_after, faces_Nm_per_rad=dict(shield=1e-3 * K_JOINT[0], housing=1e-3 * K_JOINT[1]), inertia_kg_m2=1e-3 * inertia(h.b_after), natural_hz=a.hz[:3], loss_factor=a.loss[0],
                   meets_rpm={"24": a.hz[0] * 2.5, "48": a.hz[0] * 1.25}, points=h.words(h.s_after), swing_um=dict(sleeve=tab(h.s_after, 0), teeth=tab(h.s_after, 1)), hold_swing_Nm=tab(h.s_after, 2),
                   screw_N=0.0, bolt_friction_N=np.round(bolt.T, 1), loads_Nm=loads, slip_safety=safety, joint=h.joint, sources=[SOURCES[k] for k in ("i3", "vdi", "bristol", "wuerth", "iso898", "en1706", "huang")]),
        strike=dict(t_ms=1e3 * t, torque_Nm=np.round(pick(r["torque"]), 2), angle_um=np.round(1e3 * pick(r["way"]), 3), force_N=np.round(pick(r["force"]), 1), after_angle_um=np.round(x, 4), play_mm=PLAY, ramp_ms=1e3 * RAMP,
                    speed_mm_s=r["hit_mm_s"], strikes_at_ms=1e3 * r["hit_s"], first_blow_N=r["hit_N"], steady_N=r["rest_N"], hole_MPa=base["hole_MPa"], hole_bears_MPa=BEARS, opens_um=base["opens_um"],
                    falls_from_mm=r["hit_mm_s"] ** 2 / 2 / 9810.0, one_screw_alone=dict(first_blow_N=alone["hit_N"], steady_N=alone["rest_N"]), held_back_by_rubbing_Nm=1e-3 * rubbing()[0], cases=cases,
                    play_after_blows_mm=dict(as_drawn=h.grows(PLAY, 0.010), loosest_allowed=h.grows(0.41, 0.010)), radius_mm=DOG["arm"], sources=[SOURCES[k] for k in ("parker", "delay", "asm", "iso4028")]),
        short_circuit=dict(**{k: v for k, v in S.items()}, unit="the largest value within 30 ms; screw: before, joint: after", sources=[SOURCES["chalmers"]]),
        fit=dict(**fit(), sources=[SOURCES["iec"], SOURCES["i3"]]),
        points=dict(hill_Nm=HILL, full_Nm=350.0, side_by_side_um=[dict(rpm=n[w], before=h.s_before[w, j, 0], after=h.s_after[w, j, 0]) for w in (w0, w1)]), assumed=ASSUMED, not_in_it=NOT_IN_IT,
        kind=dict(k_Nm_per_rad="computed", natural_hz="computed", swing_um="computed with an assumed damping", screw_N="computed", slip_safety="computed with an assumed friction", strike="computed with an assumed time of reversal", short_circuit="computed",
                  fit="measured on the meshes", hole_bears_MPa="published, put to this alloy"))


def write(path, d):
    from em_export import dump
    path = Path(path)
    t = path.with_name(path.name + ".tmp")
    dump(t, d)
    t.replace(path)
    print("written:", path, round(path.stat().st_size / 1e3), "kB")


def say(d):
    b, a, s, f = d["before"], d["after"], d["strike"], d["fit"]
    line = lambda k, x: print(f"{k:22s} k {x['k_Nm_per_rad']:.3g} Nm/rad  {x['natural_hz'][0]:.0f} Hz  orders 24 and 48 at {x['meets_rpm']['24']:.0f} and {x['meets_rpm']['48']:.0f} rpm  loss {x['loss_factor']:.3f}\n"
                              + "\n".join(f"{'':22s} {q}: worst {p['worst_um']:.2f} um at {p['worst_rpm']:.0f} rpm, {p['at_1530_rpm_um']:.2f} um at 1530" for q, p in x["points"].items()))
    line("before", b), line("after", a)
    print("teeth, worst           ", np.max(b["swing_um"]["teeth"]).round(2), np.max(a["swing_um"]["teeth"]).round(2), "um")
    print("a screw, most N        ", np.max(b["screw_N"]), " bolt", np.max(a["bolt_friction_N"]))
    print("hole                   ", {k: round(float(v)) for k, v in b["hole"].items()})
    print("loads on the joint Nm  ", {k: round(v) for k, v in a["loads_Nm"].items()})
    print("slips at Nm            ", {k: round(v) for k, v in a["joint"]["slip_Nm"].items()})
    for k, v in a["slip_safety"].items():
        print("safety", k, {w: {q: round(x, 2) for q, x in y.items()} for w, y in v.items()})
    print("faces slide in a short ", {k: round(float(v), 1) for k, v in d["short_circuit"]["faces_slide_um"].items()}, "um")
    print(f"strike                  {s['speed_mm_s']:.0f} mm/s, {s['first_blow_N']:.0f} N a screw (steady {s['steady_N']:.0f}), {s['hole_MPa']:.0f} of {s['hole_bears_MPa']:.0f} MPa, opens {s['opens_um']:.2f} um; like a fall of {s['falls_from_mm']:.2f} mm; one alone",
          {k: round(v) for k, v in s["one_screw_alone"].items()})
    print("play after blows        ", {k: [round(v[0], 3), round(v[-1], 3)] for k, v in s["play_after_blows_mm"].items()})
    print("fits", f["fits"], "air", round(f["air_to_sleeve_mm"], 1), "needed", {k: round(v, 1) for k, v in f["air_needed"].items()}, "added kg", round(f["added_kg"], 2))


if __name__ == "__main__":
    h_ = Hold()
    d_ = gather(h_)
    say(d_)
    rows_ = checks(h_)
    if "--say" not in sys.argv:
        write(GEN / "run_hold.json", d_)
        write(DOC, dict(title=dict(tr="Statorun tutuşu ne kadar doğru hesaplandı?", en="How right is the stator's hold?"),
                        what=dict(tr="Tutuş hesabının sınandığı sorular; her satırda bizim sayımız, karşılaştırılan sayı ve aradaki fark", en="The questions the hold's calculation was put to; in each row our number, the number it is held against, and the difference"),
                        kinds=dict(value="computed", reference="see reference_kind"), geometry=F.geometry_key(),
                        assumptions=dict(tr=[f"{x['what']['tr']}: {x['why']['tr']}" for x in ASSUMED] + ["Hesapta yok: " + x for x in NOT_IN_IT["tr"]], en=[f"{x['what']['en']}: {x['why']['en']}" for x in ASSUMED] + ["Not in it: " + x for x in NOT_IN_IT["en"]]),
                        checks=rows_))
