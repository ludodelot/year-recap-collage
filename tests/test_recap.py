"""End-to-end test with invented pictures, a drawn clip and a synthetic song. No real photos in this repository."""
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import engine  # noqa: E402
import layout  # noqa: E402
import library  # noqa: E402
import music  # noqa: E402


def picture(f, k, size):
    r = np.random.default_rng(k); w, h = size; a = np.linspace(0, 1, h)[:, None, None]; c0, c1 = r.integers(40, 230, (2, 3))
    im = Image.fromarray(np.broadcast_to(c0 * (1 - a) + c1 * a, (h, w, 3)).astype(np.uint8)); d = ImageDraw.Draw(im)
    for _ in range(14):
        x, y = r.integers(0, w), r.integers(0, h); s = int(r.integers(w // 12, w // 3)); d.rectangle((x, y, x + s, y + s), fill=tuple(int(v) for v in r.integers(20, 250, 3)))
    im.save(f, quality=92)


def song(f, seconds=16, hit=6.5):
    sr = 22050; t = np.arange(sr * seconds) / sr; x = .05 * np.sin(2 * math.pi * 220 * t)
    for b in np.arange(hit, seconds, .5):
        q = t - b; x += np.where((q >= 0) & (q < .2), .6 * np.exp(-q * 22) * np.sin(2 * math.pi * 70 * q), 0) + np.where(q >= 0, .004 * np.sin(2 * math.pi * 440 * t), 0)
    with wave.open(str(f), "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes((np.clip(x, -1, 1) * 30000).astype(np.int16).tobytes())


def run(*a, ok=True):
    r = subprocess.run([sys.executable, str(ROOT / "scripts/recap.py"), *map(str, a)], capture_output=True, text=True, env={**os.environ, "RECAP_NO_VISION": "1"})  # invented drawings all look alike to Apple Vision
    if ok and r.returncode: raise AssertionError(r.stdout + r.stderr)
    return r


class Full(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(); t = Path(cls.tmp.name); cls.p = t / "project"; m = t / "media"
        for k in range(130):
            d = m / f"trip {k % 6}"; d.mkdir(parents=True, exist_ok=True); picture(d / f"photo_{k}.jpg", k, [(1600, 1066), (900, 1350), (1600, 1200)][k % 3])
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=3", "-pix_fmt", "yuv420p", str(m / "trip 1/clip.mp4")], check=True)
        song(t / "song.wav"); cls.media = {f: f.stat().st_mtime_ns for f in m.rglob("*.*")}
        run("init", cls.p, "--media", m, "--music", t / "song.wav", "--year", "2030"); cls.scan = run("scan", cls.p).stdout
        cat = json.loads((cls.p / "catalog.json").read_text())["items"]; cls.ids = sorted(i["id"] for i in cat)
        (cls.p / "choices.json").write_text(json.dumps(dict(friends=cls.ids[:24], me=cls.ids[24:36], scenery=cls.ids[36:], skip=cls.ids[-2:]))); cls.out = run("plan", cls.p).stdout
        cls.plan = json.loads((cls.p / "plan.json").read_text())

    @classmethod
    def tearDownClass(cls): cls.tmp.cleanup()

    def test_scan(self):
        self.assertEqual(len(self.ids), 131); self.assertEqual(len(set(self.ids)), 131); self.assertTrue(list((self.p / "sheets").glob("*.jpg")))

    def test_hit_follows_the_song(self): self.assertAlmostEqual(self.plan["settings"]["hit"] / 24, 6.5, delta=.15)

    def test_nothing_repeats(self):
        fl, wall, rep = engine.assign(self.plan["settings"], self.plan["cards"], 1080, 1920); used = [k for z in (fl, wall) for c in z for k in c["clips"]]
        self.assertEqual(rep, 0, self.out); self.assertEqual(len(used), len(set(used))); views = [self.plan["cards"][k]["view"] for k in used]; self.assertEqual(len(views), len(set(views)))
        self.assertTrue(any(self.plan["cards"][k]["who"] == 2 for c in fl for k in c["clips"]), "no friends before the hit")
        self.assertFalse({self.plan["cards"][k]["id"] for k in used} & set(self.ids[-2:]), "a skipped photo was used")

    def test_wall_covers_everything(self):
        s = self.plan["settings"]; g = np.zeros((192, 108), bool)
        for c in s["wall"]:
            if c["at"] <= s["covered"]: x, y, w, h = c["r"]; g[max(0, math.floor(y * 192 + .5)):max(0, math.ceil((y + h) * 192 - .5) + 1), max(0, math.floor(x * 108 + .5)):max(0, math.ceil((x + w) * 108 - .5) + 1)] = True
        self.assertTrue(g.all()); self.assertLess(s["covered"] - s["hit"], 56)

    def test_render_and_originals(self):
        f = run("preview", self.p, "--frames", "0,100,200,300"); self.assertTrue((self.p / "preview.jpg").exists(), f.stdout); run("render", self.p, "--draft"); c = run("check", self.p, "--draft"); self.assertNotIn("FAIL", c.stdout)
        for f, t in self.media.items(): self.assertEqual(f.stat().st_mtime_ns, t, f"{f.name} was modified")


class Parts(unittest.TestCase):
    def test_faces_always_fit(self):
        r = np.random.default_rng(3)
        for _ in range(300):
            w, h = [(1600, 1066), (1066, 1600), (1600, 1200)][r.integers(3)]; faces = []
            for _ in range(r.integers(1, 6)): x, y, s = r.uniform(.05, .85), r.uniform(.1, .7), r.uniform(.04, .14); faces.append([x, y, x + s, y + s])
            for f, c in library.crops(dict(w=w, h=h, faces=faces, kind="photo")).items():
                q = engine.RATIO[f]; fw = min(w, h / q) / c["zoom"]; x0, y0 = (w - fw) * c["x"], (h - fw * q) * c["y"]
                for a in faces: self.assertTrue(x0 - 2 <= a[0] * w and a[2] * w <= x0 + fw + 2 and y0 - 2 <= a[1] * h and a[3] * h <= y0 + fw * q + 2, (f, c, faces))

    def test_unlisted_faces_stay_out(self):
        import recap
        base = dict(kind="photo", w=1600, h=1200, src="a.jpg", t=0, view=1, moment="m1", trip="x", colour=.3, bright=.5, score=0, checked=True); face = [[.4, .3, .5, .45]]
        cards, left, _ = recap.choose([dict(base, id=1, faces=face), dict(base, id=2, faces=[]), dict(base, id=3, faces=face), dict(base, id=4, faces=[], utility=True)], dict(friends=[3]))
        self.assertEqual([c["id"] for c in cards], [2, 3]); self.assertEqual(sum(left.values()), 2)

    def test_without_face_search_only_listed_photos_are_used(self):
        import recap
        base = dict(kind="photo", w=1600, h=1200, src="a.jpg", t=0, view=1, moment="m1", trip="x", colour=.3, bright=.5, score=0, faces=[], checked=False)
        cards, left, _ = recap.choose([dict(base, id=1), dict(base, id=2), dict(base, id=3)], dict(friends=[3], scenery=[2])); self.assertEqual([c["id"] for c in cards], [2, 3]); self.assertEqual(sum(left.values()), 1)

    def test_photos_without_date_are_separate_moments(self):
        v = np.eye(3).tolist(); items = [dict(id=k, src=str(k), date="2030-01-01T10:00:00", dated=k > 1, folder="", print=v[k]) for k in range(3)]; library.group(items); self.assertEqual(len({i["moment"] for i in items}), 3)

    def test_same_moment_groups(self):
        v = np.eye(2).tolist(); items = [dict(id=k, src=str(k), date=f"2030-01-01T10:0{k}:00", dated=True, folder="", print=v[k]) for k in range(2)]; library.group(items); self.assertEqual(len({i["moment"] for i in items}), 1)

    def test_silent_beats(self): h, b = music.steady(6.5, 14); self.assertTrue(len(b) > 8 and b[0] > h)

    def test_person_zones(self):
        m = np.zeros((480, 270), np.uint8); m[150:220, 110:160] = 255; m[220:, 60:210] = 255; p = layout.Person([m]); self.assertLess(abs(p.head[3] - 220 / 480), .05); x, y = layout.number_spot(p); self.assertLess(abs(x - .5), .05); self.assertGreater(y, p.head[3])


class Repository(unittest.TestCase):
    def test_no_media_and_no_personal_paths(self):
        names = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.split("\n"); media = engine.PHOTO | engine.VIDEO | {".cube", ".mp3", ".m4a", ".wav"}
        for n in filter(None, names):
            self.assertNotIn(Path(n).suffix.lower(), media, n)
            if (ROOT / n).exists(): self.assertIsNone(re.search(r"/(Users|home)/[a-z]|/Volumes/[A-Z]", (ROOT / n).read_text(errors="ignore")) if not n.startswith("tests/") else None, n)

    def test_skill_header(self):
        s = (ROOT / "SKILL.md").read_text(); self.assertTrue(s.startswith("---\nname: year-recap-collage\ndescription: "))
        for r in re.findall(r"\]\(((?:references|scripts)/[^)#]+)\)", s + (ROOT / "README.md").read_text()): self.assertTrue((ROOT / r).exists(), r)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1"); unittest.main()
