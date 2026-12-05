# Christmas cards 2026-12-05: three seeded designs on the A5 template (../xmas-cards-20261115/a5.py), fronts + backs
# as A5-sheet SVGs (svg mm, one layer per pen colour) for vellum (Penpot, where the user edits) and plot_a5.py.
# Colours never touch (clear by GAP), Posca for the bold bits. Greetings in Hershey script (accents drawn).
# .venv/bin/python notebooks/xmas-cards-20261205/cards.py [design-seed ...]  -> out/<name>.svg + out/<name>-back.svg
import json
import math
import random
import sys
import tomllib
from pathlib import Path

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'xmas-cards-20261115'))
import a5  # noqa: E402

CW, CH, SAFE = a5.CW, a5.CH, a5.SAFE
OUT = HERE / 'out'
GAP = 0.8                                   # between two colours, past both half widths
BRANDS = {'mic-03': 'Micron', 'std-perm': 'Lumocolor', 'stb-88': 'Stabilo', 'pc-1mr': 'Posca'}
WIDTH = {'Micron': 0.25, 'Lumocolor': 0.37, 'Stabilo': 0.4, 'Posca': 0.7}


def palette():
    '''hex -> (label, line width) and (brand, colour) -> hex, from limn's pen library; a hex two pens share
    is labelled by both ("Micron/Lumocolor green")'''
    pens = tomllib.loads((HERE.parents[1] / 'plot' / 'profiles' / 'pens.toml').read_text())
    brands, by = {}, {}
    for key, brand in BRANDS.items():
        for name, hx in pens[key]['colors'].items():
            hx = hx.lower()
            brands.setdefault(hx, ([], name))[0].append(brand)
            by[(brand, name)] = hx
    pal = {hx: (f"{'/'.join(b)} {name}", max(WIDTH[x] for x in b)) for hx, (b, name) in brands.items()}
    return pal, by


PALETTE, BY = palette()


def pen(label):
    '''"Micron green" -> its hex'''
    brand, name = label.split(' ', 1)
    return BY[(brand, name)]


def width(c):
    return PALETTE.get(c, ('', 0.25))[1]


# ---- geometry helpers (card mm, y up) ----

class Ink(dict):
    '''colour -> polylines'''
    def add(self, c, lines):
        self.setdefault(c, []).extend([list(l) for l in lines if len(l) > 1])

    def area(self, c, extra=0.0):
        '''what colour c covers, grown by half its width + extra'''
        ls = [LineString(l) for l in self.get(c, [])]
        return unary_union([l.buffer(width(c) / 2 + extra) for l in ls]) if ls else Polygon()

    def clear(self, c, of):
        '''clip colour c's lines out of the other colours' areas (`of`), keeping GAP'''
        avoid = unary_union([self.area(o, GAP + width(c) / 2) for o in of if o != c])
        self[c] = clip(self.get(c, []), avoid)


def clip(lines, avoid, keep=0.4):
    out = []
    for l in lines:
        g = LineString(l)
        g = g.difference(avoid) if not avoid.is_empty else g
        for part in getattr(g, 'geoms', [g]):
            if part.length > keep:
                out.append(list(part.coords))
    return out


def inside(lines, area, keep=0.4):
    out = []
    for l in lines:
        g = LineString(l).intersection(area)
        for part in getattr(g, 'geoms', [g]):
            if part.geom_type == 'LineString' and part.length > keep:
                out.append(list(part.coords))
    return out


def ring(cx, cy, r, n=None):
    n = n or max(12, int(2 * math.pi * r / 0.5))
    return [(cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n)) for k in range(n + 1)]


def star_pts(cx, cy, r, points=5, inner=0.45, a=math.pi / 2):
    out = []
    for k in range(2 * points + 1):
        rr = r if k % 2 == 0 else r * inner
        t = a + math.pi * k / points
        out.append((cx + rr * math.cos(t), cy + rr * math.sin(t)))
    return out


def outline(geom):
    polys = getattr(geom, 'geoms', [geom])
    return [list(p.exterior.coords) for p in polys if not p.is_empty]


def hatch(poly, step, angle):
    '''parallel lines across a polygon'''
    x0, y0, x1, y1 = poly.bounds
    c, s = math.cos(angle), math.sin(angle)
    r = math.hypot(x1 - x0, y1 - y0)
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    lines = []
    for i in range(int(2 * r / step) + 1):
        d = -r + i * step
        p = (mx - s * d, my + c * d)
        lines.append([(p[0] - c * r, p[1] - s * r), (p[0] + c * r, p[1] + s * r)])
    return inside(lines, poly)


