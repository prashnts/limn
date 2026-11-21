# 2026-11-21: the stacks sheet (IMG_7729), knife-60 in holder 44 (seated by hand: keep_tool), cut by force
# through plot.live's ride (the plot tool's code). Machine mm from the photo: the strip's A pocket
# (99.981, 160.123), 22.45 px/mm, the frame's edge 0.6° (A-B centres skew: A is a pocket), +-1.5 mm.
# Phase 1: a force ladder of small closed squares per stack (peel: which force frees the top layer only),
# and the PLA CF label cut out whole at 25 g (thermal-label, verified). Phase 2 (after the peel): the copper
# stethoscope on piece 6, the sticker's logo.
# PYTHONPATH=../..:. ../../.venv/bin/python sheet.py [ladders|label|steth <g>] [--go]   (no --go: the simulator)
import sys
import time
from pathlib import Path

import numpy as np
from shapely.geometry import box

from plot import knife, live as lv
from plot.tools import Knife

URL = 'https://limn.nb.malow.im'
HERE = Path(__file__).parent

PIECES = {              # what is where (machine mm, x0, y0, x1, y1), from rect2 of IMG_7729
    'glass': (12, 113, 88, 145), 'cu-glass': (15, 116, 67, 142), 'kapton-cu-glass': (15, 116, 38, 142),
    'kapton-glass': (67, 113, 88, 145),
    'p2-cu': (14, 67, 41, 110), 'p2-kapton': (22.5, 67, 40, 110),
    'p3-cu': (51, 72, 80, 107),
    'p4-label': (18, 8, 54, 62), 'p4-border': (19, 18, 49, 56),
    'p5-sticker': (56, 6, 130, 56), 'p5-logo': (62, 14, 95, 50),
    'p6-cu': (81, 70, 111, 142.5),
}


def sq(x, y, side):
    return box(x, y, x + side, y + side)          # sharp: one swivel a corner


# stack: (forces, squares' corners, side, band rule, dig_max)
LADDERS = {
    'p6 copper on liner': ([4, 6, 8, 10, 12, 16], [(85, 75 + 7 * k) for k in range(6)], 4.0, 0.6),
    'p3 copper on kapton': ([4, 6, 8, 10, 12, 16], [(55, 78), (55, 86), (55, 94), (64, 78), (64, 86), (64, 94)], 4.0, 0.6),
    'p2 kapton on copper': ([2, 3, 4, 6, 8, 10], [(28, 72 + 6 * k) for k in range(6)], 4.0, 0.6),
    'glass copper': ([3, 4, 6, 8, 10, 12], [(44, 120), (44, 126), (44, 132), (54, 120), (54, 126), (54, 132)], 3.0, 0.3),
    'glass kapton on copper': ([2, 3, 4, 6, 8], [(22, 120), (22, 126), (22, 132), (30, 120), (30, 126)], 3.0, 0.3),
    'glass kapton': ([2, 3, 4, 6], [(75, 120 + 6 * k) for k in range(4)], 3.0, 0.3),
    'p4 label': ([12, 16, 20, 25, 30], [(22 + 6 * k, 11) for k in range(5)], 4.0, 0.6),
    'p5 vinyl sticker': ([8, 12, 16, 20, 25, 30], [(104, 12 + 6 * k) for k in range(6)], 4.0, 0.6),
}


def band(g):
    return (round(max(1.5, 0.4 * g), 1), round(min(60.0, max(25.0, 3 * g)), 1))


def ring(geom):
    rings = [*geom.interiors, geom.exterior]
    return [np.column_stack([np.asarray(r.coords), np.zeros(len(r.coords))]) for r in rings]


def step(name, g, shapes, dig_max):
    t = Knife(id='T3', d=0.5, cut='force', material=name, dig_g=g, band=band(g), dig_max=dig_max)
    paths = [r for s in shapes for r in ring(s)]
    (cuts,) = knife.plan_force(paths, t, start=tuple(paths[0][0, :2]))
    return {'tool': 'T3', 'call': 'T3', 'holder': 44, 'press': 0.2, 'feed': t.ride_feed, 'kind': 'knife',
            'name': 'Sir Cuts-a-Lot', 'pen': 'knife-60', 'color': '#ff0000', 'inks': False, 'dxy': (0.0, 0.0),
            'length_from': t.reach, 'z': 0.0, 'force': knife.force(t), 'paths': [np.round(c, 4).tolist() for c in cuts]}


def ladders():
    out = []
    for name, (forces, corners, side, dig_max) in LADDERS.items():
        for g, (x, y) in zip(forces, corners):
            out.append(step(f'{name} {g}g', g, [sq(x, y, side)], dig_max))
    return out


