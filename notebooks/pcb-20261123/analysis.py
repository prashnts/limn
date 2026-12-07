# Run 2 as drawn (the live log) against the photos (2026-11-23 23:00, after A + B): where the nib went
# how often, how it turned, how fast, how long after A. Maps in the board's own mm, as the photos.
#   passes: how many strokes the nib's footprint (0.37) covered a spot with (A, B, all)
#   turn: B's curvature (1/mm), max per spot; corner: Klipper's junction speed at B's vertices (mm/s)
#   age: minutes between A and B at a spot
# uv run python notebooks/pcb-20261123/analysis.py -> /models/outbox/pcb-run2-map-*.png + numbers
import json
import math
import sys
from pathlib import Path

import numpy as np
import shapely

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE)]
import board                                    # noqa: E402
from plot.job import Placement                  # noqa: E402

LOG = HERE / 'live' / 'live-20261123-222230.jsonl'
PL = Placement(x=54.19, y=48.836, rotate=90.0)
N_A = 370
PX, W = 0.05, 0.37
ACCEL, SCV, FEED = 3000.0, 5.0, 800 / 60
OUT = Path('/models/outbox')


def junction_v(a, b, c):
    '''Klipper's cornering speed at b (toolhead.py: junction deviation from square_corner_velocity).'''
    u, v = b - a, c - b
    nu, nv = np.linalg.norm(u), np.linalg.norm(v)
    if nu < 1e-9 or nv < 1e-9:
        return FEED
    cos_t = -float(u @ v) / (nu * nv)           # Klipper: the angle between the reversed in and the out
    cos_t = max(-0.999999, min(0.999999, cos_t))
    sin_half = math.sqrt(0.5 * (1 - cos_t))
    jd = SCV ** 2 * (math.sqrt(2) - 1) / ACCEL
    r = jd * sin_half / (1 - sin_half)
    return min(FEED, math.sqrt(r * ACCEL))


def main():
    L = [json.loads(l) for l in open(LOG)]
    strokes = [l for l in L if l['kind'] == 'stroke']
    cu, _ = board.copper(spread=0.0)
    x0, y0, x1, y1 = cu.bounds
    x0, y0, x1, y1 = x0 - 1, y0 - 1, x1 + 1, y1 + 1
    nx, ny = int((x1 - x0) / PX) + 1, int((y1 - y0) / PX) + 1
    passes = {k: np.zeros((ny, nx), np.int16) for k in ('A', 'B')}
    turn = np.zeros((ny, nx), np.float32)
    corner = np.full((ny, nx), np.nan, np.float32)
    t_a = np.full((ny, nx), np.nan)
    t_b = np.full((ny, nx), np.nan)
    r = int(math.ceil(W / 2 / PX))
    dy, dx = np.mgrid[-r:r + 1, -r:r + 1]
    disk = (dx * dx + dy * dy) * PX * PX <= (W / 2) ** 2
    rows = []
    for k, st in enumerate(strokes):
        key = 'A' if k < N_A else 'B'
        p = PL.local(np.asarray(st['pts'], float))
        foot = np.zeros((ny, nx), bool)
        # samples every PX along the stroke, with their curvature and cornering speed
        seg = np.hypot(*np.diff(p, axis=0).T) if len(p) > 1 else np.array([0.0])
        for i in range(max(1, len(p) - 1)):
            a = p[i]
            b = p[min(i + 1, len(p) - 1)]
            n = max(1, int(seg[i] / PX) if len(p) > 1 else 1)
            kappa, vj = 0.0, FEED
            if 0 < i < len(p) - 1 and key == 'B':
                u, v = p[i] - p[i - 1], p[i + 1] - p[i]
                ang = math.atan2(u[0] * v[1] - u[1] * v[0], u @ v)
                kappa = abs(ang) / max(1e-3, 0.5 * (seg[i - 1] + seg[i]))
                vj = junction_v(p[i - 1], p[i], p[i + 1])
            for s in np.linspace(0, 1, n, endpoint=False):
                q = a + (b - a) * s
                ci, cj = int((q[0] - x0) / PX), int((y1 - q[1]) / PX)
                i0, i1, j0, j1 = ci - r, ci + r + 1, cj - r, cj + r + 1
                if i0 < 0 or j0 < 0 or i1 > nx or j1 > ny:
                    continue
                foot[j0:j1, i0:i1] |= disk
                if key == 'B':
                    sl = (slice(j0, j1), slice(i0, i1))
                    turn[sl] = np.where(disk, np.maximum(turn[sl], min(kappa, 20)), turn[sl])
                    if s == 0 and 0 < i < len(p) - 1:
                        cur = corner[sl]
                        corner[sl] = np.where(disk, np.fmin(cur, vj), cur)
        passes[key] += foot
        tt = t_a if key == 'A' else t_b
        tt[foot & np.isnan(tt)] = st['t']
        rows.append((key, len(p), float(seg.sum())))
    gx, gy = np.meshgrid(x0 + (np.arange(nx) + .5) * PX, y1 - (np.arange(ny) + .5) * PX)
    inside = shapely.contains_xy(cu, gx, gy)
    total = passes['A'] + passes['B']
    age = (t_b - t_a) / 60
    np.savez_compressed(HERE / 'analysis.npz', A=passes['A'], B=passes['B'], turn=turn, corner=corner, age=age,
                        inside=inside, bounds=[x0, y0, x1, y1])
    stats = {'passes_mean_A': float(passes['A'][inside].mean()), 'passes_mean_B': float(passes['B'][inside].mean()),
             'passes_p95_all': float(np.percentile(total[inside], 95)), 'passes_max_all': int(total[inside].max()),
             'age_min_median': float(np.nanmedian(age[inside]))}
    print(json.dumps({k: round(v, 2) for k, v in stats.items()}))
    pictures(cu, inside, passes, total, turn, corner, age, (x0, y0, x1, y1))


def pictures(cu, inside, passes, total, turn, corner, age, bounds):
    from PIL import Image, ImageDraw
    import colorsys

    def ramp(v, lo, hi):
        t = np.clip((v - lo) / (hi - lo), 0, 1)
        img = np.zeros((*v.shape, 3), np.uint8)
        for c in range(3):
            pass
        # dark blue (low) -> yellow -> red (high)
        h = (0.66 - 0.66 * t)
        rgb = np.vectorize(lambda hh: colorsys.hsv_to_rgb(hh, 0.85, 0.95), otypes=[object])(h)
        arr = np.array([list(x) for x in rgb.ravel()]).reshape(*v.shape, 3)
        return (arr * 255).astype(np.uint8)

    def save(name, v, lo, hi, label):
        img = ramp(np.nan_to_num(v, nan=lo), lo, hi)
        img[~inside] = (250, 250, 247)
        im = Image.fromarray(img)
        ImageDraw.Draw(im).text((6, 4), f'{label}  (blue {lo} .. red {hi})', fill=(0, 0, 0))
        im.save(OUT / f'pcb-run2-map-{name}.png')
        print(OUT / f'pcb-run2-map-{name}.png')
    save('passes-all', total.astype(float), 1, 8, 'nib passes over each spot, A + B')
    save('passes-B', passes['B'].astype(float), 0, 5, 'nib passes, B only')
    save('turn-B', turn, 0, 10, "B's curvature 1/mm (tight spirals, corners)")
    save('corner-B', np.where(np.isnan(corner), FEED, corner), 13.3, 3, "B's cornering speed mm/s (red: slow, the nib dwells)")
    save('age', age, 0, 25, 'minutes between A and B')


if __name__ == '__main__':
    main()
