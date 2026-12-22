"""Scene "motor": the laminated cores and the magnets.

    stator_core     the 500 sheets as one body: every edge of the stack is the renderer's (SHEET_STACK, pitch 0.28 mm)
    stator_weld     one laser-welded seam in its groove on the stack's back, six copies
    rotor_pack      one 35 mm pack of the rotor, four copies turned by dims.SKEW
    magnet          one sintered NdFeB block, 128 copies; a copy's local +y is the way that magnet is magnetised
    stator_sheet    a single 0.27 mm sheet of each, for the last stage, where the stacks open into sheets
    rotor_sheet_s

The outlines are lamination.py's. Run alone: python tools/motor/cores.py

It also holds what the other builders share: num() for the labelled numbers of the metadata, and the two press fits
(core in sleeve, packs on shaft) worked out once.
"""
import json
import re
from math import asin, ceil, cos, degrees, pi, radians, sin, sqrt

import numpy as np

import dims as D
import lamination as LAM
from pmesh import (CUT_EDGE, ESTEEL, GEN, MAGNET, SHEET_FACE, SHEET_STACK, SINTERED, WELD, Part, rot_z)

STEEL_RHO = 7.60              # g/cm3, NO27 (EN 10106 / 10303 gives 7.60 for this silicon content)
MAGNET_RHO = 7.55             # g/cm3, sintered NdFeB
SHEET_PITCH = D.STACK_L / D.SHEETS                     # 0.28: the sheet, its two varnish films (1 to 2 um each), burr and waviness
PER_PACK = D.SHEETS // D.ROTOR_PACKS                   # 125


# ------------------------------------------------------------------------------------------------ labelled numbers
def num(tr, en, value, source, ref_tr="", ref_en=None):
    """One number of the metadata with where it comes from: source is "standard" (the ref names it), "computed" (the ref
    says from what), "published" (somebody's data, the ref says whose) or "assumption" (ours). `value` is written the
    English way and Turkish gets its decimal comma; a pair (Turkish, English) is taken as it is."""
    assert source in ("standard", "computed", "assumption", "published"), source
    vt, ve = value if isinstance(value, tuple) else (comma(str(value)), str(value))
    return dict(name=dict(tr=tr, en=en), value=dict(tr=vt, en=ve), source=source,
                ref=dict(tr=ref_tr, en=ref_tr if ref_en is None else ref_en))


def comma(s):
    """Turkish numbers and units: 1.5 -> 1,5, rpm -> d/dk, 18 % -> %18; a bolt's class ("– 10.9") keeps its point."""
    s = re.sub(r"(– \d+)\.(\d)", r"\1\0\2", s)
    s = re.sub(r"(?<=\d)\.(?=\d)", ",", s).replace("\0", ".")
    s = re.sub(r"(\d[\d,–]*) %", r"%\1", s)
    return s.replace(" rpm", " d/dk").replace("l/min", "l/dk").replace(", dog ", ", uç ").replace("orange", "turuncu")


def peak_torque():
    """The motor's peak torque, Nm, and the ripple with and without the packs' skew, % (field.json: our finite-element
    solution at I_MAX_RMS). Every card that needs the torque reads it here."""
    T, skewed, straight = 349.7, 3.72, 11.20              # the solution of 2026-12-22
    f = GEN / "field.json"
    if f.exists():
        for q in json.loads(f.read_text(encoding="utf-8")).get("files", []):
            if q.get("current_rms_A") == D.I_MAX_RMS and q.get("torque_ripple_pct"):
                T, skewed, straight = q["torque_avg_Nm"], q["torque_ripple_pct"], q["single_slice"]["torque_ripple_pct"]
    return dict(T=round(T, -1), skewed=skewed, straight=straight)


def thousands(x, digits=0):
    """18000 -> "18 000", as both languages write it here; four digits stay together."""
    n = round(x, digits)
    return f"{n:,.0f}".replace(",", " ") if abs(n) >= 10000 else f"{n:.0f}"


def torque_at_speed():
    """What the inverter can still get out of the motor at MAX_RPM, Nm (field_tables.json, the envelope's last point)."""
    f = GEN / "field_tables.json"
    if f.exists():
        e = json.loads(f.read_text(encoding="utf-8")).get("envelope", [])
        if e and abs(e[-1]["rpm"] - D.MAX_RPM) < 1:
            return e[-1]["torque_Nm"]
    return 69.0


# ------------------------------------------------------------------------------------------------ the two press fits
E_STEEL, E_ALU, NU = 200e3, 70e3, 0.30
A_STEEL, A_ALU = 12.0e-6, 23.4e-6                      # 1/K, electrical steel and EN AW-6082


def ring_out(a, b, E, nu=NU):
    """Radial growth of a ring's bore (radius a, outer radius b) per MPa pressed on that bore, mm (Lame, plane stress)."""
    return a / E * ((b * b + a * a) / (b * b - a * a) + nu)


def ring_in(a, b, E, nu=NU):
    """Radial shrinking of a ring's outside (radius b, bore a) per MPa pressed on that outside, mm."""
    return b / E * ((b * b + a * a) / (b * b - a * a) - nu) if a > 0 else b / E * (1 - nu)


def coolant_path():
    """The single helix that joins the two coolant ports: whole turns are added until the rib between two turns is
    nearest to the one wanted (dims.CHANNEL_RIB). The ports fix the pitch, so the rib is a result."""
    a, b = D.COOLANT_PORTS
    # the housing's ports are drilled along x at the height their angle has on the housing's outside: they meet the
    # sleeve a little further round
    where = []
    for q in (a, b):
        y = D.HOUSING_OD / 2 * sin(radians(q["angle"]))
        inner = degrees(asin(y / (D.SLEEVE_OD / 2)))                 # -90 .. 90
        where.append(180 - inner if cos(radians(q["angle"])) < 0 else 360 + inner)
    dz = b["z"] - a["z"]
    best = min((abs(dz * 360 / (where[1] - where[0] + 360 * k) - D.CHANNEL_W - D.CHANNEL_RIB), k) for k in range(1, 12))
    turn = where[1] - where[0] + 360 * best[1]
    pitch = dz * 360 / turn
    return dict(angle0=where[0], z0=a["z"], turn=turn, dz=dz, pitch=pitch, rib=pitch - D.CHANNEL_W)


