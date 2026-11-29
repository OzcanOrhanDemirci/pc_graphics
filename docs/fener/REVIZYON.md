# Fener revision (2026-11-29): the art-direction peak

> The plan of the revision. Written for the sessions that build it (English). Scene state: `DURUM.md`; the
> original 10-01 plan and Özcan's first brief: `PLAN.md`. Reference frames of the scene as it was before the
> revision: `captures/fener_rev/ref/{A,B}/frame_00NN.png` (not in git; regenerate with the command in §6 from
> commit `37b27ac`).

## 1 · The brief (Özcan, through Jarvis, 11-29)

The project asks how far AI can go in a narrow field. Fener (built and closed on 10-01) became the face of his art
direction (video covers, his marketing) but was never taken to the peak. This revision answers: **how far can AI
go in art direction itself.** One question only: *how beautiful does it look, in the spirit of this scene.*
"Amaç gerçek mi değil, sanat yönetimine uygun şekilde güzel görünüyor mu." Physics is a tool here, not a rule
(the notebook's "fizik bükülmez" does not bind this scene); its image-cleanliness rules do.

1. **Composition stays**: moment A (from afar, the beam turning) and moment B (the sublime view). No journey, no
   walking, no player mode, no mouse look: two fixed framed shots, hard cut on a key ("tak tak").
2. **Volumetric fog and depth are the heart**: the fog glowing deeply as the beam sweeps, layered depth, a huge
   world that makes you feel small. "Derinlik ve sis çok önemli."
3. **Craft everywhere**: firs not cardboard ("karton testere"), mountains not flat shapes; high-contrast silhouettes;
   lit places truly lit, dark places truly dark (OLED feel).
4. **The water is what he likes least: "Çok yapay duruyor."** Code, assets or both.
5. **Assets**: anything that fits the scene's soul; CC0 or credited CC-BY, no NC/ND; no copyrighted frames in git.
6. **Clean image**: "Çok net, tertemiz." No TAA, no accumulation, no frame-to-frame randomness; brute-force
   supersampling. Flicker measured with the project's tools.
7. **Performance: "2K 30 FPS. 40 bile değil çünkü amaç en iyi görünmesi."** 1440p at 30 fps is a floor; spend
   everything above it on beauty. Fixed shots exist to pay off here: bake what does not move.
8. **No endless loop**: the definition of done (§3) is the stop line.

Guard (no Golden Hour trap): the identity on his covers stays recognisable: same place, same mood, better. Every
major step is shown side by side with the reference frames at the same moments.

## 2 · Design

### 2.1 Fixed shots, clean pipeline (the foundation)
The cameras never move and the lamp never moves (only its beam turns). So almost everything is static:
- **Bake per view at load** (both views, so the cut is instant), with S = 16 fixed sub-pixel positions per pixel
  (the same every frame): primary hit, and the static light averaged per pixel at high sample counts: moon with
  shadows, fog-sky light with many occlusion rays, the lamp's omni leak, the cabin window, the analytic fog. No noise
  left (check: N vs 2N bake, library "Pişmiş ışığın gürültüsü").
- **Lamp on surfaces per frame without rays**: per sub-sample bake `G` (albedo/pi x cos x visibility x fog
  transmittance x vertical beam profile(el) / r^2) and the lamp azimuth `az`; per frame `G * g(az - phi)` for the
  two beams. (Option: cluster the 16 sub-samples into <= 2 depth layers per pixel to save memory.)
- **The beam in the fog per frame without rays**: per pixel (per depth layer at silhouette edges, coverage-weighted)
  N_v = 256 fixed equi-angular samples along the view ray (the lamp is static, so the positions and their lamp
  visibility are static: bake 256 visibility bits per pixel per layer). Per frame only ALU; samples outside the two
  azimuth wedges are skipped (the beam profile is a Gaussian in azimuth, ~5 deg FWHM, so ~7 samples per FWHM: the
  sum is smooth as phi turns). Static fog terms (moon single scattering, leak, window glow) baked.
- **Remove**: TAA, volume history, per-frame jitter, frame-indexed blue noise, the eye-adaptation loop (fixed
  exposure per view). Dither with a fixed blue-noise pattern (no frame index).
- Per-frame cost is then independent of geometry: heavy trees and terrain cost only bake time.

### 2.2 Water ("çok yapay")
- Waves: a real spectrum (Tessendorf FFT; the Koy scene has one: `src/scenes/koy/koy_kernels.cu`; note the library's
  Hermitian-field lesson), 2-3 incommensurate cascades, light breeze, choppy crests ("keskin dalgalı biraz"); unresolved
  slope variance per pixel footprint added to the roughness (Bruneton et al. 2010 style), so the far sea becomes a
  smooth sheen and no stripes or tiling show. Evaluated per sub-sample per frame.
- Reflections: a per-frame **mirror view** (the flat-water reflected rays, reduced resolution) built with the same
  machinery as 2.1 (its static part baked, the lamp and the beams per frame), so the water reflects the island, the
  lamp's column, and **the beams' glow in the fog** (missing today). The wave normal offsets the lookup; a pre-filtered
  pyramid serves rough lookups. Glints of moon, lamp and window via the filtered NDF.
- Art target: dark deep body; Fresnel merges the far sea into the fog (no horizon line); the moon's glitter path
  (yakamoz) as a column of sparkles, wide near, narrowing to a shimmering band; the lamp as a long broken vertical
  streak; the beam's spill lighting the crests as it sweeps.

### 2.3 Trees
Real conifers (CC0/CC-BY, survey `docs/fener/VARLIK.md`) for the foreground firs and the island forest; alpha-tested
needle cards cost only bake time. Silhouette first: layered drooping branches, gaps where the fog shows. The trail
through the camera island's forest (`distToPolyline(..., s.journey)` in `fener_scene.cpp`) clears trees: keep or
remove only after checking A and B frames.

### 2.4 Fog, depth, values
- **Mist banks** (static, baked): low layers at the base of each landmass so the planes separate (island, headlands,
  far walls rising out of glowing mist). Avoid thin sharp horizontal layers (library: the thermocline "line").
- **Wisps in the beam** (per frame): the beam's scattering modulated by a slowly drifting 3D noise (large soft
  billows + one finer octave, wind ~1 m/s), evaluated only at in-wedge samples: the beam breathes.
- **Values**: deeper blacks (less ambient fog and sky), the moon's halo, the beams and the lamp truly bright. Measure
  the mean luminance per depth layer (front to back each step paler) and the near silhouettes near 0.
- **Far walls**: real DEM (Copernicus GLO-30, as scene 13 does; `tools/fener_veri.py`), heights scaled for art,
  moonlit ridgelines, bases in mist.
- Sky: deep night, moonlit thin cloud veil, the moon's aureole.

### 2.5 Accents
The cabin window must read from A as the one warm point, with a small warm glow in the fog (baked). The beam: keep
width/period; consider the lens aperture (beam ~1.5 m wide at the lantern) and the glare at the "tepe anı".

## 3 · Definition of done (the stop line)
1. Live scene: two fixed shots A and B, hard cut on Space or B; no journey, no player, no mouse look. Gallery card,
   keys, README EN + TR, `GOSTERI.md`/`DEMO.md` updated; CLI tools without the journey and the player.
2. Clean: no TAA, no accumulation, no per-frame random numbers; fixed supersampling. `tools/kararlilik.py` at A and
   B with the beam turning at or below Ada's band (<= 0.0015; Fener was 0.0053-0.0061).
3. >= 30 fps at 2560x1440 in the app in both views (GPU timestamps); VRAM use stated.
4. Art, each shown side by side with the reference at the same moments: water, near firs, fog/depth, mountains,
   cabin glow; identity recognisable.
5. One Codex audit (independent eye), its findings decided and listed.
6. Özcan looks at the desk; one round of his remarks applied; closed. Further ideas go to "later", not done.

## 4 · Work packages (each ends with before/after stills for his phone, via Jarvis)
- **W1** fixed shots + clean baked pipeline (2.1). The look should match today's, cleaner.
- **W2** water (2.2).
- **W3** trees (2.3).
- **W4** fog, depth, values, far walls, sky (2.4).
- **W5** accents (2.5), measurements, texts.
- **W6** Codex audit -> decide -> revise; Özcan's look; memory and lessons.

## 5 · Log
- 11-29: brief, reference frames, this plan; walk/player removed, hard cut (`ba03286`).
- 11-29 conifer survey (`docs/fener/VARLIK.md`, `assets/fener/fetch.py --check`, previews `captures/fener_rev/varlik/`):
  foreground `norway_spruce_10` (PlantCatalog, CC BY 4.0, 18 m, 311k tris; full tiered crown, drooping branchlets) +
  `engelmann_spruce_20` (CC BY 4.0; horizontal tiers, most fog between them: closest to INSIDE); nearest 5-10 m
  `fir_sapling_medium` (Poly Haven CC0); island forest `norway_spruce_25` + `engelmann_spruce_20`. Needle textures are
  256 px wide (enough for a black silhouette); the loader ignores `KHR_texture_transform` (Poly Haven bark tiling).
  Credits for the three CC BY models in VARLIK §3. Not yet tested in our light.
- 11-29 DEM (`tools/fener_veri.py all lofoten`): recommended **Lofoten** (Moskenesøya/Flakstadøya from the north-west;
  lighthouse at 68.09227 N 12.93724 E, scene +z = bearing 144°): separate sharp peaks straight from the sea, 3-4 ridge
  layers at 6-16 km, the highest peak under the moon in A. Real peaks 1010 m = 5-9° above the horizon: scale ~2x
  (`captures/fener_rev/dem/lofoten_{A,B}_x2.png`). Data `assets/fener/dem/lofoten.f32`: float32 LE, 2321 x 1601 at
  25 m, x = -32000 + 25 i, z = -6000 + 25 j, +x right looking along +z, heights m (sea 0); subtract Earth curvature
  d^2/(2R)*0.87 (~19 m at 16 km); GLO-30 is smooth at 7 km: add fine noise. Alternatives Lyngen, Senja.
  Attribution: "Elevation of the distant mountains: Copernicus DEM GLO-30, © DLR e.V. 2010-2014 and © Airbus Defence
  and Space GmbH 2014-2018, provided under COPERNICUS by the European Union and ESA; all rights reserved."

