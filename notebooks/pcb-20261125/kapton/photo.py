# 2026-11-25 night: where the board is, in the knife's frame, from one IR Top frame: the camera model (camfit,
# cam.json), the knife's weeded squares (fid.py FIDS) -> the marker's offset and height over the board (ox, oy, h),
# then the copper (both boards' svgs as placed) registered on the frame's edges -> a rigid fit per board.
# PYTHONPATH=../../..:. ../../../.venv/bin/python photo.py FRAME.jpg [--fids 3,4,5] [--h 40]
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

import camfit
import fid
import geo

HERE = Path(__file__).parent


def bed_grid():
    h, w = int(geo.BEDWH[1] * geo.PX), int(geo.BEDWH[0] * geo.PX)
    c, r = np.meshgrid(np.arange(w), np.arange(h))
    return np.column_stack([geo.BED0[0] + c.ravel() / geo.PX, geo.BED0[1] + r.ravel() / geo.PX]), (h, w)


def rectify(im, cam, v, grid=None):
    pts, shape = grid or bed_grid()
    uv = camfit.project(cam, pts, v).reshape(*shape, 2).astype(np.float32)
    return cv2.remap(im, uv[..., 0], uv[..., 1], cv2.INTER_LINEAR)


def bed_rc(x, y):
    return (x - geo.BED0[0]) * geo.PX, (y - geo.BED0[1]) * geo.PX


def find_square(gray, x, y, side=fid.SIDE, search=2.0):
    '''a square's centre near bed (x, y) in a rectified gray image: its outline's edges matched (sign-free)'''
    s = int(round(side * geo.PX))
    pad = int(round(search * geo.PX)) + s
    cx, cy = bed_rc(x, y)
    x0, y0 = int(cx) - pad, int(cy) - pad
    win = gray[y0:y0 + 2 * pad, x0:x0 + 2 * pad].astype(np.float32)
    gx, gy = cv2.Sobel(win, cv2.CV_32F, 1, 0), cv2.Sobel(win, cv2.CV_32F, 0, 1)
    mag = cv2.GaussianBlur(np.hypot(gx, gy), (0, 0), 2)
    t = np.zeros((s + 20, s + 20), np.float32)
    cv2.rectangle(t, (10, 10), (10 + s, 10 + s), 1.0, 3)
    t = cv2.GaussianBlur(t, (0, 0), 2)
    res = cv2.matchTemplate(mag, t, cv2.TM_CCOEFF_NORMED)
    _, score, _, (mx, my) = cv2.minMaxLoc(res)
    # sub-pixel: a parabola through the peak's neighbours
    def sub(a, b, c):
        d = a - 2 * b + c
        return 0.0 if d == 0 else 0.5 * (a - c) / d
    if 0 < mx < res.shape[1] - 1 and 0 < my < res.shape[0] - 1:
        mx += sub(res[my, mx - 1], res[my, mx], res[my, mx + 1])
        my += sub(res[my - 1, mx if isinstance(mx, int) else int(round(mx))], res[my, int(round(mx))], res[my + 1, int(round(mx))])
    px, py = x0 + mx + 10 + s / 2, y0 + my + 10 + s / 2
    return geo.to_bed(px, py), score


