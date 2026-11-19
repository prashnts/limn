# 2026-11-19 night: registration, four pens, after the side-probe fix for fat pens (868df86).
# Black (Micron 005, 42) the reference; red (Micron 01, 43), blue (Stabilo, 41), green (Staedtler
# Lumocolor permanent, 45) each: an X vernier, a Y vernier, a bullseye, in a 36 x 22 block.
#   red: 1.0 / 0.9 mm (0.1 a tick), blue + green: 2.0 / 1.8 mm (0.2 a tick); centre ticks long.
# Strip X 5-41, Y 72-140 of the flipped A5 (left of the 2.4 card).
# PYTHONPATH=. .venv/bin/python notebooks/reg-20261119/plot_reg2.py [--go]
import sys

from plot_reg import BLACK, RED, BLUE, circle, vernier, build_job, go

GREEN = '#1e7b45'
PENS = {'T5': ('mic-01', RED, 'T2'), 'T6': ('mic-005', BLACK, 'T1'), 'T7': ('stb-88', BLUE, 'T0'),
        'T8': ('std-perm', GREEN, 'T4')}
W, H = 36.0, 68.0
ORIGIN = (5.0, 72.0)


def sheet(path):
    paths = {BLACK: [], RED: [], BLUE: [], GREEN: []}
    for row, (col, main, vern) in enumerate(((RED, 1.0, 0.9), (BLUE, 2.0, 1.8), (GREEN, 2.0, 1.8))):
        y0 = 1 + 22 * row
        b, o = vernier(13, y0 + 5, 'x', main, vern, 5, 2.5)
        paths[BLACK] += b; paths[col] += o
        b, o = vernier(29, y0 + 11, 'y', main, vern, 5, 2.5)
        paths[BLACK] += b; paths[col] += o
        cx, cy = 13, y0 + 15.5
        paths[BLACK] += [[(cx - 5, cy), (cx + 5, cy)], [(cx, cy - 5), (cx, cy + 5)], circle(cx, cy, 2.5)]
        paths[col] += [circle(cx, cy, 1.5), circle(cx, cy, 4.0)]
    for x, y in ((0, 0), (W, 0), (0, H), (W, H)):
        sx, sy = (1 if x == 0 else -1), (1 if y == 0 else -1)
        paths[BLACK] += [[(x, y), (x + 2 * sx, y)], [(x, y), (x, y + 2 * sy)]]
    g = ''.join(f'<g fill="none" stroke="{c}" stroke-width="0.1">' + ''.join(
        '<path d="M' + ' L'.join(f'{px:.3f} {py:.3f}' for px, py in p) + '"/>' for p in ps) + '</g>'
        for c, ps in paths.items())
    path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}mm" height="{H}mm" viewBox="0 0 {W} {H}">{g}</svg>\n')
    return path


if __name__ == '__main__':
    go(sheet, PENS, ORIGIN, ['T6', 'T5', 'T7', 'T8'], 'reg2', '--go' in sys.argv)