def label():
    '''The printed PLA CF label out whole, inside its border (25 g, thermal-label).'''
    return [step('p4 label cutout 25g', 25, [box(21.5, 17.5, 47.0, 54.0).buffer(-3).buffer(3, quad_segs=6)], 0.6)]


def bezier(*p, n=24):
    t = np.linspace(0, 1, n)[:, None]
    pts = [np.asarray(q, float) for q in p]
    while len(pts) > 1:                     # de Casteljau, all t at once
        pts = [(1 - t) * a + t * b for a, b in zip(pts[:-1], pts[1:])]
    return pts[0]


def stethoscope(w=2.0):
    '''A stethoscope, one connected piece (u right, v down, ~22 mm): earpieces, the U of the binaurals,
    the J of the tube up into the chestpiece's disc. Tubes w wide (copper this narrow still peels).'''
    from shapely.geometry import LineString, Point
    from shapely.ops import unary_union
    u_tube = bezier((4, 2), (3.5, 13), (12.5, 13), (12, 2))                  # the binaurals' U
    j_tube = np.vstack([bezier((8, 10.3), (8, 17), (9, 21.5), (13.5, 21.5)),
                        bezier((13.5, 21.5), (18.5, 21.5), (19, 17), (19, 12.5))])   # down, round, up
    parts = [LineString(u_tube).buffer(w / 2), LineString(j_tube).buffer(w / 2),
             Point(4, 1.6).buffer(1.4), Point(12, 1.6).buffer(1.4),            # earpieces
             Point(19, 9.5).buffer(3.4)]                                         # chestpiece
    return unary_union(parts).simplify(0.03)


def steth(g):
    '''On piece 6 (copper on its liner) under the ladder: machine X = 85 + v, Y = 116 + u.'''
    from shapely.affinity import affine_transform
    shape = affine_transform(stethoscope(), [0, 1, 1, 0, 85.0, 116.0])     # x = v + 85, y = u + 116
    return [step(f'p6 stethoscope {g:g}g', g, [shape], 0.6)]


def rest():
    '''After the 11:56 stop (the travel from piece 2 ran into the glass slide's edge: the slide stands
    ~1 mm over what was touched): the glass's ladders on, as a job of their own, then the label.'''
    st = ladders()
    first = next(i for i, s_ in enumerate(st) if s_['force']['material'].startswith('glass'))
    return st[first:] + label()


def traces():
    '''A thin-trace test on the glass slide's free copper (X34-43, Y116-138, IMG_7729 zoomed): 4 traces
    0.4/0.5/0.6/0.8 wide along Y, 16 long, pitch 1.6, a 1 x 2 pad at each end; each one closed outline,
    copper-on-glass (10 g, dig_max 0.3). Peel the copper between them.'''
    from shapely.ops import unary_union
    shapes = []
    for k, w in enumerate((0.4, 0.5, 0.6, 0.8)):
        x = 36.0 + 1.6 * k
        t = box(x - w / 2, 119.0, x + w / 2, 135.0)
        pads = [box(x - 0.5, 117.0, x + 0.5, 119.2), box(x - 0.5, 134.8, x + 0.5, 137.0)]
        shapes.append(unary_union([t, *pads]).buffer(0.1, quad_segs=2).buffer(-0.1, quad_segs=2))
    st = step('glass traces 10g', 10, shapes, 0.3)
    st['force']['band'] = [3.0, 30.0]
    return [st]


def main():
    what = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith('-') else 'ladders'
    g = float(sys.argv[2]) if what == 'steth' else None
    st = {'ladders': ladders, 'label': label, 'rest': rest, 'traces': traces, 'steth': lambda: steth(g)}[what]()
    for s_ in st:
        pts = np.array([p for path in s_['paths'] for p in path])
        assert pts[:, 0].max() <= 128 and pts[:, 1].max() <= 168, s_['force']['material']
    print(f'{what}: {len(st)} cuts')
    s = lv.Settings(keep_tool=True, spacing=3.0)
    if '--go' not in sys.argv:
        from plot.livesim import Sim, grid_mesh
        sim = Sim(lambda x, y: 0.25, grid_mesh(lambda x, y: 0.0), s, stiff=60.0)
        live = lv.Live(sim, s)
        live.plot(st)
        print('sim:', live.touches, 'touches,', len(sim.guards), 'guarded moves,', 'UNDOCK' in sim.cmds)
        return
    t0 = time.monotonic()
    live, log = lv.plot_job(lv.Moonraker(URL), st, s, HERE / f'run-{what}', new=True,
                            progress=lambda l: print(f'{round(time.monotonic() - t0)} s: {l.done}/{l.total}', flush=True))
    print('done', round(time.monotonic() - t0), 's', live.touches, 'touches', live.jams, 'jams', log)


if __name__ == '__main__':
    main()