def snow(rng, n, box, avoid, spacing):
    '''little stars and dots in box (u0, v0, u1, v1), off `avoid`'''
    out, tries, pts = [], 0, []
    while len(pts) < n and tries < 4000:
        tries += 1
        p = (rng.uniform(box[0], box[2]), rng.uniform(box[1], box[3]))
        if avoid.distance(Point(p)) < 2.0 or any(math.dist(p, q) < spacing for q in pts):
            continue
        pts.append(p)
        if rng.random() < 0.55:                 # a fleck: a short open dash (the slicer drops tiny closed rings)
            a = rng.uniform(0, math.pi)
            out.append([(p[0] - 0.25 * math.cos(a), p[1] - 0.25 * math.sin(a)), (p[0] + 0.25 * math.cos(a), p[1] + 0.25 * math.sin(a))])
        else:                                   # a little star: 6 spokes, apart at the middle (touching = merged, dropped)
            r, a = rng.uniform(0.9, 1.5), rng.uniform(0, math.pi)
            for k in range(6):
                t = a + k * math.pi / 3
                out.append([(p[0] + 0.35 * math.cos(t), p[1] + 0.35 * math.sin(t)), (p[0] + r * math.cos(t), p[1] + r * math.sin(t))])
    return out


# ---- words: Hershey with French accents drawn over the plain letters ----

ACCENTS = {'ë': ('e', 'trema'), 'ê': ('e', 'circ'), 'é': ('e', 'acute'), 'è': ('e', 'grave'), 'ï': ('i', 'trema')}


def words(s, cap, x, y, font='scriptc', center=True):
    '''-> strokes, (u0, v0, u1, v1)'''
    s = s.replace('œ', 'oe')
    plain = ''.join(ACCENTS.get(ch, (ch,))[0] for ch in s)
    st, w, dx = a5.hershey(font, plain, cap, x, y, center)
    for i, ch in enumerate(s):
        if ch not in ACCENTS:
            continue
        w0 = a5.hershey(font, plain[:i], cap, 0, 0, False)[1] if i else 0
        w1 = a5.hershey(font, plain[:i + 1], cap, 0, 0, False)[1]
        ex = dx + (w0 + w1) / 2 + (0.05 * cap if font.startswith('script') else 0)
        h, k = y + (0.62 if ACCENTS[ch][1] == 'trema' else 0.7) * cap, 0.11 * cap
        kind = ACCENTS[ch][1]
        if kind == 'trema':
            st += [[(ex + d - 0.03 * cap, h + 0.02 * cap), (ex + d + 0.03 * cap, h + 0.07 * cap)] for d in (-k, k)]
        elif kind == 'circ':
            st.append([(ex - k, h), (ex, h + k), (ex + k, h)])
        else:
            sgn = 1 if kind == 'acute' else -1
            st.append([(ex - sgn * 0.04 * cap, h), (ex + sgn * 0.08 * cap, h + 0.14 * cap)])
    st = [dot(q) for q in st]
    xs = [p[0] for q in st for p in q]
    ys = [p[1] for q in st for p in q]
    return st, (min(xs), min(ys), max(xs), max(ys))


def dot(q, small=0.9):
    '''a tiny closed bit (an i's dot in Hershey script) as a short dash: the slicer drops tiny closed shapes'''
    xs, ys = [p[0] for p in q], [p[1] for p in q]
    if max(xs) - min(xs) < small and max(ys) - min(ys) < small and len(q) > 2:
        cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
        return [(cx - 0.2, cy - 0.1), (cx + 0.2, cy + 0.1)]
    return q


def box_area(b, grow):
    return Polygon([(b[0] - grow, b[1] - grow), (b[2] + grow, b[1] - grow), (b[2] + grow, b[3] + grow), (b[0] - grow, b[3] + grow)])


# ---- A: forest (little firs on a snowy ground, a gold star, baubles, snowfall) ----

