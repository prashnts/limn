# Ink on copper, a toy with the dynamics that matter for marker resist (2026-11-23):
# - the nib's contact width grows with press; its edge softens with press (a splayed tip);
# - the nib is a reservoir: drawing drains it (area inked per second), lifts refill it;
#   on copper nothing wicks, so a long fast stroke lays a thinner film as it goes (starvation);
# - a nib passing over film already there takes part of it away (the user: wet or dry, at the same
#   force the second time it erases its own path), more the harder it presses;
# - the etch: film under H_MIN is a pinhole, scaled by a sanding texture (scratches thin the film).
# Units: film thickness 1 = one fresh line from a full nib at the reference feed. Every constant here
# is a guess until the scrap ladder measures widths and the etch says where the holes are.
#
# uv run python notebooks/pcb-20261123/sim.py   -> sim-*.png + numbers
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE)]

PX = 0.025                  # mm per cell
H_MIN = 0.30                # film that holds in the etch (fresh line = 1): run #1 replay -> 4.6 % pinholes, as its photo


@dataclass
class Pen:
    w0: float = 0.30        # contact width at a kiss (press 0), mm
    w_k: float = 1.0        # + this x press (mm/mm): 0.15 -> 0.45
    soft0: float = 0.02     # edge softness, mm
    soft_k: float = 0.25    # + this x press
    tau: float = 2.0        # s, the nib refills toward full with this time constant
    cap: float = 22.0       # mm2 inked that drain a full nib once (F1500, w .45: drains as fast as it refills)
    erase0: float = 0.5     # share of the film under the nib taken at press 0.15
    erase_exp: float = 1.5
    feed_ref: float = 1500
    lift_s: float = 1.2     # s a lift + travel + touch gives the nib to refill


def width(pen, press):
    return pen.w0 + pen.w_k * press


def erase(pen, press):
    return min(0.95, pen.erase0 * (press / 0.15) ** pen.erase_exp)


def chunks(path, mm=4.0):
    p = np.asarray(path, float)[:, :2]
    seg = np.hypot(*np.diff(p, axis=0).T)
    out, cur, acc = [], [p[0]], 0.0
    for q, s in zip(p[1:], seg):
        cur.append(q)
        acc += s
        if acc >= mm:
            out.append((np.array(cur), acc))
            cur, acc = [q], 0.0
    if len(cur) > 1:
        out.append((np.array(cur), acc))
    return out


class Sheet:
    def __init__(self, bounds, pad=1.0):
        x0, y0, x1, y1 = bounds
        self.x0, self.y0 = x0 - pad, y0 - pad
        self.nx, self.ny = int((x1 - x0 + 2 * pad) / PX) + 1, int((y1 - y0 + 2 * pad) / PX) + 1
        self.h = np.zeros((self.ny, self.nx), np.float32)

    def window(self, pts, r):
        i0 = max(0, int((pts[:, 0].min() - r - self.x0) / PX))
        i1 = min(self.nx, int((pts[:, 0].max() + r - self.x0) / PX) + 2)
        j0 = max(0, int((pts[:, 1].min() - r - self.y0) / PX))
        j1 = min(self.ny, int((pts[:, 1].max() + r - self.y0) / PX) + 2)
        xs = self.x0 + (np.arange(i0, i1) + 0.5) * PX
        ys = self.y0 + (np.arange(j0, j1) + 0.5) * PX
        return (slice(j0, j1), slice(i0, i1)), *np.meshgrid(xs, ys)

    def stroke(self, pts, w, soft, film, e):
        '''One chunk: the film under it eroded by e, then `film` laid (a soft-edged band w wide).'''
        r = w / 2 + 3 * soft
        win, X, Y = self.window(pts, r)
        d = np.full(X.shape, np.inf, np.float32)
        for a, b in zip(pts[:-1], pts[1:]):
            ab = b - a
            L2 = float(ab @ ab) or 1e-12
            t = np.clip(((X - a[0]) * ab[0] + (Y - a[1]) * ab[1]) / L2, 0, 1)
            d = np.minimum(d, np.hypot(X - a[0] - t * ab[0], Y - a[1] - t * ab[1]))
        cover = 0.5 * (1 - np.tanh((d - w / 2) / max(soft, 1e-3)))      # 1 inside, 0 outside, soft edge
        h = self.h[win]
        h *= 1 - e * cover
        h += film * cover


def run(sheet, passes, pen):
    '''passes: [(paths, press, feed)] in order. -> log of the nib level per chunk.'''
    q, log = 1.0, []
    for paths, press, feed in passes:
        w, soft, e = width(pen, press), pen.soft0 + pen.soft_k * press, erase(pen, press)
        v = feed / 60
        for path in paths:
            q = 1 - (1 - q) * math.exp(-pen.lift_s / pen.tau)         # refills while up
            for pts, mm in chunks(path):
                dt = mm / v
                drain = w * v / pen.cap                               # per s, of a full nib
                # dq/dt = (1-q)/tau - q*drain  -> q* and its rate
                k = 1 / pen.tau + drain
                qs = (1 / pen.tau) / k
                q1 = qs + (q - qs) * math.exp(-k * dt)
                film = 0.5 * (q + q1) * (pen.feed_ref / feed) ** 0.3
                sheet.stroke(pts, w, soft, film, e)
                q = q1
                log.append(q)
    return log


