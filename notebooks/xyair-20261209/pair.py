# Two plotted crosses in one camera picture (peek.py, 16 px/mm, its middle = the spot through the fit): run A's
# drawn beside the spot at (du, dv), run B's at another offset. B - A less the offsets = how far the second run's pen
# landed from the first's after its strip XY (2026-12-09: the same Stabilo re-picked; with a T1 sheet the printed cross
# in the middle gives each one's plotted - printed too).
# PYTHONPATH=. .venv/bin/python notebooks/xyair-20261209/pair.py --a 5,0 --b 0,5 notebooks/xmas-cards-20261205/out/peek/*.png
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'xmas-cards-20261205'))
import measure as M  # noqa: E402


def cross(ink, c, d):
    '''the plotted cross drawn at d (mm) from the picture's middle c (px), +Y up -> its (x, y) mm from c, or None'''
    got = M.find(ink, c[0] + d[0] * M.PPM, c[1] - d[1] * M.PPM, 10, 36)
    return None if got is None else ((got[0] - c[0]) / M.PPM, -(got[1] - c[1]) / M.PPM)


def pair(path, da, db):
    red, ink, dark = M.maps(path)
    h, w = ink.shape
    c = ((w - 1) / 2, (h - 1) / 2)
    printed = M.ring(ink * (red < 8), *c)               # a T1 sheet: the printed cross's circle, else None
    a, b = cross(ink, c, da), cross(ink, c, db)
    if a is None or b is None:
        return None
    out = {'b-a': (b[0] - a[0] - (db[0] - da[0]), b[1] - a[1] - (db[1] - da[1]))}
    if printed is not None:
        p = ((printed[0] - c[0]) / M.PPM, -(printed[1] - c[1]) / M.PPM)
        out['a-printed'] = (a[0] - da[0] - p[0], a[1] - da[1] - p[1])
        out['b-printed'] = (b[0] - db[0] - p[0], b[1] - db[1] - p[1])
    return out


if __name__ == '__main__':
    args = sys.argv[1:]
    da = tuple(float(v) for v in args[args.index('--a') + 1].split(','))
    db = tuple(float(v) for v in args[args.index('--b') + 1].split(','))
    rows = {}
    for f in [x for x in args if x.endswith('.png')]:
        r = pair(f, da, db)
        name = Path(f).stem.split('-', 2)[-1].replace('_', ',')
        if r is None:
            print(f'{name:>8}: not found')
            continue
        print(f'{name:>8}: ' + ' | '.join(f'{k} {v[0]:+.2f} {v[1]:+.2f}' for k, v in r.items()))
        for k, v in r.items():
            rows.setdefault(k, []).append(v)
    for k, v in rows.items():
        d = np.array(v)
        print(f'{k}: mean {d.mean(0).round(2)} std {d.std(0).round(2)} ({len(v)} crosses)')
