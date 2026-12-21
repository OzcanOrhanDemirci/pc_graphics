"""Scene "motor": what is bought in.

    bearing_de_*    6207 (steel balls): _outer, _inner, _ball (9), _cage, _seal
    bearing_nde_*   6206 hybrid (silicon nitride balls), likewise
    bolt_de, bolt_nde, lock_screw, resolver_screw, bolt_resolver, bolt_terminal, dowel_de
    resolver_rotor, resolver_stator
    wave_spring, seal_de, oring_*
    coolant_port, hv_gland, hv_cable, terminal_block, terminal_nut, phase_link, link_bolt, lv_connector

Run alone: python tools/motor/bought.py [part ...]

Dimensions that a standard fixes are named in the metadata as such; where a maker would choose (cage, raceway radii,
winding of the resolver) the numbers are ours and say so. Where the holes are comes from interfaces.json (castings.py).
"""
import json
import sys
from math import acos, asin, atan, atan2, ceil, cos, degrees, hypot, pi, radians, sin, sqrt, tan

import manifold3d as mf
import numpy as np

import dims as D
from cores import comma, num
from machined import (CALC, OURS, RHO_ALU, RHO_STEEL, STD, C, Finish, R, Shape, bar, divisions, edge_break, emit, fillet_levels,
                      helicoid, nut_load, orient, outline, overlap, sink, solid, tapped, turn)
from pmesh import (BLACK_OXIDE, CAST, CERAMIC, COATED, COPPER, CUT_EDGE, DRILLED, ESTEEL, GEN, GROUND, HV_ORANGE, MOULDED,
                   PA66_GF, PAINT_YELLOW, PLAIN, PLATED, POLISHED, PPS, ROLLED_THREAD, RUBBER_BLACK, RUBBER_GREEN, SHEET_FACE,
                   SHEET_STACK, STAINLESS, STEEL, STEEL_BEARING, TIN, TURNED, WIRE, ZINC_FLAKE, Part, rot_z)


def interfaces():
    f = GEN / "interfaces.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


# ================================================================================================ the bearings
# ISO 15 gives d, D, B and the corners; the rest is a maker's: shoulders and recesses as catalogues list them for these
# sizes (d1 46.9 / 40.4, D2 62.7 / 54.1), raceway radii 0.515 and 0.525 of the ball, clearance C3 of ISO 5753-1.
BEAR = dict(
    de=dict(D.BEARING_DE, d1=46.94, D2=62.69, c3=(0.015, 0.033), ball=STEEL_BEARING, open=+1),
    nde=dict(D.BEARING_NDE, d1=40.36, D2=54.06, c3=(0.013, 0.028), ball=CERAMIC, open=-1))
FI, FO = 0.515, 0.525


def bearing_numbers(side):
    b = dict(BEAR[side])
    g = sum(b["c3"]) / 2
    b.update(clear=g, zc=0.5 * (b["z0"] + b["z1"]), rp=b["pcd"] / 2, rb=b["ball_d"] / 2)
    b["gi"], b["go"] = b["rp"] - b["rb"] - g / 4, b["rp"] + b["rb"] + g / 4      # groove bottoms
    b["ri"], b["ro"] = FI * b["ball_d"], FO * b["ball_d"]
    h = b["d1"] / 2 - b["gi"]
    b["si"], b["so"], b["h"] = b["d1"] / 2, b["go"] - h, h                          # shoulders
    return b


def conrad(side):
    """Can the balls go in? The inner ring is pushed aside until its shoulder touches the outer ring's: the crescent must
    let one ball through between the shoulders, and all of them must find room side by side in the grooves."""
    b = bearing_numbers(side)
    e = b["so"] - b["si"]                               # how far the ring can be pushed
    mouth = 2 * e                                       # widest gap between the two shoulders
    # a ball's centre lies inside the circle ro_ about the outer ring and outside ri_ about the pushed inner ring
    ro_, ri_ = b["go"] - b["rb"], b["gi"] + b["rb"]
    x = (ro_ ** 2 - ri_ ** 2 - e * e) / (2 * e)          # where the two circles cross (inner ring's centre at -e)
    room = 2 * degrees(acos(max(-1.0, min(1.0, x / ro_))))
    step = 2 * degrees(asin(b["rb"] / ro_))
    need = (b["balls"] - 1) * step
    # the assembly angle bearing designers use as the limit (Rao and Tiwari, Mech. Mach. Theory 42, 2007, 233-250)
    Dd, dd, Db = b["D"], b["d"], b["ball_d"]
    T = Dd - dd - 2 * Db
    u, v, w = (Dd - dd) / 2 - 0.75 * T, Dd / 2 - T / 4 - Db, dd / 2 + T / 4
    phi0 = 360 - 2 * degrees(acos((u * u + v * v - w * w) / (2 * u * v)))
    zmax = phi0 / (2 * degrees(asin(Db / b["pcd"]))) + 1
    return dict(mouth=mouth, ball=b["ball_d"], room=room, need=need, most=int(room / step) + 1, phi0=phi0, z_by_phi0=zmax,
                ok=mouth > b["ball_d"] and room > need and zmax >= b["balls"])


def letters(text, size, weight="bold"):
    """The text as shapely polygons, its cap height `size`, centred on the origin."""
    from matplotlib.font_manager import FontProperties
    from matplotlib.textpath import TextPath
    from shapely import affinity
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    path = TextPath((0, 0), text, size=size / 0.73, prop=FontProperties(family="DejaVu Sans", weight=weight))
    rings = [Polygon(q) for q in path.to_polygons() if len(q) > 3]
    out = None
    for r in rings:                                     # outlines minus their holes: even-odd
        r = r.buffer(0)
        out = r if out is None else out.symmetric_difference(r)
    x0, y0, x1, y1 = out.bounds
    return affinity.translate(unary_union(out), -(x0 + x1) / 2, -(y0 + y1) / 2)


def slab(part, poly, z0, z1, f_side, f_top, f_bottom):
    """A shapely polygon with sharp corners between two heights, as a solid."""
    from cores import sheet_solid
    tmp = Part("_")
    tmp.faces = [None] * 3
    sheet_solid(tmp, poly, z0, z1, lambda x, y: np.zeros(len(x), int), 1, 2)
    V, N, _, T, TF = tmp.arrays()
    return solid(V, N, T, np.array([f_side, f_top, f_bottom])[TF])


