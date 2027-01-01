"""Builds the layout: where each card floats, and the wall of cards that ends up covering everything.

Everything is measured in units of screen width for floating cards and 0..1 of the screen for the wall.
"""
import math
import random

import numpy as np

import engine
from engine import RATIO, card_rect, floating_cards, on_screen, visible, wall_scale

W, H = 1080, 1920
N = 48  # cells per side of the grid used to measure empty space


def box(r): return r[0] / W, r[1] / H, (r[0] + r[2]) / W, (r[1] + r[3]) / H
def overlap(a, b): return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
def area(a): return (a[2] - a[0]) * (a[3] - a[1])
def grow(b, c, z): return tuple(c[i % 2] + (v - c[i % 2]) * z for i, v in enumerate(b))
def cells(b): return tuple(slice(max(0, round(b[i] * N)), max(0, min(N, round(b[i + 2] * N)))) for i in (1, 0))


class Person:
    """Where the person is in the base shot. Works without a person too."""
    def __init__(s, matte, head=None):
        s.grids = []; s.head = head; s.body = None
        for m in matte:
            g = np.asarray(engine.Image.fromarray(m).resize((N, N), engine.Image.BOX), np.float32) / 255; s.grids.append(g)
        if not s.grids or s.grids[0].mean() < .01: s.grids = []; return
        m = np.mean(s.grids, 0) > .4; rows = np.where(m.any(1))[0]; top, wide = rows[0], m.sum(1)
        if head is None:  # the head ends where the silhouette suddenly widens (shoulders)
            ref = max(1, np.median(wide[top + 1:top + 5])); end = next((y for y in range(top + 3, N) if wide[y] > 1.55 * ref), top + 8)
            end = min(max(end, top + 3), top + 12); cols = np.where(m[top:end].any(0))[0]
            s.head = (cols[0] / N - .01, top / N - .01, (cols[-1] + 1) / N + .01, end / N)
        below = m[round(s.head[3] * N):]; cols = np.where(below.any(0))[0]
        if len(cols): s.body = (cols[0] / N, s.head[3], (cols[-1] + 1) / N, (rows[-1] + 1) / N)

    def covers(s, b, i, centre, z):
        """Area of the person under box b on frame i, as a share of the screen."""
        if not s.grids: return 0.0
        return float(s.grids[min(i, len(s.grids) - 1)][cells(grow(b, centre, 1 / z))].sum()) / N ** 2 * z * z


def number_spot(person):
    """The year goes on the person's back, or in the lower middle when nobody is there."""
    if not person.body: return .5, .64
    h, b = person.head, person.body; m = np.mean(person.grids, 0) > .4; y = min(h[3] + .32 * (b[3] - h[3]), .8); r = np.where(m[min(N - 1, round(y * N))])[0]
    return (float(np.clip((r[0] + r[-1] + 1) / 2 / N, .3, .7)) if len(r) else (h[0] + h[2]) / 2), y


