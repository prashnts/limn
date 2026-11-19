# 2026-11-19: the toolhead board + a sampler of the slicer's settings on the used A5 sheet, each pen primed
# after its strip measure. Every tile is the same motif sliced apart. Ends by 15 min whatever happens.
# PYTHONPATH=. .venv/bin/python notebooks/xy-20261119/plot_board.py [--go]
import json
import math
import os
import sys
import time
from pathlib import Path

import requests
from PIL import Image, ImageDraw

from plot import live as lv
from plot.emit import plot
from plot.job import Job, Obj, Placement

HERE = Path(__file__).resolve().parent
DATA = HERE.parents[1] / '.plot-data'
URL = 'https://limn.nb.malow.im'
RED, BLACK = '#e00000', '#000000'
BUDGET = 14.5 * 60              # the estimate must fit this (it ran ~10% over the 11-18 plot)
DEADLINE = 14.8 * 60            # stops after the stroke it is on, the pen goes home
SETUP = 350                     # s: picks, strip, undock (the 11-18 run)
PITCH = 9.5
TILES = [(10 + PITCH * c, 44.5 + PITCH * r) for r in range(3) for c in range(6)]
TILES += [(4 + PITCH * c, 76 + PITCH * r) for c in range(2) for r in range(7)]
HATCH = {'fill': 'hatch', 'angle': 45}
LINK = 0.3                      # tiles: fewer pen lifts, so more of them fit (one tile has the job's 0.04)
VARIANTS = [
    ('base (concentric)', {}, {}), ('hatch 45', HATCH, {}), ('hatch 0', {**HATCH, 'angle': 0}, {}),
    ('hatch 90', {**HATCH, 'angle': 90}, {}), ('crosshatch', {**HATCH, 'fill': 'crosshatch'}, {}),
    ('concentric, no border', {'border': False}, {}),
    ('hatch, no border', {**HATCH, 'border': False}, {}), ('outline only', {'fill': 'none'}, {}),
    ('screen tone', {**HATCH, 'tone': 'screen'}, {}), ('overlap 0', {'overlap': 0.0}, {}), ('overlap 0.3', {'overlap': 0.3}, {}),
    ('hatch gap 0.5', HATCH, {'spacing': 0.5}), ('strokes as areas', {'stroke': 'width'}, {}), ('stroke auto', {'stroke': 'auto'}, {}),
    ('bleed 0', {'bleed': 0.0}, {}), ('bleed 0.3', {'bleed': 0.3}, {}), ('fill inset', {}, {'inset': True}),
    ('link 0.04, as the job', {'link': 0.04}, {}), ('overdraw cut', {'overdraw': 'cut'}, {}), ('layers', {'layers': True}, {}),
    ('dense exact', {'dense': 'exact'}, {}), ('small drawn', {'small': 'draw'}, {}), ('slow, feed 1200', {'feed': 1200}, {}),
]
FIRST = ['base (concentric)', 'hatch 45', 'crosshatch', 'outline only', 'screen tone', 'strokes as areas', 'overlap 0.3',
         'hatch gap 0.5', 'concentric, no border', 'hatch, no border', 'bleed 0.3', 'fill inset', 'slow, feed 1200']
VARIANTS.sort(key=lambda v: FIRST.index(v[0]) if v[0] in FIRST else len(FIRST))     # what fits: the most different first
# (x0, y0, x1, y1): ink already on the sheet, machine mm
USED = [(88, 119, 110, 140), (67, 43, 88, 63), (11, 34, 110, 42), (101, 54, 109, 62), (101, 94, 109, 102), (24, 73, 68, 115),
        (24, 115, 92, 153)]
LIMIT = (3, 35, 128, 148)


