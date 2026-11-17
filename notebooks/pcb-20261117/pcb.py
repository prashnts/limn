# Small single-sided boards for marker resist + vinegar etch (Staedtler permanent 0.5, holder 44)
#
# uv run python notebooks/pcb-20261117/pcb.py [--w 70 --h 100 --margin 6.5] -> pcb.svg next to this file
# Copper side up, as plotted (no mirror). Ink = copper kept. Pads from KiCad's footprints (2026-11-17):
# JST SH SM04B-SRSS-TB (Qwiic, horizontal), SOIC-8, SOT-23, 1206. THT pads: a ring, the hole left bare
# (etched: a drill guide). Boards:
#   A  Qwiic -> Pi header pads (odd row 9 7 5 3 1 = GND nc SCL SDA 3V3, read left to right), x2
#   B  Qwiic breakout: 4 pads 2.54 (SCL SDA 3V3 GND)
#   C  SOIC-8 -> two 1x4 pad columns 2.54 (pin 1 top left, 8 top right)
#   D  SOT-23 -> 3 pads 2.54 (1 2 3)
#   E  power LED: 3V3 pad, R 1206, LED 1206 (cathode to the right), GND pad
#   F  test strip: trace pairs 0.3/0.5/0.8/1.2 wide, 0.5 apart; pad rows at 1.0 and 1.27 pitch
import argparse
from pathlib import Path

from shapely import affinity
from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union

TRACE, FINE = 0.8, 0.5          # trace widths: normal, fan-out between fine pads
RING, HOLE = 2.0, 0.8           # THT pad: ring outer and bare hole diameters
PEN = 0.5                       # the Staedtler's line
THIN = 0.7                      # narrower than this: the slicer's fill skips it (2026-11-17: 0.5 traces and
                                #   0.6 pads came out dashed or missing) -> also drawn as a centreline (--thin)
P = 2.54

# KiCad footprints: (x, y, w, h) of each pad, footprint origin
JST = {'1': (-1.5, -2, 0.6, 1.55), '2': (-0.5, -2, 0.6, 1.55), '3': (0.5, -2, 0.6, 1.55),
       '4': (1.5, -2, 0.6, 1.55), 'MPL': (-2.8, 1.875, 1.2, 1.8), 'MPR': (2.8, 1.875, 1.2, 1.8)}
SOIC8 = {str(i + 1): (-2.475, -1.905 + 1.27 * i, 1.95, 0.6) for i in range(4)} | \
        {str(8 - i): (2.475, -1.905 + 1.27 * i, 1.95, 0.6) for i in range(4)}
SOT23 = {'1': (-0.9375, -0.95, 1.475, 0.6), '2': (-0.9375, 0.95, 1.475, 0.6), '3': (0.9375, 0, 1.475, 0.6)}
R1206 = {'1': (-1.4625, 0, 1.125, 1.75), '2': (1.4625, 0, 1.125, 1.75)}
LED1206 = {'1': (-1.4, 0, 1.25, 1.75), '2': (1.4, 0, 1.25, 1.75)}      # 1 = cathode


class Board:
    def __init__(self, w, h):
        self.w, self.h, self.cu, self.holes, self.at = w, h, [], [], {}
        self.thin = []              # centrelines of what is too narrow for the slicer's fill (pen 0.5)

    def fp(self, name, pads, x, y, rot=0):
        '''A footprint at x, y turned rot degrees (180: upside down); pad centres kept as name.pad.'''
        for k, (px, py, pw, ph) in pads.items():
            r = affinity.rotate(box(px - pw / 2, py - ph / 2, px + pw / 2, py + ph / 2), rot, origin=(0, 0))
            self.cu.append(affinity.translate(r, x, y))
            if min(pw, ph) <= THIN:     # a pen stroke down its long side, the pen's radius in from its ends
                h = max(pw, ph) / 2 - PEN / 2
                seg = LineString([(px - h, py), (px + h, py)] if pw > ph else [(px, py - h), (px, py + h)])
                self.thin.append(affinity.translate(affinity.rotate(seg, rot, origin=(0, 0)), x, y))
            c = affinity.rotate(Point(px, py), rot, origin=(0, 0))
            self.at[f'{name}.{k}'] = (x + c.x, y + c.y)

    def tht(self, name, x, y):
        self.cu.append(Point(x, y).buffer(RING / 2))
        self.holes.append(Point(x, y).buffer(HOLE / 2))
        self.at[name] = (x, y)

    def trace(self, pts, w=TRACE):
        pts = [self.at[p] if isinstance(p, str) else p for p in pts]
        self.cu.append(LineString(pts).buffer(w / 2, cap_style='round', join_style='round'))
        if w <= THIN:
            self.thin.append(LineString(pts))

    def copper(self):
        return unary_union(self.cu).difference(unary_union(self.holes)) if self.holes else unary_union(self.cu)


