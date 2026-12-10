# Limn cam - the tool camera's lens: picture px <-> bed mm, calibrated on a ChArUco board
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# The plotter is the rig: the camera can't tilt or zoom and the head's XY is known to ~0.02 mm, so one
# board shot from a grid of head positions gives the lens. Picture px p -> mm from the head, on the plane
# the board lies in:
#   u = (p - c)(1 + k1 r^2 + k2 r^4 + k3 r^6),  r = |p - c| / R0
#   rel = A u / (1 + g . u / R0)        A: 2 x 2 px -> mm (the sensor's turn, scale, handedness); g: tilt
# bed(p) = head + rel(p) h(z) + offset, h(z) = (lens_z - z) / (lens_z - z_cal): the same rays met higher or
# lower. The board's corners: bed = R(theta) M S X + T (M: mirror, S: its print scale x, y). The lens fit
# can't tell the camera's offset from the board's place (both shift every corner alike): offset stays 0
# there and comes from marks of known place (a pen's crosses), which also give the paper's h.
import json
import re
import time
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

R0 = 200.0                                  # px: the radius unit
BOARDS_FILE = Path(__file__).with_name('boards.toml')
LENS_KEYS = ('cx', 'cy', 'k1', 'k2', 'k3', 'a', 'b', 'c', 'd', 'g1', 'g2')
POSE_KEYS = ('theta', 'tx', 'ty', 'sx', 'sy')
MAX_RMS = 0.3                               # mm: a lens fit worse than this is refused
VALID_R = 215.0                             # px from the centre the board's corners reached (beyond: extrapolated)
EDGE = 12                                   # px: the picture's own edge, left out


@dataclass
class Board:
    name: str
    dictionary: str
    squares: tuple[int, int]
    square: float                           # mm, as designed
    marker: float
    z: float = 0.0                          # its plane, bed mm
    head_x: tuple[float, float] | None = None   # the head's sweep over it (a fixed board), mm
    head_y: tuple[float, float] | None = None
    grid: tuple[int, int] = (7, 7)
    tool: bool = False                      # reachable with a tool carried
    bed: str = ''
    note: str = ''
    page: tuple[float, float] | None = None     # a label to print, mm (label_svg): put down anywhere, then placed()
    span: float = 9.0                       # placed: the head sweeps +- this around the board's centre (the a5-frame's
                                            # 18 x 17 mm over its 21 mm board: corners all over the picture)

    def cv(self):
        import cv2
        d = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, self.dictionary))
        return cv2.aruco.CharucoBoard(tuple(self.squares), self.square, self.marker, d)

    def corners(self):
        '''The inner corners, board mm (OpenCV's order: the ids).'''
        return self.cv().getChessboardCorners()[:, :2].astype(float)

    def placed(self, at, offset):
        '''This board put down with its centre at `at` (bed mm), the camera `offset` from the head: the board
        with the head's sweep around it.'''
        hx, hy = at[0] - offset[0], at[1] - offset[1]
        return replace(self, head_x=(hx - self.span, hx + self.span), head_y=(hy - self.span, hy + self.span))

    def sweep(self):
        '''Head XY of the shots: a serpentine grid.'''
        if not (self.head_x and self.head_y):
            raise ValueError(f'board {self.name}: no head_x/head_y (not a fixed board)')
        xs, ys = np.linspace(*self.head_x, self.grid[0]), np.linspace(*self.head_y, self.grid[1])
        return [(float(x), float(y)) for i, x in enumerate(xs) for y in (ys if i % 2 == 0 else ys[::-1])]


