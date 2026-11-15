# Christmas card templates (2026-11-15): SVG pages in plot mm, Inkscape layers, one colour per pen.
# python3 template.py -> card-fit.svg, card-a6.svg, card-example.svg, pens.gpl
# The page is the plot area: placed at machine (5, 30) (slice.py) its bottom left is that machine point, svg x = machine X,
# svg up = machine +Y = the card's top. Guides are a hidden layer (display:none): the slicer skips them.
import math

# One colour per pen (the plot maps colours to holders). White Posca must be mapped by hand
# (--map '#fefefe=T5'): near white is the paper (a mask) by default.
PENS = [('T0', 'Micron 01 black', '#1b1b1b'), ('T1', 'Micron 005 black', '#000000'),
        ('T2', 'Stabilo 88 red', '#c8102e'), ('T3', 'Stabilo 88 green', '#1e7b45'),
        ('T4', 'Posca gold', '#c9a227'), ('T5', 'Posca white (swap)', '#fefefe')]
# name: (trim w, trim h, page w, page h). fit: the A5 bed's plot area today: X5-112 (the reach's 5 mm, the
# holders' zone at X112) x Y30-160 (the move guard).
# a6: needs the guard / draw area widened on the A5 bed first.
SIZES = {'fit': (86, 122, 107, 130), 'a6': (105, 148, 124, 156)}
BLEED, SAFE, RADIUS, CROP = 2.0, 4.0, 4.0, 2.0
GUIDE = 'stroke:#00a0ff;stroke-width:0.15;fill:none'
NS = ('xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
      'xmlns:sodipodi="http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd"')


def layer(name, body, hidden=False, locked=False):
    st = ' style="display:none"' if hidden else ''
    lk = ' sodipodi:insensitive="true"' if locked else ''
    return f'<g inkscape:groupmode="layer" inkscape:label="{name}" id="{name.split()[0]}"{st}{lk}>{body}</g>\n'


def line(x0, y0, x1, y1, c, w=0.2):
    return f'<line x1="{x0:.3f}" y1="{y0:.3f}" x2="{x1:.3f}" y2="{y1:.3f}" stroke="{c}" stroke-width="{w}"/>'


def circle(cx, cy, r, c, w=0.2, fill='none'):
    return f'<circle cx="{cx:.3f}" cy="{cy:.3f}" r="{r:.3f}" stroke="{c}" stroke-width="{w}" fill="{fill}"/>'


def frame(size):
    '''-> page w, h and the boxes: trim, bleed, safe (x0, y0, x1, y1) in svg mm, the strip's x.'''
    tw, th, pw, ph = SIZES[size]
    x0 = CROP + BLEED + 1                       # crop ticks on the left
    y0 = (ph - th) / 2
    trim = (x0, y0, x0 + tw, y0 + th)
    bleed = (trim[0] - BLEED, trim[1] - BLEED, trim[2] + BLEED, trim[3] + BLEED)
    safe = (trim[0] + SAFE, trim[1] + SAFE, trim[2] - SAFE, trim[3] - SAFE)
    return pw, ph, trim, bleed, safe, bleed[2] + CROP + 2


def page(size, art=''):
    pw, ph, trim, bleed, safe, sx = frame(size)
    r = lambda b, extra='': (f'<rect x="{b[0]:.3f}" y="{b[1]:.3f}" width="{b[2] - b[0]:.3f}" '
                             f'height="{b[3] - b[1]:.3f}" style="{GUIDE}"{extra}/>')
    serial = (safe[2] - 8, safe[3] - 8, safe[2], safe[3])
    guides = (r((0, 0, pw, ph)) + r(bleed) + r(trim, f' rx="{RADIUS}"') + r(safe, ' stroke-dasharray="1 1"')
              + r(serial) + f'<text x="{serial[0]:.1f}" y="{serial[1] - 1:.1f}" font-size="2" fill="#00a0ff">serial</text>'
              + f'<text x="{bleed[0]:.1f}" y="{bleed[1] - 0.5:.1f}" font-size="2" fill="#00a0ff">'
              f'trim {trim[2] - trim[0]:g}x{trim[3] - trim[1]:g}, bleed {BLEED:g}, safe {SAFE:g}, corners r{RADIUS:g}'
              f' (punch 3/4/6/8)</text>')
    # crop ticks (Micron 005): outside the bleed, at the trim lines
    t0, t1 = PENS[1][2], []
    for y in (trim[1], trim[3]):
        t1 += [line(0.3, y, bleed[0] - 0.5, y, t0, 0.1), line(bleed[2] + 0.5, y, bleed[2] + CROP + 0.5, y, t0, 0.1)]
    for x in (trim[0], trim[2]):
        if bleed[1] > 1.2:
            t1 += [line(x, 0.2, x, bleed[1] - 0.5, t0, 0.1)]
        if ph - bleed[3] > 1.2:
            t1 += [line(x, bleed[3] + 0.5, x, ph - 0.2, t0, 0.1)]
    # the strip: per pen a black ring with its cross inside (registration, scanned), and a purge zigzag
    reg, pitch = [], (ph - 8) / len(PENS)
    for i, (tid, name, c) in enumerate(PENS):
        cy = 6 + pitch * i
        reg += [circle(sx + 4, cy, 2.0, PENS[0][2], 0.15), line(sx + 2.8, cy, sx + 5.2, cy, c), line(sx + 4, cy - 1.2, sx + 4, cy + 1.2, c)]
        zz = ' '.join(f'{sx + (1.5 if k % 2 else 6.5):.2f},{cy + 3.5 + k * 1.2:.2f}' for k in range(int((pitch - 5) / 1.2)))
        reg += [f'<polyline points="{zz}" stroke="{c}" stroke-width="0.3" fill="none"/>']
    pens = ''.join(layer(f'{tid} {name} {c}', '') for tid, name, c in PENS)
    return (f'<svg {NS} width="{pw}mm" height="{ph}mm" viewBox="0 0 {pw} {ph}">\n'
            + layer('guides (hidden, not plotted)', guides, hidden=True, locked=True)
            + layer('strip (plotted: crop ticks, registration, purge)', ''.join(t1 + reg), locked=True)
            + pens + art + '</svg>\n')


