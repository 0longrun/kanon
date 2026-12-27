"""Egyszeri segédszkript: a megosztott Box-mappa fotóiból és videóiból fekete-fehér webes változatot készít.

A linket a workflow bemenetéből olvassa, a naplóba nem írja ki. Metaadat (EXIF, helyadat) nem kerül a kimenetbe.
"""
import concurrent.futures as cf, io, json, os, subprocess, sys, time
import numpy as np, requests
from PIL import Image, ImageOps

LINK = json.load(open(os.environ['GITHUB_EVENT_PATH']))['inputs']['link'].split('?')[0].rstrip('/')
LISTA = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'papir_lista.json')))
KI, OLDAL = 'ki', 1800
for d in ('kepek', 'video'): os.makedirs(f'{KI}/{d}', exist_ok=True)
S = requests.Session(); S.headers['User-Agent'] = 'Mozilla/5.0 (X11; Linux x86_64) katalogus-build'

def adatok(html):
    a = html.index('{', html.index('Box.postStreamData')); return json.JSONDecoder().raw_decode(html[a:])[0]['/app-api/enduserapp/shared-folder']

r = S.get(LINK, timeout=60); r.raise_for_status()
HOST, NEV = '/'.join(r.url.split('/')[:3]), LINK.split('/')[-1]
elso = adatok(r.text); elemek = {x['name']: x['id'] for x in elso['items']}
for p in range(2, elso['pageCount'] + 1):
    r = S.get(f'{HOST}/s/{NEV}', params={'page': p}, timeout=60); r.raise_for_status()
    elemek.update({x['name']: x['id'] for x in adatok(r.text)['items']})
print('a mappában:', len(elemek), 'fájl; kérve:', len(LISTA))

def letolt(nev):
    for k in range(4):
        try:
            r = S.get(f'{HOST}/index.php', params={'rm': 'box_download_shared_file', 'shared_name': NEV, 'file_id': f'f_{elemek[nev]}'}, timeout=300)
            r.raise_for_status()
            if r.headers.get('content-type', '').split('/')[0] in ('image', 'video', 'application') and len(r.content) > 1000: return r.content
            hiba = r.headers.get('content-type')
        except requests.RequestException as e: hiba = type(e).__name__
        time.sleep(3 * (k + 1))
    raise RuntimeError(f'letöltés: {hiba}')

c = np.arange(256) / 255; LIN = np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4).astype(np.float32)
def szurke(a, mix):
    if mix != 'L': return a[..., 'RGB'.index(mix)].astype(np.float32)
    l = LIN[a[..., 0]] * .2126 + LIN[a[..., 1]] * .7152 + LIN[a[..., 2]] * .0722
    return np.where(l <= .0031308, l * 12.92, 1.055 * np.power(l, 1 / 2.4) - .055) * 255
def szint(g):
    lo, hi = np.percentile(g, [.5, 99.3]); lo, hi = min(lo, 45), max(hi, 150)
    x = np.clip((g - lo) / (hi - lo), 0, 1); return np.round(255 * (.6 * x + .4 * x * x * (3 - 2 * x))).astype(np.uint8)

def kep(e):
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(letolt(e['n'])))).convert('RGB')
    im.thumbnail((OLDAL, OLDAL), Image.LANCZOS)
    if e.get('r'): im = im.rotate(e['r'], expand=True)
    b = Image.fromarray(szint(szurke(np.asarray(im), e.get('m', 'L')))); ki = f"{KI}/kepek/{e['n'].rsplit('.', 1)[0]}-ff.jpg"
    b.save(ki, quality=80, optimize=True, progressive=True); return [b.width, b.height, os.path.getsize(ki)]

def video(e):
    import imageio_ffmpeg; ff = imageio_ffmpeg.get_ffmpeg_exe(); t = f"{KI}/video/{e['n'].rsplit('.', 1)[0]}"; be = f'/tmp/{e["n"]}'
    open(be, 'wb').write(letolt(e['n'])); vf = 'scale=-2:1280,format=gray,format=yuv420p'
    subprocess.run([ff, '-v', 'error', '-y', '-i', be, '-an', '-map_metadata', '-1', '-vf', vf, '-c:v', 'libx264', '-crf', '26', '-preset', 'slow', '-movflags', '+faststart', t + '-ff.mp4'], check=True)
    subprocess.run([ff, '-v', 'error', '-y', '-ss', '0.3', '-i', be, '-frames:v', '1', '-map_metadata', '-1', '-vf', vf, '-q:v', '3', t + '-ff.jpg'], check=True)
    return [720, 1280, os.path.getsize(t + '-ff.mp4')]

kesz, hibak = {}, {}
def egy(e):
    try: kesz[e['n']] = (video if e['n'].endswith('.mp4') else kep)(e)
    except Exception as x: hibak[e['n']] = f'{type(x).__name__}: {str(x).replace(NEV, "***")[:160]}'
with cf.ThreadPoolExecutor(4) as ex: list(ex.map(egy, LISTA))
json.dump({'kesz': kesz, 'hibak': hibak}, open(f'{KI}/osszegzes.json', 'w'), indent=0, sort_keys=True)
print('kész:', len(kesz), 'MB:', round(sum(v[2] for v in kesz.values()) / 1e6, 1), 'hibák:', hibak); sys.exit(1 if len(hibak) > 5 else 0)
