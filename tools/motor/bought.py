"""Scene "motor": what is bought in.

    bearing_de_*    hybrid in 6207's dimensions (silicon nitride balls): _outer, _inner, _ball (9), _cage, _seal
    bearing_nde_*   hybrid in 6206's dimensions, likewise
    bolt_de, bolt_nde, lock_screw, resolver_screw, bolt_resolver, bolt_terminal, dowel_de, dowel_de_flat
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
from cores import comma, core_in_sleeve, num, peak_torque
from machined import (CALC, OURS, RHO_ALU, RHO_STEEL, STD, C, Finish, R, Shape, bar, divisions, edge_break, emit, fillet_levels,
                      helicoid, nut_load, orient, outline, overlap, sink, solid, tapped, turn)
from pmesh import (AL_WROUGHT, BLACK_OXIDE, CERAMIC, COATED, COPPER, COPPER_WIRE, CUT_EDGE, DRILLED, EPOXY, ESTEEL, FACE_MILLED, GEN, GROUND, HV_ORANGE, MOULDED,
                   PA66_GF, PAINT_YELLOW, PLAIN, PLATED, POLISHED, PPS, ROLLED_THREAD, RUBBER_BLACK, RUBBER_GREEN, SHEET_FACE,
                   SHEET_STACK, STAINLESS, STEEL, STEEL_BEARING, TIN, TURNED, WIRE, ZINC_FLAKE, Part, rot_z)


def interfaces():
    f = GEN / "interfaces.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


# ================================================================================================ the bearings
# ISO 15 gives d, D, B and the corners; the rest is a maker's: shoulders and recesses as catalogues list them for these
# sizes (d1 46.9 / 40.4, D2 62.7 / 54.1), raceway radii 0.515 and 0.525 of the ball, clearance C3 of ISO 5753-1.
# Both are hybrids: the motor has no grounding ring, so a steel-balled bearing at either end would be the way the shaft
# voltage discharges. And both are special high-speed bearings (cage, grease): a catalogue 2Z of this size ends near
# 10,000 rpm.
BEAR = dict(
    de=dict(D.BEARING_DE, d1=46.94, D2=62.69, c3=(0.015, 0.033), ball=CERAMIC, open=+1),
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
    big = 300.0                                         # drawn large, so that its curves are sampled finely
    path = TextPath((0, 0), text, size=big, prop=FontProperties(family="DejaVu Sans", weight=weight))
    k = size / 0.73 / big
    rings = [Polygon(np.asarray(q) * k) for q in path.to_polygons() if len(q) > 3]
    out = None
    for r in rings:                                     # outlines minus their holes: even-odd
        r = r.buffer(0)
        out = r if out is None else out.symmetric_difference(r)
    x0, y0, x1, y1 = out.bounds
    return affinity.translate(unary_union(out), -(x0 + x1) / 2, -(y0 + y1) / 2).simplify(0.001)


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
            tools.append(m.rotate((0, 0, a - 90)).translate((0, 0, z)))
    return tools


def bearing_rings(side):
    b = bearing_numbers(side)
    z0, z1, zc = b["z0"], b["z1"], b["zc"]
    names = dict(de=("6207", "tahrik tarafı", "drive end"), nde=("6206", "tahrik karşısı", "non-drive end"))[side]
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
    names = dict(de=("6207", "tahrik tarafı", "drive end"), nde=("6206", "tahrik karşısı", "non-drive end"))[side]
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
    names = dict(de=("6207", "tahrik tarafı", "drive end"), nde=("6206", "tahrik karşısı", "non-drive end"))[side]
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
    rho = 3.23                                           # silicon nitride, g/cm3
    m_ball = 4 / 3 * pi * (b["rb"] / 10) ** 3 * rho
    Fc = m_ball / 1000 * b["pcd"] / 2000 * (fc * 2 * pi / 60) ** 2
    which = dict(tr="tahrik tarafı" if de else "tahrik karşısı", en="drive end" if de else "non-drive end")
    openside = dict(tr=f"Modelde dış yüzdeki kapak takılmadı ({'+z' if b['open'] > 0 else '−z'} yanı), bilyeler görünsün diye; gerçek rulmanda iki yüz de kapalıdır.",
                    en=f"In the model the shield on the outer side ({'+z' if b['open'] > 0 else '-z'}) is left off so that the balls are seen; the real bearing is shielded on both sides.")
    base = [num("Ana ölçüler", "Boundary dimensions", f"{b['d']:g} × {b['D']:g} × {b['B']:g} mm", STD, "ISO 15"),
            num("Radyal boşluk C3", "Radial clearance C3", f"{b['c3'][0] * 1000:.0f}–{b['c3'][1] * 1000:.0f} µm", STD, "ISO 5753-1")]
    kind = num("Rulmanın türü", "Kind of bearing", ("hibrit; kafesi ve gresi yüksek hız için özel", "hybrid; cage and grease special for high speed"), OURS,
               f"{b['name']} ölçülerinde; kafesi ve gresi 18 000 d/dk için seçilir. Katalogdaki 2Z tipinin sınır hızı " + ("10 000 d/dk dolayındadır" if de else "bunun altındadır"),
               f"in {b['name']}'s dimensions; cage and grease chosen for 18 000 rpm. " + ("A catalogue 2Z type ends near 10 000 rpm" if de else "A catalogue 2Z type ends below that"))
    speed = num("Hız katsayısı n·dm", "Speed factor n·dm", f"{ndm:.2f} million mm/min", CALC, f"18 000 d/dk × {b['pcd']:g} mm".replace(".", ","), f"18 000 rpm × {b['pcd']:g} mm")
    speed["value"]["tr"] = comma(f"{ndm:.2f} milyon mm/dk")
    con = [num("Bilyelerin yan yana kapladığı açı", "Angle the balls take side by side", f"{q['need']:.1f}°", CALC, f"{n} bilye, iç bilezik kenara çekili", f"{n} balls, inner ring pushed aside"),
           num("Montajda bulunan açı", "Angle there is when assembling", f"{q['room']:.1f}°", CALC, "omuzlar birbirine değene kadar çekilmiş bilezik", "ring pushed aside until the shoulders touch"),
           num("Omuzlar arasında açılan ağız", "Mouth opened between the shoulders", f"{q['mouth']:.2f} mm", CALC, comma(f"bilye {b['ball_d']} mm"), f"ball {b['ball_d']} mm")]
    kg = "bearings"
    out = {}
    p, body = rings["inner"]
    emit(p, body)
    v = p.volume()
    p.save(group=kg, density=7.81, mass_g=round(v * 7.81e-3, 2), material=dict(tr="100Cr6, 60 HRC", en="100Cr6, 60 HRC"),
           process=dict(tr="Sertleştirilir, taşlanır; yuvarlanma yolu honlanır", en="Hardened and ground; the raceway is honed"),
           fit=dict(tr=f"Mile sıkı geçme, {b['d']:g} k5; omza kadar preslenir", en=f"Interference fit on the shaft, {b['d']:g} k5; pressed up to the shoulder"),
           note=dict(tr=("Milin bir ucunu taşır ve eksenel yerini belirler: iç bileziği milin omzunda, dış bileziği kapağın omzunda durur." if de else "Milin öbür ucunu taşır ve onunla döner. Mil ısınıp uzayınca bu uçtaki rulman, dış bileziğiyle birlikte kapağın yuvasında kayar."),
                     en=("Carries one end of the shaft and fixes it along the axis: its inner ring sits on the shaft's shoulder, its outer ring on the shield's." if de else "Carries the other end of the shaft and turns with it. As the shaft warms and grows, the bearing at this end slides in the shield with its outer ring.")),
           data=[kind] + base + [num("Yuvarlanma yolu yarıçapı", "Raceway radius", f"{b['ri']:.2f} mm", OURS, "bilye çapının 0,515'i", "0.515 of the ball's diameter"), speed], open_side=openside)
    out["inner"] = (p, body)
    p, body = rings["outer"]
    emit(p, body)
    p.save(group=kg, density=7.81, mass_g=round(p.volume() * 7.81e-3, 2), material=dict(tr="100Cr6, 60 HRC", en="100Cr6, 60 HRC"),
           process=dict(tr="Sertleştirilir, taşlanır; yuvarlanma yolu honlanır", en="Hardened and ground; the raceway is honed"),
           fit=dict(tr=f"Kapakta kayar geçme, Ø{b['D']:g} H7: mil ısınıp uzayınca eksenel kayabilir" if not de else f"Kapakta kayar geçme, Ø{b['D']:g} H7; kapağın omzuna dayanır",
                    en=f"Slides in the shield, {b['D']:g} H7: it can move along the axis as the shaft warms and grows" if not de else f"Slides into the shield, {b['D']:g} H7; bears on the shield's shoulder"),
           note=dict(tr=(f"Kapağın içinde durur, bilyeler iç yüzündeki yolda yuvarlanır. Montajda iç bilezik kenara çekilir, açılan aralığa {n} bilye sığar; sonra çepeçevre dağıtılıp kafesle tutulurlar. Onuncusu sığmaz."),
                     en=(f"Stands still in the shield; the balls roll on the track inside it. When it is assembled the inner ring is pushed aside, the {n} balls just go into the gap, then they are spread round and held apart by the cage. A tenth would not fit.")),
           data=[kind] + base + con, open_side=openside)
    out["outer"] = (p, body)
    p = Part(f"bearing_{side}_ball", tr=f"Seramik bilye ({which['tr']})", en=f"Ceramic ball ({which['en']})")
    f = p.face(b["ball"], POLISHED)
    body = sphere(p, b["rb"], f, 5)
    emit(p, body)
    places = [[1, 0, 0, b["rp"] * cos(2 * pi * k / n), 0, 1, 0, b["rp"] * sin(2 * pi * k / n), 0, 0, 1, b["zc"]] for k in range(n)]
    inch = "7/16" if de else "3/8"
    p.save(instances=places, group=kg, density=rho, mass_g=round(p.volume() * rho * 1e-3, 3),
           material=dict(tr="Silisyum nitrür (Si₃N₄)", en="Silicon nitride (Si₃N₄)"),
           process=dict(tr="Sıcak izostatik preslenip sinterlenir, taşlanır, leplenir; G10 sınıfı (varsayım)", en="Sintered under hot isostatic pressure, ground and lapped; grade G10 (assumption)"),
           fit=dict(tr=comma(f"{n} bilye, {b['pcd']:g} mm bölüm çapında"), en=f"{n} balls on a {b['pcd']:g} mm pitch circle"),
           note=dict(tr="Yükü taşır ve elektriği yalıtır: eviricinin milde oluşturduğu gerilim rulmandan boşalıp yuvarlanma yolunu kıvılcımla aşındıramaz. Gerilimin kendisini yok etmez; motorda topraklama halkası olmadığı için gerilim, mile bağlı dişli kutusunun rulmanlarından boşalabilir. İki rulmanın da bilyeleri seramiktir.",
                     en="Carries the load and insulates: the voltage the inverter causes on the shaft cannot discharge through the bearing and pit the raceway with sparks. It does not remove that voltage; the motor has no grounding ring, so it can discharge through the bearings of the gearbox on the shaft instead. Both bearings have ceramic balls."),
           data=[num("Çap", "Diameter", f"{b['ball_d']} mm", STD, f"ISO 3290-2 ({inch} inç)", f"ISO 3290-2 ({inch} in)"),
                 num("Çeliğe göre ağırlığı", "Weight against steel", f"{100 * rho / 7.81:.0f} %", CALC, comma(f"{rho} / 7.81 g/cm³"), f"{rho} / 7.81 g/cm³"),
                 num("Bilye takımının hızı", "Speed of the ball set", f"{round(fc, -1):.0f} rpm", CALC, "n/2 × (1 − Dw/dm)"),
                 num("Bir bilyenin merkezkaç kuvveti", "Centrifugal force of one ball", f"{Fc:.0f} N", CALC, comma(f"{m_ball:.2f} g; çelik olsaydı {Fc * 7.81 / rho:.0f} N"), f"{m_ball:.2f} g; {Fc * 7.81 / rho:.0f} N if it were steel")])
    out["ball"] = (p, body)
    p, body = cage(side)
    emit(p, body)
    p.save(group=kg, density=1.51, mass_g=round(p.volume() * 1.51e-3, 2), material=dict(tr="PEEK-GF30", en="PEEK-GF30"),
           process=dict(tr="Enjeksiyonla kalıplanır, bilyelerin üstüne yandan bastırılıp oturtulur", en="Injection moulded, pressed over the balls from one side"),
           fit=dict(tr="Bilyeler üzerinde yüzer; cepte çapta 0,28 mm oyun (varsayım)", en="Rides on the balls; 0.28 mm of play on the diameter in a pocket (assumption)"),
           note=dict(tr="Bilyeleri eşit aralıkta tutar. Perçinli sac kafes bu hızda sürtünüp fazla ısınır; yerine hafif, az sürtünen plastik bir kafes kullanılır. Yaygın poliamid 120 °C'nin üstünde yumuşar, uzun yokuşta bilyeler oraya varır; PEEK 160 °C'ye dayanır.",
                     en="Keeps the balls evenly apart. A riveted sheet-steel cage would rub and run too hot at this speed; a light plastic one with little friction takes its place. The usual polyamide softens above 120 °C, which the balls reach on a long hill; PEEK stands 160 °C."),
           data=[kind, speed, num("Cep oyunu", "Play in a pocket", "0.28 mm", OURS)])
    out["cage"] = (p, body)
    p, body = shield(side)
    emit(p, body)
    p.save(group=kg, density=7.85, mass_g=round(p.volume() * 7.85e-3, 2), material=dict(tr="Çelik sac, 0,4 mm", en="Sheet steel, 0.4 mm"),
           process=dict(tr="Sacdan çekilir, kenarı dış bileziğin kanalına kıvrılır", en="Drawn from sheet, its rim crimped into the outer ring's groove"),
           fit=dict(tr="Dış bilezikte sabit; iç bileziğe değmez, arada 0,18 mm açıklık (varsayım)", en="Fixed in the outer ring; does not touch the inner one, 0.18 mm gap (assumption)"),
           note=dict(tr="Gresi içeride, tozu dışarıda tutar; dönen bileziğe değmediği için sürtünmez. Dış yüzdeki eşi, bilyeler görünsün diye takılmadı; gerçek rulmanda iki yüz de kapalıdır.",
                     en="Keeps the grease in and dust out; it does not touch the turning ring, so there is no friction. Its twin on the outer side is left off so that the balls can be seen; the real bearing is closed on both sides."),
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


# hexagon flange bolts, small series (EN 1662: s, flange diameter, greatest head height, flange rim, pitch; dw is ours)
FLANGE_BOLT = {5: dict(s=7.0, dc=11.4, k=5.5, c=1.0, P=0.8, dw=9.4), 6: dict(s=8.0, dc=13.6, k=6.8, c=1.1, P=1.0, dw=11.6), 8: dict(s=10.0, dc=17.0, k=8.4, c=1.2, P=1.25, dw=14.9)}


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
        g = letters(mark, 1.9 if d >= 8 else 1.25)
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
    which = dict(de=("Tahrik tarafı kapağının cıvatası", "Bolt of the drive-end shield"), nde=("Tahrik karşısı kapağının cıvatası", "Bolt of the non-drive-end shield"))[side]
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
           fit=dict(tr="M8×25, 24 Nm ile sıkılır (varsayım); sarı çizgi sıkıldığını gösterir, cıvata dönerse çizgi kırılır", en="M8×25, tightened to 24 Nm (assumption); the yellow stripe shows it was done and breaks if the bolt turns"),
           note=dict(tr="Kapağı gövdeye on cıvata bastırır. Kapağı merkezleyen onlar değil, Ø240 H8/h7 merkezleme çapıdır. Alüminyum çelikten yumuşak olduğu için diş, çapının iki katına yakın derine girer.",
                     en="Ten of them press the shield to the housing. What centres it is not the bolts but the 240 H8/h7 spigot. Aluminium is softer than steel, so the thread goes in nearly twice its diameter."),
           data=[num("Cıvata", "Bolt", "M8×25 – 10.9", STD, "EN 1662, ISO 898-1"), num("Sıkma torku", "Tightening torque", "24 Nm", OURS),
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
    a = sink(hexa, [(0.0, z_top + 1, f), (0.0, z_top - depth, f)], f)
    b = turn(part, outline([(r + 0.15 + 1.0, z_top + 1.0, None, f), (r + 0.15 - 0.5, z_top - 0.5, None, f), (0.0, z_top - 0.5, None, None), (0.0, z_top + 1.0, None, f)]), m)
    c = turn(part, outline([(s / 2 - 0.05, z_top - depth + 0.4, None, f), (s / 2 - 0.05, z_top - depth, None, f), (0.0, z_top - depth - (s / 2) * tan(radians(30)), None, None), (0.0, z_top - depth + 0.4, None, f)]), m)
    return a + b + c


def lock_screw():
    """ISO 4028 M10 x 16 with a long dog: modelled pointing down -z, its dog's end at z = 0 .. placed radially."""
    I = interfaces().get("housing", {}).get("stator_lock", {})
    lk = D.STATOR_LOCK
    p = Part("lock_screw", tr="Stator tespit vidası", en="Stator set screw")
    B = Finish(BLACK_OXIDE, COATED, 0.03)
    f, th = B.on(p), p.face(BLACK_OXIDE, ROLLED_THREAD, params=(1.0,))
    L, dog, rd, P = 16.0, 5.0, lk["dog_d"] / 2 - 0.07, 1.5
    m = 96
    c = [(5.0, L, C(1.05), B), (5.0, dog + 0.95, None, B), (rd + 0.45, dog - 0.05, R(0.35), B), (rd, dog - 0.45, None, B), (rd, 0.0, C(0.4), B), (0.0, 0.0, None, None), (0.0, L, None, B)]
    body = turn(p, outline(c), m)
    rod = helicoid(10.0, P, -3 * P, L + 3 * P, m, th)
    tube = bar(p, 9.0, dog - 0.05, L + 1, th, m, r_in=rd + 0.42)
    body = body - (tube - rod) - hex_socket(p, 5.0, L, 6.0, f)
    emit(p, body)
    bottom = D.SLEEVE_OD / 2 - dog + 0.12                  # the dog stops short of the blind hole's floor, the thread's end short of the sleeve
    inst = []
    for a in lk["angles"]:
        o = np.array([cos(radians(a)), sin(radians(a)), 0.0])
        inst.append(stand(o * bottom + [0, 0, lk["z"]], o, 20 + a))
    T = peak_torque()["T"]
    Ft = T * 1000 / (D.SLEEVE_OD / 2) / len(inst)
    area = pi / 4 * (2 * rd) ** 2
    tau = Ft / area
    bear = Ft / (2 * rd * (dog - 0.8))
    RP = 260                                               # MPa, EN AW-6082 T6 tube over 5 mm (EN 755-2)
    crush = len(inst) * 2 * rd * (dog - 0.8) * RP * D.SLEEVE_OD / 2 / 1000
    p.save(instances=inst, group="fasteners", density=RHO_STEEL, mass_g=round(p.volume() * RHO_STEEL / 1000, 2),
           material=dict(tr="Çelik 45H, brünir", en="Steel 45H, black oxide"),
           process=dict(tr="Diş haddelenir, ucu tornalanır, sertleştirilir", en="Thread rolled, dog turned, hardened"),
           fit=dict(tr="M10×16; ucu gövdeden geçip gömlekteki kör deliğe girer, diş yapıştırıcısıyla kilitlenir (varsayım)", en="M10×16; its dog reaches through the housing into the sleeve's blind hole, secured with threadlocker (assumption)"),
           note=dict(tr=f"Statoru iki vida mı tutuyor? Torku sac paketinden gömleğe sıkı geçme aktarır. Gömlek ise sökülebilsin diye gövdeye boşlukla girer; dönmesini ve eksen boyunca kaymasını bu iki uç önler. Yükleri küçüktür: delik, motorun en büyük torkunun {crush / T:.0f} katında ezilmeye başlar. Zayıf yanı torkun yön değiştirmesidir, uçlar boşlukları kadar vurur; seri üretimde burada sıkı geçme ya da cıvatalı bir flanş beklenir.",
                     en=f"Do two screws hold the stator? The shrink fit passes the torque from the core to the sleeve. The sleeve itself slides into the housing with clearance, so that it can come out again; these two dogs keep it from turning and from moving along the axis. Their load is small: the hole starts to yield at {crush / T:.0f} times the motor's peak torque. The weak point is the torque's reversal, when the dogs knock across their clearance; a series motor would have a press fit or a bolted flange here."),
           data=[num("Vida", "Screw", "M10×16, dog 7 mm", STD, "ISO 4028"),
                 num("Sıkı geçmenin gömleğe aktarabildiği tork", "Torque the shrink fit can pass to the sleeve", f"{round(core_in_sleeve()['torque_hot'], -2):.0f} Nm", CALC, "en küçük girişim, sıcakken, sürtünme 0,15 (varsayım)", "least interference, hot, friction 0.15 (assumed)"),
                 num("Gömlekteki deliğin ezilmeye başladığı tork", "Torque at which the sleeve's hole starts to yield", f"{round(crush, -2):.0f} Nm", CALC, comma(f"2 vida × {2 * rd:.2f} × {dog - 0.8:.1f} mm × {RP} MPa (EN 755-2, 6082-T6) × 120 mm"), f"2 screws × {2 * rd:.2f} × {dog - 0.8:.1f} mm × {RP} MPa (EN 755-2, 6082-T6) × 120 mm"),
                 num(f"Bir vidaya düşen kuvvet, {T:.0f} Nm", f"Force on one screw at {T:.0f} Nm", f"{Ft:.0f} N", CALC, f"{T:.0f} Nm / 120 mm / 2 vida", f"{T:.0f} Nm / 120 mm / 2 screws"),
                 num("Gömlekteki deliğin yüzey basıncı", "Bearing pressure in the sleeve", f"{bear:.0f} MPa", CALC, comma(f"{Ft:.0f} N / ({2 * rd:.2f} × {dog - 0.8:.1f} mm)"), f"{Ft:.0f} N / ({2 * rd:.2f} × {dog - 0.8:.1f} mm)"),
                 num("Uçtaki kayma gerilmesi", "Shear stress in the dog", f"{tau:.0f} MPa", CALC, comma(f"{Ft:.0f} N / {area:.1f} mm²"), f"{Ft:.0f} N / {area:.1f} mm²")])
    return p, body


