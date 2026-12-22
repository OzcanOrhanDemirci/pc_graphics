"""Scene "motor": the die castings: `housing`, `shield_de`, `shield_nde`, `resolver_cover`, `terminal_cover`.

High-pressure die castings in AlSi10Mg with machined faces. The die layout decides every shape, as it does in a foundry:

    housing          the bore is cored along z (both ends); the outside is formed by four slides that open along +x, +y,
                     -x and -y. The slides part at 45, 135, 225 and 315 degrees. So a rib or a boss is not radial: its
                     flanks run along the pull of the slide that forms it, with draft, as on every finned motor frame.
                     The terminal box is cored by the +y slide, the pockets of the feet by the -y slide.
    the two shields  open along z; the ejectors push on the inner side.
    the two lids     open along their own normal (z, y).

Numbers come from dims.py; what the castings add (threads, ports, seats, gaskets) is decided here and published in
assets/motor/gen/interfaces.json for the hands that make what bolts on: `python tools/motor/castings.py --interfaces`.

    python tools/motor/castings.py                 all five parts, final quality
    python tools/motor/castings.py housing --draft one part, coarser, for a look
    python tools/motor/castings.py --cards         only the numbers on their cards, into the files as they are
"""
import json
import os
import sys
from math import cos, pi, radians, sin, sqrt

import dims as D
import pmesh as P

# ------------------------------------------------------------------------------------------------ interface numbers
R_BORE = D.HOUSING_ID / 2                      # 120
R_OUT = D.HOUSING_OD / 2                       # 125.5
R_RIB = D.HOUSING_RIB_OD / 2                   # 129.5
R_PCD = D.SHIELD_BOLT_PCD / 2                  # 130
R_FLANGE = D.FLANGE_OD / 2                     # 139
R_LOBE = R_FLANGE - R_PCD                      # 9: the boss round an M8
Z_END = D.SHIELD_FACE_Z[1]                     # 114: what a shield lies on
Z_DE = D.HOUSING_Z[1]                          # 100: the housing's own face at the drive end; the stator's flange lies on it
SHORT = Z_END - Z_DE                           # 14: so much nearer the middle this end of the housing is than the other
Z_FACE = {1: Z_DE, -1: -Z_END}                 # its two faces, drive end (1) and non-drive end (-1)
BOLT_ANGLES = [D.SHIELD_BOLT_ANGLE0 + k * 360.0 / D.SHIELD_BOLTS for k in range(D.SHIELD_BOLTS)]
Z_DE_SEAT = Z_END + D.SHIELD_T                 # 124: under the shield bolts' heads
Z_NDE_SEAT = -Z_DE_SEAT

SHIELD_BOLT_L = {1: 40, -1: 25}                # the shields' M8: through the stator's flange at the drive end, straight into the housing at the other
M8 = dict(thread="M8", pitch=1.25, minor=6.647, core=6.8, drill=24.0, depth=19.0, csk=9.0)
M5 = dict(thread="M5", pitch=0.8, minor=4.134, core=4.2, drill=15.0, depth=12.0, csk=5.6)
M4 = dict(thread="M4", pitch=0.7, minor=3.242, core=3.3, drill=10.5, depth=8.0, csk=4.5)
M6 = dict(thread="M6", pitch=1.0, minor=4.917, core=5.0, drill=12.0, depth=9.5, csk=6.8)
M10 = dict(thread="M10", pitch=1.5, minor=8.376, core=8.5, drill=24.0, depth=20.0, csk=11.0)

SHIELD_HOLE = 9.0                              # ISO 273, medium fit for M8
SEAT_D = 17.6                                  # the machined seat under an M8 flange head

# the terminal box (its outside is dims.TERMINAL_BOX at the lid face)
BX, BZ0, BZ1, Y_LID = D.TERMINAL_BOX["x"][1], D.TERMINAL_BOX["z"][0], D.TERMINAL_BOX["z"][1], D.TERMINAL_BOX["y_face"]
BOX_WALL, BOX_R = 6.5, 13.0                    # wall at the lid face, outer corner radius
IN_X, IN_Z0, IN_Z1, IN_R = 55.5, -105.9, -40.5, 7.0          # the cavity at the lid face: room for a socket on the lugs
R_COL = 6.5                                    # the columns round the lid's screws
LID_BOLTS = [(sx * 55.9, BZ0 + 6.1) for sx in (-1, 1)] + [(sx * 15.5, -109.7) for sx in (-1, 1)] + \
            [(sx * 55.9, BZ1 - 6.1) for sx in (-1, 1)] + [(sx * 15.5, BZ1 - 6.1) for sx in (-1, 1)]       # (x, z)
LID_T = 5.0                                    # the lid under its bolts' heads
WINDOW = dict(x=(-30.8, 30.8), z=(-105.0, -87.5), r=5.0)     # a socket reaches down through it onto the leads' lugs
GLAND_Y = 155.0
GLAND_D = 24.0
GLAND_X = D.TERMINAL_X
Z_GLAND = -Z_END                               # milled in one cut with the end face
GLAND_SCREWS = [(-54.5, 147.0), (54.5, 147.0)]                                                            # (x, y)
Y_BLOCK = 134.0                                # the terminal block stands on four milled lands on the box's floor
BLOCK_LANDS = [(-46.0, 4.5), (-18.0, 8.0), (18.0, 8.0), (46.0, 4.5)]                                      # (x, half width)
BLOCK_Z = (-85.0, -59.0)
BLOCK_SCREWS = [(-18.0, -72.0), (18.0, -72.0)]                                                            # (x, z)

# coolant ports: at dims' angle on the barrel, but the boss, its face and the thread lie along the slide's pull (x)
X_PORT = 133.0
PORT_BOSS_D, PORT_SEAT_D, PORT_BORE = 37.0, 31.0, 15.0
PORT_PRESS_D, PORT_PRESS_L = 19.0, 13.0        # H7: the tube is pressed in with sealant

Y_FEET = -150.0
FEET_X, FEET_Z = 75.0, 62.0
EYE = dict(x=0.0, z=8.0, y=145.0)              # DIN 580, over the centre of gravity
VENT = dict(x=0.0, z=85.0, y=134.5)            # M12x1.5, pressure-equalising membrane; a hole in the sleeve leads on inside
DRAIN = dict(x=0.0, z=-93.0, y=-134.5)         # M10x1 plug
EARTH = dict(y=38.8, z=-70.0, x=136.0)         # M8, on +x
LVPORT = dict(y=38.8, z=-93.0, x=-133.0, d=14.0, screw_dy=14.0)   # the winding's temperature sensors, on -x
X_CLAMP = R_RIB + 0.5                          # the two pads the first clamping bears on stand proud of the ribs

# the DE shield's front
GEAR = dict(z=D.SHIELD_DE_Z[1], pilot_d=200.0, pilot_depth=4.0, land_d=239.0, pcd=222.0, screws=6, a0=0.0,
            dowel_d=8.0, dowel_depth=11.0, dowels=(30.0, 210.0))
Z_DE_HUB = 122.0
# the NDE shield's outside
RES_FACE_Z = D.RESOLVER_COVER_Z[1]             # -124
RES = dict(pcd=120.0, screws=6, a0=30.0, pocket_d=101.0, clamp_pcd=88.0, clamp_a=(90.0, 210.0, 330.0),
           groove_id=104.0, groove_w=2.7, groove_depth=1.5, cord=2.0, wire_hole=8.0, wire_a=270.0, land_d=134.0)
LV_OPEN = dict(y=-27.0, w=26.0, h=14.0, r=3.0, z=-140.0, screw_dx=19.0)       # the resolver's connector, in the cover


def polar(r, a, z):
    return [round(r * cos(radians(a)), 4), round(r * sin(radians(a)), 4), round(z, 4)]


def gasket_path(step=0.2):
    """The centre line of the lid's gasket groove: the cavity's edge, GASKET_OFF further out. [x, z] points, closed."""
    from skimage.measure import find_contours

    @K.njit
    def grid(x, z):
        out = np.empty((len(x), len(z)))
        for i in range(len(x)):
            for j in range(len(z)):
                out[i, j] = box_cavity(x[i], z[j], 0.0)
        return out
    x, z = np.arange(-BX - 4, BX + 4, step), np.arange(BZ0 - 4, BZ1 + 4, step)
    q = max(find_contours(grid(x, z), GASKET_OFF), key=len)
    q = np.stack([x[0] + q[:, 0] * step, z[0] + q[:, 1] * step], 1)
    keep = [0]
    for i in range(1, len(q)):
        if np.linalg.norm(q[i] - q[keep[-1]]) > 0.35:
            keep.append(i)
    return np.round(np.vstack([q[keep], q[:1]]), 3).tolist()


