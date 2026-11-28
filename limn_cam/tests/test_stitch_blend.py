import numpy as np
from PIL import Image

from limn_cam import stitch as S

FOV, PPM = 18.8, 16.0
rng = np.random.default_rng(3)
BLOBS = np.column_stack([rng.uniform(-5, 60, 300), rng.uniform(-5, 60, 300), rng.uniform(0.4, 1.5, 300)])


def scene(x, y):
    '''Dark blobs on white paper, bed mm -> 0..1.'''
    v = np.zeros_like(x)
    for bx, by, r in BLOBS:
        v += np.exp(-((x - bx) ** 2 + (y - by) ** 2) / (2 * r * r))
    return np.clip(1 - 0.8 * v, 0, 1)


def tiles(k_true, glints=True):
    '''A calibrated scan's tiles (turn 0: +X right, +Y up), each covering k_true x the mm it says.'''
    n = int(FOV * PPM)
    a = (np.arange(n) + 0.5) / PPM - FOV / 2
    out, files = [], {}
    centres = [(x, y) for y in np.arange(15, 41, 8.0) for x in np.arange(15, 41, 8.0)]
    for i, (cx, cy) in enumerate(centres):
        X, Y = np.meshgrid(cx + a * k_true, cy - a * k_true)
        g = scene(X, Y)
        if glints:
            for gx, gy in ((-4, -3), (4, -3), (-4, 3), (4, 3)):    # the LEDs, the same place in every tile
                u, v = int((gx + FOV / 2) * PPM), int((gy + FOV / 2) * PPM)
                g[v - 4:v + 4, u - 4:u + 4] = 1.0
        files[f't{i}.png'] = Image.fromarray((np.stack([g] * 3, -1) * 255).astype(np.uint8))
        r, c = divmod(i, 4)
        out.append({'file': f't{i}.png', 'row': r, 'col': c, 'x': float(cx), 'y': float(cy)})
    return out, files.__getitem__


def test_scales_from_overlaps():
    ts, load = tiles(0.93)                  # paper higher than calibrated: a tile covers 7 % less
    _, pairs = S.register(ts, load, [FOV, FOV], 0.0, deglint=S.DEGLINT)
    k = S.tile_scales(ts, pairs)
    assert abs(np.mean(k) - 0.93) < 0.01
    _, after = S.register(ts, load, [FOV, FOV], 0.0, scales=k, deglint=S.DEGLINT)
    off = [np.hypot(*p['off']) for p in after if p['used']]
    assert off and np.median(off) < 0.08                    # a few pairs matched on glints: out of the fit


def test_blend_drops_glints():
    ts, load = tiles(1.0)
    img, (x0, y0, x1, y1) = S.blend(ts, load, [FOV, FOV], 8.0)
    a = np.asarray(img, np.float32).mean(-1) / 255
    h, w = a.shape
    X, Y = np.meshgrid(x0 + (np.arange(w) + 0.5) / 8, y1 - (np.arange(h) + 0.5) / 8)
    inner = (X > 18) & (X < 37) & (Y > 18) & (Y < 37)      # seen by several tiles
    err = np.abs(a - scene(X, Y))[inner]
    assert np.percentile(err, 99.5) < 0.12                  # no glints left (they were +0.2..1)
