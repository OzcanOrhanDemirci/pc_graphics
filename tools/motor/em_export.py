"""Scene "motor": from solved states to the files the renderer reads. field.py documents the machine, its symmetry and the
raw mesh files; here are the rasters, and the reader of each file.

RASTERS  assets/motor/gen/field_<name>.bin, little-endian float16, C order, no header:
  [3 layers][30 rotor steps][512 radius][512 angle][3 values] = Bx, By (T), A_z (mWb/m)
  layers: 0 stator steel, the stator's frame, radius 74.0 .. 110.0 mm
          1 rotor steel, the rotor's own frame, radius 24.0 .. 73.2 mm
          2 magnets, the rotor's own frame, the same radii
  Texel centres at (i + 0.5) / 512 of the range; the angle runs from 0 to 45 degrees counter-clockwise from +x (seen from
  +z) in that frame. The next 45 degrees: Bx, By turned by 45 degrees and negated, A negated.
  Rotor step s: the rotor turned by s * 0.5 degrees from pole 0's d axis on +x, the currents moving along with it. After
  30 steps (15 degrees) the pictures repeat: the rotor's as it is, the stator's turned by 15 degrees (field.py).
  Only steel (or magnet) is drawn into a layer; its values are then carried outwards to every texel around it, so that a
  bilinear read at an edge never mixes in air. B is smooth inside a region (nodal averages); in the sheets it is the
  iron's own flux density, 1/0.965 of the stack's average, less the little the varnish carries.
  A single slice, the rotor pack without skew. field.json says what each file is.
"""
import json
import struct
from math import radians
from pathlib import Path

import numpy as np
from numba import njit
from scipy.ndimage import distance_transform_edt

import dims as D
import lamination as L

N = 512
R0S, R1S = D.STATOR_ID / 2, D.STATOR_OD / 2
R0R, R1R = D.ROTOR_ID / 2, D.ROTOR_OD / 2


@njit(cache=True)
def _fill(P, T, sel, r, th, tri, l1, l2):
    """For every texel centre inside a straight triangle: which one, and the reference coordinates there."""
    nr, nt = len(r), len(th)
    dr, dt = r[1] - r[0], th[1] - th[0]
    for q in range(len(sel)):
        e = sel[q]
        a, b, c = P[T[e, 0]], P[T[e, 1]], P[T[e, 2]]
        ra = np.sqrt(np.array([a[0] ** 2 + a[1] ** 2, b[0] ** 2 + b[1] ** 2, c[0] ** 2 + c[1] ** 2]))
        ta = np.array([np.arctan2(a[1], a[0]), np.arctan2(b[1], b[0]), np.arctan2(c[1], c[0])])
        i0, i1 = int((ra.min() - r[0]) / dr) - 2, int((ra.max() - r[0]) / dr) + 3
        j0, j1 = int(np.floor((ta.min() - th[0]) / dt)) - 1, int(np.floor((ta.max() - th[0]) / dt)) + 3
        d = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        for i in range(max(i0, 0), min(i1, nr)):
            for j in range(max(j0, 0), min(j1, nt)):
                x, y = r[i] * np.cos(th[j]) - a[0], r[i] * np.sin(th[j]) - a[1]
                u = (x * (c[1] - a[1]) - y * (c[0] - a[0])) / d
                v = (y * (b[0] - a[0]) - x * (b[1] - a[1])) / d
                if u >= -1e-6 and v >= -1e-6 and u + v <= 1 + 1e-6:
                    tri[i, j], l1[i, j], l2[i, j] = e, u, v


