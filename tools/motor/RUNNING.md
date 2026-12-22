# The motor running: the agreement between the hands

`DESIGN.md` is the sheet for the motor as an object. This one is for the motor at work: one button, **Çalıştır**, and
every part answers to it, whatever state the wheel has left the motor in (closed, half open, laid out in pieces). What
moves, trembles or warms does so from a calculation. No new part and no new motor.

## What he asked, and what the picture must do

Özcan, 22 December: *"Motoru parçalar canlı çalışırken de göstermek. Yani bir buton: Çalıştıra basıyoruz ve hangi durumdaysa
mouse tekerleğiyle açılmış veya kapalı durumda, çalışınca verdiği tepki. [...] Bu motor aktifken ne tepki veriyor, parçaların
her biri nasıl bundan etkileniyor simülasyon olarak bunu da gösterelim. Bazı parçalar çalışmaya bağlı doğrudan bir şeyden
etkilenmiyor olabilir, onlarda sıcaklık gibi genel durum falan bakarsın. Asıl çalışan kısımlar nasıl çalışıyorsa işte
titriyor mu dönüyor mu falan gerçek mühendislik ile onu simüle edelim."*

Two readers. A motor engineer finds nothing false: every number is marked computed, assumed or published, and what can be
held against a measurement is. Özcan's uncle understands within seconds what runs and what suffers. No gauges and no
game panel: numbers live in plain sentences, on the cards, and in the scales beside a coloured view.

## Time

- **The motor's clock** (`t`): everything slow runs on it, speed, torque and temperatures alike, so that the heat always
  belongs to the load shown. It runs at 1x while the speed changes; once the speed is steady it hurries, up to 60x, held
  back so that nothing warms faster than about 6 K a second of watching. The rate in force stands on the screen.
- **Slow motion** (`N`): what is fast (turning, currents, trembling) is looked at N times slower, as under a stroboscope:
  the shown angle advances by w dt / N. N from 100 to 20,000, his to change; 500 to begin with, 1,000 in the trembling
  view, whose orders are 8 to 48 a turn (at 6,000 it stood still to the eye, at 2,000 it breathed). One plain sentence says both: "Dönüşü 500 kat yavaş, ısınmayı 60 kat hızlı izliyorsun."

## The load: a car on a road

Mass 1,850 kg (rotating parts add 5 %), rolling resistance 0.010, drag area 0.57 m2, air 1.2 kg/m3, wheel radius 330 mm, one
gear 9:1 at 97 %: all assumed, of the class such a motor drives. Speed in rpm = km/h x 72.34. Duties, held as steady states. The hill is a
test load we chose, 28 km at 10 %, and no road that exists; the scene says so:

| id | what | rpm | Nm |
|---|---|---|---|
| `sehir` | 50 km/h, flat | 3,617 | 9 |
| `otoyol` | 130 km/h, flat | 9,405 | 24 |
| `yokus` | 80 km/h, 10 % grade, a 1,500 kg trailer (its own drag area 0.9 m2) | 5,787 | 153 |
| `sonhiz` | 249 km/h, the motor's speed limit | 18,000 | about 69 |
| `tamyuk` | held at full power on a test bench | 6,300 | 348, until something reaches its limit and the power is cut back |

