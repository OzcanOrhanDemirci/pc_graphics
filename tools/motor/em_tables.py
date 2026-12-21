"""Scene "motor": the numbers beside the pictures. Reads the solved states (field.py stores them) and writes

  assets/motor/gen/field.json          one record per raster file: the operating point, torque step by step, flux densities
                                       in bridge, post, tooth and yoke, linkages, currents
  assets/motor/gen/field_tables.json   torque of each pack and of the skewed rotor for every solved point, the flux
                                       linkage maps, no-load voltage, the torque-speed envelope at 800 V and 500 A, losses

Every number belongs to one of four kinds, named in the files' "kind" tables: computed (by our solver), assumed (our
choice, stated), published (someone's data, with the source), given (the machine's dimensions, dims.py).
"""
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

import numpy as np

import dims as D
import em_export as X
import field as F
import lamination as L

STEP = 15.0 / F.STEPS
E = P2 = F.P2
MATERIALS = dict(
    sheet=dict(grade="NO27, thyssenkrupp powercore traction 027-140Y420", thickness_mm=0.27, kind="published",
               source="thyssenkrupp Steel, product information, August 2025: J(H) typical 50 Hz (p. 4), losses (p. 4-5), "
                      "yield strength min 420 / typical 450 MPa, tensile 572 MPa, density 7.60 kg/dm3 (p. 2)",
               url="https://www.thyssenkrupp-steel.com/media/content_1/publikationen/produktinformationen/powercore_no/"
                   "thyssenkrupp_powercore_027-140y420_product_information_steel_en_04-2021.pdf"),
    magnet=dict(grade="NdFeB, N45UH class, sintered", Br_20C_T=F.MAGNET_BR20, alpha_Br_per_K=F.MAGNET_ALPHA, mu_rec=F.MAGNET_MUR,
                temperature_C=D.MAGNET_C, Br_T=round(F.MAGNET_BR, 4), kind="assumed",
                note="typical catalogue values of the class; the machine's own grade is our choice"),
    stacking_factor=dict(value=D.STACK_FACTOR, kind="assumed"))


def peak_amplitude(I):
    return I * sqrt(2)


def ripple(T):
    return 100.0 * float(np.ptp(T)) / max(abs(float(np.mean(T))), 1e-9)


def record(pic, d, name):
    """The entry of one raster file in field.json."""
    I, g = float(d["I"]), float(d["gamma"])
    fl = [pic.flux(u.astype(float)) for u in d["u"]]
    T1, Ts = d["T"], d["Tpack"].mean(0)
    flat = lambda k: [f[k] for f in fl]
    i = d["i"]
    load = I > 0
    r = dict(
        file=f"field_{name}.bin", name=name, current_rms_A=I, current_angle_deg=g if load else 0.0,
        torque_avg_Nm=float(np.mean(Ts)), torque_ripple_pct=ripple(Ts) if load else None, torque_pp_Nm=float(np.ptp(Ts)),
        single_slice=dict(torque_avg_Nm=float(np.mean(T1)), torque_ripple_pct=ripple(T1) if load else None, torque_pp_Nm=float(np.ptp(T1))),
        step_deg=STEP, torque_skewed_Nm=Ts, torque_slice_Nm=T1, torque_packs_Nm=d["Tpack"],
        B_peak_T=dict(bridge=max(flat("bridge")), post=max(flat("post")), tooth=max(flat("tooth")), yoke=max(flat("yoke"))),
        B_by_step_T={k: flat(k) for k in ("bridge", "post", "tooth", "yoke")},
        magnet=dict(B_mean_T=float(np.mean([f["magnet_mean_0"] for f in fl] + [f["magnet_mean_1"] for f in fl])),
                    B_min_T=float(min(min(f["magnet_min_0"], f["magnet_min_1"]) for f in fl))),
        flux_linkage_Wb=dict(d=float(np.mean(d["ld"])), q=float(np.mean(d["lq"])), U=d["lam"][:, 0], V=d["lam"][:, 1], W=d["lam"][:, 2]),
        currents_A=dict(U=i[:, 0], V=i[:, 1], W=i[:, 2]),
        current_law=dict(amplitude_A=peak_amplitude(I), text="i_U = amplitude * cos(4 (theta - 11.25 deg) + 90 deg + angle); "
                         "V: 120 deg less, W: 240 deg less; positive towards +z; a conductor carries half of it"))
    return r


KINDS = dict(current_rms_A="given", current_angle_deg="computed", torque_avg_Nm="computed", torque_ripple_pct="computed",
             torque_pp_Nm="computed", torque_skewed_Nm="computed", torque_slice_Nm="computed", torque_packs_Nm="computed",
             B_peak_T="computed", B_by_step_T="computed", magnet="computed", flux_linkage_Wb="computed", currents_A="given")