def fir(rng, x, base, h, style):
    '''-> (lines, silhouette polygon)'''
    w = h * rng.uniform(0.48, 0.62)
    if style == 'zigzag':                       # one continuous line, left-right up to the apex
        n = max(7, int(h / 2.6))
        pts = [(x - w / 2, base)]
        for i in range(1, n + 1):
            t = i / n
            pts.append((x + (1 if i % 2 else -1) * w / 2 * (1 - t) ** 1.05, base + h * t))
        pts[-1] = (x, base + h)
        sil = Polygon([(x - w / 2, base), (x + w / 2, base), (x, base + h)])
        return [pts], sil
    tiers = rng.randint(3, 4) if h > 22 else 2 if h < 16 else 3
    polys, bottoms = [], []
    for i in range(tiers):
        t0 = i / (tiers + 0.6)
        yb = base + h * t0
        top = base + h if i == tiers - 1 else base + h * (t0 + 1.6 / (tiers + 0.6))
        wi = w * (1 - 0.8 * t0) / 2
        droop = 0.9 + 0.15 * h / 10
        bottom = [(x - wi + 2 * wi * k / 16, yb + droop * (1 - math.sin(math.pi * k / 16)) * 0.6) for k in range(17)]
        polys.append(Polygon(bottom + [(x, top)]))
        bottoms.append(bottom)
    sil = unary_union(polys)
    lines = outline(sil)
    if style == 'tiers':                        # tier edges where they show over the tier below
        for i in range(1, tiers):
            lines += inside([bottoms[i]], polys[i - 1].buffer(-0.05))
    else:                                       # 'hatch': each tier hatched, tier edges drawn
        a = rng.choice([1, -1]) * rng.uniform(0.5, 0.75)
        for i, p in enumerate(polys):
            above = unary_union(polys[i + 1:]) if i + 1 < tiers else Polygon()
            lines += clip(hatch(p.buffer(-0.5), 1.5, a), above.buffer(0.5))
            if i:
                lines += inside([bottoms[i]], polys[i - 1].buffer(-0.05))
    return lines, sil


def forest(seed, mode='soft'):
    rng = random.Random(seed)
    dark = mode == 'dark'
    green = pen(rng.choice(['Micron green', 'Stabilo green']))
    brown, gold, red = pen('Micron brown'), pen('Posca gold'), pen('Micron red')
    sky = pen(rng.choice(['Stabilo blue', 'Stabilo turquoise']))
    black, flake = pen('Micron black'), sky
    if dark:                                    # on the night sky: Posca; trunks + low snow stay on the white snow
        green, red, black, flake = pen('Posca metallic teal'), pen('Posca silver'), pen('Posca white'), pen('Posca white')
    ink = Ink()
    ph = rng.uniform(0, 6.3)
    ground = lambda u: 20 + 1.3 * math.sin(u * 2 * math.pi / 70 + ph)
    n = rng.randint(5, 7)
    xs = sorted(SAFE + 6 + (CW - 2 * SAFE - 12) * (i + rng.uniform(-0.25, 0.25)) / (n - 1) for i in range(n))
    hero = rng.randrange(1, n - 1)
    trees = []
    for i, x in enumerate(xs):
        h = rng.uniform(40, 46) if i == hero else rng.uniform(15, 32) * (1.0 - 0.25 * abs(i - hero) / n)
        trees.append((x, h, rng.choice(['tiers', 'tiers', 'zigzag', 'hatch']), i == hero))
    occl = Polygon()                            # front to back: short trees in front hide the tall ones behind
    greens, trunks, sils = [], [], []
    for x, h, style, is_hero in sorted(trees, key=lambda t: t[1]):
        base = ground(x) + 3.2
        lines, sil = fir(rng, x, base, h, style)
        greens += clip(lines, occl.buffer(0.6))
        tw = 1.2 + h / 40
        trunk = [(x - tw, ground(x) - 0.4), (x - tw, base - 0.2), (x + tw, base - 0.2), (x + tw, ground(x) - 0.4)]
        trunks += clip([trunk[:2], trunk[2:]], occl.buffer(0.6))
        sils.append((sil, style))
        occl = occl.union(sil).union(Polygon(trunk + [(x - tw, ground(x) - 0.4)]))
        if is_hero:
            top = (x, base + h + 1.2 + 5)
    ink.add(green, greens)
    ink.add(brown, trunks)
    st = Polygon(star_pts(*top, 5.0))           # the star: two outlines, a gap between for the Posca's width
    ink.add(gold, [list(st.exterior.coords), list(st.buffer(-1.3, join_style=2).exterior.coords)])
    baubles = []                                # baubles on the larger trees, the green cut round them
    for sil, style in sils:
        if sil.area < 120 or style == 'zigzag' or rng.random() < 0.3:
            continue
        for _ in range(rng.randint(2, 4)):
            for _ in range(40):
                b = sil.bounds
                p = Point(rng.uniform(b[0], b[2]), rng.uniform(b[1], b[3] - 4))
                if sil.buffer(-1.6).contains(p) and all(p.distance(q) > 4.5 for q, _ in baubles):
                    baubles.append((p, rng.choice([red, gold])))
                    break
    for p, c in baubles:
        ink.add(c, [ring(p.x, p.y, 0.9 if c == gold else 1.1)] + ([ring(p.x, p.y, 0.45)] if c == red and not dark else []))
    text, tb = words('Meilleurs vœux', 9.0, CW / 2, 106)
    ink.add(black, text)
    yr, yb = words('2026', 4.5 if dark else 3.2, CW / 2, 97 if dark else 98, 'futural')
    ink.add(gold if dark else sky, yr)
    if not dark:                                # dark: the print's edge is the ground
        gnd = [[(u, ground(u)) for u in [SAFE + 1 + 0.5 * k for k in range(int((CW - 2 * SAFE - 2) / 0.5) + 1)]]]
        ink.add(sky, clip(gnd, occl.buffer(0.2)))
    avoid = unary_union([occl, st, box_area(tb, 1.5), box_area(yb, 1.5)])
    ink.add(flake, snow(rng, 34, (SAFE + 2, 26, CW - SAFE - 2, CH - SAFE - 2), avoid, 7.5))
    ink.add(sky, snow(rng, 8, (SAFE + 2, SAFE + 2, CW - SAFE - 2, 15), Polygon(), 9))
    settle(ink, [gold, red, brown, green, flake, sky, black])
    ink.shapes = dict(ground=ground, trees=[s for s, _ in sils], star=st, top=top)
    return ink, 'Forêt'


