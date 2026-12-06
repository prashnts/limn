# Christmas cards 2026-12-06: the camera XY loop, tested on the T1 half. Each pen plots crosses beside printed
# ones (its XY from the touch strip, as a plot does), the tool camera measures each plotted cross twice from one picture: against the
# printed cross (the truth) and against where the camera fit says it should be (all a loop on a blank purge band
# would see). Pass 2 plots on other crosses with the camera-only offsets taken off: what is left = the loop's error.
# PYTHONPATH=. .venv/bin/python notebooks/xmas-cards-20261205/camxy.py plot 1|2 [--go]   (moves the printer)
#                                                                     measure 1|2         (empty head, Z8)
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cards  # noqa: E402
import measure as M  # noqa: E402
import peek  # noqa: E402
import plot_cards as PC  # noqa: E402
import register  # noqa: E402
from plot import live as lv  # noqa: E402
from templates import a5  # noqa: E402

PENS = {'#00a0e0': (-5.0, 0.0), '#d4006e': (0.0, -5.0)}      # tag colour -> where its crosses go, card mm
SPOTS = {1: [(10, 130), (90, 130), (50, 70), (10, 10), (90, 10)],
         2: [(30, 110), (70, 110), (50, 50), (30, 30), (70, 30)]}
OUT = cards.OUT / 'camxy'


def svg(n):
    layers = ''
    for c, (du, dv) in PENS.items():
        body = ''.join(f'<polyline points="{a5.pts(q)}" stroke="{c}" stroke-width="0.3" fill="none"/>'
                       for u, v in SPOTS[n] for q in ([(u + du - 2.5, v + dv), (u + du + 2.5, v + dv)],
                                                      [(u + du, v + dv - 2.5), (u + du, v + dv + 2.5)]))
        layers += a5.layer(f'cross {c}', body)
    pens, a5.PENS = a5.PENS, []
    p = OUT / f'camxy-{n}.svg'
    OUT.mkdir(parents=True, exist_ok=True)
    p.write_text(a5.page(layers, marks=False))
    a5.PENS = pens
    return p


def plot(n, go):
    fit = register.latest()
    tags = PC.P.tags()
    holders = PC.job_machine(PC.Job(**json.loads((PC.P.DATA / 'job.json').read_text()))).holders
    pens, missing = PC.pens_for(list(PENS), tags, holders)
    if missing:
        raise SystemExit(f'no holder has {missing}')
    steps, problems = PC.build(svg(n), pens, tags)
    steps = PC.through(steps, fit['fit']['matrix'])
    off = json.loads((OUT / 'offsets.json').read_text()) if n == 2 else {}
    tool = {t: c for c, t in pens.items()}
    for s in steps:                                  # pass 2: each pen's camera offset taken off its strokes
        dx, dy = off.get(tool.get(s['call'], ''), (0.0, 0.0))
        s['paths'] = [[(x - dx, y - dy) for x, y in p] for p in s['paths']]
    PC.P.check(steps)
    for s in steps:
        print(s['call'], s['holder'], s['name'], len(s['paths']), 'strokes', 'off', off.get(tool.get(s['call'], '')))
    print('problems', [p for p in problems if not p.startswith('ink:')][:6], '| fit rms', fit['fit']['rms'])
    if go:
        run = OUT / f'run-{n}'
        run.mkdir(parents=True, exist_ok=True)
        strip = lv.load_strip(PC.P.DATA / 'xy' / 'strip.json')      # each pen measured on the strip (user: calibrate them)
        lv.plot_job(lv.Moonraker(PC.P.URL), steps, lv.Settings(xy_side=True), run, new=n == 1, strip=strip)


def measure_pass(n):
    pics = []
    for u, v in SPOTS[n]:
        before = set((cards.OUT / 'peek').glob('*.png'))
        peek.peek([(u, v)])
        pics.append(max(set((cards.OUT / 'peek').glob('*.png')) - before))
    res = {}
    for c, (du, dv) in PENS.items():
        rows = []
        for (u, v), pic in zip(SPOTS[n], pics):
            r = M.measure(pic, beside=(du, dv))
            if r is None:
                print(f'{c} ({u},{v}): not found')
                continue
            truth, cam = (r[0], r[1]), (r[0] + r[2], r[1] + r[3])      # vs the print / vs the camera fit
            rows.append([*truth, *cam])
            print(f'{c} ({u},{v}): vs print {truth[0]:+.2f} {truth[1]:+.2f} | camera only {cam[0]:+.2f} {cam[1]:+.2f}')
        d = np.array(rows)
        res[c] = dict(truth=d[:, :2].mean(0).round(3).tolist(), cam=d[:, 2:].mean(0).round(3).tolist(),
                      truth_std=d[:, :2].std(0).round(3).tolist(), n=len(rows))
        print(c, res[c])
    (OUT / f'measure-{n}.json').write_text(json.dumps(res, indent=1))
    if n == 1:
        (OUT / 'offsets.json').write_text(json.dumps({c: r['cam'] for c, r in res.items()}))
    return res


if __name__ == '__main__':
    what, n = sys.argv[1], int(sys.argv[2])
    plot(n, '--go' in sys.argv) if what == 'plot' else measure_pass(n)
