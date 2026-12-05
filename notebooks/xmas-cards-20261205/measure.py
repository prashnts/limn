# Christmas cards 2026-12-05: how far a plotted cross lies from its printed one, from peek.py's pictures (16 px/mm,
# +X right, +Y up, the picture's middle = the printed cross through the fit). Each cross: its vertical arm's x and its
# horizontal arm's y from ink profiles away from the middle (the printed circle, r 1.5 mm, and the crossing left out).
# The printed cross: dark ink. The plotted one: red (over the print, `--over`) or any ink `--beside du,dv` mm away.
# PYTHONPATH=. .venv/bin/python notebooks/xmas-cards-20261205/measure.py --over red out/peek/*.png
#                                                             --beside 5,0 out/peek/*.png
import sys
from pathlib import Path

import numpy as np
from PIL import Image

PPM = 16.0


def peak(p):
    '''a line's middle in an ink profile: halfway between its two half-height edges (a thick, uneven Posca line's
    darkest pixel needn't be its middle), sub-pixel'''
    p = p - np.median(p)
    p[p < 0] = 0
    if p.max() <= 0:
        return None
    i = int(np.argmax(p))
    half = p[i] / 2
    lo = i
    while lo > 0 and p[lo - 1] > half:
        lo -= 1
    hi = i
    while hi < len(p) - 1 and p[hi + 1] > half:
        hi += 1
    left = lo - 1 + (half - p[lo - 1]) / (p[lo] - p[lo - 1]) if lo > 0 else float(lo)
    right = hi + (p[hi] - half) / (p[hi] - p[hi + 1]) if hi < len(p) - 1 else float(hi)
    return (left + right) / 2


def arms(m, cx, cy, r0, r1, half=12):
    '''(x of the vertical arm, y of the horizontal arm) in px, ink map m, cross near (cx, cy), arms r0..r1 px out;
    searched +-half px round the guess'''
    cx, cy = int(round(cx)), int(round(cy))
    h, w = m.shape
    rows = np.clip(np.r_[cy - r1:cy - r0, cy + r0:cy + r1], 0, h - 1)
    cols = np.clip(np.r_[cx - r1:cx - r0, cx + r0:cx + r1], 0, w - 1)
    xs = np.clip(np.arange(cx - half, cx + half + 1), 0, w - 1)
    ys = np.clip(np.arange(cy - half, cy + half + 1), 0, h - 1)
    vx = peak(m[np.ix_(rows, xs)].sum(0))
    hy = peak(m[np.ix_(ys, cols)].sum(1))
    if vx is None or hy is None:
        return None
    return xs[0] + vx, ys[0] + hy


def find(m, cx, cy, r0, r1, wide=40):
    '''a cross near (cx, cy): searched wide (+-2.5 mm), then again round what it found'''
    got = arms(m, cx, cy, r0, r1, wide)
    return arms(m, *got, r0, r1, 8) if got else None


def maps(path):
    a = np.asarray(Image.open(path).convert('RGB')).astype(float)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    red = np.clip(r - (g + b) / 2 - 15, 0, None)
    lum = (r + g + b) / 3
    k = 31                                                      # the paper's own level (the vignette, the purple
    pad = np.pad(lum, k // 2, mode='edge')                     # edge): a wide running max, then a mean over it
    paper = np.max([pad[i:i + lum.shape[0], j:j + lum.shape[1]] for i in (0, k // 2, k - 1) for j in (0, k // 2, k - 1)], 0)
    ink = np.clip(paper - lum - 12, 0, None)                    # any ink darker than the paper round it
    dark = ink * (ink > 70) * (red < 8)                         # the black print
    return red, ink, dark


def ring(m, cx, cy, r=24.0, band=5.0, keep=5.0):
    '''the printed circle's centre (px): ink centroid in an annulus round (cx, cy), the cross's lines left out; twice,
    re-centred. No plotted line touches the circle, so it gives the printed cross's middle unbiased.'''
    h, w = m.shape
    yy, xx = np.mgrid[0:h, 0:w]
    for _ in range(3):
        d = np.hypot(xx - cx, yy - cy)
        sel = (abs(d - r) < band) & (abs(xx - cx) > keep) & (abs(yy - cy) > keep)
        wgt = m * sel
        if wgt.sum() <= 0:
            return None
        cx, cy = (xx * wgt).sum() / wgt.sum(), (yy * wgt).sum() / wgt.sum()
    return cx, cy


def measure(path, over=None, beside=None):
    red, ink, dark = maps(path)
    h, w = dark.shape
    c = ((w - 1) / 2, (h - 1) / 2)
    rough = find(ink * (red < 8), *c, 26, 44)
    printed = ring(ink * (red < 8), *(rough or c))
    if printed is None:
        return None
    if over:
        plotted = find(red, *printed, 26, 44)
    else:
        du, dv = beside
        guess = (printed[0] + du * PPM, printed[1] - dv * PPM)
        plotted = find(ink, *guess, 10, 36)                           # 5 mm off the print: any ink there is it
        if plotted is not None:
            plotted = (plotted[0] - du * PPM, plotted[1] + dv * PPM)
    if plotted is None:
        return None
    return ((plotted[0] - printed[0]) / PPM, -(plotted[1] - printed[1]) / PPM,     # plotted - printed, mm, +Y up
            (printed[0] - c[0]) / PPM, -(printed[1] - c[1]) / PPM)                  # printed - fit's prediction


if __name__ == '__main__':
    args = sys.argv[1:]
    over = args[args.index('--over') + 1] if '--over' in args else None
    beside = tuple(float(v) for v in args[args.index('--beside') + 1].split(',')) if '--beside' in args else None
    files = [a for a in args if a.endswith('.png')]
    rows = []
    for f in files:
        r = measure(f, over, beside)
        name = Path(f).stem.split('-', 2)[-1].replace('_', ',')
        if r is None:
            print(f'{name:>8}: not found')
            continue
        rows.append(r)
        print(f'{name:>8}: plotted - printed dx {r[0]:+.2f} dy {r[1]:+.2f} mm | printed - fit {r[2]:+.2f} {r[3]:+.2f} mm')
    if rows:
        d = np.array(rows)
        print('mean', d[:, :2].mean(0).round(2), 'std', d[:, :2].std(0).round(2), f'({len(rows)} crosses)')