def find_dark(gray, x, y, side=fid.SIDE, search=2.5):
    '''a marker-filled square's centre near bed (x, y) in a rectified gray image: a filled square matched, then
    the centroid of its dark (darker than the ring round it, weighted by how much)'''
    s = int(round(side * geo.PX))
    pad = int(round(search * geo.PX)) + s
    cx, cy = bed_rc(x, y)
    x0, y0 = int(cx) - pad, int(cy) - pad
    win = cv2.GaussianBlur(gray[y0:y0 + 2 * pad, x0:x0 + 2 * pad].astype(np.float32), (0, 0), 2)
    m = s // 2
    t = np.full((s + 2 * m, s + 2 * m), 1.0, np.float32)
    t[m:m + s, m:m + s] = 0.0
    res = cv2.matchTemplate(win, t, cv2.TM_CCOEFF_NORMED)
    _, score, _, (mx, my) = cv2.minMaxLoc(res)
    # centroid of the dark inside the square's box grown by a quarter side, against the ring's level
    g = s // 4
    a0, b0 = max(0, mx + m - g), max(0, my + m - g)
    box_ = win[b0:my + m + s + g, a0:mx + m + s + g]
    ring = np.concatenate([win[my:my + m, mx:mx + s + 2 * m].ravel(), win[my + m + s:my + s + 2 * m, mx:mx + s + 2 * m].ravel()])
    wgt = np.clip(np.median(ring) - box_, 0, None)
    wgt[wgt < 0.3 * wgt.max()] = 0
    rr, cc = np.mgrid[0:box_.shape[0], 0:box_.shape[1]]
    px, py = x0 + a0 + (wgt * cc).sum() / wgt.sum(), y0 + b0 + (wgt * rr).sum() / wgt.sum()
    return geo.to_bed(px, py), score


def solve_v(cam, nominal, pixels, v0):
    '''the board plane's 3rd column putting the nominal bed points on these image pixels'''
    v, r = camfit.lm(lambda v: (camfit.project(cam, nominal, v) - pixels).ravel(), v0)
    return v, r.reshape(-1, 2)