- 11-29 **W1 built** (branch `fener-w1`, not yet on main: see the open bug below). Each shot is baked at load
  (A 0.7 s, B 0.55 s; 634 MB per shot): 16 sub-samples per pixel (a (0,2)-net), the static light, the beam's light on
  surfaces as two (weight, azimuth) pairs per pixel, 256 fog samples per pixel spread over the 16 sub-rays with baked
  lamp-visibility bits, 1024 moon fog samples, and a **mirror image** of the flat sea (a lat-long map from the mirrored
  eye, horizon to 48 deg, the shot's width + 20 deg: the waves look it up; tracing the reflections with shadow rays per
  frame cost 19 ms). Per frame (headless, 1440p): mirror 0.3 + sea 3.6 + beams and compose 3.3-6.1 + glow 0.5 + final
  0.2 = 8-11 ms. No TAA, no accumulation, no frame index; two runs give bit-identical frames. Fixed exposure
  `view.A.ev` 3.34, `view.B.ev` 3.50 (today's adapted values at t = 0).
  Steadiness (`tools/kararlilik.py`, 40 frames, reference = the same method at 64 sub-samples, 1024 fog samples):
  A pixel 0.00042, block 0.00008, FLIP 0.0058; A at the beam's peak (t 4.5) 0.00058, FLIP 0.0065; B 0.00015, FLIP
  0.0025 (Fener's TAA was 0.0053-0.0061, FLIP 0.026-0.038). Live vs reference: mean 0.04-0.22 8-bit levels, p99 2:
  the baked light has converged (no static grain).
  Look vs `ref/` at the same moments: the same picture, the beams' grain gone. One systematic change: the beam's core
  is up to ~15-20 8-bit levels brighter, and the island's forest shows through the beam's lower part at B t = 3. Cause:
  the old renderer applied the soft ceiling (`volume.beam_cap`) to each frame's noisy 8-sample estimate, which darkens
  on average (Jensen); now it caps the converged value. Kept (W4 retunes values). Phone stills:
  `captures/fener_rev/telefon/04-06_sonra_W1_*` (same moments as 01-03), `07_yakin_W1_huzme_once_sonra.jpg`.
  **The app's ~22 fps was not W1** (11-29, session 3, measured by a helper): the monitor was off or not connected
  (Windows listed no display present; DWM advanced one refresh every ~2 s), and in that state every scene runs at
  20-25 fps whatever its own cost: the old Fener (03ef664) 21.3 fps, W1 A 22.5 / B 21.8, Heykel 21, Ayna 24-28. The
  "37 ms upload" was the glFinish waiting on the previous frame's present; the upload itself is 1.5-2.5 ms. VRAM of the
  process: W1 2.73 GB dedicated, 0.14 GB shared (the old Fener 1.77 GB): no oversubscription. The real in-app fps (DoD 3)
  is measured with the monitor on (library: frame time and pacing are real only with a real monitor).

- 11-29 **W2 under way** (branch `fener-w2`, session 4). **A** (`1ba02ac`): the mirror image gets the fog's light (per
  mirror pixel: each sub-ray's distance, 128 lamp-visibility bits, the leak, the moon's single scattering above the water;
  the beams each frame under the same soft ceiling as the eye's fog): the beams' glow, the moon's halo and the lantern's
  glow now show in the water. Mirror pass 0.3 -> 1.9 ms, +154 MB per shot. **B+C** (`929711f`): the FFT cascades wired in
  (`FenerSea::update` each frame 0.5-0.7 ms, mirror pyramid 0.23 ms) and `__raygen__sea` rewritten as §8 C (LEAN slopes
  over each sub-sample's footprint, rough reflection by `tex2DGrad` on the mirror pyramid, LEAN glints of moon, lantern
  and window, each light's visibility baked per sea sub-sample in `seaVis`; `--pview 5` shows it). Findings: JONSWAP down
  to 3 cm held 0.035 slope variance per axis (3x Cox-Munk at 4 m/s): every reflection smeared into one grey; now
  `sea.amplitude` 0.55, `sea.min_wave` 0.10 (field 0.0011 + 0.0060 per axis, tail 0.0005, times the slicks). One of the
  lantern's ten mullions faces shot A, so the lamp's shadow ray from the water hit it and no streak formed in A: the sea's
  lamp ray now stops at the glazing (2.7 m short). The lantern's glint is its glazing's radiance (base + the beams facing
  the water) times `water.lamp_glint` (m^2): the streak flares as a beam turns to the water. **D** so far:
  `water.fresnel_pow` 2.2 (near water dark, the horizon still merges into the fog), `water.moon_glint` 35 (the path shows
  under the moon in A), `water.lamp_glint` 1000 ("loş"). Steadiness, measured before D's values (pow 1, moon 13, lamp
  2000): A 0.00090, B 0.00043 (DoD <= 0.0015; FLIP 0.010 / 0.005). Headless 1440p frame 13.6-17.4 ms; baked 872 MB per
  shot (W1 634), frame buffers 432 MB. Sea luma, bottom sixth: before 0.187 / 0.179 (A t1 / B t3), now ~0.215 / 0.207.
  Stills `captures/fener_rev/w2/{A_t1,A_t5,B_t3}.png`; phone `telefon/08-10_sonra_W2_*` (pairs with 01-03).
  **Open in W2:** the waves' scale (the near water reads as a fine, even lake ripple; "keskin dalgalı biraz" may want
  longer, sharper waves: try `sea.wind` 5, `sea.fetch_km` 4, amplitude ~0.45, swell 0.25 m at 30 m; let his eye on 08-10
  decide first); the slicks do not show (the reflected sky is too even for roughness to read): stronger or drop them;
  kararlilik again with the final values; the in-app fps with the monitor on.

- 11-29 **W2 done** (session 5). Özcan on 08-10: "Su çok daha iyi görünüyor." Then: (1) **the mean reflectance over
  the footprint** (Bruneton, Neyret, Holzschuch 2010's fit with masking, from the view direction's slope variance)
  replaces F at the mean normal: rough water reflects less at grazing angles, calm water more; the mid sea darker
  (A t1 luma 77 -> 68 in the middle band, far band unchanged). (2) **Longer waves**: `sea.wind` 5, `sea.fetch_km` 4,
  `sea.amplitude` 0.45, swell 0.25 m at 30 m (slope variance per axis 0.00023 + 0.00136 + 0.00402; was 0.00001 +
  0.00113 + 0.00595: the slopes no longer all come from the 6 m cascade, the "even lake ripple"). (3) **The slicks
  show now**: at `slick_scale` 120 one zone filled the whole view (changing `slick_min` 0.15 -> 0.05 moved the frame
  by +-1 level); at 60 the whole near sea went glassy (a mirror; the moon's path vanished). Now 30 m, factor 0.35-1.25,
  the noise's threshold narrowed (smoothstep 0.4-0.6): calm and ruffled zones; the moon's path and the lamp's streak
  break into pieces, narrow and bright over the calm water near the shore. Steadiness (40 frames, S 64 reference):
  A t0 0.00054 (block 0.00010, FLIP 0.013), A t4.5 (the beam's peak) 0.00074 (worst frame 0.00146), B t0 0.00039
  (FLIP 0.0086; series in `captures/kararlilik/w2s5_*`). Headless 1440p frame 13.5-17.5 ms. Stills
  `captures/fener_rev/w2/son_{A_t1,A_t5,B_t3}.png`; phone `telefon/11-13_sonra_W2_son_*` (pairs with 01-03) and
  `14_yakin_W2_deniz_once_sonra.jpg` (A t1, 1:1, before over after).

- 11-29 **W3 built** (branch `fener-w3`, session 6). The firs are PlantCatalog's real conifers (`norway_spruce_10`,
  `engelmann_spruce_20`, `norway_spruce_25`: 841 k triangles; CC BY 4.0, credited in README EN/TR and NOTICE; the
  manifest holds only these three), read by Orman's loader (`maxInputs` lifts its 16-input cap: Engelmann's 21 parts,
  its dead lower branches among them; `colourOnly`; each albedo's mean over its opaque texels). A needle card's albedo
  is `mat.needle` times its texture's luminance over that mean, the bark's `mat.bark` (no green: §9.0). Every ray
  alpha-tests the cards (`__anyhit__alpha`, Orman's cone LOD and coverage chain): the bake's sub-samples stop on a card
  in proportion to its coverage over the pixel (alpha to coverage, thresholds stratified over S); shadow and occlusion
  rays return the light let through (`through()`: a cone from the point's footprint to the light's size, moon 0.55 deg,
  lamp `trees.lamp_radius` 0.75 m, window 0.5 m, sky rays 0.5 rad); the fog samples' lamp bits and the sea's light
  bits hold that fraction against fixed thresholds (golden ratio over the bits' order plus a fixed blue-noise offset per
  pixel); a card's shadow rays leave from the light's side. With no models every frame equals W2's (18 pixels differ
  by one level). The forests keep every draw of the rng stream: `trees.var` maps the seven old variants to the models
  (edge: Engelmann, Norway 10, Engelmann; stand: Norway 25, Engelmann, Norway 25, Norway 25). The framing trees come
  from the config (`trees.A1..A3`, `B1..B2`: model, right, forward, height, yaw; standing at the waterline), yaws chosen
  from stills: A's near-left Norway 10 moved 3 deg out (its trunk showed at the bottom left; with the narrower real
  crown its branches still reach ~30 % in) at yaw 135 (the most layered; the island's left end shows again), the far-left
  one 4 deg out (with both at the table's spots the left mass reached 35-40 % and hid the island's end), A's right at
  45 (reaches ~20 %, W2 ~22 %); B's at 270 and 225 (the lightest, most layered left edge). B's lower-right blade in W2
  was a random edge tree beside the camera (bearing 78 deg) whose 7.7 m skirt reached in; a real crown does not, and a
  fir put there shows at the top right (the camera looks up 10 deg) and crowds the moon: B's right stays open. The trail
  clearing stays (the loop draws west to east: without it every camera-island tree east of A moves, B's edges among
  them); its comments now say what it is. Costs: load +1.9 s (272 MB textures), acceleration structures 175 MB (W2
  150), bake A 2.8 s, B 2.1 s (W2 0.9), headless 1440p frame 13.2-17.6 ms (unchanged: no per-frame pass traces).
  Steadiness (40 frames, S 64 reference): A t0 0.00061, A t4.5 (the beam through the near crowns) 0.00086 (worst
  frame 0.00145), B t0 0.00045, B t3 (the beam over the island forest) 0.00092 (W2: 0.00054 / 0.00074 / 0.00039 / -;
  limit 0.0015; series in `captures/kararlilik/w3c_*`). Values: the near silhouettes' mean luma A t1 24.1 -> 23.7, B t3 28.5 -> 25.4, the
  same chroma (the grade's cool lift); the sea unchanged (A t1 bottom sixth 64.8 -> 65.2); the island's forest 2-5
  levels paler (skyline 149 -> 154: narrower crowns let more fog through; W4's values), its skyline a row of separate
  spires, the beam's shafts through it softer but there. Live vs the S 64 reference at the fir: mean |d| 0.8 levels,
  p99 11 at needle edges (1/16 vs 1/64 coverage steps): no static grain. Without `assets/fener/cc0` the app prints the fetch hint and draws
  W2's procedural spruces (the frame equals W2's, 18 pixels by one level). Stills
  `captures/fener_rev/w3/c_{A_t1,A_t5,B_t3}.png`; phone `telefon/15-17_sonra_W3_*` (pairs with 01-03 and 11-13) and
  `18_yakin_W3_koknar_once_sonra.jpg` (A t1, 1:1, W2 over W3).

- 11-29 **W3 revised** (session 7, Özcan's look at 15-18): "Fotoğraftan gördüğüm kadarıyla çok daha iyi olmuş ... İnce
  detaylar bayağı iyileşmiş, silüetimsilik de olmuş", but both sides framed read as a Christmas tree and a frame, and the
  left mass's middle went black (§9.0's new rule). A changed, B not. `trees.A3 = none` (new: the spot stays empty, its
  rng draw kept); `trees.A1` moved out of the frame, (-9.5, 7.3), 31 m, yaw 180, lowered 1 m (new optional sixth value
  `<drop m>`): one branch tip at the left edge across the bright fog band (reach 6-11 % of the width) and a smaller one
  in the top-left corner, found among 14 spots and yaws (`norway_spruce_25` and Engelmann gave bare twigs or nothing);
  `trees.A2`, the right fir, at its spot, yaw 250, lowered 1.5 m: its lowest tiers sweep into the lower-right corner
  (70 % of the corner box, was 0), reach 19 % (was 21 %). Yaw by numbers over 8 stills: at 250 the tiers stay separate
  down to the frame's edge (solid area 2.6 % of the right half, 3.6 % at 270; closer or further-out spots lost the
  corner). Solid black, no gap within 25 px: A t1 5.6 % -> 1.3 % of the frame (left half 8.6 -> 0, the right fir 2.6 %
  as W3's right fir); the frame's mean luma rises 83 -> 98 (fog where the left trees stood). Without the models the
  procedural spruce now stands at the entry's spot, not W2's. Steadiness: A t0 0.00064, A t4.5 0.00088 (worst frame 0.00167; W3 0.00061 / 0.00086 / 0.00145; limit 0.0015 on the mean), FLIP 0.018 / 0.020 (W2 0.013 at A t0: more needle edges against the bright fog); B unchanged (series `captures/kararlilik/w3f_*`). Stills
  `captures/fener_rev/w3/e_A_t{1,5}.png`; phone `telefon/19-20_sonra_W3b_*` (pairs with 15-16) and
  `21_yakin_W3b_sag_koknar.jpg` (the right fir, 1:1).

- 11-29 **The island's left end** (session 8, Özcan on 19-21: "Tamamdır. Daha güzel olmuş." A's framing accepted, but
  "Karşı ada yalnız solu açınca bıçak gibi kesilmiş gibi olmuş. Solda karşı ada biterken oraya bir sahil şeridi koyalım.
  Ağaçlar bir anda bitmek yerine solda seyrelerek sona ersin. Doğal ağaçlık bir ada elde edelim."). The end shot A sees
  is the island's south-west (210 deg from +x towards +z; the tangent from A lies on the near side). `island.point_m` 35:
  the coast runs out into a low bare shore (~1.1 m, smooth) over `island.point_w_deg` 20; over `forest.taper_m` 110 inland
  the trees thin ((1 - k)^1.6 + a few lone ones, by a position hash) and shorten (to 40 %). The forest's rng draws are
  taken on the ground without the point, so no other tree moves (`island.point_m=0` gives the old frame bit for bit);
  the instance indices shift, so needle edges elsewhere move by a few levels; B unchanged (154 px > 12 levels). 155 deg,
  the first guess, was the far side; 55-70 m ran the shore out of the frame. Stills `captures/fener_rev/w3/f_A_t{1,5}.png`;
  phone `telefon/22_sonra_W3c_A_pencere.jpg` (pairs with 19), `23_yakin_W3c_ada_sol_uc_once_sonra.jpg` (1:1, before over
  after). Steadiness not re-measured (only trees at the island's end changed).

- 11-29 **Özcan's live look; the beam's stripes** (session 9). In the app on his monitor (2560x1440 @165 Hz; main = W1-W3
  and the island's end): A 54.4 fps (19.5 ms: sea 9.8, beam and fog 7.0, glow 0.7), B 53.6 fps (19.1 ms); scene build
  ~5 s, bakes A 3.2 s and B 2.5 s; 1.7 GB baked, 0.43 GB frame buffers, 0.27 GB tree textures, 0.18 GB AS. His words:
  "fener ışığı dönerken yaklaşık 2-3 saniyede bir fener ışığının o huzmesinin içi dalga dalga şerit şerit görünüyor.
  başka bir sorun görmedim. fps oldukça yüksek 50-60 fps civarı. görüntü gayet iyi. görüntüyü daha da iyileştirip 30 fps
  bandında max görüntü kalitesi hedefleyelim." Cause: the lamp is a point for its shadow rays, and the lantern's ten
  mullions (0.12 m at 2.47 m: 2.8 deg) threw sharp shadow planes into the fog; every 1.4 s (lamp angle 0 mod 36 deg: t
  1.32, 2.72, ... 5.52, A's aligned beam among them) one sat in a beam's core, split it, and the fixed samples drew the
  plane's edge as stripes; the beam's band dimmed (mean 116.6 -> 114.1). A real lens is ~1.5 m wide and its mullions
  barely dim it. Now the lamp's shadow rays stop `lamp.clear_m` (2.7 m) short of it, as the sea's streak already did,
  and the railing's 28 posts are camera-only like the vane (each threw a plane into the spill). Through a crossing the
  band holds 119.8-119.9. The line that split the frame in the video shoot (notebook, 11-24) was one of these planes seen
  edge-on and goes with them. Steadiness A t1.0 (across the crossing) 0.00059 (worst frame 0.00060), A t5.0 0.00087
  (0.00107), B t3.0 0.00092 (0.00118). The goal from here (his): the best image in the 30 fps band; W4 spends the room.

- 11-29 **The lines below the beam** (session 9). Özcan, live, after the stripe fix: "hepsinde eskiden olmayan o huzmenin
  alt kısmında kalın çizgi gibi bir alan oluşmuş." Then, from the old stills: "Eskiden de varmış." The gallery's
  hardware threw sharp planes from the point lamp
  into the spill below the beam: the rail (a ring at -17 deg), the deck's edge (-30 deg) and the mullions' ends (beyond the
  2.7 m clearance, below -24 deg); with the posts' stripes gone they read as a thick line under the beam, and in A as a
  dark line falling from the lamp to the left (it is faintly in the pre-revision frames too). `lamp.clear_m` now 4.7 m,
  past the deck's edge (4.58 m): nothing of the lantern or the gallery shades the lamp's light; under the beam the spill is
  one soft wedge, and the fog right around the lantern takes a soft glow. The tower's walls do not change (they face away
  from the lamp). Steadiness unchanged: A t1.0 0.00059, A t5.0 0.00087, B t3.0 0.00092. Phone 32 (B and A at 1:1, before
  over after).

- 11-29 **W4: the mountains and the moving fog, tried and turned down** (session 9). The far walls stay as on main.
  The Lofoten DEM (Copernicus GLO-30, x2) replaced the three ribbon walls; as backlit cut-outs they read flat grey, and
  no material showed: in A the fog's moon glow in front of them is ~0.0185 and T to them ~0.32, so a sky-lit snowfield
  adds ~0.0005 through it (at x2 every visible face was also steeper than the snow band). A soft key from above (1.5x the
  moon) on snow above a wandering line, sky occlusion over 1.2 km and an aureole in the sky (in the near fog it only
  greyed them) gave snowy peaks with gullies (phone 24-28). Özcan: "Dağlar olmamış. Dağlar öncekinde belli belirsiz
  silüet formunda o nedenle ellemeyelim. Dağ revizesini iptal edelim beğenmedim. Muhtemelen dağlarda altın saat yaşandı.
  Teknik olarak doğru yaptın ama sahneye hiç uymadı. Sise odaklanalım." Then, on the fog: "Sis teknik olarak doğru olup
  sahneyi boğmasın. Yani daha çok sis değil, daha iyi sis. Olay miktar değil, aynı miktarın netlik, gerçekçilik, ışık
  altındaki o tepkisinin derinliğinin kalitesi. Ve o kocaman dünyadaki küçüklük hissi işte." and "az ama öz sis ... Derinlik
  de sahne kompozisyonunu değiştirmesin ... belki %10 o silüet etkisinden kaynaklı uzaklıktan kaynaklı bir derinlik",
  with a frame from *Inside* as the reference (not in the repo): dark silhouettes lifting toward the fog's value layer by
  layer, a light cone fading smoothly into the volume, almost no texture. The branch `fener-w4` (pushed) keeps the
  mountain work for history; main has none of it.
  - **Wisps** (a helper built them: a tiling 128^3 noise drifting at 1 m/s, band-limited by the sample spacing, the cap
    kept off their breathing; steadiness unchanged, +2-5 ms): looked at live at 0.6 and 1.0, Özcan: "iki sis de böyle
    kaynayan bir su gibi fokurduyormuş gibi kıpraşıyor. Muhtemelen doğru yaptın ... ama istediğim o değildi. Sis böyle
    hareket etmeyen pus gibi olsun." The fog is a still haze; only the beam moves. Not on main.
  - **One bounded try on the old fog** (his Inside frame: the cone fades into the volume): the beam's soft ceiling up and
    its gain down (`volume.beam_cap` 0.15, `volume.beam_scale` 1.2: the far ends ~12 % dimmer, the beam facing the camera
    a deep round glow instead of a flat wash), alone and with darker near silhouettes (`grade.lift` 0.0008 0.0012 0.002),
    live against main. Özcan: "farkı gözle seçemiyorum ... Sisi hiç ellemeyelim, eski halinde olsun yani." Not merged.
  - Turned down on stills before showing: more haze (1e-4 to 1.5e-4 with 3-4 km scale heights) greyed the whole frame;
    a more forward beam phase (g 0.45) washed the aligned beam out further; the haze as an exp layer (2 km) was within
    1-2 levels of the slab and is not kept.
  - **The cabin is gone** (Özcan: "kulübe görünmüyor zaten sahneden komple çıkartabiliriz"): its walls, roof, pane, the
    window's light on surfaces and its glints on the sea (one visibility mask per sea pixel fewer), `window.*`,
    `bake.nwin`/`ref.nwin`, the map's mark, and the texts. Its level ground and the path's clearing stay: the island's
    trees are drawn in sequence, and filling them would move every tree after it.

- 11-29 **Closed** (session 9). W5 (the cabin's warm point) and W6 (the Codex audit) are dropped. Özcan: "Kulübeye gerek
  yok ... Codex denetimi ise gereksiz hale geldi çünkü sahneyi iyileştiremiyoruz :D Sanatla tekniğin en büyük farkı bu
  muhtemelen. Doğru ve yanlış yok güzel var. Codex güzel değil dese ne olacak ondan." Against §3: 1-2 met (two fixed
  shots, a clean baked frame, steadiness A 0.00059-0.00087, B 0.00092, limit 0.0015); 3 met (in the app on his monitor
  A 54.4 fps, B 53.6, before the last two fixes, which add nothing per frame); 4 the water and the firs revised, the fog,
  the depth and the far walls kept as they were by his eye (the mountains and the moving fog were tried and turned down),
  the cabin removed; 5 dropped; 6 he looked live, and his remarks (the stripes, the band below the beam, the cabin) are on
  main. What the revision leaves: the scene he loved, cleaner, with real water and real firs, and the fog untouched.

## 7 · W1 implementation notes (from reading `fener.cu` on 11-29)
Today's chain: `__raygen__surface` (1 jittered ray/px; moon + lamp + window direct with shadow rays, `skyLight` one cosine
ray, the sea: 40-wave sum `waveNormal`, `shadeReflected` traces 1 ray + shadows, Beckmann `glint` for moon/lamp/window)
-> `__raygen__volume` (8 lamp equi-angular + 4 moon samples, blue noise advanced by `frameIndex`) -> `volresolve`
(temporal) -> `compose` -> `taa` -> two bloom pyramids -> `final` (ACES, cool lift, TPDF dither with `frameIndex`).
Exposure: `adaptExposure` follows the metered frame (the beam passing pumps it).

New chain:
1. **Bake, per view, at load (both views; the cut swaps pointers):**
   - surface: S = 16 fixed sub-pixel positions (4x4 strata with fixed offsets; same pattern every frame, both views).
     Per sub-sample trace the primary ray (mask 3). Static radiance averaged per pixel: emission + moon (shadow ray) +
     sky light with ~64 fixed cosine rays + the lamp's omni leak (visibility baked) + window (64 fixed area points),
     fogged. Lamp glass: static base + a dynamic glass term (store az/el of -d). Sky: `skyL`. Water sub-samples: flag
     only (P = o + d*tSea is recomputable); their fog T is analytic.
   - lamp on surfaces: per sub-sample `G` (albedo/pi * cos * visibility * T * lampSurfK * vertical profile(el) / r^2)
     and `az` -> per frame `lampI * G * (g(az - phi) + g(az - phi - pi))`. Start with half2 x 16 per pixel (64 B/px),
     optimise (depth-layer clustering) only if memory demands.
   - volume: per pixel up to 2 depth layers (split the 16 sub-sample depths at the largest gap; coverage weights).
     Per layer N_v = 256 equi-angular positions with fixed u_s = (s + 0.5) / N_v along the pixel-centre ray to that
     layer's depth; bake 256 lamp-visibility bits (8 x uint32). Static fog light per layer baked at high counts: moon
     single scattering (~1024 transmittance-sampled positions with shadow rays), the lamp's omni leak (reuse the bits),
     the window's glow.
2. **Per frame:** lamp-on-surface terms (ALU), the beam in the fog (loop the 256 positions, compute az first and skip
   outside +-4 beamW of phi and phi + pi; then sigma, both transmittances, I, phase, 1/pdf, bit; the soft ceiling
   `beamCap` per layer as today), the water sub-samples (W1: keep today's wave sum and traced reflection with fewer
   sub-samples if the budget demands; W2 replaces both), compose, glows, final with a fixed dither (no frame index).
3. **Remove:** `taa`, `volresolve`, motion vectors, jitter, both histories, `frameIndex` in `blue()`, `adaptExposure` in
   the live path (fixed exposure per view: `view.A.ev`, `view.B.ev` = today's adapted values, so the look matches).
4. **The reference** for `tools/kararlilik.py` = the same baked method with more samples (S = 64, N_v = 1024), not
   the old progressive TAA path ("referans, yakınsamış yöntemin ince hâliyle kurulur").
5. **Check:** stills vs `ref/` at the same moments (look matches, sharper), kararlilik at A and B, fps in the app at
   1440p, VRAM. Then W1's before/after pair to Jarvis.

## 6 · Commands
- Reference / comparison stills (half a beam turn, every 0.5 s; the picture repeats every 7 s):
  `build\pc_graphics.exe --scene fener --loop 14 --seconds 7 --time 0 --view A --out captures/fener_rev/<name>/A`
  (before W1 the command also took `--frames 64`: the old progressive average; every frame is final now).
- One frame: `--scene fener --headless --view B --time 3 --out <file>`; `--pview 1..4` surface, fog, depth, normals.
- Steadiness: `--scene fener --kararlilik --view A --kare 40 --time 0 --out captures/kararlilik/<name>`, then
  `python tools/kararlilik.py captures/kararlilik/<name>`.
- Contact sheet / shrink for viewing: `C:/Temp/fener_tools/sheet.py`, `shrink.py` (read frames as 1600 px JPEG, never
  the 2560 PNG: the viewer posterizes).

## 8 · W2 design: the water (session 3, 11-29; build from this)
**Özcan's words on the sea (10-01, PLAN.md):** "Arada deniz var ve hafif dalgalı, kıpırdıyor, keskin dalgalı biraz."
"Denizin yüzeyinde hafif bir parıldama, loş bir yakamoz yaratıyor." Plan: "koyu, keskin küçük dalgalar; ay parıltı
yolu; fener lambasının titreyen dikey yansıması"; the beam "denizi süpürüp dalga sırtlarını yakar". 11-29: "Çok yapay
duruyor."

**Why it reads artificial today** (W1 stills 04, 06): a uniform mid-grey sheet with one regular pattern of soft wavy
lines (40 sines towards -z, all of one steepness: no wave groups, no spectrum); no dark body; the island and the beams
are not seen in it (the mirror image has no fog light: no beams, no moon in-scatter, no leak; and the slopes, sigma
~0.13, smear every reflection by +-15 deg in elevation); the moon's path and the lamp's streak are faint.
Geometry to know: the moon is at 16.5 deg elevation, so its specular point is at 16.5 deg below the horizon, under the
bottom of both frames (A and B both end at -14 deg). The visible yakamoz is the path's upper part, made by facets tilted
0.02-0.15: it needs real slopes. The island's moon shadow (64 m / tan 16.5 = ~215 m long) lies on the water between the
islands: no moon glitter there.

**A. The mirror image gets the fog's light** (the biggest single change; makes the beams, the moon's halo and the
lamp's glow appear in the water). In `bakeMirror`, per mirror pixel and sub-ray j (origin P_j on the water, direction
r_j, end = its hit): store the hit distance per sub-ray (`mdepth`, log ushort like `depth`); bake the moon's single
scattering (as `bakeVolume`, transmittance-sampled, shadow rays; nm/4 is enough) and the lamp leak (equi-angular, as
`bakeVolume`) into `mstat.rgb` (moon times moonE, leak times lampColor); bake nvm = 128 lamp-visibility bits per mirror
pixel (`mvis`, K = nvm/S per sub-ray, same u pattern as `bakeVolume`). Per frame `__raygen__mirror` adds the beams
like `beamFog` (origin P_j instead of the eye; same wedge skip) times lampColor, under the same soft ceiling
`volBeamCap` as the main view. Cost estimate ~2 ms at 2688x1152 (half the main view's samples).

**B. FFT waves** (replace `waveNormal`). New nvcc file `src/scenes/fener/fener_sea.cu/.h` (add to CMakeLists), class
`FenerSea`, modelled on `KoyOcean` (`src/scenes/koy/koy_kernels.cu`: JONSWAP + cos^2s spreading, Hermitian H(k),
radix-2 shared-memory `fftLines`, quantised omega for loops; copy the 30-line FFT, do not link Koy). Three cascades,
N = 512, incommensurate patches ~256 m, ~37 m, ~6.1 m; each cascade keeps only its k band (no double counting). Fields
per cascade, two real fields per complex IFFT: (Dx + i Dz), (hx + i hz), (Dxx + i Dzz), (Dxz + i h). Choppiness lambda
(Tessendorf): J = [[1+l Dxx, l Dxz], [l Dxz, 1+l Dzz]], effective slopes s = J^-T (hx, hz). Pack per texel
T0 = (l Dx, l Dz, J sx, J sz), T1 = (J sx^2, J sz^2, J sx sz, J) with J = max(det, 0.05) (area weighting: the
compressed crests count less), then a mip pyramid by averaging (LEAN: filtered moments stay exact). Textures wrap,
linear, mip linear, maxAnisotropy 16. Spectrum start (art, in cfg `sea.*`): wind 4 m/s towards -z (the camera's shore),
fetch ~2 km (peak ~2.3 m, Hs ~0.1 m: "small sharp waves"), gamma 3.3, spread ~6, lambda ~1, a weak long swell, the tail
below the finest cascade as a constant slope variance (~0.0005 per axis). Slicks and cat's paws: a static
low-frequency noise m(x,z) in [0.3, 1.2] over 50-200 m scaling the two fine cascades (mean x m, moments x m^2): the
patchiness of real calm water, the strongest anti-CG cue. Loop: omega quantised to 2 pi / sea.loop (e.g. 56 s = 8 lamp
periods; the kararlilik reference uses the same time base).

**C. Per sea sub-sample** (`__raygen__sea`): P on y = 0; footprint dP/dx, dP/dy from the sub-sample's screen footprint
(pixel / sqrt(S)) projected on the plane (anisotropic at grazing angles: that is what keeps the far sea from striping);
invert the displacement once (x0 = P - D(P), the two coarse cascades); per cascade `tex2DGrad` T0, T1 at x0 (uv = x0 /
patch, grads = dP / patch): mean slope mu = sum(J s / J) (fine cascades times m), covariance = sum(moments - mean^2)
(+ tail). Normal from mu; Fresnel; reflection r with the parallax correction (L0 as today). **Rough reflections:** build
a mip pyramid of the per-frame mirror image (CUDA kernel after `__raygen__mirror`, mirror as a mipmapped texture,
clamp) and read it with one `tex2DGrad`, the gradients = the mirror-uv change of r when the slope moves by 3 x each
column of the covariance's Cholesky factor. **Glints** of moon (disc), lamp, window with the LEAN Gaussian in slope
space: D(h) = exp(-0.5 (hs - mu)^T C^-1 (hs - mu)) / (2 pi sqrt(det C) cos^4 th_h), radiance = F D G E / (4 cos v)
(plane normal for cos), the lamp's E with the beams' azimuth and vertical profile (so the sweeping beam lights the
crests), each light times a baked visibility bit per sea sub-sample (moon, lamp, window: three 64-bit masks per pixel,
traced in `bakeSurface` for the sea sub-samples: the island's moon shadow on the water, the trees hiding the window).
The tail variance floor keeps sub-pixel sparkle from aliasing; check with kararlilik (reference S = 64 filters finer and
must agree).

**D. Values**: the body near-black (`water.deep`), the near water dark, the far water a Fresnel band of the fog that
merges into the fog (no horizon line). The moon's path dim ("loş"), the lamp's streak long and broken, the beams'
reflection a soft broken glow under each beam. If the path stays too weak with honest slopes: first the fine cascade's
strength and `water.moon_glint`; moving the moon lower changes the composition: ask Özcan (through Jarvis) first.

**E. Order and checks**: A first (visible on its own, with the old waves), then B+C, then D. Each step: stills at the
same moments as `ref/` (A t 0 and 2, B t 3; 01-03 are the "before"), kararlilik A and B (<= 0.0015), headless frame
time, VRAM. Phone stills for Özcan via Jarvis: water before/after pairs against 01-03.

## 9 · W3 design: the trees (session 6, 11-29; build from this)
**Özcan's words:** "karton testere" (DURUM: "yakın köknar kalitesi (karton testere görünümü), ormanda huzmeyle beyaza dönen
iğneler"). Brief §2.3: real conifers, silhouette first, layered drooping branches, gaps where the fog shows. Line numbers
below are those of `fener-w3` at `5560b20`.

### 9.0 The art rule (Özcan, 11-29, through Jarvis; binds every choice below)
"Köknarlar da gerçek model olsa da o karanlık silüet hissini vermeli. Yemyeşil canlı falan olursa atmosfere uymaz."
The models are there for the form and the edge, never for colour: layered tiers, drooping branchlets, the dead lower
branches, gaps where the glowing fog shows through. Inside's silhouette language stays; the saw-teeth become a rich
edge. So:
- **No green.** The needles' albedo takes only the texture's luminance pattern: `albedo = lum(tex) / mean_lum(tex) x
  mat.needle` (the hue comes from `mat.needle`, today's near-black, near-neutral 0.030 0.040 0.036), not a tint of
  the texture's own colour. Bark the same with `mat.bark`.
- **The silhouettes stay dark** against the fog: measure the near framing trees' mean luma in A t1 and B t3 before and
  after (it may not rise by more than a few 8-bit levels) and their chroma (near 0).
- **Where the beam grazes them a little form may show** (the rim of a tier, the needles in the beam's spill), never
  foliage in daylight colours. If the beam turns needles white ("huzmeyle beyaza dönen iğneler", DURUM), lower it.
- **The framing of A and B stays recognisable** (the silhouettes on his covers): 9.8 item 1's recommendation holds;
  ask Özcan through Jarvis only if it cannot be kept.
- **One tree beside us, never a frame** (Özcan on 15-18, 11-29: "2 tarafta da olunca yılbaşı ağacı hissi ve çerçeve gibi
  olmuş ... sadece sağda köknar olsun, solda açıklık olsun ki hani bir ağacın yanındaymışız gibi olsun"; then "çok az
  olsun. Yani uçları görünsün. Dal gibi"). In A one fir on the right fills the right side down into the lower-right
  corner; on the left only a branch tip or two from a tree outside the frame. A crown seen through its core, or two
  crowns overlapping, becomes a black mass that stops reading as a tree ("ağacın ortası simsiyahlaşmış. Ağaçlığını
  kaybetmiş gibi"): keep a near tree's core out of the frame so its tiers and the fog between them carry it. B stays
  as it is ("Yüce kamerada ise gayet iyi solda hafif var yücelik ön planda").

### 9.1 Today's trees (what is replaced)
**The mesh** (`makeSpruce`, `src/scenes/fener/fener_scene.cpp:134-208`): unit height, trunk at the origin, scaled per
instance by its height in metres. Trunk: a 7-sided lathe (r 0.011 -> 0.002 of height). Dead twigs: single triangles on the
bare trunk below `crownBase`. Crown: whorls from y 0.985 down to `crownBase`, spacing 0.02-0.04 of height, 5-7 branches per
whorl, golden-angle turn. **Each branch is one vertical sheet** (`:168-177`): a top polyline A[0..7] along the branch
(drooping 0.26-0.50 x its length) and a lower edge B = A minus a skirt height `sk` (1.45 x whorl spacing, tapering to the
tip); 7 quads A-B. Along B hang 3 triangular "teeth" per segment (`:178-188`, swept towards the tip), short teeth on top
(`:189-197`) and a pointed tip (`:198-202`). Branch length 0.26 (1-u)^0.9 + 0.014 of height (x 0.8-1.12): **the crown's
base radius is ~0.25 of the height** (7.5 m for a 30 m tree). About 7 k triangles per variant. Variants (`:488-492`): 3
"full" (`crownBase` 0.05, skirt to the ground: forest edges and the framing trees) and 4 "stand" (`crownBase`
0.34-0.49: bare lower trunk, inside the forest); meshes named `spruce0..6` (`fenerMap` relies on the names, `:683-687`).
**Why it reads "karton testere"**, visible in `telefon/11_sonra_W2_son_A_pencere.jpg` and `13_...B_yucelik.jpg`: (1) every
branch is an opaque flat blade with no holes, so the fog never shows through a branch and each tier is a solid black
plate; (2) its lower edge is a regular row of equal triangles (3 per segment, similar length and sweep): a saw blade;
(3) `FMeshCPU::tri` (`:59-69`) gives every triangle its face normal, so a sheet is lit as one flat card (no shading
across it, no needle texture); (4) one constant albedo per material (`FM_NEEDLE` 0.030 0.040 0.036, wrap
`mat.needle_wrap` 0.25; `FM_BARK` 0.030 0.028 0.026; `:403-404`), (5) the same three meshes and the same regular whorl
symmetry everywhere, and the tiers are evenly spaced and all droop alike.

**Placement** (all in `buildFenerScene`, one `std::mt19937 rng(7)` stream shared by every loop, `:417`):
- Lighthouse island (`:514-533`): jittered grid `forest.spacing` 4.4 m over +-280 m; skipped below 1.8 m ground, within
  17 m of the tower, 13 m of the cabin, 2.2 m of the keeper's path, slopes > 0.9; height 18-32 m, capped near the tower
  (`min(h, 10 + (r - 17) 0.55)` for r < 40 m); `edge` (open ground within 11 m, r < 30, or path < 9 m) -> a full
  variant, else a stand variant; random yaw.
- Back islands (`:534-544`): 9 m grid, 75 % kept, full variants, 14-24 m.
- Camera island (`:579-594`): 4.4 m grid over x -700..1000, z -1650..-420; excluded: the view corridors `inViewA`/`inViewB`
  (`:570-578`), glades (`fbm > forest.glades` 0.63), random gaps (`forest.gaps` 0.08), **the trail clearing**
  (`distToPolyline(px, pz, s.journey) < 2.4`, `:587-588`; the journey is the Catmull-Rom of `journey.points`, `:545-565`,
  a leftover of the removed walk: it runs from A south-east and ends at B from the south-west, i.e. behind both cameras),
  6 m around A and B; edge trees full, the rest stand; 18-32 m.
- The framing trees (`:595-609`), in each view's (right, forward) frame; `A` looks +z (right = +x); B's frame uses the
  corridor axis bF = normalize(-B.x, -B.z) = (-0.7875, 0.6163), bR = (0.6163, 0.7875), not the camera's (the camera is
  turned 9 deg right of bF by `view.B.yaw`). Ground from `cameraIslandH` (a Python port, checked against the C++ formulas):

  | tree | (right, fwd) | world (x, z) | ground | height | mesh | bearing from the camera axis (half width) |
  |---|---|---|---|---|---|---|
  | A L1 | (-9.5, 11) | (-9.50, -459.00) | -3.75 | 30 | spruce0 | -40.8 deg (31.5) |
  | A R1 | (12, 12.5) | (12.00, -457.50) | -0.47 | 28 | spruce1 | +43.8 deg |
  | A L2 | (-14, 19) | (-14.00, -451.00) | -1.83 | 26 | spruce2 | -36.4 deg |
  | B L1 | (-11.5, 9.5) | (675.43, -543.20) | 0.86 | 30 | spruce1 | -59.4 deg (38.4) |
  | B L2 | (-16.5, 17) | (666.44, -542.52) | 2.67 | 26 | spruce2 | -53.1 deg |

  **Every framing trunk stands outside the frame**; only the 7.5 m skirts reach in (A's left mass to ~28 % of the width,
  the right to ~22 %). A's three stand in the cove's water (the cove `carveCove` is wider than A's frame: at 10-14 m
  forward the dry points start at |right| >= 14-16 m), which nobody sees: the sea plane clips them and A's frame bottom
  (-14 deg) meets y = 0 only beyond 18.4 m (B: 19 m). Their yaws are `U(rng)` draws at the end of the stream: **any
  change to how many draws the loops before them make turns them**. Not every tree in the frames is in this table: B's
  lower-right branch and its top-left twigs, and A's right edge partly, come from the random camera-island loop (edge
  trees just outside the corridors).
- Instances: ~32 000 (DURUM F1: 31 957; the app prints `scene: N meshes, N instances` at load, `fener_app.h:137`).

**Tracing**: every instance mask 1 (blocks light; the lantern glazing and the window pane are mask 2, camera only).
Primary rays of the bake `trace(o, d, tmax, 3u)` (`fener.cu:223-245`) and the mirror's `trace(P, r, 2e4, 1u)` (`:525`);
all occlusion through `visible()` (`:246-250`, mask 1, terminate on first hit). Both use
`OPTIX_RAY_FLAG_DISABLE_ANYHIT`; every GAS input has `OPTIX_GEOMETRY_FLAG_DISABLE_ANYHIT` (`fener_renderer.cpp:258`); the
hit group has no programs (`:160`), 2 payloads (`:136`), one hit record (`:203`); GAS built without compaction
(`buildAS`, `:217-231`). **How a tree enters the bake**: `bakeSurface` (`:356-428`) -> `staticLight` (`:258-315`): moon
shadow ray, the lamp's leak and beam weight `Lb` (shadow ray to `r - 0.6`), 16 window points (`nwin`), 16 fog-sky rays
(`nsky`, 60 m) -> times `m.albedo / pi` (sky times `m.albedo`) with `m.wrap`; `Lb` -> `foldBeam` -> the two `lamp` pairs.
`bakeMirror` (`:507-558`) the same for what the water reflects. As occluders: the sea sub-samples' moon/lamp/window bits
(`:403-409`), the fog samples' lamp bits and leak, the moon's fog samples (`fogRayBake`, `:456-492`: `visible` at `:469`,
`:489`), in both `bakeVolume` and `bakeMirror`. **No per-frame pass traces a ray** (`__raygen__mirror`, `sea`, `compose`,
`final`, `:633-907`), and no baked buffer's size depends on the geometry: per-frame cost and baked memory stay as they are.

### 9.2 Loading: reuse `OrmanAssets`
`src/scenes/orman/orman_assets.{h,cpp}` is already linked into the one executable (Ates reuses it: `ates_app.h:29`). It
reads glTF with cgltf, PNG/JPG with stb, uploads mip-mapped texture objects (albedo sRGB-decoded and averaged in linear
light; an alpha map as a one-channel **coverage chain**: level 1 holds the share of each 2x2 block over the cutoff, later
levels average that, `orman_assets.cpp:181-189`), detects PlantCatalog's alpha in the PNG base colour (`:303-307`) and Poly
Haven's `_alpha` file, and returns `OProtoCPU` (geoms: pos, nrm, uv, idx, material) and `OMaterial` (`albedo`, `alpha`,
`alphaCutoff`, `flags & OMAT_ALPHA`, `texelArea`, `tint`). Four changes, the defaults keeping Orman and Ates unchanged:
1. **The 16-input cap** (`:367`, `ORMAN_MAX_INPUTS`, there for Orman's per-input hit records) silently drops primitives in
   `whole` mode: `engelmann_spruce_20` has 21 and would lose `fol 2` (9.7 k), `fol 2 dying/dead`, **`angel brch dead`
   (21 k, its sparse dead lower branches: the INSIDE look)** and `brch cut 02`. Add `int maxInputs = ORMAN_MAX_INPUTS` to
   `loadModel`; Fener passes a large number (it merges the inputs into one mesh).
2. `bool colourOnly = false` member: skip normal and `arm`/spec-gloss maps (at night and as silhouettes they add nothing;
   they double the texture memory).
3. Record per texture the mean linear colour over texels at or above the cutoff (`OTexture.mean`, computed on level 0
   while it is in memory) for the albedo normalisation (9.3).
4. Nothing else: `KHR_texture_transform` (Poly Haven bark tiling) stays ignored; it only matters when the bark is lit.

**How to call it.** PlantCatalog files have one primitive per node and every node is a part of the one tree: load with
`whole = true` (else each node becomes its own "variant"). `whole` keeps the root translation (Sketchfab's Z-up -> Y-up
root matrix is applied, fine): recentre in Fener. `fir_sapling_medium` loads with `whole = false` (three trees a/b/c,
nodes `_LOD0`, each at its own origin). `Picea_branch` has a normal map and no base colour: `albedo` 0 (the loader prints
"renksiz malzeme"): use `mat.bark`. Ownership: an `OrmanAssets trees` member of `FenerApp` (`fener_app.h:24`), root
`assets/fener/cc0`, loaded once before the first `rebuildScene` (`:133`) and **not** on F5 (F5 calls `rebuildScene`; the
textures stay; `uploadScene` frees only `sceneBuffers_`, so the textures must not go there). Only the models placed are
loaded. **If `assets/fener/cc0` is missing** (a public clone without `SKETCHFAB_TOKEN`), print one line and build today's
procedural spruces: `makeSpruce` stays as that fallback, not as a mode.

**Into Fener's mesh** (new `fenerTreeMesh(const OrmanAssets&, int proto, int matBase, FenerScene&)` in `fener_scene.cpp`):
merge the proto's geoms into one `FMeshCPU` (one build input), with `uv` (new `std::vector<float2> uv` in `FMeshCPU`), the
glTF per-vertex normals (smooth: the cards' bent normals) and per-triangle material `matBase + k` (`mat` is a byte:
13 + 9 + 15 + 15 (+ 3 for the sapling) materials fit); **normalise to unit height**: x, z of the trunk base = centroid of the vertices in the lowest 0.3 m,
y0 = bmin.y, scale 1 / (bmax.y - bmin.y). Then `place(mesh, pos, h, yaw)` (`:495-501`) works unchanged: h is the height in
metres, as today. Name the meshes `spruce_<id>` and give `FMeshCPU` a `bool cutout` (any-hit enabled) and `bool stand`
(for `fenerMap`'s crown discs, `:683-687`, which test names today). Crown radius / height of the models (bbox half
width): `norway_spruce_10` 0.168, `engelmann_spruce_20` 0.114, `norway_spruce_25` 0.076 (today's 0.25): **real crowns are
1.5-3x narrower**; 9.5 handles the framing. `FENER_MAX_MESHES` 64: 15 today + 3-6 tree meshes fit.

### 9.3 Alpha testing in every ray, and the per-hit data
**Any-hit, not opacity micromaps.** OptiX 9.1 has OMMs (`third_party/optix/include/optix_micromap.h`), but the repo has no
OMM baker (no use in `src/`): one would rasterise each card's alpha into micro-triangles (a few hundred lines), and its
only gain is traversal speed, which here is bake time only. The coverage scheme below needs the any-hit anyway (OMM states
are binary at level 0). Revisit only if a shot's bake exceeds ~10 s.

**Device side** (`fener.cu`): port Orman's `__anyhit__alpha` and `coneLod` (`orman.cu:48-100`) and `sunThrough`
(`:133-140`). Payloads 4 (`fener_renderer.cpp:136`): p0 cone width at t = 0, p1 cone spread (rad), p2 the ray's role
(`ORAY_SHADOW`, or `ORAY_SAMPLE(k, n)`: its index in a set of n), p3 the transmittance of a shadow ray. The any-hit
reads `params.instances[optixGetInstanceIndex()]` -> `params.meshes[in.mesh]` -> `mat[prim]`, `uv`, `materials[...]`;
an opaque material (bark) returns at once (accepted). The instance's uniform scale for the cone goes into `FInstance`
(`fener_params.h:39-43`, use a `pad` slot; `length(r0.xyz)`).
- **Primary rays** (`bakeSurface` sub-sample j, `bakeMirror` sub-ray j): role `ORAY_SAMPLE(j, S)`; close up (cone LOD < 0)
  the level-0 cut at `alphaCutoff`; further away each of the pixel's S sub-samples has its own threshold ((j + frac) / S,
  turned per triangle by a hash of instance and primitive, as Orman), so a crown's coverage becomes the share of the 16
  sub-samples that stop on it (alpha to coverage). Cone: primary width0 0, spread = the pixel angle / sqrt(S)
  (`2 tanHalfY / height / sqrt(S)`, 1.2e-4 rad in A); the mirror's = max(its azimuth step 2 mAzHalf / mW, its elevation
  step 2 mElMax v / mH) / sqrt(S). A ref bake (S 64) uses /64: the reference filters finer, as it should.
- **Shadow and occlusion rays**: `visible()` becomes `float through(o, d, tmax, width0, spread)` returning the
  transmittance (Orman's shadow branch: a leaf lets through 1 - its coverage at the cone's level, `REQUIRE_SINGLE_ANYHIT_CALL`
  so no leaf counts twice, terminate below 0.03; an opaque hit returns 0). Width0 = the footprint of the point it leaves
  (a surface: `h.t x` the primary spread; a fog sample at t: `t x` the pixel angle); spread = the light's angular radius:
  moon `tan(moon.radius_deg)`, lamp `(trees.lamp_radius - width0) / r` (clamped >= 0; start 0.75 m, the lens, §2.5), window
  0.5 m / r, sky rays 0.5 (one ray's share of the hemisphere at nsky 16). Callers:
  - `staticLight`: moon (`:268`), lamp leak and `Lb` (`:276`), window points (`:296`), sky (`:309`, `open` = T): **times
    T** (floats: no binary aliasing at all).
  - `fogRayBake`: the leak (`:472`) and the moon samples (`:489`): times T. **The lamp bits** (`:469-470`) stay one bit per
    sample: set when T > theta_s, theta_s = fract((k S + j + 0.5) 0.6180340 + blueFixed(x, y, 13)) (k-major, so the
    samples a beam's wedge selects, contiguous k ranges, are stratified among themselves; a fixed blue-noise offset per
    pixel). Pass the pixel (or mirror pixel) coordinates into `fogRayBake` for this.
  - `bakeSurface` sea bits (`:403-409`): bit j set when T > fract((j + 0.5) 0.6180340 + blueFixed(x, y, 14)).
- **Why**: the camera and the trees never move, so **nothing alpha-tested can flicker frame to frame by itself**; the
  primary sub-samples and every float term are baked once. What moves is the beam over fixed visibility: the fog samples'
  lamp bits (`beamRay`, `:597-626`) and, smoothly, the surfaces' `G g(az - phi)`. Needle-scale binary visibility would
  make the beam's shafts through and behind crowns a fixed random 0/1 pattern that the turning wedge reads differently
  every frame: grain that crawls. The cone-filtered T makes each sample's visibility smooth, and the stratified
  threshold keeps the in-wedge share right. **If kararlilik still fails in the shafts**: 2 bits per sample (T in 4 levels:
  `vis` doubles, +117 MB per shot at nv 256, +~60 MB for `mvis`), not more samples.
- **Self-shadowing of cards**: a shadow ray towards a light behind the card (the moon is in front of the camera: back
  light) starts on the card and crosses it at once; with `offsetRay(p, n)` on the eye's side every back-lit needle shadows
  itself and `wrap` never acts. For `cutout` materials offset along `faceforward(ng, l)` (the light's side).

**Host side** (`fener_renderer.cpp`): hit group gets `entryFunctionNameAH = "__anyhit__alpha"` (`:160`, as
`orman_renderer.cpp:240-242`); `numPayloadValues` 4; `trace`/`visible` drop `OPTIX_RAY_FLAG_DISABLE_ANYHIT` (they pass the
four payloads to `optixTraverse`); per-mesh geometry flag: `cutout` meshes `OPTIX_GEOMETRY_FLAG_REQUIRE_SINGLE_ANYHIT_CALL`,
the rest keep `DISABLE_ANYHIT` (terrain, walls, buildings stay on the fast path); one build input per mesh, so one hit
record still serves. Compact the tree GAS (copy `orman_renderer.cpp:345-375`; `ALLOW_COMPACTION`). Upload `uv`.

**Per-hit data the bake needs** (computed in `trace()` after the traversal, from the hit object, `fener.cu:223-245`): p,
ng, ns (two-sided as today; smooth glTF normals), material index, **uv** (barycentric), and **albedo** =
`tex2DLod(albedo, uv, coneLod at h.t) x tint` (or the material's constant when it has no texture). New fields: `FMesh.uv`
(`const float2*`), `FMaterial` += `unsigned long long albedoTex, alphaTex; float alphaCutoff, texelArea; float3 tint`
(appended: `FMaterial{a, kind, e, wrap}` at `fener_scene.cpp:398` stays valid), `Hit.albedo`. `staticLight` takes the
albedo as an argument instead of `m.albedo` (`:301-302`, `:312`). No normal maps, no translucency term: the needles use
`wrap` (`mat.needle_wrap`), which with the self-shadow fix lets the moon through the crown's rim. **Albedo
normalisation**: tint each foliage material so its mean (9.2 item 3) equals `mat.needle`, bark to `mat.bark`, times
`mat.tree_k` (1.0 start): the forest keeps today's values (W4 retunes) and does not "turn white in the beam" (DURUM:
"huzmeyle beyaza dönen iğneler"; PlantCatalog's needle colour is far brighter than 0.035).

### 9.4 Costs
- **Per frame: unchanged** (no pass traces; buffers the same size). Check: headless 1440p frame 13.5-17.5 ms (W2).
- **Geometry**: `norway_spruce_10` 311 k triangles, `engelmann_spruce_20` 345 k, `norway_spruce_25` 185 k,
  `fir_sapling_medium` 1.53 M (load it only if placed). The three PlantCatalog models: 0.84 M triangles; GAS compacted
  ~35-60 B per triangle -> 30-50 MB; vertex, normal, uv, index, material buffers ~40 MB (cards: ~2 vertices per
  triangle). The IAS stays ~32 k instances (~2.6 MB of instance records). The procedural meshes go (~50 k triangles).
- **Textures** (measured from the PNG headers): all maps with mips would be 134 / 197 / 192 MB for 10 / Engelmann / 25;
  colour + alpha only (`colourOnly`) ~70 / 105 / 100 MB (foliage strips 256 x 1024-8192, bark 1024 x 4096). The two
  Norway spruces ship identically named textures in separate folders: the loader keys by path and loads both (~60 MB
  duplicate; acceptable, or point 25's lookups at 10's folder if memory matters). Total for W3: **~0.35-0.45 GB**; the
  process was ~3.2 GB after W2 (W1 2.73 GB + 2 x 238 MB): ~3.6 GB of 16.
- **Load time**: stb decodes ~45 PNGs (256 x 8192 strips) and builds mip chains on the CPU: estimate 3-6 s, once (not on
  F5). GAS builds ~0.3 s.
- **Bake time**: today ~0.7 s per shot (W1; W2 added the mirror's fog, the app prints it). Rays into crowns now call the
  any-hit at every card (texture fetch) until an opaque texel; back-lit shadow rays cross whole crowns. Estimate 2-5x on
  the pixels that see trees, so ~2-4 s per shot; measured, not assumed. **TDR**: the bake runs in bands of 32 rows
  (`bakeView`, `fener_renderer.cpp:399-411`) so no launch holds the GPU 2 s; if any band of the slowest pass exceeds
  ~0.5 s (time one band with events once), halve the band.

### 9.5 Placement
**Keep every loop's draws.** Positions, heights and yaws of all ~32 k trees come from one rng stream; replace only which
mesh a `var` maps to, keeping each `U(rng)` call where it is, and the forest stands where it stands (the island's
skyline, the edges in A and B). Mapping (one table, `var` -> model): edge/full `var 0, 1, 2` -> `engelmann_spruce_20`,
`norway_spruce_10`, `engelmann_spruce_20`; stand `var 3..6` -> `norway_spruce_25`, `engelmann_spruce_20`,
`norway_spruce_25`, `norway_spruce_25`. Island heights 18-32 m give `norway_spruce_25` x 0.66-1.17 (VARLIK: 0.7-1.1),
Engelmann x 0.82-1.46. Back islands (1-2.4 km) use the same table (they read as a serrated line; narrow spires make it
spikier). The trees near the tower keep their cap. Expect the skyline to become a row of separate spires with fog between
(VARLIK's aim) and the island's top edge to read lacier; the mass below stays dark (100 rows deep). Check the island's
mean value against `w2/son_A_t1` (9.6 step D); if it pales, `forest.spacing` for stand trees is the dial (do not change
it before looking: it changes every draw after it).

**The framing trees**: give each its own model, position, height and **yaw from the config** (`trees.A1 = model right fwd
height yaw`, ..., read in place of the `U(rng)` yaw; keep calling `U(rng)` there once so the stream is unchanged), so
their silhouettes no longer depend on the stream. Because real crowns are narrower, a tree at today's spot reaches less
far into the frame. Rule for a starting position: keep the **inner reach** (the trunk's bearing moved towards the view
axis by asin(R / d), R = radius ratio x height) at today's bearing, at the same distance d. Starting values (the same
Python port; the camera axis is bF turned 9 deg for B):

| tree | model, height | new (right, fwd) | world (x, z) | trunk bearing | ground |
|---|---|---|---|---|---|
| A L1 | `norway_spruce_10`, 30 m | (-7.26, 12.59) | (-7.26, -457.41) | -30.0 deg (frame edge 31.5) | -7.2 |
| A R1 | `norway_spruce_10`, 28 m | (10.11, 14.07) | (10.11, -455.93) | +35.7 deg | -8.1 |
| A L2 | `norway_spruce_10`, 26 m | (-12.17, 20.22) | (-12.17, -449.78) | -31.0 deg | -8.6 |
| B L1 | `norway_spruce_10`, 30 m | (-9.58, 11.44) | (675.09, -540.49) | -48.9 deg (frame edge 38.4) | -5.5 |
| B L2 | `engelmann_spruce_20`, 26 m | (-13.72, 19.32) | (666.33, -538.90) | -44.4 deg | -8.6 |

(With Engelmann, A L2 would stand at -27.6 deg, inside the frame, its bare trunk rising from visible water: hence
`norway_spruce_10` there.) These spots lie in the cove (ground -5 to -9 m). **Set their base at `max(ground, 0) - 0.4`**
(standing at the waterline), not at the cove floor: sunk 8 m they would show their upper, narrower tiers in the frame
(today's L1 is sunk 4 m too). Their bases stay below the frame bottom (A: y = 0.96 m at L1's 12.6 m, 0.27 at R1); A L1's
trunk is 1.5 deg inside the frame's edge, behind the drooping lower skirt of `norway_spruce_10` (full crown from 2 m x
1.64): if it shows, move it 2 deg out. Then **choose each yaw from stills** (8 yaws per tree, A t1 / B t3, headless): the
PlantCatalog crowns are not round (10: 5.3 x 6.1 m), so yaw is the strongest dial on the silhouette. Target: the left
mass in A reaches ~28 % into the width, the right ~22 %, the masses dark, gaps in the tiers where the fog shows; B's left
edge as in `13_...B_yucelik`. **The random edge trees** that reach into the frames (B's lower right, B's top left, part
of A's right) keep their positions by the rule above but become narrower: before building, add a one-off print in
`buildFenerScene` of every instance within 40 m of A and of B (its right, forward, height, var, bearing); any whose old
crown (0.25 x height) reached inside the frame is a framing tree too: list it in the config the same way if its
silhouette is wanted, else let it go. `fir_sapling_medium` (6-9 m, the most open tiers): optional, only if a bottom
corner looks empty after the spruces; not by default.

**The trail clearing** (`:587-588`): both its ends lie behind the cameras. Build the forest with and without it
(`forest.trail 0/1` for one run): if A t1 and B t3 do not change, remove the clearing and the journey (`:545-565`,
`FenerScene::journey`, `fenerGround`'s comment, `fenerMap`'s white trail) in W3; if a pixel changes, look and decide.
Note: dropping the clearing changes the number of draws (trees placed in the clearing draw more numbers): do it after
the framing trees are fixed in the config, and check that the island skyline is unchanged (it is built before; only the
camera island's own trees move).

### 9.6 Steps (each ends with its check; stills always at the same moments)
Stills: `--scene fener --headless --view A --time 1 --out captures/fener_rev/w3/<step>_A_t1.png`, the same at A t5 and B
t3; compare with `ref/A/frame_0002`, `ref/A/frame_0010`, `ref/B/frame_0006` and `w2/son_{A_t1,A_t5,B_t3}.png` (read them
as 1600 px JPEGs, §6). Steadiness: `--kararlilik --view A --kare 40 --time 0` and `--time 4.5` (the beam's peak, through
the near crowns), `--view B --time 0` and `--time 3` (the beam over the island forest), then `tools/kararlilik.py`:
pixel <= 0.0015 (W2: 0.00054 / 0.00074 / 0.00039). Each step logs: load time, bake time per shot, headless frame ms,
process VRAM (as W1), triangles and instances printed at load.
- **A. One real fir, visible in A.** Loader changes (9.2: `maxInputs`, `colourOnly`, `mean`), `FenerApp::trees`,
  `fenerTreeMesh` with unit-height normalisation, `FMesh.uv`, the new `FMaterial` fields, `Hit.albedo`, the any-hit with
  the level-0 cut only (every ray, role ignored), `staticLight(albedo)`, albedo normalisation. Replace A L1 only, at its
  table spot. Check: A t1 shows a needled spruce at the left edge, dark, no white cards; `--pview 1` (surface) and 4
  (normals) look sane; nothing else in the frame changed (diff against `w2/son_A_t1` outside the tree); bake time.
- **B. Coverage and transmittance.** Cone LOD, alpha to coverage for primary and mirror sub-samples, `through()` in every
  caller, the stratified bits, the self-shadow offset, compaction. Check: kararlilik A t0 and t4.5 with the one tree;
  S 16 vs ref S 64 mean difference (no static grain on the needles: brief §2.1 "N vs 2N").
- **C. All framing trees** (A L1, R1, L2; B L1, L2; plus any random edge tree chosen from the print) from the config,
  yaws chosen from stills. Check: A t1, A t5, B t3 side by side with ref and `w2/son_*`: the frame's dark edges at the
  same places, recognisable ("same place, same mood, better"); the near silhouettes' luminance near 0 (§2.4).
- **D. The forests**: the `var` table for the lighthouse island, the camera island and the back islands; the procedural
  meshes only as the fallback. Check: A t1 skyline, B t3 (the beam over the island forest: W1 noted the forest showing
  through the beam's lower part); kararlilik all four; bake time, VRAM; the island's mean value per depth band vs
  `w2/son_A_t1`.
- **E. Clean-up**: the trail test (9.5), `fenerMap` (names, crown discs by the model's radius ratio), the fallback path
  run once with `assets/fener/cc0` renamed, credits (9.7). Phone stills via Jarvis: `telefon/15-17_sonra_W3_*` (pairs with
  01-03 and 11-13) and `18_yakin_W3_koknar_once_sonra.jpg` (A t1, 1:1 crop of the left fir, W2 over W3).

### 9.7 Credits
CC BY 4.0 requires title, author, licence link, source link and a note of changes; VARLIK §3 has the lines and the
manifest carries them. Add: (1) README.md "Licence" list a bullet **Scene 2's conifers**: "Realistic HD Norway spruce
(10/43)", "Realistic HD Norway spruce (25/43)" and "Realistic HD Engelmann spruce (20/43)" by PlantCatalog
(https://sketchfab.com/PlantCatalog), CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/), from the three Sketchfab
pages in VARLIK §3, "converted, textures compressed, placed and scaled in the scene"; Poly Haven's "Fir Sapling Medium"
(Rico Cilliers, Rob Tuytel, CC0) as thanks if it is used (then scene 2 also joins the "Scans" bullet's list of scenes).
(2) README.tr.md "Lisans" the same in Turkish. (3) NOTICE.md: a "Fetched" row `2 · Lighthouse | assets/fener/fetch.py |
PlantCatalog via Sketchfab, Poly Haven (docs/fener/VARLIK.md, assets/fener/manifest.json) | CC BY 4.0, CC0`, and under
"Credits that pictures in this repository carry" a sentence for scene 2's pictures (`docs/images/fener*.jpg`, the gallery
card) once they are re-rendered with the models (W5). (4) The fetch command list in both READMEs: `python
assets/fener/fetch.py` with the note that the Sketchfab models need `SKETCHFAB_TOKEN` and the scene falls back to its
procedural firs without them. Only the models actually placed are credited.

### 9.8 Risks and open choices (recommendation; the leader decides the art)
1. **The framing** (largest art risk): real crowns are 1.5-3x narrower, so the trees move in and the edges of A and B
   change character (tiers with gaps instead of a solid wall). Recommended: the table in 9.5, yaw from stills, reach
   matched within ~3 % of the width; if a mass is still thin, raise its height (30 -> 34 m) before moving it further in.
   Ask Özcan (through Jarvis) only if the framing cannot be kept recognisable.
2. **Beam shafts through needles** (kararlilik): cone-filtered T + stratified bits; fallback 2-bit visibility (9.3).
3. **Values**: textured needles brighter than today's 0.035; normalise (9.3). The island's top edge lacier/paler.
4. **The rng stream**: any extra or missing `U(rng)` call before a tree moves every tree after it; framing yaws to the
   config first (9.5).
5. **Bake and load time**: estimated 2-4 s per shot + 3-6 s load; TDR bands (9.4). OMMs only if > 10 s per shot.
6. **Loader cap** dropping Engelmann's dead branches silently (9.2 item 1): check the triangle count printed per model
   (344 532 / 311 265 / 185 268).
7. **Missing assets** in a public clone: the procedural fallback must run (9.6 E).
8. **Not determined here**: the exact bake time and VRAM after W2 (measure at step A before changing anything); how the
   PlantCatalog cards' bent normals and the moon's back light look with `wrap` 0.25 (stills decide; translucency only if
   the rims are wanted, later); whether the trail clearing shows (9.5 test); which random edge trees frame B (the print).

## 10 · W4 design: fog, depth, mountains, sky, values (session 8, 11-29; build from this)

**Özcan's words** (the brief): "Hacimsel sis ve o sisin yarattığı yücelik ve o derinlik hissini istiyorum. Derinlik ve
sis çok önemli. Işığın o dönüşü sırasında sisin derin şekilde parlaması, o hacim ve uzaklara baktığımız için o kocaman
dünyada küçük hissettiren derinlik hissini istiyorum." The code map behind this section: `C:/Temp/fener_s7/w4_map.md`
(not in git; its facts are summarised in 10.1).

### 10.0 The picture (what the eye gets at one glance)
- **A**: the fir beside us black (OLED); the lighthouse island a dark grey silhouette half a kilometre out, its base
  dissolving in low mist; behind it, through glowing haze, a wall of mountains (Lofoten, a real DEM) in two or three
  ranges, each paler than the one in front, the nearest a blue-grey silhouette, the farthest almost sky; the ranges rise
  out of a band of mist; the moon above the highest peak, its aureole making the ridge below a clean edge. The beam
  crosses in front of the mountains (more contrast than against today's fog wall), glows deeply with slow wisps that
  show it is lighting a medium, and lands far out in the low fog.
- **B** ("Yüce kamerada ise gayet iyi"): the same world from the headland: the island a sliver, the ranges along the
  horizon (the big peak under the moon on the right), mist at their feet, the beam reaching across.
- **Depth is value steps**: near silhouette ~0-10 luma, island ~60-90, near range ~110-140, far range ~150-180, the mist
  band and the aureole the brightest fog, the sky above the haze darker than the band. Every plane separated from the
  next by a strip of brighter haze (the painter's layering: INSIDE's backgrounds, ink landscapes).
- **Identity guard**: the place, the moon, the beam's turn and the luminous fog stay; the fog wall behind the island
  becomes a world. Every step shown beside `ref/` at the same moments.

### 10.1 What the code does today
- The density depends on height only (`fogSigma(y)`, `fogTau(y0, dy, t)`): the walls at 6, 10 and 16 km all get T
  0.28-0.32 (set by their elevation, not their distance); the haze is a 2 km slab; past ~2 km nothing below ~3 deg shows
  (T < 0.06): the world ends at a fog wall. The back islands sit at T 0.02-0.06.
- The fog's light: `fogAmbientL(d) (1 - T)` (an infinitely deep moonlit fog, unshadowed: the bulk), the baked moon
  single scattering (shadowed, HG 0.7), the leak; per frame the beams (`beamRay`: closed-form fogTau and fogSigma per
  in-wedge sample) and the sea (four fogTau per sea sub-sample).
- The floor of the blacks (p1 luma 19) is the grade's hard-coded cool lift in `final` (~17 of the 19).
- The walls are three vertical ribbons, backlit (moon az -8.5 deg, el 16.5 deg): flat cut-outs.

### 10.2 Density: one field, closed form where it moves, marched where it does not
sigma(P) = today's two height layers + **haze** `fog.haze x exp(-y / fog.haze_height)` (closed form; replaces the slab,
so distance pales the ranges) + **far mist** (bake only).
- `fogTau(o, d, t)` and `fogSigma(P)` take 3-D arguments (every caller); layers and haze stay closed form, and the beam
  and the sea use exactly these each frame.
- **Far mist**: `mist.density x ramp(r) x exp(-max(0, y - h(x, z)) / mist.height)`, h a soft 2-D fbm (the top varies
  by `mist.top_var` around `mist.top` over 0.5-1.5 km features), ramp from 0 at `mist.r0` (~3.5 km from the lamp) to 1
  at `mist.r1`: the mountains' feet have it, nothing the beam lights does (the lamp's 1/r^2 out there is < 1/50 of the
  island's). The bake integrates it numerically; the beam and the sea leave it out (consistent wherever they have
  weight).
- **Bake, per sub-ray: a table of the cumulative optical depth** (~96 points, geometric in t from 0.5 m to the ray's
  end; each segment = closed-form layers + the mist at its midpoint). Surface and sky transmittance read it; the moon
  samples (drawn in proportion to sigma T) invert it by search instead of Newton (fewer fogTau calls than today); a moon
  sample's T to the moon = closed-form layers + the mist column above it (its exp from P upward, over sin el).
- Texture lives only in the mist's light: the ambient and the moon in-scatter of the mist part are weighted by a soft
  3-D noise (mean 1, 100-400 m billows) through sigma_s / sigma_t per moon sample, so `stat` gets `amb (1 - T) x
  mean(sigma_s / sigma_t)`; extinction stays smooth.
- Near mist banks (closed-form Gaussian lumps that the beam would have to see) are not built first: only if the frames
  with the mountains ask for them (where the beam lands, ~1.6 km out).

### 10.3 Mountains: the Lofoten DEM
- `assets/fener/dem/lofoten.f32` (2321 x 1601 at 25 m, gitignored; `python tools/fener_veri.py all lofoten`), meshed in
  `buildFenerScene` in place of the ribbons (they stay as the fallback when the file is missing, as the trees do).
- Heights x `dem.scale` (2: the real peaks stand 5-9 deg above the horizon, x2 8-12 deg), minus the Earth's curvature
  d^2 / (2R) x 0.87, resampled bicubically to `dem.step` (12.5 m within ~12 km, 25 m beyond) plus ridged detail
  `dem.detail` (m, more on steep ground); sea vertices dropped to -20 m so the coast meets the water plane cleanly;
  only cells with land and one ring around them. ~2 M triangles, compacted.
- Material: dark rock (`mat.far`) and snow on gentle ground above `mat.snow_from` (`mat.snow`): backlit, the steep
  camera-facing faces stay dark, ledges and shoulders under 16 deg catch the moon at grazing, gullies stay darker under
  the sky light: relief, not a cut-out. The peaks cast moon shadows into the fog through the moon loop's shadow rays
  (light between the peaks); the ambient fog stays unshadowed, so shadows carve and do not blacken.
- A direction still first (A and B at x2) to Özcan through Jarvis: in A the lamp now stands in front of mountains.

### 10.4 The beam's wisps
- `beamRay`'s in-scatter x `wisp(P, time)`: a tiling 3-D noise texture (128^3, built at load, trilinear, wrap), two
  octaves (billows `wisp.scale` ~40-60 m, `wisp.fine` ~12-15 m), mean 1, contrast `wisp.amount`, drifting with
  `wisp.wind` (~1 m/s) and slowly evolving (a third offset over time) so it never reads as a scrolling texture.
  Scattering only (T stays closed form).
- Band limit: each octave fades by exp(-(dt / (0.35 L))^2), dt = 1 / (pdf x nv) the sample spacing, with the live nv
  in the live and the reference frames alike (kararlilik compares their changes).
- The soft ceiling: keep the plain sum beside the noisy one and scale the capped result by their ratio (the cap would
  flatten the breathing in the core). The mirror uses the same `beamRay`: the water reflects the same wisps.

### 10.5 Sky and moon
- Aureole: a tight lobe `moon.aureole` x HG(c, `moon.aureole_g` ~0.9) in the baked moon single scattering (shadowed:
  the peak under the moon becomes a clean edge against it). A deeper `sky.night`; the cloud veil lit from `moonE`.

### 10.6 Values and grade
- The cool lift into cfg (`grade.lift`, today 0.004 0.006 0.009) and lowered (the near fir towards ~5 luma, the cool
  tint kept); the wide glow measured and lowered if it veils the darks.
- Measured per depth layer (`tools/fener_katman.py`: the final frame binned by `--pview 3`'s depth: near < 30 m, sea,
  island 0.2-1.2 km, back 1.5-3 km, ranges > 4 km, sky): front to back each paler, the near silhouettes near 0.
- The window's glow in the fog (W5's accent, but a fog term): a small light in `fogRayBake`, if A asks for it.

### 10.7 Steps (each ends with stills at A t1, A t5, B t3; for the beam also A t5.5, B t3.5)
1. The layer measure; the before numbers.
2. DEM mountains + the exp haze -> direction stills to Jarvis (rough, by phone).
3. Far mist, the tau table, the 3-D `fogTau`.
4. Values: lift, glow, ambient, sky, aureole.
5. Wisps.
6. Steadiness (A t0, t4.5, t5.5; B t0, t3; <= 0.0015), frame ms, bake s, VRAM; phone stills; log.
Budget: the frame <= ~25 ms headless (wisps are the only per-frame addition, est. +1-2 ms); the bake may grow to ~6-8 s
per shot (at load, both shots).

### 10.8 Risks
- The lamp in front of mountains in A (identity): the direction still decides; fallbacks scale 1.5, or haze thick
  enough that the nearest range is a ghost behind the lamp.
- Moon shadows darken the fog behind the island too much: the ambient is unshadowed; `volume.moon_scale` and the
  aureole balance it.
- A flat mist "line" (the thermocline lesson): soft exp top, varying height, never a step; edge-on at the horizon it
  must not draw a bright stripe where the sea already merges into the fog.
- Faceted ridgelines (a 25 m cell is ~7 px at 7 km): the 12.5 m resample and the detail; check 1:1 crops.
- Wisp flicker: the band limit; kararlilik also at the aligned beam (A t5.5, B t3.5).
