'''Paper + tape demos for fast mode (2026-11-26), machine mm. Each returns a list of paths [(x, y), ...].
Layout on the run-14/15 sheet (tape found by its yellow, +-3 mm): tape strips at Y 125-145 (X 40-102) and
X 20-38 (Y 40-100), clean paper X 40-110 Y 20-120; purge X 5-20 Y 50-100, paper ∞ X 5-20 Y 105-140.'''
import math

import cv2
import numpy as np

FORCES = (3.0, 6.0, 10.0, 15.0, 20.0)


def simplify(p, eps=0.02):
    closed = len(p) > 3 and math.dist(p[0], p[-1]) < 1e-6
    q = np.asarray(p[:-1] if closed else p, np.float32).reshape(-1, 1, 2)
    out = cv2.approxPolyDP(q, eps, closed).reshape(-1, 2).tolist()
    return out + out[:1] if closed else out


def ladder(g, k, x0=44.0, y0=112.0, y1=148.0):
    '''Force band k (X x0 + 6k): two lines and a sine along Y y0 -> y1, over tape B (Y 125-145).'''
    x = x0 + 6.0 * k
    ys = np.linspace(y0, y1, 361)
    return [[(x, y0), (x, y1)], [(x + 1.0, y1), (x + 1.0, y0)],
            simplify([(x + 3.0 + 1.0 * math.sin(y * 2 * math.pi / 4), y) for y in ys])]


def rosette(cx=92.0, cy=37.0, r0=6.0, r1=15.0, rings=12, lobes=9):
    '''Guilloche: woven sine rings (banknote style), each one closed stroke, phases walking round.'''
    out = []
    for k in range(rings):
        f = k / (rings - 1)
        rad, amp, ph = r0 + (r1 - r0 - 2.2) * f, 1.1 + 0.6 * math.sin(math.pi * f), k * math.pi / rings * 2
        t = np.linspace(0, 2 * math.pi, 720)
        rr = rad + amp * np.sin(lobes * t + ph) + 0.35 * amp * np.sin(2 * lobes * t - ph)
        out.append(simplify(list(zip(cx + rr * np.cos(t), cy + rr * np.sin(t)))))
    return out


def field(xx, yy):
    bumps = ((88, 70, 7, 1.0), (98, 100, 9, 0.8), (84, 105, 5, 0.6), (102, 64, 5, -0.5), (90, 88, 14, 0.4))
    z = np.zeros_like(xx)
    for bx, by, s, a in bumps:
        z += a * np.exp(-((xx - bx) ** 2 + (yy - by) ** 2) / (2 * s * s))
    return z


def iso(z, lv):
    '''Marching squares: the lines z == lv on a grid (row i, col j), joined end to end, as [(i, j), ..].'''
    segs = []
    h, w = z.shape
    for i in range(h - 1):
        for j in range(w - 1):
            c = [(i, j), (i, j + 1), (i + 1, j + 1), (i + 1, j)]
            v = [z[q] - lv for q in c]
            cuts = []
            for k in range(4):
                a, b = v[k], v[(k + 1) % 4]
                if (a >= 0) != (b >= 0):
                    (p0, a), (p1, b) = sorted([(c[k], a), (c[(k + 1) % 4], b)])  # one key per edge, either cell
                    f = a / (a - b)
                    cuts.append((round(p0[0] + f * (p1[0] - p0[0]), 6), round(p0[1] + f * (p1[1] - p0[1]), 6)))
            if len(cuts) == 2:
                segs.append(tuple(cuts))
            elif len(cuts) == 4:            # a saddle: pair by the centre's sign
                m = sum(v) / 4
                segs += [(cuts[0], cuts[1]), (cuts[2], cuts[3])] if (m >= 0) == (v[0] >= 0) else \
                        [(cuts[0], cuts[3]), (cuts[1], cuts[2])]
    ends = {}
    for s in segs:
        for q in s:
            ends.setdefault(q, []).append(s)
    used, lines = set(), []
    for s in segs:
        if s in used:
            continue
        used.add(s)
        line = list(s)
        for side in (1, 0):
            while True:
                tip = line[-1] if side else line[0]
                nxt = next((n for n in ends.get(tip, ()) if n not in used), None)
                if nxt is None:
                    break
                used.add(nxt)
                q = nxt[1] if nxt[0] == tip else nxt[0]
                line = line + [q] if side else [q] + line
        lines.append(line)
    return lines


