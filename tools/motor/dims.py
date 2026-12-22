"""Scene "motor": the master dimensions of the traction motor, the single source every other script reads.

A water-jacketed interior-permanent-magnet synchronous traction motor of our own design (no manufacturer's part):
48 slots, 8 poles, a six-layer hairpin winding, an 800 V inverter, 18,000 rpm. Millimetres, degrees, kilograms.

Axes: the machine axis is z. z = 0 is the middle of the stator core. +z is the drive end (DE: the spline, the gearbox
side), -z the non-drive end (NDE: the winding's welds, the terminals, the resolver). x is to the right, y up when the
motor stands on its feet with its axis level; angles run from +x towards +y (counter-clockwise seen from +z).
Every part is modelled where it sits in the assembled motor; the scene moves it from there.
"""
from math import pi

# ---------------------------------------------------------------- the machine
SLOTS = 48
POLES = 8
LAYERS = 6                    # conductors in a slot, one above the other; layer 1 is at the air gap
PHASES = 3
PITCH = 6                     # slots a standard hairpin spans (a full pole pitch)

# ---------------------------------------------------------------- the laminations (both cut from one strip)
SHEET_T = 0.27                # NO27 electrical steel
STACK_L = 140.0               # z -70 .. +70, stator and rotor
STACK_FACTOR = 0.965          # steel in the stack's length (the rest: C5 varnish of 1 to 2 um a side, burr and waviness)
SHEETS = round(STACK_L * STACK_FACTOR / SHEET_T)      # 500

STATOR_OD = 220.0
STATOR_ID = 148.0
AIR_GAP = 0.8
ROTOR_OD = STATOR_ID - 2 * AIR_GAP                    # 146.4
ROTOR_ID = 48.0

SLOT_W = 4.40                 # parallel-sided slot
SLOT_TOP_R = 75.5             # the slot's straight part starts here
SLOT_BOTTOM_R = 93.5
SLOT_OPEN_W = 1.2             # semi-closed opening at the bore
SLOT_LIP = 0.7                # radial height of the opening before it widens to the slot
SLOT_CORNER_R = 0.5
SLOT0_ANGLE = 0.0             # slot k is centred at SLOT0_ANGLE + k * 7.5 degrees

# ---------------------------------------------------------------- the conductor
WIRE_W = 3.60                 # bare copper, tangential
WIRE_H = 2.60                 # bare copper, radial
WIRE_R = 0.60                 # its corner radius
WIRE_INS = 0.12               # insulation a side: clear amber polyimide enamel, a high-PDIV grade for 800 V
WIRE_WI = WIRE_W + 2 * WIRE_INS     # 3.84
WIRE_HI = WIRE_H + 2 * WIRE_INS     # 2.84
LINER_T = 0.22                # slot liner (aramid / polyimide / aramid laminate)
LINER_OVERHANG = 4.0          # it stands out of the core at both ends


def layer_radius(layer):
    """Mid radius of conductor `layer` (1 at the air gap .. LAYERS at the slot's bottom)."""
    pile = LAYERS * WIRE_HI
    room = (SLOT_BOTTOM_R - LINER_T) - (SLOT_TOP_R + LINER_T)
    gap = (room - pile) / (LAYERS + 1)
    return SLOT_TOP_R + LINER_T + gap * layer + WIRE_HI * (layer - 0.5)


ENDWIND_MAX = 106.0           # nothing of the winding beyond |z| of this (crown at +z, welds and leads at -z)

# ---------------------------------------------------------------- the rotor
ROTOR_PACKS = 4               # stepped skew: each pack turned from the next
SKEW_STEP = 1.875             # degrees; the four together one slot pitch's (n-1)/n
PACK_L = STACK_L / ROTOR_PACKS                        # 35
SKEW = [(-1.5 + k) * SKEW_STEP for k in range(ROTOR_PACKS)]   # pack 0 at the NDE
MAGNETS_PER_POCKET_PACK = 2   # axially, against eddy currents: 8 poles x 2 x 4 packs x 2 = 128 magnets
END_PLATE_T = 8.0             # balancing discs, z 70 .. 78 and -78 .. -70
END_PLATE_OD = 143.0
MAX_RPM = 18000
OVERSPEED = 1.2               # burst test factor

