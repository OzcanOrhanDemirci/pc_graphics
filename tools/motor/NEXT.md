# Three things more: the efficiency map, the stator's hold mended, a thing broken

Özcan, 22 Dec 2026, after the running motor's film: *"O zaman 4ün zorluğuna bulaşmayalım. İlk 3 maddeyi yap. En iyi yapabileceğin
şekilde."* Same motor. No part beyond what a better hold needs, no sound, no design sliders. The running motor (`RUNNING.md`) goes to
his shortcut first; then 1, 2 and 3 in this order. What is written here as a decision may be overturned by a calculation, and then this
page is changed.

The measure stays: a motor engineer finds nothing false, and Özcan and his uncle see within seconds what is going on. Each of the three
is one button or one key; nothing opens by itself.

## 1. The efficiency map

*What he sees:* a panel (one key) with speed along the bottom, torque upwards (driving) and downwards (braking), the efficiency as a
filled field with lines at 80, 85, 90, 92, 94, 95, 96, 97 %, and the motor's own point walking over it with a tail while the car pulls
away, cruises and brakes. The five roads stand on it as small marks, so that one sees why the town is worse than the motorway.

*Where it comes from:* `run_map.json` holds every loss over 37 speeds x 77 torques. Driving: shaft power / (shaft power + losses);
braking: electrical / mechanical. The map is drawn at the reference temperatures (copper 120, magnets 100 C); the point's own number is
the live one, with the copper as warm as it is now, and the panel says so.

*The limits, as an engineer expects them:* the current's (flat, 500 A), the voltage's (where the field has to be weakened, for full load
and for none), the most torque at each speed between them, the speed's (18,000 rpm), and the heat's: the torque that can be held for
ever at each speed, from the heat network settled (`RunHeat::settle`) until the first limit is reached (winding, magnets), with the name
of what limits it. Thin lines of equal power. Nothing drawn outside what was computed.

*Held against:* our method on a motor that was measured. The 2004 Prius is solved already (`em_prius.py`, same solver, same loss
rules), and ORNL/TM-2006/423 prints in its appendix (table B-1) the 428 measured points behind its efficiency map: speed, torque,
shaft and electrical power, current, and the winding's temperature at each (44 to 207 C, 297 to 6,005 rpm, 19 to 375 Nm, 500 V). So:
the Prius's loss at every one of those points, with the copper at that point's own temperature and the resistance as published, against
the loss that was measured; the error as mean and spread, in watts and in points of efficiency, because half a point at 96 % is an
eighth of the loss. The points were read out of the report and checked: torque times speed gives the shaft power, and the powers give
the efficiencies, in all 428 rows; the printed contours (ORNL/TM-2007/190, fig. 3.19) agree with them to 0.13 points on average. The
2012 Leaf's and the 2007 Camry's contours are read as well (0.1 to 0.2 points), for the shape and the best region: their fields are not
solved here. A page of the checks (0), and one line on the panel.

What the test includes: the motor alone on its own bearings, the inverter's ripple in the current, a voltage limit of 500 V. Where
our error comes from (iron, ripple, friction) is looked for by its pattern over speed and torque and not tuned away.

*Traps:* efficiency near zero torque runs to 0 and the lines crowd there: start the field at 80 %. The iron loss carries a build factor
of 1.3: the check must not have been used to set it (say so where it was). Torque in the map is the gap's; at the shaft it is less.

## 2. The stator's hold, before and after

*The fault:* the sleeve with the stator is held against the torque by the tips of two M10 set screws (r 117, z 78.5). Three things are
wrong with that, and all three are to be computed, not said:

1. **Two points.** Full torque puts 1.5 kN on each tip; the ring is pushed at two places.
2. **A soft spring.** 3.1e6 Nm/rad on 0.21 kg m2: 612 Hz, met by order 24 at 1,530 rpm and by 48 at 765, both at full torque while
   pulling away. The whole stator swings there by 3 to 4 um.