def motif():
    p = HERE / 'motif.svg'
    p.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="8mm" height="8mm" viewBox="0 0 8 8">'
                 f'<rect x="0.6" y="0.6" width="3" height="2" fill="{RED}"/><circle cx="6" cy="1.8" r="1.2" fill="{RED}"/>'
                 f'<g fill="none" stroke="{RED}"><path stroke-width="0.7" d="M2 2.6 V5 H6 V3"/><path stroke-width="0.2" d="M0.6 7.4 H3.4"/></g>'
                 f'<g fill="none" stroke="{BLACK}" stroke-width="0.15"><rect x="0.3" y="0.3" width="3.6" height="2.6"/><circle cx="6" cy="1.8" r="1.6"/></g>'
                 f'<rect x="4.6" y="6.1" width="2.8" height="1.4" fill="{BLACK}"/></svg>\n')
    return p


def tags():
    st = requests.get(f'{URL}/printer/objects/query', params={'limn': 'tools,tool_holder'}, timeout=5).json()['result']['status']['limn']
    here = set(st['tool_holder']['occupied'])
    return {h: {**t, 'here': int(h) in here} for h, t in st['tools'].items()}


def job_of(base, obj, draw=None):
    d = {**base, 'objects': [obj.model_dump()], 'draw': {**base['draw'], **(draw or {})}, 'program': [], 'tool_order': None}
    j = Job(**d)
    j._root = HERE
    return j


def sliced(base, obj, t, draw=None):
    r, _ = plot(job_of(base, obj, draw), tags=t)
    if r.unsafe:
        raise SystemExit(f'unsafe: {r.unsafe[:2]}')
    return {s['call']: s for s in lv.job_steps(r)}, r.problems


def zigzag(x0, y0, n=20, w=5.0, pitch=1.4):
    return [[round(x0 + (w if i % 2 else 0), 3), round(y0 + i * pitch, 3)] for i in range(n)]


def box(paths):
    pts = [q for p in paths for q in p]
    return min(q[0] for q in pts), min(q[1] for q in pts), max(q[0] for q in pts), max(q[1] for q in pts)


def check(paths, what):
    x0, y0, x1, y1 = box(paths)
    if x0 < LIMIT[0] or y0 < LIMIT[1] or x1 > LIMIT[2] or y1 > LIMIT[3]:
        raise SystemExit(f'{what}: {x0:.1f} {y0:.1f} {x1:.1f} {y1:.1f} is off the free paper')
    for u in USED:
        if x0 < u[2] and x1 > u[0] and y0 < u[3] and y1 > u[1]:
            raise SystemExit(f'{what}: {x0:.1f} {y0:.1f} {x1:.1f} {y1:.1f} meets ink at {u}')


def seconds(steps):
    n = sum(len(s['paths']) for s in steps)
    mm = sum(math.dist(a, b) / (s['feed'] / 60) for s in steps for p in s['paths'] for a, b in zip(p, p[1:]))
    return SETUP + 1.5 * n + 1.85 * lv.touch_preview(steps)['touches'] + mm, n