# the shaft's stations, from the non-drive end: (z0, z1, diameter, what it is)
SHAFT = [
    (-131.0, -124.0, 24.0, "M24x1.5 thread, resolver nut"),
    (-124.0, -110.0, 26.0, "resolver rotor seat"),
    (-110.0, -108.0, 29.0, "relief"),
    (-108.0, -92.0, 30.0, "bearing seat 30 k5 (6206)"),
    (-92.0, -88.0, 36.0, "bearing shoulder"),
    (-88.0, -78.0, 45.0, "M45x1.5 thread, stack nut"),
    (-78.0, 78.0, 48.0, "lamination seat 48 u6 (s6 would let go at speed)"),
    (78.0, 86.0, 56.0, "stack shoulder"),
    (86.0, 91.0, 42.0, "bearing shoulder"),
    (91.0, 108.0, 35.0, "bearing seat 35 k5 (6207)"),
    (108.0, 124.0, 34.9, "seal surface 35 h11, plunge ground"),
    (124.0, 128.0, 26.6, "spline runout, under the rolled root of 27.0"),
    (128.0, 158.0, 30.0, "spline DIN 5480 W30x1.25x30x22x8f"),
]
SHAFT_BORE = 14.0             # lightening bore from the DE, z 10 .. 158 (open at the DE, with a 60 degree centre)

# ---------------------------------------------------------------- the bearings (ISO 15 boundary dimensions)
BEARING_DE = dict(name="6207", d=35.0, D=72.0, B=17.0, z0=91.0, z1=108.0, balls=9, ball_d=11.112, pcd=53.5, r=1.1)
BEARING_NDE = dict(name="6206", d=30.0, D=62.0, B=16.0, z0=-108.0, z1=-92.0, balls=9, ball_d=9.525, pcd=46.0, r=1.0)
# both are hybrids (silicon nitride balls: no path for the inverter's bearing currents) and special high-speed types

SEAL = dict(d=35.0, D=50.0, B=8.0, z0=111.0, z1=119.0)               # radial lip seal, DE shield
WAVE_SPRING = dict(d=52.5, D=61.5, z0=-110.2, z1=-108.0)             # preloads both bearings, NDE shield
RESOLVER = dict(rotor_id=26.0, rotor_od=42.6, stator_id=44.0, stator_od=80.0, z0=-123.0, z1=-114.0,
                pole_pairs=4, teeth=14)     # variable reluctance, four lobes for four pole pairs

# ---------------------------------------------------------------- the housing
SLEEVE_ID = STATOR_OD         # shrunk on the core
SLEEVE_OD = 240.0
SLEEVE_Z = (-84.0, 107.0)     # its tube; at the drive end it runs into its flange (SLEEVE_FLANGE)
CHANNEL_Z = (-62.0, 62.0)     # the cooling channel's band on the sleeve
CHANNEL_DEPTH = 6.0           # leaves a 4 mm wall
CHANNEL_W = 13.0
CHANNEL_RIB = 3.37            # what the helix leaves between the two ports (pitch 16.37)
ORING_Z = (-71.0, 71.0)       # one groove each side of the channel
ORING_CORD = 3.0
HOUSING_ID = 240.0            # H8 where the o-rings seal
HOUSING_WALL = 5.5
HOUSING_OD = HOUSING_ID + 2 * HOUSING_WALL            # 251, ribs to 259
HOUSING_RIB_OD = 273.0        # the deepest ribs, at the bolt bosses; shallower in the middle
HOUSING_Z = (-114.0, 100.0)   # its two machined end faces
SHIELD_FACE_Z = (-114.0, 114.0)   # what each shield lies on: the housing at the non-drive end, the stator's flange at the DE
FLANGE_OD = 278.0             # room for the M8 heads' seats
SHIELD_BOLTS = 10             # M8 on each end shield
SHIELD_BOLT_PCD = 260.0
SHIELD_BOLT_ANGLE0 = 0.0      # degrees, the first bolt; the rest every 36: none at 90, where the phase leads rise
LEAD_X = (-22.0, 0.0, 22.0)   # the three phase leads cross the housing's wall here (z LEAD_Z), between the bosses at
LEAD_Z = -97.0                # 72 and 108 degrees, and spread to the terminals above y 142
LEAD_Y = 112.0                # they END here, on a flat tinned lug facing up with an M6 clinch nut under it: everything
LEAD_REACH = 118.0            # of the winding stays inside this radius, or the stator could not slide out of the
                              # housing along the axis
