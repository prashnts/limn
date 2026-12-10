'''The clad's corners in cam.py pictures: copper by colour (R - B), its two edges fitted (robust lines through the
mask's boundary), crossed. Each picture = (x, y) at its middle, +X right, +Y up, ppm px/mm.
    python notebooks/pcb-20261210/corners.py out/cam/<stamp>-<name>.json  -> corners (bed mm), edges' angles
'''
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image


def mask(png):
    a = np.asarray(Image.open(png).convert('RGB')).astype(float)
    # copper by colour (the LED's glare on it is lost: at a corner's edge it moves the fit, check the pictures;
    # glare as every channel >= 250 caught paper near the light too, 2026-12-10)
    return (a[..., 0] - a[..., 2]) > 30


def line(ts, vs):
    '''v = k t + c, robust: least squares, then again without the worst third.'''
    ts, vs = np.asarray(ts, float), np.asarray(vs, float)
    for keep in (1.0, 0.66, 0.5):
        k, c = np.polyfit(ts, vs, 1)
        r = np.abs(vs - (k * ts + c))
        if keep < 1:
            ok = r <= np.quantile(r, keep)
            ts, vs = ts[ok], vs[ok]
            k, c = np.polyfit(ts, vs, 1)
    return k, c, float(np.median(np.abs(vs - (k * ts + c))))


def corner(m):
    h, w = m.shape
    rows = m.mean(axis=1) > 0.15
    cols = m.mean(axis=0) > 0.15
    left = m[:, : w // 2].mean() > m[:, w // 2:].mean()        # copper on the left half: its edge is its right side
    up = m[: h // 2].mean() > m[h // 2:].mean()
    # vertical edge: per copper row, the copper's run end on the edge side
    ts, vs = [], []
    for i in np.where(rows)[0]:
        js = np.where(m[i])[0]
        if len(js) < 10:
            continue
        vs.append(js.max() + 0.5 if left else js.min() - 0.5)
        ts.append(i)
    kv, cv, ev = line(ts, vs)               # col = kv row + cv
    ts, vs = [], []
    for j in np.where(cols)[0]:
        is_ = np.where(m[:, j])[0]
        if len(is_) < 10:
            continue
        vs.append(is_.max() + 0.5 if up else is_.min() - 0.5)
        ts.append(j)
    kh, ch, eh = line(ts, vs)               # row = kh col + ch
    # cross: col = kv (kh col + ch) + cv
    col = (kv * ch + cv) / (1 - kv * kh)
    row = kh * col + ch
    return col, row, kv, kh, ev, eh, left, up


def main(path):
    path = Path(path)
    out = []
    for s in json.loads(path.read_text()):
        m = mask(path.parent / s['png'])
        h, w = m.shape
        col, row, kv, kh, ev, eh, left, up = corner(m)
        x = s['x'] + (col - (w - 1) / 2) / s['ppm']
        y = s['y'] - (row - (h - 1) / 2) / s['ppm']
        side = ('max' if left else 'min') + 'X ' + ('min' if up else 'max') + 'Y'
        # angles of the edges against the bed axes (deg): the X-running edge (rows vs cols) and the Y-running one
        ang_x = -np.degrees(np.arctan(kh))          # +Y up = -row
        ang_y = np.degrees(np.arctan(-kv))          # col per -row
        out.append({'side': side, 'x': round(x, 3), 'y': round(y, 3), 'ang_xedge': round(ang_x, 3),
                    'ang_yedge': round(ang_y, 3), 'res_px': [round(ev, 2), round(eh, 2)],
                    'off_centre_mm': round(float(np.hypot(x - s['x'], y - s['y'])), 2)})
        print(out[-1])
    if len({o['side'] for o in out}) == 4:
        out = rectangle(out)
    path.with_suffix('.corners.json').write_text(json.dumps(out, indent=1, default=float) + '\n')


def rectangle(out, tol=0.4):
    '''The 4 corners against the best rectangle through them (centre, turn, sides; a clad is cut square
    enough, 0.25 mm on 2026-12-10's): a corner off it by more than tol mm is flagged `suspect` (a glare spot or a mark moved its
    fit: 2026-12-10, 1.4 mm), to be shot again centred on the rectangle's corner (`redo`).'''
    sign = {'min': -1, 'max': 1}
    s = np.array([[sign[o['side'][:3]], sign[o['side'][5:8]]] for o in out], float)    # (sx, sy) per corner
    p = np.array([[o['x'], o['y']] for o in out])
    best = None
    for th in np.radians(np.linspace(-5, 5, 2001)):
        u, v = np.array([np.cos(th), np.sin(th)]), np.array([-np.sin(th), np.cos(th)])
        c = p.mean(axis=0)
        a, b = (p - c) @ u, (p - c) @ v
        w, h = np.mean(a * s[:, 0]), np.mean(b * s[:, 1])          # half sides
        q = c + np.outer(s[:, 0] * w, u) + np.outer(s[:, 1] * h, v)
        r = np.hypot(*(p - q).T)
        if best is None or r.sum() < best[0]:
            best = (r.sum(), np.degrees(th), 2 * w, 2 * h, q, r)
    _, deg, w, h, q, r = best
    print(f'rectangle {w:.2f} x {h:.2f} mm, turned {deg:+.2f} deg')
    for o, qq, rr in zip(out, q, r):
        o['off_rect'] = round(float(rr), 3)
        if rr > tol:
            o['suspect'], o['redo'] = True, [round(float(qq[0]), 3), round(float(qq[1]), 3)]
            print(f"  {o['side']}: {rr:.2f} mm off the rectangle: shoot again at {o['redo']}")
    return out


if __name__ == '__main__':
    main(sys.argv[1])
