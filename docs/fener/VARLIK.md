# Fener · open-licence conifers (survey 2026-11-29)

Goal: replace the procedural firs of scene 2 with real models. View A's foreground firs (5-30 m from the camera) frame the
left and right edges of a 2560×1440 frame as near-black silhouettes against glowing fog; the lighthouse island's forest
(300-1000 m) shows as a skyline of spiky spruce tops. Lighting is baked once at load, so triangle count is no object.

Licence rule: CC0, or CC BY with credit. No NC, no ND; CC BY-SA only if nothing else exists (nothing needed it).
Sketchfab's "Free Standard" licence is not Creative Commons and is excluded.

Downloader: `python assets/fener/fetch.py` (manifest `assets/fener/manifest.json`; files go to `assets/fener/cc0/<id>/`,
Sketchfab zips to `assets/fener/_dl/`, both git-ignored; Sketchfab needs `SKETCHFAB_TOKEN` in the environment). The
`cc0/` folder also holds the CC BY models; the licence of each is in the manifest and below.

**In use (W3, REVIZYON §9):** `norway_spruce_10`, `engelmann_spruce_20`, `norway_spruce_25`; the manifest holds only
these. `fir_sapling_medium` and `fir_tree_01` (Poly Haven, CC0) were measured below but not placed, and left the
manifest (back with `--pin ph:<id>`).

