# 2026-11-25 night: the run-15 board back on the bed (~1 mm), Kapton on, nothing drilled. Fiducials by the knife
# itself: 2.5 mm squares cut by force (20 g: the 11-24 lines ladder's best) on waste spots, weeded by the user,
# seen by IR Top with the copper -> the board's move in the knife's own frame (photo.py), then the windows.
# PYTHONPATH=../../..:. ../../../.venv/bin/python fid.py [--go]   (no --go: the simulator)
import sys
import time
from pathlib import Path

import numpy as np
from shapely.geometry import box

from plot import knife, live as lv
from plot.tools import Knife

URL = 'https://limn.nb.malow.im'
HERE = Path(__file__).parent
CALL, HOLDER = ('M400', None) if '--manual' in sys.argv else ('T2', 43)   # M400: docked by hand (DOCK_MANUAL), no dock
G = 20.0
SIDE = 2.5
FIDS = [(55.0, 76.25), (61.0, 76.25), (60.0, 109.0), (87.85, 32.85), (87.5, 56.4), (88.3, 108.0)]   # centres
# 23:40: panel squares cut (3-5); the gap square (60, 51) had ~1.5 mm to copper with the board ~1 mm off: two in
# the Zero window instead. (60, 109) on the purge strip's waste copper at 12 g: is that enough for Kapton on copper
# without a scrape (20 g kiss-cuts on FR4 with no mark, but scraped the copper under the cut)?
GRAMS = {2: 12.0}
DXY = (0.0, 0.0)            # the windows use the same: one frame


def tool(g=G):
    # ride_above 0.5 (default 0.05): the touches read the clad pressed, the surface sits up to ~0.3 higher; at 0.05
    # rides stuck at the press's floor at 24-27 g (00:10, panel run 1); redig_max 15: a dip digs again, no window left
    return Knife(id=CALL, d=0.5, cut='force', material=f'kapton on etched clad {g}g', dig_g=g,
                 band=(round(0.6 * g, 1), round(1.5 * g + 2, 1)), dig_max=0.6, ride_above=0.5, redig_max=15)


def step(paths, g=G, weight=None):
    '''weight(x, y): the force's weight where the blade's tip is (knife.weigh), e.g. lighter over copper'''
    t = tool(g)
    (cuts,) = knife.plan_force(paths, t, start=tuple(paths[0][0, :2]))
    if weight is not None:
        cuts = [knife.weigh(c, weight, t.d) for c in cuts]
    return {'tool': 'T2', 'call': CALL, 'holder': HOLDER, 'press': 0.2, 'feed': t.ride_feed, 'kind': 'knife',
            'name': 'Sir Cuts-a-Lot', 'pen': 'knife-60', 'color': '#ff0000', 'inks': False, 'dxy': DXY,
            'length_from': t.reach, 'z': 0.0, 'force': knife.force(t), 'paths': [np.round(c, 4).tolist() for c in cuts]}


def ring(geom):
    return [np.column_stack([np.asarray(geom.exterior.coords), np.zeros(len(geom.exterior.coords))])]


def squares():
    return [step(ring(box(x - SIDE / 2, y - SIDE / 2, x + SIDE / 2, y + SIDE / 2)), GRAMS.get(k, G))
            for k, (x, y) in enumerate(FIDS)]


def run(st, name):
    s = lv.Settings(keep_tool=True, spacing=3.0, ui=True)
    if '--go' not in sys.argv:
        from plot.livesim import Sim, grid_mesh
        sim = Sim(lambda x, y: 0.25, grid_mesh(lambda x, y: 0.0), s, stiff=60.0)
        live = lv.Live(sim, s)
        live.plot(st)
        print('sim:', live.touches, 'touches,', len(sim.guards), 'guarded moves, undock:', 'UNDOCK' in sim.cmds,
              'cmds:', [c for c in sim.cmds if c.startswith(('T', 'DOCK'))][:5])
        return
    t0 = time.monotonic()
    live, log = lv.plot_job(lv.Moonraker(URL), st, s, HERE / name, new=True,
                            progress=lambda l: print(f'{round(time.monotonic() - t0)} s: {l.done}/{l.total}', flush=True))
    print('done', round(time.monotonic() - t0), 's', live.touches, 'touches', live.jams, 'jams', log)


if __name__ == '__main__':
    which = 'cam' if 'cam' in sys.argv else 'panel'
    st = [s_ for s_, (x, y) in zip(squares(), FIDS) if (x > 76) == (which == 'panel')]
    for s_ in st:
        p = np.array([q for path in s_['paths'] for q in path])
        print([round(v, 2) for v in (p[:, 0].min(), p[:, 0].max(), p[:, 1].min(), p[:, 1].max())])
    run(st, f'run-fid-{which}')
