'''Inkjet v1 boards on the clad (2026-12-10): the extras beside the two boards, one SVG in bed mm (its bottom-left =
ORIGIN, +X right, +Y up as the bed), KiCad's copper colour (#C83434, the boards' F.Cu group) and white for holes:
- coupon (24 x 12): a gap ladder (pad pairs 0.4/0.5/0.6/0.7 apart), tracks 0.6/0.6/0.8 with 0.5/0.4 gaps (the boards'
  rules), a 4 mm pour split by a 0.5 slot, and 0.1 lines (thinner than the pen: drawn once on their centre line =
  the S marker's own line, for its width);
- 3 rings (3.6 / 1.5 hole) round both boards: copper marks for the Kapton cut's camera registration (run 15: knife
  squares inked afterwards were too faint through the Kapton; these are copper from the start).
    python notebooks/pcb-20261210/extras.py  -> extras.svg
'''
from pathlib import Path

HERE = Path(__file__).resolve().parent
ORIGIN = (20.0, 27.0)               # bed mm of the SVG's bottom-left
W, H = 64.0, 94.0                   # bed X 20-84, Y 27-121 (inside the T0 mesh box X21-83 Y28-122, near enough)
CU, HOLE = '#C83434', '#FFFFFF'
COUPON = (24.0, 102.0)              # bed mm, the coupon's bottom-left
RINGS = [(23.0, 31.0), (81.0, 31.0), (23.0, 118.0)]      # bed mm; the hand marks are at X75-88 Y119-125


def rect(x, y, w, h, c=CU):
    '''A box from its bed bottom-left.'''
    sx, sy = x - ORIGIN[0], H - (y - ORIGIN[1]) - h
    return f'<rect x="{sx:.3f}" y="{sy:.3f}" width="{w:.3f}" height="{h:.3f}" style="fill:{c};stroke:none"/>'


def circle(x, y, r, c=CU):
    return f'<circle cx="{x - ORIGIN[0]:.3f}" cy="{H - (y - ORIGIN[1]):.3f}" r="{r}" style="fill:{c};stroke:none"/>'


def coupon(x0, y0):
    out = []
    x = x0
    for gap in (0.4, 0.5, 0.6, 0.7):                    # pad pairs, the gap between them along X
        out += [rect(x, y0 + 8.5, 2.0, 3.0), rect(x + 2.0 + gap, y0 + 8.5, 2.0, 3.0)]
        x += 4.0 + gap + 1.5
    y = y0 + 4.5                                        # tracks, bottom up: 0.8, gap 0.4, 0.6, gap 0.5, 0.6
    for w, gap in ((0.8, 0.4), (0.6, 0.5), (0.6, 0.0)):
        out.append(rect(x0, y, 14.0, w))
        y += w + gap
    out += [rect(x0 + 16.0, y0 + 3.5, 1.75, 4.0), rect(x0 + 16.0 + 1.75 + 0.5, y0 + 3.5, 1.75, 4.0)]   # pour, 0.5 slot
    out += [rect(x0, y0 + 1.0, 12.0, 0.1), rect(x0 + 14.0, y0 + 0.5, 0.1, 2.5)]                      # the pen's line
    return out


def main():
    body = coupon(*COUPON)
    for x, y in RINGS:
        body += [circle(x, y, 1.8), circle(x, y, 0.75, HOLE)]
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}mm" height="{H}mm" viewBox="0 0 {W} {H}">\n'
           + '\n'.join(body) + '\n</svg>\n')
    (HERE / 'extras.svg').write_text(svg)
    print(HERE / 'extras.svg', len(body), 'shapes')


if __name__ == '__main__':
    main()
