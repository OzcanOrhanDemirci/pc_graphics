# After the running motor: the efficiency map, the stator's hold mended, light load

Özcan, 22 Dec 2026, after the running motor's film: *"O zaman 4ün zorluğuna bulaşmayalım. İlk 3 maddeyi yap. En iyi yapabileceğin
şekilde."* Same motor. No part beyond what a better hold needs, no sound, no design sliders. The running motor (`RUNNING.md`) goes to
his shortcut first; then 1, 2 and 3 in this order.

**1 and 2 are done and the scene is whole with them.** 3 is not begun and not promised: on 22 December he put it off until he has looked at
the scene again (*"iptal edebiliriz. Zaten güzel oldu ya geliştirmenin sınırı yok. Ama duruma göre karar veririz."*). Its plan and what the
research found are kept below for the case that he wants it.

The measure stays: a motor engineer finds nothing false, and Özcan and his uncle see within seconds what is going on. Each of the three
is one button or one key; nothing opens by itself.

## 1. The efficiency map: done, 22 December

`V` or the button; `motor_map.*`, `MotorRun::sheet()`, `lasting()`; numbers without a card by `--map-test`; the panel in every state by
`--autotest-only motor/harita --hidden`. Left out on purpose: lines of equal power and the line where the field starts to be weakened (the
map says more with fewer lines). The heat's limit is the drive's own rule settled, so the point comes to rest on the dashed line by itself.

What the Prius check brought (`map_prius.py`, 428 points, nothing adjusted, the ripple of its 500 V inverter computed): efficiency 1.0 points
too high above 200 Nm, 6.5 up to 40 Nm. What is missing has the shape of a drag of 1.5 Nm at every speed to 3,900 rpm: oil in the measured
motor's casing, the torque sensor's zero; the report does not let them be told apart, and nothing is fitted to it. Beside the 2012 Leaf's
printed contours (another motor, dry, water jacket) our map stood within a point above 80 Nm and 1 to 8 points higher at 20 Nm before the
ripple was in it: light load is where a real motor loses more than this one says, and the panel says that.

**Light load, done the same day** (his word: "Hafif yükü yap"). The one real loss that was missing for our own motor is the inverter's
ripple, 10 kHz assumed: `em_ripple.py` solves the field for it, `run_map.py` tables it (`pwm_*`), `short()` corrects a short magnet's own
currents. Efficiency: town 92.3, motorway 94.9, hill 95.8, top speed 92.9, full load 92.8 %. It brought the heat that ends the hill
(`RUNNING.md`, the load): 291 W in the magnets and a rotor without cooling. Held against KIT's measured motor (81 W by a ripple of that size;
ours 94 W) on the map's page of the checks.

## 2. The stator's hold, before and after: done, 22 December

Key 6 or Show > Hold: `motor_hold.*`, `hold.py`, `run_hold.json`, `docs/motor/dogrulama_tutus.json`; the panel by `--autotest-only motor/tutus --hidden`.
The scene's motor is the mended one everywhere; the old hold lives only in the left half of that view.

| 350 Nm, the motor bolted to its gearbox | two set screws (before) | the flange (now) |
|---|---|---|
| stiffness, own frequency | 2.3e6 Nm/rad, 497 Hz | 1.8e7, 1,338 Hz |
| orders 24 and 48 meet it at | 1,244 and 622 rpm | 3,345 and 1,672 |
| swing of the sleeve at 1,250 rpm | 4.5 um | 0.08 |
| its worst | 4.5 um at 1,250 | 1.9 at 3,350 |
| when driving turns to braking (20 ms) | jumps 0.19 mm, strikes both dogs with 3.9 kN, as if dropped from 1 mm; 139 of the 364 MPa the hole bears | moves 3 um |
| safety against slipping, friction 0.12 / 0.05 | - | 3.8 / 1.6 at peak torque and its swing |

