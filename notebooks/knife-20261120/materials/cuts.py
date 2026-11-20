# 2026-11-20 night, the materials sheet (mats.py) with the knife (holder 44, 60° blade, seated by hand: keep_tool).
# Each material its own run (its own touches: run-<material>/), touches every 3 mm (the free-lying tapes are
# bowed: 3M sits ~0.8 over the paper, the yellow rises 0.3 in 3 mm, the copper 0.5 in 2 mm; survey.py --edges).
#   --ladder: 3 mm squares, each its own depth (score 0.02 + 0.02 steps at F1500), for a peel test: the depth
#             that frees the face + adhesive and leaves the liner.
#   --cut D:  the useful pieces at depth D (mm past the touch).
# PYTHONPATH=../../.. ../../../.venv/bin/python cuts.py <material> --ladder|--cut D [--go]
import sys
import time
from pathlib import Path

import numpy as np
from shapely.geometry import Point, box
from shapely.ops import unary_union

from plot import knife, live as lv
from plot.tools import Knife

import mats

URL = 'https://limn.nb.malow.im'
HERE = Path(__file__).parent
SQ = 3.0


def ring(geom):
    '''A shapely polygon's outline(s) as closed (x, y, 0) arrays, holes first.'''
    rings = [*geom.interiors, geom.exterior]
    return [np.column_stack([np.asarray(r.coords), np.zeros(len(r.coords))]) for r in rings]


def rbox(x0, y0, x1, y1, r=0.0):
    b = box(x0, y0, x1, y1)
    return b.buffer(-r).buffer(r, quad_segs=6) if r else b


def circle(x, y, d):
    return Point(x, y).buffer(d / 2, quad_segs=12)


def squares(corners):
    return [box(x, y, x + SQ, y + SQ) for x, y in corners]


def col(x, y0, n, pitch=3.8):
    return [(x, y0 + k * pitch) for k in range(n)]


def row(x0, y, n, pitch=3.8):
    return [(x0 + k * pitch, y) for k in range(n)]


# Ladders: square corners and their depths (shallow first)
LADDER = {
    'label': (row(20.5, 114.0, 4, 4.0) + row(20.5, 119.0, 3, 4.0), [0.06, 0.08, 0.10, 0.12, 0.14, 0.16, 0.18]),
    'label_kapton': (col(30.0, 92.5, 4) + col(34.5, 92.5, 3), [0.08, 0.10, 0.12, 0.14, 0.16, 0.18, 0.20]),
    '3m': (col(88.0, 82.0, 7), [0.12, 0.16, 0.20, 0.24, 0.28, 0.32, 0.36]),
    'yellow': (col(24.5, 20.0, 7), [0.10, 0.14, 0.18, 0.22, 0.26, 0.30, 0.34]),
    'copper': (row(104.5, 31.0, 6, 3.6), [0.06, 0.09, 0.12, 0.15, 0.18, 0.21]),
}


def warning():
    '''⚠ on the yellow: a 20 mm triangle (r1.5 corners), its ! cut out (comes off as holes).'''
    h = 20 * np.sqrt(3) / 2
    tri = [(26.0, 66.0), (46.0, 66.0), (36.0, 66.0 - h)]
    from shapely.geometry import Polygon
    t = Polygon(tri).buffer(-1.5).buffer(1.5, quad_segs=6)
    bar = rbox(34.9, 52.5, 37.1, 60.2, 1.0)
    dot = circle(36.0, 62.8, 2.4)
    return [bar, dot, t]


def copper():
    '''Traces (closed slots 10 mm) 0.3-1.5 wide, pads of SOIC-8 / SOT-23 / 0805 / 0603, an LED + R chain.'''
    out, x = [], 104.5
    for w in (0.3, 0.4, 0.5, 0.6, 0.8, 1.0, 1.5):
        out.append(box(x, 36.5, x + w, 46.5))
        x += w + 1.6
    cx, cy = 108.0, 55.5                                     # SOIC-8: 0.6 x 1.5 at 1.27, rows 5.4 apart
    for i in range(4):
        px = cx + (i - 1.5) * 1.27
        out += [box(px - 0.3, cy - 3.45, px + 0.3, cy - 1.95), box(px - 0.3, cy + 1.95, px + 0.3, cy + 3.45)]
    cx, cy = 114.0, 55.5                                     # SOT-23: 0.6 x 1.0, 1.9 apart, 2.2 across
    out += [box(cx - 1.25, cy + 0.6, cx - 0.65, cy + 1.6), box(cx + 0.65, cy + 0.6, cx + 1.25, cy + 1.6),
            box(cx - 0.3, cy - 1.6, cx + 0.3, cy - 0.6)]
    for cy, (w, l, c) in ((51.5, (1.0, 1.3, 0.95)), (56.0, (0.8, 0.95, 0.775))):     # 0805, 0603 across X
        out += [box(117.5 - c - w / 2, cy - l / 2, 117.5 - c + w / 2, cy + l / 2),
                box(117.5 + c - w / 2, cy - l / 2, 117.5 + c + w / 2, cy + l / 2)]
    # LED + R in series between two 3 x 3 pads, 0805 both, traces 0.8: three islands
    tr = lambda x0, y0, x1, y1: box(min(x0, x1) - 0.4, min(y0, y1), max(x0, x1) + 0.4, max(y0, y1))
    a = unary_union([box(122.5, 48.5, 125.5, 51.5), tr(124, 51.5, 124, 53.6), box(123.5, 53.6, 124.5, 54.9)])
    b = unary_union([box(123.5, 55.9, 124.5, 57.2), tr(124, 57.2, 124, 58.3), box(123.5, 58.3, 124.5, 59.6)])
    c = unary_union([box(123.5, 60.6, 124.5, 61.9), tr(124, 61.9, 124, 62.0)])
    out += [a, b, c]
    return out


