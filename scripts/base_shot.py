"""Prepares the opening shot: crops it to 9:16 and cuts out the person, so cards can pass behind."""
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

import engine
from engine import FPS, PHOTO
from library import vision_tool

CW, CH = 1350, 2400  # 25 % larger than the video: the camera can move closer without losing detail


def prepare(src, out, start=0, seconds=8.0, x=.5, lut=None):
    """Writes out/base.* and out/matte.* and returns (base, matte or None)."""
    src = Path(src).expanduser(); out.mkdir(parents=True, exist_ok=True); tool = vision_tool()
    if not src.exists(): raise SystemExit(f"Opening shot not found: {src}")
    key = json.dumps([str(src), src.stat().st_mtime, start, seconds, x, lut, bool(tool)]); done = out / "done.json"
    if done.exists() and (d := json.loads(done.read_text()))["key"] == key and Path(d["base"]).exists(): return Path(d["base"]), Path(d["matte"]) if d["matte"] else None
    base, matte = _prepare(src, out, start, seconds, x, lut, tool)
    done.write_text(json.dumps(dict(key=key, base=str(base), matte=str(matte) if matte else None))); return base, matte


def _prepare(src, out, start, seconds, x, lut, tool):
    if src.suffix.lower() in PHOTO:
        im = engine.open_photo(src); e = max(CW / im.width, CH / im.height); rw, rh = CW / e, CH / e; l, u = (im.width - rw) * x, (im.height - rh) * .5
        base = out / "base.jpg"; im.resize((CW, CH), Image.LANCZOS, box=(l, u, l + rw, u + rh)).save(base, quality=96, subsampling=0)
        if not tool: return base, None
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "in", Path(tmp) / "out"; a.mkdir(); b.mkdir(); Image.open(base).save(a / "0000.png"); subprocess.run([str(tool), "matte", str(a), str(b)], check=True, stdout=subprocess.DEVNULL)
            m = Image.open(b / "0000.png").convert("L").resize((CW, CH), Image.BICUBIC)
        return base, _keep(m, out / "matte.png")
    with tempfile.TemporaryDirectory() as tmp:
        a, b = Path(tmp) / "in", Path(tmp) / "out"; a.mkdir(); b.mkdir(); base = out / "base.mp4"
        vf = f"fps={FPS},scale={CW}:{CH}:force_original_aspect_ratio=increase:flags=lanczos,crop={CW}:{CH}:(iw-ow)*{x}:(ih-oh)*.5," + engine.colour_filter(src, lut, out) + "format=rgb24"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(start), "-t", str(seconds), "-i", str(src), "-an", "-vf", vf, "-q:v", "1", str(a / "%04d.jpg")], check=True, stdin=subprocess.DEVNULL)
        if not any(a.iterdir()): raise SystemExit("No frames in that part of the base clip; check base.start.")
        enc = lambda d, ext, f, *q: subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", str(FPS), "-i", str(d / f"%04d.{ext}"), "-c:v", "libx264", "-pix_fmt", "yuv420p", *q, str(f)], check=True, stdin=subprocess.DEVNULL)
        enc(a, "jpg", base, "-crf", "10", "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709")
        if not tool: return base, None
        subprocess.run([str(tool), "matte", str(a), str(b)], check=True, stdout=subprocess.DEVNULL); fs = sorted(b.glob("*.png"))
        ms = [np.asarray(Image.open(f).convert("L").resize((CW // 2, CH // 2), Image.BICUBIC), np.float32) for f in fs]
        if np.mean([m.mean() for m in ms]) < 2.5: return base, None
        for i, f in enumerate(fs):  # a light average in time: the edge does not flicker
            Image.fromarray(((ms[max(0, i - 1)] + 2 * ms[i] + ms[min(len(ms) - 1, i + 1)]) / 4).astype(np.uint8)).save(f)
        enc(b, "png", out / "matte.mp4", "-crf", "12", "-vf", "scale=1350:2400:out_range=tv"); return base, out / "matte.mp4"


def _keep(m, f):
    if np.asarray(m).mean() < 2.5: return None
    m.save(f); return f


def backdrop(photo, out):
    """Without a base shot: a blurred version of one of the person's own photos."""
    out.mkdir(parents=True, exist_ok=True); im = engine.open_photo(photo, (1350, 2400)); e = max(CW / im.width, CH / im.height); rw, rh = CW / e, CH / e; l, u = (im.width - rw) / 2, (im.height - rh) / 2
    f = out / "base.jpg"; im.resize((CW // 4, CH // 4), Image.LANCZOS, box=(l, u, l + rw, u + rh)).filter(ImageFilter.GaussianBlur(14)).resize((CW, CH), Image.BICUBIC).save(f, quality=95); return f
