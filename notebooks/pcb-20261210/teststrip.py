'''VOBOR UV mask photomask test (2026-12-10) on a random plastic film (not OHP), S marker: which coats block the
user's UV lamp, does the film pass UV (the clear window), how small a pad. SVGs in bed mm (copper colour), one per
coat count (each a PCB object with its own coats): strip-c1/c2/c3 (6 mm squares), strip-pads (coats 2: 0.6-1.5 mm
squares + a SOIC row 0.6 x 1.5 at 1.27), strip-clear (a 0.1 frame round a clear 6 mm window), starter5 (keep-flow).
    python notebooks/pcb-20261210/teststrip.py -> strip-*.svg, starter5.svg (each with its bed origin in the name map)
'''
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
X0, Y0 = 36.0, 66.0                 # bed mm: the strip's low corner (the middle of where the clad was)


def svg(name, rects, ox, oy, w, h, stroke=None):
    def r(x0, y0, x1, y1):
        return (f'<rect x="{x0 - ox:.3f}" y="{h - (y1 - oy):.3f}" width="{x1 - x0:.3f}" height="{y1 - y0:.3f}" '
                'style="fill:#C83434;stroke:none"/>')
    body = [r(*q) for q in rects] + [f'<polyline points="{a[0] - ox:.3f},{h - (a[1] - oy):.3f} {b[0] - ox:.3f},'
                                     f'{h - (b[1] - oy):.3f}" style="fill:none;stroke:#000000;stroke-width:0.3"/>'
                                     for a, b in (stroke or [])]
    (HERE / f'{name}.svg').write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}mm" height="{h}mm" '
                                      f'viewBox="0 0 {w} {h}">\n' + '\n'.join(body) + '\n</svg>\n')
    return {'svg': f'{name}.svg', 'x': ox, 'y': oy}


out = {}
for k, c in enumerate((1, 2, 3)):                                   # opacity squares, row at Y0+10..16
    x = X0 + 8 * k
    out[f'strip-c{c}'] = dict(svg(f'strip-c{c}', [(x, Y0 + 10, x + 6, Y0 + 16)], x - 1, Y0 + 9, 8, 8), coats=c)
x = X0 + 24                                                          # clear window: a 0.1 frame round 6 x 6
fr = [(x - 0.05, Y0 + 9.95, x + 6.05, Y0 + 10.05), (x - 0.05, Y0 + 15.95, x + 6.05, Y0 + 16.05),
      (x - 0.05, Y0 + 10, x + 0.05, Y0 + 16), (x + 5.95, Y0 + 10, x + 6.05, Y0 + 16)]
out['strip-clear'] = dict(svg('strip-clear', fr, x - 1, Y0 + 9, 8, 8), coats=1)
pads, x = [], X0                                                     # resolution row at Y0..6
for s in (0.6, 0.8, 1.0, 1.5):
    pads.append((x, Y0 + 1, x + s, Y0 + 1 + s)); x += s + 1.5
for i in range(5):                                                   # SOIC row: 0.6 x 1.5 at 1.27
    px = X0 + 10 + 1.27 * i
    pads.append((px, Y0 + 0.5, px + 0.6, Y0 + 2.0))
out['strip-pads'] = dict(svg('strip-pads', pads, X0 - 1, Y0 - 0.5, 22, 4), coats=2)
lines = [((X0 + 34, y), (X0 + 39, y)) for y in (Y0 + 1, Y0 + 3, Y0 + 5, Y0 + 7)] + \
        [((x, Y0 + 9), (x, Y0 + 18)) for x in (X0 + 34, X0 + 35.7, X0 + 37.3, X0 + 39)]
out['starter5'] = svg('starter5', [], X0 + 33, Y0, 7, 19, stroke=lines)
(HERE / 'strip.json').write_text(json.dumps(out, indent=1) + '\n')
print(json.dumps(out))
