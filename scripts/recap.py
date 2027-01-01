#!/usr/bin/env python3
"""Year recap collage: cards with your photos and clips float around you and end up covering the whole screen.

  recap.py init PROJECT --media FOLDER [FOLDER ...] [--base CLIP] [--music SONG] [--year 2026]
  recap.py scan PROJECT          read the media and make the contact sheets
  recap.py plan PROJECT          place every photo (after filling choices.json)
  recap.py preview PROJECT       sheet with stills of the result
  recap.py render PROJECT        final 1080x1920 video (--draft for a quick half-size one)
  recap.py check PROJECT         technical checks of the rendered video

Your photos, clips and song are only ever read.
"""
import argparse
import fnmatch
import json
import math
import os
import random
import re
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import base_shot  # noqa: E402
import engine  # noqa: E402
import layout  # noqa: E402
import library  # noqa: E402
import music  # noqa: E402
from engine import FPS  # noqa: E402

CONFIG = {"year": 2026, "seconds": 13.9, "media": [], "base": {"src": None, "start": 0, "x": 0.5, "lut": None}, "music": {"src": None, "start": 0, "hit": None},
          "landmarks": [], "head": None, "match_colour": 0.8, "font": None, "luts": {}, "seed": 1}
CHOICES = {"friends": [], "me": [], "scenery": [], "skip": [], "best": [], "framing": {}}


def read(f, default=None):
    if not f.exists():
        if default is not None: return default
        raise SystemExit(f"{f.name} is missing in {f.parent}. Run the previous step first.")
    try: return json.loads(f.read_text())
    except json.JSONDecodeError as e: raise SystemExit(f"{f.name} is not valid JSON: line {e.lineno}, {e.msg}")


def write(f, d): f.write_text(json.dumps(d, indent=1, ensure_ascii=False) + "\n")


def settings(project):
    c = read(project / "recap.json"); out = {**CONFIG, **c}
    for k in ("base", "music"): out[k] = {**CONFIG[k], **(c.get(k) or {})}
    return out


def init(project, a):
    f = project / "recap.json"
    if f.exists(): raise SystemExit(f"{f} already exists; edit it instead.")
    project.mkdir(parents=True, exist_ok=True); full = lambda p: str(Path(p).expanduser().resolve()) if p else None
    for p in [*a.media, a.base, a.music]:
        if p and not Path(p).expanduser().exists(): raise SystemExit(f"Not found: {p}")
    c = json.loads(json.dumps(CONFIG)); c.update(year=a.year, media=[full(p) for p in a.media]); c["base"]["src"] = full(a.base); c["music"]["src"] = full(a.music)
    write(f, c); write(project / "choices.json", CHOICES); print(f"Created {f}. Next: scan")


def scan(project, a):
    items, skipped = library.index(project, settings(project)); out = project / "sheets"
    for f in out.glob("*.jpg"): f.unlink()
    people = [i for i in items if i["faces"]]; rest = [i for i in items if not i["faces"]]; blind = sum(not i["checked"] for i in items)
    s1 = library.sheets(people, out, "people"); s2 = library.sheets(rest, out, "scenery")
    print(f"{len(items)} usable files ({len(people)} with faces, {len(items) - len(people)} without), {len({i['view'] for i in items})} different views, {len(skipped)} left out")
    for s in skipped[:12]: print("  -", s)
    print(f"Look at every sheet in {out}: {len(s1)} with faces, {len(s2)} without. Then fill {project / 'choices.json'}. Photos with faces that you do not list are never used.")
    if blind: print(f"WARNING: {blind} files could not be searched for faces reliably (that needs Apple Vision). Only what you list will be used: put the places in scenery too, after checking that no stranger stands out.")


