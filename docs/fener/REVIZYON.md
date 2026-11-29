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
