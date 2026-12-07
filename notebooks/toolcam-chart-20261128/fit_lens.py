'''The tool camera's lens + px -> bed mm, with the plotter as the rig: ChArUco corners (board mm) shot from
known head XY. Model: bed(corner) - head = A . u(p), u = (p - c)(1 + k1 r^2 + k2 r^4 + k3 r^6), r = |p - c| / 200 px;
bed(corner) = R(theta) M S X_board + T (M: the board's handedness, S: its print scale x, y).
python fit_lens.py <folder of grid-x<X>-y<Y>.png> -> fit.json next to the pictures, residuals printed.'''
import json
import re
import sys
from pathlib import Path

import cv2
import numpy as np

DICT = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_100)
BOARD = cv2.aruco.CharucoBoard((10, 18), 4.0, 3.0, DICT)
OBJ = BOARD.getChessboardCorners()[:, :2]


def detect(path, up=2):
    im = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    big = cv2.resize(im, None, fx=up, fy=up, interpolation=cv2.INTER_CUBIC)
    params = cv2.aruco.DetectorParameters()
    params.adaptiveThreshWinSizeMax = 63
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    cp = cv2.aruco.CharucoParameters()
    cp.minMarkers = 1
    det = cv2.aruco.CharucoDetector(BOARD, cp, params)
    cc, ci, mc, mi = det.detectBoard(big)
    if ci is None:
        return np.zeros((0, 2)), np.zeros(0, int), 0
    return cc.reshape(-1, 2) / up, ci.ravel(), 0 if mi is None else len(mi)


def model(q, P, X, H, mirror):
    cx, cy, k1, k2, k3, a, b, c, d, th, tx, ty, sx, sy, g1, g2 = q
    dp = P - (cx, cy)
    r2 = (dp ** 2).sum(1) / 200.0 ** 2
    u = dp * (1 + k1 * r2 + k2 * r2 ** 2 + k3 * r2 ** 3)[:, None]
    rel = u @ np.array([[a, c], [b, d]]) / (1 + u @ np.array([g1, g2]) / 200)[:, None]  # + tilt
    Xs = X * (sx, sy) * (1, mirror)
    R = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
    bed = Xs @ R.T + (tx, ty)
    return (bed - H - rel).ravel()


def lm(q, args, iters=200):
    lam = 1e-3
    f = model(q, *args)
    cost = f @ f
    for _ in range(iters):
        J = np.empty((len(f), len(q)))
        for i in range(len(q)):
            h = 1e-6 * max(1.0, abs(q[i]))
            dq = q.copy()
            dq[i] += h
            J[:, i] = (model(dq, *args) - f) / h
        g, A = J.T @ f, J.T @ J
        while True:
            step = np.linalg.solve(A + lam * np.diag(np.diag(A) + 1e-12), -g)
            f2 = model(q + step, *args)
            if f2 @ f2 < cost:
                q, f, cost, lam = q + step, f2, f2 @ f2, lam / 3
                break
            lam *= 10
            if lam > 1e12:
                return q, cost
        if np.abs(step).max() < 1e-10:
            break
    return q, cost


folder = Path(sys.argv[1])
P, X, H, views, counts, heads = [], [], [], [], [], []
for f in sorted(folder.glob('grid-x*-y*.png')):
    hx, hy = (float(v) for v in re.match(r'grid-x([\d.]+)-y([\d.]+)\.png', f.name).groups())
    p, ids, nm = detect(f)
    views.append((f.name, len(ids), nm))
    if len(ids) >= 6:
        counts.append(len(ids))
        heads.append((hx, hy))
        P.append(p)
        X.append(OBJ[ids])
        H.append(np.tile((hx, hy), (len(ids), 1)))
P, X, H = np.concatenate(P), np.concatenate(X), np.concatenate(H)
print(f'{sum(v[1] >= 6 for v in views)}/{len(views)} views, {len(P)} corners')
s = 1 / 13.0
best = None
for mirror in (1, -1):
    for th in np.radians((0, 90, 180, 270)):
        q = np.array([204, 202, 0, 0, 0, 0, s, s, 0, th, 0, 0, 1, 1, 0, 0], float)
        f = model(q, P, X, H, mirror).reshape(-1, 2)
        q[10:12] -= f.mean(0)                             # T from the rest
        q, cost = lm(q, (P, X, H, mirror))
        if best is None or cost < best[1]:
            best = (q, cost, mirror)