def qwiic_up(b, x, y):
    '''The Qwiic connector opening to the board's top edge: pads left to right SCL SDA 3V3 GND.'''
    b.fp('J', JST, x, y, 180)
    return [b.at[f'J.{k}'] for k in '4321']


def adapter():
    b = Board(24, 22)
    scl, sda, v, gnd = qwiic_up(b, 12, 5)
    for i, n in enumerate(['GND', 'NC', 'SCL', 'SDA', 'V']):     # Pi pins 9 7 5 3 1
        b.tht(n, 12 + (i - 2) * P, 17)
    # fan-out at 45°, each turning 1 mm lower than its right neighbour: ~1 mm between them
    for (px, _), n, turn in ((gnd, None, 8.4), (v, 'V', 9.4), (sda, 'SDA', 10.4), (scl, 'SCL', 11.4)):
        tx = 21 if n is None else b.at[n][0]
        end = (tx, turn + tx - px)
        b.trace([(px, 7.8), (px, turn), end] + ([(21, 20.3), (b.at['GND'][0], 20.3), 'GND'] if n is None else [n]),
                FINE)
    return b


def qwiic_breakout():
    b = Board(14, 14)
    pads = qwiic_up(b, 7, 4)
    for i, n in enumerate(['SCL', 'SDA', 'V', 'GND']):
        b.tht(n, 7 + (i - 1.5) * P, 11.5)
        b.trace([(pads[i][0], 6.8), (pads[i][0], 8), (b.at[n][0], 10), n], FINE)
    return b


def soic8():
    b = Board(18, 16)
    b.fp('U', SOIC8, 9, 8)
    for i in range(4):
        yh = 8 + (i - 1.5) * P
        b.tht(f'L{i + 1}', 2, yh)
        b.tht(f'R{8 - i}', 16, yh)
        yl, yr = b.at[f'U.{i + 1}'][1], b.at[f'U.{8 - i}'][1]
        b.trace([(5.6, yl), (4.6, yl), (3.2, yh), f'L{i + 1}'], FINE)
        b.trace([(12.4, yr), (13.4, yr), (14.8, yh), f'R{8 - i}'], FINE)
    b.cu.append(Point(5.5, 4.4).buffer(0.4))        # pin 1
    return b


def sot23():
    b = Board(14, 14)
    b.fp('Q', SOT23, 7, 5)
    for i in range(3):
        b.tht(f'P{i + 1}', 7 + (i - 1) * P, 11)
    b.trace([(5.4, b.at['Q.1'][1]), (3.5, b.at['Q.1'][1]), (3.5, 9), 'P1'], FINE)
    b.trace([(5.6, 6.0), (5.6, 8.5), (7, 9.8), 'P2'], FINE)
    b.trace([(8.5, 5), (9.54, 6.2), 'P3'], FINE)
    return b


def led():
    b = Board(14, 12)
    b.fp('R', R1206, 4.5, 4)
    b.fp('D', LED1206, 10, 4, 180)                  # cathode (1) to the right, towards GND
    b.tht('V', 3, 9.5)
    b.tht('GND', 11, 9.5)
    b.trace(['V', (b.at['R.1'][0], 6), 'R.1'])
    b.trace(['R.2', 'D.2'])
    b.trace(['D.1', (b.at['D.1'][0], 6), 'GND'])
    return b


def test_strip():
    b = Board(24, 14)
    y = 1.5
    for w in (0.3, 0.5, 0.8, 1.2):
        for k in range(2):
            b.trace([(2, y), (16, y)], w)
            y += w + 0.5
        y += 0.6
    for i in range(6):                              # JST pitch
        b.cu.append(box(17.5 + i * 1.0 - 0.3, 1.5, 17.5 + i * 1.0 + 0.3, 3.05))
        b.thin.append(LineString([(17.5 + i * 1.0, 1.75), (17.5 + i * 1.0, 2.8)]))
    for i in range(5):                              # SOIC pitch
        b.cu.append(box(17.5 + i * 1.27 - 0.3, 5.0, 17.5 + i * 1.27 + 0.3, 6.95))
        b.thin.append(LineString([(17.5 + i * 1.27, 5.25), (17.5 + i * 1.27, 6.7)]))
    return b


