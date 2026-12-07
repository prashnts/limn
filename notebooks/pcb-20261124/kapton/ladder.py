# 2026-11-24: kapton (25 mm tape) on the etched scrap (run-3 board, X ~70-104 Y ~12-112), its flat part, before
# the camera board's mask: a force ladder of 4 mm closed squares, knife-60 in holder 42 (T1), cut by force
# through plot.live's ride (as notebooks/knife-20261121/sheet.py). Peel: the least force that frees the kapton
# and doesn't score the copper under it -> materials.toml kapton-on-copper.
# PYTHONPATH=../../..:. ../../../.venv/bin/python ladder.py [clad|lines] [--go]   (no --go: the simulator)
import sys
import time
from pathlib import Path

import numpy as np
from shapely.geometry import box

from plot import knife, live as lv
from plot.tools import Knife

URL = 'https://limn.nb.malow.im'
HERE = Path(__file__).parent
FORCES = [2, 3, 4, 6, 8, 12]
CORNERS = [(84, 58), (84, 66), (84, 74), (92, 58), (92, 66), (92, 74)]   # the flat part (photo 22:27)
BOX = (80, 54, 100, 82)
LINES = 'lines' in sys.argv     # 00:xx: lines across the scrap's top band (copper pads/pours under the kapton,
if LINES:                       #   X ~74-81 from the 22:27 photo), each from X82 to X75 (the knife cuts -X)
    FORCES = [4, 6, 8, 12, 16, 20]
    CORNERS = [(82.0, 56.0 + 4 * k) for k in range(6)]
    BOX = (74, 54, 84, 78)
if 'clad' in sys.argv:      # 23:5x: on the new clad's blank copper (waste, etched away): a score line shows
    FORCES = [4, 6, 8, 12, 16, 20]
    CORNERS = [(47, 96), (47, 106), (47, 116), (57, 96), (57, 106), (57, 116)]
    BOX = (44, 92, 64, 124)
SIDE, DIG_MAX = 4.0, 0.6                    # the knife's default; 22:39's 2 g = touches 2-3.5 mm in the air (fixed: seek)


def band(g):
    if 'clad' in sys.argv or LINES:  # the ride held near g (the scrap's rode 10-20 g whatever g: band up to 25)
        return (round(max(1.0, 0.6 * g), 1), round(1.5 * g + 2, 1))
    return (round(max(1.5, 0.4 * g), 1), round(min(60.0, max(25.0, 3 * g)), 1))


def ring(geom):
    return [np.column_stack([np.asarray(r.coords), np.zeros(len(r.coords))]) for r in [*geom.interiors, geom.exterior]]


def step(g, x, y):
    t = Knife(id='T1', d=0.5, cut='force', material=f'kapton on etched clad {g}g', dig_g=g, band=band(g),
              dig_max=DIG_MAX)
    if LINES:
        paths = [np.array([[x, y, 0.0], [x - 7.0, y, 0.0]])]
    else:
        paths = ring(box(x, y, x + SIDE, y + SIDE))
    (cuts,) = knife.plan_force(paths, t, start=tuple(paths[0][0, :2]))
    return {'tool': 'T1', 'call': 'T1', 'holder': 42, 'press': 0.2, 'feed': t.ride_feed, 'kind': 'knife',
            'name': 'Sir Cuts-a-Lot', 'pen': 'knife-60', 'color': '#ff0000', 'inks': False, 'dxy': (0.0, 0.0),
            'length_from': t.reach, 'z': 0.0, 'force': knife.force(t), 'paths': [np.round(c, 4).tolist() for c in cuts]}


def main():
    st = [step(g, x, y) for g, (x, y) in zip(FORCES, CORNERS)]
    for s_ in st:
        pts = np.array([p for path in s_['paths'] for p in path])
        assert BOX[0] <= pts[:, 0].min() and pts[:, 0].max() <= BOX[2] and BOX[1] <= pts[:, 1].min() and pts[:, 1].max() <= BOX[3]
    print(f'{len(st)} squares, forces {FORCES}')
    s = lv.Settings(keep_tool=True, spacing=3.0, ui=True)
    if '--go' not in sys.argv:
        from plot.livesim import Sim, grid_mesh
        sim = Sim(lambda x, y: 0.25, grid_mesh(lambda x, y: 0.0), s, stiff=60.0)
        live = lv.Live(sim, s)
        live.plot(st)
        print('sim:', live.touches, 'touches,', len(sim.guards), 'guarded moves, undock:', 'UNDOCK' in sim.cmds)
        return
    t0 = time.monotonic()
    live, log = lv.plot_job(lv.Moonraker(URL), st, s, HERE / ('run-ladder-clad' if 'clad' in sys.argv else 'run-ladder-lines' if LINES else 'run-ladder'), new=True,
                            progress=lambda l: print(f'{round(time.monotonic() - t0)} s: {l.done}/{l.total}', flush=True))
    print('done', round(time.monotonic() - t0), 's', live.touches, 'touches', live.jams, 'jams', log)


if __name__ == '__main__':
    main()
