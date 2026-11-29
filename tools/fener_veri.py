"""Scene 2 "Fener": the distant mountains behind the lighthouse, real ground from Copernicus GLO-30, fetched and placed in the
scene's coordinates (assets/fener/dem/, not committed). Needs numpy, rasterio and opencv-python.

  python tools/fener_veri.py all [region]      fetch and build the chosen region (default: the recommended one, lofoten)
  python tools/fener_veri.py fetch [region]    the region's GLO-30 tiles (AWS Open Data), re-runnable
  python tools/fener_veri.py build [region]    the heightmap in scene coordinates: assets/fener/dem/<region>.f32 + .json
  python tools/fener_veri.py preview [region]  a shaded top view and the skylines of views A and B, from the built heightmap:
                                               captures/fener_rev/dem/<region>_*.png
  python tools/fener_veri.py search [region]   looks for the sea point and heading that give the best skyline (prints them;
                                               the placements in REGIONS came from it)
  python tools/fener_veri.py check             only checks that the recommended region's files are there
  region: lofoten, lyngen, senja, or 'every' for all three
  --lang tr|en                                 the language of the messages (default: the application's, from user.cfg)

The heightmap (little-endian float32, nz rows of nx): texel (i, j) is at scene x = x0 + i * cell, z = z0 + j * cell (rows go
north along +z, columns along +x, which is the right of a camera looking along +z); heights in metres above the sea (EGM2008),
the sea and anything below it 0. The lighthouse (scene origin) sits on a real sea point; the real map is turned so that the
compass bearing 'heading' lies along scene +z. The plane is azimuthal equidistant around that point on a sphere: the Earth's
curvature is NOT in the heights (the renderer drops a point at distance d by about d^2 / (2 R) * 0.87).
"""
import concurrent.futures as cf
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dil  # noqa: E402
from dil import say  # noqa: E402

HELP_TR = """Sahne 2 "Fener": fenerin ardındaki uzak dağlar, Copernicus GLO-30'dan gerçek yeryüzü, indirilir ve sahnenin
koordinatlarına yerleştirilir (assets/fener/dem/, depoya işlenmez). numpy, rasterio ve opencv-python gerekir.

  python tools/fener_veri.py all [bölge]       seçilen bölgeyi indirir ve kurar (öntanımlı: önerilen, lofoten)
  python tools/fener_veri.py fetch [bölge]     bölgenin GLO-30 paftaları (AWS Open Data), yeniden çalıştırılabilir
  python tools/fener_veri.py build [bölge]     sahne koordinatlarında yükseklik haritası: assets/fener/dem/<bölge>.f32 + .json
  python tools/fener_veri.py preview [bölge]   kurulan haritadan gölgeli üstten görünüş ve A, B bakışlarının ufuk çizgisi:
                                               captures/fener_rev/dem/<bölge>_*.png
  python tools/fener_veri.py search [bölge]    en iyi ufuk çizgisini veren deniz noktasını ve yönü arar (yazdırır; REGIONS'taki
                                               yerleşimler buradan geldi)
  python tools/fener_veri.py check             yalnız önerilen bölgenin dosyalarının yerinde olduğunu denetler
  bölge: lofoten, lyngen, senja ya da üçü için 'every'
  --lang tr|en                                 iletilerin dili (öntanımlı: uygulamanınki, user.cfg'den)

Harita (little-endian float32, nz satır x nx): (i, j) texeli sahnede x = x0 + i * cell, z = z0 + j * cell'dedir (satırlar
+z boyunca kuzeye, sütunlar +x boyunca, +z'ye bakan kameranın sağına); yükseklikler denizden metre (EGM2008), deniz ve altı 0.
Fener (sahnenin başlangıç noktası) gerçek bir deniz noktasındadır; gerçek harita, 'heading' pusula yönü sahnenin +z'sine
düşecek biçimde döndürülür. Düzlem o noktanın çevresinde küre üzerinde eşit uzaklıklı azimutaldir: Dünya'nın eğriliği
yüksekliklerde YOKTUR (çizici d uzaklıktaki noktayı yaklaşık d^2 / (2 R) * 0.87 indirir).
"""

dil.choose(dil.take_lang(sys.argv))
try:
    import numpy as np
