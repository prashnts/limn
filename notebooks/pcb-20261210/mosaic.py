'''Inkjet v1 boards (2026-12-10): cam.py pictures (rectified, +X right, +Y up, ppm px/mm, middle = the spot) laid on
the bed: each pixel from the picture whose middle is nearest (the edges' vignetting left out).
    python notebooks/pcb-20261210/mosaic.py out/cam/<stamp>-<name>.json i0 i1 OUT.png   (pictures i0..i1-1)
'''
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

src = Path(sys.argv[1]); i0, i1 = int(sys.argv[2]), int(sys.argv[3]); out = Path(sys.argv[4])
spots = json.loads(src.read_text())[i0:i1]
ppm = spots[0]['ppm']
ims = [np.asarray(Image.open(src.parent / s['png']).convert('RGB')) for s in spots]
h, w = ims[0].shape[:2]
half = (w - 1) / 2 / ppm
x0 = min(s['x'] for s in spots) - half; x1 = max(s['x'] for s in spots) + half
y0 = min(s['y'] for s in spots) - half; y1 = max(s['y'] for s in spots) + half
W, H = int((x1 - x0) * ppm) + 1, int((y1 - y0) * ppm) + 1
X = x0 + (np.arange(W) + 0.5) / ppm
Y = y1 - (np.arange(H) + 0.5) / ppm
gx, gy = np.meshgrid(X, Y)
best = np.full((H, W), np.inf); outa = np.full((H, W, 3), 255, np.uint8)
for s, im in zip(spots, ims):
    c = np.round((gx - s['x']) * ppm + (w - 1) / 2).astype(int)
    r = np.round((s['y'] - gy) * ppm + (h - 1) / 2).astype(int)
    ok = (c >= 0) & (c < w) & (r >= 0) & (r < h)
    d = np.maximum(abs(gx - s['x']), abs(gy - s['y']))
    take = ok & (d < best)
    outa[take] = im[r[take], c[take]]
    best[take] = d[take]
Image.fromarray(outa).save(out)
print(out, W, H, f'X {x0:.1f}-{x1:.1f} Y {y0:.1f}-{y1:.1f}')
