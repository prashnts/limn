# Template sheets 2026-12-05, A4 like the card sheets (two A5 halves, camera marks 40-43, the cut line), printed on
# the card stock: registration test, ink on the bases' colours, pen swatch + dot grid. Plot overlays come later.
# .venv/bin/python notebooks/xmas-cards-20261205/templates.py  -> out/templates/*.pdf (+ png)
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import a4  # noqa: E402
import cards  # noqa: E402
from cards import a5, CW, CH  # noqa: E402

OUT = cards.OUT / 'templates'
GREY = '#9a9a9a'
GRID = [(u, v) for v in range(10, 131, 20) for u in range(10, 91, 20)]     # card mm: 5 x 7 crosses


def text(u, v, s, size=1.8, c=GREY, anchor='start'):
    x, y = a5.card(u, v)
    return f'<text x="{x:.2f}" y="{y:.2f}" font-family="Iosevka" font-size="{size}" fill="{c}" text-anchor="{anchor}">{s}</text>'


def line(pts, c='#000000', w=0.15, dash=''):
    return (f'<polyline points="{a5.pts(pts)}" stroke="{c}" stroke-width="{w}" fill="none"'
            + (f' stroke-dasharray="{dash}"' if dash else '') + '/>')


def rect(u0, v0, u1, v1, fill, stroke='none'):
    x0, y0 = a5.card(u0, v1)
    x1, y1 = a5.card(u1, v0)
    return f'<rect x="{x0:.3f}" y="{y0:.3f}" width="{x1 - x0:.3f}" height="{y1 - y0:.3f}" fill="{fill}" stroke="{stroke}" stroke-width="0.15"/>'


def trim():
    return line([(0, 0), (CW, 0), (CW, CH), (0, CH), (0, 0)], GREY, 0.12, '1 1')


def registration(tag):
    g = trim()
    for u, v in GRID:
        g += line([(u - 2.5, v), (u + 2.5, v)]) + line([(u, v - 2.5), (u, v + 2.5)])
        g += line(cards.ring(u, v, 1.5, 40))
    g += text(2, CH - 3.5, f'registration test {tag}: limn plots the same crosses (card mm, 20 grid from 10,10)')
    for i in range(11):                         # a 50 mm scale along the bottom, mm ticks every 5
        u = 25 + 5 * i
        g += line([(u, 2.0), (u, 2.0 + (1.6 if i % 2 == 0 else 0.9))], GREY, 0.12)
    g += line([(25, 2.0), (75, 2.0)], GREY, 0.12) + text(77, 1.6, '50 mm')
    return g


def patches(mode):
    pal = cards.DARK if mode == 'dark' else cards.SOFT
    names = list(dict.fromkeys(pal))            # keep the order; one patch per colour + bare paper
    cells = [(n, pal[n]) for n in names] + [('paper', '#ffffff')]
    g = trim() + text(2, CH - 3.5, f'ink on print, {mode} bases: plot pens across each patch')
    for i, (n, c) in enumerate(cells[:12]):
        col, row = i % 2, i // 2
        u0, v1 = 6 + col * 48, CH - 10 - row * 21.5
        g += rect(u0, v1 - 15, u0 + 40, v1, c, GREY if c == '#ffffff' else 'none')
        g += text(u0, v1 - 17.6, f'{n} {c}')
    return g


def swatch():
    pens = sorted(cards.PALETTE.items(), key=lambda kv: kv[1][0])
    g = trim() + text(2, CH - 3.5, 'pen swatch: one cell a pen colour (lines, hatch, a word)')
    cols, w, h = 3, 30.0, 12.0
    for i, (hx, (label, wd)) in enumerate(pens):
        col, row = i % cols, i // cols
        u0, v1 = 3 + col * (w + 2.5), CH - 9 - row * (h + 3.2)
        g += rect(u0, v1 - h, u0 + w, v1, 'none', GREY)
        g += f'<g>{rect(u0 + 0.6, v1 - 2.6, u0 + 2.6, v1 - 0.6, hx)}</g>'
        g += text(u0 + 3.4, v1 - 2.3, f'{label} {wd:g}', 1.5)
    return g


def dots():
    g = trim() + text(2, CH - 3.5, 'dot grid 5 mm (card mm), 10 mm dots larger')
    for v in range(0, 141, 5):
        for u in range(0, 101, 5):
            r = 0.22 if (u % 10 == 0 and v % 10 == 0) else 0.12
            x, y = a5.card(u, v)
            g += f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{r}" fill="#7a7a7a"/>'
    return g


def blank():
    '''marks + the trim's corners: a registered blank for any plot'''
    g = text(2, CH - 3.5, 'registered blank: camera marks + trim corners')
    for u, v, du, dv in ((0, 0, 1, 1), (CW, 0, -1, 1), (0, CH, 1, -1), (CW, CH, -1, -1)):
        g += line([(u + 4 * du, v), (u, v), (u, v + 4 * dv)], GREY, 0.15)
    return g


REACH = [(5.0, 5.0), (5.0, 172.0), (82.48, 172.0), (82.48, 151.42), (125.0, 151.42), (125.0, 5.0), (5.0, 5.0)]
# machine mm: the pen's reach on the A5 frame (plot.sheet Frame.knife: paper, low areas, less the touch strip), 2026-12-05