except ImportError:
    sys.exit(say('numpy gerekli: pip install numpy rasterio opencv-python', 'numpy is needed: pip install numpy rasterio opencv-python'))

ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, 'assets', 'fener', 'dem')
DL = os.path.join(OUT, '_dl')
CAPS = os.path.join(ROOT, 'captures', 'fener_rev', 'dem')
UA = {'User-Agent': 'pc_graphics-fener-veri (hobby rendering project)'}
R = 6371000.0
REFRACTION = 0.13          # the air's usual bending: the Earth looks 1 / (1 - k) times larger

LICENCE = ('Copernicus DEM GLO-30, (c) DLR e.V. 2010-2014 and (c) Airbus Defence and Space GmbH 2014-2018, '
           'provided under COPERNICUS by the European Union and ESA; all rights reserved')

# the scene (metres, y up): the lighthouse at the origin, the views on the shore south of it
VIEW_A = dict(pos=(0.0, 1.7, -470.0), yaw=0.0, pitch=5.0, vfov=38.0)
VIEW_B = dict(pos=(690.0, 1.7, -540.0), yaw=None, pitch=10.0, vfov=48.0)   # yaw None: towards the lighthouse, then 9 deg right
MOON = (-0.15, 0.30, 1.0)
# the heightmap's extent in the scene: wide to the west, where view B looks (bearings down to -81 deg off scene north)
EXTENT = dict(x0=-32000.0, x1=26000.0, z0=-6000.0, z1=34000.0, cell=25.0)

# tiles: (lat, lon) of each 1 x 1 degree cell's south-west corner. search: the box (lat, lat, lon, lon) where the lighthouse
# may stand. place: the lighthouse's lat, lon and the compass bearing of scene +z, as found by 'search'
REGIONS = {
    'lofoten': dict(name='Lofoten, Moskenesøya and Flakstadøya from the north-west (Norwegian Sea side)',
                    tiles=[(67, 12), (67, 13), (67, 14), (68, 12), (68, 13), (68, 14)],
                    search=(67.70, 68.40, 12.6, 14.9), place=dict(lat=68.09227, lon=12.93724, heading=144)),
    'lyngen': dict(name='Lyngen Alps (Ullsfjorden / Lyngenfjorden, Troms)',
                   tiles=[(69, 18), (69, 19), (69, 20), (70, 19), (70, 20)],
                   search=(69.35, 70.05, 19.2, 20.6), place=dict(lat=69.79517, lon=20.46338, heading=300)),
    'senja': dict(name='Senja, the outer coast (Okshornan, Segla; Bergsfjorden / Mefjorden)',
                  tiles=[(69, 16), (69, 17), (69, 18)],
                  search=(69.20, 69.75, 16.8, 18.2), place=dict(lat=69.57692, lon=17.33272, heading=138)),
}
RECOMMENDED = 'lofoten'


# ---- fetching

def tile_name(lat, lon):
    ns = 'N' if lat >= 0 else 'S'
    ew = 'E' if lon >= 0 else 'W'
    return f'Copernicus_DSM_COG_10_{ns}{abs(lat):02d}_00_{ew}{abs(lon):03d}_00_DEM'


def fetch(url, path):
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return 'have'
    tmp = path + '.part'
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r, open(tmp, 'wb') as f:
                while True:
                    b = r.read(1 << 20)
                    if not b:
                        break
                    f.write(b)
            os.replace(tmp, path)
            return 'got'
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                return 'none'
            time.sleep(1 + attempt)
        except Exception:
            time.sleep(1 + attempt)
    return 'fail'


def one_tile(cell):
    n = tile_name(*cell)
    return cell, fetch(f'https://copernicus-dem-30m.s3.amazonaws.com/{n}/{n}.tif', os.path.join(DL, n + '.tif'))


def cmd_fetch(region):
    os.makedirs(DL, exist_ok=True)
    cells = REGIONS[region]['tiles']
    with cf.ThreadPoolExecutor(6) as ex:
        res = list(ex.map(one_tile, cells))
    for cell, how in res:
        print(f'  {region} {cell}: {how}', flush=True)
    if any(how == 'fail' for _, how in res):
        sys.exit(say('paftalar indirilemedi. Bağlantı var mı? Sonra yeniden çalıştırın: indirilmiş olan atlanır.',
                     'tiles could not be downloaded. Is the connection up? Then run this again: what is there is skipped.'))


