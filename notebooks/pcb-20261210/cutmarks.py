'''Inkjet v1 boards (2026-12-10): cut guides on the clad (user: corner squares, then a thin line; designs will carry
them next time): each board's outline (48 x 31.8, bed mm) as 0.1 wide strips (drawn once on their centre line = the
pen's line, on the outline) between 1.2 mm squares just outside its corners (inner corner on the board's corner).
KiCad copper colour, a PCB object. Plus starter4.svg: keep-flow lines on clean copper before them.
    python notebooks/pcb-20261210/cutmarks.py  -> cutmarks.svg (origin bed 26,27), starter4.svg (origin 77,33)
'''
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOARDS = [(28.0, 29.0, 76.0, 60.8), (28.0, 65.0, 76.0, 96.8)]     # bed mm (ui_job.py BOARDS + 48 x 31.8)
SQ, LINE = 1.2, 0.1
OX, OY, W, H = 26.0, 27.0, 52.0, 72.0


def rect(x0, y0, x1, y1):
    return (f'<rect x="{x0 - OX:.3f}" y="{H - (y1 - OY):.3f}" width="{x1 - x0:.3f}" height="{y1 - y0:.3f}" '
            'style="fill:#C83434;stroke:none"/>')


body = []
for x0, y0, x1, y1 in BOARDS:
    body += [rect(x0 - SQ, y0 - SQ, x0, y0), rect(x1, y0 - SQ, x1 + SQ, y0),
             rect(x0 - SQ, y1, x0, y1 + SQ), rect(x1, y1, x1 + SQ, y1 + SQ)]
    h = LINE / 2
    body += [rect(x0 + 0.3, y0 - h, x1 - 0.3, y0 + h), rect(x0 + 0.3, y1 - h, x1 - 0.3, y1 + h),     # along X
             rect(x0 - h, y0 + 0.3, x0 + h, y1 - 0.3), rect(x1 - h, y0 + 0.3, x1 + h, y1 - 0.3)]     # along Y
(HERE / 'cutmarks.svg').write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}mm" height="{H}mm" '
                                   f'viewBox="0 0 {W} {H}">\n' + '\n'.join(body) + '\n</svg>\n')
# keep-flow lines (user: hand priming revives the nib, lines on clean copper keep it flowing): X 78-83 below the
# dry G-code lines' spot (they left no ink), Y-lines over it
SX, SY, SW, SH = 77.0, 33.0, 7.0, 28.0
pt = lambda x, y: f'{x - SX:.3f},{SH - (y - SY):.3f}'
lines = [((78, y), (83, y)) for y in (34.5, 36, 37.5, 39)] + [((x, 42), (x, 60)) for x in (78, 79.667, 81.333, 83)]
(HERE / 'starter4.svg').write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{SW}mm" height="{SH}mm" '
                                   f'viewBox="0 0 {SW} {SH}">\n' + '\n'.join(
    f'<polyline points="{pt(*a)} {pt(*b)}" style="fill:none;stroke:#000000;stroke-width:0.3"/>' for a, b in lines)
    + '\n</svg>\n')
print('cutmarks.svg', len(body), 'shapes; starter4.svg', len(lines), 'lines')
