'''The vacuum bed's surface from mesh.py's log: a plane fit (the tilt), what is left (bumps, dips) as a map,
and the old bed's (the last cards' sheet.json, 2026-12-10 00:4x, A5 frame + mat) over the same box.

    uv run python notebooks/vacbed-20261210/surface.py out/live-mesh-<time>.jsonl [--old .plot-data/live/sheet.json]
        [--svg ~/limn-shot/vacbed-mesh-20261210.svg]
'''
import argparse
import json
from pathlib import Path

import numpy as np


def points(log):
    '''{(x, y): r} from mesh.py's log: a point by force counts its last reading (the second, when the first was
    off its neighbours); a point the force never reached was touched (mesh_touch), its touches' median.'''
    force, touched, missed, single = {}, {}, set(), {}
    meshing = False
    for line in open(log):
        d = json.loads(line)
        k = d.get('kind')
        key = (d.get('x'), d.get('y'))
        if k == 'mesh':
            meshing = True
        elif k == 'mesh_force':
            force[key] = d['r']
        elif k == 'mesh_miss':
            missed.add(key)
        elif k == 'touch' and key in missed:
            touched.setdefault(key, []).append(d['r'])
        elif k == 'touch' and meshing:
            single[key] = d['r']        # mesh.py --single: one touch a point (after a seek or air: the last)
    out = dict(force) if force else single
    for key in missed:
        if key in touched:
            out[key] = float(np.median(touched[key]))
    return out, missed


def plane(xyz):
    '''-> (c0, cx, cy), residuals'''
    a = np.c_[np.ones(len(xyz)), xyz[:, 0], xyz[:, 1]]
    c, *_ = np.linalg.lstsq(a, xyz[:, 2], rcond=None)
    return c, xyz[:, 2] - a @ c


def describe(name, xyz):
    c, r = plane(xyz)
    return (f"{name}: {len(xyz)} points, raw range {np.ptp(xyz[:, 2]):.3f} mm; tilt X {c[1] * 100:+.3f} Y {c[2] * 100:+.3f} "
            f"mm/100 mm; after the plane rms {r.std():.3f}, peak to peak {np.ptp(r):.3f} mm")


def color(v, lim):
    '''diverging: blue low, white 0, red high'''
    t = max(-1.0, min(1.0, v / lim))
    if t >= 0:
        return f'rgb(255,{int(255 * (1 - t))},{int(255 * (1 - t))})'
    return f'rgb({int(255 * (1 + t))},{int(255 * (1 + t))},255)'


def svg(pts, res, pitch, title, lim):
    xs, ys = sorted({p[0] for p in pts}), sorted({p[1] for p in pts})
    s = 6.0     # px per mm
    m = 40
    w, h = (xs[-1] - xs[0] + pitch) * s + 2 * m, (ys[-1] - ys[0] + pitch) * s + 2 * m + 40
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.0f}" height="{h:.0f}" font-family="monospace">',
           f'<rect width="100%" height="100%" fill="white"/>',
           f'<text x="{m}" y="24" font-size="15">{title}</text>']
    for (x, y), v in zip(pts, res):
        # machine Y up: flip so the back of the bed is at the top
        px, py = m + (x - xs[0]) * s, m + 30 + (ys[-1] - y) * s
        out.append(f'<rect x="{px:.1f}" y="{py:.1f}" width="{pitch * s - 1:.1f}" height="{pitch * s - 1:.1f}" '
                   f'fill="{color(v, lim)}"/>')
        out.append(f'<text x="{px + pitch * s / 2:.1f}" y="{py + pitch * s / 2 + 4:.1f}" font-size="11" '
                   f'text-anchor="middle">{1000 * v:+.0f}</text>')
    out.append(f'<text x="{m}" y="{h - 8:.0f}" font-size="12">um off the fitted plane; X {xs[0]:g}-{xs[-1]:g} '
               f'left to right, Y {ys[0]:g} bottom to {ys[-1]:g} top (machine); colour full at +-{1000 * lim:.0f} um</text>')
    out.append('</svg>')
    return '\n'.join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('log')
    ap.add_argument('--old', default='.plot-data/live/sheet.json')
    ap.add_argument('--svg', default=None)
    ap.add_argument('--pitch', type=float, default=10.0)
    a = ap.parse_args()
    pts, missed = points(a.log)
    keys = sorted(pts)
    xyz = np.array([(x, y, pts[(x, y)]) for x, y in keys])
    print(describe('vacuum bed', xyz), f'({len(missed)} points touched instead)')
    c, res = plane(xyz)
    worst = np.argsort(-np.abs(res))[:6]
    print('largest off the plane:', ', '.join(f'X{xyz[i, 0]:g} Y{xyz[i, 1]:g} {1000 * res[i]:+.0f} um' for i in worst))
    old = Path(a.old)
    if old.exists():
        o = np.array(json.loads(old.read_text())['pts'], dtype=float)
        x0, y0, x1, y1 = o[:, 0].min(), o[:, 1].min(), o[:, 0].max(), o[:, 1].max()
        print(describe(f'old bed (cards, {old.name}) X{x0:.0f}-{x1:.0f} Y{y0:.0f}-{y1:.0f}', o))
        box = (xyz[:, 0] >= x0) & (xyz[:, 0] <= x1) & (xyz[:, 1] >= y0) & (xyz[:, 1] <= y1)
        if box.sum() >= 6:
            print(describe('vacuum bed, the same box', xyz[box]))
    if a.svg:
        lim = max(0.05, float(np.percentile(np.abs(res), 95)))
        title = f'Vacuum bed 2026-12-10, one touch a point, pitch {a.pitch:g}: rms {res.std() * 1000:.0f} um, ' \
                f'p-p {np.ptp(res) * 1000:.0f} um after the plane'
        Path(a.svg).expanduser().write_text(svg([tuple(k) for k in keys], res, a.pitch, title, lim))
        print('map:', Path(a.svg).expanduser())


if __name__ == '__main__':
    main()