def label_svg(board: Board, page=None):
    '''The board as a label to print (SVG, mm), centred on `page` (its own; else the board + 5 mm a side), a line
    under it saying what it is. Drawn from OpenCV's own picture of the board (the detector reads what is printed:
    2026-12-10, the 11-28 B1 label matched it pixel for pixel), on its markers' cell grid (4 x 4 bits + a border:
    3 mm markers -> 0.5 mm cells = 4 dots of a 203 dpi label printer), runs of black merged into rects.'''
    bits = int(re.search(r'(\d+)X\1', board.dictionary).group(1)) + 2
    cell = board.marker / bits
    k = board.square / cell
    px = cell if abs(k - round(k)) < 1e-6 else 0.05     # mm a pixel: the cells exactly, else fine
    nx, ny = board.squares
    img = board.cv().generateImage((round(nx * board.square / px), round(ny * board.square / px)), marginSize=0,
                                   borderBits=1)
    w, h = nx * board.square, ny * board.square
    W, H = page or board.page or (w + 10, h + 10)
    ox, oy = (W - w) / 2, (H - h) / 2
    rects, open_ = [], {}           # (x0, x1) -> top row: a run going on down the rows
    for j in range(img.shape[0] + 1):
        row = img[j] < 128 if j < img.shape[0] else np.zeros(img.shape[1], bool)
        edges = np.flatnonzero(np.diff(np.r_[0, row.astype(np.int8), 0]))
        runs = set(zip(edges[::2].tolist(), edges[1::2].tolist()))
        for run in [r for r in open_ if r not in runs]:
            top = open_.pop(run)
            rects.append((run[0], top, run[1] - run[0], j - top))
        for run in runs:
            open_.setdefault(run, j)
    g = lambda v: f'{v:.4f}'.rstrip('0').rstrip('.')
    body = '\n'.join(f'<rect x="{g(ox + x * px)}" y="{g(oy + y * px)}" width="{g(cw * px)}" height="{g(rh * px)}"/>'
                     for x, y, cw, rh in sorted(rects, key=lambda r: (r[1], r[0])))
    words = f'limn {board.name} · ChArUco {board.dictionary[5:]} {nx}x{ny} · {board.square:g}/{board.marker:g} mm'
    size = min(2.4, oy * 0.6, (min(W, 48.0) - 4) / (0.56 * len(words)))     # within a 48 mm print (the B1's 384 dots)
    text = (f'<text x="{g(W / 2)}" y="{g(H - min(1.2, oy / 3))}" font-size="{g(round(size, 2))}" text-anchor="middle" '
            f'font-family="sans-serif">{words}</text>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{g(W)}mm" height="{g(H)}mm" viewBox="0 0 {g(W)} {g(H)}" '
            f'shape-rendering="crispEdges">\n<g fill="#000">\n{body}\n</g>\n{text}\n</svg>\n')


def boards(path=BOARDS_FILE):
    raw = tomllib.loads(Path(path).read_text())
    return {k: Board(name=k, **{f: tuple(v) if isinstance(v, list) else v for f, v in b.items()})
            for k, b in raw.items()}


def detect(grey, board: Board, up=2, sigma=3.0, win=10):
    '''ChArUco corners in a picture (uint8 grey) -> (px N x 2, ids N, markers seen). Found 2x up (the
    markers' cells are ~2-3 px), then refined on the picture blurred by `sigma` px in a +-`win` px window:
    the mosaic's dot pattern and the dark band under bright edges pull a tight window around (repeat shots
    2.2 px sd -> 0.2, 2026-11-28).'''
    import cv2
    big = cv2.resize(grey, None, fx=up, fy=up, interpolation=cv2.INTER_CUBIC)
    params = cv2.aruco.DetectorParameters()
    params.adaptiveThreshWinSizeMax = 63
    cp = cv2.aruco.CharucoParameters()
    cp.minMarkers = 1
    cc, ci, _, mi = cv2.aruco.CharucoDetector(board.cv(), cp, params).detectBoard(big)
    markers = 0 if mi is None else len(mi)
    if ci is None:
        return np.zeros((0, 2)), np.zeros(0, int), markers
    soft = cv2.GaussianBlur(grey, (0, 0), sigma).astype(np.float32)
    px = cv2.cornerSubPix(soft, (cc.reshape(-1, 2) / up).astype(np.float32), (win, win), (-1, -1),
                          (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 100, 0.001))
    return px.reshape(-1, 2).astype(float), ci.ravel().astype(int), markers


@dataclass
class Shot:
    name: str
    head: tuple[float, float]
    px: np.ndarray
    ids: np.ndarray
    markers: int = 0