def float_cards(cfg, person, landmarks, rnd):
    """Each card is born where it fills the most empty space, without covering the head, the year or a landmark."""
    go = engine.Travel(cfg); c = cfg["centre"]; c0 = (c[0] * W, c[1] * H); nu = cfg["number"]; hit = cfg["hit"]; total = cfg["frames"]
    zoom = lambda i: 1 + (cfg["zoom"] - 1) * go[i] / go[total - 1]; late = .75 * hit; F = list(range(0, hit, 6)); rows, alive = [], []
    num = (nu["x"] - .125, nu["y"] - nu["height"] * .9, nu["x"] + .125, nu["y"] + nu["height"] * .9); head = person.head; marks = landmarks
    fixed = lambda b, i, lim: any(overlap(b, grow(p, c, zoom(i))) > lim * area(p) for p in marks)
    onhead = lambda b, i: head and overlap(b, grow(head, c, zoom(i))) > .01 * area(head)
    full = {i: np.zeros((N, N), np.float32) for i in F}; worth = {}
    for i in F:  # space that cannot hold cards does not count as empty
        v = np.ones((N, N), np.float32)
        if person.grids: v -= .85 * (person.grids[min(i, len(person.grids) - 1)] > .4)
        for p in [*marks, *([head] if head else []), num]: v[cells(grow(p, c, zoom(i)))] = 0
        worth[i] = v
    births = [0] * 7 + [1, 2, 2, 3, 3, 4, 5, 5, 6, 7, 8, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 20, 22, 24] + list(range(26, hit - 5, 2))
    for born in births:
        best = None
        for _ in range(450):
            f = rnd.choices("vhc", (.3, .3, .4))[0]; d = rnd.uniform(1.4, 3.9); w = 1.12 / d * rnd.uniform(.7, 1.35) * {"v": .66, "h": 1, "c": .9}[f]; h = w * W * RATIO[f] / H
            x, y = rnd.uniform(-.3 * w, 1 - .7 * w), rnd.uniform(-.3 * h, 1 - .7 * h); row = [born, round(x, 4), round(y * H / W, 4), round(w, 4), round(d, 2), f, 0, None]
            t = floating_cards(cfg, W, H, go, [row])[0]; seen = {}; gain = 0.0; bad = False; under = 0.0
            for i in F:
                if i < born: continue
                r = card_rect(t, i, go, c0)
                if not r: break
                b = box(r); a = area(b); inside = overlap(b, (0, 0, 1, 1)) / a
                if inside < .02: break
                cov = person.covers(b, i, c, zoom(i)); under = max(under, cov / a)
                bad = (inside * a > .108 or (inside > .6 and b[2] - b[0] > .56) or (i <= born + 24 and inside < .62) or fixed(b, i, .05)
                       or (not t["far"] and (onhead(b, i) or overlap(b, grow(num, c, zoom(i))) > 0 or cov > (.05 if i < late else .12))) or (t["far"] and cov > .42 * a))
                crowd = 0 if bad else sum(overlap(b, v[i]) for v in alive if i in v) / a
                if bad or crowd > .26: bad = True; break
                s = cells(b); gain += float((worth[i][s] * (full[i][s] == 0)).sum()) / N ** 2 - .6 * crowd * a; seen[i] = b
            if bad or not seen: continue
            p = gain / max(len(seen), 5) * rnd.uniform(.85, 1)
            if best is None or p > best[0]: row[6] = int(t["far"] and under > .10); best = (p, row, seen)
        if best and best[0] > .003:
            rows.append(best[1]); alive.append(best[2])
            for i, b in best[2].items(): full[i][cells(b)] += 1
    turn = 0  # the ones that are whole and large show the person: two out of three with friends
    for row, t in zip(rows, floating_cards(cfg, W, H, go, rows)):
        r = [card_rect(t, i, go, c0) for i in range(row[0], min(hit, row[0] + 30), 5)]
        if not row[6] and all(r) and min(visible(q, W, H) for q in r) > .72 and min(q[2] for q in r) / W > (.15 if row[5] == "v" else .2):
            row[7] = 1 if turn % 4 == 3 else 2; turn += 1
    relays = []
    for born in range(60, hit - 10, 12):  # the first friends drift out of the screen: new ones keep arriving until the hit
        best = None; span = range(born, min(born + 46, hit + 18), 5); others = [(t, r[7] == 2) for r, t in zip(rows + relays, floating_cards(cfg, W, H, go, rows + relays))]
        for _ in range(4000):
            f = rnd.choices("vhc", (.3, .25, .45))[0]; d = rnd.uniform(1.7, 2.7); w = rnd.uniform(.26, .36) * {"v": .85, "h": 1.15, "c": 1}[f]; h = w * W * RATIO[f] / H
            x, y = rnd.uniform(.01, .99 - w), rnd.uniform(.01, max(.02, .97 - h)); row = [born, round(x, 4), round(y * H / W, 4), round(w, 4), round(d, 2), f, 0, 2]
            t = floating_cards(cfg, W, H, go, [row])[0]; steps = 0.0; bad = False
            for i in span:
                r = card_rect(t, i, go, c0)
                if r is None or min(r[0], r[1]) < -.04 * r[2] or r[0] + r[2] > W + .04 * r[2] or r[1] + r[3] > H + .15 * r[3]: bad = True; break
                b = box(r)
                if fixed(b, i, .03) or onhead(b, i) or overlap(b, grow(num, c, zoom(i))) > 0 or person.covers(b, i, c, zoom(i)) > .10 * area(b): bad = True; break
                for o, friends in others:
                    front = o["d"] + go[o["ref"]] < t["d"] + go[t["ref"]]
                    if i < o["i0"] or not (friends or front) or not (k := card_rect(o, i, go, c0)) or visible(k, W, H) < .05: continue
                    u = overlap(b, box(k)); bad |= front and u > .05 * area(b); steps += u / area(b) if friends and visible(k, W, H) > .85 else 0
                if bad: break
            if bad: continue
            p = area(b) ** .5 - .5 * steps / len(span)
            if best is None or p > best[0]: best = (p, row)
        if best: relays.append(best[1])
    return rows + relays