# ---- the ground, sampled at any lat, lon

class Dem:
    def __init__(self, region):
        import rasterio
        self.tiles = []
        for lat, lon in REGIONS[region]['tiles']:
            p = os.path.join(DL, tile_name(lat, lon) + '.tif')
            if not os.path.exists(p):
                continue   # open sea: no tile
            with rasterio.open(p) as d:
                a = d.read(1).astype(np.float32)
                t = d.transform
            self.tiles.append((lat, lon, np.maximum(a, 0.0), t.c, t.a, t.f, t.e))
        if not self.tiles:
            sys.exit(say(f'{region}: pafta yok, önce: python tools/fener_veri.py fetch {region}',
                         f'{region}: no tiles, first: python tools/fener_veri.py fetch {region}'))

    def sample(self, lat, lon):
        out = np.zeros(lat.shape, np.float32)
        for la, lo, a, c, sx, f, sy in self.tiles:
            m = (lat >= la) & (lat < la + 1) & (lon >= lo) & (lon < lo + 1)
            if not m.any():
                continue
            col = (lon[m] - c) / sx - 0.5
            row = (lat[m] - f) / sy - 0.5
            h, w = a.shape
            col = np.clip(col, 0, w - 1.001)
            row = np.clip(row, 0, h - 1.001)
            c0 = col.astype(np.int32)
            r0 = row.astype(np.int32)
            fx = (col - c0).astype(np.float32)
            fy = (row - r0).astype(np.float32)
            v = (a[r0, c0] * (1 - fx) + a[r0, c0 + 1] * fx) * (1 - fy) + (a[r0 + 1, c0] * (1 - fx) + a[r0 + 1, c0 + 1] * fx) * fy
            out[m] = v
        return out


def ae_inverse(lat0, lon0, east, north):
    # the azimuthal equidistant plane around (lat0, lon0) (metres east, north) to lat, lon (degrees), on a sphere
    s = np.hypot(east, north) / R
    az = np.arctan2(east, north)
    la0 = math.radians(lat0)
    sin_lat = np.sin(la0) * np.cos(s) + math.cos(la0) * np.sin(s) * np.cos(az)
    lat = np.arcsin(np.clip(sin_lat, -1, 1))
    lon = math.radians(lon0) + np.arctan2(np.sin(az) * np.sin(s) * math.cos(la0), np.cos(s) - math.sin(la0) * sin_lat)
    return np.degrees(lat), np.degrees(lon)


def scene_grid(dem, place, ext=EXTENT, cell=None):
    """the ground in scene coordinates: rows along +z, columns along +x"""
    cell = cell or ext['cell']
    xs = np.arange(ext['x0'], ext['x1'] + 0.5 * cell, cell)
    zs = np.arange(ext['z0'], ext['z1'] + 0.5 * cell, cell)
    H = math.radians(place['heading'])
    out = np.zeros((len(zs), len(xs)), np.float32)
    B = 256
    for j in range(0, len(zs), B):
        gx, gz = np.meshgrid(xs, zs[j:j + B])
        east = gx * math.cos(H) + gz * math.sin(H)
        north = -gx * math.sin(H) + gz * math.cos(H)
        lat, lon = ae_inverse(place['lat'], place['lon'], east, north)
        out[j:j + B] = dem.sample(lat, lon)
    return out, float(xs[0]), float(zs[0]), cell


# ---- the search: a sea point and a heading with a high, rugged skyline 5-22 km off, and open water before it

