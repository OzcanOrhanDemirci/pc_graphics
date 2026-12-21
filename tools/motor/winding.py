"""Scene "motor": the electrical design of the hairpin winding, and its proof.

48 slots, 8 poles, 3 phases (q = 2), 6 layers, 2 parallel paths a phase, star connected; 144 hairpins.

The connection is a two-path wave winding with a reversal at the bore, the kind this class of machine really uses:

  * Every hairpin is a standard one: a full pole pitch (6 slots) between the two layers of a pair (1-2, 3-4, 5-6).
    No pin of span 5 or 7, no crossing in the crown: three shapes make all 144.
  * At the weld end the legs are twisted three slots, odd layers one way, even layers the other, so that at each of 48
    *rows* six ends stand in line, one behind the other: 1-2, 3-4, 5-6 are welded.
  * Left like that the winding would be closed rings of 8 conductors, four a phase in every layer pair. A path is made
    of six of them:  it enters at the outermost layer (6), goes once round in layers 6-5, and where the ring would close
    the ends are welded one layer further in (5-4 instead of 5-6): once round in 4-3, 3-2, once round in 2-1.
  * There, at the bore, one jumper (five or seven slots long, a "layer 0" inside the crown) carries the path over to the
    other slot of the phase belt and turns it round: it runs back the other way, 1-2, 2-3, 3-4, 4-5, 5-6, and comes out
    at layer 6 again. The two paths of a phase use the two slots of the belt in the opposite order.
  * So all twelve leads are at the outside: two phase leads side by side for each phase, two neutrals beside them.

Special parts: 6 jumpers (3 of span 5 nested in 3 of span 7) and 12 rows welded 2-3, 4-5 instead of 1-2, 3-4, 5-6.

What prove() shows by walking every path through pins and welds is printed when this file is run, and written with the
table to assets/motor/gen/winding.json. winding_geom.py makes the shapes from the same functions.

Slots, layers and angles as in dims.py: slot k at k * 7.5 degrees, layer 1 at the air gap. A current is positive when it
flows towards +z (from the weld end to the crown). Row r of the weld end stands at r * 7.5 degrees.
"""
import json
from cmath import exp, phase as arg
from collections import Counter, defaultdict
from math import cos, degrees, pi, radians, sin
from pathlib import Path

try:
    import dims as D
except ImportError:
    from . import dims as D

S, P2, LAYERS, SPAN = D.SLOTS, D.POLES, D.LAYERS, D.PITCH       # 48, 8, 6, 6
TWIST = SPAN // 2                                              # slots a leg is twisted at the weld end
PAIRS = LAYERS // 2

# The phase belts: the first of the two neighbouring slots (mod 12) that carry +U, +V, +W. U, V, W follow one another
# towards +theta, so the field turns counter-clockwise seen from the drive end, as lamination.py's rotor does. Which
# belt is called U is free; this choice puts V's leads under the middle terminal (row 11 and 12, the top) and lets the
# terminals read U, V, W along +x.
BELT0 = dict(U=4, V=8, W=0)

# Where each phase is opened. `lead` is the row of its first phase lead (the second is the next row); `side` says on which
# side of them the path turns back, i.e. where its two neutral leads stand: rows lead + 6, lead + 7 (+1) or lead - 6,
# lead - 5 (-1). U and W mirror each other about the top, nothing overlaps, and the terminals' joints stay clear of welds.
OPEN = dict(U=dict(lead=19, side=+1), V=dict(lead=11, side=-1), W=dict(lead=3, side=-1))


# ------------------------------------------------------------------------------------------------- the table, by rules
def belt(slot):
    """(phase, sign) of a slot: every layer of a slot belongs to one phase."""
    for ph, k in BELT0.items():
        d = (slot - k) % 12
        if d in (0, 1):
            return ph, +1
        if d in (6, 7):
            return ph, -1
    raise AssertionError(slot)


def belt_position(slot):
    """0 or 1: the first or the second slot of its belt."""
    return (slot - BELT0[belt(slot)[0]]) % 6


def row_of(slot, layer):
    """The weld row a conductor's end is twisted to: odd layers towards -theta, even layers towards +theta."""
    return (slot + (-TWIST if layer % 2 else TWIST)) % S


