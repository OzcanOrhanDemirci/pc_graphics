"""Scene "motor": the 2D outlines of the laminations, the one place their shape is written.

The field solver, the rotor's stress analysis, the stacks, the single sheets and the magnets are all made from the
polygons below. Millimetres, degrees, the machine's own coordinates (dims.py): x to the right, y up, angles from +x
counter-clockwise seen from the drive end (+z).

Where things are
  * Stator: slot k is centred at dims.slot_angle(k) = k * 7.5 degrees (slot 0 on +x), the teeth half a slot further.
  * Rotor: at rotor angle 0 the d axis of pole j points to j * 45 degrees, so pole 0 looks along +x. Even poles are
    north (their magnets push flux outwards), odd poles south. The q axis is 22.5 degrees further. A pack k of the
    stepped skew is this same sheet turned by dims.SKEW[k] about the machine axis.

What is there to call (shapely polygons; tol = the largest chord error of a sampled arc)
  stator_sheet(tol)   the stator sheet, one polygon: outer edge with its grooves, the bore opened by the 48 slots
  rotor_sheet(tol)    the rotor sheet: outer edge, bore, 16 magnet pockets, 8 lightening holes, the index nick
  magnets()           16 dicts, two a pole: polygon (a plain rectangle), centre, angle, dir (unit vector), pole, side
  slot(k, tol)        the empty space of slot k from the bore to its bottom
  pocket(j, side)     one magnet pocket (magnet seat and the flux barriers at its two ends)
  pole_parts(tol)     the same rotor shapes of pole 0 only, for the solvers

The rotor is ours to choose, its numbers are in ROTOR. How they were chosen: field.py (torque, ripple), stress.py (the
bridges and the post at 1.2 x 18,000 rpm); docs/motor/dogrulama.json holds the checks of both.
"""
from functools import lru_cache
from math import acos, asin, atan2, ceil, cos, degrees, hypot, pi, radians, sin, sqrt

import numpy as np
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

try:
    import dims as D
except ImportError:                      # imported as a package from elsewhere
    from . import dims as D

TOL = 0.002                              # chord error of a sampled arc, mm

# ------------------------------------------------------------------------------------------------ the rotor's numbers
# Pole coordinates: X along the pole's d axis (radially outwards), Y towards the rotation. The two magnets stand as a V
# that opens to the air gap. The leg's centre line leaves the d axis at X = apex and rises by `tilt` over the tangent.
ROTOR = dict(
    mag_w=17.0,          # magnet's width, along the leg
    mag_t=5.6,           # its thickness, the way it is magnetised
    mag_edge=0.5,        # its broken edges (drawn by whoever makes the solid; the polygon stays a rectangle)
    tilt=27.0,           # degrees between the leg and the tangent: the V is 180 - 2 * 27 = 126 degrees wide
    apex=55.4,           # X where the two centre lines would meet
    mag_s=3.8,           # from there along the leg to the magnet's inner end
    glue=0.10,           # adhesive on each broad face: the pocket is 0.2 thicker than the magnet
    end_play=0.15,       # between the magnet's outer end and the shoulder that holds it
    shoulder=1.7,        # height of the shoulder in the pocket's inner wall: the spin pushes the magnet against it
    step_w=1.4,          # the shoulder's top, along the leg
    relief_r=0.45,       # round relief at the shoulder's foot, so that the magnet's edge stands free
    post=2.2,            # the centre post between the two pockets: carries the pole piece in tension
    bridge=1.2,          # the outer bridges under the air gap: thickness of steel left at the rim
    bar_phi0=14.6,       # the bridge begins here, degrees from the d axis: the edge of the pole piece
    bar_phi1=18.8,       # and ends here: the barrier's far wall (the q axis is at 22.5)
    bar_r=2.40,          # radius of the outer barrier's round head (the bridge's ends)
    post_r=1.60,         # corner radii of the inner barrier (the post's ends)
    edge_r=0.35,         # the sheet's own outward corners inside a pocket (the shoulder)
    hole_ri=32.5,        # lightening hole on every q axis: its inner and outer arcs
    hole_ro=46.0,
    hole_web=11.0,       # width of the parallel spoke left between two holes, on the d axis
    hole_r=3.2,          # its corner radii
    nick_r=1.0,          # index nick in the first hole's inner edge, off its middle: shows pole 0 and a sheet laid face down
    nick_off=2.5,        # degrees off the hole's middle
)

