# Christmas cards on the A5 frame (BED_A5, 2026-11-20): the page is the whole A5 sheet as it lies on the bed,
# placed at machine (SHEET[0], SHEET[1]) (UI: x -4.12, y -11.38). svg up = machine +Y = the card's top.
# python3 a5.py [seed] -> card-a5.svg (template: guides, ticks, registration, empty pen layers),
#                         card-a5-test.svg (the same + seeded test art, black + red)
import math
import random
import sys
from pathlib import Path

from HersheyFonts import HersheyFonts

HERE = Path(__file__).parent
# Machine mm (x0, y0, x1, y1), from ext/limn/beds.py BED_A5: the frame's window (paper visible), the sheet
# 3.5 under the frame all round, the strip's notch (frame 3 mm over the paper) and the pen's reach.
WINDOW = (-0.62, -7.88, 140.38, 195.12)
SHEET = (WINDOW[0] - 3.5, WINDOW[1] - 3.5, WINDOW[2] + 3.5, WINDOW[3] + 3.5)
NOTCH = (82.48, 151.42, 140.38, 195.12)
EDGE = 3.0                              # off the frame's walls (a pen's 45 degree cone)
REACH = (5.0, 5.0, 110.0, 168.0)        # the slicer's draw area (paper mesh box from 5, 5; draw_limit X110), low_areas Y168
# The card: trim 100 x 140 (A6's ratio, a C6 envelope fits), bleed 1.5, safe 4, corners r4. True A6 (105 x 148)
# does not fit: the draw area from Y5 below, the notch top right.
TRIM = (6.5, 6.5, 106.5, 146.5)
BLEED, SAFE, RADIUS = 1.5, 4.0, 4.0
REG = (6.0, 152.0, 76.0, 166.0)         # the free band over the card, left of the notch
BLACK, RED = '#1b1b1b', '#c8102e'       # job pens T6 mic-005 (holder 42), T7 mic-01 (holder 41)
TEAL = '#1f8a8a'                        # Posca PC-1MR metallic teal (holder 45, 2026-11-20)
GREEN = '#1e7b45'                       # Staedtler Lumocolor permanent (std-perm; its tag's colour)
PENS = [('T1', 'Micron 005 black (42)', BLACK), ('T0', 'Micron 01 red (41)', RED)]
GUIDE = 'stroke:#00a0ff;stroke-width:0.15;fill:none'
NS = ('xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
      'xmlns:sodipodi="http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd"')
W, H = SHEET[2] - SHEET[0], SHEET[3] - SHEET[1]


def sv(x, y):
    '''machine -> svg mm'''
    return x - SHEET[0], SHEET[3] - y


def card(u, v):
    '''card mm (from the trim's bottom left, y up) -> svg mm'''
    return sv(TRIM[0] + u, TRIM[1] + v)


def pts(ps, f=card):
    return ' '.join('{:.3f},{:.3f}'.format(*f(*p)) for p in ps)


def poly(ps, c, w=0.1, closed=False, fill='none', f=card):
    tag = 'polygon' if closed else 'polyline'
    return f'<{tag} points="{pts(ps, f)}" stroke="{c}" stroke-width="{w}" fill="{fill}"/>'


def rect(b, style, extra='', f=sv):
    x0, y1 = f(b[0], b[1])
    x1, y0 = f(b[2], b[3])
    return f'<rect x="{x0:.3f}" y="{y0:.3f}" width="{x1 - x0:.3f}" height="{y1 - y0:.3f}" style="{style}"{extra}/>'


def text(x, y, s, size=2.5, c='#00a0ff'):
    x, y = sv(x, y)
    return f'<text x="{x:.2f}" y="{y:.2f}" font-size="{size}" fill="{c}">{s}</text>'


def layer(name, body, hidden=False, locked=False):
    st = ' style="display:none"' if hidden else ''
    lk = ' sodipodi:insensitive="true"' if locked else ''
    return f'<g inkscape:groupmode="layer" inkscape:label="{name}" id="{name.split()[0]}"{st}{lk}>{body}</g>\n'