TERMINAL_X = (-36.0, 0.0, 36.0)   # the terminal block's M8 threaded inserts; three copper links, bolted from above
TERMINAL_Y = 150.0                # through the window, join the lugs to them (they come out first)
TERMINAL_Z = -72.0
# what takes the torque's reaction and holds the stator along the axis (two o-rings do neither): the sleeve's own flange,
# one piece with it, between the housing's DE face and the DE shield, clamped by the shield's ten bolts. Friction on its
# two faces carries the torque. Two opposite holes fit their bolts closely: they give the stator's angle to the terminals
SLEEVE_FLANGE = dict(z=(HOUSING_Z[1], SHIELD_FACE_Z[1]), recess=7.0, hole_d=9.0, close_d=8.1, close=(0.0, 180.0))
# the hold that one is computed against (hold.py; vibration.py --hold before), of which no part is made: two dog-point
# set screws through the housing's wall into blind holes in the sleeve
STATOR_LOCK = dict(angles=(18.0, 198.0), z=78.5, thread="M10", dog_d=7.0, depth=5.5)
SPIGOT_D = 240.0              # the shields' centring spigot, h7 in the housing's bore (DE: in the flange's recess), 6 deep
SPIGOT_L = 6.0
SHIELD_T = 10.0               # the shields' plate, outside SHIELD_FACE_Z
SHIELD_DE_Z = (90.0, 126.0)   # hub reaching inwards to the bearing, out to the seal
SHIELD_NDE_Z = (-126.0, -90.0)
RESOLVER_COVER_Z = (-140.0, -124.0)

TERMINAL_BOX = dict(x=(-62.0, 62.0), z=(-113.0, -34.0), y_face=172.0)   # on top (+y), its machined lid face
COOLANT_PORTS = [dict(angle=205.0, z=-52.0), dict(angle=335.0, z=52.0)]   # hose nipples, 19 mm bore hoses


def slot_angle(k):
    return SLOT0_ANGLE + k * 360.0 / SLOTS


# ---------------------------------------------------------------- operating limits (the scene's load case)
V_DC = 800.0
I_MAX_RMS = 500.0             # phase current, two parallel paths: 250 A in a conductor
PARALLEL = 2
COOLANT_C = 65.0
MAGNET_C = 100.0              # the magnets' temperature the field is solved at
COPPER_C = 120.0

if __name__ == "__main__":
    print("sheets", SHEETS, "rotor od", ROTOR_OD, "tip speed at max rpm",
          round(pi * ROTOR_OD / 1000 * MAX_RPM / 60, 1), "m/s")
    for l in range(1, LAYERS + 1):
        print("layer", l, "radius", round(layer_radius(l), 3))
    a = WIRE_W * WIRE_H - (4 - pi) * WIRE_R ** 2
    print("copper section", round(a, 3), "mm2; at I max", round(I_MAX_RMS / PARALLEL / a, 1), "A/mm2 rms")
