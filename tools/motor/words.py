"""Scene "motor": a film's words. Lettering, curves, dots and drawings as flat shapes that stand in the hall like things, for the
film mode (--track). This writes the file, the track's "words" say what each object does in every frame:

    from words import *
    save("film.words", [obj("t1", text("Bu motor yok.", SERIF, 21), face("front", x=-180, y=-60)),
                        obj("t1b", text("Hiç üretilmedi.", SANS, 11), face("front", x=-180, y=-90))])
    track["words"] = {"file": "film.words", "channels": {"t1": {"show": [0, 0.1, ...]}, "t1b": {"show": 1}}}

Lengths are millimetres. A shape lies in a plane of its own, x to the right, y up; an object's `at` puts that plane into the
hall (3 x 4, rows, rigid; its third axis comes out of the surface). Every corner carries a number s in 0 .. 1, its place in the
drawing: with the channel `reveal` at r only what has s below r is there, over a rim `soft` wide in s. A shape may have two
sets of positions (`to`, morph()): the channel `key` goes from one to the other.
A colour is what the screen is to show of it at full light ("#F2EFE9", or linear light 0 .. 1). Light counts as the screen shows it: half
of it, half as bright. Of full light the hall's lamps make 0.7 while all of them shine and nothing is in their way, on whatever
face; the object's own light makes the rest (`light`, 0.3, also a channel).
"""
import json
import struct
import unicodedata
from functools import lru_cache
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import MultiPolygon, Polygon

FONTS = Path(__file__).resolve().parents[2] / "assets" / "fonts"
SERIF, SANS, MONO = "IBMPlexSerif-Medium", "IBMPlexSans-Medium", "IBMPlexMono-Medium"
PALE, GREY, COPPER = "#F2EFE9", "#C8C6C2", "#E88C54"   # titles, plain sentences, curves


def linear(c):
    """A colour as the screen shows it ("#rrggbb", or three numbers already linear) in linear light."""
    if not isinstance(c, str):
        return [float(v) for v in c]
    v = np.array([int(c.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]) / 255.0
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4).tolist()


# ------------------------------------------------------------------ shapes
class Shape:
    """Triangles in a plane: xy (n, 2), tri (m, 3), s (n,), to: a second (n, 2) or None. cap: a text's cap height. shade: None, or how
    dense the inlay is at each corner, 0 .. 1 (see photo())."""

    def __init__(self, xy, tri, s=None, to=None, cap=None, shade=None):
        self.xy = np.asarray(xy, float).reshape(-1, 2)
        self.tri = np.asarray(tri, int).reshape(-1, 3)
        self.s = np.zeros(len(self.xy)) if s is None else np.clip(np.broadcast_to(np.asarray(s, float), len(self.xy)).copy(), 0, 1)
        self.to = None if to is None else np.asarray(to, float).reshape(-1, 2)
        self.cap = cap
        self.shade = None if shade is None else np.clip(np.asarray(shade, float).reshape(-1), 0, 1)

    @property
    def bounds(self):
        """x0, y0, x1, y1: what is really there (letters without their side bearings), over both sets of positions."""
        p = self.xy if self.to is None else np.concatenate([self.xy, self.to])
        return (*p.min(0), *p.max(0))

    @property
    def width(self):
        return self.bounds[2] - self.bounds[0]

    @property
    def height(self):
        return self.bounds[3] - self.bounds[1]

    def _with(self, f):
        return Shape(f(self.xy), self.tri, self.s, None if self.to is None else f(self.to), self.cap, self.shade)

    def move(self, x=0.0, y=0.0):
        return self._with(lambda p: p + (x, y))

    def scale(self, k):
        r = self._with(lambda p: p * k)
        r.cap = self.cap and self.cap * k
        return r

    def turn(self, degrees):
        a = np.radians(degrees)
        m = np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]])
        return self._with(lambda p: p @ m)

    def order(self, s):
        """Its places in the drawing anew: "x" from left to right, "y" from the top down, "out" from the middle outwards, a function of
        (x, y) whose values are spread over 0 .. 1, or the numbers themselves, one a corner."""
        r = Shape(self.xy, self.tri, None, self.to, self.cap, self.shade)
        r.s = _order(s, self.xy)
        return r

    def __add__(self, other):
        return join(self, other)