def ring_text(part, text, size, r, z, up, start, depth, faces, spacing=1.0):
    """Marks round a side face, cut `depth` deep: letters follow the circle r. up: +1 when read from +z."""
    from shapely import affinity
    f_side, f_floor = faces
    tools = []
    pitch = size * 0.92 * spacing / r
    for i, ch in enumerate(text):
        if ch == " ":
            continue
        g = letters(ch, size)
        geoms = getattr(g, "geoms", [g])
        a = degrees(start) - up * degrees(pitch) * i
        for q in geoms:
            m = slab(part, q, 0.0, 1.0 + depth, f_side, f_floor, f_floor)
            # local x along the reading direction, y outwards, z out of the material
            m = m.translate((0, r, -depth))
            if up < 0:
                m = m.rotate((0.0, 180.0, 0.0))
            tools.append(m.translate((0, 0, 0)).rotate((0, 0, a - 90)).translate((0, 0, z)))
    return tools


def bearing_rings(side):
    b = bearing_numbers(side)
    z0, z1, zc = b["z0"], b["z1"], b["zc"]
    names = dict(de=("6207", "tahrik tarafı", "drive end"), nde=("6206", "karşı taraf", "non-drive end"))[side]
    G = Finish(STEEL_BEARING, GROUND, 0.0, 0.25, 3.0)
    S = Finish(STEEL_BEARING, GROUND, 0.0, 0.4, 4.0)
    H = Finish(STEEL_BEARING, TURNED, 0.06, 0.4, 0.8)
    L = Finish(STEEL_BEARING, POLISHED)
    m = 288
    out = {}
    # inner ring: side faces, bore, shoulders, raceway
    p = Part(f"bearing_{side}_inner", tr=f"Rulman {names[0]}, iç bilezik ({names[1]})", en=f"Bearing {names[0]}, inner ring ({names[2]})")
    rc = b["r"]
    ri = b["d"] / 2
    ca = b["ri"]                                        # raceway radius, its centre at gi + ri
    gc = b["gi"] + ca
    half = sqrt(max(ca * ca - (gc - b["si"]) ** 2, 0))   # half the raceway's width at the shoulder
    t = np.linspace(-asin(half / ca), asin(half / ca), 41)
    race = np.stack([gc - ca * np.cos(t), zc - ca * np.sin(t)], 1)
    rn = np.stack([np.cos(t), np.sin(t)], 1)
    c = [(b["si"], z1, C(0.35), H), (b["si"], zc + half, None, None)]
    up_ = outline([(ri, z1, R(rc), S), (b["si"], z1, C(0.35), H), (b["si"], zc + half, None, None)], closed=False)
    lo_ = outline([(b["si"], zc - half, None, H), (b["si"], z0, C(0.35), S), (ri, z0, R(rc), G), (ri, z1, R(rc), S), (b["si"] - 1, z1, None, None)], closed=False)
    # one closed loop: shoulder (+z) down to the raceway, raceway, shoulder (-z), side face, bore, side face
    pcs = outline([(b["si"], z1, C(0.35), H), (b["si"], zc + half, None, L), (b["si"], zc - half, None, H), (b["si"], z0, C(0.35), S),
                   (ri, z0, R(rc), G), (ri, z1, R(rc), S)])
    pcs = [q for q in pcs if q[2] is not L] + [(race, rn, L, (0.0, -1.0))]
    race[0], race[-1] = (b["si"], zc + half), (b["si"], zc - half)
    out["inner"] = (p, turn(p, pcs, m))
    # outer ring: outside, side faces, recesses for the shields, shoulders, raceway
    p = Part(f"bearing_{side}_outer", tr=f"Rulman {names[0]}, dış bilezik ({names[1]})", en=f"Bearing {names[0]}, outer ring ({names[2]})")
    Ro, so, D2 = b["D"] / 2, b["so"], b["D2"] / 2
    co = b["ro"]
    gc = b["go"] - co
    half = sqrt(max(co * co - (so - gc) ** 2, 0))
    t = np.linspace(-asin(half / co), asin(half / co), 41)
    race = np.stack([gc + co * np.cos(t), zc + co * np.sin(t)], 1)
    rn = np.stack([-np.cos(t), -np.sin(t)], 1)
    race[0], race[-1] = (so, zc - half), (so, zc + half)
    lip, gd, gw = 0.75, 0.55, 0.75                      # the shield's groove: its lip, depth, width
    top = [(D2, z1, C(0.25), S)]
    c = [(Ro, z1, R(rc), G), (Ro, z0, R(rc), S), (D2, z0, C(0.25), H), (D2, z0 + lip, None, H), (D2 + gd, z0 + lip + 0.15, R(0.12), H),
         (D2 + gd, z0 + lip + gw, R(0.12), H), (so, z0 + lip + gw, C(0.25), H), (so, zc - half, None, L), (so, zc + half, None, H),
         (so, z1 - lip - gw, C(0.25), H), (D2 + gd, z1 - lip - gw, R(0.12), H), (D2 + gd, z1 - lip - 0.15, R(0.12), H), (D2, z1 - lip, None, H), (D2, z1, C(0.25), S)]
    pcs = outline(c)
    pcs = [q for q in pcs if q[2] is not L] + [(race, rn, L, (0.0, 1.0))]
    body = turn(p, pcs, m)
    # laser marking on the side that is seen: size and clearance class
    f_side, f_ink = p.face(STEEL_BEARING, PLAIN), p.face(BLACK_OXIDE, COATED, params=(0.02,))
    zf, up = (z1, 1) if b["open"] > 0 else (z0, -1)
    rt = 0.5 * (Ro - rc + D2)
    text = names[0] + " C3"
    for a in (100.0, 280.0):
        body = mf.Manifold.batch_boolean([body, *ring_text(p, text, 1.9, rt, zf, up, radians(a), 0.012, (f_side, f_ink))], mf.OpType.Subtract)
    out["outer"] = (p, body)
    return b, out