# ================================================================================================ the resolver
RES = dict(sheet=0.5, rotor_sheets=16, stator_sheets=10, gap_far=4.3, yoke=33.0, tooth=2.0, shoe=2.8, shoe_h=1.2,
           former=0.5, build=1.3, wire=0.20, coil=(24.35, 32.45), pins=6, pin_y=-31.0)


def resolver_profile(n=1440):
    """The rotor's outline: the air gap's permeance is a constant plus one cosine per pole pair, so 1/gap is what is
    shaped, and the voltage the teeth pick up follows sine and cosine."""
    r = D.RESOLVER
    Rs, near = r["stator_id"] / 2, (r["stator_id"] - r["rotor_od"]) / 2
    a, b = 1 / near, 1 / RES["gap_far"]
    t = np.linspace(0, 2 * pi, n, endpoint=False)
    gap = 1 / ((a + b) / 2 + (a - b) / 2 * np.cos(r["pole_pairs"] * t))
    return t, Rs - gap


def resolver_rotor():
    from cores import sheet_solid
    from shapely.geometry import Point, Polygon, box
    r = D.RESOLVER
    p = Part("resolver_rotor", tr="Resolver rotoru", en="Resolver rotor")
    t, rr = resolver_profile()
    zc = 0.5 * (r["z0"] + r["z1"])
    h = RES["sheet"] * RES["rotor_sheets"] / 2
    ri = r["rotor_id"] / 2
    bore = Point(0, 0).buffer(ri, 90)
    key = box(-2.45, 10.0, 2.45, ri + 1.0)              # its nose in the shaft's slot (5 wide)
    hole = bore.difference(key)
    relief = [Point(sx * (2.45 + 0.35), sqrt(ri * ri - 2.8 ** 2) + 0.05).buffer(0.40, 16) for sx in (-1, 1)]
    from shapely.ops import unary_union
    hole = unary_union([hole, *relief])
    poly = Polygon(np.stack([rr * np.cos(t), rr * np.sin(t)], 1)).difference(hole)
    top = p.face(ESTEEL, SHEET_FACE, origin=(0, 0, zc + h), axis=(0, 0, 1))
    bot = p.face(ESTEEL, SHEET_FACE, origin=(0, 0, zc - h), axis=(0, 0, -1))
    side = p.face(ESTEEL, SHEET_STACK, origin=(0, 0, zc - h), params=(RES["sheet"], 10.0))
    sheet_solid(p, poly, zc - h, zc + h, lambda x, y: np.full(len(x), side), top, bot)
    v_stack = p.volume()
    S = Finish(STEEL, TURNED, 0.10, 0.4, 1.6)
    za, zb = D.SHAFT[1][1], -124.3                      # the shaft's shoulder; 0.3 proud of the seat's end, so that the nut clamps
    rings = []
    for z0, z1 in ((zc + h, za), (zb, zc - h)):
        rings.append(turn(p, outline([(16.6, z1, C(0.4), S), (16.6, z0, C(0.4), S), (ri + 0.01, z0, C(0.4), S), (ri + 0.01, z1, C(0.4), S)]), 160))
        emit(p, rings[-1])
    v = p.volume() - v_stack
    near = (r["stator_id"] - r["rotor_od"]) / 2
    p.save(group="sensor", density=7.65, mass_g=round(v_stack * 0.97 * 7.65e-3 + v * RHO_STEEL / 1000, 1),
           material=dict(tr="M270-50A elektrik sacı, çelik ara halkalar", en="M270-50A electrical steel, steel spacers"),
           process=dict(tr="0,5 mm sacdan kesilir, 16 sac paketlenir", en="Punched from 0.5 mm sheet, 16 sheets stacked"),
           fit=dict(tr="Mile kayar (Ø26), içteki dili milin kanalına girer; somunla omza sıkılır", en="Slides on the shaft (26 mm), its inner key sits in the shaft's slot; the nut clamps it to the shoulder"),
           note=dict(tr="Milin açısını ölçen sensörün dönen yarısıdır. Üstünde sargı, mıknatıs ya da elektronik yoktur; lobları geçtikçe statorla arasındaki hava aralığı değişir. Dört lob dört kutup çiftine karşılık gelir: mil bir tur atınca sinyal dört kez yinelenir.",
                     en="The turning half of the sensor that measures the shaft's angle. It carries no winding, magnet or electronics; as its lobes pass, the air gap to the stator changes. Four lobes for four pole pairs: the signal repeats four times in one turn of the shaft."),
           data=[num("Lob sayısı", "Lobes", r["pole_pairs"], CALC, "kutup çifti sayısı", "number of pole pairs"), num("En dar hava aralığı", "Smallest air gap", f"{near:g} mm", OURS),
                 num("En geniş hava aralığı", "Largest air gap", f"{RES['gap_far']} mm", OURS), num("Sac", "Sheet", "0.5 mm", STD, "EN 10106, M270-50A")])
    return p, rings


def box_solid(part, x, y, z, f, r=0.3, e=0.15):
    """A small moulded block: x, y, z ranges, rounded upright edges, top and bottom edges broken."""
    shp = Shape.rounded([(x[0], y[0]), (x[1], y[0]), (x[1], y[1]), (x[0], y[1])], r)
    if e <= 0:
        return sink(shp, [(0.0, z[1], f), (0.0, z[0], f)], f)
    return sink(shp, [(-e, z[1], f), (0.0, z[1] - e, f), (0.0, z[0] + e, f), (-e, z[0], f)], f)


def coil_turns(part, f_wire, f_core, seed=1):
    """One tooth's coil on the +x tooth: a solid block for the inner layers, the outer layer turn by turn."""
    a0, b0 = RES["tooth"] + RES["former"], RES["sheet"] * RES["stator_sheets"] / 2 + RES["former"]
    w = RES["wire"]
    r0, r1 = RES["coil"]
    build = RES["build"]
    rng = np.random.default_rng(seed)
    n = int((r1 - r0) / (w * 1.02))
    rc = 0.55 + build                                   # corner radius of the outermost layer
    ha, hb = a0 + build - w / 2, b0 + build - w / 2
    shp = Shape.rounded([(-ha, -hb), (ha, -hb), (ha, hb), (-ha, hb)], rc - w / 2, tol=0.02)
    k, q = len(shp.p), 6
    ph = np.linspace(0, 2 * pi, q, endpoint=False)
    VV, NN, TT, UV, base = [], [], [], [], 0
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(np.r_[shp.p, shp.p[:1]], axis=0), axis=1))]
    i, j = np.meshgrid(np.arange(k), np.arange(q), indexing="ij")
    A = (i * q + j).ravel()
    B = (((i + 1) % k) * q + j).ravel()
    A1 = (i * q + (j + 1) % q).ravel()
    B1 = (((i + 1) % k) * q + (j + 1) % q).ravel()
    T0 = np.concatenate([np.stack([A, B, B1], 1), np.stack([A, B1, A1], 1)])
    for t in range(n):
        x0 = r0 + (t + 0.5) * w * 1.02 + rng.normal(0, 0.012)
        lift = rng.normal(0, 0.012)
        slope = w * 1.02 * (s[:-1] / s[-1] - 0.5)        # the wire climbs by its own width in a turn
        off = np.cos(ph)[None, :] * w / 2 + lift
        yz = shp.p[:, None, :] + shp.n[:, None, :] * off[..., None]
        X = x0 + slope[:, None] + np.sin(ph)[None, :] * w / 2
        V = np.stack([X, yz[..., 0], yz[..., 1]], 2).reshape(-1, 3)
        N = np.stack([np.broadcast_to(np.sin(ph), (k, q)), shp.n[:, None, 0] * np.cos(ph)[None], shp.n[:, None, 1] * np.cos(ph)[None]], 2).reshape(-1, 3)
        VV.append(V), NN.append(N), TT.append(orient(V, N, T0) + base)
        UV.append(np.stack([np.repeat(s[:-1], q), np.tile(ph * w / 2, k)], 1))
        base += len(V)
    c = Shape.rounded([(-ha, -hb), (ha, -hb), (ha, hb), (-ha, hb)], rc - w / 2)
    block = sink(Shape(c.p, c.n), [(-0.02, r1, f_core), (-0.02, r0, f_core)], f_core)
    # local (y, z, x): the sink's axis is the tooth's radial axis
    block = block.transform(np.array([[0, 0, 1.0, 0], [1.0, 0, 0, 0], [0, 1.0, 0, 0]]))
    return (np.concatenate(VV), np.concatenate(NN), np.concatenate(TT), np.concatenate(UV)), block


def resolver_stator():
    from cores import sheet_solid
    from shapely import affinity
    from shapely.geometry import Point, box
    from shapely.ops import unary_union
    r = D.RESOLVER
    p = Part("resolver_stator", tr="Resolver statoru", en="Resolver stator")
    n = r["teeth"]
    Ri, Ro = r["stator_id"] / 2, r["stator_od"] / 2 - 0.02
    zc = 0.5 * (r["z0"] + r["z1"])
    h = RES["sheet"] * RES["stator_sheets"] / 2
    disc = lambda a: Point(0, 0).buffer(a, 180)
    yoke = disc(Ro).difference(disc(RES["yoke"]))
    tooth = box(Ri - 1, -RES["tooth"], RES["yoke"] + 1, RES["tooth"])
    shoe = box(Ri - 1, -RES["shoe"], Ri + RES["shoe_h"], RES["shoe"])
    one = unary_union([tooth, shoe])
    lam = unary_union([yoke] + [affinity.rotate(one, 360.0 / n * k, origin=(0, 0)) for k in range(n)]).difference(disc(Ri))
    lam = lam.buffer(0.5, 12).buffer(-0.5, 12)           # rounded roots
    top = p.face(ESTEEL, SHEET_FACE, origin=(0, 0, zc + h), axis=(0, 0, 1))
    bot = p.face(ESTEEL, SHEET_FACE, origin=(0, 0, zc - h), axis=(0, 0, -1))
    side = p.face(ESTEEL, SHEET_STACK, origin=(0, 0, zc - h), params=(RES["sheet"], 10.0))
    sheet_solid(p, lam, zc - h, zc + h, lambda x, y: np.full(len(x), side), top, bot, rounds=(Ro, Ri))
    v_steel = p.volume()
    # the insulating former: a skin on both faces, a rim the clamps press on, low walls that keep the coils in
    M = Finish(PA66_GF, MOULDED, 0.25, 3.0)
    fm = M.on(p)
    zr = (r["z1"] - 0.04, r["z0"] - 0.05)               # the rim's two faces: 0.05 proud of the clamp face, so that it is held
    fr = 0.03
    parts = []
    skin = unary_union([disc(36.5).difference(disc(RES["yoke"] - 0.5))] + [affinity.rotate(box(Ri + 0.4, -RES["tooth"] - RES["former"], RES["yoke"] + 1, RES["tooth"] + RES["former"]), 360.0 / n * k, origin=(0, 0)) for k in range(n)]).buffer(0.4, 8).buffer(-0.4, 8)
    for s, zf in ((1, zc + h), (-1, zc - h)):
        a, b = sorted((zf, zf + s * RES["former"]))
        parts.append(slab(p, skin, a, b, fm, fm, fm))
        za, zb = sorted((zf + s * 0.1, zr[0] if s > 0 else zr[1]))
        parts.append(turn(p, outline([(Ro - 0.05, zb, R(0.5), M), (Ro - 0.05, za, None, M), (36.0, za, None, M), (36.0, zb, R(0.4), M)]), 256))
        hb = zc + s * (h + RES["former"] + RES["build"] - 0.15)
        a, b = sorted((zf + s * 0.2, hb))
        parts.append(turn(p, outline([(33.55, b, R(0.25) if s > 0 else None, M), (33.55, a, R(0.25) if s < 0 else None, M), (32.65, a, R(0.25) if s < 0 else None, M), (32.65, b, R(0.25) if s > 0 else None, M)]), 200))
        for k in range(n):
            parts.append(box_solid(p, (Ri + 1.35, Ri + 2.2), (-3.6, 3.6), (a, b), fm, 0.35, 0.15).rotate((0, 0, 360.0 / n * k)))
    # the terminal: a bridge over the lowest coils with six pins, onto which the cover's connector is pushed
    yb = RES["pin_y"]
    parts.append(box_solid(p, (-9.6, 9.6), (yb - 7.2, yb + 2.4), (zr[1] - 3.4, zr[1] - 0.2), fm, 0.8, 0.3))
    parts.append(box_solid(p, (-9.6, 9.6), (yb - 7.2, yb - 5.2), (zr[1] - 1.0, zr[1] + 0.8), fm, 0.4, 0.0))
    former = mf.Manifold.batch_boolean(parts, mf.OpType.Add)
    # keep the rim clear of the housing's bore
    former = former ^ bar(p, Ro - 0.05, -140.0, -100.0, fm, 256)
    ft = p.face(TIN, PLATED, params=(0.2,))
    pins = [box_solid(p, (x - 0.32, x + 0.32), (yb - 0.32, yb + 0.32), (zr[1] - 9.4, zr[1] - 2.0), ft, 0.12, 0.10) for x in pin_x()]
    emit(p, former + mf.Manifold.batch_boolean(pins, mf.OpType.Add))
    v_former = p.volume() - v_steel
    fw = p.face(COPPER_WIRE, WIRE, params=(RES["wire"],))
    fc = p.face(COPPER_WIRE, PLAIN)
    v_cu = 0.0
    for k in range(n):
        (V, N, T, UV), block = coil_turns(p, fw, fc, seed=k)
        a = radians(360.0 / n * k)
        M3 = np.array([[cos(a), -sin(a), 0], [sin(a), cos(a), 0], [0, 0, 1.0]])
        p.add(V @ M3.T + [0, 0, zc], N @ M3.T, T, fw, UV)
        emit(p, block.rotate((0, 0, degrees(a))).translate((0, 0, zc)))
        a0, b0 = RES["tooth"] + RES["former"], h + RES["former"]
        A = (4 * (a0 + RES["build"]) * (b0 + RES["build"]) - 4 * a0 * b0)
        v_cu += A * (RES["coil"][1] - RES["coil"][0]) * 0.55
    mass = v_steel * 0.97 * 7.65e-3 + v_former * 1.4e-3 + v_cu * 8.96e-3
    p.save(group="sensor", density=7.0, mass_g=round(mass, 1),
           material=dict(tr="M270-50A elektrik sacı, emaye bakır tel, PBT makara", en="M270-50A electrical steel, enamelled copper wire, PBT former"),
           process=dict(tr="0,5 mm sacdan 10 sac; makara üstüne kalıplanır, 14 dişe tel sarılır", en="Ten 0.5 mm sheets; the former is moulded on, wire is wound on the 14 teeth"),
           fit=dict(tr="Tahrik karşısı kapağının Ø80 H7 yuvasına oturur, üç M4 vidanın pulları kenarına basar; çevrilerek ayarlanır", en="Sits in the NDE shield's 80 H7 seat, held at its rim by the washers of three M4 screws; can be turned for adjustment"),
           note=dict(tr="Bir sargısı 10 kHz ile uyarılır; rotorun lobları geçtikçe sinüs ve kosinüs sargılarındaki gerilim değişir. Evirici bu ikisinin oranından mıknatısların açısını okur.",
                     en="One winding is fed with 10 kHz; as the rotor's lobes pass, the voltage in the sine and cosine windings changes. From the ratio of the two the inverter reads the magnets' angle."),
           data=[num("Diş sayısı", "Teeth", n, OURS), num("Uyarma", "Excitation", "7 V, 10 kHz", OURS), num("Bir turda sinyal", "Signal periods in a turn", r["pole_pairs"], CALC, "rotorun lob sayısı", "the rotor's lobes"),
                 num("Tel", "Wire", f"Ø{RES['wire']} mm", OURS)])
    return p, former


def pin_x():
    return (np.arange(RES["pins"]) - (RES["pins"] - 1) / 2) * 2.5


def cap_screw(p, d, P, L, dk, k, s, t, Z, th, thread_from=0.8, grip_r=0.35):
    """ISO 4762: a cylinder head with a hexagon socket; seat at z = 0, shank to -L."""
    m = 72
    fz = Z.on(p)
    rs = d / 2 - 0.04
    head = turn(p, outline([(dk / 2, k, R(0.06 * d + 0.15), Z), (dk / 2, 0.0, C(0.12), Z), (rs + grip_r, 0.0, None, Z), (rs, -grip_r, None, Z), (rs, -L, C(0.75 * P), Z), (0.0, -L, None, None), (0.0, k, None, Z)]), m)
    return head - hex_socket(p, s, k, t, fz, m) - runout_cutter(p, float(d), P, -L, -max(thread_from, grip_r + 0.1), m, th)


def resolver_screw():
    I = interfaces().get("shield_nde", {}).get("resolver_stator_seat", {}).get("clamps")
    pts = I["points"] if I else [[44 * cos(radians(a)), 44 * sin(radians(a)), D.RESOLVER["z0"]] for a in (90, 210, 330)]
    p = Part("resolver_screw", tr="Resolver vidası ve pulu", en="Resolver screw with washer")
    Z = Finish(ZINC_FLAKE, COATED, 0.05)
    th = p.face(ZINC_FLAKE, ROLLED_THREAD, params=(1.0,))
    tw = 1.0
    w = turn(p, outline([(6.0, tw, C(0.2), Z), (6.0, 0.0, C(0.2), Z), (2.2, 0.0, C(0.15), Z), (2.2, tw, C(0.15), Z)]), 128).translate((0, 0, 0.05))
    b = cap_screw(p, 4, 0.7, 10.0, 7.0, 4.0, 3.0, 2.0, Z, th).translate((0, 0, tw + 0.05))
    emit(p, w), emit(p, b)
    ang = turned_by_hand(len(pts), 9, spread=30)
    p.save(instances=[stand(q, (0, 0, -1), a) for q, a in zip(pts, ang)], group="fasteners", density=RHO_STEEL, mass_g=round(p.volume() * RHO_STEEL / 1000, 2),
           material=dict(tr="Çelik 8.8, çinko lamel kaplama", en="Steel 8.8, zinc flake"), process=dict(tr="Soğuk şişirilir, dişi haddelenir", en="Cold headed, thread rolled"),
           fit=dict(tr="M4×10, 2,5 Nm (varsayım); pulu statorun kenarına 2 mm biner", en="M4×10, 2.5 Nm (assumption); its washer reaches 2 mm over the stator's rim"),
           note=dict(tr="Resolver statorunu yerinde tutar. Gevşetilince stator yuvasında döner: açısı eviriciyle ölçülerek ayarlanır, sonra vida sıkılır.", en="Holds the resolver's stator. Loosened, the stator turns in its seat: its angle is set while the inverter measures, then the screw is tightened."),
           data=[num("Vida", "Screw", "M4×10 – 8.8", STD, "ISO 4762"), num("Pul", "Washer", "4.3 × 12 × 1 mm", STD, "ISO 7093-1"), num("Sıkma torku", "Tightening torque", "2.5 Nm", OURS)])
    return p, b


# ================================================================================================ spring, seal, o-rings
SPRING = dict(waves=5, t=0.50, free=3.8, gap=2.0)


def spring_load():
    """Preload of the single-turn wave spring at its working height (the maker's formula for a single turn with a gap,
    f = P K Dm3 ID / (E b t3 N4 OD), K = 2.90 for five waves) and the stress in it."""
    w, q = D.WAVE_SPRING, SPRING
    h = w["z1"] - w["z0"]
    b, dm, E, K = (w["D"] - w["d"]) / 2, (w["D"] + w["d"]) / 2, 206e3, 2.90
    P = (q["free"] - h) * E * b * q["t"] ** 3 * q["waves"] ** 4 / (K * dm ** 3) * w["D"] / w["d"]
    return dict(P=P, S=3 * pi * P * dm / (4 * b * q["t"] ** 2 * q["waves"] ** 2), h=h)


