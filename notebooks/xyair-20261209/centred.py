# Each plotted cross with the camera centred on where it was meant (peek.py at the card spot it was drawn at): its
# offset in the picture is small, so the picture's scale (paper height: 2026-12-09 ~5 % off) hardly counts. Pens drawn
# round the same spots at their own offsets: each pen's plotted - meant, and each against the first (pen to pen).
# PYTHONPATH=. .venv/bin/python notebooks/xyair-20261209/centred.py --pens "mic=5,0 stb=0,5 posca=-5,0" peek/*.png
#   (picture names u_v as peek.py writes them; --a/--b du,dv: two pens named a, b)
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pair as P  # noqa: E402

M = P.M


def offsets(files, pens):
    """{spot: {pen: (dx, dy) plotted - meant, mm}} from pictures centred on each pen's cross"""
    got = {}
    for f in files:
        u, v = (float(t) for t in Path(f).stem.split('-', 2)[-1].split('_'))
        red, ink, dark = M.maps(f)
        h, w = ink.shape
        off = P.cross(ink, ((w - 1) / 2, (h - 1) / 2), (0.0, 0.0))
        for name, (du, dv) in pens.items():
            got.setdefault((round(u - du, 3), round(v - dv, 3)), {})[name] = off
    names = list(pens)
    return {k: g for k, g in got.items() if all(g.get(n) is not None for n in names)}


if __name__ == '__main__':
    args = sys.argv[1:]
    if '--pens' in args:
        pens = {k: tuple(float(t) for t in d.split(',')) for k, d in (x.split('=') for x in args[args.index('--pens') + 1].split())}
    else:
        pens = {n: tuple(float(t) for t in args[args.index(f'--{n}') + 1].split(',')) for n in ('a', 'b')}
    got = offsets([x for x in args if x.endswith('.png')], pens)
    names, first = list(pens), list(pens)[0]
    rows = []
    for spot in sorted(got, key=lambda b: (b[1], b[0])):
        g = got[spot]
        row = [c for n in names for c in g[n]] + [c for n in names[1:] for c in (g[n][0] - g[first][0], g[n][1] - g[first][1])]
        rows.append(row)
        print(f'{spot}: ' + ' | '.join(f'{n} {g[n][0]:+.2f} {g[n][1]:+.2f}' for n in names)
              + ''.join(f' | {n}-{first} {g[n][0] - g[first][0]:+.2f} {g[n][1] - g[first][1]:+.2f}' for n in names[1:]))
    d = np.array(rows)
    if not len(d):
        raise SystemExit('no spot has every pen')
    for i, n in enumerate(names):
        print(f'{n} (plotted - meant): mean {d[:, 2 * i:2 * i + 2].mean(0).round(2)} std {d[:, 2 * i:2 * i + 2].std(0).round(2)}')
    for j, n in enumerate(names[1:]):
        i = 2 * len(names) + 2 * j
        print(f'{n} - {first}: mean {d[:, i:i + 2].mean(0).round(2)} std {d[:, i:i + 2].std(0).round(2)} ({len(d)} spots)')