def circle(cx, cy, r, n=24):
    return [(cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n)) for k in range(n + 1)]


def guides():
    t = TRIM
    bleed = (t[0] - BLEED, t[1] - BLEED, t[2] + BLEED, t[3] + BLEED)
    safe = (t[0] + SAFE, t[1] + SAFE, t[2] - SAFE, t[3] - SAFE)
    keep = (NOTCH[0] - EDGE, NOTCH[1] - EDGE, REACH[2], REACH[3])
    off = 'fill:#ff4040;fill-opacity:0.12;stroke:none'
    g = [rect(SHEET, GUIDE), rect(WINDOW, 'stroke:#404040;stroke-width:0.3;fill:none'),
         rect((SHEET[0], SHEET[1], SHEET[2], REACH[1]), off), rect((REACH[2], REACH[1], SHEET[2], SHEET[3]), off),
         rect((SHEET[0], REACH[3], REACH[2], SHEET[3]), off), rect((SHEET[0], REACH[1], REACH[0], REACH[3]), off),
         rect(keep, off), rect(NOTCH, 'fill:#404040;fill-opacity:0.3;stroke:none'),
         rect(bleed, GUIDE), rect(t, GUIDE, f' rx="{RADIUS}"'), rect(safe, GUIDE + ';stroke-dasharray:1 1'),
         rect(REG, GUIDE + ';stroke-dasharray:0.5 0.5'),
         text(t[0], bleed[3] + 0.6, f'card trim {t[2] - t[0]:g}x{t[3] - t[1]:g}, bleed {BLEED:g}, safe {SAFE:g}, r{RADIUS:g}'),
         text(REG[0], REG[3] - 3, 'registration band'), text(NOTCH[0] + 2, NOTCH[1] + 20, 'touch strip (frame)'),
         text(WINDOW[0] + 1, WINDOW[1] + 2, 'red: the pen cannot reach', 2, '#c03030')]
    return ''.join(g)


def ticks():
    '''crop ticks where the reach allows: over the top (left of the notch) and right of the card'''
    t, out = TRIM, []
    for x in (t[0], t[2]):
        y1 = min(t[3] + BLEED + 3, (NOTCH[1] - EDGE) if x > NOTCH[0] - EDGE else REACH[3])
        if y1 - 0.1 - (t[3] + BLEED + 0.5) > 1:
            out.append(poly([(x, t[3] + BLEED + 0.5), (x, y1 - 0.1)], BLACK, f=sv))
    for y in (t[1], t[3]):
        out.append(poly([(t[2] + BLEED + 0.5, y), (REACH[2] - 0.2, y)], BLACK, f=sv))
    return ''.join(out)


def registration():
    '''per pen a black ring with the pen's cross inside'''
    out = []
    for i, (_, _, c) in enumerate(PENS):
        cx, cy = REG[0] + 4 + 8 * i, REG[1] + 4
        out += [poly(circle(cx, cy, 2.0), BLACK, f=sv), poly([(cx - 1.2, cy), (cx + 1.2, cy)], c, f=sv),
                poly([(cx, cy - 1.2), (cx, cy + 1.2)], c, f=sv)]
    return ''.join(out)


def page(art='', marks=True):
    pens = ''.join(layer(f'{t} {name} {c}', '') for t, name, c in PENS)
    m = layer('marks (plotted: crop ticks, registration)', ticks() + registration(), locked=True) if marks else ''
    return (f'<svg {NS} width="{W:g}mm" height="{H:g}mm" viewBox="0 0 {W:g} {H:g}">\n'
            + layer('guides (hidden, not plotted)', guides(), hidden=True, locked=True)
            + m + pens + art + '</svg>\n')


# ---- test art (card mm, y up) ----
CW, CH = TRIM[2] - TRIM[0], TRIM[3] - TRIM[1]


def rot(p, a, c=(0, 0)):
    s, k = math.sin(a), math.cos(a)
    return (c[0] + p[0] * k - p[1] * s, c[1] + p[0] * s + p[1] * k)


