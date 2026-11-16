# Limn plot - live: the pen touches the paper where it is about to draw (dynamic Z)
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# Klipper keeps the plot's pen mesh (the prior) and applies it. The host drives
# the plot stroke by stroke over Moonraker: it scouts each stroke with touches
# every `spacing` mm, walking back to its start so the last touch is the
# pen-down, then draws it with z corrected by touch - mesh (smoothed, clamped:
# a bug can't press deeper than the mesh + `clamp`). Touches leave dots under
# the ink. Strokes are polylines of the pen tip in machine mm.
#
# uv run python -m plot.live a|line|touch [--dry] [--moon URL]
import json
import math
import statistics as st
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class Settings:
    spacing: float = 10.0       # mm between touches along a stroke
    press: float = 0.15         # mm past the touch while drawing
    approach: float = 0.4       # fast down to model + this, then PROBE (from 1.5+: 35-100 um high)
    hop: float = 0.8            # pen-up over the model between touches and strokes
    clamp: float = 0.3          # never draws deeper than mesh - clamp (higher is always followed)
    reject: float = 0.1         # a touch this far off the model (or on unknown ground) is touched again
    agree: float = 0.05         # two touches this close agree
    anchor_from: float = 1.5     # a run's first touch starts this far over the mesh: any pen length
    verify_unknown: bool = False  # a second touch on unknown ground
    samples: int = 1            # touches per scout point, the last one counts (2: to see the first's bias)
    seg: float = 2.0            # mm, strokes split so the correction follows
    safe_z: float = 6.0         # over the mesh, first and last (the move guard's carried_safe_z)
    feed: float = 1500          # mm/min drawing
    feed_travel: float = 6000
    feed_z: float = 300         # max_z_velocity 5


class PlotError(Exception):
    pass


class Mesh:
    '''Klipper's active bed mesh: bilinear over mesh_matrix (already upsampled), as ZMesh.calc_z.'''

    def __init__(self, matrix, mesh_min, mesh_max):
        self.m = [list(map(float, row)) for row in matrix]
        self.min, self.max = tuple(mesh_min), tuple(mesh_max)

    @classmethod
    def from_status(cls, s):
        if not s.get('mesh_matrix') or not s['mesh_matrix'][0]:
            raise PlotError('no bed mesh loaded')
        return cls(s['mesh_matrix'], s['mesh_min'], s['mesh_max'])

    def z(self, x, y):
        ny, nx = len(self.m), len(self.m[0])
        fx = _frac(x, self.min[0], self.max[0], nx)
        fy = _frac(y, self.min[1], self.max[1], ny)
        i, j = min(int(fx), nx - 2), min(int(fy), ny - 2)
        tx, ty = fx - i, fy - j
        r0 = self.m[j][i] * (1 - tx) + self.m[j][i + 1] * tx
        r1 = self.m[j + 1][i] * (1 - tx) + self.m[j + 1][i + 1] * tx
        return r0 * (1 - ty) + r1 * ty


def _frac(v, lo, hi, n):
    return min(max((v - lo) / (hi - lo), 0.0), 1.0) * (n - 1)


@dataclass
class Model:
    '''touch - mesh over the paper: a common offset (median of the last few) plus local bumps.'''
    spacing: float = 10.0
    prior_weight: float = 0.02  # pulls the local part to the offset where touches are sparse
    recent: int = 5
    pts: list = field(default_factory=list)    # (x, y, r), oldest first

    def add(self, x, y, r):
        near = self.spacing / 3     # a newer touch replaces older ones next to it: the surface may change
        self.pts = [p for p in self.pts if math.dist(p[:2], (x, y)) > near]
        self.pts.append((x, y, r))

    def offset(self):
        return st.median(p[2] for p in self.pts[-self.recent:]) if self.pts else 0.0

    def predict(self, x, y):
        '''(r, distance to the nearest touch)'''
        if not self.pts:
            return 0.0, math.inf
        base, ws, acc, near = self.offset(), self.prior_weight, 0.0, math.inf
        for px, py, r in self.pts:
            d = math.dist((px, py), (x, y))
            near = min(near, d)
            w = math.exp(-0.5 * (2 * d / self.spacing) ** 2)
            ws += w
            acc += w * (r - base)
        return base + acc / ws, near