def core_in_sleeve():
    """The stator core shrunk into the aluminium sleeve: 220 H7/u6 (ISO 286-2: H7 +46/0, u6 +287/+258 um)."""
    lo, hi = 0.258 - 0.046, 0.287
    r = D.STATOR_OD / 2
    share = D.CHANNEL_W * coolant_path()["turn"] / 360 / D.STACK_L        # the part of the core's length under a channel
    wall = (D.SLEEVE_OD - D.SLEEVE_ID) / 2 - D.CHANNEL_DEPTH * share          # mean wall over the core's length
    give = ring_in(D.SLOT_BOTTOM_R, r, E_STEEL * D.STACK_FACTOR) + ring_out(r, r + wall, E_ALU, 0.33)
    p = lambda d: d / 2 / give                                                 # MPa from a diametral interference
    mu = 0.15
    torque = lambda d: mu * p(d) * 2 * pi * r * r * D.STACK_L / 1000           # Nm
    hot = (A_ALU * (75 - 20) - A_STEEL * (100 - 20)) * D.STATOR_OD             # sleeve 75 C, yoke 100 C
    cold = (A_ALU - A_STEEL) * 60 * D.STATOR_OD                                # both at -40 C
    T = 150.0
    opened = A_ALU * (T - 20) * D.STATOR_OD
    thin = (D.SLEEVE_OD - D.SLEEVE_ID) / 2 - D.CHANNEL_DEPTH
    return dict(lo=lo, hi=hi, wall=wall, p_lo=p(lo), p_hi=p(hi), hot_loss=hot, torque_hot=torque(lo - hot),
                hoop_cold=p(hi + cold) * r / thin, heat_to=T, opened=opened, gap=opened - hi, mu=mu)


# the rotor packs on the shaft: hole and shaft tolerance (ISO 286-2) in mm. Every card that names this fit reads it here.
PACK_FIT = dict(hole="H7", ES=0.025, shaft="u6", ei=0.070, es=0.086)


def packs_on_shaft():
    """The rotor packs on the shaft, PACK_FIT (48 H7/u6: H7 +25/0, u6 +86/+70 um). At speed the packs' bore opens away
    from the shaft. How far, and what a micrometre of interference presses, is stress.py's plane-stress solution of the
    sheet (stress.json: the pressure at rest and at 18,000 rpm for one interference; both are linear in it)."""
    lo, hi, mu = PACK_FIT["ei"] - PACK_FIT["ES"], PACK_FIT["es"], 0.12
    d, rest, run = 66.0, 80.99, 32.17                                          # um, MPa, MPa: the solution of 2026-12-22
    f = GEN / "stress.json"
    if f.exists():
        q = json.loads(f.read_text(encoding="utf-8")).get("fit", {})
        if "pressure_at_rest_MPa" in q and "diametral_interference_um" in q:
            d, rest, run = q["diametral_interference_um"], q["pressure_at_rest_MPa"], q["pressure_at_max_speed_MPa"]
    k = rest / d                                                              # MPa per um
    opening = (d - run / k) / 1000
    p_lo, p_hi = k * (lo - opening) * 1000, k * (hi - opening) * 1000
    torque = mu * p_lo * 1e6 * pi * (D.ROTOR_ID / 1000) ** 2 / 2 * D.STACK_L / 1000 * D.STACK_FACTOR
    # packs at 150 C, shaft in liquid nitrogen (steel shrinks 1.9 per mille from 20 to -196 C)
    gap = D.ROTOR_ID * (A_STEEL * 130 + 1.9e-3) - hi
    # the opening goes with the speed squared: where the loosest pair lets go, and what the overspeed test asks for
    lift, need = D.MAX_RPM * sqrt(lo / opening), opening * D.OVERSPEED ** 2
    return dict(lo=lo, hi=hi, opening=opening, left_lo=lo - opening, left_hi=hi - opening, p_lo=p_lo, p_hi=p_hi, torque=torque, gap=gap, mu=mu, p_rest=k * hi * 1000,
                lift=lift, need=need, over=D.MAX_RPM * D.OVERSPEED, name=f"{PACK_FIT['hole']}/{PACK_FIT['shaft']}")


# ------------------------------------------------------------------------------------------------ the maker of stacks
def sheet_solid(part, poly, z0, z1, side_of, f_top, f_bottom, rounds=()):
    """A lamination outline from z0 to z1. side_of(x, y) gives the face id of the outline's edges (arrays, the edges'
    middles). Sampled arcs are shaded smooth, corners stay sharp; `rounds` are radii about the machine axis whose
    points take the exact radial normal, so that the outer and the air-gap surface have no seam at the slots."""
    from shapely.geometry.polygon import orient
    from trimesh.creation import triangulate_polygon
    vt, ft = triangulate_polygon(poly, engine="manifold")
    vt, ft = np.asarray(vt)[:, :2], np.asarray(ft).copy()
    a, b, c = vt[ft[:, 0]], vt[ft[:, 1]], vt[ft[:, 2]]
    cw = ((b - a)[:, 0] * (c - a)[:, 1] - (b - a)[:, 1] * (c - a)[:, 0]) < 0
    ft[cw] = ft[cw][:, ::-1]
    k = len(vt)
    part.add(np.c_[vt, np.full(k, z1)], np.tile([0, 0, 1.0], (k, 1)), ft, f_top)
    part.add(np.c_[vt, np.full(k, z0)], np.tile([0, 0, -1.0], (k, 1)), ft[:, ::-1], f_bottom)
    for ring in [orient(poly, 1.0).exterior, *orient(poly, 1.0).interiors]:
        p = np.asarray(ring.coords)[:-1]
        e = np.roll(p, -1, 0) - p
        L = np.linalg.norm(e, axis=1)
        p, e, L = p[L > 1e-9], e[L > 1e-9], L[L > 1e-9]
        q = np.roll(p, -1, 0)
        n = np.stack([e[:, 1], -e[:, 0]], 1) / L[:, None]
        prev = np.roll(n, 1, 0)
        smooth = np.einsum("ij,ij->i", n, prev) > cos(radians(25))
        ns = np.where(smooth[:, None], n + prev, n)
        ne = np.where(np.roll(smooth, -1)[:, None], n + np.roll(n, -1, 0), n)
        rp, rq = np.hypot(*p.T), np.hypot(*q.T)
        for R in rounds:
            on = (abs(rp - R) < 2e-3) & (abs(rq - R) < 2e-3)
            sg = np.sign(np.einsum("ij,ij->i", n, p))[:, None]
            ns = np.where(on[:, None], sg * p, ns)
            ne = np.where(on[:, None], sg * q, ne)
        ns = ns / np.linalg.norm(ns, axis=1, keepdims=True)
        ne = ne / np.linalg.norm(ne, axis=1, keepdims=True)
        m, z, i = len(p), np.zeros(len(p)), np.arange(len(p))
        V = np.concatenate([np.c_[p, z + z0], np.c_[q, z + z0], np.c_[q, z + z1], np.c_[p, z + z1]])
        N = np.concatenate([np.c_[ns, z], np.c_[ne, z], np.c_[ne, z], np.c_[ns, z]])
        T = np.concatenate([np.stack([i, i + m, i + 2 * m], 1), np.stack([i, i + 2 * m, i + 3 * m], 1)])
        mid = (p + q) / 2
        f = np.broadcast_to(np.asarray(side_of(mid[:, 0], mid[:, 1])), (m,))
        part.add(V, N, T, np.concatenate([f, f]))


