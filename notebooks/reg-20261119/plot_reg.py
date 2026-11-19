# 2026-11-19 night: a registration + calibration sheet, live with the pens' XY by side probes (2 mm/s).
# Black (Micron 005, 42) is the reference; red (Micron 01, 43) and blue (Stabilo, 41) against it:
#   verniers: main scale black, vernier in the other pen; where ticks line up = its offset
#     red: 1.0 / 0.9 mm (0.1 mm a tick, +-0.5), blue: 2.0 / 1.8 mm (0.2 a tick, +-1.0)
#   bullseyes: black cross + circle, red and blue circles on the same centre
#   per pen: circles 0.6-3 mm, dots, a hatch; a black Siemens star (36 spokes)
# Band X 8-108, Y 36-67 of the flipped A5 (the 2.4 card is above it, the prime bands far up).
# PYTHONPATH=. .venv/bin/python notebooks/reg-20261119/plot_reg.py [--go]
import json
import math
import sys
import time
from pathlib import Path

import requests

from plot import live as lv
from plot.emit import plot
from plot.job import Job, Obj, Placement

HERE = Path(__file__).resolve().parent
DATA = HERE.parents[1] / '.plot-data'
URL = 'https://limn.nb.malow.im'
BLACK, RED, BLUE = '#1b1b1b', '#c8102e', '#3a4fb8'
PENS = {'T5': ('mic-01', RED, 'T2'), 'T6': ('mic-005', BLACK, 'T1'), 'T7': ('stb-88', BLUE, 'T0')}
W, H = 100.0, 31.0          # the sheet, mm; svg y down = machine Y up (as the 2.4 card)
ORIGIN = (8.0, 36.0)


def circle(cx, cy, r, n=None):
    n = n or max(12, int(2 * math.pi * r / 0.3))
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n + 1)]


def vernier(x0, y0, axis, main, vern, n, tall):
    '''Main scale (black) ticks every `main` up from the baseline, vernier ticks every `vern` down,
    both 2n+1 centred on x0, y0; axis 'x' reads X offsets (ticks across X), 'y' reads Y.'''
    black, other = [], []
    for i in range(-n, n + 1):
        t = tall * (1.6 if i == 0 else 1.25 if i % 5 == 0 else 1.0)
        a, b = i * main, i * vern
        if axis == 'x':
            black.append([(x0 + a, y0), (x0 + a, y0 - t)])
            other.append([(x0 + b, y0 + 0.4), (x0 + b, y0 + 0.4 + t)])
        else:
            black.append([(x0, y0 + a), (x0 - t, y0 + a)])
            other.append([(x0 + 0.4, y0 + b), (x0 + 0.4 + t, y0 + b)])
    black.append([(x0 - n * main, y0), (x0 + n * main, y0)] if axis == 'x' else [(x0, y0 - n * main), (x0, y0 + n * main)])
    return black, other