def wave_spring():
    w, q = D.WAVE_SPRING, SPRING
    p = Part("wave_spring", tr="Dalgalı yay", en="Wave spring")
    f = p.face(BLACK_OXIDE, COATED, params=(0.02,))
    fe = p.face(BLACK_OXIDE, CUT_EDGE, params=(q["t"], 1.0))
    t, r0, r1 = q["t"], w["d"] / 2 + 0.05, w["D"] / 2 - 0.05
    zc, A = 0.5 * (w["z0"] + w["z1"]), (w["z1"] - w["z0"] - t) / 2
    e = 0.18                                            # rolled wire: rounded edges
    a = np.linspace(0, pi / 2, 6)
    sec = []
    for (cr, cz, s0) in ((r1 - e, t / 2 - e, 0), (r0 + e, t / 2 - e, 1), (r0 + e, -t / 2 + e, 2), (r1 - e, -t / 2 + e, 3)):
        for u in a + s0 * pi / 2:
            sec.append((cr + e * cos(u), cz + e * sin(u), cos(u), sin(u)))
    sec = np.array(sec)
    k = len(sec)
    half = q["gap"] / (r0 + r1)
    th = np.linspace(half, 2 * pi - half, 720)
    z0, dz = zc + A * np.cos(q["waves"] * th), -A * q["waves"] * np.sin(q["waves"] * th)
    c, s = np.cos(th)[:, None], np.sin(th)[:, None]
    rr = sec[None, :, 0]
    V = np.stack([rr * c, rr * s, z0[:, None] + sec[None, :, 1] * np.ones_like(c)], 2)
    tilt = dz[:, None] / rr
    N = np.stack([sec[None, :, 2] * c + sec[None, :, 3] * tilt * s, sec[None, :, 2] * s - sec[None, :, 3] * tilt * c, sec[None, :, 3] * np.ones_like(c)], 2)
    N /= np.linalg.norm(N, axis=2, keepdims=True)
    n = len(th)
    i, j = np.meshgrid(np.arange(n - 1), np.arange(k), indexing="ij")
    A_, B_ = (i * k + j).ravel(), (i * k + (j + 1) % k).ravel()
    T = np.concatenate([np.stack([A_, B_, B_ + k], 1), np.stack([A_, B_ + k, A_ + k], 1)])
    Vf, Nf = V.reshape(-1, 3), N.reshape(-1, 3)
    p.add(Vf, Nf, orient(Vf, Nf, T), f)
    tri = np.asarray(mf.triangulate([sec[:, :2]]), np.int64)
    for i, sg in ((0, -1.0), (n - 1, 1.0)):
        nn = np.tile([-sin(th[i]) * sg, cos(th[i]) * sg, 0], (k, 1))
        p.add(V[i], nn, orient(V[i], nn, tri), fe)
    L = spring_load()
    p.save(group="bearings", density=7.85, mass_g=round(p.volume() * 7.85e-3, 2), material=dict(tr="Yay çeliği C75S, brünir", en="Spring steel C75S, black oxide"),
           process=dict(tr="Yassı tel kenarı üstüne sarılır, dalga verilir, ısıl işlem görür", en="Flat wire coiled on edge, waves formed, heat treated"),
           fit=dict(tr="Tahrik karşısı kapağının omzuyla rulmanın dış bileziği arasında, 2,2 mm'ye sıkışık durur", en="Between the non-drive-end shield's shoulder and the bearing's outer ring, compressed to 2.2 mm"),
           note=dict(tr="İki rulmana sürekli hafif bir eksenel ön yük verir: bilyeler hızlanırken de kaymadan yuvarlanır, rulman sessiz çalışır. Mil ısınıp uzadığında yay esneyerek yer açar.",
                     en="Keeps a light axial preload on both bearings: the balls roll without skidding even while speeding up, and the bearings run quietly. When the shaft warms and grows, the spring gives way."),
           data=[num("Ön yük", "Preload", f"{round(L['P'], -1):.0f} N", CALC, "tek sarımlı dalga yay formülü, 5 dalga, K = 2,90", "single-turn wave spring formula, 5 waves, K = 2.90"),
                 num("Serbest ve çalışma yüksekliği", "Free and working height", f"{q['free']} / {L['h']:.1f} mm", OURS), num("Gerilme", "Stress", f"{round(L['S'], -1):.0f} MPa", CALC, "aynı formülden", "from the same formula"),
                 num("Tel", "Wire", f"{(w['D'] - w['d']) / 2:g} × {t:g} mm", OURS)])
    return p


def seal_de():
    """DIN 3760 type A, 35 x 50 x 8: rubber-covered steel case, lip and garter spring to the oil (+z); in its fitted
    shape, the lip opened by the shaft."""
    q = D.SEAL
    z0, z1 = q["z0"], q["z1"]
    rs = next(s[2] for s in D.SHAFT if "seal" in s[3]) / 2
    p = Part("seal_de", tr="Mil keçesi", en="Radial shaft seal")
    G = Finish(RUBBER_BLACK, MOULDED, 0.12, 2.0)
    S = Finish(STEEL, PLATED, 0.4)
    m = 256
    ro = q["D"] / 2
    # rubber: outside, bottom (air side), membrane, lip, spring groove, inside of the cup
    zl = z0 + 4.3                                       # where the lip touches the shaft
    zs, rg, gr = zl - 0.45, rs + 2.62, 0.785             # the garter spring's middle, its groove
    c = [(ro, z1 - 0.7, R(0.4), G), (ro, z0 + 0.9, R(0.5), G), (ro - 0.55, z0, R(0.3), G), (rs + 1.35, z0, R(0.5), G),
         (rs + 1.15, z0 + 1.7, R(0.8), G), (rs + 1.30, zl - 2.15, R(0.6), G),
         (rs + 0.0, zl - 0.06, None, G), (rs + 0.0, zl + 0.06, None, G), (rs + 1.35, zl + 1.42, R(0.35), G), (rs + 2.75, zl + 1.42, R(0.35), G),
         (rs + 2.75, zs + gr + 0.02, None, G)]
    t = np.linspace(radians(90), radians(268), 21)
    c += [(rg + gr * cos(u), zs + gr * sin(u), None, G) for u in t[:-1]]
    c += [(rg + gr * cos(t[-1]), zs + gr * sin(t[-1]), None, G), (rs + 2.55, zs - 0.95, R(0.12), G), (rs + 2.30, z0 + 2.3, R(0.9), G), (rs + 3.2, z0 + 1.55, R(0.4), G), (ro - 1.95, z0 + 1.55, R(0.35), G), (ro - 1.95, z1 - 0.7, None, G)]
    rubber = turn(p, outline(c), m)
    # the steel case: an L whose upright leg stands bare inside the cup
    k = [(ro - 0.95, z1 - 0.25, C(0.12), S), (ro - 0.95, z0 + 0.75, R(1.2), S), (rs + 3.0, z0 + 0.75, C(0.1), S), (rs + 3.0, z0 + 1.60, C(0.1), S),
         (ro - 1.80, z0 + 1.60, R(0.5), S), (ro - 1.80, z1 - 0.25, C(0.12), S)]
    case = turn(p, outline(k), m)
    rubber = rubber - case
    emit(p, rubber)
    v_r = p.volume()
    emit(p, case)
    v_c = p.volume() - v_r
    # the garter spring: a coil bent into a ring
    f = p.face(STAINLESS, WIRE, params=(0.3,))
    rw, rc, rt = 0.15, 0.62, rg
    turns = int(2 * pi * rt / 0.335)
    steps, sides = 14, 6
    n = turns * steps
    u = np.linspace(0, 2 * pi, n, endpoint=False)
    v = u * turns
    er = np.stack([np.cos(u), np.sin(u), 0 * u], 1)
    et = np.stack([-np.sin(u), np.cos(u), 0 * u], 1)
    ez = np.array([0, 0, 1.0])
    rad = np.cos(v)[:, None] * er + np.sin(v)[:, None] * ez
    P0 = rt * er + rc * rad + [0, 0, zs]
    tg = np.roll(P0, -1, 0) - np.roll(P0, 1, 0)
    tg /= np.linalg.norm(tg, axis=1, keepdims=True)
    bi = np.cross(tg, rad)
    bi /= np.linalg.norm(bi, axis=1, keepdims=True)
    no = np.cross(bi, tg)
    ph = np.linspace(0, 2 * pi, sides, endpoint=False)
    N = np.cos(ph)[None, :, None] * no[:, None] + np.sin(ph)[None, :, None] * bi[:, None]
    V = P0[:, None] + rw * N
    i, j = np.meshgrid(np.arange(n), np.arange(sides), indexing="ij")
    A, B = (i * sides + j).ravel(), (((i + 1) % n) * sides + j).ravel()
    A1, B1 = (i * sides + (j + 1) % sides).ravel(), (((i + 1) % n) * sides + (j + 1) % sides).ravel()
    T = np.concatenate([np.stack([A, B, B1], 1), np.stack([A, B1, A1], 1)])
    Vf, Nf = V.reshape(-1, 3), N.reshape(-1, 3)
    uv = np.stack([np.repeat(np.arange(n) * 2 * pi * rc / steps, sides), np.tile(ph * rw, n)], 1)
    p.add(Vf, Nf, orient(Vf, Nf, T), f, uv)
    v_s = p.volume() - v_r - v_c
    speed = pi * 2 * rs / 1000 * D.MAX_RPM / 60
    p.save(group="bearings", density=1.9, mass_g=round(v_r * 1.9e-3 + v_c * 7.85e-3 + v_s * 7.9e-3, 1),
           material=dict(tr="FKM kauçuk, çelik gövde, paslanmaz yay", en="FKM rubber, steel case, stainless spring"),
           process=dict(tr="Kauçuk çelik gövdenin üstüne vulkanize edilir, dudağı kesilir, yayı takılır", en="Rubber vulcanised onto the steel case, its lip trimmed, the spring put in"),
           fit=dict(tr="Kapağın Ø50 H8 yuvasına preslenir; dudağı milin sertleştirilmiş, taşlanmış yüzeyine gergin oturur", en="Pressed into the shield's 50 H8 seat; its lip rides under tension on the shaft's hardened, ground track"),
           note=dict(tr="Dişli kutusunun yağını motorun dışında tutar. Dudağını halka biçimli bir yay mile bastırır. Milin yüzeyi sarmal iz bırakmadan taşlanır, çünkü sarmal bir iz yağı içeri pompalardı.",
                     en="Keeps the gearbox's oil out of the motor. A ring-shaped spring presses its lip to the shaft. The shaft is ground without lead there, because a spiral mark would pump the oil in."),
           data=[num("Ölçü", "Size", "35 × 50 × 8 mm", STD, "DIN 3760 / ISO 6194-1"), num("Dudaktaki hız, 18 000 d/dk", "Speed at the lip, 18 000 rpm", f"{speed:.0f} m/s", CALC, comma(f"π × {2 * rs:g} mm × 300 d/s; NBR için çok yüksek, FKM için de sınıra yakındır"), f"π × {2 * rs:g} mm × 300 rev/s; far too fast for NBR and near the limit of FKM too"),
                 num("Altındaki mil yüzeyi", "Shaft surface under it", ("yaklaşık 55 HRC, Ra 0,25 µm", "about 55 HRC, Ra 0.25 µm"), OURS, "indüksiyonla sertleştirilmiş, dalma taşlanmış", "induction hardened, plunge ground"),
                 num("Yayın sarım sayısı", "Turns of the garter spring", turns, OURS)])
    return p


def oring_section(cord, height, n=20):
    """A cord squeezed between two flats to `height`: flat top and bottom, half-round sides, the same area (rubber does
    not shrink). Points and normals (x across, y along the squeeze), counter-clockwise."""
    flat = (pi / 4 * cord ** 2 - pi / 4 * height ** 2) / height
    r = height / 2
    a = np.linspace(-pi / 2, pi / 2, n)
    right = np.stack([flat / 2 + r * np.cos(a), r * np.sin(a)], 1)
    left = -right
    return np.concatenate([right, left]), np.concatenate([np.stack([np.cos(a), np.sin(a)], 1), -np.stack([np.cos(a), np.sin(a)], 1)]), flat + height


def oring_mesh(p, f, rm, zc, cord, height, radial_squeeze=True, m=360):
    """A ring of the squeezed cord: rm its middle radius, zc its middle plane."""
    P, N, w = oring_section(cord, height)
    k = len(P)
    if radial_squeeze:
        rz, nn = np.stack([rm + P[:, 1], zc + P[:, 0]], 1), np.stack([N[:, 1], N[:, 0]], 1)
    else:
        rz, nn = np.stack([rm + P[:, 0], zc + P[:, 1]], 1), N
    t = np.linspace(0, 2 * pi, m, endpoint=False)
    c, s = np.cos(t), np.sin(t)
    V = np.stack([np.outer(c, rz[:, 0]), np.outer(s, rz[:, 0]), np.tile(rz[:, 1], (m, 1))], 2).reshape(-1, 3)
    NN = np.stack([np.outer(c, nn[:, 0]), np.outer(s, nn[:, 0]), np.tile(nn[:, 1], (m, 1))], 2).reshape(-1, 3)
    i, j = np.meshgrid(np.arange(m), np.arange(k), indexing="ij")
    A, B = (i * k + j).ravel(), (((i + 1) % m) * k + j).ravel()
    A1, B1 = (i * k + (j + 1) % k).ravel(), (((i + 1) % m) * k + (j + 1) % k).ravel()
    T = np.concatenate([np.stack([A, B, B1], 1), np.stack([A, B1, A1], 1)])
    p.add(V, NN, orient(V, NN, T), f)
    return w


ORING_META = dict(material=dict(tr="HNBR 70 Shore A", en="HNBR 70 Shore A"), process=dict(tr="Kalıpta vulkanize edilir", en="Compression moulded"))


def orings():
    out = []
    # on the sleeve: squeezed between the groove's floor and the housing's bore
    from machined import SLEEVE
    for relaxed in (False, True):
        p = Part("oring_sleeve_free" if relaxed else "oring_sleeve", tr="Gömlek o-ringi" + (" (serbest)" if relaxed else ""), en="Sleeve o-ring" + (" (relaxed)" if relaxed else ""))
        f = p.face(RUBBER_GREEN, MOULDED, params=(0.08, 1.5))
        r0, r1 = SLEEVE["groove_d"] / 2, D.HOUSING_ID / 2
        h = r1 - r0
        cord = D.ORING_CORD
        w = oring_mesh(p, f, r0 + (cord if relaxed else h) / 2, D.ORING_Z[1], cord, cord - 1e-6 if relaxed else h, True, 440)
        p.save(instances=[rot_z(0), rot_z(0, D.ORING_Z[0] - D.ORING_Z[1])], group="housing", density=1.25, mass_g=round(p.volume() * 1.25e-3, 1), **ORING_META,
               fit=dict(tr=comma(f"Kanalda {h:.2f} mm'ye ezilir; kanal genişliği {SLEEVE['groove_w']:g} mm"), en=f"Squeezed to {h:.2f} mm in its groove; the groove is {SLEEVE['groove_w']:g} mm wide"),
               note=dict(tr="Soğutma suyunu kanalın iki ucunda tutar. Gömlek gövdeye takılırken önce giren o-ring su deliğinin ağzından geçer; o ağzın kenarı, halkayı kesmesin diye yuvarlatılmıştır." if not relaxed else "Takılmadan önceki yuvarlak kesit.",
                         en="Keeps the coolant in at both ends of the channel. While the sleeve goes in, the first o-ring passes the mouth of a coolant port, and that mouth's edge is rounded so that it does not cut the ring." if not relaxed else "Its round section before it is fitted."),
               data=[num("Kordon", "Cord", f"{cord:g} mm", OURS), num("Ezilme", "Squeeze", f"{100 * (1 - h / cord):.0f} %", CALC, comma(f"1 − {h:.2f} / {cord:g}"), f"1 − {h:.2f} / {cord:g}"),
                     num("Kanalın doluluğu", "Fill of the groove", f"{100 * pi / 4 * cord ** 2 / (h * SLEEVE['groove_w']):.0f} %", CALC, "kordon kesiti / kanal kesiti", "section of the cord / section of the groove")])
        out.append(p)
    g = interfaces().get("shield_nde", {}).get("cover_face", {})
    if g:
        q, z = g["oring_groove"], g["z"]
        p = Part("oring_resolver", tr="Resolver kapağı o-ringi", en="Resolver cover o-ring")
        f = p.face(RUBBER_GREEN, MOULDED, params=(0.08, 1.5))
        h, cord = q["depth"], q["cord"]
        P, N, w = oring_section(cord, h)
        rm = q["inner_d"] / 2 + w / 2 + 0.02              # it lies on the groove's inner wall
        oring_mesh(p, f, rm, z + h / 2, cord, h, False, 360)
        p.save(group="sensor", density=1.25, mass_g=round(p.volume() * 1.25e-3, 2), **ORING_META,
               fit=dict(tr=comma(f"Yüz kanalında {h:g} mm'ye ezilir, {q['inner_d'] - 1:g} × {cord:g}"),
                        en=f"Squeezed to {h:g} mm in a face groove, {q['inner_d'] - 1:g} × {cord:g}"),
               note=dict(tr="Resolveri sudan ve tozdan korur.", en="Keeps water and dust away from the resolver."),
               data=[num("Kordon", "Cord", f"{cord:g} mm", OURS), num("Ezilme", "Squeeze", f"{100 * (1 - h / cord):.0f} %", CALC, comma(f"1 − {h:g} / {cord:g}"), f"1 − {h:g} / {cord:g}")])
        out.append(p)
    g = dict(interfaces().get("terminal_cover", {}).get("gasket", {}))
    if g and not g.get("path_xz"):
        g["path_xz"] = gasket_path()
    if g:
        out.append(terminal_gasket(g, interfaces()["terminal_cover"]["underside_y"]))
    return out


def gasket_path(step=0.25):
    """The groove's centre line in the terminal lid, taken from the castings' own shape of the box's cavity: the line at
    GASKET_OFF outside it."""
    import castings as K
    from contourpy import contour_generator
    b = D.TERMINAL_BOX
    x, z = np.arange(b["x"][0] - 6, b["x"][1] + 6, step), np.arange(b["z"][0] - 6, b["z"][1] + 6, step)
    f = np.array([[K.box_cavity(float(u), float(v), 0.0) for u in x] for v in z])
    lines = contour_generator(x, z, f).lines(K.GASKET_OFF)
    q = max(lines, key=len)
    from shapely.geometry import Polygon
    q = Polygon(q).buffer(0.4, 16).buffer(-0.8, 16).buffer(0.4, 16).simplify(0.004)
    return np.asarray(q.exterior.coords).tolist()


def terminal_gasket(g, y0):
    """The lid's moulded cord: the squeezed section swept round the groove's centre line, in the lid's plane."""
    p = Part("oring_terminal", tr="Klemens kapağı contası", en="Terminal lid gasket")
    f = p.face(RUBBER_GREEN, MOULDED, params=(0.08, 1.5))
    q = np.asarray(g["path_xz"], float)
    if np.linalg.norm(q[0] - q[-1]) < 1e-6:
        q = q[:-1]
    from shapely.geometry import Polygon
    from shapely.geometry.polygon import orient as so
    q = np.asarray(so(Polygon(q), 1.0).exterior.coords)[:-1]
    e = np.roll(q, -1, 0) - np.roll(q, 1, 0)
    e /= np.linalg.norm(e, axis=1, keepdims=True)
    n = np.stack([e[:, 1], -e[:, 0]], 1)
    h, cord = g["groove_depth"], g["cord"]
    wide = g["groove_w"] - 0.06
    # confined in the groove: the cord fills its width, so its corners round less than a free one's
    A = min(pi / 4 * cord ** 2, 0.97 * h * wide)
    r = sqrt(max((h * wide - A) / (4 - pi), 0.02))
    r = min(r, 0.48 * h)
    sec = Shape.rounded([(-wide / 2, -h / 2), (wide / 2, -h / 2), (wide / 2, h / 2), (-wide / 2, h / 2)], r)
    k, m = len(sec.p), len(q)
    X = q[:, None, 0] + n[:, None, 0] * sec.p[None, :, 0]
    Zz = q[:, None, 1] + n[:, None, 1] * sec.p[None, :, 0]
    Yy = np.broadcast_to(y0 + h / 2 + sec.p[None, :, 1], X.shape)
    V = np.stack([X, Yy, Zz], 2).reshape(-1, 3)
    N = np.stack([n[:, None, 0] * sec.n[None, :, 0], np.broadcast_to(sec.n[None, :, 1], X.shape), n[:, None, 1] * sec.n[None, :, 0]], 2).reshape(-1, 3)
    i, j = np.meshgrid(np.arange(m), np.arange(k), indexing="ij")
    a, b = (i * k + j).ravel(), (((i + 1) % m) * k + j).ravel()
    a1, b1 = (i * k + (j + 1) % k).ravel(), (((i + 1) % m) * k + (j + 1) % k).ravel()
    T = np.concatenate([np.stack([a, b, b1], 1), np.stack([a, b1, a1], 1)])
    p.add(V, N, orient(V, N, T), f)
    p.save(group="terminals", density=1.25, mass_g=round(p.volume() * 1.25e-3, 2), **ORING_META,
           fit=dict(tr=comma(f"Kapağın oluğunda {h:g} mm'ye ezilir"), en=f"Squeezed to {h:g} mm in the lid's groove"),
           note=dict(tr="Yüksek gerilimin durduğu kutuyu suya karşı kapatır; vidalar contanın dışında kalır, delikleri sızdırmaz.",
                     en="Closes the box that holds the high voltage against water; the screws stay outside it, so their holes cannot leak."),
           data=[num("Kordon", "Cord", f"{cord:g} mm", OURS), num("Ezilme", "Squeeze", f"{100 * (1 - h / cord):.0f} %", CALC, comma(f"1 − {h:g} / {cord:g}"), f"1 − {h:g} / {cord:g}")])
    return p


