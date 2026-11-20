# 2026-11-20: first test card, black (42) + red (41), live with XY on the strip, on the used A5 sheet.
# PYTHONPATH=. .venv/bin/python notebooks/xmas-cards-20261115/plot_a5.py [card.svg] [--go [--resume | --same]]
# --same: on the sheet of the last run (its touches, its XY reference pen): e.g. card-a5-teal.svg over the card.
# --shift dx,dy --no-xy: a pen the strip can't measure (the Posca 4.3 mm off: posca_scan.py), shifted by hand.
# --demo: the buzzer's tunes at the phases, the empty head to 0, 0 at the end (for a video).
# card-a5-back*.svg: the back, the sheet turned head over heels (a5.py back()).
# Without --go: slices, checks the reach, writes the preview PNG (~/limn-shot/xmas-20261120) and the estimate.
import json
import math
import sys
import time
from pathlib import Path

import requests
from PIL import Image, ImageDraw

from plot import live as lv
from plot.emit import plot
from plot.job import Job, Obj, Placement

sys.path.insert(0, str(Path(__file__).resolve().parent))
import a5  # noqa: E402

HERE = Path(__file__).resolve().parent
DATA = HERE.parents[1] / '.plot-data'
URL = 'https://limn.nb.malow.im'
SHOTS = Path.home() / 'limn-shot' / 'xmas-20261120'
OUT = HERE / 'run-20261120'
GROUPS = {f'{p} {c}': {'tool': t} for c, t in ((a5.BLACK, 'T6'), (a5.RED, 'T7'), (a5.TEAL, 'T9'), (a5.GREEN, 'T5'))
          for p in ('fill', 'stroke')}
TEAL_PEN = {'pen': 'pc-1mr', 'color': a5.TEAL, 'name': '', 'width': None, 'use': None, 'holder': None, 'calibrate': False}
SETUP = 350                     # s: picks, strip, primes, undock (the 11-18/19 runs)


def tags():
    st = requests.get(f'{URL}/printer/objects/query', params={'limn': 'tools,tool_holder'}, timeout=5).json()['result']['status']['limn']
    here = set(st['tool_holder']['occupied'])
    return {h: {**t, 'here': int(h) in here} for h, t in st['tools'].items()}


def build(svg, shift=(0.0, 0.0)):
    base = json.loads((DATA / 'job.json').read_text())
    obj = Obj(id=svg.stem, svg=str(svg), groups=GROUPS, placement=Placement(x=a5.SHEET[0] + shift[0], y=a5.SHEET[1] + shift[1]))
    d = {**base, 'objects': [obj.model_dump()], 'program': [], 'tool_order': ['T6', 'T7', 'T9', 'T5'],
         'pens': {**base.get('pens', {}), 'T9': TEAL_PEN},
         'tool_overrides': {k: v for k, v in base.get('tool_overrides', {}).items() if k != 'T4'}}   # the UI's Lumocolor width
    job = Job(**d)
    job._root = HERE
    r, _ = plot(job, tags=tags())
    if r.unsafe:
        raise SystemExit(f'unsafe: {r.unsafe[:3]}')
    return lv.job_steps(r), r.problems


def check(steps):
    keep = (a5.NOTCH[0] - a5.EDGE, a5.NOTCH[1] - a5.EDGE)
    for s in steps:
        for p in s['paths']:
            for x, y in p:
                if not (a5.REACH[0] <= x <= a5.REACH[2] and a5.REACH[1] <= y <= a5.REACH[3]) or (x > keep[0] and y > keep[1]):
                    raise SystemExit(f"{s['call']}: ({x:.2f}, {y:.2f}) out of reach")


def seconds(steps):
    n = sum(len(s['paths']) for s in steps)
    mm = sum(math.dist(a, b) / (s['feed'] / 60) for s in steps for p in s['paths'] for a, b in zip(p, p[1:]))
    return SETUP * len(steps) / 2 + 1.5 * n + 1.85 * lv.touch_preview(steps)['touches'] + mm, n


def preview(steps, path, k=8, under=(), trim=a5.TRIM):
    '''as the user faces the plotter: up +Y; `under`: steps already on the sheet, pale'''
    x0, y0, x1, y1 = a5.SHEET
    im = Image.new('RGB', (round((x1 - x0) * k), round((y1 - y0) * k)), 'white')
    d = ImageDraw.Draw(im)
    at = lambda x, y: ((x - x0) * k, (y1 - y) * k)
    for b, col in ((a5.WINDOW, '#bbbbbb'), (a5.NOTCH, '#888888'), (trim, '#00a0ff')):
        d.rectangle([at(b[0], b[3]), at(b[2], b[1])], outline=col)
    pale = {a5.RED: '#f0b8c0', a5.TEAL: '#a8d8d8'}
    for s, faint in [(s, True) for s in under] + [(s, False) for s in steps]:
        c = str(s.get('color', '')).lower()
        col = pale.get(c, '#c8c8c8') if faint else (c if c in (a5.RED, a5.TEAL) else '#111111')
        w = max(1, round((0.7 if c == a5.TEAL else 0.2) * k))
        for p in s['paths']:
            d.line([at(*q) for q in p], fill=col, width=w)
    im.save(path)


def main():
    svg = next((Path(a).resolve() for a in sys.argv[1:] if a.endswith('.svg')), HERE / 'card-a5-test.svg')
    shift = tuple(float(v) for v in sys.argv[sys.argv.index('--shift') + 1].split(',')) if '--shift' in sys.argv else (0.0, 0.0)
    steps, problems = build(svg, shift)
    check(steps)
    SHOTS.mkdir(parents=True, exist_ok=True)
    under = build(HERE / 'card-a5-test.svg')[0] if '--same' in sys.argv or 'teal' in svg.stem else ()
    preview(steps, SHOTS / f'{svg.stem}-preview.png', under=under, trim=a5.BACK_TRIM if 'back' in svg.stem else a5.TRIM)
    est, n = seconds(steps)
    print('problems', [p for p in problems if not p.startswith('ink:')][:8])
    for s in steps:
        print(s['call'], s['holder'], s['name'], 'press', s['press'], 'feed', s['feed'], len(s['paths']), 'strokes')
    print(f"{n} strokes, {lv.touch_preview(steps)['touches']} touches, ~{est / 60:.1f} min")
    if '--go' not in sys.argv:
        return
    t0 = time.monotonic()

    def progress(l):
        if l.done % 20 == 0:
            print(f'{round(time.monotonic() - t0)} s: {l.done}/{l.total} {l.touches}', flush=True)
    strip = None if '--no-xy' in sys.argv else lv.load_strip(DATA / 'xy' / 'strip.json')
    OUT.mkdir(exist_ok=True)
    same = '--resume' in sys.argv or '--same' in sys.argv
    live, log = lv.plot_job(lv.Moonraker(URL), steps, lv.Settings(xy_side=True, demo='--demo' in sys.argv), OUT, new=not same, strip=strip,
                            resume='--resume' in sys.argv, progress=progress)
    print('done', round(time.monotonic() - t0), live.touches, live.lengths, log)


if __name__ == '__main__':      # the slicer's processes import this file
    main()