# ---- B: holly (a sprig of holly leaves + berries over a pine twig, a gold frame) ----

def holly_leaf(rng, base, angle, L):
    W = L * rng.uniform(0.34, 0.42)
    m = rng.randint(4, 5)
    def side(sgn):
        pts = [(0, 0)]
        spikes = [(0.1 + 0.9 * (j + 1) / m) for j in range(m)]
        prev = 0.0
        for j, t in enumerate(spikes):
            hw = W / 2 * math.sin(math.pi * min(t, 0.97)) ** 0.7 * (1 if t < 0.99 else 0)
            spike = (t * L, sgn * (hw + 0.8 if t < 0.99 else 0))
            mid_t = (prev + t) / 2
            mid = (mid_t * L, sgn * W / 2 * math.sin(math.pi * mid_t) ** 0.7 * 0.62)
            p0 = pts[-1]
            for k in range(1, 7):                # concave arc between spikes
                s = k / 6
                pts.append(((1 - s) ** 2 * p0[0] + 2 * s * (1 - s) * mid[0] + s ** 2 * spike[0],
                            (1 - s) ** 2 * p0[1] + 2 * s * (1 - s) * mid[1] + s ** 2 * spike[1]))
            prev = t
        return pts
    up, down = side(1), side(-1)
    shape = up + down[::-1][1:]
    c, s = math.cos(angle), math.sin(angle)
    tr = lambda p: (base[0] + p[0] * c - p[1] * s, base[1] + p[0] * s + p[1] * c)
    leaf = [tr(p) for p in shape]
    veins = [[tr((-3, 0)), tr((0.9 * L, 0))]]
    for j in range(m - 1):
        t = 0.1 + 0.9 * (j + 1) / m
        for sgn in (1, -1):
            veins.append([tr((t * L - 3.2, 0)), tr((t * L - 1.2, sgn * W * 0.26))])
    return leaf, veins