def snowflake(rng, cx, cy, r):
    '''6-fold, mirrored arms; the branches seeded. -> black strokes, red fills'''
    arm = [[(4.2, 0), (r, 0)]]          # clear of the red centre
    for d in sorted(rng.uniform(0.2, 0.85) * r for _ in range(rng.randint(3, 4))):
        ln, a = rng.uniform(0.12, 0.3) * r * (1.1 - d / r), math.radians(rng.uniform(40, 65))
        for s in (1, -1):
            end = (d + ln * math.cos(a), s * ln * math.sin(a))
            arm.append([(d, 0), end])
            if rng.random() < 0.5:      # a twig on the branch
                m = (d + 0.55 * ln * math.cos(a), s * 0.55 * ln * math.sin(a))
                arm.append([m, (m[0] + 0.3 * ln, m[1])])
    tip = [(r + 1.2, 0), (r + 2.6, 1.1), (r + 4.0, 0), (r + 2.6, -1.1)]
    black, fills = [], []
    for k in range(6):
        a = math.radians(90 + 60 * k)
        black += [[rot(p, a, (cx, cy)) for p in s] for s in arm]
        fills.append([rot(p, a, (cx, cy)) for p in tip])
    fills.append([rot((3.2, 0), math.radians(90 + 60 * k), (cx, cy)) for k in range(6)])
    black.append([rot((6.5, 0), math.radians(60 * k), (cx, cy)) for k in range(7)])
    return black, fills


def star(cx, cy, s, a):
    return [[rot((-s, 0), a + math.radians(60 * k), (cx, cy)), rot((s, 0), a + math.radians(60 * k), (cx, cy))]
            for k in range(3)]


def hershey(font, s, cap, x, y, center=True):
    '''-> strokes (card mm), its width'''
    h = HersheyFonts()
    h.load_default_font(font)
    h.normalize_rendering(100)
    ref = [p for st in h.strokes_for_text('H') for p in st]
    base, top = min(p[1] for p in ref), max(p[1] for p in ref)       # normalized: y up
    k = cap / (top - base)
    st = [[(px * k, (py - base) * k) for px, py in q] for q in h.strokes_for_text(s) if len(q) > 1]
    w = max(p[0] for q in st for p in q)
    dx = x - (w / 2 if center else 0)
    return [[(px + dx, py + y) for px, py in q] for q in st], w, dx


def art(seed):
    black, red, fills = geometry(seed)
    b = ''.join(poly(s, BLACK) for s in black)
    rd = ''.join(poly(s, RED, 0.25) for s in red)
    rf = ''.join(poly(s, 'none', 0, closed=True, fill=RED) for s in fills)
    return layer(f'test art seed {seed}', b + rd + rf)


def geometry(seed):
    '''-> black strokes, red strokes, red fills (card mm)'''
    rng = random.Random(seed)
    cx, cy, r = CW / 2, CH * 0.62, 24
    black, fills = snowflake(rng, cx, cy, r)
    red = []                            # red strokes; fills: red areas
    words, w, x0 = hershey('scriptc', 'Joyeux Noel', 8.0, CW / 2, 36)
    black += words
    _, wn, _ = hershey('scriptc', 'Joyeux No', 8.0, 0, 0, False)     # the trema over the e
    _, we, _ = hershey('scriptc', 'Joyeux Noe', 8.0, 0, 0, False)
    ex = x0 + (wn + we) / 2 + 0.4
    for d in (-0.9, 0.9):               # dots as short dashes: a 0.35 ring is too small for the 005
        black.append([(ex + d - 0.25, 36 + 6.2), (ex + d + 0.25, 36 + 6.6)])
    wave = [(14 + i * 0.5, 28 + 1.6 * math.sin(i * 0.5 * 2 * math.pi / 12)) for i in range(int((CW - 28) / 0.5) + 1)]
    red.append(wave)
    for i in range(6):
        bx = 14 + 3 + 12 * i
        if bx < CW - 14:
            fills.append(circle(bx, 28 + 1.6 + 1.3, 1.1, 16)[:-1])
    yr, _, _ = hershey('futural', '2026', 3.0, CW / 2, 17)
    red += yr
    sn, _, _ = hershey('futural', f'no {seed:03d}', 2.4, CW - SAFE - 19, SAFE + 0.5, False)
    black += sn
    flakes, tries = [], 0                # snow: little stars, not on the snowflake nor the words
    while len(flakes) < 16 and tries < 2000:
        tries += 1
        p = (rng.uniform(SAFE + 3, CW - SAFE - 3), rng.uniform(46, CH - SAFE - 3))
        if math.dist(p, (cx, cy)) < r + 7 or any(math.dist(p, q) < 9 for q in flakes):
            continue
        flakes.append(p)
        black += star(*p, rng.uniform(0.8, 1.4), rng.uniform(0, 1))
    for (u, v), (su, sv_) in (((SAFE, SAFE), (1, 1)), ((CW - SAFE, SAFE), (-1, 1)),
                              ((SAFE, CH - SAFE), (1, -1)), ((CW - SAFE, CH - SAFE), (-1, -1))):
        red.append([(u + 6 * su, v), (u, v), (u, v + 6 * sv_)])
    return black, red, fills