def _rel(lens, P):
    cx, cy, k1, k2, k3, a, b, c, d, g1, g2 = lens
    dp = np.asarray(P, float) - (cx, cy)
    r2 = (dp ** 2).sum(-1) / R0 ** 2
    u = dp * (1 + k1 * r2 + k2 * r2 ** 2 + k3 * r2 ** 3)[..., None]
    return (u @ np.array([[a, c], [b, d]])) / (1 + u @ np.array([g1, g2]) / R0)[..., None]


def _pose(pose, X, mirror):
    th, tx, ty, sx, sy = pose
    R = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
    return (X * (sx, sy) * (1, mirror)) @ R.T + (tx, ty)


@dataclass
class Lens:
    '''A fitted lens: px <-> bed mm for the head at `head`, on the plane at z.'''
    params: dict
    z_cal: float = 0.0                      # the plane it was fitted in
    lens_z: float | None = None             # the lens' height (bed z): None = every plane like z_cal
    offset: tuple[float, float] = (0.0, 0.0)    # mm: from marks of known place, 0 until then
    z_ref: float | None = None              # the plane the offset was measured on (the paper): z=None means it
    picture: dict = field(default_factory=dict)  # the settings the px belong to (rotate, flip, size)
    meta: dict = field(default_factory=dict)     # board, quality, date, registers, mount

    @property
    def q(self):
        return np.array([self.params[k] for k in LENS_KEYS], float)

    def h(self, z=None):
        z = self.z_ref if z is None else z
        if z is None or self.lens_z is None:
            return 1.0
        return (self.lens_z - z) / (self.lens_z - self.z_cal)

    def rel(self, px):
        return _rel(self.q, px)

    def px_of(self, rel, iters=40, max_step=40.0):
        '''rel mm -> px: damped Newton from the linear guess, per point. Far outside the picture the
        distortion's polynomial folds back: no answer there (NaN).'''
        rel = np.atleast_2d(np.asarray(rel, float))
        q = self.q
        Ainv, g = np.linalg.inv(np.array([[q[5], q[7]], [q[6], q[8]]])), q[9:11]
        u = rel @ Ainv
        for _ in range(5):                  # the tilt undone
            u = (rel * (1 + u @ g / R0)[:, None]) @ Ainv
        ru = np.hypot(*u.T) / R0            # the radial factor undone: bisection on its rising part
        lo, hi = np.zeros_like(ru), np.maximum(ru, 1e-9) * 3
        for _ in range(50):
            mid = (lo + hi) / 2
            m2 = mid ** 2
            over = mid * (1 + q[2] * m2 + q[3] * m2 ** 2 + q[4] * m2 ** 3) > ru
            lo, hi = np.where(over, lo, mid), np.where(over, mid, hi)
        p = q[:2] + u * (lo / np.maximum(ru, 1e-12))[:, None]
        e = 1e-3
        for _ in range(iters):
            f0 = _rel(q, p)
            f = f0 - rel
            jx, jy = (_rel(q, p + (e, 0)) - f0) / e, (_rel(q, p + (0, e)) - f0) / e
            det = jx[:, 0] * jy[:, 1] - jy[:, 0] * jx[:, 1]
            det = np.where(np.abs(det) > 1e-12, det, np.nan)
            step = np.stack([jy[:, 1] * f[:, 0] - jy[:, 0] * f[:, 1],
                             jx[:, 0] * f[:, 1] - jx[:, 1] * f[:, 0]], -1) / det[:, None]
            n = np.hypot(*step.T)[:, None]
            p = p - step * np.minimum(1.0, max_step / np.maximum(n, 1e-12))
            if np.nanmax(np.abs(f), initial=0) < 1e-7:
                break
        bad = ~np.isfinite(p).all(1) | (np.hypot(*(_rel(q, p) - rel).T) > 1e-4)
        p[bad] = np.nan
        return p

    def to_bed(self, px, head, z=None):
        '''Picture px (N x 2) seen with the head at `head` -> bed mm on the plane at z (None: z_cal).'''
        return np.asarray(head, float) + self.rel(px) * self.h(z) + self.offset

    def to_px(self, bed, head, z=None):
        return self.px_of((np.asarray(bed, float) - head - self.offset) / self.h(z))

    def centre(self, head=(0.0, 0.0), z=None):
        '''Where the picture's middle looks: bed mm (with the head at `head`).'''
        w, h = self.picture.get('size', (404, 408))
        return self.to_bed(np.array([[(w - 1) / 2, (h - 1) / 2]]), head, z)[0]

    def to_json(self):
        return dict(params=self.params, z_cal=self.z_cal, lens_z=self.lens_z, offset=list(self.offset),
                    z_ref=self.z_ref, picture=self.picture, meta=self.meta)

    @classmethod
    def from_json(cls, d):
        return cls(params=d['params'], z_cal=d.get('z_cal', 0.0), lens_z=d.get('lens_z'),
                   offset=tuple(d.get('offset', (0, 0))), z_ref=d.get('z_ref'), picture=d.get('picture', {}),
                   meta=d.get('meta', {}))

    def set_plane(self, offset, h, z):
        '''The offset and the scale h measured on the plane at z (the paper): the lens' height follows.'''
        self.offset, self.z_ref = (float(offset[0]), float(offset[1])), float(z)
        self.lens_z = None if abs(h - 1) < 1e-4 else (h * self.z_cal - z) / (h - 1)

    def valid(self, px, r=VALID_R):
        '''Picture px the fit holds for: inside r px of the centre (VALID_R: where the board's corners
        reached), off the picture's edge.'''
        px = np.atleast_2d(px)
        w, hgt = self.picture.get('size', (404, 408))
        return ((np.hypot(*(px - self.q[:2]).T) <= r) & (px[:, 0] >= EDGE) & (px[:, 1] >= EDGE)
                & (px[:, 0] <= w - 1 - EDGE) & (px[:, 1] <= hgt - 1 - EDGE))

    def square(self, z=None, n=720, r=VALID_R):
        '''Half the side (mm) of the largest square, upright on the bed and centred where the picture's centre
        looks, that the picture covers within r px of its centre.'''
        c = self.q[:2]
        t = np.linspace(0, 2 * np.pi, n, endpoint=False)
        d = np.stack([np.cos(t), np.sin(t)], -1)
        rr = np.full(n, float(r))
        for _ in range(400):                # the boundary of the region along each ray
            bad = ~self.valid(c + d * rr[:, None], r)
            if not bad.any():
                break
            rr[bad] -= 1.0
        rel = self.rel(c + d * rr[:, None]) * self.h(z)
        return float(np.abs(rel).max(1).min())

    def axes(self, frame='bed'):
        '''Bed directions of an output picture's x and y (its y down). bed: +X right, +Y up (scan.py's turn 0);
        picture: the camera's own, to the nearest quarter turn (the view as it is shown, undistorted).'''
        if frame == 'bed':
            return np.array([1.0, 0.0]), np.array([0.0, -1.0])
        q = self.q

        def snap(v):
            i = int(np.argmax(np.abs(v)))
            out = np.zeros(2)
            out[i] = np.sign(v[i])
            return out
        return snap(np.array([q[5], q[7]])), snap(np.array([q[6], q[8]]))

    def rect_map(self, half, ppm, z=None, frame='bed', r=VALID_R):
        '''For a picture resampled onto the bed: (map_x, map_y) float32 for cv2.remap, a square 2 half mm a
        side at ppm px/mm, centred where the picture's centre looks, its axes by `frame` (axes()). Picture px
        past r from the centre: black.'''
        n = int(round(2 * half * ppm))
        a = (np.arange(n) + 0.5) / ppm - half
        ex, ey = self.axes(frame)
        I, J = np.meshgrid(a, a)
        rel = I.ravel()[:, None] * ex + J.ravel()[:, None] * ey
        px = self.px_of(rel / self.h(z))
        px[~self.valid(np.nan_to_num(px, nan=-1e3), r)] = -1          # outside: black
        m = px.reshape(n, n, 2).astype(np.float32)
        return m[..., 0], m[..., 1]


