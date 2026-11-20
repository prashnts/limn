# 2026-11-20 (run 6: --avoid): +X stretches cut backwards (knife.avoiding).
# 2026-11-20 (run 5: --diamond): a diamond + a clockwise square: +X itself, or the -Y -> +X corner?
# 2026-11-20 (run 4: --blue): the 60° blade after the coupling slipped (key not fully closed, 296 g).
# 2026-11-20 (run 3: --margin --deeper): the same, 0.12 -> 0.30, no score pass (the groove is there).
# 2026-11-20 (run 2: --margin): the right margin X110-118, all passes F1500 in 0.02 steps, corners at the
# score's depth; a square and a circle.
# 2026-11-20 (run 1): the user's way: Z measured (live touches before each stroke), a light fast scoring pass first
# (0.02 at F1500), then 0.05 and 0.10 at F600 following the groove. Lines + a square, off sheet.BAD.
# PYTHONPATH=. .venv/bin/python notebooks/knife-20261120/score.py [--go]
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
    if '--avoid' in sys.argv:      # run 6: knife.avoiding (+X stretches cut backwards): the CCW square that jammed + a circle
        t = Knife(id='T3', d=0.5, depth=0.3, passes=15, feed=1500)
        sq = np.array([(110, 110, 0), (116, 110, 0), (116, 116, 0), (110, 116, 0), (110, 110, 0)], float)
        a = np.linspace(0, 2 * np.pi, 49)
        circle = np.column_stack([113 + 3 * np.cos(a), 124 + 3 * np.sin(a), np.zeros(len(a))])
        shapes, start = [sq, circle], (110, 110)
    elif '--diamond' in sys.argv:    # run 5: is it +X or that corner? a diamond (no +X edge) and a clockwise square
        t = Knife(id='T3', d=0.5, depth=0.3, passes=15, feed=1500)
        h = 6 / np.sqrt(2)
        diamond = np.array([(113, 90 - h, 0), (113 + h, 90, 0), (113, 90 + h, 0), (113 - h, 90, 0), (113, 90 - h, 0)], float)
        cw = np.array([(110, 98, 0), (110, 104, 0), (116, 104, 0), (116, 98, 0), (110, 98, 0)], float)
        shapes, start = [diamond, cw], (113, 90 - h)
    elif '--blue' in sys.argv:       # run 4: the 60° blade (blue cap), d 0.5, fresh shapes under run 2's
        t = Knife(id='T3', d=0.5, depth=0.3, passes=15, feed=1500)
        sq = np.array([(110, 62, 0), (116, 62, 0), (116, 68, 0), (110, 68, 0), (110, 62, 0)], float)
        a = np.linspace(0, 2 * np.pi, 49)
        circle = np.column_stack([113 + 3 * np.cos(a), 76 + 3 * np.sin(a), np.zeros(len(a))])
        shapes, start = [sq, circle], (110, 62)
    elif '--margin' in sys.argv:
        t = Knife(id='T3', d=0.25, depth=0.1, passes=5, feed=1500)
        sq = np.array([(110, 40, 0), (116, 40, 0), (116, 46, 0), (110, 46, 0), (110, 40, 0)], float)
        a = np.linspace(0, 2 * np.pi, 49)
        circle = np.column_stack([113 + 3 * np.cos(a), 54 + 3 * np.sin(a), np.zeros(len(a))])
        shapes, start = [sq, circle], (110, 40)
    else:
        t = Knife(id='T3', d=0.25, depth=0.1, passes=2)
        shapes = [np.array([(42, y, 0), (54, y, 0)], float) for y in (163.0, 165.0)]
        shapes.append(np.array([(60, 155, 0), (67, 155, 0), (67, 162, 0), (60, 162, 0), (60, 155, 0)], float))
        start = (42, 163)
    if '--deeper' in sys.argv:     # the margin's shapes again, in their grooves: 0.12 -> 0.30 (run 3)
        t = Knife(id='T3', d=0.25, depth=0.3, passes=15, feed=1500, score=0)
    out = []
    for k, (press, cuts) in enumerate(knife.plan(shapes, t, start=start)):
        if '--deeper' in sys.argv and press <= 0.1 + 1e-9:
            continue
        out.append({'tool': 'T3', 'call': 'T3', 'holder': 44, 'press': press, 'feed': knife.feed(t, k), 'kind': 'knife',
                    'name': 'Sir Cuts-a-Lot', 'pen': 'knife-45', 'color': '#ff0000', 'inks': False, 'dxy': (0.0, 0.0),
                    'length_from': t.reach, 'z': 0.0, 'pass': k + 1,
                    'paths': [np.round(np.column_stack([a[:, :2], lift]), 4).tolist() for a, lift in cuts]})
    return out


def main():
    st = steps()
    assert all(sheet.clear(s['paths']) for s in st), 'a path in a BAD spot'
    for s in st:
        print(f"pass {s['pass']}: press {s['press']} F{s['feed']}, {[len(p) for p in s['paths']]} points")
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