def topo(x0=77.0, y0=57.0, x1=108.0, y1=118.0, levels=18, ppm=4):
    '''Contour lines of a few hills in a frame.'''
    nx, ny = int((x1 - x0) * ppm) + 1, int((y1 - y0) * ppm) + 1
    xx, yy = np.meshgrid(np.linspace(x0, x1, nx), np.linspace(y0, y1, ny), indexing='ij')
    z = field(xx, yy)
    out = []
    for lv in np.linspace(z.min(), z.max(), levels + 2)[1:-1]:
        for line in iso(z, lv):
            p = [(x0 + i / ppm, y0 + j / ppm) for i, j in line]
            if sum(math.dist(a, b) for a, b in zip(p, p[1:])) > 2.0:
                out.append(simplify(p, 0.03))
    out.append([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)])
    return out


def sphere(cx=58.0, cy=92.0, r=14.0, light=(0.6, -0.5)):
    '''A shaded ball: outline + hatch lines at 30°, spaced by darkness (Lambert), cut where it's lit.'''
    lx, ly = light
    lz = math.sqrt(max(0.0, 1 - lx * lx - ly * ly))
    out = [simplify([(cx + r * math.cos(a), cy + r * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 400)])]
    ang = math.radians(30)
    d, n = np.array([math.cos(ang), math.sin(ang)]), np.array([-math.sin(ang), math.cos(ang)])
    for layer, (pitch, cut) in enumerate(((0.55, 0.75), (0.55, 0.45), (0.4, 0.2))):
        dd = d if layer != 1 else np.array([math.cos(-ang), math.sin(-ang)])
        nn = np.array([-dd[1], dd[0]])
        for off in np.arange(-r, r, pitch):
            seg, cur = [], []
            for t in np.linspace(-r, r, 300):
                x, y = cx + nn[0] * off + dd[0] * t, cy + nn[1] * off + dd[1] * t
                u, v = (x - cx) / r, (y - cy) / r
                inside = u * u + v * v < 0.985
                lit = inside and (u * lx + v * ly + math.sqrt(max(0.0, 1 - u * u - v * v)) * lz) > cut
                if inside and not lit:
                    cur.append((x, y))
                elif len(cur) > 1:
                    seg.append(cur); cur = []
                else:
                    cur = []
            if len(cur) > 1:
                seg.append(cur)
            for s in seg:
                if math.dist(s[0], s[-1]) > 0.6:
                    out.append([s[0], s[-1]] if len(s) > 1 else s)
    # the shadow on the ground: a few ellipse arcs under the ball
    for k in range(5):
        a, b = r * (1.0 - 0.1 * k), r * 0.25 * (1.0 - 0.1 * k)
        out.append(simplify([(cx - r * 0.95 - 1.5 + b * math.sin(t), cy + 3 + a * math.cos(t)) for t in np.linspace(0.3, math.pi - 0.3, 80)]))
    return out


