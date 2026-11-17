# Touch strip v1 (2026-11-17): sunk XY references for pen-to-pen offsets, drawn as a schema to model.
# Local mm, origin = pocket A's centre, +X / +Y = the machine's. Output: ~/limn-shot/limn-touch-strip-v1.svg
from pathlib import Path

S = 11.0  # px per mm, top view and section
POCKET = 8.0  # A: square pocket side
POCKET_D = 3.0
HOLES = [(11.0, 2.0), (18.0, 2.5), (25.0, 3.0)]  # C: (y, diameter)
HOLE_D = 3.4
LANES = [-2.5, -1.25, 0.0, 1.25, 2.5]  # per edge, holders 41..45
STRIP = (-7.0, -8.0, 7.0, 30.0)  # x0, y0, x1, y1 (the bed area it takes)
INLAY_GAP, INLAY_W = 1.0, 0.8  # colour marks: gap from rims, width
# 2026-11-17 BED_5 +X panel edge, Y95, Stabilo T44: (x, touch z)
PROFILE = [(98.0, -0.163), (98.5, -0.175), (99.0, -0.177), (99.5, -0.164), (100.0, -0.165),
           (100.25, -0.162), (100.5, -0.181), (100.75, 1.572), (101.0, 1.867), (101.25, 2.130),
           (101.5, 2.382), (101.75, 2.597), (102.0, 2.853), (102.25, 2.947), (102.5, 2.954),
           (103.0, 2.958), (103.5, 2.965), (104.0, 2.968)]

INK, DIM, CUT, MARK, PEN, BG = '#1d1d1f', '#6b6b70', '#2f6fb3', '#d9822b', '#7a4fb8', '#ffffff'
out = []


def el(tag, **a):
    attrs = ' '.join(f'{k.rstrip("_").replace("_", "-")}="{v}"' for k, v in a.items())
    out.append(f'<{tag} {attrs}/>')


def text(x, y, s, size=12, anchor='start', fill=INK, weight='normal'):
    out.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" text-anchor="{anchor}" '
               f'fill="{fill}" font-weight="{weight}">{s}</text>')


def line(x1, y1, x2, y2, stroke=DIM, w=1, dash=None):
    el('line', x1=f'{x1:.1f}', y1=f'{y1:.1f}', x2=f'{x2:.1f}', y2=f'{y2:.1f}', stroke=stroke,
       stroke_width=w, **({'stroke_dasharray': dash} if dash else {}))


def dim_h(x1, x2, y, label, above=True):
    line(x1, y, x2, y, w=0.8)
    for x in (x1, x2):
        line(x, y - 4, x, y + 4, w=0.8)
    text((x1 + x2) / 2, y - 5 if above else y + 14, label, 11, 'middle', DIM)


def dim_v(x, y1, y2, label, left=True):
    line(x, y1, x, y2, w=0.8)
    for y in (y1, y2):
        line(x - 4, y, x + 4, y, w=0.8)
    out.append(f'<text x="{x + (-6 if left else 6):.1f}" y="{(y1 + y2) / 2 + 4:.1f}" font-size="11" '
               f'text-anchor="{"end" if left else "start"}" fill="{DIM}">{label}</text>')


# --- top view: origin of the view at (OX, OY), machine +Y up
OX, OY = 150, 470
def P(x, y):
    return OX + x * S, OY - y * S