def densify(pts, step):
    out = [tuple(pts[0])]
    for a, b in zip(pts, pts[1:]):
        n = max(1, math.ceil(math.dist(a, b) / step))
        out += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(1, n + 1)]
    return out


def along(pts, ds):
    '''Points at arc lengths ds along the polyline.'''
    out, i, run = [], 0, 0.0
    for d in ds:
        while i < len(pts) - 2 and run + math.dist(pts[i], pts[i + 1]) < d:
            run += math.dist(pts[i], pts[i + 1])
            i += 1
        a, b = pts[i], pts[i + 1]
        seg = math.dist(a, b)
        t = min(1.0, (d - run) / seg) if seg else 0.0
        out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return out


def scout_points(stroke, model, spacing):
    '''Points along the stroke needing a touch, equally spaced (<= spacing), from its end back to its
    start (always touched: the pen-down). Points with a touch within spacing / 2 are known ground.'''
    pts = [tuple(p) for p in stroke]
    length = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
    n = math.ceil(length / spacing - 0.5)       # strokes under spacing / 2: the start is enough
    marks = along(pts, [length * k / n for k in range(1, n + 1)]) if n > 0 and len(pts) > 1 else []
    keep = [pts[0]] + [p for p in marks if model.predict(*p)[1] > spacing / 2]
    return keep[::-1]


