# Limn plot - register: a board put back on the bed, found by touch on its drilled holes
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# 2026-11-24: the clad comes off the bed for the etch and goes back on marks (~0.2-0.5 mm off); the kapton
# mask is cut in place, so the cut must follow the copper. The holes are drilled after the etch: a fibre nib
# (the Staedtler: a needle, no cone to seat on a rim) falls through the clad (0.8 mm) to the paper. Along
# +x, -x, +y, -y from the hole's nominal centre, where it drops is bisected: the chords' midpoints are the
# centre (the nib's radius cancels; a chord off centre keeps its midpoint). Two holes or more, far apart:
# shift + rotation (least squares), applied to the cut's drawing (its placement composed with the fit).
#
# uv run python -m plot.register holes OBJ | find OBJ [--holes 0,3] [--sim] | apply OBJ --to CUT [CUT..]
import argparse
import json
import math
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from plot.live import PlotError

DATA = Path('.plot-data')


@dataclass
class Settings:
    drop: float = 0.3           # a touch this far under the clad's top fell in the hole
    tol: float = 0.02           # a rim bracketed to this
    hop: float = 0.3            # tip over the top for moves between touches
    start: float = 0.25         # a PROBE starts this far over the top
    out: float = 0.8            # past the nominal rim: surely on the top (the board ~0.5 off at most)
    side: float = 1.5           # the top touched this far past the rim (copper round the hole)
    above: float = 1.0          # the first touch of the top from this far over the sheet's surface
    near: float = 1.2           # no drop at the nominal centre: a ring this far out is tried
    safe_z: float = 6.0
    max_off: float = 1.5        # a fit moving the board more than this: a bad find (stop)
    max_rms: float = 0.1        # holes disagreeing with a rigid move more than this: stop


def drills(obj, data=DATA, least=1.0):
    '''The drawing's drill holes (its white fills, KiCad's), on the bed: [{x, y, dia, svg: [u, v]}], the
    vias (< least mm: link pads) left out.'''
    from plot import svg
    from plot.job import Obj
    o = obj if isinstance(obj, Obj) else Obj(**obj)
    d = svg.load_cached(data / o.svg, o.tolerance)
    out = []
    for sh in d.shapes:
        if (sh.fill or '').lower() not in ('#ffffff', '#fff'):
            continue
        pts = np.concatenate([np.asarray(p, float) for p in sh.paths])
        (u0, v0), (u1, v1) = pts.min(axis=0), pts.max(axis=0)
        dia = max(u1 - u0, v1 - v0) * o.scale
        if dia < least:
            continue
        u, v = (u0 + u1) / 2 * o.scale, (v0 + v1) / 2 * o.scale
        # object mm are y up (slicer.local: the svg's height less v); 2026-11-25 without it every hole
        # came out mirrored (the sim agreed with itself, the plotted rings didn't)
        x, y = o.placement.apply([[u, d.size[1] * o.scale - v]])[0]
        out.append({'x': round(float(x), 4), 'y': round(float(y), 4), 'dia': round(float(dia), 3),
                    'svg': [round(float(u), 4), round(float(v), 4)]})
    return sorted(out, key=lambda h: (h['x'], h['y']))


def far_apart(holes, n=2):
    '''The n holes spread widest: the farthest pair, then each next farthest from those chosen.'''
    if len(holes) < 2:
        raise PlotError('register: fewer than 2 holes')
    pts = np.array([[h['x'], h['y']] for h in holes])
    dd = np.hypot(*(pts[:, None, :] - pts[None, :, :]).transpose(2, 0, 1))
    i, j = np.unravel_index(dd.argmax(), dd.shape)
    pick = [int(i), int(j)]
    while len(pick) < min(n, len(holes)):
        rest = [k for k in range(len(holes)) if k not in pick]
        pick.append(max(rest, key=lambda k: dd[k, pick].min()))
    return pick


