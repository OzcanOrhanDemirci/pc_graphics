"""Scene "motor": the mesh file every part is written in, and the metadata beside it.

A part is assets/motor/gen/<id>.pmsh (its surface, in the assembled motor's own coordinates, millimetres) and
<id>.json (what the scene says about it, and where its copies stand). Every triangle belongs to a *face*, and a face
says how that surface was made: its material, its process and the frame the process ran in (a lathe's axis and feed, a
milling cutter's radius and path). The renderer draws the tool marks from that analytically, at any closeness, so a
mesh carries no texture coordinates for them; what must be right is the frame and the process's numbers.

    p = Part("shaft", tr="Mil", en="Shaft")
    f = p.face(STEEL, TURNED, axis=(0, 0, 1), params=(0.12, 0.8, 0.4))
    p.add(vertices, normals, triangles, f)
    p.save(mass_g=..., ...)

revolve() and extrude() make most turned and stamped parts without a CAD kernel, with exact normals and split edges.
"""
import json
import os
import struct
from pathlib import Path

import numpy as np

GEN = Path(os.environ.get("MOTOR_GEN") or Path(__file__).resolve().parents[2] / "assets" / "motor" / "gen")     # where every script writes

# ------------------------------------------------------------------ materials (the renderer's table, same order)
MATERIALS = [
    "AL_CAST",        # die-cast AlSi10Mg
    "AL_WROUGHT",     # EN AW-6082 T6
    "STEEL",          # heat-treated alloy steel (shaft, nut)
    "STEEL_BEARING",  # 100Cr6
    "CERAMIC",        # silicon nitride balls: black, glossy
    "ESTEEL",         # electrical steel, C5 varnish on the sheet's faces
    "COPPER_WIRE",    # insulated conductor: copper under a clear amber film
    "COPPER",         # bare copper (stripped ends, welds, busbars)
    "TIN",            # tin plating
    "MAGNET",         # NdFeB, epoxy or nickel coated (params say which)
    "PA66_GF",        # glass-filled polyamide, black (cages, connectors)
    "PPS",            # terminal block, natural brown-grey
    "ARAMID",         # slot liners: cream paper
    "RUBBER_BLACK",   # EPDM, HNBR
    "RUBBER_GREEN",   # HNBR o-rings
    "HV_ORANGE",      # high-voltage orange silicone / polymer (ISO 6469-3)
    "ZINC_FLAKE",     # bolts: matt silver-grey
    "BLACK_OXIDE",    # bolts, wave spring
    "STAINLESS",      # 1.4301
    "EPOXY",          # impregnation resin, magnet glue
    "GRANITE",        # the stage
    "PAINT_YELLOW",   # torque stripes
    "LABEL",          # printed label
]
for _i, _n in enumerate(MATERIALS):
    globals()[_n] = _i

# ------------------------------------------------------------------ processes
PROCESSES = [
    "PLAIN",          # no marks
    "TURNED",         # axis; p = feed mm/rev, nose radius mm, Ra um, mode (0 along the axis, 1 across it: a face, 2 a
                      # cone: s = z*p4 + r*p5), p4, p5
    "FACE_MILLED",    # axis = the plane's normal, xdir = the feed; p = cutter radius mm, feed per rev mm, step-over mm, Ra um
    "GROUND",         # p = 0 round the axis / 1 straight along xdir, Ra um, streak length mm
    "CAST",           # die-cast skin; p = grain mm, Rz um
    "BLASTED",        # shot-blasted; p = dimple mm, depth um
    "SHEET_FACE",     # a lamination's varnished face; xdir = the rolling direction
    "SHEET_STACK",    # the cut edges of a stack; axis = stacking direction, origin on a joint; p = pitch mm, stagger um
    "CUT_EDGE",       # one sheet's punched edge; axis = through the thickness; p = thickness mm, burr side
    "WIRE",           # insulated wire; uses the vertex uv (mm along, mm round)
    "WELD",           # a fused bead; uv
    "MOULDED",        # injection-moulded texture; p = grain mm, depth um
    "PAPER",          # aramid sheet; xdir = its machine direction
    "PLATED",         # bright plating; p = Ra um
    "COATED",         # zinc flake, phosphate, oxide; p = grain mm
    "ROLLED_THREAD",  # threads, splines: rolled, lay along the flank; axis
    "SINTERED",       # magnets: ground faces with chipped edges; xdir = grinding direction
    "BORED",          # as TURNED, inside
    "DRILLED",        # a drill's helical marks; axis; p = feed mm/rev, Ra um
    "POLISHED",       # lapped: balls, raceways
]
for _i, _n in enumerate(PROCESSES):
    globals()[_n] = _i

