"""Scene "motor": our field solver against a measured machine, the traction motor of the 2004 Toyota Prius.

Oak Ridge National Laboratory took that motor apart, measured it and published both; as reports of a US government
laboratory they are the best open benchmark there is for a motor of this kind. Everything below is from them:

  [A] ORNL/TM-2004/185, revised May 2007 (OSTI 921782): locked-rotor torque against rotor position for seven direct
      currents, Fig. 9; its peaks, Fig. 10; the no-load voltage, Fig. 13; the punching, Fig. 12
      https://www.osti.gov/servlets/purl/921782
  [B] ORNL/TM-2007/190, the 2007 Camry evaluation (OSTI 928684): Table 2.8, the Prius motor's dimensions; Fig. 2.68 and
      2.69, its rotor and stator sheets with measures; Fig. 2.78, its magnets' remanence against temperature
      https://www.osti.gov/servlets/purl/928684

The test: the current enters phase a and leaves through b and c, half each; the rotor is turned in steps of 8 electrical
degrees and held; the torque at the shaft is read. The very same thing is solved here.

NOT in the reports, so assumed: the sheet's grade (we take Cogent M270-35A, typical data from the maker's brochure
"Electrical steel, non oriented, fully processed", 2002, p. 22-23, and show what another grade changes), the stacking
factor 0.96, the magnets' temperature in the test (25 C). The radius 5.64 mm at the slot's bottom in [B] Fig. 2.69 is
read as the diameter: only then do the tooth (8.8 mm), the yoke (20.1 mm) and the slot fill (0.84) of the same reports
come out. The corners of the magnet pocket and the shallow notches in the rim are measured off the drawing, +-0.1 mm.
Nothing here is fitted to the measured torque.
"""
import json
import sys
from math import asin, cos, degrees, pi, radians, sin, sqrt

import numpy as np
from shapely.geometry import LineString, Polygon

import em_fem as E
import em_mesh as M

# measured torque, Nm: rotor position 0, 8 .. 176 electrical degrees, read from the vector drawing of [A] Fig. 9 (+-1 Nm)
MEASURED = {
    50: [-2.2, 0.2, 1.2, 0.2, 1.2, 7.2, 14.5, 19.1, 25.1, 33.6, 45.6, 47.9, 56.3, 63.5, 72.9, 74.2, 70.6, 58.7, 50.3, 46.7, 38.4, 19.1, 3.7],
    75: [-1.0, 2.6, -2.2, -3.4, -2.2, 6.1, 12.1, 20.5, 33.6, 47.9, 63.5, 72.9, 81.4, 92.1, 112.4, 117.2, 113.5, 101.6, 88.6, 78.9, 63.5, 33.6, 7.2],
    100: [3.7, 0.2, -8.2, -9.4, -5.8, 6.1, 10.9, 21.7, 40.8, 60.9, 82.6, 94.5, 108.7, 125.4, 149.3, 156.5, 157.8, 149.3, 136.3, 119.5, 98.1, 58.7, 20.5],
    125: [4.9, 0.2, -15.4, -16.7, -11.8, 2.6, 8.5, 24.1, 52.7, 71.7, 95.6, 116.0, 135.1, 150.5, 181.7, 193.7, 199.6, 191.1, 192.3, 162.5, 132.6, 82.6, 30.0],
    150: [3.7, -7.0, -26.1, -24.9, -17.8, -3.4, 7.2, 25.1, 55.0, 83.6, 110.1, 128.0, 150.5, 176.9, 207.9, 223.5, 229.5, 223.5, 221.0, 198.3, 160.1, 99.3, 25.1],
    200: [6.1, -9.4, -38.1, -35.7, -26.1, -11.8, 0.2, 26.4, 62.3, 99.3, 131.4, 156.5, 188.9, 213.8, 258.0, 277.3, 285.5, 280.7, 286.7, 271.3, 228.2, 133.9, 58.7],
    250: [9.7, -10.7, -42.8, -46.5, -33.3, -16.7, -2.2, 31.1, 77.7, 114.7, 159.0, 181.7, 222.2, 254.6, 302.2, 323.7, 337.0, 332.1, 339.3, 331.0, 286.7, 174.4, 87.4]}
ANGLES = np.arange(0, 177, 8)
EMF_LINE_RMS_6000 = 541.5                                  # V, [A] Fig. 13, the lower line at 6000 rpm (peak 850 V)