def top_view():
    text(40, 40, 'TOP VIEW', 14, weight='bold')
    text(40, 58, 'local mm, origin = centre of A, axes = machine axes', 11, fill=DIM)
    x0, y0, x1, y1 = STRIP
    a, b = P(x0, y1)
    el('rect', x=a, y=b, width=(x1 - x0) * S, height=(y1 - y0) * S, fill='#f3f3f1', stroke=DIM,
       stroke_width=1, stroke_dasharray='5 3')
    # inlay marks: frame around A, rings around the holes, lane ticks, +X arrow
    h = POCKET / 2
    g, w = INLAY_GAP, INLAY_W
    a, b = P(-h - g - w, h + g + w)
    el('rect', x=a, y=b, width=(POCKET + 2 * (g + w)) * S, height=(POCKET + 2 * (g + w)) * S,
       fill=MARK, opacity=0.85)
    a, b = P(-h - g, h + g)
    el('rect', x=a, y=b, width=(POCKET + 2 * g) * S, height=(POCKET + 2 * g) * S, fill='#f3f3f1')
    for yc, d in HOLES:
        cx, cy = P(0, yc)
        el('circle', cx=cx, cy=cy, r=(d / 2 + g + w / 2) * S, fill='none', stroke=MARK,
           stroke_width=w * S, opacity=0.85)
    # pocket A
    a, b = P(-h, h)
    el('rect', x=a, y=b, width=POCKET * S, height=POCKET * S, fill='#ffffff', stroke=CUT, stroke_width=2)
    text(*P(0, 0.3), 'A', 16, 'middle', CUT, 'bold')
    text(*P(0, -1.5), 'pocket', 11, 'middle', CUT)
    # lanes: where each holder's pen touches each rim
    for i, t in enumerate(LANES):
        for (ax, ay, bx, by) in ((t, h, t, h - 0.9), (t, -h, t, -h + 0.9), (h, t, h - 0.9, t), (-h, t, -h + 0.9, t)):
            line(*P(ax, ay), *P(bx, by), stroke=PEN, w=1.6)
    text(*P(0, h - 1.7), '41 … 45', 9, 'middle', PEN)
    # holes C
    for yc, d in HOLES:
        cx, cy = P(0, yc)
        el('circle', cx=cx, cy=cy, r=d / 2 * S, fill='#ffffff', stroke=CUT, stroke_width=2)
        text(cx + (d / 2 + 2.2) * S, cy + 4, f'C Ø{d:.1f}', 12, 'start', CUT, 'bold')
    # axes arrow
    ax, ay = P(-6, -13)
    line(ax, ay, ax + 40, ay, stroke=INK, w=1.4)
    line(ax, ay, ax, ay - 40, stroke=INK, w=1.4)
    el('path', d=f'M{ax + 40} {ay - 4} L{ax + 48} {ay} L{ax + 40} {ay + 4} Z', fill=INK)
    el('path', d=f'M{ax - 4} {ay - 40} L{ax} {ay - 48} L{ax + 4} {ay - 40} Z', fill=INK)
    text(ax + 52, ay + 4, '+X (dock)', 11)
    text(ax + 8, ay - 40, '+Y', 11)
    # dimensions
    dim_h(*[P(x, 0)[0] for x in (-h, h)], P(0, -h)[1] + 26, '8.0', above=False)
    dim_h(*[P(x, 0)[0] for x in (x0, x1)], P(0, y1)[1] - 14, 'strip 14.0 (bed area used)')
    xr = P(x1, 0)[0] + 44
    prev = 0.0
    for yc, _ in HOLES:
        dim_v(xr, P(0, prev)[1], P(0, yc)[1], f'{yc - prev:.1f}', left=False)
        prev = yc
    dim_v(P(x0, 0)[0] - 18, P(0, y0)[1], P(0, y1)[1], '38.0')
    text(40, OY + 170, 'lanes (purple): 5 per rim, one per holder 41-45, 1.25 apart, centred', 11, 'start', PEN)
    text(40, OY + 186, f'orange = colour change in the top layers, flush, ≥{INLAY_GAP:.0f} mm from every rim', 11,
         'start', MARK)


# --- section along x = 0 (Y to the right), surface at SY
SX, SY = 470, 140
def Q(y, z):
    return SX + (y - STRIP[1]) * S, SY - z * S


def section():
    text(SX, 40, 'SECTION  x = 0  (looking from +X)', 14, weight='bold')
    y0, y1 = STRIP[1], STRIP[3]
    zb = -3.5
    pts = [(y0, 0)]
    h = POCKET / 2
    cuts = [(-h, h, POCKET_D)] + [(yc - d / 2, yc + d / 2, HOLE_D) for yc, d in HOLES]
    for a, b, d in cuts:
        pts += [(a, 0), (a, -d), (b, -d), (b, 0)]
    pts += [(y1, 0), (y1, zb), (y0, zb)]
    d = 'M' + ' L'.join(f'{Q(y, z)[0]:.1f} {Q(y, z)[1]:.1f}' for y, z in pts) + ' Z'
    el('path', d=d, fill='#e4e4e0', stroke=INK, stroke_width=1.4)
    text(Q(y1, 0)[0] + 8, Q(0, 0)[1] + 4, 'top surface', 11, fill=DIM)
    text(Q(y1, 0)[0] + 8, Q(0, zb)[1] + 4, '3.5 max (bed)', 11, fill=DIM)
    dim_v(Q(y0, 0)[0] - 14, Q(0, 0)[1], Q(0, -POCKET_D)[1], f'{POCKET_D:.1f}')
    yc, dd = HOLES[-1]
    dim_v(Q(y1, 0)[0] + 4, Q(0, 0)[1], Q(0, -HOLE_D)[1], f'{HOLE_D:.1f}', left=False)
    # pen cone seated in C2 (45°, contact on the rim) and at A's +Y rim
    for (cy, r, lab) in ((HOLES[1][0], HOLES[1][1] / 2, 'seated in C'),
                         (h - 0.9, 0.9, 'on A\'s rim')):
        tip = Q(cy, -r)
        top_l, top_r = Q(cy - 2.2, -r + 2.2), Q(cy + 2.2, -r + 2.2)
        el('path', d=f'M{tip[0]:.1f} {tip[1]:.1f} L{top_l[0]:.1f} {top_l[1]:.1f} L{top_l[0]:.1f} {top_l[1] - 20:.1f} '
                     f'M{tip[0]:.1f} {tip[1]:.1f} L{top_r[0]:.1f} {top_r[1]:.1f} L{top_r[0]:.1f} {top_r[1] - 20:.1f}',
           fill='none', stroke=PEN, stroke_width=1.6)
        text(tip[0], top_l[1] - 26, lab, 10, 'middle', PEN)
    text(Q(0, 0)[0], Q(0, zb)[1] + 18, 'A', 12, 'middle', CUT, 'bold')
    for yc, d in HOLES:
        text(Q(yc, 0)[0], Q(0, zb)[1] + 18, f'Ø{d:.1f}', 11, 'middle', CUT, 'bold')
    text(SX, Q(0, zb)[1] + 40, 'holes: blind 3.4 (or through), drilled to size after printing, no chamfer', 11, fill=DIM)


