# Christmas cards 2026-12-05: A4 print sheets for the Canon GX6100 (rear tray), two cards a sheet.
# Front page: two A5 halves (each the A5 card sheet of cards.py, turned a quarter), their inkjet bases + camera
# marks. Back page: what each card's back gets (small motif, message lines, colophon + QR to noop.pw/limn), placed
# for a manual flip: turn the printed sheet over left <-> right (like a book page), same edge into the tray first.
# Then cut the sheet in two (148.5), each half goes on the A5 frame and limn plots the lines over its print.
# .venv/bin/python notebooks/xmas-cards-20261205/a4.py  -> out/a4/<sheet>-1-front.pdf, -2-back.pdf (+ svg, png)
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cards  # noqa: E402
from cards import a5, CW, CH  # noqa: E402

A4 = (210.0, 297.0)
HALF = A4[1] / 2
OUT = cards.OUT / 'a4'
QR = json.loads((HERE / 'qr-noop-limn.json').read_text())
MODULE = 0.4                    # mm: 25 modules = 10 mm (version 2, ECC Q), quiet zone 4 modules
SHEETS = [('A-soft', [('A', 1, 'soft'), ('A', 2, 'soft')]), ('B-soft', [('B', 1, 'soft'), ('B', 2, 'soft')]),
          ('C-soft', [('C', 1, 'soft'), ('C', 2, 'soft')]), ('A-dark', [('A', 1, 'dark'), ('A', 2, 'dark')]),
          ('B-dark', [('B', 1, 'dark'), ('B', 2, 'dark')]), ('C-dark', [('C', 1, 'dark'), ('C', 2, 'dark')]),
          # 2026-12-10: New Year designs, English or Hindi plotted on the same print
          ('D-soft', [('D', 1, 'soft'), ('D', 2, 'soft')]), ('D-dark', [('D', 1, 'dark'), ('D', 2, 'dark')]),
          ('E-soft', [('E', 1, 'soft'), ('E', 2, 'soft')]), ('E-dark', [('E', 1, 'dark'), ('E', 2, 'dark')])]
INK_TEXT = '#555555'


def half_tf(h):
    '''A5 sheet svg -> page: the sheet's top along the half's left edge, its right edge along the half's top'''
    return f'matrix(0 -1 1 0 0 {HALF * h + (HALF - a5.W) / 2 + a5.W:.3f})'


BOOK = f'matrix(-1 0 0 1 {2 * ((a5.TRIM[0] + a5.TRIM[2]) / 2 - a5.SHEET[0]):.3f} 0)'   # the card turned like a book
FLIP = f'matrix(-1 0 0 1 {A4[0]:g} 0)'                                                # the sheet turned left <-> right


def prefixed(svg, p):
    '''ids made unique per half (gradients)'''
    return re.sub(r'(id="|url\(#)([^")]+)', lambda m: m.group(1) + p + m.group(2), svg)


# ---- a card's back as its reader sees it (card mm, y up), drawn in A5-sheet svg mm via a5.card ----

def pl(pts, c, w):
    return (f'<polyline points="{a5.pts(pts)}" stroke="{c}" stroke-width="{w}" fill="none" '
            f'stroke-linecap="round" stroke-linejoin="round"/>')


def qr(u1, v0):
    '''QR, its bottom right corner at card (u1, v0)'''
    n = len(QR['matrix'])
    x0, y0 = a5.card(u1 - n * MODULE, v0 + n * MODULE)
    d = ''.join(f'M{x0 + i * MODULE:.3f} {y0 + j * MODULE:.3f}h{MODULE}v{MODULE}h{-MODULE}z'
                for j, row in enumerate(QR['matrix']) for i, on in enumerate(row) if on)
    return f'<path fill="#000000" d="{d}"/>'


def motif(design, ink, mode, at=(CW / 2, 118), size=26.0):
    '''the front's shapes, small, at the top of the back'''
    k = cards.DARK if mode == 'dark' else cards.SOFT
    s = ink.shapes
    from shapely import affinity
    from shapely.geometry import Point
    from shapely.ops import unary_union
    if design in 'DE':                          # the front's lines, small (white Posca -> navy on the white back)
        art = s['art']
        pts = [p for ls in art.values() for l in ls for p in l]
        x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
        y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
        f = size / max(x1 - x0, y1 - y0)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        move = lambda g: affinity.translate(affinity.scale(g, f, f, origin=(cx, cy)), at[0] - cx, at[1] - cy)
        out = ''
        if design == 'E':
            out += ''.join(f'<path d="{cards.path_d(move(g))}" fill="{k["petal"]}"/>' for g in s['big'])
            out += ''.join(f'<path d="{cards.path_d(move(g))}" fill="{k["bud"]}"/>' for g in s['small'])
        for c, ls in art.items():
            col = '#1d3566' if c == '#fefefe' else c
            out += ''.join(pl([((x - cx) * f + at[0], (y - cy) * f + at[1]) for x, y in l], col, 0.2) for l in ls)
        return out
    if design == 'A':
        parts = [(t, k['tree']) for t in s['trees']] + [(s['star'], '#c9a227')]
    elif design == 'B':
        parts = [(lf, k['leaf'] if mode == 'dark' else '#8cc489') for lf in s['leaves']] + \
                [(Point(b).buffer(r), '#c8102e') for b, r in s['berries']]
    else:
        parts = [(s['star'], '#c9a227')]
    allg = unary_union([g for g, _ in parts] + ([affinity.scale(Point(s['C']).buffer(s['R']), 1, 1)] if design == 'C' else []))
    x0, y0, x1, y1 = allg.bounds
    f = size / max(x1 - x0, y1 - y0)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    move = lambda g: affinity.translate(affinity.scale(g, f, f, origin=(cx, cy)), at[0] - cx, at[1] - cy)
    out = ''
    if design == 'C':
        line = '#1d3566' if mode == 'dark' else s['line']
        for c in s['chords']:
            q = [((x - cx) * f + at[0], (y - cy) * f + at[1]) for x, y in c]
            out += pl(q, line, 0.2)
    for g, c in parts:
        out += f'<path d="{cards.path_d(move(g))}" fill="{c}"/>'
    return out