Silhouette previews (orthographic side view along −Z, black on light grey, 1600 px tall, 2× supersampled, alpha test at
the material's cutoff, 0.5 for BLEND, nearest texel): `captures/fener_rev/varlik/<id>.png`. Each preview is scaled to
its own height, so compare shapes, not sizes.

## 1 · Downloaded and measured

Sizes are the bounding box of the whole glTF scene after its node transforms, Y up, metres (X × Y × Z). Triangle
counts are read from the index buffers.

| id | source | author | licence | size (m) | triangles | needles | textures | foreground silhouette | island skyline | decision |
|---|---|---|---|---|---|---|---|---|---|---|
| `norway_spruce_10` | [Realistic HD Norway spruce (10/43)](https://sketchfab.com/3d-models/dcc2eae5908d44e39eecc1e90bc54f0c) | PlantCatalog | CC BY 4.0 | 5.33 × 18.24 × 6.11 | 311 265 (245 k on cards) | alpha cards (BLEND, alpha in the PNG base colour) | foliage strips 256×1024 … 256×8192, bark 1024×4096 | Picea abies "Urban, old": full crown down to 2 m, tiered branches with drooping branchlet curtains (the comb spruce look), clear needle tufts at every branch tip. Core is solid; the gaps are at the edges | Good, but its crown is wide for a forest-grown skyline | **use**: the main foreground tree (10-30 m) |
| `engelmann_spruce_20` | [Realistic HD Engelmann spruce (20/43)](https://sketchfab.com/3d-models/70aae5c721d34f0287e5317b7e4775b2) | PlantCatalog | CC BY 4.0 | 4.64 × 21.93 × 4.98 | 344 532 (264 k on cards) | alpha cards (BLEND, PNG alpha) | foliage 256×1024 … 256×8192, bark 1024×4096 | Picea engelmannii "Forest 1, old": distinct horizontal tiers with fog showing between them, sparse dead lower branches, bare trunk at the bottom 3 m. The most "INSIDE" of the set | Narrow spire with a sharp leader: excellent | **use**: foreground (second species, gives the gaps) and the island skyline |
| `norway_spruce_25` | [Realistic HD Norway spruce (25/43)](https://sketchfab.com/3d-models/45c8ac84a2b646128b421fa0356627de) | PlantCatalog | CC BY 4.0 | 4.14 × 27.30 × 3.77 | 185 268 (103 k on cards) | alpha cards (BLEND, PNG alpha) | as above | "Forest 2, old": crown only in the top half, dead brown-needle lower branches, 13 m of bare trunk. Near the camera it shows only a pole | Tall, narrow, spiky: the forest-grown spruce of a dense stand. Excellent | **use**: island forest (scaled 0.7-1.1 for variety); a bare-trunk pole near the camera if wanted |
| `fir_sapling_medium` | [Fir Sapling Medium](https://polyhaven.com/a/fir_sapling_medium) | Rico Cilliers, Rob Tuytel (Poly Haven) | CC0 | 14.79 × 8.89 × 5.28 (three trees side by side: 8.8, 7.8 and 5.9 m tall) | 1 533 513 (1.51 M on cards; per tree 685 k / 421 k / 428 k) | alpha cards (BLEND; JPG base colour, alpha in `textures/*_twigs_alpha_2k.png`) | 2048² at 2K (8K available) | Open, see-through tiers of flat fronds; long sweeping lower branches; fine twigs. The best "gaps where the fog shows" of all, but young trees (6-9 m) | Too open and short for a skyline | **use**: the nearest trees (5-10 m) and understorey |
| `fir_tree_01` | [Fir Tree 01](https://polyhaven.com/a/fir_tree_01) | Rico Cilliers, Rob Tuytel (Poly Haven) | CC0 | 18.78 × 18.94 × 6.51 (three trees: 18.9, 14.1, 14.5 m tall) | 6 982 937 (6.72 M on cards; per tree 4.18 M / 2.30 M / 0.51 M) | alpha cards (BLEND; alpha in `textures/fir_tree_01_twig_alpha_2k.png`) | 2048² at 2K (8K available); 488 MB on disk | Forest-grown, ragged, irregular crowns on long bare trunks; tree c is half dead. Reads as an old pine/fir stand, not the dense spire of a spruce; the bare trunks fill the lower frame with poles | Ragged, rounded tops: weak spiky skyline | **backup**: trunks-and-ragged-crowns variety; heaviest file |

All five load with the existing glTF reader (`src/scenes/orman/orman_assets.cpp`): `.gltf` + `.bin`, PNG/JPG textures,
BLEND foliage cut at 0.5, PNG base colour carrying its own alpha (PlantCatalog) or an `_alpha` file beside a JPG base
colour (Poly Haven, found by the `_alpha` search in the model's folder). Two things the reader does not do, neither of
which changes a silhouette: Poly Haven's bark uses `KHR_texture_transform` (offset/scale on the bark UVs; the reader
ignores it, so the bark tiling is wrong when lit), and the Sketchfab files carry a root node matrix that turns Z up to Y
up (the reader takes `cgltf_node_transform_world`, so it is applied). Each PlantCatalog glTF holds
LOD0 only (the node is named `…_LOD0.fbx`). The PlantCatalog foliage strips are 256 texels wide: at 5 m with a 2560 px
frame that is about one texel per pixel across a needle strip, enough for a black silhouette; the Poly Haven atlas can be
fetched at 4K/8K by changing `RES` in the downloader if needles near the camera look soft.

## 2 · Looked at and not downloaded

| candidate | source | licence | why not |
|---|---|---|---|
| PlantCatalog Norway spruce, the other 41 (1/43 … 43/43) | Sketchfab, PlantCatalog | CC BY 4.0 | Same generator, same textures; 5/43 "Standard old" 18.6 m, 15/43 "Wild old" 19 m, 20/43 "Forest 1 old" 22 m, 30/43 "Rock climber old" 20.5 m are **backups** for variety (`--pin sf:<uid>=<id>`): uids `cadf53f26a9a45d58926377edb7df5cb`, `0fb256d9cdd24c0e8741303c37e7c02c`, `972d7491bda64a68800eb7575f16fc47`, `3f2674f686154de48d010c09df39bb8a`. The "Dying"/"Dead" presets (31-40/43) are bare snags (a dead fir for the shore) |
| PlantCatalog Engelmann spruce 5/43 (18.4 m, 330 k) | `7822ad71211c4e1797741ad654e40255` | CC BY 4.0 | **backup**: a fuller Engelmann |
| PlantCatalog Mountain hemlock 25/43 (27.8 m, 395 k) | `eb13aeb0d17a4e4aa27757e023228522` | CC BY 4.0 | **backup** for the skyline: nodding leader, very thin crown; hemlock not fir, but reads as a conifer at 500 m |
| PlantCatalog Black spruce 4/43 (7.5 m) | `92a2e60c8d55488993ce141398993285` | CC BY 4.0 | Bog spruce, club top; too small |
| `pine_tree_01`, `pine_sapling_medium`, `pine_sapling_small`, `fir_sapling` | Poly Haven | CC0 | Pines (long needles, rounded crown) or 1-2.7 m saplings; `pine_tree_01` is 17 M triangles and 982 MB |
| CC0 Japanese Fir, Abies firma (3 items) | Sketchfab, ffish.asia / floraZia | CC0 | Photogrammetry of single shoots ("sun leaf", "shade leaf"), not trees; could only seed hand-made needle cards |
| Spruce Tree (EmreAlkan, 558 k), White Fir (henry-212, PlantFactory export), Douglas Fir (Val, 885 k), Realistic fir trees pack (LOLIPOP), Spruce tree / Fir tree (Georgeous, 8-10 k), Conifer Tree (Sereib, 43 k), Spruce (randum) | Sketchfab | CC BY 4.0 | Game-grade or of unknown species and quality next to PlantCatalog's; Val's Douglas fir shows bare branches (its description: "scattered twigs (not shown)") |
| Pine Forest packs, Dirt Road Through Forest, Pine Forest (fangzhangmnm) | Sketchfab | CC BY 4.0 | Scenes or low-poly packs |
| Everything low-poly, stylised, Christmas, "Free Standard" | Sketchfab | — | Out of scope or not Creative Commons |

## 3 · Credit (for the credits screen)

CC BY 4.0 asks for title, author, licence with its link, source link, and a note of changes. Our change is the same for
every model: "converted, textures compressed, placed and scaled in the scene". CC0 needs no credit; it is given as thanks
in the same form. Licence links: CC BY 4.0 `https://creativecommons.org/licenses/by/4.0/`, CC0 1.0
`https://creativecommons.org/publicdomain/zero/1.0/`.

| title | author | licence | source |
|---|---|---|---|
| Realistic HD Norway spruce (10/43) | PlantCatalog (https://sketchfab.com/PlantCatalog) | CC BY 4.0 | https://sketchfab.com/3d-models/realistic-hd-norway-spruce-1043-dcc2eae5908d44e39eecc1e90bc54f0c |
| Realistic HD Norway spruce (25/43) | PlantCatalog (https://sketchfab.com/PlantCatalog) | CC BY 4.0 | https://sketchfab.com/3d-models/45c8ac84a2b646128b421fa0356627de |
| Realistic HD Engelmann spruce (20/43) | PlantCatalog (https://sketchfab.com/PlantCatalog) | CC BY 4.0 | https://sketchfab.com/3d-models/70aae5c721d34f0287e5317b7e4775b2 |
| Fir Sapling Medium | Rico Cilliers, Rob Tuytel | CC0 1.0 | https://polyhaven.com/a/fir_sapling_medium |
| Fir Tree 01 | Rico Cilliers, Rob Tuytel | CC0 1.0 | https://polyhaven.com/a/fir_tree_01 |

Sketchfab's own suggested line (in each zip's `license.txt`): *This work is based on "Realistic HD Norway spruce (10/43)"
(https://sketchfab.com/3d-models/realistic-hd-norway-spruce-1043-dcc2eae5908d44e39eecc1e90bc54f0c) by PlantCatalog
(https://sketchfab.com/PlantCatalog) licensed under CC-BY-4.0 (http://creativecommons.org/licenses/by/4.0/)*; the
same with the other title and link for 25/43 and the Engelmann spruce. The manifest carries `name`, `authors`,
`license`, `license_url` and `page` for each, so the credits screen can be generated from it.