# ------------------------------------------------------------------------------------------------ stator
CORE_BLOCKS = 6               # the stack is laid in blocks, each turned by 60 degrees against the last


def core_blocks():
    """Where the core's blocks lie: a strip is never equally thick across its width, so the sheets are turned as they are
    stacked and the errors cancel. 60 degrees carries every slot and weld groove onto another one; only the turn mark
    moves. [(first sheet, sheets, turned by)]"""
    edge = [round(D.SHEETS * k / CORE_BLOCKS) for k in range(CORE_BLOCKS + 1)]
    return [(edge[k], edge[k + 1] - edge[k], 60.0 * k) for k in range(CORE_BLOCKS)]


def stator_core():
    """Six blocks, each a closed body. A SHEET_STACK face's xdir is the strip's rolling direction in that block: cut edges
    shine differently along and across it, which is what shows the blocks on a real core."""
    from shapely import affinity
    p = Part("stator_core", tr="Stator sac paketi", en="Stator core")
    R, r = D.STATOR_OD / 2, D.STATOR_ID / 2
    sheet = LAM.stator_sheet()
    for n0, n, turn in core_blocks():
        z0, z1 = -D.STACK_L / 2 + n0 * SHEET_PITCH, -D.STACK_L / 2 + (n0 + n) * SHEET_PITCH
        zo = (0, 0, z0)                               # a joint between two sheets
        roll = (cos(radians(turn)), sin(radians(turn)), 0)
        top = p.face(ESTEEL, SHEET_FACE, origin=(0, 0, z1), axis=(0, 0, 1), xdir=roll)
        bot = p.face(ESTEEL, SHEET_FACE, origin=zo, axis=(0, 0, -1), xdir=roll)
        back = p.face(ESTEEL, SHEET_STACK, origin=zo, xdir=roll, params=(SHEET_PITCH, 12.0))
        bore = p.face(ESTEEL, SHEET_STACK, origin=zo, xdir=roll, params=(SHEET_PITCH, 8.0))        # stacked on a mandrel in the bore
        slot = p.face(ESTEEL, SHEET_STACK, origin=zo, xdir=roll, params=(SHEET_PITCH, 20.0))

        def side(x, y):
            q = np.hypot(x, y)
            return np.where(q > R - 1.5, back, np.where(q < r + 0.02, bore, slot))
        sheet_solid(p, affinity.rotate(sheet, turn, origin=(0, 0)), z0, z1, side, top, bot, rounds=(R, r))
    f = core_in_sleeve()
    mass = p.volume() * D.STACK_FACTOR * STEEL_RHO / 1000
    info = p.save(
        group="stator", density=STEEL_RHO, mass_g=round(mass, 1),
        material=dict(tr="NO27 elektrik sacı, 0,27 mm, C5 yalıtım verniği", en="NO27 electrical steel, 0.27 mm, C5 insulating varnish"),
        process=dict(tr="500 sac kalıpta kesilir, altı blok hâlinde 60'ar derece döndürülerek dizilir, sırttaki altı olukta lazerle kaynatılır",
                     en="500 sheets punched, stacked in six blocks turned by 60 degrees each, laser-welded in six grooves on the back"),
        fit=dict(tr=comma(f"Soğutma gömleğine sıkı geçme, Ø220 H7/u6 (ISO 286-2). Gömlek {f['heat_to']:.0f} °C'ye ısıtılır (varsayım), soğuyunca paketi sıkar."),
                 en=f"Shrink fit in the cooling sleeve, 220 H7/u6 (ISO 286-2). The sleeve is heated to {f['heat_to']:.0f} °C (assumption) and grips the core as it cools."),
        note=dict(tr="Manyetik akının yolu. 18 000 d/dk'da akının frekansı 1200 Hz'dir, yani saniyede 2400 kez yön değiştirir. Sac ne kadar inceyse girdap akımları onu o kadar az ısıtır; paket bu yüzden tek parça demir değil, 500 sacdır.",
                  en="The path of the magnetic flux. At 18,000 rpm the flux alternates at 1200 Hz, so it reverses 2400 times a second. The thinner the sheet, the less the eddy currents heat it, which is why this is 500 sheets and not one block of iron."),
        data=[num("Girişim", "Interference", f"{f['lo']:.3f}–{f['hi']:.3f} mm", "standard", "ISO 286-2, Ø220 H7/u6"),
              num("Kaymadan taşıdığı tork, sıcakken", "Torque it holds when hot", f"{round(f['torque_hot'], -2):.0f} Nm", "computed",
                  "en küçük girişim, gömlek 75 °C, sac 100 °C, sürtünme 0,15 (varsayım)", "least interference, sleeve 75 °C, core 100 °C, friction 0.15 (assumed)"),
              num("Temas basıncı, 20 °C", "Contact pressure, 20 °C", f"{f['p_lo']:.1f}–{f['p_hi']:.1f} MPa", "computed", "Lamé, gömleğin ortalama et kalınlığıyla", "Lamé, with the sleeve's mean wall"),
              num("Akının frekansı, 18 000 d/dk", "Flux frequency at 18 000 rpm", f"{D.MAX_RPM / 60 * D.POLES / 2:.0f} Hz", "computed", "dört kutup çifti × 300 d/s", "four pole pairs × 300 rev/s"),
              num("Sac sayısı", "Sheets", D.SHEETS, "computed", "140 mm × 0,965 doluluk / 0,27 mm", "140 mm × 0.965 stacking factor / 0.27 mm"),
              num("Doluluk oranı", "Stacking factor", "0.965", "assumption", "paket boyunda çeliğin payı; kalanı vernik, çapak ve sacın dalgalılığı", "steel in the stack's length; the rest is varnish, burr and the sheet's waviness"),
              num("Paket boyu", "Stack length", "140 mm", "assumption"),
              num("Gömleğin ısıtıldığı sıcaklık", "Sleeve heated to", f"{f['heat_to']:.0f} °C", "assumption",
                  "6082-T6'nın yaşlandırma sıcaklığının altında: gömlek mukavemetini korur", "kept under 6082-T6's ageing temperature, so that the sleeve keeps its strength"),
              num("Geçirirken en az boşluk", "Least clearance while joining", f"{f['gap']:.2f} mm", "computed",
                  "çapta: 23,4·10⁻⁶/K × 130 K × 220 mm − 0,287 mm", "on diameter: 23.4e-6/K × 130 K × 220 mm − 0.287 mm")],
        stacks=[dict(count=n, pitch=SHEET_PITCH, z0=-D.STACK_L / 2 + n0 * SHEET_PITCH, angle=t, sheet="stator_sheet") for n0, n, t in core_blocks()])
    return p, info


