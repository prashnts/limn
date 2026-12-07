'''Closed-loop test 1 (2026-11-27): red Micron 01 (T0, holder 41) by force, under the loupe.
3 crosses (8 g, F1000) to tie camera + sheet, then cells: force (rows along X) x feed (columns along Y).
Cell at (cx, cy): line +Y 10 mm at x=cx, line +X 7 mm at y=cy+12, circle r2 at (cx+5.5, cy+5).'''
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / 'fast-20261126'))
from common import lv, run3, settings, step     # noqa: E402

FORCES = (3.0, 6.0, 10.0, 15.0, 20.0)
FEEDS = (500, 1000, 2000, 4000)
X0, Y0, DX, DY = 28.0, 100.0, 11.0, 17.0
CROSSES = [(24.0, 92.0), (92.0, 112.0), (24.0, 166.0)]   # a 4th at (24, 172) half drawn: BED_A5 low area ends at Y172
OUT = HERE / 'sheet'


def cross(x, y, a=3.0):
    return [[(x - a, y), (x + a, y)], [(x, y - a), (x, y + a)]]


def cell(cx, cy):
    circ = [(cx + 5.5 + 2 * math.cos(t * math.pi / 8), cy + 5 + 2 * math.sin(t * math.pi / 8)) for t in range(17)]
    return [[(cx, cy), (cx, cy + 10)], [(cx, cy + 12), (cx + 7, cy + 12)], circ]


def cells():
    for i, g in enumerate(FORCES):
        for j, f in enumerate(FEEDS):
            yield g, f, X0 + DX * i, Y0 + DY * j


def job():
    steps = [step(sum((cross(*c) for c in CROSSES), []), feed=1000, ride_g=8.0)]
    steps += [step(cell(cx, cy), feed=f, ride_g=g) for g, f, cx, cy in cells()]
    return steps


if __name__ == '__main__':
    steps = job()
    if sys.argv[1:] == ['resume']:       # after the guard stop at the old 3rd cross: that cross again, then the cells
        steps = [step(cross(*CROSSES[2]), feed=1000, ride_g=8.0)] + steps[1:]
    if sys.argv[1:] in (['go'], ['resume']):
        OUT.mkdir(exist_ok=True)
        s = settings(mesh_force_g=8.0)
        mo = lv.Moonraker('https://limn.nb.malow.im')
        live, log = lv.plot_job(mo, steps, s, OUT, new=sys.argv[1] == 'go', setup=run3.net_retry,
                                progress=lambda l: print(f'{l.done}/{l.total} strokes, {l.touches} touches', flush=True))
        print('done', live.done, 'log', log)
    else:
        json.dump(steps, open(HERE / 'run1-steps.json', 'w'))
        xs = [p[0] for s_ in steps for q in s_['paths'] for p in q]; ys = [p[1] for s_ in steps for q in s_['paths'] for p in q]
        print(len(steps), 'steps', sum(len(s_['paths']) for s_ in steps), 'strokes, bbox X', min(xs), max(xs), 'Y', min(ys), max(ys))
