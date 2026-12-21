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


def report_bearing(side):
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
            g = S[a].min_gap(S[c], 3.0) if v < 1e-6 else -1
            print(f"   {a:6s} - {c:6s} shared {v:8.4f} mm3   gap {g:.3f} mm" + ("" if g < 3 else " or more"))
    for k, (p, m) in out.items():
        i = p.check()
        print(f"   {p.id:20s} {i['triangles']:7d} tri inverted {i['inverted']}  {i['volume_mm3'] / 1000:.3f} cm3")


def main(which=()):
    todo = {"bearing_de": lambda: report_bearing("de"), "bearing_nde": lambda: report_bearing("nde")}
    for k, f in todo.items():
        if not which or any(w.startswith(k) or k.startswith(w) for w in which):
            f()


if __name__ == "__main__":
    main(sys.argv[1:])
