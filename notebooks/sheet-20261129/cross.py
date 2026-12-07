# Test crosses cut in the sheet's blank space (this half, this pass): the knife's XY (where it really cuts)
# and a deeper force. Two crosses (6 mm arms), each at its force, dig_max 1.2; the dock returns the knife.
#   uv run python notebooks/sheet-20261129/cross.py PRINTED RUN [G G] [--go]
import json
import sys
import time
from pathlib import Path

import numpy as np
from shapely.geometry import Point, box
from shapely.ops import unary_union

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from plot import profile  # noqa: E402
from plot import live as lv  # noqa: E402
from plot import sheet as S  # noqa: E402

from cut import DATA, URL, step  # noqa: E402

ARM = 3.0


def blanks(sheet, frame, half, turned, n=2, apart=15.0):
    '''n spots in the pass's reach on this half, as far from every sticker and mark as can be (page mm).'''
    checks = S.check(sheet, DATA, frame)
    taken = [S.footprint([np.asarray(r) for r in c['cuts']]) for c in checks.values()]
    taken += [box(m['x'] - 4, m['y'] - 4, m['x'] + 4, m['y'] + 4) for m in S.marks(frame)]
    taken = unary_union(taken)
    reg = __import__('shapely.affinity', fromlist=['translate']).translate(frame.region(turned).buffer(-ARM - 1), 0, half * S.HALF)
    x0, y0, x1, y1 = reg.bounds
    cands = [(taken.distance(Point(x, y)), x, y) for x in np.arange(x0, x1, 1.0) for y in np.arange(y0, y1, 1.0)
             if reg.contains(Point(x, y))]
    out = []
    for d, x, y in sorted(cands, reverse=True):
        if d >= ARM + 2 and all(np.hypot(x - a, y - b) >= apart for a, b in out):
            out.append((float(x), float(y)))
        if len(out) == n:
            break
    return out


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    printed, run = args[0], Path(args[1])
    forces = [float(g) for g in args[2:]] or [35.0, 45.0]
    marks = json.loads((run / 'marks.json').read_text())
    m = np.array(marks['fit']['matrix'])
    sheet = S.Sheet.model_validate_json(Path(printed).read_text())
    frame = S.Frame(profile.load_machine('limn'))
    spots = blanks(sheet, frame, marks['half'] - 1, marks['pass_'] == 'B', n=len(forces))
    st, plan = [], []
    for g, (u, v) in zip(forces, spots):
        c = m[:, :2] @ [u, v] + m[:, 2]
        arms = [np.array([[c[0], c[1] - ARM], [c[0], c[1] + ARM]]), np.array([[c[0] + ARM, c[1]], [c[0] - ARM, c[1]]])]
        s = step(f'sticker paper cross {g:g}g', g, arms, dig_max=1.2)
        st.append(s)
        plan.append(dict(g=g, page=[u, v], bed=c.round(3).tolist()))
        print(f'cross {g:g} g: page ({u:.1f}, {v:.1f}) -> bed {c.round(2).tolist()}')
    s = lv.Settings(keep_tool=False, keep_knife=False, spacing=3.0, prime=False)
    if '--go' not in sys.argv:
        from plot.livesim import Sim, grid_mesh
        sim = Sim(lambda x, y: 0.25, grid_mesh(lambda x, y: 0.0), s, stiff=60.0)
        live = lv.Live(sim, s)
        live.plot(st)
        print('sim:', live.touches, 'touches, undock:', 'UNDOCK' in sim.cmds)
        return
    (run / 'crosses.json').write_text(json.dumps(plan, indent=1))
    t0 = time.monotonic()
    live, log = lv.plot_job(lv.Moonraker(URL), st, s, run / f'cut-cross-{time.strftime("%H%M%S")}', new=True,
                            progress=lambda l: print(f'{round(time.monotonic() - t0)} s: {l.done}/{l.total}', flush=True))
    print('done', round(time.monotonic() - t0), 's', live.touches, 'touches', live.jams, 'jams', log)


if __name__ == '__main__':
    main()
