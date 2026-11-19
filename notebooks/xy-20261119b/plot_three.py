# 2026-11-19 afternoon: three pens on the same A5 sheet (the 11-19 board's sheet.json reused), each measured
# on the touch strip with the faster XY (0166f28) and touches (106ff92): split crosses for each pair of pens,
# a 30 mm line per pen (dots at its touches), a prime zigzag per pen. Free paper from every log on the sheet.
# PYTHONPATH=. .venv/bin/python notebooks/xy-20261119b/plot_three.py [--go]
import json
import sys
import time
from pathlib import Path

import numpy as np
import requests

from plot import live as lv
from plot.emit import plot
from plot.job import Job, Obj, Placement

HERE = Path(__file__).resolve().parent
DATA = HERE.parents[1] / '.plot-data'
URL = 'https://limn.nb.malow.im'
USED = np.load(sys.argv[sys.argv.index('--used') + 1]) if '--used' in sys.argv else None   # [y, x] 1 mm, 3 mm margins
DEADLINE = 15 * 60
H, ARM = 150, 3.0
PENS = {'T6': ('mic-005', '#1b1b1b'), 'T5': ('mic-01', '#c8102e'), 'T7': ('stb-88', '#1f4fbf')}
USE = {'T6': 'T0', 'T5': 'T3', 'T7': 'T4'}  # holders 41, 44, 45 (tags)
PAIRS = [('T6', 'T5'), ('T6', 'T7'), ('T5', 'T7')]
SITES = [(12, 70 + 9 * k) for k in range(9)]
RAW = [(120, 62 + 9 * k) for k in range(4)]     # X > 110: past the job's draw area, added as paths
LINES = {'T6': 105, 'T5': 109, 'T7': 113}          # Y of each pen's line, X 72-102
ZIGS = {'T6': 38, 'T5': 45, 'T7': 52}             # Y of each pen's prime zigzag, X 114-124


def svg():
    paths = {t: [] for t in PENS}
    y = lambda v: H - v
    for k, (x, yy) in enumerate(SITES):
        a, b = PAIRS[k % 3]
        paths[a].append(f'M{x - ARM} {y(yy)} L{x} {y(yy)} L{x} {y(yy - ARM)}')      # left + down
        paths[b].append(f'M{x + ARM} {y(yy)} L{x} {y(yy)} L{x} {y(yy + ARM)}')      # right + up
    for t, yy in LINES.items():
        paths[t].append(f'M72 {y(yy)} L102 {y(yy)}')
    body = ''.join(f'<g stroke="{PENS[t][1]}">' + ''.join(f'<path d="{d}"/>' for d in ds) + '</g>' for t, ds in paths.items())
    p = HERE / 'three.svg'
    p.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="130mm" height="{H}mm" viewBox="0 0 130 {H}">'
                 f'<g fill="none" stroke-width="0.25">{body}</g></svg>\n')
    return p


def build():
    d = json.loads((DATA / 'job.json').read_text())
    d['pens'] = {t: {**d['pens'].get('T5', {}), 'pen': pen, 'color': col, 'holder': None, 'use': USE[t]}
                 for t, (pen, col) in PENS.items()}
    o = Obj(id='three', svg=str(svg()), placement=Placement(x=0, y=0),
            groups={f'stroke {col}': {'tool': t} for t, (_, col) in PENS.items()})
    d.update(objects=[o.model_dump()], program=[], tool_order=None)
    j = Job(**d)
    j._root = HERE
    st = requests.get(f'{URL}/printer/objects/query', params={'limn': 'tools,tool_holder'}, timeout=5).json()['result']['status']['limn']
    here = set(st['tool_holder']['occupied'])
    tags = {h: {**t, 'here': int(h) in here} for h, t in st['tools'].items()}
    r, _ = plot(j, tags=tags)
    if r.unsafe:
        raise SystemExit(f'unsafe: {r.unsafe[:2]}')
    steps = lv.job_steps(r)
    by = {USE[t]: t for t in PENS}
    for s in steps:
        t = by.get(s['call']) or next(t for t, u in USE.items() if s.get('base') == u or s['tool'] == u)
        k0 = list(PENS).index(t)
        for k, (x, yy) in enumerate(RAW):
            a, b = PAIRS[(k + len(SITES)) % 3]
            if t == a:
                s['paths'].append([[x - ARM, yy], [x, yy], [x, yy - ARM]])
            elif t == b:
                s['paths'].append([[x + ARM, yy], [x, yy], [x, yy + ARM]])
        zig = [[114.0 + i, ZIGS[t] + (4.0 if i % 2 else 0.0)] for i in range(11)]
        s['paths'].insert(0, zig)              # primed first, after its strip measure
    return steps, r.problems


def check(steps):
    for s in steps:
        for p in s['paths']:
            for x, y in (q[:2] for q in p):
                if not (3 <= x <= 128 and 35 <= y <= 148):
                    raise SystemExit(f"{s['call']}: {x:.1f} {y:.1f} off the paper")
                if USED is not None and USED[int(round(y)), int(round(x))]:
                    raise SystemExit(f"{s['call']}: {x:.1f} {y:.1f} near old ink")


def main():
    steps, problems = build()
    check(steps)
    print('problems', problems)
    for s in steps:
        print(s['call'], s['holder'], s['name'], 'tip', s.get('tip'), 'drop', s.get('drop'), 'press', s['press'],
              'feed', s['feed'], len(s['paths']), 'strokes')
    if '--go' not in sys.argv:
        return
    t0 = time.monotonic()
    box = {}

    def progress(live):
        if live.done % 5 == 0:
            print(f'{round(time.monotonic() - t0)} s: {live.done}/{live.total} {live.touches}', flush=True)
        if time.monotonic() - t0 > DEADLINE:
            live.stop = True
    strip = lv.load_strip(DATA / 'xy' / 'strip.json')
    try:
        live, log = lv.plot_job(lv.Moonraker(URL), steps, lv.Settings(), HERE, new=False, strip=strip,
                                progress=progress, hook=lambda l: box.update(live=l))
        print('done', round(time.monotonic() - t0), live.touches, live.lengths, log)
    except lv.Stopped:
        print('stopped at the time limit', round(time.monotonic() - t0), box['live'].done, box['live'].total)


if __name__ == '__main__':
    main()