def flow(x0=42.0, y0=22.0, x1=73.0, y1=72.0, sep=1.6, step=0.25, seed=7):
    '''Evenly spaced streamlines of a curl noise field (Jobard-Lefer lite: a grid of taken cells).'''
    rng = np.random.default_rng(seed)
    waves = [(rng.uniform(0.05, 0.16), rng.uniform(0.05, 0.16), rng.uniform(0, 6.3), rng.uniform(0.5, 1)) for _ in range(5)]

    def ang(x, y):
        return sum(a * math.sin(fx * x + fy * y + ph) for fx, fy, ph, a in waves) * 1.6

    cell = sep * 0.5
    taken = {}

    def free(x, y, own):
        i, j = int((x - x0) / cell), int((y - y0) / cell)
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for q in taken.get((i + di, j + dj), ()):
                    if q[2] != own and math.dist(q[:2], (x, y)) < sep:
                        return False
        return True

    out, k = [], 0
    seeds = [(x, y) for x in np.arange(x0 + 1, x1, sep * 1.3) for y in np.arange(y0 + 1, y1, sep * 1.3)]
    rng.shuffle(seeds)
    for sx, sy in seeds:
        if not free(sx, sy, -1):
            continue
        k += 1
        line = [(sx, sy)]
        for sgn in (1, -1):
            x, y, pts = sx, sy, []
            for _ in range(400):
                a = ang(x, y)
                x, y = x + sgn * step * math.cos(a), y + sgn * step * math.sin(a)
                if not (x0 < x < x1 and y0 < y < y1) or not free(x, y, k):
                    break
                pts.append((x, y))
            line = (pts[::-1] + line) if sgn < 0 else line + pts
        if len(line) * step < 3.0:
            continue
        for x, y in line:
            taken.setdefault((int((x - x0) / cell), int((y - y0) / cell)), []).append((x, y, k))
        out.append(simplify(line, 0.03))
    return out


def ridges(x0=22.0, x1=46.0, y0=42.0, y1=98.0, n=14, seed=3):
    '''Ridgelines along Y, stacked in X over tape C (X 20-38) onto paper: hidden parts removed (front = low X).'''
    rng = np.random.default_rng(seed)
    ys = np.linspace(y0, y1, 400)
    horizon = np.full_like(ys, -1e9)        # the highest X drawn so far, front rows first
    out = []
    for k in range(n):
        base = x0 + (x1 - x0 - 8) * k / (n - 1)
        mid = 1 - np.abs((ys - (y0 + y1) / 2) / ((y1 - y0) / 2)) ** 1.5
        bump = sum(rng.uniform(0.5, 2.5) * np.exp(-((ys - rng.uniform(y0 + 10, y1 - 10)) ** 2) / (2 * rng.uniform(2, 5) ** 2))
                   for _ in range(4))
        xs = base + np.clip(mid, 0, 1) * bump * 2.2 + 0.2 * np.sin(ys * 1.7 + k)
        vis = xs > horizon + 0.15
        run = []
        for y, x, v in zip(ys, xs, vis):
            if v:
                run.append((x, y))
            elif len(run) > 2:
                out.append(simplify(run)); run = []
            else:
                run = []
        if len(run) > 2:
            out.append(simplify(run))
        horizon = np.maximum(horizon, xs)
    return out


def preview(groups, path, ppm=8):
    '''groups: [(paths, bgr)], drawn as the camera sees the bed (X up, Y left).'''
    W, H = int(180 * ppm), int(150 * ppm)
    im = np.full((H, W, 3), 255, np.uint8)
    for r, col in (((40, 125, 102, 145), (180, 235, 250)), ((20, 40, 38, 100), (180, 235, 250)), ((45, 0, 100, 15), (180, 235, 250)),
                   ((5, 50, 20, 100), (235, 235, 235)), ((5, 105, 20, 140), (235, 235, 235))):
        x0, y0, x1, y1 = r
        cv2.rectangle(im, (int((180 - y1) * ppm), int((140 - x1) * ppm)), (int((180 - y0) * ppm), int((140 - x0) * ppm)), col, -1)
    for paths, col in groups:
        for p in paths:
            q = np.array([[(180 - y) * ppm, (140 - x) * ppm] for x, y in p], np.int32)
            cv2.polylines(im, [q], False, col, 1, cv2.LINE_AA)
    cv2.imwrite(path, im)


if __name__ == '__main__':
    red = (46, 16, 200)
    g = [(sum((ladder(f, k) for k, f in enumerate(FORCES)), []), red), (rosette(), red), (topo(), red),
         (sphere(), red), (flow(), red), (ridges(), red)]
    for name, (p, _) in zip(('ladder', 'rosette', 'topo', 'sphere', 'flow', 'ridges'), g):
        mm = sum(math.dist(a, b) for q in p for a, b in zip(q, q[1:]))
        print(f'{name}: {len(p)} strokes, {mm:.0f} mm')
    preview(g, '/models/outbox/limn-fast-20261126-plan.png')