def lm(fun, q, iters=200, free=None):
    '''Levenberg-Marquardt on residuals fun(q); `free`: a mask of the parameters to move.'''
    free = np.ones(len(q), bool) if free is None else np.asarray(free)
    idx = np.flatnonzero(free)
    lam, f = 1e-3, fun(q)
    cost = f @ f
    for _ in range(iters):
        J = np.empty((len(f), len(idx)))
        for j, i in enumerate(idx):
            dq = q.copy()
            dq[i] += 1e-6 * max(1.0, abs(q[i]))
            J[:, j] = (fun(dq) - f) / (dq[i] - q[i])
        g, A = J.T @ f, J.T @ J
        while True:
            step = np.zeros(len(q))
            step[idx] = np.linalg.solve(A + lam * np.diag(np.diag(A) + 1e-12), -g)
            f2 = fun(q + step)
            if f2 @ f2 < cost:
                q, f, cost, lam = q + step, f2, f2 @ f2, lam / 3
                break
            lam *= 10
            if lam > 1e12:
                return q, cost
        if np.abs(step).max() < 1e-10:
            break
    return q, cost


def _stack(shots, obj):
    P = np.concatenate([s.px for s in shots])
    X = np.concatenate([obj[s.ids] for s in shots])
    H = np.concatenate([np.tile(s.head, (len(s.ids), 1)) for s in shots])
    view = np.concatenate([[i] * len(s.ids) for i, s in enumerate(shots)])
    return P, X, H, view