POLES, SLOTS, TURNS, COILS = 8, 48, 9, 8                   # [B] Table 2.8: 9 turns a coil, 8 coils in series a phase
RS, RSO = 161.93 / 2, 269.0 / 2
RO, RI = 160.47 / 2, 111.0 / 2
STACK, MAG_LEN = 83.6, 83.1                                # 3.29 in; magnets 83.1 x 18.9 x 6.5 mm
SLOT_DEPTH, SLOT_OPEN, SLOT_NECK, SLOT_W0, SLOT_R = 33.5, 1.93, 1.02, 3.15, 5.64 / 2
MAG_W, MAG_T, V_ANGLE = 18.9, 6.5, 145.0
APEX = 69.28                                               # the V's corner under the pole piece, off the drawing: bridge 1.42, rib 13.15
POCKET = [(0, 0), (22.1, 0), (23.86, 1.32), (23.7, 2.77), (21.5, 5.35), (19.4, 5.4), (19.4, 6.7), (0.0, 6.7), (0.0, 4.9)]
NOTCH = [(8.8, 0.0), (11.6, 0.5), (12.4, 0.0)]             # degrees from the d axis, depth in mm
BR20, ALPHA = 1.257, -0.00100                              # [B] Fig. 2.78: 12.57 kG at 20 C, 11.55 kG at 100 C
STACKING = 0.96
GA, GB = RO + 0.235, RS - 0.235
J35 = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8]
SHEETS = {"M270-35A": [30.0, 39.6, 46.0, 52.0, 58.2, 65.2, 73.3, 83.1, 95.5, 112, 136, 178, 272, 596, 1700, 3880, 7160, 11600],
          "M235-35A": [24.7, 32.6, 38.1, 43.1, 48.2, 53.9, 60.7, 68.8, 79.3, 93.7, 115, 156, 260, 690, 1950, 4410, 7630, 12000],
          "M300-35A": [30.9, 40.2, 46.4, 52.1, 57.9, 64.4, 72.0, 81.1, 92.6, 108, 130, 168, 250, 510, 1440, 3490, 6700, 11300]}
THETA_A = 3.75 - 22.5                                      # phase a in slots 0 and 1, back in 6 and 7


def _leg(s, t):
    a = radians((180 - V_ANGLE) / 2)
    return APEX + s * sin(a) - t * cos(a), s * cos(a) + t * sin(a)


def rotor_mesh(f):
    half = 22.5
    P = lambda r, d: (r * cos(radians(d)), r * sin(radians(d)))
    pocket = Polygon([_leg(*p) for p in POCKET] + [(APEX - 5.1, 0.0)])
    rim = np.concatenate([M._arc_points(RO, 0, NOTCH[0][0]), [P(RO - NOTCH[1][1], NOTCH[1][0])], M._arc_points(RO, NOTCH[2][0], half)])
    core = Polygon(np.concatenate([rim, M._arc_points(RI, half, 0)]))
    cell = M.wedge(RI, GA, 0, half)
    mag = Polygon([_leg(s, t) for s, t in ((0.0, 0), (MAG_W, 0), (MAG_W, 6.7), (0.0, 6.7))])
    ends = [LineString([_leg(0.0, 0), _leg(0.0, 4.9)]), LineString([_leg(MAG_W, 0), _leg(MAG_W, 6.7)])]
    out = pocket.exterior.intersection(cell)
    lines = [cell.exterior, LineString(rim), *getattr(out, "geoms", [out]), *ends]
    sz = M.Size(4.0 * f, grade=0.3).add(M.arc_line(GA, 0, half), 0.5 * f).add(LineString(rim), 0.5 * f)
    sz.add(M.arc_line(RO - 0.7, 14.5, 18.2), 0.32 * f).cap(pocket, 1.6 * f)
    m = M.make(lines, [(mag, 2), (pocket, 3), (core, 1), (cell, 6)], sz, max_turn=30)
    return M.mirror(m, 0.0, ids={2: 7})


