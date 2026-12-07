# 2026-11-26 00:72: the rest of a window whose ride left (redigs out): its run from where it left, as an open cut
# (the lead goes back along the cut groove), same force + weights as cut.py.
# PYTHONPATH=../../..:. ../../../.venv/bin/python retry.py cam 5 57.44 97.43 [--go]
import sys

import numpy as np

import cut
import fid
from plot import knife

board = {'cam': 'camera_board-2', 'panel': 'etch_panel'}[sys.argv[1]]
n, lx, ly = int(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4])
pl, f = cut.placements()
poly = cut.order(cut.windows(board, pl[board]))[n]
path = np.column_stack([poly, np.zeros(len(poly))])
t = fid.tool()
runs = knife.runs([path], t, tuple(path[0, :2]))
best = None
for k, (pts, ramp) in enumerate(runs):
    pts = np.asarray(pts)
    dense = [pts[0]]
    for a, b in zip(pts, pts[1:]):
        m = max(1, int(np.ceil(np.hypot(*(b[:2] - a[:2])) / 0.05)))
        dense += [a + (b - a) * j / m for j in range(1, m + 1)]
    dense = np.array(dense)
    i = int(np.argmin(np.hypot(dense[:, 0] - lx, dense[:, 1] - ly)))
    d = float(np.hypot(dense[i, 0] - lx, dense[i, 1] - ly))
    if best is None or d < best[0]:
        best = (d, k, i, dense)
d, k, i, dense = best
back = max(0, i - int(0.3 / 0.05) - int(t.d / 0.05))      # the tip is d behind the axis where it left; 0.3 overlap
rest = dense[back:]
print(f'run {k} of {len(runs)}: left {d:.2f} mm off its path; the rest {np.hypot(*np.diff(rest[:, :2], axis=0).T).sum():.1f} mm from {rest[0, :2].round(2).tolist()}')
st = [fid.step([rest], fid.G, cut.copper_weight(pl))]
st[0]['force']['step'] = cut.STEP
fid.run(st, f'run-retry-{sys.argv[1]}{n}')
