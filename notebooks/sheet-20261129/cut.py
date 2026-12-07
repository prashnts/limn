# A printed sheet's half cut by force: its stickers in this pass, their cuts through the marks' fit (marks.py).
#   uv run python notebooks/sheet-20261129/cut.py PRINTED RUN (ladder | all G | only ID,ID G) [--go]
# RUN: marks.py's folder (half, pass, fit). ladder: the holder labels 41-45 at 12-30 g (peel: which force
# frees the face only). Knife-60 in holder 44 (T3), picked and returned by the dock. No --go: the simulator only.
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
from shapely.geometry import LineString

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from plot import knife, profile  # noqa: E402
from plot import live as lv  # noqa: E402
from plot import sheet as S  # noqa: E402
from plot.tools import Knife  # noqa: E402

URL = 'https://limn.nb.malow.im'
HERE = Path(__file__).parent
DATA = Path(__file__).resolve().parents[2] / '.plot-data' / 'sheet'
LADDER = {'holder-41': 12, 'holder-42': 16, 'holder-43': 20, 'holder-44': 25, 'holder-45': 30}
KNIFE_XY = (0.0, 0.0)       # the knife's +1.25 / +0.97 (two test crosses) is in holder 44's tag since 2026-11-29
                            # 17:50: live.knife_dxy moves by it (was applied here before)


def band(g):
    return (round(max(1.5, 0.4 * g), 1), round(min(60.0, max(25.0, 3 * g)), 1))


def step(name, g, rings, dig_max=0.6):
    t = Knife(id='T3', d=0.5, cut='force', material=name, dig_g=g, band=band(g), dig_max=dig_max)
    paths = [np.column_stack([r, np.zeros(len(r))]) for r in rings]
    (cuts,) = knife.plan_force(paths, t, start=tuple(paths[0][0, :2]))
    return {'tool': 'T3', 'call': 'T3', 'holder': 44, 'press': 0.2, 'feed': t.ride_feed, 'kind': 'knife',
            'name': 'Sir Cuts-a-Lot', 'pen': 'knife-60', 'color': '#ff0000', 'inks': False, 'dxy': (0.0, 0.0),
            'length_from': t.reach, 'z': 0.0, 'force': knife.force(t), 'paths': [np.round(c, 4).tolist() for c in cuts]}


def stickers(printed, run):
    '''This half's stickers its pass cuts: {id: (name, [bed rings])}; and the ones left out, why.'''
    sheet = S.Sheet.model_validate_json(Path(printed).read_text())
    marks = json.loads((run / 'marks.json').read_text())
    frame = S.Frame(profile.load_machine('limn'))
    m = np.array(marks['fit']['matrix'])
    checks = S.check(sheet, DATA, frame)
    reach = frame.knife.buffer(-0.3)
    out, left = {}, {}
    for it in sheet.items:
        c = checks[it.id]
        if c['half'] != marks['half'] - 1 or marks['pass_'] not in c['fits'] or c['problems']:
            continue
        rings = [np.asarray(r) @ m[:, :2].T + m[:, 2] - KNIFE_XY for r in c['cuts']]
        if not all(reach.contains(LineString(r)) for r in rings):
            left[it.id] = 'out of reach after the fit'
            continue
        out[it.id] = (it.name, rings)
    return out, left


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('printed')
    ap.add_argument('run')
    ap.add_argument('what', choices=('ladder', 'all', 'only'))
    ap.add_argument('rest', nargs='*')
    ap.add_argument('--go', action='store_true')
    ap.add_argument('--dig-max', type=float, default=0.6, help='mm the blade may go past the touch to reach its force')
    a = ap.parse_args()
    run = Path(a.run)
    found, left = stickers(a.printed, run)
    for k, why in left.items():
        print(f'left out: {k}: {why}')
    if a.what == 'ladder':
        st = [step(f'sticker paper {g}g ({k})', g, found[k][1], a.dig_max) for k, g in LADDER.items() if k in found]
    else:
        g = float(a.rest[-1])
        ids = a.rest[0].split(',') if a.what == 'only' else [k for k in found if k not in LADDER]
        st = [step(f'sticker paper {g}g ({k})', g, found[k][1], a.dig_max) for k in ids]
    print(f'{a.what}: {len(st)} stickers: {", ".join(s["force"]["material"] for s in st)}')
    s = lv.Settings(keep_tool=False, keep_knife=False, spacing=3.0, prime=False)     # the dock returns the knife (2026-11-29)
    if not a.go:
        from plot.livesim import Sim, grid_mesh
        sim = Sim(lambda x, y: 0.25, grid_mesh(lambda x, y: 0.0), s, stiff=60.0)
        live = lv.Live(sim, s)
        live.plot(st)
        print('sim:', live.touches, 'touches,', len(sim.guards), 'guarded moves, undock:', 'UNDOCK' in sim.cmds)
        return
    t0 = time.monotonic()
    live, log = lv.plot_job(lv.Moonraker(URL), st, s, run / f'cut-{a.what}-{time.strftime("%H%M%S")}', new=True,
                            progress=lambda l: print(f'{round(time.monotonic() - t0)} s: {l.done}/{l.total}', flush=True))
    print('done', round(time.monotonic() - t0), 's', live.touches, 'touches', live.jams, 'jams', log)


if __name__ == '__main__':
    main()