# --- evidence: today's touch profile across the panel edge
EX, EY, EW, EH = 470, 330, 330, 150
def E(x, z):
    return EX + (x - 98) / 6 * EW, EY + EH - (z + 0.5) / 3.7 * EH


def evidence():
    text(EX, EY - 18, 'WHY IT WORKS  (2026-11-17, BED_5 +X edge, Stabilo)', 13, weight='bold')
    el('rect', x=EX, y=EY, width=EW, height=EH, fill='none', stroke='#d0d0cc')
    for z in (0, 1, 2, 3):
        x, y = E(98, z)
        line(EX, y, EX + EW, y, stroke='#ececea')
        text(EX - 6, y + 4, f'{z}', 10, 'end', DIM)
    for xv in range(98, 105):
        x, y = E(xv, -0.5)
        text(x, y + 14, f'{xv}', 10, 'middle', DIM)
    pts = ' '.join(f'{E(x, z)[0]:.1f},{E(x, z)[1]:.1f}' for x, z in PROFILE)
    el('polyline', points=pts, fill='none', stroke=CUT, stroke_width=1.6)
    for x, z in PROFILE:
        cx, cy = E(x, z)
        el('circle', cx=f'{cx:.1f}', cy=f'{cy:.1f}', r=2.6, fill=CUT)
    text(EX + EW / 2, EY + EH + 30, 'pen X (mm) → touch Z (mm)', 11, 'middle', DIM)
    notes = ['45° ramp, 1.4 mm wide = the pen\'s own cone on a sharp rim',
             'touch pairs agree to ~5 µm → ~5 µm of XY per touch on the ramp',
             'sideways onto the corner: onset X100.925 ± 0.005 (3/3), 250 g/mm',
             'pure side push on the shank: −0.6 g, ~−5 g/mm (felt, weak)',
             'one rim = position + cone radius → opposite rims cancel the cone']
    for i, s in enumerate(notes):
        text(EX, EY + EH + 54 + 16 * i, '· ' + s, 11)


def notes():
    y = 710
    text(40, y, 'MODEL / PRINT', 13, weight='bold')
    rows = ['Rims are the reference: sharp, no chamfer, no fillet; vertical walls. Floors and the bottom don\'t matter.',
            'Holes: model them, then drill to Ø2.0 / 2.5 / 3.0 so the rim is round and crisp (a test row: keep the one that seats each pen).',
            'Placement: anywhere a carried tool may go low (inside the move guard, clear of held tools), ≥3 mm off the paper.',
            'A\'s rims parallel to the machine axes within ~1° (the reference pen measures the rotation anyway). Reserve ≥12 mm past C for the ball later.',
            'Use: find A (camera / inlay), 2 touches per lane on each rim → centre = mean of opposite rims; then C: centre + 8 touches at r 0.5, fit z = zc + k·r.']
    for i, s in enumerate(rows):
        text(40, y + 20 + 17 * i, f'{i + 1}. {s}', 11.5)


top_view(); section(); evidence(); notes()
W, H = 1180, 820
svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
       f'font-family="Inter, Helvetica, Arial, sans-serif">\n<rect width="{W}" height="{H}" fill="{BG}"/>\n'
       f'<text x="{W - 40}" y="40" font-size="18" font-weight="bold" text-anchor="end" fill="{INK}">limn touch strip v1</text>\n'
       f'<text x="{W - 40}" y="60" font-size="11" text-anchor="end" fill="{DIM}">sunk XY references for pen-to-pen offsets · 2026-11-17</text>\n'
       + '\n'.join(out) + '\n</svg>\n')
dst = Path.home() / 'limn-shot' / 'limn-touch-strip-v1.svg'
dst.write_text(svg)
print(dst)
