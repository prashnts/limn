# 2026-11-20: the Posca (T4, holder 45) found no rim on the strip (its tip lands > ~1.5 mm off). A coarse scan
# across square A: drop touches every STEP along machine X (at A's Y) and along Y (at A's X); the pocket's two
# edges in each -> where this pen sees A's centre, against the sheet's reference pen (sheet.json xy_ref 'a').
# PYTHONPATH=. .venv/bin/python notebooks/xmas-cards-20261115/posca_scan.py
import json
import time
from pathlib import Path

from plot import live as lv

URL = 'https://limn.nb.malow.im'
HERE = Path(__file__).parent
A = (99.981, 160.123)           # square A, 8 x 8, 1.9 deep (plot-data/xy/strip.json)
STEP = 0.5
RANGE = {'x': (-5.5, 7.0), 'y': (-7.0, 7.0)}   # x: square B's edge is 6.1 off on -X
TOP = 3.8833                    # this pen's strip top (its xy_top, 10:56)
SAFE = 6.0
out = HERE / 'run-20261120' / f"scan-{time.strftime('%H%M%S')}.jsonl"
log = out.open('w')
p = lv.Moonraker(URL)
ref = json.loads((HERE / 'run-20261120' / 'sheet.json').read_text())['xy_ref']


def note(**kw):
    log.write(json.dumps({'t': round(time.time(), 2), **kw}) + '\n')
    log.flush()


def line(axis):
    '''touches along `axis` through A -> [(u, z)]'''
    out_, top = [], TOP
    lo, hi = RANGE[axis]
    for i in range(int(round((hi - lo) / STEP)) + 1):
        u = lo + i * STEP
        x, y = (A[0] + u, A[1]) if axis == 'x' else (A[0], A[1] + u)
        start = top + 0.3
        z = p.probe(pre=f'G1 Z{start:.3f} F300\nG1 X{x:.3f} Y{y:.3f} F3000')
        p.run(f'G1 Z{start:.3f} F300')
        out_.append((round(u, 3), round(z, 4)))
        note(kind='touch', axis=axis, u=u, x=x, y=y, z=z)
    return out_, top


def edges(pts, top, deep=0.5):
    '''where the tip falls in (first and last u deeper than `deep` under the top), halfway between touches'''
    ins = [i for i, (_, z) in enumerate(pts) if top - z > deep]
    lo, hi = ins[0], ins[-1]
    return (pts[lo - 1][0] + pts[lo][0]) / 2, (pts[hi][0] + pts[hi + 1][0]) / 2


p.run('G90\nLAZY_HOME\nT4\nLRT_PROBE_TIP TIP=pen')
p.run(f'G1 Z{SAFE} F300\nG1 X{A[0] + RANGE["x"][0]:.3f} Y{A[1]:.3f} F6000\nG1 Z{TOP + 0.3:.3f} F300\nM400')
res = {}
for axis in ('x', 'y'):
    pts, top = line(axis)
    lo, hi = edges(pts, top)
    res[axis] = {'lo': lo, 'hi': hi, 'width': hi - lo, 'mid': (lo + hi) / 2, 'top': top}
    print(axis, ' '.join(f'{top - z:.1f}' for _, z in pts), res[axis], flush=True)
    p.run(f'G1 Z{SAFE} F300\nG1 X{A[0]:.3f} Y{A[1] + RANGE["y"][0]:.3f} F6000\nG1 Z{TOP + 0.3:.3f} F300\nM400')
a = (A[0] + res['x']['mid'], A[1] + res['y']['mid'])
d = (round(a[0] - ref['a'][0], 3), round(a[1] - ref['a'][1], 3))
note(kind='result', res=res, a=a, ref=ref['a'], d=d)
print(f'posca sees A at {a[0]:.3f}, {a[1]:.3f}; the reference ({ref.get("tool")}) at {ref["a"]}: shift the drawing by {d}')
p.run(f'G1 Z{SAFE} F300\nUNDOCK\nLRT_PROBE_TIP TIP=probe')
