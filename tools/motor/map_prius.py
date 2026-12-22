"""Scene "motor": the efficiency map's method put to a measured motor, the 2004 Toyota Prius at the 428 points Oak Ridge
National Laboratory measured (ORNL/TM-2006/423, table B-1; the numbers stand in prius2004_measured.json beside this file).

    python tools/motor/map_prius.py               load cached states (or solve them once), run full check, write outputs
    python tools/motor/map_prius.py --recompute   re-solve the finite-element state grids from scratch

WHAT THIS FILE DOES
  1. Solves the 2004 Prius traction motor (em_prius.py, mesh f=1.3, magnet factor 0.8597 from no-load voltage and also
     1.0 as catalogued) over a 9 x 9 grid of sinusoidal phase-current amplitude I_pk (0..315 A peak) and current angle
     gamma (0..90 deg elec from +q toward -d), 30 rotor steps of 0.5 deg per state. Stores torque, fundamental d/q flux
     linkages, iron-loss terms (teeth, yoke, rotor), magnet field harmonics, and slot coil field harmonics in
     $MOTOR_WORK/prius_map_states.npz (or cache/motor).
  2. Evaluates every loss at each of the 428 measured points of ORNL/TM-2006/423 Table B-1 (prius2004_measured.json):
       - copper DC: published phase resistance 0.069 ohm at 21 C (ORNL/TM-2007/190 Table 2.8, p. 47) scaled to each
         point's measured stator winding temperature (alpha = 0.00393 /K at 20 C);
       - copper AC (eddy): closed-form exact Bessel proximity + skin formula for 117 round AWG-19 strands (d = 0.9116 mm,
         13 parallel strands x 9 turns) per slot in the solved 2D slot field harmonics;
       - iron: Cogent M270-35A sheet fitted by em_loss.fit(), three Bertotti terms on solved element B(t), times
         em_loss.BUILD = 1.3 unchanged (identical to run_map.check_iron());
       - magnets: run_map.py's closed-form plate eddy-current model with reaction on 16 undivided sintered NdFeB bars
         (18.9 x 6.5 x 83.1 mm, rho = 1.5e-6 ohm m, mu_r = 1.05);
       - friction and windage: SKF bearing friction, NASA gap drag, Daily-Nece end-disc drag (no bearing sizes are
         published in the ORNL reports, so two 6208 deep-groove bearings on the 10.2 kg rotor are assumed);
       - inverter ripple (pwm): em_ripple.py, the machine's own answer to it. With our own current its size comes from the closed
         formula our map uses (two levels on 500 V); with the measured current from the voltage the report measured, less the sine.
         Kept separate so every figure is read with and without it.
       - the shaft's lip seal, by the formula of run_map.py: oil stood in the casing, so the shaft left it through one.
  3. Evaluates both (a) our map's minimum-loss current inside the six-step voltage limit (0.45 x 500 V = 225 V phase
     fundamental rms) delivering the measured shaft torque, and (b) the measured rms current with angle from torque
     and voltage feasibility.
  4. Compares measured loss (AC power - mechanical power) against computed loss across all 428 points, by load/speed
     regions and in a speed x torque table; runs per-speed residual regressions (measured - ours vs 1, I^2, torque)
     and estimates the table's own local scatter.
  5. Writes docs/motor/dogrulama_verim.json, and beside the states a picture, prius_map.png.

NOTHING IS FITTED OR TUNED: BUILD (1.3), magnet factor (0.8597 from no-load voltage; 1.0 also shown), and resistance
(0.069 ohm at 21 C) stay at their published / calibrated values.

WHAT IS ASSUMED (not in the ORNL reports)
  * Sheet grade Cogent M270-35A (0.35 mm, rho = 0.52e-6 ohm m, 7650 kg/m3), stacking 0.96, build factor 1.3.
  * Magnet temperature fixed at 25 C (where 0.8597 was calibrated) and NdFeB resistivity 1.5e-6 ohm m.
  * Bearing size not published in ORNL reports: assumed 2 x SKF 6208 (d=40 mm, D=80 mm, C0=19 kN), 50 N axial load,
    12 mm2/s lubricant viscosity; air drag in 60 C air; no transaxle oil-churning model (investigated in Step 5).
  * 2D magnetostatics: end-winding leakage inductance and axial end effects are left out, as in field.py / run_map.py.
  * Pure sinusoidal phase currents in the FEM solver, the ripple a small motion about them. The report does not give the switching
    frequency: 5 kHz assumed; between 2.5 and 10 kHz the light-load result moves by some tenths of a point (printed).
  * The seal's shaft diameter, 50 mm.
"""
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from math import cos, pi, radians, sin, sqrt
from pathlib import Path
from types import SimpleNamespace

# Shared PC guard: at most 4 worker processes x 2 threads each, < 4 GB RAM, CPU only.
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMBA_NUM_THREADS"):
    os.environ[_v] = "2"

import numpy as np
from scipy.interpolate import RectBivariateSpline
from scipy.special import jv

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "motor"))

import em_loss as EL
import em_prius as PR
import em_ripple as RP
import field as F
import run_map as RM
from em_export import dump
from verify import entry

DATA_DIR = RM.WORK
MEASURED = json.loads((Path(__file__).resolve().parent / "prius2004_measured.json").read_text(encoding="utf-8"))
TABLE_B1, TABLE_37 = ([dict(zip(MEASURED[k]["columns"], r)) for r in MEASURED[k]["rows"]] for k in ("table_b1", "table_3_7"))
CACHE_NPZ = DATA_DIR / "prius_map_states.npz"
OUT_JSON = ROOT / "docs" / "motor" / "dogrulama_verim.json"
OUT_PNG = DATA_DIR / "prius_map.png"

# --------------------------------------------------------------------------------------------------- published constants
P2 = PR.POLES // 2                         # 4 pole pairs
STEPS = 30                                 # 0.5 deg mechanical over 15 deg period (60 deg electrical)
MESH_F = 1.3                               # same mesh factor as em_prius.entries() and run_map.check_iron()
MAG_CAL = 0.8597                           # em_prius.calibrate(1.3): from no-load line voltage at 6000 rpm

# ORNL/TM-2007/190 Table 2.8 (p. 47): 2004 Prius stator winding & rotor mass
R_PHASE_21C = 0.069                        # ohm, phase resistance at 21 C (average of line-to-line / 2)
R_REF_C = 21.0                             # C
ALPHA_CU = RM.ALPHA_CU                     # 0.00393 /K at 20 C
WIRE_D_MM = 0.9116                         # mm, AWG 19 bare copper diameter (0.127 * 92^((36-19)/39))
STRANDS_PER_TURN = 13                      # parallel wires per turn
STRANDS_PER_SLOT = PR.TURNS * STRANDS_PER_TURN   # 9 * 13 = 117 round strands per slot
ROTOR_KG = 10.2                            # kg, rotor including shaft (ORNL/TM-2007/190 Table 2.8)
N_MAGNETS = PR.POLES * 2                   # 16 undivided sintered NdFeB bars (83.1 x 18.9 x 6.5 mm)
MAGNET_MUR = 1.05
RHO_MAGNET = RM.RHO_MAGNET                 # 1.5e-6 ohm m

# Voltage limit: six-step fundamental phase voltage at 500 Vdc = 0.45 * 500 V rms
V_DC_NOM = 500.0
V_RMS_MAX = 0.45 * V_DC_NOM                # 225.0 V rms phase fundamental
V_PK_MAX = V_RMS_MAX * sqrt(2)             # 318.198 V peak phase fundamental

SWITCHING_HZ = 5000.0                      # assumed: not in the report
SEAL_D_MM = 50.0                           # assumed

# State grid: 9 currents (A peak) x 9 angles (deg elec from +q toward -d)
I_PK_GRID = np.array([0.0, 25.0, 55.0, 90.0, 130.0, 175.0, 220.0, 265.0, 315.0])
GAMMA_GRID = np.array([0.0, 15.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0])

SLOT_ORDERS = 45                           # electrical harmonics kept for slot copper eddy loss
MAG_MODES = 24                             # spatial sine modes across magnet width/thickness
MAX_WORKERS = 4


# ------------------------------------------------------------------------------------------------------- sheet & helpers
def fit_m270():
    """Exact same M270-35A sheet loss fit as run_map.check_iron()."""
    ps, kc = EL.PS, EL.KC
    EL.PS = {f: ([round(0.1 * (i + 1), 1) for i in range(len(v))], v) for f, v in RM.M270.items()}
    EL.KC = pi ** 2 * 0.35e-3 ** 2 / (6 * 0.52e-6 * 7650)
    k = EL.fit()
    EL.PS, EL.KC = ps, kc
    return k


def rho_cu(temp_c):
    return 1.724e-8 * (1.0 + ALPHA_CU * (np.asarray(temp_c, float) - 20.0))


def phase_R(temp_c):
    return R_PHASE_21C * (1.0 + ALPHA_CU * (np.asarray(temp_c, float) - 20.0)) / (1.0 + ALPHA_CU * (R_REF_C - 20.0))


def prius_currents(theta_deg, I_pk, gamma_deg):
    """Instantaneous 3-phase sine currents (A) and (i_d, i_q) peak at rotor angle theta_deg.
    Matches field.py: e = 4 (theta - THETA_A), i_d = -I_pk sin(gamma), i_q = I_pk cos(gamma),
    i_a = i_d cos(e) - i_q sin(e) = I_pk cos(e + 90 + gamma). At e = -beta with gamma = beta - 90,
    (i_a, i_b, i_c) = (I_pk, -0.5 I_pk, -0.5 I_pk), identical to em_prius.Prius.torque(I_pk, beta)."""
    e = radians(P2 * (theta_deg - PR.THETA_A))
    g = radians(gamma_deg)
    id_, iq = -I_pk * sin(g), I_pk * cos(g)
    return {p: id_ * cos(e - j * 2 * pi / 3) - iq * sin(e - j * 2 * pi / 3) for j, p in enumerate("abc")}, (id_, iq)


# --------------------------------------------------------------------------------------------- FEM worker (Step 1 states)
_W = {}


def _worker_init(magnet_factor):
    for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMBA_NUM_THREADS"):
        os.environ[_v] = "2"
    m = PR.Prius(MESH_F, magnet=magnet_factor)
    M = m.M
    k_fit = fit_m270()
    F.steel_stack = M.steels[0]
    fe = EL.Iron(SimpleNamespace(M=M), k_fit)
    fe.mass = lambda e: M.w[e].sum(1) * M.L * M.cells * PR.STACKING * 7650
    c_st = np.hypot(*(M.xq[fe.st].mean(1)).T) * 1e3
    tooth = c_st < (PR.RS + PR.SLOT_DEPTH)

    # Magnet quadrature points in local (u along width, v along thickness) coordinates
    a = radians((180.0 - PR.V_ANGLE) / 2.0)
    mags = []
    for reg, ax in ((2, (cos(a), -sin(a))), (7, (cos(a), sin(a)))):
        e = np.nonzero(M.isr & (M.reg == reg))[0]
        x, w = M.xq[e].reshape(-1, 2), M.w[e].ravel()
        ax = np.array(ax)
        wd = np.array([-ax[1], ax[0]])
        u, v = x @ wd, x @ ax
        # pocket thickness in em_prius.py mesh is 6.7 mm (6.5 mm magnet + 0.2 mm glue)
        u0 = u - (w @ u) / w.sum() + PR.MAG_W * 5e-4
        v0 = v - (w @ v) / w.sum() + 6.7 * 5e-4
        mags.append((e, w, ax, wd, u0, v0))

    # Slot coil elements in the 6 slots of the pole (verified identical ordering across copies)
    coils = [np.nonzero(~M.isr & (M.reg == 100 * (s + 1) + 1))[0] for s in range(6)]
    c0 = M.xq[coils[0]].mean(1)
    for s in range(6):
        ang = radians(7.5 * s)
        Rmat = np.array([[cos(ang), -sin(ang)], [sin(ang), cos(ang)]])
        assert np.abs(c0 @ Rmat.T - M.xq[coils[s]].mean(1)).max() < 1e-7, "slot coil copies mismatch"
    coil_w = M.w[coils[0]].ravel()

    _W.clear()
    _W.update(m=m, M=M, fe=fe, tooth=tooth, mags=mags, coils=coils, coil_w=coil_w, k_fit=k_fit)