class Finder:
    '''Holes by touch with the carried pen (xytouch.Touch's moves and probes).'''

    def __init__(self, printer, s=None, log=None, guess=None):
        from plot.xytouch import Settings as TS, Touch
        self.s = s or Settings()
        self.t = Touch(printer, None, TS(safe_z=self.s.safe_z), log=log)
        self.guess = guess          # (x, y) -> raw z of the tip on the surface there, or None: from safe_z

    def top(self, x, y):
        t = self.t
        frm = self.guess(x, y) + self.s.above if self.guess else self.s.safe_z + t.off + t.mesh.z(x, y)
        t.top = t.touch(x, y, frm, up=max(frm, t.top + self.s.hop) if t.top is not None else frm)
        return t.top

    def depth(self, x, y):
        t = self.t
        t.go(x, y, t.top + self.s.hop)
        return t.top - t.probe(x, y, t.top + self.s.start, 'DROP_FIRST=0')

    def hole(self, x, y, dia):
        '''Hole at about x, y: -> dict(x, y, chord_x, chord_y, n, top)'''
        s, n0 = self.s, self.t.n
        r = dia / 2
        self.top(x + r + s.side, y)
        seen = []
        for dx, dy in [(0, 0)] + [(s.near * math.cos(a), s.near * math.sin(a))
                                  for a in np.linspace(0, 2 * math.pi, 8, endpoint=False)]:
            z = self.depth(x + dx, y + dy)
            seen.append((round(dx, 2), round(dy, 2), round(z, 3)))
            if z > s.drop:
                x, y = x + dx, y + dy
                break
        else:
            raise PlotError(f'hole at {x:.2f}, {y:.2f}: no drop near it {seen}')
        edge = {}
        for ux, uy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            lo, hi = 0.0, r + s.out              # lo: in the hole, hi: on the top
            if self.depth(x + ux * hi, y + uy * hi) > s.drop:
                raise PlotError(f'hole at {x:.2f}, {y:.2f}: still in it {hi:.2f} out (+{ux},{uy})')
            while hi - lo > s.tol:
                mid = (lo + hi) / 2
                if self.depth(x + ux * mid, y + uy * mid) > s.drop:
                    lo = mid
                else:
                    hi = mid
            edge[(ux, uy)] = (lo + hi) / 2
        cx = x + (edge[(1, 0)] - edge[(-1, 0)]) / 2
        cy = y + (edge[(0, 1)] - edge[(0, -1)]) / 2
        out = {'x': round(cx, 4), 'y': round(cy, 4), 'chord_x': round(edge[(1, 0)] + edge[(-1, 0)], 3),
               'chord_y': round(edge[(0, 1)] + edge[(0, -1)], 3), 'top': round(self.t.top, 4),
               'n': self.t.n - n0}
        self.t.note(kind='hole', **out)
        return out

    def leave(self):
        self.t.leave()


def rigid(nominal, found):
    '''Least squares rotation + shift taking nominal to found (2D Kabsch). -> dict(rot deg, tx, ty: the
    map q -> R q + t; dx, dy: the nominal centroid's move; rms, residuals)'''
    a, b = np.array(nominal, float), np.array(found, float)
    ca, cb = a.mean(axis=0), b.mean(axis=0)
    h = (a - ca).T @ (b - cb)
    th = math.atan2(h[0, 1] - h[1, 0], h[0, 0] + h[1, 1])
    c, s = math.cos(th), math.sin(th)
    rm = np.array([[c, -s], [s, c]])
    t = cb - rm @ ca
    res = b - (a @ rm.T + t)
    return {'rot': round(math.degrees(th), 4), 'tx': round(float(t[0]), 4), 'ty': round(float(t[1]), 4),
            'dx': round(float(cb[0] - ca[0]), 4), 'dy': round(float(cb[1] - ca[1]), 4),
            'rms': round(float(np.sqrt((res ** 2).sum(axis=1).mean())), 4),
            'residuals': [[round(float(u), 4), round(float(v), 4)] for u, v in res]}


def moved(placement, fit):
    '''The placement composed with the fit (the drawing moved as the board was).'''
    from plot.job import Placement
    th = math.radians(fit['rot'])
    c, s = math.cos(th), math.sin(th)
    p = placement
    return Placement(x=round(c * p.x - s * p.y + fit['tx'], 4), y=round(s * p.x + c * p.y + fit['ty'], 4),
                     rotate=round(p.rotate + fit['rot'], 4))


def find(finder, holes, s=None):
    '''Each hole found, the fit. -> dict(holes, found, fit)'''
    s = s or finder.s
    found = []
    try:
        for h in holes:
            found.append(finder.hole(h['x'], h['y'], h['dia']))
    finally:
        finder.leave()
    fit = rigid([[h['x'], h['y']] for h in holes], [[f['x'], f['y']] for f in found])
    if math.hypot(fit['dx'], fit['dy']) > s.max_off:
        raise PlotError(f"register: the board moved {fit['dx']:+.2f}, {fit['dy']:+.2f}: over {s.max_off} mm, "
                        f'a bad find? {found}')
    if len(holes) > 2 and fit['rms'] > s.max_rms:
        raise PlotError(f"register: holes off a rigid move by {fit['rms']:.3f} mm rms: {fit['residuals']}")
    return {'holes': holes, 'found': found, 'fit': fit}