def sphere(part, r, f, sub=5):
    """A ball about the origin from a subdivided icosahedron."""
    import trimesh
    s = trimesh.creation.icosphere(subdivisions=sub, radius=1.0)
    n = np.asarray(s.vertices, float)
    n /= np.linalg.norm(n, axis=1, keepdims=True)
    return solid(n * r, n, np.asarray(s.faces), np.full(len(s.faces), f))


def cage(side):
    """A snap-in crown: a ring on the closed side, a pocket over each ball, two prongs that reach past its middle."""
    b = bearing_numbers(side)
    n, rp, rb, zc = b["balls"], b["rp"], b["rb"], b["zc"]
    back = -b["open"]                                   # the ring of the crown lies on the shielded side
    names = dict(de=("6207", "tahrik tarafı", "drive end"), nde=("6206", "karşı taraf", "non-drive end"))[side]
    p = Part(f"bearing_{side}_cage", tr=f"Rulman {names[0]}, kafes", en=f"Bearing {names[0]}, cage")
    M = Finish(PA66_GF, MOULDED, 0.25, 3.0)
    fm = M.on(p)
    pocket = rb + 0.14                                   # 0.28 of play on the ball's diameter
    r0, r1 = b["si"] + 0.20 * (b["so"] - b["si"]), b["so"] - 0.20 * (b["so"] - b["si"])
    tip, ring = 0.40 * rb, 0.5 * b["B"] - 1.75          # the prongs' height over the balls' middle, the crown's back
    m = 288
    prof = [(r1, tip, R(0.35), M), (r1, -ring, R(0.5), M), (r0, -ring, R(0.5), M), (r0, tip, R(0.35), M)]
    body = turn(p, outline(prof), m)
    ball = sphere(p, pocket, fm, 5)
    tools = []
    top = tip + 0.001
    for k in range(n):
        a = 360.0 / n * k
        tools.append(ball.translate((rp, 0, 0)).rotate((0, 0, a)))
        for Rc in (r0, r1):                              # the pocket's rims on the inner and the outer side, broken
            zm = sqrt(pocket ** 2 - (Rc - rp) ** 2)
            pt = acos(max(-1.0, -(tip - 0.30) / zm))
            q = np.linspace(-pt, pt, 73)
            z = -zm * np.cos(q)
            ph = np.sign(q) * np.arccos(np.clip((Rc ** 2 + rp ** 2 - pocket ** 2 + z * z) / (2 * Rc * rp), -1, 1))
            P = np.stack([Rc * np.cos(ph), Rc * np.sin(ph), z], 1)
            sg = 1.0 if Rc > rp else -1.0
            n1 = np.stack([np.cos(ph), np.sin(ph), 0 * ph], 1) * sg
            n2 = (np.array([rp, 0, 0]) - P) / pocket
            tools.append(edge_break(P, n1, n2, 0.18, fm).rotate((0, 0, a)))
        # the slot between the prongs of two neighbours
        gap = 2 * pi * rp / n - 2 * pocket               # the web on the pitch circle at the balls' middle
        w = gap / 2 - 1.05                               # leaves prongs a millimetre thick there
        deep = -0.30 * rb
        shp = Shape.rounded([(r0 - 2, -w), (r1 + 2, -w), (r1 + 2, w), (r0 - 2, w)], 0.4)
        # sunk along z, with a round bottom across: a slot whose floor is a half round of radius w
        prism = slot_prism(r0 - 2, r1 + 2, w, deep, tip + 2, fm)
        tools.append(prism.rotate((0, 0, a + 180.0 / n)))
    body = mf.Manifold.batch_boolean([body, *tools], mf.OpType.Subtract)
    if back > 0:
        body = body.rotate((180.0, 0, 0))
    body = body.translate((0, 0, zc))
    # keep the balls' angle: ball 0 stands at angle 0 on both ends (a turn about x maps the pockets onto themselves)
    return p, body


def slot_prism(x0, x1, w, z_floor, z_top, f):
    """A slot along x of half width w: straight sides, a half-round floor whose lowest line is z_floor."""
    t = np.linspace(0, pi, 25)
    yz = np.concatenate([[[w, z_top]], np.stack([w * np.cos(t), z_floor + w - w * np.sin(t)], 1), [[-w, z_top]]])
    nn = np.concatenate([[[1.0, 0]], np.stack([np.cos(t), -np.sin(t)], 1), [[-1.0, 0]]])
    k = len(yz)
    VV, NN, TT, base = [], [], [], 0
    i = np.arange(k - 1)
    V = np.concatenate([np.c_[np.full(k, x), yz] for x in (x0, x1)])
    N = np.concatenate([np.c_[np.zeros(k), nn]] * 2)
    T = np.concatenate([np.stack([i, i + 1, i + 1 + k], 1), np.stack([i, i + 1 + k, i + k], 1)])
    VV.append(V), NN.append(N), TT.append(orient(V, N, T))
    base = 2 * k
    V = np.array([[x0, w, z_top], [x1, w, z_top], [x1, -w, z_top], [x0, -w, z_top]])
    N = np.tile([0, 0, 1.0], (4, 1))
    VV.append(V), NN.append(N), TT.append(orient(V, N, np.array([[0, 1, 2], [0, 2, 3]])) + base)
    base += 4
    tri = np.asarray(mf.triangulate([yz[::-1]]), np.int64)
    tri = k - 1 - tri
    for x, sg in ((x0, -1.0), (x1, 1.0)):
        V, N = np.c_[np.full(k, x), yz], np.tile([sg, 0, 0], (k, 1))
        VV.append(V), NN.append(N), TT.append(orient(V, N, tri) + base)
        base += k
    T = np.concatenate(TT)
    return solid(np.concatenate(VV), np.concatenate(NN), T, np.full(len(T), f))