def stator_weld():
    """The fused bead in one weld groove: a flat, slightly crowned seam whose edges run out into the groove's wall."""
    st = LAM.STATOR
    R = D.STATOR_OD / 2
    d, w = st["weld_depth"], st["weld_w"]
    sag = R - (R * R - w * w / 4) ** 0.5
    rg = (w * w / 4 + (d - sag) ** 2) / (2 * (d - sag))               # the groove's radius (lamination.py)
    c = R - d + rg                                                     # and its centre, on the seam's middle plane
    a = radians(st["weld_angle0"])
    zl = D.STACK_L / 2
    # seam's half width and crown along z: a start blob, a steady seam breathing a little, a crater at the end
    z = np.unique(np.concatenate([np.linspace(-zl + 0.6, zl - 0.6, 281), -zl + 0.6 + np.linspace(0, 2, 17), zl - 0.6 - np.linspace(0, 3, 25)]))
    rng = np.random.default_rng(11)
    slow = sum(rng.uniform(0.3, 1) * np.sin(z * k + rng.uniform(0, 6.28)) for k in (0.21, 0.37, 0.83)) / 3
    t0, t1 = (z + zl - 0.6) / 1.4, (zl - 0.6 - z) / 2.4
    env = np.sqrt(np.clip(1 - np.clip(1 - np.minimum(t0, t1), 0, 1) ** 2, 0, 1))
    half = (1.02 + 0.05 * slow) * (0.12 + 0.88 * env)
    crown = (0.10 + 0.012 * slow) * env - 0.10 * np.exp(-((zl - 1.9 - z) / 0.7) ** 2)
    u = np.linspace(-1, 1, 25)
    X, Y, Z = np.empty((3, len(z), len(u)))
    for i in range(len(z)):
        y = half[i] * u
        wall = c - np.sqrt(rg * rg - half[i] ** 2) if half[i] < rg else c   # radius where the seam meets the groove
        base = c - np.sqrt(rg * rg - y * y)
        X[i] = np.maximum(wall + crown[i] * (1 - u * u) ** 1.0, base + 1e-3 * (1 - u * u))
        Y[i], Z[i] = y, z[i]
    P = np.stack([X, Y, Z], 2)
    du, dv = np.gradient(P, axis=1), np.gradient(P, axis=0)
    N = np.cross(du, dv)
    N *= np.sign(N[..., :1] + 1e-12)
    N /= np.linalg.norm(N, axis=2, keepdims=True)
    # the hidden underside follows the groove, 0.15 mm inside the steel
    Q = P.copy()
    Q[..., 0] = c - np.sqrt(np.maximum((rg + 0.15) ** 2 - Y ** 2, 0))
    M = np.stack([Q[..., 0] - c, Y, np.zeros_like(Y)], 2)
    M /= np.linalg.norm(M, axis=2, keepdims=True)
    p = Part("stator_weld", tr="Paket kaynağı", en="Stack weld")
    ca, sa = cos(a), sin(a)
    rot = np.array([[ca, -sa, 0], [sa, ca, 0], [0, 0, 1.0]])
    f = p.face(ESTEEL, WELD, origin=rot @ [c, 0, 0], axis=rot @ [1, 0, 0], xdir=(0, 0, 1))
    k, m = P.shape[:2]
    i, j = np.meshgrid(np.arange(k - 1), np.arange(m - 1), indexing="ij")
    q = (i * m + j).ravel()
    quad = lambda q: np.concatenate([np.stack([q, q + 1, q + m + 1], 1), np.stack([q, q + m + 1, q + m], 1)])
    uv = np.stack([Z + zl, Y], 2).reshape(-1, 2)

    def put(P, N, T, uv):
        V, N = P.reshape(-1, 3) @ rot.T, N.reshape(-1, 3) @ rot.T
        g = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
        s = np.einsum("ij,ij->i", g, N[T[:, 0]] + N[T[:, 1]] + N[T[:, 2]]) < 0
        T = np.where(s[:, None], T[:, ::-1], T)
        p.add(V, N, T, f, uv)
    put(P, N, quad(q), uv)
    put(Q, M, quad(q), uv)
    for e in (0, m - 1):                               # the two long edges, 0.15 mm high inside the steel
        s = np.stack([P[:, e], Q[:, e]], 1)
        nn = np.tile([0, 1.0 if e else -1.0, 0], (2 * k, 1))
        i = np.arange(k - 1) * 2
        put(s, nn, np.concatenate([np.stack([i, i + 1, i + 3], 1), np.stack([i, i + 3, i + 2], 1)]), np.zeros((2 * k, 2)))
    for e in (0, k - 1):
        s = np.stack([P[e], Q[e]], 1)
        nn = np.tile([0, 0, 1.0 if e else -1.0], (2 * m, 1))
        i = np.arange(m - 1) * 2
        put(s, nn, np.concatenate([np.stack([i, i + 1, i + 3], 1), np.stack([i, i + 3, i + 2], 1)]), np.zeros((2 * m, 2)))
    top = float(np.hypot(X, Y).max())
    assert top < R - 0.2, top                          # never touches the sleeve
    g = st["weld_grooves"]
    info = p.save(
        instances=[rot_z(k * 360.0 / g) for k in range(g)], group="stator", density=STEEL_RHO,
        mass_g=round(p.volume() * STEEL_RHO / 1000, 2),
        material=dict(tr="Sacın kendisi, eriyip donmuş (ilave tel yok)", en="The sheets' own steel, fused (no filler)"),
        process=dict(tr="Paket preste sıkılıyken lazer kaynağı, olukta tek paso", en="Laser weld with the stack held in a press, one pass in the groove"),
        fit=dict(tr="Dikiş dış çapın altında kalır, gömleğe değmez", en="The seam stays under the outer diameter and never touches the sleeve"),
        note=dict(tr="500 sacı bir arada tutar. Kaynak, sacları elektriksel olarak da birbirine bağlar ve girdap akımına yol açar; bu yüzden dikiş azdır ve dişlerin arkasına, dış kenara, akının en seyrek olduğu yere konur.",
                  en="Holds the 500 sheets together. A weld also joins the sheets electrically and gives eddy currents a path, so there are few of them, behind the teeth on the outer edge, where the flux is thinnest."),
        data=[num("Dikiş sayısı", "Seams", g, "assumption"),
              num("Dikişin tepesinden dış çapa", "Seam's top below the outer diameter", f"{R - top:.2f} mm", "computed", "ağdan ölçüldü", "measured on the mesh")])
    return p, info