def search(region, keep=8):
    """the best placements, best first: dicts of lat, lon, heading, score and what it is made of"""
    import cv2
    reg = REGIONS[region]
    dem = Dem(region)
    la0, la1, lo0, lo1 = reg['search']
    latc, lonc = (la0 + la1) / 2, (lo0 + lo1) / 2
    # a local metric grid (north up) around the box, 60 m, wide enough for 30 km rays from its edges
    cell = 60.0
    half_n = (la1 - la0) / 2 * 111195 + 32000
    half_e = (lo1 - lo0) / 2 * 111195 * math.cos(math.radians(latc)) + 32000
    es = np.arange(-half_e, half_e, cell)
    ns = np.arange(-half_n, half_n, cell)
    g = np.zeros((len(ns), len(es)), np.float32)
    for j in range(0, len(ns), 256):
        ge, gn = np.meshgrid(es, ns[j:j + 256])
        lat, lon = ae_inverse(latc, lonc, ge, gn)
        g[j:j + 256] = dem.sample(lat, lon)
    print(say(f'ızgara {g.shape}, en yüksek {g.max():.0f} m', f'grid {g.shape}, max {g.max():.0f} m'), flush=True)
    # candidates: sea points 1 km apart with at least 1.2 km of water around them
    sea = (g < 1.0).astype(np.uint8)
    clear = cv2.erode(sea, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (41, 41))) > 0
    step = int(1000 / cell)
    cand = []
    for j in range(0, len(ns), step):
        for i in range(0, len(es), step):
            if not clear[j, i]:
                continue
            lat, lon = ae_inverse(latc, lonc, np.array(es[i]), np.array(ns[j]))
            if la0 <= lat <= la1 and lo0 <= lon <= lo1:
                cand.append((i, j))
    print(say(f'{len(cand)} aday deniz noktası', f'{len(cand)} candidate sea points'), flush=True)
    az = np.radians(np.arange(720) * 0.5)
    d = np.concatenate([np.arange(300, 5000, 60), np.arange(5000, 26000, 90)]).astype(np.float32)
    drop = d * d / (2 * R) * (1 - REFRACTION)
    near = d < 5000
    mid = (d >= 5000) & (d <= 20000)
    sa, ca = np.sin(az)[:, None], np.cos(az)[:, None]
    best = []
    t0 = time.time()
    for k, (i, j) in enumerate(cand):
        pe = es[i] + sa * d
        pn = ns[j] + ca * d
        ci = np.clip(((pe - es[0]) / cell).round().astype(np.int32), 0, len(es) - 1)
        cj = np.clip(((pn - ns[0]) / cell).round().astype(np.int32), 0, len(ns) - 1)
        h = g[cj, ci]
        ang = np.degrees(np.arctan2(h - drop - 2.0, d))
        a_mid = np.where(mid, ang, -5).max(1)
        near_h = np.where(near, h, 0).max(1)
        for H in range(0, 360, 3):
            wa = (2 * H + np.arange(-64, 65)) % 720
            wb = (2 * H + np.arange(-162, -9)) % 720
            if (near_h[wa] > 15).mean() > 0.03 or (near_h[wb] > 15).mean() > 0.25:
                continue
            sA = a_mid[wa]
            # jaggedness: what is left of the skyline after a 3 degree smoothing
            rug = np.abs(sA - np.convolve(np.pad(sA, 3, mode='edge'), np.ones(7) / 7, mode='valid')).mean()
            score = sA.mean() + 0.3 * a_mid[wb].mean() + 0.5 * np.percentile(sA, 90) + 6.0 * rug
            best.append((float(score), int(i), int(j), H, float(sA.mean()), float(rug)))
        if k % 500 == 0:
            print(f'  {k}/{len(cand)} {time.time() - t0:.0f} s', flush=True)
    best.sort(reverse=True)
    shown, out = [], []
    for s, i, j, H, m, rug in best:
        if any(abs(i - a) * cell < 4000 and abs(j - b) * cell < 4000 and min(abs(H - c), 360 - abs(H - c)) < 40 for a, b, c in shown):
            continue
        shown.append((i, j, H))
        lat, lon = ae_inverse(latc, lonc, np.array(es[i]), np.array(ns[j]))
        out.append(dict(lat=round(float(lat), 5), lon=round(float(lon), 5), heading=H, score=s, mean=m, rug=rug))
        if len(out) >= keep:
            break
    return out


def cmd_search(region):
    for p in search(region):
        print(f"  score {p['score']:6.2f}  lat {p['lat']:.5f} lon {p['lon']:.5f} heading {p['heading']:3d}  "
              f"A mean {p['mean']:.2f} deg  rug {p['rug']:.3f}")


# ---- building the heightmap

def base(region):
    return os.path.join(OUT, region)


