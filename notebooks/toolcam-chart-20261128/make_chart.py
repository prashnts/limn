'''The tool camera's resolution chart, 26 x 26 mm, one pen (Micron 01): a 36-spoke star, a ladder of
vertical lines and one of horizontal lines (5 lines a group, gaps 0.1-0.5 mm at a 0.25 mm line), a cross.
-> chart.svg next to this file.'''
from pathlib import Path

PEN, COLOUR = 0.25, '#c8102e'
GAPS = (0.1, 0.2, 0.3, 0.4, 0.5)
lines = []


def line(x0, y0, x1, y1):
    lines.append(f'<line x1="{x0:.3f}" y1="{y0:.3f}" x2="{x1:.3f}" y2="{y1:.3f}"/>')


import math  # noqa: E402

cx, cy, r0, r1 = 8.0, 8.0, 1.0, 7.0
for k in range(36):
    a = 2 * math.pi * k / 36
    line(cx + r0 * math.cos(a), cy + r0 * math.sin(a), cx + r1 * math.cos(a), cy + r1 * math.sin(a))
for i, g in enumerate(GAPS):                    # vertical lines: X resolution, a group a row
    p, y = PEN + g, 1.0 + 3.0 * i
    for j in range(5):
        line(17.5 + j * p, y, 17.5 + j * p, y + 2.0)
for i, g in enumerate(GAPS):                    # horizontal lines: Y resolution, a group a column
    p, x = PEN + g, 1.0 + 4.0 * i
    for j in range(5):
        line(x, 18.0 + j * p, x + 2.5, 18.0 + j * p)
line(22.0, 22.5, 25.0, 22.5)                    # a cross: a registration mark
line(23.5, 21.0, 23.5, 24.0)
svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="26mm" height="26mm" viewBox="0 0 26 26">\n'
       f'<g fill="none" stroke="{COLOUR}" stroke-width="{PEN}" stroke-linecap="round">\n'
       + '\n'.join(lines) + '\n</g>\n</svg>\n')
(Path(__file__).parent / 'chart.svg').write_text(svg)
print(len(lines), 'lines')