# ================================================================================================ covers' screws, dowels, ports
def cover_bolts():
    """The resolver cover's six M5 flange bolts and the terminal lid's eight M5 cap screws, on the holes castings.py cut."""
    I = interfaces()
    out = []
    g = I.get("shield_nde", {}).get("cover_face", {}).get("screws")
    if g:
        p, body, q = flange_bolt("bolt_resolver", 5, 12.0, "Resolver kapağının cıvatası", "Bolt of the resolver cover", mark="8.8", thread_from=1.2)
        pts = [(x, y, g["head_seat_z"]) for x, y, _ in g["points"]]
        F = bolt_numbers(5, 0.8, 5.0, 0.12, 8.0)
        p.save(instances=[stand(c, g["outward"], a) for c, a in zip(pts, turned_by_hand(len(pts), 12))], group="fasteners", density=RHO_STEEL, mass_g=round(body.volume() * RHO_STEEL / 1000, 2),
               material=dict(tr="Çelik 8.8, çinko lamel kaplama", en="Steel 8.8, zinc flake"), process=dict(tr="Soğuk şişirilir, dişi haddelenir", en="Cold headed, thread rolled"),
               fit=dict(tr="M5×12, 5 Nm (varsayım)", en="M5×12, 5 Nm (assumption)"), note=dict(tr="Kapağı o-ringin üstüne kapatır; altısı da aynı torkla, karşılıklı sıkılır.", en="Closes the cover onto its o-ring; all six are tightened alike, crosswise."),
               data=[num("Cıvata", "Bolt", "M5×12 – 8.8", STD, "EN 1662, ISO 898-1"), num("Sıkma torku", "Tightening torque", "5 Nm", OURS), num("Ön yükleme", "Preload", f"{F / 1000:.1f} kN", CALC, "VDI 2230, sürtünme 0,12 (varsayım)", "VDI 2230, friction 0.12 (assumed)")])
        out.append(p)
    g = I.get("housing", {}).get("terminal_box", {}).get("lid_screws")
    if g:
        p = Part("bolt_terminal", tr="Klemens kapağının vidası", en="Screw of the terminal lid")
        Z = Finish(ZINC_FLAKE, COATED, 0.05)
        th = p.face(ZINC_FLAKE, ROLLED_THREAD, params=(1.0,))
        body = cap_screw(p, 5, 0.8, 16.0, 8.5, 5.0, 4.0, 2.5, Z, th, thread_from=1.0)
        emit(p, body)
        y = g["head_seat_y"]
        F = bolt_numbers(5, 0.8, 5.5, 0.12, 6.9)
        p.save(instances=[stand((c[0], y, c[2]), g["outward"], a) for c, a in zip(g["points"], turned_by_hand(len(g["points"]), 13, spread=30))], group="fasteners", density=RHO_STEEL, mass_g=round(body.volume() * RHO_STEEL / 1000, 2),
               material=dict(tr="Çelik 8.8, çinko lamel kaplama", en="Steel 8.8, zinc flake"), process=dict(tr="Soğuk şişirilir, dişi haddelenir", en="Cold headed, thread rolled"),
               fit=dict(tr="M5×16, 5,5 Nm (varsayım)", en="M5×16, 5.5 Nm (assumption)"), note=dict(tr="Yüksek gerilim kutusunu kapatır; ancak gerilim kesildikten sonra sökülür. Araçlarda kapağın açıldığını bildiren bir güvenlik hattı (HVIL) da bulunur; bu modelde yoktur.", en="Closes the high-voltage box; it is undone only after the voltage has been cut. Cars also have an interlock line (HVIL) that reports an opened lid; this model has none."),
               data=[num("Vida", "Screw", "M5×16 – 8.8", STD, "ISO 4762, ISO 898-1"), num("Sıkma torku", "Tightening torque", "5.5 Nm", OURS), num("Ön yükleme", "Preload", f"{F / 1000:.1f} kN", CALC, "VDI 2230, sürtünme 0,12 (varsayım)", "VDI 2230, friction 0.12 (assumed)")])
        out.append(p)
    g = I.get("shield_de", {}).get("gearbox_face", {}).get("dowels")
    if g:
        out += dowels(I["shield_de"]["gearbox_face"])
    return out


def dowels(face):
    """The gearbox's two locating pins on the DE shield: one round, which fixes the place, and one flattened towards the
    other, which fixes the angle only, so that the distance between the holes cannot force the joint. The torque goes
    through the friction of the bolted faces; the pins locate."""
    g, scr = face["dowels"], face["screws"]["points"]
    r, L = g["d"] / 2, 20.0
    z = g["points"][0][2] - g["depth"] + 0.3                 # where the pins stand; they show L + 0.3 - depth above the face
    # what the six M8 hold by friction alone
    mu, T = 0.15, peak_torque()["T"]
    hold = len(scr) * bolt_numbers(8, 1.25, 24, 0.12, 13.0) * mu * hypot(*scr[0][:2]) / 1000
    carry = [num("Yüzlerin sürtünmeyle taşıdığı tork (katsayı 0,15, varsayım)", "Torque the faces hold by friction (0.15, assumed)", f"{round(hold, -2):.0f} Nm", CALC,
                 f"altı M8, 24 Nm; yüzler arası sürtünme 0,15 (varsayım); yarıçap {hypot(*scr[0][:2]):.0f} mm", f"six M8 at 24 Nm; friction between the faces 0.15 (assumed); radius {hypot(*scr[0][:2]):.0f} mm"),
             num("Motorun en büyük torku", "The motor's peak torque", f"{T:.0f} Nm", CALC, "500 A'de, iki boyutlu alan çözümü", "at 500 A, two-dimensional field solution")]
    out = []
    for flat, c in zip((False, True), g["points"]):
        p = Part("dowel_de_flat" if flat else "dowel_de", tr="Merkezleme pimi, yassı" if flat else "Merkezleme pimi, yuvarlak", en="Locating pin, flattened" if flat else "Locating pin, round")
        G, E = Finish(STEEL, GROUND, 0.0, 0.4, 4.0), Finish(STEEL, TURNED, 0.05, 0.4, 0.8)
        body = turn(p, outline([(r - 0.55, L, R(0.5), E), (r, L - 1.6, R(1.0), G), (r, 1.4, R(0.6), E), (r - 0.45, 0.0, R(0.3), E), (0.0, 0.0, None, None), (0.0, L, None, E)]), 96)
        turn_ = 0.0
        if flat:
            # above the shield's face only two lands stay round, across the line to the other pin: 2.6 wide of 8
            f = p.face(STEEL, GROUND, axis=(0, 0, 1), params=(0.0, 0.4, 25.0))
            keep = sink(Shape.rounded([(1.3, -3.78), (3.05, -1.0), (3.05, 1.0), (1.3, 3.78), (1.3, 6.0), (-1.3, 6.0), (-1.3, 3.78), (-3.05, 1.0), (-3.05, -1.0), (-1.3, -3.78), (-1.3, -6.0), (1.3, -6.0)],
                                      [0.05, 0.6, 0.6, 0.05, 0.05, 0.05, 0.05, 0.6, 0.6, 0.05, 0.05, 0.05]), [(0.0, L + 1.0, f), (0.0, g["depth"] + 0.3, f)], f)
            body = body - (bar(p, r + 1.0, g["depth"] + 0.3, L + 1.0, f, 96) - keep)
            turn_ = degrees(atan2(c[1], c[0]))                # its local x along the line to the other pin
        emit(p, body)
        m = np.array(rot_z(turn_, z), float).reshape(3, 4)
        m[0, 3], m[1, 3] = c[0], c[1]
        p.save(instances=[m.reshape(-1).tolist()], group="fasteners", density=RHO_STEEL, mass_g=round(body.volume() * RHO_STEEL / 1000, 2),
               material=dict(tr="Çelik, sertleştirilmiş", en="Steel, hardened"),
               process=dict(tr="Taşlanır; dışarıda kalan yarısının iki yanı düz taşlanır" if flat else "Taşlanır", en="Ground; the half that stands out is ground flat on two sides" if flat else "Ground"),
               fit=dict(tr="Kapağa preslenir, Ø8 m6/H7", en="Pressed into the shield, 8 m6/H7"),
               note=dict(tr="Yalnız açıyı tutar: öbür pime bakan iki yanı boşaltılmıştır. İkisi de yuvarlak olsaydı deliklerin arasındaki küçücük bir ölçü farkı montajı sıkıştırırdı." if flat else
                            "Dişli kutusunu her seferinde aynı yere oturtur: bu pim yeri, karşısındaki yassı pim açıyı belirler. Torku pimler değil, altı M8 cıvatanın birbirine bastırdığı yüzlerin sürtünmesi taşır.",
                         en="Holds the angle only: the two sides that face the other pin are relieved. Were both round, the smallest difference in the distance of the holes would jam the joint." if flat else
                            "Seats the gearbox in the same place every time: this pin fixes the place, the flattened one opposite the angle. The torque is not carried by the pins but by the friction of the faces that six M8 bolts press together."),
               data=[num("Pim", "Pin", "8 m6 × 20", OURS if flat else STD, "ISO 8734 pimin yassıltılmışı" if flat else "ISO 8734", "an ISO 8734 pin, flattened" if flat else "ISO 8734")] + carry)
        out.append(p)
    return out


PORT = dict(ro=9.9, ri=8.5, first=13.0, bend=68.0, radius=27.0, last=37.0, bead=1.25)


def coolant_port():
    """A bent stainless tube pressed into its boss: seat at z = 0, the outside of the boss up +z, bent towards +x (which
    `stand` lays upwards). A rolled collar stops it on the spot face; one bead stops the hose, one holds it."""
    I = interfaces().get("housing", {}).get("coolant_ports") or [dict(point=[-133, -53, -52], outward=[-1, 0, 0]), dict(point=[133, -53, 52], outward=[1, 0, 0])]
    q = PORT
    p = Part("coolant_port", tr="Su borusu", en="Coolant pipe")
    S = Finish(STAINLESS, PLATED, 0.4)
    E = Finish(STAINLESS, TURNED, 0.08, 0.4, 1.6)
    hole = I[0].get("press_d") or I[0].get("core", 19.0)
    ro, ri, rin = q["ro"], q["ri"], hole / 2 + 0.01
    arc = q["radius"] * radians(q["bend"])
    s0, s1 = q["first"], q["first"] + arc
    L = s1 + q["last"]
    grid = np.linspace(s0, s1, 46)
    up, h = q["bead"], 1.5
    # straightened: the outline over the length s, walked from the hose's end down the outside, back up the bore
    c = [(ro - 0.25, L, R(0.3), E), (ro, L - 1.4, R(0.8), S)]
    for m_ in (L - 5.0, L - 26.0):                        # the two beads: a rolled wave
        c += [(ro, m_ + 2.0, R(0.9), S), (ro + up, m_ + 0.55, R(1.0), S), (ro + up, m_ - 0.55, R(1.0), S), (ro, m_ - 2.0, R(0.9), S)]
    c += [(ro, z, None, S) for z in grid[::-1]]
    c += [(ro, 5.0, R(0.9), S), (ro + 2.6, 3.0, R(1.0), S), (ro + 2.6, 0.02, R(0.8), S), (rin, 0.02, None, E), (rin, -11.8, None, E), (rin - 0.45, -13.0, R(0.15), E),
          (ri, -13.0, C(0.2), S)]
    c += [(ri, z, None, S) for z in grid]
    c += [(ri, L, C(0.3), S)]
    m = 128
    V, N, T, F = turn(p, outline(c), m, soup=True)
    s = V[:, 2]
    t = np.clip((s - s0) / q["radius"], 0, radians(q["bend"]))
    # the axis and its frame at s: forwards (sin t, 0, cos t), sideways (cos t, 0, -sin t)
    Px = q["radius"] * (1 - np.cos(t)) + np.maximum(s - s1, 0) * np.sin(radians(q["bend"]))
    Pz = np.minimum(s, s0) + q["radius"] * np.sin(t) + np.maximum(s - s1, 0) * np.cos(radians(q["bend"]))
    W = np.stack([Px + np.cos(t) * V[:, 0], V[:, 1], Pz - np.sin(t) * V[:, 0]], 1)
    M = np.stack([np.cos(t) * N[:, 0] + np.sin(t) * N[:, 2], N[:, 1], -np.sin(t) * N[:, 0] + np.cos(t) * N[:, 2]], 1)
    body = solid(W, M, orient(W, M, T), F)
    emit(p, body)
    v = p.volume()
    # the sealant that squeezed out under the collar
    X = Finish(EPOXY, PLAIN)
    r = ro + 2.45
    emit(p, turn(p, outline([(r, 0.75, R(0.2), X), (r + 0.75, 0.25, R(0.25), X), (r + 0.95, 0.0, None, X), (r - 0.8, 0.0, None, X), (r - 0.8, 0.75, None, X)]), m) - body)
    from machined import coolant
    k = coolant()
    p.save(instances=[stand(w["point"], w["outward"], a) for w, a in zip(I, (0.0, 0.0))], group="housing", density=7.9, mass_g=round(v * 7.9e-3, 1),
           material=dict(tr="Paslanmaz çelik boru 1.4301", en="Stainless steel tube 1.4301"), process=dict(tr="Bükülür, boncukları haddelenir, gövdeye preslenir", en="Bent, its beads rolled, pressed into the housing"),
           fit=dict(tr="Gövdenin deliğine sızdırmazlık yapıştırıcısıyla preslenir, yakası işlenmiş yüze dayanır", en="Pressed into the housing's bore with sealant, its collar against the machined face"),
           note=dict(tr="Soğutma suyunun girdiği ve çıktığı borulardan biri; ikisi aynıdır. Hortum uçtaki boncuğun üstünden geçirilip ikinci boncuğa dayanır, kelepçe ikisinin arasında sıkılır.",
                     en="One of the two pipes the coolant enters and leaves by; they are alike. The hose goes over the bead at the end up to the second one, and its clamp sits between them."),
           data=[num("Debi", "Flow", f"{k['flow']:.0f} l/min", OURS), num("Borudaki su hızı", "Speed in the pipe", f"{k['flow'] / 60000 / (pi * (ri / 1000) ** 2):.1f} m/s", CALC, "debi / boru kesiti", "flow / bore section"),
                 num("Suyun taşıdığı her kW için ısınması", "Coolant warming per kW it carries", f"{k['dT_per_kW']:.1f} K", CALC, f"{k['flow']:.0f} l/dk, 50/50 su-glikol", f"{k['flow']:.0f} l/min, 50/50 water-glycol"),
                 num("Boru", "Tube", f"Ø{2 * ro:.1f} × {ro - ri:.1f} mm", OURS), num("Hortum", "Hose", "19 mm", OURS)])
    return p, body


# ================================================================================================ the terminal box
# From the winding's lug a turned copper post rises through the housing's window inside a plastic sleeve; the bar on its
# top runs to the terminal's threaded insert, where an M8 bolt from above clamps bar and cable lug. No stud: the cables
# leave along -z, and with the bolts out nothing stands in their way. One long M6 clamps bar, post and lug. Every bare part at the window stands in a well
# of the terminal block, so that no bare metal has less than 8 mm to the housing over the plastic's surface.
LINK = dict(t=3.0, y=136.0, post_d=12.0, post_bore=6.6, end_r=6.2, pad_r=9.0, bend=80.0, r=3.5, flat=6.3, coat=0.5)
TB = dict(seat=147.2, body_z=(-80.5, -59.0), x=50.0, wall=1.1, well_r=6.5, rim=146.3, barrier=160.0)
INSERT = dict(collar=8.5, s=12.0, bore=10.0, thread=9.0)      # steel M8 insert: collar radius, hexagon in the plastic, depths
LUG_T = 3.5                   # the cable lug's palm
PH = (("U", -1), ("V", 0), ("W", 1))


def link_current(rms=500.0):
    """How the links were sized: the copper's own temperature rise with no heat leaving it, at the peak current."""
    A = 2 * LINK["end_r"] * LINK["t"]
    J = rms / A
    rate = 1.95e-8 * (J * 1e6) ** 2 / (385 * 8960)        # copper at 60 C: resistivity / (specific heat x density)
    return dict(A=A, J=J, K_per_s=rate, K_10s=10 * rate, post=pi / 4 * (LINK["post_d"] ** 2 - LINK["post_bore"] ** 2))


def slice_mesh(V, N, T, F, cuts):
    """Cuts triangles at the planes x = c (the bend lines' grid), normals interpolated: what a flat piece needs before
    it is folded. Pieces share no vertices; the last array says for each vertex where its piece's middle lies."""
    VV, NN, TT, FF, MM, n = [], [], [], [], [], 0
    for t, f in zip(T, F):
        P, Q = V[t], N[t]
        lo, hi = P[:, 0].min(), P[:, 0].max()
        inner = [c for c in cuts if lo + 1e-9 < c < hi - 1e-9]
        polys = [(P, Q)]
        for c in inner:
            nxt = []
            for p, q in polys:
                d = p[:, 0] - c
                if d.min() >= -1e-12 or d.max() <= 1e-12:
                    nxt.append((p, q))
                    continue
                L, M = ([], []), ([], [])
                m = len(p)
                for i in range(m):
                    j = (i + 1) % m
                    side = (d[i] <= 0, d[i] >= 0)
                    for s_, box_ in ((0, L), (1, M)):
                        if side[s_]:
                            box_[0].append(p[i]), box_[1].append(q[i])
                    if d[i] * d[j] < 0:
                        a, b = (i, j) if tuple(p[i]) < tuple(p[j]) else (j, i)      # the same point from both sides
                        w = d[a] / (d[a] - d[b])
                        x, y = p[a] + w * (p[b] - p[a]), q[a] + w * (q[b] - q[a])
                        x[0] = c
                        for box_ in (L, M):
                            box_[0].append(x), box_[1].append(y)
                for box_ in (L, M):
                    if len(box_[0]) >= 3:
                        nxt.append((np.array(box_[0]), np.array(box_[1])))
            polys = nxt
        for p, q in polys:
            k = len(p)
            VV.append(p), NN.append(q), MM.append(np.full(k, p[:, 0].mean()))
            for i in range(1, k - 1):
                TT.append((n, n + i, n + i + 1)), FF.append(f)
            n += k
    N = np.concatenate(NN)
    return np.concatenate(VV), N / np.linalg.norm(N, axis=1, keepdims=True), np.array(TT), np.array(FF), np.concatenate(MM)


def link_path():
    """The bar's middle line in the (z, y) plane as a function of the flat length u from the post's axis."""
    q = LINK
    b, r = radians(q["bend"]), q["r"]
    y0, y1 = q["y"] + q["t"] / 2, TB["seat"] + q["t"] / 2
    L = (y1 - y0 - 2 * r * (1 - cos(b))) / sin(b)
    s = [q["flat"], q["flat"] + r * b, q["flat"] + r * b + L, q["flat"] + 2 * r * b + L]
    z1 = D.LEAD_Z + q["flat"]
    run = 2 * r * sin(b) + L * cos(b)
    u_pad = s[3] + (D.TERMINAL_Z - (z1 + run))

    def at(u):
        """(z, y, angle of the bar) for arrays of u."""
        u = np.asarray(u, float)
        a = np.clip((u - s[0]) / r, 0, b) - np.clip((u - s[2]) / r, 0, b)
        z, y = D.LEAD_Z + np.minimum(u, s[0]), np.full_like(u, y0)
        p = np.clip(u - s[0], 0, r * b) / r
        z, y = z + r * np.sin(p), y + r * (1 - np.cos(p))
        l = np.clip(u - s[1], 0, L)
        z, y = z + l * cos(b), y + l * sin(b)
        p2 = np.clip(u - s[2], 0, r * b) / r
        z, y = z + r * (np.sin(b) - np.sin(b - p2)), y + r * (np.cos(b - p2) - np.cos(b))
        z = z + np.maximum(u - s[3], 0)
        return z, y, a
    return at, s, u_pad


