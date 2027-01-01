"""Drawing engine: loads media, matches colour, moves the camera and paints each frame.

Nothing here writes to the source media. Decoded cards are cached in <project>/cache, which can be deleted at any time.
"""
import bisect
import hashlib
import json
import math
import pickle
import random
import subprocess
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageCms, ImageDraw, ImageFont, ImageOps

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pillow_heif = None

FPS = 24
PHOTO = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".tif", ".tiff"}
VIDEO = {".mp4", ".mov", ".m4v"}
RATIO = {"h": 9 / 16, "v": 4 / 3, "c": 3 / 4}  # height / width of the card shapes: 16:9, 3:4 and 4:3
SIZE = {"h": (960, 540), "v": (720, 960), "c": (880, 660)}
SRGB = ImageCms.createProfile("sRGB")
FONTS = ["/System/Library/Fonts/HelveticaNeue.ttc", "/System/Library/Fonts/Helvetica.ttc", "C:/Windows/Fonts/arialbd.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"]
cv2.setNumThreads(2)


# --------------------------------------------------------------------------- media

def probe(path):
    """First video stream and duration in seconds."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,color_transfer,nb_frames:format=duration:format_tags=creation_time", "-of", "json", str(path)],
                         capture_output=True, text=True).stdout
    d = json.loads(out or "{}")
    if not d.get("streams"):
        raise ValueError(f"{Path(path).name}: no video stream")
    return d["streams"][0], float(d["format"].get("duration", 0)), d["format"].get("tags", {}).get("creation_time")


def open_photo(path, want=None):
    """Upright sRGB photo. Phone photos are often Display P3: without the conversion their colours shift."""
    im = Image.open(path)
    if want:
        im.draft("RGB", want)
    icc = im.info.get("icc_profile")
    im = ImageOps.exif_transpose(im)
    if icc and im.mode == "RGB":
        try:
            import io
            im = ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(icc)), SRGB, outputMode="RGB")
        except ImageCms.PyCMSError:
            pass
    return im.convert("RGB")


def write_hlg_lut(path, n=33):
    """iPhone HDR (HLG, BT.2020) to SDR (BT.709): diffuse white stays white and highlights roll off instead of clipping."""
    a, b, c = .17883277, .28466892, .55991073
    x = np.linspace(0, 1, n)
    lin = np.where(x <= .5, x * x / 3, (np.exp((x - c) / a) + b) / 12)
    B, G, R = np.meshgrid(lin, lin, lin, indexing="ij")
    rgb = np.stack([R, G, B], -1).reshape(-1, 3)
    y = rgb @ [.2627, .6780, .0593]
    rgb = rgb * np.maximum(y, 1e-6)[:, None] ** .2 / .203 * .85
    rgb = np.maximum(rgb @ np.array([[1.6605, -.5876, -.0728], [-.1246, 1.1329, -.0083], [-.0182, -.1006, 1.1187]]).T, 0)
    m = np.maximum(rgb.max(1), 1e-6); k = .7
    rgb *= (np.where(m <= k, m, k + (1 - k) * (1 - np.exp(-(m - k) / (1 - k)))) / m)[:, None]
    rgb = np.clip(rgb, 0, 1) ** (1 / 2.4)
    Path(path).write_text(f"LUT_3D_SIZE {n}\n" + "\n".join("%.6f %.6f %.6f" % tuple(v) for v in rgb) + "\n")


def colour_filter(path, lut, cache):
    """ffmpeg filter that brings a clip to normal colour. `lut` is for Log footage (see references/config.md)."""
    if lut:
        return f"format=gbrp16le,lut3d=file='{lut}':interp=tetrahedral,"
    transfer = probe(path)[0].get("color_transfer")
    if transfer == "arib-std-b67":
        f = cache / "hlg_to_sdr.cube"
        if not f.exists():
            tmp = f.with_suffix(f".{random.random()}.tmp"); write_hlg_lut(tmp); tmp.replace(f)
        return f"format=gbrp16le,lut3d=file='{f}':interp=tetrahedral,"
    if transfer == "smpte2084":
        raise ValueError(f"{Path(path).name} is HDR PQ; convert it to SDR first or exclude it")
    return ""


def load(item, w, h, n, cache):
    """Up to n RGB frames of w x h. The crop keeps the item's framing: x, y in 0..1 and zoom 1 = everything that fits."""
    p = Path(item["src"]); t = float(item.get("t", 0)); fx, fy = item.get("x", .5), item.get("y", .5)
    zoom = max(1.0, float(item.get("zoom", 1))); lut = item.get("lut")
    key = hashlib.sha1(json.dumps([str(p), p.stat().st_mtime, t, fx, fy, zoom, lut, w, h, n, 1]).encode()).hexdigest()[:16]
    f = cache / f"{key}.pkl"
    if f.exists():
        return Frames(pickle.loads(f.read_bytes()))
    if p.suffix.lower() in PHOTO:
        im = open_photo(p, (int(w * 2 * zoom), int(h * 2 * zoom)))
        e = max(w / im.width, h / im.height) * zoom; rw, rh = w / e, h / e
        l, u = max(0, im.width - rw) * fx, max(0, im.height - rh) * fy
        a = np.asarray(im.resize((w, h), Image.LANCZOS, box=(l, u, min(l + rw, im.width), min(u + rh, im.height))))[None]
    else:
        t = max(0, min(t, probe(p)[1] - n / FPS - .1))
        vf = (f"fps={FPS},scale={round(w * zoom / 2) * 2}:{round(h * zoom / 2) * 2}:force_original_aspect_ratio=increase:flags=lanczos,"
              f"crop={w}:{h}:(iw-ow)*{fx}:(ih-oh)*{fy}," + colour_filter(p, lut, cache) + "format=rgb24")
        o = subprocess.run(["ffmpeg", "-v", "error", "-hwaccel", "auto", "-ss", str(t), "-i", str(p), "-an", "-frames:v", str(n),
                            "-vf", vf, "-f", "rawvideo", "-"], capture_output=True, stdin=subprocess.DEVNULL)
        a = np.frombuffer(o.stdout, np.uint8)
        if a.size < w * h * 3:
            raise ValueError(f"{p.name}: could not be read ({o.stderr.decode()[-300:]})")
        a = a[: a.size // (w * h * 3) * w * h * 3].reshape(-1, h, w, 3)
    op = [cv2.IMWRITE_JPEG_QUALITY, 95, cv2.IMWRITE_JPEG_SAMPLING_FACTOR, cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444]
    data = [cv2.imencode(".jpg", cv2.cvtColor(q, cv2.COLOR_RGB2BGR), op)[1] for q in a]
    tmp = f.with_suffix(f".{random.random()}.tmp"); tmp.write_bytes(pickle.dumps(data)); tmp.replace(f)
    return Frames(data)


# --------------------------------------------------------------------------- colour

def _lab(q):
    return cv2.cvtColor(q.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)


def _light(L):
    """Overall light of each area, without blurring edges (guided filter at low resolution): light can move without halos."""
    h, w = L.shape; k = 192 / max(h, w)
    p = cv2.resize(L, (max(8, round(w * k)), max(8, round(h * k))), interpolation=cv2.INTER_AREA) if k < 1 else L
    r = (17, 17); m = cv2.blur(p, r); v = cv2.blur(p * p, r) - m * m
    a = v / (v + 60.0); c = m - a * m; a, c = cv2.blur(a, r), cv2.blur(c, r)
    return cv2.resize(a, (w, h), interpolation=cv2.INTER_LINEAR) * L + cv2.resize(c, (w, h), interpolation=cv2.INTER_LINEAR)


def measure_colour(q, f):
    """Curve that brings an image closer to a common look: open shadows, even midtones, soft highlights. f = strength 0..1.
    It never adds contrast and never darkens shadows."""
    P = _lab(cv2.resize(q, (320, 320 * q.shape[0] // q.shape[1]), interpolation=cv2.INTER_AREA))
    L = _light(P[..., 0]); C = np.hypot(P[..., 1], P[..., 2])
    lo, me, hi = (float(v) for v in np.percentile(L, [2, 50, 98])); me = min(max(me, lo + 3), hi - 3)
    top = min(max(hi, 58), 100); night = float(np.clip((34 - me) / 22, 0, 1))
    top = 81 + (top - 81) * .22 if top > 81 else top + (81 - top) * (.4 - .25 * night)
    low = max(lo, 5.5 - 3 * night); low = low if lo <= 13 else 13 + (lo - 13) * .4
    mid = me + (float(np.clip(me, 34 - 14 * night, 54)) - me) * .55; mid = min(max(mid, low + 6), top - 8)
    x = np.arange(0, 101, 1.0); y = np.interp(x, [0, lo, me, hi, 100], [min(low * .5, 4), low, mid, top, max(top, 80) + 5 * (hi < 97)])
    g = np.exp(-.5 * (np.arange(-18, 19) / 6.0) ** 2)
    y = np.convolve(np.pad(y, 18, mode="reflect", reflect_type="odd"), g / g.sum(), "valid")
    chroma = float(np.clip((18 / max(float(C.mean()), 4)) ** .4, .74, 1.1))
    return np.maximum.accumulate(x + (y - x) * f).astype(np.float32), f, 1 + (chroma - 1) * f


def apply_colour(q, look):
    curve, f, chroma = look; P = _lab(q); L, a, b = cv2.split(P); B = _light(L)
    x = np.clip(B, 0, 99.99); i = x.astype(np.int32); N = curve[i] + (curve[i + 1] - curve[i]) * (x - i); D = L - B
    L2 = N + np.where(D > 0, D * np.clip((97 - N) / 30, .25, 1), D * np.clip(N / 14, .35, 1))
    C = np.sqrt(a * a + b * b) + 1e-3; C2 = C * chroma; t = 42.0
    C2 = np.where(C2 > t, t + 38 * np.tanh((C2 - t) / 50), C2); k = 1 + (C2 / C - 1) * f
    return np.clip(cv2.cvtColor(np.dstack([np.clip(L2, 0, 100), a * k, b * k]).astype(np.float32), cv2.COLOR_LAB2RGB) * 255 + .5, 0, 255).astype(np.uint8)


class Frames:
    """Frames kept as high quality JPEG in memory and decoded on demand."""
    def __init__(s, data):
        s.d = data; s.look = s._size = None; s.small = lru_cache(2)(s._small)

    def __len__(s): return len(s.d)
    def __getitem__(s, i): return s.small(i, 0)

    def match(s, strength):
        if strength > 0:
            s.look = measure_colour(cv2.cvtColor(cv2.imdecode(s.d[0], cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB), strength)
        return s

    def at_width(s, i, w):
        """Frame i halved while it stays at least as wide as w: fine detail does not flicker on small cards."""
        if s._size is None: s._size = cv2.imdecode(s.d[0], cv2.IMREAD_COLOR).shape[1]
        wide, k = s._size, 0
        while wide >= 2 * w and wide > 64: wide //= 2; k += 1
        return s.small(i, k)

    def _small(s, i, k):
        q = cv2.cvtColor(cv2.imdecode(s.d[i], cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
        for _ in range(k): q = cv2.resize(q, (q.shape[1] // 2, q.shape[0] // 2), interpolation=cv2.INTER_AREA)
        return q if s.look is None else apply_colour(q, s.look)


# --------------------------------------------------------------------------- drawing

def ease(x):
    x = min(max(x, 0), 1); return x * x * (3 - 2 * x)


def load_font(size, path=None):
    for f in ([path] if path else []) + FONTS:
        try: return ImageFont.truetype(str(f), size, index=1 if f.endswith("HelveticaNeue.ttc") else 0)
        except OSError: continue
    return ImageFont.load_default(size)


class Year:
    """'2026' -> '2027': the digits that change roll down, with soft edges."""
    def __init__(s, a, b, height, font=None):
        k = s.k = 3; f = s.f = load_font(int(height * k / .714), font); cap = s.cap = height * k
        same = next((i for i in range(len(a)) if a[i] != b[i]), len(a) - 1); step = lambda c: f.getlength(c) * .925
        s.x = sum(step(c) for c in a[:same]); s.old, s.new = a[same:], b[same:]; s.step = step
        s.W = int(s.x + max(sum(map(step, s.old)), sum(map(step, s.new))) + cap * .2); s.H = int(cap * 2.6); s.y0 = int(cap * 1.8)
        im = Image.new("L", (s.W, s.H)); s._text(ImageDraw.Draw(im), a[:same], 0, s.y0, 255); s.base = np.asarray(im, np.float32) / 255
        mid = s.y0 - cap / 2; s.mask = np.clip((cap * 1.06 - np.abs(np.arange(s.H) - mid)) / (cap * .62), 0, 1)[:, None] ** 1.2

    def _text(s, d, text, x, y, fill):
        for c in text: d.text((x, y), c, font=s.f, fill=fill, anchor="ls"); x += s.step(c)

    def draw(s, out, cx, cy, p, scale=1.0, dark=0.0):
        im = Image.new("L", (s.W, s.H)); d = ImageDraw.Draw(im); gap = s.cap * 1.12
        s._text(d, s.old, s.x, s.y0 + p * gap, int(255 * min(1, (1 - p) * 5))); s._text(d, s.new, s.x, s.y0 - (1 - p) * gap, 255)
        a = np.maximum(s.base, np.asarray(im, np.float32) / 255 * s.mask)
        a = cv2.resize(a, None, fx=scale / s.k, fy=scale / s.k, interpolation=cv2.INTER_AREA)
        h, w = a.shape; q = int(h * .4); x, y = cx - w / 2 - q, cy - (s.y0 - s.cap / 2) * scale / s.k - q
        a = cv2.warpAffine(a, np.float32([[1, 0, q + x - math.floor(x)], [0, 1, q + y - math.floor(y)]]), (w + 2 * q, h + 2 * q), flags=cv2.INTER_LINEAR)
        x, y = math.floor(x), math.floor(y); a = a[max(0, -y):out.shape[0] - y, max(0, -x):out.shape[1] - x, None]; y, x = max(y, 0), max(x, 0)
        r = out[y:y + a.shape[0], x:x + a.shape[1]]
        if dark > 0:
            b = a[..., 0]; g = np.maximum(cv2.GaussianBlur(b, (0, 0), h * .035), cv2.GaussianBlur(b, (0, 0), h * .11) * 1.5).clip(0, 1)
            r[:] = (r * (1 - dark * g[..., None])).astype(np.uint8)
        r[:] = (r * (1 - a) + 255 * a).astype(np.uint8)


def paste(out, img, x, y, w, h, hide=None):
    """Paste img at (x, y, w, h) with subpixel precision. `hide` (0..1) keeps the person in front of the card."""
    H, W = out.shape[:2]; x0, y0, x1, y1 = max(0, math.floor(x)), max(0, math.floor(y)), min(W, math.ceil(x + w)), min(H, math.ceil(y + h))
    if x1 - x0 < 2 or y1 - y0 < 2: return
    ih, iw = img.shape[:2]
    if iw > 1.15 * w: img = cv2.GaussianBlur(img, (0, 0), .42 * iw / w)
    M = np.float32([[w / iw, 0, x - x0 + .5 * w / iw - .5], [0, h / ih, y - y0 + .5 * h / ih - .5]])
    p = cv2.warpAffine(img, M, (x1 - x0, y1 - y0), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
    ax = np.clip(np.minimum(np.arange(x0, x1) + 1 - x, x + w - np.arange(x0, x1)), 0, 1)
    ay = np.clip(np.minimum(np.arange(y0, y1) + 1 - y, y + h - np.arange(y0, y1)), 0, 1)
    a = (ay[:, None] * ax[None])[..., None]
    if hide is not None: a = a * (1 - hide[y0:y1, x0:x1, None])
    r = out[y0:y1, x0:x1]; r[:] = np.clip(r * (1 - a) + p * a + .5, 0, 255).astype(np.uint8)


def shadow(out, x, y, w, h, hide=None, strength=.36):
    """Soft shadow that lifts the card off the background."""
    H, W = out.shape[:2]; r = max(3.0, .055 * w); y = y + .35 * r
    x0, y0, x1, y1 = max(0, int(x - 2 * r)), max(0, int(y - 2 * r)), min(W, int(x + w + 2 * r)), min(H, int(y + h + 2 * r))
    if x1 - x0 < 2 or y1 - y0 < 2: return
    step = lambda t: 1 / (1 + np.exp(-np.clip(t, -30, 30)))
    X, Y = np.arange(x0, x1, dtype=np.float32), np.arange(y0, y1, dtype=np.float32); k = r / 2.2
    a = strength * (step((Y - y) / k) * step((y + h - Y) / k))[:, None] * (step((X - x) / k) * step((x + w - X) / k))[None]
    if hide is not None: a = a * (1 - hide[y0:y1, x0:x1])
    q = out[y0:y1, x0:x1]; q[:] = (q * (1 - a[..., None]) + .5).astype(np.uint8)


# --------------------------------------------------------------------------- camera and geometry

class Travel:
    """Distance covered by the camera, also between frames: quick start, cruise, push into the hit, calm."""
    SUB = 8
    def __init__(s, cfg):
        g = cfg["hit"] / FPS; push = cfg["push"]; a, b = cfg["speed"]; s.f = [0.0]
        def v(t):
            x = min(max(1 - (g - t) * FPS / push["frames"], 0), 1) ** 2.2 if t <= g else math.exp(-(t - g) / push["settle"])
            return a * math.exp(-t / 1.2) + b + push["force"] * x
        for i in range((cfg["frames"] + 2) * s.SUB): s.f.append(s.f[-1] + v(i / s.SUB / FPS) / FPS / s.SUB)

    def __getitem__(s, i):
        u = min(max(i, 0) * s.SUB, len(s.f) - 1.001); j = int(u); return s.f[j] + (s.f[j + 1] - s.f[j]) * (u - j)


def floating_cards(cfg, W, H, go, rows=None):
    """Rows are [birth frame, x, y, width, distance, shape, 1 if the person covers part of it, who], in units of screen width."""
    out = []
    for born, x, y, w, d, shape, covered, who in cfg["floating"] if rows is None else rows:
        ref = max(born, 24)
        out.append(dict(i0=born, ref=ref, w=w * W, px=(x + w / 2) * W, py=(y + w * RATIO[shape] / 2) * W, d=d, shape=shape,
                        covered=bool(covered), who=who, far=d + go[ref] > cfg["behind_from"]))
    return out


def card_rect(c, i, go, centre):
    """(x, y, w, h) of a floating card on frame i, or None once it is past the camera."""
    q = c["d"] - (go[i] - go[c["ref"]])
    if q < .12: return None
    s = c["d"] / q; w, h = c["w"] * s, c["w"] * s * RATIO[c["shape"]]
    return centre[0] + (c["px"] - centre[0]) * s - w / 2, centre[1] + (c["py"] - centre[1]) * s - h / 2, w, h


def visible(r, W, H):
    """Share of a card that is on screen (0..1)."""
    return 0 if not r else max(0, min(r[0] + r[2], W) - max(r[0], 0)) * max(0, min(r[1] + r[3], H) - max(r[1], 0)) / (r[2] * r[3])


def wall_scale(cfg, i):
    """1 at first; then the camera pulls back and uncovers a wall bigger than the screen."""
    a, b, z = cfg["pull"]; x = min(max((i - a) / (b - a), 0), 1); return z ** (x * x * x * (x * (6 * x - 15) + 10))


def on_screen(r, z):
    return .5 + (r[0] - .5) * z, .5 + (r[1] - .5) * z, r[2] * z, r[3] * z


# --------------------------------------------------------------------------- which photo goes where

def assign(cfg, cards, W, H):
    """Choose what every card shows and when it changes. Returns (floating, wall, number of repeats).

    Every photo is used once, and only one from each group of near-identical views. Photos are reused only when the library runs out.
    """
    rnd = random.Random(cfg["seed"]); n = cfg["frames"]; hold = cfg["hold"]; hits = [cfg["hit"], *cfg["beats"]]
    go = Travel(cfg); centre = (cfg["centre"][0] * W, cfg["centre"][1] * H)
    used = {k: [] for k in range(len(cards))}; views, moments = set(), set(); repeats = 0
    kind = {w: {k for k in used if cards[k]["who"] == w} for w in (0, 1, 2)}; can = {f: {k for k in used if f in cards[k]["crop"]} for f in RATIO}

    # part of the photos with people is kept for the floating cards, or the first half of the video would have none
    have = {w: len({(cards[k]["view"]) for k in kind[w]}) for w in (1, 2)}; quota = {w: min(cfg["people_on_wall"], math.ceil(.6 * have[w])) for w in have}

    def pick(a, b, who, shape):
        nonlocal repeats
        order = {2: (2, 1, 0), 1: (1, 2, 0), 0: (0, 1), None: (0, 1)}[who]
        free = lambda w: [k for k in kind[w] & can[shape] if cards[k]["view"] not in views and (w == 0 or cards[k]["moment"] not in moments)]
        pool = next((q for q in map(free, order) if q), None)
        near = {}
        for m, us in used.items():
            if any(x < b + 12 and a < y + 12 for x, y in us): near[cards[m]["trip"]] = near.get(cards[m]["trip"], 0) + 1
        if pool:  # one per moment while possible, trips spread out, best ones first
            pool = [k for k in pool if cards[k]["moment"] not in moments] or pool
            k = min(pool, key=lambda k: (near.get(cards[k]["trip"], 0) // (1 if who == 2 else 2), rnd.random() - 1.2 * cards[k]["colour"] - 1.5 * cards[k]["score"]))
        else:  # out of photos: the least used one, as far in time as possible from its last appearance
            pool = list(kind[0] & can[shape]) or list(can[shape])
            if not pool: raise SystemExit(f"No photo can fill a {dict(h='16:9', v='3:4', c='4:3')[shape]} card. Add more photos.")
            gap = lambda k: min([max(x - b, a - y) for m, us in used.items() if cards[m]["view"] == cards[k]["view"] for x, y in us] or [999])
            k = min(pool, key=lambda k: (gap(k) < 0, len(used[k]), -gap(k))); repeats += 1
        used[k].append((a, b)); views.add(cards[k]["view"]); moments.add(cards[k]["moment"]); return k

    wall = []
    for r in cfg["wall"]:  # the wall goes first: what closes the video gets the best photos
        c = dict(r, clips=[], whos=[], cuts=[r["at"]]); wall.append(c)
        sees = [visible([v * k for v, k in zip(on_screen(r["r"], wall_scale(cfg, i)), (W, H, W, H))], W, H) for i in range(n)]
        born = next((i for i in range(r["at"], n) if sees[i] > .004), n); whole = next((i for i in range(r["at"], n) if sees[i] > .97), n)
        lim = hold["top" if r.get("top") else "feature" if r["who"] else "wall"]
        while c["cuts"][-1] < n:
            i = c["cuts"][-1]; d = max(i, born); nxt = [g for g in hits if d + lim[0] <= g <= d + lim[1] and g <= cfg["still"]]
            if r["who"] and i < whole < n: nxt = [g for g in hits if max(whole, i + 6) <= g <= cfg["still"]][:1] or nxt
            j = rnd.choice(nxt) if nxt else n; end = r.get("until", n)
            if r["who"] and i < end < n: j = end if j >= end - 8 else j
            c["whos"].append(r["who"] if i < end and sees[min(j, n) - 1] > .9 else 0); c["cuts"].append(j)
        c["seen"] = max(born, r["at"]); c["clips"] = [None] * len(c["whos"])
    for who in (2, 1, 0):
        for c in sorted(wall, key=lambda c: (not c.get("top"), -c["r"][2] * c["r"][3])):
            for q in reversed(range(len(c["whos"]))):
                if c["whos"][q] != who or c["cuts"][q + 1] <= c["seen"] or c["clips"][q] is not None: continue
                if who:
                    g = who if quota[who] > 0 else 3 - who if quota[3 - who] > 0 else 0
                    if not g: c["whos"][q] = 0; continue
                    quota[g] -= 1; c["clips"][q] = pick(max(c["cuts"][q], c["seen"]), c["cuts"][q + 1], g, c["shape"]); continue
                c["clips"][q] = pick(max(c["cuts"][q], c["seen"]), c["cuts"][q + 1], who, c["shape"])
    for c in wall:
        while c["clips"] and c["clips"][0] is None: c["clips"].pop(0); c["cuts"].pop(1)
    wall = [c for c in wall if c["clips"]]

    cards_up = floating_cards(cfg, W, H, go)
    for c in cards_up:
        see = lambda q: visible(card_rect(c, q, go, centre), W, H)
        end = min(next((j for j in range(c["i0"], n) if see(j) < .02), n), cfg["covered"]); big = c["w"] / W > .42 or bool(c["who"])
        c["cuts"], c["clips"] = [c["i0"]], []
        def fits(q):  # a card with faces stays only while it is whole and nothing covers it
            r = card_rect(c, q, go, centre)
            if r is None or r[1] < -.06 * r[3] or max(-r[0], r[0] + r[2] - W) > .08 * r[2] or r[1] + r[3] - H > .3 * r[3]: return False
            over = [k for t in cards_up if t is not c and 30 < t["i0"] <= q and t["d"] + go[t["ref"]] < c["d"] + go[c["ref"]] and (k := card_rect(t, q, go, centre))]
            over += [[v * e for v, e in zip(on_screen(t["r"], wall_scale(cfg, q)), (W, H, W, H))] for t in wall if t["at"] <= q]
            return max([max(0, min(r[0] + r[2], k[0] + k[2]) - max(r[0], k[0])) * max(0, min(r[1] + r[3], k[1] + k[3]) - max(r[1], k[1])) for k in over] or [0]) < .13 * r[2] * r[3]
        while c["cuts"][-1] < end:
            i = c["cuts"][-1]; j = i + rnd.randint(*hold["big" if big else "small"])
            gone = None if hold["small"][0] > n else next((q for q in range(i, min(j, n)) if see(q) < .56), None); j = max(gone, i + 5) if gone is not None and gone > i else j
            edge = min(see(i + 1), see(min(j, n - 1))) < .82
            if c["who"]:
                u = next((q for q in range(i + 1, min(j, n)) if not fits(q)), j); edge = u < i + 9; j = j if edge else u
            who = 0 if edge or c["covered"] else c["who"] if c["who"] is not None else 1 if big else None
            c["clips"].append(pick(i, j, who, c["shape"])); c["cuts"].append(j)
        c["fin"] = end
    return [c for c in cards_up if c["clips"]], wall, repeats


# --------------------------------------------------------------------------- renderer

class Renderer:
    def __init__(s, plan, cache, half=False, frames=None):
        s.cfg = cfg = plan["settings"]; s.cards = plan["cards"]; s.n = cfg["frames"]; W, H = (540, 960) if half else (1080, 1920); s.W, s.H = W, H
        cache.mkdir(parents=True, exist_ok=True); s.go = Travel(cfg); s.c0 = (cfg["centre"][0] * W, cfg["centre"][1] * H)
        s.floating, s.wall, s.repeats = assign(cfg, s.cards, W, H); want = sorted(frames) if frames else list(range(s.n)); s.pool = ThreadPoolExecutor(4)
        big = {(k, c["shape"]) for c in s.floating for q, k in enumerate(c["clips"])
               if max([r[2] for i in range(c["cuts"][q], c["cuts"][q + 1]) if (r := card_rect(c, i, s.go, s.c0)) and visible(r, W, H) > .3] or [0]) > (600 if c["shape"] == "v" else 800)}
        jobs = {}
        for c in s.floating + s.wall:
            for q, k in enumerate(c["clips"]):
                j = bisect.bisect_left(want, c["cuts"][q]); f = c["shape"]
                if j < len(want) and want[j] < c["cuts"][q + 1] and (k, f) not in jobs:
                    w, h = (round(v * (1.5 if (k, f) in big else 1)) for v in SIZE[f]); it = {**{x: s.cards[k].get(x) for x in ("src", "t", "lut") if s.cards[k].get(x) is not None}, **s.cards[k]["crop"][f]}
                    jobs[k, f] = s.pool.submit(lambda it=it, w=w, h=h: load(it, w, h, 48, cache).match(cfg["match_colour"]))
        CW, CH = round(W * 1.25 / 2) * 2, round(H * 1.25 / 2) * 2; s.CW = CW
        s.base = load({"src": cfg["base"]}, CW, CH, min(s.n, cfg["covered"] + 2), cache)
        s.matte = load({"src": cfg["matte"]}, CW, CH, min(s.n, cfg["covered"] + 2), cache) if cfg.get("matte") else None
        s.clips = {k: f.result() for k, f in jobs.items()}; s.nb = min(len(s.base), len(s.matte) if s.matte else 10 ** 6)
        nu = cfg["number"]; s.year = Year(str(cfg["year"]), str(cfg["year"] + 1), nu["height"] * H, cfg.get("font"))
        s.follow = np.zeros(s.nb)
        if s.matte and s.nb > 20:  # the year sticks to the person's back
            lo, hi = round(min(nu["y"] - .12, .9) * CH), round(min(nu["y"] + .12, 1) * CH); m = []
            for b in range(s.nb):
                p = s.matte[b][lo:hi, :, 0].astype(np.float32).mean(0); m.append((p * np.arange(CW)).sum() / max(1, p.sum()) / CW)
            m = np.convolve(np.pad(m, 9, mode="edge"), np.hanning(19) / np.hanning(19).sum(), "valid"); s.follow = (m - m[0]) * 1.25 * W

    def _base_frame(s, i):  # plays back and forth if the clip is shorter than needed
        return s.nb - 1 - abs(i % (2 * s.nb - 2) - s.nb + 1) if s.nb > 1 else 0

    def _zoom(s, t): return 1 + (s.cfg["zoom"] - 1) * s.go[t] / s.go[s.n - 1]

    def _image(s, c, i, w):
        j = min(max(0, bisect.bisect_right(c["cuts"], i) - 1), len(c["clips"]) - 1); f = s.clips[c["clips"][j], c["shape"]]
        return f.at_width(min(max(0, i - max(c["cuts"][j], c.get("seen", 0))), len(f) - 1), w)

    def _scene(s, i, t):
        """Base shot and floating cards. i picks the images, t (can be fractional) the position of everything."""
        W, H, z = s.W, s.H, s._zoom(t); M = np.float32([[z / 1.25, 0, s.c0[0] * (1 - z)], [0, z / 1.25, s.c0[1] * (1 - z)]]); j = s._base_frame(i)
        out = cv2.warpAffine(s.base[j], M, (W, H), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)
        person = cv2.warpAffine(s.matte[j][..., 0], M, (W, H), flags=cv2.INTER_LINEAR).astype(np.float32) / 255 if s.matte else None
        for q in sorted((q for q in s.floating if q["i0"] <= i < q["fin"]), key=lambda q: -(q["d"] + s.go[q["ref"]])):
            r = card_rect(q, t, s.go, s.c0)
            if not r or r[2] > 3 * W or visible(r, W, H) <= 0: continue
            hide = person if q["far"] else None; im = s._image(q, i, r[2]); shadow(out, *r, hide); paste(out, im, *r, hide=hide)
        return out

    def frame(s, i):
        W, H, cfg = s.W, s.H, s.cfg; closed = i >= cfg["covered"]
        if closed: out = np.zeros((H, W, 3), np.uint8)
        else:  # real motion blur (180 degree shutter), only while the camera moves fast
            fast = (s.go[i + .5] - s.go[i]) * W; k = 1 if fast < .012 * W else min(12, 3 + int(fast / (.006 * W)))
            out = s._scene(i, i) if k == 1 else (sum(s._scene(i, i + .5 * q / k).astype(np.float32) for q in range(k)) / k + .5).astype(np.uint8)
        z = wall_scale(cfg, i); V = []
        for c in s.wall:
            x, y, w, h = (v * k for v, k in zip(on_screen(c["r"], z), (W, H, W, H)))
            if i >= c["at"] and x < W and y < H and x + w > 0 and y + h > 0: V.append((c, x, y, w, h))
        if not closed:
            for c, *r in V: shadow(out, *r, None, .45)
        for c, x, y, w, h in V:
            im = s._image(c, i, w); ih, iw = im.shape[:2]; k = h / w  # the slot already has the shape of the photo: under 2 % is trimmed
            ch, cw = (round(iw * k), iw) if iw * k < ih else (ih, round(ih / k)); u, v = (ih - ch) // 2, (iw - cw) // 2
            if c.get("top"): shadow(out, x, y, w, h, None, .45)
            e = 0 if c.get("top") else .6; paste(out, np.ascontiguousarray(im[u:u + ch, v:v + cw]), x - e, y - e, w + 2 * e, h + 2 * e)
        nu = cfg["number"]; u = ease((i - nu["moves"][0]) / (nu["moves"][1] - nu["moves"][0])); z = s._zoom(i)
        x0 = s.c0[0] + (nu["x"] * W + s.follow[s._base_frame(i)] - s.c0[0]) * z; y0 = s.c0[1] + (nu["y"] * H - s.c0[1]) * z
        s.year.draw(out, x0 + (.5 * W - x0) * u, y0 + (.5 * H - y0) * u, .16 + .84 * min(1, i / cfg["hit"]) ** 1.7,
                    z + (nu["height_end"] / nu["height"] - z) * u, max(nu.get("shadow", 0), .55 * ease((i - cfg["hit"] + 6) / 14)))
        return out