ASSUMPTIONS = dict(
    en=["two-dimensional: no end windings, no axial flux; the four packs are separate slices",
        "no eddy currents; the sheet's 50 Hz curve; cut edges as good as the sheet",
        "magnets at 100 C on a straight line, uniform", "sinusoidal phase currents, spread evenly over each conductor",
        "beyond 1.8 T the law of approach to saturation, fitted to the last two published points"],
    tr=["iki boyutlu: sargı başları ve eksenel akı yok; dört paket ayrı birer dilim",
        "girdap akımı yok; sacın 50 Hz eğrisi; kesim kenarları sacın kendisi kadar iyi sayıldı",
        "mıknatıslar 100 °C'de, düz mıknatıssızlanma doğrusu, düzgün", "faz akımları saf sinüs, iletken kesitine düzgün yayılı",
        "1,8 T üstü, yayımlanmış son iki noktaya oturtulan doymaya yaklaşma yasası"])


def torque_shares(d):
    """How much of the torque the magnets make and how much the rotor's reluctance, from the linkages of the four packs:
    magnet part = 3/2 p psi_m i_q with the magnets' linkage psi_m as it is without current; the rest is counted as
    reluctance, so it also holds what saturation takes from the magnets' flux."""
    z = F.load_point(0, 0)
    psi = float(z["ld"].mean())
    I, g = float(d["I"]), float(d["gamma"])
    mag = float(np.mean([1.5 * P2 * psi * I * sqrt(2) * cos(radians(g - P2 * a)) for a in D.SKEW]))
    T = float(d["Tpack"].mean())
    return dict(magnet_Nm=mag, reluctance_Nm=T - mag, total_Nm=T, magnet_pct=100 * mag / T, psi_m_Wb=psi, kind="computed",
                definition=dict(en="magnet part: 3/2 x pole pairs x no-load linkage x i_q, each pack at its own angle; the rest is counted as reluctance torque (cross-saturation included)",
                                tr="mıknatıs payı: 3/2 x kutup çifti x akımsız akı bağı x i_q, her paket kendi açısında; gerisi relüktans momenti sayılır (çapraz doyma içinde)"))


def rating(env, R):
    """Peak torque, base speed, peak power from the envelope."""
    top = max(e["torque_Nm"] for e in env)
    base = max(e["rpm"] for e in env if e["torque_Nm"] > 0.999 * top)
    pk = max(env, key=lambda e: e["power_kW"])
    end = env[-1]
    return dict(peak_torque_Nm=top, base_speed_rpm=base, peak_power_kW=pk["power_kW"], peak_power_rpm=pk["rpm"], power_at_max_speed_kW=end["power_kW"], torque_at_max_speed_Nm=end["torque_Nm"],
                dc_voltage_V=D.V_DC, current_rms_A=D.I_MAX_RMS, phase_resistance_ohm=R, copper_loss_at_peak_torque_W=3 * R * D.I_MAX_RMS ** 2, kind="computed",
                note=dict(en="torque at the air gap and power = torque x speed; the voltage limit (phase amplitude 800 / sqrt 3 V) counts the copper's resistance at 120 C, "
                             "but copper, iron and friction losses are not taken off the power",
                          tr="hava aralığındaki moment, güç = moment x hız; gerilim sınırında (faz genliği 800 / √3 V) bakırın 120 °C'deki direnci hesaba katıldı, "
                             "ama bakır, demir ve sürtünme kayıpları güçten düşülmedi"))


def write_field_json(pic, points, folder, env=None):
    """points: list of (name, I, gamma); env: the torque-speed envelope if it has been worked out."""
    files, extra = [], {}
    full = next(((I, g) for n, I, g in points if n == "a500"), None)
    if full:
        extra["torque_shares"] = torque_shares(F.load_point(*full))
    if env:
        extra["rating"] = rating(env, resistance()[0])
    for name, I, g in points:
        d = F.load_point(I, g)
        if d is not None and (Path(folder) / f"field_{name}.bin").exists():
            files.append(record(pic, d, name))
    X.dump(Path(folder) / "field.json", dict(
        what="magnetic field of the scene's motor, 2D finite elements, one record per raster", raster=dict(
            layout=[3, 30, 512, 512, 3], type="float16 little endian", values=["Bx T", "By T", "A mWb/m"],
            layers=[dict(name="stator steel", frame="stator", r_mm=[X.R0S, X.R1S]), dict(name="rotor steel", frame="rotor", r_mm=[X.R0R, X.R1R]),
                    dict(name="magnets", frame="rotor", r_mm=[X.R0R, X.R1R])], angle_deg=[0, 45], step_deg=STEP,
            next_pole="turn by 45 deg, negate Bx, By and A", after_15_deg="rotor pictures repeat; stator pictures repeat turned by 15 deg",
            B="the iron's own flux density; a slice without skew"),
        rotor_zero="pole 0's d axis on +x at theta = 0; slot 0's axis on +x", skew_deg=list(D.SKEW), pole_pairs=F.P2,
        phase_U_axis_deg=F.THETA_U, phases="U, V, W; +U slots 4 5, +V 8 9, +W 0 1 (mod 12), - six slots on; positive towards +z",
        materials=MATERIALS, assumptions=ASSUMPTIONS, kind=KINDS, geometry=F.geometry_key(), **extra, files=files))
    return files