def folded(part, poly, thick, face, holes=(), edge=0.3):
    """A flat outline (u, v) of sheet, its edges broken, bent along the link's path; v is x of the machine."""
    at, s, _ = link_path()
    shp = Shape.of(poly)
    h = thick / 2
    m = sink(shp, [(-edge, h, face), (0.0, h - edge, face), (0.0, -h + edge, face), (-edge, -h, face)], face)
    for (u, v, r) in holes:
        m = m - sink(Shape.circle(r).moved(u, v), [(edge * 0.8, h + 1e-6, face), (0.0, h - 0.8 * edge, face), (0.0, -h + 0.8 * edge, face), (edge * 0.8, -h - 1e-6, face)], face)
    g = m.to_mesh64()
    P, T = np.asarray(g.vert_properties), np.asarray(g.tri_verts).astype(int)
    cuts = np.concatenate([np.linspace(s[0], s[1], 17), np.linspace(s[2], s[3], 17)])
    V, N, T, F, u = slice_mesh(P[:, :3], P[:, 3:6], T, np.full(len(T), face), cuts)
    z, y, a = at(V[:, 0])
    c, q = np.cos(a), np.sin(a)
    W = np.stack([V[:, 1], y + c * V[:, 2], z - q * V[:, 2]], 1)                 # u -> along the path, thickness -> its normal
    # layers off the middle are stretched or squeezed in a bend: a normal's share along the path goes the other way
    r = LINK["r"]
    curve = np.where((u > s[0]) & (u < s[1]), 1 / r, 0) - np.where((u > s[2]) & (u < s[3]), 1 / r, 0)
    nu = N[:, 0] / (1 - curve * V[:, 2])
    M = np.stack([N[:, 1], q * nu + c * N[:, 2], c * nu - q * N[:, 2]], 1)
    M /= np.linalg.norm(M, axis=1, keepdims=True)
    return solid(W, M, orient(W, M, T), F)


def upright(m, x, y, z):
    """A solid modelled on +z set upright: its z becomes the machine's y."""
    return m.transform(np.array([[1.0, 0, 0, x], [0, 0, 1.0, y], [0, -1.0, 0, z]]))


def link_outline(side):
    from shapely.geometry import LineString, Point
    at, s, up = link_path()
    v1 = D.TERMINAL_X[side + 1] - D.LEAD_X[side + 1]
    e, p = LINK["end_r"], LINK["pad_r"]
    a, b = (LINK["flat"] - 0.5, 0.0), (s[3] + 1.0, v1)
    body = LineString([(0, 0), a, b, (up, v1)]).buffer(e, quad_segs=48, join_style="round")
    pad = Point(up, v1).buffer(p, 64).union(LineString([(s[3] + 3.0, v1), (up, v1)]).buffer(p, cap_style="flat"))
    poly = body.union(pad)
    return poly.buffer(3.0, quad_segs=32).buffer(-5.0, quad_segs=32).buffer(2.0, quad_segs=32).simplify(0.0005), (up, v1)


def phase_link():
    from shapely import affinity
    from shapely.geometry import box
    p = Part("phase_link", tr="Faz bağlantıları", en="Phase links")
    ft = p.face(TIN, PLATED, params=(0.4,))
    fo = p.face(HV_ORANGE, COATED, params=(0.15,))
    Tn = Finish(TIN, TURNED, 0.10, 0.4, 1.6)
    q = LINK
    at, s, up = link_path()
    B = []
    v_cu = 0.0
    for name, k in PH:
        poly, (u1, v1) = link_outline(k)
        x0 = D.LEAD_X[k + 1]
        bar_ = folded(p, poly, q["t"], ft, holes=((0.0, 0.0, q["post_bore"] / 2), (u1, v1, 4.2)))
        post = turn(p, outline([(q["post_d"] / 2, q["y"] + 0.4, None, Tn), (q["post_d"] / 2, D.LEAD_Y, C(0.4), Tn), (q["post_bore"] / 2, D.LEAD_Y, C(0.3), Tn), (q["post_bore"] / 2, q["y"] + 0.4, None, Tn)]), 96)
        body = bar_ + upright(post, 0, 0, D.LEAD_Z)
        body = body.translate((x0, 0, 0))
        emit(p, body)
        v_cu += body.volume()
        skin = poly.buffer(q["coat"], quad_segs=24).intersection(box(q["flat"] + 1.0, -60, s[2] + 1.9, 60)).buffer(-1.6, 24).buffer(1.6, 24)
        coat = folded(p, skin, q["t"] + 2 * q["coat"], fo, edge=0.4).translate((x0, 0, 0))
        emit(p, coat - body)
        B.append(body)
    c = link_current()
    F = bolt_numbers(6, 1.0, 9.0, 0.12, 8.0)
    p.save(group="terminals", density=8.96, mass_g=round(v_cu * 8.96e-3, 1),
           material=dict(tr="Cu-ETP bakır, kalaylı; ortası turuncu epoksi kaplı", en="Cu-ETP copper, tinned; orange epoxy between the ends"),
           process=dict(tr="Bara sacdan kesilip bükülür, tornalanmış bakır burca kaynatılır, kalaylanır, ortası kaplanır", en="The bar is cut and bent from sheet, joined to a turned copper post, tinned, and coated between its ends"),
           fit=dict(tr="Altta M6×35 cıvata barayı, burcu ve sargının pabucunu birlikte sıkar (9 Nm, varsayım); üstte M8 cıvata barayı kablo pabucuna sıkar (20 Nm, varsayım)", en="Below, one M6×35 clamps bar, post and the winding's lug together (9 Nm, assumption); above, an M8 bolt clamps the bar to the cable lug (20 Nm, assumption)"),
           note=dict(tr="Üç fazın akımını sargıdan kablolara taşır. Ayrı parçadır, çünkü sargının ucu gövdeden dışarı çıksaydı stator gövdeden sökülemezdi.",
                     en="Carry the three phase currents from the winding to the cables. They are separate parts because a lead that stuck out of the housing would keep the stator from ever coming out."),
           data=[num("Bara kesiti", "Section of the bar", f"{c['A']:.0f} mm²", CALC, comma(f"{2 * q['end_r']:g} × {q['t']:g} mm"), f"{2 * q['end_r']:g} × {q['t']:g} mm"),
                 num("Akım yoğunluğu, 500 A", "Current density at 500 A rms", f"{c['J']:.1f} A/mm²", CALC, "500 A / kesit", "500 A / section"),
                 num("Tepe akımda ısınma hızı", "Warming at the peak current", f"{c['K_per_s']:.1f} K/s", CALC, "ısı hiç kaçmazsa: ρJ²/(c·γ); 10 saniyelik tepe için boyutlandı", "if no heat escaped: ρJ²/(c·γ); sized for a ten-second peak"),
                 num("Burcun kesiti", "Section of the post", f"{c['post']:.0f} mm²", CALC, "Ø12 dış, Ø6,6 delik", "12 outside, 6.6 bore"),
                 num("Temas kuvveti", "Contact force", f"{F / 1000:.0f} kN", CALC, "M6, 9 Nm, sürtünme 0,12 (varsayım)", "M6, 9 Nm, friction 0.12 (assumed)")])
    return p, B


def link_bolt():
    p = Part("link_bolt", tr="Faz bağlantısının cıvatası", en="Bolt of a phase link")
    Z = Finish(ZINC_FLAKE, COATED, 0.05)
    th = p.face(ZINC_FLAKE, ROLLED_THREAD, params=(1.0,))
    body = cap_screw(p, 6, 1.0, 35.0, 10.0, 6.0, 5.0, 3.0, Z, th, thread_from=11.0)
    emit(p, body)
    y = LINK["y"] + LINK["t"]
    p.save(instances=[stand((x, y, D.LEAD_Z), (0, 1, 0), a) for x, a in zip(D.LEAD_X, (11, 47, 28))], group="terminals", density=RHO_STEEL, mass_g=round(body.volume() * RHO_STEEL / 1000, 2),
           material=dict(tr="Çelik 8.8, çinko lamel kaplama", en="Steel 8.8, zinc flake"), process=dict(tr="Soğuk şişirilir, dişi haddelenir", en="Cold headed, thread rolled"),
           fit=dict(tr="M6×35, 9 Nm (varsayım); pabucun altındaki pres somuna girer", en="M6×35, 9 Nm (assumption); into the clinch nut under the lug"),
           note=dict(tr="Sargının ucunu bakır bağlantıya sıkar. Yukarıdan, gövdenin penceresinden sıkılır; başı plastik bir kuyunun içinde, kapağın altında durur.",
                     en="Clamps the winding's end to the copper link. Tightened from above through the housing's window; its head stands in a plastic well under a cap."),
           data=[num("Cıvata", "Bolt", "M6×35 – 8.8", STD, "ISO 4762, ISO 898-1"), num("Sıkma torku", "Tightening torque", "9 Nm", OURS)])
    return p, body


def terminal_block():
    """PPS block with three M8 threaded inserts, barriers between the phases and, in front, three wells whose sleeves reach through
    the housing's window round the links' posts."""
    from shapely.geometry import Point, box
    from shapely.ops import unary_union
    I = interfaces().get("housing", {}).get("terminal_box", {}).get("terminal_block_pad", {})
    y0 = I.get("face_y", 134.0)
    scr = [(q[0], q[2]) for q in I.get("screws", {}).get("points", [[-18, 134, -72], [18, 134, -72]])]
    p = Part("terminal_block", tr="Klemens bloğu", en="Terminal block")
    M = Finish(PPS, MOULDED, 0.25, 3.0)
    f = M.on(p)
    q, t = LINK, TB
    # in plan the block is drawn with v = -z, so that it stands upright on y after `upright`
    P = lambda x, z: (x, -z)
    rect = lambda x0, x1, z0, z1: box(x0, -z1, x1, -z0)
    rnd = lambda g, r: g.buffer(-r, quad_segs=10).buffer(r, quad_segs=10)
    soft = lambda g, r: g.buffer(r, quad_segs=10).buffer(-r, quad_segs=10)
    up = lambda m: upright(m, 0.0, 0.0, 0.0)

    def tall(g, a, b, top=0.3, foot=0.0):
        """An upright prism of a plan shape between two heights, its top edge broken."""
        parts = []
        for h in getattr(g, "geoms", [g]):
            from shapely.geometry import Polygon
            o = sink(Shape.of(Polygon(h.exterior)), [(-top, b, f), (0.0, b - top, f), (0.0, a, f)] if top > 0 else [(0.0, b, f), (0.0, a, f)], f)
            for r in h.interiors:
                o = o - sink(Shape.of(Polygon(r)), [(top, b + 1e-6, f), (0.0, b - top, f), (0.0, a - 1, f)] if top > 0 else [(0.0, b + 1, f), (0.0, a - 1, f)], f)
            parts.append(o)
        return mf.Manifold.batch_boolean(parts, mf.OpType.Add)
    zb = t["body_z"]
    add, cut = [], []
    add.append(tall(rnd(rect(-t["x"], t["x"], zb[0], zb[1]), 3.0), y0, t["seat"] - 0.2, 0.5))
    add.append(tall(rnd(rect(-t["x"], t["x"], -84.8, zb[1]), 2.5), y0, y0 + 2.5, 0.4))
    # the step down to the apron over the window, the apron itself
    add.append(tall(rnd(rect(-30.0, 30.0, -86.9, -80.0), 0.5), y0 - 4.0, y0 + 2.4, 0.3) - tall(rnd(rect(-60, 60, -85.7, -50), 0.4), y0 - 9.0, y0, 0.0))
    xs = [D.LEAD_X[k + 1] for _, k in PH]
    wells = [Point(*P(x, D.LEAD_Z)).buffer(t["well_r"] + t["wall"], 48) for x in xs]
    apron = soft(unary_union([*wells, rect(-29.6, 29.6, D.LEAD_Z, -86.0)]), 2.0)
    add.append(tall(rnd(apron, 0.5), y0 - 4.0, y0 - 1.0, 0.0))
    for x in xs:
        c = Point(*P(x, D.LEAD_Z))
        w = c.buffer(t["well_r"] + t["wall"], 48).difference(c.buffer(t["well_r"], 48))
        w = w.difference(rect(x - 30, x + 30, D.LEAD_Z + 2.0, 0))                    # open towards the terminals
        add.append(tall(rnd(w, 0.5), y0 - 2.0, t["rim"], 0.3))
        add.append(up_tube(p, M, x, D.LEAD_Z, FRAME["bore"] / 2 - 0.15, q["post_d"] / 2 + 0.2, 119.0, y0 - 1.0))   # dips into the window frame's bore
        cut.append(tall(c.buffer(q["post_d"] / 2 + 0.2, 48), D.LEAD_Y, y0 + 1.0, 0.0))
    # barriers: a tower over each fixing screw and a wall through it
    for x, z in scr:
        tower = Point(*P(x, z)).buffer(6.6, 48)
        wall = rect(x - 1.1, x + 1.1, -84.9, zb[1] + 0.6)
        add.append(tall(soft(rnd(unary_union([tower, wall]), 0.5), 1.0), y0 + 1.0, t["barrier"], 0.4))
        cut.append(tall(Point(*P(x, z)).buffer(4.6, 40), y0 + 5.0, t["barrier"] + 5, 0.0))
        cut.append(tall(Point(*P(x, z)).buffer(2.75, 32), y0 - 5, y0 + 6.0, 0.0))
    # hollowed from below between the lands, round the inserts
    for x in D.TERMINAL_X:
        h = rnd(rect(x - 7.5 if abs(x) > 1 else -9.0, x + 5.0 if x > 1 else (x + 7.5 if x < -1 else 9.0), -78.0, -61.5), 1.0).difference(Point(*P(x, D.TERMINAL_Z)).buffer(INSERT["s"] / 2 / cos(pi / 6) + 0.8, 40))
        h = rnd(h, 0.6)
        for g in getattr(h, "geoms", [h]):
            if g.area > 3:
                cut.append(tall(g, y0 - 1, y0 + 8.0, 0.4))
    body = mf.Manifold.batch_boolean(add, mf.OpType.Add) - mf.Manifold.batch_boolean(cut, mf.OpType.Add)
    # threaded inserts: the collar the bar is clamped on, a hexagon that cannot turn in the plastic, a blind M8 thread
    S = Finish(TIN, TURNED, 0.10, 0.4, 1.6)
    fs, th = S.on(p), p.face(TIN, ROLLED_THREAD)
    ys, n = t["seat"], INSERT
    hr = n["s"] / 2 / cos(pi / 6)
    hexa = Shape.rounded([(hr * cos(a), hr * sin(a)) for a in np.radians(np.arange(6) * 60 + 30)], 0.4)
    blank = turn(p, outline([(n["collar"], ys, C(0.25), S), (n["collar"], ys - 1.7, None, S), (0.0, ys - 1.7, None, None), (0.0, ys, None, S)]), 96)
    blank = blank + sink(hexa, [(0.0, ys - 1.0, fs), (0.0, y0 + 1.0, fs)], fs)
    r1 = 4.0 - 0.5413 * 1.25
    core = turn(p, outline([(4.2 + 1.0, ys + 1.0, None, S), (r1, ys - (4.2 - r1), None, S), (r1, ys - n["bore"], None, S), (0.0, ys - n["bore"], None, None), (0.0, ys + 1.0, None, S)]), 96)
    # the same helix as the bolt's (terminal_nut): stand() turns the bolt a quarter turn against the block's frame
    z0 = ys + LINK["t"] + LUG_T + TERMINAL_BOLT["z0"] + 1.25 / 4
    rod = helicoid(8.08, 1.25, z0 - 4 * 1.25, ys + 2.0, 96, th, crest_over=0.0) ^ bar(p, 6.0, ys - n["thread"], ys + 1.5, th, 96)
    # each thread starts where the bolt's head happened to stop: turned together, so that they still match
    studs = mf.Manifold.batch_boolean([(blank - (core + rod).rotate((0, 0, a))).translate((x, -D.TERMINAL_Z, 0)) for x, a in zip(D.TERMINAL_X, TERMINAL_BOLT["turn"])], mf.OpType.Add)
    whole = mf.Manifold.batch_boolean([blank.translate((x, -D.TERMINAL_Z, 0)) for x in D.TERMINAL_X], mf.OpType.Add)     # with their bores filled: no plastic in the thread
    body, studs = up(body - whole), up(studs)
    emit(p, body)
    v = p.volume()
    emit(p, studs)
    w = p.volume() - v
    # letters of the phases on the front of the seats
    F = bolt_numbers(8, 1.25, 20.0, 0.12, 13.0)
    p.save(group="terminals", density=1.65, mass_g=round(v * 1.65e-3 + w * 7.85e-3, 1),
           material=dict(tr="PPS-GF40; dişli burçlar çelik, kalaylı", en="PPS-GF40; threaded inserts of steel, tinned"),
           process=dict(tr="Dişli burçların üstüne enjeksiyonla kalıplanır; altıgen gövdeleri plastiğin içinde dönemez", en="Injection moulded over the threaded inserts; their hexagonal bodies cannot turn in the plastic"),
           fit=dict(tr="Gövdedeki dört işlenmiş yüzeye oturur, iki M5 vidayla bağlanır", en="Stands on four milled lands in the housing, held by two M5 screws"),
           note=dict(tr="Üç fazı birbirinden ve gövdeden yalıtır; aralardaki duvarlar kaçak akımın yüzeyde alacağı yolu uzatır. Kablolar yatay çıktığı için bağlantı saplamalı değil cıvatalıdır: cıvatalar sökülünce pabuçların önünde engel kalmaz.",
                     en="Insulates the three phases from each other and from the housing; the walls between lengthen the way a leakage current would have to take over the surface. The cables leave sideways, so the joints have bolts and not studs: once the bolts are out nothing stands in the lugs' way."),
           data=[num("Çıplak metalden gövdeye yüzey yolu", "Creepage from bare metal to the housing", "≥ 8 mm", OURS, "800 V için hedefimiz: IEC 60664-1, kirlilik derecesi 2, malzeme grubu III; kuyuların kenarı üstünden, kapakları takılıyken", "our aim for 800 V: IEC 60664-1, pollution degree 2, material group III; over the wells' rims with their caps on"),
                 num("Dişli burcun dişi", "Thread of the insert", ("M8, kör delik", "M8, blind"), STD, "ISO 68-1"),
                 num("Cıvatanın giren diş boyu", "Thread the bolt goes in", f"{TERMINAL_BOLT['L'] - TERMINAL_BOLT['t'] - LINK['t'] - LUG_T:.1f} mm", CALC, "16 − 1,6 pul − 3,5 pabuç − 3 bara mm; burç çelik olduğu için çapı kadarı yeter", "16 − 1.6 washer − 3.5 lug − 3 bar mm; one diameter is enough because the insert is steel"),
                 num("Temas kuvveti", "Contact force", f"{F / 1000:.0f} kN", CALC, "20 Nm, sürtünme 0,12 (varsayım)", "20 Nm, friction 0.12 (assumed)")])
    return p, body, studs


def up_tube(p, M, x, z, ro, ri, y0, y1):
    """An upright tube in the block's own frame (plan: x, -z; height along z)."""
    m = turn(p, outline([(ro, y1, None, M), (ro, y0, R(0.3), M), (ri, y0, R(0.3), M), (ri, y1, None, M)]), 96)
    return m.translate((x, -z, 0))


# M8 x 16, ISO 4017, with its washer (ISO 7089): t the washer, k and s the head; z0 the phase of its thread below the
# washer's seat; turn: where each head stopped, which is also how far each insert's thread is turned
TERMINAL_BOLT = dict(L=16.0, t=1.6, k=5.3, s=13.0, washer=(4.2, 8.0), lift=0.02, turn=(17.0, 41.0, 8.0))
TERMINAL_BOLT["z0"] = TERMINAL_BOLT["lift"] * 2 + TERMINAL_BOLT["t"] - TERMINAL_BOLT["L"] - 3 * 1.25