The strike rattles and marks the hole's rim, it does not break it: no card may say it does. The flange has a peak of its own at 3,350 rpm, and that is
said. A dead short near 10,000 rpm rings the joint to 1,600 Nm (two phases 2,400): with the weakest clamping the faces may slide 14 um,
harmless in a motor that stops then, so no dowels; two of the ten holes are made close and give the angle. The cure's source is a series
motor of our build, the BMW i3 taken apart at Oak Ridge (FY2016 EDT annual report, p. 200, fig. 4-8): a flange in one piece with the sheath.
Friction is taken low because it was measured to fall from 0.20 at 1 MPa to 0.046 at 5 MPa, electrical steel against 6082-T6 (Al Haddabi et
al. 2026). No measured case of either hold was found: both are computed, and the fifth page of the checks says so.

## 3. "Bir şeyi boz": a plan only, his word decides whether it is made

One row of buttons, one fault at a time, the same button heals it. For each: what is seen on the parts (the views that exist), what the
drive does about it, and one line **"Motorun elektroniği ilk şunu fark eder"** (never "sürücü": it reads as the driver). True ones only, in this order; the last two only if they hold.

| fault | carried by | what must come out |
|---|---|---|
| **The water stops** | the heat network: the stream gone, the water in the jacket a capacity that warms to boiling and is said to | time to the first limit on every road, the power the drive still allows, where it settles; town goes on, the hill, which ends after 21 minutes with the water running, ends sooner |
| **A phase opens** | the field solver with i_U = 0, i_V = -i_W (the eighth of the motor still repeats): torque over the turn, tooth forces; the vibration tables for it | torque pulses to nothing eight times a turn, mean at most 1/sqrt 3 for the same peak current; the drive sees it within a turn of the field and switches off; what the shaft and the stator feel until then |
| **A magnet weakens** | the whole ring, no symmetry left (the independent solver has that mesh; ours does an eighth): one pole's magnets at 70 % | a pull to one side that turns with the rotor (N, and what the bearings and the shaft make of it), less voltage at rest, more current for the same torque; the two parallel paths no longer equal, a current circles between them |
| **A bearing wears** | the ball's passing frequencies exactly; the housing's answer to a blow; the friction's heat | frequencies are true, the size comes from the measured 6206 below; last, and left out if it cannot be shown truly |

*What is only calculated says so on the screen, in plain Turkish:* the water stopping and the sideways pull of one weak pole have no
published measurement to be held against ("Bu yalnız hesap: ölçülmüş bir örneğini bulamadık"). The bearing says that its size was measured
on a small motor with steel balls.

*Protections* are said as what such drives do in general, with a source each, never as a fact about a make of car.

*Measured, to hold the faults against* (found by the research, `C:/dev/parca-tezgah/arastirma/tutus_ve_ariza.md`, papers beside it; those
marked + were looked up in the paper itself, the others are to be before they are used):
- Open phase: found after 12 to 30 % of a turn of the current, 2.5 to 6 ms (Gmati et al. 2024 +); the two phases left stand at 180
  degrees and the torque swings by 114 to 138 % (Gerdstigen, Lund 2026); such drives then let the motor run free below a speed and short
  it above.
- Weak magnets: a prototype half-lost by heat had 19 to 28 % less voltage at rest (Nair, Sheffield 2017 +); one magnet missing in a machine
  with parallel branches cost 2 % of the voltage but let currents circle that ruined the efficiency at light load (Rasid et al. 2023). Nobody
  publishes the sideways pull of one weak pole in an eight-pole car motor: ours is then a calculation without a measurement, and says so.
- Bearing: a size exists. On a 6206, our non-drive end's own size, a groove in the outer ring raised the vibration from 4.1 to 7.8 and 10.4
  mm/s at 2,909 rpm and the ball-passing line from 0.006 to 1.5 and 5.4 g (Zhou et al. 2023 +): steel balls and a 3 kW motor, so the ratio is
  worth more than the size.
- Water: 180 C at the end winding after 95 s at peak power with the water running (200 kW, Tang et al. 2023). No measured case of the water
  stopping was found: ours rests on the heat network that agrees with the Leaf.

If it is made: the lead has the scene (panel, faults, texts), the running model and the looking; one helper the faults' fields (open phase, then the
weak pole), standing alone, new files only, `run_` names, the rules of `RUNNING.md`. The research with sources is done (Antigravity, 22 Dec).