def _order(s, xy):
    x, y = xy[:, 0], xy[:, 1]
    if isinstance(s, str):
        c = (xy.min(0) + xy.max(0)) / 2
        v = dict(x=x, y=-y, out=np.hypot(x - c[0], y - c[1]))[s]
    elif callable(s):
        v = np.asarray(s(x, y), float)
    else:
        return np.clip(np.broadcast_to(np.asarray(s, float), len(xy)).copy(), 0, 1)
    lo, hi = v.min(), v.max()
    return (v - lo) / (hi - lo) if hi > lo else np.zeros(len(xy))


def join(*shapes, s="keep"):
    """Several shapes as one object. s: "keep" their own (all are drawn at once), "chain" one is drawn after the other, each for as long
    as it is large."""
    shapes = [q for p in shapes for q in (p if isinstance(p, (list, tuple)) else [p])]
    shapes = [p for p in shapes if len(p.tri)]
    size = np.array([np.hypot(*(p.xy.max(0) - p.xy.min(0))) for p in shapes])
    ends = np.concatenate([[0], np.cumsum(size) / max(size.sum(), 1e-9)])
    n = np.concatenate([[0], np.cumsum([len(p.xy) for p in shapes])])
    two, shaded = any(p.to is not None for p in shapes), any(p.shade is not None for p in shapes)
    return Shape(np.concatenate([p.xy for p in shapes]), np.concatenate([p.tri + k for p, k in zip(shapes, n)]),
                 np.concatenate([p.s if s == "keep" else ends[i] + (ends[i + 1] - ends[i]) * p.s for i, p in enumerate(shapes)]),
                 np.concatenate([p.xy if p.to is None else p.to for p in shapes]) if two else None, next((p.cap for p in shapes if p.cap), None),
                 np.concatenate([np.ones(len(p.xy)) if p.shade is None else p.shade for p in shapes]) if shaded else None)


def morph(a, b):
    """One shape that goes from a (key 0) to b (key 1): both of the same triangles, as a function called twice with as many points makes."""
    if a.tri.shape != b.tri.shape or (a.tri != b.tri).any():
        raise ValueError(f"morph: not the same triangles ({len(a.tri)} and {len(b.tri)})")
    return Shape(a.xy, a.tri, a.s, b.xy, a.cap, a.shade)


def fill(shape, s="x"):
    """A filled area: a shapely polygon or several, one ring of points, or a list of rings (a ring within a ring is a hole)."""
    if not isinstance(shape, (Polygon, MultiPolygon)):
        rings = [np.asarray(r, float) for r in ([shape] if np.ndim(shape[0][0]) == 0 else shape)]
        shape = _even_odd(rings)
    t = shapely.get_parts(shapely.constrained_delaunay_triangles(shapely.normalize(shape)))
    p = shapely.get_coordinates(t).reshape(-1, 4, 2)[:, :3].reshape(-1, 2)
    xy, tri = np.unique(p, axis=0, return_inverse=True)
    return Shape(xy, tri.reshape(-1, 3), _order(s, xy) if len(xy) else None)


def _even_odd(rings):
    g = Polygon()
    for r in sorted((Polygon(r) for r in rings), key=lambda q: -q.area):
        g = g.symmetric_difference(r if r.is_valid else r.buffer(0))
    return g


# ------------------------------------------------------------------ lettering
@lru_cache(None)
def _font(name):
    import uharfbuzz as hb
    from fontTools.ttLib import TTFont
    path = Path(name) if Path(name).exists() else FONTS / f"{name}.ttf"
    t = TTFont(path)
    return t, t.getGlyphSet(), hb.Font(hb.Face(hb.Blob.from_file_path(str(path)))), t["OS/2"].sCapHeight, t["head"].unitsPerEm