class Live:
    '''Runs strokes on a printer (Moonraker or the sim) and logs every touch and stroke.'''

    def __init__(self, printer, s=None, log=None):
        self.p, self.s = printer, s or Settings()
        self.model = Model(self.s.spacing)
        self.mesh = printer.mesh()
        self.off = printer.offset_z()
        self.log = log
        self.touches = 0
        self.high = 0.0         # the highest touch over the mesh: long travels clear it
        self.anchor = None      # the run's first touch over the mesh: this pen's length
        self.z = None           # gcode z now (None: unknown, go to safe_z first)

    def note(self, **kw):
        if self.log:
            self.log.write(json.dumps({'t': round(time.time(), 3), **kw}) + '\n')
            self.log.flush()

    def r(self, x, y):
        '''The surface over the mesh at x, y; under it by `clamp` at most (fail safe: the pen floats).'''
        return max((self.anchor or 0.0) - self.s.clamp, self.model.predict(x, y)[0])

    def gz(self, x, y, r):
        '''gcode z putting the pen tip at mesh + r: Klipper adds the mesh and the gcode offset.'''
        return r - self.off

    def go(self, x, y, up):
        '''Travel to x, y at `up` gcode z (over the model), then stay there.'''
        if self.z is None or up > self.z:
            self.p.run(f'G90\nG1 Z{up:.3f} F{self.s.feed_z:.0f}')
        self.p.run(f'G1 X{x:.3f} Y{y:.3f} F{self.s.feed_travel:.0f}')
        if self.z is not None and up < self.z:
            self.p.run(f'G1 Z{up:.3f} F{self.s.feed_z:.0f}')
        self.z = up

    def touch(self, x, y, near):
        '''One PROBE from `near` (expected surface over the mesh) + approach.'''
        pred = self.r(x, y)
        if self.anchor is None:
            start = self.gz(x, y, self.s.anchor_from)
        else:
            start = self.gz(x, y, max(near, self.anchor - self.s.clamp) + self.s.approach)
        self.p.run(f'G1 Z{start:.3f} F{self.s.feed_z:.0f}')
        raw = self.p.probe()
        self.touches += 1
        r = raw - self.mesh.z(x, y)
        self.note(kind='touch', x=round(x, 3), y=round(y, 3), raw=round(raw, 4),
                  mesh=round(self.mesh.z(x, y), 4), r=round(r, 4), pred=round(pred, 4))
        self.z = self.gz(x, y, r)
        self.high = max(self.high, r)
        if self.anchor is None:
            self.anchor = self.high = r
        return r

    def scout(self, x, y):
        '''Touch(es) at x, y; a touch far off the model is touched again, two that agree win.'''
        pred, near = self.model.predict(x, y)
        rs = []
        for _ in range(self.s.samples):
            if rs:
                self.lift(x, y, rs[-1] + self.s.approach)
            rs.append(self.touch(x, y, rs[-1] if rs else pred))
        r = rs[-1]
        if (self.s.verify_unknown and near >= 2 * self.s.spacing) or (
                near < 2 * self.s.spacing and abs(r - pred) > self.s.reject):
            self.lift(x, y, r + self.s.approach)
            r2 = self.touch(x, y, r)
            if abs(r2 - r) > self.s.agree:
                self.lift(x, y, max(r, r2) + self.s.approach)
                r3 = self.touch(x, y, max(r, r2))
                r2 = st.median([r, r2, r3])
            r = r2
            self.note(kind='retouch', x=round(x, 3), y=round(y, 3), r=round(r, 4), pred=round(pred, 4))
        self.model.add(x, y, r)
        return r

    def lift(self, x, y, r):
        z = self.gz(x, y, r)
        self.p.run(f'G1 Z{z:.3f} F{self.s.feed_z:.0f}')
        self.z = z

    def stroke(self, pts):
        s = self.s
        targets = scout_points(pts, self.model, s.spacing)
        for i, (x, y) in enumerate(targets):
            up = max(self.r(x, y), self.model.offset()) + s.hop
            if self.z is None:
                self.p.run(f'G90\nG1 Z{s.safe_z:.3f} F{s.feed_z:.0f}')
                self.z = s.safe_z
            if i == 0 or math.dist(targets[i - 1], (x, y)) > 2 * s.spacing:
                up = max(up, self.high + s.hop + 0.2)      # long travels: over the highest touch
            if self.anchor is None:
                up = max(up, s.anchor_from)
            self.go(x, y, self.gz(x, y, up))
            self.scout(x, y)
        lines, zs = [], []
        for k, (x, y) in enumerate(densify(pts, s.seg)):
            z = self.gz(x, y, self.r(x, y) - s.press)
            zs.append(round(z, 4))
            lines.append(f'G1 Z{z:.3f} F{s.feed_z:.0f}' if k == 0 else f'G1 X{x:.3f} Y{y:.3f} Z{z:.3f} F{s.feed:.0f}')
        ex, ey = pts[-1]
        up = self.gz(ex, ey, self.r(ex, ey) + s.hop)
        lines.append(f'G1 Z{up:.3f} F{s.feed_z:.0f}')
        self.p.run('\n'.join(lines))       # down, draw, up: one script (a lost link leaves the pen up)
        self.z = up
        self.note(kind='stroke', pts=[[round(a, 3) for a in p] for p in pts], z=zs)

    def run(self, strokes):
        self.note(kind='start', settings=asdict(self.s), off=self.off)
        try:
            for st_ in strokes:
                self.stroke(st_)
        except Exception as e:
            self.note(kind='error', error=str(e))
            try:
                self.p.run(f'G90\nG1 Z{self.s.safe_z:.3f} F{self.s.feed_z:.0f}')
            finally:
                raise
        self.p.run(f'G1 Z{self.s.safe_z:.3f} F{self.s.feed_z:.0f}')
        self.note(kind='end', touches=self.touches)