# ------------------------------------------------------------------------------------- the stator's outer edge
# Six shallow round-bottomed grooves for the laser welds that hold the 500 sheets together. A bead stays under the outer
# diameter, so it never touches the sleeve the core is shrunk into; 6 x 3.2 mm is under 3 % of the fit's circumference.
# They stand behind teeth, where the yoke has the tooth's root to spare. 60 degrees is eight slots: every sixth of the
# strip's sheets can be laid turned by 60 degrees, which evens out the strip's thickness (the same sheet still fits).
# A smaller V beside the first one tells the turn when the stack is built.
STATOR = dict(
    weld_grooves=6,
    weld_angle0=3.75,    # degrees, behind the tooth between slot 0 and slot 1
    weld_w=3.2,
    weld_depth=1.0,
    weld_edge_r=0.3,
    mark_angle=7.5,      # the V mark, behind slot 1
    mark_w=1.6,
    mark_depth=0.6,
)


# ------------------------------------------------------------------------------------------------------------- arcs
def _steps(r, sweep, tol):
    """How many chords an arc of radius r (mm) and `sweep` (radians) needs."""
    return max(1, int(ceil(abs(sweep) / (2 * acos(max(1 - tol / max(r, 1e-9), -1.0))))))


def _arc(c, r, a0, a1, tol=TOL):
    """Points of an arc, degrees, ends included."""
    a = np.radians(np.linspace(a0, a1, _steps(r, radians(a1 - a0), tol) + 1))
    return np.stack([c[0] + r * np.cos(a), c[1] + r * np.sin(a)], 1)


def _circle(r, tol=TOL, c=(0.0, 0.0), start=0.0):
    return Polygon(_arc(c, r, start, start + 360.0, tol)[:-1])


def _wedge(r0, r1, a0, a1, tol=TOL):
    """A piece of a ring between two angles."""
    outer = _arc((0, 0), r1, a0, a1, tol)
    inner = _arc((0, 0), r0, a1, a0, tol) if r0 > 0 else np.zeros((1, 2))
    return Polygon(np.concatenate([outer, inner]))


def _qs(r, tol):
    return max(4, _steps(r, pi / 2, tol))


def _round_out(p, r, tol):
    """Rounds a polygon's convex corners to radius r."""
    q = _qs(r, tol)
    return p.buffer(-r, quad_segs=q).buffer(r, quad_segs=q)


def _round_in(p, r, tol):
    """Rounds a polygon's concave corners to radius r."""
    q = _qs(r, tol)
    return p.buffer(r, quad_segs=q).buffer(-r, quad_segs=q)


def _clean(p, eps=2e-5):
    """Drops the points the rounding leaves on straight edges; exterior counter-clockwise."""
    return orient(p.simplify(eps), 1.0)


def _turn(p, deg):
    return affinity.rotate(p, deg, origin=(0, 0)) if deg else p


# ----------------------------------------------------------------------------------------------------------- the stator
@lru_cache(maxsize=8)
def _slot0(tol=TOL, bore_margin=0.0):
    """Slot 0's space, centred on +x: the opening at the bore, the two sloping lips, the parallel part, R corners."""
    rb = D.STATOR_ID / 2
    x1 = rb + D.SLOT_LIP
    h, w = D.SLOT_OPEN_W / 2, D.SLOT_W / 2
    body = Polygon([(x1, -h), (D.SLOT_TOP_R, -w), (D.SLOT_BOTTOM_R, -w), (D.SLOT_BOTTOM_R, w), (D.SLOT_TOP_R, w), (x1, h)])
    # only the two bottom corners carry the slot's radius; the lips' corners are the die's own small ones
    bottom = _round_out(box(D.SLOT_TOP_R + 2, -w, D.SLOT_BOTTOM_R, w), D.SLOT_CORNER_R, tol)
    body = unary_union([Polygon([(x1, -h), (D.SLOT_TOP_R, -w), (D.SLOT_BOTTOM_R - 3, -w), (D.SLOT_BOTTOM_R - 3, w),
                                 (D.SLOT_TOP_R, w), (x1, h)]), bottom])
    mouth = box(rb - 1.0, -h, x1 + 1e-6, h)
    p = unary_union([body, mouth])
    return _clean(p.difference(_circle(rb - bore_margin, tol, start=0.0)))


def slot(k, tol=TOL):
    """The empty space of slot k: from the bore circle to the slot's bottom."""
    return _turn(_slot0(tol), D.slot_angle(k))


