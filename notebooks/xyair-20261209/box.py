# Box in box (marks.py): in a picture centred on one (peek.py), the four lines across its middle, outer square's
# then inner's, along X and along Y: the inner square's centre less the outer's = the other pen against the reference
# (both in one picture, 1-2 mm apart: the picture's scale hardly counts). Outer 4.0, inner 2.8 by default.
# PYTHONPATH=. .venv/bin/python notebooks/xyair-20261209/box.py peek/*-20_40.png ...
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'xmas-cards-20261205'))
import measure as M  # noqa: E402


def lines(profile, n=4, gap=0.3):
    '''the n strongest ink peaks of a profile (px), gap mm apart at least, sub-pixel (M.peak round each) -> sorted'''
    p = profile - np.median(profile)
    found = []
    q = p.copy()
    for _ in range(n):
        i = int(np.argmax(q))
        if q[i] <= 0:
            break
        lo, hi = max(0, i - int(gap * M.PPM)), min(len(q), i + int(gap * M.PPM) + 1)
        sub = M.peak(p[lo:hi].copy())
        found.append(lo + (sub if sub is not None else i - lo))
        q[lo:hi] = 0
    return sorted(found)


def box(path, outer=4.0, inner=2.8):
    red, ink, dark = M.maps(path)
    h, w = ink.shape
    cy, cx = (h - 1) / 2, (w - 1) / 2
    band = int(0.6 * M.PPM)             # rows / columns within 0.6 mm of the middle: no square's other sides there
    win = int((outer / 2 + 1.0) * M.PPM)
    rows = ink[int(cy) - band:int(cy) + band + 1, int(cx) - win:int(cx) + win + 1].sum(0)
    cols = ink[int(cy) - win:int(cy) + win + 1, int(cx) - band:int(cx) + band + 1].sum(1)
    out = []
    for prof, flip in ((rows, 1), (cols, -1)):
        xs = lines(prof)
        if len(xs) != 4:
            return None
        o, i = (xs[0] + xs[3]) / 2, (xs[1] + xs[2]) / 2
        out.append(flip * (i - o) / M.PPM)         # mm, +Y up
        out.append((xs[3] - xs[0]) / M.PPM)        # the outer square's width as read (scale check)
    return out[0], out[2], out[1], out[3]


if __name__ == '__main__':
    rows = []
    for f in [x for x in sys.argv[1:] if x.endswith('.png')]:
        r = box(f)
        name = Path(f).stem.split('-', 2)[-1].replace('_', ',')
        if r is None:
            print(f'{name:>8}: four lines not found')
            continue
        rows.append(r[:2])
        print(f'{name:>8}: inner - outer dx {r[0]:+.3f} dy {r[1]:+.3f} mm | outer read {r[2]:.2f} x {r[3]:.2f} (4.0)')
    if rows:
        d = np.array(rows)
        print(f'mean {d.mean(0).round(3)} std {d.std(0).round(3)} ({len(rows)} boxes)')