@lru_cache(None)
def _glyph(name, glyph):
    """A letter's area in the font's own units. Its curves are cut into chords that leave them by less than a seventh of a unit: a
    twentieth of a pixel in a letter two hundred high."""
    from fontTools.pens.basePen import BasePen

    class Pen(BasePen):
        def __init__(self, glyphs):
            super().__init__(glyphs)
            self.pieces = [[]]

        def _moveTo(self, p):
            self.pieces[-1].append([p])

        def _lineTo(self, p):
            self.pieces[-1][-1].append(p)

        def _qCurveToOne(self, b, c):
            a, b, c = np.array(self._getCurrentPoint(), float), np.array(b, float), np.array(c, float)
            n = max(1, int(np.ceil(np.sqrt(np.hypot(*(a - 2 * b + c)) / 4 / 0.14))))
            for t in np.arange(1, n + 1) / n:
                self.pieces[-1][-1].append(tuple(a * (1 - t) ** 2 + 2 * b * t * (1 - t) + c * t * t))

        def _curveToOne(self, b, c, d):
            a, b, c, d = (np.array(p, float) for p in (self._getCurrentPoint(), b, c, d))
            n = max(1, int(np.ceil(np.sqrt(max(np.hypot(*(a - 2 * b + c)), np.hypot(*(b - 2 * c + d))) * 0.75 / 0.14))))
            for t in np.arange(1, n + 1) / n:
                self.pieces[-1][-1].append(tuple(a * (1 - t) ** 3 + 3 * b * t * (1 - t) ** 2 + 3 * c * t * t * (1 - t) + d * t ** 3))

        def addComponent(self, name, m):   # (a mark and the letter under it are areas of their own: they may overlap)
            self.pieces.append([])
            super().addComponent(name, m)
            self.pieces.append([])

    pen = Pen(_font(name)[1])
    pen.glyphSet[glyph].draw(pen)
    area = Polygon()
    for piece in pen.pieces:
        rings = [np.array(r) for r in piece if len(r) > 2]
        signed = [0.5 * np.sum(r[:, 0] * np.roll(r[:, 1], -1) - np.roll(r[:, 0], -1) * r[:, 1]) for r in rings]
        g = Polygon()
        for k in np.argsort([-abs(a) for a in signed]):   # the largest is an outline, those that run the other way are holes
            r = Polygon(rings[k])
            r = r if r.is_valid else r.buffer(0)
            g = g.union(r) if signed[k] * signed[int(np.argmax(np.abs(signed)))] > 0 else g.difference(r)
        area = area.union(g)
    return fill(area) if not area.is_empty else None


def text(string, font=SANS, size=10.0, align="left", tracking=0.0, leading=2.0, features=None):
    """Lettering from a font's own outlines, kerned. font: SERIF, SANS, MONO, a file's name in assets/fonts or a path; size: the CAP
    HEIGHT in mm; tracking: added between letters, in ems; leading: from line to line ("\\n"), in cap heights; features:
    OpenType's, {"tnum": True}. The first line stands on y = 0; x = 0 is its ink's left edge, middle or right edge (align). s runs
    as one reads. The result's bounds are the ink's."""
    import uharfbuzz as hb
    t, _, shaper, cap, em = _font(font)
    k = size / cap
    lines = []
    for line in unicodedata.normalize("NFC", string).split("\n"):
        b = hb.Buffer()
        b.add_str(line)
        b.guess_segment_properties()
        b.language = "tr"
        hb.shape(shaper, b, {"kern": True, "liga": False, **(features or {})})
        x, parts = 0.0, []
        for info, pos in zip(b.glyph_infos, b.glyph_positions):
            if info.codepoint == 0:
                raise ValueError(f"{font} has no letter {line[info.cluster]!r} (U+{ord(line[info.cluster]):04X})")
            g = _glyph(font, t.getGlyphName(info.codepoint))
            if g is not None:
                parts.append(g.move(x + pos.x_offset, pos.y_offset))
            x += pos.x_advance + tracking * em * (pos.x_advance > 0)
        lines.append(join(parts).scale(k) if parts else None)
    out = []
    for i, p in enumerate(lines):
        if p is None:
            continue
        x0, _, x1, _ = p.bounds
        p = p.move(-dict(left=x0, center=(x0 + x1) / 2, right=x1)[align], -i * leading * size)
        out.append(p.order((i + p.order("x").s) / len(lines)))
    r = join(out)
    r.cap = size
    return r


# ------------------------------------------------------------------ lines and dots
def _steps(radius, angle, fine):
    return max(1, int(np.ceil(abs(angle) / (2 * np.arccos(max(1 - fine / max(radius, 1e-9), 0.0))))))