def mline(pts, c=GREY, w=0.2, dash=''):
    '''machine mm -> svg'''
    return (f'<polyline points="{" ".join("{:.3f},{:.3f}".format(*a5.sv(*p)) for p in pts)}" stroke="{c}" '
            f'stroke-width="{w}" fill="none"' + (f' stroke-dasharray="{dash}"' if dash else '') + '/>')


def plotarea():
    '''where limn reaches on this half, ticks every 10 mm, the camera marks inside it boxed off'''
    g = mline(REACH)
    for x in range(10, 125, 10):
        top = 172.0 if x <= 82.48 else 151.42
        g += mline([(x, 5), (x, 6.2 if x % 50 else 7.5)]) + mline([(x, top), (x, top - (1.2 if x % 50 else 2.5))])
    for y in range(10, 172, 10):
        g += mline([(5, y), (6.2 if y % 50 else 7.5, y)])
        if y < 151.42:
            g += mline([(125, y), (125 - (1.2 if y % 50 else 2.5), y)])
    for mid, (x, y) in cards.MARKS.items():
        if 5 < x < 125 and 5 < y < 172:
            g += mline([(x - 4, y - 4), (x + 4, y - 4), (x + 4, y + 4), (x - 4, y + 4), (x - 4, y - 4)], dash='0.8 0.8')
    g += mline([(5, 150), (82.48, 150)], '#c0c0c0', 0.15, '0.5 1.5')
    x, y = a5.sv(8, 167)
    g += f'<text x="{x:.2f}" y="{y:.2f}" font-family="Iosevka" font-size="1.8" fill="{GREY}">plot area: limn reach on the A5 frame, X5-125 Y5-172 (ticks 10 mm); dotted Y150: purge band over it; keep off the dashed boxes</text>'
    return g


# double-sided: each side its own A5 pages (marks, touch-strip corner); the back needs no alignment to the front
SHEETS = [('T1-registration', [('reg 1', registration('1')), ('reg 2', registration('2'))],
           [('dot grid', dots()), ('dot grid', dots())]),
          ('T2-ink-on-print', [('ink dark', patches('dark')), ('ink soft', patches('soft'))],
           [('blank', blank()), ('blank', blank())]),
          ('T3-swatch-dots', [('pen swatch', swatch()), ('dot grid', dots())],
           [('reg 3', registration('3')), ('ink dark 2', patches('dark'))]),
          ('P-plot-area', [('plot area', plotarea()), ('plot area', plotarea())],
           [('plot area', plotarea()), ('plot area', plotarea())])]


def side(name, halves, part):
    body = ''
    for h, (tag, g) in enumerate(halves):
        body += f'<g transform="{a4.half_tf(h)}">{cards.aruco()}{g}</g>\n'
        body += a4.note(a4.A4[0] - 8, a4.HALF * h + a4.HALF - 5, f'{tag}  -  filled corner = under the touch strip (A5 frame)', 2.0, 'end')
        body += f'<path d="M6 {a4.HALF * h + 4:.1f} l5 0 l-5 5 z" fill="#666666"/>'
    body += a4.note(a4.A4[0] / 2, 5.5, f'{name} {part}  -  template; each side stands alone; cut in two', 2.4, 'middle') + a4.cut_line()
    OUT.mkdir(parents=True, exist_ok=True)
    stem = f'{name}-{part}'
    svg = OUT / f'{stem}.svg'
    svg.write_text(a4.page(body))
    subprocess.run(['rsvg-convert', '-f', 'pdf', str(svg), '-o', str(OUT / f'{stem}.pdf')], check=True)
    subprocess.run(['rsvg-convert', '-b', 'white', '-z', '2', str(svg), '-o', str(OUT / f'{stem}.png')], check=True)
    return OUT / f'{stem}.pdf'





def reg_plot(colour='Micron black', name='T1-reg', du=0.0, dv=0.0):
    '''T1's crosses to plot over the printed ones in one pen (plot_cards.py T1-reg[-red]); du, dv: beside them instead
    (a second pen on a sheet already plotted: both crosses in one camera picture, measured apart)'''
    c = cards.pen(colour)
    body = ''.join(f'<polyline points="{a5.pts(q)}" stroke="{c}" stroke-width="{cards.width(c)}" fill="none"/>'
                   for u, v in GRID for q in ([(u + du - 2.5, v + dv), (u + du + 2.5, v + dv)],
                                              [(u + du, v + dv - 2.5), (u + du, v + dv + 2.5)]))
    pens, a5.PENS = a5.PENS, []
    (cards.OUT / f'{name}.svg').write_text(a5.page(a5.layer(f'{colour.replace(" ", "-")} {c}', body), marks=False))
    a5.PENS = pens


if __name__ == '__main__':
    for name, front, back in SHEETS:
        print(side(name, front, '1-front').name, side(name, back, '2-back').name)
    reg_plot()
    reg_plot('Micron red', 'T1-reg-red')
    reg_plot('Posca silver', 'T1-reg-silver5', du=5.0)
