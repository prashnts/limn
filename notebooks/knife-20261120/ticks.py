# 2026-11-20: the knife's XY against the pens, by eye: slits continuing card 001's black crop ticks
# (a5.ticks: X6.5 Y148.5-150.9 above the top-left corner; Y146.5 X108.5-109.8 right of the top-right).
# A step between tick and slit = the knife's offset: the vertical slit's step is dx, the horizontal's dy
# (+: the slit lies right / up of its tick). 0.10 deep: score + 4 passes. The tool stays on (keep_tool).
# PYTHONPATH=. .venv/bin/python notebooks/knife-20261120/ticks.py [--go]
import sys
import time
from pathlib import Path

import numpy as np

from plot import knife, live as lv
from plot.tools import Knife

sys.path.insert(0, str(Path(__file__).parent))
import sheet  # noqa: E402

URL = 'https://limn.nb.malow.im'
HERE = Path(__file__).parent


def steps():
    t = Knife(id='T3', d=0.5, depth=0.1, passes=4, feed=1500)
    shapes = [np.array([(6.5, 151.4, 0), (6.5, 154.5, 0)], float),          # reads dx
              np.array([(110.4, 146.5, 0), (114.0, 146.5, 0)], float)]      # reads dy (cut backwards: -X)
    out = []
    for k, (press, cuts) in enumerate(knife.plan(shapes, t, start=(6.5, 151.4))):
        out.append({'tool': 'T3', 'call': 'T3', 'holder': 44, 'press': press, 'feed': knife.feed(t, k), 'kind': 'knife',
                    'name': 'Sir Cuts-a-Lot', 'pen': 'knife-60', 'color': '#ff0000', 'inks': False, 'dxy': (0.0, 0.0),
                    'length_from': t.reach, 'z': 0.0, 'pass': k + 1,
                    'paths': [np.round(np.column_stack([a[:, :2], lift]), 4).tolist() for a, lift in cuts]})
    return out


def main():
    st = steps()
    assert all(sheet.clear(s['paths']) for s in st), 'a path in a BAD spot'
    for s in st:
        print(f"pass {s['pass']}: press {s['press']} F{s['feed']}, {[len(p) for p in s['paths']]} points")
    s = lv.Settings(keep_tool=True)
    if '--go' not in sys.argv:
        from plot.livesim import Sim, grid_mesh
        sim = Sim(lambda x, y: 0.25, grid_mesh(lambda x, y: 0.0), s)
        live = lv.Live(sim, s)
        live.plot(st)
        print('sim:', live.touches, 'touches, drags', len(sim.drags), 'UNDOCK' in sim.cmds)
        return
    t0 = time.monotonic()
    live, log = lv.plot_job(lv.Moonraker(URL), st, s, HERE / 'run', new=False,
                            progress=lambda l: print(f'{round(time.monotonic() - t0)} s: {l.done}/{l.total}', flush=True))
    print('done', round(time.monotonic() - t0), 's', live.touches, 'touches', log)


if __name__ == '__main__':
    main()
