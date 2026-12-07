# IR Top model from calib.json (head marker id 8 over a grid), 2D: bed (x, y) -> image = D(H [x y 1]), D radial about
# c (k1, k2; r in kpx). A plane parallel to the marker's (the board's top) is H with its 3rd column free (v): the
# height and the marker's offset from the tool fold into it, and the knife's squares fix it (photo.py).
import json
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).parent


def head_points(rows, mid='8'):
    obj, img = [], []
    for r in rows:
        if mid in r['m']:
            obj.append([r['x'], r['y']])
            img.append(np.mean(r['m'][mid], axis=0))
    return np.array(obj, float), np.array(img, float)


def distort(q, k1, k2, cx, cy):
    d = q - [cx, cy]
    r2 = (d ** 2).sum(axis=1, keepdims=True) / 1e6
    return [cx, cy] + d * (1 + k1 * r2 + k2 * r2 * r2)


def apply_h(H, xy):
    p = np.column_stack([xy, np.ones(len(xy))]) @ H.T
    return p[:, :2] / p[:, 2:]


def project(cam, xy, v=None):
    H = np.array(cam['H'], float).copy()
    if v is not None:
        H[:, 2] = v
    return distort(apply_h(H, np.asarray(xy, float)), *cam['k'], *cam['c'])


def lm(f, p0, n=100):
    '''least squares f(p) -> residuals, Levenberg-Marquardt with a numeric Jacobian'''
    p, lam = np.array(p0, float), 1e-3
    r = f(p)
    for _ in range(n):
        J = np.empty((len(r), len(p)))
        for k in range(len(p)):
            d = np.zeros(len(p)); d[k] = 1e-6 * max(1.0, abs(p[k]))
            J[:, k] = (f(p + d) - r) / d[k]
        A, g = J.T @ J, J.T @ r
        while True:
            step = np.linalg.solve(A + lam * np.diag(np.diag(A) + 1e-12), -g)
            r2 = f(p + step)
            if (r2 ** 2).sum() < (r ** 2).sum():
                p, r, lam = p + step, r2, lam / 3
                break
            lam *= 4
            if lam > 1e12:
                return p, r
        if np.abs(step).max() < 1e-10:
            break
    return p, r


def fit(rows):
    obj, img = head_points(rows)
    H0, _ = cv2.findHomography(obj, img)
    H0 /= H0[2, 2]
    c0 = [960.0, 540.0]

    def unpack(p):
        return np.append(p[:8], 1).reshape(3, 3), p[8:10], p[10:12]

    def res(p):
        H, k, c = unpack(p)
        return (distort(apply_h(H, obj), *k, *c) - img).ravel()
    p, r = lm(res, np.concatenate([H0.ravel()[:8], [0, 0], c0]))
    H, k, c = unpack(p)
    hres = np.linalg.norm(apply_h(H0, obj) - img, axis=1)
    rr = np.linalg.norm(r.reshape(-1, 2), axis=1)
    return {'H': H.tolist(), 'k': k.tolist(), 'c': c.tolist(), 'rms_px': float(np.sqrt((rr ** 2).mean())),
            'max_px': float(rr.max()), 'homography_rms_px': float(np.sqrt((hres ** 2).mean())), 'n': len(obj)}


if __name__ == '__main__':
    rows = json.loads((HERE / 'calib.json').read_text())
    cam = fit(rows)
    (HERE / 'cam.json').write_text(json.dumps(cam, indent=1))
    print({k: (np.round(v, 4).tolist() if k != 'H' else None) for k, v in cam.items()})
    p = project(cam, [[75, 70], [76, 70], [75, 71]])
    print('px/mm head plane', np.round(np.linalg.norm(p[1:] - p[0], axis=1), 2))