def ribbon(points, width, s=None, to=None, cap="round", closed=False, fine=0.01):
    """A line through the points, `width` broad (one number, or one a point). to: as many points again, the line at key 1. cap: "round" or
    "butt" ends; a corner sharper than 20 degrees is rounded, a gentler one is mitred. s: its places in the drawing, None: along
    its length from 0 to 1, a pair (from, to), or one a point. fine: how far a round may leave the circle (mm)."""
    keys = [np.asarray(points, float).reshape(-1, 2)] + ([] if to is None else [np.asarray(to, float).reshape(-1, 2)])
    if len(keys) == 2 and len(keys[0]) != len(keys[1]):
        raise ValueError("ribbon: `to` needs as many points")
    n = len(keys[0])
    half = np.broadcast_to(np.asarray(width, float) / 2, n).copy()
    s = None if s is None else np.asarray(s, float)
    length = sum(np.concatenate([[0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))]) for p in keys)
    if closed:
        length = np.append(length, length[-1] + sum(np.hypot(*(p[0] - p[-1])) for p in keys))
    along = length / max(length[-1], 1e-12)
    if s is not None:
        along = s[0] + (s[1] - s[0]) * along if len(s) == 2 and n != 2 else np.append(s, s[-1]) if closed else s
    stay = np.concatenate([[True], np.max([np.hypot(*np.diff(p, axis=0).T) for p in keys], axis=0) > 1e-9])
    keys, half, n = [p[stay] for p in keys], half[stay], int(stay.sum())
    along = np.append(along[:-1][stay], along[-1]) if closed else along[stay]
    if n < 2:
        raise ValueError("ribbon: fewer than two points")
    ways = []                                             # the way each stretch runs, in each key
    for p in keys:
        d = (np.roll(p, -1, 0) if closed else p[1:]) - (p if closed else p[:-1])
        q = np.hypot(*d.T)
        for i in range(len(d)):                           # (a stretch that is a point in one key keeps its neighbour's way)
            if q[i] < 1e-9:
                d[i], q[i] = (d[i - 1], q[i - 1]) if i and q[i - 1] > 1e-9 else (d[np.argmax(q > 1e-9)], q[np.argmax(q > 1e-9)])
        ways.append((d / q[:, None], q))
    out, places, tri = [[] for _ in keys], [], []

    def put(ps, at):
        for o, p in zip(out, ps):
            o.append(p)
        places.append(at)
        return len(places) - 1

    def left(d):
        return np.array([-d[1], d[0]])

    def fan(hub, i, a0, a1, at, first, last):             # from corner `first` round point i to corner `last`
        m = _steps(half[i], max(abs(b - a) for a, b in zip(a0, a1)), fine)
        prev = first
        for j in range(1, m + 1):
            f = j / m
            k = last if j == m else put([p[i] + half[i] * np.array([np.cos(a + (b - a) * f), np.sin(a + (b - a) * f)]) for p, a, b in zip(keys, a0, a1)], at)
            tri.append((hub, prev, k))
            prev = k

    def joint(i, at):                                     # -> the pair the stretch before ends with, the pair the next begins with
        turn, miter = [], []
        for d, q in ways:
            a, b = d[i - 1], d[i % len(d)]
            turn.append(np.arctan2(a[0] * b[1] - a[1] * b[0], a @ b))
            c = left(a) + left(b)
            c = c / max(np.hypot(*c), 1e-9)
            miter.append((c, min(1 / max(c @ left(b), 0.2), np.hypot(1, min(q[i - 1], q[i % len(q)]) / half[i]))))
        if max(map(abs, turn)) < 0.35 or len({t > 0 for t in turn}) > 1:
            pair = [put([p[i] + sign * half[i] * m * c for p, (c, m) in zip(keys, miter)], at) for sign in (1, -1)]
            return pair, pair
        side = 1 if turn[0] > 0 else -1                   # the inner side
        hub = put([p[i] + side * half[i] * m * c for p, (c, m) in zip(keys, miter)], at)
        ends = [[-side * left(d[j]) for d, _ in ways] for j in (i - 1, i % len(ways[0][0]))]
        e0, e1 = (put([p[i] + half[i] * v for p, v in zip(keys, e)], at) for e in ends)
        a0 = [np.arctan2(v[1], v[0]) for v in ends[0]]
        fan(hub, i, a0, [a + t for a, t in zip(a0, turn)], at, e0, e1)
        return ([hub, e0], [hub, e1]) if side > 0 else ([e0, hub], [e1, hub])

    def end(i, at, back):                                 # an open end: its two corners, round or not
        d = [w[0][0 if back else -1] for w in ways]
        l, r = (put([p[i] + sign * half[i] * left(v) for p, v in zip(keys, d)], at) for sign in (1, -1))
        if cap == "round":
            a = [np.arctan2(*(left(v)[::-1] * (1 if back else -1))) for v in d]
            fan(l if back else r, i, a, [v + np.pi for v in a], at, l if back else r, r if back else l)
        return [l, r]

    if closed:
        first_in, before = joint(0, along[0])
        seam = [put([o[k] for o in out], along[-1]) for k in first_in]   # (the seam's corners once more, where the drawing ends)
    else:
        before = end(0, along[0], True)
    for i in range(1, n + (1 if closed else 0)):
        after, nxt = (seam, None) if i == n else (end(i, along[i], False), None) if i == n - 1 and not closed else joint(i, along[i])
        tri += [(before[0], before[1], after[1]), (before[0], after[1], after[0])]
        before = nxt
    tri = [t for t in tri if len(set(t)) == 3]
    return Shape(np.array(out[0]), tri, places, np.array(out[1]) if to is not None else None)


