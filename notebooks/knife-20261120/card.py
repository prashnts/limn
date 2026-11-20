# card.py (2026-11-20, user OK): card 001 cut out along its trim (100 x 140, 4 mm round corners) after the
# tick slits; 60° blade, score + 0.02 steps to 0.30, +X stretches cut backwards (run 1: tripped at ~0.24, a corner
# ~40° off +X: avoid_cone 45 since). --deeper: run 2, 0.20 -> 0.33 in the grooves. From ticks.py:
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


def rounded(x0, y0, x1, y1, r, step=10):
    '''A rectangle with round corners, counter-clockwise from its bottom edge, closed.'''
    pts = []
    for cx, cy, a0 in ((x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0), (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180)):
        for a in np.radians(np.arange(a0, a0 + 90 + 1e-9, step)):
            pts.append((cx + r * np.cos(a), cy + r * np.sin(a), 0.0))
    return np.array(pts + pts[:1], float)


def steps():
    t = Knife(id='T3', d=0.5, depth=0.3, passes=15, feed=1500)
    shapes = [np.array([(6.5, 151.4, 0), (6.5, 154.5, 0)], float),          # reads dx
              np.array([(110.4, 146.5, 0), (114.0, 146.5, 0)], float),      # reads dy (cut backwards: -X)
              rounded(6.5, 6.5, 106.5, 146.5, 4.0)]                         # a5.TRIM, a5.RADIUS
    keep = None
    if '--deeper' in sys.argv:      # run 2: in the grooves from 0.20 to 0.33 (user: all the way to 330 um)
        t = Knife(id='T3', d=0.5, depth=0.33, passes=33, feed=1500, score=0)
        keep = {round(0.20 + 0.02 * k, 2) for k in range(7)} | {0.33}
    out = []
    for k, (press, cuts) in enumerate(knife.plan(shapes, t, start=(6.5, 151.4))):
        if keep is not None and round(press, 2) not in keep:
            continue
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