def terminal_nut():
    """The M8 bolt with its washer that clamps cable lug and bar on the insert's collar (the part's name is older than
    the bolt: a stud and a nut stood here first)."""
    p = Part("terminal_nut", tr="Klemens cıvatası ve pulu", en="Terminal bolt with washer")
    Z = Finish(ZINC_FLAKE, COATED, 0.05)
    f, th = Z.on(p), p.face(ZINC_FLAKE, ROLLED_THREAD, params=(1.0,))
    q, m, P = TERMINAL_BOLT, 96, 1.25
    ri, ro = q["washer"]
    w = turn(p, outline([(ro, q["t"], C(0.2), Z), (ro, 0.0, C(0.2), Z), (ri, 0.0, C(0.15), Z), (ri, q["t"], C(0.15), Z)]), 128).translate((0, 0, q["lift"]))
    # the bolt with its seat at z = 0: hexagon with a turned chamfer, washer face, fillet, a thread that ends in a runout
    k, hr, rs = q["k"], q["s"] / 2 / cos(pi / 6), 4.0 - 0.06
    prism = sink(Shape.rounded([(hr * cos(a), hr * sin(a)) for a in np.radians(np.arange(6) * 60 + 30)], 0.3), [(0.0, k + 1, f), (0.0, 0.4, f)], f)
    rc = q["s"] / 2 - 0.1
    dome = turn(p, outline([(rc, k, R(0.2), Z), (rc + 3.0, k - 3.0 * tan(radians(30)), None, Z), (rc + 3.0, 0.2, None, Z), (0.0, 0.2, None, None), (0.0, k, None, Z)]), m)
    face_ = turn(p, outline([(5.9, 0.6, None, Z), (5.9, 0.0, C(0.1), Z), (0.0, 0.0, None, None), (0.0, 0.6, None, Z)]), m)
    shank = turn(p, outline([(rs, 0.3, None, Z), (rs, -q["L"], C(0.75 * P), Z), (0.0, -q["L"], None, None), (0.0, 0.3, None, Z)]), m)
    neck = turn(p, outline([(rs + 0.40, 0.3, None, Z), (rs + 0.40, 0.0, None, Z), (rs, -0.40, None, Z), (rs - 1.0, -0.40, None, Z), (rs - 1.0, 0.3, None, Z)]), m)
    body = (prism ^ dome) + face_ + shank + neck - runout_cutter(p, 8.0, P, -q["L"], -2.2, m, th)
    g = letters("8.8", 2.0)
    for poly in getattr(g, "geoms", [g]):
        body = body + slab(p, poly, k - 0.3, k + 0.2, f, f, f)
    body = body.translate((0, 0, q["t"] + 2 * q["lift"]))
    emit(p, w), emit(p, body)
    F, As = bolt_numbers(8, P, 20.0, 0.12, 13.0), pi / 4 * (8 - 0.9382 * P) ** 2
    seat = TB["seat"] + LINK["t"] + LUG_T
    p.save(instances=[stand((x, seat, D.TERMINAL_Z), (0, 1, 0), a) for x, a in zip(D.TERMINAL_X, q["turn"])], group="terminals", density=RHO_STEEL, mass_g=round(p.volume() * RHO_STEEL / 1000, 2),
           material=dict(tr="Çelik 8.8, çinko lamel kaplama", en="Steel 8.8, zinc flake"), process=dict(tr="Soğuk şişirilir, dişi haddelenir", en="Cold headed, thread rolled"),
           fit=dict(tr="M8×16, 20 Nm (varsayım); kablo pabucunu ve barayı dişli burcun yakasına sıkar", en="M8×16, 20 Nm (assumption); clamps the cable lug and the bar on the insert's collar"),
           note=dict(tr="Kabloyu motora bağlar; motor araçtan sökülürken açılan bağlantı budur. Akım cıvatadan değil, birbirine bastırdığı pabuç ile baradan geçer. Gevşek kalırsa yüzlerce amper temas yerini ısıtır; bu yüzden sıkma torku kayda geçirilir.",
                     en="Joins the cable to the motor; this is the joint that is undone when the motor leaves the car. The current does not pass through the bolt but through the lug and the bar it presses together. Left loose, hundreds of amperes would heat the contact, which is why its torque is put on record."),
           data=[num("Cıvata", "Bolt", "M8×16 – 8.8", STD, "ISO 4017, ISO 898-1"), num("Pul", "Washer", "8.4 × 16 × 1.6 mm", STD, "ISO 7089"), num("Sıkma torku", "Tightening torque", "20 Nm", OURS),
                 num("Ön yükleme", "Preload", f"{F / 1000:.0f} kN", CALC, "VDI 2230, sürtünme 0,12 (varsayım)", "VDI 2230, friction 0.12 (assumed)"),
                 num("Cıvatada gerilme", "Stress in the bolt", f"{F / As:.0f} MPa", CALC, "ön yük / 36,6 mm² (ISO 898-1); 8.8 akma sınırı 640", "preload / 36.6 mm² (ISO 898-1); 8.8 yields at 640")])
    return p, w + body


FRAME = dict(bore=14.2, r_in=118.6, r_out=119.9, flange_x=37.3, flange_z=(-107.7, -84.4), top=129.6, play=0.15)


def window_frame():
    """A moulded plug in the housing's lead window: from inside it lies on the bore with a thin flange, three bores let the
    links' posts (or a 14 mm socket) through, two clips hold it over the window's outer rim. Nothing of it lies below
    radius 118.6, so the stator slides out past it."""
    I = interfaces().get("housing", {}).get("terminal_box", {}).get("lead_window", {})
    x1, (z0, z1), rc = I.get("x", [-30.8, 30.8])[1], I.get("z", [-105.0, -87.5]), I.get("corner_r", 5.0)
    y_top = I.get("y", [116.0, 128.0])[1]
    q = FRAME
    p = Part("window_frame", tr="Pencere yalıtım çerçevesi", en="Window insulating frame")
    M = Finish(PPS, MOULDED, 0.25, 3.0)
    f = M.on(p)
    def rr(hx, za, zb, r):                               # plan shapes with v = -z, as in the terminal block
        return Shape.rounded([(-hx, -zb), (hx, -zb), (hx, -za), (-hx, -za)], r)
    up = lambda m: upright(m, 0.0, 0.0, 0.0)
    g = q["play"]
    plug = up(sink(rr(x1 - g, z0 + g, z1 - g, rc - g), [(-0.4, q["top"], f), (0.0, q["top"] - 0.4, f), (0.0, 108.0, f)], f))
    lid = up(sink(rr(q["flange_x"], *q["flange_z"], 4.0), [(0.0, 124.0, f), (0.0, 108.0, f)], f))
    m = 400
    wide = lambda r, a, b: bar(p, r, a, b, f, m)
    lid = lid ^ (wide(q["r_out"], -112.0, -80.0))
    body = (plug + lid) - wide(q["r_in"], -115.0, -78.0)
    cut = []
    for _, k in PH:
        x = D.LEAD_X[k + 1]
        cut.append(up(sink(Shape.circle(q["bore"] / 2).moved(x, -D.LEAD_Z), [(0.5, q["top"] + 1e-3, f), (0.0, q["top"] - 0.5, f), (0.0, 108.0, f)], f)))
    # the clips: a tongue between two slits at each end, its nose over the window's rim
    zm = 0.5 * (z0 + z1)
    add = []
    for s in (-1, 1):
        for zs in (zm - 3.0, zm + 3.0):
            cut.append(up(sink(Shape.rounded([(s * 30.0 - 1.9, -zs - 0.45), (s * 30.0 + 1.9, -zs - 0.45), (s * 30.0 + 1.9, -zs + 0.45), (s * 30.0 - 1.9, -zs + 0.45)], 0.2), [(0.0, q["top"] + 1, f), (0.0, 121.5, f)], f)))
        xo = x1 - g
        nose = Shape.rounded([(-1.0, y_top + 0.12), (xo + 0.85, y_top + 0.12), (xo + 0.85, y_top + 0.42), (xo - 0.1, q["top"] - 0.1), (-1.0, q["top"] - 0.1)][:5], [0.02, 0.12, 0.15, 0.1, 0.02])
        prism = sink(nose, [(0.0, 2.45, f), (0.0, -2.45, f)], f)               # drawn in (x, y), its thickness along z
        prism = prism ^ bar(p, 60.0, -3, 3, f, 24).translate((60.0 + xo - 1.3, 129.0, 0))
        if s < 0:
            prism = prism.rotate((0, 180.0, 0))
        add.append(prism.translate((0, 0, zm)))
    body = mf.Manifold.batch_boolean([body, *cut], mf.OpType.Subtract)
    body = mf.Manifold.batch_boolean([body, *add], mf.OpType.Add)
    emit(p, body)
    # what is left bare: from a lug's corner round the flange's edge to the housing's bore
    corner = np.array([D.LEAD_X[2] + 7.0, D.LEAD_Y])
    edge = np.array([q["flange_x"], sqrt((D.HOUSING_ID / 2) ** 2 - q["flange_x"] ** 2)])
    clear = float(np.linalg.norm(edge - corner))
    before = float(np.hypot(x1 - corner[0], sqrt((D.HOUSING_ID / 2) ** 2 - x1 ** 2) - corner[1]))
    post = LINK["post_d"] / 2
    creep = (y_top - 119.0) + (q["bore"] / 2 - post) + 1.0
    p.save(group="terminals", density=1.65, mass_g=round(p.volume() * 1.65e-3, 1), material=dict(tr="PPS-GF40", en="PPS-GF40"), process=dict(tr="Enjeksiyonla kalıplanır", en="Injection moulded"),
           fit=dict(tr="Gövdenin penceresine içeriden bastırılır; iki tırnağı dış kenara tutunur, üstünden klemens bloğu bastırır", en="Pushed into the housing's window from inside; two clips catch its outer rim and the terminal block holds it down"),
           note=dict(tr="Sargının çıplak pabuçlarıyla gövdenin arasına plastik koyar. Stator çekilirken yerinde kalır, çünkü 118,6 mm yarıçapın altına hiç inmez.",
                     en="Puts plastic between the winding's bare lugs and the housing. It stays in place when the stator is drawn out, because nothing of it lies below a radius of 118.6 mm."),
           data=[num("Pabuçtan gövdeye havadan yol", "Clearance from lug to housing", f"{clear:.1f} mm", CALC, comma(f"pabucun köşesinden flanşın kenarına; çerçeve olmasa {before:.1f} mm"), f"from the lug's corner to the flange's edge; {before:.1f} mm without the frame"),
                 num("Burçtan gövdeye yüzey yolu", "Creepage from post to housing", f"{creep:.0f} mm", CALC, "deliğin cidarı boyunca, iç içe geçen kovanın çevresinden", "along the bore's wall, round the sleeve that dips into it"),
                 num("İstenen en az yol", "Least distance asked for", "8 mm", OURS, "800 V için"  , "for 800 V"),
                 num("Anahtar için delik", "Bore for a socket", f"Ø{q['bore']:g} mm", OURS), num("En küçük yarıçap", "Smallest radius", f"{q['r_in']:g} mm", OURS, "statorun çıkış yolu 118,5 mm", "the stator's way out is 118.5 mm")])
    return p, body


def link_cap():
    """The touch guard over a link's bolt: a lid that closes the well, with a short skirt inside its rim."""
    p = Part("link_cap", tr="Cıvata kapağı", en="Bolt cap")
    M = Finish(HV_ORANGE, MOULDED, 0.15, 2.0)
    r, w = TB["well_r"], TB["wall"]
    body = turn(p, outline([(r + w - 0.05, 1.0, R(0.35), M), (r + w - 0.05, 0.0, C(0.1), M), (r - 0.08, 0.0, None, M), (r - 0.08, -4.2, C(0.25), M), (r - 0.95, -4.2, C(0.15), M), (r - 0.95, 0.0, R(0.2), M), (0.0, 0.0, None, None), (0.0, 1.0, None, M)]), 96)
    # the skirt is cut away where the bar enters the well; a grip for the nail on the lid
    f = M.on(p)
    cut = sink(Shape.rounded([(1.2, -9.0), (9.0, -9.0), (9.0, 9.0), (1.2, 9.0)], 0.3), [(0.0, -0.02, f), (0.0, -6.0, f)], f)
    dent = sink(Shape.rounded([(-3.2, -1.0), (3.2, -1.0), (3.2, 1.0), (-3.2, 1.0)], 0.9), [(0.35, 1.02, f), (0.0, 0.65, f)], f)
    body = body - cut - dent
    emit(p, body)
    p.save(instances=[stand((x, TB["rim"] + 0.02, D.LEAD_Z), (0, 1, 0), 0.0) for x in D.LEAD_X], group="terminals", density=1.14, mass_g=round(body.volume() * 1.14e-3, 2),
           material=dict(tr="PA66, turuncu", en="PA66, orange"), process=dict(tr="Enjeksiyonla kalıplanır", en="Injection moulded"),
           fit=dict(tr="Kuyunun ağzına bastırılır, elle çıkar", en="Pressed into the well's mouth, comes off by hand"),
           note=dict(tr="Cıvatanın başını örter. Kutunun duvarı yakındır; gerilimin havadan duvara atlamasını uzaklık değil, bu kapak önler.", en="Covers the bolt's head. The box's wall is near: it is this cap and not distance that stops a flashover through the air."),
           data=[num("Renk", "Colour", "orange", STD, "ISO 6469-3")])
    return p, body


def terminal_screw():
    p = Part("terminal_screw", tr="Klemens bloğunun vidası", en="Screw of the terminal block")
    Z = Finish(ZINC_FLAKE, COATED, 0.05)
    th = p.face(ZINC_FLAKE, ROLLED_THREAD, params=(1.0,))
    body = cap_screw(p, 5, 0.8, 12.0, 8.5, 5.0, 4.0, 2.5, Z, th, thread_from=1.0)
    emit(p, body)
    I = interfaces().get("housing", {}).get("terminal_box", {}).get("terminal_block_pad", {})
    pts = I.get("screws", {}).get("points", [[-18, 134, -72], [18, 134, -72]])
    p.save(instances=[stand((c[0], c[1] + 5.0, c[2]), (0, 1, 0), a) for c, a in zip(pts, (14, 40))], group="terminals", density=RHO_STEEL, mass_g=round(body.volume() * RHO_STEEL / 1000, 2),
           material=dict(tr="Çelik 8.8, çinko lamel kaplama", en="Steel 8.8, zinc flake"), process=dict(tr="Soğuk şişirilir, dişi haddelenir", en="Cold headed, thread rolled"),
           fit=dict(tr="M5×12, 3 Nm (varsayım)", en="M5×12, 3 Nm (assumption)"), note=dict(tr="Klemens bloğunu gövdeye bağlar. Başı, bölme duvarındaki kulenin dibinde durur; böylece faz uçlarıyla arasındaki yüzey yolu uzun kalır.", en="Holds the terminal block to the housing. Its head lies at the bottom of the tower in the barrier, which keeps the way over the surface to the phases long."),
           data=[num("Vida", "Screw", "M5×12 – 8.8", STD, "ISO 4762, ISO 898-1"), num("Sıkma torku", "Tightening torque", "3 Nm", OURS)])
    return p, body


# ================================================================================================ the high-voltage cables
# 50 mm2 screened single core: radii of conductor, insulation, braid, jacket; where each layer ends on both sides (z)
CABLE = dict(area=50.0, rc=4.95, ri=6.35, rb=6.95, rj=8.40, strand=0.41, jacket=(-190.0, -107.0), braid=(-195.0, -108.5), core=(-199.5, -104.0), wire=(-205.0, -90.5),
             barrel=(-103.5, -89.0), ro=6.75, palm_w=19.0, palm_z=9.6)
PLATE = dict(t=6.0, x=60.0, y=(140.0, 171.0), collar_r=13.2, collar=9.0, bore_r=8.75, spigot=(-106.6, -114.0))


def tube_along(P0, tang, rw, sides, f, part, up=None, uv0=0.0):
    """Round wires along polylines: P0 (wires, points, 3). Appended to the part, open ended (the ends are capped)."""
    W, K, _ = P0.shape
    t = np.gradient(P0, axis=1)
    t /= np.linalg.norm(t, axis=2, keepdims=True)
    ref = np.where(abs(t[..., 2:3]) < 0.9, np.array([0, 0, 1.0]), np.array([1.0, 0, 0])) if up is None else up
    b = np.cross(t, ref)
    b /= np.linalg.norm(b, axis=2, keepdims=True)
    n = np.cross(b, t)
    ph = np.linspace(0, 2 * pi, sides, endpoint=False)
    N = np.cos(ph)[None, None, :, None] * n[:, :, None] + np.sin(ph)[None, None, :, None] * b[:, :, None]
    V = P0[:, :, None] + rw * N
    w, i, j = np.meshgrid(np.arange(W), np.arange(K - 1), np.arange(sides), indexing="ij")
    base = w * K * sides
    A, B = base + i * sides + j, base + (i + 1) * sides + j
    A1, B1 = base + i * sides + (j + 1) % sides, base + (i + 1) * sides + (j + 1) % sides
    T = np.concatenate([np.stack([A.ravel(), B.ravel(), B1.ravel()], 1), np.stack([A.ravel(), B1.ravel(), A1.ravel()], 1)])
    Vf, Nf = V.reshape(-1, 3), N.reshape(-1, 3)
    part.add(Vf, Nf, orient(Vf, Nf, T), f, np.zeros((len(Vf), 2)))
    # caps
    for e, sg in ((0, -1.0), (K - 1, 1.0)):
        c = P0[:, e]
        ring = V[:, e]
        VV = np.concatenate([ring, c[:, None]], 1).reshape(-1, 3)
        NN = np.repeat(t[:, e] * sg, sides + 1, 0)
        w, j = np.meshgrid(np.arange(W), np.arange(sides), indexing="ij")
        q = w * (sides + 1)
        T = np.stack([(q + j).ravel(), (q + (j + 1) % sides).ravel(), (q + sides).ravel()], 1)
        part.add(VV, NN, orient(VV, NN, T), f)


