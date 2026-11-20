# 2026-11-20 night, the materials sheet (mats.py), step 0 with the knife (holder 44, 60° blade, seated by hand):
# 1. XY: two slits continuing the free pen cross at (12, 142) (plot_three, its arms 3 mm): a vertical one
#    over its top arm (X12, Y147-150) reads dx, a horizontal one right of it (Y142, X17-20) reads dy
#    (+: the slit lies right / up of the arm). 0.10 deep: score + 4 passes, as ticks.py.
# 2. Heights: PROBE touches with the knife's tip (twice a spot, the second counts) on each material and the
#    bare paper next to it. Run 1 (one paper spot each): the bed is ~1 mm out over the sheet (raw, no mesh),
#    useless. --edges: lines across an edge, 3 touches a side 1 mm apart, a line fitted to each side:
#    the step at the edge = thickness (and where the edge is). -> run-survey/edges.json
# PYTHONPATH=../../.. ../../../.venv/bin/python survey.py [--go] [--heights | --edges]
import json
import math
import statistics as stats
import sys
import time
from pathlib import Path

import numpy as np

from plot import knife, live as lv
from plot.tools import Knife

import mats

URL = 'https://limn.nb.malow.im'
OUT = Path(__file__).parent / 'run-survey'
SPOTS = {               # on each material, near its clean area's edges (a touch nicks <0.5 mm)
    'copper': [(105.0, 31.0), (116.0, 45.0), (105.0, 60.0)],
    'yellow': [(25.0, 66.0), (40.0, 66.0), (25.0, 40.0)],
    'black': [(60.0, 26.0), (88.0, 26.0), (88.0, 60.0)],
    '3m': [(88.0, 82.0), (109.0, 82.0), (88.0, 123.0)],
    'label': [(20.5, 114.0), (36.0, 114.0), (20.5, 136.5)],
    'label_kapton': [(20.5, 108.0), (35.0, 92.0), (56.0, 108.0)],
}


EDGES = {               # (material, the side on it, the side off it (paper unless said), the edge between)
    'copper A': ([(104, 36), (105, 36), (106, 36)], [(100.5, 36)], (101.4, 36)),   # the 2 mm paper gap left of it
    'copper B': ([(104, 52), (105, 52), (106, 52)], [(100.5, 52)], (101.4, 52)),
    'yellow': ([(38, 63), (38, 64.5), (38, 66)], [(38, 71.5), (38, 72.5), (38, 73.5)], (38, 69.0)),
    'black': ([(85, 64), (85, 65.5), (85, 67)], [(85, 70.5), (85, 71.5)], (85, 69.3)),
    '3m': ([(87, 90), (88, 90), (89, 90)], [(78, 90), (79, 90), (80, 90)], (83.0, 90)),
    'label': ([(19.5, 128.5), (20.5, 128.5), (21.5, 128.5)], [(13.5, 128.5), (14.5, 128.5), (15.5, 128.5)], (17.5, 128.5)),
    'label on kapton': ([(54, 102), (55, 102), (56, 102)], [(62.5, 102), (63.5, 102), (64.5, 102)], (60.0, 102)),
    'kapton': ([(62.5, 102), (63.5, 102), (64.5, 102)], [(69, 102), (70, 102), (71, 102)], (67.0, 102)),
}


def knife_tool():
    return Knife(id='T3', d=0.5, depth=0.1, passes=4, feed=1500)


def slits():
    t = knife_tool()
    shapes = [np.array([(12.0, 147.0, 0), (12.0, 150.0, 0)], float),      # dx
              np.array([(17.0, 142.0, 0), (20.0, 142.0, 0)], float)]      # dy (+X: knife.avoiding cuts it backwards)
    out = []
    for k, (press, cuts) in enumerate(knife.plan(shapes, t, start=(12.0, 147.0))):
        out.append({'tool': 'T3', 'call': 'T3', 'holder': 44, 'press': press, 'feed': knife.feed(t, k), 'kind': 'knife',
                    'name': 'Sir Cuts-a-Lot', 'pen': 'knife-60', 'color': '#ff0000', 'inks': False, 'dxy': (0.0, 0.0),
                    'length_from': t.reach, 'z': 0.0, 'pass': k + 1,
                    'paths': [np.round(np.column_stack([a[:, :2], lift]), 4).tolist() for a, lift in cuts]})
    return out