def teal(seed, clear=1.2):
    '''Teal accents over the seed's card, each kept `clear` mm (plus half the 0.7 line) off its ink:
    dots ringing the snowflake between its arms, sparkles in the sky, a ribbon under the garland.'''
    black, red, fills = geometry(seed)
    ink = []
    for s in black + red + fills:
        for a, b in zip(s, s[1:] + s[:1] if s in fills else s[1:]):
            n = max(1, int(math.dist(a, b) / 0.3))
            ink += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n + 1)]
    free = lambda q, r=0.0: all(math.dist(q, i) > clear + 0.35 + r for i in ink)
    out = []
    cx, cy = CW / 2, CH * 0.62
    for k in range(12):                 # between the arms (at 90 + 60k) and on them past the red tips
        a = math.radians(90 + 30 * k)
        q = (cx + 29.0 * math.cos(a), cy + 29.0 * math.sin(a)) if k % 2 else (cx + 31.5 * math.cos(a), cy + 31.5 * math.sin(a))
        if free(q, 0.5):                # a dab: the 0.7 pin makes it a dot (a ring this small is left out)
            out.append([(q[0] - 0.2, q[1]), (q[0] + 0.2, q[1])])
    rng, n = random.Random(seed * 7 + 1), 0
    for _ in range(3000):               # 4-point sparkles in the sky
        q = (rng.uniform(SAFE + 4, CW - SAFE - 4), rng.uniform(48, CH - SAFE - 4))
        if n < 6 and math.dist(q, (cx, cy)) > 34 and free(q, 2.2) and all(math.dist(q, o[0]) > 12 for o in out[12:] if o):
            r = rng.uniform(1.6, 2.2)
            out.append([(q[0] - r, q[1]), (q[0] + r, q[1])])
            out.append([(q[0], q[1] - r), (q[0], q[1] + r)])
            n += 1
    rib = [(32 + i * 0.5, 23.2 + 0.7 * math.sin(i * 0.5 * 2 * math.pi / 9)) for i in range(int(38 / 0.5) + 1)]
    if all(free(q) for q in rib):
        out.append(rib)
    return layer(f'teal accents seed {seed}', ''.join(poly(s, TEAL, 0.7) for s in out)), len(out)


def locate_test():
    '''2026-11-20: the strip's locate on the plotter, off the card: a teal ring concentric with the black
    registration ring (its gap shows the Posca's offset), the Staedtler continuing the black crop tick at
    the trim's left edge (a step shows its X offset).'''
    (rx, ry), x = (REG[0] + 4, REG[1] + 4), TRIM[0]
    ring = poly(circle(rx, ry, 2.8, 48), TEAL, 0.7, f=sv)
    tick = poly([(x, TRIM[3] + BLEED + 3.2), (x, TRIM[3] + BLEED + 4.6)], GREEN, 0.4, f=sv)
    return layer('locate test', ring + tick)


