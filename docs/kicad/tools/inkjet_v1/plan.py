# Plan a placement fast: pads from rot-0 offsets (fpoff.json), clearance + courtyard checks, a labelled PNG.
#   python3 plan.py fpoff.json placement.json which out.png
import json, math, sys, itertools
from PIL import Image, ImageDraw, ImageFont
F = json.load(open(sys.argv[1])); P = json.load(open(sys.argv[2]))[sys.argv[3]]
W, H, S = 48.0, 31.8, 30
CORE = {'U1801', 'U1701', 'J1804', 'J1704'}


def rot(x, y, t):
    c, s = math.cos(math.radians(t)), math.sin(math.radians(t))
    return x * c + y * s, -x * s + y * c


pads, courts = [], []
for ref, (px, py, t) in P.items():
    f = F[ref]
    for num, net, dx, dy, w, h in f['pads']:
        ox, oy = rot(dx, dy, t)
        if round(t) % 180 == 90:
            w, h = h, w
        pads.append((ref, num, net, px + ox, py + oy, w, h, ref in ('U1801', 'U1701')))
    x0, y0, x1, y1 = f['court']
    cs = [rot(a, b, t) for a, b in ((x0, y0), (x1, y1))]
    courts.append((ref, px + min(c[0] for c in cs), py + min(c[1] for c in cs), px + max(c[0] for c in cs), py + max(c[1] for c in cs)))


def gap(a, b):
    if a[7] and b[7]:
        return 9
    ra, rb = (a[5] / 2 if a[7] else None), (b[5] / 2 if b[7] else None)
    ax0, ax1, ay0, ay1 = a[3] - a[5] / 2, a[3] + a[5] / 2, a[4] - a[6] / 2, a[4] + a[6] / 2
    bx0, bx1, by0, by1 = b[3] - b[5] / 2, b[3] + b[5] / 2, b[4] - b[6] / 2, b[4] + b[6] / 2
    if ra or rb:                                         # circle vs rect (or circle)
        c, o = (a, b) if ra else (b, a)
        r = c[5] / 2
        ox0, ox1, oy0, oy1 = o[3] - o[5] / 2, o[3] + o[5] / 2, o[4] - o[6] / 2, o[4] + o[6] / 2
        if o[7]:
            return math.dist(c[3:5], o[3:5]) - r - o[5] / 2
        dx = max(ox0 - c[3], 0, c[3] - ox1); dy = max(oy0 - c[4], 0, c[4] - oy1)
        return math.hypot(dx, dy) - r
    dx = max(bx0 - ax1, ax0 - bx1, 0); dy = max(by0 - ay1, ay0 - by1, 0)
    return math.hypot(dx, dy)


bad = []
for a, b in itertools.combinations(pads, 2):
    if a[2] == b[2] and a[2]:
        continue
    g = gap(a, b)
    if g < 0.5:
        bad.append(f'pad {a[0]}.{a[1]} {b[0]}.{b[1]} gap {g:.2f}')
for p in pads:
    e = min(p[3] - p[5] / 2, W - p[3] - p[5] / 2, p[4] - p[6] / 2, H - p[4] - p[6] / 2)
    if e < 1.0:
        bad.append(f'edge {p[0]}.{p[1]} {e:.2f}')
for a, b in itertools.combinations([c for c in courts if c[0] not in CORE], 2):
    ox = min(a[3], b[3]) - max(a[1], b[1]); oy = min(a[4], b[4]) - max(a[2], b[2])
    if ox > 0.05 and oy > 0.05:
        bad.append(f'court {a[0]} {b[0]} {ox:.2f}x{oy:.2f}')
print('\n'.join(bad) or 'clean')
im = Image.new('RGB', (int(W * S) + 1, int(H * S) + 1), 'white'); d = ImageDraw.Draw(im)
try:
    fnt = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf', 11)
except OSError:
    fnt = ImageFont.load_default()
d.rectangle([0, 0, W * S, H * S], outline='black')
for ref, x0, y0, x1, y1 in courts:
    if ref not in CORE:
        d.rectangle([x0 * S, y0 * S, x1 * S, y1 * S], outline=(180, 180, 255))
        d.text((x0 * S + 2, y0 * S + 1), ref[-4:] if ref[0] != 'U' else ref, fill=(90, 90, 200), font=fnt)
nets = sorted({p[2] for p in pads})
pal = [(200, 40, 40), (40, 140, 40), (200, 120, 0), (120, 40, 160), (0, 130, 160), (160, 100, 60), (90, 90, 90), (220, 0, 140)]
for p in pads:
    col = (0, 0, 0) if p[2] == 'GND' else pal[nets.index(p[2]) % len(pal)] if p[2] else (200, 200, 200)
    bx = [(p[3] - p[5] / 2) * S, (p[4] - p[6] / 2) * S, (p[3] + p[5] / 2) * S, (p[4] + p[6] / 2) * S]
    (d.ellipse if p[7] else d.rectangle)(bx, outline=col, width=2)
    lab = (p[2] or 'nc').replace('/', '').replace('_INK', '').replace('TOOL_', '')[:8]
    d.text((p[3] * S - 14, p[4] * S - 5), lab, fill=col, font=fnt)
im.save(sys.argv[4]) if sys.argv[4] != '/dev/null.png' else None