def _weld_groove(tol):
    """One groove at angle 0, as the shape cut out of the sheet: a circle's segment with softened edges."""
    s = STATOR
    R = D.STATOR_OD / 2
    d, w = s["weld_depth"], s["weld_w"]
    sag = R - (R * R - w * w / 4) ** 0.5
    depth = d - sag                                   # from the groove's edges to its bottom
    r = (w * w / 4 + depth * depth) / (2 * depth)
    c = _circle(r, tol, c=(R - d + r, 0.0))
    return c.intersection(box(R - d - 1, -w, R + 1, w))


@lru_cache(maxsize=4)
def stator_sheet(tol=TOL):
    s = STATOR
    R = D.STATOR_OD / 2
    ring = Polygon(_circle(R, tol).exterior.coords, [_circle(D.STATOR_ID / 2, tol).exterior.coords])
    cuts = []
    # a slot is cut a little past the bore circle so that no sliver of the sampled bore stays in its mouth
    wide = _slot0(tol, bore_margin=0.2)
    cuts += [_turn(wide, D.slot_angle(k)) for k in range(D.SLOTS)]
    g = _weld_groove(tol)
    cuts += [_turn(g, s["weld_angle0"] + i * 360.0 / s["weld_grooves"]) for i in range(s["weld_grooves"])]
    m = s["mark_w"] / 2
    mark = Polygon([(R - s["mark_depth"], 0.0), (R + 0.05, -m), (R + 0.05, m)])
    cuts.append(_turn(mark, s["mark_angle"]))
    p = ring.difference(unary_union(cuts))
    assert p.geom_type == "Polygon", p.geom_type
    return _clean(p)


# ------------------------------------------------------------------------------------------------------------ the rotor
def _leg(s, n, side=1):
    """Pole coordinates of a point given along the leg (s, from the V's apex) and across it (n, towards the air gap)."""
    a = radians(ROTOR["tilt"])
    x = ROTOR["apex"] + s * sin(a) + n * cos(a)
    y = s * cos(a) - n * sin(a)
    return x, side * y


def _leg_poly(sn):
    return Polygon([_leg(*p) for p in sn])


def _pocket0(tol):
    """The pocket on the +Y side of pole 0: the magnet's seat, a barrier at each end, the shoulder and its relief."""
    r = ROTOR
    Ro = D.ROTOR_OD / 2
    s0, s1 = r["mag_s"], r["mag_s"] + r["mag_w"]
    e0, e1 = s0 - r["end_play"], s1 + r["end_play"]
    nt = r["mag_t"] / 2 + r["glue"]                    # half the seat's thickness
    nb = -nt + r["shoulder"]                           # the outer barrier's inner wall: the shoulder's top
    seat = _leg_poly([(e0, -nt), (e1, -nt), (e1, nt), (e0, nt)])

    # the barrier at the rim: a drop, from the magnet's end to a round head under the bridge between bar_phi0 and bar_phi1.
    # The rounder the head, the more the bridge thickens towards its two ends, where the pole piece bends it
    rb = Ro - r["bridge"]
    p0, p1, rh = radians(r["bar_phi0"]), radians(r["bar_phi1"]), r["bar_r"]
    d = min(asin(rh / (rb - rh)), 0.5 * (p1 - p0))
    rh = (rb - rh) * sin(d) if d < asin(rh / (rb - rh)) else rh
    head = [Point((rb - rh) * cos(t), (rb - rh) * sin(t)).buffer(rh, quad_segs=_qs(rh, tol)) for t in (p0 + d, p1 - d)]
    # the magnet's stop is a solid step: its face at the magnet's end, its top step_w long, its flank tangent to the head
    lip, top = np.array(_leg(e1 + r["step_w"], nb)), _leg(e1, nt)
    c = np.array([(rb - rh) * cos(p1 - d), (rb - rh) * sin(p1 - d)]) - lip
    turn = atan2(c[1], c[0]) + asin(min(rh / hypot(*c), 1.0))
    foot = lip + sqrt(max(c @ c - rh * rh, 0.0)) * np.array([cos(turn), sin(turn)])
    far = [tuple(foot + 9.0 * np.array([-sin(radians(r["tilt"])) - 1.0, 0.6])), _leg(e1, -nt - 9.0)]
    drop = unary_union([unary_union([*head, LineString([_leg(e1, nb), top])]).convex_hull,
                        _leg_poly([(e1 - 1, nb), (e1 + r["step_w"], nb), (e1, nt), (e1 - 1, nt)]), Polygon([lip, foot, top])])
    drop = drop.difference(Polygon([_leg(e1, nb), tuple(lip), tuple(foot), *far]))
    outer = unary_union([drop, *head, unary_union(head).convex_hull])

    # the barrier at the post: its wall is parallel to the d axis, half the post away from it. No shoulder here: the
    # spin pushes the magnet outwards, and a relief at the post's foot would sit where the sheet is stressed most
    inner = _leg_poly([(e0 + 4, -nt), (e0 + 4, nt), (e0 - 30, nt), (e0 - 30, -nt)])
    inner = inner.intersection(box(0, r["post"] / 2, 200, 100))
    inner = _round_out(inner, r["post_r"], tol)

    p = unary_union([seat, outer, inner])
    # the relief where the seat's inner wall meets the shoulder
    k = r["relief_r"]
    p = unary_union([p, Point(_leg(e1 - 0.35 * k, -nt + 0.35 * k)).buffer(k, quad_segs=_qs(k, tol))])
    p = _round_in(p, r["edge_r"], tol)
    assert p.geom_type == "Polygon", p.geom_type
    return _clean(p)