def shield(side):
    """The non-contact steel shield on the rotor's side; the outer side is left open so that the balls are seen."""
    b = bearing_numbers(side)
    names = dict(de=("6207", "tahrik tarafı", "drive end"), nde=("6206", "karşı taraf", "non-drive end"))[side]
    p = Part(f"bearing_{side}_seal", tr=f"Rulman {names[0]}, sac kapak", en=f"Bearing {names[0]}, shield")
    s = -b["open"]                                       # which side it closes
    zf = b["z1"] if s > 0 else b["z0"]
    t = 0.40
    D2, d1 = b["D2"] / 2, b["d1"] / 2
    S = Finish(STAINLESS, PLATED, 0.2)
    E = Finish(STAINLESS, CUT_EDGE, t, 1.0)
    # middle line from the rim crimped into the ring's groove to the gap over the inner ring: (r, depth below the face)
    r_in = d1 + 0.18
    a = [(D2 + 0.32, 1.12), (D2 - 0.45, 1.12), (D2 - 0.95, 1.12 - 0.30), (0.55 * D2 + 0.45 * d1, 0.82), (r_in + 1.6, 0.82), (r_in + 1.1, 1.12), (r_in, 1.12)]
    up = [(r, zf - s * (h - t / 2)) for r, h in a]
    dn = [(r, zf - s * (h + t / 2)) for r, h in a]
    rr = [None, R(0.5), R(0.5), None, R(0.5), R(0.5), None]
    if s > 0:                                            # outside on the left of the walk: down the rim, inwards below
        loop = [(*up[0], C(0.08), E)] + [(*q, c, S) for q, c in zip(dn, [C(0.08)] + rr[1:-1] + [C(0.08)])]
        loop[-1] = (*dn[-1], C(0.08), E)
        loop += [(*q, c, S) for q, c in list(zip(up, rr))[:0:-1]]
        loop[len(dn) + 1] = (*up[-1], C(0.08), S)
    else:
        loop = [(*dn[0], C(0.08), E)] + [(*q, c, S) for q, c in zip(up, [C(0.08)] + rr[1:-1] + [C(0.08)])]
        loop[-1] = (*up[-1], C(0.08), E)
        loop += [(*q, c, S) for q, c in list(zip(dn, rr))[:0:-1]]
        loop[len(up) + 1] = (*dn[-1], C(0.08), S)
    return p, turn(p, outline(loop), 288)