def pine(rng, p0, p1, bend):
    '''a twig from p0 to p1, needles both sides'''
    mx, my = (p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2
    nx, ny = -(p1[1] - p0[1]), p1[0] - p0[0]
    d = math.hypot(nx, ny)
    ctrl = (mx + nx / d * bend, my + ny / d * bend)
    stem = [((1 - t) ** 2 * p0[0] + 2 * t * (1 - t) * ctrl[0] + t ** 2 * p1[0],
             (1 - t) ** 2 * p0[1] + 2 * t * (1 - t) * ctrl[1] + t ** 2 * p1[1]) for t in [k / 60 for k in range(61)]]
    needles = []
    for i in range(2, 59, 2):
        (x0, y0), (x1, y1) = stem[i], stem[i + 1]
        a = math.atan2(y1 - y0, x1 - x0)
        ln = 5.5 * (1 - 0.5 * (i / 60) ** 2) * rng.uniform(0.85, 1.1)
        for sgn in (1, -1):
            b = a + sgn * math.radians(rng.uniform(38, 50))
            needles.append([(x0, y0), (x0 + ln * math.cos(b), y0 + ln * math.sin(b))])
    return [stem] + needles


def holly(seed, mode='soft'):
    rng = random.Random(seed)
    dark = mode == 'dark'
    lg, pg = pen('Micron green'), pen(rng.choice(['Stabilo green', 'Stabilo light green']))
    red, gold, black = pen(rng.choice(['Stabilo red', 'Micron red'])), pen('Posca gold'), pen('Micron black')
    if dark:                                    # the print does the green leaves and red berries; Posca draws
        lg, pg, red, black = gold, pen('Posca silver'), pen('Posca white'), pen('Posca white')
    ink = Ink()
    P = (CW / 2 + rng.uniform(-4, 4), 84 + rng.uniform(-3, 3))
    turn = rng.uniform(-0.4, 0.4)
    leaves, veins = [], []
    for a, L in ((math.radians(200) + turn, rng.uniform(28, 33)), (math.radians(-25) + turn, rng.uniform(28, 33)),
                 (math.radians(95) + turn + rng.uniform(-0.3, 0.3), rng.uniform(22, 27))):
        leaf, v = holly_leaf(rng, (P[0] + 3.5 * math.cos(a), P[1] + 3.5 * math.sin(a)), a, L)
        leaves.append(Polygon(leaf).buffer(0))
        veins += v
    berries = []
    for _ in range(rng.randint(3, 5)):
        for _ in range(100):
            a, d = rng.uniform(0, 2 * math.pi), rng.uniform(1.5, 5.5)
            q = (P[0] + d * math.cos(a), P[1] + d * math.sin(a))
            if all(math.dist(q, b) > 4.2 for b, _ in berries):
                berries.append((q, rng.uniform(2.2, 2.7)))
                break
    bset = unary_union([Point(b).buffer(r) for b, r in berries])
    bl, hidden = [], Polygon()                  # front berry hides the ones behind
    for (bx, by), r in berries:
        if dark:                                # a highlight arc on the printed red
            lines = [[(bx + 0.55 * r * math.cos(t), by + 0.55 * r * math.sin(t)) for t in
                      [math.radians(110 + 6 * i) for i in range(11)]]]
            bl += clip(lines, hidden.buffer(0.8))
        else:                                   # concentric fill, a highlight left white
            lines = [ring(bx, by, rr) for rr in [r - 0.45 * k for k in range(int(r / 0.45))]]
            hl = Point(bx - r * 0.35, by + r * 0.35).buffer(r * 0.28)
            bl += clip(clip(lines, hl), hidden.buffer(0.5))
        hidden = hidden.union(Point(bx, by).buffer(r))
    ink.add(red, bl)
    lv = unary_union(leaves)
    leaf_lines = []
    occl = bset.buffer(GAP + 0.5)
    for i, lf in enumerate(leaves):             # later leaves over earlier ones
        over = unary_union(leaves[i + 1:]) if i + 1 < len(leaves) else Polygon()
        leaf_lines += clip(outline(lf), unary_union([over.buffer(0.4), occl]))
    vein_lines = clip(inside(veins, lv.buffer(-1.0)), occl)
    ink.add(lg, leaf_lines + vein_lines)
    twigs = []                                  # pine twigs out through the gaps between the leaves
    gaps = [math.radians(148), math.radians(38), math.radians(272)]
    for a in rng.sample(gaps, rng.randint(2, 3)):
        a += turn + rng.uniform(-0.15, 0.15)
        ln = rng.uniform(30, 40)
        p0 = (P[0] - 4 * math.cos(a), P[1] - 4 * math.sin(a))
        p1 = (P[0] + ln * math.cos(a), P[1] + ln * math.sin(a))
        twigs += pine(rng, p0, p1, rng.uniform(-5, 5))
    card = Polygon([(SAFE + 4, 40), (CW - SAFE - 4, 40), (CW - SAFE - 4, CH - SAFE - 6), (SAFE + 4, CH - SAFE - 6)])
    ink.add(pg, clip(inside(twigs, card), unary_union([lv, bset]).buffer(GAP + 0.6)))
    text, tb = words('Joyeux Noël', 10.0, CW / 2, 22)
    ink.add(black, text)
    frame_r = 3.0                               # a thin frame, the corners turned (double on odd seeds)
    fb = (SAFE + 1.5, SAFE + 1.5, CW - SAFE - 1.5, CH - SAFE - 1.5)
    fr = Polygon([(fb[0], fb[1]), (fb[2], fb[1]), (fb[2], fb[3]), (fb[0], fb[3])])
    ink.add(gold, [list(fr.buffer(-frame_r).buffer(frame_r).exterior.coords)])
    if seed % 2:
        ink.add(gold, [list(fr.buffer(-2.2 - frame_r).buffer(frame_r).exterior.coords)])
    yr, yb = words('2026', 4.0 if dark else 3.0, CW / 2, 13.5 if dark else 14.5, 'futural')
    ink.add(pen('Posca gold') if dark else red, yr)
    settle(ink, [gold, red, lg, black, pg])
    ink.shapes = dict(P=P, leaves=leaves, berries=berries, frame=fr)
    return ink, 'Houx'


# ---- C: star (a seeded star polygon, string art, a gold star in its open middle, gold rays) ----

def star(seed, mode='soft'):
    rng = random.Random(seed)
    dark = mode == 'dark'
    n, k = rng.choice([(9, 4), (11, 5), (12, 5), (10, 3), (8, 3), (13, 6)])
    blue = pen(rng.choice(['Stabilo blue', 'Micron blue', 'Stabilo purple', 'Stabilo turquoise']))
    gold, black, flake = pen('Posca gold'), pen('Micron black'), blue
    if dark:
        blue, black, flake = pen('Posca silver'), pen('Posca white'), pen('Posca white')
    ink = Ink()
    C, R = (CW / 2, 82), 33.0
    layers = rng.randint(2, 4)
    chords = []
    for j in range(layers):
        r = R * (1 - 0.1 * j)
        a0 = math.pi / 2 + j * math.pi / n * rng.choice([1, 0.5])
        pts = [(C[0] + r * math.cos(a0 + 2 * math.pi * i / n), C[1] + r * math.sin(a0 + 2 * math.pi * i / n)) for i in range(n)]
        for i in range(n):
            chords.append([pts[i], pts[(i + k) % n]])
    r_in = (R * (1 - 0.1 * (layers - 1))) * math.cos(math.pi * k / n)
    ink.add(blue, chords)
    cs = rng.choice([5, 6, 8])
    sr = r_in - 2.2
    s1 = Polygon(star_pts(*C, sr, cs, 0.42))
    ink.add(gold, [list(s1.exterior.coords), list(s1.buffer(-1.3, join_style=2).exterior.coords)])
    rays = []
    for i in range(n):
        a = math.pi / 2 + 2 * math.pi * i / n
        ln = rng.choice([4.0, 6.0])
        rays.append([(C[0] + (R + 2.5) * math.cos(a), C[1] + (R + 2.5) * math.sin(a)),
                     (C[0] + (R + 2.5 + ln) * math.cos(a), C[1] + (R + 2.5 + ln) * math.sin(a))])
    ink.add(gold, rays)
    text, tb = words('Bonnes fêtes', 10.0, CW / 2, 24)
    ink.add(black, text)
    yr, yb = words('2026', 4.0 if dark else 3.0, CW / 2, 14 if dark else 15, 'futural')
    ink.add(gold if dark else blue, yr)
    big = Point(C).buffer(R + 11)
    ink.add(flake, snow(rng, 14, (SAFE + 2, 36, CW - SAFE - 2, CH - SAFE - 2), unary_union([big, box_area(tb, 2)]), 9))
    settle(ink, [gold, blue, flake, black])
    ink.shapes = dict(C=C, R=R, r_in=r_in, star=s1, chords=chords, line=blue)
    return ink, 'Étoile'


DESIGNS = {'A': forest, 'B': holly, 'C': star}


# ---- the inkjet base (Canon GX6100, rear tray): fills under the plot, soft (any pen on top) or dark (Posca) ----
# Printer and plotter never line up exactly: shapes print offset a little on purpose (an offset-print look),
# the background runs MIS past the trim, and 4 ArUco marks let the tool camera fit the print to the bed.

OFFSET = (0.7, -0.7)                    # card mm: the fills' deliberate shift from the lines
MIS = 2.5                               # mm the background runs past the trim
MARKS = {40: (14.0, 173.0), 41: (70.0, 173.0), 42: (118.0, 140.0), 43: (118.0, 16.0)}   # machine mm (the camera sees them)
SOFT = dict(sky0='#d6e4f5', sky1='#f2f6fb', tree='#d3e8d3', glow='#f3e2a6', leaf='#cde6c9', berry='#f5c0c0',
            halo='#e4f1df', star0='#d3e0f4', star1='#ffffff')
DARK = dict(sky0='#0b1736', sky1='#223e74', tree='#0f3b2b', glow='#c9a227', leaf='#2f7a4c', berry='#c8102e',
            bg0='#0d3324', bg1='#16503a', halo='#2a6b49', star0='#263f7c', star1='#0a1330')


def path_d(geom, dx=0.0, dy=0.0):
    '''a polygon (card mm) -> svg path data (svg mm)'''
    out = ''
    for g in getattr(geom, 'geoms', [geom]):
        if g.is_empty:
            continue
        for r in [g.exterior] + list(g.interiors):
            out += 'M' + ' L'.join('{:.3f},{:.3f}'.format(*a5.card(x + dx, y + dy)) for x, y in r.coords) + 'Z '
    return out.strip()


def fill(geom, c, op=1.0, off=True):
    dx, dy = OFFSET if off else (0, 0)
    return f'<path d="{path_d(geom, dx, dy)}" fill="{c}"' + (f' fill-opacity="{op}"' if op < 1 else '') + '/>'


def glow(gid, cx, cy, r, c, op):
    x, y = a5.card(cx, cy)
    return (f'<defs><radialGradient id="{gid}"><stop offset="0" stop-color="{c}" stop-opacity="{op}"/>'
            f'<stop offset="1" stop-color="{c}" stop-opacity="0"/></radialGradient></defs>'
            f'<circle cx="{x:.3f}" cy="{y:.3f}" r="{r}" fill="url(#{gid})"/>')


def bg_box():
    return box_area((0, 0, CW, CH), MIS)


def aruco():
    import cv2
    d = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    out = ''
    for mid, (mx, my) in MARKS.items():
        cells = cv2.aruco.generateImageMarker(d, mid, 6)
        x, y = a5.sv(mx, my)
        c, x0, y0 = 5.0 / 6, x - 2.5, y - 2.5
        out += '<path fill="#000000" d="' + ''.join(f'M{x0 + i * c:.3f} {y0 + j * c:.3f}h{c:.3f}v{c:.3f}h{-c:.3f}z'
                                                    for j, row in enumerate(cells) for i, v in enumerate(row) if v < 128) + '"/>'
    return out


def base(design, ink, mode):
    k = DARK if mode == 'dark' else SOFT
    s = ink.shapes
    g = ''
    if design == 'A':
        sky = bg_box().difference(Polygon([(-MIS, -MIS), (CW + MIS, -MIS)] + [
            (u, s['ground'](u) + (3.0 if mode == 'dark' else 0.0)) for u in [CW + MIS - 0.5 * i for i in range(int((CW + 2 * MIS) / 0.5) + 1)]]))
        b = sky.bounds
        x0, y0 = a5.card(0, b[3])
        x1, y1 = a5.card(0, b[1])
        g += (f'<defs><linearGradient id="sky-{mode}" gradientUnits="userSpaceOnUse" x1="0" y1="{y0:.2f}" x2="0" y2="{y1:.2f}">'
              f'<stop offset="0" stop-color="{k["sky0"]}"/><stop offset="1" stop-color="{k["sky1"]}"/></linearGradient></defs>')
        g += f'<path d="{path_d(sky)}" fill="url(#sky-{mode})"/>'
        g += ''.join(fill(t, k['tree']) for t in s['trees'])
        g += glow(f'glowA-{mode}', *s['top'], 13, k['glow'], 0.55 if mode == 'dark' else 0.9)
    elif design == 'B':
        if mode == 'dark':
            g += fill(bg_box(), k['bg0'], off=False)
        g += glow(f'haloB-{mode}', *s['P'], 42, k['halo'], 1.0)
        g += ''.join(fill(lf, k['leaf']) for lf in s['leaves'])
        g += ''.join(fill(Point(b).buffer(r), k['berry']) for b, r in s['berries'])
    else:
        x, y = a5.card(*s['C'])
        r = s['R'] + 18 if mode == 'soft' else (CH / 2 + MIS) * 1.25
        g += (f'<defs><radialGradient id="sky-{mode}" gradientUnits="userSpaceOnUse" cx="{x:.2f}" cy="{y:.2f}" r="{r:.1f}">'
              f'<stop offset="0" stop-color="{k["star0"]}"/><stop offset="1" stop-color="{k["star1"]}"/></radialGradient></defs>')
        g += f'<path d="{path_d(bg_box())}" fill="url(#sky-{mode})"/>'
        g += glow(f'glowC-{mode}', *s['C'], s['r_in'] + 6, '#4a6cc0' if mode == 'dark' else SOFT['glow'], 0.7 if mode == 'dark' else 1.0)
    return a5.layer(f'inkjet-base-{mode} (printed: Canon, not plotted)', g + aruco(), locked=False)


# ---- pages ----

def settle(ink, order):
    '''each colour clipped off the ones before it in `order` (the first keeps all)'''
    order = list(dict.fromkeys(order))
    for i, c in enumerate(order):
        if c in ink:
            ink.clear(c, order[:i])


def art_layers(ink):
    '''one layer per colour, dark pens first, Posca last'''
    order = sorted(ink, key=lambda c: ('Posca' in PALETTE.get(c, ('',))[0], c))
    out = ''
    for c in order:
        label = PALETTE.get(c, (c,))[0]
        body = ''.join(f'<polyline points="{a5.pts(l)}" stroke="{c}" stroke-width="{width(c)}" fill="none" '
                       f'stroke-linecap="round" stroke-linejoin="round"/>' for l in ink[c])
        out += a5.layer(f'{label.replace(" ", "-")} {c}', body)
    return out


def back_art(code):
    words_, _ = words(f'limn  -  2026  -  {code}', 2.0, CW / 2, 36, 'futural')
    body = ''.join(f'<polyline points="{" ".join("{:.3f},{:.3f}".format(*a5.back(*q)) for q in s)}" '
                   f'stroke="{pen("Micron black")}" stroke-width="0.25" fill="none"/>' for s in words_)
    return a5.layer(f'Micron-black {pen("Micron black")}', body)


def build(design, seed, mode='soft'):
    ink, title = DESIGNS[design](seed, mode)
    a5.PENS = [(f'P{i}', PALETTE[c][0], c) for i, c in enumerate(sorted(ink, key=lambda c: 'Posca' in PALETTE[c][0]))]
    name = f'{design}{seed}' + ('-dark' if mode == 'dark' else '')
    OUT.mkdir(exist_ok=True)
    (OUT / f'{name}.svg').write_text(a5.page(art_layers(ink)))
    (OUT / f'{name}-base.svg').write_text(f'<svg {a5.NS} width="{a5.W:g}mm" height="{a5.H:g}mm" viewBox="0 0 {a5.W:g} {a5.H:g}">\n'
                                          + base(design, ink, mode) + '</svg>\n')
    if mode == 'soft':
        a5.PENS = [('P0', 'Micron black', pen('Micron black'))]
        (OUT / f'{name}-back.svg').write_text(a5.back_page(back_art(f'{design}{seed}')))
    return name, title, {PALETTE[c][0]: sum(LineString(l).length for l in ink[c]) for c in ink}


def with_base(name):
    '''the front with its inkjet base as the layer right over the guides'''
    front = (OUT / f'{name}.svg').read_text()
    cut = front.index('</g>\n') + 5
    body = (OUT / f'{name}-base.svg').read_text()
    body = body[body.index('<g '):body.rindex('</svg>')]
    (OUT / f'{name}-vellum.svg').write_text(front[:cut] + body + front[cut:])
    return str(OUT / f'{name}-vellum.svg')


def vellum(built):
    '''out/vellum.json (whole boards: fronts, backs, dark fronts with their base) and out/vellum-add.json (the soft
    bases, added into the boards already there: the user's edits stay) for vellum's tools/agent.py'''
    col = {f'{d}{s}': i for i, (d, s) in enumerate([('A', 1), ('A', 2), ('B', 1), ('B', 2), ('C', 1), ('C', 2)])}
    boards, adds = [], []
    for name, title in built:
        key = name.split('-')[0]
        if name.endswith('-dark'):
            boards.append({'page': 'Fronts', 'name': f'{key} {title} dark', 'x': col[key] * 170, 'y': 260, 'svg': with_base(name)})
            continue
        boards += [{'page': 'Fronts', 'name': f'{name} {title}', 'x': col[key] * 170, 'y': 0, 'svg': str(OUT / f'{name}.svg')},
                   {'page': 'Backs', 'name': f'{name} back', 'x': col[key] * 170, 'y': 0, 'svg': str(OUT / f'{name}-back.svg')}]
        if key in ('A1', 'B1', 'C1'):
            adds.append({'board': f'{name} {title}', 'svg': str(OUT / f'{name}-base.svg')})
    colours = [[label.split(' ', 1)[0].replace('/', ' + ') + '/' + label.split(' ', 1)[1], hx]
               for hx, (label, _) in sorted(PALETTE.items(), key=lambda kv: kv[1][0])]
    (OUT / 'vellum.json').write_text(json.dumps({'boards': boards, 'colours': colours}, indent=1))
    (OUT / 'vellum-add.json').write_text(json.dumps({'adds': adds}, indent=1))


if __name__ == '__main__':
    todo = sys.argv[1:] or ['A1', 'A2', 'B1', 'B2', 'C1', 'C2', 'A1-dark', 'B1-dark', 'C1-dark']
    built = []
    for t in todo:
        name, title, mm = build(t[0], int(t[1:].split('-')[0]), 'dark' if t.endswith('-dark') else 'soft')
        built.append((name, title))
        print(name, title, ', '.join(f'{k} {v / 1000:.2f} m' for k, v in mm.items()))
    vellum(built)