def pieces(m):
    if m == 'yellow':
        return warning() + [circle(52.5, 63.0, 5.0), circle(58.0, 63.5, 3.0), circle(64.0, 62.5, 8.0), circle(64.0, 62.5, 5.0)]
    if m == '3m':
        return [circle(97.5, 86.5, 8.0), circle(106.0, 86.5, 8.0), rbox(93.0, 93.0, 101.0, 109.0, 1.5),
                circle(105.5, 99.0, 8.0), circle(105.5, 99.0, 4.0),
                rbox(93.0, 112.0, 97.0, 123.0, 1.0), rbox(99.0, 112.0, 103.0, 123.0, 1.0), rbox(105.0, 112.0, 109.0, 123.0, 1.0)]
    if m == 'label':
        return [rbox(20.0, 126.5, 30.0, 136.5, 1.0), rbox(32.0, 124.5, 38.0, 130.5, 1.0), rbox(32.5, 132.5, 36.5, 136.5, 0.8)]
    if m == 'copper':
        return copper()
    raise SystemExit(f'no pieces for {m} yet')


def step(t, k, press, cuts):
    return {'tool': 'T3', 'call': 'T3', 'holder': 44, 'press': press, 'feed': knife.feed(t, k), 'kind': 'knife',
            'name': 'Sir Cuts-a-Lot', 'pen': 'knife-60', 'color': '#ff0000', 'inks': False, 'dxy': (0.0, 0.0),
            'length_from': t.reach, 'z': 0.0,
            'paths': [np.round(np.column_stack([a[:, :2], lift]), 4).tolist() for a, lift in cuts]}


def steps(m, groups):
    '''groups: [(shapes, depth)], each planned on its own, shallow first.'''
    out = []
    for geoms, depth in groups:
        t = Knife(id='T3', d=0.5, depth=depth, passes=max(1, round(depth / 0.02)), feed=1500)
        shapes = [r for g in geoms for r in ring(g)]
        for k, (press, cuts) in enumerate(knife.plan(shapes, t, start=tuple(shapes[0][0, :2]))):
            out.append(step(t, k, press, cuts) | {'pass': k + 1, 'depth': depth})
    for s in out:
        pts = [p for path in s['paths'] for p in path]
        assert mats.inside(m, pts, margin=0.4), f'{m}: a cut leaves its clean area'
        assert max(p[0] for p in pts) <= mats.REACH_X, 'past the reach'
    return out


def main():
    m = sys.argv[1]
    if '--ladder' in sys.argv:
        corners, depths = LADDER[m]
        groups = [([g], d) for g, d in zip(squares(corners), depths)]
        tag = 'ladder'
    else:
        d = float(sys.argv[sys.argv.index('--cut') + 1])
        groups = [(pieces(m), d)]
        tag = f'cut{d:.2f}'
    st = steps(m, groups)
    print(f'{m} {tag}: {len(st)} passes, {sum(len(s["paths"]) for s in st)} cuts')
    s = lv.Settings(keep_tool=True, spacing=3.0)
    if '--go' not in sys.argv:
        from plot.livesim import Sim, grid_mesh
        sim = Sim(lambda x, y: 0.25, grid_mesh(lambda x, y: 0.0), s)
        live = lv.Live(sim, s)
        live.plot(st)
        print('sim:', live.touches, 'touches, drags', len(sim.drags), 'UNDOCK' in sim.cmds)
        return
    t0 = time.monotonic()
    live, log = lv.plot_job(lv.Moonraker(URL), st, s, HERE / f'run-{m}-{tag}', new=True,
                            progress=lambda l: print(f'{round(time.monotonic() - t0)} s: {l.done}/{l.total}', flush=True))
    print('done', round(time.monotonic() - t0), 's', live.touches, 'touches', live.jams, 'jams', log)


if __name__ == '__main__':
    main()