def slot_at(row, layer):
    """The slot whose conductor of this layer ends at a weld row."""
    return (row + (TWIST if layer % 2 else -TWIST)) % S


def pins():
    """The 144 hairpins: leg `a` in the odd layer of a pair at slot x, leg `b` in the even layer at slot x + 6."""
    return [dict(id=48 * (j - 1) + x, pair=j, a=(x, 2 * j - 1), b=((x + SPAN) % S, 2 * j)) for j in range(1, PAIRS + 1)
            for x in range(S)]


def open_rows():
    """row -> dict(phase, path, end): the twelve rows where a path begins or ends."""
    out = {}
    for ph, o in OPEN.items():
        l1, l2 = o["lead"], o["lead"] + 1                       # phase leads of path 1 and path 2
        assert belt(slot_at(l1, 6)) == (ph, 1) and belt_position(slot_at(l1, 6)) == 0, "a lead must sit on a + slot"
        n1, n2 = (l1 + 7, l2 + 5) if o["side"] > 0 else (l1 - 5, l2 - 7)     # where path 1 and path 2 turn back
        for row, path, end in ((l1, 1, "phase"), (l2, 2, "phase"), (n1, 1, "neutral"), (n2, 2, "neutral")):
            out[row % S] = dict(phase=ph, path=path, end=end, partner=(n1 if path == 1 else n2) % S if end == "phase"
                                else (l1 if path == 1 else l2) % S)
    assert len(out) == 12, "leads overlap"
    return out


def welds():
    """Every joint of the weld end: dict(row, layers, kind). kind "pins": two pin ends; "jumper": layer 0 (a jumper's
    end) on layer 1; "lead": layer 6 on layer 7 (a finger of a phase bar or of the star bar)."""
    op, out = open_rows(), []
    for r in range(S):
        if r in op:
            out += [dict(row=r, layers=(0, 1), kind="jumper"), dict(row=r, layers=(2, 3), kind="pins"),
                    dict(row=r, layers=(4, 5), kind="pins"), dict(row=r, layers=(6, 7), kind="lead")]
        else:
            out += [dict(row=r, layers=(l, l + 1), kind="pins") for l in (1, 3, 5)]
    for i, w in enumerate(out):
        w["id"] = i
        w["phase"] = belt(slot_at(w["row"], 1))[0]
    return out