def init_v(cam, im, v0):
    '''a first board plane from the copper (placed to ~1 mm): the frame rectified at the marker's plane over the
    whole bed (5 px/mm), the copper matched on it (shift, then affine ECC), then the v that maps the board so'''
    keep = geo.PX, geo.BED0, geo.BEDWH
    geo.PX, geo.BED0, geo.BEDWH = 5.0, (-20.0, -20.0), (220.0, 220.0)
    try:
        cu = geo.copper_bed().astype(np.float32)
        gray = cv2.cvtColor(rectify(im, cam, v0, bed_grid()), cv2.COLOR_BGR2GRAY)
    finally:
        geo.PX, geo.BED0, geo.BEDWH = keep
    tpl, img = edges(cu, 1.0), edges(gray, 1.0)
    ys, xs = np.nonzero(cu)
    r0, r1, c0, c1 = ys.min() - 10, ys.max() + 10, xs.min() - 10, xs.max() + 10
    T = cv2.GaussianBlur(tpl[r0:r1, c0:c1], (0, 0), 2)
    I = cv2.GaussianBlur(img, (0, 0), 2)
    best = None
    for s in np.arange(0.80, 1.21, 0.02):
        Ts = cv2.resize(T, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        res = cv2.matchTemplate(I, Ts, cv2.TM_CCOEFF_NORMED)
        _, sc, _, loc = cv2.minMaxLoc(res)
        if best is None or sc > best[0]:
            best = (sc, s, loc)
    sc, s, (lx, ly) = best
    print('match score', round(sc, 3), 'scale', round(s, 2), flush=True)
    # template px p -> image px: s * (p - (c0, r0)) + (lx, ly)
    warp = np.array([[s, 0, lx - s * c0], [0, s, ly - s * r0]], np.float32)
    cc = sc
    sh, resp = (warp[0, 2], warp[1, 2]), sc
    def aff(xy):
        q = (np.asarray(xy) + 20.0) * 5.0
        return (q @ warp[:, :2].T + warp[:, 2]) / 5.0 - 20.0
    X = np.array([[x, y] for x in np.linspace(45, 105, 7) for y in np.linspace(25, 115, 7)])
    v, r = solve_v(cam, X, camfit.project(cam, aff(X), v0), v0)
    print('init shift mm', np.round(np.array(sh) / 5.0, 2), 'phase resp', round(resp, 3), 'map res px', round(float(np.abs(r).max()), 2))
    return v, float(cc), warp


def edges(a, blur=1.5):
    a = a.astype(np.float32)
    g = np.hypot(cv2.Sobel(a, cv2.CV_32F, 1, 0), cv2.Sobel(a, cv2.CV_32F, 0, 1))
    return cv2.GaussianBlur(g, (0, 0), blur)


def register_board(gray, key, mask_out=()):
    '''the board's copper (nominal placement) onto the rectified frame: Euclidean ECC on edges'''
    O = geo.objs()
    cu = geo.copper_bed({k: (O[k].placement if k == key else geo.Placement(x=-999, y=-999)) for k in O})
    ys, xs = np.nonzero(cu)
    pad = 40
    r0, r1, c0, c1 = ys.min() - pad, ys.max() + pad, xs.min() - pad, xs.max() + pad
    tpl, img = edges(cu[r0:r1, c0:c1]), edges(gray[r0:r1, c0:c1])
    msk = np.ones(tpl.shape, np.uint8)
    for (x, y, rr) in mask_out:
        cx, cy = bed_rc(x, y)
        cv2.circle(msk, (int(cx - c0), int(cy - r0)), int(rr * geo.PX), 0, -1)
    warp = np.eye(2, 3, dtype=np.float32)
    crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 300, 1e-6)
    for blur in (6, 3, 1.5):            # coarse to fine
        t2, i2 = cv2.GaussianBlur(tpl, (0, 0), blur), cv2.GaussianBlur(img, (0, 0), blur)
        cc, warp = cv2.findTransformECC(t2, i2, warp, cv2.MOTION_EUCLIDEAN, crit, msk, 5)
    # warp maps template px -> image px (crop frame); as a bed rigid move: p_img = R p_tpl + t
    th = np.arctan2(warp[1, 0], warp[0, 0])
    R = warp[:, :2].astype(float)
    t_px = warp[:, 2].astype(float)
    # crop px -> bed: x = BED0 + (c + c0)/PX
    o = np.array([geo.BED0[0] + c0 / geo.PX, geo.BED0[1] + r0 / geo.PX])
    t_bed = t_px / geo.PX + o - R @ o
    return {'rot': round(float(np.degrees(th)), 4), 'tx': round(float(t_bed[0]), 4), 'ty': round(float(t_bed[1]), 4), 'cc': round(float(cc), 4)}


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('frame')
    ap.add_argument('--fids', default='0,1,2,4,5')
    ap.add_argument('--edges', action='store_true', help='unfilled squares: their outlines')
    ap.add_argument('--no-fids', action='store_true')
    a = ap.parse_args()
    cam = json.loads((HERE / 'cam.json').read_text())
    im = cv2.imread(a.frame)
    idx = [int(i) for i in a.fids.split(',')]
    nominal = np.array([fid.FIDS[i] for i in idx], float)
    grid = bed_grid()
    v0 = np.array(cam['H'])[:, 2]
    v, cc, warp = init_v(cam, im, v0)
    print('init: copper cc', round(cc, 3), 'affine', np.round(warp, 4).tolist())
    m = v
    if not a.no_fids:
        for it in range(3):
            gray = cv2.cvtColor(rectify(im, cam, m, grid), cv2.COLOR_BGR2GRAY)
            finder = find_square if a.edges else find_dark
            found = [finder(gray, x, y, search=2.5 if it == 0 else 1.0) for x, y in nominal]
            bed = np.array([f[0] for f in found])
            pixels = camfit.project(cam, bed, m)          # where the squares are in the frame
            m, res = solve_v(cam, nominal, pixels, m)
            print(it, 'squares at', np.round(bed, 3).tolist(), 'scores', [round(float(f[1]), 2) for f in found],
                  'res px', np.round(np.linalg.norm(res, axis=1), 2))
    gray = cv2.cvtColor(rectify(im, cam, m, grid), cv2.COLOR_BGR2GRAY)
    cv2.imwrite(str(HERE / 'tmp' / 'rectified.png'), gray)
    masks = [(x, y, 2.5) for x, y in fid.FIDS]
    fits = {k: register_board(gray, k, masks) for k in ('camera_board-2', 'etch_panel')}
    print(json.dumps(fits))
    (HERE / 'fit.json').write_text(json.dumps({'v': list(map(float, m)), 'fits': fits, 'frame': a.frame}, indent=1))
