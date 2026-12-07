'''Loupe (10.0.1.157) <-> bed, 2026-11-27: homography fitted on last night's ink (fast-20261126), by ICP.'''
import json
import sys
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).parent
FAST = HERE.parent / 'fast-20261126'
sys.path.insert(0, str(FAST))
import art  # noqa: E402


def model(step=0.25):
    '''Points (mm) along what was drawn in red: the two ladders, topo strokes, mesh dots.'''
    rows = [json.loads(l) for f in sorted((FAST / 'sheet').glob('*.jsonl')) for l in open(f)]
    paths = [r['pts'] for r in rows if r['kind'] in ('stroke', 'ride') and len(r['pts']) > 1]
    pts = [(r['x'], r['y']) for r in rows if r['kind'] == 'mesh_force']
    for p in paths:
        for a, b in zip(p, p[1:]):
            n = max(1, int(np.hypot(b[0] - a[0], b[1] - a[1]) / step))
            pts += [(a[0] + (b[0] - a[0]) * t / n, a[1] + (b[1] - a[1]) * t / n) for t in range(n)]
    return np.float32(pts)


def red(im):
    hsv = cv2.cvtColor(im, cv2.COLOR_BGR2HSV)
    h, s, v = cv2.split(hsv)
    return (((h < 8) | (h > 168)) & (s > 90) & (v > 60)).astype(np.uint8)


def nearest(mask):
    '''For each pixel: the nearest ink pixel's (x, y) and its distance.'''
    d, lab = cv2.distanceTransformWithLabels(1 - mask, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    ys, xs = np.nonzero(mask)
    lut = np.zeros((lab.max() + 1, 2), np.float32)
    lut[lab[ys, xs]] = np.c_[xs, ys]
    return d, lut[lab]


def icp(pts, mask, H, radii=(25, 12, 6, 4, 3), rounds=6):
    d, near = nearest(mask)
    h, w = mask.shape
    for r in radii:
        for _ in range(rounds):
            q = cv2.perspectiveTransform(pts.reshape(-1, 1, 2), H).reshape(-1, 2)
            ok = (q[:, 0] >= 0) & (q[:, 1] >= 0) & (q[:, 0] < w - 1) & (q[:, 1] < h - 1)
            qi = q[ok].astype(int)
            dd = d[qi[:, 1], qi[:, 0]]
            m = dd < r
            src, dst = pts[ok][m], near[qi[m, 1], qi[m, 0]]
            H, inl = cv2.findHomography(src, dst, cv2.RANSAC, max(2.0, r / 3))
        print(f'r {r}: {m.sum()} matched of {ok.sum()} in view, rms {np.sqrt((dd[m] ** 2).mean()):.2f} px', flush=True)
    return H


# picked by hand on still-01 (4056x3040): topo pear loops, topo box corner, paper ∞ crossings
PICKS = [((96.7, 99.0), (408, 550)), ((87.0, 103.2), (633, 750)), ((77.0, 118.0), (817, 1242)),
         ((12.5, 109.0), (2800, 1522)), ((12.5, 117.0), (2740, 1746)), ((12.5, 125.0), (2675, 1977))]


def init():
    src, dst = (np.float32([p[i] for p in PICKS]) for i in (0, 1))
    H, _ = cv2.findHomography(src, dst)
    q = cv2.perspectiveTransform(src.reshape(-1, 1, 2), H).reshape(-1, 2)
    print('picks residual px', np.round(np.hypot(*(q - dst).T), 1))
    return H


TAG11 = np.float32([[3088, 2299], [3424, 2391], [3343, 2723], [3007, 2630]])   # in still-01


def tags(im):
    det = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50), cv2.aruco.DetectorParameters())
    c, ids, _ = det.detectMarkers(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY))
    return {} if ids is None else {int(i): q.reshape(-1, 2) for i, q in zip(ids.ravel(), c)}


def moved(H0, im):
    '''H0 carried over by tag 11's move since still-01 (a similarity): the ICP's start after the camera moved.'''
    A, _ = cv2.estimateAffinePartial2D(TAG11, tags(im)[11])
    return np.vstack([A, [0, 0, 1]]) @ H0


if __name__ == '__main__':
    name = sys.argv[1] if len(sys.argv) > 1 else 'still-01'
    shots = Path.home() / 'limn-shot/feedback-20261127'
    im = cv2.imread(str(shots / f'{name}.jpg'))
    mask = red(im)
    pts = model()
    H = icp(pts, mask, moved(np.load(HERE / 'H-still01.npy'), im) if name != 'still-01' else init())
    np.save(HERE / 'H.npy', H)
    np.save(HERE / f'H-{name}.npy', H)
    print(H)
    ov = im.copy()
    q = cv2.perspectiveTransform(pts.reshape(-1, 1, 2), H).reshape(-1, 2).astype(int)
    for x, y in q:
        cv2.circle(ov, (x, y), 2, (255, 160, 0), -1)
    cv2.imwrite(str(shots / f'fit-{name}.jpg'), cv2.resize(ov, None, fx=0.4, fy=0.4))