# ------------------------------------------------------------------------------------------------ rotor
def pack_places():
    return [rot_z(D.SKEW[k], (k - (D.ROTOR_PACKS - 1) / 2) * D.PACK_L) for k in range(D.ROTOR_PACKS)]


def rotor_sides(p, zo):
    rim = p.face(ESTEEL, SHEET_STACK, origin=zo, params=(SHEET_PITCH, 8.0))
    bore = p.face(ESTEEL, SHEET_STACK, origin=zo, params=(SHEET_PITCH, 5.0))
    hole = p.face(ESTEEL, SHEET_STACK, origin=zo, params=(SHEET_PITCH, 12.0))
    return rim, bore, hole


def rotor_pack():
    p = Part("rotor_pack", tr="Rotor sac paketi", en="Rotor pack")
    h = D.PACK_L / 2
    top = p.face(ESTEEL, SHEET_FACE, origin=(0, 0, h), axis=(0, 0, 1), xdir=(1, 0, 0))
    bot = p.face(ESTEEL, SHEET_FACE, origin=(0, 0, -h), axis=(0, 0, -1), xdir=(1, 0, 0))
    rim, bore, hole = rotor_sides(p, (0, 0, -h))
    R, r = D.ROTOR_OD / 2, D.ROTOR_ID / 2

    def side(x, y):
        q = np.hypot(x, y)
        return np.where(q > R - 0.05, rim, np.where(q < r + 0.05, bore, hole))
    sheet_solid(p, LAM.rotor_sheet(), -h, h, side, top, bot, rounds=(R, r))
    f, t = packs_on_shaft(), peak_torque()
    peak, least = 332.0, 420.0
    if (GEN / "stress.json").exists():
        q = json.loads((GEN / "stress.json").read_text(encoding="utf-8"))
        peak, least = q["peak_MPa"]["all"], q["yield_MPa"]["minimum"]
    # said as the numbers stand: a heavier fit changes the sentence by itself
    if f["need"] > f["lo"]:
        tight = ("Dönerken merkezkaç kuvveti paketin deliğini açar ve geçmeyi gevşetir; mil ile paketler bu yüzden ölçülüp eşleştirilir (varsayım).",
                 "As it spins, centrifugal force opens the packs' bore and loosens the fit, so shaft and packs are measured and matched (assumption).")
        asked = ("tolerans bunu tek başına vermez: mil ile paketler ölçülüp eşleştirilir (varsayım)", "the tolerances alone do not give it: shaft and packs are measured and matched (assumption)")
    else:
        tight = ("Dönerken merkezkaç kuvveti paketin deliğini açar; geçme, aşırı hız deneyinde de sıkı kalacak kadar ağırdır.",
                 "As it spins, centrifugal force opens the packs' bore; the fit is heavy enough to stay tight in the overspeed test too.")
        asked = ("toleransın en küçük girişimi bunun üstünde", "the least interference of the tolerances is above it")
    info = p.save(
        instances=pack_places(), group="rotor", density=STEEL_RHO,
        mass_g=round(p.volume() * D.STACK_FACTOR * STEEL_RHO / 1000, 1),
        material=dict(tr="NO27 elektrik sacı, 0,27 mm, C5 yalıtım verniği", en="NO27 electrical steel, 0.27 mm, C5 insulating varnish"),
        process=dict(tr="Stator sacının içinden çıkan diskten kesilir; 125 sac kalıp içinde nokta yapıştırmayla paketlenir (varsayım)",
                     en="Punched from the disc the stator sheet leaves; 125 sheets bonded in the die with glue dots (assumption)"),
        fit=dict(tr=f"Mile sıkı geçme, Ø48 {f['name']} (ISO 286-2); paket 150 °C'ye ısıtılır, mil sıvı azotta soğutulur (varsayım)",
                 en=f"Shrink fit on the shaft, 48 {f['name']} (ISO 286-2); the pack is heated to 150 °C, the shaft cooled in liquid nitrogen (assumption)"),
        note=dict(tr=comma(f"Dört paket birbirine göre {D.SKEW_STEP}° dönüktür: dişler mıknatısların önünden aynı anda geçmez, tork dalgalanması {t['straight']:.1f} % yerine {t['skewed']:.1f} % olur. ") + tight[0],
                  en=f"The four packs are turned by {D.SKEW_STEP}° against each other: the teeth never pass the magnets all at once, and the torque ripple is {t['skewed']:.1f} % instead of {t['straight']:.1f} %. " + tight[1]),
        data=[num("Girişim, tolerans sınırları", "Interference, limits of the fit", f"{f['lo']:.3f}–{f['hi']:.3f} mm", "standard", f"ISO 286-2, Ø48 {f['name']}"),
              num("Deliğin açılması, 18 000 d/dk", "Opening of the bore at 18 000 rpm", f"{f['opening']:.3f} mm", "computed", "çapta, merkezkaç kuvvetiyle; sacın düzlem gerilme sonlu eleman çözümü", "on diameter, by centrifugal force; plane-stress finite elements of the sheet"),
              num("O hızda kalan girişim", "Interference left at that speed", f"{f['left_lo']:.3f}–{f['left_hi']:.3f} mm", "computed", "girişim − açılma", "interference − opening"),
              num("En küçük girişimle paketin mili bıraktığı hız", "Speed at which the least interference lets go", f"{thousands(f['lift'], -2)} rpm", "computed",
                  comma(f"{f['lo']:.3f} mm girişimle; açılma hızın karesiyle artar. Aşırı hız deneyi {thousands(f['over'])} rpm (1.2 kat, varsayım)"),
                  f"at {f['lo']:.3f} mm; the opening goes with the speed squared. The overspeed test is {thousands(f['over'])} rpm (1.2 times, assumption)"),
              num(f"{thousands(f['over'])} d/dk'lık aşırı hız deneyi için gereken girişim", f"Interference the overspeed test at {thousands(f['over'])} rpm asks for", f"≥ {ceil(f['need'] * 1000) / 1000:.3f} mm", "computed", *asked),
              num("Tork dalgalanması, 500 A", "Torque ripple at 500 A", f"{t['skewed']:.1f} %", "computed", comma(f"tepeden tepeye / ortalama, iki boyutlu alan çözümü; paketler dönük olmasaydı {t['straight']:.1f} %"),
                  f"peak to peak over mean, two-dimensional field solution; {t['straight']:.1f} % without the skew"),
              num("18 000 d/dk'da kaymadan taşıdığı tork", "Torque it holds at 18 000 rpm", f"{round(f['torque'], -1):.0f} Nm", "computed",
                  comma(f"en gevşek çiftte {f['p_lo']:.1f} MPa, sürtünme {f['mu']} (varsayım); motorun bu hızdaki en büyük torku {torque_at_speed():.0f} Nm"),
                  f"{f['p_lo']:.1f} MPa in the loosest pair, friction {f['mu']} (assumed); the motor's largest torque at this speed is {torque_at_speed():.0f} Nm"),
              num("Sacdaki en yüksek gerilme, 18 000 d/dk", "Highest stress in the sheet at 18 000 rpm", f"{peak:.0f} MPa", "computed", f"dönme ve sıkı geçme birlikte; sacın akma sınırı en az {least:.0f} MPa (üretici verisi, oda sıcaklığında)",
                  f"rotation and shrink fit together; the sheet yields at {least:.0f} MPa or more (maker's data, room temperature)"),
              num("Çevre hızı, 18 000 d/dk", "Rim speed at 18 000 rpm", f"{pi * D.ROTOR_OD / 1000 * D.MAX_RPM / 60:.0f} m/s", "computed", "π × 146,4 mm × 300 d/s", "π × 146.4 mm × 300 rev/s"),
              num("Hava aralığı", "Air gap", f"{D.AIR_GAP} mm", "assumption"),
              num("Paketler arası dönüklük", "Skew step", f"{D.SKEW_STEP}°", "computed", "oluk adımı 7,5° / 4 paket", "slot pitch 7.5° / 4 packs"),
              num("Köprü kalınlığı", "Bridge", f"{LAM.ROTOR['bridge']} mm", "assumption", "gerilme çözümüyle sınandı", "checked by the stress solution"),
              num("Montajda en az boşluk", "Least clearance while joining", f"{f['gap']:.2f} mm", "computed", "paket 150 °C, mil −196 °C", "pack 150 °C, shaft −196 °C")],
        stack=dict(count=PER_PACK, pitch=SHEET_PITCH, z0=-h, sheet="rotor_sheet_s"))
    return p, info