def bearing(side):
    b, rings = bearing_rings(side)
    q = conrad(side)
    de = side == "de"
    n = b["balls"]
    w = (D.MAX_RPM * 2 * pi / 60)
    ndm = D.MAX_RPM * b["pcd"] / 1e6
    # speed of the balls' set (outer ring still, contact angle left out): f = n/2 (1 - Dw/dm)
    fc = 0.5 * (1 - b["ball_d"] / b["pcd"]) * D.MAX_RPM
    m_ball = 4 / 3 * pi * (b["rb"] / 10) ** 3 * (3.23 if not de else 7.81)
    Fc = m_ball / 1000 * b["pcd"] / 2000 * (fc * 2 * pi / 60) ** 2
    which = dict(tr="tahrik tarafı" if de else "karşı taraf", en="drive end" if de else "non-drive end")
    openside = dict(tr=f"Modelde dış yüzdeki kapak takılmadı ({'+z' if b['open'] > 0 else '−z'} yanı), bilyalar görünsün diye; gerçek rulmanda iki yüz de kapalıdır.",
                    en=f"In the model the shield on the outer side ({'+z' if b['open'] > 0 else '-z'}) is left off so that the balls are seen; the real bearing is shielded on both sides.")
    base = [num("Ana ölçüler", "Boundary dimensions", f"{b['d']:g} × {b['D']:g} × {b['B']:g} mm", STD, "ISO 15"),
            num("Radyal boşluk C3", "Radial clearance C3", f"{b['c3'][0] * 1000:.0f}–{b['c3'][1] * 1000:.0f} µm", STD, "ISO 5753-1")]
    speed = num("Hız katsayısı n·dm", "Speed factor n·dm", f"{ndm:.2f} million mm/min".replace("million", "million"), CALC, f"18 000 dev/dk × {b['pcd']:g} mm".replace(".", ","), f"18 000 rpm × {b['pcd']:g} mm")
    speed["value"]["tr"] = comma(f"{ndm:.2f} milyon mm/dk")
    con = [num("Bilyaların yan yana kapladığı açı", "Angle the balls take side by side", f"{q['need']:.1f}°", CALC, f"{n} bilya, iç bilezik kenara çekili", f"{n} balls, inner ring pushed aside"),
           num("Montajda bulunan açı", "Angle there is when assembling", f"{q['room']:.1f}°", CALC, "omuzlar birbirine değene kadar çekilmiş bilezik", "ring pushed aside until the shoulders touch"),
           num("Omuzlar arasında açılan ağız", "Mouth opened between the shoulders", f"{q['mouth']:.2f} mm", CALC, comma(f"bilya {b['ball_d']} mm"), f"ball {b['ball_d']} mm")]
    kg = "bearings"
    out = {}
    p, body = rings["inner"]
    emit(p, body)
    v = p.volume()
    p.save(group=kg, density=7.81, mass_g=round(v * 7.81e-3, 2), material=dict(tr="100Cr6, 60 HRC", en="100Cr6, 60 HRC"),
           process=dict(tr="Sertleştirilir, taşlanır; yuvarlanma yolu honlanır", en="Hardened and ground; the raceway is honed"),
           fit=dict(tr=f"Mile sıkı geçme, {b['d']:g} k5; omza kadar preslenir", en=f"Interference fit on the shaft, {b['d']:g} k5; pressed up to the shoulder"),
           note=dict(tr=("Mille birlikte döner." if de else "Mille birlikte döner; bilyaları seramik olduğu için invertörün mile bindirdiği gerilim buradan akım geçiremez."),
                     en=("Turns with the shaft." if de else "Turns with the shaft; its balls are ceramic, so the voltage the inverter puts on the shaft finds no way through here.")),
           data=base + [num("Yuvarlanma yolu yarıçapı", "Raceway radius", f"{b['ri']:.2f} mm", OURS, "bilya çapının 0,515'i", "0.515 of the ball's diameter"), speed], open_side=openside)
    out["inner"] = (p, body)
    p, body = rings["outer"]
    emit(p, body)
    p.save(group=kg, density=7.81, mass_g=round(p.volume() * 7.81e-3, 2), material=dict(tr="100Cr6, 60 HRC", en="100Cr6, 60 HRC"),
           process=dict(tr="Sertleştirilir, taşlanır; yuvarlanma yolu honlanır", en="Hardened and ground; the raceway is honed"),
           fit=dict(tr=f"Kapakta kayar geçme, Ø{b['D']:g} H7: mil ısınıp uzayınca eksenel kayabilir" if not de else f"Kapakta kayar geçme, Ø{b['D']:g} H7; kapağın omzuna dayanır",
                    en=f"Slides in the shield, {b['D']:g} H7: it can move along the axis as the shaft warms and grows" if not de else f"Slides into the shield, {b['D']:g} H7; bears on the shield's shoulder"),
           note=dict(tr=(f"İç bilezik kenara çekilince {n} bilya aradan sığar, sonra çepeçevre dağıtılıp kafesle tutulur. Onuncusu sığmaz."),
                     en=(f"With the inner ring pushed aside the {n} balls just go in; then they are spread round and held apart by the cage. A tenth would not fit.")),
           data=base + con, open_side=openside)
    out["outer"] = (p, body)
    p = Part(f"bearing_{side}_ball", tr=("Çelik bilya" if de else "Seramik bilya") + f" ({which['tr']})", en=("Steel ball" if de else "Ceramic ball") + f" ({which['en']})")
    f = p.face(b["ball"], POLISHED)
    body = sphere(p, b["rb"], f, 5)
    emit(p, body)
    places = [[1, 0, 0, b["rp"] * cos(2 * pi * k / n), 0, 1, 0, b["rp"] * sin(2 * pi * k / n), 0, 0, 1, b["zc"]] for k in range(n)]
    rho = 7.81 if de else 3.23
    p.save(instances=places, group=kg, density=rho, mass_g=round(p.volume() * rho * 1e-3, 3),
           material=dict(tr="100Cr6", en="100Cr6") if de else dict(tr="Silisyum nitrür (Si₃N₄)", en="Silicon nitride (Si₃N₄)"),
           process=dict(tr="Taşlanır, leplenir; G10 sınıfı", en="Ground and lapped, grade G10"),
           fit=dict(tr=f"{n} bilya, {b['pcd']:g} mm bölüm çapında", en=f"{n} balls on a {b['pcd']:g} mm pitch circle"),
           note=dict(tr="Çelik bilyalar yükü taşır; bu uçtaki rulman eksenel olarak sabittir." if de else "Çelikten yüzde 60 hafif ve yalıtkandır: yüksek hızda dış bileziğe daha az yüklenir, yatak akımını keser.",
                     en="Steel balls carry the load; the bearing at this end is the fixed one along the axis." if de else "Sixty per cent lighter than steel and an insulator: it presses less on the outer ring at speed and stops the bearing current."),
           data=[num("Çap", "Diameter", f"{b['ball_d']} mm", STD, "ISO 3290-1 (7/16 inç)" if de else "ISO 3290-2 (3/8 inç)", "ISO 3290-1 (7/16 in)" if de else "ISO 3290-2 (3/8 in)"),
                 num("Bilya takımının hızı", "Speed of the ball set", f"{round(fc, -1):.0f} rpm", CALC, "n/2 × (1 − Dw/dm)"),
                 num("Bir bilyanın merkezkaç kuvveti", "Centrifugal force of one ball", f"{Fc:.0f} N", CALC, f"{m_ball:.2f} g".replace(".", ","), f"{m_ball:.2f} g")])
    out["ball"] = (p, body)
    p, body = cage(side)
    emit(p, body)
    p.save(group=kg, density=1.32, mass_g=round(p.volume() * 1.32e-3, 2), material=dict(tr="PA66-GF25", en="PA66-GF25"),
           process=dict(tr="Enjeksiyonla kalıplanır, bilyaların üstüne yandan bastırılıp oturtulur", en="Injection moulded, pressed over the balls from one side"),
           fit=dict(tr="Bilyalar üzerinde yüzer; cepte çapta 0,28 mm oyun (varsayım)", en="Rides on the balls; 0.28 mm of play on the diameter in a pocket (assumption)"),
           note=dict(tr=f"Bilyaları eşit aralıkta tutar. Perçinli çelik kafes bu hızda ({comma(f'{ndm:.2f}')} milyon mm/dk) çok ısınır, bu yüzden hafif ve kendinden kaygan bir plastik taç kullanılır.",
                     en=f"Keeps the balls evenly apart. A riveted steel cage would run too hot at this speed ({ndm:.2f} million mm/min), hence a light, slippery plastic crown."),
           data=[speed, num("Cep oyunu", "Play in a pocket", "0.28 mm", OURS)])
    out["cage"] = (p, body)
    p, body = shield(side)
    emit(p, body)
    p.save(group=kg, density=7.85, mass_g=round(p.volume() * 7.85e-3, 2), material=dict(tr="Çelik sac, 0,4 mm", en="Sheet steel, 0.4 mm"),
           process=dict(tr="Sacdan çekilir, kenarı dış bileziğin kanalına kıvrılır", en="Drawn from sheet, its rim crimped into the outer ring's groove"),
           fit=dict(tr="Dış bilezikte sabit; iç bileziğe değmez, arada 0,18 mm açıklık (varsayım)", en="Fixed in the outer ring; does not touch the inner one, 0.18 mm gap (assumption)"),
           note=dict(tr="Gresi içeride, tozu dışarıda tutar. Değmediği için bu hızda ısınmaz.", en="Keeps the grease in and dust out. It touches nothing, so it does not heat up at this speed."),
           data=[num("İç bilezikle açıklık", "Gap to the inner ring", "0.18 mm", OURS)], open_side=openside)
    out["seal"] = (p, body)
    return out, q