def cmd_build(region):
    reg = REGIONS[region]
    if not reg['place']:
        sys.exit(say(f'{region}: yerleşim yok (search)', f'{region}: no placement (search)'))
    dem = Dem(region)
    t0 = time.time()
    g, x0, z0, cell = scene_grid(dem, reg['place'])
    g.astype('<f4').tofile(base(region) + '.f32')
    meta = dict(region=region, name=reg['name'], file=region + '.f32', format='little-endian float32, nz rows of nx; row j at '
                'z = z0 + j * cell (north in the scene, +z), column i at x = x0 + i * cell (+x, right when looking along +z)',
                nx=int(g.shape[1]), nz=int(g.shape[0]), x0=x0, z0=z0, cell=cell,
                heights='metres above mean sea level (EGM2008); the sea and anything below it 0; no Earth curvature in them',
                lighthouse_lat=reg['place']['lat'], lighthouse_lon=reg['place']['lon'], heading_deg=reg['place']['heading'],
                orientation='scene +z is the compass bearing heading_deg; scene +x is heading_deg + 90 (not mirrored)',
                projection='azimuthal equidistant around the lighthouse on a sphere of radius 6371 km',
                max_height=float(g.max()), source='Copernicus DEM GLO-30 (AWS Open Data, copernicus-dem-30m), tiles ' +
                ', '.join(tile_name(*c) for c in reg['tiles']), licence=LICENCE)
    with open(base(region) + '.json', 'w', encoding='utf-8') as f:
        json.dump(meta, f, indent=1, ensure_ascii=False)
    print(say(f'{region}: {g.shape[1]} x {g.shape[0]}, {cell:.0f} m, en yüksek {g.max():.0f} m, {time.time() - t0:.0f} s',
              f'{region}: {g.shape[1]} x {g.shape[0]}, {cell:.0f} m, max {g.max():.0f} m, {time.time() - t0:.0f} s'), flush=True)


def load(region):
    with open(base(region) + '.json', encoding='utf-8') as f:
        meta = json.load(f)
    g = np.fromfile(base(region) + '.f32', dtype='<f4').reshape(meta['nz'], meta['nx'])
    return g, meta


# ---- previews

def norm(v):
    v = np.asarray(v, np.float64)
    return v / np.linalg.norm(v)


def view_basis(v):
    pos = np.array(v['pos'], np.float64)
    if v['yaw'] is None:   # B: towards the lighthouse, then 9 degrees right
        f = norm([-pos[0], 0, -pos[2]])
        y = math.radians(9.0)
        f = np.array([f[0] * math.cos(y) + f[2] * math.sin(y), 0, -f[0] * math.sin(y) + f[2] * math.cos(y)])
    else:
        y = math.radians(v['yaw'])
        f = np.array([math.sin(y), 0, math.cos(y)])
    f = norm([f[0], math.tan(math.radians(v['pitch'])), f[2]])
    right = norm(np.cross([0, 1, 0], f))
    up = np.cross(f, right)
    return pos, f, right, up


