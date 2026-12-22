<div align="center">

# pc_graphics

**Fourteen art-directed scenes on the GPU, written without an engine. Each one keeps to a single narrow subject.**

[![C++20](https://img.shields.io/badge/C%2B%2B-20-00599C?logo=cplusplus&logoColor=white)](https://isocpp.org)
[![CUDA](https://img.shields.io/badge/CUDA-13.4-76B900?logo=nvidia&logoColor=white)](https://developer.nvidia.com/cuda-toolkit)
[![OptiX](https://img.shields.io/badge/OptiX-9.1-76B900?logo=nvidia&logoColor=white)](https://developer.nvidia.com/rtx/ray-tracing/optix)
[![GPU](https://img.shields.io/badge/tuned%20for-RTX%204080-76B900?logo=nvidia&logoColor=white)](#building)
[![Platform](https://img.shields.io/badge/platform-Windows%2011-0078D4?logo=windows&logoColor=white)](#building)
[![Display](https://img.shields.io/badge/output-2560%C3%971440-555)](#building)
[![Licence](https://img.shields.io/badge/licence-MIT-blue)](#licence)

[The scenes](#the-scenes) · [The application](#the-application) · [Scenes in depth](#scenes-in-depth) · [Building](#building) · [Running](#running) · [Layout](#repository-layout) · [Licence](#licence)

*[Türkçe](README.tr.md)*

</div>

> **About this project.** pc_graphics is a project in science, engineering and art, built to explore the limits of
> AI and to see what it can do. Each scene is designed around one narrow field: to find out how far AI can take the
> science, the engineering and the art of that field, and to aim for the best work there is in it. Everything is
> written and tuned for a single system (an RTX 4080 with 16 GB, driving a 2560×1440 monitor); on other hardware the
> scenes may run slowly or not at all.
>
> **Bu proje hakkında.** pc_graphics, yapay zekânın sınırlarını keşfetmek ve neler yapabildiğini görmek için
> geliştirilmiş; bilim, mühendislik ve sanat odaklı bir projedir. Her sahne tek bir dar alan için tasarlandı: o alanda
> yapay zekânın bilimi, mühendisliği ve sanatı nereye kadar götürebildiğini görmek ve o alanın en iyisine ulaşmak
> için. Her şey tek bir sisteme göre yazılıp ayarlandı (16 GB'lık RTX 4080, 2560×1440 ekran); başka donanımda
> performans sorunları yaşanabilir.

---

## The scenes

| [![Scene 1, Golden Hour](assets/gallery/altinsaat.jpg)](#1--glass-and-stone-at-golden-hour-altın-saatte-cam-ve-taş--october-2026)<br>**1 · Golden Hour** · spectral light | [![Scene 2, Lighthouse](assets/gallery/fener.jpg)](#2--lighthouse-fener--october-2026)<br>**2 · Lighthouse** · light in fog |
| :---: | :---: |
| [![Scene 3, Collapse](assets/gallery/yikim.jpg)](#3--collapse-yıkım--october-2026)<br>**3 · Collapse** · rigid bodies and fracture | [![Scene 4, Laboratory](assets/gallery/laboratuvar.jpg)](#4--laboratory-laboratuvar--october-2026)<br>**4 · Laboratory** · liquids and grains |
| [![Scene 5, The Island](assets/gallery/koy.jpg)](#5--the-island-ada--october-2026)<br>**5 · The Island** · clarity under water | [![Scene 6, The Sculpture](assets/gallery/heykel.jpg)](#6--the-sculpture-heykel--october-2026)<br>**6 · The Sculpture** · geometry |
| [![Scene 7, Scale](assets/gallery/olcek.jpg)](#7--scale-ölçek--october-2026)<br>**7 · Scale** · 62 orders of magnitude | [![Scene 8, The Submarine](assets/gallery/denizalti.jpg)](#8--the-submarine-denizaltı--october-2026)<br>**8 · The Submarine** · atmosphere |
| [![Scene 9, The Mirror](assets/gallery/ayna.jpg)](#9--the-mirror-ayna--october-2026)<br>**9 · The Mirror** · reflection | [![Scene 10, The Well](assets/gallery/kuyu.jpg)](#10--the-well-kuyu--october-2026)<br>**10 · The Well** · infinity |
| [![Scene 11, Rainforest](assets/gallery/orman.jpg)](#11--rainforest-orman--october-2026)<br>**11 · Rainforest** · density | [![Scene 12, Fire](assets/gallery/ates.jpg)](#12--fire-ateş--october-2026)<br>**12 · Fire** · fire as physics |
| [![Scene 13, Mountain](assets/gallery/dag.jpg)](#13--mountain-dağ--november-2026)<br>**13 · Mountain** · draw distance | [![Scene 14, Motor](assets/gallery/motor.jpg)](#14--motor--december-2026)<br>**14 · Motor** · engineering |

## What this is

Fourteen scenes in one Windows program, in C++20, CUDA and OptiX 9.1, with no game engine underneath. Each scene has
its own renderer, chosen for its subject rather than shared: a spectral path tracer with photon mapping (1), a
real-time volumetric night (2), a rigid-body and fracture solver (3), a particle solver for liquids and grains (4), a
deterministic spectral ray tracer under water (5), distance estimation into a fractal ten thousand times closer (6),
a camera that crosses 62 orders of magnitude on real data (7), light baked beforehand and drawn through tessellation
(8), analytic tracers for a mirror labyrinth and an endless lattice (9, 10), OptiX with DLSS Ray Reconstruction for a
dense forest (11), a fire on its own gas and wood physics (12), terrain drawn to 387 km with no level of detail (13), and
an electric car's motor of our own design, modelled from its dimensions and solved with our own finite elements (14). The OptiX programs
are compiled at run time with NVRTC, and in the scenes that allow it F5 reloads them after an edit, without a rebuild.

The scenes were made one after another, and the later ones follow rules the earlier ones taught. The picture must be
clean in motion: no grain and no shimmer, so live views give every pixel the same fixed samples every frame instead
of noise that a temporal filter smooths away, and an image that only becomes sharp when the camera stops does not
count. Sharpness comes from supersampling rather than TAA; the forest, whose leaves are finer than a pixel, uses DLSS
Ray Reconstruction instead. Frame times are measured with GPU timestamps, and
flicker is measured against a converged reference, not judged by eye alone. Textures and models come from open
licences (CC0, or CC BY with credit); nothing is drawn by hand where a real scan exists.

**How it was made.** I decide what each scene is for and how it should look, and I judge the result on my own
screen. The code is written by AI, with Claude Code, in long working sessions; each scene's plan, decisions and
measurements are kept in its folder under [docs/](docs/) (in Turkish), including what was tried and dropped and what
was not verified.

## The application

One program holds all fourteen scenes. It opens on a gallery: the scenes in a numbered list, the selected one large
beside it with a short description, and under **Details** (A) how it was made. A scene loads behind a loading screen,
its GPU programs compiled and its world built on a worker thread so the window stays responsive, and then runs under
the same interface everywhere: its name and state at the bottom left, with the scene's own controls where it has any
(the earthquake's magnitude and length in Collapse, the experiment in Laboratory); frame time, GPU power and memory at
the top right; its keys on **F1**. Esc always leads back, and a scene that closes gives the GPU back entirely.
Everything on screen is in Turkish or English (L, or TR | EN at the top right of the gallery).

| The gallery | Details: how it was made |
| --- | --- |
| ![The gallery: the scenes in a numbered list, the selected one large on the right, its description and the Details and Open buttons](docs/images/app-gallery.jpg) | ![The Details panel over the picture: how the scene is made, in two columns](docs/images/app-details.jpg) |
| **A running scene** | **Its keys, F1** |
| ![A running scene under the interface: its name and controls at the bottom left, timings at the top right](docs/images/app-scene.jpg) | ![The help panel: the scene's keys in groups, the general keys beside them](docs/images/app-help.jpg) |

The look is one family: IBM Plex Serif for names, Sans for text, Mono for numbers and keys; dark glass panels over the
picture, and one accent colour per scene, taken from its light. A scene is a folder with its renderer, its settings and
its GPU programs, plus one line in the scene registry; [docs/MIMARI.md](docs/MIMARI.md) (Turkish) describes the
contract and how to add one.

## Scenes in depth

### 1 · Glass and stone at golden hour *(Altın saatte cam ve taş)* · October 2026

A room in the language of Tadao Ando: cast concrete with form-panel joints and tie holes, a polished terrazzo floor
with brass divider strips, white plaster, a shallow pool. The sun stands eight degrees above the horizon and enters
only through narrow slits. In the beams hang crystal prisms; each one throws its own spectrum across the walls, and
in the haze the dispersed light opens into coloured fans. Soap bubbles drift through the light.

| Prism still life | The light plan from above |
| --- | --- |
| ![An SF11 prism on a slender plinth, its spectrum on a plaster screen, soap bubbles in the beam](docs/images/still-life.jpg) | ![Top view: five sunbeams crossing the floor, spectra on both end walls](docs/images/plan.jpg) |

The scene went through two art passes. The first answered *"is the light right?"* and produced a correct but quiet
image. The second answered *"what does the eye see at a glance?"*: a dark room, five slits, fourteen crystals, warm
balance. The renderer did not change between them; the scene did.

| First light (phase 1) | Live mode |
| --- | --- |
| ![The first verified frame: three slits, light blades on the floor, haze](docs/images/first-light.jpg) | ![The same scene in live mode, rendered at 1280×720 and upscaled to 1440p by the AI denoiser](docs/images/live.jpg) |

### 2 · Lighthouse *(Fener)* · October 2026

A night in the manner of Playdead's *Inside*: fog thick enough to carry a rotating beam, black fir silhouettes, a
near-monochrome palette. Two fixed views, chosen from three value studies drawn before any 3D:
"the window" from a forested island and "the lookout" from a far headland. They are fixed shots: Space or B cuts
between them.

![Scene 2: the lighthouse's beams in fog over the sea, beside a black fir](docs/images/fener.jpg)

| The beam turning towards the camera | From the far headland |
| --- | --- |
| ![The beam turning towards the camera, the fog lit around the island](docs/images/fener-beam.jpg) | ![The beam sweeping low over the fog, the far walls faint behind](docs/images/fener-b.jpg) |

Two fixed shots, each baked once at load: 16 fixed sub-samples a pixel hold the light that does not move, the lamp's
visibility for 256 fog samples and a mirror image of the flat sea. Each frame adds only what moves (the turning beams in
the fog and on the surfaces, the waves): no temporal accumulation, no TAA, no frame-to-frame randomness; about 54 fps
at 1440p in the app. Revised in November 2026 ([docs/fener/REVIZYON.md](docs/fener/REVIZYON.md)): the sea is
Tessendorf's FFT waves in three cascades, read per sub-sample as LEAN slope moments, and its mirror image takes the fog's
light, so the moon's path and the lamp's streak break up on calm and ruffled patches; the firs are real conifer models
used only for their form and edge, their needles the scene's near-black. Some of it is deliberately not physical (named
as such in [docs/fener/DURUM.md](docs/fener/DURUM.md)): the beam's forward scattering is cut from about 100 to 5 times
the side scattering, because a beam that lights the whole fog when the camera is inside it is correct and flat; and
nothing of the lantern shades the lamp, whose real lens is wide: from a point, its frame drew lines into the fog.

### 3 · Collapse *(Yıkım)* · October 2026

Four buildings. Three of the same concrete, steel and brick. A five-storey apartment block of the kind that fills Turkish
towns: shops behind glass on a tall ground storey, brick infill, balconies, a flat roof with water tanks and solar
collectors. A thirty-storey tower, 97 m: a frame around a plain-concrete core, a glass lobby at the front. And a one-storey
house with a gable roof: ridge beam, gable walls, a chimney. And a seismic tower after Japanese practice: glass in
three tiers narrowing to a steel spire, on rubber isolators, so that it sways and glides but stands. Earthquakes from magnitude 3 to 9 shake the ground under
them, each made from a real strong-motion record, or the viewer throws a wrecking ball with the mouse. The light is a plain sunny day on purpose; the effort went into the physics.

![Scene 3: the apartment block coming down in a magnitude 8 earthquake](docs/images/yikim.jpg)

| Magnitude 6: the balcony parapets fall | Magnitude 7: the ground storey loses its infill, the frame stands |
| --- | --- |
| ![After a magnitude 6: the balcony parapets on the ground](docs/images/yikim-m6.jpg) | ![After a magnitude 7: parapets and the ground storey's infill gone, the frame standing](docs/images/yikim-m7.jpg) |

| Bars left where a corner column was blown out | Magnitude 9: the soft storey gives way |
| --- | --- |
| ![Close up: bent reinforcing bars sticking out of the beams and the column above the missing corner column](docs/images/yikim-bars.jpg) | ![A magnitude 9: the ground storey failing, the block tilting](docs/images/yikim-m9.jpg) |

It runs live at 1080p, about 50 frames per second on the RTX 4080 with the denoising filter on, physics and picture side
by side on the GPU. Pick the magnitude (3 to 9) and the length (the magnitude's own up to until stopped) on the panel
with the mouse or with keys, start it; click to throw a wrecking ball, slow time down to a tenth.

| The tower: 30 storeys, 97 m, 8,404 pieces | The house: gable roof, 456 pieces |
| --- | --- |
| ![A thirty-storey reinforced-concrete tower with a glass lobby at the front](docs/images/yikim-gokdelen.jpg) | ![A one-storey house with a tiled gable roof and a chimney](docs/images/yikim-ev.jpg) |

| The seismic tower: 26 storeys and a spire, ~123 m, 5,142 pieces, on base isolators |
| --- |
| ![A dark glass tower in three tiers narrowing to a steel spire](docs/images/yikim-sismik.jpg) |

| A wrecking ball hits a corner column (4.2 t, 14 m/s) | The column's foot thrown out, the column hanging askew, its bars bare |
| --- | --- |
| ![A cast steel ball striking a ground-storey corner column, which breaks and leans](docs/images/yikim-top-1.jpg) | ![Two seconds later: the column's lower piece on the ground, the rest hanging askew from the beam](docs/images/yikim-top-2.jpg) |

### 4 · Laboratory *(Laboratuvar)* · October 2026

A high-speed photography table: a dark set with a large soft panel behind the experiment, the classic light of liquid
photography (glass and liquids read by their refracted edges). Eight experiments, seven of particles in one solver of
our own, one of rigid cubes in another, whatever the physics says:

- **Water** poured from a tilting beaker into a tumbler, from 12 to 45 cm: it splashes, overflows, pools on the table.
- **Honey** off a dipper onto a glass dish (live, drag the dipper with the mouse): one amber thread that folds and
  coils on the dish, then spreads into a pool.
- **Sand** from a funnel onto the table and into a beaker (live): it heaps at 32.5° (dry sand: 30-35°).
- **A water balloon** on the table, pricked with a needle: the rubber peels back in 20-30 ms while the water keeps the
  balloon's shape for a moment, then slumps.
- **A watermelon** shot with a rifle (5.56, 7.62×51, .50 BMG; real loads): it swells for a few milliseconds, then the
  rind opens like a crown.
- **A drop of milk** into a thin layer of milk (0.4 mm particles, 1/5000 s): the crown opens and throws droplets.
- **A block of ballistic gelatin** shot with a pistol (.22, 9 mm, .50 AE): the track and its temporary cavity inside
  the clear block, the block shuddering.
- **A cube of small plastic cubes** (a puzzle cube's six colours, 64 to a million of them, from 25 mm to 1 mm each) with
  a charge at its middle, from 3 micrograms of TNT (a few cubes trickle off) to 2 grams (a burst): every small cube a
  rigid body that lands on a face, tumbles, bounces and slides; the small ones slowed by the air.

![Scene 4: a water balloon 24 ms after the needle, the rubber peeling back, the water still balloon-shaped](docs/images/lab-balon.jpg)

The fast ones can be **recorded**: the trigger plays at once on a coarse world (marked so); asked for, a fine world
(0.4-2.5 mm particles, up to 250,000 of them) computes the same inputs on a worker thread and keeps every 1/600 to
1/5000 of a second on the GPU (the gel takes a shot a second; the fine pass replays them all, every step kept round each
shot, 120 a second between). Slow motion on the live world is the same physics, slower: the solver's substeps keep their
length and come less often, the picture moves between them (shrunk substeps once blew a resting dish of milk apart). What is computed can be watched at once, like a video loading; when it is done it plays
once at real speed, then it is free: scrub the time bar, slow down to 1/10 or 1/100, freeze, fly round it with WASD.
Nothing is a video: what is kept is the physics, drawn live from any view. Honey and sand are only live, since their
flowing is the scene.

| The pour (fine recording, 1.45 s) | Sand, poured live: a 32.5° cone |
| --- | --- |
| ![Water pouring from a tilted beaker into a tumbler in one smooth rope](docs/images/lab-su.jpg) | ![A cone of sand beside an empty glass beaker, grains falling from above](docs/images/lab-kum.jpg) |

![The balloon from 0 to 70 ms: the hole at 10 ms, the rubber peeling, the water slumping](docs/images/lab-balon-seri.jpg)

| Honey on a glass dish | A 7.62×51 round through a watermelon, 0 to 24 ms |
| --- | --- |
| ![An amber thread of honey folding into a pool in a glass dish](docs/images/lab-bal.jpg) | ![The watermelon swelling, then its rind bursting open](docs/images/lab-karpuz-seri.jpg) |

| A milk drop's crown, 16 ms | A 9 mm round through ballistic gel, 1.2 ms: the track and its cavity |
| --- | --- |
| ![A crown of milk droplets rising from a thin layer of milk in a petri dish](docs/images/lab-damla.jpg) | ![A clear gelatin block with the bullet's track and temporary cavity along its length](docs/images/lab-jel.jpg) |

How each is made, and what was measured on the way (the Turkish working journal has it all,
[docs/laboratuvar/DURUM.md](docs/laboratuvar/DURUM.md)):

- **One solver** (after NVIDIA FleX): Position Based Fluids for water and honey, XPBD bonds for rubber, melon and gel,
  grains for sand; a melon particle that has lost all its bonds turns to juice.
  Glass ware is one layer of kinematic particles over the glass's surface, moved with the hand that tilts it.
- **Water** leaves the lip as one rope only with a little viscosity, cohesion and surface tension (without them it
  frayed into noodles at once; four variants compared by eye).
- **Sand** ran flat like a liquid at first (friction shared among a grain's contacts like the push stops only a part
  of its sliding): friction shared by the square root, more passes, and static friction at the velocity level brought
  the pile from 0° to 32.5°, the threshold chosen by measuring (`--lab-test kum`).
- **The balloon's** stretched rubber tore under the water's weight until its bonds had enough passes a substep (the
  same settings that held a coarse balloon failed a fine one: XPBD's stiffness depends on resolution); its stretch is
  brought in slowly while it settles; a tear's tip is given the stress a coarse lattice cannot concentrate there.
- **Honey's** viscosity is taken over each particle's own neighbours (a thin thread is then as thick as the bulk),
  repeated a substep, and it leaves a nozzle that holds its newest layers. Even so its thread fell apart into drops
  (PBF has no stress that resists stretching); viscoelastic springs between its layers (after Clavet et al. 2005,
  their rest length creeping after the length) keep it one thread that thins, folds and coils on the dish, then let
  go so the coils merge into a pool.
- **The melon's** rind is two layers (green skin, pale rind) on a cup-shaped stand; its bonds carry natural flaws
  (identical bonds all broke at once, into crumbs); the bullet's path comes from the gelatin-calibrated ballistics of
  the earlier Tanecik scene.
- **The cubes** have a solver of their own: each a rigid body, box on box by separating axes with the incident face
  clipped (ODE's way), Gauss-Seidel by colour on the GPU (cells a third of a diagonal wide, 64 colours: two cubes of one
  colour can never touch), split impulses (an overlap pushed out gives no speed), shock propagation for stacks
  (Guendelman, Bridson & Fedkiw 2003), Coulomb friction point by point, speculative contacts, air drag, sleep. Tests:
  an 8-high stack of 512 awake cubes stands still to 0.09 mm, a bounce comes back to e² h, a slide stops at
  v²/(2 μ g), a 1 mm cube falls at its drag's terminal speed. The blast is Gurney's per direction (a face's middle
  flies twice as fast as a corner), the table reflecting the downward half.
- **The picture:** path tracing with OptiX; thick glass and refracting liquids with exact Fresnel, a liquid in its
  glass crossing one interface (the hair of air between their surfaces would otherwise mirror); surfaces rebuilt from
  the particles every frame (anisotropic kernels); sand drawn as a surface with grain-sized texture plus fine grains;
  4 samples a frame blended over time (reprojected through the camera; a pixel keeps its history only while a steady
  ray through it still meets the same point and travels as far, so a moving stream leaves no trail), soft boxes seen
  in glass and liquid counted exactly at the mirror direction, then the OptiX AI denoiser. Denoising each frame on
  its own made glass edges swim; blended, water's swim fell tenfold.

Open: the honey thread's surface is lumpy (it is one to three particles thick); melon fragments are drawn as soft rebuilt surfaces, not sharp fractures; the
balloon rests on the table rather than hanging (hanging, the light rubber could not carry the water's weight to the
knot in time).

### 5 · The Island *(Ada)* · October 2026

| ![Under the concrete head of a pier: a dark hall of fouled piles, a shaft of sun through a broken hole, bright sand outside](docs/images/ada-salon.jpg) |
|---|
| ![The fallen-in starboard side of a galleon wreck at 22 m: bare ribs, a broken mast across, guns behind the gunports](docs/images/ada-batik.jpg) |
| ![From 9 m, looking up: the mooring buoy at the surface, its mussel-crusted rope going down; the swimming lane's floats](docs/images/ada-samandira.jpg) |

Under water in the Mediterranean, swum like a scuba diver. You start in a dark hall under the concrete head of a small
island's pier; along a lane of buoys the sand deepens slowly: amphorae gathered against rocks at 12 m, a half-fallen
galleon at 22 m, and at the far end a mooring buoy's rope going down into a blue with no bottom in sight. Above the
water is seen only from below; there is no surfacing, and too deep the oxygen's partial pressure sends you back.

- **Sharpness without temporal tricks:** every pixel is drawn with the same fixed sub-pixel samples every frame (4,
  rotated grid; no jitter, no history), edge pixels get 12 in all by default (up to 32), a Blackman-Harris filter a
  little wider than a pixel joins them. Measured against a converged reference (`tools/kararlilik.py`), the shimmer is
  under half of scene 2's TAA everywhere it was measured (swimming into the pier's hall, approaching the wreck).
- **Real-time light through what stands above the water:** the sun's shadow ray goes on through the air past the
  surface, and the light leaving the water bends with the waves there, so the light leaking between the walkway's
  boards and through the broken holes of the head's slab sways on the sand as the caustics do. For the light shafts a
  sun map over each structure keeps how far the refracted sun gets down from every point of the surface and how much of
  it the deck lets through (mipmapped, read as wide as the sun's disc is at that depth: the stripes are as soft as real
  ones); a sky map does the same for the water's diffuse light, so under the head the water itself goes dark.
- **Spectral water, baked:** absorption and scattering every 5 nm from published measurements (Pope and Fry, a Jerlov
  type, Fournier-Forand), the sun and sky spectra, the eye's curves, baked into tables by the light's path length; the
  diffuse light field for seven floor depths down to 110 m. The eye adapts half its colour to the light around it and
  30 % of its brightness: the hall stays dark.
- **Caustics without noise (beams):** every cell of the FFT surface is a beam of light spread exactly over the area it
  covers at each depth slice; nothing is counted, so nothing boils. They fade below 30 m where the sun's disc has
  blurred them. About 5 ms.
- **The wreck:** a 38 m galleon built timber by timber from one hull function (deadrise, tumblehome, sheer, transom):
  frames, strakes of planking with butt joints, two decks with hatches, the quarterdeck and poop with the great cabin's
  stern windows, the forecastle, gunports and guns, broken masts, the rudder, an anchor, sea fans on the rails. Bow down
  on the slope, listing to starboard; the starboard side has fallen in. You can swim inside.
- **The rest:** the island's limestone and two reef arms as distance fields (surface nets), angular blocks; mussels on
  the piles and on the buoy's rope (about 11 000); floats that ride the waves (their heights sampled on the GPU every
  frame); the amphorae of the earlier part among their rocks (ArchAIDE profiles, CC BY 4.0); pebbles, red starfish, sea
  cucumbers, fan mussel shells, black urchins.
- **Pressure:** P = 1.013 + 0.1005 d bar, ppO2 = 0.2095 P. Past 1.6 bar (~66 m) a toxicity dose builds (faster the higher
  it is; the real delay is shortened, and the code says so): the view narrows, goes black, and you start again at the
  ladder. Nitrogen narcosis is a matter of the mind, not drawn.

Open: 33-35 fps in the application's own test (the pier's hall, where you start, is the slowest at ~32 ms a frame);
the wreck's interior light and the look were judged on still frames from the command line, and no one has swum it
live yet. Everything in `docs/koy/DURUM.md`.

### 6 · The Sculpture *(Heykel)* · October 2026

| ![A white Menger sponge cut through its middle, stood up as a medallion on a dark plinth: six-pointed stars in the cut, lit from the left](docs/images/heykel-1.jpg) |
|---|
| ![A hundred times closer: the cut's stars, a tunnel going into the sponge, square galleries inside](docs/images/heykel-100.jpg) |
| ![Ten thousand times closer, the screen about 0.13 mm across: stars and square tunnels go on](docs/images/heykel-10000.jpg) |

The scene of geometry and nothing else: a white, matte Menger sponge cut along its diagonal, stood up on a plinth in
a dark room; six-pointed stars in the cut. Zoom towards any point of it: new stars and square tunnels open down to ten
thousand times, where the screen is about 0.13 mm across (about two hairs).

- **As sharp as a vector drawing:** at every point only holes at least four pixels wide are drawn (smaller ones would
  only be grain); as you come closer the next level's holes open as true square tunnels widening from their centres, so
  every in-between shape is still a Menger sponge and nothing pops in.
- **One world, moving or still** (scene 5's way): no random numbers and no accumulation. Every pixel takes the same four
  fixed sub-pixel samples every frame; a still view keeps the frame it was drawn with, so nothing settles afterwards, and
  the lamp never jumps (its target glides onto what you zoom at, a blocked line gives way to a clear one smoothly).
  Measured against a converged reference while dragging the light: 0.0017 (the first, path-traced version: 0.0125).
- **Ten thousand times in floats, by perturbation:** there a pixel is a few float steps of the position. One anchor's
  orbit goes through the folds in doubles on the processor and every pixel follows it as a small difference in floats;
  the folds are piecewise linear, so every branch has an exact difference formula, decided by differences kept from the
  doubles. Against a straight double-precision estimate: six ten-thousandths of a pixel at ten thousand times.
- **Light that follows you in:** a spot on whatever you click (drag swings it around that point), which comes closer as
  you zoom and finds an open line when a wall gets in its way; a ring light on the lens that casts no shadow the camera
  could see; a dim light from the ceiling.
- **The dive tour (T):** four dives chosen from sixteen random ones, down to ten thousand times, stopping at every decade.

The first version (a pseudo-Kleinian "cathedral", path traced) was replaced after my first look: grainy, flickering,
and its surface was pixel-sized circles at every scale. Everything in `docs/heykel/DURUM.md` (Turkish).

### 7 · Scale *(Ölçek)* · October 2026

| ![The Earth from 10,000 km: the Mediterranean, North Africa, Arabia, a large storm over Russia; those days' real clouds](docs/images/olcek-dunya.jpg) | ![The Milky Way from above: the bar and its dust lanes, two stellar arms, pink nebulae, star clusters](docs/images/olcek-samanyolu.jpg) |
|---|---|
| ![The Solar System: the Sun, the planets as points on their orbits, the asteroid belt, Jupiter's Trojans](docs/images/olcek-gunes-sistemi.jpg) | ![The beach in front of the castle at Çandarlı: the swash's edge, wet and dry sand](docs/images/olcek-sahil.jpg) |
| ![Grains of sand: ellipsoidal quartz grains, dark gaps between them](docs/images/olcek-kum.jpg) | ![The electron density map of quartz: silicons gold, oxygens red, hexagonal voids](docs/images/olcek-kristal.jpg) |
| ![A silicon atom: its electrons as points of light in their shells' distribution](docs/images/olcek-atom.jpg) | ![A silicon-28 nucleus: 14 protons and 14 neutrons, quarks with their colour charges inside](docs/images/olcek-cekirdek.jpg) |
| ![Inside the proton: three quarks, the gluon flux, sea quarks and gluons](docs/images/olcek-proton.jpg) | ![The desert: virtual pairs' loops at every scale about the quark](docs/images/olcek-col.jpg) |
| ![The bottom: a golden vibrating string, the bubbles of spacetime foam about it](docs/images/olcek-sicim.jpg) | |

The scene of scale. You start at the beach in front of the castle at Çandarlı (Izmir, Dikili) and move out or in with
the wheel alone: out to the edge of the universe, in to the Planck length. 62 decades, without a cut or a fade.
Everything where and as large as it truly was at noon on 5 October 2026, and the empty stretches between at their true
length.

- **No absolute position:** everything hangs on a tree of anchors (Laniakea, the Local Group, the Galaxy's centre, the
  Sun, the Earth, the beach point, an atom, its nucleus, a proton, a quark). The way between two neighbours is summed
  only up to their common ancestor, and the camera is always kept against its focus. For the five decades on the
  screen at once, floats are enough: 10⁻⁴ of a pixel at worst.
- **Where there is light, real data:**
  - the beach from Sentinel-2 (10 m), the shoreline a distance field from it;
  - the Earth from Blue Marble, with those days' MODIS and VIIRS clouds on it. The satellite's glint on the sea was
    sorted out with VIIRS's cloud optical thickness product;
  - single-scattering air, the Moon from LRO;
  - the asteroid and Kuiper belts from the Minor Planet Center's 1.57 million orbits (rings, time-averaged), Jupiter's
    Trojans as two swarms; the planets as points on their orbits (a flash at the end of the exposure);
  - 109,400 stars from HYG; the Milky Way with its arms from measurements (Reid et al. 2019, the long bar Wegg et al.
    2015), its look towards the familiar drawing (two stellar arms, two of gas, clusters and nebulae); M31 and M33 by
    the same model in their true orientation;
  - 43,490 galaxies from 2MRS. Beyond them a cosmic web from the true statistics, by the Zel'dovich approximation, seen
    as a slice (gigaparsecs of depth piled up turn the web into fog, which is why every survey picture is a slice).
- **Below the light, representation with true numbers:** colour fades at the light's wavelength into the microscopes'
  grey pictures; from the atom down, particles in a representational palette.
  - Terraces as an electron microscope sees them, atoms as an atomic force microscope does, then quartz's density map
    (Clementi-Raimondi Slater orbitals, in the chemists' colours).
  - The atom: its electrons as points of light in their shells' radial distributions, the valence ones along its four
    bonds (sp3). They stream past like stars on the way in.
  - Silicon-28's 28 nucleons (protons warm, neutrons cold), a proton's three quarks (colour charges), the Y of gluon
    flux, sea quarks.
  - About the quark, virtual pairs' loops at every scale; their kinds by the couplings at that size (the Standard
    Model, one loop), the mix evening out deeper down.
  - At the bottom, spacetime foam's bubbles and a golden closed string (theory).
- **Time as if it flows:** every layer keeps its own clock, all by one rule (faster outwards, slower inwards). What
  moves faster than the eye's shutter is averaged: an orbit becomes a ring, a vibrating string a band with bright edges.
  None of it changes home: you always come down to the beach at the same noon, in the same light.
- **No grain, no flicker:** every pixel takes the same four fixed samples every frame, and whatever shrinks below a
  pixel turns into a point keeping its light. The exposure is a designed function of scale, never read from the
  picture. Every frame of the way takes ≤ 16 ms; a test path sweeps it in steps of 0.01 decade and measures the jumps,
  the particles followed by their identities.

Plan, decisions, departures from the plan and measurements in `docs/olcek/` (Turkish).

#### The second option: Speed *(Hız)*

| ![The energy eye at 90% of light's speed: the cosmic background ahead heated into a red glow, the Milky Way's band and the Magellanic Clouds crowding forward](docs/images/olcek-hiz-enerji.jpg) | ![At five nines the universe's first light rises ahead as an orange sun: the cosmic background shifted into the visible](docs/images/olcek-hiz-ilk-isik.jpg) |
|---|---|
| ![Braking into Andromeda at 76% of light's speed: the galaxy blue-shifted and bent by aberration, Triangulum below](docs/images/olcek-hiz-andromeda.jpg) | ![Proxima Centauri through binoculars from its planet's orbit: a spotted orange red dwarf](docs/images/olcek-hiz-proxima.jpg) |
| ![The rocket from the side under thrust: the photon rocket's light behind, the passenger under the glass dome](docs/images/olcek-hiz-roket.jpg) | ![The map at the Milky Way's scale: the rocket on its way](docs/images/olcek-hiz-samanyolu.jpg) |

By rocket from the Earth to Proxima Centauri, and on to Andromeda: special relativity complete, nothing teleported, time
always real (no speeding up: the length of the journey is the distance).

- **The journey:** W thrust, S brake, Space the automatic arrival at the target chosen on the panel (Proxima or
  Andromeda, at any time; under way elsewhere it stops and turns first). Proxima, 4.25 light years: 15.2 minutes on your
  clock, 4.25 years on the Earth's. Andromeda, 2.4 million light years: 72 minutes, 2.4 million years.
- **The drive:** 1 g at rest and always rising: 1% of light's speed in a minute, 10% in two, 99% in five and a half,
  21 nines (1 − β = 10⁻²¹) in eight, at 11 million g. Held constant in 1,638 slices with the closed forms of constant
  acceleration in each, by rapidity (1 − β keeps its digits); an independent oracle (mpmath, 50 digits) agrees to
  1.5 × 10⁻¹⁵.
- **The rocket's eye:** every pixel's ray turned back to the rest frame (aberration), its light Doppler-shifted as a
  blackbody's through the CIE 1931 tables:
  - 109,400 stars; the Milky Way's diffuse light (ESO/S. Brunier's panorama, its stars taken out, at mip levels as wide
    as a pixel's footprint);
  - the cosmic microwave background with the Sun's dipole (Planck 2018);
  - the galaxies (the Milky Way from outside, M31, M33, 2MRS);
  - the Sun, the Earth with today's clouds, the Moon;
  - Proxima and its b, Alpha Centauri A and B at their measured places (Gaia DR3, Akeson et al. 2021).

  As the speed grows the sky crowds ahead; past half light's speed the Sun left behind comes round to the front by
  aberration, blue-white. At about five nines the cosmic background rises ahead as a red sun, then orange, white and
  blue; beyond, its light leaves the visible band. The eye adapts as an eye does (half in the dark,
  wholly in daylight, to the face it looks at) and has its own glare.
- **The energy eye** (on at first; E): every band's light, in false colour by the band its peak is in (microwaves to
  gamma rays). Zeroed at the start: the background's glow at rest is taken out, the motion's gain shows. A key shows
  where the light dead ahead peaks.
- **From the side:** a map in the Earth's frame. The camera follows the 14 m rocket (γ times shorter), the interstellar
  medium's points stream past as light streaks, keys 1-6 jump between the scale's stops.
- **The stops:** the Earth from the geostationary radius; Proxima's spotted, flaring face 1.69° wide, its planet b,
  Alpha Centauri A and B (−6.8 and −5.5) and our Sun in Cassiopeia; Andromeda 70° wide from 100,000 light years.
- **Five graphs:** speed and γ; spacetime (the rocket's grid folding towards the light line); the way (two rulers);
  the clocks (yours, the Earth's, the Earth as seen); the cost (energy, a photon rocket's fuel, the light from ahead).

Plan and measurements in `docs/olcek/hiz/` (Turkish).

### 8 · The Submarine *(Denizaltı)* · October 2026

| ![The control room under night red: the diving station's wheels and depth gauges to port, the chart table and its lamp's white pool in the middle, the conning tower ladder, the periscope wells](docs/images/denizalti-oda.jpg) | ![Looking aft: the interior communications switchboards with rotary switches to starboard, the chart table, the diving station to port, pipe and cable runs overhead](docs/images/denizalti-kic.jpg) |
|---|---|
| ![The chart table up close: an Aegean sea chart, the course and fixes in pencil, the compass rose, a parallel rule, a pencil, dividers](docs/images/denizalti-harita.jpg) | ![A switchboard up close: rotary switches, their chrome escutcheons, black labels with the circuits' names, a door hinge](docs/images/denizalti-salter.jpg) |

The Island's sibling; its focus is atmosphere. The control room of a Tench-class fleet submarine (after TCG
Uluçalireis, ex USS Thornback) as she was in Turkish service, under night red: a boat in commission, kept up but
lived in. The Island used current technology directly; here it is used indirectly: **all the light is baked beforehand,
none is computed live**, and the graphics card's whole strength goes to the picture. You walk a narrow room and can
look at anything from 10 to 15 cm.

- **Real measurements:** 8.23 m (frame 47 + 9" to 58 + 3"), a pressure hull 4.886 m across at its widest, 1" of cork inside the plating, a T
  frame every 76.2 cm, the deck 12 cm below the axis, 51 × 97 cm oval watertight doors. The layout follows Thornback's
  1953/68 general arrangement plans and the US Navy's 1946 training manual (NAVPERS 16160). Sources in
  `docs/denizalti/REFERANS.md`.
- **Every part made in code:** pipes and bends, flanges, nuts and threaded studs, globe valves, handwheels, gauges, rotary
  switches, fuses, caged lamps, hinges and latches. No knife edges: every corner is rounded. The boards stand in front of
  the hull's pipe runs on brackets to the frames; a check computed that none cuts into a frame or a pipe.
- **Printed faces:** the dials, the labels and the chart are drawn into a decal atlas, 0.2 mm a pixel on the 16" depth
  gauge, the lettering cut 0.25 mm into the brass plates. On the table lies a **sea chart** of a made-up coast:
  depth contours, soundings, a compass rose, a lighthouse, rocks, a wreck, the watch's course in pencil, a coffee ring.
- **Baked light (OptiX):** the light arriving at every point of every surface is written with its direction (L1
  spherical harmonics), each path followed up to 12 bounces, each sample leaving from another point of its texel (shadow
  edges come out graded, without steps). The lamps' highlights are drawn live, their shadows read from baked visibility
  (the 2010s' "stationary light" path). The haze is baked in 4 cm cells with the lamps' shadows. There are 54
  reflection probes, each roughness traced on its own. About five minutes on the first opening, from the cache after
  that.
- **Tessellation:** the surfaces are cut and raised for the camera every frame. On High a triangle on relief (threads,
  weld beads, cork granules, engraving) is as small as a sample. Curves are rounded by Phong; there are no cracks,
  measured by counting black pixels from six viewpoints.
- **Supersampling:** each pixel is shaded up to 16 times. There are no random numbers; the pattern is the same every
  frame. 8K at 16x is for photographs only (F12), taken in 1920 × 1080 tiles with guard bands.
- **Settings:** Low/Medium/High each for tessellation, graphics, light and effects; resolution 720p to 8K, SSAA 1x to
  16x. At 1440p, High without SSAA takes ~14 ms, with 4x SSAA ~33 ms.

Plan, decisions and measurements in `docs/denizalti/` (Turkish).

### 9 · The Mirror *(Ayna)* · October 2026

| ![A corridor of the labyrinth: horseshoe arches of red brick and cream stone voussoirs on green marble columns, brass lanterns, the corridor going on in the mirrors, two lamps](docs/images/ayna-koridor.jpg) | ![Facing a mirror: our chrome sphere and the light from its slit, cyan lamps multiplied down the tunnel of two parallel mirrors](docs/images/ayna-ayna.jpg) |
|---|---|
| ![The hall round the middle column: arches in every direction, a warm lamp, the polished black marble floor reflecting it all](docs/images/ayna-salon.jpg) | ![Looking up: the voussoirs, the gilded fillets, the star frieze and the cedar ceiling, the arches repeating in the mirrors](docs/images/ayna-kemerler.jpg) |

Its focus is reflection: *the reflection of the reflection of the reflection, at full quality*. A compact mirror
labyrinth on a 60° triangular lattice (after the Luzern labyrinth of 1896), dressed after the Mezquita of Córdoba and
the Alhambra. You are a chrome sphere floating through it; you see yourself only in the mirrors. You shine your own light
from a slit in the sphere, in eight colours and eight strengths, and leave coloured lamps behind; the mirrors multiply
everything without end.

- **Physics, not settings:** every mirror is 6 mm of float glass with silver behind it: Fresnel at the front, refraction
  in and out, the silver's reflectance, the glass's absorption both ways, all from measured constants (Rubin 1985 for
  the glass, Johnson and Christy 1972 for silver, Rakić 1998 for our chrome). Straight on, 79% of red and 84% of green
  and blue come back: the deep tunnel darkens and turns cyan-green by itself. The ray is shifted inside the glass as a
  real mirror shifts it.
- **An exact tracer of its own, not OptiX:** the mirrors stand on lattice lines, so a ray walks from cell to cell and
  meets in each only that cell's floor, ceiling, three columns and three wall modules (face, window reveal, the mirror's
  glass or the passage's middle plane). Every surface is exact; there is no marching, no bounding volume and no
  self-intersection offset. The tunnel's fortieth copy lies within a ten-thousandth of a pixel of where it is computed.
- **Light by the mirrors, exactly:** a path tracer can not find a point light's way off a mirror onto a wall. Here a tree
  of beams finds it in plan (cell to cell; Heckbert and Hanrahan, 1984): each light's image in each mirror and the wedge
  of it that passes the windows and the columns, checked in 3D above the jambs. No sampling, no grain; against a billion
  photons through the same tracer it agrees to 99%.
- **Light maps:** the lamps and lanterns stand still, so their light (straight and by every mirror) is baked into the
  surfaces when they are left (23 million texels, finer on the reveals and columns seen from a hand's breadth). Our own
  light moves with us: it is baked again every frame at half resolution, and straight in its own cell computed per
  pixel. Our sphere's shadow on the lamps' light is worked out every frame.
- **Sharp behind the mirror:** every ray carries its footprint, which a flat mirror leaves alone and our sphere widens;
  the patterns are filtered by it, so a pattern behind a mirror is as sharp and as still as seen straight at the same
  distance (measured: the same picture through an ideal mirror, pixel for pixel). Small lamps count by their share of the
  footprint, so the deep tunnel's lamps do not twinkle.
- **Picture:** six fixed samples a pixel, the same every frame, no accumulation, no denoiser; a light forward-scattering
  mist in closed form along every piece of the way; 30 to 44 frames a second at 2560 × 1440. No quality settings.

Plan, decisions, measurements and what is not verified in `docs/ayna/` (Turkish).

### 10 · The Well *(Kuyu)* · October 2026

| ![Straight down the shaft: two columns of rooms, the bundles of stretched lines converging to one vanishing point, the rooms glowing level after level](docs/images/kuyu-kuyu.jpg) | ![Before a room: through its dark glass, a chrome sphere and its lamp multiplied without end in the silvered walls](docs/images/kuyu-oda.jpg) |
|---|---|
| ![A moonlit room: its cold lamp's images going on in a three-dimensional lattice, the mirrored seams converging](docs/images/kuyu-ay.jpg) | ![Sideways along the lattice: bundles of book-spine threads, rooms of warm and cold light behind them](docs/images/kuyu-kafes.jpg) |

Its focus is infinity, seen from outside: *closed worlds of endless reflection, watched by an observer who falls past
them*. The sibling of scene 9 (there we were inside the labyrinth; here the infinite rooms are closed and we are out).
An endless cubic lattice of glass rooms, each a one-way mirror box with its own light and its own furniture; every edge
of every room runs on without end as a bundle of stretched threads, after the tesseract of *Interstellar*. We fall slowly
down a shaft between two columns of rooms.

- **One-way walls from physics:** a room's wall is half-inch grey float glass (its data sheet: 18% visible transmission)
  with a 45 nm silver film on the inside (Johnson and Christy 1972, the thin film's Airy sums) and an antireflection coat
  outside. Inside, 94.4% comes back and the light goes round without end; from outside the glass reflects 4%; through it,
  0.7% either way (the same both ways, as reciprocity wants: the one-way look is only the bright inside against the dark
  outside). Thin silver lets blue through more than red: the deep reflections turn amber, with no setting. Checked
  against an independent calculation (Abelès matrices) to 1e-6.
- **Twenty kinds of room**, each turned by one of the cube's 48 symmetries so neighbours differ: bulbs hung at many
  heights (Kusama's infinity rooms), a single lamp, cold moonlight, a chrome sphere, a copper pendulum swinging at
  T = 2π√(l/g), a mirror at 45°, a corner reflector, a row of lamps, a candle, and dark rooms with no light of their own.
- **An exact tracer of its own (CUDA):** a ray walks the lattice cell by cell, meeting in each only its room and its
  twelve bundles; the bundles' slats are a relief walked exactly. Inside a room it bounces between the silver walls,
  the mirrors and the metal until nothing it could still gather would show: the bound is a bulb's whole light over the
  ray's footprint, cut at half a code value of the exposed picture. The 30th image of a lamp lies within a
  ten-thousandth of a pixel of where the image lattice puts it.
- **The structure lit only by the rooms:** the threads are lit by the light that leaks out of the rooms' glass. The
  lattice repeats, so one cell's bundles carry a table (460 thousand texels, 4096 rays each along a Fibonacci spiral: no
  random numbers) of how much each room face round them gives, shadows included; the rooms' own glow (they do not
  repeat) is multiplied in as the picture is drawn. Varnished threads reflect by Fresnel, gold-leaf ones as gold.
- **Small lights that do not twinkle:** a pixel's samples entering the same room share one ray inside; the lamps' deep
  images, dots under a pixel, are gathered by a Gaussian footprint of the pixel's area (a disc counts a moving dot by two
  to four pixels in turn and it twinkles). Six fixed samples a pixel, no accumulation, no denoiser; 33 to 42 frames a
  second at 2560 × 1440. No quality settings.

Plan, decisions, measurements and what is not verified in `docs/kuyu/` (Turkish).

### 11 · Rainforest *(Orman)* · October 2026

| ![Along the stream: sun shafts through the mist, a fallen trunk across the water, ferns and broad leaves on a floor of fallen leaves](docs/images/orman-dere.jpg) | ![A standing trunk's bark close up, pachira shrubs beside it, the dark understorey behind](docs/images/orman-govde.jpg) |
|---|---|
| ![Looking up into the canopy: jacaranda fronds and small trees' leaves layered up to the sky](docs/images/orman-tepe.jpg) | ![The uprooted trunk across the stream, its plate of earth and roots, jacaranda fronds in front](docs/images/orman-devrik.jpg) |

Its focus is density: *a small piece of rainforest where something is everywhere, as in a real one; staged chaos, not
endless repetition*. Game forests are mostly built from three or four materials (tall tree, ground cover, wood, soil)
and look clean; here it is a 30 m patch early in the morning after rain, with a stream, a fallen trunk and growth layer
upon layer, and the graphics card's whole strength goes to how much there is. W A S D walks, the mouse looks.

- **Scans only:** nothing is modelled by hand. 26 open-licence scans (Poly Haven and ambientCG, CC0: trees, shrubs,
  ferns, roots, rocks, trunks, leaf atlases) become 80 prototypes, fetched and checked by `assets/orman/fetch.py`.
- **Placement with causes:** the fallen trunk rests on both banks above the stream, rocks lie half-buried at the bank
  and stones in the bed, ferns grow thick in the damp, broad leaves in clumps, moss on the wet edge of the bed; each
  layer (floor, shrubs, saplings, young trees, debris) has its own reason and its own spacing. Fallen leaves come from
  the islands of the leaf atlases as one mesh, each lying on the ground's own triangles, heaped against trunks and
  stones.
- **The picture is ray traced too (OptiX):** one ray a pixel a frame, gathered over frames by NVIDIA's DLSS Ray
  Reconstruction at native resolution (DLAA). A leaf's alpha keeps its coverage down the mip chain and the sun's shadow
  ray lets through a leaf's open share: the sun dapples do not glitter and walking does not make the leaves crawl.
- **Light baked, the sun live:** a 30 cm grid of 3.7 million probes (L1 spherical harmonics: sky and sun, then one
  bounce) carries the soft light; the sun is a shadow ray from every sample; mist lies thickest on the ground, its
  shafts from a baked 10 cm volume of the sun's visibility. The stream reflects and refracts, tea-coloured in its depth.
- **A forest with no edge:** the patch sits among 80 copies of one 44 m forest tile (9 × 9 cells, 396 m, two levels of
  instancing); the stream is never copied, each cell grows its own strip of it. The last row of cells is sewn to the
  first, a torus: walk straight for 396 m and you are back at the stream from the other side. The coordinates stay
  small, and the eye and DLSS's history cross the seam unbroken.
- 8.3 million instances, about 108 billion instanced triangles (the program's own count), 2.2 GB of textures; 17 to
  21 ms a frame at 2560 × 1440, 45 to 56 frames a second in the application, about 8 GB on the card, about 35 s to
  load. The panel also offers 1, 4, 8 or 16 fixed samples a pixel, for comparison.

Plan, decisions, measurements and what is not verified in `docs/orman/` (Turkish).

### 12 · Fire *(Ateş)* · October 2026

| ![Standing by the pit at night: a flame over the logs and the bed of coals, the stones and the ground lit by it](docs/images/ates-ocak.jpg) | ![Crouched by it: the flame's blue foot on a log over the glowing coals](docs/images/ates-comelmis.jpg) |
|---|---|
| ![Low by the pit: the flames against the night, blue at their base, the coals between the logs](docs/images/ates-alcak.jpg) | ![Looking down into the pit: the logs across the coals, flames along their edges, the stones around](docs/images/ates-kor.jpg) |

Its focus is a fire that is *scientific and hyper-real*, where 3D scenes usually make fire a token. A wood fire burns
in a stone pit outdoors on a moonless night, and nothing it does is drawn by hand. W A S D walks round the pit, C
crouches, R lays the fire again.

- **The gas:** hot gas flows over the pit on a 7.5 mm grid (128 × 192 × 128): buoyancy, the volume heat expands, the
  air's changing density. The wood's volatiles burn as fast as they mix with oxygen; soot forms on the fuel side,
  burns at the flame front and glows by Planck's law; the flame's blue comes from the CH*, C2 Swan and CO2* bands.
- **The wood:** each log is cut into patches, each patch layered from its surface to its core: it heats, dries and
  breaks down by Di Blasi's three reactions into gas, tar and char. The char burns at its surface (the embers) and its
  ash covers it; logs and coals keep each other hot by their radiation.
- **Light and sparks:** the stones, the ground and the logs are lit by the gas's own emission, their shadows ray
  traced (OptiX), gathered by NVIDIA's DLSS Ray Reconstruction at native resolution. Each spark is a flake of char
  thrown out by a crackle or torn off a glowing crust, carried by the gas, burning with the oxygen it meets.
- **A clean black:** the dither is fixed blue noise on the display's code values and fades out by black; the night sky
  reads 0 in every pixel, and the live picture flickers no more than a reference of 16 sub-pixel × 64 light samples.
- About 40 frames a second at 2560 × 1440, the simulation some 16 ms of the 25.
- **Closed narrower than planned:** the plan was a fire to tend: lit with a match, fed, blown on, choking and flaring
  again from its embers. Its look was reached, its dynamics were not (a match could not light the kindling, blowing
  did not show, the logs did not break up into a bed of embers), so the scene was closed as a fire to look at and those
  moves were taken out. Left alone it burns at about 8 to 9 kW.

Plan, decisions, measurements and what is not verified in `docs/ates/` (Turkish).

### 13 · Mountain *(Dağ)* · November 2026

| | |
|:---:|:---:|
| ![The first view: the sun over the Black Sea, its path on the water, ridge after ridge fading in the haze](docs/images/dag-gunes.jpg) | ![Through the binoculars: Elbrus with its two tops, 299 km away, the last light on its snow](docs/images/dag-elbruz.jpg) |
| ![Looking east: Kaçkar's own shadow in the air, reaching to the horizon, peaks lit beside it](docs/images/dag-golge.jpg) | ![From the railing: rock and scree in the low sun, the valley below](docs/images/dag-kaya.jpg) |

One narrow goal: **draw distance**. A small railed terrace on the real summit of Kaçkar in north-east Turkey at sunset; the view is
worked out from there, and that decides everything. Games draw the distance with levels of detail because the player can go anywhere. Here every
cell of a 1 arc second elevation model the terrace can see is found once and becomes triangles, never to change: nothing can pop or
switch, and through the binoculars (up to 30x) the same mountain stands there. 146 million triangles, 60 frames a second.

- **Real ground.** Copernicus GLO-30 elevation, SRTM where that is not public; Sentinel-2 cloudless colour with the satellite's own
  sun taken out; a sphere with the air's usual bending built in. The panel names what the binoculars look at.
- **Measured.** Farthest ground drawn 387 km, its silhouette still 3.7 % against the sky. A ray aimed at each named top meets it within
  0.2 km of the map: Elbrus 299.2 km against 299.0. No ray from anywhere on the terrace goes through the ground (3 million tried; on a
  mesh culled too far on purpose, 163,000 did).
- **The fade is physics.** Rayleigh, Mie, ozone, multiple scattering, the mountains' shadows in the air, in tables made once for the
  fixed eye. Terrain shadows are an exact horizon for each cell towards the sun, the rock near the terrace traces its own.
- **Near is scanned.** Scree and rock faces (Poly Haven, CC0) in the geometry and the shading, 1500 copies of scanned rocks.
- **Sixteen fixed rays a pixel.** No temporal accumulation, no grain. Turning or walking, the live image flickers no more than a 64-ray reference does (ratio 1.01).

Plan, decisions, measurements and what is not verified in `docs/dag/` (Turkish). Elevation: Copernicus DEM, © DLR e.V. 2010-2014 and
© Airbus Defence and Space GmbH 2014-2018, provided under COPERNICUS by the European Union and ESA; Mapzen Terrain Tiles, SRTM terrain
data courtesy of the U.S. Geological Survey. Colour: Sentinel-2 cloudless 2016 by EOX IT Services GmbH (modified Copernicus Sentinel
data 2016), CC BY 4.0.

### 14 · Motor · December 2026

| | |
|:---:|:---:|
| ![The motor running shut, a quarter of its housing and stator opened: the rotor whole inside it glowing red with heat, the copper blue where current runs](docs/images/motor-calisirken.jpg) | ![Close at the drive end while it runs: the ceramic balls in their cage between the rotor's end plate and the splined shaft](docs/images/motor-bilya.jpg) |
| ![The running motor cut across its axis, arrows for the rotor's pull on every tooth, orange where the iron moves outwards and blue where it moves inwards](docs/images/motor-titresim.jpg) | ![The motor laid out in pieces at full load, coloured by computed temperature: the winding yellow near its 180 °C limit, housing and rotor still dark](docs/images/motor-sicaklik.jpg) |
| ![An electric traction motor on a black granite plinth, the outline of the car it drives drawn in light on the floor around it](docs/images/motor-araba.jpg) | ![The running motor cut open across its axis: the computed flux density in colour, flux lines through stator, rotor and magnets](docs/images/motor-alan.jpg) |
| ![The whole motor laid out in three rows: hairpin winding, slot liners, stator core and sheets above, housing, sleeve and shields in the middle, rotor and shaft below](docs/images/motor-sokum.jpg) | ![The rotor drawn apart, the computed von Mises stress on the faces of its four lamination packs](docs/images/motor-gerilme.jpg) |
| ![The weld end of the hairpin winding with the rear shield off: rows of laser-welded copper ends round the bearing and the balancing disc](docs/images/motor-sargi.jpg) | ![The motor cut along its axis: housing, water jacket, winding, magnets, bored shaft and hybrid bearings, the field in the four skewed packs](docs/images/motor-kesit.jpg) |

One narrow goal: **an engineer's look at a real machine.** The traction motor of an electric car, our own design, never built and
nobody's product: 48 slots, 8 poles, a six-layer hairpin winding, a water jacket, 800 V, 18,000 rpm. The mouse wheel takes it
apart in the order a mechanic would; turned further, it runs the factory line backwards: the welds part, the wire ends untwist,
the hairpins slide out, the stack opens into its sheets. Turned back, the motor goes together and runs again.

![The scene on the screen: at the left the motor's efficiency map, speed along, torque up for driving and down for braking, the running motor's own point walking over it from full load down into braking; at the right the motor itself, a quarter of it cut open](docs/images/motor-verim.jpg)

- **Built from its dimensions.** 446 parts and 1,000 steel sheets, all made by script from one table of dimensions, with real
  threads, a real spline, press fits and clearances. No model file, nothing downloaded. Every piece says what it is made of, how
  it is made and how it sits, and each number on its card is marked as standard, published, assumed or computed by us.
- **Processes instead of textures.** Every triangle knows how its surface was made (turned, milled, ground, die cast and blasted,
  punched, drawn). The tool's marks are computed where the ray lands, so they hold at any distance.
- **Path traced live.** Nothing is baked, because the parts move: three paths a pixel, four bounces, joined by DLSS Ray
  Reconstruction. 40 to 65 frames a second at 2560×1440, the low end with the motor cut open and running. At the section
  every ray is asked the same questions, an empty one where it has none: when each asked only its own, the groups in which the
  card runs its rays fell apart, and tracing the same picture took twice as long.
- **Opened and bent without touching a mesh.** A section is a set of planes the rays step over, and the turning parts are let whole
  through them. For the trembling it is the eye's ray that is moved back by the displacement of what it meets, so 13.7 million
  triangles sway without one vertex being written.
- **The magnetic field, solved.** Nonlinear finite elements of our own: at the peak, held for seconds, 350 Nm at 500 A rms and
  226 kW at the shaft. Without end the motor can give 98 kW at most, by our heat network with coolant at 65 °C. The section shows
  flux density and flux lines turning with the rotor at eight computed loads.
- **The rotor's stress, solved.** 318 MPa in the thin bridge over the magnets at 18,000 rpm. At 420 the steel starts to stretch
  for good (it breaks at 572); at 1.2 times that speed the bridge just reaches it, with no margin left. That limit is the one at
  room temperature: sheets of the kind lose 7 to 17 % of it by 120 °C, and the rotor's heat is not in this calculation. The field
  wants that bridge gone and the centrifugal force wants it thick; the design is decided in those 1.8 mm.
- **It runs, in whatever state you left it.** One key and a car pulls away on the road you choose, with the motor shut, half open
  or laid out in pieces; every piece answers where it lies, and the wheel goes on taking it apart meanwhile. Shut, a quarter of
  all that stands still opens by itself, so that the rotor is seen turning whole inside it. The three phase currents light the
  copper blue, a red light grows where it warms, rotor, cages and balls turn at their own ratios, and the stator trembles under
  the pull of the rotor: a fifth of a micrometre on a hill, shown enlarged with the factor on the screen. Slow motion for what is
  fast, a hurried clock for the heat, both said in one sentence. Each piece's card answers one question, what happens to it at
  work, with live numbers.
- **Losses, heat and trembling, computed.** Every loss by its place, those of the inverter's ripple among them, a heat network of
  some 900 nodes stepped with every frame, the rotor's pull on each tooth and the ring's elastic answer. At full load the winding
  nears its 180 °C within twenty seconds and the motor's electronics cut the power back, as they would in the car. On a 10 %
  grade with a trailer, a test load we chose and no real road, it is the magnets: after 21 minutes and 2,800 metres of climb the
  electronics cut the power to protect them and the car slows from 80 to 38 km/h, because this rotor has no cooling of its own.
  The scene says so in one sentence. Put to the 2012 Nissan Leaf's motor, with the losses its measured efficiency gives, the same
  method finds 130 °C at the hottest place after an hour at 80 kW; Oak Ridge measured 136.
- **A weak place of our own, mended in plain sight.** Our stator is shrunk into its cooling sleeve, but working out the trembling
  showed that only the tips of two screws, with 0.19 mm of play, kept that sleeve from turning. Were full driving to turn to full
  braking within 20 milliseconds (assumed), the sleeve would cross that play and strike each screw like a weight of 400 kilograms
  (3.9 kN); a slower change strikes less. A flange on the sleeve holds it now, clamped between housing and front shield by ten
  bolts. One key cuts the motor across and puts the two side by side, before at the left, after at the right, the movement 150
  times slower and 50 times larger. While the car pulls away the stator swings 1.9 micrometres at worst instead of 4.5, the
  damping assumed. Computed, not measured; what it rests on is on the fifth page of the checks.
- **The efficiency map, with the motor on it.** One key opens what a motor engineer asks for first: how much of the electricity
  becomes motion in the motor alone, at every speed and torque, driving in the upper half and braking in the lower, inside the
  limits that the current, the voltage and (dashed) the heat set. The running motor's own point walks over it: along the
  current's limit as the car pulls away, straight down at full load as the winding warms, into the lower half under the brake.
  Put to the 428 points Oak Ridge measured on the 2004 Prius motor, the same method gives its efficiency 1.0 points too high at
  heavy load and 6.5 at light load. What is missing there acts like a drag of 1.5 Nm, much the same at every speed up to 3,900
  rpm, and we do not know its cause; the map says so itself, and a page of the checks shows every measured point beside ours.
- **How far off it is, on the screen.** Our own motor was never built, so the method is held against one that was measured: the
  2004 Prius motor at Oak Ridge National Laboratory (ORNL/TM-2004/185, 2007 revision), its rotor locked. With nothing adjusted
  our peak torque is 8.9 % too high on average over seven currents; with the magnets' strength taken from the measured voltage,
  and nothing from the torque, the average difference, up or down, falls to 1.7 %. If our own motor errs like the first, its 350
  Nm would be about 320 in metal. An independent solver (NGSolve) finds the same torque as ours on the same drawing and
  materials: that tests our solver, not the motor. One key opens the whole list, with what we assumed.

![Before and after in one divided view, the motor cut across: at the left the stator's sleeve, kept from turning by the tips of two screws, has slipped and strikes them, the yellow line over the joint broken; at the right, held by a clamped flange, it has not moved](docs/images/motor-tutus.jpg)

Plan, measurements, photographs studied and what is not verified in `docs/motor/` (Turkish); the scripts that build the parts and solve
the fields in `tools/motor/`.

## What scene 1 computes

| | |
| --- | --- |
| **Spectral transport** | Path tracing with four hero wavelengths per path (Wilkie et al. 2014), 360 to 830 nm sampled after the eye's sensitivity (pbrt-v4), CIE 1931 observer, reflectances as Jakob and Hanika sigmoid spectra fitted from sRGB on the host. |
| **Sun and sky** | A 5778 K blackbody with limb darkening, attenuated by a spherical atmosphere (Rayleigh, Mie aerosol, ozone Chappuis band). The sky is a 512×256×48-bin spectral map from single scattering through the same atmosphere, recomputed whenever the sun moves. At 10° elevation the sun comes out at about 3480 K. |
| **Light sampling** | Next-event estimation towards the sun's disk and towards the sky *through the openings* (portals), combined with BSDF sampling by multiple importance sampling. |
| **Materials** | Ando concrete (1820×910 mm panels, six tie holes each, V-joints, mottling), polished terrazzo with brass strips, plaster, SF11 and BK7 glass (Sellmeier), water (dispersion, Pope and Fry absorption, capillary-gravity ripples), soap film (Airy thin-film interference), brass. Procedural detail is baked once into a tileable noise texture from the same functions. |
| **Caustics** | Progressive spectral photon mapping (Knaus and Zwicker 2011): photons aimed from the sun at the glass and water, a GPU hash grid sorted with CUB, the gather radius shrinking frame by frame. |
| **Volumetric caustics** | Photon beams (Jarosz et al. 2011): the caustic photons' flights through the haze get their own acceleration structure, and camera rays collect them with ray tracing hardware. |
| **Haze** | Homogeneous participating medium, single scattering of sunlight, with distances sampled inside the analytically computed sunbeams. |
| **Camera and display** | Thin lens with a nine-bladed aperture, Gaussian pixel filter, AgX tone mapping, a lens-glare pyramid, white balance by Bradford adaptation, blue-noise dither for the 8-bit panel. |
| **Denoising** | OptiX AI denoiser with albedo and normal guides. The caustics never pass through it: they are added afterwards so that the spectra stay sharp. |

What the photon pass contributes, at the same 512 samples per pixel:

| Photons off: path tracing alone | Photons on |
| --- | --- |
| ![Without photons only noisy coloured blotches remain](docs/images/photons-off.jpg) | ![With photons: spectra on the wall, coloured fans in the haze](docs/images/photons-on.jpg) |

## Two modes (scene 1)

| | Still | Live |
| --- | --- | --- |
| Goal | converge to the reference | stay fluid |
| Resolution | 2560×1440 traced | 1280×720 traced, upscaled ×2 by `TEMPORAL_UPSCALE2X` |
| Samples | accumulate without limit | one per pixel per frame |
| Denoiser | AI denoiser while under 8192 samples, then the raw image | temporal model every frame |
| Scene 1, crystals | ~8 samples/s | **24 fps** |
| Scene 1, still life (first lighting) | ~16 to 20 samples/s | 26 to 35 fps |

The speeds were measured on the RTX 4080 at 2560×1440 in October 2026.

Space switches between them. In live mode the water ripples and the dust and bubbles drift.

## Decisions worth reading (scene 1)

- **One OptiX program, shading in ray generation.** Rays are traced with `optixTraverse`, threads are regrouped by
  material with `optixReorder` (shader execution reordering), then shaded in place. Measured: without reordering the
  path tracer is **6× slower**.
- **Spheres are custom primitives.** OptiX's built-in sphere is not hit from inside; the water-filled glass sphere
  came out black and bubbles behaved as single films. A one-flag experiment showed zero inside hits; the custom
  intersection reports both roots.
- **Measure before reducing variance.** Two techniques we expected to win (connecting to sunlit patches with
  three-way MIS, and importance sampling the sky map) were unbiased and correct, but lost at equal *time*. The real
  lever was cost: procedural textures took two thirds of the frame; baking them gave 2.3×. Both techniques remain
  in the code, off by default.
- **Caustics stay outside the denoiser.** Tried the other way: it smeared the spectra.
- **Weak dispersion is not paid for.** Water's refractive index varies by about 0.01 across the visible range; camera
  paths refract it along the hero wavelength only. Photons, which carry one wavelength each, stay fully dispersive.
- **Stratified spectral split for the prism.** Pixels that see dispersive glass trace the same path four times with
  the same random numbers, carrying a different wavelength through the glass each time. Giving those pixels 16
  separate samples instead was measured to stall the launch (11 to 48 ms): the samples ran serially in one thread.
- **Dust only for the camera.** Thousands of dust motes in their own acceleration structure with visibility mask 2:
  only primary rays see them. Cost went from 21 ms to nothing measurable.
- **Technically impressive is not the same as visually impressive.** The first finished scene was physically right
  and visually plain. Abundance and colour (fourteen crystals instead of one prism) and a dark room changed that in
  one short pass, without touching the renderer.

## What is verified (scene 1)

| Check | Result |
| --- | --- |
| Spectral self-test (`--selftest`) | D65 white point x 0.31271, y 0.32907; D65 renders as sRGB white to ±0.001; Sellmeier SF11 and BK7 at the Fraunhofer F, d, C lines within 6×10⁻⁵ of the catalogue; Fresnel, thin-film zeros and the Newton colour sequence of a soap film; sigmoid spectrum fit round trip |
| White furnace (`--furnace`) | every surface white, uniform sky: mean luminance 1 within 0.02 to 0.03 % on two seeds. It caught two real bugs on the way |
| Photons against path tracing | sun enlarged to 5° so plain path tracing can find caustics: ratio in caustic regions **0.991**, no double counting |
| Convergence | relative pixel error 0.62, 0.35, 0.19, 0.11 at 16, 64, 256, 1024 samples: the expected 1/√n |
| Distance to a 16,384-sample reference (NVIDIA FLIP, still life) | still mode with denoiser: 0.077 at 16 samples (0.7 s), 0.061 at 256, 0.041 at 1024; live mode 0.115 |
| Non-finite values | none in any run |
| On the real monitor | window on the RTX 4080 (`GL_RENDERER` logged), 2560×1440 at 165 Hz; live frame rate confirmed independently by RivaTuner's overlay |

**Not verified:** motion in live mode was judged from numbers (frame-to-frame difference) and single frames, not by
eye. The sky has no multiple scattering, so it is somewhat darker and less blue than a real one. Caustic light is
gathered at the first two diffuse bounces only (about 0.7 % missing). In live mode the prism's spectrum is grainy.

## Scene 3: the physics

The goal was film realism, not engineering accuracy: a collapse that feels heavy and plausible, from a solver that
holds together under real earthquake records.

| | |
| --- | --- |
| **Bodies** | Rigid convex pieces: 3,006 in the apartment block, 8,404 in the tower, 456 in the house (column and beam segments, slab panels, core walls, brick blocks, balconies, roofs), each with its own hull, mass and inertia. Positions in double precision. Slanting pieces (the roof, the gables) are boxes cut by planes; two pieces cut by the same plane from opposite sides are glued across it, with fibres drawn from a fine sampling of where both are. |
| **Bonds** | 6,857 interfaces carrying 44,378 fibres, after the applied element method: concrete cracks in tension and crushes in compression (30 % residual), bars yield and snap at 6 cm of plastic elongation, shear is cohesion and then friction plus dowel action. What exceeds a capacity becomes a permanent offset, so a column that has hinged stays bent. |
| **Solver** | XPBD on the GPU, 40 substeps a frame. Interfaces are solved Gauss-Seidel in 13 graph colours (the lower bound: the most interfaces on one body), with the multiplier accumulated across passes so capacities bound the total force. Contacts are Jacobi, and both bodies of a pair take the same share (one over the larger of their contact counts), so a pair keeps its momentum. The substep loop is a CUDA graph with branches: the interfaces on a high-priority branch while the contacts work on a copy of the poses taken after the integration (Jacobi between the two). Standing, its time comes from the colour passes more than from the piece count (11-15 ms for both the apartment block and the tower with 2.8 times as many pieces); during the tower's collapse 20-23 ms. |
| **Contact** | A narrow phase lists the pairs whose boxes can touch (one thread a pair); then eight lanes a pair, four pairs to a warp, and the big pairs (two slabs pancaked face to face) a whole warp each on a branch of their own. Sample points, in chunks culled by their boxes, against the other hull's planes; normal corrections averaged within the pair, then one friction impulse at the patch centre with static and dynamic budgets and anchors (as in PhysX), torsional friction and restitution. |
| **Base isolation** | The seismic tower's mat is not bonded to the ground: it rests on rubber, a material soft across (its shear modulus set so that the tower on it swings with a period of 3.5 s, longer than an earthquake's strong shaking) and stiff in compression, that never breaks; a curb round a moat rides with the ground. High-strength concrete (40 MPa) and bars (420 MPa). Measured: nothing breaks at 6, a few panes at 8, at 9 it stands with holes in it. |
| **Glass** | A dark tint under a mirror reflection whose share follows Schlick's Fresnel (a coated pane); the reflection is traced once and lit like everything else. |
| **Determinism** | Contact and interface sums in 2⁻⁴⁰ fixed point instead of floating-point atomics, and nothing else left to the order threads arrive in (the friction anchors' table is rebuilt between frames): the same earthquake brings the same building down the same way, every run. One gap is open: the tower's collapse matches to 24 s, and has once parted later. |
| **Damping** | 5.3 % of critical, measured from free vibration: mass-proportional, relative to the ground, bonded bodies only, with capped accelerations so falling debris stays free. |
| **Earthquakes** | By magnitude, 3 to 9: what the building feels from a quake of that size some 15 km away. Each is made from the waveform of a real strong-motion record (ESM and AFAD TADAS: 2023 Antakya, 1999 Yarımca and İzmit, 2020 Bayraklı), cut to the strong-motion length that size brings, played faster for the small ones, scaled to that size's peak ground acceleration and baseline-corrected so the ground ends where it started; then integrated twice to the ground's displacement. A game's scale, not a seismological one: magnitude alone does not fix the shaking. Longer, or until stopped, the strong part becomes a seamless loop: its end blended into its start, integrated around the loop with the mean of acceleration and velocity taken out (the ground does not drift), played under an envelope with the record's own rise and fall. Stopping fades the ground out over 1.5 s. |
| **Wrecking ball** | A cast steel ball from the camera's side to the clicked point, at most one a second. Its power is a slider: size and speed together, from 0.52 t at 8 m/s (it barely moves a column) through the balanced 4.2 t at 14 m/s (breaks a corner column's foot out) to a meteor, overdone on purpose: 5 m across, 520 t at 110 m/s (one brings the tower down), aimed for gravity. A body like the others, a convex hull of 256 tangent planes, shaded with the sphere's normal. The solver decides what breaks and what topples. |
| **Picture** | OptiX: every piece an instance of its own hull, transforms written by the physics straight into the instance buffer, top level rebuilt every frame. Sun with soft shadows, sky, one bounce off the ground, a metre grid that rides the earthquake. Reinforcing bars are drawn from the fibres' state: across a crack while they hold, as bent stubs once they are gone. |
| **Denoising** | Six samples a frame are grainy while things move. A light SVGF of our own: the lighting (beauty over albedo) is carried along each piece's own motion from frame to frame, checked by body, normal and distance, clamped to the new frame's neighbourhood when a shadow sweeps over it, then a-trous passes that stop at other bodies, normals, depth steps and lighting edges. 2.4 ms at 1080p. The OptiX AI denoiser is one key away (G): cleaner still, but it costs 9.7 ms and slows the physics that shares the GPU. |

What each magnitude does to the three buildings (one run each, measured ~8 s after the shaking ends; the fastest piece
in every run stays below a free fall from the building's top):

| Magnitude | Peak ground acceleration | Strong shaking | Apartment block | Tower | House |
| --- | --- | --- | --- | --- | --- |
| 3 · weak | 0.012 g | 3 s | nothing breaks | not measured | not measured |
| 4 · light | 0.035 g | 5 s | hairline cracks | not measured | not measured |
| 5 · moderate | 0.13 g | 8 s | cracks inside the bonds, nothing falls | nothing breaks | nothing breaks |
| 6 · strong | 0.20 g | 14 s | balcony parapets and some ground-storey infill fall | hairline cracks, drift 0.07 % | two cracks |
| 7 · severe | 0.33 g | 26 s | heavy damage, drift 0.60 %, the frame stands | soft storey: the lobby storey fails, the tower topples whole | six cracks |
| 8 · destructive | 0.70 g | 32 s | soft-storey collapse, the roof drops 13.5 m | not measured | collapses |
| 9 · catastrophic | 1.1 g | 45 s | collapse, the roof drops 12.7 m | collapses | collapses |

Under the real records at full scale (the apartment block, before the contact-share fix) it stood through 2020 Bayraklı, 1999 İzmit and 1999 Yarımca, and fell under 2023
Antakya and Yarımca ×1.5. Pazarcık's record (3.0 g vector peak) sat right at the threshold: it brought the building down
until a modelling bug was fixed at the very end (below), and it stands after it. A building at its limit is chaotic;
that is why the solver had to become deterministic before any of these results meant anything. That record is not
among the magnitudes: its energy sits in short periods, and scaled until the building falls it throws debris unlike
anything else.

Decisions worth reading:

- **Capacities bound the accumulated force, not each pass.** Bounded per pass, two passes carried twice the yield
  moment: a 6 m cantilever that should drop sagged 8.7 cm and stopped. Small "hinge" tests now check every section on
  its own; a frame's behaviour can only be read if its parts are right.
- **Friction belongs to the patch, not the point.** Per-point friction let a block creep 5 mm/s on a 25° slope, and
  friction that only undid the slip within a substep let a 15-block pyramid spread 0.65 m in 30 s; one friction
  impulse per patch, with anchors, brought that to 0.6 mm. Ordered normal corrections spun a box that landed flat;
  they are averaged within the pair.
- **Pushing overlaps apart builds up speed.** Debris pressed into the ground left at 22 to 52 m/s. Separation speed is
  capped; a ratchet in the first cap (allowing the previous separation speed) was found by tracing one block frame by
  frame.
- **A cut column still carries the building.** Wedged under four storeys it holds by contact and friction; removing a
  column means taking the body out of the world.
- **Floating-point atomics made a borderline building fall in one run and stand in the next.** Fixed-point sums made
  it reproducible, which is what made every later measurement mean something.
- **Damping, third attempt.** Explicit damping across interfaces stayed at 0.5 % whatever the coefficient; implicit
  stiffness damping softened the building (period 0.45 → 1.43 s); mass-proportional damping with capped accelerations
  gave 5.3 % without changing the period.
- **The live window draws one state while the GPU computes the next.** Physics and picture on two streams with an
  event between them: 28 fps became 55 to 75.
- **Showing the inner state is a check.** The first frame with reinforcing bars showed bars sticking out of fallen
  brick parapets. A piece's own steel ratio (the balconies') leaked into the brick it touched: bars with zero
  strength that still stiffened the parapet's base 1.8 times, and raised the force that cracks it by as much. No test
  and no clip had shown it. Fixing it moved Pazarcık ×1 from collapse to standing.
- **Pushing an overlap out must not throw things.** Overlaps were pushed out at up to 2 m/s. A brick parapet's
  crushing bond lets it sink a couple of centimetres into the beam; when its last fibre went, the overlap was pushed
  out at once and a 150 kg block left upwards at 3 to 4 m/s (I saw it on screen: light pieces flying instead of falling).
  At 0.5 m/s, bricks thrown from the building (more than 2 m/s gained in one frame, above 1 m) went from 93 to 1
  under Pazarcık and from 44 to 0 before Antakya's collapse; the tests and what each record does to the building
  stayed the same.
- **A denoiser that fits beside the physics.** The OptiX AI denoiser took the grain away completely, but at 9.7 ms it
  slowed the physics from 14.5 to 23 ms (they share the GPU): 40 fps and an earthquake at two thirds of its speed.
  Rigid bodies make a cheaper filter work well: their motion is known exactly, so each surface point keeps its own
  history. Its first version left lit blotches where a falling building's shadow swept the ground; clamping the history
  to the new frame's neighbourhood removed them.
- **A slow physics step is a slow world.** The window takes at most one step a frame, so the tower's collapse at
  40 to 50 ms a step ran at a third of real time. A clock in each part of the contact kernel showed where the time went:
  scanning the samples again in the later iterations (56 %) and the first scan (30 %), waiting on memory more than
  computing. Cheaper arithmetic per point gave nothing measurable; a shortcut that changed the physics (one contact
  iteration instead of four: 16 ms) left the tower standing at magnitude 7. What helped: a narrow phase of one thread
  a pair, eight lanes a pair instead of a warp, the big pairs on a branch of their own reusing their first iteration's
  points, and the contacts running alongside the interfaces, whose 26 small kernels a substep had left most of the GPU
  idle. 20 to 23 ms during the collapse.
- **Measuring it twice found a race.** Run twice, the tower's collapse came out differently (50 and 101 thousand
  broken fibres at the same moment); the apartment block's did not. A pair could take another pair's stale slot in the
  friction anchors' hash table on its way, and the anchor behind it was reset or not depending on which pair came
  first. The table is rebuilt between frames now and a pair looks for its own entry first: the runs match to 24 s.
  Past that they parted once (the roof's drift 75.3 against 76.6 m): a second source, not found yet.
- **A cut face may share only a thin band.** The house's slanting roof and gables are boxes cut by planes; their bonds
  first came from a 4 x 4 grid spread over the box's face, and where the shared part was a thin slanting band the ridge
  got no fibre at all: 163 fibres broke while the house settled under its own weight. Sampling the shared part finely
  and taking the fibres from there: none.
- **A roof either pushes or rests.** Two roof halves leaning on each other pushed the eaves out (2,174 cracked fibres; the
  house without its roof: none). A ridge beam was added, but glued to the gables' faces it pushed them out by 6-9 mm;
  resting on top of them, the house settles with no crack. Each step was found by counting broken and cracked fibres at
  rest, not by eye.
- **An average that does not keep momentum blew up in the biggest collapse.** Contact corrections were divided by each
  body's own contact count. In the tower's collapse two pieces wedged together, one touching many others, pushed each
  other unevenly and rose to 190 m at 105 m/s. With the same share for both bodies of a pair the fastest piece is 43.5
  m/s (a free fall from the top: 43.8); the tests and the apartment block's behaviour stayed the same.
- **A blow is a body, not magic.** A click used to take the piece out of the world (on screen the column "just vanished").
  Now it throws a ball. A 1.4 t ball moved a corner column by only 7 cm: in a model of rigid pieces a blow cannot crush
  locally, it spreads over the whole 2.2 m piece, and the shear capacity of its two bonds eats the momentum before the
  slip reaches breaking. A 4.2 t ball broke the column's foot out and toppled the rest; the solver was not touched.
- **Measure the structure, not what stands on it.** "Roof drift" was averaged over the highest pieces, which were the
  brick parapet; a parapet thrown off read as the roof falling 9.7 m from a building still standing.

**Not verified:** a 5 m cantilever of ten rigid segments is 2.9 times too soft at the default substep count (long rigid
chains converge slowly; the building's measured period, 0.45 s, is close to the code formula's 0.54 s). The building
is not checked against an engineering analysis; the solver's tests (free fall, stacking, slopes, energy, hinges,
determinism, damping, the earthquake loop) are physical sanity checks, 32 of 34 passing, the two failures being the cantilever. Motion was
judged by me, from clips.

## Building

**Requirements:** Windows 11, an NVIDIA RTX GPU with a driver that ships OptiX 9.1 (tuned on an RTX 4080 with 16 GB;
several scenes need most of that memory), Visual Studio 2026 with the C++ workload (MSVC 14.51, its bundled CMake and
Ninja), Git Bash, and Python 3 for the data scripts and tools (`numpy`, `pillow`, `scipy`, `rasterio`, `opencv-python`,
`OpenEXR`, `flip-evaluator`).

```bash
bash third_party/fetch.sh        # CUDA 13.4 redistributables, OptiX 9.1 headers, DLSS SDK, GLFW, stb, tinyexr, cgltf, GL headers
```

Nothing is installed and the graphics driver is not touched: CUDA comes as NVIDIA's per-component archives into
`third_party/`, which is not committed.

```bat
cmd /c build.bat                 :: configures once, then builds build\pc_graphics.exe (the one program)
```

Seven scenes read open data that is fetched rather than committed; run the script once before opening the scene:

```bat
python assets/fener/fetch.py     :: 2 · Lighthouse: the conifers (PlantCatalog via Sketchfab, CC BY 4.0; needs SKETCHFAB_TOKEN, without them the scene draws its own procedural spruces)
python assets/deprem/fetch.py    :: 3 · Collapse: earthquake records (ESM; the Bayrakli record by hand from AFAD TADAS, the script says how)
python assets/koy/fetch.py       :: 5 · The Island: CC0 scans (Poly Haven, ambientCG)
python tools/olcek_veri.py       :: 7 · Scale: maps, stars, galaxies, the cosmic web (sources: assets/olcek/KAYNAKLAR.md)
python assets/orman/fetch.py     :: 11 · Rainforest: CC0 scans (sources: docs/orman/VARLIK.md)
python assets/ates/fetch.py      :: 12 · Fire: CC0 scans (sources: docs/ates/VARLIK.md)
python tools/dag_veri.py all     :: 13 · Mountain: elevation and imagery (sources: assets/dag/KAYNAKLAR.md)
```

Each is re-runnable and skips what is already there. `--help` says what a script fetches and how; `--check` (`check`
for the two in `tools/`) only checks what is there and downloads nothing. Their messages follow the application's
language (set in the gallery), or `--lang en`.

Motor (14) downloads nothing; its parts are made from their dimensions and its fields solved here, once (about fifteen
minutes; also needs `numba`, `shapely`, `manifold3d`, `trimesh`, `matplotlib`, `scikit-image`):

```bat
python tools/motor/build.py      :: 14 · Motor: the parts, the magnetic field at two loads, the rotor's stress
python tools/motor/field.py --sweep   :: all eight loads (an hour or so, resumable)
python tools/motor/build.py run  :: the motor at work: losses, heat, trembling (needs the sweep)
```

The Submarine (8) bakes its light the first time it opens, which takes a few minutes, and keeps it in `cache/`.
The OptiX device programs (`src/scenes/<scene>/device/`) are compiled at run time with NVRTC, so editing them needs no
rebuild: press **F5** in the scene.

## Running

```bat
build\pc_graphics.exe                       :: the gallery, borderless full screen on the primary monitor
build\pc_graphics.exe --scene koy           :: straight into a scene by its folder name; Esc leads to the gallery
build\pc_graphics.exe --windowed            :: in a 1280x720 window
build\pc_graphics.exe --set key=value       :: a setting of the scenes (scenes/<id>.cfg), repeatable
build\pc_graphics.exe --lang en             :: English (or tr); otherwise the one chosen last in the gallery
build\pc_graphics.exe --autotest            :: the whole application once through by script; screens to captures\arayuz
```

| Everywhere | |
| --- | --- |
| Esc | back: help → scene → gallery → out |
| F1 | the scene's keys |
| H | hide the interface |
| F12 | screenshot of the scene (`captures\<scene>_<date>`; scene 1 also writes a linear EXR) |
| F5 | reload the scene's settings and GPU programs |
| ↑ ↓, number keys, Enter, mouse | choose and open in the gallery |
| A | the scene's details in the gallery (how it was made) |
| L | the language: Turkish ↔ English |

Each scene's own keys are on F1 inside it; [DEMO.md](DEMO.md) walks through all fourteen for a demonstration
(Turkish: [GOSTERI.md](GOSTERI.md)). The scenes' measuring tools run without a window, from the same program, for
example:

```bat
build\pc_graphics.exe --scene altinsaat --headless --spp 2048 --denoise --out captures\name   :: a converged still
build\pc_graphics.exe --scene altinsaat --selftest                                            :: spectral self-tests
build\pc_graphics.exe --scene yikim --test                                                    :: the solver's physical tests
build\pc_graphics.exe --scene laboratuvar --lab-test                                          :: the experiments' measurements
build\pc_graphics.exe --scene koy --test                                                      :: Snell's window, colour at depth, ...
build\pc_graphics.exe --scene olcek --test olcek-hassasiyet                                   :: 62 decades in floating point
```

Each scene's full list is at the top of its `src/scenes/<scene>/<scene>_app.cpp`.

For video, several scenes render a camera path: a text file with one pose a line, `x y z yaw pitch fov [time]`
(`src/core/cam_path.h`), one `frame_NNNN.png` per pose, at any size:

```bat
build\pc_graphics.exe --scene orman --path move.txt --ref 16 --w 1080 --h 1920 --out captures\orman_move   :: converged reference frames
build\pc_graphics.exe --scene denizalti --headless --path move.txt --w 1080 --h 1920 --out captures\dz_move :: 16x supersampled
build\pc_graphics.exe --scene yikim --clip kolon --slow 0.25 --path move.txt --spp 64 --w 1080 --h 1920    :: engine slow motion
build\pc_graphics.exe --scene laboratuvar --seq --deney su --tetik --kayit --path move.txt --out captures\lab_move
build\pc_graphics.exe --scene altinsaat --headless --path move.txt --spp 1024 --w 1080 --h 1920 --out captures\as_move
build\pc_graphics.exe --scene ayna --headless --path move.txt --path-ref --gecis 4 --set bake.ss=8 --w 1080 --h 1920 --out captures\ayna_move
```

Ayna's `--path-ref` draws its 16-point pattern shifted to a K x K grid inside the pixel (`--gecis K`, default 2: 64
samples; 4: 256). `bake.ss=8` bakes each light-map texel as the mean of 8 x 8 points over its area instead of its
centre: the shadows our light throws through the arches and mirrors are finer than a texel, and a centre alone steps
along their edges, steps that change every frame as the light moves with the camera (the lamps' map steps too, still).

## Repository layout

```
src/
  app/                the application: window, gallery, loading, the interface over a scene, help, scene registry
  ui/                 the interface kit: rounded panels, shadows, images, text in IBM Plex (OpenGL, one GLSL program)
  core/               what the scenes share: settings files, image reading and writing, GPU readings (NVML), bloom
  shared/             headers shared by host and device code: vectors, tone mapping, spectra
  scenes/
    altinsaat/        1  · spectral path tracer, photon grid, AI denoiser; device/ its OptiX programs
    fener/            2  · world generation, real-time volumetric light, two fixed shots; device/
    yikim/            3  · hulls, the GPU solver (phys.cu), the buildings, earthquakes, tests, denoising filter; device/
    laboratuvar/      4  · the particle solver, liquid surfaces, experiments, recordings, ballistics; device/
    koy/              5  · deterministic spectral ray tracer, the island, under water, the wreck, amphorae; device/
    heykel/           6  · the Menger sponge by distance estimation, ten thousand times closer by perturbation (CUDA)
    olcek/            7  · tree of anchors, layer clocks, CUDA renderer, maps, density maps; the second option, Speed
    denizalti/        8  · room and equipment kit, decal atlas, OptiX oven (device/), OpenGL 4.6 tessellation (glsl/)
    ayna/             9  · the lattice tracer, the maze, the beams, light maps, the mist, the materials (CUDA)
    kuyu/             10 · the endless lattice, one-way walls, the rooms' insides, the structure's light table (CUDA)
    orman/            11 · glTF scans, the forest's placement, tile and torus, baked probe grid, DLSS-RR; device/
    ates/             12 · gas grid, burning wood, coals and sparks, the logs as rigid bodies, DLSS-RR; device/
    dag/              13 · elevation tiles, the near ground, the atmosphere, the binoculars; device/
    motor/            14 · parts and their copies, the take-apart sequence, tool marks, section, field and stress; device/
scenes/               the scenes' settings (<scene>.cfg)
assets/               fonts (IBM Plex), gallery pictures, blue-noise texture, earthquake records; per-scene fetch scripts
tools/                measuring and data scripts: EXR statistics, FLIP and RMSE comparison, flicker, contact sheets,
                      the data of Scale and Mountain, the parts and solvers of Motor (their output is not committed)
docs/                 the working journal, in Turkish: the application's status and architecture; per scene its plan,
                      status and measurements, including what was not verified
third_party/fetch.sh  fetches the dependencies; the folder itself is not committed
```

## Licence

The code is under the [MIT licence](LICENSE), and so are the pictures in `docs/` and `assets/gallery/`, which are
renders of the scenes; where a picture shows third-party data (the stars and the Earth in Scale, the mountains in The
Mountain), that data keeps its own licence and credit, listed below and in [NOTICE.md](NOTICE.md).

- **Scans** (textures and models of scenes 5, 11, 12 and 13): Poly Haven and ambientCG, CC0, fetched by the scripts
  above, not committed.
- **Scene 2's conifers:** "Realistic HD Norway spruce (10/43)" (https://sketchfab.com/3d-models/dcc2eae5908d44e39eecc1e90bc54f0c), "Realistic HD Norway
  spruce (25/43)" (https://sketchfab.com/3d-models/45c8ac84a2b646128b421fa0356627de) and "Realistic HD Engelmann spruce (20/43)"
  (https://sketchfab.com/3d-models/70aae5c721d34f0287e5317b7e4775b2) by PlantCatalog (https://sketchfab.com/PlantCatalog), CC BY 4.0
  (https://creativecommons.org/licenses/by/4.0/), fetched by `assets/fener/fetch.py`, not committed. Changes: read
  from their glTF, their colour replaced by the scene's (only the textures' luminance and alpha are used), placed and
  scaled in the scene.
- **Scene 5's amphora profiles**, written into the code: ArchAIDE consortium (2019), vector profiles of the University
  of Southampton's drawings (P. Copeland, *Roman Amphorae: a digital resource*, 2014), CC BY 4.0,
  https://doi.org/10.5284/1050896.
- **Scene 7's data:** Copernicus Sentinel-2; NASA Blue Marble, GIBS (MODIS, VIIRS) and LRO; JPL DE440; the Minor
  Planet Center; the HYG star database v4.1 (CC BY-SA 4.0); the 2MASS Redshift Survey; Gaia DR3; ESO/S. Brunier's
  Milky Way panorama (CC BY 4.0). The full list with licences is in [assets/olcek/KAYNAKLAR.md](assets/olcek/KAYNAKLAR.md).
- **Scene 13's elevation and colour:** Copernicus DEM GLO-30, © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH
  2014-2018, provided under COPERNICUS by the European Union and ESA; Mapzen Terrain Tiles (SRTM, U.S. Geological
  Survey); Sentinel-2 cloudless 2016 by EOX IT Services GmbH (modified Copernicus Sentinel data 2016), CC BY 4.0.
- **Earthquake records** (scene 3, fetched by `assets/deprem/fetch.py`): ESM, the Engineering Strong-Motion database
  (Mascandola et al., doi 10.13127/esm.3), and AFAD TADAS; original network TK (doi 10.7914/SN/TK).
- **Colour science:** the CIE colour-matching functions and illuminants (CIE, CC BY-SA 4.0).
- **Fonts:** IBM Plex, SIL Open Font License 1.1 ([assets/fonts/LICENSE.txt](assets/fonts/LICENSE.txt)).
- **Fetched at build time** under their own licences: the NVIDIA CUDA redistributables, the OptiX SDK headers and the
  DLSS SDK (NVIDIA's licences), GLFW (zlib), stb (public domain), tinyexr (BSD), cgltf (MIT), the Khronos GL headers
  (MIT).