def report_bearing(side, gaps=False):
    out, q = bearing(side)
    print(f"bearing_{side}: Conrad: mouth {q['mouth']:.2f} > ball {q['ball']}; room {q['room']:.1f} deg, needed {q['need']:.1f}; at most {q['most']} balls; "
          f"published assembly angle {q['phi0']:.1f} deg allows Z <= {q['z_by_phi0']:.2f}; {'fits' if q['ok'] else 'DOES NOT FIT'}")
    b = bearing_numbers(side)
    balls = mf.Manifold.batch_boolean([out["ball"][1].translate((b["rp"] * cos(2 * pi * k / 9), b["rp"] * sin(2 * pi * k / 9), b["zc"])) for k in range(9)], mf.OpType.Add)
    S = {k: v[1] for k, v in out.items()}
    S["ball"] = balls
    ks = list(S)
    for i, a in enumerate(ks):
        for c in ks[i + 1:]:
            v = (S[a] ^ S[c]).volume()
            if gaps or v > 1e-6:                         # min_gap is slow: only when asked (python bought.py bearing_de --gaps)
                g = S[a].min_gap(S[c], 3.0) if v < 1e-6 else -1
                print(f"   {a:6s} - {c:6s} shared {v:8.4f} mm3   gap {g:.3f} mm" + ("" if g < 3 else " or more"))
    for k, (p, m) in out.items():
        i = p.check()
        print(f"   {p.id:20s} {i['triangles']:7d} tri inverted {i['inverted']}  {i['volume_mm3'] / 1000:.3f} cm3")


# ================================================================================================ screws
def runout_cutter(part, d, P, z_end, z_run, m, face, right_hand=True):
    """The thread's cutter for a screw standing on -z: from beyond its end z_end up to z_run, where the groove runs out
    over two pitches as a rolled thread's does."""
    rod = helicoid(d, P, z_end - 3 * P, z_run + 4 * P, m, face, right_hand=right_hand)
    ri, ro = d / 2 - 0.80 * P, d / 2 + 2 * P
    up = 2.0 * P
    c = [(ro, z_run, None, face), (ro, z_end - 1.0, None, face), (ri, z_end - 1.0, None, face), (ri, z_run - up, None, face), (d / 2 + 0.02, z_run, None, face)]
    return turn(part, outline(c), m) - rod


# hexagon flange bolts, small series (EN 1662): s, flange diameter, head height, flange rim, seat diameter
FLANGE_BOLT = {5: dict(s=8.0, dc=11.4, k=5.8, c=1.0, P=0.8, dw=9.4), 6: dict(s=8.0, dc=13.6, k=6.6, c=1.1, P=1.0, dw=11.6), 8: dict(s=10.0, dc=17.0, k=8.1, c=1.2, P=1.25, dw=14.9)}


def bolt_head(part, q, Z, m, grow=0.0):
    """Flange and hexagon of a flange bolt as one solid, all its surfaces moved out by `grow` (the paint's film)."""
    s, rf, k, g = q["s"] + 2 * grow, q["dc"] / 2 + grow, q["k"] + grow, grow
    fz = Z.on(part)
    base = q["s"] / 2 - 0.5
    slope = tan(radians(24))
    top = q["c"] + (q["dc"] / 2 - base) * slope + g / cos(radians(24))
    rim = q["c"] + g / cos(radians(24)) - g * slope
    c = [(base, top, None, Z), (rf, rim, R(0.45), Z), (rf, 0.25, R(0.25), Z), (q["dw"] / 2, 0.0, None, Z), (0.0, 0.0, None, None), (0.0, top, None, Z)]
    flange = turn(part, outline(c), m)
    hexr = s / 2 / cos(pi / 6)
    ang = np.radians(np.arange(6) * 60 + 30)
    hexa = Shape.rounded(np.stack([hexr * np.cos(ang), hexr * np.sin(ang)], 1), 0.35 + g)
    prism = sink(hexa, [(0.0, k + 1, fz), (0.0, 0.3, fz)], fz)
    rc = q["s"] / 2 - 0.05
    dome = turn(part, outline([(rc, k, R(0.25), Z), (rc + 3.0, k - 3.0 * tan(radians(27)), None, Z), (rc + 3.0, 0.2, None, Z), (0.0, 0.2, None, None), (0.0, k - 0.45, None, Z),
                               (rc - 1.35, k - 0.45, R(0.3), Z), (rc - 0.9, k, R(0.2), Z)]), m)
    return flange + (prism ^ dome)


def flange_bolt(pid, d, L, tr, en, mark="10.9", thread_from=None, stripe=True, body=ZINC_FLAKE):
    """A hexagon flange bolt, its seat at z = 0, its shank down to -L, with the class on its head and the inspector's
    paint stripe across head and flange."""
    q = FLANGE_BOLT[d]
    p = Part(pid, tr=tr, en=en)
    Z = Finish(body, COATED, 0.05)
    fz = Z.on(p)
    th = p.face(body, ROLLED_THREAD, params=(1.0,))
    P, k = q["P"], q["k"]
    m = 96
    rs = d / 2 - 0.06
    zr = -(thread_from if thread_from is not None else 1.6)
    shank = turn(p, outline([(rs, 0.3, None, Z), (rs, -L, C(0.75 * P), Z), (0.0, -L, None, None), (0.0, 0.3, None, Z)]), m)
    neck = turn(p, outline([(rs + 0.45, 0.3, None, Z), (rs + 0.45, 0.0, None, Z), (rs, -0.45, None, Z), (rs - 1.0, -0.45, None, Z), (rs - 1.0, 0.3, None, Z)]), m)
    solid_ = bolt_head(p, q, Z, m) + shank + neck
    solid_ = solid_ - runout_cutter(p, float(d), P, -L, zr, m, th)
    if mark:
        g = letters(mark, 1.9 if d >= 8 else 1.45)
        for poly in getattr(g, "geoms", [g]):
            solid_ = solid_ + slab(p, poly, k - 0.6, k - 0.27, fz, fz, fz)
    if stripe:
        solid_ = solid_ + paint(p, q, m)
    emit(p, solid_)
    return p, solid_, q