Near a limit the drive cuts **power**, not torque (`MotorRun::allowed`): all of the greatest power until ten kelvins before the limit, none at
it. A hill asks nearly the same torque at every speed, so a car whose torque is cut only slows until it nearly stands (it fell from 80 to 16
km/h and climbed back); one whose power is cut slides to the speed that power climbs at. `yokus` therefore ends: 21 minutes and 2,800 m of
climb, then 38 km/h (`lasted()`, `climbed()`, and the scene's one sentence).

Pressing the button pulls the car away at the torque limit to the duty's speed and holds it there; pressing it again
brakes with the motor as a generator (at most 2.5 m/s2 of the car) to a stop, where the parts go on cooling. So the one
button already plays start, pull away, cruise, brake. The first duty is `yokus`, where something is seen to suffer: on the
motorway such a motor is at its ease.

Every part laid out in pieces lives what it would live in the assembled motor, and the screen says so.

## Who makes what

| Hand | Files | What |
|---|---|---|
| the lead | `src/scenes/motor/`, `scenes/motor*.json`, `scenes/motor.cfg` | the live simulation (`motor_run.*`), kinematics, pictures, interface, merging |
| `isi` | `tools/motor/run_map.py`, `thermal.py` | the operating map with every loss, the thermal network, their checks |
| `titresim` | `tools/motor/vibration.py` | magnetic forces on the teeth, the elastic answer, natural frequencies, unbalance, their checks |
| `kartlar` | `scenes/motor_running.json` | for every part: "çalışırken buna ne oluyor?" in one sentence with its live numbers |

New files only. `assets/motor/gen` is shared with the program his shortcut opens: **nothing that already stands there is
written again**; new files start with `run_`. Checks go to `docs/motor/dogrulama_<hand>.json` in the form of
`docs/motor/dogrulama.json` (`verify.py`, `entry()`). The solved field states are in
`C:/dev/parca-tezgah/manyetik/states` (`field.WORK`); set the path from an environment variable, never in committed code.

## Frames

The motor's own (`dims.py`): z the axis, +z the drive end, slot 0's middle on +x, angles counter-clockwise seen from +z.
Rotor angle `th`: pole 0's d axis from +x, the field's own zero (`field.py`). Forward turning is th growing. Phase
currents as in `field.py`, CURRENTS: i_U = I sqrt2 cos(4 (th - 11.25 deg) + 90 deg + gamma), V and W 120 and 240 degrees later.
Generating at the same speed is the mirror picture: gamma' = 180 deg - gamma, B(phi, th) mirrored from (-phi, -th).

## Files

**`run_map.json`** (`isi`): `rpm` [0 .. 18000 by 500], `torque_Nm` [-350 .. 350 by 10 or finer near 0]; `max_torque_Nm` per rpm;
tables [torque][rpm] with no gaps (outside the envelope: the envelope's own value): `I_rms`, `gamma_deg`, and `loss_W`, an
object of tables, one for each electromagnetic loss, at the reference temperatures: `cu_slot_1` .. `cu_slot_6` (a layer
each, 1 at the gap, with what alternating current adds), `cu_end_de`, `cu_end_nde`, `cu_leads`, `fe_teeth`, `fe_yoke`, `fe_rotor`,
`magnets`, and what the inverter's ripple adds (`em_ripple.py`): `pwm_teeth`, `pwm_yoke`, `pwm_rotor`, `pwm_magnets`, `pwm_copper` (its share by
layer in `pwm_copper_by_layer`, the assumed frequency in `switching_Hz`); `loss_rpm_W`, per rpm: `bearing_de`, `bearing_nde`, `seal`, `gap_air`, `end_air`,
`resolver`. `reference`: the copper's and magnets' temperatures the tables are at, and how each copper loss follows its
temperature (the DC part grows with resistance, the eddy part falls with it).

**`run_thermal.json`** (`isi`): a network, generated from `dims.py`, that the scene integrates every frame.
`domains`: `[{name, r: [..], z: [..], first}]`, a tensor grid of nodes, node = first + iz * len(r) + ir (a domain of one node is
fine); the scene paints a part with its domain's temperatures at the surface point's own (r, z). Domains may overlap in
space (copper and teeth share the slot region). `C` [J/K] per node; `edges` [a, b, G W/K]; `edges_rpm` [a, b, scale, law] with
`laws` [{name, rpm, value}]; `flow` [a, b, W/K]: b is fed by a (the coolant along its channel); `fixed` [{node, T, name}];
`sources`: loss name -> [[node, share], ..]; `parts`: a part's name pattern -> its domain; `probes`: the names below -> the
nodes and how (`max`, `mean`); `limits`: name -> {probe, T, kind, source}. At most about 1,500 nodes and 6,000 edges.

**`run_vibration.json` + `run_vibration.bin`** (`titresim`): see its section below.

**`scenes/motor_running.json`** (`kartlar`): `[{part: [patterns], tr, en, live: [{tr, en, q, unit, digits, src}]}]`, first match
wins. `{expr|digits}` inside a sentence and `q` are formulas over the names below: + - * / ^, brackets, `min max abs sqrt`.

## Names the formulas may use (the scene keeps them current)

`rpm`, `w` (rad/s), `torque` (Nm, negative when generating), `kW` (at the shaft), `kW_in` (electric), `loss` (W, all), `eff` (%), `amps`
(rms), `amps_peak`, `hz` (electrical), `kmh`, `on` (0/1), `t` (s), `N`; `loss.<name>` for every loss above; `T.<probe>` in C; `stress.bridge`,
`stress.bore`, `fit.pressure` (MPa, at the present speed); `vib.<name>` and `force.<name>` below; `limit.<name>`.

Probes (`isi` fills every one): `winding_hot`, `winding_slot`, `winding_end_de`, `winding_end_nde`, `ntc`, `liner`, `tooth`, `yoke`, `sleeve`,
`housing`, `shield_de`, `shield_nde`, `bearing_de_inner`, `bearing_de_ball`, `bearing_de_outer`, `bearing_nde_inner`, `bearing_nde_ball`,
`bearing_nde_outer`, `seal_lip`, `shaft`, `shaft_spline`, `rotor_iron`, `magnet`, `magnet_hot`, `end_plate_de`, `end_plate_nde`, `resolver_rotor`,
`resolver_stator`, `terminals`, `leads`, `cable`, `coolant_in`, `coolant_out`, `air`.

`vib.*`, peak amplitudes at the present speed and torque: `tooth_tangential`, `tooth_radial`, `yoke`, `sleeve`, `housing` (um), `housing_mm_s`,
`order` (the loudest, per turn), `order_hz`, `rotor_um` (the unbalance's orbit), `stator_twist_um` (the whole stator turning in its hold, the flange).
`force.*`: `tooth_pull_N`, `tooth_pull_swing_N` (radial, mean and swing, one tooth, whole stack), `tooth_push_N` (tangential, peak),
`wire_N` (the push on one bar in its slot, peak), `unbalance_N`, `bolt_friction_N` (what the faces under one of the ten
bolts carry of the torque's reaction, its swing included).

## The trembling

Forces: Maxwell's stress in the air gap from the solved states, integrated per tooth pitch, each of the four packs at
its own skew and then averaged along the stack (the average drives the plane's motion). At constant speed the picture
repeats every two slots (15 degrees) of rotor travel, so the force on cell c (two teeth) at angle th is cell 0's at th - 15 c deg:
only orders k = 8, 16, 24 .. per turn exist, and a cell with a phase shift of k x 15 degrees between its sides (cyclic
symmetry) holds the whole ring.

Answer: linear elasticity in the plane on the true sheet outline, with copper and insulation as soft mass in the slot,
sleeve, water, housing ring; harmonic, damped, solved for each order and speed. The same cell with a phase of m x 15 degrees
gives the free ring's natural frequencies m = 0, 2, 3, 4 .. to hold against published measurements. The breathing mode
(m = 0) lies near 6 to 8 kHz for such a stator: order 24 and 48 cross it within the speed range, which is the whine engineers
know, and passing it while pulling away should be seen.

Written so that the scene can bend millions of vertices every frame: a few real shapes phi_m(r, phi) common to all orders,
speeds and loads (from an SVD), and complex amplitudes. With c the cell and (r, p) the place inside it,

    d(r, p, c, th) = sum over m of phi_m(r, p) * Re( sum over k of a[rpm][torque][k][m] * exp(i k (th - 15 deg * c)) )

d in micrometres, polar components (radial, tangential). `run_vibration.json`: `orders`, `modes`, `rpm`, `torque_Nm`, the raster (`r_mm`
[nr] uneven allowed, `phi_deg` [np] over 0 .. 15), the tables' places in the `.bin` (offset, shape, float32), `points`: the `vib.*` and
`force.*` names as tables [torque][rpm], `tooth_force`: the forces themselves by order for drawing them, `natural_hz`. Off the
stack's length the shapes fade towards the end shields; the scene does that.

Shown enlarged, the factor standing on the screen. The true amplitudes came out far apart: thousandths of a micrometre on the
housing in town, a tenth on the teeth on a hill, almost two when the whole stator swings on its flange at 3,350 rpm. So the factor follows
the swing (the picture's own swing grows with its power of 0.4), at most 20,000, and in a section the teeth come up to the rotor
in the picture and not into it: 0.8 mm, the air gap, is the most they move. The meshes stay as they are: the eye's rays are moved back by the displacement of what they meet, so bolts, wires and
ribs sway with the ring they sit on. The rotor's orbit is a number on the cards and not drawn, because it would need another
factor in the same picture. In a section across the axis every tooth carries the pull on it as a needle.

## What is shown

- **Any state.** The rotor's parts turn about their own (displaced) axis, cage and balls at their true ratios, each ball
  also about itself. In the metal view copper carries its phase current as blue light and red light grows where it warms, in
  metal that keeps its own grey (amber made bronze of the steel); parts are bent by the trembling.
- **Shut**, almost nothing of it would be seen to move, so a quarter of all that stands still is cut away while it runs, as on a
  showroom's cutaway, the turning parts whole in it. It opens with the button and closes when the wheel opens the motor.
- **Göster:** Metal, Manyetik alan, Gerilme, and new: Sıcaklık, Titreşim. A coloured view has its scale and says its source. The
  temperature's scale belongs to the road (100, 120 or 180 °C at the top) and not to the state: a top that followed the hottest
  part turned all the others colder colours while the copper warmed.
- **The card** answers "çalışırken buna ne oluyor?" first, with live numbers, while the motor runs. A still part is shown still.
- **What suffers most** right now, by its share of its own limit, stands in the sentence at the bottom.
