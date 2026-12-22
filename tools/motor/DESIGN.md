# Scene "motor": the design sheet

One part of a car, taken apart and analysed as pure engineering, live, in our own engine: an electric car's **traction
motor**. The mouse wheel takes it apart and puts it back in the order a workshop (and, further in, the factory) would;
any piece can be looked at from a hand's breadth; its physics is solved and shown on the metal itself.

This sheet is the agreement between the hands that build it. Numbers live in `dims.py`, nowhere else: a script that
needs one reads it from there. If a number there turns out wrong, say so in your report; do not work round it.

## Who looks at it, and what loses him

An engineer who designs these machines at a large car maker leans in to the screen. What wins him is that it is right:
how the part is built and fastened, the order it comes apart in, clearances, fits, tool marks where a tool would have
been, a winding that really carries the current, an analysis whose physics holds. One wrong thing loses him: a bearing
that could not be assembled, a pin that passes through its neighbour, a number without a source, a colour plot that
means nothing. Beauty and correctness are both the job: an old, flat, 2010 look is a failure whatever is under it.

No real brand, and no claim that this is any manufacturer's part. The repository is public: nothing NC or ND, no
personal paths, no copied drawings. Dimensions from standards (ISO, DIN, bearing boundary dimensions) are facts and fine.

## The machine

Interior-permanent-magnet synchronous motor, our own design, of the class cars drive on today: 48 slots, 8 poles,
six-layer hairpin winding, 800 V, 500 A rms, 18,000 rpm, about 350 Nm and 230 kW at peak (our field computation), a water jacket round the stator,
standing alone (two end shields, spline to a gearbox). `dims.py` holds it, with the axes: z is the machine axis, +z the
drive end (DE), -z the non-drive end (NDE: welds, terminals, resolver), y up. Everything is modelled in place, assembled.

## Files

- `dims.py` master dimensions. `pmesh.py` the mesh format, materials, processes, `revolve()`, `extrude()`.
- Every builder writes `assets/motor/gen/<part id>.pmsh` and `<part id>.json` through `Part.save()` (git-ignored: made by
  the scripts). Each script runs alone: `python tools/motor/<script>.py`, and prints what it checked.
- Python 3 with numpy, scipy, numba, shapely, manifold3d, trimesh, matplotlib and scikit-image. Paths in committed code
  are relative to the repository. Scratch files, downloads and previews stay outside the repository.

## What a mesh must be

- **Seen from 5 cm at 1440p** a pixel is about 0.03 mm. Chord error under 0.01 mm on what can be seen (0.004 on
  polished and turned round parts); no facets on a silhouette, no shading seams on smooth surfaces.
- **No knife edges.** Every machined edge is broken (0.2 to 1 mm chamfer or radius), every cast edge and root rounded
  (R1 to R4). Punched sheet and cut wire stay sharp. An unbroken edge is what makes a model look like a model.
- Triangles counter-clockwise from outside, unit normals from the true surface (not averaged across an edge), closed
  bodies (the mass comes from the volume). `Part.check()` tells.
- **Faces say how they were made** (`pmesh.py`, PROCESSES): the material, the process, the frame it ran in and its
  numbers: the lathe's feed and nose radius, the milling cutter's radius and path direction. The renderer draws the
  marks from them, so choose real numbers (finish turning 0.08 to 0.2 mm/rev with a 0.4 or 0.8 nose; a face mill of
  25 to 63 mm radius; ground seats Ra 0.4). Cast skin and machined faces meet at a real edge.
- Triangles: as many as the shape needs and no more. All the parts together about 25 million at most.
- Copies are instances (`instances=` 3x4 matrices taking the modelled one to each place), never merged meshes.

## The metadata of a part (`Part.save(**meta)`)

`group` ("housing", "stator", "winding", "rotor", "bearings", "sensor", "terminals", "fasteners"),
`material` {tr, en} as an engineer writes it ("AlSi10Mg, basınçlı döküm"), `density` g/cm3, `mass_g` from the volume,
`process` {tr, en} one line on how it is made, `fit` {tr, en} how it sits (fit, interference, torque) with real values,
`note` {tr, en} one or two sentences: what it does in the motor and the one thing worth knowing about it. Plain, exact,
no advertising. Turkish with its own letters (ç, ğ, ı, ö, ş, ü). A value that is an assumption says so ("varsayım").

## Who makes what

| Hand | Script | Parts |
|---|---|---|
| `manyetik` | `lamination.py`, `field.py`, `stress.py`, `verify.py` | the laminations' 2D outlines (everyone reads them), the field, the torque, the rotor's stress, the checks |
| `sargi` | `winding.py`, `winding_geom.py` | the winding's connection table and its proof, hairpins with their twist, slot liners, welds, phase leads, star connection |
| `dokum` | `castkit.py`, `castings.py` | `housing`, `shield_de`, `shield_nde`, `terminal_cover`, `resolver_cover` |
| `talasli` | `machined.py`, `bought.py`, `cores.py` | `sleeve`, `shaft`, `stack_nut`, end plates, bearings (rings, balls, cages), resolver, seal, springs, o-rings, bolts, connectors and cables, stator and rotor stacks, single sheets, magnets |
| the lead | `src/scenes/motor/` | the renderer, materials, light, the take-apart sequence, the interface |

## Truths the parts must agree on

- The stator core goes into the cooling sleeve with a shrink fit; the sleeve slides into the housing on two o-rings and
  ends in a flange, one piece with it, that lies between the housing and the DE shield. The shield's ten bolts clamp it
  there, and that friction holds the stator against its torque (`hold.py`); housing, flange and shield share one outline.
- Each end shield is centred by its spigot (the DE one in the flange's recess) and held by ten M8 bolts, longer at the
  DE by the flange; the bearings are pressed on the shaft and slide in
  the shields; the wave spring in the NDE shield preloads both. The DE bearing is held axially between the shaft's
  shoulder and the shield's shoulder.
- Taking apart: resolver cover, resolver stator, the resolver's nut and rotor; the terminal lid, the phase lugs; NDE
  bolts, NDE shield; DE bolts, then the DE shield and the rotor together out towards +z; shield off the bearing, bearings
  off with a puller, stack nut, end plates, the four packs, the magnets out of their pockets axially; the sleeve with
  the stator out of the housing towards +z, the only way its flange leaves open (the leads pass the bore within r 118),
  the core out of the sleeve; and then the factory line backwards: the welds part, the pin
  ends untwist, the hairpins leave the slots axially towards +z, the liners after them, the stack opens into sheets.
- So nothing may lock what has to slide: the winding's crown (+z) must be free to leave through the core's bore side and
  slots only axially; the welded ends (-z), once untwisted and straight, must pass through the lined slots.
