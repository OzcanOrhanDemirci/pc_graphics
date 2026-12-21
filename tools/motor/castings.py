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
"""
import json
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
Z_END = D.HOUSING_Z[1]                         # 114
BOLT_ANGLES = [D.SHIELD_BOLT_ANGLE0 + k * 360.0 / D.SHIELD_BOLTS for k in range(D.SHIELD_BOLTS)]
Z_DE_SEAT = Z_END + D.SHIELD_T                 # 124: under the shield bolts' heads
Z_NDE_SEAT = -Z_DE_SEAT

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
IN_X, IN_Z0, IN_Z1, IN_R = 55.5, -105.4, -40.5, 7.0          # the cavity at the lid face: room for a socket on the lugs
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
G12 = dict(thread="G1/2", pitch=1.814, minor=18.631, core=19.0, drill=17.5, depth=14.0, csk=21.4)

Y_FEET = -150.0
FEET_X, FEET_Z = 75.0, 62.0
EYE = dict(x=0.0, z=8.0, y=145.0)              # DIN 580, over the centre of gravity
VENT = dict(x=0.0, z=93.0, y=134.5)            # M12x1.5, pressure-equalising membrane
DRAIN = dict(x=0.0, z=-93.0, y=-134.5)         # M10x1 plug
EARTH = dict(y=38.8, z=-70.0, x=136.0)         # M8, on +x
LVPORT = dict(y=38.8, z=-93.0, x=-133.0, d=14.0, screw_dy=14.0)   # the winding's temperature sensors, on -x
R_LOCK_FACE = 132.0

# the DE shield's front
GEAR = dict(z=D.SHIELD_DE_Z[1], pilot_d=200.0, pilot_depth=4.0, land_d=239.0, pcd=222.0, screws=6, a0=0.0,
            dowel_d=8.0, dowel_depth=11.0, dowels=(30.0, 210.0))
Z_DE_HUB = 122.0
# the NDE shield's outside
RES_FACE_Z = D.RESOLVER_COVER_Z[1]             # -124
RES = dict(pcd=118.0, screws=6, a0=30.0, pocket_d=97.0, clamp_pcd=88.0, clamp_a=(90.0, 210.0, 330.0),
           groove_id=101.0, groove_w=2.7, groove_depth=1.5, cord=2.0, wire_hole=8.0, wire_a=270.0, land_d=131.0)
LV_OPEN = dict(y=-27.0, w=26.0, h=14.0, r=3.0, z=-140.0, screw_dx=19.0)       # the resolver's connector, in the cover


def polar(r, a, z):
    return [round(r * cos(radians(a)), 4), round(r * sin(radians(a)), 4), round(z, 4)]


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
            "end_faces_z": [-Z_END, Z_END],
            "shield_bolts": {sgn[s]: holes([polar(R_PCD, a, s * Z_END) for a in BOLT_ANGLES], (0, 0, s), M8,
                             screw="M8x25-10.9 hexagon flange or socket head with washer, 24 Nm",
                             grip=D.SHIELD_T, head_seat_z=s * Z_DE_SEAT, seat_d=SEAT_D, clearance_hole=SHIELD_HOLE)
                             for s in (1, -1)},
            "flange_lobe_r": R_LOBE,
            "bore": dict(d=D.HOUSING_ID, z=[-Z_END, Z_END], lead_in="0.8 x 20 deg", fit="H8"),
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
                                   outward=[s, 0, 0], thread="G1/2 (ISO 228), 14 deep", core=19.0, spot_face_d=PORT_SEAT_D,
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
                         depth=10.0, through=True, spot_face_d=20.0),
            "drain": dict(point=[DRAIN["x"], DRAIN["y"], DRAIN["z"]], outward=[0, -1, 0], thread="M10x1", core=9.0,
                          depth=10.0, through=True, spot_face_d=17.0),
            "earth": holes([(EARTH["x"], EARTH["y"], EARTH["z"])], (1, 0, 0), dict(M8, drill=15.0, depth=12.0),
                           spot_face_d=20.0, note="protective earth strap"),
            "lv_port": dict(point=[LVPORT["x"], LVPORT["y"], LVPORT["z"]], outward=[-1, 0, 0], bore=LVPORT["d"],
                            through=True, face_y=[LVPORT["y"] - 20, LVPORT["y"] + 20], face_z=[LVPORT["z"] - 9.5, LVPORT["z"] + 9.5],
                            screws=holes([(LVPORT["x"], LVPORT["y"] + s * LVPORT["screw_dy"], LVPORT["z"]) for s in (-1, 1)],
                                         (-1, 0, 0), dict(M5, drill=10.0, depth=8.0)),
                            note="connector of the winding's temperature sensors"),
            "stator_lock": dict(points=[polar(R_LOCK_FACE, a, D.STATOR_LOCK["z"]) for a in D.STATOR_LOCK["angles"]],
                                outward=[polar(1.0, a, 0.0) for a in D.STATOR_LOCK["angles"]], thread="M10 through",
                                core=8.5, face_r=R_LOCK_FACE,
                                note="ISO 4028 M10x16: its end lies 1.2 below the face when the 5 mm dog bottoms at r 114.8"),
        },
        "shield_de": {
            "spigot": dict(d=D.SPIGOT_D, z=[Z_END - D.SPIGOT_L, Z_END], fit="h7"),
            "bearing_seat": dict(d=D.BEARING_DE["D"], z=[D.BEARING_DE["z0"] - 1.0, D.BEARING_DE["z1"]], fit="H7",
                                 shoulder_z=D.BEARING_DE["z1"], shoulder_d=[46.0, 64.0]),
            "seal_seat": dict(d=D.SEAL["D"], z=[D.SEAL["z0"], 121.0], fit="H8", stop_z=D.SEAL["z0"], stop_d=44.0,
                              lead_in="1.5 x 20 deg", hub_face_z=Z_DE_HUB),
            "gearbox_face": dict(z=GEAR["z"], land_d=[GEAR["pilot_d"], GEAR["land_d"]], pilot_d=GEAR["pilot_d"],
                                 pilot_fit="H7", pilot_depth=GEAR["pilot_depth"],
                                 screws=holes([polar(GEAR["pcd"] / 2, GEAR["a0"] + k * 360.0 / GEAR["screws"], GEAR["z"])
                                               for k in range(GEAR["screws"])], (0, 0, 1), dict(M8, drill=17.5, depth=14.0)),
                                 dowels=dict(points=[polar(GEAR["pcd"] / 2, a, GEAR["z"]) for a in GEAR["dowels"]],
                                             d=GEAR["dowel_d"], fit="H7", depth=GEAR["dowel_depth"])),
            "bolt_seat_z": Z_DE_SEAT,
        },
        "shield_nde": {
            "spigot": dict(d=D.SPIGOT_D, z=[-Z_END, -Z_END + D.SPIGOT_L], fit="h7"),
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
                                                 cord=RES["cord"], oring="100 x 2 HNBR"),
                               screws=holes([polar(RES["pcd"] / 2, RES["a0"] + k * 360.0 / RES["screws"], RES_FACE_Z)
                                             for k in range(RES["screws"])], (0, 0, -1), dict(M5, drill=13.0, depth=10.0),
                                            screw="M5x12 flange head, 5 Nm", grip=4.0, head_seat_z=RES_FACE_Z - 4.0)),
            "bolt_seat_z": Z_NDE_SEAT,
        },
        "resolver_cover": {
            "z": [D.RESOLVER_COVER_Z[0], D.RESOLVER_COVER_Z[1]], "inside_r": 50.0, "inside_z": D.RESOLVER_COVER_Z[0] + 3.5,
            "connector_opening": dict(centre=[0.0, LV_OPEN["y"], LV_OPEN["z"]], outward=[0, 0, -1], width_x=LV_OPEN["w"],
                                      height_y=LV_OPEN["h"], corner_r=LV_OPEN["r"], face_z=LV_OPEN["z"],
                                      screws=holes([(s * LV_OPEN["screw_dx"], LV_OPEN["y"], LV_OPEN["z"]) for s in (-1, 1)],
                                                   (0, 0, -1), dict(M4, drill=8.0, depth=6.5))),
        },
        "terminal_cover": {
            "underside_y": Y_LID, "head_seat_y": Y_LID + LID_T,
            "gasket": dict(kind="moulded cord in a groove of the lid's underside", cord=2.4, groove_w=2.4, groove_depth=1.7,
                           path="runs 1.9 mm outside the cavity's edge, inside the eight screws; its centre line is in "
                                "`path_xz` (closed)"),
        },
    }
    out = P.GEN
    out.mkdir(parents=True, exist_ok=True)
    (out / "interfaces.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    return d


