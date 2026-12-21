"""Scene "motor": the long runs of the field, unattended. field.py calls this; the work folder holds everything solved.

    python tools/motor/em_night.py --quick       0 A and 500 A at the best angle: rasters, field.json, tables (minutes)
    python tools/motor/em_night.py --sweep       everything, resumable, three small processes in all
    python tools/motor/em_night.py --pack        the files again from what is stored

The work folder is cache/motor in the repository (git-ignored), or $MOTOR_WORK, or --work <folder>. In it: states/ the solved states, night.log,
pid.txt, and DUR: a file of that name stops the run between two solves; started again it goes on where it was. A state is
a file of its own, so nothing solved is lost.
"""
import json
import os
import sys
import time
import traceback
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMBA_NUM_THREADS"):
    os.environ.setdefault(_v, "1")                       # the processes share the machine by themselves

if "--work" in sys.argv:                                 # for a start without an environment of its own
    os.environ["MOTOR_WORK"] = sys.argv[sys.argv.index("--work") + 1]

import numpy as np

import dims as D
import field as F
import lamination as L

WORK = Path(os.environ.get("MOTOR_WORK", F.ROOT / "cache" / "motor"))
F.WORK = WORK / "states"
STOP, LOG, PID = WORK / "DUR", WORK / "night.log", WORK / "pid.txt"
WORKERS = 2                                              # and this process: three in all, about 2 GB of commit
MIN_RAM, MIN_COMMIT = 3000.0, 6000.0                     # MB that must stay free for the machine's other work
GUARD = os.environ.get("MOTOR_GUARD", "0") == "1"        # on in the unattended run


def stop():
    """Asked before every solve of the workers: the stop file, and room for the others on this machine. While less than
    MIN_RAM or MIN_COMMIT is free the solve waits; what is waiting is written to the log once a minute."""
    said = 0.0
    while not STOP.exists():
        ram, commit = free_mb()
        if not GUARD or (ram >= MIN_RAM and commit >= MIN_COMMIT):
            return False
        if time.time() - said > 60:
            log(f"   waiting for memory: {ram:.0f} MB of RAM, {commit:.0f} MB of commit free (pid {os.getpid()})")
            said = time.time()
        time.sleep(5)
    return True


