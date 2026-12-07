'''Measure test 1 from a loupe still: per cell line width / darkness / gaps / placement, crosses' offsets.
python measure.py <still name> [ref still name]: the frame tags (11, 18, 22) re-register the still against ref (shake).'''
import json
import sys

import cv2
import numpy as np

import fit
import loupe
import run1

PPM = 40          # top-view px per mm


def shake(im, ref):
    '''H corrected by the frame tags' move since ref (a similarity, image px).'''
    a, b = fit.tags(ref), fit.tags(im)
    ids = [i for i in (11, 18, 22) if i in a and i in b]
    if not ids:
        return loupe.H, None
    src = np.vstack([a[i] for i in ids]); dst = np.vstack([b[i] for i in ids])
    A, _ = cv2.estimateAffinePartial2D(src, dst)
    return np.vstack([A, [0, 0, 1]]) @ loupe.H, np.abs(A[:, 2]).max()


def view(im, H, p0, p1, half=1.2):
    '''Top view along the segment p0 -> p1 (mm): rows = along, cols = across (-half..half mm).'''
    p0, p1 = np.float64(p0), np.float64(p1)
    L = np.linalg.norm(p1 - p0); u = (p1 - p0) / L; n = np.array([-u[1], u[0]])
    w, h = int(2 * half * PPM), int(L * PPM)
    # top view px (c, r) -> mm: p0 + u * r / PPM + n * (c / PPM - half)
    T = np.array([[n[0] / PPM, u[0] / PPM, p0[0] - n[0] * half], [n[1] / PPM, u[1] / PPM, p0[1] - n[1] * half], [0, 0, 1]])
    g = cv2.warpPerspective(im, H @ T, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
    return g


def profiles(g, trim=1.0):
    '''Darkness (1 - green/paper) per row, rows trimmed by trim mm at both ends.'''
    gr = g[:, :, 1].astype(np.float32)
    paper = np.percentile(gr, 90)
    d = np.clip(1 - gr / paper, 0, 1)
    k = int(trim * PPM)
    return d[k:len(d) - k]


def line_stats(d, half=1.2):
    x = (np.arange(d.shape[1]) + 0.5) / PPM - half
    rows = d[::max(1, PPM // 4)]           # every 0.25 mm
    peak = rows.max(1)
    area = rows.sum(1) / PPM               # mm x darkness
    eqw = area / np.maximum(peak, 1e-3)    # equivalent width, mm
    cen = (rows * x).sum(1) / np.maximum(rows.sum(1), 1e-6)
    ok = peak > 0.15
    return {'width': float(np.median(eqw[ok])) if ok.any() else None, 'width_sd': float(np.std(eqw[ok])) if ok.sum() > 2 else None,
            'dark': float(np.median(peak)), 'gaps': float(1 - ok.mean()), 'off': float(np.median(cen[ok])) if ok.any() else None,
            'off_sd': float(np.std(cen[ok])) if ok.sum() > 2 else None}


def measure(name, ref='paper-01'):
    im = cv2.imread(str(loupe.SHOTS / f'{name}.jpg'))
    H, sh = shake(im, cv2.imread(str(loupe.SHOTS / f'{ref}.jpg')))
    out = {'still': name, 'shake_px': sh, 'cells': [], 'crosses': []}
    for x, y in run1.CROSSES:
        h = line_stats(profiles(view(im, H, (x - 3, y), (x + 3, y))))    # across = Y offset (n = (-0, 1)·... )
        v = line_stats(profiles(view(im, H, (x, y - 3), (x, y + 3))))
        out['crosses'].append({'at': [x, y], 'h': h, 'v': v})
    for g, f, cx, cy in run1.cells():
        ly = line_stats(profiles(view(im, H, (cx, cy), (cx, cy + 10))))
        lx = line_stats(profiles(view(im, H, (cx, cy + 12), (cx + 7, cy + 12))))
        out['cells'].append({'g': g, 'feed': f, 'at': [cx, cy], 'y_line': ly, 'x_line': lx})
    return out, im, H


def table(out):
    print(f"shake {out['shake_px']} px")
    for c in out['crosses']:
        # h line runs +X: its normal n = (-0, 1)?  u=(1,0) -> n=(-0,1): off = +Y.  v line: u=(0,1) -> n=(-1,0): off = -X.
        dy, dx = c['h']['off'], c['v']['off']
        print(f"cross {c['at']}: lands dX {-dx if dx is not None else None:+.3f} dY {dy:+.3f} mm" if dx is not None and dy is not None else f"cross {c['at']}: {c}")
    print('   g  feed | Y-line width sd  dark gaps  dX   | X-line width sd  dark gaps  dY')
    for c in out['cells']:
        a, b = c['y_line'], c['x_line']
        f = lambda s, k, fmt: (fmt % s[k]) if s[k] is not None else '  -  '
        print(f"{c['g']:4.0f} {c['feed']:5d} | {f(a,'width','%.3f')} {f(a,'width_sd','%.3f')} {a['dark']:.2f} {a['gaps']:.2f} {f(a,'off','%+.2f') if a['off'] is None else '%+.2f' % -a['off']} | "
              f"{f(b,'width','%.3f')} {f(b,'width_sd','%.3f')} {b['dark']:.2f} {b['gaps']:.2f} {f(b,'off','%+.2f')}")


if __name__ == '__main__':
    out, im, H = measure(sys.argv[1], *(sys.argv[2:3] or ['paper-01']))
    json.dump(out, open(loupe.HERE / f'measure-{sys.argv[1]}.json', 'w'), indent=1)
    table(out)