def render_view(g, meta, v, W=1600, Hh=900, scale=1.0, fog_km=9.0):
    """dark ground against a light sky, layered by distance: a column-wise heightfield render with exact per-pixel rays"""
    pos, f, right, up = view_basis(v)
    ty = math.tan(math.radians(v['vfov']) / 2)
    tx = ty * W / Hh
    u = ((np.arange(W) + 0.5) / W * 2 - 1) * tx
    w = (1 - (np.arange(Hh) + 0.5) / Hh * 2) * ty
    gu, gw = np.meshgrid(u, w)
    dirs = f[None, None] + gu[..., None] * right[None, None] + gw[..., None] * up[None, None]
    paz = np.arctan2(dirs[..., 0], dirs[..., 2])
    pel = np.arctan2(dirs[..., 1], np.hypot(dirs[..., 0], dirs[..., 2]))
    # rays every 0.02 deg over the frame's azimuths
    a0, a1 = paz.min() - 0.001, paz.max() + 0.001
    NA = int((a1 - a0) / math.radians(0.02)) + 2
    azs = np.linspace(a0, a1, NA)
    d = [150.0]
    while d[-1] < 45000:
        d.append(d[-1] + max(12.0, d[-1] * 0.0025))
    d = np.array(d)
    x0, z0, cell = meta['x0'], meta['z0'], meta['cell']
    nz, nx = g.shape
    px = pos[0] + np.sin(azs)[:, None] * d[None]
    pz = pos[2] + np.cos(azs)[:, None] * d[None]
    fi = (px - x0) / cell
    fj = (pz - z0) / cell
    inside = (fi >= 0) & (fi < nx - 1) & (fj >= 0) & (fj < nz - 1)
    fi = np.clip(fi, 0, nx - 1.001)
    fj = np.clip(fj, 0, nz - 1.001)
    i0 = fi.astype(np.int32)
    j0 = fj.astype(np.int32)
    ax = (fi - i0).astype(np.float32)
    ay = (fj - j0).astype(np.float32)
    h = (g[j0, i0] * (1 - ax) + g[j0, i0 + 1] * ax) * (1 - ay) + (g[j0 + 1, i0] * (1 - ax) + g[j0 + 1, i0 + 1] * ax) * ay
    h = np.where(inside, h * scale, 0.0)
    drop = d * d / (2 * R) * (1 - REFRACTION)
    # the sea is an occluder too (at height 0): a ray below the horizon ends on it unless land rises first
    ang = np.arctan2(h - drop[None] - pos[1], d[None])
    land = h > 0.5
    cm = np.maximum.accumulate(ang, axis=1)
    # the ground's slope towards the moon, for a faint moonlit rim
    gzz, gxx = np.gradient(g * scale, cell)
    nrm = np.stack([-gxx, np.ones_like(g), -gzz], -1)
    nrm /= np.linalg.norm(nrm, axis=-1, keepdims=True)
    lm = np.clip(nrm @ norm(MOON).astype(np.float32), 0, 1)
    lit = lm[j0, i0]
    # each pixel: the first sample whose running max reaches the pixel's elevation (binary search, vectorized)
    bi = np.clip(np.round((paz - a0) / (a1 - a0) * (NA - 1)).astype(np.int32), 0, NA - 1)
    S = len(d)
    lo = np.zeros(paz.shape, np.int32)
    hi = np.full(paz.shape, S, np.int32)
    while True:
        act = lo < hi
        if not act.any():
            break
        mid = (lo + hi) // 2
        midc = np.minimum(mid, S - 1)
        ok = cm[bi, midc] >= pel
        hi = np.where(act & ok, mid, hi)
        lo = np.where(act & ~ok, mid + 1, lo)
    hit = lo < S
    k = np.minimum(lo, S - 1)
    dist = d[k]
    # colours: a light foggy sky, dark ground fading into it with distance, a dark sea below the horizon
    t = np.clip(1 - (np.arange(Hh) / Hh), 0, 1)[:, None]
    sky = np.stack([0.62 + 0.10 * t, 0.66 + 0.10 * t, 0.72 + 0.10 * t], -1) * np.ones((1, W, 1))
    md = norm(MOON)
    cosm = dirs / np.linalg.norm(dirs, axis=-1, keepdims=True) @ md
    glow = np.clip((cosm - 0.9) / 0.1, 0, 1) ** 4 * 0.25
    sky = sky + glow[..., None]
    sky[cosm > math.cos(math.radians(0.8))] = 0.98
    T = np.exp(-dist / (fog_km * 1000.0))[..., None]
    ground = np.array([0.07, 0.08, 0.10]) + 0.12 * lit[bi, k][..., None]
    on_land = land[bi, k]
    seac = np.array([0.20, 0.22, 0.26])
    surf = np.where(on_land[..., None], ground, seac)
    img = np.where(hit[..., None], surf * T + sky * (1 - T), sky)
    img = np.clip(img, 0, 1)
    return (img[..., ::-1] * 255).astype(np.uint8)