3. **Play.** A dog in a hole has a clearance. Whenever driving turns to braking the stator crosses it and strikes: one mass, one spring,
   one gap, solved in time (first estimate for 0.1 mm: 0.2 m/s, some 10 kN, near what the sleeve's aluminium bears). This is what would
   break it in a car, and the card has to say it.

*The cure:* what a series motor has is a joint that is clamped all round and never slips: a cartridge bolted by its face, or a shrink
fit in the housing. Ours stays a cartridge that slides out (towards the non-drive end), so: **an inner ring in the housing at the drive
end (z 84 .. 94, inside radius 108, the end winding reaches 106), and twelve M5 screws through it into the sleeve's end face** (wall
110 .. 120, so M5 on r 115; thread z 74 .. 84, clear of the o-ring's groove at 71). No set screws, no radial holes. First estimate:
12 x 6.5 kN x 0.12 x 0.115 m = 1,080 Nm before it slips, three times the peak torque; stiffness limited by the sleeve and the housing's
shell, about 4e7 Nm/rad, 2 to 2.5 kHz: the swing falls to a tenth or less, and there is no play to strike across. The frequency does
not leave the speed range (order 24 meets it near 5,500 rpm); that is said, with the swing that is left.

*To compute:* the torsion of the real sections from the core to the housing's feet and drive-end face, axisymmetric (one unknown, the
angle, over r and z: a small finite-element job of its own), for both holds; the dog in its hole (3D or a beam on an elastic foundation,
now 100 N/um by hand); the joint after VDI 2230 (preload scatter, embedding, aluminium warm against steel screws, slip safety, thread
in the sleeve); the strike in time; then `vibration.py` with either hold (`DOG` becomes a hold), second tables beside the first
(`run_vibration_held.json/.bin`). Check: a tube under torsion and one mass on a spring exactly; and a published stator torsional
resonance or retention safety of a series motor, when the research finds one.

*What he sees:* in the trembling, across the axis, the picture is halved: left the two screws, right the twelve, the same motor at the
same moment and enlarged by the same factor, which stands between them. The pull away passes 1,530 rpm: left the whole stator swings,
right it stands. Braking: left it strikes. Below each half its number (swing, force on a screw, slip safety). One button, "Tutuş: önce /
sonra"; the motor he takes apart is the mended one, and the step "Stator gövdeden" can show the old one too.

*In the scene:* parts `housing`, `sleeve`, `lock_screw` exist twice (new names in `gen`), a part belongs to both holds or to one; the
instance mask gets a bit for each hold; a pixel's half chooses the mask, the eye (each half its own middle) and the row of `bend`.
Counts, cards, sequence, README numbers (613) follow.

## 3. "Bir şeyi boz"

One row of buttons, one fault at a time, the same button heals it. For each: what is seen on the parts (the views that exist), what the
drive does about it, and one line **"Sürücü ilk şunu fark eder"**. True ones only, in this order; the last two only if they hold.

| fault | carried by | what must come out |
|---|---|---|
| **The water stops** | the heat network: the stream gone, the water in the jacket a capacity that warms to boiling and is said to | time to 180 C on every road, the torque the drive still allows, where it settles; town goes on, the hill does not |
| **A phase opens** | the field solver with i_U = 0, i_V = -i_W (the eighth of the motor still repeats): torque over the turn, tooth forces; the vibration tables for it | torque pulses to nothing eight times a turn, mean at most 1/sqrt 3 for the same peak current; the drive sees it within a turn of the field and switches off; what the shaft and the stator feel until then |
| **A magnet weakens** | the whole ring, no symmetry left (the independent solver has that mesh; ours does an eighth): one pole's magnets at 70 % | a pull to one side that turns with the rotor (N, and what the bearings and the shaft make of it), less voltage at rest, more current for the same torque; the two parallel paths no longer equal, a current circles between them |
| **A bearing wears** | the ball's passing frequencies exactly; the housing's answer to a blow; the friction's heat | frequencies are true, sizes need a published measurement of a like fault; without one it is left out |

*Protections* are said as what such drives do in general, with a source each, never as a fact about a make of car.

## Who and when

- **Lead:** the scene (panel, halved picture, faults, texts), the running model, merging, looking.
- **A helper for the hold** (geometry variants, torsion, joint, strike, second tables, checks) and **one for the faults' fields** (open
  phase, then the weak pole): they stand alone, new files only, `run_` names, the rules of `RUNNING.md`. The map's Prius check goes to
  whichever is free, or to an outside hand (digitising contours, a check that shows itself).
- **Research with sources**, before the hold's geometry is cut and the faults' texts written: how series traction motors hold their
  stators; measured signatures of these faults; the measured maps read point by point.
- 1 needs nothing new to be solved for our own motor and can be on the screen first. 2 and 3 can run beside it.