def hv_cable():
    """One cable along z about its own axis (x = y = 0): conductor of separate wires, insulation, braid, jacket, and the
    crimped lug whose palm lies at y = TERMINAL seat; placed three times."""
    q = CABLE
    p = Part("hv_cable", tr="Yüksek gerilim kablosu", en="High-voltage cable")
    y_axis = interfaces().get("housing", {}).get("hv_glands", {}).get("points", [[0, 155.0, 0]])[0][1]
    J = Finish(HV_ORANGE, MOULDED, 0.12, 2.0)
    m = 160
    def layer(ro, ri, z0, z1, F, e=0.1):
        return turn(p, outline([(ro, z1, C(e), F), (ro, z0, C(e), F), (ri, z0, None, F), (ri, z1, None, F)]), m)
    emit(p, layer(q["rj"], q["rb"], *q["jacket"], J, 0.12))
    Ins = Finish(HV_ORANGE, MOULDED, 0.08, 1.0)
    emit(p, layer(q["ri"], q["rc"], *q["core"], Ins, 0.10))
    # print on the jacket
    fk = p.face(RUBBER_BLACK, PLAIN)
    g = letters("HV 50 mm² 1000 V", 2.4, "normal")
    ink = []
    for poly in getattr(g, "geoms", [g]):
        ink.append(slab(p, poly, 6.0, 9.0, fk, fk, fk))
    ink = mf.Manifold.batch_boolean(ink, mf.OpType.Add).rotate((0, 0, 90)).rotate((-90, 0, 0))            # reads along z, on the upper side
    ring = turn(p, outline([(q["rj"] + 0.012, -100, None, fk), (q["rj"] + 0.012, -200, None, fk), (q["rj"] - 0.10, -200, None, fk), (q["rj"] - 0.10, -100, None, fk)]), m)
    emit(p, ink.translate((0, 0, -155.0)) ^ ring)
    # the braid: 16 bands a way, six wires a band, over and under
    ft = p.face(TIN, WIRE, params=(0.15,))
    rw, bands, wires = 0.075, 16, 10
    rm, pitch = 0.5 * (q["ri"] + q["rb"]) + 0.02, 34.0
    for (z0, z1) in ((q["braid"][0], q["jacket"][0] + 0.8),):          # the other end lies hidden in the gland
        z = np.linspace(z0, z1, max(8, int((z1 - z0) / 0.16)))
        for way in (1, -1):
            k, w = np.meshgrid(np.arange(bands), np.arange(wires), indexing="ij")
            a0 = (2 * pi / bands * k + (w - (wires - 1) / 2) * 0.17 / rm).ravel()
            a = a0[:, None] + way * 2 * pi * (z - z0)[None] / pitch
            lift = 0.155 * np.cos(bands * 0.5 * (2 * way * 2 * pi * (z - z0)[None] / pitch + (2 * pi / bands * k).ravel()[:, None]) + (0 if way > 0 else pi))
            r = rm + lift
            tube_along(np.stack([r * np.cos(a), r * np.sin(a), np.broadcast_to(z, a.shape)], 2), None, rw, 5, ft, p)
    # the conductor's wires, packed in rings and laid up with a twist: seen where the insulation is cut back
    fc = p.face(COPPER, WIRE, params=(q["strand"],))
    rs = q["strand"] / 2
    pts = [(0.0, 0.0)]
    k = 1
    while k * 2 * rs * 0.99 + rs <= q["rc"] + 0.02:
        n = 6 * k
        rr = k * 2 * rs * 0.99
        pts += [(rr * cos(2 * pi * i / n + 0.13 * k), rr * sin(2 * pi * i / n + 0.13 * k)) for i in range(n)]
        k += 1
    pts = np.array(pts)
    rng = np.random.default_rng(2)
    for (z0, z1), lay in (((q["wire"][0], q["core"][0] + 0.6), 95.0),):
        z = np.linspace(z0, z1, 9)
        rad, ang = np.hypot(*pts.T), np.arctan2(pts[:, 1], pts[:, 0])
        a = ang[:, None] + 2 * pi * (z - z0)[None] / lay
        P0 = np.stack([rad[:, None] * np.cos(a), rad[:, None] * np.sin(a), np.broadcast_to(z, a.shape)], 2)
        P0[:, 0, 2] += rng.uniform(-0.05, 0.05, len(pts))
        tube_along(P0, None, rs, 8, fc, p)
    # what is hidden: the conductor as a bar between the visible ends
    H = Finish(COPPER, PLAIN)
    emit(p, turn(p, outline([(q["rc"] - 0.02, q["wire"][1], None, H), (q["rc"] - 0.02, q["core"][0] + 0.5, None, H), (0.0, q["core"][0] + 0.5, None, None), (0.0, q["wire"][1], None, H)]), 64))
    # the lug: barrel with two hexagon crimps, flattened into a palm
    ftp = p.face(TIN, PLATED, params=(0.3,))
    Lt = Finish(TIN, TURNED, 0.10, 0.4, 1.6)
    z0, z1 = q["barrel"]
    barrel = turn(p, outline([(q["ro"], z1, None, ftp), (q["ro"], z0, C(0.4), ftp), (q["rc"] + 0.05, z0, C(0.4), ftp), (q["rc"] + 0.05, z1 - 1.5, None, ftp), (0.0, z1 - 1.5, None, None), (0.0, z1, None, ftp)]), 128)
    ang = np.radians(np.arange(6) * 60 + 30)
    af = 2 * q["ro"] - 1.0
    hr = af / 2 / cos(pi / 6)
    for zc in (z0 + 3.7, z0 + 9.9):
        hexa = sink(Shape.rounded(np.stack([hr * np.cos(ang), hr * np.sin(ang)], 1), 0.5), [(0.9, 2.9, ftp), (0.0, 2.3, ftp), (0.0, -2.3, ftp), (0.9, -2.9, ftp)], ftp).translate((0, 0, zc))
        band = turn(p, outline([(9.0, zc + 2.85, None, ftp), (9.0, zc - 2.85, None, ftp), (q["rc"] + 0.3, zc - 2.85, None, ftp), (q["rc"] + 0.3, zc + 2.85, None, ftp)]), 128)
        barrel = barrel - (band - hexa)
    seat = TB["seat"] + LINK["t"]
    yp = seat + LUG_T / 2 - y_axis                       # the palm's middle plane under the cable's axis
    loft = lug_loft(p, ftp, q["ro"], z1, D.TERMINAL_Z - q["palm_z"], q["palm_w"] / 2, LUG_T / 2, yp)
    w = q["palm_w"] / 2
    zc = D.TERMINAL_Z
    v1 = -zc + q["palm_z"] + 0.7                         # in plan (x, -z); these two corners hide in the loft
    plan = Shape.rounded([(-w, -zc - w), (w, -zc - w), (w, v1), (-w, v1)], [w - 1e-4, w - 1e-4, 0.6, 0.6])
    palm = sink(plan, [(-0.5, LUG_T / 2, ftp), (0.0, LUG_T / 2 - 0.5, ftp), (0.0, -LUG_T / 2 + 0.5, ftp), (-0.5, -LUG_T / 2, ftp)], ftp)
    palm = upright(palm, 0, yp, 0)
    hole = upright(sink(Shape.circle(4.2), [(0.4, LUG_T / 2 + 1e-6, ftp), (0.0, LUG_T / 2 - 0.4, ftp), (0.0, -LUG_T / 2 + 0.4, ftp), (0.4, -LUG_T / 2 - 1e-6, ftp)], ftp), 0, yp, zc)
    lug = (barrel + loft + palm) - hole
    peep = sink(Shape.circle(1.2), [(0.25, q["ro"] + 0.05, ftp), (0.0, q["ro"] - 0.25, ftp), (0.0, 3.5, ftp)], ftp)
    lug = lug - upright(peep, 0, 0, z1 - 1.55)
    v0 = p.volume()
    emit(p, lug)
    v_lug = p.volume() - v0
    # shrink sleeve over the insulation's end and the barrel's first crimp
    Sh = Finish(HV_ORANGE, COATED, 0.2)
    rs0, rs1 = q["ri"] + 0.45, q["ro"] + 0.45
    sleeve_ = turn(p, outline([(rs1, z0 + 6.9, C(0.2), Sh), (rs1, z0 + 0.6, R(1.2), Sh), (rs0 + 0.2, z0 - 1.2, R(1.2), Sh), (rs0 + 0.2, -106.4, C(0.2), Sh), (q["ri"], -106.4, None, Sh), (q["ri"], z0 - 0.4, None, Sh), (q["ro"] - 0.05, z0 + 0.2, None, Sh), (q["ro"] - 0.05, z0 + 6.9, None, Sh)]), m)
    emit(p, sleeve_)
    J_ = 500.0 / q["area"]
    p.save(instances=[[1, 0, 0, x, 0, 1, 0, y_axis, 0, 0, 1, 0] for x in D.TERMINAL_X], group="terminals", density=5.2,
           mass_g=round((q["area"] * (q["wire"][1] - q["wire"][0]) * 8.96 + pi * (q["ri"] ** 2 - q["rc"] ** 2) * 98 * 1.3 + pi * (q["rj"] ** 2 - q["rb"] ** 2) * 83 * 1.3 + v_lug * 8.96 + 6.0 * 86 * 8.9) / 1000, 1),
           material=dict(tr="50 mm² ince telli bakır, silikon yalıtım, kalaylı bakır örgü, turuncu silikon kılıf", en="50 mm² fine-strand copper, silicone insulation, tinned copper braid, orange silicone jacket"),
           process=dict(tr="Kablo pabucu iki yerinden altıgen kalıpla sıkılır; burada kısa kesildi, katmanları görünsün diye kademeli soyuldu", en="The lug is crimped in two places with a hexagon die; cut short here and stripped in steps so that its layers show"),
           fit=dict(tr="Pabucunu bir M8 cıvata baraya sıkar; örgüsü rakorda çepeçevre gövdeye basar", en="An M8 bolt clamps its lug to the bar; its braid is pressed to the housing all round in the gland"),
           note=dict(tr="Bir fazın akımını taşır. Turuncu renk yüksek gerilim demektir; örgü, eviricinin hızlı anahtarlamasının yaydığı elektromanyetik paraziti içeride tutar.", en="Carries one phase. Orange means high voltage; the braid keeps in the interference that the inverter's fast switching would radiate."),
           data=[num("İletken kesiti", "Conductor", "50 mm²", OURS), num("Renk", "Colour", "orange", STD, "ISO 6469-3"), num("Akım yoğunluğu, 500 A tepe", "Current density at the 500 A peak", f"{J_:.0f} A/mm²", CALC, "500 A / 50 mm²; birkaç saniye için", "500 A / 50 mm²; for seconds"),
                 num("Tel sayısı ve çapı", "Strands", f"{len(pts)} × {q['strand']:g} mm", OURS), num("Dış çap", "Outside diameter", f"{2 * q['rj']:.1f} mm", OURS)])
    return p


def lug_loft(part, f, r, z0, z1, w, h, yp, n=18, k=128):
    """From the round barrel at z0 to the flat palm at z1: superellipses whose half axes, height and squareness move
    smoothly. Normals from the surface itself."""
    s = np.linspace(0, 1, n)
    e = s * s * (3 - 2 * s)
    under = 1 - (1 - s) ** 4                             # the underside lifts early, clear of the bar's bend below it
    top, low = r + (yp + h - r) * e, -r + (yp - h + r) * under
    a, b, c = r + (w - r) * e, 0.5 * (top - low), 0.5 * (top + low)
    p = 2 + 7.0 * e
    t = np.linspace(0, 2 * pi, k, endpoint=False) + pi / k
    ct, st = np.cos(t), np.sin(t)
    X = np.sign(ct)[None] * np.abs(ct)[None] ** (2 / p[:, None]) * a[:, None]
    Y = np.sign(st)[None] * np.abs(st)[None] ** (2 / p[:, None]) * b[:, None] + c[:, None]
    Z = np.broadcast_to((z0 + (z1 - z0) * s)[:, None], X.shape)
    P = np.stack([X, Y, Z], 2)
    d1 = np.roll(P, -1, 1) - np.roll(P, 1, 1)
    d0 = np.gradient(P, axis=0)
    N = np.cross(d1, d0)
    N /= np.maximum(np.linalg.norm(N, axis=2, keepdims=True), 1e-12)
    mid = np.stack([0 * a, c, z0 + (z1 - z0) * s], 1)[:, None]
    N *= np.sign(((P - mid) * N).sum(2, keepdims=True))
    i, j = np.meshgrid(np.arange(n - 1), np.arange(k), indexing="ij")
    A, B = (i * k + j).ravel(), (i * k + (j + 1) % k).ravel()
    T = np.concatenate([np.stack([A, B, B + k], 1), np.stack([A, B + k, A + k], 1)])
    V, M = P.reshape(-1, 3), N.reshape(-1, 3)
    T = orient(V, M, T)
    VV, NN, TT, base = [V], [M], [T], len(V)
    for i, sg in ((0, -1.0), (n - 1, 1.0)):
        q = P[i]
        tri = np.asarray(mf.triangulate([q[:, :2]]), np.int64)
        nn = np.tile([0, 0, sg], (k, 1))
        VV.append(q), NN.append(nn), TT.append(orient(q, nn, tri) + base)
        base += k
    T = np.concatenate(TT)
    return solid(np.concatenate(VV), np.concatenate(NN), T, np.full(len(T), f))


def hv_gland():
    """One milled plate that holds the three cables: spigots with o-rings in the housing's bores, rubber rings on the
    jackets, collars outside."""
    from shapely.geometry import Point, Polygon, box
    I = interfaces().get("housing", {}).get("hv_glands", {})
    q = PLATE
    pts = I.get("points", [[-36, 155, -114], [0, 155, -114], [36, 155, -114]])
    zf = I.get("face_z", -114.0)
    bore = I.get("bore", 24.0)
    scr = I.get("plate_screws", {}).get("points", [[-54.5, 147, -114], [54.5, 147, -114]])
    p = Part("hv_gland", tr="Kablo rakor plakası", en="Cable gland plate")
    T = Finish(AL_WROUGHT, TURNED, 0.12, 0.4, 1.6)
    fw = p.face(AL_WROUGHT, PLAIN)
    ff = p.face(AL_WROUGHT, FACE_MILLED, origin=(0, 155, zf - q["t"]), axis=(0, 0, -1), xdir=(1, 0, 0), params=(25.0, 0.6, 30.0, 1.6))
    fb = p.face(AL_WROUGHT, FACE_MILLED, origin=(0, 155, zf), axis=(0, 0, 1), xdir=(1, 0, 0), params=(25.0, 0.6, 30.0, 1.6))
    m = 144
    # built looking at it from outside: local z up is the machine's -z, local x is the machine's -x
    y0, y1 = q["y"]
    # outline: full height round the cables, drawn in towards the screws
    core = box(-51.5, y0, 51.5, y1)
    ears = [Point(-c[0], c[1]).buffer(6.6, 48) for c in scr]
    from shapely.ops import unary_union
    hull = unary_union([core.buffer(-4, 16).buffer(4, 16), *ears])
    hull = hull.buffer(5, quad_segs=32).buffer(-5, quad_segs=32)
    hull = hull.intersection(box(-q["x"] - 0.9, y0, q["x"] + 0.9, y1)).buffer(-1.0, 16).buffer(1.0, 16)
    plate = sink(Shape.of(hull), [(-0.6, q["t"], fw), (0.0, q["t"] - 0.6, fw), (0.0, 0.3, fw), (-0.3, 0.0, fw)], fb, ff)
    add, cut, rub, oring = [plate], [], [], []
    G = Finish(RUBBER_BLACK, MOULDED, 0.12, 2.0)
    fo = p.face(RUBBER_GREEN, MOULDED, params=(0.08, 1.5))
    t, co = q["t"], q["collar"]
    rs = bore / 2 - 0.05
    deep = zf - q["spigot"][0]                              # negative: how far the spigot reaches into the housing
    for c in pts:
        X, Y = -c[0], c[1]
        body = turn(p, outline([(q["collar_r"] - 1.2, t + co, R(0.8), T), (q["collar_r"], t + co - 4.0, R(1.5), T), (q["collar_r"], t, None, T), (q["collar_r"] - 3.0, t - 1.0, None, T), (rs, -0.0 + 0.0, None, T),
                                (rs, deep + 5.0, C(0.2), T), (rs - 1.55, deep + 5.0, R(0.3), T), (rs - 1.55, deep + 2.3, R(0.3), T), (rs, deep + 2.3, C(0.2), T), (rs, deep, C(0.8), T),
                                (q["bore_r"], deep, C(0.4), T), (q["bore_r"], t + co, C(0.5), T)]), m)
        add.append(body.translate((X, Y, 0)))
        cut.append(bar(p, q["bore_r"], deep - 1, t + co + 1, fw, m).translate((X, Y, 0)))
        rub.append(turn(p, outline([(q["bore_r"] - 0.02, t + co - 0.2, None, G), (q["bore_r"] - 0.02, t + co - 6.0, None, G), (CABLE["rj"] - 0.02, t + co - 6.0, None, G), (CABLE["rj"] - 0.02, t + co + 1.6, R(0.15), G), (CABLE["rj"] + 0.9, t + co + 1.6, R(0.5), G), (q["bore_r"] + 1.7, t + co + 0.05, R(0.3), G), (q["bore_r"] + 1.7, t + co - 0.2, None, G)]), m).translate((X, Y, 0)))
    for c in scr:
        X, Y = -c[0], c[1]
        cut.append(turn(p, outline([(3.3 + 1.4, t + 1.0, None, T), (3.3, t - 0.4, None, T), (3.3, 0.4, None, T), (3.3 + 1.4, -1.0, None, T), (0.0, -1.0, None, None), (0.0, t + 1.0, None, T)]), 64).translate((X, Y, 0)))
    metal = mf.Manifold.batch_boolean(add, mf.OpType.Add) - mf.Manifold.batch_boolean(cut, mf.OpType.Add)
    rubber = mf.Manifold.batch_boolean(rub, mf.OpType.Add) - metal
    turnover = lambda b: b.transform(np.array([[-1.0, 0, 0, 0], [0, 1.0, 0, 0], [0, 0, -1.0, zf]]))
    emit(p, turnover(metal))
    v = p.volume()
    emit(p, turnover(rubber))
    tmp = Part("_")
    tmp.faces = [None]
    for c in pts:
        oring_mesh(tmp, 0, bore / 2 - 0.80, 0.0, 1.9, 1.55, True, 160)
        V, N, _, Tt, _ = tmp.arrays()
        tmp = Part("_")
        tmp.faces = [None]
        zg = zf - (deep + 3.65)
        p.add(V * [1, 1, 1] + [c[0], c[1], zg], N, Tt, fo)
    w = p.volume() - v
    p.save(group="terminals", density=RHO_ALU, mass_g=round(v * RHO_ALU / 1000 + w * 1.4e-3, 1), material=dict(tr="EN AW-6082 T6, EPDM lastik halkalar", en="EN AW-6082 T6, EPDM rubber rings"),
           process=dict(tr="Frezelenir, delikleri işlenir", en="Milled, its bores machined"),
           fit=dict(tr="Üç bileziği gövdenin Ø24 H9 deliklerine girer, iki M6 vidayla sıkılır", en="Its three spigots enter the housing's 24 H9 bores; held by two M6 screws"),
           note=dict(tr="Kabloları çekmeye karşı tutar, örgülerini çepeçevre gövdeye bağlar ve suyu dışarıda bırakır.", en="Holds the cables against a pull, joins their braids to the housing all round and keeps water out."),
           data=[num("Delik geçmesi", "Fit in the housing", "24 H9", STD, "ISO 286-2"), num("O-ring", "O-ring", "20 × 1.9 mm", OURS), num("Koruma sınıfı", "Protection", "IP67", OURS, "hedef; denenmedi", "the aim; not tested")])
    return p, turnover(metal)


def gland_screw():
    I = interfaces().get("housing", {}).get("hv_glands", {})
    scr = I.get("plate_screws", {}).get("points", [[-54.5, 147, -114], [54.5, 147, -114]])
    zf = I.get("face_z", -114.0)
    p = Part("gland_screw", tr="Rakor plakasının vidası", en="Screw of the gland plate")
    Z = Finish(ZINC_FLAKE, COATED, 0.05)
    th = p.face(ZINC_FLAKE, ROLLED_THREAD, params=(1.0,))
    body = cap_screw(p, 6, 1.0, 14.0, 10.0, 6.0, 5.0, 3.0, Z, th, thread_from=1.2)
    emit(p, body)
    p.save(instances=[stand((c[0], c[1], zf - PLATE["t"]), (0, 0, -1), a) for c, a in zip(scr, (9, 33))], group="terminals", density=RHO_STEEL, mass_g=round(body.volume() * RHO_STEEL / 1000, 2),
           material=dict(tr="Çelik 8.8, çinko lamel kaplama", en="Steel 8.8, zinc flake"), process=dict(tr="Soğuk şişirilir, dişi haddelenir", en="Cold headed, thread rolled"),
           fit=dict(tr="M6×14, 8 Nm (varsayım)", en="M6×14, 8 Nm (assumption)"), note=dict(tr="Üç kabloyu birlikte tutan plakayı gövdeye bağlar.", en="Hold the plate that keeps all three cables."),
           data=[num("Vida", "Screw", "M6×14 – 8.8", STD, "ISO 4762, ISO 898-1"), num("Sıkma torku", "Tightening torque", "8 Nm", OURS)])
    return p, body