def jumpers():
    """The six reversal jumpers: from the row where a path arrives at layer 1 to the row where it starts back."""
    out = []
    for r, o in sorted(open_rows().items()):
        if o["end"] == "phase":
            d = (o["partner"] - r + S // 2) % S - S // 2
            out.append(dict(phase=o["phase"], path=o["path"], rows=(r, o["partner"]), span=d))
    return out


# --------------------------------------------------------------------------------------------- the proof: walk the copper
def walk():
    """Follows the current from each phase terminal to the star point through the joints alone (nothing here knows how
    the table was made). Returns {(phase, path): [(slot, layer, direction), ...]}."""
    crown, weld_end = {}, {}
    for p in pins():
        assert p["a"] not in crown and p["b"] not in crown
        crown[p["a"]], crown[p["b"]] = p["b"], p["a"]
    jump = {}
    for j in jumpers():
        jump[j["rows"][0]], jump[j["rows"][1]] = j["rows"][1], j["rows"][0]
    leads = {}
    for w in welds():
        r, (i, k) = w["row"], w["layers"]
        if w["kind"] == "pins":
            a, b = (slot_at(r, i), i), (slot_at(r, k), k)
            assert a not in weld_end and b not in weld_end
            weld_end[a], weld_end[b] = ("pin", b), ("pin", a)
        elif w["kind"] == "jumper":
            weld_end[(slot_at(r, 1), 1)] = ("pin", (slot_at(jump[r], 1), 1))
        else:
            weld_end[(slot_at(r, 6), 6)] = ("lead", r)
            leads[r] = (slot_at(r, 6), 6)
    assert len(crown) == len(weld_end) == S * LAYERS
    op, paths = open_rows(), {}
    for r, o in op.items():
        if o["end"] != "phase":
            continue
        c, seq = leads[r], []
        while True:
            seq.append((*c, +1))                    # in at the weld end, up to the crown
            c = crown[c]
            seq.append((*c, -1))                    # over the crown, down again
            kind, nxt = weld_end[c]
            if kind == "lead":
                assert op[nxt] == dict(phase=o["phase"], path=o["path"], end="neutral", partner=r), "ends elsewhere"
                break
            c = nxt
            assert len(seq) <= S * LAYERS, "the path never ends"
        paths[o["phase"], o["path"]] = seq
    return paths


def emf(seq, order):
    """The voltage phasor of a path for a field of `order` pole pairs round the bore (the fundamental: order 4)."""
    return sum(d * exp(1j * order * radians(D.slot_angle(s))) for s, _, d in seq)


def prove(verbose=True):
    say = print if verbose else (lambda *a: None)
    paths = walk()
    out = {}
    used = Counter((s, l) for seq in paths.values() for s, l, _ in seq)
    assert len(used) == S * LAYERS and set(used.values()) == {1}, "a conductor is missed or used twice"
    say(f"conductors: {len(used)} of {S * LAYERS}, each used once; pins {len(pins())}, all of span {SPAN}; "
        f"joints {len(welds())}")
    for (ph, k), seq in sorted(paths.items()):
        assert len(seq) == S, (ph, k, len(seq))
        for s, l, d in seq:
            assert belt(s) == (ph, d), ("current against its belt", ph, k, s, l, d)
    say(f"paths: {len(paths)}, every one {S} conductors in series; {2 * S} conductors a phase; every current agrees with "
        "its phase belt")
    pp = P2 // 2
    ref = {}
    for (ph, k), seq in sorted(paths.items()):
        layers = Counter(l for _, l, _ in seq)
        place = Counter(belt_position(s) for s, _, _ in seq)
        cell = Counter((l, belt_position(s)) for s, l, _ in seq)
        pole = Counter(((s - BELT0[ph]) % S) // SPAN for s, _, _ in seq)
        assert set(layers.values()) == {S // LAYERS} and len(layers) == LAYERS
        assert place[0] == place[1] == S // 2
        assert set(cell.values()) == {4} and len(cell) == 2 * LAYERS
        assert set(pole.values()) == {S // P2} and len(pole) == P2
        ref[ph, k] = [emf(seq, n) for n in range(1, S + 1)]
    worst = max(abs(ref[ph, 1][n] - ref[ph, 2][n]) for ph in "UVW" for n in range(S))
    assert worst < 1e-9
    say(f"balance: every path has {S // LAYERS} conductors in each layer, {S // 2} in each slot of the belt, 4 in each "
        f"(layer, slot of the belt) cell, {S // P2} under each pole")
    say(f"         the two paths' voltages agree for every field harmonic of 1..{S} pole pairs (largest difference "
        f"{worst:.1e} conductor): nothing drives a circulating current")
    ecc = max(abs(ref[ph, k][n - 1]) for ph in "UVW" for k in (1, 2) for n in (pp - 1, pp + 1))
    assert ecc < 1e-9
    say(f"         an eccentric rotor's side fields ({pp - 1} and {pp + 1} pole pairs) give {ecc:.1e}: each path goes "
        "round the whole bore")
    ang = {ph: degrees(arg(ref[ph, 1][pp - 1])) for ph in "UVW"}
    for a, b in ("UV", "VW", "WU"):
        assert abs((ang[b] - ang[a] - 120 + 180) % 360 - 180) < 1e-9
    kw = {n: abs(emf(paths["U", 1], pp * n)) / S for n in (1, 3, 5, 7, 11, 13)}
    assert abs(kw[1] - cos(radians(15))) < 1e-12
    say("phases: U, V, W 120 electrical degrees apart towards +theta; winding factors " +
        ", ".join(f"{n}: {v:.4f}" for n, v in kw.items()))
    # the largest share of the phase voltage between two conductors that touch in a slot
    place = {(s, l): (i + 0.5) / S for seq in paths.values() for i, (s, l, _) in enumerate(seq)}
    touch = max((abs(place[s, l] - place[s, l + 1]), s, l) for s in range(S) for l in range(1, LAYERS))
    say(f"insulation: two conductors that touch in a slot always belong to one phase; at most {touch[0] * 100:.0f} % of the "
        f"phase voltage stands between them (slot {touch[1]}, layers {touch[2]}-{touch[2] + 1}); the liner sees the whole")
    jm = jumpers()
    rows = [r % S for j in jm for r in range(min(j["rows"][0], j["rows"][0] + j["span"]),
                                             max(j["rows"][0], j["rows"][0] + j["span"]) + 1)]
    assert max(Counter(rows).values()) == 2, "jumpers cross"
    say("jumpers: " + ", ".join(f"{j['phase']}{j['path']} rows {j['rows'][0]}-{j['rows'][1]} (span {abs(j['span'])})"
                                for j in jm))
    op = open_rows()
    say("leads: " + ", ".join(f"{ph}{k} in at row {next(r for r, o in op.items() if (o['phase'], o['path'], o['end']) == (ph, k, 'phase'))}"
                              f", out at row {next(r for r, o in op.items() if (o['phase'], o['path'], o['end']) == (ph, k, 'neutral'))}"
                              for ph in "UVW" for k in (1, 2)))
    out.update(conductors=len(used), pins=len(pins()), joints=len(welds()), series_per_path=S, conductors_per_phase=2 * S,
               winding_factors={str(k): round(v, 5) for k, v in kw.items()}, path_voltage_difference=worst,
               eccentric_field_response=ecc, largest_touching_voltage_share=round(touch[0], 4),
               balance="perfect: equal shares of every layer, of both slots of the belt and of every pole")
    return paths, out


def table():
    """Everything the geometry and the scene need, ready for json."""
    paths, proof = prove(verbose=False)
    where = {(s, l): (ph, k, i, d) for (ph, k), seq in paths.items() for i, (s, l, d) in enumerate(seq)}
    op = open_rows()
    P = []
    for p in pins():
        ph, k, i, d = where[p["a"]]
        ph2, k2, i2, _ = where[p["b"]]
        assert (ph, k) == (ph2, k2) and abs(i - i2) == 1
        ra, rb = row_of(*p["a"]), row_of(*p["b"])
        assert not (ra in op and rb in op)
        P.append(dict(id=p["id"], pair=p["pair"], a=dict(slot=p["a"][0], layer=p["a"][1], row=ra),
                      b=dict(slot=p["b"][0], layer=p["b"][1], row=rb), span=SPAN, phase=ph, path=k,
                      series=[min(i, i2) + 1, max(i, i2) + 1], from_leg="a" if i < i2 else "b",
                      type="open_a" if ra in op else "open_b" if rb in op else "standard"))
    W = []
    for w in welds():
        ends = [dict(slot=slot_at(w["row"], l), layer=l) if 1 <= l <= LAYERS else dict(layer=l) for l in w["layers"]]
        k = next(where[e["slot"], e["layer"]][1] for e in ends if "slot" in e)
        W.append(dict(id=w["id"], row=w["row"], angle=w["row"] * 360.0 / S, layers=list(w["layers"]), kind=w["kind"],
                      ends=ends, phase=w["phase"], path=k))
    return dict(slots=S, poles=P2, layers=LAYERS, phases=3, parallel=D.PARALLEL, connection="star",
                belts=[dict(slot=s, phase=belt(s)[0], sign=belt(s)[1]) for s in range(S)],
                pins=P, welds=W, jumpers=[dict(j, rows=list(j["rows"])) for j in jumpers()],
                leads=[dict(row=r, angle=r * 360.0 / S, slot=slot_at(r, 6), layer=6, **{k: o[k] for k in ("phase", "path", "end")})
                       for r, o in sorted(op.items())],
                paths=[dict(phase=ph, path=k, conductors=[list(c) for c in seq]) for (ph, k), seq in sorted(paths.items())],
                proof=proof)


def save(out=None):
    out = Path(out) if out else Path(__file__).resolve().parents[2] / "assets" / "motor" / "gen"
    out.mkdir(parents=True, exist_ok=True)
    t = table()
    (out / "winding.json").write_text(json.dumps(t, ensure_ascii=False), encoding="utf-8")
    return t


if __name__ == "__main__":
    prove()
    t = save()
    kinds = Counter(w["kind"] for w in t["welds"])
    print("pins by type:", dict(Counter((p["pair"], p["type"]) for p in t["pins"])))
    print("joints by kind:", dict(kinds))
    print("written: assets/motor/gen/winding.json")