class Layer:
    """One raster: which node values each texel mixes, with what weights, and the copy it takes them from."""

    def __init__(self, P, T, sel, r0, r1, start_deg, pole=45.0):
        r = r0 + (np.arange(N) + 0.5) / N * (r1 - r0)
        deg = (np.arange(N) + 0.5) / N * pole
        turn = np.floor((deg - start_deg) / pole)                          # which copy of the mesh a texel lies in
        order = np.argsort(deg - turn * pole)
        th = np.radians(deg - turn * pole)[order]
        tri = np.full((N, N), -1, np.int64)
        l1, l2 = np.zeros((N, N)), np.zeros((N, N))
        # the angle axis must be evenly spaced for the search: do each copy by itself
        for t in np.unique(turn):
            m = turn == t
            a, b, c = np.full((N, m.sum()), -1, np.int64), np.zeros((N, m.sum())), np.zeros((N, m.sum()))
            _fill(P, T, sel, r, np.radians(deg[m] - t * pole), a, b, c)
            tri[:, m], l1[:, m], l2[:, m] = a, b, c
        self.hit = tri >= 0
        i, j = distance_transform_edt(~self.hit, return_distances=False, return_indices=True)
        self.src = (i * N + j).ravel()                                      # the nearest texel that holds the material
        h = self.hit.ravel()
        self.where = np.cumsum(h) - 1
        x, y = l1[self.hit], l2[self.hit]
        l = 1 - x - y
        self.tri = tri[self.hit]
        self.w = np.stack([l * (2 * l - 1), x * (2 * x - 1), y * (2 * y - 1), 4 * l * x, 4 * x * y, 4 * y * l], 1)
        self.pick = self.where[self.src]
        s = np.where(turn % 2 == 0, 1.0, -1.0)
        a = np.radians(turn * pole)
        col = np.nonzero(self.hit)[1]
        self.s, self.c, self.n = s[col], np.cos(a)[col], np.sin(a)[col]

    def __call__(self, conn, B, A):
        """conn: (k,6) vertices of each triangle in the arrays B (nv,2) and A (nv,)."""
        k = conn[self.tri]
        bx, by = (B[k, 0] * self.w).sum(1), (B[k, 1] * self.w).sum(1)
        a = (A[k] * self.w).sum(1) * self.s
        out = np.stack([self.s * (self.c * bx - self.n * by), self.s * (self.n * bx + self.c * by), a * 1e3], 1)
        return out[self.pick].reshape(N, N, 3)


class Pictures:
    """Turns a solution of field.Motor into the three rasters, and into the raw files' vertex values."""

    def __init__(self, motor):
        M = self.M = motor.M
        self.motor = motor
        P = M.P * 1e3
        half = 180.0 / D.POLES
        r, g = M.isr, M.reg
        self.groups = np.where(r, np.select([g == 1, g == 2, g == 7, g == 3, g == 4, g == 5, g == 6], [2, 3, 4, 5, 6, 9, 7]),
                               np.where(g == 11, 1, np.where(g == 13, 8, np.where(g == 12, 10, g))))
        st, ro = np.nonzero(self.groups == 1)[0], np.nonzero(self.groups == 2)[0]
        mg = np.nonzero((self.groups == 3) | (self.groups == 4))[0]
        self.layers = [Layer(P, M.T, st, R0S, R1S, -180.0 / D.SLOTS), Layer(P, M.T, ro, R0R, R1R, -half),
                       Layer(P, M.T, mg, R0R, R1R, -half)]
        self._zones()

    def values(self, u):
        """Nodal A and B, B in the sheets as the iron's own."""
        node, A, B, conn = self.M.nodal(u, self.groups)
        grp = self.M._nodal[2]
        for g in (1, 2):
            m = grp == g
            b = np.hypot(*B[m].T)
            B[m] *= (self.motor_steel().in_iron(b) / np.maximum(b, 1e-12))[:, None]
        return node, A, B, conn, grp

    @staticmethod
    def motor_steel():
        from field import steel_stack
        return steel_stack

    def rasters(self, u):
        _, A, B, conn, _ = self.values(u)
        return np.stack([l(conn, B, A) for l in self.layers])

    # ------------------------------------------------------------------------------------- the numbers read off the metal
    def _zones(self):
        M, r = self.M, L.ROTOR
        x = M.xq.mean(1) * 1e3
        rr, th = np.hypot(*x.T), np.degrees(np.arctan2(x[:, 1], x[:, 0]))
        Ro = D.ROTOR_OD / 2
        ro, st = self.groups == 2, self.groups == 1
        mid = 0.5 * (r["bar_phi0"] + r["bar_phi1"])
        slot = (th + 3.75) % 7.5 - 3.75                                       # from the nearest slot's axis
        self.zone = dict(
            bridge=ro & (rr > Ro - r["bridge"]) & (np.abs(np.abs(th) - mid) < 1.2),
            post=ro & (np.abs(x[:, 1]) < r["post"] / 2) & (np.abs(x[:, 0] - (r["apex"] + 1.6)) < 1.2),
            tooth=st & (rr > D.SLOT_TOP_R + 1.0) & (rr < D.SLOT_BOTTOM_R - 3) & (np.abs(slot) > 2.6),
            yoke=st & (rr > D.SLOT_BOTTOM_R + 2.0))
        mg = (self.groups == 3) | (self.groups == 4)
        self.zone["magnet"] = mg

    def flux(self, u):
        """Flux densities an engineer asks for: the mean over the bridge's and the post's middle and the largest
        element mean in tooth, yoke; in the magnet the smallest component along its magnetisation."""
        M = self.M
        b = M.B_elements(u).mean(1)
        a = M.w.sum(1)
        mag = np.hypot(*b.T)
        iron = self.motor_steel().in_iron
        out = {}
        for k in ("bridge", "post"):
            z = self.zone[k]
            out[k] = float(iron(np.array([(mag[z] * a[z]).sum() / a[z].sum()]))[0])
        for k in ("tooth", "yoke"):
            z = np.nonzero(self.zone[k])[0]
            o = z[np.argsort(-mag[z])]
            top = o[np.cumsum(a[o]) < 0.02 * a[z].sum()]                      # the highest 2 % of the section, averaged
            out[k] = float(iron(np.array([(mag[top] * a[top]).sum() / a[top].sum()]))[0])
        t = radians(L.ROTOR["tilt"])
        for i, g in ((0, 3), (1, 4)):
            m = self.groups == g
            d = np.array([np.cos(t), -np.sin(t) if g == 3 else np.sin(t)])
            v = b[m] @ d
            out["magnet_min_%d" % i] = float(v.min())
            out["magnet_mean_%d" % i] = float((v * a[m]).sum() / a[m].sum())
        return out


