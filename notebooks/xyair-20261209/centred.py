# Each plotted cross with the camera centred on where it was meant (peek.py at the card spot it was drawn at): its
# offset in the picture is small, so the picture's scale (paper height: 2026-12-09 ~5 % off) hardly counts. Run B less
# run A from those, spot by spot.
# PYTHONPATH=. .venv/bin/python notebooks/xyair-20261209/centred.py --a 5,0 --b 0,5 peek/*.png  (names u_v as peek.py)
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pair as P  # noqa: E402

M = P.M

if __name__ == '__main__':
    args = sys.argv[1:]
    da = tuple(float(v) for v in args[args.index('--a') + 1].split(','))
    db = tuple(float(v) for v in args[args.index('--b') + 1].split(','))
    got = {}
    for f in [x for x in args if x.endswith('.png')]:
        u, v = (float(t) for t in Path(f).stem.split('-', 2)[-1].split('_'))
        red, ink, dark = M.maps(f)
        h, w = ink.shape
        c = ((w - 1) / 2, (h - 1) / 2)
        off = P.cross(ink, c, (0.0, 0.0))
        for name, d in (('a', da), ('b', db)):
            base = (round(u - d[0], 3), round(v - d[1], 3))
            if abs(u - base[0] - d[0]) < 1e-6 and abs(v - base[1] - d[1]) < 1e-6 and base in {(x, y) for x in (10, 50, 90) for y in (10, 70, 130)}:
                got.setdefault(base, {})[name] = off
    rows = []
    for base in sorted(got, key=lambda b: (b[1], b[0])):
        g = got[base]
        if g.get('a') is None or g.get('b') is None:
            print(base, 'missing', g)
            continue
        ba = (g['b'][0] - g['a'][0], g['b'][1] - g['a'][1])
        rows.append((*g['a'], *g['b'], *ba))
        print(f'{base}: a {g["a"][0]:+.2f} {g["a"][1]:+.2f} | b {g["b"][0]:+.2f} {g["b"][1]:+.2f} | b-a {ba[0]:+.2f} {ba[1]:+.2f}')
    d = np.array(rows)
    for name, i in (('a (plotted - meant)', 0), ('b (plotted - meant)', 2), ('b-a', 4)):
        print(f'{name}: mean {d[:, i:i + 2].mean(0).round(2)} std {d[:, i:i + 2].std(0).round(2)}')