def choose(items, ch):
    """Turns the catalog and the choices into the list of cards. Unknown faces stay out on purpose."""
    who = {}; known = {i["id"] for i in items}; warn = []
    for k, w in (("scenery", 0), ("me", 1), ("friends", 2)):
        for i in ch.get(k, []): who[i] = w
    unknown = sorted({*who, *ch.get("skip", []), *ch.get("best", [])} - known)
    if unknown: warn.append(f"ids in choices.json that do not exist: {unknown}")
    cards = []; left = Counter()
    for i in items:
        n = i["id"]
        if n in ch.get("skip", []): left["skipped by you"] += 1; continue
        w = who.get(n)
        if w is None:
            if i["faces"]: left["with faces, not listed"] += 1; continue
            if not i["checked"]: left["not listed, and faces could not be searched for"] += 1; continue
            if i.get("utility") or i["bright"] < .1 or min(i["w"], i["h"]) < 600: left["screenshots, too dark or too small"] += 1; continue
            w = 0
        crop = library.crops(i if w else {**i, "faces": [f for f in i["faces"] if f[3] - f[1] > .12]})
        for shape, c in ch.get("framing", {}).get(str(n), {}).items():
            if c is None: crop.pop(shape, None)
            else: crop[shape] = dict(x=c.get("x", .5), y=c.get("y", .5), zoom=max(1, c.get("zoom", 1)))
        if not crop: warn.append(f"{n}: no card shape fits everybody, left out (set its framing in choices.json to force it)"); continue
        cards.append(dict(id=n, src=i["src"], t=i["t"], crop=crop, who=w, view=i["view"], moment=i["moment"] if w else f"s{i['view']}", trip=i["trip"], colour=i["colour"], score=i["score"] + (1 if n in ch.get("best", []) else 0)))
    return cards, left, warn