def through(points, per=8):
    """A smooth line through points that are true themselves (a curve computed at steps): `per` stretches between two of them, by Akima's
    cubics, which do not swing past what the points say. Two sets of as many points stay two keys of one line."""
    from scipy.interpolate import Akima1DInterpolator
    p = np.asarray(points, float).reshape(-1, 2)
    t = np.arange(len(p))
    return Akima1DInterpolator(t, p, axis=0, method="makima")(np.linspace(0, len(p) - 1, (len(p) - 1) * per + 1))


def strokes(lines, width, s="chain", **kw):
    """Many lines as one drawing: one after the other ("chain"), or all at once ("keep")."""
    return join([ribbon(p, width, **kw) for p in lines], s=s)


def outline(shape, width, s="keep", **kw):
    """The line round an area (what fill() takes): `width` broad, half of it to either side."""
    if not isinstance(shape, (Polygon, MultiPolygon)):
        shape = _even_odd([np.asarray(r, float) for r in ([shape] if np.ndim(shape[0][0]) == 0 else shape)])
    rings = [np.asarray(r.coords)[:-1] for p in shapely.get_parts(shape) for r in (p.exterior, *p.interiors)]
    return join([ribbon(r, width, closed=True, **kw) for r in rings], s=s)


def dots(points, radius, s=None, to=None, sides=None, fine=0.01):
    """Round dots (radius: one number, or one a dot). s: None: they come one after the other, a number a dot, or as in Shape.order()."""
    p = np.asarray(points, float).reshape(-1, 2)
    r = np.broadcast_to(np.asarray(radius, float), len(p))
    q = None if to is None else np.asarray(to, float).reshape(-1, 2)
    at = np.arange(len(p)) / max(len(p) - 1, 1) if s is None else _order(s, p)
    if sides is None:
        sides = np.array([np.clip(2 * _steps(x, np.pi, fine), 8, 64) for x in r])
    sides = np.broadcast_to(sides, len(p)).astype(int)
    xy, two, tri, places, n = [], [], [], [], 0
    for m in np.unique(sides):
        i = np.flatnonzero(sides == m)
        a = (np.arange(m) + 0.5) * 2 * np.pi / m
        ring = np.stack([np.cos(a), np.sin(a)], 1) / np.sqrt(np.sinc(2 / m))   # (as large as the circle it stands for)
        xy.append((p[i][:, None] + r[i][:, None, None] * ring).reshape(-1, 2))
        if q is not None:
            two.append((q[i][:, None] + r[i][:, None, None] * ring).reshape(-1, 2))
        f = np.array([(0, k, k + 1) for k in range(1, m - 1)])
        tri.append((f[None] + n + m * np.arange(len(i))[:, None, None]).reshape(-1, 3))
        places.append(np.repeat(at[i], m))
        n += m * len(i)
    return Shape(np.concatenate(xy), np.concatenate(tri), np.concatenate(places), np.concatenate(two) if two else None)


