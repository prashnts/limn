# 2026-11-18: one live plot on the used A5 sheet, both pens measured on the touch strip first:
# the drawing again in clear paper + marks whose halves are drawn by different pens, 10-40 mm apart.
# A step where a line changes colour is what is left of the pens' offset.
# PYTHONPATH=. .venv/bin/python notebooks/xy-20261118/plot_once.py [--go]
import json
import sys
from pathlib import Path

import requests

from plot import live as lv
from plot.emit import plot
from plot.job import Job, Obj, Placement

HERE = Path(__file__).resolve().parent
DATA = HERE.parents[1] / '.plot-data'
URL = 'https://limn.nb.malow.im'
SITES = [(15, 38), (25, 38), (45, 38), (85, 38), (105, 38), (105, 58), (105, 98)]
ARM = 3.0


def marks():
    h = 110                             # an SVG's y runs against the machine's Y
    black = ''.join(f'<path d="M{x - ARM} {h - y} L{x} {h - y} L{x} {h - y + ARM}"/>' for x, y in SITES)
    red = ''.join(f'<path d="M{x + ARM} {h - y} L{x} {h - y} L{x} {h - y - ARM}"/>' for x, y in SITES)
    path = HERE / 'marks.svg'
    path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="130mm" height="{h}mm" viewBox="0 0 130 {h}">'
                    f'<g fill="none" stroke-width="0.25"><g stroke="#000000">{black}</g><g stroke="#e00000">{red}</g></g></svg>\n')
    return path


def job():
    d = json.loads((DATA / 'job.json').read_text())
    o = d['objects'][0]
    o['svg'] = str(DATA / o['svg'])
    o['placement'].update(x=70.0, y=45.0)
    m = Obj(id='marks', svg=str(marks()), placement=Placement(x=0, y=0),
            groups={'stroke #000000': {'tool': 'T6'}, 'stroke #e00000': {'tool': 'T5'}})
    d['objects'].append(m.model_dump())
    d['program'] = []
    j = Job(**d)
    j._root = HERE
    j.save(HERE / 'job.json')
    return j


def tags():
    st = requests.get(f'{URL}/printer/objects/query', params={'limn': 'tools,tool_holder'}, timeout=5).json()['result']['status']['limn']
    here = set(st['tool_holder']['occupied'])
    return {h: {**t, 'here': int(h) in here} for h, t in st['tools'].items()}


def main():
    result, _ = plot(job(), tags=tags())
    print('problems', result.problems)
    steps = lv.job_steps(result)
    for s in steps:
        xy = [p for path in s['paths'] for p in path]
        print(s['tool'], s['call'], s['holder'], s['name'], 'press', s['press'], 'feed', s['feed'], 'tip', s['tip'], 'drop', s['drop'],
              len(s['paths']), 'strokes', 'X %.1f-%.1f Y %.1f-%.1f' % (min(p[0] for p in xy), max(p[0] for p in xy), min(p[1] for p in xy), max(p[1] for p in xy)))
        art = [p for path in s['paths'] if all(65 < q[0] < 90 and 42 < q[1] < 65 for q in path) for p in path]
        print('  drawing', 'X %.1f-%.1f Y %.1f-%.1f' % (min(p[0] for p in art), max(p[0] for p in art), min(p[1] for p in art), max(p[1] for p in art)))
    if '--go' in sys.argv:
        strip = lv.load_strip(DATA / 'xy' / 'strip.json')
        live, log = lv.plot_job(lv.Moonraker(URL), steps, lv.Settings(), HERE, new=True, strip=strip,
                                progress=lambda l: print(f'{l.done}/{l.total} {l.touches}', flush=True) if l.done % 10 == 0 else None)
        print('done', live.touches, live.lengths, log)


if __name__ == '__main__':       # the slicer's processes import this file
    main()