# --------------------------------------------------------------------------------------------------- the maps of the drive
def rotate(d, q, e):
    """Linkages seen from a frame that lags by e (radians, electrical)."""
    return d * cos(e) - q * sin(e), d * sin(e) + q * cos(e)


class Maps:
    """Mean torque and linkages over the current plane, single slice and skewed, from the solved grid."""

    def __init__(self):
        from scipy.interpolate import RectBivariateSpline
        z = F.load_point(0, 0)
        Is, gs = [0] + list(F.CURRENTS), list(F.GAMMAS)
        ld, lq, T = (np.zeros((len(Is), len(gs))) for _ in range(3))
        ld[0], lq[0] = z["ld"].mean(), z["lq"].mean()
        for a, I in enumerate(F.CURRENTS):
            for b, g in enumerate(gs):
                p = F.load_point(I, g)
                if p is None:
                    raise FileNotFoundError((I, g))
                ld[a + 1, b], lq[a + 1, b], T[a + 1, b] = p["ld"].mean(), p["lq"].mean(), p["T"].mean()
        self.Is, self.gs, self.ld, self.lq, self.T = Is, gs, ld, lq, T
        self.fd, self.fq, self.ft = (RectBivariateSpline(Is, gs, a, kx=3, ky=3) for a in (ld, lq, T))

    def slice(self, I, g):
        g = np.clip(g, self.gs[0], self.gs[-1])
        return self.fd(I, g, grid=False), self.fq(I, g, grid=False), self.ft(I, g, grid=False)

    def skewed(self, I, g):
        """The four packs together: each sees the current at its own angle, its flux is turned back into the rotor's."""
        d = q = t = 0.0
        for a in D.SKEW:
            e = P2 * a
            x, y, T = self.slice(I, np.asarray(g) - e)
            u, v = rotate(x, y, radians(e))
            d, q, t = d + u / len(D.SKEW), q + v / len(D.SKEW), t + T / len(D.SKEW)
        return d, q, t


RHO_CU = 1.724e-8 * (1 + 0.00393 * (D.COPPER_C - 20))                       # ohm m, IEC 60028 copper at 120 C


def conductor_length():
    """Copper per slot conductor, mm, from the winding's own parts (winding_geom.py): the hairpins' wire length, two
    conductors each, and the six jumpers shared among all 288. Without those files: the value they gave."""
    import json
    length, conductors = 0.0, 0
    try:
        for f in sorted(F.GEN.glob("pin_*.json")) + sorted(F.GEN.glob("jumper_*.json")):
            d = json.loads(f.read_text(encoding="utf-8"))
            n = len(d["instances"]) if d.get("instances") else 1
            length += n * float(d["length_mm"])
            conductors += 2 * n if f.name.startswith("pin_") else 0
    except (OSError, ValueError, KeyError):
        conductors = 0
    return length / conductors if conductors == D.SLOTS * D.LAYERS else 242.8


def resistance():
    """Phase resistance at 120 C, direct current, and the copper outside the core per conductor (mm). The phase leads
    are left out."""
    a = D.WIRE_W * D.WIRE_H - (4 - pi) * D.WIRE_R ** 2
    l = conductor_length()
    n = D.SLOTS / D.PHASES * D.LAYERS / D.PARALLEL                            # conductors in series
    return RHO_CU * n * l * 1e-3 / (a * 1e-6) / D.PARALLEL, l - D.STACK_L