def sheet(w, h, margin, gap=2.5):
    rows = [[adapter(), qwiic_breakout(), sot23()],
            [soic8(), led(), qwiic_breakout()],
            [test_strip(), adapter()]]
    placed, y = [], margin
    for row in rows:
        x = margin
        for b in row:
            placed.append((b, x, y))
            x += b.w + gap
        if x - gap > w - margin:
            raise SystemExit(f'row {len(placed)}: {x - gap + margin:.1f} mm wide, the sheet is {w}')
        y += max(b.h for b in row) + gap
    if y - gap > h - margin:
        raise SystemExit(f'{y - gap + margin:.1f} mm tall, the sheet is {h}')
    return placed


def svg_path(geom):
    polys = getattr(geom, 'geoms', [geom])
    d = []
    for p in polys:
        for ring in [p.exterior, *p.interiors]:
            c = list(ring.coords)
            d.append('M' + ' L'.join(f'{x:.3f} {y:.3f}' for x, y in c[:-1]) + ' Z')
    return ' '.join(d)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--w', type=float, default=70)
    ap.add_argument('--h', type=float, default=100)
    ap.add_argument('--margin', type=float, default=6.5, help='bare copper edge for the tape')
    ap.add_argument('-o', type=Path, default=Path(__file__).with_name('pcb.svg'))
    ap.add_argument('--fill', type=Path, help='also: the bare copper as one fill, the boards cleared by --gap '
                    '(less to etch; a second pass over the same placement)')
    ap.add_argument('--gap', type=float, default=1.0)
    ap.add_argument('--thin', type=Path, help='also: the narrow traces and pads as centrelines, one pen line wide')
    ap.add_argument('--edge', type=float, default=1.5, help='the fill stays this far in from the sheet edge')
    ap.add_argument('--tape', default='40,86,70,100;0,0,19,17', help='x0,y0,x1,y1;.. (SVG mm) left bare: taped')
    a = ap.parse_args()
    placed = sheet(a.w, a.h, a.margin)
    cu = unary_union([affinity.translate(b.copper(), x, y) for b, x, y in placed])
    frames = ' '.join(f'M{x:.2f} {y:.2f} h{b.w} v{b.h} h{-b.w} Z' for b, x, y in placed)
    a.o.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{a.w}mm" height="{a.h}mm" viewBox="0 0 {a.w} {a.h}">\n'
        f'<rect x="0" y="0" width="{a.w}" height="{a.h}" fill="none" stroke="#c0c0c0" stroke-width="0.1"/>\n'
        f'<path d="{svg_path(cu)}" fill="#000000" fill-rule="evenodd"/>\n'
        f'<path d="{frames}" fill="none" stroke="#0000e0" stroke-width="0.5"/>\n</svg>\n')
    print(f'{a.o}: {len(placed)} boards, copper {cu.area:.0f} mm²')
    if a.thin:
        lines = [affinity.translate(g, x, y) for b, x, y in placed for g in b.thin]
        d = ' '.join('M' + ' L'.join(f'{px:.3f} {py:.3f}' for px, py in g.coords) for g in lines)
        a.thin.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{a.w}mm" height="{a.h}mm" '
                          f'viewBox="0 0 {a.w} {a.h}">\n'
                          f'<rect x="0" y="0" width="{a.w}" height="{a.h}" fill="none" stroke="#c0c0c0" stroke-width="0.1"/>\n'
                          f'<path d="{d}" fill="none" stroke="#000000" stroke-width="{PEN}" stroke-linecap="round"/>\n</svg>\n')
        print(f'{a.thin}: {len(lines)} centrelines')
    if a.fill:
        tape = [box(*map(float, t.split(','))) for t in a.tape.split(';') if t]
        fill = box(a.edge, a.edge, a.w - a.edge, a.h - a.edge).difference(cu.buffer(a.gap)).difference(unary_union(tape))
        fill = unary_union([g for g in getattr(fill, 'geoms', [fill]) if g.area > 1.0])
        a.fill.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{a.w}mm" height="{a.h}mm" '
                          f'viewBox="0 0 {a.w} {a.h}">\n'
                          f'<rect x="0" y="0" width="{a.w}" height="{a.h}" fill="none" stroke="#c0c0c0" stroke-width="0.1"/>\n'
                          f'<path d="{svg_path(fill)}" fill="#000000" fill-rule="evenodd"/>\n</svg>\n')
        print(f'{a.fill}: fill {fill.area:.0f} mm², {a.gap} mm clear of the boards')


if __name__ == '__main__':
    main()