def sheet():
    paths = {BLACK: [], RED: [], BLUE: []}
    # verniers: red X, red Y, blue X, blue Y
    b, o = vernier(14, 6, 'x', 1.0, 0.9, 5, 2.5)
    paths[BLACK] += b; paths[RED] += o
    b, o = vernier(32, 6, 'x', 2.0, 1.8, 5, 2.5)
    paths[BLACK] += b; paths[BLUE] += o
    b, o = vernier(6, 20, 'y', 1.0, 0.9, 5, 2.5)
    paths[BLACK] += b; paths[RED] += o
    b, o = vernier(52, 18, 'y', 2.0, 1.8, 5, 2.5)
    paths[BLACK] += b; paths[BLUE] += o
    # bullseyes
    for cx, cy in ((18, 22), (32, 22), (93, 24)):
        paths[BLACK] += [[(cx - 5, cy), (cx + 5, cy)], [(cx, cy - 5), (cx, cy + 5)], circle(cx, cy, 3)]
        paths[RED] += [circle(cx, cy, 2), circle(cx, cy, 1)]
        paths[BLUE] += [circle(cx, cy, 4.2)]
    # small circles, dots, hatches: a row per pen
    for row, col in enumerate((BLACK, RED, BLUE)):
        y = 3 + 6 * row
        x = 62
        for d in (0.6, 1.0, 1.5, 2.0, 3.0):
            paths[col].append(circle(x + d / 2, y, d / 2))
            x += d + 1.2
        for k in range(4):
            paths[col].append([(x + 0.6 + 1.0 * k, y), (x + 0.65 + 1.0 * k, y)])
        sp = (0.3, 0.5, 0.8)[row]
        hx = 80
        for k in range(int(5 / sp) + 1):
            paths[col].append([(hx, y - 2.5 + k * sp), (hx + 5, y - 2.5 + k * sp)] if k % 2 == 0
                              else [(hx + 5, y - 2.5 + k * sp), (hx, y - 2.5 + k * sp)])
    # Siemens star, black
    cx, cy, r = 74, 24, 6
    for i in range(36):
        a0, a1 = 2 * math.pi * i / 36, 2 * math.pi * (i + 0.5) / 36
        if i % 2 == 0:
            paths[BLACK].append([(cx, cy), (cx + r * math.cos(a0), cy + r * math.sin(a0)),
                                 (cx + r * math.cos(a1), cy + r * math.sin(a1)), (cx, cy)])
    paths[BLACK].append(circle(cx, cy, r + 0.6))
    # corner marks: the sheet's extent
    for x, y in ((0, 0), (W, 0), (0, H), (W, H)):
        sx, sy = (1 if x == 0 else -1), (1 if y == 0 else -1)
        paths[BLACK] += [[(x, y), (x + 2 * sx, y)], [(x, y), (x, y + 2 * sy)]]
    g = ''.join(f'<g fill="none" stroke="{c}" stroke-width="0.1">' + ''.join(
        '<path d="M' + ' L'.join(f'{px:.3f} {py:.3f}' for px, py in p) + '"/>' for p in ps) + '</g>'
        for c, ps in paths.items())
    p = HERE / 'reg.svg'
    p.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}mm" height="{H}mm" viewBox="0 0 {W} {H}">{g}</svg>\n')
    return p


def build_job(sheet_fn, pens, origin, order, name):
    d = json.loads((DATA / 'job.json').read_text())
    d['pens'] = {t: {**d['pens'].get('T5', {}), 'pen': pen, 'color': col, 'holder': None, 'use': use}
                 for t, (pen, col, use) in pens.items()}
    groups = {f'stroke {col}': {'tool': t} for t, (_, col, _) in pens.items()}
    reg = Obj(id=name, svg=str(sheet_fn(HERE / f'{name}.svg')), placement=Placement(x=origin[0], y=origin[1]),
              groups=groups)
    d.update(objects=[reg.model_dump()], program=[], tool_order=order, draw={**d['draw'], 'link': 0.3, 'small': 'draw'})
    j = Job(**d)
    j._root = HERE
    st = requests.get(f'{URL}/printer/objects/query', params={'limn': 'tools,tool_holder'}, timeout=5).json()['result']['status']['limn']
    here = set(st['tool_holder']['occupied'])
    r, _ = plot(j, tags={h: {**t, 'here': int(h) in here} for h, t in st['tools'].items()})
    if r.unsafe:
        raise SystemExit(f'unsafe: {r.unsafe[:2]}')
    return lv.job_steps(r), r.problems


def go(sheet_fn, pens, origin, order, name, run):
    steps, problems = build_job(sheet_fn, pens, origin, order, name)
    print('problems', [p for p in problems if not p.startswith('ink:') and 'go over' not in p][:6])
    for s in steps:
        pts = [q for p in s['paths'] for q in p]
        if pts:
            print(s['call'], s['holder'], s['name'], len(s['paths']), 'strokes', 'X %.1f-%.1f Y %.1f-%.1f' % (
                min(q[0] for q in pts), max(q[0] for q in pts), min(q[1] for q in pts), max(q[1] for q in pts)))
    if not run:
        return
    t0 = time.monotonic()
    strip = lv.load_strip(DATA / 'xy' / 'strip.json')

    def progress(live):
        if live.done % 20 == 0:
            print(f'{round(time.monotonic() - t0)} s: {live.done}/{live.total} {live.touches}', flush=True)
    resume = '--resume' in sys.argv         # after a stop: on from the strokes done (sheet.json)
    live, log = lv.plot_job(lv.Moonraker(URL), steps, lv.Settings(xy_side=True), HERE, new=not resume, strip=strip,
                            progress=progress, resume=resume)
    print('done', round(time.monotonic() - t0), live.touches, live.lengths, log)


if __name__ == '__main__':
    go(lambda path: sheet(), PENS, ORIGIN, ['T6', 'T5', 'T7'], 'reg', '--go' in sys.argv)