@lru_cache(maxsize=8)
def _pocket_pair(tol):
    a = _pocket0(tol)
    return a, orient(affinity.scale(a, 1, -1, origin=(0, 0)), 1.0)


def pocket(j, side=1, tol=TOL):
    """The pocket of pole j on its +Y (side=1) or -Y (side=-1) half."""
    return _turn(_pocket_pair(tol)[0 if side > 0 else 1], j * 360.0 / D.POLES)


@lru_cache(maxsize=8)
def _hole0(tol):
    """The lightening hole on the q axis at 22.5 degrees: two arcs, two sides parallel to the neighbouring d axes."""
    r = ROTOR
    half = 180.0 / D.POLES
    ring = _wedge(r["hole_ri"], r["hole_ro"], half - 40, half + 40, tol)
    w = r["hole_web"] / 2
    lo = box(-5, w, 200, 200)                                  # beyond the spoke of the d axis at 0 degrees
    hi = _turn(box(-5, -200, 200, -w), 2 * half)               # and before the spoke of the d axis at 45 degrees
    return _clean(_round_out(ring.intersection(lo).intersection(hi), r["hole_r"], tol))


def _nick(tol):
    r = ROTOR
    a = radians(180.0 / D.POLES + r["nick_off"])
    return Point(r["hole_ri"] * cos(a), r["hole_ri"] * sin(a)).buffer(r["nick_r"], quad_segs=_qs(r["nick_r"], tol))


def lightening_hole(j, tol=TOL):
    """The hole on the q axis between poles j and j + 1; hole 0 carries the index nick."""
    h = _hole0(tol)
    if j % D.POLES == 0:
        h = _clean(_round_in(unary_union([h, _nick(tol)]), 0.3, tol))
    return _turn(h, j * 360.0 / D.POLES)


@lru_cache(maxsize=4)
def rotor_sheet(tol=TOL):
    ring = Polygon(_circle(D.ROTOR_OD / 2, tol).exterior.coords, [_circle(D.ROTOR_ID / 2, tol).exterior.coords])
    cuts = [pocket(j, s, tol) for j in range(D.POLES) for s in (1, -1)] + [lightening_hole(j, tol) for j in range(D.POLES)]
    p = orient(ring.difference(unary_union(cuts)), 1.0)
    assert p.geom_type == "Polygon" and len(p.interiors) == 1 + 3 * D.POLES, (p.geom_type, len(p.interiors))
    return p


def _magnet(j, side):
    r = ROTOR
    s0, s1, t = r["mag_s"], r["mag_s"] + r["mag_w"], r["mag_t"] / 2
    pts = np.array([_leg(s0, -t, side), _leg(s1, -t, side), _leg(s1, t, side), _leg(s0, t, side)])
    c = np.array(_leg((s0 + s1) / 2, 0.0, side))
    a = radians(r["tilt"])
    d = np.array([cos(a), -side * sin(a)])                     # out of the pole piece's side, for a north pole
    w = radians(j * 360.0 / D.POLES)
    R = np.array([[cos(w), -sin(w)], [sin(w), cos(w)]])
    d = R @ d * (1 if j % 2 == 0 else -1)
    leg = R @ np.array([sin(a), side * cos(a)])
    return dict(pole=j, side=side, polygon=orient(Polygon(pts @ R.T), 1.0), centre=tuple(R @ c),
                angle=degrees(atan2(leg[1], leg[0])), dir=tuple(d), width=r["mag_w"], thickness=r["mag_t"],
                edge=r["mag_edge"])


def magnets():
    """All 16 magnets of one sheet plane. `angle` is the direction of the magnet's width (from the V's apex outwards),
    `dir` the unit vector it is magnetised along, `side` +1 the half towards the rotation, -1 the other."""
    return [_magnet(j, s) for j in range(D.POLES) for s in (1, -1)]