# ---- the back: the sheet turned head over heels (about a line along X): X stays, Y = FLIP - Y ----
FLIP = SHEET[1] + SHEET[3]                      # 187.24
BACK_TRIM = (TRIM[0], FLIP - TRIM[3], TRIM[2], FLIP - TRIM[1])    # machine: X 6.5-106.5, Y 40.74-180.74


def back(u, v):
    '''the back as you read it (the card turned over like a book: its top still up), mm from the trim's
    bottom left, y up -> svg mm. Its top lies at low Y on the bed, its left at high X.'''
    return sv(BACK_TRIM[2] - u, BACK_TRIM[1] + (CH - v))


def back_guides():
    '''the back's trim and what the pen can't reach on it: its bottom ~13 mm (Y over the reach) and the
    bottom left corner (the strip's notch), in the reader's terms'''
    keep = (NOTCH[0] - EDGE, NOTCH[1] - EDGE, REACH[2], REACH[3])
    off = 'fill:#ff4040;fill-opacity:0.12;stroke:none'
    g = [rect(SHEET, GUIDE), rect(WINDOW, 'stroke:#404040;stroke-width:0.3;fill:none'),
         rect((SHEET[0], REACH[3], SHEET[2], SHEET[3]), off), rect(keep, off),
         rect((REACH[2], REACH[1], SHEET[2], REACH[3]), off), rect((SHEET[0], SHEET[1], SHEET[2], REACH[1]), off),
         rect(NOTCH, 'fill:#404040;fill-opacity:0.3;stroke:none'),
         rect(BACK_TRIM, GUIDE, f' rx="{RADIUS}"'),
         text(BACK_TRIM[0], BACK_TRIM[1] - 2, f'BACK (sheet turned head over heels): card top here, at low Y; '
              f'its left at high X', 2)]
    return ''.join(g)


def back_example(seed):
    '''a small snowflake at the top, a colophon in the reach above the bottom band; the rest for the message'''
    black, _, fills = geometry(seed)
    cx, cy = CW / 2, CH * 0.62
    k, tx, ty = 0.5, CW / 2, CH - 26          # the front's snowflake, half the size (a third: too small for the 005), near the top
    small = lambda s: [((x - cx) * k + tx, (y - cy) * k + ty) for x, y in s]
    flake = [small(s) for s in black if all(math.dist(q, (cx, cy)) < 30 for q in s)]
    out = ''.join(f'<polyline points="{" ".join("{:.3f},{:.3f}".format(*back(*q)) for q in s)}" '
                  f'stroke="{BLACK}" stroke-width="0.1" fill="none"/>' for s in flake)
    words, _, _ = hershey('futural', f'limn 2.4  -  2026  -  no {seed:03d}', 2.0, CW / 2, 36)
    out += ''.join(f'<polyline points="{" ".join("{:.3f},{:.3f}".format(*back(*q)) for q in s)}" '
                   f'stroke="{BLACK}" stroke-width="0.1" fill="none"/>' for s in words)
    return layer(f'back example seed {seed}', out)


def back_page(art=''):
    pens = ''.join(layer(f'{t} {name} {c}', '') for t, name, c in PENS)
    return (f'<svg {NS} width="{W:g}mm" height="{H:g}mm" viewBox="0 0 {W:g} {H:g}">\n'
            + layer('guides (hidden, not plotted)', back_guides(), hidden=True, locked=True)
            + pens + art + '</svg>\n')


if __name__ == '__main__':
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    (HERE / 'card-a5.svg').write_text(page())
    (HERE / 'card-a5-test.svg').write_text(page(art(seed)))
    t, n = teal(seed)
    (HERE / 'card-a5-teal.svg').write_text(page(t, marks=False))
    (HERE / 'locate-test.svg').write_text(page(locate_test(), marks=False))
    (HERE / 'card-a5-back.svg').write_text(back_page())
    (HERE / 'card-a5-back-test.svg').write_text(back_page(back_example(seed)))
    print(f'wrote card-a5.svg card-a5-test.svg card-a5-teal.svg ({n} teal strokes)')