def rounded_block(part, size, r, faces, f_edge, tol=0.002):
    """A block about the origin with all edges and corners rounded to r. faces: ids of (-x, +x, -y, +y, -z, +z)."""
    h = np.array(size) / 2.0
    c = h - r
    n = max(3, int(np.ceil((pi / 2) / (2 * np.arccos(1 - tol / r)))))
    t = np.linspace(0, pi / 2, n + 1)
    # one octant of the sphere as a grid collapsed at its pole, and quarter cylinders; mirrored into place
    for ax in range(3):
        for s in (-1, 1):
            u, v = (ax + 1) % 3, (ax + 2) % 3
            P, N = np.zeros((4, 3)), np.zeros((4, 3))
            for i, (a, b) in enumerate([(-1, -1), (1, -1), (1, 1), (-1, 1)]):
                P[i, ax], P[i, u], P[i, v] = s * h[ax], a * c[u], b * c[v]
                N[i, ax] = s
            T = np.array([[0, 1, 2], [0, 2, 3]])
            part.add(P, N, T if s > 0 else T[:, ::-1], faces[2 * ax + (s > 0)])
    for ax in range(3):                                # quarter cylinders along ax
        u, v = (ax + 1) % 3, (ax + 2) % 3
        for a in (-1, 1):
            for b in (-1, 1):
                N = np.zeros((2 * (n + 1), 3))
                N[:, u], N[:, v] = np.tile(a * np.cos(t), 2), np.tile(b * np.sin(t), 2)
                P = r * N
                P[:, u] += a * c[u]
                P[:, v] += b * c[v]
                P[:n + 1, ax], P[n + 1:, ax] = -c[ax], c[ax]
                i = np.arange(n)
                T = np.concatenate([np.stack([i, i + 1, i + n + 2], 1), np.stack([i, i + n + 2, i + n + 1], 1)])
                part.add(P, N, _outward(P, N, T), f_edge)
    th, ph = np.meshgrid(t, t, indexing="ij")          # ph from the pole
    S = np.stack([np.cos(th) * np.sin(ph), np.sin(th) * np.sin(ph), np.cos(ph)], 2).reshape(-1, 3)
    i, j = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
    q = (i * (n + 1) + j).ravel()
    T0 = np.concatenate([np.stack([q, q + 1, q + n + 2], 1), np.stack([q, q + n + 2, q + n + 1], 1)])
    g = np.linalg.norm(np.cross(S[T0[:, 1]] - S[T0[:, 0]], S[T0[:, 2]] - S[T0[:, 0]]), axis=1)
    T0 = T0[g > 1e-9]
    for sx in (-1, 1):
        for sy in (-1, 1):
            for sz in (-1, 1):
                N = S * [sx, sy, sz]
                P = r * N + c * [sx, sy, sz]
                part.add(P, N, _outward(P, N, T0), f_edge)