def _fit_once(shots, obj, mm_per_px, size):
    P, X, H, _ = _stack(shots, obj)
    best = None
    for mirror in (1, -1):
        for th in np.radians((0, 90, 180, 270)):
            q = np.array([(size[0] - 1) / 2, (size[1] - 1) / 2, 0, 0, 0, 0, mm_per_px, mm_per_px, 0, 0, 0,
                          th, 0, 0, 1, 1], float)

            def fun(q, mirror=mirror):
                return (_pose(q[11:], X, mirror) - H - _rel(q[:11], P)).ravel()
            q[12:14] -= fun(q).reshape(-1, 2).mean(0)         # T from the rest
            q, cost = lm(fun, q)
            if best is None or cost < best[1]:
                best = (q, cost, mirror)
    return best


def fit(shots, board: Board, size=(404, 408), mm_per_px=1 / 17.0, min_corners=6, drop=3.5):
    '''Lens + board pose from shots. Corners off by > drop x rms are dropped and the fit redone (once), then
    shots whose own error stands out (> 2.5 x the median shot's). -> (Lens, report).'''
    obj = board.corners()
    shots = [s for s in shots if len(s.ids) >= min_corners]
    if len(shots) < 8:
        raise ValueError(f'{len(shots)} usable shots: 8 or more needed')
    q, _, mirror = _fit_once(shots, obj, mm_per_px, size)
    dropped_corners, dropped_shots = 0, []
    for _ in range(2):
        P, X, H, view = _stack(shots, obj)
        err = np.hypot(*(_pose(q[11:], X, mirror) - H - _rel(q[:11], P)).T)
        rms = np.sqrt((err ** 2).mean())
        per = np.array([np.sqrt((err[view == i] ** 2).mean()) for i in range(len(shots))])
        bad_shot = per > 2.5 * np.median(per)
        keep = err <= max(drop * rms, 0.05)
        if keep.all() and not bad_shot.any():
            break
        dropped_shots += [shots[i].name for i in np.flatnonzero(bad_shot)]
        new = []
        for i, s in enumerate(shots):
            k = keep[view == i]
            if not bad_shot[i] and k.sum() >= min_corners:
                new.append(Shot(s.name, s.head, s.px[k], s.ids[k], s.markers))
                dropped_corners += int((~k).sum())
        shots = new
        q, _, mirror = _fit_once(shots, obj, mm_per_px, size)
    lens = Lens(params=dict(zip(LENS_KEYS, map(float, q[:11]))), z_cal=board.z,
                picture=dict(size=list(size)))
    pose = dict(zip(POSE_KEYS, map(float, q[11:])), mirror=mirror)
    rep = report(lens, pose, shots, obj)
    rep.update(dropped_corners=dropped_corners, dropped_shots=dropped_shots, board=board.name)
    return lens, pose, rep


