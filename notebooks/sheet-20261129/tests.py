# Test shapes cut in the sheet's blank space at harder settings (2026-11-29: 12-45 g only scored the coating;
# the sheet floats over two papers, the same 35 g took 0.35 mm of press here and 1.14 mm 3 mm away).
# Rounded rects 8 x 5 (r 1.5): force 50 / 65 / 80, deeper digs, and two shapes cut twice (the second in the
# first's groove). The knife's XY correction (cut.KNIFE_XY) applied; the dock returns the knife.
#   uv run python notebooks/sheet-20261129/tests.py PRINTED RUN [--go]
import json
import sys
import time
from pathlib import Path

import numpy as np
from shapely import affinity
from shapely.geometry import Point, box
from shapely.ops import unary_union

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from plot import knife, profile  # noqa: E402
from plot import live as lv  # noqa: E402
from plot import sheet as S  # noqa: E402
from plot.tools import Knife  # noqa: E402

from cut import DATA, KNIFE_XY, URL  # noqa: E402

W, H, R = 8.0, 5.0, 1.5
# name, grams, dig_max, passes
VARIANTS = [('50g', 50, 1.5, 1), ('65g', 65, 1.5, 1), ('80g', 80, 1.8, 1), ('50g x2', 50, 1.5, 2), ('65g x2', 65, 1.5, 2)]
# round 2 (user: only 65 g x2 cut cleanly, every rect came out a wedge: the sheet slides under the drag; ink
# scraped on travels -> hop 2, travel_clear 3): name, grams, dig_max, passes, the passes alternate direction
VARIANTS2 = [('65g x2', 65, 1.5, 2, False), ('65g x2 rev', 65, 1.5, 2, True), ('45g x3', 45, 1.5, 3, False),
             ('45g x3 rev', 45, 1.5, 3, True)]


def rounded(cx, cy):
    r = box(cx - W / 2 + R, cy - H / 2 + R, cx + W / 2 - R, cy + H / 2 - R).buffer(R, quad_segs=6)
    return np.asarray(r.exterior.coords)[:, :2]


def step(name, g, ring, dig_max):
    t = Knife(id='T3', d=0.5, cut='force', material=name, dig_g=g, band=(round(0.4 * g, 1), round(min(95.0, 1.4 * g), 1)),
              dig_max=dig_max)
    path = np.column_stack([ring, np.zeros(len(ring))])
    (cuts,) = knife.plan_force([path], t, start=tuple(path[0, :2]))
    return {'tool': 'T3', 'call': 'T3', 'holder': 44, 'press': 0.2, 'feed': t.ride_feed, 'kind': 'knife',
            'name': 'Sir Cuts-a-Lot', 'pen': 'knife-60', 'color': '#ff0000', 'inks': False, 'dxy': (0.0, 0.0),
            'length_from': t.reach, 'z': 0.0, 'force': knife.force(t), 'paths': [np.round(c, 4).tolist() for c in cuts]}


def spots(sheet, frame, half, turned, done, n):
    '''n spots (page mm) for the rects in this pass's reach, clear of stickers, marks and earlier test cuts.'''
    checks = S.check(sheet, DATA, frame)
    taken = [S.footprint([np.asarray(r) for r in c['cuts']]) for c in checks.values()]
    taken += [box(m['x'] - 4, m['y'] - 4, m['x'] + 4, m['y'] + 4) for m in S.marks(frame)]
    taken += [Point(u, v).buffer(5.0) for u, v in done]
    taken = unary_union(taken)
    # same ground as the stickers: off the clamped edges (12 mm) and off the purge band (hard under it: label 41
    # read 858 g/mm there, 30-100 elsewhere)
    purge = affinity.affine_transform(box(0, 150, 82.48, 195.12), frame.to_half(turned))
    inner = affinity.affine_transform(frame.window.buffer(-12), frame.to_half(turned))
    reg = frame.region(turned).buffer(-1.5).intersection(inner).difference(purge.buffer(3))
    reg = affinity.translate(reg, 0, half * S.HALF)
    x0, y0, x1, y1 = reg.bounds
    rect = box(-H / 2, -W / 2, H / 2, W / 2)     # the rects are W along bed X = the page's v (2026-11-29: was
                                                # the other way: round 2's three came out touching)
    out = []
    for y in np.arange(y0, y1, 0.5):
        for x in np.arange(x0, x1, 0.5):
            f = affinity.translate(rect, x, y)
            if reg.contains(f) and f.distance(taken) >= 1.5 and all(f.distance(affinity.translate(rect, a, b)) >= 3
                                                                    for a, b in out):
                out.append((float(x), float(y)))
                if len(out) == n:
                    return out
    return out


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    printed, run = args[0], Path(args[1])
    marks = json.loads((run / 'marks.json').read_text())
    m = np.array(marks['fit']['matrix'])
    sheet = S.Sheet.model_validate_json(Path(printed).read_text())
    frame = S.Frame(profile.load_machine('limn'))
    done = [tuple(c['page']) for f in ('crosses.json', 'tests.json', 'tests2.json') if (run / f).exists()
            for c in json.loads((run / f).read_text())]
    two = '--round2' in sys.argv
    variants = VARIANTS2 if two else [(*v, False) for v in VARIANTS]
    where = spots(sheet, frame, marks['half'] - 1, marks['pass_'] == 'B', done, len(variants))
    if len(where) < len(variants):
        sys.exit(f'only {len(where)} free spots for {len(variants)} shapes')
    st, plan = [], []
    for (name, g, dmax, passes, alt), (u, v) in zip(variants, where):
        c = m[:, :2] @ [u, v] + m[:, 2]
        ring = rounded(*(c - KNIFE_XY))
        for k in range(passes):
            st.append(step(f'sticker paper rect {name} pass {k + 1}', g, ring[::-1] if alt and k % 2 else ring, dmax))
        plan.append(dict(name=name, g=g, dig_max=dmax, passes=passes, alternate=alt, page=[u, v], bed=c.round(3).tolist()))
        print(f'{name:7} page ({u:6.1f}, {v:6.1f}) -> bed {c.round(2).tolist()}')
    s = lv.Settings(keep_tool=False, keep_knife=False, spacing=3.0, prime=False,
                    **(dict(hop=2.0, travel_clear=3.0) if two else {}))
    if '--go' not in sys.argv:
        from plot.livesim import Sim, grid_mesh
        sim = Sim(lambda x, y: 0.25, grid_mesh(lambda x, y: 0.0), s, stiff=60.0)
        live = lv.Live(sim, s)
        live.plot(st)
        print('sim:', live.touches, 'touches, undock:', 'UNDOCK' in sim.cmds)
        return
    (run / ('tests2.json' if two else 'tests.json')).write_text(json.dumps(plan, indent=1))
    t0 = time.monotonic()
    live, log = lv.plot_job(lv.Moonraker(URL), st, s, run / f'cut-tests{"2" if two else ""}-{time.strftime("%H%M%S")}', new=True,
                            progress=lambda l: print(f'{round(time.monotonic() - t0)} s: {l.done}/{l.total}', flush=True))
    print('done', round(time.monotonic() - t0), 's', live.touches, 'touches', live.jams, 'jams', log)


if __name__ == '__main__':
    main()