def paint(p, q, m):
    """The torque stripe: a film brushed from the head's dish over one flat to the flange's rim. It is the head itself
    grown by the film's thickness, cut to a ragged strip."""
    Y = Finish(PAINT_YELLOW, COATED, 0.2)
    f = Y.on(p)
    rng = np.random.default_rng(3)
    x = np.linspace(q["s"] / 2 - 2.3, q["dc"] / 2 + 0.4, 70)
    wob = lambda: sum(a * np.sin(x * w + rng.uniform(0, 6.3)) for a, w in ((0.10, 1.9), (0.06, 4.3), (0.035, 9.1)))
    end = np.sqrt(np.clip((x - x[0]) / 0.9, 0, 1))
    hi, lo = (0.95 + wob()) * end + 0.03, -(0.90 + wob()) * end - 0.03
    from shapely.geometry import Polygon
    strip = Polygon(np.concatenate([np.stack([x, lo], 1), np.stack([x, hi], 1)[::-1]])).buffer(0.08, 6).buffer(-0.04, 6)
    return bolt_head(p, q, Y, m, grow=0.045) ^ slab(p, strip, 0.45, q["k"] + 1, f, f, f)


def stand(point, outward, turn_deg=0.0):
    """The 3x4 matrix that puts a screw modelled on z (head up, seat at z = 0) onto a seat: +z goes to `outward`."""
    o = np.asarray(outward, float) / np.linalg.norm(outward)
    ref = np.array([0, 1.0, 0]) if abs(o[1]) < 0.9 else np.array([0, 0, 1.0])
    x = ref - o * (ref @ o)                             # local x (the stripe's side) looks up, or along the axis
    x /= np.linalg.norm(x)
    y = np.cross(o, x)
    c, s = cos(radians(turn_deg)), sin(radians(turn_deg))
    X, Y = c * x + s * y, -s * x + c * y
    M = np.c_[X, Y, o, np.asarray(point, float)]
    return M.reshape(-1).tolist()


def turned_by_hand(n, seed, stripe_to=0.0, spread=22.0):
    """Angles a row of tightened screws ends at: any sixth of a turn, the paint always brushed from about one side."""
    rng = np.random.default_rng(seed)
    return stripe_to + rng.uniform(-spread, spread, n)


def bolt_numbers(d, P, T, mu, dk):
    """Preload of a screw tightened to T Nm (VDI 2230: pitch and friction in thread and under the head), N."""
    d2 = d - 0.6495 * P
    return 1000 * T / (0.159 * P + 0.577 * d2 * mu + dk / 2 * mu)


def shield_bolts(side):
    I = interfaces().get("housing", {}).get("shield_bolts", {}).get(side)
    sg = 1 if side == "de" else -1
    if I:
        pts, seat, grip = I["points"], I["head_seat_z"], I["grip"]
    else:
        pts = [[D.SHIELD_BOLT_PCD / 2 * cos(radians(D.SHIELD_BOLT_ANGLE0 + 36 * k)), D.SHIELD_BOLT_PCD / 2 * sin(radians(D.SHIELD_BOLT_ANGLE0 + 36 * k)), 0] for k in range(10)]
        seat, grip = sg * (D.HOUSING_Z[1] + D.SHIELD_T), D.SHIELD_T
    which = dict(de=("DE kapağının cıvatası", "Bolt of the DE shield"), nde=("NDE kapağının cıvatası", "Bolt of the NDE shield"))[side]
    p, body, q = flange_bolt(f"bolt_{side}", 8, 25.0, *which, thread_from=2.0)
    ang = turned_by_hand(len(pts), 5 if side == "de" else 6)
    inst = [stand((x, y, seat), (0, 0, sg), a) for (x, y, _), a in zip(pts, ang)]
    F = bolt_numbers(8, 1.25, 24, 0.12, 13.0)
    As = pi / 4 * (8 - 0.9382 * 1.25) ** 2
    Le = 25.0 - grip
    press = F / (pi / 4 * (q["dw"] ** 2 - 9.0 ** 2))
    strip = F / (pi * 8 * (Le - 1.0) * 0.875 * 0.75)
    p.save(instances=inst, group="fasteners", density=RHO_STEEL, mass_g=round(body.volume() * RHO_STEEL / 1000, 2),
           material=dict(tr="Çelik 10.9, çinko lamel kaplama", en="Steel 10.9, zinc flake"),
           process=dict(tr="Soğuk şişirilir, dişi haddelenir, ıslah edilip kaplanır", en="Cold headed, thread rolled, quenched and tempered, coated"),
           fit=dict(tr="M8×25, 24 Nm ile sıkılır; sarı çizgi momentin verildiğini gösterir, dönen cıvatada kırılır", en="M8×25, tightened to 24 Nm; the yellow stripe shows it was done and breaks if the bolt turns"),
           note=dict(tr="Kapağı gövdeye on cıvata bastırır; merkezleme cıvataların değil, kapağın bileziğinin işidir. Dişin alüminyumda iki katı çapa yakın tutunması gerekir.",
                     en="Ten of them press the shield to the housing; centring is the spigot's work, not theirs. In aluminium the thread needs nearly twice its diameter to hold."),
           data=[num("Cıvata", "Bolt", "M8×25 – 10.9", STD, "EN 1662, ISO 898-1"), num("Sıkma momenti", "Tightening torque", "24 Nm", OURS),
                 num("Ön yükleme", "Preload", f"{F / 1000:.0f} kN", CALC, "VDI 2230, sürtünme 0,12 (varsayım)", "VDI 2230, friction 0.12 (assumed)"),
                 num("Gövdeye giren diş boyu", "Thread in the housing", f"{Le:.0f} mm", CALC, comma(f"25 − {grip:g} mm; {Le / 8:.1f} × çap"), f"25 − {grip:g} mm; {Le / 8:.1f} × diameter"),
                 num("Alüminyum dişte kesme gerilmesi", "Shear stress in the aluminium thread", f"{strip:.0f} MPa", CALC, "ön yükten, dişin %75'i taşıyor", "from the preload, 75 % of the thread carrying"),
                 num("Flanş altındaki basınç", "Pressure under the flange", f"{press:.0f} MPa", CALC, "ön yükten", "from the preload"),
                 num("Cıvatada gerilme", "Stress in the bolt", f"{F / As:.0f} MPa", CALC, "ön yük / 36,6 mm² (ISO 898-1); 10.9 akma sınırı 940", "preload / 36.6 mm² (ISO 898-1); 10.9 yields at 940")])
    return p, body