MAGIC = b"PMSH"
VERSION = 1
FACE_FMT = "<ii3f3f3f6fI"     # material, process, origin, axis, xdir, params[6], seed


class Part:
    def __init__(self, pid, tr="", en=""):
        self.id, self.tr, self.en = pid, tr, en
        self.faces, self.V, self.N, self.UV, self.T, self.TF = [], [], [], [], [], []
        self.nv = 0
        self.keys = []        # extra vertex keys (a winding's twist): list of (V, N) for the whole mesh

    def face(self, material, process=0, origin=(0, 0, 0), axis=(0, 0, 1), xdir=(1, 0, 0), params=(), seed=None):
        p = list(params) + [0.0] * (6 - len(params))
        self.faces.append((material, process, tuple(map(float, origin)), _unit(axis), _unit(xdir), p,
                           len(self.faces) * 7919 + 17 if seed is None else seed))
        return len(self.faces) - 1

    def add(self, v, n, t, face, uv=None):
        """vertices (k,3), unit normals (k,3), triangles (m,3) counter-clockwise from outside, one face id or (m,)."""
        v = np.asarray(v, np.float32).reshape(-1, 3)
        n = np.asarray(n, np.float32).reshape(-1, 3)
        t = np.asarray(t, np.uint32).reshape(-1, 3)
        assert len(v) == len(n)
        self.V.append(v)
        self.N.append(n)
        self.UV.append(np.zeros((len(v), 2), np.float32) if uv is None else np.asarray(uv, np.float32).reshape(-1, 2))
        self.T.append(t + self.nv)
        self.TF.append(np.broadcast_to(np.asarray(face, np.uint32), (len(t),)).copy())
        first = self.nv
        self.nv += len(v)
        return first

    def arrays(self):
        return (np.concatenate(self.V), np.concatenate(self.N), np.concatenate(self.UV),
                np.concatenate(self.T), np.concatenate(self.TF))

    def volume(self):
        """Signed volume in mm3 (closed parts): the mass in the parts list comes from here."""
        V, _, _, T, _ = self.arrays()
        a, b, c = (V[T[:, k]].astype(np.float64) for k in range(3))
        return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)

    def check(self):
        """Cheap truths: finite, unit normals, no triangle whose winding disagrees with its normals."""
        V, N, _, T, _ = self.arrays()
        assert np.isfinite(V).all() and np.isfinite(N).all(), self.id
        ln = np.linalg.norm(N, axis=1)
        assert abs(ln - 1).max() < 1e-2, (self.id, "normals", float(ln.min()), float(ln.max()))
        a, b, c = V[T[:, 0]].astype(np.float64), V[T[:, 1]].astype(np.float64), V[T[:, 2]].astype(np.float64)
        g = np.cross(b - a, c - a)
        s = np.einsum("ij,ij->i", g, (N[T[:, 0]] + N[T[:, 1]] + N[T[:, 2]]).astype(np.float64))
        area = np.linalg.norm(g, axis=1) * 0.5
        bad = (s < 0) & (area > 1e-6)
        return dict(vertices=len(V), triangles=len(T), inverted=int(bad.sum()), area_mm2=float(area.sum()),
                    volume_mm3=self.volume(), lo=V.min(0).round(3).tolist(), hi=V.max(0).round(3).tolist())

    def save(self, out=None, instances=None, **meta):
        """instances: list of 3x4 row-major matrices (None: one copy where it is modelled). meta: see DESIGN.md."""
        out = Path(out) if out else GEN
        out.mkdir(parents=True, exist_ok=True)
        V, N, UV, T, TF = self.arrays()
        with open(out / f"{self.id}.pmsh", "wb") as f:
            f.write(MAGIC + struct.pack("<IIIIII", VERSION, len(V), len(T), len(self.faces), 1, len(self.keys)))
            f.write(V.astype("<f4").tobytes())
            f.write(N.astype("<f4").tobytes())
            f.write(UV.astype("<f4").tobytes())
            f.write(T.astype("<u4").tobytes())
            f.write(TF.astype("<u4").tobytes())
            for m, p, o, a, x, pr, sd in self.faces:
                f.write(struct.pack(FACE_FMT, m, p, *o, *a, *x, *pr, sd & 0xFFFFFFFF))
            for kv, kn in self.keys:
                f.write(np.asarray(kv, "<f4").reshape(-1, 3).tobytes())
                f.write(np.asarray(kn, "<f4").reshape(-1, 3).tobytes())
        info = self.check()
        rec = dict(id=self.id, name=dict(tr=self.tr, en=self.en), mesh=f"{self.id}.pmsh",
                   instances=[list(map(float, np.asarray(m, float).reshape(-1))) for m in instances] if instances is not None else None,
                   **meta, mesh_info=info)
        (out / f"{self.id}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        return info


def _unit(v):
    v = np.asarray(v, float)
    return tuple((v / np.linalg.norm(v)).tolist())


def load(pid, out=None):
    """Back from disk (for checks and previews): dict of arrays."""
    b = (Path(out or GEN) / f"{pid}.pmsh").read_bytes()
    assert b[:4] == MAGIC
    ver, nv, nt, nf, flags, nk = struct.unpack_from("<IIIIII", b, 4)
    o = 28
    take = lambda k, d: np.frombuffer(b, d, k, o)
    V = take(nv * 3, "<f4").reshape(-1, 3); o += nv * 12
    N = take(nv * 3, "<f4").reshape(-1, 3); o += nv * 12
    UV = take(nv * 2, "<f4").reshape(-1, 2); o += nv * 8
    T = take(nt * 3, "<u4").reshape(-1, 3); o += nt * 12
    TF = take(nt, "<u4"); o += nt * 4
    faces = []
    for _ in range(nf):
        faces.append(struct.unpack_from(FACE_FMT, b, o)); o += struct.calcsize(FACE_FMT)
    keys = []
    for _ in range(nk):
        kv = take(nv * 3, "<f4").reshape(-1, 3); o += nv * 12
        kn = take(nv * 3, "<f4").reshape(-1, 3); o += nv * 12
        keys.append((kv, kn))
    return dict(V=V, N=N, UV=UV, T=T, TF=TF, faces=faces, keys=keys)


# ------------------------------------------------------------------ makers
def arc(c, r, a0, a1, tol=0.002):
    """Points of an arc in the (r, z) half plane, degrees, chord error under tol."""
    a0, a1 = np.radians(a0), np.radians(a1)
    step = 2 * np.arccos(max(1 - tol / r, -1)) if r > tol else 1.0
    n = max(2, int(np.ceil(abs(a1 - a0) / step)) + 1)
    a = np.linspace(a0, a1, n)
    return np.stack([c[0] + r * np.cos(a), c[1] + r * np.sin(a)], 1)


def revolve(part, segments, tol=0.004, a0=0.0, a1=360.0):
    """A body of revolution about z. segments: list of (points (k,2) as (r, z), face id); walked so that the outside is
    on the right-hand side going along (z up, r right: the outer surface is walked towards -z ... i.e. clockwise in the
    (r, z) plane seen with r to the right and z up). Each segment is smooth inside itself, its ends are sharp edges."""
    full = abs(a1 - a0) >= 360 - 1e-9
    for pts, face in segments:
        pts = np.asarray(pts, float)
        d = np.gradient(pts, axis=0) if len(pts) > 2 else np.repeat((pts[1:] - pts[:1]), 2, 0)
        # outward normal: the walk's direction turned to its left
        n2 = np.stack([-d[:, 1], d[:, 0]], 1)
        ln = np.linalg.norm(n2, axis=1, keepdims=True)
        n2 = n2 / np.where(ln > 0, ln, 1)
        rmax = max(pts[:, 0].max(), 1e-3)
        step = 2 * np.arccos(max(1 - tol / rmax, 0.5))
        m = max(24, int(np.ceil(np.radians(abs(a1 - a0)) / step)))
        th = np.radians(np.linspace(a0, a1, m + 1))
        c, s = np.cos(th), np.sin(th)
        k = len(pts)
        V = np.stack([np.outer(c, pts[:, 0]), np.outer(s, pts[:, 0]), np.tile(pts[:, 1], (m + 1, 1))], 2).reshape(-1, 3)
        N = np.stack([np.outer(c, n2[:, 0]), np.outer(s, n2[:, 0]), np.tile(n2[:, 1], (m + 1, 1))], 2).reshape(-1, 3)
        i, j = np.meshgrid(np.arange(m), np.arange(k - 1), indexing="ij")
        a = (i * k + j).ravel()
        b = ((i + 1) * k + j).ravel()
        # counter-clockwise from outside: (a, a+1, b+1) or its mirror, chosen by the normal
        T = np.concatenate([np.stack([a, b, b + 1], 1), np.stack([a, b + 1, a + 1], 1)])
        g = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
        flip = np.einsum("ij,ij->i", g, N[T[:, 0]] + N[T[:, 1]] + N[T[:, 2]]) < 0
        T[flip] = T[flip][:, ::-1]
        area = np.linalg.norm(np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]]), axis=1)
        part.add(V, N, T[area > 1e-12], face)
    return part