def _outward(P, N, T):
    g = np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]])
    s = np.einsum("ij,ij->i", g, N[T[:, 0]] + N[T[:, 1]] + N[T[:, 2]]) < 0
    return np.where(s[:, None], T[:, ::-1], T)


MAGNET_GAP = 0.05             # free length at each end of a magnet, mm


def magnet_places():
    """128 matrices, by pack, then the two along the pack, then pole and side. Local x: the magnet's width, y: the way it
    is magnetised, z: the machine's axis."""
    out = []
    length = D.PACK_L / D.MAGNETS_PER_POCKET_PACK
    for k in range(D.ROTOR_PACKS):
        c, s = cos(radians(D.SKEW[k])), sin(radians(D.SKEW[k]))
        Rk = np.array([[c, -s], [s, c]])
        z0 = -D.STACK_L / 2 + k * D.PACK_L
        for a in range(D.MAGNETS_PER_POCKET_PACK):
            for m in LAM.magnets():
                y = Rk @ np.array(m["dir"])
                x = np.array([y[1], -y[0]])            # x cross y = +z
                o = Rk @ np.array(m["centre"])
                out.append([x[0], y[0], 0, o[0], x[1], y[1], 0, o[1], 0, 0, 1, z0 + (a + 0.5) * length])
    return out


def magnet():
    m = LAM.magnets()[0]
    L = D.PACK_L / D.MAGNETS_PER_POCKET_PACK - 2 * MAGNET_GAP
    size = (m["width"], m["thickness"], L)
    p = Part("magnet", tr="Mıknatıs", en="Magnet")
    ids = []
    for ax in range(3):
        for s in (-1, 1):
            n = np.zeros(3)
            n[ax] = s
            ids.append(p.face(MAGNET, SINTERED, origin=n * size[ax] / 2, axis=n, xdir=(0, 0, 1) if ax != 2 else (1, 0, 0), params=(0.0,)))
    edge = p.face(MAGNET, SINTERED, xdir=(0, 0, 1), params=(0.0, 1.0))
    rounded_block(p, size, m["edge"], ids, edge)
    places = magnet_places()
    mass = p.volume() * MAGNET_RHO / 1000
    r = LAM.ROTOR
    rc = float(np.hypot(*m["centre"]))
    pull = mass / 1000 * (rc / 1000) * (D.MAX_RPM * 2 * pi / 60) ** 2
    info = p.save(
        instances=places, group="rotor", density=MAGNET_RHO, mass_g=round(mass, 2),
        material=dict(tr="Sinterlenmiş NdFeB, N45UH sınıfı (varsayım), epoksi kaplı", en="Sintered NdFeB, N45UH class (assumption), epoxy coated"),
        process=dict(tr="Toz manyetik alanda yönlendirilip preslenir, sinterlenir, taşlanıp dilimlenir, kenarları yuvarlatılıp kaplanır",
                     en="Powder aligned in a field and pressed, sintered, ground and sliced, its edges tumbled, then coated"),
        fit=dict(tr=comma(f"Yuvasında her geniş yüzde {r['glue']} mm yapıştırıcı payı, uçlarda {MAGNET_GAP} mm boşluk (varsayım); eksenel sokulur"),
                 en=f"{r['glue']} mm of adhesive on each broad face and {MAGNET_GAP} mm free at the ends (assumptions); goes in axially"),
        note=dict(tr="Rotorun alanını akımsız kurar. Her yuvaya eksen boyunca sekiz kısa parça girer: birbirine göre dönük dört paket en az dört ister. Bölünmüş olmaları içlerinde dolaşan akımların ısısını da azaltır. Onları asıl ısıtan, eviricinin akımda bıraktığı dalgadır (yokuşta 128 parçada yaklaşık 290 W, hesabımız). Fazla ısınan mıknatıs gücünün bir kısmını kalıcı olarak yitirir.",
                  en="Makes the rotor's field without a current. Eight short pieces go into each pocket along the axis: the four packs, turned against each other, need at least four. Being divided also lowers the heat of the currents that circulate in them. What warms them most is the ripple the inverter leaves in the current (about 290 W in all 128 on the hill, by our calculation). A magnet that gets too hot loses part of its strength for good."),
        data=[num("Adet", "Count", len(places), "computed", "8 kutup × 2 yuva × 4 paket × 2 dilim", "8 poles × 2 pockets × 4 packs × 2 slices"),
              num("Ölçü", "Size", f"{size[0]:g} × {size[1]:g} × {size[2]:g} mm", "assumption"),
              num("Kalıcı akı yoğunluğu Br, 20 °C / 100 °C", "Remanence Br, 20 °C / 100 °C", "1.35 / 1.22 T", "assumption", "N45UH sınıfının tipik katalog değeri; alan 100 °C'de çözüldü", "typical catalogue value of the N45UH class; the field is solved at 100 °C"),
              num("Merkezkaç yükü, 18 000 d/dk", "Centrifugal load at 18 000 rpm", f"{round(pull, -1):.0f} N", "computed",
                  comma(f"{mass:.1f} g, yarıçap {rc:.1f} mm"), f"{mass:.1f} g at radius {rc:.1f} mm")],
        magnetised="+y of each copy's own frame", order="pack (from -z), slice (from -z), pole, side (+, -)")
    return p, info


