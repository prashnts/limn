# 2026-11-20: after the ladder's trip (156 g right after the 4th corner of the first square, Z steady):
# blade direction or Z? A: straight lines (lead-in 1.5, no corners); B: the square again with d 0.5, corners lifted.
# Run 1 (lines plunged, no lead): the first jammed at once, 160 g.
# Press 0.05 (the ladder's first pass: 8-17 g along the sides). Same sheet as the ladder (its touches).
# PYTHONPATH=. .venv/bin/python notebooks/knife-20261120/swivel.py [--go]
import sys
import time
from pathlib import Path

import numpy as np

from plot import knife, live as lv
from plot.tools import Knife

URL = 'https://limn.nb.malow.im'
HERE = Path(__file__).parent
PRESS = 0.05


def step(paths, d, what):
    return {'tool': 'T3', 'call': 'T3', 'holder': 44, 'press': PRESS, 'feed': 600, 'kind': 'knife',
            'name': 'Sir Cuts-a-Lot', 'pen': 'knife-45', 'color': '#ff0000', 'inks': False, 'dxy': (0.0, 0.0),
            'length_from': 4.0, 'z': 0.0, 'what': what, 'd': d, 'paths': paths}


def steps():
    t = Knife(id='T3', d=0.25, depth=PRESS, passes=1)        # lead 1.5: each line goes in moving
    lines = [np.array([(42, y, 0), (54, y, 0)], float) for y in (159.0, 161.0, 163.0)]
    (press, cuts), = knife.plan(lines, t, start=(42, 159))
    out = [step([np.round(np.column_stack([a[:, :2], lift]), 4).tolist() for a, lift in cuts], 0.25, 'A: lines, lead-in')]
    t = Knife(id='T3', d=0.5, depth=PRESS, passes=1)         # swivel_lift 1: corners turned at the touch
    sq = np.array([(60, 155, 0), (67, 155, 0), (67, 162, 0), (60, 162, 0), (60, 155, 0)], float)
    (press, cuts), = knife.plan([sq], t, start=(60, 155))
    out.append(step([np.round(np.column_stack([a[:, :2], lift]), 4).tolist() for a, lift in cuts], 0.5, 'B: square d 0.5'))
    return out


def main():
    st = steps()
    for s in st:
        print(s['what'], [len(p) for p in s['paths']], 'points')
    if '--go' not in sys.argv:
        from plot.livesim import Sim, grid_mesh
        s = lv.Settings()
        sim = Sim(lambda x, y: 0.25, grid_mesh(lambda x, y: 0.0), s)
        live = lv.Live(sim, s)
        live.plot(st)
        print('sim:', live.touches, 'touches, drags', len(sim.drags))
        return
    t0 = time.monotonic()
    live, log = lv.plot_job(lv.Moonraker(URL), st, lv.Settings(), HERE / 'run', new=False,
                            progress=lambda l: print(f'{round(time.monotonic() - t0)} s: {l.done}/{l.total}', flush=True))
    print('done', round(time.monotonic() - t0), 's', live.touches, 'touches', log)


if __name__ == '__main__':
    main()