def hex_socket(part, s, z_top, depth, f, m=48, cone=True):
    """The space of a hexagon socket: chamfered mouth, flats, a drill-pointed bottom."""
    ang = np.radians(np.arange(6) * 60 + 30)
    r = s / 2 / cos(pi / 6)
    hexa = Shape.rounded(np.stack([r * np.cos(ang), r * np.sin(ang)], 1), 0.12)
    F = Finish(part.faces[f][0], PLAIN)
    a = sink(hexa, [(0.0, z_top + 1, f), (0.0, z_top - depth, f)], f)
    b = turn(part, outline([(r + 0.15 + 1.0, z_top + 1.0, None, f), (r + 0.15 - 0.5, z_top - 0.5, None, f), (0.0, z_top - 0.5, None, None), (0.0, z_top + 1.0, None, f)]), m)
    c = turn(part, outline([(s / 2 - 0.05, z_top - depth + 0.4, None, f), (s / 2 - 0.05, z_top - depth, None, f), (0.0, z_top - depth - (s / 2) * tan(radians(30)), None, None), (0.0, z_top - depth + 0.4, None, f)]), m)
    return a + b + c


def lock_screw():
    """ISO 4028 M10 x 16 with a long dog: modelled pointing down -z, its dog's end at z = 0 .. placed radially."""
    I = interfaces().get("housing", {}).get("stator_lock", {})
    lk = D.STATOR_LOCK
    p = Part("lock_screw", tr="Stator kilit vidası", en="Stator lock screw")
    B = Finish(BLACK_OXIDE, COATED, 0.03)
    f, th = B.on(p), p.face(BLACK_OXIDE, ROLLED_THREAD, params=(1.0,))
    L, dog, rd, P = 16.0, 5.0, lk["dog_d"] / 2 - 0.07, 1.5
    m = 96
    c = [(5.0, L, C(1.05), B), (5.0, dog - 0.9, None, B), (rd + 0.35, dog - 0.9 - 0.0, None, B), (rd, dog - 1.25, None, B), (rd, 0.0, C(0.4), B), (0.0, 0.0, None, None), (0.0, L, None, B)]
    c = [(5.0, L, C(1.05), B), (5.0, dog + 0.95, None, B), (rd + 0.45, dog - 0.05, R(0.35), B), (rd, dog - 0.45, None, B), (rd, 0.0, C(0.4), B), (0.0, 0.0, None, None), (0.0, L, None, B)]
    body = turn(p, outline(c), m)
    rod = helicoid(10.0, P, -3 * P, L + 3 * P, m, th)
    tube = bar(p, 9.0, dog - 0.05, L + 1, th, m, r_in=rd + 0.42)
    body = body - (tube - rod) - hex_socket(p, 5.0, L, 6.0, f)
    emit(p, body)
    bottom = D.SLEEVE_OD / 2 - lk["depth"] + 0.30          # the dog stops 0.3 short of the blind hole's floor
    inst = []
    for a in lk["angles"]:
        o = np.array([cos(radians(a)), sin(radians(a)), 0.0])
        inst.append(stand(o * bottom + [0, 0, lk["z"]], o, 20 + a))
    T = 330.0
    Ft = T * 1000 / (D.SLEEVE_OD / 2) / len(inst)
    area = pi / 4 * (2 * rd) ** 2
    tau = Ft / area
    bear = Ft / (2 * rd * (dog - 0.8))
    p.save(instances=inst, group="fasteners", density=RHO_STEEL, mass_g=round(p.volume() * RHO_STEEL / 1000, 2),
           material=dict(tr="Çelik 45H, brünir", en="Steel 45H, black oxide"),
           process=dict(tr="Diş haddelenir, ucu tornalanır, sertleştirilir", en="Thread rolled, dog turned, hardened"),
           fit=dict(tr="M10×16; ucu gövdeden geçip kılıftaki kör deliğe girer, diş yapıştırıcısıyla kilitlenir (varsayım)", en="M10×16; its dog reaches through the housing into the sleeve's blind hole, secured with threadlocker (assumption)"),
           note=dict(tr="Motor 330 Nm üretince statoru da aynı moment ters yöne çevirmek ister. Onu tutan iki vidanın Ø7'lik ucudur; o-ringler bu işi yapamaz.",
                     en="When the motor makes 330 Nm the stator wants to turn the other way with the same torque. The 7 mm dogs of these two screws hold it; the o-rings could not."),
           data=[num("Vida", "Screw", "M10×16, dog 7 mm", STD, "ISO 4028"),
                 num("Bir vidaya düşen kuvvet, 330 Nm", "Force on one screw at 330 Nm", f"{Ft:.0f} N", CALC, "330 Nm / 120 mm / 2 vida", "330 Nm / 120 mm / 2 screws"),
                 num("Uçtaki kayma gerilmesi", "Shear stress in the dog", f"{tau:.0f} MPa", CALC, comma(f"{Ft:.0f} N / {area:.1f} mm²"), f"{Ft:.0f} N / {area:.1f} mm²"),
                 num("Kılıfta delik ezilmesi", "Bearing pressure in the sleeve", f"{bear:.0f} MPa", CALC, comma(f"{Ft:.0f} N / ({2 * rd:.2f} × {dog - 0.8:.1f} mm)"), f"{Ft:.0f} N / ({2 * rd:.2f} × {dog - 0.8:.1f} mm)")])
    return p, body


def say(p):
    i = p.check()
    n = json.loads((GEN / f"{p.id}.json").read_text(encoding="utf-8")).get("instances")
    print(f"{p.id:18s} {i['triangles']:7d} tri x{len(n) if n else 1:<3d} inverted {i['inverted']}  {i['volume_mm3'] / 1000:9.3f} cm3  lo {np.round(i['lo'], 2).tolist()} hi {np.round(i['hi'], 2).tolist()}")


def main(which=()):
    gaps = "--gaps" in which
    which = [w for w in which if not w.startswith("--")]
    todo = {"bearing_de": lambda: report_bearing("de", gaps), "bearing_nde": lambda: report_bearing("nde", gaps),
            "bolt_de": lambda: say(shield_bolts("de")[0]), "bolt_nde": lambda: say(shield_bolts("nde")[0]), "lock_screw": lambda: say(lock_screw()[0])}
    for k, f in todo.items():
        if not which or k in which:
            f()


if __name__ == "__main__":
    main(sys.argv[1:])