def extrude(part, polygon, z0, z1, face_side, face_top, face_bottom=None, smooth_deg=25.0):
    """A shapely polygon (holes allowed) from z0 to z1. Side normals are smooth where the outline turns by less than
    smooth_deg at a vertex (sampled arcs) and split at its real corners."""
    from trimesh.creation import triangulate_polygon
    face_bottom = face_top if face_bottom is None else face_bottom
    try:
        vt, ft = triangulate_polygon(polygon, engine="manifold")
    except (ValueError, ImportError):
        vt, ft = triangulate_polygon(polygon, engine="earcut")
    vt = np.asarray(vt)[:, :2]
    ft = np.asarray(ft)
    a, b, c = vt[ft[:, 0]], vt[ft[:, 1]], vt[ft[:, 2]]
    cw = ((b - a)[:, 0] * (c - a)[:, 1] - (b - a)[:, 1] * (c - a)[:, 0]) < 0
    ft[cw] = ft[cw][:, ::-1]
    k = len(vt)
    part.add(np.c_[vt, np.full(k, z1)], np.tile([0, 0, 1.0], (k, 1)), ft, face_top)
    part.add(np.c_[vt, np.full(k, z0)], np.tile([0, 0, -1.0], (k, 1)), ft[:, ::-1], face_bottom)
    from shapely.geometry.polygon import orient
    poly = orient(polygon, 1.0)
    for ring in [poly.exterior, *poly.interiors]:
        p = np.asarray(ring.coords)[:-1]
        q = np.roll(p, -1, 0)
        e = q - p
        L = np.linalg.norm(e, axis=1)
        keep = L > 1e-9
        p, e, L = p[keep], e[keep], L[keep]
        q = np.roll(p, -1, 0)
        n = np.stack([e[:, 1], -e[:, 0]], 1) / L[:, None]          # outward for a counter-clockwise exterior
        prev = np.roll(n, 1, 0)
        cosang = np.einsum("ij,ij->i", n, prev)
        smooth = cosang > np.cos(np.radians(smooth_deg))
        ns = np.where(smooth[:, None], n + prev, n)                # normal at each edge's start
        ne_smooth = np.roll(smooth, -1)
        nxt = np.roll(n, -1, 0)
        ne = np.where(ne_smooth[:, None], n + nxt, n)              # and at its end
        ns /= np.linalg.norm(ns, axis=1, keepdims=True)
        ne /= np.linalg.norm(ne, axis=1, keepdims=True)
        m = len(p)
        z = np.zeros(m)
        V = np.concatenate([np.c_[p, z + z0], np.c_[q, z + z0], np.c_[q, z + z1], np.c_[p, z + z1]])
        N = np.concatenate([np.c_[ns, z], np.c_[ne, z], np.c_[ne, z], np.c_[ns, z]])
        i = np.arange(m)
        T = np.concatenate([np.stack([i, i + m, i + 2 * m], 1), np.stack([i, i + 2 * m, i + 3 * m], 1)])
        part.add(V, N, T, face_side)
    return part


def rot_z(deg, z=0.0):
    c, s = np.cos(np.radians(deg)), np.sin(np.radians(deg))
    return [c, -s, 0, 0, s, c, 0, 0, 0, 0, 1, z]


if __name__ == "__main__":
    # self test: a chamfered ring and a square with a round hole, volumes against the formulas
    from shapely.geometry import Point, box
    p = Part("_test")
    f = p.face(0, 1, params=(0.1, 0.8, 0.8))
    ri, ro, h = 20.0, 30.0, 10.0
    revolve(p, [(np.array([[ro, h], [ro, 0]]), f), (np.array([[ro, 0], [ri, 0]]), f), (np.array([[ri, 0], [ri, h]]), f),
                (np.array([[ri, h], [ro, h]]), f)])
    i = p.check()
    print("ring", i["inverted"], round(i["volume_mm3"] / (np.pi * (ro ** 2 - ri ** 2) * h), 5))
    p = Part("_test2")
    f = p.face(0, 0)
    extrude(p, box(-10, -10, 10, 10).difference(Point(0, 0).buffer(5, 128)), 0, 4, f, f)
    i = p.check()
    print("plate", i["inverted"], round(i["volume_mm3"] / ((400 - np.pi * 25) * 4), 5))