def relief(g, meta, region):
    import cv2
    cell = meta['cell']
    gz, gx = np.gradient(g, cell)
    L = norm([-1.0, 1.2, 0.6])   # light from the upper left (north-west) for a readable map
    n = np.stack([-gx, np.ones_like(g), -gz], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    sh = np.clip(n @ L.astype(np.float32), 0, 1)
    tint = np.clip(g / max(g.max(), 1), 0, 1)
    rgb = np.stack([0.35 + 0.5 * sh, 0.38 + 0.45 * sh + 0.1 * tint, 0.30 + 0.4 * sh], -1)
    rgb[g <= 0.5] = (0.16, 0.24, 0.36)
    img = (np.flipud(rgb)[..., ::-1] * 255).astype(np.uint8)   # north (+z) up
    s = 1600.0 / img.shape[1]
    img = cv2.resize(img, (1600, int(img.shape[0] * s)), interpolation=cv2.INTER_AREA)
    sc = s / cell

    def P(x, z):
        return int(round((x - meta['x0']) * sc)), int(round(img.shape[0] - 1 - (z - meta['z0']) * sc))

    for rk in (6000, 10000, 16000):
        cv2.circle(img, P(0, -470), int(rk * sc), (40, 200, 255), 1, cv2.LINE_AA)
        cv2.putText(img, f'{rk // 1000} km', P(-rk * 0.08, -470 + rk + 120), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (40, 200, 255), 1, cv2.LINE_AA)
    for v, col in ((VIEW_A, (60, 60, 255)), (VIEW_B, (255, 120, 60))):
        pos, f, _, _ = view_basis(v)
        half = math.atan(math.tan(math.radians(v['vfov']) / 2) * 16 / 9)
        yaw = math.atan2(f[0], f[2])
        for a in (yaw - half, yaw + half):
            cv2.line(img, P(pos[0], pos[2]), P(pos[0] + 30000 * math.sin(a), pos[2] + 30000 * math.cos(a)), col, 1, cv2.LINE_AA)
    cv2.circle(img, P(0, 0), 4, (255, 255, 255), -1)
    m = norm(MOON)
    cv2.arrowedLine(img, P(0, 0), P(8000 * m[0] / math.hypot(m[0], m[2]), 8000 * m[2] / math.hypot(m[0], m[2])), (200, 200, 200), 1,
                    cv2.LINE_AA, tipLength=0.05)
    title = REGIONS[region]['name'].replace('ø', 'o').replace('å', 'a')   # OpenCV's fonts are ASCII only
    cv2.putText(img, f'{region}: {title}  (scene +z = bearing {meta["heading_deg"]} deg, max {meta["max_height"]:.0f} m)',
                (10, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)
    cv2.putText(img, 'red: view A field, blue: view B field, white arrow: moon, rings: 6/10/16 km from A',
                (10, 44), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
    return img


def cmd_preview(region):
    import cv2
    os.makedirs(CAPS, exist_ok=True)
    g, meta = load(region)
    cv2.imwrite(os.path.join(CAPS, f'{region}_ust.png'), relief(g, meta, region))
    for name, v in (('A', VIEW_A), ('B', VIEW_B)):
        for sc in (1.0, 2.0):
            img = render_view(g, meta, v, scale=sc)
            cv2.putText(img, f'{region} view {name}, heights x{sc:g}', (12, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (30, 30, 30), 1, cv2.LINE_AA)
            cv2.imwrite(os.path.join(CAPS, f'{region}_{name}_x{sc:g}.png'), img)
    print(say(f'{region}: önizlemeler {CAPS}', f'{region}: previews in {CAPS}'), flush=True)


def cmd_check(region=RECOMMENDED):
    miss = [p for p in (base(region) + '.f32', base(region) + '.json') if not os.path.exists(p)]
    for p in miss:
        print(say(f'  yok: {p}', f'  missing: {p}'))
    if miss:
        sys.exit(say(f'eksik var; hazırlamak için: python tools/fener_veri.py all', f'something is missing; to prepare it: python tools/fener_veri.py all'))
    print(say('hepsi yerinde', 'all present'))


def cmd_all(region):
    cmd_fetch(region)
    cmd_build(region)


COMMANDS = {'all': cmd_all, 'fetch': cmd_fetch, 'build': cmd_build, 'preview': cmd_preview, 'search': cmd_search}

if __name__ == '__main__':
    what = sys.argv[1] if len(sys.argv) > 1 else ''
    if what == 'check':
        cmd_check()
        sys.exit(0)
    if what not in COMMANDS:
        print(say(HELP_TR, __doc__))
        sys.exit(0 if what in ('', '-h', '--help', 'help') else 2)
    arg = sys.argv[2] if len(sys.argv) > 2 else RECOMMENDED
    regions = list(REGIONS) if arg == 'every' else [arg]
    for r in regions:
        if r not in REGIONS:
            sys.exit(say(f'bilinmeyen bölge: {r}', f'unknown region: {r}'))
    try:
        for r in regions:
            COMMANDS[what](r)
    except ImportError as e:
        sys.exit(say(f'{e.name} gerekli: pip install numpy rasterio opencv-python', f'{e.name} is needed: pip install numpy rasterio opencv-python'))