def envelope(m, R, vmax=D.V_DC / sqrt(3), imax=D.I_MAX_RMS, speeds=None):
    """Largest torque at each speed with the voltage and the current limited: maximum torque per ampere first, then
    field weakening. Voltage: the fundamental, amplitude at most V_DC / sqrt 3 (space-vector modulation, no margin)."""
    speeds = np.arange(0, D.MAX_RPM + 1, 250) if speeds is None else np.asarray(speeds)
    I, g = np.meshgrid(np.linspace(0, imax, 126), np.linspace(-10 + 4 * 2.8125, 90 - 4 * 2.8125 + 0.0, 160), indexing="ij")
    ld, lq, T = m.skewed(I, g)
    id_, iq = -I * sqrt(2) * np.sin(np.radians(g)), I * sqrt(2) * np.cos(np.radians(g))
    out = []
    for n in speeds:
        w = n * 2 * pi / 60 * P2
        v = np.hypot(R * id_ - w * lq, R * iq + w * ld)
        ok = v <= vmax
        k = np.argmax(np.where(ok, T, -1e9))
        i, j = np.unravel_index(k, T.shape)
        out.append(dict(rpm=float(n), torque_Nm=float(T[i, j]), power_kW=float(T[i, j] * n * 2 * pi / 60 / 1e3), I_rms=float(I[i, j]),
                        gamma=float(g[i, j]), V_peak=float(v[i, j])) if ok.any() else dict(rpm=float(n), torque_Nm=0.0))
    return out


def tables(points, folder, extra=None):
    """field_tables.json from whatever is there."""
    pts = []
    for I, g in points:
        d = F.load_point(I, g)
        if d is None:
            continue
        r = dict(I_rms=I, gamma=g, torque_slice_Nm=d["T"], torque_slice_avg_Nm=float(np.mean(d["T"])),
                 ld_Wb=float(np.mean(d["ld"])), lq_Wb=float(np.mean(d["lq"])), torque_from_linkages_Nm=float(np.mean(d["Tdq"])))
        if "Tpack" in d:
            Ts = d["Tpack"].mean(0)
            r.update(torque_packs_Nm=d["Tpack"], torque_skewed_Nm=Ts, torque_avg_Nm=float(Ts.mean()), torque_ripple_pct=ripple(Ts) if I else None,
                     slice_ripple_pct=ripple(d["T"]) if I else None, torque_pp_Nm=float(np.ptp(Ts)), slice_pp_Nm=float(np.ptp(d["T"])),
                     linkage_skewed_Wb=d["lampack"].mean(0))
        pts.append(r)
    R, end = resistance()
    out = dict(what="torque and flux linkages of the scene's motor, 2D finite elements", step_deg=STEP, steps=F.STEPS,
               definitions=dict(gamma="current angle from the q axis towards -d, electrical degrees", rotor_zero="pole 0's d axis on +x",
                                phase_U_axis_deg=F.THETA_U, skew_deg=list(D.SKEW), series_turns_per_phase=24, parallel_paths=D.PARALLEL,
                                time_zero="electrical angle 4 (theta - 11.25 deg) = 0: the d axis on phase U's axis"),
               points=pts, phase_resistance_ohm=dict(value=R, end_length_mm=end, copper_C=D.COPPER_C, kind="computed"),
               materials=MATERIALS, assumptions=ASSUMPTIONS, kind=dict(points="computed", envelope="computed", back_emf="computed", maps="computed",
                                                                        losses="computed from published loss data"), geometry=F.geometry_key())
    z = F.load_point(0, 0)
    if z is not None:
        out["back_emf"] = back_emf(z)
    if extra:
        out.update(extra)
    X.dump(Path(folder) / "field_tables.json", out)
    return out


def period(lam):
    """The three phases' linkages over a whole electrical turn (90 degrees), from the 15 solved ones: 15 degrees on, U
    carries what -V carried (60 electrical degrees), and so round."""
    U, V, W = lam.T
    return np.concatenate([U, -V, W, -U, V, -W])


def back_emf(z, rpm=1000.0):
    """No-load voltage of the skewed machine at 1000 rpm: the derivative of the linkage, harmonic by harmonic."""
    lam = z["lampack"].mean(0) if "lampack" in z else z["lam"]
    y = period(lam)
    n = len(y)
    c = np.fft.rfft(y) / n * 2
    k = np.arange(len(c))
    w = rpm * 2 * pi / 60 * P2
    e = np.fft.irfft(np.fft.rfft(y) * (1j * k * w), n)
    ll = e - np.roll(e, n // 3)
    amp = np.abs(c * k * w)
    return dict(rpm=rpm, step_deg=STEP, phase_V=e, line_V=ll, fundamental_phase_peak_V=float(amp[1]), line_peak_V=float(np.abs(ll).max()),
                thd_pct=float(100 * np.sqrt((amp[2:40] ** 2).sum()) / amp[1]), psi_m_Wb=float(abs(c[1])),
                line_peak_at_max_speed_V=float(np.abs(ll).max() * D.MAX_RPM / rpm))