def example(size='fit'):
    '''Fine line art to show off: a snowflake (Micron 005), baubles hatched by the plot (Stabilo
    fills, Micron 01 outline), a gold star, white snow dots over the red.'''
    pw, ph, trim, bleed, safe, sx = frame(size)
    cx, cy = (trim[0] + trim[2]) / 2, trim[1] + (trim[3] - trim[1]) * 0.38
    out = []
    for k in range(6):                          # snowflake: arms with branches, 6-fold
        a = math.radians(60 * k - 90)
        ux, uy = math.cos(a), math.sin(a)
        out.append(line(cx, cy, cx + 24 * ux, cy + 24 * uy, PENS[1][2], 0.1))
        for d, ln in ((7, 5), (12, 6.5), (17, 5), (21, 3)):
            for s in (-1, 1):
                b = a + s * math.radians(55)
                px, py = cx + d * ux, cy + d * uy
                out.append(line(px, py, px + ln * math.cos(b), py + ln * math.sin(b), PENS[1][2], 0.1))
    for r in (3, 5.5):
        out.append(circle(cx, cy, r, PENS[1][2], 0.1))
    by = trim[3] - 30                           # baubles on a string, fills hatched by the plot
    for i, (bx, c) in enumerate(((cx - 22, PENS[2][2]), (cx, PENS[3][2]), (cx + 22, PENS[2][2]))):
        out.append(line(bx, trim[1] - BLEED, bx, by - 8, PENS[0][2], 0.15))     # the string runs into the bleed
        out.append(f'<circle cx="{bx:.2f}" cy="{by:.2f}" r="8" fill="{c}" stroke="{PENS[0][2]}" stroke-width="0.25"/>')
        out.append(f'<rect x="{bx - 2:.2f}" y="{by - 10:.2f}" width="4" height="2.2" fill="{PENS[4][2]}"/>')
    for k in range(9):                          # white snow over the red baubles
        bx = cx - 22 if k % 2 else cx + 22
        out.append(circle(bx + 4 * math.cos(k * 2.1), by + 4 * math.sin(k * 1.7), 0.4, PENS[5][2], 0.3))
    st = []                                     # a gold star top right, filled
    for k in range(10):
        a = math.radians(-90 + 36 * k)
        rr = 6 if k % 2 == 0 else 2.6
        st.append(f'{safe[2] - 9 + rr * math.cos(a):.2f},{safe[1] + 9 + rr * math.sin(a):.2f}')
    out.append(f'<polygon points="{" ".join(st)}" fill="{PENS[4][2]}" stroke="none"/>')
    return layer('example art', ''.join(out))


if __name__ == '__main__':
    for size in SIZES:
        open(f'card-{size}.svg', 'w').write(page(size))
    open('card-example.svg', 'w').write(page('fit', example('fit')))
    gpl = 'GIMP Palette\nName: limn pens\nColumns: 6\n#\n' + ''.join(
        f'{int(c[1:3], 16):3d} {int(c[3:5], 16):3d} {int(c[5:7], 16):3d}\t{tid} {name}\n' for tid, name, c in PENS)
    open('pens.gpl', 'w').write(gpl)
    print('wrote card-fit.svg card-a6.svg card-example.svg pens.gpl')