def log(*a):
    line = time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a)
    print(line, flush=True)
    WORK.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def free_mb():
    """Free physical memory and free commit, MB."""
    import ctypes

    class S(ctypes.Structure):
        _fields_ = [("n", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(k, ctypes.c_ulonglong) for k in "abcdefg"]
    s = S()
    s.n = ctypes.sizeof(S)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
    return s.b / 2 ** 20, s.d / 2 ** 20


# ------------------------------------------------------------------------------------------------------------ one worker
_motors = {}
_rotor0 = dict(L.ROTOR)


def motor(f=1.0, change=None):
    """The motor at a mesh density, with some of the rotor's numbers changed for a study. One is kept."""
    key = (f, json.dumps(change or {}, sort_keys=True))
    if key not in _motors:
        _motors.clear()
        L.ROTOR.clear()
        L.ROTOR.update(_rotor0)
        L.ROTOR.update(change or {})
        L._pocket_pair.cache_clear()
        L._hole0.cache_clear()
        _motors[key] = F.Motor(f)
    return _motors[key]


def task(t):
    """One job of a worker: ("point", I, g, f, packs, change), ("packs", I, g), ("best", I, f, change), ("bridge", change)."""
    if stop():
        return t, None
    t0 = time.time()
    try:
        if t[0] == "point":
            _, I, g, f, packs, change = t
            m = motor(f, change)
            r = F.solve_point(m, I, g, f, packs, stop)
            r = str(r) if r else None
        elif t[0] == "packs":
            r = F.add_packs(motor(1.0), t[1], t[2], stop=stop)
            r = str(r) if r else None
        elif t[0] == "best":
            _, I, f, change = t
            r = F.best_angle(motor(f, change), I)
        elif t[0] == "bridge":
            r = bridge_point(t[1])
        else:
            raise ValueError(t[0])
    except Exception:
        return t, "ERROR " + traceback.format_exc(limit=4)
    return t, dict(r=r, s=round(time.time() - t0, 1), rss=round(_rss()))


def _rss():
    import ctypes
    import ctypes.wintypes as w

    class P(ctypes.Structure):
        _fields_ = [("cb", w.DWORD), ("pf", w.DWORD)] + [(k, ctypes.c_size_t) for k in "abcdefgh"]
    p = P()
    p.cb = ctypes.sizeof(P)
    k = ctypes.windll.kernel32
    k.GetCurrentProcess.restype = w.HANDLE
    ctypes.windll.psapi.GetProcessMemoryInfo(w.HANDLE(k.GetCurrentProcess()), ctypes.byref(p), p.cb)
    return p.b / 2 ** 20


def bridge_point(change):
    """One thickness of the outer bridges: torque at 500 A, no-load linkage, stress at 18,000 rpm and at overspeed."""
    m = motor(1.25, change)
    g = F.best_angle(m, D.I_MAX_RMS, 40, 66)
    T, u = [], None
    for th in np.arange(0, 15, 1.25):
        u, r = m.solve(float(th), D.I_MAX_RMS, g, u0=u)
        T.append(r["T"])
    psi, B, u = [], [], None
    for th in np.arange(0, 15, 2.5):
        u, r = m.solve(float(th), 0, 0, u0=u)
        psi.append(r["ld"])
    import stress as S
    R = S.Rotor(1.0, 0.15)
    out = dict(change=change, torque_Nm=float(np.mean(T)), gamma=g, psi_m_Wb=float(np.mean(psi)))
    for name, rpm in (("max", D.MAX_RPM), ("over", D.MAX_RPM * D.OVERSPEED)):
        _, _, o = R.run(rpm, None)
        out["stress_" + name] = {k: v["von_mises"] for k, v in o["peak"].items()}
    return out


def run(tasks, pool, what):
    """Feeds the workers, waits when memory is short, logs what comes back."""
    log(what, len(tasks), "tasks, free", [round(x) for x in free_mb()], "MB")
    out, bad = {}, 0
    t0 = time.time()
    for k, (t, r) in enumerate(pool.imap_unordered(task, tasks, chunksize=1)):
        if isinstance(r, str):
            bad += 1
            log("  ", t, r)
        elif r is None:
            pass
        else:
            out[json.dumps(t)] = r["r"]
            log("  ", k + 1, "/", len(tasks), t[:4], "->", r["r"] if t[0] != "point" else "", r["s"], "s", r["rss"], "MB")
    log(what, "done in", round(time.time() - t0), "s, errors", bad)
    return out


def pool():
    import multiprocessing as mp
    return mp.get_context("spawn").Pool(WORKERS)


def store(name, value=None):
    """Small results that survive between runs: work/<geometry>_<name>.json."""
    p = WORK / f"{F.geometry_key()}_{name}.json"
    if value is not None:
        p.write_text(json.dumps(value, indent=1), encoding="utf-8")
        return value
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


# --------------------------------------------------------------------------------------------------------------- the runs
def names():
    """The rasters: name -> (I, gamma)."""
    best = store("best") or {}
    out = {"a000": (0, 0)}
    for I in F.CURRENTS:
        if str(I) in best:
            out[f"a{I}"] = (I, best[str(I)])
    for n, p in (store("weak") or {}).items():
        out[n] = (p["I"], p["gamma"])
    return out


def pack(only=None, raw=True):
    """Writes the renderer's files from the stored states."""
    import em_export as X
    import em_tables as T
    m = motor(1.0)
    pic = X.Pictures(m)
    F.GEN.mkdir(parents=True, exist_ok=True)
    key = F.geometry_key()
    done = []
    for n, (I, g) in names().items():
        d = F.load_point(I, g)
        if d is None or "Tpack" not in d or (only and n not in only):
            continue
        f, mark = F.GEN / f"field_{n}.bin", WORK / f"{key}_{n}.written"
        if not (f.exists() and mark.exists() and mark.read_text() == f"{I} {g}"):
            X.write_rasters(pic, n, d["u"], F.GEN, stop)
            mark.write_text(f"{I} {g}")
        done.append((n, I, g))
        log("raster", n, I, g)
    files = T.write_field_json(pic, done, F.GEN, store("envelope"))
    extra = {}
    if store("envelope"):
        extra = dict(envelope=store("envelope"), maps=store("maps"))
    if store("losses"):
        extra["losses"] = store("losses")
    grid = [(0, 0)] + [(I, g) for I in F.CURRENTS for g in F.GAMMAS]
    pts = [(I, g) for _, I, g in done] + [p for p in grid if p != (0, 0)]
    T.tables(pts, F.GEN, extra)
    if raw:
        X.write_mesh(pic, F.GEN)
        have = [p for p in grid if F.load_point(*p) is not None] + [(I, g) for _, I, g in done if (I, g) not in grid]
        log("raw states", X.write_states(pic, have, F.GEN, lambda I, g: (F.load_point(I, g) or {}).get("u")))
    return files


def quick():
    best = store("best") or {}
    with pool() as p:
        if "500" not in best:
            best["500"] = run([("best", 500, 1.5, None)], p, "best angle")[json.dumps(("best", 500, 1.5, None))]
            store("best", best)
        run([("point", 0, 0, 1.0, True, None), ("point", 500, best["500"], 1.0, True, None)], p, "quick points")
    return pack()


def checks(names=None):
    """The rows of docs/motor/dogrulama.json; one that fails does not take the others with it."""
    import verify as V
    for n in names or V.CHECKS:
        if stop():
            return
        try:
            V.write([n], log)
        except Exception:
            log("check", n, "FAILED", traceback.format_exc(limit=5))


def sweep():
    log("sweep starts, pid", os.getpid(), "geometry", F.geometry_key(), "free", [round(x) for x in free_mb()], "MB")
    with pool() as p:
        best = store("best") or {}
        # 1. the renderer's points: each current at its own best angle, all packs
        todo = [("best", I, 1.5, None) for I in F.CURRENTS if str(I) not in best]
        if todo:
            for k, v in run(todo, p, "best angles").items():
                best[str(json.loads(k)[1])] = v
            store("best", best)
        run([("point", I, g, 1.0, True, None) for I, g in [(0, 0)] + [(I, best[str(I)]) for I in F.CURRENTS]], p, "best points")
        # 2. the grid
        grid = [("point", I, g, 1.0, False, None) for I in F.CURRENTS for g in F.GAMMAS]
        run([t for t in grid if not F.state_file(t[1], t[2]).exists()], p, "grid")
        if stop():
            return log("stopped")
        # 3. the drive's limits, and two points in field weakening
        import em_tables as T
        m = T.Maps()
        R, _ = T.resistance()
        env = T.envelope(m, R, speeds=np.arange(0, D.MAX_RPM + 1, 100))
        store("envelope", env)
        store("maps", dict(I_rms=m.Is, gamma=m.gs, ld_Wb=m.ld.tolist(), lq_Wb=m.lq.tolist(), torque_Nm=m.T.tolist()))
        import em_loss
        store("losses", em_loss.losses(log))
        weak = {}
        for n, rpm in (("w120", 12000), ("w180", 18000)):
            e = min(env, key=lambda x: abs(x["rpm"] - rpm))
            weak[n] = dict(I=round(e["I_rms"]), gamma=round(e["gamma"], 1), rpm=rpm)
        store("weak", weak)
        run([("point", w["I"], w["gamma"], 1.0, True, None) for w in weak.values()], p, "field weakening")
        # 4. the same point on other meshes
        run([("point", 500, best["500"], f, False, None) for f in (1.6, 1.25, 0.8, 0.65)], p, "mesh refinement")
        # 5. the bridge
        b0 = L.ROTOR["bridge"]
        have = {json.dumps(x["change"]): x for x in (store("bridge") or [])}
        todo = [("bridge", dict(bridge=b)) for b in (0.6, 0.8, 1.0, 1.2, 1.4, 1.6, 1.8, 2.0, 2.2)]    # at 2.4 the barrier has eaten the magnet's shoulder
        for k, v in run([t for t in todo if json.dumps(t[1]) not in have], p, "bridge curve").items():
            have[json.dumps(v["change"])] = v
        store("bridge", sorted(have.values(), key=lambda x: x["change"]["bridge"]))
        have = {json.dumps(x["change"]): x for x in (store("post") or [])}
        todo = [("bridge", dict(post=b)) for b in (1.6, 2.0, 2.4, 2.8, 3.2, 3.6, 4.2)]
        for k, v in run([t for t in todo if json.dumps(t[1]) not in have], p, "post curve").items():
            have[json.dumps(v["change"])] = v
        store("post", sorted(have.values(), key=lambda x: x["change"]["post"]))
        log("chosen bridge", b0)
    if not stop():
        pack(raw=False)                                       # what is asked for first is out before the long tail
        import stress as S
        S.export(store("bridge"), store("post"))
        checks()
    # 6. every grid point with its four packs, for the tables
    with pool() as p:
        run([("packs", I, g) for I in F.CURRENTS for g in F.GAMMAS if "Tpack" not in (F.load_point(I, g) or {"Tpack": 0})], p, "packs of the grid")
    if not stop():
        pack()
        checks(("motor",))
    log("sweep ends", "(stopped)" if stop() else "")


def main(argv):
    WORK.mkdir(parents=True, exist_ok=True)
    if "--quick" in argv:
        quick()
    elif "--pack" in argv:
        pack()
    elif "--sweep" in argv:
        os.environ["MOTOR_GUARD"] = "1"                   # the workers inherit it
        globals()["GUARD"] = True
        PID.write_text(str(os.getpid()))
        try:
            sweep()
        except Exception:
            log("FAILED", traceback.format_exc())
            raise
    elif "--read" in argv:
        import em_export as X
        a = X.read_raster("a500", 1, 0, F.GEN)
        i, j = 400, 200
        r, th = X.R0R + (i + 0.5) / 512 * (X.R1R - X.R0R), (j + 0.5) / 512 * 45
        print("rotor steel, 500 A, step 0, r %.2f mm, %.2f deg: B = (%.3f, %.3f) T, A = %.3f mWb/m" % (r, th, *a[i, j]))
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
