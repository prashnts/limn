# The picture's true scale from T1's printed circle (r 1.5 mm, printed at the fit's stretch): peek.py assumes 16 px/mm
# at the camera's calibrated height; paper higher or lower looks bigger or smaller (~9 % a mm, 2026-12-05). A pen's
# cross drawn 5 mm beside the print is then read 5 x that off (2026-12-09: B - A read +0.54, -0.48 for a 0, 0 shift).
# PYTHONPATH=. .venv/bin/python notebooks/xyair-20261209/scale.py --a 5,0 --b 0,5 [--stretch 1.0045] peek/*.png
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pair as P  # noqa: E402

M = P.M
R_MM = 1.5


def ring_radius(m, cx, cy, keep=5.0):
    '''mean radius (px) of the printed circle's ink round (cx, cy): pixels 0.9-2.1 mm out, the cross's arms left out,
    weighted by ink'''
    h, w = m.shape
    yy, xx = np.mgrid[0:h, 0:w]
    d = np.hypot(xx - cx, yy - cy)
    sel = (d > 0.9 * M.PPM) & (d < 2.1 * M.PPM) & (abs(xx - cx) > keep) & (abs(yy - cy) > keep)
    wgt = m * sel
    return float((d * wgt).sum() / wgt.sum()) if wgt.sum() > 0 else None


if __name__ == '__main__':
    args = sys.argv[1:]
    da = tuple(float(v) for v in args[args.index('--a') + 1].split(','))
    db = tuple(float(v) for v in args[args.index('--b') + 1].split(','))
    stretch = float(args[args.index('--stretch') + 1]) if '--stretch' in args else 1.0045
    rows = []
    for f in [x for x in args if x.endswith('.png')]:
        red, ink, dark = M.maps(f)
        h, w = ink.shape
        c = ((w - 1) / 2, (h - 1) / 2)
        pc = M.ring(ink * (red < 8), *c)
        r = ring_radius(ink * (red < 8), *pc) if pc else None
        a, b = P.cross(ink, c, da), P.cross(ink, c, db)
        if None in (pc, r, a, b):
            print(Path(f).name, 'not found')
            continue
        k = r / (R_MM * stretch * M.PPM)              # the picture's scale against the assumed 16 px/mm
        p = ((pc[0] - c[0]) / M.PPM, -(pc[1] - c[1]) / M.PPM)
        # each cross against the printed one, mm on the paper (the measured mm / k), less where it was drawn
        ta = ((a[0] - p[0]) / k - da[0], (a[1] - p[1]) / k - da[1])
        tb = ((b[0] - p[0]) / k - db[0], (b[1] - p[1]) / k - db[1])
        name = Path(f).stem.split('-', 2)[-1].replace('_', ',')
        rows.append((k, *ta, *tb, tb[0] - ta[0], tb[1] - ta[1]))
        print(f'{name:>8}: scale {k:.3f} | a-printed {ta[0]:+.2f} {ta[1]:+.2f} | b-printed {tb[0]:+.2f} {tb[1]:+.2f} '
              f'| b-a {tb[0] - ta[0]:+.2f} {tb[1] - ta[1]:+.2f}')
    d = np.array(rows)
    if len(d):
        print(f'scale mean {d[:, 0].mean():.3f} (std {d[:, 0].std():.3f})')
        for name, i in (('a-printed', 1), ('b-printed', 3), ('b-a', 5)):
            print(f'{name}: mean {d[:, i:i + 2].mean(0).round(2)} std {d[:, i:i + 2].std(0).round(2)}')