q, cost, mirror = best
res = model(q, P, X, H, mirror).reshape(-1, 2)
err = np.hypot(*res.T)
scale = np.sqrt(abs(np.linalg.det(np.array([[q[5], q[6]], [q[7], q[8]]]))))
names = 'cx cy k1 k2 k3 a b c d theta tx ty sx sy g1 g2'.split()
fit = dict(zip(names, map(float, q)), mirror=mirror, rms_mm=float(np.sqrt((err ** 2).mean())),
           p95_mm=float(np.percentile(err, 95)), mm_per_px_centre=float(scale), corners=len(P),
           views=[dict(name=n, corners=c, markers=m) for n, c, m in views])
(folder / 'fit.json').write_text(json.dumps(fit, indent=1))
print(json.dumps({k: (round(v, 5) if isinstance(v, float) else v) for k, v in fit.items() if k != 'views'}))
print('theta %.2f deg, board print scale x %.4f y %.4f, centre %.4f mm/px (%.1f px/mm)' % (
    np.degrees(q[9]) % 360, q[12], q[13], scale, 1 / scale))
# by distance from the centre: where the model fits worse
d = np.hypot(*(P - q[:2]).T)
for lo, hi in ((0, 80), (80, 150), (150, 220), (220, 400)):
    m = (d >= lo) & (d < hi)
    if m.any():
        print(f'  {lo:3d}-{hi:3d} px from the centre: {m.sum():4d} corners, rms {np.sqrt((err[m] ** 2).mean()):.3f} mm')
# per shot: the mean residual (a shift: head, settle, height) vs the spread inside it (the lens model)
view_of = np.concatenate([[i] * n for i, n in enumerate(counts)])
shifts = np.array([res[view_of == i].mean(0) for i in range(len(counts))])
inner = np.concatenate([res[view_of == i] - shifts[i] for i in range(len(counts))])
print('per-shot shift rms %.3f mm (max %.3f), within-shot rms %.3f mm' % (
    np.sqrt((shifts ** 2).sum(1).mean()), np.hypot(*shifts.T).max(), np.sqrt((inner ** 2).sum(1).mean())))
for (hx, hy), sh in sorted(zip(heads, shifts), key=lambda t: -np.hypot(*t[1]))[:6]:
    print(f'  head {hx:g},{hy:g}: shift {sh[0]:+.3f} {sh[1]:+.3f} mm')
# within-shot error: does it follow the board (a corner's own bias: the label not flat, the print) or the
# picture (a pixel region's bias: the lens model)?
ids_all = np.concatenate([np.flatnonzero((OBJ[:, None] == x).all(2).any(1) * 0 + 1)[:0] for x in []] or [[]])
key = np.round(X, 3)
corner_ids = np.unique(key, axis=0, return_inverse=True)[1].ravel()
by_corner = np.zeros((corner_ids.max() + 1, 2))
for k in range(len(by_corner)):
    by_corner[k] = inner[corner_ids == k].mean(0)
left_c = inner - by_corner[corner_ids]
cell = (P // 50).astype(int)
cell_ids = cell[:, 0] * 100 + cell[:, 1]
by_pix = {c: left_c[cell_ids == c].mean(0) for c in np.unique(cell_ids)}
left_p = left_c - np.array([by_pix[c] for c in cell_ids])
print('within-shot %.3f -> corner biases out %.3f -> pixel-region biases out %.3f mm' % (
    np.sqrt((inner ** 2).sum(1).mean()), np.sqrt((left_c ** 2).sum(1).mean()), np.sqrt((left_p ** 2).sum(1).mean())))
print('corner biases rms %.3f mm (their spread across the board)' % np.sqrt((by_corner ** 2).sum(1).mean()))