def sheet_guess(path, length=0.0):
    '''The live sheet's touches (sheet.json): the nearest one's z + the pen's length, as a guess of the
    surface (raw z of the tip touching it).'''
    pts = np.array(json.loads(Path(path).read_text())['pts'], float)

    def guess(x, y):
        k = np.hypot(pts[:, 0] - x, pts[:, 1] - y).argmin()
        return float(pts[k, 2]) + length
    return guess


def api(url, method='GET', path='', body=None):
    import urllib.request
    req = urllib.request.Request(url + path, method=method, headers={'Content-Type': 'application/json'},
                                 data=json.dumps(body).encode() if body is not None else None)
    return json.load(urllib.request.urlopen(req, timeout=30))


def main():
    ap = argparse.ArgumentParser(prog='python -m plot.register')
    ap.add_argument('cmd', choices=['holes', 'find', 'apply'])
    ap.add_argument('obj', help='the board drawing (its drills), e.g. camera_board-2')
    ap.add_argument('--plot', default='http://localhost:4221', help='the plot server (the job)')
    ap.add_argument('--printer', default='https://limn.lan.malow.im')
    ap.add_argument('--also', nargs='*', default=[], help="other drawings whose holes count too (fiducial rings in the "
                    "clad's margin): the fit is a move of the bed, whichever drawing a hole is in")
    ap.add_argument('--holes', default='', help='find: hole indexes (holes lists them); default the 3 spread widest')
    ap.add_argument('--pick', default='', help='find: the pen to pick first (e.g. T1); default: the one on the head')
    ap.add_argument('--sheet', default=str(DATA / 'live/sheet.json'), help='find: touches for the first guess')
    ap.add_argument('--length', type=float, default=0.0, help="find: the pen's length over the sheet's touches")
    ap.add_argument('--sim', action='store_true', help='find: on a fake board, 0.4 mm and 0.3 deg off')
    ap.add_argument('--to', nargs='*', default=[], help='apply: the drawings to move (the kapton cut)')
    a = ap.parse_args()
    job = api(a.plot, path='/api/state')['job']
    obj = next((o for o in job['objects'] if o['id'] == a.obj), None)
    if obj is None:
        raise SystemExit(f'no drawing {a.obj}')
    out = DATA / 'register' / f'{a.obj}.json'
    holes = drills(obj)
    for oid in a.also:
        o = next((o for o in job['objects'] if o['id'] == oid), None)
        if o is None:
            raise SystemExit(f'no drawing {oid}')
        holes += drills(o)
    if a.cmd == 'holes':
        for i, h in enumerate(holes):
            print(i, h)
        return
    if a.cmd == 'find':
        pick = [int(i) for i in a.holes.split(',') if i.strip()] or far_apart(holes, 3)
        chosen = [holes[i] for i in pick]
        out.parent.mkdir(parents=True, exist_ok=True)
        log = open(out.with_suffix(f'.{time.strftime("%Y%m%d-%H%M%S")}.jsonl'), 'w')
        if a.sim:
            from plot.xysim import Pen, StripSim
            from plot.xytouch import Strip
            th, (sx, sy) = math.radians(0.3), (0.4, -0.25)
            c, s = math.cos(th), math.sin(th)
            true = [[c * h['x'] - s * h['y'] + sx, s * h['x'] + c * h['y'] + sy, h['dia'], 0.8] for h in holes]
            printer = StripSim(Strip(0.0, 0.0, squares=[], holes=true), Pen(needle=0.2, needle_len=1.5), top=0.5)
            finder = Finder(printer, log=log, guess=lambda x, y: 0.5)
        else:
            from plot.live import Moonraker
            printer = Moonraker(a.printer)
            if a.pick:
                printer.run(f'G90\nG1 Z{Settings.safe_z} F300\n{a.pick}\nLRT_PROBE_TIP TIP=pen')
            finder = Finder(printer, log=log, guess=sheet_guess(a.sheet, a.length))
        r = find(finder, chosen)
        r['obj'], r['placement'], r['at'] = a.obj, obj['placement'], time.strftime('%Y-%m-%d %H:%M')
        r['touches'] = finder.t.n
        out.write_text(json.dumps(r, indent=1) + '\n')
        print(json.dumps(r['fit']), f"{r['touches']} touches ->", out)
        return
    r = json.loads(out.read_text())
    from plot.job import Placement
    for oid in a.to:
        o = next(o for o in job['objects'] if o['id'] == oid)
        p = moved(Placement(**o['placement']), r['fit'])
        api(a.plot, 'PATCH', f'/api/objects/{oid}', {'placement': p.model_dump()})
        print(oid, o['placement'], '->', p.model_dump())


if __name__ == '__main__':
    main()