def interfaces():
    """What the other hands need, from the same numbers the shapes are cut with."""
    def holes(ps, n, th, **kw):
        return dict(points=[[round(float(c), 4) for c in p] for p in ps], outward=list(n), **th, **kw)
    sgn = {1: "de", -1: "nde"}
    d = {
        "_read_me": "Millimetres, the assembled motor's axes. A point lies on the machined face, on the hole's axis; "
                    "`outward` is the face's normal: a screw goes in against it, comes out along it. thread/core/drill/"
                    "depth: thread size, core hole, drilled depth, usable thread, all from the face. Written by "
                    "castings.py from the numbers the castings are cut with.",
        "housing": {
            "end_faces_z": [-Z_END, Z_DE],
            "shield_bolts": {sgn[s]: holes([polar(R_PCD, a, Z_FACE[s]) for a in BOLT_ANGLES], (0, 0, s), M8,
                             screw=f"M8x{length}-10.9 hexagon flange, 24 Nm", length=length,
                             grip=Z_DE_SEAT - abs(Z_FACE[s]), head_seat_z=s * Z_DE_SEAT, seat_d=SEAT_D, clearance_hole=SHIELD_HOLE)
                             for s, length in SHIELD_BOLT_L.items()},
            "flange_lobe_r": R_LOBE,
            "bore": dict(d=D.HOUSING_ID, z=[-Z_END, Z_DE], lead_in="0.8 x 20 deg", fit="H8"),
            "terminal_box": dict(
                lid_face_y=Y_LID, outside_x=[-BX, BX], outside_z=[BZ0, BZ1], corner_r=BOX_R,
                inside_x=[-IN_X, IN_X], inside_z=[IN_Z0, IN_Z1], inside_corner_r=IN_R, lid_screw_column_r=R_COL,
                floor="the barrel itself, r %.1f" % R_OUT,
                lid_screws=holes([(x, Y_LID, z) for x, z in LID_BOLTS], (0, 1, 0), M5,
                                 screw="M5x16-8.8 ISO 4762 (head 8.5: a flange head does not fit), 5.5 Nm", grip=LID_T, head_seat_y=Y_LID + LID_T,
                                 clearance_hole=5.5),
                lead_window=dict(x=WINDOW["x"], z=WINDOW["z"], corner_r=WINDOW["r"], y=[116.0, 128.0],
                                 note="cast through the barrel wall; a 14 mm socket reaches the lugs at dims.LEAD_X, "
                                      "LEAD_Z straight from above"),
                terminal_block_pad=dict(
                    face_y=Y_BLOCK, lands=[dict(x=[x - w, x + w], z=list(BLOCK_Z)) for x, w in BLOCK_LANDS],
                    screws=holes([(x, Y_BLOCK, z) for x, z in BLOCK_SCREWS], (0, 1, 0), dict(M5, drill=10.0, depth=8.0),
                                 screw="M5"),
                    note="four milled lands in one plane; between them the floor falls away to the barrel. Nothing else "
                         "in the box stands higher than y 128 except its walls and the columns of the lid screws")),
            "hv_glands": dict(points=[[x, GLAND_Y, Z_GLAND] for x in GLAND_X], outward=[0, 0, -1], bore=GLAND_D,
                              bore_fit="H9", lead_in="1.5 x 20 deg", wall=8.8, face_z=Z_GLAND,
                              face_x=[-58.5, 58.5], face_y=[138.0, Y_LID],
                              max_flange_d=32.0,
                              plate_screws=holes([(x, y, Z_GLAND) for x, y in GLAND_SCREWS], (0, 0, -1), M6,
                                                 screw="M6x12", spot=11.0),
                              note="the cables leave along -z, in line with the terminals. One plate across all three, "
                                   "held by the two M6 at its ends, keeps the glands in; keep it above y 139.5 (the "
                                   "NDE shield passes below) and below y 171.5 (the lid)"),
            "coolant_ports": [dict(name=n, point=[s * X_PORT, round(R_OUT * sin(radians(p["angle"])), 4), p["z"]],
                                   outward=[s, 0, 0], press_d=PORT_PRESS_D, press_depth=PORT_PRESS_L, fit="H7", spot_face_d=PORT_SEAT_D,
                                   through_d=PORT_BORE, jacket_r=R_BORE,
                                   note="axis along x, the slide's pull (not radial)")
                              for n, s, p in (("in", -1, D.COOLANT_PORTS[0]), ("out", 1, D.COOLANT_PORTS[1]))],
            "feet": dict(standing_plane_y=Y_FEET, outward=[0, -1, 0],
                         faces=[dict(centre=[sx * FEET_X, Y_FEET, sz * FEET_Z], d=28.0) for sx in (-1, 1) for sz in (-1, 1)],
                         threads=holes([(sx * FEET_X, Y_FEET, sz * FEET_Z) for sx in (-1, 1) for sz in (-1, 1)],
                                       (0, -1, 0), M10)),
            "lifting_eye": holes([(EYE["x"], EYE["y"], EYE["z"])], (0, 1, 0), dict(M10, drill=20.0, depth=17.0),
                                 note="DIN 580 M10; closed with a plug or left open"),
            "vent": dict(point=[VENT["x"], VENT["y"], VENT["z"]], outward=[0, 1, 0], thread="M12x1.5", core=10.5,
                         depth=12.0, through=True, spot_face_d=20.0, note="a hole in the stator's sleeve leads on inside"),
            "drain": dict(point=[DRAIN["x"], DRAIN["y"], DRAIN["z"]], outward=[0, -1, 0], thread="M10x1", core=9.0,
                          depth=10.0, through=True, spot_face_d=17.0),
            "earth": holes([(EARTH["x"], EARTH["y"], EARTH["z"])], (1, 0, 0), dict(M8, drill=15.0, depth=12.0),
                           spot_face_d=20.0, note="protective earth strap"),
            "lv_port": dict(point=[LVPORT["x"], LVPORT["y"], LVPORT["z"]], outward=[-1, 0, 0], bore=LVPORT["d"],
                            through=True, face_y=[LVPORT["y"] - 20, LVPORT["y"] + 20], face_z=[LVPORT["z"] - 9.5, LVPORT["z"] + 9.5],
                            screws=holes([(LVPORT["x"], LVPORT["y"] + s * LVPORT["screw_dy"], LVPORT["z"]) for s in (-1, 1)],
                                         (-1, 0, 0), dict(M5, drill=10.0, depth=8.0)),
                            note="connector of the winding's temperature sensors"),
        },
        "shield_de": {
            "spigot": dict(d=D.SPIGOT_D, z=[Z_END - D.SPIGOT_L, Z_END], fit="h7", sits_in="the recess of the stator's flange, H8"),
            "bearing_seat": dict(d=D.BEARING_DE["D"], z=[D.BEARING_DE["z0"] - 1.0, D.BEARING_DE["z1"]], fit="H7",
                                 shoulder_z=D.BEARING_DE["z1"], shoulder_d=[46.0, 64.0]),
            "seal_seat": dict(d=D.SEAL["D"], z=[D.SEAL["z0"], 121.0], fit="H8", stop_z=D.SEAL["z0"], stop_d=44.0,
                              lead_in="1.5 x 20 deg", hub_face_z=Z_DE_HUB),
            "gearbox_face": dict(z=GEAR["z"], land_d=[GEAR["pilot_d"], GEAR["land_d"]], pilot_d=GEAR["pilot_d"],
                                 pilot_fit="H7", pilot_depth=GEAR["pilot_depth"],
                                 screws=holes([polar(GEAR["pcd"] / 2, GEAR["a0"] + k * 360.0 / GEAR["screws"], GEAR["z"])
                                               for k in range(GEAR["screws"])], (0, 0, 1), dict(M8, drill=14.5, depth=12.0)),
                                 dowels=dict(points=[polar(GEAR["pcd"] / 2, a, GEAR["z"]) for a in GEAR["dowels"]],
                                             d=GEAR["dowel_d"], fit="H7", depth=GEAR["dowel_depth"])),
            "bolt_seat_z": Z_DE_SEAT, "levering_notches_deg": [PRY_A, PRY_A + 180.0],
        },
        "shield_nde": {
            "spigot": dict(d=D.SPIGOT_D, z=[-Z_END, -Z_END + D.SPIGOT_L], fit="h7", left_out_deg=[71.5, 108.5],
                           note="left out at the top: 8 mm of air round the leads' lugs"),
            "bearing_seat": dict(d=D.BEARING_NDE["D"], z=[D.WAVE_SPRING["z0"], D.BEARING_NDE["z1"] + 1.0], fit="H7",
                                 spring_shoulder_z=D.WAVE_SPRING["z0"], shoulder_d=[46.0, 62.0]),
            "resolver_stator_seat": dict(d=D.RESOLVER["stator_od"], z=[D.RESOLVER["z0"], D.RESOLVER["z1"]], fit="H7",
                                         clamp_face_z=D.RESOLVER["z0"], pocket_d=RES["pocket_d"],
                                         clamps=holes([polar(RES["clamp_pcd"] / 2, a, D.RESOLVER["z0"]) for a in RES["clamp_a"]],
                                                      (0, 0, -1), M4, screw="M4x10 with a washer that reaches over the stator's rim"),
                                         wire_hole=dict(point=polar(RES["clamp_pcd"] / 2, RES["wire_a"], D.RESOLVER["z0"]),
                                                        d=RES["wire_hole"])),
            "cover_face": dict(z=RES_FACE_Z, land_d=[RES["pocket_d"], RES["land_d"]],
                               oring_groove=dict(inner_d=RES["groove_id"], width=RES["groove_w"], depth=RES["groove_depth"],
                                                 cord=RES["cord"], oring="103 x 2 HNBR"),
                               screws=holes([polar(RES["pcd"] / 2, RES["a0"] + k * 360.0 / RES["screws"], RES_FACE_Z)
                                             for k in range(RES["screws"])], (0, 0, -1), dict(M5, drill=13.0, depth=10.0),
                                            screw="M5x12 flange head, 5 Nm", grip=4.0, head_seat_z=RES_FACE_Z - 4.0)),
            "bolt_seat_z": Z_NDE_SEAT,
        },
        "resolver_cover": {
            "z": [D.RESOLVER_COVER_Z[0], D.RESOLVER_COVER_Z[1]], "inside_r": 48.5, "inside_z": D.RESOLVER_COVER_Z[0] + 3.5,
            "connector_opening": dict(centre=[0.0, LV_OPEN["y"], LV_OPEN["z"]], outward=[0, 0, -1], width_x=LV_OPEN["w"],
                                      height_y=LV_OPEN["h"], corner_r=LV_OPEN["r"], face_z=LV_OPEN["z"],
                                      screws=holes([(s * LV_OPEN["screw_dx"], LV_OPEN["y"], LV_OPEN["z"]) for s in (-1, 1)],
                                                   (0, 0, -1), dict(M4, drill=8.0, depth=6.5))),
        },
        "terminal_cover": {
            "underside_y": Y_LID, "head_seat_y": Y_LID + LID_T,
            "gasket": dict(kind="moulded cord in a groove of the lid's underside", cord=2.4, groove_w=2.4, groove_depth=1.7,
                           path="runs 1.9 mm outside the cavity's edge, inside the eight screws; its centre line is in "
                                "`path_xz` (closed)", path_xz=gasket_path()),
        },
    }
    out = P.GEN
    out.mkdir(parents=True, exist_ok=True)
    (out / "interfaces.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    return d



# ------------------------------------------------------------------------------------------------ the cast bodies
import math

import numpy as np

import castkit as K
from castkit import box2, cut, meet, seg2, smoothstep, swept, union

ALLOW = 1.25                                   # what the cast leaves for the cutter
TD = math.tan(math.radians(1.5))               # draft of what the slides form
TDI = math.tan(math.radians(1.0))              # draft of the terminal box's core
R_EDGE = 127.8                                 # the flanges between their bosses
Z_FL = 102.5                                   # the back of the housing's flanges (at the drive end SHORT nearer, as all that hangs on its face)
Z_RING = 33.0                                  # the two ring ribs
Z_LOW = 62.0                                   # the low rings beside them


def _slides(points):
    """Points (x, y, ...) sorted to the slide that forms them: (u, v, ...) with v along its pull. 0: +x, 1: +y, 2: -x, 3: -y."""
    out = [[], [], [], []]
    for x, y, *rest in points:
        if abs(x) >= abs(y):
            out[0 if x > 0 else 2].append((y, abs(x), *rest))
        else:
            out[1 if y > 0 else 3].append((x, abs(y), *rest))
    k = max(len(o) for o in out)
    a = np.zeros((4, k, len(points[0])))
    n = np.array([len(o) for o in out])
    for i, o in enumerate(out):
        for j, q in enumerate(o):
            a[i, j] = q
    return a, n


LOBES, LOBE_N = _slides([(R_PCD * cos(radians(a)), R_PCD * sin(radians(a))) for a in BOLT_ANGLES])


def _rib_plan():
    """The ribs as each slide's drawing shows them: straight lines in its own (u, z) plane, seen along its pull. Two
    heights. The deep ones carry: from every tapped boss two ribs run to the ring ribs, half a pitch to either side, and
    an axial rib leads on to the other ring, so the bolts' loads go round the jacket as in a truss. A rib with height
    cannot run slantwise over the line where two slides part (one slide would have to leave its flank by going through
    it); there, beside 45 degrees, the bosses are joined by straight axial ribs, and only the rings cross. The low ones
    divide the panels, so that the jacket does not sing, and tie the bosses that take loads into the truss."""
    pitch = 360.0 / D.SHIELD_BOLTS
    start = {1: 95.0 - SHORT, -1: 95.0}        # where the ribs leave the bosses
    deep, low = [[], [], [], []], [[], [], [], []]

    def u_of(a, s):
        x, y = R_OUT * cos(radians(a)), R_OUT * sin(radians(a))
        return y if s in (0, 2) else x

    def slide_of(a):
        return int(((a + 45) % 360) // 90)

    def line(to, a0, z0, a1, z1, half):
        s = slide_of((a0 + a1) / 2)
        # a line that ends on the joint of two slides runs on past it: each slide draws only its own side
        u0, u1 = (u_of(a, s) * (1.2 if abs((a - 45) % 90) < 1e-6 else 1.0) for a in (a0, a1))
        to[s].append((u0, z0, u1, z1, half))
        return s
    for a in BOLT_ANGLES:
        for e in (-1, 1):
            for h in (-0.5, 0.5):
                if slide_of(a) == slide_of(a + h * pitch):
                    line(deep, a, e * start[e], a + h * pitch, e * Z_RING, 1.55)
                else:
                    line(deep, a, 0.0, a, e * start[e], 1.55)
        line(deep, a + pitch / 2, -Z_RING, a + pitch / 2, Z_RING, 1.55)
        if slide_of(a) == slide_of(a + pitch / 2) and slide_of(a) == slide_of(a - pitch / 2):
            line(low, a, -Z_RING, a, Z_RING, 1.2)
    # the low ring either side of the middle one, from rib to rib; it steps aside to tie in the earth's boss
    for a in BOLT_ANGLES:
        for e in (-1, 1):
            z = e * Z_LOW
            if e < 0 and a < 18.0 < a + pitch:
                z = EARTH["z"]
            lean = pitch / 2 * (start[e] - abs(z)) / (start[e] - Z_RING)
            split = [b for b in (45, 135, 225, 315) if a < b < a + pitch]
            a0, a1 = a + lean, a + pitch - lean
            if split:
                a0 = a if slide_of(a) != slide_of(a + pitch / 2) else a0
                a1 = a + pitch if slide_of(a + pitch) != slide_of(a + pitch / 2) else a1
                line(low, a0, z, split[0], z, 1.2)
                line(low, split[0], z, a1, z, 1.2)
            else:
                line(low, a0, z, a1, z, 1.2)
    out = []
    for segs in (deep, low):
        n = np.array([len(o) for o in segs])
        m = np.zeros((4, n.max(), 5))
        for i, o in enumerate(segs):
            m[i, :len(o)] = o
        out += [m, n]
    return out


RIBS, RIB_N, RIBS_LOW, RIB_LOW_N = _rib_plan()
R_LOW = R_OUT + 0.5 * (R_RIB - R_OUT)          # the low ribs' tops
LID = np.array(LID_BOLTS)
BZM, BHZ = (BZ0 + BZ1) / 2, (BZ1 - BZ0) / 2
CZM, CHZ = (IN_Z0 + IN_Z1) / 2, (IN_Z1 - IN_Z0) / 2
WZM, WHZ = -96.25, 8.75                        # the window: its -z side runs on from the cavity's wall
LANDS = np.array(BLOCK_LANDS)
BLK_M, BLK_H = (BLOCK_Z[0] + BLOCK_Z[1]) / 2, (BLOCK_Z[1] - BLOCK_Z[0]) / 2
PAD_X, PAD_HZ = 58.5, 14.6
LABEL_X, LABEL_T = 18.5, 1.9                   # the laser's panel: its middle, how far it stands out of the wall
Y_PORT = R_OUT * sin(radians(D.COOLANT_PORTS[0]["angle"]))


@K.helper
def box_columns(x, z, grow):
    """The columns round the lid's screws, seen from above."""
    c = 1e3
    for i in range(8):
        g = grow * 0.35 if 2 <= i <= 3 else grow
        c = min(c, math.hypot(x - LID[i, 0], z - LID[i, 1]) - R_COL - g)
    return c


@K.helper
def box_outline(x, z, grow):
    """The terminal box from above: its walls and the screw columns."""
    return union(box2(x, z - BZM, BX, BHZ, BOX_R) - grow, box_columns(x, z, grow), 3.0)


@K.helper
def box_cavity(x, z, shrink):
    return cut(box2(x, z - CZM, IN_X, CHZ, IN_R) + shrink, box_columns(x, z, shrink), 2.5)


@K.helper
def flange2(u, v, s, r):
    """The flange's outline: a ring with a boss round every bolt, each filled along its slide's pull."""
    l = 1e3
    for i in range(LOBE_N[s]):
        l = min(l, swept(u, v, LOBES[s, i, 0], LOBES[s, i, 1], R_LOBE, TD))
    return l


@K.helper
def outline_housing(x, y):
    """The outline of the housing's end faces."""
    r = math.sqrt(x * x + y * y)
    if abs(x) >= abs(y):
        u, v, s = y, abs(x), (0 if x > 0 else 2)
    else:
        u, v, s = x, abs(y), (1 if y > 0 else 3)
    return union(r - R_EDGE, flange2(u, v, s, r), 4.0)


@K.helper
def boss(d, u, v, z, uc, zc, rad, vtop, r):
    """A round boss on the barrel along the slide's pull, its top still to be milled."""
    q = math.hypot(u - uc, z - zc) - rad - (vtop - v) * TD
    return union(d, max(q, v - vtop - ALLOW), r)


@K.field
def f_housing(x, y, z):
    az, r = abs(z), math.sqrt(x * x + y * y)
    near = SHORT if z > 0.0 else 0.0           # the drive end's face, flange and bosses stand this much nearer
    ez = az + near
    if abs(x) >= abs(y):
        u, v, s = y, abs(x), (0 if x > 0 else 2)
    else:
        u, v, s = x, abs(y), (1 if y > 0 else 3)
    d = r - R_OUT
    l = flange2(u, v, s, r)
    if r > 108.0:
        # low ribs: the middle ring, and what the plan adds
        g = az - 1.2
        for i in range(RIB_LOW_N[s]):
            g = union(g, seg2(u, z, RIBS_LOW[s, i, 0], RIBS_LOW[s, i, 1], RIBS_LOW[s, i, 2], RIBS_LOW[s, i, 3]) - RIBS_LOW[s, i, 4], 2.0)
        g = meet(g - (R_LOW - r) * TD, r - R_LOW, 0.9)
        d = union(d, g, 2.2)
        # the deep ones, deepest at the bosses where the bolts pull
        top = R_RIB - (R_RIB - R_OUT) * 0.32 * smoothstep(92.0 - near, Z_RING, az)
        g = abs(az - Z_RING) - 1.6
        for i in range(RIB_N[s]):
            g = union(g, seg2(u, z, RIBS[s, i, 0], RIBS[s, i, 1], RIBS[s, i, 2], RIBS[s, i, 3]) - RIBS[s, i, 4], 3.0)
        g = meet(g - (top - r) * TD, r - top, 1.1)
        d = union(d, g, 2.8)
        # the flanges, and behind them the tapped bosses that run out into the ribs: blended back to back and only then cut
        # to the outline, or the two would swell each other's sides and the face would stand proud of what lies on it
        g = union(meet(l, (r - 47.0 - ez) * 0.70710678, 3.0), Z_FL + (r - R_OUT) * TD - ez, 2.5)
        d = union(d, meet(union(r - R_EDGE, l, 4.0), g, 1.2), 2.5)
    # bosses on the barrel
    if s == 0:
        d = boss(d, u, v, z, Y_PORT, D.COOLANT_PORTS[1]["z"], PORT_BOSS_D / 2, X_PORT, 4.0)
        d = boss(d, u, v, z, EARTH["y"], EARTH["z"], 10.5, EARTH["x"], 3.5)
    elif s == 2:
        d = boss(d, u, v, z, Y_PORT, D.COOLANT_PORTS[0]["z"], PORT_BOSS_D / 2, X_PORT, 4.0)
        q = max(box2(u - LVPORT["y"], z - LVPORT["z"], 20.5, 10.0, 5.0) - (-LVPORT["x"] - v) * TD, v + LVPORT["x"] - ALLOW)
        d = union(d, q, 3.0)
    if s == 0 or s == 2:                       # the pads the first clamping stands on
        q = max(box2(u, z, 14.0, 9.0, 3.5) - (X_CLAMP - v) * TD, v - X_CLAMP - ALLOW)
        d = union(d, q, 3.0)
    if y > 60.0:
        d = boss(d, x, y, z, VENT["x"], VENT["z"], 10.8, VENT["y"], 3.5)
        q = math.hypot(x, z - EYE["z"])
        w = max(q - 12.5 - (EYE["y"] - y) * TD, y - EYE["y"] - ALLOW)
        w = union(w, meet(abs(z - EYE["z"]) - 2.0 - (141.0 - y) * TD, max((y - 141.0 + (abs(x) - 12.0) * 0.74) / 1.244, abs(x) - 60.0), 1.5), 3.0)
        w = union(w, meet(abs(x) - 2.0 - (141.0 - y) * TD, max((y - 141.0 + (abs(z - EYE["z"]) - 12.0) * 0.62) / 1.177, abs(z - EYE["z"]) - 45.0), 1.5), 3.0)
        d = union(d, w, 4.0)
    if y > 85.0 and z < -10.0:
        grow = (Y_LID - y) * TD
        b = box_outline(x, z, grow)
        q = meet(box2(x, z + Z_END + ALLOW - PAD_HZ, PAD_X, PAD_HZ, 5.0), 138.0 - y - (z + Z_END) * TD, 1.0)
        b = union(b, q, 1.2)
        # stiffening ribs down its sides
        w = 1e3
        for k in range(3):
            w = min(w, abs(z + 92.0 - 20.0 * k) - 1.5)
        w = max(meet(w - grow * 0.5, abs(x) - BX - 3.0 - grow, 1.1), 50.0 - abs(x))
        q = 1e3
        for k in range(3):
            q = min(q, abs(x - 37.0 * (k - 1)) - 1.5)
        q = max(meet(q - grow * 0.5, z - BZ1 - 3.0 - grow, 1.1), -46.0 - z)
        w = meet(min(w, q), (y - 161.0 + 1.3 * max(abs(x) - BX, z - BZ1)) / 1.64, 1.2)
        b = union(b, w, 2.5)
        # a flat panel for the laser, on the side that faces the gearbox
        w = max(abs(x - LABEL_X) - 14.9 - grow * 0.3, -46.0 - z)
        b = union(b, meet(meet(w, y - 157.5, 2.0), z - BZ1 - LABEL_T - grow, 0.8), 1.2)
        d = union(d, max(b, y - Y_LID - ALLOW), 4.0)
        # its cavity, the lands for the terminal block, the window
        shrink = (Y_LID - y) * TDI
        c = meet(box_cavity(x, z, shrink), R_OUT - r, 4.0)
        d = cut(d, c, 2.0)
        q = 1e3
        for k in range(4):
            q = min(q, box2(x - LANDS[k, 0], z - BLK_M, LANDS[k, 1], BLK_H, 3.0))
        d = union(d, max(q - (Y_BLOCK - y) * TD, y - Y_BLOCK - ALLOW), 3.0)
        w = max(box2(x, z - WZM, WINDOW["x"][1], WHZ, WINDOW["r"]) - (y - 120.0) * TDI, y - 134.0, 92.0 - y)
        d = cut(d, w, 1.5)
    if y < -40.0:
        d = boss(d, x, -y, z, DRAIN["x"], DRAIN["z"], 10.0, -DRAIN["y"], 3.5)
        ax, w = abs(x), -y
        dep = 150.0 - w
        q = max(math.hypot(ax - FEET_X, az - FEET_Z) - 14.0 - dep * TD, w - 150.0 - ALLOW, 60.0 - w)
        web = meet(max(abs(ax - FEET_X) - 2.7 - dep * TD, az - FEET_Z), max((w - 113.0 - 0.0115 * z * z) * 0.8, w - 143.0), 1.8)
        q = union(q, max(web, 60.0 - w), 4.0)
        pl = max((w - 125.5 - (ax - 14.0) * 0.46) / 1.101, (ax - 86.0) * 0.9630 + (w - 143.0) * 0.2696)
        pl = max(pl, w - 143.0)
        gu = meet(abs(az - FEET_Z) - 2.4 + pl * TD, pl, 1.8)
        q = union(q, max(gu, 40.0 - w), 4.0)
        d = union(d, q, 5.0)
    return max(d, ez - Z_END - ALLOW)


@K.helper
def fold(x, y, a0, pitch):
    """Into the sector of the nearest spoke: (across it, along it)."""
    p = math.atan2(y, x) - math.radians(a0)
    q = math.radians(pitch)
    p -= q * math.floor(p / q + 0.5)
    r = math.sqrt(x * x + y * y)
    return r * math.sin(p), r * math.cos(p)


@K.helper
def ringdots(x, y, r, a0, n):
    """Distance to the nearest of n points on a circle."""
    u, v = fold(x, y, a0, 360.0 / n)
    return math.hypot(u, v - r)


@K.helper
def outline_shield(x, y):
    """The housing's flange outline again, a hair smaller, so that the joint shows an even step."""
    return outline_housing(x, y) + 0.3


SI = Z_END - 0.6                               # the inner face of the shields' web (s = |z|)
SO = 118.2                                     # and its outer face


PRY_A = 162.0                                  # the levering notches, here and opposite
GAP_C, GAP_S = cos(radians(18.5)), sin(radians(18.5))      # half the opening in the NDE spigot, at the top


@K.helper
def shield_common(x, y, s, r, r_web, gap):
    """What the two shields share: web, rim with its raised seats, spigot. r_web: the rim's inner edge. gap: below 0
    where the spigot is left out."""
    o = outline_shield(x, y)
    top = s - 122.6
    pad = meet(ringdots(x, y, R_PCD, D.SHIELD_BOLT_ANGLE0, D.SHIELD_BOLTS) - 9.6 + (s - 122.6) * TD, s - Z_DE_SEAT - ALLOW, 0.4)
    rim = meet(o + (s - Z_END) * TD, union(top, pad, 0.7), 1.4)
    rim = meet(rim, r_web - (s - SO) * TD - r, 1.2)
    web = max(s - SO, r - 118.0)
    d = union(web, rim, 2.5)
    # two notches in the joint's edge: the liquid gasket glues the shield on, a lever has to get in somewhere
    u, v = fold(x, y, PRY_A, 180.0)
    d = cut(d, meet(meet(abs(u) - 6.5, 124.3 - v, 1.5), s - 116.6, 0.8), 0.6)
    # the inner face; the spigot stands out of it
    inner = SI - s
    sp = meet(max(r - 121.3, 113.0 + (s - Z_END) * TD - r, Z_END - D.SPIGOT_L - ALLOW - s), -gap, 1.5)
    face = max(Z_END - ALLOW - s, (121.2 if gap < 0.0 else 119.0) - r)
    inner = min(inner, face)
    return d, inner, sp


@K.field
def f_shield_de(x, y, s):
    r = math.sqrt(x * x + y * y)
    d, inner, sp = shield_common(x, y, s, r, 100.0, 1000.0)
    # the gearbox land
    q = max(r - 119.6 + (s - 122.6) * TD, 98.7 - r, s - GEAR["z"] - ALLOW)
    d = union(d, q, 1.5)
    u, v = fold(x, y, D.SHIELD_BOLT_ANGLE0, 36.0)
    # hub and ribs outside
    hub = max(r - 37.6 - (Z_DE_HUB - s) * TD, s - Z_DE_HUB - ALLOW)
    top = s - 121.8
    rib = max(meet(abs(u) - 1.8 + top * TD, top, 1.2), v - 104.0, 20.0 - v)
    d = union(d, union(hub, rib, 3.0), 2.5)
    # the drain: oil that passes the gearbox's own seal finds its way out below
    if y < 0:
        d = cut(d, max(meet(abs(x) - 4.0 - (s - 123.0) * TD, 123.0 - s, 1.5), 90.0 - r), 1.2)
    d = max(d, inner)
    # inside: hub, ten webs set between the outer ribs, bosses of the gearbox's screws and dowels
    tube = max(r - 43.8 - (s - 90.0) * TD, D.SHIELD_DE_Z[0] - ALLOW - s)
    u2, v2 = fold(x, y, D.SHIELD_BOLT_ANGLE0 + 18.0, 36.0)
    slope = (94.0 + (v2 - 43.0) * 0.86 - s) / 1.319
    gus = max(meet(abs(u2) - 1.6 - (s - 94.0) * TD, slope, 1.2), 40.0 - v2)
    # the land is cored out from inside between the bosses
    core = meet(abs(r - 107.0) - 4.6 + (s - SI) * TD, s - 120.3, 1.8)
    b = ringdots(x, y, GEAR["pcd"] / 2, GEAR["a0"], GEAR["screws"]) - 7.6
    b2 = min(ringdots(x, y, GEAR["pcd"] / 2, GEAR["dowels"][0], 2) - 6.6, abs(u2) - 1.7)
    core = cut(core, min(b, b2) - (s - 104.0) * TD, 2.0)
    d = cut(d, core, 1.5)
    ins = union(union(tube, gus, 3.0), sp, 2.0)
    ins = union(ins, max(b - (s - 104.0) * TD, 106.7 - s), 2.0)
    ins = union(ins, meet(ringdots(x, y, GEAR["pcd"] / 2, GEAR["dowels"][0], 2) - 6.6 - (s - 104.0) * TD, 112.0 - s, 1.0), 2.0)
    return union(d, max(ins, s - SI - 1.0), 3.0)


@K.field
def f_shield_nde(x, y, s):
    r = math.sqrt(x * x + y * y)
    # the leads' lugs lie under the top of this shield: there the spigot is left out, so that 8 mm of air stay round them
    d, inner, sp = shield_common(x, y, s, r, 113.5, abs(x) * GAP_C - y * GAP_S if y > 0 else 1000.0)
    # the resolver's housing: a thick round boss, milled in front
    zc = -RES_FACE_Z
    hub = max(r - RES["land_d"] / 2 - (zc - s) * TD, s - zc - ALLOW)
    u, v = fold(x, y, D.SHIELD_BOLT_ANGLE0, 36.0)
    top = s - 123.0 + (v - 66.0) * 0.012
    rib = max(meet(abs(u) - 1.9 + top * TD, top, 1.3), v - 119.0, 20.0 - v)
    ring = max(meet(abs(r - 91.0) - 1.7 + (s - 121.6) * TD, s - 121.6, 1.2), 0.0 * r - 1.0)
    d = union(d, union(union(hub, rib, 3.0), ring, 2.5), 3.0)
    d = max(d, inner)
    # inside: the bearing's hub, webs, and the thick boss cored out between its screw bosses
    core = meet(abs(r - 52.0) - 9.6 + (s - SI) * TD, s - 117.6, 2.0)
    b5 = ringdots(x, y, RES["pcd"] / 2, RES["a0"], RES["screws"]) - 5.4 - (s - 108.0) * TD
    b4 = ringdots(x, y, RES["clamp_pcd"] / 2, RES["clamp_a"][0], 3) - 4.8 - (s - 108.0) * TD
    bw = math.hypot(x, y + RES["clamp_pcd"] / 2) - 6.6 - (s - 108.0) * TD
    core = cut(core, min(min(b5, b4), bw), 2.0)
    d = cut(d, core, 1.5)
    tube = max(r - 38.8 - (s - 90.0) * TD, -D.SHIELD_NDE_Z[1] - ALLOW - s)
    u2, v2 = fold(x, y, D.SHIELD_BOLT_ANGLE0 + 18.0, 36.0)
    slope = (94.0 + (v2 - 38.0) * 0.72 - s) / 1.232
    gus = max(meet(abs(u2) - 1.6 - (s - 94.0) * TD, slope, 1.2), 35.0 - v2)
    ins = union(union(tube, gus, 3.0), sp, 2.0)
    ins = union(ins, meet(b5, 108.6 - s, 1.0), 2.0)
    ins = union(ins, meet(b4, 109.8 - s, 1.0), 2.0)
    return union(d, max(ins, s - SI - 1.0), 3.0)


@K.field
def f_resolver_cover(x, y, s):
    r = math.sqrt(x * x + y * y)
    zc = -RES_FACE_Z
    dots = ringdots(x, y, RES["pcd"] / 2, RES["a0"], RES["screws"])
    o = union(r - 56.5, dots - 6.6, 4.0) + (s - zc) * TD
    seat = meet(dots - 6.0 + (s - 127.0) * TD, s - zc - 4.0 - ALLOW, 0.4)
    fl = meet(o, union(s - zc - 3.9, max(seat, r - 200.0), 1.0), 1.2)
    dome = meet(r - 52.2 + (s - zc) * 0.055, s - 139.0, 7.0)
    d = union(fl, dome, 3.0)
    # shallow ribs across the front, and the connector's pad
    q = box2(x, y - LV_OPEN["y"], 25.5, 10.8, 5.0) + (s - 139.0) * TD
    d = union(d, max(q, s + LV_OPEN["z"] - 0.9, 136.0 - s), 2.0)
    cav = meet(r - 48.7 + (s - zc) * 0.03, s - 135.4, 5.0)
    bosses = min(math.hypot(x - LV_OPEN["screw_dx"], y - LV_OPEN["y"]), math.hypot(x + LV_OPEN["screw_dx"], y - LV_OPEN["y"])) - 4.4
    cav = cut(cav, meet(bosses - (s - 130.0) * TD, 130.3 - s, 0.8), 1.5)
    d = cut(d, cav, 0.6)
    d = cut(d, box2(x, y - LV_OPEN["y"], LV_OPEN["w"] / 2, LV_OPEN["h"] / 2, LV_OPEN["r"]) - (s - 138.0) * TD, 0.5)
    return max(d, zc - ALLOW - s)


GASKET_W, GASKET_D, GASKET_OFF = 2.4, 1.7, 1.9


@K.field
def f_terminal_cover(x, y, z):
    t = Y_LID + LID_T
    q = box2(x, z + Z_END + ALLOW - PAD_HZ, PAD_X, PAD_HZ, 5.0)
    o = union(box_outline(x, z, 0.0), q, 1.2) + 0.25 + (y - Y_LID) * TD
    o = meet(o, -Z_END + 0.3 - z, 1.0)
    c = 1e3
    for i in range(8):
        c = min(c, math.hypot(x - LID[i, 0], z - LID[i, 1]))
    seat = meet(c - 5.6 + (y - t) * TD, y - t - ALLOW, 0.3)
    d = meet(o, union(y - t + 1.3, seat, 0.6), 1.3)
    # the raised field and its ribs
    fld = meet(box2(x, z - CZM + 0.5, 50.0, 25.5, 6.0) + (y - 179.0) * TD, y - 179.0, 1.5)
    d = union(d, fld, 2.0)
    w = 1e3
    for k in range(3):
        w = min(w, abs(abs(x) - 30.0 - 7.0 * k) - 1.3)
    w = meet(max(w + (y - 181.0) * TD, abs(z - CZM + 0.5) - 21.5), y - 181.0, 1.0)
    d = union(d, max(w, 176.0 - y), 1.5)
    # hollow below the field; the gasket's groove
    hol = meet(box2(x, z - CZM + 0.5, 46.0, 21.5, 5.0) + (y - Y_LID) * TD, y - 174.6, 2.5)
    d = cut(d, hol, 0.8)
    g = abs(box_cavity(x, z, 0.0) - GASKET_OFF) - GASKET_W / 2 + (y - Y_LID) * TD
    d = cut(d, meet(g, y - Y_LID - GASKET_D, 0.4), 0.3)
    return max(d, Y_LID - ALLOW - y)


# ------------------------------------------------------------------------------------------------ what is cast in
X_, Y_, Z_ = (1, 0, 0), (0, 1, 0), (0, 0, 1)
RIGHT = ((0, 0, -1), Y_, X_)                   # reading, up and out for someone who looks at the +x side
LEFT = ((0, 0, 1), Y_, (-1, 0, 0))             # and at the -x side
FRONT = (X_, Y_, Z_)                           # the DE; the NDE parts are modelled mirrored, so:
BACK = ((-1, 0, 0), Y_, Z_)


def _box_grid(m, O, fr, cols, rows, a, b, letters):
    """The foundry's table: shift, die, week; a letter is struck off or a dot added as the series goes on."""
    seg = [[0, j * b, cols * a, j * b] for j in range(rows + 1)] + [[i * a, 0, i * a, rows * b] for i in range(cols + 1)]
    seg = np.array(seg, float) - np.tile([cols * a / 2, rows * b / 2], 2)
    m.lines(seg, (O, *fr), 0.3, 0.22)
    for k, ch in enumerate(letters):
        if ch != " ":
            i, j = k % cols, rows - 1 - k // cols
            p = np.asarray(O, float) + ((i + 0.5 - cols / 2) * a) * np.asarray(fr[0]) + ((j + 0.22 - rows / 2) * b) * np.asarray(fr[1])
            m.text(ch, p, *fr, 0.56 * b, H=0.28, w=0.42)


def marks_housing(m):
    r = lambda u: sqrt(R_OUT ** 2 - u * u)
    for u, t, size in ((63.6, "PCG-14", 4.4), (56.6, "000 101", 4.4), (47.8, ">AlSi10Mg<", 3.1)):
        m.text(t, (r(u), u, 16.8), *RIGHT, size, H=0.45)
    m.date((r(57.5), 57.5, -16.8), *RIGHT, r=8.2)
    _box_grid(m, (-r(57.5), 57.5, 16.8), LEFT, 3, 3, 7.0, 7.0, "ABC12 X E")
    m.text("İZMİR", (-r(62.0), 62.0, -16.8), *LEFT, 4.6, H=0.45)
    m.text("D 2/2", (-r(52.0), 52.0, -16.8), *LEFT, 3.6, H=0.4)
    # the coolant's way; either port lies to the reader's left: IN points away from it, into the jacket, OUT towards it
    for e, fr, t, way in ((-1, LEFT, "IN", -1), (1, RIGHT, "OUT", 1)):
        z = e * 15.0
        u = -57.0
        m.text(t, (e * r(u), u - 6.0, z), *fr, 4.6, H=0.45)
        head, s = (6.5, 1.0) if way < 0 else (-6.5, -1.0)
        m.lines([[-6.5, 0, 6.5, 0], [head, 0, head - s * 3.0, 1.9], [head, 0, head - s * 3.0, -1.9]],
                ((e * r(u + 5.0), u + 5.0, z), *fr), 0.8, 0.45)
    # protective earth, beside its boss
    m.lines([[0, 3.0, 0, 0.2], [-2.6, 0.2, 2.6, 0.2], [-1.7, -1.2, 1.7, -1.2], [-0.8, -2.6, 0.8, -2.6]],
            ((r(38.8), 38.8, -92.5), *RIGHT), 0.55, 0.4)
    m.ring(((r(38.8), 38.8, -92.5), *RIGHT), 4.6, 0.5, 0.4)
    # what the laser wrote on the panel: a data matrix that a scanner reads, and the same in letters
    from shapely.geometry import MultiPolygon, box
    dark = m.book.add(P.BLACK_OXIDE, P.PLAIN)
    n = np.array([0.0, TD, 1.0]) / sqrt(1 + TD * TD)
    up = np.array([0.0, 1.0, -TD]) / sqrt(1 + TD * TD)
    y0, a = 142.6, 0.54
    fr = (np.array([LABEL_X - 13.6, y0, BZ1 + LABEL_T + (Y_LID - y0) * TD]), np.array([1.0, 0, 0]), up, n)
    g = K.data_matrix("PCG-14 000 101 SN261222-0001")
    runs = []
    for i, row in enumerate(g):
        e = np.flatnonzero(np.diff(np.r_[0, row.astype(int), 0]))
        runs += [box(p * a, (len(g) - 1 - i) * a + 0.004, q * a, (len(g) - i) * a - 0.004) for p, q in zip(e[::2], e[1::2])]
    m.printed(MultiPolygon(runs), fr, dark)
    for k, t in enumerate(("PCG-14", "000 101", "22.12.2026", "SN 0001")):
        o = fr[0] + 12.6 * fr[1] + (8.9 - 2.95 * k) * up
        m.printed(m.strokes_of(t, 1.85, 0.27), (o, *fr[1:]), dark)
    # where the metal came in (below, on the DE flange) and where it ran over: the stubs are sheared off, a trace stays
    for a, half, w in ((270, 25.0, 2.3), (18, 6.5, 1.7), (162, 6.5, 1.7), (198, 6.5, 1.7), (342, 6.5, 1.7)):
        n = (cos(radians(a)), sin(radians(a)), 0.0)
        m.lines([[-half, 0, half, 0]], ((R_EDGE * n[0], R_EDGE * n[1], Z_DE - 5.1), (n[1], -n[0], 0.0), Z_, n), w, 0.4 if half > 10 else 0.3)
    for k, a in enumerate((45, 135, 225, 315)):
        m.seam(a, 0.4 - Z_END, Z_DE - 0.4, 118.0, 142.0, seed=k + 3)


def marks_shield_de(m):
    m.arc_text("PCG-14", 82.0, 90.0, 5.2, z=SO)
    m.arc_text("000 102", 72.5, 90.0, 5.2, z=SO)
    m.arc_text(">AlSi10Mg<", 80.0, 126.0, 4.2, z=SO)
    c, s = cos(radians(54)), sin(radians(54))
    m.date((74 * c, 74 * s, SO), *FRONT, r=9.0)
    c, s = cos(radians(162)), sin(radians(162))
    _box_grid(m, (77 * c, 77 * s, SO), FRONT, 3, 2, 7.0, 7.0, "AB C 1")
    m.arc_text("İZMİR", 80.0, 234.0, 4.6, z=SO, top=False)
    m.arc_text("D 1/2", 80.0, 306.0, 4.2, z=SO, top=False)
    inner = (X_, (0, -1, 0), (0, 0, -1))
    for k in range(10):                        # the ejectors pushed here
        a = radians(36 * k)
        m.pin(((86 * cos(a), 86 * sin(a), SI), *inner), 8.0, 0.2)


def marks_shield_nde(m):
    m.arc_text("PCG-14", 98.0, 90.0, 5.2, z=SO, mirror=-1.0)
    m.arc_text("000 103", 98.0, 54.0, 5.2, z=SO, mirror=-1.0)
    m.arc_text(">AlSi10Mg<", 98.5, 126.0, 4.2, z=SO, mirror=-1.0)
    for a, w in ((18, "date"), (162, "grid")):
        c, s = cos(radians(a)), sin(radians(a))
        if w == "date":
            m.date((102.3 * c, 102.3 * s, SO), *BACK, r=7.2)
        else:
            _box_grid(m, (102.0 * c, 102.0 * s, SO), BACK, 3, 2, 6.0, 6.0, "AB C 1")
    m.arc_text("İZMİR", 101.0, 234.0, 4.4, z=SO, top=False, mirror=-1.0)
    m.arc_text("D 1/2", 101.0, 306.0, 4.2, z=SO, top=False, mirror=-1.0)
    inner = (X_, (0, -1, 0), (0, 0, -1))
    for k in range(10):
        a = radians(36 * k)
        m.pin(((90 * cos(a), 90 * sin(a), SI), *inner), 8.0, 0.2)


def marks_resolver_cover(m):
    m.text("PCG-14 000 104", (0, 27.0, 139.0), *BACK, 3.9, H=0.4)
    m.text(">AlSi10Mg<", (0, 18.0, 139.0), *BACK, 3.4, H=0.35)
    m.date((0, 2.5, 139.0), *BACK, r=7.2)
    for sx in (-1, 1):
        m.pin(((sx * 36.0, 4.0, 139.0), *BACK), 7.0, 0.15)


def marks_terminal_cover(m):
    top = (X_, (0, 0, -1), Y_)
    y, zc = 179.0, CZM - 0.5
    # the warning: a triangle and the bolt of high voltage
    R = 12.4
    tri = [(R * cos(radians(a)), R * sin(radians(a))) for a in (90, 210, 330)]
    O = (0, y, zc - 9.5)
    m.lines([[*tri[k], *tri[(k + 1) % 3]] for k in range(3)], (O, *top), 1.7, 0.6)
    bolt = [(1.3, 7.2), (-2.6, 0.9), (-0.35, 1.5), (-1.7, -2.3), (-3.0, -1.7), (-1.0, -5.4), (1.0, -1.9), (0.0, -2.3), (2.4, 3.1), (0.1, 2.4), (2.9, 7.2)]
    m.shape([(0.82 * a, 0.82 * b - 0.4) for a, b in bolt], (O, *top), 0.6)
    m.text("DİKKAT YÜKSEK GERİLİM", (0, y, zc + 8.6), *top, 3.1, H=0.45, w=0.62)
    m.text("HIGH VOLTAGE 800 V", (0, y, zc + 15.4), *top, 3.1, H=0.45, w=0.62)
    m.text("PCG-14 000 105", (0, y, zc + 21.2), *top, 2.3, H=0.35, w=0.42)
    for t, x in zip("UVW", D.TERMINAL_X):
        m.text(t, (x, Y_LID + LID_T - 1.3, -103.0), *top, 5.0, H=0.5)


# ------------------------------------------------------------------------------------------------ the machining
RHO = 2.68                                     # g/cm3, die-cast AlSi10Mg
SKIN = (P.AL_CAST, P.BLASTED)


def _start(name, f, lo, hi, h, tol, ndev, mirror=False):
    V, N, T = K.mesh_field(f, lo, hi, h, name)
    V, N, T = K.decimate(f, V, N, T, tol, ndev, h=h, name=name)
    book = K.Book()
    cast = book.add(*SKIN, params=(0.22, 5.0), kind="cast")
    body = K.solid(V, N, T, np.full(len(T), cast), False)
    m = K.Marks(f, book, *SKIN, (0.22, 5.0))
    globals()["marks_" + name](m)
    body = m.onto(body)
    K.log(name, f"{m.n} marks cast in: {body.num_tri()} triangles")
    return body, book, K.Cutters(book, P.AL_CAST, mirror), cast


def _finish(name, body, book, cutters, f, cast, meta, width=0.25, rule=None, step=0.45):
    s = body - cutters.union()
    K.log(name, f"machined: {s.num_tri()} triangles")
    s = K.break_edges(s, book, f, width, step, rule, name)
    bits = s.decompose()
    if len(bits) > 1:
        bits.sort(key=lambda b: -b.volume())
        K.log(name, "loose bits thrown away:", [round(b.volume(), 3) for b in bits[1:6]], len(bits) - 1)
        assert bits[1].volume() < 5.0, "a real piece has come loose"
        s = bits[0]
    part = P.Part(name, *meta.pop("names"))
    K.to_part(part, s, book, f, [cast], cutters.mirror)
    # written beside gen/ first and moved over in one step: whoever reads gen/ never meets half a file
    tmp = P.GEN / "_neu"
    meta.setdefault("data", cards()[name])
    info = part.save(tmp, mass_g=round(part.volume() * RHO / 1000.0, 1), density=RHO, group="housing",
                     material=dict(tr="EN AC-AlSi10Mg(Fe), basınçlı döküm", en="EN AC-AlSi10Mg(Fe), high-pressure die casting"), **meta)
    for ext in ("pmsh", "json"):
        os.replace(tmp / f"{name}.{ext}", P.GEN / f"{name}.{ext}")
    K.log(name, f"{info['triangles']} triangles, {len(part.faces)} faces, {info['volume_mm3'] * RHO / 1e6:.3f} kg, "
          f"inverted {info['inverted']}, lo {info['lo']}, hi {info['hi']}")
    return info


def _shield_holes(c, z0):
    """What every shield gets: ten seats and holes for the housing's screws."""
    for a in BOLT_ANGLES:
        p = polar(R_PCD, a, Z_DE_SEAT)
        c.spotface(p, (0, 0, 1), 10.1, 5.0, 0.12, 3.2)
        c.through(p, (0, 0, 1), SHIELD_HOLE / 2, D.SHIELD_T)


def _spigot(c, r_in):
    """The flange's face and the spigot, turned in one clamping."""
    t = c._turned
    o, z = (0, 0, 0), (0, 0, 1)
    face = t((0, 0, Z_END), z, 0.16, 0.8, 1.6, 1, kind="plane", data=((0, 0, Z_END), (0, 0, -1)))
    rel, cyl = t(o, z, 0.08, 0.4, 1.6, 0), t(o, z, 0.12, 0.8, 1.6, 0)
    tip = t((0, 0, Z_END - D.SPIGOT_L), z, 0.16, 0.8, 3.2, 1, kind="plane", data=((0, 0, Z_END - D.SPIGOT_L), (0, 0, -1)))
    r, zt = D.SPIGOT_D / 2, Z_END - D.SPIGOT_L
    c.turned([(r_in, zt - 6, tip), (150, zt - 6, tip), (150, Z_END, face), (r + 0.7, Z_END, rel), (r + 0.6, Z_END + 0.25, rel),
              (r - 0.1, Z_END + 0.25, rel), (r - 0.25, Z_END, rel), (r - 0.25, Z_END - 0.8, rel), (r, Z_END - 1.2, cyl),
              (r, zt + 1.4, rel), (r - 0.4, zt, tip), (r_in, zt, tip)])


def housing(h=0.3, tol=0.007, ndev=2.0):
    f = f_housing
    body, book, c, cast = _start("housing", f, (-142, -153, -117), (142, 175, Z_DE + 3), h, tol, ndev)
    x, y, z = (1, 0, 0), (0, 1, 0), (0, 0, 1)
    from bought import PLUGS, shield_bolt_turns, stand

    def tight(axis, turn, deep, th):
        """Where a thread starts whose groove takes the crest of the screw that is tight in it, `turn` degrees round and its end `deep`
        below the face: or a section would show one metal inside the other."""
        F, X = K.frame(axis), np.reshape(stand((0, 0, 0), axis, turn), (3, 4))[:, 0]
        return dict(start=math.atan2(X @ F[1], X @ F[0]) + 2 * pi * deep / th["pitch"], play=0.03)
    for e, length in SHIELD_BOLT_L.items():
        c.face((0, 0, Z_FACE[e]), (0, 0, e), 190.0, 5.0, 40.0, 1.2, 1.6, path_r=R_PCD - 1.0)
        for a, turn in zip(BOLT_ANGLES, shield_bolt_turns("de" if e > 0 else "nde")):
            c.tapped(polar(R_PCD, a, Z_FACE[e]), (0, 0, e), M8, **tight((0, 0, e), turn, length - (Z_DE_SEAT - abs(Z_FACE[e])), M8))
    main = c._turned((0, 0, 0), z, 0.12, 0.8, 1.6, 0, bored=True, kind="cyl", data=((0, 0, 0), z, R_BORE))
    lead = c._turned((0, 0, 0), z, 0.1, 0.8, 1.6, 0, bored=True)
    ll = 0.8 / math.tan(math.radians(20))
    ro = R_BORE + 0.8 + 3 * math.tan(math.radians(20))
    c.turned([(0, -Z_END - 3, lead), (ro, -Z_END - 3, lead), (R_BORE, -Z_END + ll, main), (R_BORE, Z_DE - ll, lead),
              (ro, Z_DE + 3, lead), (0, Z_DE + 3, lead)])
    # the terminal box
    c.plane(K.rounded_rect(80, 60, 5), (0, Y_LID, -78.0), y, 6.0, x, 31.5, 1.0, 50.0, 1.6, xdir=x)
    for px, pz in LID_BOLTS:
        c.tapped((px, Y_LID, pz), y, M5)
    c.plane(K.rounded_rect(52.6, 14.4, 3), (0, Y_BLOCK, BLK_M), y, 5.0, x, 10.0, 0.4, 15.0, 1.6, xdir=x)
    for px, pz in BLOCK_SCREWS:
        c.tapped((px, Y_BLOCK, pz), y, dict(M5, drill=10.0, depth=8.0))
    for px in GLAND_X:
        c.bore((px, GLAND_Y, Z_GLAND), (0, 0, -1), GLAND_D / 2, 13.0, 0.55, 1.5, feed=0.12)
    for px, py in GLAND_SCREWS:
        c.tapped((px, py, Z_GLAND), (0, 0, -1), M6)
    # coolant ports
    for e, q in ((-1, D.COOLANT_PORTS[0]), (1, D.COOLANT_PORTS[1])):
        o = (e * X_PORT, Y_PORT, q["z"])
        c.spotface(o, (e, 0, 0), 21.0, 4.0, 0.14, 1.6)
        c.bore(o, (e, 0, 0), PORT_PRESS_D / 2, PORT_PRESS_L, 0.4, 1.0, feed=0.08, ra=0.8)
        c.bore(o, (e, 0, 0), PORT_BORE / 2, 31.0, 0.0, drilled=True, feed=0.2, ra=3.2, brk=0.7)
    # feet
    c.plane(K.rounded_rect(94, 80, 5), (0, Y_FEET, 0), (0, -1, 0), 5.0, x, 40.0, 1.2, 60.0, 3.2, xdir=z)
    for sx in (-1, 1):
        for sz in (-1, 1):
            c.tapped((sx * FEET_X, Y_FEET, sz * FEET_Z), (0, -1, 0), M10)
    o = (EYE["x"], EYE["y"], EYE["z"])
    c.spotface(o, y, 17.0, 5.0, 0.14, 3.2)
    c.tapped(o, y, dict(M10, drill=20.0, depth=17.0))
    o = (VENT["x"], VENT["y"], VENT["z"])
    c.spotface(o, y, 13.5, 4.0, 0.12, 1.6)
    th = dict(thread="M12x1.5", pitch=1.5, core=10.5, minor=10.376, drill=18.0, depth=12.0, csk=13.0)
    c.tapped(o, y, th, brk=0.7, **tight(y, *PLUGS["vent"], th))            # the o-rings pass its mouth on their way in
    o = (DRAIN["x"], DRAIN["y"], DRAIN["z"])
    c.spotface(o, (0, -1, 0), 13.0, 4.0, 0.12, 1.6)
    th = dict(thread="M10x1", pitch=1.0, core=9.0, minor=8.917, drill=18.0, depth=10.0, csk=10.8)
    c.tapped(o, (0, -1, 0), th, **tight((0, -1, 0), *PLUGS["drain"], th))
    o = (EARTH["x"], EARTH["y"], EARTH["z"])
    c.spotface(o, x, 13.0, 4.0, 0.12, 1.6)
    c.tapped(o, x, dict(M8, drill=15.0, depth=12.0))
    # the sensors' connector
    o = (LVPORT["x"], LVPORT["y"], LVPORT["z"])
    c.plane(K.rounded_rect(24, 13, 3), o, (-1, 0, 0), 4.0, y, 16.0, 0.5, 24.0, 1.6, xdir=y)
    c.bore(o, (-1, 0, 0), LVPORT["d"] / 2, 27.0, 0.6, feed=0.1)
    for e in (-1, 1):
        c.tapped((o[0], o[1] + e * LVPORT["screw_dy"], o[2]), (-1, 0, 0), dict(M5, drill=10.0, depth=8.0))
    # pads of the first clamping
    for e in (-1, 1):
        c.plane(K.rounded_rect(17, 12, 3), (e * X_CLAMP, 0, 0), (e, 0, 0), 4.0, y, 16.0, 0.5, 22.0, 3.2, xdir=y)
    return _finish("housing", body, book, c, f, cast, dict(
        names=("Gövde", "Housing"),
        process=dict(tr="Basınçlı döküm (dört maça sürgüsü), kumlama, tek bağlamada işleme", en="High-pressure die cast (four slides), shot blasted, machined"),
        fit=dict(tr="Soğutma gömleği 240 H8/f7 ile içinde kayar, suyu iki o-ring tutar. Ön yüzüne statorun flanşı oturur, onu ön kapakla birlikte on M8×40 sıkar; arka kapağı on M8×25 tutar (24 Nm, varsayım). Birleşme yüzlerinde sıvı conta vardır, cıvataların bastığı yer boş bırakılır: silikon sürtünmeyi düşürür",
                 en="The stator's sleeve slides in 240 H8/f7 on two o-rings. The stator's flange lies on the front face, clamped there together with the front shield by ten M8×40; ten M8×25 hold the rear shield (24 Nm, assumption). A liquid gasket seals the joint faces and is kept off where the bolts press: silicone lowers the friction"),
        note=dict(tr="Soğutma kanalının dış duvarı ve motorun taşıyıcısı. Kaburgalar cıvata göbeklerinden gömlek boyunca kafes gibi yürür; yan yüzleri ışınsal değil, onları oluşturan kalıp sürgüsünün çekiş yönüne paraleldir.",
                  en="The water jacket's outer wall and the motor's backbone. The ribs run from the bolt bosses round the jacket like a truss; their flanks are not radial but lie along the pull of the die slide that forms them.")))


def shield_de(h=0.3, tol=0.007, ndev=2.0):
    f = f_shield_de
    body, book, c, cast = _start("shield_de", f, (-141, -141, 86), (141, 141, 129), h, tol, ndev)
    z = (0, 0, 1)
    t = c._turned
    _spigot(c, 102.6)
    def cone(dr, dz):                          # a chamfer's direction for the lathe marks
        L = math.hypot(dr, dz)
        return dz / L, dr / L
    seat = t((0, 0, 0), z, 0.08, 0.8, 0.8, 0, bored=True, kind="cyl", data=((0, 0, 0), z, 36.0))
    fine = t((0, 0, 0), z, 0.08, 0.4, 1.6, 0, bored=True)
    face = lambda zz, up, ra=1.6: t((0, 0, zz), z, 0.12, 0.8, ra, 1, kind="plane", data=((0, 0, zz), (0, 0, up)))
    end, sh, stop, front = face(90.0, -1, 3.2), face(108.0, -1, 0.8), face(111.0, 1), face(Z_DE_HUB, 1)
    seal = t((0, 0, 0), z, 0.08, 0.8, 1.6, 0, bored=True, kind="cyl", data=((0, 0, 0), z, 25.0))
    lead = t((0, 0, 0), z, 0.08, 0.8, 1.6, 2, *cone(0.7, 2.0), bored=True)
    c.turned([(0, 84, end), (50, 84, end), (50, 90, end), (36.7, 90, lead), (36, 91.8, seat), (36, 106.9, fine), (36.25, 107.3, fine),
              (36.25, 108.2, fine), (35.2, 108.2, fine), (34.9, 108.0, sh), (23.4, 108.0, fine), (23, 108.4, fine), (23, 110.6, fine), (23.4, 111, stop),
              (24.7, 111.0, fine), (25, 111.3, seal), (25, 120.0, lead), (25.7, Z_DE_HUB, front), (39.6, Z_DE_HUB, front), (39.6, 130, front), (0, 130, front)])
    # the gearbox's land: pilot and face
    rp, zg = GEAR["pilot_d"] / 2, GEAR["z"]
    pilot = t((0, 0, 0), z, 0.1, 0.8, 1.6, 0, bored=True, kind="cyl", data=((0, 0, 0), z, rp))
    land = face(zg, 1)
    c.turned([(94, zg - 4, fine), (rp - 0.5, zg - 4, fine), (rp, zg - 3.5, pilot), (rp, zg - 0.6, fine), (rp + 0.6, zg, land),
              (120.0, zg, land), (120.0, zg + 5, land), (94, zg + 5, land)])
    for k in range(GEAR["screws"]):
        c.tapped(polar(GEAR["pcd"] / 2, GEAR["a0"] + k * 360.0 / GEAR["screws"], zg), z, dict(M8, drill=14.5, depth=12.0))
    for a in GEAR["dowels"]:
        c.bore(polar(GEAR["pcd"] / 2, a, zg), z, GEAR["dowel_d"] / 2, GEAR["dowel_depth"], 0.6, bottom="drill", feed=0.3, ra=0.8)
    _shield_holes(c, 0)
    return _finish("shield_de", body, book, c, f, cast, dict(
        names=("Tahrik tarafı kapağı", "Drive-end shield"),
        process=dict(tr="Basınçlı döküm, kumlama, rulman ve merkezleme çapları aynı bağlamada tornalama", en="High-pressure die cast, shot blasted; bearing seat and spigot turned in one clamping"),
        fit=dict(tr="Statorun flanşındaki yuvaya 240 H8/h7 ile oturur, flanşı gövdeye on M8×40 (24 Nm) ile bastırır, sıvı conta (silikon); 6207 dış bileziği 72 H7 içinde", en="Centred in the recess of the stator's flange by 240 H8/h7 and pressing that flange to the housing with ten M8×40 (24 Nm), liquid gasket (silicone); the 6207's outer ring in 72 H7"),
        note=dict(tr="Dişli kutusunun bağlandığı yüz: yeri iki pim belirler, altı M8 sıkar; Ø200 yuva merkezlemez, boşlukludur. Statoru tutan tork, flanşından sürtünmeyle bu kapağa, buradan dişli kutusuna geçer. Rulmanın dış bileziği kapağın omzuna dayanır; rotorun eksenel konumu buradan ölçülür. Alttaki yarık, dişli kutusundan sızan yağa çıkış verir.",
                  en="The face the gearbox bolts to: two dowels locate it, six M8 clamp it; the 200 mm recess does not centre, it has clearance. The torque that holds the stator passes from its flange to this shield by friction and on to the gearbox. The shield's shoulder holds the bearing's outer ring, so the rotor's axial position is measured from here. The slot at the bottom lets oil that leaks from the gearbox out.")))


def shield_nde(h=0.3, tol=0.007, ndev=2.0):
    f = f_shield_nde
    body, book, c, cast = _start("shield_nde", f, (-141, -141, 86), (141, 141, 127), h, tol, ndev, mirror=True)
    z = (0, 0, 1)
    t = c._turned
    _spigot(c, 111.0)
    seat = t((0, 0, 0), z, 0.08, 0.8, 0.8, 0, bored=True, kind="cyl", data=((0, 0, 0), z, 31.0))
    fine = t((0, 0, 0), z, 0.08, 0.4, 1.6, 0, bored=True)
    face = lambda zz, up, ra=1.6: t((0, 0, zz), z, 0.12, 0.8, ra, 1, kind="plane", data=((0, 0, zz), (0, 0, up)))
    zs, zr, zk, zc = -D.WAVE_SPRING["z0"], -D.RESOLVER["z1"], -D.RESOLVER["z0"], -RES_FACE_Z
    end, sh, rs, ck, cov = face(90.0, -1, 3.2), face(zs, -1), face(zr, 1), face(zk, 1), face(zc, 1)
    lead = t((0, 0, 0), z, 0.08, 0.8, 1.6, 2, 0.944, 0.33, bored=True)
    res = t((0, 0, 0), z, 0.08, 0.8, 1.6, 0, bored=True, kind="cyl", data=((0, 0, 0), z, 40.0))
    rp, gi, go, gd = RES["pocket_d"] / 2, RES["groove_id"] / 2, RES["groove_id"] / 2 + RES["groove_w"], RES["groove_depth"]
    c.turned([(0, 84, end), (45, 84, end), (45, 90, end), (31.7, 90, lead), (31, 91.8, seat), (31, zs - 0.4, fine), (30.6, zs, sh),
              (23.5, zs, fine), (23, zs + 0.5, fine), (23, zr - 0.5, fine), (23.5, zr, rs), (39.7, zr, fine), (39.7, zr + 0.0, fine), (40.25, zr + 0.35, fine),
              (40.25, zr + 0.9, fine), (40, zr + 1.2, res), (40, zk - 0.8, fine), (40.4, zk, ck), (rp - 0.3, zk, fine), (rp, zk + 0.3, fine), (rp, zc - 0.4, fine),
              (rp + 0.4, zc, cov), (gi - 0.12, zc, fine), (gi, zc - 0.12, fine), (gi, zc - gd + 0.2, fine), (gi + 0.2, zc - gd, fine), (go - 0.2, zc - gd, fine),
              (go, zc - gd + 0.2, fine), (go, zc - 0.12, fine), (go + 0.12, zc, cov), (72, zc, cov), (72, 129, cov), (0, 129, cov)])
    for k in range(RES["screws"]):
        c.tapped(polar(RES["pcd"] / 2, RES["a0"] + k * 360.0 / RES["screws"], zc), z, dict(M5, drill=13.0, depth=10.0))
    for a in RES["clamp_a"]:
        c.tapped(polar(RES["clamp_pcd"] / 2, a, zk), z, M4)
    c.bore(polar(RES["clamp_pcd"] / 2, RES["wire_a"], zk), z, RES["wire_hole"] / 2, 20.0, 0.6, drilled=True, feed=0.18, ra=3.2)
    _shield_holes(c, 0)
    return _finish("shield_nde", body, book, c, f, cast, dict(
        names=("Tahrik karşısı kapağı", "Non-drive-end shield"),
        process=dict(tr="Basınçlı döküm, kumlama, rulman, resolver ve merkezleme çapları aynı bağlamada tornalama", en="High-pressure die cast, shot blasted; bearing, resolver and spigot diameters turned in one clamping"),
        fit=dict(tr="Gövdede 240 H8/h7 merkezleme, on M8 (24 Nm), sıvı conta (silikon); 6206 dış bileziği 62 H7 içinde kayar", en="Centred in the housing by 240 H8/h7, ten M8 (24 Nm), liquid gasket (silicone); the 6206's outer ring slides in 62 H7"),
        note=dict(tr="Dalgalı yay bu kapağın omzuna dayanır ve iki rulmana ön yük verir; mil ısınıp uzadıkça bu taraftaki rulman yuvasında kayar. Dıştaki 80 H7 yuva resolver statorunu mile eş merkezli tutar.",
                  en="The wave spring rests on this shield's shoulder and preloads both bearings; as the shaft warms and grows, the bearing slides in its seat at this end. The 80 H7 seat outside holds the resolver's stator concentric with the shaft.")))


def resolver_cover(h=0.25, tol=0.006, ndev=2.0):
    f = f_resolver_cover
    body, book, c, cast = _start("resolver_cover", f, (-69, -69, 121), (69, 69, 143), h, tol, ndev, mirror=True)
    z = (0, 0, 1)
    zc = -RES_FACE_Z
    t = c._turned((0, 0, zc), z, 0.16, 0.8, 1.6, 1, kind="plane", data=((0, 0, zc), (0, 0, -1)))
    c.turned([(0, zc - 5, t), (75, zc - 5, t), (75, zc, t), (0, zc, t)])
    for k in range(RES["screws"]):
        p = polar(RES["pcd"] / 2, RES["a0"] + k * 360.0 / RES["screws"], zc + 4.0)
        c.spotface(p, z, 6.7, 4.0, 0.1, 3.2)
        c.through(p, z, 2.75, 4.0, 0.3, 0.3)
    o = (0, LV_OPEN["y"], -LV_OPEN["z"])
    c.plane(K.rounded_rect(28, 13, 3), o, z, 3.0, (1, 0, 0), 16.0, 0.5, 24.0, 1.6, xdir=(1, 0, 0))
    for e in (-1, 1):
        c.tapped((e * LV_OPEN["screw_dx"], o[1], o[2]), z, dict(M4, drill=8.0, depth=6.5))
    return _finish("resolver_cover", body, book, c, f, cast, dict(
        names=("Resolver kapağı", "Resolver cover"),
        process=dict(tr="Basınçlı döküm, oturma yüzü tornalama", en="High-pressure die cast, seating face turned"),
        fit=dict(tr="Altı M5 (5 Nm, varsayım), 103 × 2 o-ring", en="Six M5 (5 Nm, assumption), 103 × 2 o-ring"),
        note=dict(tr="Milin açısını ölçen sensörü tozdan ve sudan korur. Alüminyum olduğu için dışarıdan gelen değişken manyetik alanları da zayıflatır.",
                  en="Keeps dust and water off the sensor that measures the shaft's angle. Being aluminium it also weakens alternating magnetic fields from outside.")), width=0.2)


def terminal_cover(h=0.25, tol=0.006, ndev=2.0):
    f = f_terminal_cover
    body, book, c, cast = _start("terminal_cover", f, (-65, 169, -117), (65, 183, -31), h, tol, ndev)
    x, y = (1, 0, 0), (0, 1, 0)
    c.plane(K.rounded_rect(75, 55, 5), (0, Y_LID, -73.0), (0, -1, 0), 5.0, x, 31.5, 1.0, 50.0, 1.6, xdir=x)
    for px, pz in LID_BOLTS:
        p = (px, Y_LID + LID_T, pz)
        c.spotface(p, y, 6.3, 4.0, 0.1, 3.2)
        c.through(p, y, 2.75, LID_T, 0.3, 0.3)
    return _finish("terminal_cover", body, book, c, f, cast, dict(
        names=("Klemens kapağı", "Terminal cover"),
        process=dict(tr="Basınçlı döküm, oturma yüzü frezeleme", en="High-pressure die cast, seating face milled"),
        fit=dict(tr="Sekiz M5 (5,5 Nm), oluğunda kalıplanmış conta", en="Eight M5 (5.5 Nm), moulded gasket in its groove"),
        note=dict(tr="Altındaki üç bağlantı 800 V taşır: araçta kapak açılmadan önce yüksek gerilim kesilir ve boşalması beklenir.",
                  en="The three joints under it carry 800 V: in a car the high voltage is switched off and left to discharge before this lid is opened.")), width=0.2)


def cards():
    """The numbers on the castings' cards, {part: data}. The first six are shown, so what an engineer asks first stands first."""
    from bought import M8_RING, bolt_numbers
    from machined import stator_hold
    from cores import num
    STD, CALC, OURS = "standard", "computed", "assumption"
    A_CAST, A_SHAFT, A_RING = 21.0e-6, 11.5e-6, 11.9e-6                        # 1/K: AlSi10Mg, 42CrMo4, 100Cr6
    H7_240, H8_240, f7_240, h7_240 = 0.046, 0.072, (0.050, 0.096), 0.046       # mm, ISO 286-2, 180 to 250
    H7_72 = 0.030                                                              # 50 to 80
    m8, m5r, m5t = (bolt_numbers(*a) / 1000 for a in ((8, 1.25, 24, 0.12, M8_RING), (5, 0.8, 5.0, 0.12, 8.0), (5, 0.8, 5.5, 0.12, 6.9)))     # kN
    alloy = num("Alaşımın akma sınırı", "The alloy's yield strength", "140 MPa", STD, "EN 1706, EN AC-43400, basınçlı döküm hâlinde", "EN 1706, EN AC-43400 as die cast")
    press = lambda tr="", en="": num("On cıvatanın kapağa baskısı", "Ten bolts press the shield with", f"{D.SHIELD_BOLTS * m8:.0f} kN", CALC, "10 × M8, 24 Nm, VDI 2230, sürtünme 0,12 (varsayım)" + tr, "10 × M8, 24 Nm, VDI 2230, friction 0.12 (assumed)" + en)
    slips = round(stator_hold()["slips"], -2)
    off = (H8_240 + h7_240) / 2                                                # the spigot's play, on radius
    centre = num("Merkezleme boşluğunun rotoru kaydırabileceği en çok", "The most the spigot's play can shift the rotor", (f"{off:.3f} mm; hava aralığının %{100 * off / D.AIR_GAP:.0f}'si".replace(".", ","), f"{off:.3f} mm; {100 * off / D.AIR_GAP:.0f} % of the air gap"),
                 CALC, "240 H8/h7 (ISO 286-2), yarıçapta", "240 H8/h7 (ISO 286-2), on radius")
    web = num("Yüzünün et kalınlığı, kaburgasız", "Wall of its face, between the ribs", f"{SO - SI:.1f} mm", OURS)
    seat = lambda b: num("Rulman yuvası", "Bearing seat", f"{b['D']:.0f} H7 (0 / +{1000 * H7_72:.0f} µm)", STD, "ISO 286-2")
    open_ = D.BEARING_DE["D"] * (A_CAST - A_RING) * 60
    span = (D.BEARING_DE["z0"] + D.BEARING_DE["z1"] - D.BEARING_NDE["z0"] - D.BEARING_NDE["z1"]) / 2
    slide = span * A_SHAFT * 80
    hoop = 0.2 * D.HOUSING_ID / 2 / D.HOUSING_WALL
    skin = sqrt(1 / (pi * 10e3 * 4e-7 * pi * 20e6)) * 1000                     # mm, 10 kHz, 20 MS/m
    lid = 139.0 - 135.4
    pitch = max(abs(LID_BOLTS[0][1] - LID_BOLTS[4][1]), 40.4)
    return dict(
        housing=[num("Et kalınlığı, kaburgasız", "Wall between the ribs", f"{D.HOUSING_WALL:g} mm", OURS), alloy,
                 num("Soğutma suyunun duvarda yaptığı gerilme, 2 bar", "Stress the coolant causes in the wall, 2 bar", f"{hoop:.1f} MPa", CALC, "ince cidar: 0,2 MPa × 120 / 5,5; 2 bar varsayım", "thin wall: 0.2 MPa × 120 / 5.5; 2 bar assumed"),
                 num("Gömlekle arasındaki boşluk, çapta", "Clearance round the sleeve, on diameter", f"{f7_240[0]:.3f}–{f7_240[1] + H8_240:.3f} mm", STD, "ISO 286-2, 240 H8/f7"),
                 num("On cıvatanın her kapağa baskısı", "Ten bolts press each shield with", f"{D.SHIELD_BOLTS * m8:.0f} kN", CALC, "10 × M8, 24 Nm, VDI 2230, sürtünme 0,12 (varsayım)", "10 × M8, 24 Nm, VDI 2230, friction 0.12 (assumed)"),
                 num("Kalıptan çıkma eğimi", "Draft", "1.5°", OURS, "dış yüzler; klemens kutusunun içi 1°", "outside; 1° inside the terminal box")],
        shield_de=[centre, seat(D.BEARING_DE),
                   num("Yuvanın 80 °C'de çelik bilezikten fazla açılması", "How much more the seat opens than the steel ring, at 80 °C", f"{open_:.3f} mm", CALC, "72 mm × (21,0 − 11,9)·10⁻⁶ × 60 K", "72 mm × (21.0 − 11.9)e-6 × 60 K"),
                   press(f"; statorun flanşını {slips:.0f} Nm'ye kadar kaydırmaz", f"; keeps the stator's flange from slipping up to {slips:.0f} Nm"), web, alloy],
        shield_nde=[num("Rulmanın yuvasında kayması gereken yol", "How far the bearing has to slide in its seat", f"{slide:.2f} mm", CALC, "mil 100 °C, gövde daha 20 °C: 199,5 mm × 11,5·10⁻⁶ × 80 K", "shaft at 100 °C, housing still at 20 °C: 199.5 mm × 11.5e-6 × 80 K"),
                    seat(D.BEARING_NDE), centre, press(), web, alloy],
        resolver_cover=[num("Et kalınlığı", "Wall", f"{lid:.1f} mm", OURS),
                        num("10 kHz'lik alanın alüminyuma girebildiği derinlik", "Depth a 10 kHz field reaches in the aluminium", f"{skin:.1f} mm", CALC, "deri kalınlığı, 20 MS/m (varsayım)", "skin depth, 20 MS/m (assumed)"),
                        num("Altı cıvatanın o-ringe baskısı", "Six bolts press the o-ring with", f"{RES['screws'] * m5r:.0f} kN", CALC, "6 × M5, 5 Nm, VDI 2230, sürtünme 0,12 (varsayım)", "6 × M5, 5 Nm, VDI 2230, friction 0.12 (assumed)"), alloy],
        terminal_cover=[num("Vidaların altındaki et kalınlığı", "Wall under the screws", f"{LID_T:g} mm", OURS),
                        num("Sekiz vidanın contaya baskısı", "Eight screws press the gasket with", f"{len(LID_BOLTS) * m5t:.0f} kN", CALC, "8 × M5, 5,5 Nm, VDI 2230, sürtünme 0,12 (varsayım)", "8 × M5, 5.5 Nm, VDI 2230, friction 0.12 (assumed)"),
                        num("Yan yana iki vidanın en büyük aralığı", "Widest pitch of its screws", f"{pitch:.0f} mm", OURS),
                        num("Altındaki gerilim", "Voltage under it", f"{D.V_DC:.0f} V", OURS), alloy])


def patch_cards():
    """Writes the numbers into the parts' files as they are, no mesh touched."""
    for name, data in cards().items():
        p = P.GEN / f"{name}.json"
        j = json.loads(p.read_text(encoding="utf-8"))
        info = j.pop("mesh_info", None)
        j["data"] = data
        j["mesh_info"] = info
        t = p.with_suffix(".neu")
        t.write_text(json.dumps(j, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(t, p)
        for q in data:
            print(name, "|", q["name"]["tr"], "|", q["value"]["tr"], "|", q["source"], "|", q["ref"]["tr"])


PARTS = dict(housing=housing, shield_de=shield_de, shield_nde=shield_nde, resolver_cover=resolver_cover, terminal_cover=terminal_cover)

if __name__ == "__main__":
    interfaces()
    if "--interfaces" in sys.argv:
        print("interfaces.json written")
        sys.exit()
    elif "--cards" in sys.argv:
        patch_cards()
        sys.exit()
    draft = "--draft" in sys.argv
    for name in [a for a in sys.argv[1:] if not a.startswith("-")] or list(PARTS):
        PARTS[name](**(dict(h=0.55, tol=0.02, ndev=4.0) if draft else {}))