def heights(p, log):
    '''Each spot touched twice from 1 mm over the last touch (the first from 4: unknown ground).'''
    p.run('LRT_PROBE_TIP TIP=pen')
    frm, res = 4.0, {}
    spots = [(m, xy) for m, xys in SPOTS.items() for xy in [mats.PAPER[m], *xys]]
    for m, (x, y) in spots:
        p.run(f'G90\nG1 Z{frm + 1.0:.3f} F600\nG1 X{x:.3f} Y{y:.3f} F6000\nG1 Z{frm:.3f} F600')
        z = []
        for _ in range(2):
            z.append(p.probe(lift=0.0))
            p.run(f'G1 Z{z[-1] + 1.0:.3f} F600')
        frm = z[-1] + 1.0
        key = 'paper' if (x, y) == mats.PAPER[m] else 'on'
        res.setdefault(m, {'paper': None, 'on': []})
        if key == 'paper':
            res[m]['paper'] = z[-1]
        else:
            res[m]['on'].append(z[-1])
        log.write(json.dumps({'m': m, 'x': x, 'y': y, 'z': z, 't': time.time()}) + '\n')
        log.flush()
        print(f'{m:13s} {key:5s} X{x:6.1f} Y{y:6.1f}: {z[0]:.4f} {z[1]:.4f}', flush=True)
    p.run('G1 Z5 F600')
    for m, r in res.items():
        r['thick'] = round(stats.median(r['on']) - r['paper'], 4)
        r['spread'] = round(max(r['on']) - min(r['on']), 4)
        print(f'{m:13s} thickness {r["thick"]:.3f} (spread {r["spread"]:.3f})')
    (OUT / 'heights.json').write_text(json.dumps(res, indent=1) + '\n')


def edges(p, log):
    '''Each line's touches (each spot twice, the second counts; a line's first spot three times: after a
    travel it lands high), a straight line fitted to each side, the step where they meet the edge.'''
    p.run('LRT_PROBE_TIP TIP=pen')
    frm, res, seen = 4.0, {}, {}
    for name, (on, off, edge) in EDGES.items():
        z = {}
        for k, (x, y) in enumerate(on + off):
            if (x, y) in seen:
                z[(x, y)] = seen[(x, y)]
                continue
            p.run(f'G90\nG1 Z{frm + 1.0:.3f} F600\nG1 X{x:.3f} Y{y:.3f} F6000\nG1 Z{frm:.3f} F600')
            zs = []
            for _ in range(3 if k == 0 else 2):
                zs.append(p.probe(lift=0.0))
                p.run(f'G1 Z{zs[-1] + 0.6:.3f} F600')
            frm = zs[-1] + 0.6
            z[(x, y)] = seen[(x, y)] = zs[-1]
            log.write(json.dumps({'line': name, 'x': x, 'y': y, 'z': zs, 't': time.time()}) + '\n')
            log.flush()
            print(f'{name:16s} X{x:6.1f} Y{y:6.1f}: ' + ' '.join(f'{v:.4f}' for v in zs), flush=True)

        def at_edge(pts):
            d = [math.dist(q, edge) for q in pts]
            v = [z[q] for q in pts]
            if len(pts) == 1:
                return v[0]
            a, b = np.polyfit(d, v, 1)
            return float(b)
        res[name] = {'step': round(at_edge(on) - at_edge(off), 4), 'on': [z[q] for q in on], 'off': [z[q] for q in off]}
        print(f'{name:16s} step {res[name]["step"]:+.3f}', flush=True)
    p.run('G1 Z5 F600')
    (OUT / 'edges.json').write_text(json.dumps(res, indent=1) + '\n')


def main():
    for m, xys in SPOTS.items():
        assert mats.inside(m, xys, margin=0.5), m
    st = slits()
    for s in st:
        print(f"pass {s['pass']}: press {s['press']} F{s['feed']}, {[len(p) for p in s['paths']]} points")
    s = lv.Settings(keep_tool=True)
    if '--go' not in sys.argv:
        from plot.livesim import Sim, grid_mesh
        sim = Sim(lambda x, y: 0.25, grid_mesh(lambda x, y: 0.0), s)
        live = lv.Live(sim, s)
        live.plot(st)
        print('sim:', live.touches, 'touches, drags', len(sim.drags), 'UNDOCK' in sim.cmds)
        return
    OUT.mkdir(exist_ok=True)
    p = lv.Moonraker(URL)
    t0 = time.monotonic()
    if '--edges' in sys.argv:
        p.run(lv.start_script())
        with open(OUT / f'edges-{time.strftime("%Y%m%d-%H%M%S")}.jsonl', 'w') as log:
            edges(p, log)
        return
    if '--heights' not in sys.argv:
        live, logp = lv.plot_job(p, st, s, OUT, new=True,
                                 progress=lambda l: print(f'{round(time.monotonic() - t0)} s: {l.done}/{l.total}', flush=True))
        print('slits done', round(time.monotonic() - t0), 's', live.touches, 'touches', logp)
    else:
        p.run(lv.start_script())
    with open(OUT / f'heights-{time.strftime("%Y%m%d-%H%M%S")}.jsonl', 'w') as log:
        heights(p, log)
    print('done', round(time.monotonic() - t0), 's')


if __name__ == '__main__':
    main()