def write_rasters(pictures, name, us, folder, stop=None):
    """us: the 30 solutions of one operating point. Writes step by step, so memory stays small."""
    f = Path(folder) / f"field_{name}.bin"
    tmp = f.with_suffix(".tmp")
    mm = np.memmap(tmp, "<f2", "w+", shape=(3, len(us), N, N, 3))
    for s, u in enumerate(us):
        mm[:, s] = pictures.rasters(np.asarray(u, float))
        if stop and stop():
            break
    mm.flush()
    del mm
    tmp.replace(f)
    return f


def read_raster(name, layer, step, folder):
    """One picture back from disk: [radius][angle][Bx, By, A]."""
    mm = np.memmap(Path(folder) / f"field_{name}.bin", "<f2", "r", shape=(3, 30, N, N, 3))
    return np.array(mm[layer, step], np.float32)


# --------------------------------------------------------------------------------------------------------- the raw mesh
RAW = {1: 1, 2: 1, 3: 2, 4: 2, 5: 3, 6: 3, 7: 4, 8: 4, 9: 5, 10: 6}          # group -> region id of field_mesh.bin


def split6(conn):
    """Four plain triangles from each six-node one."""
    return np.concatenate([conn[:, [0, 3, 5]], conn[:, [3, 1, 4]], conn[:, [5, 4, 2]], conn[:, [3, 4, 5]]])


def raw_index(pictures):
    """Vertex and triangle numbering of the raw files: (vertex ids, triangles, regions, keys) for stator and rotor."""
    p = pictures
    node, _, _, conn, grp = p.values(np.zeros(p.M.n))
    out = []
    for rotor in (False, True):
        m = p.M.isr == rotor
        c = split6(conn[m])
        g = np.tile(p.groups[m], 4)
        ids, inv = np.unique(c, return_inverse=True)
        reg = np.array([RAW[i] if i in RAW else 10 + i % 100 for i in range(700)] if False else
                       [RAW.get(int(i), 10 + int(i) % 100) for i in g], np.uint8)
        key = np.array([RAW.get(int(i), 10 + int(i) % 100) for i in grp[ids]], np.uint32)
        out.append((ids, inv.reshape(-1, 3).astype(np.uint32), reg, key, (p.M.P[node[ids]] * 1e3).astype(np.float32)))
    return out


