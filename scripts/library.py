"""Reads a folder of photos and videos and writes catalog.json: date, faces, quality and near-identical views. Read-only on the media."""
import datetime as dt
import json
import os
import platform
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

import engine
from engine import PHOTO, RATIO, VIDEO

HERE = Path(__file__).resolve().parent
SAME_VIEW = .12  # cosine distance between Vision feature prints below which two shots look the same


def vision_tool():
    """Compiles vision.swift once. None on other systems or without the Xcode command line tools."""
    if platform.system() != "Darwin" or not shutil.which("swiftc") or os.environ.get("RECAP_NO_VISION"): return None
    out = Path.home() / ".cache/year-recap-collage/vision"; src = HERE / "vision.swift"
    if not out.exists() or out.stat().st_mtime < src.stat().st_mtime:
        out.parent.mkdir(parents=True, exist_ok=True); r = subprocess.run(["swiftc", "-O", str(src), "-o", str(out)], capture_output=True, text=True)
        if r.returncode: print("Vision helper did not compile, using the basic detector:", r.stderr.strip()[-200:]); return None
    return out


def basic_scan(path):
    """Fallback without Apple Vision: OpenCV faces, sharpness as quality and a tiny thumbnail as fingerprint. Less accurate."""
    im = engine.open_photo(path, (1280, 1280)); im.thumbnail((1280, 1280)); g = np.asarray(im.convert("L")); h, w = g.shape; faces = []
    model = Path(getattr(getattr(cv2, "data", None), "haarcascades", "")) / "haarcascade_frontalface_default.xml"
    if hasattr(cv2, "CascadeClassifier") and model.is_file():
        faces = [[x / w, y / h, (x + a) / w, (y + b) / h] for x, y, a, b in cv2.CascadeClassifier(str(model)).detectMultiScale(g, 1.1, 8, minSize=(max(24, w // 30),) * 2)]
    sharp = cv2.Laplacian(g, cv2.CV_64F).var(); v = np.asarray(im.resize((16, 16), Image.BOX), np.float32).ravel(); v = v - v.mean()
    return dict(score=round(float(np.clip(np.log10(sharp + 1) / 3 - .5, -.5, .5)), 3), utility=False, faces=faces), v


def taken(path, kind):
    """(date, reliable). Metadata first, then a date in the file name. The file date is a last resort: copies and chat downloads lose the real one."""
    try:
        if kind == "photo":
            e = Image.open(path).getexif(); s = e.get_ifd(0x8769).get(36867) or e.get(306)
            if s: return dt.datetime.strptime(str(s)[:19], "%Y:%m:%d %H:%M:%S"), True
        else:
            s = engine.probe(path)[2]
            if s: return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).replace(tzinfo=None), True
    except (ValueError, OSError, KeyError): pass
    m = re.search(r"(20\d\d)[-_]?([01]\d)[-_]?([0-3]\d)(?:[-_ T]?([0-2]\d)[-_.]?([0-5]\d))?", path.name)
    if m:
        try: return dt.datetime(*(int(v or 12) for v in m.groups())), bool(m[4])
        except ValueError: pass
    return dt.datetime.fromtimestamp(path.stat().st_mtime), False


def find(folders):
    out = []
    for f in folders:
        f = Path(f).expanduser()
        if not f.exists(): raise SystemExit(f"Folder not found: {f}")
        files = sorted(p for p in f.rglob("*") if p.suffix.lower() in PHOTO | VIDEO and not any(q.startswith(".") for q in p.relative_to(f).parts))
        stills = {p.with_suffix("") for p in files if p.suffix.lower() in PHOTO}
        out += [(p, f, "photo" if p.suffix.lower() in PHOTO else "video", p.with_suffix("") in stills) for p in files]
    return out


def index(project, cfg):
    cache = project / "cache"; frames = cache / "frames"; frames.mkdir(parents=True, exist_ok=True); cat = project / "catalog.json"
    old = {i["src"]: i for i in json.loads(cat.read_text())["items"]} if cat.exists() else {}; nxt = max([i["id"] for i in old.values()] or [0]) + 1
    items, jobs, skipped = [], [], []; tool = vision_tool()
    for p, root, kind, has_still in find(cfg["media"]):
        st = p.stat(); known = old.get(str(p))
        if known and known["stamp"] == [st.st_size, int(st.st_mtime)] and (known.get("checked") or not tool): items.append(known); continue
        jobs.append((p, root, kind, has_still, st, known))

    def look(job):
        p, root, kind, has_still, st, known = job
        try:
            it = dict(id=known["id"] if known else 0, src=str(p), kind=kind, stamp=[st.st_size, int(st.st_mtime)], date=(when := taken(p, kind))[0].isoformat(), dated=when[1]); sub = p.relative_to(root).parts
            it["folder"] = sub[0] if len(sub) > 1 else ""
            if kind == "photo":
                with Image.open(p) as im: w, h = im.size; w, h = (h, w) if im.getexif().get(274, 1) >= 5 else (w, h)
                return it | dict(w=w, h=h), [(0, str(p))]
            dur = engine.probe(p)[1]
            if has_still and dur < 4.5: return None, f"{p.name}: Live Photo clip, the still is used"
            if dur < 1: return None, f"{p.name}: shorter than 1 s"
            shots = []
            for q in ([.1, .35, .6, .85] if dur > 4 else [.15, .5]):
                t = round(max(0, min(q * dur, dur - 2.2)), 2); f = frames / f"{engine.hashlib.sha1(f'{p}{st.st_mtime}{t}'.encode()).hexdigest()[:16]}.jpg"
                if not f.exists(): subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(t + .3), "-i", str(p), "-frames:v", "1", "-vf", engine.colour_filter(p, None, cache) + "scale=1280:1280:force_original_aspect_ratio=decrease", "-q:v", "3", str(f)], stdin=subprocess.DEVNULL, check=True)
                if f.exists() and all(t != s[0] for s in shots): shots.append((t, str(f)))
            s = engine.probe(p)[0]; w, h = s["width"], s["height"]; a, b = Image.open(shots[0][1]).size; w, h = (h, w) if (a > b) != (w > h) else (w, h)
            return it | dict(w=w, h=h, seconds=round(dur, 2)), shots
        except (ValueError, OSError, KeyError, IndexError, subprocess.CalledProcessError) as e: return None, f"{p.name}: {str(e)[:120]}"
    with ThreadPoolExecutor(6) as ex: found = list(ex.map(look, jobs))
    skipped = [b for a, b in found if a is None]; found = [(a, b) for a, b in found if a]; paths = [f for _, shots in found for _, f in shots]; seen = {}
    if tool and paths:
        lst = cache / "scan.txt"; lst.write_text("\n".join(paths))
        for l in subprocess.run([str(tool), "scan", str(lst)], capture_output=True, text=True).stdout.splitlines():
            q = l.split("\t"); seen[q[0]] = dict(score=round(float(q[3]), 3), utility=q[4] == "1", faces=[[float(v) for v in f.split()] for f in q[5].split(";") if f]), np.array(q[6].split(",") if q[6] else [0], np.float32)
    reliable = set(seen); missing = [p for p in paths if p not in seen]
    def basic(p):
        try: return p, basic_scan(p)
        except (OSError, ValueError): return p, None
    with ThreadPoolExecutor(6) as ex: seen.update({p: r for p, r in ex.map(basic, missing) if r})
    for it, shots in found:
        shots = [s for s in shots if s[1] in seen]
        if not shots: skipped.append(f"{Path(it['src']).name}: could not be read"); continue
        t, f = max(shots, key=lambda s: seen[s[1]][0]["score"]); info, v = seen[f]; im = engine.open_photo(f, (400, 400)); im.thumbnail((200, 200)); hsv = np.asarray(im.convert("HSV"), np.float32) / 255
        if not it["id"]: it["id"] = nxt; nxt += 1
        it.update(info, t=t, preview=f, colour=round(float(hsv[..., 1].mean()), 3), bright=round(float(hsv[..., 2].mean()), 3), checked=f in reliable, print=(v / max(1e-6, float(np.linalg.norm(v)))).round(4).tolist()); items.append(it)
    group(items); cat.write_text(json.dumps(dict(items=items, skipped=skipped), ensure_ascii=False)); return items, skipped


def group(items):
    """view: near-identical shots. moment: shots taken within 20 minutes. trip: top folder, or the week when there are no folders."""
    items.sort(key=lambda i: (i["date"], i["src"])); last = None; m = 0; leaders = []
    for i in items:
        d = dt.datetime.fromisoformat(i["date"])
        if i["dated"]: m += last is None or (d - last).total_seconds() > 1200; last = d
        i["moment"] = f"m{m}" if i["dated"] else f"id{i['id']}"  # without a real time every photo counts as its own moment
        i["trip"] = i["folder"] or ("%d-w%02d" % tuple(d.isocalendar())[:2] if i["dated"] else f"id{i['id']}")
        v = np.asarray(i["print"], np.float32); near = [(1 - float(v @ u), g) for u, g in leaders if u.shape == v.shape]; best = min(near, default=(9, 0))
        if best[0] < SAME_VIEW: i["view"] = best[1]
        else: i["view"] = i["id"]; leaders.append((v, i["id"]))


def sheets(items, out, name, cols=8, rows=6, cell=230, draw=None):
    """Numbered contact sheets, so a person or Claude can look at everything."""
    out.mkdir(parents=True, exist_ok=True); made = []; font = engine.load_font(20)
    def thumb(i):
        im = engine.open_photo(i["preview"], (cell * 2, cell * 2)); im.thumbnail((cell, cell - 26)); return im
    for n in range(0, len(items), cols * rows):
        part = items[n:n + cols * rows]; sh = Image.new("RGB", (cols * cell, math_ceil(len(part), cols) * cell), (16, 16, 16)); d = ImageDraw.Draw(sh)
        with ThreadPoolExecutor(6) as ex:
            for k, (i, im) in enumerate(zip(part, ex.map(thumb, part))):
                x, y = k % cols * cell, k // cols * cell; sh.paste(im, (x, y)); d.text((x + 4, y + cell - 24), f"{i['id']}{' video' if i['kind'] == 'video' else ''}{'  %d faces' % len(i['faces']) if i['faces'] else ''}", font=font, fill=(255, 220, 0))
        f = out / f"{name}_{n // (cols * rows) + 1:02d}.jpg"; sh.save(f, quality=88); made.append(f)
    return made


def math_ceil(a, b): return -(-a // b)


def crops(it):
    """Framing for each card shape. With faces, every head must fit with air around it; shapes that would cut someone are dropped."""
    W, H = it["w"], it["h"]; faces = [f for f in it["faces"] if f[3] - f[1] > .02]; out = {}
    if not faces:
        for f in ("v",) if H > W * 1.05 else ("h", "c"): out[f] = dict(x=.5, y=.5, zoom=1)
        return out
    pad = .12 if it["kind"] == "video" else 0  # people move during a clip
    heads = [(a - (.25 + pad) * (c - a), b - .55 * (d - b), c + (.25 + pad) * (c - a), d + .15 * (d - b)) for a, b, c, d in faces]
    x0, y0, x1, y1 = max(0, min(h[0] for h in heads)) * W, max(0, min(h[1] for h in heads)) * H, min(1, max(h[2] for h in heads)) * W, min(1, max(h[3] for h in heads)) * H
    for f, r in RATIO.items():
        fw = min(W, H / r); fh = fw * r; hw, hh = x1 - x0, y1 - y0
        if hw > fw * .99 or hh > fh * .97: continue
        w = min(max(hw * 1.3, hh * 1.45 / r, fw / 1.7, min(fw, 560)), fw); h = w * r
        ox = min(max((x0 + x1) / 2 - w / 2, 0), W - w); oy = max(0, min(min(max((y0 + y1) / 2 - h * .46, 0), H - h), y0 - .03 * h))
        out[f] = dict(x=round(ox / (W - w), 3) if W - w > 1 else .5, y=round(min(1, oy / (H - h)), 3) if H - h > 1 else .5, zoom=round(fw / w, 3))
    return out