def _iron_split(fe, tooth, us):
    """Iron loss terms at 1 Hz electrical: [teeth, yoke, rotor] x [hyst, class, excess]."""
    k = fe.k
    keep = []

    def density(B, turns):
        n = len(B)
        dB = (np.roll(B, -1, 0) - np.roll(B, 1, 0)) * n / 2 * turns
        d2 = (dB ** 2).sum(2)
        ac = B - B.mean(0) if turns != 1 else B
        amp = np.sqrt((ac ** 2).sum(2)).max(0)
        return np.array([k["kh"] * turns * amp ** (k["a"] + k["a1"] * amp),
                         k["kc"] / (2 * pi ** 2) * d2.mean(0),
                         k["ke"] / 8.763 * (d2 ** 0.75).mean(0)])

    old = fe._loss
    fe._loss = lambda B, turns, mass: (keep.append(density(B, turns)), [0.0, 0.0, 0.0])[1]
    try:
        fe.terms(us)
    finally:
        fe._loss = old
    rotor, stator = keep
    mr, ms = fe.mass(fe.ro), fe.mass(fe.st)
    return np.array([(stator[:, tooth] * ms[tooth]).sum(1),
                     (stator[:, ~tooth] * ms[~tooth]).sum(1),
                     (rotor * mr).sum(1)])


