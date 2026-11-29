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
  **Open bug (app only):** in the window Fener runs at ~22 fps although its own frame is 9 ms: `ui::updateImage` (the
  14.7 MB upload of the scene's picture, plus a glFinish in the measurement) takes ~37 ms per frame
  (`--autotest-only fener`, instrumented `frameRunning`). It does not depend on the bake's size (a 631 MB bake and a
  3.5 ms frame gave the same 40 ms). Not yet known whether it predates W1 (the notebook had Fener at ~85 fps in the app)
  or comes from the machine's state (3.85 GB of the GPU held by other programs at idle).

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