def build():
    base = json.loads((DATA / 'job.json').read_text())
    t = tags()
    board = Obj(id='board', svg=str(HERE / 'board/cu/toolhead.svg'), scale=0.54, placement=Placement(x=72, y=63.5), groups={
        'fill #c83434': {'tool': 'T5'}, 'stroke #c83434': {'tool': 'T5'}, 'stroke #d0d2cd': {'tool': 'T6'},
        'fill #ffffff': {'mask': True}, 'stroke #ffffff': {}})
    first, problems = sliced(base, board, t, {'link': 0.5})     # rings of a pad joined: 58 strokes, not 220
    calls = list(first)
    parts = {c: [{**first[c], 'part': 'board'}] for c in calls}
    for c in calls:
        check(first[c]['paths'], f'board {c}')
    legend = []
    m = motif()
    for k, (name, draw, group) in enumerate(VARIANTS[:len(TILES)]):
        x, y = TILES[k]
        groups = {f'{p} {c}': {'tool': pen, **(group if p == 'fill' else {})}
                  for c, pen in ((RED, 'T5'), (BLACK, 'T6')) for p in ('fill', 'stroke')}
        o = Obj(id=f'v{k + 1}', svg=str(m), placement=Placement(x=x, y=y), groups=groups)
        got, prob = sliced(base, o, t, {'link': LINK, **draw})
        for c, st_ in got.items():
            check(st_['paths'], f'tile {k + 1} {name}')
            parts[c].append({**st_, 'part': f'{k + 1}'})
        legend.append({'n': k + 1, 'name': name, 'x': x, 'y': y, 'strokes': {c: len(s['paths']) for c, s in got.items()},
                       'problems': [p for p in prob if not p.startswith('ink:') and 'drawn anyway' not in p]})
    prime_at = {calls[0]: (112.0, 104.0), calls[1]: (120.0, 104.0)}
    for c in calls:
        z = zigzag(*prime_at[c])
        check([z], 'prime')
        parts[c].insert(0, {**first[c], 'paths': [z], 'feed': 1000.0, 'part': 'prime'})
    while True:                         # the last tiles go when it would not fit
        steps = [s for c in calls for s in parts[c]]
        est, n = seconds(steps)
        if est <= BUDGET or not legend:
            break
        drop = str(legend.pop()['n'])
        parts = {c: [s for s in ps if s['part'] != drop] for c, ps in parts.items()}
    return steps, legend, problems, est, n


def draw_legend(steps, legend):
    k = 8
    im = Image.new('RGB', (160 * k, 135 * k), 'white')
    d = ImageDraw.Draw(im)
    at = lambda x, y: ((150 - y) * k, (130 - x) * k)      # as the overhead camera: up +X, left +Y
    for u in USED:
        a, b = at(u[0], u[3]), at(u[2], u[1])
        d.rectangle([a, (b[0], b[1])] if a[1] <= b[1] else [(a[0], b[1]), (b[0], a[1])], fill='#eeeeee')
    for s in steps:
        col = '#c8102e' if s['call'] == steps[0]['call'] else '#111111'
        for p in s['paths']:
            d.line([at(*q) for q in p], fill=col, width=1)
    for v in legend:
        d.text(at(v['x'] + 9.2, v['y'] + 8), str(v['n']), fill='#0040c0')
    im.save(Path(os.environ.get('LIMN_SHOTS', Path.home() / 'limn-shot')) / 'board-20261119-legend.png')


def main():
    steps, legend, problems, est, n = build()
    (HERE / 'legend.json').write_text(json.dumps(legend, indent=1) + '\n')
    draw_legend(steps, legend)
    print('board problems', [p for p in problems if not p.startswith('ink:') and 'drawn anyway' not in p])
    print(f'{len(legend)} tiles, {n} strokes, ~{est / 60:.1f} min')
    for s in steps:
        if s['part'] in ('prime', 'board'):
            print(s['part'], s['call'], s['holder'], s['name'], 'press', s['press'], 'feed', s['feed'], len(s['paths']), 'strokes', [round(v, 1) for v in box(s['paths'])])
    for v in legend:
        print(v['n'], v['name'], v['strokes'], v['problems'][:1])
    if '--go' not in sys.argv:
        return
    for s in steps:
        s.pop('part')
    t0 = time.monotonic()
    box_ = {}

    def hook(live):
        box_['live'] = live

    def progress(l):
        if l.done % 10 == 0:
            print(f'{round(time.monotonic() - t0)} s: {l.done}/{l.total} {l.touches}', flush=True)
        if time.monotonic() - t0 > DEADLINE:
            l.stop = True
    strip = lv.load_strip(DATA / 'xy' / 'strip.json')
    try:
        live, log = lv.plot_job(lv.Moonraker(URL), steps, lv.Settings(), HERE, new=True, strip=strip, progress=progress, hook=hook)
        print('done', round(time.monotonic() - t0), live.touches, live.lengths, log)
    except lv.Stopped:
        print('stopped at the time limit', round(time.monotonic() - t0), box_['live'].done, box_['live'].total)


if __name__ == '__main__':      # the slicer's processes import this file
    main()