def back(design, seed, mode, ink):
    g = motif(design, ink, mode)
    for v in (44, 56, 68, 80, 92):              # message lines, pale and dotted
        g += (f'<polyline points="{a5.pts([(12, v), (CW - 12, v)])}" stroke="#c8c8c8" stroke-width="0.2" '
              f'stroke-dasharray="0.3 1.2" stroke-linecap="round" fill="none"/>')
    g += qr(CW - 8, 8)
    for txt, v in ((f'limn  -  2026  -  {design}{seed}', 13.0), ('noop.pw/limn', 8.6)):
        st, _ = cards.words(txt, 1.8, 12, v, 'futural', center=False)
        g += ''.join(pl(q, INK_TEXT, 0.18) for q in st)
    return g


# ---- pages ----

def note(x, y, s, size=2.4, anchor='start', c='#888888', rot=0):
    return (f'<text x="{x:.2f}" y="{y:.2f}" font-family="Iosevka" font-size="{size}" fill="{c}" text-anchor="{anchor}"'
            + (f' transform="rotate({rot} {x:.2f} {y:.2f})"' if rot else '') + f'>{s}</text>')


def cut_ticks():
    return ''.join(f'<line x1="{x0}" y1="{HALF}" x2="{x1}" y2="{HALF}" stroke="#999999" stroke-width="0.2"/>'
                   for x0, x1 in ((4, 10), (A4[0] - 10, A4[0] - 4)))


def cut_line():
    '''front: the cut A4 -> 2 x A5, dashed right across, labelled at both ends'''
    return (f'<line x1="3" y1="{HALF}" x2="{A4[0] - 3}" y2="{HALF}" stroke="#888888" stroke-width="0.25" stroke-dasharray="2 1.2"/>'
            + note(4, HALF - 1.2, 'cut  A4 -> 2 x A5  (148.5)', 2.0) + note(A4[0] - 4, HALF - 1.2, 'cut', 2.0, 'end'))


def page(body):
    return (f'<svg {a5.NS} width="{A4[0]:g}mm" height="{A4[1]:g}mm" viewBox="0 0 {A4[0]:g} {A4[1]:g}">\n'
            f'<rect width="{A4[0]:g}" height="{A4[1]:g}" fill="#ffffff"/>\n{body}</svg>\n')


def sheet(name, cardset):
    front, rear = '', ''
    for h, (d, seed, mode) in enumerate(cardset):
        ink, _ = cards.DESIGNS[d](seed, mode)
        base = prefixed(cards.base(d, ink, mode), f'h{h}-')
        front += f'<g transform="{half_tf(h)}">{base}</g>\n'
        rear += f'<g transform="{FLIP}"><g transform="{half_tf(h)}"><g transform="{BOOK}">{back(d, seed, mode, ink)}</g></g></g>\n'
        tag = f'{d}{seed} {mode}'
        front += note(A4[0] - 8, HALF * h + HALF - 5, f'{tag}  -  filled corner = under the touch strip (A5 frame)', 2.0, 'end')
        front += f'<path d="M6 {HALF * h + 4:.1f} l5 0 l-5 5 z" fill="#666666"/>'    # the A5 sheet's top right
    front += note(A4[0] / 2, 5.5, '1 FRONT  -  this edge into the rear tray first, printed side up', 2.6, 'middle')
    front += note(A4[0] / 2, 9.0, 'then: turn the sheet over left-right (like a book page), same edge first again -> print 2 BACK', 2.2, 'middle')
    front += f'<path d="M{A4[0] - 6} 4 l-5 0 l5 5 z" fill="none" stroke="#888888" stroke-width="0.3"/>' + cut_line()
    rear += note(A4[0] / 2, 5.5, '2 BACK  -  this edge first again; this corner mark sits behind the front one', 2.4, 'middle')
    rear += '<path d="M6 4 l5 0 l-5 5 z" fill="none" stroke="#888888" stroke-width="0.3"/>' + cut_ticks()
    OUT.mkdir(parents=True, exist_ok=True)
    files = []
    for part, body in (('1-front', front), ('2-back', rear)):
        svg = OUT / f'{name}-{part}.svg'
        svg.write_text(page(body))
        pdf = OUT / f'{name}-{part}.pdf'
        subprocess.run(['rsvg-convert', '-f', 'pdf', str(svg), '-o', str(pdf)], check=True)
        subprocess.run(['rsvg-convert', '-b', 'white', '-z', '2', str(svg), '-o', str(OUT / f'{name}-{part}.png')], check=True)
        files.append(pdf)
    return files


if __name__ == '__main__':
    only = set(sys.argv[1:])
    for name, cs in SHEETS:
        if not only or name in only:
            print(*[f.name for f in sheet(name, cs)])


def backprint(d, seed, mode):
    '''the printed back as an A5 board for vellum, read the right way up (card where the front's card is)'''
    ink, _ = cards.DESIGNS[d](seed, mode)
    pens, a5.PENS = a5.PENS, []
    svg = a5.page(a5.layer(f'inkjet-back-{mode} (printed: Canon, not plotted)', back(d, seed, mode, ink)), marks=False)
    a5.PENS = pens
    p = cards.OUT / f'{d}{seed}-{mode}-backprint.svg'
    p.write_text(svg)
    return p
