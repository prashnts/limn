# 2026-11-19 night: the fat nibs again after the landing and round-nib checks (6ae07ab): black (Micron 005,
# 42) the reference, blue (Stabilo, 41) and green (the crooked Lumocolor, 45), 2.0 / 1.8 mm verniers
# (0.2 a tick), in a 24 x 56 strip at X 83-107, Y 74-130 (right of the 2.4 card).
# PYTHONPATH=../..:. python plot_reg3.py [--go] [--resume]
import sys

from plot_reg import BLACK, BLUE, circle, vernier, go

GREEN = '#1e7b45'
PENS = {'T6': ('mic-005', BLACK, 'T1'), 'T7': ('stb-88', BLUE, 'T0'), 'T8': ('std-perm', GREEN, 'T4')}
W, H = 24.0, 56.0
ORIGIN = (83.0, 74.0)


def sheet(path):
    paths = {BLACK: [], BLUE: [], GREEN: []}
    for row, col in enumerate((BLUE, GREEN)):
        y0 = 1 + 27 * row
        b, o = vernier(12, y0 + 4, 'x', 2.0, 1.8, 5, 2.0)
        paths[BLACK] += b; paths[col] += o
        b, o = vernier(19, y0 + 15, 'y', 2.0, 1.8, 4, 1.6)
        paths[BLACK] += b; paths[col] += o
        cx, cy = 8, y0 + 15.5
        paths[BLACK] += [[(cx - 4.5, cy), (cx + 4.5, cy)], [(cx, cy - 4.5), (cx, cy + 4.5)], circle(cx, cy, 2.2)]
        paths[col] += [circle(cx, cy, 1.2), circle(cx, cy, 3.6)]
    for x, y in ((0, 0), (W, 0), (0, H), (W, H)):
        sx, sy = (1 if x == 0 else -1), (1 if y == 0 else -1)
        paths[BLACK] += [[(x, y), (x + 2 * sx, y)], [(x, y), (x, y + 2 * sy)]]
    g = ''.join(f'<g fill="none" stroke="{c}" stroke-width="0.1">' + ''.join(
        '<path d="M' + ' L'.join(f'{px:.3f} {py:.3f}' for px, py in p) + '"/>' for p in ps) + '</g>'
        for c, ps in paths.items())
    path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}mm" height="{H}mm" viewBox="0 0 {W} {H}">{g}</svg>\n')
    return path


if __name__ == '__main__':
    go(sheet, PENS, ORIGIN, ['T6', 'T7', 'T8'], 'reg3', '--go' in sys.argv)