# ------------------------------------------------------------------------------------------------ single sheets
def single(kind):
    stator = kind == "stator"
    pid = "stator_sheet" if stator else "rotor_sheet_s"
    p = Part(pid, tr="Stator sacı" if stator else "Rotor sacı", en="Stator sheet" if stator else "Rotor sheet")
    t = D.SHEET_T
    top = p.face(ESTEEL, SHEET_FACE, origin=(0, 0, t), axis=(0, 0, 1), xdir=(1, 0, 0))
    bot = p.face(ESTEEL, SHEET_FACE, axis=(0, 0, -1), xdir=(1, 0, 0))
    cut = p.face(ESTEEL, CUT_EDGE, params=(t, 1.0))
    poly = LAM.stator_sheet() if stator else LAM.rotor_sheet()
    rounds = (D.STATOR_OD / 2, D.STATOR_ID / 2) if stator else (D.ROTOR_OD / 2, D.ROTOR_ID / 2)
    sheet_solid(p, poly, 0.0, t, lambda x, y: np.full(len(x), cut), top, bot, rounds=rounds)
    mass = p.volume() * STEEL_RHO / 1000
    extra = (SHEET_PITCH - t) * 1000                       # um a sheet takes in the stack beyond its steel
    stacks = ([dict(count=n, pitch=SHEET_PITCH, z0=-D.STACK_L / 2 + n0 * SHEET_PITCH, angle=a) for n0, n, a in core_blocks()] if stator else
              [dict(count=PER_PACK, pitch=SHEET_PITCH, z0=-D.STACK_L / 2 + k * D.PACK_L, angle=D.SKEW[k]) for k in range(D.ROTOR_PACKS)])
    other = dict(tr="Rotorun sacı bu sacın ortasından düşen diskten kesilir: ikisi aynı banttan çıkar, geriye az hurda kalır.",
                 en="The rotor's sheet is cut from the disc that falls out of this one's middle: both come off one strip and little is scrapped.") if stator else \
        dict(tr="Mıknatıslar bu sacın yuvalarında durur. Birinci deliğin kenarındaki küçük çentik ilk kutbu gösterir; ters konmuş bir sac böylece hemen belli olur.",
             en="The magnets sit in this sheet's pockets. The small nick in the first hole marks the first pole, so a sheet laid face down shows at once.")
    info = p.save(
        instances=None if stator else [rot_z(D.SKEW[2])], group="stator" if stator else "rotor", density=STEEL_RHO, mass_g=round(mass, 2),
        material=dict(tr="NO27 elektrik sacı, 0,27 mm, C5 yalıtım verniği", en="NO27 electrical steel, 0.27 mm, C5 insulating varnish"),
        process=dict(tr="Kalıpta kesilir; bir yüzü çapaklı, bir yüzü yuvarlak kenarlı kalır, hepsi aynı yöne dizilir",
                     en="Punched; one side keeps the burr, the other a rolled edge, and all are stacked the same way up"),
        fit=dict(tr="Komşu sacla arasında iki vernik filmi vardır; pakette ayrıca çapak ile sacın dalgalılığı yer kaplar", en="Two films of varnish lie between it and its neighbour; burr and the sheet's waviness take some room in the stack as well"), note=other,
        data=[num("Kalınlık", "Thickness", f"{t} mm", "standard", "EN 10303, NO27"),
              num("Bir yüzdeki vernik", "Varnish on a side", "1–2 µm", "published", "C5 verniği için çelik üreticilerinin katalog değeri", "steel makers' catalogue value for a C5 varnish"),
              num("Bir sacın pakette çeliğinden fazla kapladığı yer", "Room a sheet takes in the stack beyond its steel", f"{extra:.0f} µm", "computed",
                  "0,280 − 0,270 mm, 0,965 doluluktan: 2–4 µm'si iki vernik filmi, kalanı çapak ve sacın dalgalılığı", "0.280 − 0.270 mm, from the stacking factor 0.965: 2–4 µm are the two films of varnish, the rest is burr and the sheet's waviness"),
              num("Paketteki sayısı", "Sheets in all", D.SHEETS, "computed", "140 mm × 0,965 / 0,27 mm", "140 mm × 0.965 / 0.27 mm")],
        stacks=stacks)
    return p, info


# ------------------------------------------------------------------------------------------------ checks
def check_magnets():
    """Every magnet inside its pocket, with what is left round it: measured in the plane on the polygons."""
    out = []
    for m in LAM.magnets():
        q = LAM.pocket(m["pole"], m["side"])
        assert q.contains(m["polygon"]), m
        out.append(q.exterior.distance(m["polygon"]))
    return min(out), max(out)


def check_symmetry():
    """The stator sheet carried onto itself by 60 degrees except for its turn mark: what the sheets' turning needs."""
    from shapely import affinity
    a = LAM.stator_sheet()
    b = affinity.rotate(a, 60, origin=(0, 0))
    return a.symmetric_difference(b).area


def main():
    rows = []
    for f in (stator_core, stator_weld, rotor_pack, magnet, lambda: single("stator"), lambda: single("rotor")):
        p, i = f()
        rows.append((p.id, i))
        exp = "" if i["inverted"] == 0 else "  <-- INVERTED"
        print(f"{p.id:14s} {i['triangles']:7d} tri  {i['volume_mm3'] / 1000:9.3f} cm3  inverted {i['inverted']}{exp}  z {i['lo'][2]} .. {i['hi'][2]}")
    a, b = check_magnets()
    print(f"magnets inside their pockets, nearest wall {a:.3f} .. {b:.3f} mm")
    print(f"stator sheet turned by 60 degrees differs by {check_symmetry():.3f} mm2 (its turn mark)")
    f = core_in_sleeve()
    print("core in sleeve 220 H7/u6:", {k: round(v, 3) for k, v in f.items()})
    f = packs_on_shaft()
    print(f"packs on shaft 48 {f.pop('name')}:", {k: round(v, 4) for k, v in f.items()})


if __name__ == "__main__":
    main()