def report(lens, pose, shots, obj):
    P, X, H, view = _stack(shots, obj)
    res = _pose(np.array([pose[k] for k in POSE_KEYS]), X, pose['mirror']) - H - lens.rel(P)
    err = np.hypot(*res.T)
    q = lens.q
    mmpx = float(np.sqrt(abs(q[5] * q[8] - q[6] * q[7])))
    d = np.hypot(*(P - q[:2]).T)
    rings = []
    for lo, hi in ((0, 80), (80, 150), (150, 220), (220, 400)):
        m = (d >= lo) & (d < hi)
        if m.any():
            rings.append(dict(px=[lo, hi], corners=int(m.sum()), rms_mm=float(np.sqrt((err[m] ** 2).mean()))))
    shifts = np.array([res[view == i].mean(0) for i in range(len(shots))])
    worst = sorted(zip(shots, shifts), key=lambda t: -np.hypot(*t[1]))[:5]
    return dict(rms_mm=float(np.sqrt((err ** 2).mean())), p95_mm=float(np.percentile(err, 95)),
                max_mm=float(err.max()), corners=len(P), shots=len(shots), mm_per_px=mmpx, px_per_mm=1 / mmpx,
                rings=rings, shift_rms_mm=float(np.sqrt((shifts ** 2).sum(1).mean())),
                worst_shifts=[dict(name=s.name, head=list(s.head), shift=[float(v) for v in sh]) for s, sh in worst],
                print_scale=[pose['sx'], pose['sy']], theta_deg=float(np.degrees(pose['theta']) % 360),
                board_at=[pose['tx'], pose['ty']])


def fit_offset(lens: Lens, marks, height=False, drop=3.0):
    '''Marks of known bed place seen in pictures: [(px (2,), head (2,), bed (2,))] -> the camera's offset
    (and with height=True, h: the scale of their plane against the fitted one). Marks off by > drop x rms
    (a cross cut by the picture's edge, a pen's tail) are dropped once. -> (offset, h, rms mm, kept mask).'''
    px = np.array([m[0] for m in marks], float)
    head = np.array([m[1] for m in marks], float)
    bed = np.array([m[2] for m in marks], float)
    rel = lens.rel(px)
    keep = np.ones(len(marks), bool)
    for _ in range(2):
        def fun(v):
            return (head[keep] + rel[keep] * v[2] + v[:2] - bed[keep]).ravel()
        v = np.array([0.0, 0.0, 1.0])
        v[:2] = (bed - head - rel)[keep].mean(0)
        v, _ = lm(fun, v, free=[True, True, height])
        err = np.hypot(*(head + rel * v[2] + v[:2] - bed).T)
        rms = np.sqrt((err[keep] ** 2).mean())
        new = err <= max(drop * rms, 0.15)
        if (new == keep).all():
            break
        keep = new
    return (float(v[0]), float(v[1])), float(v[2]), float(np.sqrt((err[keep] ** 2).mean())), keep


def save(lens: Lens, folder):
    '''-> folder/lens.json; the one before kept as lens-<its date>.json.'''
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / 'lens.json'
    if p.exists():                          # by when it was saved (the lens' own date: when it was fitted)
        meta = json.loads(p.read_text()).get('meta', {})
        old = meta.get('saved') or meta.get('date') or time.strftime('%Y-%m-%d %H:%M:%S')
        p.rename(folder / f'lens-{str(old).replace(":", "").replace(" ", "-")}.json')
    now = time.strftime('%Y-%m-%d %H:%M:%S')
    lens.meta.setdefault('date', now)
    lens.meta['saved'] = now
    p.write_text(json.dumps(lens.to_json(), indent=1))
    return p


def load(folder):
    p = Path(folder) / 'lens.json'
    return Lens.from_json(json.loads(p.read_text())) if p.exists() else None