def _light(gray):
    """A picture's light, 0 .. 1: from a file, or a 2-D array of what a screen shows (0 .. 1, the first row on top)."""
    if not isinstance(gray, np.ndarray):
        from PIL import Image
        gray = np.asarray(Image.open(gray).convert("L"), float) / 255.0
    return np.where(gray <= 0.04045, gray / 12.92, ((gray + 0.055) / 1.055) ** 2.4)


def photo(gray, width, cell=0.5, s="y"):
    """A photograph laid into the stone in one smooth tone, as a laser engraves it: the brighter, the denser the inlay. `width` in mm, its net
    `cell` mm fine: about a pixel where it is read. Calm in motion at any distance. Its middle is the plane's origin."""
    from scipy.ndimage import gaussian_filter, map_coordinates
    light = _light(gray)
    h, w = light.shape
    tall, mm = width * h / w, width / w
    light = gaussian_filter(light, 0.4 * cell / mm) if cell > mm else light
    nx, ny = max(2, int(round(width / cell)) + 1), max(2, int(round(tall / cell)) + 1)
    x, y = np.meshgrid(np.linspace(-width / 2, width / 2, nx), np.linspace(tall / 2, -tall / 2, ny))
    d = map_coordinates(light, [(tall / 2 - y) / mm - 0.5, (x + width / 2) / mm - 0.5], order=1, mode="nearest").reshape(-1)
    k = (np.arange(ny - 1)[:, None] * nx + np.arange(nx - 1)).reshape(-1)
    tri = np.concatenate([np.stack([k, k + nx, k + 1], 1), np.stack([k + 1, k + nx, k + nx + 1], 1)])
    tri = tri[d[tri].max(1) > 0.002]                      # (where it is black there is only the stone)
    use, tri = np.unique(tri, return_inverse=True)
    xy = np.stack([x.reshape(-1), y.reshape(-1)], 1)[use]
    return Shape(xy, tri.reshape(-1, 3), _order(s, xy), shade=d[use])


def halftone(gray, width, pitch, angle=45.0, least=0.03, most=0.96, s="y", fine=0.02):
    """A picture as dots of light, `width` mm broad, its dots `pitch` apart on a square net turned by `angle`: the brighter, the larger, so
    that a dot's area is the picture's light there. gray: a file, or a 2-D array (0 .. 1 as a screen shows it, the first row on top).
    Dots under `least` of a cell are left out, `most` is where they grow no further. Its middle is the plane's origin.
    While the eye moves, dots less than 4 or 5 pixels apart on the picture shimmer against its pixels, however well each is drawn: a
    picture read from further off is photo()'s."""
    from scipy.ndimage import gaussian_filter, map_coordinates
    light = _light(gray)
    h, w = light.shape
    mm = width / w
    light = gaussian_filter(light, 0.42 * pitch / mm)
    tall, a = h * mm, np.radians(angle)
    m = int(np.hypot(width, tall) / pitch) + 2
    i, j = np.meshgrid(np.arange(-m, m + 1), np.arange(-m, m + 1))
    x, y = (i * np.cos(a) - j * np.sin(a)) * pitch, (i * np.sin(a) + j * np.cos(a)) * pitch
    k = (np.abs(x) < width / 2) & (np.abs(y) < tall / 2)
    p = np.stack([x[k], y[k]], 1)
    f = map_coordinates(light, [(tall / 2 - p[:, 1]) / mm - 0.5, (p[:, 0] + width / 2) / mm - 0.5], order=1, mode="nearest")
    k = f > least
    r = pitch * np.sqrt(np.minimum(f[k], most) / np.pi)
    return dots(p[k], np.minimum(r, pitch / 2), s=s, fine=fine)