def write_mesh(pictures, folder):
    parts = raw_index(pictures)
    with open(Path(folder) / "field_mesh.bin", "wb") as f:
        f.write(b"EMSH" + struct.pack("<I", 1))
        for ids, tri, reg, key, xy in parts:
            f.write(struct.pack("<II", len(ids), len(tri)))
            f.write(xy.astype("<f4").tobytes())
            f.write(tri.astype("<u4").tobytes())
            f.write(reg.tobytes() + b"\0" * (-len(reg) % 4))
            f.write(key.astype("<u4").tobytes())
    return parts


def read_mesh(folder):
    b = (Path(folder) / "field_mesh.bin").read_bytes()
    assert b[:4] == b"EMSH" and struct.unpack_from("<I", b, 4)[0] == 1
    o, out = 8, []
    for name in ("stator", "rotor"):
        nv, nt = struct.unpack_from("<II", b, o)
        o += 8
        xy = np.frombuffer(b, "<f4", nv * 2, o).reshape(-1, 2)
        o += nv * 8
        tri = np.frombuffer(b, "<u4", nt * 3, o).reshape(-1, 3)
        o += nt * 12
        reg = np.frombuffer(b, "u1", nt, o)
        o += nt + (-nt % 4)
        key = np.frombuffer(b, "<u4", nv, o)
        o += nv * 4
        out.append(dict(xy=xy, tri=tri, region=reg, key=key))
    return out


SCALE_A, SCALE_B = 0.06 / 32767, 3.2 / 32767                                # Wb/m and T per count


def write_states(pictures, ops, folder, load):
    """ops: list of (I, gamma); load(I, gamma) -> the 30 solutions (or None: left out)."""
    parts = raw_index(pictures)
    have = [op for op in ops if load(*op) is not None]
    with open(Path(folder) / "field_states.tmp", "wb") as f:
        f.write(b"ESTA" + struct.pack("<IIIIIff", 1, len(have), 30, len(parts[0][0]), len(parts[1][0]), SCALE_A, SCALE_B))
        for I, g in have:
            f.write(struct.pack("<ff", I, g))
        clip = 0
        for I, g in have:
            for u in load(I, g):
                _, A, B, _, _ = pictures.values(np.asarray(u, float))
                for ids, *_ in parts:
                    q = np.stack([A[ids] / SCALE_A, B[ids, 0] / SCALE_B, B[ids, 1] / SCALE_B])
                    clip = max(clip, float(np.abs(q).max()))
                    f.write(np.clip(np.round(q), -32767, 32767).astype("<i2").tobytes())
    (Path(folder) / "field_states.tmp").replace(Path(folder) / "field_states.bin")
    return dict(states=len(have), largest_count=clip, clipped=clip > 32767)


def read_state(folder, I, gamma, step):
    """A (Wb/m) and B (T) at the vertices of (stator, rotor) for one stored operating point and rotor step."""
    p = Path(folder) / "field_states.bin"
    with open(p, "rb") as f:
        h = f.read(32)
        assert h[:4] == b"ESTA"
        ver, ns, steps, a, b, sa, sb = struct.unpack("<IIIIIff", h[4:])
        ops = np.frombuffer(f.read(ns * 8), "<f4").reshape(-1, 2)
        k = int(np.argmin(np.abs(ops - np.array([I, gamma])).sum(1)))
        assert np.allclose(ops[k], [I, gamma]), "not stored"
        f.seek(32 + ns * 8 + (k * steps + step) * (a + b) * 6)
        q = np.frombuffer(f.read((a + b) * 6), "<i2")
    out = []
    for n, o in ((a, 0), (b, a * 3)):
        v = q[o:o + 3 * n].reshape(3, n).astype(float)
        out.append((v[0] * sa, np.stack([v[1], v[2]], 1) * sb))
    return out


def dump(path, d):
    """JSON with short numbers."""
    def tidy(x):
        if isinstance(x, dict):
            return {k: tidy(v) for k, v in x.items()}
        if isinstance(x, (list, tuple, np.ndarray)):
            return [tidy(v) for v in x]
        if isinstance(x, (float, np.floating)):
            return float(f"{x:.6g}")
        if isinstance(x, (np.integer,)):
            return int(x)
        if isinstance(x, (np.bool_,)):
            return bool(x)
        return x
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    t = p.with_suffix(".tmp")
    t.write_text(json.dumps(tidy(d), ensure_ascii=False, indent=1), encoding="utf-8")
    t.replace(p)