def texture(shape, seed=1, amp=0.25):
    '''Sanding scratches: streaks at random angles, as a multiplier on the film that holds.'''
    rng = np.random.default_rng(seed)
    n = rng.normal(size=shape).astype(np.float32)
    k = np.ones(15, np.float32) / 15
    n = np.apply_along_axis(lambda r: np.convolve(r, k, 'same'), 1, n)     # streaks along x
    n /= n.std() or 1
    return 1 + amp * n


def score(sheet, cu, tex):
    '''Inside the copper: share under H_MIN (pinholes) and the film; in the gaps: ink that holds
    (a bridge / a ragged edge); the edge: how sharp (cells within 0.1 mm of an edge that hold).'''
    import shapely
    from shapely import vectorized
    xs = sheet.x0 + (np.arange(sheet.nx) + 0.5) * PX
    ys = sheet.y0 + (np.arange(sheet.ny) + 0.5) * PX
    X, Y = np.meshgrid(xs, ys)
    inside = vectorized.contains(cu, X, Y)
    eff = sheet.h * tex
    near = vectorized.contains(cu.buffer(0.1), X, Y) & ~vectorized.contains(cu.buffer(-0.1), X, Y)
    out_band = vectorized.contains(cu.buffer(0.3), X, Y) & ~inside
    hole = inside & (eff < H_MIN)
    return {'pinhole_share': round(float(hole.sum() / inside.sum()), 4),
            'film_median': round(float(np.median(sheet.h[inside])), 3),
            'film_p5': round(float(np.percentile(sheet.h[inside], 5)), 3),
            'bleed_share': round(float((out_band & (eff >= H_MIN)).sum() / max(out_band.sum(), 1)), 4),
            'edge_hold': round(float(((eff >= H_MIN) & near & inside).sum() / max((near & inside).sum(), 1)), 4)}, inside


def picture(sheet, inside, path, title):
    from PIL import Image, ImageDraw
    h = np.clip(sheet.h / 2.0, 0, 1)
    img = np.zeros((*h.shape, 3), np.uint8)
    img[..., 0] = (40 + 200 * h).astype(np.uint8)
    img[..., 1] = (40 + 120 * h).astype(np.uint8)
    img[..., 2] = 60
    thin = inside & (sheet.h < H_MIN)
    img[thin] = (255, 230, 0)                   # copper that etches through
    img[~inside & (sheet.h >= H_MIN)] = (255, 0, 255)    # ink that holds in a gap
    im = Image.fromarray(img[::-1])
    ImageDraw.Draw(im).text((8, 8), title, fill=(255, 255, 255))
    im.save(path)


def local_paths(paths, placement):
    return [placement.local(np.asarray(p, float)[:, :2]) for p in paths]


def main(only=()):
    import board
    cu, pl = board.copper()
    pen = Pen()
    tex = None
    res = {}
    # run 1, board 1, as drawn (machine coords back to the board's own), press 0.15 F3000, one list
    steps = json.loads((board.DATA / 'live' / 'run-steps.json').read_text())[0]['paths']
    b1 = [p for p in steps if np.asarray(p)[:, 0].max() < 47]
    plans = {
        'run1': [(local_paths(b1, pl), 0.15, 3000)],
    }
    for name, (pa, pb, fa, fb) in {'plan': (0.07, 0.04, 800, 800), 'plan-fast': (0.07, 0.04, 1500, 1500),
                                   'plan-same-press': (0.15, 0.15, 800, 800)}.items():
        A = [p for x in board.pass_a(cu, width(pen, pa), 0.6 * width(pen, pa)) for p in x]
        B = [p for x in board.pass_b(cu, width(pen, pb), 0.6 * width(pen, pa)) for p in x]
        plans[name] = [(A, pa, fa), (B, pb, fb)]
    for name, passes in plans.items():
        sh = Sheet(cu.bounds)
        if only and name not in only:
            continue
        if tex is None:
            tex = texture(sh.h.shape)
        log = run(sh, passes, pen)
        s, inside = score(sh, cu, tex)
        s['nib_min'] = round(min(log), 3)
        s['ink_m'] = round(sum(float(np.hypot(*np.diff(np.asarray(p)[:, :2], axis=0).T).sum())
                               for ps, _, _ in passes for p in ps) / 1000, 2)
        res[name] = s
        np.save(HERE / f'film-{name}.npy', sh.h)
        picture(sh, inside, HERE / f'sim-{name}.png', f'{name} {s}')
        print(name, s, flush=True)
    (HERE / 'sim.json').write_text(json.dumps({'pen': Pen().__dict__, 'h_min': H_MIN, 'res': res}, indent=1) + '\n')


if __name__ == '__main__':
    main(sys.argv[1:])