def stator_mesh(f):
    half = 180.0 / SLOTS
    xc = RS + SLOT_DEPTH - SLOT_R
    arc = [(xc + SLOT_R * cos(t), SLOT_R * sin(t)) for t in np.linspace(pi / 2, 0, 40)]
    up = [(RS - 0.3, SLOT_OPEN / 2), (RS + SLOT_NECK, SLOT_OPEN / 2), (RS + SLOT_NECK, SLOT_W0 / 2), *arc]
    slot = Polygon(up + [(x, -y) for x, y in up[::-1][1:]]).difference(M.wedge(50, RS, -20, 20))
    cell = M.wedge(GB, RSO, 0, half)
    x0 = RS + 2.2                                          # the winding begins above the wedge
    w = lambda x: SLOT_W0 / 2 + (SLOT_R - SLOT_W0 / 2) * (x - RS - SLOT_NECK) / (xc - RS - SLOT_NECK)
    coil = Polygon([(x0, -w(x0)), (xc + 9, -9), (xc + 9, 9), (x0, w(x0))]).intersection(slot)
    # the slot's half outline by itself; its mouth is closed by the bore's own arc, which has a node at the lip
    y = SLOT_OPEN / 2
    lip = degrees(asin(y / RS))
    side = LineString([(sqrt(RS * RS - y * y), y), *up[1:]])
    lines = [cell.exterior, M.arc_line(RS, 0, lip), M.arc_line(RS, lip, half), side, LineString([(x0, 0), (x0, w(x0))])]
    sz = M.Size(4.5 * f, grade=0.3).add(M.arc_line(GB, 0, half), 0.5 * f).add(M.arc_line(RS, 0, half), 0.45 * f)
    sz.cap(slot, 1.6 * f).cap(M.wedge(RS, RS + SLOT_DEPTH, 0, half), 2.2 * f)
    m = M.mirror(M.make(lines, [(coil, 1), (slot, 12), (M.wedge(GB, RS, 0, half), 13), (cell, 11)], sz, max_turn=30), 0.0)
    return M.ring_copies(m, 2 * half, SLOTS // POLES, ids=lambda i, k: 100 * (k + 1) + i if i == 1 else i)


class Prius:
    def __init__(self, f=1.0, sheet="M270-35A", temperature=25.0, stacking=STACKING, magnet=1.0):
        """magnet: a factor on the remanence; 1 is the measured material."""
        st = E.Steel(SHEETS[sheet], J35, stacking, sheet)
        ms, mr = stator_mesh(f), rotor_mesh(f)
        a = radians((180 - V_ANGLE) / 2)
        br = magnet * BR20 * (1 + ALPHA * (temperature - 20)) * MAG_LEN / STACK
        mats = {("r", 2): E.magnet(br, 1.05, (cos(a), -sin(a)), MAG_T, 0.2), ("r", 7): E.magnet(br, 1.05, (cos(a), sin(a)), MAG_T, 0.2),
                ("r", 1): dict(kind="steel", curve=st), ("s", 11): dict(kind="steel", curve=st)}
        air = dict(kind="linear")
        S, R = E.Side(ms, 45.0, -3.75, GB, RSO), E.Side(mr, 45.0, -22.5, GA, RI)
        self.M = Machine = E.Machine(S, R, lambda s, i: mats.get((s, i), air), 4, STACK)
        area = Machine.w.sum(1)
        belts = "aaCCbb"                                    # capital: the coil's returning side
        self.F = {}
        for p in "abc":
            w = np.zeros(len(Machine.T))
            for k, c in enumerate(belts):
                if c.lower() == p:
                    m = ~Machine.isr & (Machine.reg == 100 * (k + 1) + 1)
                    w[m] = (1 if c == p else -1) * TURNS / area[m].sum()
            self.F[p] = Machine.coil(w)

    def torque(self, amps, beta, u0=None):
        """amps into a, half back through b and through c; the rotor lags the current by beta electrical degrees."""
        th = THETA_A - beta / 4
        u = self.M.solve(th, amps * (self.F["a"] - 0.5 * self.F["b"] - 0.5 * self.F["c"]), u0=u0)
        return self.M.torque_ring(u, th), u

    def emf(self, rpm=6000.0, steps=30):
        """No-load line voltage, rms and peak: from the linkages over 15 degrees and the machine's symmetry."""
        lam, u = [], None
        for s in range(steps):
            u = self.M.solve(s * 15.0 / steps, np.zeros(self.M.n), u0=u)
            lam.append([self.M.cells * self.M.L * float(self.F[p] @ u) for p in "abc"])
        a, b, c = np.array(lam).T
        y = np.concatenate([a, -b, c, -a, b, -c])
        n = len(y)
        w = rpm * 2 * pi / 60 * 4
        Y = np.fft.rfft(y)
        e = np.fft.irfft(Y * 1j * np.arange(len(Y)) * w, n)
        ll = e - np.roll(e, n // 3)
        return float(np.sqrt(np.mean(ll ** 2))), float(np.abs(ll).max()), float(abs(Y[1]) * 2 / n)


def curves(m, currents=None, angles=None):
    out = {}
    for I in currents or MEASURED:
        T, u = [], None
        for b in (ANGLES if angles is None else angles):
            t, u = m.torque(I, float(b), u)
            T.append(t)
        out[I] = np.array(T)
    return out


def calibrate(f, volts=EMF_LINE_RMS_6000):
    """The factor on the remanence that gives the measured no-load voltage: nothing of the torque goes into it."""
    v = lambda k: Prius(f, magnet=k).emf(steps=10)[0]
    k0, k1 = 1.0, 0.86
    e0, e1 = v(k0), v(k1)
    for _ in range(2):
        k0, e0, k1 = k1, e1, k1 + (volts - e1) * (k1 - k0) / (e1 - e0)
        e1 = v(k1)
    return k1


def compare(ours):
    rows = []
    for I, T in ours.items():
        q = np.array(MEASURED[I])
        d = float(np.sqrt(np.mean((T - q) ** 2)))
        rows.append(dict(current_A=I, ours_peak_Nm=float(T.max()), measured_peak_Nm=float(q.max()), error_pct=100 * float(T.max() / q.max() - 1), rms_difference_Nm=d))
    return rows, float(np.mean([abs(r["error_pct"]) for r in rows])), float(np.sqrt(np.mean([r["rms_difference_Nm"] ** 2 for r in rows])))


def gap_field(m):
    """Flux density in the gap over the pole's middle, no current, a tooth in front of it."""
    K = m.M
    u = K.solve(3.75, np.zeros(K.n))
    a, b = K.coefficients(u, radians(3.75))
    n, r = K.orders, (RO + RS) / 2e3
    d = np.log(K.rb / K.ra)
    c = a * np.sinh(n * np.log(K.rb / r)) / np.sinh(n * d) + b * np.sinh(n * np.log(r / K.ra)) / np.sinh(n * d)
    return float(((-1j * n * np.exp(-1j * n * radians(3.75))) @ c).real / r)


def entries(f=1.3):
    """The rows of dogrulama.json: first as the published data stand, then with the magnets set by the voltage."""
    from verify import F, entry
    src = "ORNL/TM-2004/185 rev. 2007, Fig. 9-10, https://www.osti.gov/servlets/purl/921782"
    tr = lambda x, n=1: f"{x:.{n}f}".replace(".", ",")
    m = Prius(f)
    ours = curves(m)
    rows, mean, rms = compare(ours)
    big = rows[-1]
    e_rms, e_pk, psi = m.emf()
    gap = gap_field(m)
    k = calibrate(f)
    ours2 = curves(Prius(f, magnet=k))
    rows2, mean2, rms2 = compare(ours2)
    # what the unknown sheet, its stacking and the temperature are worth, at the largest current
    spread = {n: float(curves(Prius(f, **kw), [250], [120, 128, 136, 144, 152])[250].max()) for n, kw in
              (("M235-35A", dict(sheet="M235-35A")), ("M300-35A", dict(sheet="M300-35A")), ("magnets at 60 C", dict(temperature=60.0)), ("stacking 0.94", dict(stacking=0.94)))}
    size = float(np.sqrt(np.mean([np.array(MEASURED[I]) ** 2 for I in ours])))
    c = lambda o: {str(i): v for i, v in o.items()}
    # our own motor's peak torque, and what it would be if it erred alike (its magnets 0.86 as strong, solved: 323 Nm, the same)
    top = json.loads((F.GEN / "field.json").read_text(encoding="utf-8"))["rating"]["peak_torque_Nm"]
    top, own = 10 * round(top / 10), 10 * round(top / (1 + mean / 100) / 10)
    return [
        entry("prius_peak", "2004 Prius motoru: ölçülmüş tepe tork", "2004 Prius motor: measured peak torque", big["ours_peak_Nm"], big["measured_peak_Nm"], "Nm", big["error_pct"],
              "published measurement", src,
              f"Oak Ridge'in söküp ölçtüğü motor (2007 düzeltmesi), rotoru kilitli, 250 A; hiçbir şey ayarlanmadan. Yedi akımda tepe tork ortalama %{tr(mean)} yüksek. "
              f"Asıl neden mıknatısların motorda, malzeme verisinden az akı vermesi: aralıkta bizde {tr(gap, 2)} T, ölçümde 0,745 T. "
              f"Kendi motorumuz da böyle yanılıyorsa tepe torku {top:.0f} değil, yaklaşık {own:.0f} Nm'dir",
              f"The motor Oak Ridge took apart and measured (2007 revision), rotor locked, 250 A; nothing adjusted. Over seven currents the peak is {mean:.1f} % high on average. "
              f"Main cause: once built in, the magnets give less flux than their data say; {gap:.2f} T in the gap by ours, 0.745 T measured. "
              f"If ours errs alike, its peak torque is not {top:.0f} but about {own:.0f} Nm",
              table=rows, rms_difference_Nm=rms, rms_pct=100 * rms / size, sensitivity_peak_Nm=spread, gap_T=gap, measured_gap_T=0.745,
              curves=dict(angle_deg=ANGLES, measured_Nm=c(MEASURED), ours_Nm=c(ours))),
        entry("prius_curve", "2004 Prius motoru: mıknatıs gerilime göre ayarlanınca", "2004 Prius motor: magnets set by the voltage", rows2[-1]["ours_peak_Nm"], big["measured_peak_Nm"], "Nm",
              rows2[-1]["error_pct"], "published measurement", src,
              f"Mıknatısın gücü yalnız akımsız ölçülen gerilimden alındı (× {tr(k, 2)}), torktan hiçbir şey alınmadı. Yedi akımda tepe torkun ortalama farkı %{tr(mean2)}, "
              f"161 noktada farkın karekök ortalaması {tr(rms2)} Nm: hesabın kalanı, doyma ve relüktans torku, ölçüme yakın",
              f"The magnets' strength taken from the voltage measured without current alone (× {k:.2f}), nothing from the torque. Over seven currents the peak differs by {mean2:.1f} % on average, "
              f"over 161 points the root mean square of the difference is {rms2:.1f} Nm: the rest of the calculation, saturation and reluctance torque, lies close to the measurement",
              table=rows2, mean_abs_error_pct=mean2, rms_difference_Nm=rms2, rms_pct=100 * rms2 / size, magnet_factor=k, curves=dict(angle_deg=ANGLES, measured_Nm=c(MEASURED), ours_Nm=c(ours2))),
        entry("prius_emf", "2004 Prius motoru: boşta gerilim", "2004 Prius motor: no-load voltage", e_rms, EMF_LINE_RMS_6000, "V", 100 * (e_rms / EMF_LINE_RMS_6000 - 1),
              "published measurement", "ORNL/TM-2004/185 rev. 2007, Fig. 13; ORNL/TM-2004/247, Table 3.4",
              "6000 d/dk'da akımsız, fazlar arası etkin gerilim, 25 °C. Onların aralıkta ölçtüğü akı da bizimkinden aynı oranda düşük; mıknatısların yerinde tam mıknatıslanmamış olması ve iki uçtan kaçan akı olası nedenler",
              "Line voltage without current at 6000 rpm, rms, 25 °C. The flux they measured in the gap is lower than ours by the same share; magnets not fully magnetised in place and flux lost at the two ends are the likely causes",
              peak_V=e_pk, measured_peak_V=850.0, psi_m_Wb=psi)]


if __name__ == "__main__":
    import time
    t = time.time()
    f = float(sys.argv[1]) if len(sys.argv) > 1 else 1.3
    m = Prius(f, magnet=float(sys.argv[2]) if len(sys.argv) > 2 else 1.0)
    print("unknowns", m.M.n, "mesh", m.M.S.mesh.quality(), m.M.Rt.mesh.quality(), round(time.time() - t, 1), "s")
    print("line emf rms, peak at 6000 rpm, psi:", m.emf(), "measured", EMF_LINE_RMS_6000, 850)
    for I, T in curves(m).items():
        q = np.array(MEASURED[I])
        print(I, "A: peak", round(T.max(), 1), "measured", q.max(), "-> %.1f %%" % (100 * (T.max() / q.max() - 1)), " rms diff %.1f Nm" % np.sqrt(np.mean((T - q) ** 2)))
        print("   ", np.round(T, 1).tolist(), round(time.time() - t), "s")