def pole_parts(tol=TOL):
    """Pole 0's shapes for the solvers: its two pockets, its two magnets, the holes on its two q axes."""
    a, b = _pocket_pair(tol)
    h = _hole0(tol)
    return dict(pockets=[a, b], magnets=[_magnet(0, 1), _magnet(0, -1)],
                holes=[h, _turn(h, -360.0 / D.POLES)], half_angle=180.0 / D.POLES)


# -------------------------------------------------------------------------------------------------------------- checks
def report():
    """The numbers an engineer would measure on the first sheet out of the die."""
    r = ROTOR
    st, ro = stator_sheet(), rotor_sheet()
    full = 2 * pi / D.SLOTS
    a, _ = _pocket_pair(TOL)
    rim = LineString(_circle(D.ROTOR_OD / 2, 1e-5).exterior.coords)
    pts = np.array(a.exterior.coords)
    mags = magnets()
    seat_ok = all(pocket(m["pole"], m["side"]).contains(m["polygon"]) for m in mags)
    hole = _hole0(TOL)
    out = dict(
        stator_area_mm2=st.area, rotor_area_mm2=ro.area,
        stator_mass_kg=st.area * D.STACK_L * D.STACK_FACTOR * 7.60e-6,
        rotor_mass_kg=ro.area * D.STACK_L * D.STACK_FACTOR * 7.60e-6,
        magnet_mass_kg=sum(m["polygon"].area for m in mags) * D.STACK_L * 7.55e-6,
        tooth_at_bore_mm=D.STATOR_ID / 2 * full - D.SLOT_OPEN_W,
        tooth_narrowest_mm=2 * (D.SLOT_TOP_R * sin(full / 2) - D.SLOT_W / 2 * cos(full / 2)),
        yoke_mm=D.STATOR_OD / 2 - D.SLOT_BOTTOM_R,
        bridge_mm=D.ROTOR_OD / 2 - float(np.hypot(*pts.T).max()),
        bridge_by_distance_mm=rim.distance(a),
        post_mm=2 * float(pts[:, 1].min()),
        pocket_to_hole_mm=a.distance(hole),
        hole_to_bore_mm=float(np.hypot(*np.array(hole.exterior.coords).T).min()) - D.ROTOR_ID / 2,
        pocket_far_angle_deg=float(np.degrees(np.arctan2(pts[:, 1], pts[:, 0])).max()),
        magnets_inside_their_pockets=seat_ok, points=(len(st.exterior.coords) + len(st.interiors[0].coords)
                                                      if st.interiors else len(st.exterior.coords),
                                                      len(ro.exterior.coords) + sum(len(i.coords) for i in ro.interiors)))
    return out


def draw(path, tol=TOL):
    """A picture of the sheets, for the eye."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import PathPatch
    from matplotlib.path import Path as MP

    def patch(p, **kw):
        rings = [p.exterior, *p.interiors]
        v = np.concatenate([np.asarray(q.coords) for q in rings])
        c = np.concatenate([[MP.MOVETO] + [MP.LINETO] * (len(q.coords) - 2) + [MP.CLOSEPOLY] for q in rings])
        return PathPatch(MP(v, c), **kw)

    fig, ax = plt.subplots(1, 2, figsize=(22, 11))
    for a in ax:
        a.add_patch(patch(stator_sheet(tol), fc="#aab4c0", ec="k", lw=0.5))
        a.add_patch(patch(rotor_sheet(tol), fc="#c3ccd6", ec="k", lw=0.5))
        for m in magnets():
            a.add_patch(patch(m["polygon"], fc="#7a4a4a" if m["pole"] % 2 == 0 else "#4a5a7a", ec="k", lw=0.4))
            c, d = np.array(m["centre"]), np.array(m["dir"])
            a.annotate("", c + 2.4 * d, c - 2.4 * d, arrowprops=dict(arrowstyle="->", color="w", lw=1.2))
        a.set_aspect("equal")
    ax[0].set_xlim(-112, 112), ax[0].set_ylim(-112, 112)
    ax[1].set_xlim(28, 100), ax[1].set_ylim(-26, 46)
    fig.tight_layout()
    fig.savefig(path, dpi=100)
    plt.close(fig)


if __name__ == "__main__":
    import sys
    for k, v in report().items():
        print(f"{k:32s} {v if isinstance(v, (bool, tuple)) else round(v, 4)}")
    if len(sys.argv) > 1:
        draw(sys.argv[1])
        print("drawn", sys.argv[1])
