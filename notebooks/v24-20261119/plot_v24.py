# 2026-11-19: limn 2.4 marked on paper: the toolhead board (red Micron 01 + black 005, small shapes drawn)
# and "limn 2.4" in the Stabilo, a live plot with the pens' XY by PROBE_XY on the strip (xy_side).
# PYTHONPATH=. .venv/bin/python notebooks/v24-20261119/plot_v24.py [--go]
import json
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
BOARD = HERE.parent / 'xy-20261119' / 'board' / 'cu' / 'toolhead.svg'
PENS = {'T5': ('mic-01', '#c8102e', 'T3'), 'T6': ('mic-005', '#1b1b1b', 'T0'), 'T7': ('stb-88', '#1f4fbf', 'T4')}
# block letters, 1 unit = 1 mm, y down, 6 high
GLYPHS = {
    'l': [[(0, 0), (0, 6)]], 'i': [[(0, 2), (0, 6)], [(0, 0.4), (0, 0.6)]],
    'm': [[(0, 6), (0, 2), (1.5, 2), (2, 2.5), (2, 6)], [(2, 2.5), (2.5, 2), (4, 2), (4, 6)]],
    'n': [[(0, 6), (0, 2), (2, 2), (2.5, 2.5), (2.5, 6)]],
    '2': [[(0, 1), (0.8, 0), (2.4, 0), (3, 0.8), (3, 2), (0, 6), (3, 6)]],
    '.': [[(0, 5.6), (0, 6)]], '4': [[(2.4, 6), (2.4, 0), (0, 4), (3.2, 4)]], ' ': [],
}
WIDTH = {'l': 1, 'i': 1, 'm': 5, 'n': 3.5, '2': 4, '.': 1.2, '4': 4, ' ': 2}


def text_paths(s, x0, y0):
    out, x = [], x0
    for ch in s:
        out += [[(x + px, y0 + py) for px, py in g] for g in GLYPHS[ch]]
        x += WIDTH[ch]
    return out


def title_svg():
    paths = text_paths('limn 2.4', 2, 2)
    d = ''.join('<path d="M' + ' L'.join(f'{x:g} {y:g}' for x, y in p) + '"/>' for p in paths)
    p = HERE / 'title.svg'
    p.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="34mm" height="10mm" viewBox="0 0 34 10">'
                 f'<g fill="none" stroke="#1f4fbf" stroke-width="0.4">{d}</g></svg>\n')
    return p


def build():
    d = json.loads((DATA / 'job.json').read_text())
    d['pens'] = {t: {**d['pens'].get('T5', {}), 'pen': pen, 'color': col, 'holder': None, 'use': use}
                 for t, (pen, col, use) in PENS.items()}
    board = Obj(id='board', svg=str(BOARD), scale=0.54, placement=Placement(x=45, y=70), groups={
        'fill #c83434': {'tool': 'T5'}, 'stroke #c83434': {'tool': 'T5'}, 'stroke #d0d2cd': {'tool': 'T6'},
        'fill #ffffff': {'mask': True}, 'stroke #ffffff': {}})
    title = Obj(id='title', svg=str(title_svg()), placement=Placement(x=50, y=118), groups={'stroke #1f4fbf': {'tool': 'T7'}})
    d.update(objects=[board.model_dump(), title.model_dump()], program=[], tool_order=None,
             draw={**d['draw'], 'link': 0.5, 'small': 'draw'})
    j = Job(**d)
    j._root = HERE
    st = requests.get(f'{URL}/printer/objects/query', params={'limn': 'tools,tool_holder'}, timeout=5).json()['result']['status']['limn']
    here = set(st['tool_holder']['occupied'])
    r, _ = plot(j, tags={h: {**t, 'here': int(h) in here} for h, t in st['tools'].items()})
    if r.unsafe:
        raise SystemExit(f'unsafe: {r.unsafe[:2]}')
    return lv.job_steps(r), r.problems


def main():
    steps, problems = build()
    print('problems', [p for p in problems if not p.startswith('ink:')][:6])
    for s in steps:
        pts = [q for p in s['paths'] for q in p]
        print(s['call'], s['holder'], s['name'], len(s['paths']), 'strokes', 'X %.1f-%.1f Y %.1f-%.1f' % (
            min(q[0] for q in pts), max(q[0] for q in pts), min(q[1] for q in pts), max(q[1] for q in pts)))
    if '--go' not in sys.argv:
        return
    t0 = time.monotonic()
    strip = lv.load_strip(DATA / 'xy' / 'strip.json')

    def progress(live):
        if live.done % 10 == 0:
            print(f'{round(time.monotonic() - t0)} s: {live.done}/{live.total} {live.touches}', flush=True)
    live, log = lv.plot_job(lv.Moonraker(URL), steps, lv.Settings(xy_side=True), HERE, new=True, strip=strip,
                            progress=progress)
    print('done', round(time.monotonic() - t0), live.touches, live.lengths, log)


if __name__ == '__main__':
    main()