# ================================================================================================ the signal connectors, plugs
def lv_connector():
    """The resolver's connector in its cover: a flange with two M4 screws, outside a sealed 12-pin shroud, inside a socket
    that slips over the stator's six pins when the cover goes on. Built with z up = out of the cover, then turned over."""
    I = interfaces().get("resolver_cover", {}).get("connector_opening", {})
    c = I.get("centre", [0.0, -27.0, -140.0])
    w, h = I.get("width_x", 26.0), I.get("height_y", 14.0)
    scr = I.get("screws", {}).get("points", [[-19, -27, -140], [19, -27, -140]])
    p = Part("lv_connector", tr="Resolver konnektörü", en="Resolver connector")
    M = Finish(PA66_GF, MOULDED, 0.2, 2.5)
    f = M.on(p)
    zf = c[2]
    # local frame: x = -machine x, y = machine y, z = -(machine z - zf)
    def block(hx, hy, z0, z1, r, top=0.3, bottom=0.3):
        shp = Shape.rounded([(-hx, -hy), (hx, -hy), (hx, hy), (-hx, hy)], r)
        lv = ([(-top, z1, f), (0.0, z1 - top, f)] if top > 0 else [(0.0, z1, f)]) + ([(0.0, z0 + bottom, f), (-bottom, z0, f)] if bottom > 0 else [(0.0, z0, f)])
        return sink(shp, lv, f)
    from shapely.geometry import Point, Polygon, box
    from shapely.ops import unary_union
    ears = unary_union([Point(-q[0], 0).buffer(4.6, 40) for q in scr] + [box(-13.5, -9.0, 13.5, 9.0)]).buffer(3, 16).buffer(-3, 16).buffer(-0.8, 12).buffer(0.8, 12)
    flange = sink(Shape.of(ears), [(-0.3, 3.0, f), (0.0, 2.7, f), (0.0, 0.0, f)], f)
    ox, oy = 11.6, 6.9                                      # the shroud outside; wall 1.3
    shroud = block(ox, oy, 0.5, 19.0, 2.6, 0.35, 0.0)
    room = block(ox - 1.3, oy - 1.3, 4.5, 20.5, 1.4, -0.0, 0.0)
    mouth = sink(Shape.rounded([(-ox + 1.3, -oy + 1.3), (ox - 1.3, -oy + 1.3), (ox - 1.3, oy - 1.3), (-ox + 1.3, oy - 1.3)], 1.4), [(1.0, 19.5, f), (0.0, 18.5, f), (0.0, 18.0, f)], f)
    inner = block(w / 2 - 0.25, h / 2 - 0.25, -11.8, 0.6, 2.6, 0.0, 0.4)
    add = [flange, shroud, inner]
    # polarising ribs, guide rails outside, the latch the plug snaps over
    for x, y, hx, hy, z0, z1 in ((-7.0, oy + 0.55, 0.9, 0.7, 0.8, 17.6), (7.6, oy + 0.55, 0.9, 0.7, 0.8, 17.6), (ox + 0.5, -2.2, 0.65, 0.8, 0.8, 17.6)):
        add.append(sink(Shape.rounded([(-hx, -hy), (hx, -hy), (hx, hy), (-hx, hy)], 0.3).moved(x, y), [(-0.25, z1, f), (0.0, z1 - 0.25, f), (0.0, z0, f)], f))
    pr = Shape.rounded([(6.8, -0.8), (12.6, -0.8), (12.6, 1.55), (11.9, 1.8)], [0.2, 0.2, 0.15, 0.2])
    add.append(sink(pr, [(-0.12, 3.0, f), (0.0, 2.88, f), (0.0, -2.88, f), (-0.12, -3.0, f)], f).transform(np.array([[0, 0, 1.0, 0.3], [0, 1.0, 0, oy], [1.0, 0, 0, 0]])))
    cut = [room, mouth]
    # sockets for the stator's pins
    yp = RES["pin_y"] - c[1]
    for x in pin_x():
        cut.append(sink(Shape.rounded([(x - 0.6, yp - 0.6), (x + 0.6, yp - 0.6), (x + 0.6, yp + 0.6), (x - 0.6, yp + 0.6)], 0.15), [(0.0, -4.0, f), (0.0, -11.3, f), (0.5, -11.85, f)], f))
    for q in scr:
        cut.append(bar(p, 2.25, -1.0, 4.0, f, 48).translate((-q[0], 0, 0)))
    body = mf.Manifold.batch_boolean(add, mf.OpType.Add) - mf.Manifold.batch_boolean(cut, mf.OpType.Add)
    ft = p.face(TIN, PLATED, params=(0.2,))
    pins = mf.Manifold.batch_boolean([box_solid(p, (x - 0.32, x + 0.32), (y - 0.32, y + 0.32), (3.5, 13.0), ft, 0.12, 0.10) for x in (np.arange(6) - 2.5) * 2.54 for y in (-1.27 * 1.2, 1.27 * 1.2)], mf.OpType.Add)
    # the shroud's seal, the flange's seal under it, and the two screws
    fr = p.face(RUBBER_GREEN, MOULDED, params=(0.08, 1.5))
    ring = sink(Shape.rounded([(-ox - 0.55, -oy - 0.55), (ox + 0.55, -oy - 0.55), (ox + 0.55, oy + 0.55), (-ox - 0.55, oy + 0.55)], 3.0), [(-0.4, 5.4, fr), (0.0, 5.0, fr), (0.0, 3.4, fr), (-0.4, 3.0, fr)], fr) - block(ox - 0.02, oy - 0.02, 2.0, 8.0, 2.58, 0.0, 0.0)
    Z = Finish(ZINC_FLAKE, COATED, 0.05)
    th = p.face(ZINC_FLAKE, ROLLED_THREAD, params=(1.0,))
    sc = cap_screw(p, 4, 0.7, 8.0, 7.0, 4.0, 3.0, 2.0, Z, th)
    screws = [sc.rotate((0, 0, 17.0 * (i + 1))).translate((-q[0], 0, 3.0)) for i, q in enumerate(scr)]
    over = lambda b: b.transform(np.array([[-1.0, 0, 0, c[0]], [0, 1.0, 0, c[1]], [0, 0, -1.0, zf]]))
    emit(p, over(body - pins))
    v = p.volume()
    emit(p, over(pins))
    emit(p, over(ring - body))
    for q in screws:
        emit(p, over(q))
    p.save(group="sensor", density=1.4, mass_g=round(v * 1.36e-3 + 12 * 0.41 * 9.5 * 8.5e-3 + 2 * 1.2, 1), material=dict(tr="PA66-GF30, kalaylı pimler, HNBR conta", en="PA66-GF30, tinned pins, HNBR seal"),
           process=dict(tr="Pimlerin üstüne enjeksiyonla kalıplanır", en="Injection moulded over the pins"),
           fit=dict(tr="Kapağın ağzına oturur, iki M4×8 vidayla (1,5 Nm, varsayım); kapak kapanırken soketi statorun altı pimine geçer", en="Sits in the cover's opening, two M4×8 screws (1.5 Nm, assumption); as the cover goes on, its socket slips over the stator's six pins"),
           note=dict(tr="Resolverin altı ucunu eviriciye giden fişe bağlar. Arada kablo yoktur: kapakla birlikte takılır, birlikte çıkar.",
                     en="Joins the resolver's six ends to the plug that goes to the inverter. There is no cable in between: it plugs in and comes off with the cover."),
           data=[num("Pim sayısı", "Pins", "12", OURS), num("Kullanılan uçlar", "Ends in use", "6", OURS, "uyarma, sinüs, kosinüs", "excitation, sine, cosine"), num("Pim aralığı", "Pin pitch", "2.54 mm", OURS)])
    return p


def sensor_connector():
    """The winding's temperature sensor leaves the housing here: a round plug with an o-ring in the port's bore, a flange
    with two M5 screws, a four-pin shroud. Built with z up = outwards."""
    I = interfaces().get("housing", {}).get("lv_port")
    if not I:
        return None
    c, scr, rb = I["point"], I["screws"]["points"], I["bore"] / 2
    p = Part("sensor_connector", tr="Sıcaklık sensörü konnektörü", en="Temperature sensor connector")
    M = Finish(PA66_GF, MOULDED, 0.2, 2.5)
    f = M.on(p)
    from shapely.geometry import Point, box
    from shapely.ops import unary_union
    d = abs(scr[0][1] - c[1])                                # the screws stand above and below: local x is up
    ears = unary_union([Point(s_ * d, 0).buffer(5.3, 40) for s_ in (-1, 1)] + [box(-9.0, -8.6, 9.0, 8.6)]).buffer(4, 16).buffer(-4, 16).buffer(-1.0, 12).buffer(1.0, 12)
    flange = sink(Shape.of(ears), [(-0.3, 3.4, f), (0.0, 3.1, f), (0.0, 0.0, f)], f)
    plug = turn(p, outline([(rb - 0.1, 0.5, None, M), (rb - 0.1, -2.6, C(0.15), M), (rb - 1.45, -2.6, R(0.2), M), (rb - 1.45, -5.0, R(0.2), M), (rb - 0.1, -5.0, C(0.15), M), (rb - 0.1, -8.0, C(0.8), M), (0.0, -8.0, None, None), (0.0, 0.5, None, M)]), 96)
    ox, oy = 7.6, 5.4
    rect = lambda hx, hy, r: Shape.rounded([(-hx, -hy), (hx, -hy), (hx, hy), (-hx, hy)], r)
    shroud = sink(rect(ox, oy, 2.0), [(-0.3, 17.0, f), (0.0, 16.7, f), (0.0, 0.5, f)], f)
    room = sink(rect(ox - 1.2, oy - 1.2, 1.0), [(0.8, 17.6, f), (0.0, 16.6, f), (0.0, 5.0, f)], f)
    rib = sink(Shape.rounded([(-0.8, oy - 0.2), (0.8, oy - 0.2), (0.8, oy + 1.2), (-0.8, oy + 1.2)], 0.25), [(-0.2, 15.6, f), (0.0, 15.4, f), (0.0, 0.8, f)], f)
    latch = sink(Shape.rounded([(6.6, -0.8), (11.6, -0.8), (11.6, 1.3), (11.0, 1.5)], 0.15), [(0.0, 1.9, f), (0.0, -1.9, f)], f).transform(np.array([[0, 0, 1.0, 0], [0, -1.0, 0, -oy], [1.0, 0, 0, 0]]))
    holes = [bar(p, 2.75, -1, 5, f, 48).translate((s_ * d, 0, 0)) for s_ in (-1, 1)]
    body = mf.Manifold.batch_boolean([flange, plug, shroud, rib, latch], mf.OpType.Add) - mf.Manifold.batch_boolean([room, *holes], mf.OpType.Add)
    ft = p.face(TIN, PLATED, params=(0.2,))
    pins = mf.Manifold.batch_boolean([box_solid(p, (x - 0.32, x + 0.32), (-0.32, 0.32), (4.0, 12.5), ft, 0.12, 0.10) for x in (np.arange(4) - 1.5) * 2.54], mf.OpType.Add)
    Z = Finish(ZINC_FLAKE, COATED, 0.05)
    th = p.face(ZINC_FLAKE, ROLLED_THREAD, params=(1.0,))
    sc = cap_screw(p, 5, 0.8, 10.0, 8.5, 5.0, 4.0, 2.5, Z, th, thread_from=1.0)
    out = np.array(I["outward"], float)
    M4 = np.array(stand(c, out)).reshape(3, 4)               # local x looks up
    emit(p, (body - pins).transform(M4))
    v = p.volume()
    emit(p, pins.transform(M4))
    for k, s_ in enumerate((-1, 1)):
        emit(p, sc.rotate((0, 0, 21.0 + 30 * k)).translate((s_ * d, 0, 3.4)).transform(M4))
    fo = p.face(RUBBER_GREEN, MOULDED, params=(0.08, 1.5))
    tmp = Part("_")
    tmp.faces = [None]
    oring_mesh(tmp, 0, rb - 0.72, -3.8, 1.8, 1.42, True, 96)
    V, N, _, T, _ = tmp.arrays()
    p.add(V.astype(float) @ M4[:, :3].T + M4[:, 3], N.astype(float) @ M4[:, :3].T, T, fo)
    p.save(group="sensor", density=1.4, mass_g=round(v * 1.36e-3 + 2 * 3.0 + 0.6, 1), material=dict(tr="PA66-GF30, kalaylı pimler, HNBR o-ring", en="PA66-GF30, tinned pins, HNBR o-ring"), process=dict(tr="Pimlerin üstüne enjeksiyonla kalıplanır", en="Injection moulded over the pins"),
           fit=dict(tr="Gövdenin Ø14 deliğine girer, iki M5×10 vidayla (3 Nm, varsayım)", en="Enters the housing's 14 mm bore, two M5×10 screws (3 Nm, assumption)"),
           note=dict(tr="Sargıdaki sıcaklık sensörünün iki ucu buradan eviriciye çıkar. Bakır 180 °C'ye yaklaşınca evirici akımı kısar.", en="The two ends of the temperature sensor in the winding leave for the inverter here. When the copper nears 180 °C the inverter cuts the current back."),
           data=[num("Pim sayısı", "Pins", "4", OURS, "motorda tek sensör var: ikisi kullanılır, ikisi boştur", "the motor has one sensor: two are used, two are spare"),
                 num("Sargının ısıl sınıfı", "Thermal class of the winding", "180 (H)", OURS, "IEC 60085'e göre; seçim bizim", "after IEC 60085; our choice")])
    return p


def plugs():
    """What closes the housing's other threads: the pressure-equalising plug on top, the drain plug below."""
    I = interfaces().get("housing", {})
    out = []
    v = I.get("vent")
    if v:
        p = Part("vent_plug", tr="Basınç dengeleme tapası", en="Pressure-equalising plug")
        M = Finish(PA66_GF, MOULDED, 0.2, 2.5)
        f = M.on(p)
        th = p.face(PA66_GF, ROLLED_THREAD)
        body = turn(p, outline([(6.2, 7.6, R(1.0), M), (8.6, 6.4, R(0.8), M), (8.6, 4.6, R(0.4), M), (7.6, 4.2, None, M), (7.6, 0.0, C(0.2), M), (6.0 - 1.0, 0.0, None, M), (5.0, -1.6, R(0.3), M), (6.0, -2.2, None, M), (6.0, -9.0, C(1.0), M), (3.0, -9.0, C(0.3), M), (3.0, 3.0, None, M), (0.0, 3.0, None, None), (0.0, 7.6, None, M)]), 96)
        body = body - runout_cutter(p, 12.0, 1.5, -9.0, -1.6, 96, th)
        hexa = sink(Shape.rounded([(8.1 / cos(pi / 6) * cos(a), 8.1 / cos(pi / 6) * sin(a)) for a in np.radians(np.arange(6) * 60 + 30)], 0.4), [(-0.2, 4.4, f), (0.0, 4.2, f), (0.0, 1.0, f), (-0.2, 0.8, f)], f)
        slots = [sink(Shape.rounded([(6.6, -1.0), (9.5, -1.0), (9.5, 1.0), (6.6, 1.0)], 0.3), [(0.0, 5.7, f), (0.0, 4.9, f)], f).rotate((0, 0, 45.0 * k)) for k in range(8)]
        body = (body + hexa) - mf.Manifold.batch_boolean(slots, mf.OpType.Add)
        emit(p, body)
        fr = p.face(RUBBER_BLACK, MOULDED, params=(0.08, 1.5))
        oring_mesh(p, fr, 6.55, 0.62, 1.5, 1.28, False, 96)
        p.save(instances=[stand(v["point"], v["outward"], 12)], group="housing", density=1.36, mass_g=round(p.volume() * 1.36e-3, 2), material=dict(tr="PA66-GF30, ePTFE zar", en="PA66-GF30, ePTFE membrane"), process=dict(tr="Enjeksiyonla kalıplanır", en="Injection moulded"),
               fit=dict(tr="M12×1,5, 1,5 Nm (varsayım)", en="M12×1.5, 1.5 Nm (assumption)"), note=dict(tr="Motorun iç basıncını dışarıyla eşitler: zarı havayı geçirir, suyu geçirmez. Olmasaydı ısınan motor havayı keçenin dudağından dışarı iter, soğurken içeri su emerdi.", en="Evens out the pressure inside with that outside: its membrane lets air through but no water. Without it the warm motor would push air out past the shaft seal and draw water in as it cooled."),
               data=[num("Diş", "Thread", "M12×1.5", STD, "ISO 68-1")])
        out.append(p)
    v = I.get("drain")
    if v:
        p = Part("drain_plug", tr="Tahliye tapası", en="Drain plug")
        Z = Finish(ZINC_FLAKE, COATED, 0.05)
        f, th = Z.on(p), p.face(ZINC_FLAKE, ROLLED_THREAD)
        body = turn(p, outline([(7.0, 4.6, R(0.6), Z), (7.0, 0.0, C(0.2), Z), (4.3, 0.0, None, Z), (4.3, -1.2, R(0.3), Z), (5.0, -1.7, None, Z), (5.0, -8.5, C(0.8), Z), (0.0, -8.5, None, None), (0.0, 4.6, None, Z)]), 96)
        body = body - runout_cutter(p, 10.0, 1.0, -8.5, -1.3, 96, th) - hex_socket(p, 5.0, 4.6, 4.0, f)
        emit(p, body)
        fr = p.face(COPPER, PLAIN)
        w = turn(p, outline([(7.4, 1.0, C(0.1), Finish(COPPER, PLATED, 0.8)), (7.4, 0.0, C(0.1), Finish(COPPER, PLATED, 0.8)), (5.05, 0.0, None, Finish(COPPER, PLATED, 0.8)), (5.05, 1.0, None, Finish(COPPER, PLATED, 0.8))]), 96)
        p2 = Part("drain_plug", tr="Tahliye tapası", en="Drain plug")
        p2.faces, p2._finish = p.faces, p._finish
        emit(p2, body.translate((0, 0, 1.0)))
        vb = p2.volume()
        emit(p2, w)
        p2.save(instances=[stand(v["point"], v["outward"], 20)], group="housing", density=RHO_STEEL, mass_g=round(vb * RHO_STEEL / 1000 + (p2.volume() - vb) * 8.96e-3, 2), material=dict(tr="Çelik, bakır conta pulu", en="Steel, copper sealing washer"), process=dict(tr="Tornalanır, diş haddelenir", en="Turned, thread rolled"),
                fit=dict(tr="M10×1, 12 Nm (varsayım); pul her sökümde yenilenir", en="M10×1, 12 Nm (assumption); the washer is renewed each time"), note=dict(tr="Gövdenin en alt noktasındadır: içeri su ya da yağ girdiyse burada birikir ve buradan görülür.", en="Sits at the housing's lowest point: water or oil that got in collects here and is found here."),
                data=[num("Diş", "Thread", "M10×1", STD, "ISO 68-1")])
        out.append(p2)
    return out


def say(p):
    i = p.check()
    n = json.loads((GEN / f"{p.id}.json").read_text(encoding="utf-8")).get("instances")
    print(f"{p.id:18s} {i['triangles']:7d} tri x{len(n) if n else 1:<3d} inverted {i['inverted']}  {i['volume_mm3'] / 1000:9.3f} cm3  lo {np.round(i['lo'], 2).tolist()} hi {np.round(i['hi'], 2).tolist()}")


def fits():
    """What the parts share with each other in the assembled motor, from the solids their meshes were written from: pairs
    that must not touch, and presses whose overlap is meant. Slow ones (a gap's size) are measured only where it says."""
    import machined as K
    P = {}

    def put(*parts):
        for p in parts:
            j = json.loads((GEN / f"{p.id}.json").read_text(encoding="utf-8")).get("instances") or [[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0]]
            one = mf.Manifold.batch_boolean(p.bodies, mf.OpType.Add) if len(p.bodies) > 1 else p.bodies[0]
            P[p.id] = [one.transform(np.array(m, float).reshape(3, 4)) for m in j]
    put(K.shaft()[0], K.sleeve()[0], K.end_plate("de")[0], K.end_plate("nde")[0], K.slotted_nut("stack")[0], K.tab_washer("stack")[0], K.slotted_nut("resolver")[0], K.tab_washer("resolver")[0])
    for side in ("de", "nde"):
        put(*[v[0] for v in bearing(side)[0].values()])
    put(lock_screw()[0], resolver_rotor()[0], resolver_stator()[0], resolver_screw()[0], seal_de(), hv_cable(), phase_link()[0], link_bolt()[0], link_cap()[0], window_frame()[0], terminal_block()[0], terminal_nut()[0], terminal_screw()[0], hv_gland()[0], gland_screw()[0], lv_connector())
    pairs = [("shaft", "stack_nut", 0), ("shaft", "stack_washer", 0), ("stack_nut", "stack_washer", 1), ("shaft", "resolver_nut", 0), ("shaft", "resolver_washer", 0), ("resolver_nut", "resolver_washer", 1),
             ("shaft", "bearing_de_inner", 0), ("shaft", "bearing_nde_inner", 0), ("shaft", "bearing_de_seal", 1), ("shaft", "seal_de", 0), ("shaft", "resolver_rotor", 0), ("resolver_rotor", "resolver_washer", 0),
             ("resolver_stator", "resolver_washer", 1), ("resolver_stator", "resolver_nut", 1), ("resolver_stator", "resolver_screw", 0), ("resolver_stator", "lv_connector", 1), ("sleeve", "lock_screw", 1),
             ("hv_cable", "phase_link", 1), ("hv_cable", "terminal_nut", 0), ("hv_cable", "terminal_block", 1), ("hv_cable", "hv_gland", 0), ("phase_link", "terminal_block", 1), ("phase_link", "link_bolt", 1),
             ("phase_link", "terminal_nut", 1), ("link_bolt", "terminal_block", 1), ("terminal_nut", "terminal_block", 0), ("terminal_screw", "terminal_block", 0), ("hv_gland", "gland_screw", 0), ("link_bolt", "hv_cable", 1),
             ("window_frame", "terminal_block", 1), ("window_frame", "phase_link", 1), ("window_frame", "link_bolt", 1),
             ("link_cap", "hv_cable", 1), ("link_cap", "terminal_block", 0), ("link_cap", "link_bolt", 1), ("link_cap", "phase_link", 1)]
    bad = 0
    for a, b, gap in pairs:
        A, B = mf.Manifold.batch_boolean(P[a], mf.OpType.Add), mf.Manifold.batch_boolean(P[b], mf.OpType.Add)
        v = (A ^ B).volume()
        g = ""
        if gap and v < 1e-6:
            q = A.min_gap(B, 4.0)
            g = f"   nearest {q:.3f} mm" + ("" if q < 4 else " or more")
        bad += v > 0.5
        print(f"   {a:18s} {b:18s} shared {v:8.4f} mm3{g}", flush=True)
    return bad


def main(which=()):
    gaps = "--gaps" in which
    which = [w for w in which if not w.startswith("--")]
    todo = {"bearing_de": lambda: report_bearing("de", gaps), "bearing_nde": lambda: report_bearing("nde", gaps),
            "bolt_de": lambda: say(shield_bolts("de")[0]), "bolt_nde": lambda: say(shield_bolts("nde")[0]), "lock_screw": lambda: say(lock_screw()[0]),
            "resolver_rotor": lambda: say(resolver_rotor()[0]), "resolver_stator": lambda: say(resolver_stator()[0]), "resolver_screw": lambda: say(resolver_screw()[0]),
            "wave_spring": lambda: say(wave_spring()), "seal_de": lambda: say(seal_de()), "orings": lambda: [say(p) for p in orings()],
            "cover_bolts": lambda: [say(p) for p in cover_bolts()], "coolant_port": lambda: say(coolant_port()[0]),
            "phase_link": lambda: say(phase_link()[0]), "link_bolt": lambda: say(link_bolt()[0]), "terminal_block": lambda: say(terminal_block()[0]),
            "terminal_nut": lambda: say(terminal_nut()[0]), "terminal_screw": lambda: say(terminal_screw()[0]), "link_cap": lambda: say(link_cap()[0]), "window_frame": lambda: say(window_frame()[0]),
            "hv_cable": lambda: say(hv_cable()), "hv_gland": lambda: say(hv_gland()[0]), "gland_screw": lambda: say(gland_screw()[0]),
            "lv_connector": lambda: say(lv_connector()), "plugs": lambda: [say(p) for p in plugs()],
            "sensor_connector": lambda: (lambda p: say(p) if p else None)(sensor_connector())}
    if which == ["fits"]:
        return fits()
    for k, f in todo.items():
        if not which or k in which:
            f()


if __name__ == "__main__":
    main(sys.argv[1:])