def plan(project, a):
    c = settings(project); cat = read(project / "catalog.json"); items = cat["items"]; cards, left, warn = choose(items, read(project / "choices.json", CHOICES)); n = round(c["seconds"] * FPS)
    if not 9 <= c["seconds"] <= 30: raise SystemExit("seconds must be between 9 and 30")
    for k in cards:
        lut = next((v for g, v in c["luts"].items() if fnmatch.fnmatch(k["src"], g) or fnmatch.fnmatch(Path(k["src"]).name, g)), None)
        if lut and Path(k["src"]).suffix.lower() in engine.VIDEO:
            lut = str(Path(lut).expanduser())
            if not Path(lut).is_file(): raise SystemExit(f"LUT not found: {lut}")
            k["lut"] = lut
    people = [k for k in cards if k["who"]]; views = len({k["view"] for k in cards})
    if len(cards) < 12: raise SystemExit(f"Only {len(cards)} photos to work with ({dict(left)}). Add more, or list the ones with faces in choices.json.")
    for k in {k["src"] for k in cards}:
        if not Path(k).exists(): raise SystemExit(f"{k} is gone (external drive unplugged?). Run scan again.")
    # music
    m = c["music"]; song = m["src"]
    if song: hit, beats = music.analyse(song, m["start"], c["seconds"], m["hit"])
    else: hit, beats = music.steady(m["hit"] or .47 * c["seconds"], c["seconds"]); print("No music set: silent video with beats at 120 bpm. Add the song in the app, or set music.src.")
    hit_f = round(hit * FPS)
    if not 60 <= hit_f <= n - 100: raise SystemExit(f"The hit is at {hit:.2f} s. It must leave at least 2.5 s before and 4.2 s after; move music.start or set music.hit.")
    g = sorted({round(b * FPS) for b in beats}); beats_f = []
    for b in g:
        if b - (beats_f[-1] if beats_f else hit_f) >= 5: beats_f.append(b)
    while len(beats_f) < 8 or max(np.diff([hit_f, *beats_f, n])) > 30:  # quiet stretches still need something happening
        q = [hit_f, *beats_f, n]; d = int(np.argmax(np.diff(q))); beats_f = sorted({*beats_f, (q[d] + q[d + 1]) // 2})
    # opening shot
    pb = project / "cache/base"
    if c["base"]["src"]: base, matte = base_shot.prepare(c["base"]["src"], pb, c["base"]["start"], min(n, hit_f + 56) / FPS, c["base"]["x"], c["base"]["lut"])
    else:
        pick = max([k for k in cards if Path(k["src"]).suffix.lower() in engine.PHOTO] or [None], key=lambda k: (k and k["score"]) or 0)
        if not pick: raise SystemExit("Set base.src: a clip or photo of you to open the video.")
        base, matte = base_shot.backdrop(pick["src"], pb), None; print("No opening shot set: using a blurred photo as background.")
    if c["base"]["src"] and not matte: print("No person found in the opening shot (or no Apple Vision): cards will pass in front.")
    masks = engine.load({"src": str(matte)}, 270, 480, min(n, hit_f + 50), project / "cache") if matte else []
    person = layout.Person([masks[i][..., 0] for i in range(0, len(masks))], tuple(c["head"]) if c["head"] else None)
    x, y = layout.number_spot(person); last = n - 1
    cfg = dict(year=c["year"], frames=n, hit=hit_f, beats=beats_f, speed=[.42, .14], push=dict(frames=12, force=1.1, settle=.18),
               hold=dict(big=[16, 24], small=[12, 19], wall=[20, 46], feature=[26, 46], top=[26, 44]), still=n - 27, match_colour=c["match_colour"], behind_from=2.75, seed=c["seed"], zoom=1.16,
               centre=[round((person.head[0] + person.head[2]) / 2, 3) if person.head else .5, .54], pull=[hit_f + 40, n, .6], people_on_wall=24, font=c["font"], base=str(base), matte=str(matte) if matte else None,
               number=dict(x=round(x, 3), y=round(y, 3), height=.048, height_end=.082, moves=[hit_f + 46, hit_f + 70], shadow=.35 if not person.body else 0))
    rnd = random.Random(c["seed"]); marks = [tuple(b) for b in c["landmarks"]]
    cfg["floating"] = layout.float_cards(cfg, person, marks, rnd); cfg["wall"], cfg["covered"] = layout.build_wall(cfg, person, rnd)
    # with few photos, places may be cropped to the other orientation, and then the cards change less often, instead of repeating images
    hold = cfg["hold"]; strict = [k["crop"] for k in cards]; free = [s if k["who"] else {**{f: dict(x=.5, y=.5, zoom=1) for f in engine.RATIO}, **s} for k, s in zip(cards, strict)]
    for slow, loose in [(s, q) for s in (1, 1.3, 1.7, 2.3, 3.2, 5, 99) for q in (False, True)]:
        cfg["hold"] = {k: [round(v * slow) for v in h] for k, h in hold.items()}
        for k, s in zip(cards, free if loose else strict): k["crop"] = s
        fl, wall, rep = engine.assign(cfg, cards, 1080, 1920)
        if not rep: break
    uses = [k for z in (fl, wall) for q in z for k in q["clips"]]; cnt = Counter(cards[k]["who"] for k in uses)
    write(project / "plan.json", dict(settings=cfg, cards=cards, music=dict(src=song, start=m["start"])))
    print(f"{len(cards)} photos and clips available ({len(people)} with people, {views} different views). Left out: {dict(left) or 'none'}")
    print(f"{len(fl)} floating cards and {len(wall)} on the wall show {len(uses)} images: {cnt[2]} with friends, {cnt[1]} of you, {cnt[0]} of places. Hit at {hit:.2f} s, {len(beats_f)} beats, fully covered at {cfg['covered'] / FPS:.2f} s.")
    print("No image is repeated" + (("; the cards hardly change" if slow == 99 else f"; the cards change {slow} times slower") + " to avoid it. More photos give a livelier video." if slow > 1 else ".") if not rep else f"WARNING: {rep} images repeat. Add about {rep + 10} different photos, in both orientations.")
    if loose: print("Note: the photos are mostly of one orientation, so some places are cropped to the other one.")
    for w in warn[:15]: print("Note:", w)


def _open(project, half=False, frames=None): return engine.Renderer(read(project / "plan.json"), project / "cache", half, frames)


def preview(project, a):
    n = read(project / "plan.json")["settings"]["frames"]; fs = sorted({min(n - 1, max(0, int(v))) for v in a.frames.split(",")}) if a.frames else [round(i * (n - 1) / 19) for i in range(20)]
    R = _open(project, True, fs); cols = min(len(fs), 7); w, h = 270, 480; sh = Image.new("RGB", (cols * w, math.ceil(len(fs) / cols) * h))
    with ThreadPoolExecutor(4) as ex:
        for k, im in enumerate(ex.map(R.frame, fs)): sh.paste(Image.fromarray(im).resize((w, h), Image.LANCZOS), (k % cols * w, k // cols * h))
    f = project / "preview.jpg"; sh.save(f, quality=90); print(f"{f}  frames {fs}")


def part(project, a):
    """One stretch of frames, used by render."""
    i0, i1 = map(int, a.part.split("-")); R = _open(project, a.draft, range(i0, i1 + 1)); W, H = R.W, R.H
    q = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-c:v", "libx264", "-preset", "fast" if a.draft else "slow",
                          "-crf", "23" if a.draft else "14", "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-video_track_timescale", "24000", a.out], stdin=subprocess.PIPE)
    with ThreadPoolExecutor(3) as ex:
        for s in range(i0, i1 + 1, 12):
            for f in ex.map(R.frame, range(s, min(s + 12, i1 + 1))): q.stdin.write(f.tobytes())
    q.stdin.close()
    if q.wait(): raise SystemExit("ffmpeg could not write the video")


def loudness(path, start=0, seconds=None):
    o = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-ss", str(start), *(["-t", str(seconds)] if seconds else []), "-i", str(path), "-vn", "-af", "loudnorm=I=-14:TP=-1:LRA=11:print_format=json", "-f", "null", "-"], capture_output=True, text=True).stderr
    return {k: float(v) for k, v in re.findall(r'"(input_\w+)" : "(-?[\d.]+|-?inf)"', o)}


def render(project, a):
    p = read(project / "plan.json"); n = p["settings"]["frames"]; k = min(a.parts or max(2, min(5, (os.cpu_count() or 4) // 2)), n); sec = n / FPS; out = project / ("recap_draft.mp4" if a.draft else "recap.mp4")
    with tempfile.TemporaryDirectory() as tmp:
        P = [subprocess.Popen([sys.executable, __file__, "part", str(project), "--part", f"{n * q // k}-{n * (q + 1) // k - 1}", "--out", f"{tmp}/{q}.mp4", *(["--draft"] if a.draft else [])]) for q in range(k)]
        if any([q.wait() for q in P]): raise SystemExit("One part failed; the message is above.")
        Path(tmp, "l.txt").write_text("".join(f"file '{q}.mp4'\n" for q in range(k))); cmd = ["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", f"{tmp}/l.txt"]
        m = p["music"]
        if m["src"]:  # plain gain to about -14 LUFS with a limiter: the dynamics of the song stay as they are
            gain = -14 - loudness(m["src"], m["start"], sec).get("input_i", -14); gain = max(-20, min(12, gain)) if math.isfinite(gain) else 0
            cmd += ["-ss", str(m["start"]), "-t", str(sec), "-i", m["src"], "-map", "0:v", "-map", "1:a", "-af", f"volume={gain:.2f}dB,alimiter=limit=0.89:level=false,afade=t=out:st={sec - .25:.3f}:d=0.25", "-c:a", "aac", "-b:a", "256k", "-ar", "48000"]
        subprocess.run([*cmd, "-c:v", "copy", "-t", f"{sec:.4f}", "-movflags", "+faststart", str(out)], check=True)
    print(f"Done: {out}")


def check(project, a):
    f = project / ("recap_draft.mp4" if a.draft else "recap.mp4"); p = read(project / "plan.json"); n = p["settings"]["frames"]
    if not f.exists(): raise SystemExit("Nothing rendered yet.")
    d = json.loads(subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_entries", "stream=codec_type,width,height,pix_fmt,color_space,r_frame_rate,nb_read_frames:format=duration", "-of", "json", str(f)], capture_output=True, text=True).stdout)
    v = next(s for s in d["streams"] if s["codec_type"] == "video"); au = [s for s in d["streams"] if s["codec_type"] == "audio"]
    o = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(f), "-an", "-vf", "blackdetect=d=.1:pix_th=.06,freezedetect=n=.0003:d=1", "-f", "null", "-"], capture_output=True, text=True).stderr; size = (540, 960) if a.draft else (1080, 1920)
    R = [("size", (v["width"], v["height"]) == size, f"{v['width']}x{v['height']}"), ("frames", int(v["nb_read_frames"]) == n, v["nb_read_frames"]), ("colour", v.get("color_space") == "bt709" and v["pix_fmt"] == "yuv420p", f"{v.get('color_space')} {v['pix_fmt']}"),
         ("no black", "black_start" not in o, ""), ("no frozen picture", "freeze_start" not in o, "")]
    if p["music"]["src"]: L = loudness(f); R.append(("sound", bool(au) and -17 < L.get("input_i", -99) < -12 and L.get("input_tp", 9) < 0.5, f"{L.get('input_i')} LUFS, peak {L.get('input_tp')} dBTP"))
    for name, ok, info in R: print("ok   " if ok else "FAIL ", name, info)
    if not all(r[1] for r in R): raise SystemExit(1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); sub = ap.add_subparsers(dest="cmd", required=True); C = {}
    for name, fn in dict(init=init, scan=scan, plan=plan, preview=preview, render=render, check=check, part=part).items():
        s = sub.add_parser(name); s.add_argument("project"); s.set_defaults(fn=fn); C[name] = s
    C["init"].add_argument("--media", nargs="+", required=True); C["init"].add_argument("--base"); C["init"].add_argument("--music"); C["init"].add_argument("--year", type=int, default=2026)
    C["preview"].add_argument("--frames", help="comma separated, for example 0,80,160"); C["render"].add_argument("--parts", type=int)
    for q in ("render", "check", "part"): C[q].add_argument("--draft", action="store_true")
    C["part"].add_argument("--part", required=True); C["part"].add_argument("--out", required=True)
    a = ap.parse_args(); a.fn(Path(a.project).expanduser().resolve(), a)


if __name__ == "__main__":
    main()