# ------------------------------------------------------------------ places in the hall
def frame(origin, right=(1, 0, 0), up=(0, 1, 0)):
    """A plane in the hall: its origin, the way its x runs and the way its y runs (made square to it). It is seen from where right x up
    points to."""
    r = np.asarray(right, float) / np.linalg.norm(right)
    u = np.asarray(up, float) - r * (np.asarray(up, float) @ r)
    u = u / np.linalg.norm(u)
    return np.column_stack([r, u, np.cross(r, u), origin]).reshape(-1).tolist()


def shift(at, x=0.0, y=0.0, z=0.0, turn=0.0):
    """A place moved within its own plane (z: out of it) and turned there, degrees."""
    m, a = np.asarray(at, float).reshape(3, 4), np.radians(turn)
    q = np.array([[np.cos(a), -np.sin(a), 0, x], [np.sin(a), np.cos(a), 0, y], [0, 0, 1, z], [0, 0, 0, 1]])
    return (m @ q).reshape(-1).tolist()


TOP, WIDE, DEEP = 1000.0, 430.0, 330.0                    # the plinth (stage.py): its top, its size along x and z; edges broken by 2.5


def face(name, x=0.0, y=0.0, lift=0.3, turn=0.0):
    """An upright face of the plinth as a page, seen from outside: "front" (+z, 430 wide), "right" (+x, the drive end's, 330), "back",
    "left". Its origin is the middle of the top edge, so y runs down into the negative; the shape stands `lift` before the
    stone, moved by x, y."""
    o, r = dict(front=((0, TOP, DEEP / 2), (1, 0, 0)), right=((WIDE / 2, TOP, 0), (0, 0, -1)),
                back=((0, TOP, -DEEP / 2), (-1, 0, 0)), left=((-WIDE / 2, TOP, 0), (0, 0, 1)))[name]
    return shift(frame(o, r), x, y, lift, turn)


def on_motor(at):
    """A place given in the hall as the motor usually lies in it, in the motor's own space (z along the axis to the drive end), for an
    object with space="motor", which then goes wherever the motor goes."""
    m = np.asarray(at, float).reshape(3, 4)
    return np.stack([-m[2], m[1] - [0, 0, 0, 1150.0], m[0]]).reshape(-1).tolist()


# ------------------------------------------------------------------ the file
def obj(id, shape, at, color=PALE, light=0.3, lit=1.0, soft=0.02, space="world", sides=1):
    """An object of the words file. color: see linear(); light: its own light as a share of full (the lamps give the rest, lit times); soft:
    the rim of what `reveal` has drawn, in s; space: "world", "bench" (it sinks with the plinth) or "motor" (see on_motor()); sides:
    2 for a thing that is seen from behind too. The later in the file lies over the earlier in the same plane."""
    if space not in ("world", "bench", "motor"):
        raise ValueError(f"{id}: space {space!r}")
    return dict(id=id, shape=shape, at=list(map(float, at)), color=linear(color), light=float(light), lit=float(lit), soft=float(soft), space=space, sides=int(sides))


def save(path, objects):
    """Writes the words file (MWRD 1: a JSON head, then every object's positions, places in the drawing, density if it has one, and triangles)."""
    heads, blob, seen = [], [], set()
    at = 0
    for o in objects:
        p = o["shape"]
        m = np.asarray(o["at"], float).reshape(3, 4)
        if o["id"] in seen:
            raise ValueError(f"two objects named {o['id']!r}")
        if not len(p.tri) or p.tri.min() < 0 or p.tri.max() >= len(p.xy) or not np.isfinite(p.xy).all():
            raise ValueError(f"{o['id']}: an empty or a broken shape")
        if np.abs(m[:, :3].T @ m[:, :3] - np.eye(3)).max() > 1e-4 or np.linalg.det(m[:, :3]) < 0:
            raise ValueError(f"{o['id']}: its place is not rigid")
        seen.add(o["id"])
        keys = [p.xy] if p.to is None else [p.xy, p.to]
        b = b"".join([*(np.asarray(q, "<f4").tobytes() for q in (*keys, p.s, *([] if p.shade is None else [p.shade]))), np.asarray(p.tri, "<u4").tobytes()])
        heads.append({"id": o["id"], "in": o["space"], "place": o["at"], "color": o["color"], "light": o["light"], "lit": o["lit"], "soft": o["soft"],
                      "sides": o["sides"], "keys": len(keys), "shaded": int(p.shade is not None), "verts": len(p.xy), "tris": len(p.tri), "at": at, "bounds": list(map(float, p.bounds)), "cap": p.cap})
        blob.append(b)
        at += len(b)
    head = json.dumps({"objects": heads}, ensure_ascii=False).encode("utf-8")
    Path(path).write_bytes(b"MWRD" + struct.pack("<II", 1, len(head)) + head + b"".join(blob))
    return dict(objects=len(heads), triangles=sum(h["tris"] for h in heads), bytes=12 + len(head) + at)