class Moonraker:
    def __init__(self, url):
        self.url = url.rstrip('/')

    def _post(self, path, body, timeout=600):
        req = urllib.request.Request(self.url + path, json.dumps(body).encode(),
                                     {'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)

    def query(self, *objs):
        q = '&'.join(objs)
        with urllib.request.urlopen(f'{self.url}/printer/objects/query?{q}', timeout=10) as r:
            return json.load(r)['result']['status']

    def run(self, script):
        try:
            self._post('/printer/gcode/script', {'script': script})
        except urllib.error.HTTPError as e:
            if e.code == 504:       # the proxy gives up after ~60 s, Klipper goes on: wait for idle
                while self.query('idle_timeout')['idle_timeout']['state'] == 'Printing':
                    time.sleep(1)
                return
            raise PlotError(f'{script.splitlines()[0]}..: {e.read().decode(errors="replace")[:300]}') from e

    def probe(self):
        self.run('PROBE')
        return float(self.query('probe')['probe']['last_z_result'])

    def mesh(self):
        return Mesh.from_status(self.query('bed_mesh')['bed_mesh'])

    def offset_z(self):
        return float(self.query('gcode_move')['gcode_move']['homing_origin'][2])

    def check(self):
        s = self.query('toolhead', 'bed_mesh', 'probe')
        if s['toolhead']['homed_axes'] != 'xyz':
            raise PlotError(f"not homed: {s['toolhead']['homed_axes']!r}")
        Mesh.from_status(s['bed_mesh'])
        return s['bed_mesh'].get('profile_name')


class DryRun:
    '''Prints the G-code; touches return the mesh (r 0).'''

    def __init__(self, printer):
        self.p, self.last = printer, (0.0, 0.0)
        try:
            self.m = printer.mesh()
        except PlotError:
            self.m = Mesh([[0, 0], [0, 0]], (0, 0), (1, 1))     # no mesh loaded: flat

    def mesh(self):
        return self.m

    def offset_z(self):
        return self.p.offset_z()

    def run(self, script):
        for line in script.splitlines():
            print(line)
            for w in line.split()[1:]:
                if w[0] == 'X':
                    self.last = (float(w[1:]), self.last[1])
                elif w[0] == 'Y':
                    self.last = (self.last[0], float(w[1:]))

    def probe(self):
        print('PROBE')
        return self.m.z(*self.last)


# Test drawings, machine mm (BED_5's draw area X5-88 Y35-155; the paper must cover them)
def big_a(cx=46, base=60, top=120, half=20):
    apex, left, right = (cx, top), (cx - half, base), (cx + half, base)
    t = 0.4
    bar = [(left[0] + (apex[0] - left[0]) * t, base + (top - base) * t),
           (right[0] + (apex[0] - right[0]) * t, base + (top - base) * t)]
    return [[left, apex], [apex, right], bar]


def mix():
    '''Over the strip Y128-152 (beyond the A's mesh): a spiral, a sine wave, short dashes.'''
    spiral = [(30 + 0.5 * t * math.cos(t), 140 + 0.5 * t * math.sin(t))
              for t in (k * 0.1 for k in range(int(6 * math.pi / 0.1) + 1))]
    wave = [(45 + k * 0.5, 140 + 7 * math.sin(k * 0.5 * 2 * math.pi / 18.5)) for k in range(75)]
    dashes = [[(48 + 6 * k, 129), (52 + 6 * k, 129)] for k in range(6)]
    return [spiral, wave] + dashes


def place(strokes, at=None, scale=1.0):
    '''Scaled about the drawing's lower-left corner, moved to `at`.'''
    x0 = min(p[0] for st_ in strokes for p in st_)
    y0 = min(p[1] for st_ in strokes for p in st_)
    ax, ay = at or (x0, y0)
    return [[(ax + (x - x0) * scale, ay + (y - y0) * scale) for x, y in st_] for st_ in strokes]


DRAWINGS = {
    'mix': mix,
    'a': big_a,
    'line': lambda: [[(26, 95), (66, 95)]],
    'touch': lambda: [[(46, 95), (46.01, 95)]],
}


def main():
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('drawing', choices=DRAWINGS)
    ap.add_argument('--moon', default='https://limn.nb.malow.im')
    ap.add_argument('--dry', action='store_true', help='print the G-code, no moves')
    ap.add_argument('--out', default='notebooks/live-20261116')
    ap.add_argument('--at', type=lambda v: tuple(map(float, v.split(','))), help='X,Y of the drawing\'s corner')
    ap.add_argument('--scale', type=float, default=1.0)
    for k, v in asdict(Settings()).items():
        ap.add_argument(f'--{k.replace("_", "-")}', type=type(v), default=v)
    a = ap.parse_args()
    s = Settings(**{k: getattr(a, k) for k in asdict(Settings())})
    moon = Moonraker(a.moon)
    strokes = place(DRAWINGS[a.drawing](), a.at, a.scale)
    if a.dry:
        Live(DryRun(moon), s).run(strokes)
        return
    print('mesh profile:', moon.check())
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    name = f'{a.drawing}-{time.strftime("%H%M%S")}'
    with open(out / f'{name}.jsonl', 'w') as log:
        moon.run(f'LIT_LOG START=1 NAME=live-{name}')
        try:
            live = Live(moon, s, log)
            live.run(strokes)
            print(f'{live.touches} touches, log {out / name}.jsonl')
        finally:
            moon.run('LIT_LOG START=0')


if __name__ == '__main__':
    main()
