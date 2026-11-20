# 2026-11-20: the knife's first cuts, a depth ladder (no pen in the machine: no vernier yet).
# Sir Cuts-a-Lot (knife-45, red cap) in holder 44 (T3), carried already. Squares in the free band over the
# A5 card 001 (a5.REG: X6-76 Y152-166; the Z test's nick at X24 Y158 left out), each its own depth, 2 passes.
# 300 gsm card on another 300 gsm + the 3 mm mat. LIT logs the force (plot_job: LIT_LOG).
# PYTHONPATH=. .venv/bin/python notebooks/knife-20261120/ladder.py [--go]
import sys
import time
from pathlib import Path

import numpy as np

from plot import knife, live as lv
from plot.tools import Knife

URL = 'https://limn.nb.malow.im'
HERE = Path(__file__).parent
SIDE, Y0 = 7.0, 155.0
LADDER = [(30.0, 0.10), (41.0, 0.15), (52.0, 0.20), (63.0, 0.30)]     # (x, depth)
PASSES = 2


def square(x, y, s):
    return np.array([(x, y, 0), (x + s, y, 0), (x + s, y + s, 0), (x, y + s, 0), (x, y, 0)], float)


def steps():
    out = []
    for x, depth in LADDER:
        t = Knife(id='T3', depth=depth, passes=PASSES, d=0.25)
        for k, (press, cuts) in enumerate(knife.plan([square(x, Y0, SIDE)], t, start=(x, Y0))):
            out.append({'tool': 'T3', 'call': 'T3', 'holder': 44, 'press': press, 'feed': t.feed, 'kind': 'knife',
                        'name': 'Sir Cuts-a-Lot', 'pen': 'knife-45', 'color': '#ff0000', 'inks': False,
                        'dxy': (0.0, 0.0), 'length_from': t.reach, 'pass': k + 1, 'depth': depth, 'z': 0.0,
                        'paths': [np.round(np.column_stack([a[:, :2], lift]), 4).tolist() for a, lift in cuts]})
    return out


def main():
    st = steps()
    for s in st:
        print(f"depth {s['depth']} pass {s['pass']}: press {s['press']}, {len(s['paths'][0])} points")
    if '--go' not in sys.argv:
        from plot.livesim import Sim, grid_mesh
        s = lv.Settings()
        sim = Sim(lambda x, y: 1.75 - 1.0, grid_mesh(lambda x, y: 0.0), s)
        live = lv.Live(sim, s)
        live.plot(st)
        print('sim:', live.touches, 'touches, lowest', round(sim.lowest, 3), 'drags', len(sim.drags))
        return
    t0 = time.monotonic()
    live, log = lv.plot_job(lv.Moonraker(URL), st, lv.Settings(), HERE / 'run', new=True,
                            progress=lambda l: print(f'{round(time.monotonic() - t0)} s: {l.done}/{l.total}', flush=True))
    print('done', round(time.monotonic() - t0), 's', live.touches, 'touches', live.lengths, log)


if __name__ == '__main__':
    main()