def _magnet_spec(M, mags, us):
    """|b|^2 [2 directions][15 rotor harmonics][24 sine modes], mean of the pole's two magnets."""
    n = len(us)
    out = np.zeros((2, n // 2, MAG_MODES))
    modes = np.arange(1, MAG_MODES + 1)
    for e, w, ax, wd, u0, v0 in mags:
        A = np.array([M.full(np.asarray(x, float))[M.T[e]] for x in us])
        bx = np.einsum("eqi,sei->seq", M.gy[e], A).reshape(n, -1)
        by = -np.einsum("eqi,sei->seq", M.gx[e], A).reshape(n, -1)
        for d, (b, coord, size) in enumerate(((bx * ax[0] + by * ax[1], u0, PR.MAG_W * 1e-3),
                                              (bx * wd[0] + by * wd[1], v0, 6.7e-3))):
            c = np.fft.rfft(b, axis=0)[1:n // 2 + 1] / n * 2
            S = np.sin(np.outer(coord, modes) * pi / size) * w[:, None] * 2 / w.sum()
            out[d] += np.abs(c @ S) ** 2 / 2
    return out


def _slot_b2_spec(M, coils, coil_w, us):
    """Area-weighted mean |B_r,n|^2 + |B_t,n|^2 (peak^2, T^2) over the slot coil for harmonics 1..SLOT_ORDERS."""
    n = len(us)
    A = np.array([M.full(np.asarray(u, float)) for u in us])
    loc_r = []
    loc_t = []
    for s in range(6):
        e = coils[s]
        As = A[:, M.T[e]]
        bx = np.einsum("eqi,sei->seq", M.gy[e], As).reshape(n, -1)
        by = -np.einsum("eqi,sei->seq", M.gx[e], As).reshape(n, -1)
        c, d = cos(radians(7.5 * s)), sin(radians(7.5 * s))
        loc_r.append(c * bx + d * by)
        loc_t.append(-d * bx + c * by)
    w_norm = coil_w / coil_w.sum()
    out = np.zeros(SLOT_ORDERS)
    for s in range(6):
        full_r = np.concatenate([(-1) ** ((s - 2 * j) // 6) * loc_r[(s - 2 * j) % 6] for j in range(6)], axis=0)
        full_t = np.concatenate([(-1) ** ((s - 2 * j) // 6) * loc_t[(s - 2 * j) % 6] for j in range(6)], axis=0)
        cr = np.fft.rfft(full_r, axis=0)[1:SLOT_ORDERS + 1] / len(full_r) * 2
        ct = np.fft.rfft(full_t, axis=0)[1:SLOT_ORDERS + 1] / len(full_t) * 2
        out += ((np.abs(cr) ** 2 + np.abs(ct) ** 2) @ w_norm) / 6.0
    return out


def _solve_one(task):
    i, j, I_pk, gamma = task
    m, M = _W["m"], _W["M"]
    us, Ts, lds, lqs, Tdqs = [], [], [], [], []
    u = None
    k_lam = M.cells * M.L
    for s in range(STEPS):
        th = s * 15.0 / STEPS
        cur, (id_, iq) = prius_currents(th, I_pk, gamma)
        Fload = sum(m.F[p] * cur[p] for p in "abc") if I_pk > 0 else np.zeros(M.n)
        u = M.solve(th, Fload, u0=u)
        us.append(u)
        Ts.append(M.torque_ring(u, th))
        lam = {p: k_lam * float(m.F[p] @ u) for p in "abc"}
        e = radians(P2 * (th - PR.THETA_A))
        ld = 2.0 / 3.0 * sum(lam[p] * cos(e - q * 2 * pi / 3) for q, p in enumerate("abc"))
        lq = -2.0 / 3.0 * sum(lam[p] * sin(e - q * 2 * pi / 3) for q, p in enumerate("abc"))
        lds.append(ld)
        lqs.append(lq)
        Tdqs.append(1.5 * P2 * (ld * iq - lq * id_))
    iron = _iron_split(_W["fe"], _W["tooth"], us)
    mags = _magnet_spec(M, _W["mags"], us)
    sb2 = _slot_b2_spec(M, _W["coils"], _W["coil_w"], us)
    return i, j, float(np.mean(Ts)), float(np.mean(Tdqs)), float(np.mean(lds)), float(np.mean(lqs)), iron, mags, sb2


def solve_grid(magnet_factor, log=print):
    nI, nG = len(I_PK_GRID), len(GAMMA_GRID)
    T = np.zeros((nI, nG))
    Tdq = np.zeros((nI, nG))
    ld = np.zeros((nI, nG))
    lq = np.zeros((nI, nG))
    iron = np.zeros((nI, nG, 3, 3))
    magnets = np.zeros((nI, nG, 2, STEPS // 2, MAG_MODES))
    slot_b2 = np.zeros((nI, nG, SLOT_ORDERS))

    tasks = [(0, 0, 0.0, 0.0)]
    for i in range(1, nI):
        for j in range(nG):
            tasks.append((i, j, float(I_PK_GRID[i]), float(GAMMA_GRID[j])))

    t0 = time.time()
    done = 0
    with ProcessPoolExecutor(max_workers=MAX_WORKERS, initializer=_worker_init, initargs=(magnet_factor,)) as ex:
        for res in ex.map(_solve_one, tasks):
            i, j, tm, tdqm, ldm, lqm, ir, mg, sb = res
            T[i, j], Tdq[i, j], ld[i, j], lq[i, j] = tm, tdqm, ldm, lqm
            iron[i, j], magnets[i, j], slot_b2[i, j] = ir, mg, sb
            done += 1
            if done % 18 == 0 or done == len(tasks):
                log(f"  magnet={magnet_factor:.4f}: {done}/{len(tasks)} states ({time.time() - t0:.1f} s)", flush=True)

    # I=0 is independent of gamma
    for j in range(1, nG):
        T[0, j], Tdq[0, j], ld[0, j], lq[0, j] = T[0, 0], Tdq[0, 0], ld[0, 0], lq[0, 0]
        iron[0, j], magnets[0, j], slot_b2[0, j] = iron[0, 0], magnets[0, 0], slot_b2[0, 0]
    return dict(T=T, Tdq=Tdq, ld=ld, lq=lq, iron=iron, magnets=magnets, slot_b2=slot_b2, seconds=time.time() - t0)


def prove_angle_zero(log=print):
    """Prove gamma=0 convention: compare 3-phase sine current at I_pk=150 A against em_prius.curves(150)."""
    m = PR.Prius(MESH_F, magnet=MAG_CAL)
    I_test = 150.0
    # 1. Exact single-step identity: at theta = THETA_A - beta/4 and gamma = beta - 90, sine currents == locked-rotor DC
    beta_test = 128.0
    t_locked, _ = m.torque(I_test, beta_test)
    th_test = PR.THETA_A - beta_test / 4.0
    cur, _ = prius_currents(th_test, I_test, beta_test - 90.0)
    u_sine = m.M.solve(th_test, sum(m.F[p] * cur[p] for p in "abc"))
    t_sine_inst = m.M.torque_ring(u_sine, th_test)
    # 2. em_prius.curves() peak at 150 A vs mean sine torque peak over gamma
    c150 = PR.curves(m, [150])[150]
    peak_curves = float(c150.max())
    beta_peak = float(PR.ANGLES[int(np.argmax(c150))])
    # Mean torque at gamma = 35, 40, 43, 45, 50 deg
    g_scan = [30.0, 38.0, 42.0, 44.0, 46.0, 50.0]
    t_scan = []
    for g in g_scan:
        u, ts = None, []
        for s in range(STEPS):
            th = s * 15.0 / STEPS
            c, _ = prius_currents(th, I_test, g)
            u = m.M.solve(th, sum(m.F[p] * c[p] for p in "abc"), u0=u)
            ts.append(m.M.torque_ring(u, th))
        t_scan.append(float(np.mean(ts)))
    peak_mean = max(t_scan)
    gamma_peak = g_scan[int(np.argmax(t_scan))]
    log(f"Angle-zero proof (150 A): locked(beta=128)={t_locked:.4f} Nm vs sine(gamma=38, same th)={t_sine_inst:.4f} Nm "
        f"(diff {abs(t_locked - t_sine_inst):.2e} Nm); curves() peak={peak_curves:.2f} Nm at beta={beta_peak:.0f} deg, "
        f"30-step sine mean peak={peak_mean:.2f} Nm at gamma={gamma_peak:.0f} deg (beta={gamma_peak + 90:.0f} deg)", flush=True)
    return dict(I_pk=I_test, locked_128_Nm=t_locked, sine_same_th_Nm=t_sine_inst,
                curves_peak_Nm=peak_curves, curves_beta_deg=beta_peak,
                sine_mean_peak_Nm=peak_mean, sine_gamma_deg=gamma_peak)


def load_or_solve(recompute=False, log=print):
    if CACHE_NPZ.exists() and not recompute:
        z = np.load(CACHE_NPZ, allow_pickle=False)
        log(f"Loaded cached states from {CACHE_NPZ} (solved in {float(z['solve_seconds']):.1f} s)", flush=True)
        return {k: z[k] for k in z.files}

    t0 = time.time()
    log("Proving current angle zero...", flush=True)
    proof = prove_angle_zero(log)
    log(f"Solving {len(I_PK_GRID)}x{len(GAMMA_GRID)} grid for magnet={MAG_CAL} (4 workers x 2 threads)...", flush=True)
    cal = solve_grid(MAG_CAL, log)
    log(f"Solving {len(I_PK_GRID)}x{len(GAMMA_GRID)} grid for magnet=1.0 (catalogue)...", flush=True)
    cat = solve_grid(1.0, log)
    total_s = time.time() - t0
    k_fit = fit_m270()

    out = dict(
        I_pk=I_PK_GRID, gamma_deg=GAMMA_GRID,
        magnet_cal=np.array(MAG_CAL),
        T=cal["T"], Tdq=cal["Tdq"], ld=cal["ld"], lq=cal["lq"],
        iron=cal["iron"], magnets=cal["magnets"], slot_b2=cal["slot_b2"],
        cat_T=cat["T"], cat_Tdq=cat["Tdq"], cat_ld=cat["ld"], cat_lq=cat["lq"],
        cat_iron=cat["iron"], cat_magnets=cat["magnets"], cat_slot_b2=cat["slot_b2"],
        proof_locked_Nm=np.array(proof["locked_128_Nm"]),
        proof_sine_Nm=np.array(proof["sine_same_th_Nm"]),
        proof_curves_peak_Nm=np.array(proof["curves_peak_Nm"]),
        proof_curves_beta_deg=np.array(proof["curves_beta_deg"]),
        proof_sine_peak_Nm=np.array(proof["sine_mean_peak_Nm"]),
        proof_sine_gamma_deg=np.array(proof["sine_gamma_deg"]),
        fit_kh=np.array(k_fit["kh"]), fit_a=np.array(k_fit["a"]),
        fit_ke=np.array(k_fit["ke"]), fit_a1=np.array(k_fit["a1"]), fit_kc=np.array(k_fit["kc"]),
        solve_seconds=np.array(total_s),
    )
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    np.savez(CACHE_NPZ, **out)
    log(f"Saved {CACHE_NPZ} ({total_s:.1f} s total)", flush=True)
    return out


# ------------------------------------------------------------------------------------------------------ loss components
def copper_strand_eddy(slot_b2, hz, temp_c, I_rms=0.0):
    """Exact closed-form eddy-current loss (W) in all 48 slots x 117 round AWG-19 strands.
    Proximity loss from solved slot B harmonics (exact Bessel solution for a conducting cylinder in a transverse
    uniform AC field: p = -2 pi B^2 rho / mu0^2 * Re(z J1(z)/J0(z)), z = (1-j) R/delta; reduces to pi w^2 B^2 d^4 / (128 rho)
    when d << delta), plus single-strand skin effect on DC resistance."""
    if hz <= 0:
        return np.zeros_like(slot_b2[..., 0])
    rho = float(rho_cu(temp_c))
    mu0 = 4e-7 * pi
    R = WIRE_D_MM * 0.5e-3
    n = np.arange(1, slot_b2.shape[-1] + 1, dtype=float)
    f = hz * n
    delta = np.sqrt(rho / (pi * f * mu0))
    z = (1.0 - 1j) * (R / delta)
    # Proximity loss per unit length per strand for unit |B|^2 (T^2):
    coef = -(2.0 * pi * rho / (mu0 ** 2)) * np.real(z * jv(1, z) / jv(0, z))
    # Multiply by total strands (48 * 117) and stack length (83.6 mm)
    p_prox = (slot_b2 * coef).sum(axis=-1) * (PR.SLOTS * STRANDS_PER_SLOT * PR.STACK * 1e-3)
    # Single-strand skin effect on DC copper loss (tiny, ~1e-5 at 400 Hz)
    z1 = (1.0 - 1j) * (R / sqrt(rho / (pi * hz * mu0)))
    skin_extra = float(np.real(0.5 * z1 * jv(0, z1) / jv(1, z1)) - 1.0)
    p_skin = max(skin_extra, 0.0) * 3.0 * float(phase_R(temp_c)) * (np.asarray(I_rms, float) ** 2)
    return p_prox + p_skin


def prius_magnet_eddy(spec, hz, reaction=True):
    """Exact same closed-form plate eddy-current model as run_map.magnet_eddy(), applied to the 16 undivided
    Prius sintered NdFeB bars (18.9 x 6.5 x 83.1 mm, rho = 1.5e-6 ohm m, mu_r = 1.05)."""
    if hz <= 0:
        return np.zeros(spec.shape[:-3])
    lz = PR.MAG_LEN * 1e-3
    mu0 = 4e-7 * pi
    rho = RHO_MAGNET
    tot = 0.0
    m = np.arange(1, spec.shape[-1] + 1)
    w = 2 * pi * hz * 6 * np.arange(1, spec.shape[-2] + 1)[:, None]
    y, wy = np.polynomial.legendre.leggauss(24)
    y, wy = y * lz / 2, wy * lz / 2
    for d, (size, thick) in enumerate(((PR.MAG_W, PR.MAG_T), (PR.MAG_T, PR.MAG_W))):
        a, t = size * 1e-3, thick * 1e-3
        k = m * pi / a
        q = np.sqrt(k ** 2 + (1j * w * mu0 * MAGNET_MUR / rho if reaction else 0))
        c2 = (w / rho) ** 2 / np.abs(q) ** 4
        e = np.exp(np.clip(-(lz / 2 - np.abs(y))[:, None, None] * q.real[None], -700, 0)) * \
            np.exp(-1j * (lz / 2 - np.abs(y))[:, None, None] * q.imag[None])
        ch = e * (1 + np.exp(-2 * np.abs(y)[:, None, None] * q[None])) / (1 + np.exp(-lz * q))[None]
        sh = e * (1 - np.exp(-2 * np.abs(y)[:, None, None] * q[None])) / (1 + np.exp(-lz * q))[None]
        J = k ** 2 * np.einsum("y,yhm->hm", wy, np.abs(1 - ch) ** 2) + \
            np.abs(q) ** 2 * np.einsum("y,yhm->hm", wy, np.abs(sh) ** 2)
        tot = tot + (spec[..., d, :, :] * (0.5 * rho * t * c2 * J * a / 2)).sum((-1, -2))
    return tot * N_MAGNETS


def prius_mechanical(rpm, air_c=60.0):
    """Dry bearing friction + air-gap drag + end-disc air drag using run_map.py's exact formulas.
    Bearing sizes are not published in ORNL reports: two SKF 6208 (d=40, D=80, C0=19 kN) on 10.2 kg rotor assumed."""
    w = rpm * 2 * pi / 60.0
    if w <= 0:
        return dict(bearings=0.0, seal=0.0, gap_air=0.0, end_air=0.0, total=0.0)
    Fr = ROTOR_KG * 9.81 / 2.0
    brg = float(2.0 * RM.bearing(rpm, 40.0, 80.0, Fr, 50.0, 12.0, 19000.0) * 1e-3 * w)
    rho, mu, _ = RM.air(air_c)
    r, g, l = PR.RO * 1e-3, (PR.RS - PR.RO) * 1e-3, PR.STACK * 1e-3
    Re = rho * w * r * g / mu
    c = float(np.exp(np.interp(np.log(Re), np.log(RM.WINDAGE[0]), np.log(np.array(RM.WINDAGE[1]) * 1e-3)))) \
        if Re > 351 else max(9.209e-3 * (351 / Re) ** 0.7, 2 / Re)
    gap = float(pi * c * rho * w ** 3 * r ** 4 * l)
    Re_e = rho * w * r * r / mu
    s = 0.15
    cm = min(2 * pi / Re_e / s, 9.0) if Re_e < 5e3 else 1.85 * s ** 0.1 / Re_e ** 0.5 if Re_e < 1.5e5 \
        else 0.0510 * s ** 0.1 / Re_e ** 0.2
    face = cm / 2 * rho * w ** 3 * r ** 5
    rim = 0.0325 * 2 * pi / 2 * rho * w ** 3 * r ** 4 * 5e-3 / Re_e ** 0.2 * 2
    end = float(2 * (face + rim))
    seal = RM.SEAL_NM_PER_MM * SEAL_D_MM * w
    return dict(bearings=brg, seal=seal, gap_air=gap, end_air=end, total=brg + seal + gap + end)


# --------------------------------------------------------------------------------------------- smooth interpolation model
class PriusModel:
    """Smooth spline surfaces over (I_pk, gamma_deg), mirrored at gamma = 90 deg as in run_map.Plane."""

    def __init__(self, data, prefix=""):
        self.Is = data["I_pk"]
        self.gs = data["gamma_deg"]
        self.T_grid = data[prefix + "T"]
        self.ld_grid = data[prefix + "ld"]
        self.lq_grid = data[prefix + "lq"]
        self.iron_grid = data[prefix + "iron"]
        self.mag_grid = data[prefix + "magnets"]
        self.sb2_grid = data[prefix + "slot_b2"]

        self.fT = self._spline(self.T_grid, odd=True)
        self.fld = self._spline(self.ld_grid, odd=False)
        self.flq = self._spline(self.lq_grid, odd=True)
        self.firon = [[self._spline(self.iron_grid[:, :, p, t], odd=False) for t in range(3)] for p in range(3)]

    def _spline(self, arr, odd=False):
        k = self.gs < 90.0 - 1e-9
        gg = np.r_[self.gs, 180.0 - self.gs[k][::-1]]
        vv = np.concatenate([arr, (-1.0 if odd else 1.0) * arr[:, k][:, ::-1]], axis=1)
        return RectBivariateSpline(self.Is, gg, vv, kx=3, ky=3)

    def eval_fields(self, I_pk, gamma_deg):
        I_c = np.clip(I_pk, self.Is[0], self.Is[-1])
        g_c = np.clip(gamma_deg, 0.0, 90.0)
        return (self.fT(I_c, g_c, grid=False),
                self.fld(I_c, g_c, grid=False),
                self.flq(I_c, g_c, grid=False))

    def eval_iron(self, I_pk, gamma_deg, hz):
        I_c = np.clip(I_pk, self.Is[0], self.Is[-1])
        g_c = np.clip(gamma_deg, 0.0, 90.0)
        out = []
        for p in range(3):
            t0 = self.firon[p][0](I_c, g_c, grid=False)
            t1 = self.firon[p][1](I_c, g_c, grid=False)
            t2 = self.firon[p][2](I_c, g_c, grid=False)
            out.append(EL.BUILD * np.maximum(t0 * hz + t1 * hz ** 2 + t2 * hz ** 1.5, 0.0))
        return out  # [teeth, yoke, rotor]

    def mag_spline(self, hz):
        return self._spline(prius_magnet_eddy(self.mag_grid, hz), odd=False)

    def cu_eddy_spline(self, hz, temp_c):
        return self._spline(copper_strand_eddy(self.sb2_grid, hz, temp_c, I_rms=0.0), odd=False)

    def losses_at(self, I_pk, gamma_deg, rpm, temp_c, fmag=None, fced=None):
        hz = rpm * P2 / 60.0
        I_rms = I_pk / sqrt(2)
        R = float(phase_R(temp_c))
        cu_dc = 3.0 * R * I_rms ** 2
        if fced is None:
            fced = self.cu_eddy_spline(hz, temp_c)
        if fmag is None:
            fmag = self.mag_spline(hz)
        I_c = np.clip(I_pk, self.Is[0], self.Is[-1])
        g_c = np.clip(gamma_deg, 0.0, 90.0)
        # Include tiny single-strand skin effect
        rho = float(rho_cu(temp_c))
        z1 = (1.0 - 1j) * (WIRE_D_MM * 0.5e-3 / sqrt(rho / (pi * max(hz, 1e-6) * 4e-7 * pi)))
        skin_extra = max(float(np.real(0.5 * z1 * jv(0, z1) / jv(1, z1)) - 1.0), 0.0) if hz > 0 else 0.0
        cu_eddy = np.maximum(fced(I_c, g_c, grid=False), 0.0) + skin_extra * cu_dc
        fe_t, fe_y, fe_r = self.eval_iron(I_c, g_c, hz)
        mag = np.maximum(fmag(I_c, g_c, grid=False), 0.0)
        mech = prius_mechanical(rpm)["total"]
        base = cu_dc + cu_eddy + fe_t + fe_y + fe_r + mag + mech
        return dict(cu_dc=cu_dc, cu_eddy=cu_eddy, fe_teeth=fe_t, fe_yoke=fe_y, fe_rotor=fe_r,
                    magnets=mag, mech=mech, base=base)


def add_ripple(model, res_rows, measured=False, switching_hz=SWITCHING_HZ):
    """The ripple's loss for every row, W: its volts from the measured voltage less the sine's, or from the closed formula our own map uses."""
    d = RP.plane("prius", RP.SOLVED)
    cost = RP.Cost(d["hz"], switching_hz, fit_m270()["a"])
    a = lambda k: np.array([r[k] for r in res_rows], float)
    I, g, V1 = np.clip(a("I_rms") * sqrt(2), 0, model.Is[-1]), np.clip(a("gamma_deg"), 0, 90), a("V_rms")
    ans = np.stack([np.stack([model._spline(d["answer"][:, :, f, k])(I, g, grid=False) for k in range(17)], -1) for f in range(len(d["hz"]))], -2)
    V = np.sqrt(np.maximum(np.array([TABLE_B1[r["idx"]]["ac_V_rms"] for r in res_rows]) ** 2 - V1 ** 2, 0.0)) if measured else RP.ripple(V_DC_NOM, V1)
    o = cost(ans, V, V1 * sqrt(2) / V_DC_NOM)
    for i, r in enumerate(res_rows):
        r.update(ripple_V=float(V[i]), pwm_places={k: float(o[k][i]) for k in RP.PLACES[:4]}, pwm=float(sum(o[k][i] for k in RP.PLACES)))
        r["total"] = r["base"] + r["pwm"]
    return res_rows


# --------------------------------------------------------------------------------------------- Step 3: two current rules
def evaluate_table(model, rows, v_rms_max=V_RMS_MAX):
    """Evaluate all 428 measured points by both:
       (a) opt: minimum-loss current giving shaft torque inside voltage limit (our map's rule)
       (b) meas: measured rms current, angle from torque & voltage feasibility."""
    v_pk_max = v_rms_max * sqrt(2)
    # Fine grid over (I_pk, gamma) for fast, accurate contour search
    Ig = np.linspace(0.0, float(model.Is[-1]), 316)        # 1 A peak resolution
    Gg = np.linspace(0.0, 90.0, 181)                       # 0.5 deg resolution
    II, GG = np.meshgrid(Ig, Gg, indexing="ij")
    T_em_g, ld_g, lq_g = model.eval_fields(II, GG)
    ID_g = -II * np.sin(np.radians(GG))
    IQ_g = II * np.cos(np.radians(GG))
    # Pre-evaluate iron terms on the fine (I, gamma) grid
    fe_terms_g = np.array([[model.firon[p][t](II, GG, grid=False) for t in range(3)] for p in range(3)])

    # Cache frequency-dependent magnet & proximity-unit grids per rounded speed (many points share speed)
    mag_cache = {}
    prox_cache = {}
    mu0 = 4e-7 * pi
    R_wire = WIRE_D_MM * 0.5e-3
    n_ord = np.arange(1, SLOT_ORDERS + 1, dtype=float)

    def get_mag_grid(rpm):
        key = round(rpm, 1)
        if key not in mag_cache:
            hz = rpm * P2 / 60.0
            fmag = model.mag_spline(hz)
            mag_cache[key] = (fmag, np.maximum(fmag(II, GG, grid=False), 0.0))
        return mag_cache[key]

    def get_prox_grid(rpm, temp_c):
        key = (round(rpm, 1), round(temp_c, 0))
        if key not in prox_cache:
            hz = rpm * P2 / 60.0
            fced = model.cu_eddy_spline(hz, temp_c)
            prox_cache[key] = (fced, np.maximum(fced(II, GG, grid=False), 0.0))
        return prox_cache[key]

    opt_rows, meas_rows = [], []
    for idx, r in enumerate(rows):
        rpm = float(r["speed_rpm"])
        T_target = float(r["torque_Nm"])
        I_meas_rms = float(r["ac_I_rms"])
        I_meas_pk = I_meas_rms * sqrt(2)
        Tw = float(r["stator_winding_C"])
        P_mech = float(r["mech_power_W"])
        P_ac = float(r["ac_power_W"])
        P_loss_meas = P_ac - P_mech
        w = rpm * 2 * pi / 60.0
        we = w * P2
        hz = we / (2 * pi)
        R = float(phase_R(Tw))
        mech = prius_mechanical(rpm)["total"]

        fmag, mag_g = get_mag_grid(rpm)
        fced, cu_ed_g = get_prox_grid(rpm, Tw)
        # Add tiny skin factor
        rho = float(rho_cu(Tw))
        z1 = (1.0 - 1j) * (R_wire / sqrt(rho / (pi * hz * mu0)))
        skin_extra = max(float(np.real(0.5 * z1 * jv(0, z1) / jv(1, z1)) - 1.0), 0.0)
        cu_dc_g = 1.5 * R * II ** 2
        cu_ed_tot_g = cu_ed_g + skin_extra * cu_dc_g

        fe_t_g = EL.BUILD * np.maximum(fe_terms_g[0, 0] * hz + fe_terms_g[0, 1] * hz ** 2 + fe_terms_g[0, 2] * hz ** 1.5, 0.0)
        fe_y_g = EL.BUILD * np.maximum(fe_terms_g[1, 0] * hz + fe_terms_g[1, 1] * hz ** 2 + fe_terms_g[1, 2] * hz ** 1.5, 0.0)
        fe_r_g = EL.BUILD * np.maximum(fe_terms_g[2, 0] * hz + fe_terms_g[2, 1] * hz ** 2 + fe_terms_g[2, 2] * hz ** 1.5, 0.0)
        tot_g = cu_dc_g + cu_ed_tot_g + fe_t_g + fe_y_g + fe_r_g + mag_g + mech

        T_shaft_g = T_em_g - (fe_r_g + mag_g + mech) / w
        V_pk_g = np.hypot(R * ID_g - we * lq_g, R * IQ_g + we * ld_g)

        # ---- (a) Minimum-loss current giving shaft torque inside voltage limit ----
        # Along each gamma (column), T_shaft rises monotonically with I_pk: find crossing for each gamma
        hit = (T_shaft_g[:-1, :] < T_target) & (T_shaft_g[1:, :] >= T_target)
        ai, aj = np.nonzero(hit)
        clamped = False
        if len(ai):
            s = (T_target - T_shaft_g[ai, aj]) / np.maximum(T_shaft_g[ai + 1, aj] - T_shaft_g[ai, aj], 1e-9)
            I_cand = Ig[ai] + s * (Ig[ai + 1] - Ig[ai])
            g_cand = Gg[aj]
            V_cand = V_pk_g[ai, aj] * (1 - s) + V_pk_g[ai + 1, aj] * s
            L_cand = tot_g[ai, aj] * (1 - s) + tot_g[ai + 1, aj] * s
            ok = V_cand <= v_pk_max * (1.0 + 1e-4)
            if ok.any():
                # Pick minimum-loss feasible candidate, then refine with local parabolic interpolation in gamma if interior
                ok_idx = np.nonzero(ok)[0]
                best_k = ok_idx[int(np.argmin(L_cand[ok_idx]))]
                I_opt, g_opt = float(I_cand[best_k]), float(g_cand[best_k])
                V_opt_rms = float(V_cand[best_k]) / sqrt(2)
            else:
                # Point slightly outside our model's voltage limit: pick feasible point with closest torque
                feas = V_pk_g <= v_pk_max
                if feas.any():
                    err = np.where(feas, np.abs(T_shaft_g - T_target), np.inf)
                    bi, bj = np.unravel_index(int(np.argmin(err)), err.shape)
                    I_opt, g_opt = float(Ig[bi]), float(Gg[bj])
                    V_opt_rms = float(V_pk_g[bi, bj]) / sqrt(2)
                else:
                    best_k = int(np.argmin(V_cand))
                    I_opt, g_opt = float(I_cand[best_k]), float(g_cand[best_k])
                    V_opt_rms = float(V_cand[best_k]) / sqrt(2)
                clamped = True
        else:
            feas = V_pk_g <= v_pk_max
            err = np.where(feas, np.abs(T_shaft_g - T_target), np.inf) if feas.any() else np.abs(T_shaft_g - T_target)
            bi, bj = np.unravel_index(int(np.argmin(err)), err.shape)
            I_opt, g_opt = float(Ig[bi]), float(Gg[bj])
            V_opt_rms = float(V_pk_g[bi, bj]) / sqrt(2)
            clamped = True

        L_opt = model.losses_at(I_opt, g_opt, rpm, Tw, fmag=fmag, fced=fced)
        T_em_opt, ld_opt, lq_opt = model.eval_fields(I_opt, g_opt)
        T_sh_opt = float(T_em_opt - (L_opt["fe_rotor"] + L_opt["magnets"] + L_opt["mech"]) / w)
        id_o, iq_o = -I_opt * sin(radians(g_opt)), I_opt * cos(radians(g_opt))
        V_opt_rms = float(np.hypot(R * id_o - we * lq_opt, R * iq_o + we * ld_opt)) / sqrt(2)
        opt_rows.append(dict(
            idx=idx, rpm=rpm, torque_Nm=T_target, T_shaft_model=T_sh_opt,
            I_rms=I_opt / sqrt(2), I_meas_rms=I_meas_rms, gamma_deg=g_opt,
            V_rms=V_opt_rms, clamped=clamped, temp_C=Tw,
            mech_W=P_mech, ac_W=P_ac, meas_loss_W=P_loss_meas,
            **{k: float(v) for k, v in L_opt.items()}
        ))

        # ---- (b) Measured current itself, angle from torque & voltage feasibility ----
        gs_fine = np.linspace(0.0, 90.0, 901)              # 0.1 deg resolution
        I_vec = np.full_like(gs_fine, min(I_meas_pk, float(model.Is[-1])))
        Tem_m, ld_m, lq_m = model.eval_fields(I_vec, gs_fine)
        fe_t_m, fe_y_m, fe_r_m = model.eval_iron(I_vec, gs_fine, hz)
        mag_m = np.maximum(fmag(I_vec, gs_fine, grid=False), 0.0)
        Tsh_m = Tem_m - (fe_r_m + mag_m + mech) / w
        id_m = -I_meas_pk * np.sin(np.radians(gs_fine))
        iq_m = I_meas_pk * np.cos(np.radians(gs_fine))
        V_m_rms = np.hypot(R * id_m - we * lq_m, R * iq_m + we * ld_m) / sqrt(2)

        # Find all roots where Tsh_m crosses T_target
        diff = Tsh_m - T_target
        crossings = np.nonzero((diff[:-1] <= 0) & (diff[1:] > 0) | (diff[:-1] >= 0) & (diff[1:] < 0))[0]
        roots = []
        for c in crossings:
            frac = (T_target - Tsh_m[c]) / (Tsh_m[c + 1] - Tsh_m[c])
            g_r = float(gs_fine[c] + frac * (gs_fine[c + 1] - gs_fine[c]))
            v_r = float(V_m_rms[c] + frac * (V_m_rms[c + 1] - V_m_rms[c]))
            L_r = model.losses_at(I_meas_pk, g_r, rpm, Tw, fmag=fmag, fced=fced)
            roots.append((g_r, v_r, L_r))

        feas_roots = [rt for rt in roots if rt[1] <= v_rms_max * (1.0 + 1e-4)]
        if len(feas_roots) == 1:
            g_m, V_m, L_m = feas_roots[0]
            branch = "unique_voltage"
        elif len(feas_roots) >= 2:
            # Both angles below voltage limit: pick lower-loss angle (almost always the larger/weakening angle)
            g_m, V_m, L_m = min(feas_roots, key=lambda rt: rt[2]["base"])
            branch = "two_feasible_minloss"
        elif len(roots) >= 1:
            # Torque reachable at I_meas, but even the higher angle slightly exceeds 225 V -> pick lowest voltage root
            g_m, V_m, L_m = min(roots, key=lambda rt: rt[1])
            branch = "over_voltage"
        else:
            # Model's peak torque at I_meas < T_target -> use angle that maximizes torque inside voltage (or overall peak)
            ok_m = V_m_rms <= v_rms_max * (1.0 + 1e-4)
            k_best = int(np.argmax(np.where(ok_m, Tsh_m, -1e9))) if ok_m.any() else int(np.argmax(Tsh_m))
            g_m = float(gs_fine[k_best])
            V_m = float(V_m_rms[k_best])
            L_m = model.losses_at(I_meas_pk, g_m, rpm, Tw, fmag=fmag, fced=fced)
            branch = "below_torque_peak"

        T_em_ms, _, _ = model.eval_fields(I_meas_pk, g_m)
        T_sh_ms = float(T_em_ms - (L_m["fe_rotor"] + L_m["magnets"] + L_m["mech"]) / w)
        meas_rows.append(dict(
            idx=idx, rpm=rpm, torque_Nm=T_target, T_shaft_model=T_sh_ms,
            I_rms=I_meas_rms, I_meas_rms=I_meas_rms, gamma_deg=g_m,
            V_rms=V_m, branch=branch, temp_C=Tw,
            mech_W=P_mech, ac_W=P_ac, meas_loss_W=P_loss_meas,
            **{k: float(v) for k, v in L_m.items()}
        ))

    return opt_rows, meas_rows


# --------------------------------------------------------------------------------------------- Step 4: statistics & bins
def summarize(res_rows, use_pwm=True):
    key = "total" if use_pwm else "base"
    meas = np.array([r["meas_loss_W"] for r in res_rows])
    ours = np.array([r[key] for r in res_rows])
    pm = np.array([r["mech_W"] for r in res_rows])
    eff_m = 100.0 * pm / (pm + meas)
    eff_o = 100.0 * pm / (pm + ours)

    dW = ours - meas
    dpct = 100.0 * (ours / meas - 1.0)
    deff = eff_o - eff_m
    dI = np.array([r["I_rms"] - r["I_meas_rms"] for r in res_rows])
    dI_pct = 100.0 * dI / np.array([r["I_meas_rms"] for r in res_rows])

    def stats(x):
        q25, q50, q75 = np.percentile(x, [25, 50, 75])
        return dict(n=int(len(x)), mean=float(np.mean(x)), std=float(np.std(x)),
                    median=float(q50), q25=float(q25), q75=float(q75), iqr=float(q75 - q25),
                    mae=float(np.mean(np.abs(x))), rmse=float(np.sqrt(np.mean(x ** 2))))

    return dict(loss_W=stats(dW), loss_pct=stats(dpct), eff_pts=stats(deff),
                I_A=stats(dI), I_pct=stats(dI_pct),
                mean_meas_W=float(np.mean(meas)), mean_ours_W=float(np.mean(ours)),
                mean_meas_eff=float(np.mean(eff_m)), mean_ours_eff=float(np.mean(eff_o)))


def region_breakdown(res_rows, use_pwm=True):
    regs = {
        "all": res_rows,
        "light_le_40Nm": [r for r in res_rows if r["torque_Nm"] <= 40.0],
        "mid_40_200Nm": [r for r in res_rows if 40.0 < r["torque_Nm"] <= 200.0],
        "heavy_gt_200Nm": [r for r in res_rows if r["torque_Nm"] > 200.0],
        "hard_gt_100Nm": [r for r in res_rows if r["torque_Nm"] > 100.0],
        "fw_gt_2300rpm": [r for r in res_rows if r["rpm"] > 2300.0],
        "base_le_2300rpm": [r for r in res_rows if r["rpm"] <= 2300.0],
    }
    return {k: summarize(v, use_pwm=use_pwm) for k, v in regs.items()}


def speed_torque_table(res_rows, use_pwm=True):
    key = "total" if use_pwm else "base"
    s_bins = [(0, 1000, "300-1000"), (1000, 2000, "1000-2000"), (2000, 3000, "2000-3000"),
              (3000, 4500, "3000-4500"), (4500, 6500, "4500-6000")]
    t_bins = [(0, 40, "<=40"), (40, 100, "40-100"), (100, 200, "100-200"), (200, 400, ">200")]
    out = []
    for s0, s1, sl in s_bins:
        row = dict(speed_rpm=sl, cells={})
        for t0, t1, tl in t_bins:
            sub = [r for r in res_rows if s0 < r["rpm"] <= s1 and t0 < r["torque_Nm"] <= t1]
            if not sub:
                row["cells"][tl] = None
            else:
                dW = np.array([r[key] - r["meas_loss_W"] for r in sub])
                dp = np.array([100.0 * (r[key] / r["meas_loss_W"] - 1.0) for r in sub])
                pm = np.array([r["mech_W"] for r in sub])
                de = 100.0 * pm / (pm + np.array([r[key] for r in sub])) - \
                     100.0 * pm / (pm + np.array([r["meas_loss_W"] for r in sub]))
                row["cells"][tl] = dict(n=len(sub), mean_dW=float(dW.mean()), mean_dpct=float(dp.mean()),
                                        mean_deff=float(de.mean()))
        out.append(row)
    return out


# --------------------------------------------------------------------------------------------- Step 5: residual analysis
def residual_regressions(res_rows, use_pwm=False):
    """Per nominal speed: fit (measured_loss - ours_loss) = c0 + c_I * I_meas^2 + c_T * torque."""
    key = "total" if use_pwm else "base"
    # Cluster rows by nominal speed (within 60 rpm of rounded 100 rpm)
    groups = {}
    for r in res_rows:
        sp = int(round(r["rpm"] / 100.0) * 100)
        groups.setdefault(sp, []).append(r)

    fits = []
    for sp in sorted(groups):
        sub = groups[sp]
        if len(sub) < 5:
            continue
        y = np.array([r["meas_loss_W"] - r[key] for r in sub])
        I2 = np.array([r["I_meas_rms"] ** 2 for r in sub])
        T = np.array([r["torque_Nm"] for r in sub])
        X = np.column_stack([np.ones_like(y), I2, T])
        beta, _, _, _ = np.linalg.lstsq(X, y, rcond=None)
        pred = X @ beta
        resid = y - pred
        r2 = 1.0 - float(np.sum(resid ** 2) / max(np.sum((y - y.mean()) ** 2), 1e-9))
        # Also fit intercept + T only and intercept + I2 only to check collinearity
        b_T, *_ = np.linalg.lstsq(np.column_stack([np.ones_like(y), T]), y, rcond=None)
        fits.append(dict(
            speed_rpm=sp, n=len(sub),
            c0_W=float(beta[0]), c_I2_ohm=float(beta[1]), c_T_W_per_Nm=float(beta[2]),
            c_T_pct_of_Pmech=float(100.0 * beta[2] / (sp * 2 * pi / 60.0)),
            rmse_W=float(np.sqrt(np.mean(resid ** 2))), r2=r2,
            c0_Tonly_W=float(b_T[0]), cT_Tonly_W_per_Nm=float(b_T[1]),
            mean_resid_W=float(y.mean()),
            min_T=float(T.min()), max_T=float(T.max()),
        ))
    return fits


# --------------------------------------------------------------------------------------------- Step 6: table scatter
def table_scatter(rows):
    """Estimate the measured table's own noise floor (how far neighbouring points stray from a smooth surface)."""
    # 1. Along each nominal speed slice: leave-one-out linear interpolation from immediate torque neighbours
    groups = {}
    for r in rows:
        sp = int(round(r["speed_rpm"] / 100.0) * 100)
        groups.setdefault(sp, []).append(r)

    dW_1d, deff_1d = [], []
    for sp, sub in groups.items():
        sub = sorted(sub, key=lambda x: x["torque_Nm"])
        if len(sub) < 3:
            continue
        for k in range(1, len(sub) - 1):
            a, b, c = sub[k - 1], sub[k], sub[k + 1]
            # Only interior points with modest torque gap (< 35 Nm) and nearly identical speed (< 30 rpm)
            if abs(a["speed_rpm"] - b["speed_rpm"]) > 30 or abs(c["speed_rpm"] - b["speed_rpm"]) > 30:
                continue
            dt = c["torque_Nm"] - a["torque_Nm"]
            if dt <= 1e-3 or dt > 50.0:
                continue
            w = (b["torque_Nm"] - a["torque_Nm"]) / dt
            la, lb, lc = a["ac_power_W"] - a["mech_power_W"], b["ac_power_W"] - b["mech_power_W"], c["ac_power_W"] - c["mech_power_W"]
            ea = 100.0 * a["mech_power_W"] / a["ac_power_W"]
            eb = 100.0 * b["mech_power_W"] / b["ac_power_W"]
            ec = 100.0 * c["mech_power_W"] / c["ac_power_W"]
            # Scale factor sqrt(1 + w^2 + (1-w)^2) converts interpolation residual to single-point noise sigma
            scale = sqrt(1.0 + w ** 2 + (1.0 - w) ** 2)
            dW_1d.append(abs(lb - ((1 - w) * la + w * lc)) / scale)
            deff_1d.append(abs(eb - ((1 - w) * ea + w * ec)) / scale)

    # 2. 2D local quadratic surface: leave-one-out fit on 12 nearest neighbours in normalized (rpm, torque)
    rpm = np.array([r["speed_rpm"] for r in rows], float)
    trq = np.array([r["torque_Nm"] for r in rows], float)
    loss = np.array([r["ac_power_W"] - r["mech_power_W"] for r in rows], float)
    eff = np.array([100.0 * r["mech_power_W"] / r["ac_power_W"] for r in rows], float)
    xn, yn = rpm / 6000.0, trq / 380.0
    dW_2d, deff_2d = [], []
    for i in range(len(rows)):
        dist = np.hypot(xn - xn[i], yn - yn[i])
        nn = np.argsort(dist)[1:13]
        dx, dy = xn[nn] - xn[i], yn[nn] - yn[i]
        A = np.column_stack([np.ones(len(nn)), dx, dy, dx ** 2, dx * dy, dy ** 2])
        wt = 1.0 / np.maximum(dist[nn], 0.02)
        bL, *_ = np.linalg.lstsq(A * wt[:, None], loss[nn] * wt, rcond=None)
        bE, *_ = np.linalg.lstsq(A * wt[:, None], eff[nn] * wt, rcond=None)
        dW_2d.append(abs(loss[i] - bL[0]))
        deff_2d.append(abs(eff[i] - bE[0]))

    def s(v):
        v = np.asarray(v)
        return dict(n=int(len(v)), median=float(np.median(v)), iqr=float(np.percentile(v, 75) - np.percentile(v, 25)),
                    rms=float(np.sqrt(np.mean(v ** 2))), p90=float(np.percentile(v, 90)))

    return dict(along_speed_1d_W=s(dW_1d), along_speed_1d_eff_pts=s(deff_1d),
                local_2d_W=s(dW_2d), local_2d_eff_pts=s(deff_2d))


# ---------------------------------------------------------------------------------------------------- plot & JSON output
def make_plot(opt_rows, meas_rows):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import TwoSlopeNorm
    from matplotlib.tri import Triangulation, TriAnalyzer

    rpm = np.array([r["rpm"] for r in opt_rows])
    trq = np.array([r["torque_Nm"] for r in opt_rows])
    eff_m = np.array([100.0 * r["mech_W"] / r["ac_W"] for r in opt_rows])
    eff_o = np.array([100.0 * r["mech_W"] / (r["mech_W"] + r["total"]) for r in opt_rows])
    diff_e = eff_o - eff_m

    # Build clean triangulation masking long skinny exterior triangles
    tri = Triangulation(rpm / 6000.0, trq / 400.0)
    mask = TriAnalyzer(tri).get_flat_tri_mask(min_circle_ratio=0.04)
    # Also mask triangles with overly long edges in normalized space
    pts = np.column_stack([rpm / 6000.0, trq / 400.0])
    t_pts = pts[tri.triangles]
    e0 = np.hypot(*(t_pts[:, 1] - t_pts[:, 0]).T)
    e1 = np.hypot(*(t_pts[:, 2] - t_pts[:, 1]).T)
    e2 = np.hypot(*(t_pts[:, 0] - t_pts[:, 2]).T)
    mask = mask | (np.maximum.reduce([e0, e1, e2]) > 0.22)
    tri_plot = Triangulation(rpm, trq, tri.triangles, mask=mask)

    fig = plt.figure(figsize=(15.5, 9.2), dpi=150)
    gs = fig.add_gridspec(2, 12, height_ratios=[1.15, 1.0], hspace=0.34, wspace=0.55)
    levels_eff = [65, 70, 75, 80, 82, 84, 86, 88, 90, 91, 92, 93, 94, 95, 96, 97]
    levels_diff = [-4, -2, -1, 0, 1, 2, 3, 4, 5, 6, 8, 10, 12]
    diff_norm = TwoSlopeNorm(vmin=-4.0, vcenter=0.0, vmax=12.0)

    # Row 1: 3 efficiency maps
    for idx_p, (title, vals, levs, cmap, fmt, clab) in enumerate([
        ("Measured efficiency (ORNL Table B-1)", eff_m, levels_eff, "viridis", "%.0f", "Efficiency (%)"),
        ("Ours (opt. current, incl. ripple)", eff_o, levels_eff, "viridis", "%.0f", "Efficiency (%)"),
        ("Difference: ours - measured (pts)", diff_e, levels_diff, "RdBu_r", "%+.0f", "Delta eff (pts)"),
    ]):
        ax = fig.add_subplot(gs[0, idx_p * 4:(idx_p + 1) * 4])
        if idx_p < 2:
            cf = ax.tricontourf(tri_plot, vals, levels=levs, cmap=cmap, extend="both")
            cs = ax.tricontour(tri_plot, vals, levels=[75, 80, 85, 88, 90, 92, 93, 94, 95, 96],
                               colors="k", linewidths=0.65, alpha=0.75)
        else:
            cf = ax.tricontourf(tri_plot, vals, levels=levs, cmap=cmap, norm=diff_norm, extend="both")
            cs = ax.tricontour(tri_plot, vals, levels=[-2, 0, 2, 4, 6, 8, 10], colors="k", linewidths=0.65, alpha=0.75)
        ax.clabel(cs, inline=True, fontsize=7.5, fmt=fmt)
        ax.scatter(rpm, trq, s=3.5, c="k", alpha=0.22, linewidths=0)
        ax.set_title(title, fontsize=10.5, pad=6)
        ax.set_xlabel("Speed (rpm)", fontsize=9)
        if idx_p == 0:
            ax.set_ylabel("Shaft torque (Nm)", fontsize=9)
        ax.set_xlim(200, 6150)
        ax.set_ylim(0, 395)
        ax.grid(alpha=0.25, linewidth=0.5)
        cb = fig.colorbar(cf, ax=ax, pad=0.02, aspect=24)
        cb.ax.tick_params(labelsize=8)
        cb.set_label(clab, fontsize=8.5)

    # Row 2: 4 loss-vs-speed slices at 20, 50, 100, 200 Nm
    t_slices = [20.0, 50.0, 100.0, 200.0]
    t_tols = [4.0, 5.0, 6.0, 10.0]
    # Also load Table 3.7 no-load rotor loss for the 20 Nm panel as context
    t37 = TABLE_37
    t37_rpm = np.array([x["motor_shaft_speed_rpm"] for x in t37])
    t37_w = np.array([x["motor_rotor_losses_W"] for x in t37])

    for k, (target, tol) in enumerate(zip(t_slices, t_tols)):
        ax = fig.add_subplot(gs[1, k * 3:(k + 1) * 3])
        # Pick the closest torque point within tol at each nominal speed
        by_sp = {}
        for r_o, r_m in zip(opt_rows, meas_rows):
            if abs(r_o["torque_Nm"] - target) <= tol:
                sp = int(round(r_o["rpm"] / 100.0) * 100)
                if sp not in by_sp or abs(r_o["torque_Nm"] - target) < abs(by_sp[sp][0]["torque_Nm"] - target):
                    by_sp[sp] = (r_o, r_m)
        sps = sorted(by_sp)
        x = np.array([by_sp[s][0]["rpm"] for s in sps])
        ym = np.array([by_sp[s][0]["meas_loss_W"] for s in sps])
        yo_tot = np.array([by_sp[s][0]["total"] for s in sps])
        yo_base = np.array([by_sp[s][0]["base"] for s in sps])
        y_measI = np.array([by_sp[s][1]["total"] for s in sps])
        y_cu = np.array([by_sp[s][0]["cu_dc"] + by_sp[s][0]["cu_eddy"] for s in sps])
        y_fe = np.array([by_sp[s][0]["fe_teeth"] + by_sp[s][0]["fe_yoke"] + by_sp[s][0]["fe_rotor"] for s in sps])

        ax.plot(x, ym, "ko-", ms=3.5, lw=1.6, label="Measured (Table B-1)")
        ax.plot(x, yo_tot, "s-", color="#1f77b4", ms=3.2, lw=1.4, label="Ours (opt I, ripple)")
        ax.plot(x, y_measI, "^--", color="#d62728", ms=3.0, lw=1.1, alpha=0.85, label="Ours (meas I, ripple)")
        ax.plot(x, y_cu, ":", color="#ff7f0e", lw=1.1, label="Ours copper")
        ax.plot(x, y_fe, "-.", color="#2ca02c", lw=1.1, label="Ours iron")
        if k == 0:
            ax.plot(t37_rpm, t37_w, "x:", color="gray", ms=4, lw=1.0, label="No-load rotor (T 3.7)")
        ax.set_title(f"{target:.0f} Nm (±{tol:.0f} Nm)", fontsize=10, pad=5)
        ax.set_xlabel("Speed (rpm)", fontsize=8.5)
        if k == 0:
            ax.set_ylabel("Total motor loss (W)", fontsize=9)
        ax.grid(alpha=0.25, linewidth=0.5)
        ax.tick_params(labelsize=8)
        if k == 0:
            ax.legend(fontsize=6.8, loc="upper left", framealpha=0.88)
        elif k == 3:
            ax.legend(fontsize=6.8, loc="upper left", framealpha=0.88)

    fig.suptitle("2004 Toyota Prius traction motor: our solver & loss rules vs ORNL/TM-2006/423 (428 measured points)",
                 fontsize=12, y=0.98)
    fig.subplots_adjust(left=0.055, right=0.975, top=0.91, bottom=0.07)
    OUT_PNG.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT_PNG, dpi=150)
    plt.close(fig)


def ripple_check():
    """The ripple's loss against the one measurement of it alone: KIT fed a 60 kW car motor from an inverter of two levels and from one of seven
    at the same point (300 V, 8 kHz, 3500 rpm, 192.5 Nm): 81 W between them. Its ripple's volts follow from its power; our motor gets the same volts
    at the point of its own plane where a phase links as much flux. Another motor: a check of the size."""
    U, rpm, Nm, copper, hz, measured = 300.0, 3500.0, 192.5, 2957.0, 8000.0, 81.0          # Rollbuehler et al., ICPE 2019: sec. V, fig. 10
    d = RP.plane("ours", RP.SOLVED)
    cost = RP.Cost(d["hz"], hz, EL.fit()["a"])
    i, j = int(np.argmin(abs(d["I"] - 200.0))), int(np.argmin(abs(d["gamma"] - 42.0)))      # 0.14 Wb a phase, as theirs
    out = []
    for V1 in (100.0, 112.0):                                                            # what its power and copper loss leave open
        V = float(RP.ripple(U, V1))
        q = cost(d["answer"][i, j], V, V1 * sqrt(2) / U)
        out.append((V, float(sum(q[k] for k in RP.PLACES))))
    ours, V = float(np.mean([w for _, w in out])), float(np.mean([v for v, _ in out]))
    return entry(
        "ripple_kit", "Eviricinin dalgası ne yakar: başka bir araba motorunda ölçülen", "What the inverter's ripple burns: measured on another car motor",
        ours, measured, "W", 100.0 * (ours / measured - 1.0), "published measurement",
        "Rollbühler et al., KIT, ICPE 2019, pp. 1239-1245: two-level against seven-level supply, 300 V, 8 kHz, 3500 rpm, 192.5 Nm",
        f"60 kW'lık bir motoru aynı noktada bir sıradan, bir de neredeyse sinüs veren eviriciyle beslemişler: aradaki fark. Bizimki, aynı büyüklükte dalga (yaklaşık {V:.0f} V) "
        "bizim motorda ne yakardı, onun hesabı. Motor başka olduğu için yalnız büyüklüğün sağlaması",
        f"A 60 kW motor fed at the same point by an ordinary inverter and by one that makes nearly a sine: the difference between them. Ours is what a ripple of the same size (about {V:.0f} V) "
        "would burn in our motor. Another motor, so it checks the size only",
        ripple_V=[v for v, _ in out], ours_W=[w for _, w in out], at=dict(I_rms=float(d["I"][i]), gamma_deg=float(d["gamma"][j])))


def write_json(opt_rows, meas_rows, cat_opt_rows, reg_opt_pwm, reg_opt_nopwm, reg_meas_pwm, reg_cat_pwm,
               st_tab, reg_fits, reg_fits_clean, scatter, proof, left):
    tr = lambda x, n=1: f"{x:.{n}f}".replace(".", ",")
    src = "ORNL/TM-2006/423 (2006), Table B-1, pp. 70-85; Table 2.8 of ORNL/TM-2007/190"
    whole, light, heavy, hard, fast = (reg_opt_pwm[k] for k in ("all", "light_le_40Nm", "heavy_gt_200Nm", "hard_gt_100Nm", "fw_gt_2300rpm"))
    hard_mI = reg_meas_pwm["hard_gt_100Nm"]
    off = lambda q: 100.0 * (q["mean_ours_W"] / q["mean_meas_W"] - 1.0)          # of the mean loss, as the two numbers on the screen show it
    pts = lambda q: q["eff_pts"]["mean"]
    rest_Nm = left["up_to_3900_rpm_Nm"][1]
    I_ours, I_meas = (float(np.mean([r[k] for r in opt_rows])) for k in ("I_rms", "I_meas_rms"))
    I_hard = 100.0 * (np.mean([r["I_rms"] for r in opt_rows if r["torque_Nm"] > 100.0]) / np.mean([r["I_meas_rms"] for r in opt_rows if r["torque_Nm"] > 100.0]) - 1.0)

    c_all = entry(
        "prius_map_loss", "2004 Prius motoru, ölçülen bütün noktalar: ortalama kayıp", "The 2004 Prius motor, every measured point: mean loss",
        whole["mean_ours_W"], whole["mean_meas_W"], "W", off(whole), "published measurement", src,
        f"428 noktada kaybı az, verimi ortalama {tr(pts(whole))} puan fazla buluyoruz: ağır yükte (200 Nm'nin üstü) {tr(pts(heavy))}, hafif yükte (40 Nm'ye kadar) "
        f"{tr(pts(light))} puan. Testin akımıyla hesaplayınca hafif yükte eksik kalan, dakikada 3.900 tura kadar her hızda hemen hemen aynı: {tr(rest_Nm)} Nm'lik bir "
        f"sürtünme. Sacın kaybı olamaz: aynı motor akımsız dönerken ölçülen demir kaybı orada 0,6 Nm'yi geçmiyor. Yağ, kaplin ya da ölçü aletinin sıfırı olabilir; hangisi olduğunu bilmiyoruz, hesabı ona uydurmadık",
        f"Over 428 points we find too little loss, and efficiency {pts(whole):.1f} points too high on average: {pts(heavy):.1f} at heavy load (above 200 Nm), "
        f"{pts(light):.1f} at light load (up to 40 Nm). With the test's own current, what is missing at light load is nearly the same at every speed up to 3,900 rpm: a drag of "
        f"{rest_Nm:.1f} Nm. It cannot be the sheets: the iron loss measured on the same motor turning without current stays under 0.6 Nm there. It may be the oil, the coupling or the instrument's zero; we do not know which, and nothing was adjusted to it",
        left_at_light_load=left, switching_Hz=SWITCHING_HZ,
        with_pwm=whole, without_pwm=reg_opt_nopwm["all"], with_measured_current=reg_meas_pwm["all"], catalogue_magnets_1_0=reg_cat_pwm["all"],
        regions=reg_opt_pwm, regions_measured_current=reg_meas_pwm, speed_torque_table=st_tab, table_scatter=scatter, angle_proof=proof,
    )
    c_hard = entry(
        "prius_map_heavy", "Aynı motor, 100 Nm'nin üstünde: ortalama kayıp", "The same motor above 100 Nm: mean loss",
        hard["mean_ours_W"], hard["mean_meas_W"], "W", off(hard), "published measurement", src,
        f"Kaybın çoğu burada bakırda. Farkın çoğu akımdan: testte aynı tork için bizden %{tr(-100.0 * I_hard / (100.0 + I_hard), 0)} fazla akım gerekmiş. O akımla "
        f"hesaplayınca fark %{tr(abs(off(hard_mI)))} kalıyor",
        f"Here most of the loss is in the copper, and most of the difference is the current's: for the same torque the test needed {-100.0 * I_hard / (100.0 + I_hard):.0f} % more "
        f"than we do. Computed with its current the difference is {abs(off(hard_mI)):.1f} %",
        with_pwm=hard, with_measured_current=hard_mI, heavy_gt_200Nm=heavy,
    )
    c_cur = entry(
        "prius_map_current", "Aynı motor: aynı tork için akım", "The same motor: the current for the same torque",
        I_ours, I_meas, "A", 100.0 * (I_ours / I_meas - 1.0), "published measurement", src,
        f"Biz her noktada en az kayıplı akımı seçiyoruz; testte de tork başına en az akım aranmış (s. 43). Mıknatısların sıcaklığı yazılmamış, biz 25 °C saydık: ısınan "
        f"mıknatıs aynı tork için daha çok akım ister. Yüksek hızda fark %{tr(-fast['I_pct']['mean'], 0)}",
        f"We take the current of least loss at every point; the test too looked for the least current for each torque (p. 43). The magnets' temperature is not given and we "
        f"took 25 °C: a warm magnet asks for more current for the same torque. At high speed the difference is {-fast['I_pct']['mean']:.0f} %",
        by_region={k: dict(I_A=v["I_A"], I_pct=v["I_pct"]) for k, v in reg_opt_pwm.items()},
        catalogue_magnets_1_0=dict(I_A=reg_cat_pwm["all"]["I_A"], I_pct=reg_cat_pwm["all"]["I_pct"]),
    )

    c_kit = ripple_check()

    map_data = dict(
        rpm=[r["rpm"] for r in opt_rows],
        torque_Nm=[r["torque_Nm"] for r in opt_rows],
        measured_W=[r["meas_loss_W"] for r in opt_rows],
        ours_W=[r["total"] for r in opt_rows],
        measured_eff=[100.0 * r["mech_W"] / r["ac_W"] for r in opt_rows],
        ours_eff=[100.0 * r["mech_W"] / (r["mech_W"] + r["total"]) for r in opt_rows],
    )

    assumptions = dict(
        tr=["Verim tablosuna göre hiçbir şey ayarlanmadı. Mıknatısın gücü, boşta ölçülen gerilimden alındı (katalogdaki değerin %86'sı); sargının direnci raporun ölçtüğü 0,069 Ω",
            "Sacın cinsi raporda yok: M270-35A sayıldı. Zımbalama ve sıkma payı 1,3, kendi motorumuzdaki gibi; aynı motorun akımsız dönüşünde demir kaybını %17 az buluyordu",
            "Rulmanların ölçüsü raporda yok: iki 6208 sayıldı. Motorun içindeki yağın çalkalanması hesapta yok",
            f"Akımın kendisi saf sinüs; eviricinin dalgasının yaktığı ayrıca hesaplandı: {V_DC_NOM:.0f} V, {SWITCHING_HZ / 1e3:.0f} kHz (frekans varsayım, raporda yok; 2,5 ya da 10 kHz olsa hafif yükteki fark en çok 0,4 puan oynar)",
            "Tablonun kendisi de pürüzsüz değil: komşu noktalar birbirinden ortanca 0,3-0,4 puan sapıyor"],
        en=["Nothing was adjusted to the efficiency table. The magnets' strength comes from the voltage measured at no load (86 % of the catalogue's); the winding's resistance is the report's own 0.069 ohm",
            "The report does not name the sheet: taken as M270-35A. The factor for punching and shrinking is 1.3 as in our own motor; turning without current it left the same motor's iron loss 17 % too low",
            "The report gives no bearing sizes: taken as two 6208. The oil stirred inside the motor is not computed",
            f"The current itself is a pure sine; what the inverter's ripple burns is computed beside it: {V_DC_NOM:.0f} V, {SWITCHING_HZ / 1e3:.0f} kHz (the frequency is assumed, the report does not give it; at 2.5 or 10 kHz the difference at light load moves by 0.4 points at most)",
            "The table itself is not smooth: neighbouring points differ by 0.3 to 0.4 points at the median"],
    )

    dump(OUT_JSON, dict(
        title=dict(tr="Verim haritası ne kadar doğru?", en="How right is the efficiency map?"),
        what=dict(tr="2004 Toyota Prius motorunun 428 ölçüm noktasına karşı bizim çözücümüz ve kayıp kurallarımız",
                  en="Our solver and loss rules against all 428 measured points of the 2004 Toyota Prius motor"),
        kinds=dict(value="computed", reference="see reference_kind"),
        assumptions=assumptions,
        checks=[c_all, c_hard, c_cur, c_kit],
        residual_regressions=reg_fits,
        residual_regressions_clean_measI=reg_fits_clean,
        map=map_data,
    ))


# ---------------------------------------------------------------------------------------------------------------- main
def main():
    t0 = time.time()
    recompute = "--recompute" in sys.argv
    data = load_or_solve(recompute=recompute)
    rows = TABLE_B1
    assert len(rows) == 428

    # Verify 0 A 6000 rpm iron loss matches run_map.check_iron() (380.523 W and 526.114 W)
    f6000 = 6000.0 * P2 / 60.0
    t_cal = data["iron"][0, 0].sum(0)
    t_cat = data["cat_iron"][0, 0].sum(0)
    fe0_cal = EL.BUILD * (t_cal[0] * f6000 + t_cal[1] * f6000 ** 2 + t_cal[2] * f6000 ** 1.5)
    fe0_cat = EL.BUILD * (t_cat[0] * f6000 + t_cat[1] * f6000 ** 2 + t_cat[2] * f6000 ** 1.5)
    print(f"Sanity 0 A 6000 rpm iron: cal={fe0_cal:.3f} W (ref 380.523), cat={fe0_cat:.3f} W (ref 526.114)")
    print(f"Max |T - Tdq| on grid: cal={np.abs(data['T'] - data['Tdq']).max():.3f} Nm, cat={np.abs(data['cat_T'] - data['cat_Tdq']).max():.3f} Nm")

    m_cal = PriusModel(data, prefix="")
    m_cat = PriusModel(data, prefix="cat_")

    opt_rows, meas_rows = evaluate_table(m_cal, rows)
    cat_opt_rows, cat_meas_rows = evaluate_table(m_cat, rows)
    for fs in (2500.0, 10000.0, SWITCHING_HZ):
        add_ripple(m_cal, opt_rows, False, fs), add_ripple(m_cal, meas_rows, True, fs)
        light = [np.mean([100 * r["mech_W"] / (r["mech_W"] + r["total"]) - 100 * r["mech_W"] / r["ac_W"] for r in q if r["torque_Nm"] <= 40]) for q in (opt_rows, meas_rows)]
        print(f"switching at {fs:.0f} Hz: up to 40 Nm {light[0]:+.2f} points with our current, {light[1]:+.2f} with the measured")
    add_ripple(m_cal, cat_opt_rows), add_ripple(m_cal, cat_meas_rows, True)
    # what is left at light load with the measured current, as a torque: the same at every speed up to 3,800 rpm
    rest = [(r["rpm"], (r["meas_loss_W"] - r["total"]) / (r["rpm"] * pi / 30)) for r in meas_rows if r["torque_Nm"] <= 30.0]
    by_speed = {n: float(np.median([t for k, t in rest if round(k / 100) == round(n / 100)])) for n in sorted({round(k / 100) * 100 for k, _ in rest})}
    slow = np.array([v for n, v in by_speed.items() if n <= 3900])
    fast_rest = np.array([v for n, v in by_speed.items() if n > 3900])
    left = dict(by_speed_Nm=by_speed, up_to_3900_rpm_Nm=[float(np.percentile(slow, 10)), float(np.median(slow)), float(np.percentile(slow, 90))], above_Nm=[float(fast_rest.min()), float(fast_rest.max())])
    print("left at light load, as a torque:", {k: round(v, 2) for k, v in by_speed.items()}, "median to 3900 rpm %.2f Nm" % np.median(slow))

    reg_opt_pwm = region_breakdown(opt_rows, use_pwm=True)
    reg_opt_nopwm = region_breakdown(opt_rows, use_pwm=False)
    reg_meas_pwm = region_breakdown(meas_rows, use_pwm=True)
    reg_meas_nopwm = region_breakdown(meas_rows, use_pwm=False)
    reg_cat_pwm = region_breakdown(cat_opt_rows, use_pwm=True)
    reg_cat_meas_pwm = region_breakdown(cat_meas_rows, use_pwm=True)

    st_tab = speed_torque_table(opt_rows, use_pwm=True)
    reg_fits_nopwm = residual_regressions(opt_rows, use_pwm=False)
    reg_fits_measI = residual_regressions(meas_rows, use_pwm=False)
    clean_meas = [r for r in meas_rows if r["cu_dc"] <= r["meas_loss_W"] + 500.0]
    reg_fits_clean = residual_regressions(clean_meas, use_pwm=False)
    scatter = table_scatter(rows)

    proof = dict(
        locked_128_Nm=float(data["proof_locked_Nm"]),
        sine_same_th_Nm=float(data["proof_sine_Nm"]),
        curves_peak_Nm=float(data["proof_curves_peak_Nm"]),
        curves_beta_deg=float(data["proof_curves_beta_deg"]),
        sine_peak_Nm=float(data["proof_sine_peak_Nm"]),
        sine_gamma_deg=float(data["proof_sine_gamma_deg"]),
    )

    # Print comprehensive report to stdout
    print("\n=== STEP 2: COPPER STRAND EDDY SIZE (428 pts, opt current) ===")
    ced = np.array([r["cu_eddy"] for r in opt_rows])
    ctot = np.array([r["total"] for r in opt_rows])
    print(f"cu_eddy: median={np.median(ced):.2f} W, mean={ced.mean():.2f} W, max={ced.max():.2f} W "
          f"({100*np.median(ced/ctot):.2f}% median, {100*np.max(ced/ctot):.2f}% max of our total loss)")
    mag_l = np.array([r["magnets"] for r in opt_rows])
    print(f"magnets: median={np.median(mag_l):.2f} W, mean={mag_l.mean():.2f} W, max={mag_l.max():.2f} W")
    clamped_n = sum(1 for r in opt_rows if r["clamped"])
    branches = {}
    for r in meas_rows:
        branches[r["branch"]] = branches.get(r["branch"], 0) + 1
    print(f"Opt voltage-clamped points: {clamped_n}/428; Meas-I branches: {branches}")

    print("\n=== STEP 4: SUMMARY ACROSS VARIANTS (ours - measured) ===")
    for name, reg in [
        ("Opt I, mag=0.8597, ripple", reg_opt_pwm),
        ("Opt I, mag=0.8597, without", reg_opt_nopwm),
        ("Meas I, mag=0.8597, ripple", reg_meas_pwm),
        ("Meas I, mag=0.8597, without", reg_meas_nopwm),
        ("Opt I, mag=1.0000, ripple", reg_cat_pwm),
        ("Meas I, mag=1.0000, ripple", reg_cat_meas_pwm),
    ]:
        s = reg["all"]
        print(f"  {name:28s} | dW mean={s['loss_W']['mean']:+7.1f} med={s['loss_W']['median']:+7.1f} "
              f"IQR=[{s['loss_W']['q25']:+6.0f},{s['loss_W']['q75']:+6.0f}] | "
              f"d% mean={s['loss_pct']['mean']:+5.1f}% med={s['loss_pct']['median']:+5.1f}% "
              f"IQR=[{s['loss_pct']['q25']:+5.1f},{s['loss_pct']['q75']:+5.1f}] | "
              f"deff mean={s['eff_pts']['mean']:+4.2f} med={s['eff_pts']['median']:+4.2f} pts")

    print("\n=== STEP 4: BY REGION (Opt I, mag=0.8597, ripple) ===")
    for k, s in reg_opt_pwm.items():
        print(f"  {k:16s} (n={s['loss_W']['n']:3d}) | dW {s['loss_W']['mean']:+7.1f} (med {s['loss_W']['median']:+7.1f}, "
              f"IQR {s['loss_W']['q25']:+6.0f}..{s['loss_W']['q75']:+6.0f}) | "
              f"d% {s['loss_pct']['mean']:+5.1f}% (med {s['loss_pct']['median']:+5.1f}%, "
              f"IQR {s['loss_pct']['q25']:+5.1f}..{s['loss_pct']['q75']:+5.1f}) | "
              f"deff {s['eff_pts']['mean']:+4.2f} (med {s['eff_pts']['median']:+4.2f}) | "
              f"dI {s['I_pct']['mean']:+5.1f}% ({s['I_A']['mean']:+5.1f} A)")

    print("\n=== STEP 4: BY REGION (Meas I, mag=0.8597, ripple) ===")
    for k, s in reg_meas_pwm.items():
        print(f"  {k:16s} (n={s['loss_W']['n']:3d}) | dW {s['loss_W']['mean']:+7.1f} (med {s['loss_W']['median']:+7.1f}) | "
              f"d% {s['loss_pct']['mean']:+5.1f}% (med {s['loss_pct']['median']:+5.1f}%, "
              f"IQR {s['loss_pct']['q25']:+5.1f}..{s['loss_pct']['q75']:+5.1f}) | "
              f"deff {s['eff_pts']['mean']:+4.2f} (med {s['eff_pts']['median']:+4.2f})")

    print("\n=== STEP 4: SPEED x TORQUE TABLE (mean dW / d% / deff, Opt I ripple) ===")
    for row in st_tab:
        cells = []
        for tl in ("<=40", "40-100", "100-200", ">200"):
            c = row["cells"][tl]
            cells.append("      -       " if c is None else f"{c['mean_dW']:+5.0f}W/{c['mean_dpct']:+4.0f}%/{c['mean_deff']:+4.1f}p")
        print(f"  {row['speed_rpm']:9s} | " + " | ".join(cells))

    print("\n=== STEP 5: PER-SPEED RESIDUAL FIT (measured - ours_noPWM = c0 + c_I2*I^2 + c_T*T) ===")
    print("  [Using Opt I]")
    for f in reg_fits_nopwm:
        print(f"  {f['speed_rpm']:4d} rpm (n={f['n']:2d}): c0={f['c0_W']:+7.1f} W  c_I2={f['c_I2_ohm']:+.4f} ohm "
              f"(dR={f['c_I2_ohm']/3*1e3:+6.1f} mOhm)  c_T={f['c_T_W_per_Nm']:+6.2f} W/Nm ({f['c_T_pct_of_Pmech']:+5.2f}% Pm)  "
              f"R2={f['r2']:.3f}  RMSE={f['rmse_W']:5.1f} W")
    print("  [Using Meas I]")
    for f in reg_fits_measI:
        print(f"  {f['speed_rpm']:4d} rpm (n={f['n']:2d}): c0={f['c0_W']:+7.1f} W  c_I2={f['c_I2_ohm']:+.4f} ohm "
              f"(dR={f['c_I2_ohm']/3*1e3:+6.1f} mOhm)  c_T={f['c_T_W_per_Nm']:+6.2f} W/Nm ({f['c_T_pct_of_Pmech']:+5.2f}% Pm)  "
              f"R2={f['r2']:.3f}  RMSE={f['rmse_W']:5.1f} W")

    print("\n=== STEP 6: TABLE B-1 OWN SCATTER ===")
    for k, v in scatter.items():
        print(f"  {k:24s}: n={v['n']:3d}, med={v['median']:.2f}, IQR={v['iqr']:.2f}, rms={v['rms']:.2f}, p90={v['p90']:.2f}")

    # Hand-check three points: one light (~1500 rpm, ~20 Nm), one hard (~1500 rpm, ~300 Nm or ~900 rpm, ~350 Nm), one fast (~5000-6000 rpm, ~50 Nm)
    print("\n=== HAND-CHECK THREE POINTS (Opt I and Meas I) ===")
    picks = [
        ("LIGHT", min(range(len(opt_rows)), key=lambda i: abs(opt_rows[i]["rpm"] - 1500) + 20 * abs(opt_rows[i]["torque_Nm"] - 20))),
        ("HARD ", min(range(len(opt_rows)), key=lambda i: abs(opt_rows[i]["rpm"] - 1100) + 10 * abs(opt_rows[i]["torque_Nm"] - 300))),
        ("FAST ", min(range(len(opt_rows)), key=lambda i: abs(opt_rows[i]["rpm"] - 5400) + 20 * abs(opt_rows[i]["torque_Nm"] - 50))),
    ]
    for label, idx in picks:
        ro, rm = opt_rows[idx], meas_rows[idx]
        raw = rows[idx]
        print(f"\n  [{label}] row #{idx}: {raw['speed_rpm']} rpm, {raw['torque_Nm']} Nm, Tw={raw['stator_winding_C']} C, "
              f"Vac={raw['ac_V_rms']} V, I_meas={raw['ac_I_rms']} A, P_mech={raw['mech_power_W']} W, P_ac={raw['ac_power_W']} W, "
              f"P_loss_meas={ro['meas_loss_W']:.1f} W (eff={100*raw['mech_power_W']/raw['ac_power_W']:.2f}%)")
        for tag, r in (("  opt I ", ro), ("  meas I", rm)):
            print(f"    {tag}: I={r['I_rms']:.1f} A, gamma={r['gamma_deg']:.1f} deg, V={r['V_rms']:.1f} V | "
                  f"cu_dc={r['cu_dc']:.1f}, cu_ed={r['cu_eddy']:.1f}, fe_t={r['fe_teeth']:.1f}, fe_y={r['fe_yoke']:.1f}, "
                  f"fe_r={r['fe_rotor']:.1f}, mag={r['magnets']:.1f}, mech={r['mech']:.1f} | "
                  f"base={r['base']:.1f} W, pwm={r['pwm']:.1f} W, tot={r['total']:.1f} W "
                  f"(eff={100*r['mech_W']/(r['mech_W']+r['total']):.2f}%)")

    make_plot(opt_rows, meas_rows)
    write_json(opt_rows, meas_rows, cat_opt_rows, reg_opt_pwm, reg_opt_nopwm, reg_meas_pwm, reg_cat_pwm,
               st_tab, reg_fits_nopwm, reg_fits_clean, scatter, proof, left)
    print(f"\nWrote {OUT_JSON} and {OUT_PNG} (elapsed {time.time() - t0:.1f} s)")


if __name__ == "__main__":
    main()
