"""Fener's open-licence conifers: downloads them, checks every file, puts them where the scene reads them (assets/fener/cc0/).

  python assets/fener/fetch.py                    every asset in manifest.json; re-runnable (skips what is there and correct)
  python assets/fener/fetch.py --check            only checks what is there, downloads nothing
  python assets/fener/fetch.py --pin ph:fir_tree_01   adds a Poly Haven model (2K glTF, its alpha maps) to the manifest
  python assets/fener/fetch.py --pin sf:<uid>=<id>    adds a Sketchfab model (its glTF zip) under the id <id>; CC0 and
                                                  CC BY only (the licence is read from the API and anything else refused)
  python assets/fener/fetch.py --only fir_tree_01 just these ids
  --lang tr|en                                    the language of the messages (default: the application's, from user.cfg)

The files are not committed (large); this script, manifest.json and docs/fener/VARLIK.md are. The folder is called cc0/
like the other scenes' but also holds CC BY models: each one's licence and credit are in the manifest and in VARLIK.md.
Layout, per asset id:
  Poly Haven model  cc0/<id>/<id>_2k.gltf, <id>.bin, textures/... as Poly Haven ships the glTF, plus its alpha maps
                    (textures/<id>_twig_alpha_2k.png and the like: the glTF's base colour is a JPG without one)
  Sketchfab model   cc0/<id>/scene.gltf, scene.bin, textures/..., license.txt: the zip's members with their folders
Sketchfab needs a token: the SKETCHFAB_TOKEN environment variable (on Windows also read from the user's environment in
the registry). Its download links expire after minutes, so a fresh one is asked for on every download; the zip's SHA-256
and size are pinned on --pin's download. Poly Haven gives every file's md5 (pinned with --pin).
The messages follow the application's language (tools/dil.py).
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
import urllib.error
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools'))
import dil  # noqa: E402
from dil import say  # noqa: E402

SCENE_TR = 'Fener'
HELP_TR = f"""{SCENE_TR} sahnesinin açık lisanslı iğne yapraklıları: indirir, her dosyayı denetler, sahnenin okuduğu yere koyar
(assets/fener/cc0/).

  python assets/fener/fetch.py                    manifest.json'daki her varlık; yeniden çalıştırılabilir (yerinde ve
                                                  doğru olanı atlar)
  python assets/fener/fetch.py --check            yalnız yerinde olanı denetler, hiçbir şey indirmez
  python assets/fener/fetch.py --pin ph:fir_tree_01   manifest'e bir Poly Haven modeli ekler (2K glTF ve alfa haritaları)
  python assets/fener/fetch.py --pin sf:<uid>=<kimlik> bir Sketchfab modelini (glTF zip'i) <kimlik> adıyla ekler; yalnız
                                                  CC0 ve CC BY (lisans API'den okunur, başkası reddedilir)
  python assets/fener/fetch.py --only fir_tree_01 yalnız bu kimlikler
  --lang tr|en                                    iletilerin dili (öntanımlı: uygulamanınki, user.cfg'den)

Dosyalar depoya işlenmez (büyükler); bu betik, manifest.json ve docs/fener/VARLIK.md işlenir. cc0/ klasörü CC BY modelleri de
tutar: her birinin lisansı ve künyesi manifest'te ve VARLIK.md'de. Sketchfab bir anahtar ister: SKETCHFAB_TOKEN ortam
değişkeni (Windows'ta kullanıcı ortamından da okunur). İndirme bağlantıları dakikalar içinde geçersizleşir, her indirmede
yenisi istenir; zip'in SHA-256'sı ve boyu --pin'in indirmesinde sabitlenir. Poly Haven her dosyanın md5'ini verir.
"""
OUT = os.path.join(HERE, 'cc0')
DL = os.path.join(HERE, '_dl')
MANIFEST = os.path.join(HERE, 'manifest.json')
UA = {'User-Agent': 'pc_graphics-fener-fetch'}
RES = '2k'
SF_API = 'https://api.sketchfab.com/v3'
SF_LICENCES = {  # Sketchfab's licence slug -> SPDX id and the deed; anything else (NC, ND, SA, Free Standard) is refused
    'cc0': ('CC0-1.0', 'https://creativecommons.org/publicdomain/zero/1.0/'),
    'by': ('CC-BY-4.0', 'https://creativecommons.org/licenses/by/4.0/'),
}


def get_json(url, headers=None):
    with urllib.request.urlopen(urllib.request.Request(url, headers={**UA, **(headers or {})}), timeout=60) as r:
        return json.loads(r.read().decode('utf-8'))


def digest(path, algo):
    h = hashlib.new(algo)
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 22), b''):
            h.update(block)
    return h.hexdigest()


def good(path, entry):
    if not os.path.exists(path):
        return False
    if 'sha256' in entry:
        return digest(path, 'sha256') == entry['sha256']
    if 'md5' in entry:
        return digest(path, 'md5') == entry['md5']
    return os.path.getsize(path) == entry.get('size', -1)


def download(url, path, headers=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers or UA), timeout=900) as r, \
                open(path + '.part', 'wb') as f:
            shutil.copyfileobj(r, f, 1 << 22)
    except (urllib.error.URLError, OSError) as e:
        sys.exit(say(f'İNDİRİLEMEDİ: {url.split("?")[0]}\n  {e}\n  Bağlantı var mı? Sonra yeniden çalıştırın: indirilmiş olan atlanır.',
                     f'COULD NOT DOWNLOAD: {url.split("?")[0]}\n  {e}\n  Is the connection up? Then run this again: what is there is skipped.'))
    os.replace(path + '.part', path)


def sf_token():
    t = os.environ.get('SKETCHFAB_TOKEN')
    if not t and sys.platform == 'win32':
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment') as k:
                t = winreg.QueryValueEx(k, 'SKETCHFAB_TOKEN')[0]
        except OSError:
            t = None
    if not t:
        sys.exit(say('Sketchfab anahtarı yok: SKETCHFAB_TOKEN ortam değişkenini tanımlayın (sketchfab.com > Settings > Password & API).',
                     'No Sketchfab token: set the SKETCHFAB_TOKEN environment variable (sketchfab.com > Settings > Password & API).'))
    return t


def sf_link(uid):
    """a fresh signed link to the model's glTF zip (it expires after minutes) and its size"""
    d = get_json(f'{SF_API}/models/{uid}/download', {'Authorization': f'Token {sf_token()}'})
    if 'gltf' not in d:
        sys.exit(say(f'{uid}: glTF indirmesi yok ({sorted(d)})', f'{uid}: no glTF download ({sorted(d)})'))
    return d['gltf']['url'], d['gltf']['size']


def fetch_entry(path, entry):
    """one file to path, checked; an interrupted copy never leaves a short file behind (via .part)"""
    if good(path, entry):
        return False
    url = sf_link(entry['sketchfab'])[0] if 'sketchfab' in entry else entry['url']
    download(url, path)
    if not good(path, entry):
        sys.exit(say(f'ÖZET TUTMADI: {path}\n  {entry}', f'HASH MISMATCH: {path}\n  {entry}'))
    return True


def load_manifest():
    if not os.path.exists(MANIFEST):
        return {'assets': []}
    with open(MANIFEST, encoding='utf-8') as f:
        return json.load(f)


def save_manifest(m):
    m['assets'].sort(key=lambda a: a['id'].lower())
    with open(MANIFEST, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(m, f, indent=1, ensure_ascii=False)
        f.write('\n')


def pin_polyhaven(aid):
    info = get_json(f'https://api.polyhaven.com/info/{aid}')
    files = get_json(f'https://api.polyhaven.com/files/{aid}')
    if info['type'] != 2:
        sys.exit(say(f'{aid}: model değil', f'{aid}: not a model'))
    out = []
    g = files['gltf'][RES]['gltf']
    out.append({'path': f'{aid}/{os.path.basename(g["url"])}', 'url': g['url'], 'md5': g['md5'], 'size': g['size']})
    for rel, v in g['include'].items():
        out.append({'path': f'{aid}/{rel}', 'url': v['url'], 'md5': v['md5'], 'size': v['size']})
    # the alpha map(s): 'alpha', or one per material ('twig_alpha', 'twigs_alpha' on the conifers), or 'opacity'
    for key in sorted(files):
        k = key.lower()
        if (k == 'alpha' or k.endswith('_alpha') or k == 'opacity') and RES in files[key]:
            a = files[key][RES].get('png') or files[key][RES]['jpg']
            out.append({'path': f'{aid}/textures/{os.path.basename(a["url"])}', 'url': a['url'], 'md5': a['md5'], 'size': a['size']})
    return {'id': aid, 'source': 'polyhaven', 'kind': 'model', 'name': info['name'], 'page': f'https://polyhaven.com/a/{aid}',
            'license': 'CC0-1.0', 'license_url': SF_LICENCES['cc0'][1], 'authors': sorted(info.get('authors', {}).keys()),
            'dimensions_mm': info.get('dimensions'), 'polycount': info.get('polycount'), 'files': out}


def pin_sketchfab(spec):
    uid, _, aid = spec.partition('=')
    if not aid:
        sys.exit(say(f'kimlik? sf:{spec} (sf:<uid>=<kimlik>)', f'id? sf:{spec} (sf:<uid>=<id>)'))
    m = get_json(f'{SF_API}/models/{uid}')
    slug = (m.get('license') or {}).get('slug')
    if slug not in SF_LICENCES:
        sys.exit(say(f'{uid}: lisans kabul edilmez ({slug}); yalnız CC0 ve CC BY', f'{uid}: licence not accepted ({slug}); CC0 and CC BY only'))
    url, size = sf_link(uid)
    zname = f'{aid}.zip'
    zpath = os.path.join(DL, zname)
    if not (os.path.exists(zpath) and os.path.getsize(zpath) == size):
        download(url, zpath)
    spdx, deed = SF_LICENCES[slug]
    user = m['user']
    return {'id': aid, 'source': 'sketchfab', 'kind': 'model', 'name': m['name'], 'page': f'https://sketchfab.com/3d-models/{uid}',
            'license': spdx, 'license_url': deed, 'authors': [user.get('displayName') or user['username']],
            'author_page': f'https://sketchfab.com/{user["username"]}', 'polycount': m.get('faceCount'),
            'files': [{'zip': zname, 'sketchfab': uid, 'sha256': digest(zpath, 'sha256'), 'size': size}]}


def unzip(zpath, dest):
    """the zip's members with their folders (scene.gltf names textures/...), none outside dest"""
    root = os.path.realpath(dest)
    with zipfile.ZipFile(zpath) as z:
        for member in z.namelist():
            p = os.path.realpath(os.path.join(dest, member))
            if member.endswith('/') or os.path.exists(p):
                continue
            if not p.startswith(root + os.sep):
                sys.exit(say(f'zip dışarı yazmak istiyor: {member}', f'the zip wants to write outside: {member}'))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with z.open(member) as src, open(p + '.part', 'wb') as dst:
                shutil.copyfileobj(src, dst)
            os.replace(p + '.part', p)


def fetch_asset(a):
    got = 0
    for e in a['files']:
        if 'zip' in e:
            zpath = os.path.join(DL, e['zip'])
            dest = os.path.join(OUT, a['id'])
            if os.path.isdir(dest) and os.listdir(dest) and not os.path.exists(zpath):
                continue   # extracted earlier and the zip cleared away: nothing to do
            got += fetch_entry(zpath, e)
            unzip(zpath, dest)
        else:
            got += fetch_entry(os.path.join(OUT, e['path']), e)
    return got


def check_asset(a):
    """--check: the files of one asset that are missing or not the pinned ones (a zip's members: present)"""
    wrong = []
    for e in a['files']:
        if 'zip' in e:
            dest = os.path.join(OUT, a['id'])
            if not (os.path.isdir(dest) and os.listdir(dest)) and not good(os.path.join(DL, e['zip']), e):
                wrong.append(e['zip'])
        elif not good(os.path.join(OUT, e['path']), e):
            wrong.append(e['path'])
    return wrong


def main():
    dil.choose(dil.argv_lang())   # before the parser: --help is given in the chosen language too
    ap = argparse.ArgumentParser(description=say(HELP_TR, __doc__), formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--check', action='store_true', help=say('yalnız denetle, indirme', 'only check, download nothing'))
    ap.add_argument('--pin', nargs='*', default=[], help=say('manifest\'e eklenecek varlıklar (ph:<kimlik>, sf:<uid>=<kimlik>)',
                                                             'assets to add to the manifest (ph:<id>, sf:<uid>=<id>)'))
    ap.add_argument('--only', nargs='*', default=[], help=say('yalnız bu kimlikler', 'just these ids'))
    ap.add_argument('--lang', choices=('tr', 'en'), help=say('iletilerin dili (öntanımlı: uygulamanınki, user.cfg\'den)',
                                                           'the language of the messages (default: the application\'s, from user.cfg)'))
    args = ap.parse_args()
    m = load_manifest()
    if args.check:
        bad = 0
        for a in m['assets']:
            if args.only and a['id'] not in args.only:
                continue
            for w in check_asset(a):
                print(say(f'  eksik ya da özeti tutmuyor: {a["id"]}: {w}', f'  missing or hash mismatch: {a["id"]}: {w}'))
                bad += 1
        print(say(f'{len(m["assets"])} varlık; ' + (f'{bad} dosya eksik, indirmek için: python assets/fener/fetch.py' if bad else 'hepsi yerinde ve doğru'),
                  f'{len(m["assets"])} assets; ' + (f'{bad} files missing, to fetch them: python assets/fener/fetch.py' if bad else 'all present and correct')))
        sys.exit(1 if bad else 0)
    if args.pin:
        for spec in args.pin:
            src, _, rest = spec.partition(':')
            if src not in ('ph', 'sf') or not rest:
                sys.exit(say(f'kaynak? {spec} (ph:<kimlik> ya da sf:<uid>=<kimlik>)', f'source? {spec} (ph:<id> or sf:<uid>=<id>)'))
            entry = pin_polyhaven(rest) if src == 'ph' else pin_sketchfab(rest)
            m['assets'] = [x for x in m['assets'] if x['id'] != entry['id']] + [entry]
            print(say(f'sabitlendi: {entry["id"]} ({entry["license"]}, {len(entry["files"])} dosya)',
                      f'pinned: {entry["id"]} ({entry["license"]}, {len(entry["files"])} files)'))
            save_manifest(m)
    total = 0
    for a in m['assets']:
        if args.only and a['id'] not in args.only:
            continue
        n = fetch_asset(a)
        total += n
        if n:
            print(say(f'indirildi: {a["id"]} ({n} dosya)', f'downloaded: {a["id"]} ({n} files)'))
    print(say(f'tamam: {len(m["assets"])} varlık, {total} yeni dosya', f'done: {len(m["assets"])} assets, {total} new files'))


if __name__ == '__main__':
    main()
