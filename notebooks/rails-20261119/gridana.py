# grid-nousb: force on the constant-speed parts of the rows (X) and columns (Y), per direction, vs the still zero
import json, sys
import numpy as np
rows = [json.loads(l) for l in open(sys.argv[1])][1:]
a = np.array([[r[0], r[1], r[2]] + [np.nan if v is None else v for v in r[3:]] for r in rows], float)
t, g, fl, x, y, z, v = a.T
still = (v < 0.1)
g0 = np.median(g[still]); print(f'still: med {g0:+.1f} sd {g[still].std():.2f} n {still.sum()}; Z {np.nanmin(z):.1f}-{np.nanmax(z):.1f}')
cruise = (v > 25) & (v < 35)
dx, dy = np.gradient(x), np.gradient(y)
def table(axis_moving, pos_other, bins, name):
    d = dx if axis_moving == 'x' else dy
    mv = x if axis_moving == 'x' else y
    print(f'\n{name}: g - zero, median per 20 mm, + / - direction')
    for o in np.unique(np.round(pos_other[cruise & (abs(d) > abs(dy if axis_moving == "x" else dx))])):
        line = []
        for sgn in (1, -1):
            m = cruise & (np.round(pos_other) == o) & (np.sign(d) == sgn)
            cells = [np.median(g[m & (mv >= b) & (mv < b + 20)]) - g0 if (m & (mv >= b) & (mv < b + 20)).sum() > 3 else np.nan for b in bins]
            line.append(' '.join('   .' if np.isnan(c) else f'{c:+4.0f}' for c in cells))
        print(f'  {"y" if axis_moving=="x" else "x"}={o:3.0f}  +: {line[0]}   -: {line[1]}')
table('x', y, range(0, 140, 20), 'rows along X (cols = x 0..140)')
table('y', x, range(0, 165, 20), 'columns along Y (cols = y 0..160)')
m = cruise
print(f'\nall cruise: g - zero 5..95 %: {np.percentile(g[m]-g0,5):+.1f} .. {np.percentile(g[m]-g0,95):+.1f}, sd {g[m].std():.2f}')