def load(path):
    """The file's objects back, as obj() gives them."""
    b = Path(path).read_bytes()
    assert b[:4] == b"MWRD"
    n = struct.unpack_from("<II", b, 4)[1]
    out = []
    for h in json.loads(b[12:12 + n].decode("utf-8"))["objects"]:
        o = 12 + n + h["at"]
        keys = [np.frombuffer(b, "<f4", 2 * h["verts"], o + 8 * h["verts"] * k).reshape(-1, 2) for k in range(h["keys"])]
        o += 8 * h["verts"] * h["keys"]
        rows = [np.frombuffer(b, "<f4", h["verts"], o + 4 * h["verts"] * k) for k in range(1 + h.get("shaded", 0))]
        p = Shape(keys[0], np.frombuffer(b, "<u4", 3 * h["tris"], o + 4 * h["verts"] * len(rows)).reshape(-1, 3), rows[0], keys[1] if len(keys) > 1 else None, h["cap"],
                  rows[1] if len(rows) > 1 else None)
        out.append(dict(id=h["id"], shape=p, at=h["place"], color=h["color"], light=h["light"], lit=h["lit"], soft=h["soft"], space=h["in"], sides=h["sides"]))
    return out


def sheet(path, objects, page, box, scale=4.0, ground="#08090A", now=None):
    """A flat proof of a page without the card: everything that lies in `page` (a place), `box` (x0, y0, x1, y1 there, mm) at `scale` pixels a
    mm. now: {id: {"show", "reveal", "key"}} as a track would say it. For composing; the light and the stone are the engine's."""
    from PIL import Image, ImageDraw
    m, over = np.asarray(page, float).reshape(3, 4), 4
    x0, y0, x1, y1 = box
    size = (int(round((x1 - x0) * scale)), int(round((y1 - y0) * scale)))
    out = np.ones((size[1], size[0], 3)) * linear(ground)
    for o in objects:
        t, a, p = (now or {}).get(o["id"], {}), np.asarray(o["at"], float).reshape(3, 4), o["shape"]
        show, reveal, key = t.get("show", 1.0), t.get("reveal", 1.0), t.get("key", 0.0)
        xy = p.xy if p.to is None else p.xy + (p.to - p.xy) * key
        w = (np.column_stack([xy, np.zeros(len(xy)), np.ones(len(xy))]) @ a.T - m[:, 3]) @ m[:, :3]
        if show <= 0 or reveal <= 0 or np.abs(w[:, 2]).max() > 2:
            continue
        q = np.column_stack([(w[:, 0] - x0) * scale * over, (y1 - w[:, 1]) * scale * over])
        im = Image.new("L", (size[0] * over, size[1] * over))
        g = ImageDraw.Draw(im)
        soft = max(o["soft"], 1e-4)
        f = np.clip((reveal * (1 + soft) - p.s[p.tri].mean(1)) / soft, 0, 1) if reveal < 1 else np.ones(len(p.tri))
        f = f * f * (3 - 2 * f) * (1.0 if p.shade is None else p.shade[p.tri].mean(1))
        for t3, v in zip(p.tri, f):
            if v > 0:
                g.polygon([tuple(c) for c in q[t3]], fill=int(round(255 * v)))
        c = np.asarray(im, float).reshape(size[1], over, size[0], over).mean((1, 3))[..., None] / 255 * show
        out = out * (1 - c) + np.asarray(o["color"]) * c
    v = np.clip(out, 0, 1)
    Image.fromarray((np.where(v <= 0.0031308, 12.92 * v, 1.055 * v ** (1 / 2.4) - 0.055) * 255 + 0.5).astype(np.uint8)).save(path)