def tree(k, rnd):
    """Random mosaic of k photos without cropping any: (height/width, list of slots in a width of 1)."""
    if k == 1: f = "c" if rnd.random() < .52 else rnd.choice("vh"); return RATIO[f], [(0, 0, 1, RATIO[f], f)]
    a = rnd.randint(1, k - 1) if k < 4 else rnd.randint(max(1, k // 4), k - max(1, k // 4)); (r1, l1), (r2, l2) = tree(a, rnd), tree(k - a, rnd)
    side = 1 / (1 / r1 + 1 / r2)
    if rnd.random() < (.8 if min(r1, r2) > .9 else .2 if max(r1, r2) < .7 else .5):
        w = side / r1; v = 1 - w; return side, [(x * w, y * w, a * w, b * w, f) for x, y, a, b, f in l1] + [(w + x * v, y * v, a * v, b * v, f) for x, y, a, b, f in l2]
    return r1 + r2, l1 + [(x, r1 + y, a, b, f) for x, y, a, b, f in l2]


def mosaic(w0, h0, size, rnd):
    """Fill (0..w0, 0..h0) with slots that have exactly the shape of a photo (off by less than about 1 %)."""
    best = None
    def split(r, k):
        if k == 1: return [r]
        x, y, w, h = r; a = rnd.randint(1, k - 1); q = min(max(a / k, .25), .75) * rnd.uniform(.9, 1.1)
        if w > h * rnd.uniform(.75, 1.3): return split((x, y, w * q, h), a) + split((x + w * q, y, w * (1 - q), h), k - a)
        return split((x, y, w, h * q), a) + split((x, y + h * q, w, h * (1 - q)), k - a)
    for _ in range(4):
        for _ in range(500):
            blocks = split((0, 0, w0, h0), 9)
            if all(.45 < h / w < 2.1 and w * h > 4.2 * size for _, _, w, h in blocks): break
        out, bad = [], 0
        for x, y, w, h in blocks:
            m = None; k0 = w * h / size
            for tries in range(20000):
                if tries >= 5000 and m: break
                r, slots = tree(max(4, round(k0 * rnd.uniform(.75, 1.25))), rnd); err = abs(math.log(r * w / h))
                if err > .05: continue
                t = [math.log(a * b * w * w / size) for _, _, a, b, _ in slots]
                s = max(0, err - .008) * 400 + sum(max(0, -v - .75) ** 2 * 14 + max(0, v - 1.1) ** 2 * 6 for v in t) + .6 * abs(np.std(t) - .5) * len(t)
                if m is None or s < m[0]: m = (s, slots, h / (r * w))
            bad += m[0]; out += [(x + a * w, y + b * w * m[2], c * w, e * w * m[2], f) for a, b, c, e, f in m[1]]
        if best is None or bad < best[0]: best = (bad, out)
    return best[1]


def build_wall(cfg, person, rnd, people=True):
    """Cards land from the hit on, from the outside towards the person. Then large cards with friends fall on top. Returns (wall, covered frame)."""
    hit, total = cfg["hit"], cfg["frames"]; G = [hit, *cfg["beats"]]; zf = cfg["pull"][2]; o = (1 - 1 / zf) / 2 - .004; g = 1 / zf + .008; nu = cfg["number"]
    M = [dict(r=[x / W + o, y / H + o, w / W, h / H], shape=f, who=0) for x, y, w, h, f in mosaic(W * g, H * g, W * H / 22, rnd)]
    edges = lambda c: (c["r"][0], c["r"][1], c["r"][0] + c["r"][2], c["r"][1] + c["r"][3]); world = lambda q, z: grow(q, (.5, .5), 1 / z); end = lambda q: grow(q, (.5, .5), zf)
    h = person.head or (.4, .4, .6, .6); cx, cy = (h[0] + h[2]) / 2, (h[1] + h[3]) / 2 + .08
    first = sorted((c for c in M if overlap(edges(c), (0, 0, 1, 1)) > 0), key=lambda c: -(math.hypot((c["r"][0] + c["r"][2] / 2 - cx) * W, (c["r"][1] + c["r"][3] / 2 - cy) * H) / H + rnd.uniform(-.07, .07)))
    falls = [hit] * 5 + [hit + 2, hit + 2, hit + 4, hit + 4, hit + 6, hit + 8]
    for j, b in enumerate(G[1:], 1): falls += [q for q in (b, b, b + 2, b + 2, b + 4) if j + 1 >= len(G) or q < G[j + 1]]
    while len(falls) < len(first) or falls[len(first) - 1] > hit + 52: falls = sorted(falls + [hit + 12 + 4 * (len(falls) % 10)])  # slow songs still cover everything in about two seconds
    for c in M: c["at"] = hit + 38
    for c, i in zip(first, falls): c["at"] = i
    covered = falls[len(first) - 1]; year = (.25, .44, .75, .56); num = (nu["x"] - .14, nu["y"] - nu["height"], nu["x"] + .14, nu["y"] + nu["height"]); top = []
    between = [(a + b) // 2 for a, b in zip(G, G[1:]) if b - a >= 8]; times = []
    for i in sorted({*G, *between}):
        if covered + 4 < i <= total - 17 and (not times or i - times[-1] >= 4): times.append(i)
    for i in times:  # large ones fall on top while the camera pulls back
        best = None; z = wall_scale(cfg, i)
        for _ in range(4000):
            f = rnd.choices("vhc", (.3, .15, .55))[0]; w = rnd.uniform(*{"v": (.29, .37), "h": (.46, .56), "c": (.42, .54)}[f]); t = w * W * RATIO[f] / H
            x, y = rnd.uniform(.015, .985 - w), rnd.uniform(.012, .988 - t); b = (x, y, x + w, y + t); q = world(b, z)
            if overlap(b, year) > 0 or overlap(end(q), year) > 0 or any(overlap(q, a) > 0 for a in top): continue
            p = -min(min([math.hypot((q[0] + q[2] - a[0] - a[2]) * W, (q[1] + q[3] - a[1] - a[3]) * H) / 2 / H for a in top] or [1]), .5) + rnd.uniform(0, .06)
            if best is None or p < best[0]: best = (p, q, f)
        if best: q = best[1]; top.append(q); M.append(dict(r=[q[0], q[1], q[2] - q[0], q[3] - q[1]], shape=best[2], who=1 if len(top) % 5 == 0 else 2, at=i, top=True))
    low = [c for c in M if not c.get("top")]; dist = lambda c, a: math.hypot((c["r"][0] + c["r"][2] / 2 - a["r"][0] - a["r"][2] / 2) * W, (c["r"][1] + c["r"][3] / 2 - a["r"][1] - a["r"][3] / 2) * H) / H
    lib = [c for c in low if overlap(edges(c), world(year, zf)) < .05 * area(edges(c)) and overlap(edges(c), num) == 0 and all(overlap(edges(c), a) < .02 * area(edges(c)) for a in top)]
    lib.sort(key=lambda c: -c["r"][2] * c["r"][3] * {"c": 1.9, "v": 1.2, "h": 1}[c["shape"]]); feature = []
    for c in lib:
        if len(feature) < round(len(M) * .6) and all(dist(c, a) > .07 for a in feature): c["who"] = 1 if len(feature) % 5 == 4 and c["shape"] != "c" else 2; feature.append(c)
    early = [c for c in low if c not in feature and min(edges(c)[:2]) >= .01 and max(edges(c)[2:]) <= .99 and overlap(edges(c), num) < .03 * area(edges(c)) and overlap(edges(c), year) < .1 * area(edges(c))]; rnd.shuffle(early); pr = []
    for c in sorted(early, key=lambda c: c["shape"] != "v"):  # faces show until another card covers them or the year arrives
        if len(pr) < 16 and all(dist(c, a) > .13 for a in pr + feature):
            hidden = [m["at"] for m in M if m.get("top") and overlap(edges(c), edges(m)) > .02 * area(edges(c))] + [i for i in range(hit + 40, total) if overlap(grow(edges(c), (.5, .5), wall_scale(cfg, i)), year) > 0][:1]
            if not hidden or min(hidden) - c["at"] > 13: c["who"] = 1 if len(pr) % 4 == 3 and c["shape"] != "c" else 2; c["until"] = min(hidden or [total]); pr.append(c)
    for c in M: c["r"] = [round(v, 5) for v in c["r"]]
    return M, covered
