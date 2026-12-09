# Limn plot - xytouch: pen-to-pen XY (and Z) offsets from touches on the touch strip
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# The strip (touch strip v1, ~/limn-shot/limn-touch-strip-v1.svg; on the A5 frame, Limn-A5-Paper-
# Frame-Base, one row along local u) is sunk in the bed: square pockets, A (the strip's origin) and
# B, and C, a row of holes. The head's cell reads Z, so XY comes from Z touches where the
# pen's cone meets a sharp rim (2026-11-17 on BED_5: ~5 um of XY a touch, notebooks/bump-20261117):
# - A: near a rim the touch gets deeper as the pen moves in (a ramp, ~1:1 for a Stabilo); where it
#   is `depth0` deep is the rim less the cone's radius there: opposite rims give the centre, and the
#   cone cancels (its radius comes out too: `cone_r`); B the same, a second estimate. A needle tip
#   (`tip`: fineliners, no cone at the bottom) drops off the rim instead: where, bisected; opposite
#   rims cancel its radius (and a tilted pen's: its flat end leaves the top all at once);
# - C: the cone seats on a hole's rim; off centre by e it touches e/cone higher: a V, fitted.
# Each holder's pen touches its own lane on A's rims (the ink spreads). `survey` maps the strip
# once with one pen: its pose, the lanes (rim straightness) and the holes. Offsets are pen minus
# reference: where its tip lands for the same command, machine mm (dz > 0: touches higher).
#
# uv run python -m plot.xytouch place X Y | survey | measure [--ref T] [--squares 1] [--holes 0,1] [--tip R] [--sim]
import json
import math
import statistics as st
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from plot.live import Moonraker, PlotError

OUT = Path('plot-data/xy')


@dataclass
class Settings:
    hop: float = 0.8            # tip over the strip's top for moves between touches
    start: float = 0.5          # a PROBE starts this far over the top
    again: float = 0.3          # the next touch at a point starts this far over the last
    agree: float = 0.02         # two touches this close agree (the first after a move lands high)
    tries: int = 5              # touches at a point at most
    retry_up: float = 1.0       # a touch that triggers before moving: this much up, twice
    length_from: float = 2.0    # a pen's first touch on the top: this far over the survey pen's
    depth0: float = 0.6         # A: rims compared where the touch is this deep
    window: tuple = (0.2, 1.2)  # A: depths on the cone's ramp (Stabilo ~1:1 up to 1.4)
    first_in: float = 0.6       # A: first touch this far inside the rim's nominal line
    step: float = 0.4           # A: a step along the ramp before it is found
    ramp_n: int = 3             # A: points on each ramp (spread over the window)
    drop: float = 0.3           # needle: a touch this deep has dropped off the rim
    drop_tol: float = 0.02      # needle: bracketed to this (a rim's noise ~0.01; was 0.004: 11-13 touches a rim)
    drop_hop: float = 0.3       # needle: tip over the top for moves between its touches (they stay on one rim);
                                #   over the highest top touch (over()): a late touch reads the top low
    drop_start: float = 0.25    # needle: a PROBE starts this far over the top (the highest top touch)
    prior_step: float = 0.1     # a rim known from a last measure (prior): first steps this long, doubling
    drop_out: float = 2.0       # drop: never further out than this past a rim's nominal line, nor in
                                #   past drop_in short of the centre (2026-11-19: a fat pen never dropped and
    drop_in: float = 0.5        #   walked off the strip, X99 -> X147, into the move guard)
    mode: str = 'drop'          # 'side': rims by PROBE_XY (the touch stops a sideways move; 2026-11-19)
    side_depth: float = 0.4     # side: the tip this far under the top (one depth per pen: the contact moves
                                #   ~0.1 with depth, the nib's profile); 0.4 triggered 3/3 for a Stabilo
    side_clear: float = 0.4     # side: starts this far in from where the contact should be
    side_over: float = 0.3      # side: may go this far past it, then a drop instead
    side_g: float = 2.0         # side: PROBE_XY's G (sideways motion alone reads 0 +- 0.4 g)
    side_speed: float = 0.5     # side: PROBE_XY's SPEED, mm/s. Held 30 ms, a trip pushes the pen ~speed x 50 ms past 2 g:
                                #   2 mm/s held 10-11 g in X and the pen tilted visibly, 0.5: 2-4 g, barely any (user), free
                                #   air 8/8 clean (2026-12-09, a Micron; 11-19 with the plain 2 g, 0.5 had stopped 0.6-0.8 early)
    side_unknown: float = 0.8   # side: further in when the rims known are another pen's (a fatter cone: the Stabilo
                                #   started on the wall from a Micron's, 2026-11-19: contacts after 0.07-0.4 mm)
    side_min: float = 0.25      # side: a contact this soon after the start started on the wall: again, side_back in
    side_back: float = 0.6
    move_clear: float = 0.15    # every G1 down or sideways keeps the tip this far over the highest top touch (g1(),
                                #   like the move guard: refused before it goes); under the top only PROBE / PROBE_XY
    pocket_margin: float = 0.3  # side: never down to side_depth blind. A touch at the start first; it must go this far
                                #   past side_depth (the pocket), else no pocket there: again further in, then lost (locate).
                                #   2026-12-09: lowered blind at starts on the top or a rim, the tip crashed 5+ times; the
                                #   force check after going down (side_land_g, 11-19) never saw it (Z play: no force)
    side_r_tol: float = 0.25    # side: X and Y radii further apart than this: the bigger axis again, further in
    side_air: int = 4           # side: PROBE_XY goes on past this many trips in the air (no force held after the stop)
    side_far: float = 2.0       # side: no wall within a PROBE_XY's reach: on sideways in the pocket, at most this
                                #   past the rim's nominal line (a Posca lands ~1.5 off the others: its far rim
                                #   lay past the 2.7 mm a probe from another pen's rims reaches, 2026-12-08)
    ring: float = 0.4           # C: touches on a circle this big around the centre, and at it
    ring_n: int = 8
    safe_z: float = 6.0         # gcode z to and from the strip (the move guard's carried_safe_z)
    unknown_z: float = 9.0      # gcode z after a pick, the pen's length unknown: to the strip at this height (Z max 10), its
                                #   first touch's PROBE from there (2026-12-09: a G1 down to 2 mm over the survey pen's top
                                #   pressed two Microns ~2 mm longer into the strip at 162 / 197 g, user saw it)
    touch_speed: float = 0.5    # PROBE_SPEED of the touches on the strip but a pick's first: at 2 mm/s a touch stopped at
                                #   ~42 g on the PLA (the 40 ms hold), a Micron dented it 0.03 a touch (the top touches walked
                                #   down and never agreed, 12-09)
    feed_travel: float = 3000
    feed_z: float = 300
    # A pen whose rims aren't where they should be (a Posca in an old holder landed 4.34 mm off, 2026-11-20):
    # `locate` finds the square by lines of drop touches, widening, then the rims are measured from there
    locate_step: float = 0.5    # mm between its touches
    locate_pad: float = 2.5     # first line: the square's half side + this either way, then + locate_grow
    locate_grow: float = 2.5
    locate_max: tuple = (6.0, 3.5)  # never past the half side + this along local x, y (A's y +-7.5: Y 167.6, the
                                    #   move guard's low area ends at 168; x reaches B and the holes: told by their depth)
    locate_agree: float = 0.6   # the rims' centre this close to the located one, or it's an error


# rim -> (outward normal, along the rim), local axes
RIMS = {'+x': ((1, 0), (0, 1)), '-x': ((-1, 0), (0, 1)), '+y': ((0, 1), (1, 0)), '-y': ((0, -1), (1, 0))}
# a strip turned by +a (ccw) moves the rims' depth along their lanes by this sign * a * lane
TURN = {'+x': 1, '-x': -1, '+y': -1, '-y': 1}


@dataclass
class Strip:
    '''Where the strip is (A's centre, machine mm; `place`, refined by `survey`) and its drawing.'''
    x: float
    y: float
    rot: float = 0.0            # deg, ccw from the machine's axes
    top: float | None = None    # raw z of its top for the survey pen
    # local u, v, side, depth: A (blind), B (through: down to the paper); the frame 3.0 thick
    squares: list = field(default_factory=lambda: [[0.0, 0.0, 8.0, 1.9], [11.0, 0.0, 8.0, 2.4]])
    # C: local u, v, dia, depth (through)
    holes: list = field(default_factory=lambda: [[-11.0, 0.0, 2.18, 2.4], [-18.0, 0.0, 2.62, 2.4],
                                                 [-25.0, 0.0, 3.1, 2.4]])
    lanes: list = field(default_factory=lambda: [-2.5, -1.25, 0.0, 1.25, 2.5])  # holders 41..45
    land: list = field(default_factory=lambda: [0.0, -6.5])     # local spot on the top: pen lengths (+ the lane along u)
    corr: dict = field(default_factory=dict)    # square -> rim -> per lane: its depth0 point less the middle lane's
    found: dict = field(default_factory=dict)   # hole i / square 'sK' (not A) -> [x, y] in the survey
    surveyed: str = ''

    def vec(self, u, v, back=False):
        '''local -> machine, a direction (back: machine -> local)'''
        a = math.radians(-self.rot if back else self.rot)
        return u * math.cos(a) - v * math.sin(a), u * math.sin(a) + v * math.cos(a)

    def at(self, u, v):
        '''local -> machine'''
        dx, dy = self.vec(u, v)
        return self.x + dx, self.y + dy

    def square(self, k):
        '''Square k's centre, machine: A's is the strip's, the others' where the survey found them.'''
        if k == 0:
            return self.x, self.y
        return tuple(self.found.get(f's{k}') or self.at(*self.squares[k][:2]))

    def lane(self, tool):
        i = (tool or 0) - 41
        return i if 0 <= i < len(self.lanes) else len(self.lanes) // 2

    def save(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=1) + '\n')

    @classmethod
    def load(cls, path):
        return cls(**json.loads(path.read_text()))


def fit_v(pts, c0):
    '''z = zc + g |p - c| (the cone on a hole's rim) by Gauss-Newton. -> xc, yc, zc, g, rms'''
    x, y, z = np.array(pts, float).T
    p = np.array([c0[0], c0[1], z.min(), 1.0])
    for _ in range(50):
        dx, dy = x - p[0], y - p[1]
        r = np.sqrt(dx * dx + dy * dy + 1e-10)
        res = p[2] + p[3] * r - z
        jac = np.column_stack([-p[3] * dx / r, -p[3] * dy / r, np.ones_like(r), r])
        step = np.linalg.lstsq(jac, -res, rcond=None)[0]
        p += step
        if np.abs(step).max() < 1e-8:
            break
    r = np.hypot(x - p[0], y - p[1])
    rms = float(np.sqrt(np.mean((p[2] + p[3] * r - z) ** 2)))
    return float(p[0]), float(p[1]), float(p[2]), float(p[3]), rms


def interp(x, xs, ys):
    '''ys at x, linear, the end segments carried on past the ends'''
    i = min(max(int(np.searchsorted(xs, x)) - 1, 0), len(xs) - 2)
    return ys[i] + (ys[i + 1] - ys[i]) * (x - xs[i]) / (xs[i + 1] - xs[i])


def line_fit(xs, ys):
    '''ys = k xs + b, least squares. -> k, b'''
    mx, my = st.mean(xs), st.mean(ys)
    k = sum((a - mx) * (b - my) for a, b in zip(xs, ys)) / sum((a - mx) ** 2 for a in xs)
    return k, my - k * mx


class Touch:
    '''Touches on the strip with the carried pen (Moonraker or the sim), logged.'''

    def __init__(self, printer, strip, s=None, log=None, tip=None, prior=None):
        self.p, self.strip, self.s, self.log = printer, strip, s or Settings(), log
        self.tip = tip              # a needle tip's radius (given): rims by the drop, no holes
        # a last measure of this holder's pen, or another pen's (measure's output): its rims
        # ({lane: {rim: d0}}) and top are where to look first
        self.prior = prior if prior and (prior.get('tip') is None) == (tip is None) else {}
        self.pending = []           # G-code sent with the next PROBE: one request (~0.25 s each)
        self.mesh, self.off = printer.mesh(), printer.offset_z()
        self.gz_now = None          # gcode z now (None: unknown, safe_z first)
        self.xy = None
        self.top = None             # raw z of the strip's top for this pen
        self.top_hi = None          # its highest touch there: what moves over the top must clear
        self.last_zs = []           # the last touch()'s touches
        self.n = 0
        self.held = {}              # side mode: the force PROBE_XY read held after each rim's stop (centre() resets)

    def note(self, **kw):
        if self.log:
            self.log.write(json.dumps({'t': round(time.time(), 3), **kw}) + '\n')
            self.log.flush()

    def over(self, h):
        '''raw z h over the strip's top, from its highest touch: the touches spread when the pen or the head has
        play, a late trigger reading low (2026-12-09: five walked down 0.19 mm; the mean or the last is too low)'''
        return max(self.top, self.top_hi if self.top_hi is not None else self.top) + h

    def raw_at(self, x, y, gz):
        return gz + self.off + self.mesh.z(x, y)

    def g1(self, x=None, y=None, z=None, f=None):
        '''One G1 (gcode coordinates), checked before it goes, as limn's move guard is: once the top is known, a
        move down or sideways keeps the tip move_clear over the highest top touch. Under the top only PROBE and
        PROBE_XY go (they stop on what they meet), and moves up out of them. 2026-12-09: a G1 down to side_depth
        at a guessed start crashed a tip 5+ times; the tests looked at results, never at moves.
        -> the G1 line (the position it leaves is kept)'''
        to_xy = (x if x is not None else (self.xy or (None, None))[0], y if y is not None else (self.xy or (None, None))[1])
        sideways = (x is not None or y is not None) and to_xy != self.xy
        if self.top_hi is not None and None not in to_xy:
            floor = self.over(self.s.move_clear)
            gz_to = self.gz_now if z is None else z
            if gz_to is not None:
                raw_to = self.raw_at(*to_xy, gz_to)
                raw_from = None if self.gz_now is None or not self.xy else self.raw_at(*self.xy, self.gz_now)
                lowest = raw_to if not sideways or raw_from is None else min(raw_to, raw_from)
                down = raw_from is None or raw_to < raw_from - 1e-9
                if (sideways or down) and lowest < floor - 1e-6:
                    raise PlotError(f'refused: a G1 to X{to_xy[0]:.3f} Y{to_xy[1]:.3f} would put the tip {floor - lowest:.2f} '
                                    f'mm under the strip\'s top + {self.s.move_clear:g} (raw {lowest:.3f}); under it only '
                                    f'probes go')
        line = 'G1 ' + ' '.join(f'{k}{v:.3f}' for k, v in (('X', x), ('Y', y), ('Z', z)) if v is not None) \
            + (f' F{f:.0f}' if f else '')
        if z is not None:
            self.gz_now = z
        if x is not None or y is not None:
            self.xy = to_xy
        return line

    def gz(self, x, y, raw):
        '''gcode z putting the tip at raw z (Klipper adds the mesh and the gcode offset)'''
        return raw - self.off - self.mesh.z(x, y)

    def go(self, x, y, up):
        '''To x, y with the tip at raw `up`: up first, over, then down. Queued for the next PROBE.'''
        q = self.pending
        if self.gz_now is None:         # first: up, never down (a pick's: at unknown_z, over every pen)
            self.xy = None
            q += ['G90', self.g1(z=max(self.s.safe_z, self.gz(x, y, up)), f=self.s.feed_z)]
        z = self.gz(*(self.xy or (x, y)), up)
        if z > self.gz_now:
            q.append(self.g1(z=z, f=self.s.feed_z))
        if self.xy != (x, y):
            q.append(self.g1(x, y, f=self.s.feed_travel))
        z = self.gz(x, y, up)
        if z != self.gz_now:
            q.append(self.g1(z=z, f=self.s.feed_z))

    def probe(self, x, y, frm, args=''):
        '''One PROBE from raw `frm` (args: PROBE's), with the moves queued; one that triggers before
        moving goes again retry_up higher.'''
        for k in range(3):
            z = self.gz(x, y, frm + k * self.s.retry_up)
            pre, self.pending = '\n'.join(self.pending + [self.g1(z=z, f=self.s.feed_z)]), []
            try:
                raw = self.p.probe(pre, args)
                break
            except PlotError as e:
                if 'prior to movement' not in str(e) or k == 2:
                    raise
        self.n += 1
        self.gz_now = self.gz(x, y, raw)
        return raw

    def touch(self, x, y, frm, up=None, first=False):
        '''Touches at x, y until the last two agree (each from `again` over the last), at touch_speed but a pick's
        first (first: from unknown_z, at the probe's own speed). -> raw z: their mean (the last one if none agree)'''
        self.go(x, y, self.over(self.s.hop) if up is None else up)
        slow = f'PROBE_SPEED={self.s.touch_speed:g}'
        zs, z = [self.probe(x, y, frm, '' if first else slow)], None
        while len(zs) < self.s.tries:
            zs.append(self.probe(x, y, zs[-1] + self.s.again, slow))
            if abs(zs[-1] - zs[-2]) <= self.s.agree:
                z = (zs[-1] + zs[-2]) / 2
                break
        z = zs[-1] if z is None else z
        self.last_zs = zs
        self.note(kind='touch', x=round(x, 4), y=round(y, 4), z=round(z, 4), zs=[round(v, 4) for v in zs])
        return z

    def find_top(self, lane=0.0):
        '''This pen's touch on the strip's top (its length), in its lane: no other pen's ink under it.'''
        x, y = self.strip.at(self.strip.land[0] + lane, self.strip.land[1])
        # After a pick its length is unknown (a prior or the survey pen's top is another pen's, RFID off): over at
        # unknown_z, the first touch's PROBE from there, its own guarded way down (2026-12-09: a G1 down to 2 mm over
        # the survey pen's top pressed two Microns ~2 mm longer into the strip at 162 / 197 g; a prior's top 0.6 low
        # did the same in the sim)
        frm = self.s.unknown_z + self.off + self.mesh.z(x, y)
        self.top = self.touch(x, y, frm, up=frm, first=True)
        self.top_hi = max(self.last_zs)
        self.note(kind='top', z=round(self.top, 4), hi=round(self.top_hi, 4))
        return self.top

    def known(self, rim, lane, k):
        '''The prior's d0 for this rim (square A only; another holder's lane if not this one), or None.'''
        rims = self.prior.get('rims') or {}
        got = rims.get(f'{lane:g}') or next(iter(rims.values()), {})
        return got.get(rim) if k == 0 else None

    def rim(self, rim, lane, k=0, c=None):
        '''Square k's `rim` at `lane` (local mm along it), c its centre (machine; default: the strip's
        idea): how far inside the rim's nominal line the touch is depth0 deep.
        -> (that distance, ramp slope depth/mm, [(inside, depth)])'''
        if self.s.mode == 'side':
            return self.side(rim, lane, k, c)
        if self.tip is not None:
            return self.drop(rim, lane, k, c)
        (nx, ny), (ax, ay) = RIMS[rim]
        cx, cy = c or self.strip.square(k)
        _, _, side, floor = self.strip.squares[k]
        h, (lo, hi), s = side / 2, self.s.window, self.s
        seen, good, d_in = [], [], s.first_in
        if (p := self.known(rim, lane, k)) is not None:
            d_in = p
        out, past = None, None      # bracket: furthest in still on the top, least in past the ramp
        for _ in range(10):
            u = h - d_in
            dx, dy = self.strip.vec(nx * u + ax * lane, ny * u + ay * lane)
            x, y = cx + dx, cy + dy
            depth = self.top - self.touch(x, y, self.over(s.start))
            seen.append((round(d_in, 4), round(depth, 4)))
            if lo <= depth <= hi:
                good.append((d_in, depth))
            if len(good) >= s.ramp_n and max(d for d, _ in good) - min(d for d, _ in good) >= min(0.15, (hi - lo) / 3):
                break
            if depth < lo:          # on the top: the rim is further in
                out = d_in if out is None else max(out, d_in)
                d_in += s.step if not good else 0.5 * s.step
            elif depth > hi:        # past the ramp (the floor: well past)
                past = d_in if past is None else min(past, d_in)
                d_in -= (1.5 if depth > floor - 0.3 else 1.0) * s.step if not good else 0.5 * s.step
            else:                   # on the ramp: next, the window's depth furthest from those had
                g = line_fit(*zip(*good))[0] if len(good) >= 2 else 1.0
                m = min(0.15, (hi - lo) / 6)     # aims this far inside the window (a short ramp: closer)
                aims = [lo + m + (hi - lo - 2 * m) * i / (s.ramp_n - 1) for i in range(s.ramp_n)]
                aim = max(aims, key=lambda a: min(abs(a - z) for _, z in good))
                d_in += (aim - depth) / min(max(g, 0.5), 4.0)
            if out is not None and past is not None and not out < d_in < past:
                # a ramp steeper than the steps (2026-11-17 A5 frame: ~3:1): bisect the bracket,
                # away from the points already on the ramp
                gaps = sorted([out, past] + [d for d, _ in good])
                a, b = max(zip(gaps, gaps[1:]), key=lambda ab: ab[1] - ab[0])
                d_in = (a + b) / 2
        else:
            raise PlotError(f'square {k} rim {rim} lane {lane:+.2f}: no ramp in {seen}')
        g, b = line_fit([d for d, _ in good], [z for _, z in good])
        if not 0.3 < g < 4:
            raise PlotError(f'square {k} rim {rim} lane {lane:+.2f}: ramp slope {g:.2f} in {seen}')
        d0 = (s.depth0 - b) / g
        self.note(kind='rim', square=k, rim=rim, lane=lane, d0=round(d0, 4), k=round(g, 3), seen=seen)
        return d0, g, seen

    def pocket(self, x, y):
        '''The tip side_depth under the top at x, y, never lowered blind: a touch there first (a PROBE stops on what
        it meets), down only where it went pocket_margin past side_depth (nothing there: the pocket), and to
        side_depth from below. -> the touch's depth, or None (the top, a rim's edge: the head back over the top)'''
        s = self.s
        self.go(x, y, self.over(s.drop_hop))
        depth = self.top - self.probe(x, y, self.over(s.drop_start), 'DROP_FIRST=0')
        self.last_pocket = depth
        if depth < s.side_depth + s.pocket_margin:
            self.p.run('G90\n' + self.g1(z=self.gz(x, y, self.over(s.drop_hop)), f=s.feed_z))
            return None
        self.p.run('G90\n' + self.g1(z=self.gz(x, y, self.top - s.side_depth), f=s.feed_z))   # up from the touch
        return depth

    def side(self, rim, lane, k=0, c=None, more=0.0):
        '''Square k's `rim` at `lane` by PROBE_XY: in the pocket side_depth under the top, out onto the
        rim until the touch. A contact within side_min of the start started on the wall (a fat cone):
        again from side_back further in, twice. No trigger: that rim by the drop. -> (how far inside the
        rim's nominal line the contact is, None, [])'''
        (nx, ny), (ax, ay) = RIMS[rim]
        cx, cy = c or self.strip.square(k)
        h, s = self.strip.squares[k][2] / 2, self.s
        p = self.known(rim, lane, k)
        same = bool(self.prior) and self.prior.get('top') is not None     # its own rims (live's xy_prior)
        d_in = (p if p is not None else (self.tip or 0.5)) + s.side_clear + s.side_depth
        unknown = not (same and p is not None)
        d_in += (s.side_unknown if unknown else 0.0) + more
        ox, oy = self.strip.vec(nx, ny)
        axis, i = ('X', 0) if abs(ox) > abs(oy) else ('Y', 1)
        sign = 1 if (ox, oy)[i] > 0 else -1
        # another pen's rims: off either way (a thin Lumocolor after a Stabilo found no wall in 1.9 mm, 2026-11-19)
        extra = (2 * s.side_unknown if unknown else 0.0) + more
        got, close = {'error': 'no pocket under any start'}, False
        for attempt in range(3):
            dx, dy = self.strip.vec(nx * (h - d_in) + ax * lane, ny * (h - d_in) + ay * lane)
            x, y = cx + dx, cy + dy
            if self.pocket(x, y) is None:
                # the start is over the top or a rim's edge (the pen further off than thought): further in
                self.note(kind='side_no_pocket', square=k, rim=rim, lane=lane, depth=round(self.last_pocket, 3),
                          d_in=round(d_in, 4))
                got = {'error': f'no pocket under the start {d_in:.2f} in (a touch {self.last_pocket:.2f} deep)'}
                d_in += s.side_back
                extra += s.side_back
                continue
            got = self.probe_side(axis, sign, s.side_clear + s.side_depth + s.side_over + extra, d_in + s.side_far)
            # straight up, after an error too: nothing moves sideways under the top but PROBE_XY (it stops on contact)
            self.xy = (x, y)        # about: PROBE_XY took it sideways along the rim's normal, in the pocket
            self.gz_now = None if 'error' in got else self.gz_now          # an error: where it stopped, unknown
            self.p.run('G90\n' + self.g1(z=self.gz(x, y, self.over(s.drop_hop)), f=s.feed_z))
            self.xy = None
            self.n += 1
            close = 'error' not in got and got.get('travel') is not None and got['travel'] < s.side_min
            if not close or attempt == 2:
                break
            self.note(kind='side_close', square=k, rim=rim, lane=lane, travel=got['travel'], d_in=round(d_in, 4))
            d_in += s.side_back
            extra += s.side_back
        if 'error' in got or close:
            self.note(kind='side', square=k, rim=rim, lane=lane, error=got.get('error', f"started on the wall: {got}"))
            if 'no pocket' in got.get('error', ''):
                raise PlotError(f'square {k} rim {rim} lane {lane:+.2f}: {got["error"]}: the pen is further off')
            return self.drop(rim, lane, k, c)
        u, v = self.strip.vec(got['x'] - cx, got['y'] - cy, back=True)
        d0 = h - (nx * u + ny * v)
        # held: the force after the stop (a wall holds the pen bent); air: trips PROBE_XY went on past
        more = {k_: got[k_] for k_ in ('held', 'air', 'far') if got.get(k_) not in (None, [])}
        self.note(kind='side', square=k, rim=rim, lane=lane, d0=round(d0, 4), at=[got['x'], got['y']], **more)
        self.held[rim] = got.get('held')
        return d0, None, []

    def probe_side(self, axis, sign, dist, most):
        '''PROBE_XY out to `dist`, and when no wall is there, on from where it stopped until `most` mm in
        all (the tip under the top in the pocket: nothing in its way but the wall). -> printer.limn.probe_xy,
        its travel from the first start (`far`: mm gone before the last probe), or {'error': ..}'''
        s, done, go = self.s, 0.0, min(3.0, dist)
        while True:
            try:
                self.p.run(f'PROBE_XY AXIS={axis} DIR={sign} DIST={go:.3f} BACK=0.3 G={s.side_g:g} SPEED={s.side_speed:g} '
                           f'AIR={s.side_air}')
                got = dict(self.p.query('limn=probe_xy')['limn']['probe_xy'])
            except PlotError as e:
                done += go
                if 'No trigger' not in str(e) or done >= most - 0.01:
                    return {'error': str(e)[:160]}
                go = min(3.0, most - done)
                self.note(kind='side_on', axis=axis, dir=sign, done=round(done, 3), go=round(go, 3))
                continue
            if done:
                got['travel'], got['far'] = round(got['travel'] + done, 4), round(done, 3)
            return got

    def drop(self, rim, lane, k=0, c=None):
        '''A needle tip on square k's `rim` at `lane`: how far inside the rim's nominal line it drops
        off the top (its radius, for a straight pen), one touch a point: a dropped touch is far deeper
        than the first touch's bias. From the prior's d0 (steps of prior_step, doubling) or first_in
        (steps of `step`) to a bracket, then halved, or cut where the depth crosses `drop` when both
        ends are on a ramp (11-19: a Micron 01 goes 0.25 to 0.48 deep over 0.4 mm), to drop_tol.
        -> (that distance, None, [(inside, depth)])'''
        (nx, ny), (ax, ay) = RIMS[rim]
        cx, cy = c or self.strip.square(k)
        h, s = self.strip.squares[k][2] / 2, self.s
        p = self.known(rim, lane, k)
        d_in, step = (s.first_in, s.step) if p is None else (p, s.prior_step)
        seen, on, off = [], (-math.inf, 0.0), (math.inf, 0.0)     # (inside, depth) bracket
        for _ in range(20):
            if not -s.drop_out <= d_in <= h - s.drop_in:
                raise PlotError(f'square {k} rim {rim} lane {lane:+.2f}: no drop within the square in {seen} '
                                f'(a cone too fat for drop {s.drop:g}?)')
            dx, dy = self.strip.vec(nx * (h - d_in) + ax * lane, ny * (h - d_in) + ay * lane)
            x, y = cx + dx, cy + dy
            self.go(x, y, self.over(s.drop_hop))
            # no dropped first touch after one down in the pocket (~2.4 mm under: limn's probe_drop_first)
            depth = self.top - self.probe(x, y, self.over(s.drop_start), 'DROP_FIRST=0')
            seen.append((round(d_in, 4), round(depth, 4)))
            if depth > s.drop:
                off = min(off, (d_in, depth))
            else:
                on = max(on, (d_in, depth))
            if off[0] - on[0] <= s.drop_tol:
                break
            if not math.isfinite(on[0] + off[0]):     # no bracket yet: on, further in; off, out
                d_in += step if off[0] == math.inf else -step
                step *= 2
                continue
            w, mid = off[0] - on[0], (on[0] + off[0]) / 2
            if on[1] > 0.3 * s.drop and off[1] < 3 * s.drop:      # both on the ramp: where it crosses
                t = (s.drop - on[1]) / (off[1] - on[1])
                d_in = on[0] + w * min(max(t, 0.25), 0.75)
            else:
                d_in = mid
        else:
            raise PlotError(f'square {k} rim {rim} lane {lane:+.2f}: no drop in {seen}')
        if off[0] < on[0]:
            raise PlotError(f'square {k} rim {rim} lane {lane:+.2f}: on the top past a drop in {seen}')
        if on[1] > 0.3 * s.drop and off[1] < 3 * s.drop and off[1] > on[1]:
            d0 = on[0] + (off[0] - on[0]) * (s.drop - on[1]) / (off[1] - on[1])
        else:
            d0 = (on[0] + off[0]) / 2
        self.note(kind='drop', square=k, rim=rim, lane=lane, d0=round(d0, 4), seen=seen)
        return d0, None, seen

    def locate(self, k=0, c=None):
        '''Where this pen sees square k when its rims weren't found: lines of drop touches across it
        (every locate_step) along local x, y, then x again at the y found, each widened by locate_grow
        until the square's run of touches has the top at both ends. Only the square's own depth counts:
        B and the holes go through (3.0 under the top, A 2.03), the paper past the frame too.
        -> (x, y) machine, to a step'''
        sq = self.strip.squares[k]
        side, depth = sq[2], sq[3]
        c = c or self.strip.square(k)
        cu = cv = 0.0
        for axis in ('x', 'y', 'x'):
            cu, cv = self._locate_line(k, axis, cu, cv, c, side, depth)
        dx, dy = self.strip.vec(cu, cv)
        out = (c[0] + dx, c[1] + dy)
        self.note(kind='located', square=k, at=[round(v, 4) for v in out], off=[round(cu, 3), round(cv, 3)])
        return out

    def _locate_line(self, k, axis, cu, cv, c, side, depth):
        s, seen = self.s, {}
        r = side / 2 + s.locate_pad
        while True:
            n = int(round(r / s.locate_step))
            for i in range(-n, n + 1):
                u = round(i * s.locate_step, 4)
                if u in seen:
                    continue
                lu, lv = (cu + u, cv) if axis == 'x' else (cu, cv + u)
                dx, dy = self.strip.vec(lu, lv)
                x, y = c[0] + dx, c[1] + dy
                self.go(x, y, self.over(s.drop_hop))
                seen[u] = self.top - self.probe(x, y, self.over(s.drop_start), 'DROP_FIRST=0')
            us = sorted(seen)
            # in the square: past half its depth; deeper than it: B, a hole, the paper; shallower (a rim's ramp too): top
            cls = ['other' if seen[u] >= depth + 0.25 else 'in' if seen[u] > depth / 2 else 'top' for u in us]
            best = None
            i = 0
            while i < len(us):          # runs of 'in': bounded by 'top' both sides, about the square wide
                if cls[i] != 'in':
                    i += 1
                    continue
                j = i
                while j + 1 < len(us) and cls[j + 1] == 'in':
                    j += 1
                if 0 < i and j < len(us) - 1 and cls[i - 1] == 'top' and cls[j + 1] == 'top':
                    lo, hi = (us[i - 1] + us[i]) / 2, (us[j] + us[j + 1]) / 2
                    if side - 2.5 <= hi - lo <= side + 0.5 and (best is None or abs(lo + hi) < abs(sum(best))):
                        best = (lo, hi)
                i = j + 1
            self.note(kind='locate_line', square=k, axis=axis, r=r, depths=[[u, round(seen[u], 3)] for u in us], run=best)
            if best is not None:
                mid = (best[0] + best[1]) / 2
                return (cu + mid, cv) if axis == 'x' else (cu, cv + mid)
            most = side / 2 + s.locate_max[0 if axis == 'x' else 1]
            if r >= most:
                raise PlotError(f'square {k}: not found along {axis} within {r:g} mm '
                                f'({" ".join(f"{u:g}:{seen[u]:.1f}" for u in us)})')
            r = min(r + s.locate_grow, most)

    def centre(self, lane_i, k=0, c=None):
        '''Square k's centre from its 4 rims at one lane, c where to look (default: the strip's idea).
        -> (x, y), cone radius at depth0, {rim: d0}, {rim: raw d0} (the prior for the next)
        The lane corrections are read where the tip really was along each rim: off the survey
        pen's by this pen's offset (the centre found here, less the survey's).'''
        sp, t = self.strip, self.strip.lanes[lane_i]
        c = c or sp.square(k)
        self.held = {}
        raw = {r: self.rim(r, t, k, c)[0] for r in RIMS}
        if self.s.mode == 'side':
            # a round nib: the same radius across X and Y. A contact can only come early (on something
            # before the wall): the axis with the bigger radius has one. Once more, further in
            rx, ry = (raw['+x'] + raw['-x']) / 2, (raw['+y'] + raw['-y']) / 2
            if abs(rx - ry) > self.s.side_r_tol:
                axis = 'x' if rx > ry else 'y'
                self.note(kind='side_round', square=k, rx=round(rx, 4), ry=round(ry, 4), again=axis)
                for r in ('+' + axis, '-' + axis):
                    raw[r] = self.side(r, t, k, c, more=self.s.side_back)[0]
        corr = sp.corr.get(str(k), {})
        cu = cv = 0.0
        for _ in range(3):
            d = {r: v - (interp(t - (cv if r[1] == 'x' else cu), sp.lanes, corr[r])
                         if r in corr else 0.0) for r, v in raw.items()}
            cu, cv = (d['-x'] - d['+x']) / 2, (d['-y'] - d['+y']) / 2
        dx, dy = sp.vec(cu, cv)
        return (c[0] + dx, c[1] + dy), st.mean(d.values()), d, raw

    def hole(self, i, shift=(0.0, 0.0)):
        '''Hole i's centre: the centre and a ring of touches, a V fitted, once more around it if it
        moved. shift: this pen's offset from the survey pen (A's centre, the same less the
        survey's): where it finds the hole. -> dict(x, y, zc, slope, rms, n, floor)'''
        if self.tip is not None:
            raise PlotError(f'hole {i}: a needle tip falls in (holes need a cone)')
        u, v, dia, hole_depth = self.strip.holes[i]
        cx, cy = self.strip.found.get(str(i)) or self.strip.at(u, v)
        cx, cy = cx + shift[0], cy + shift[1]
        ring = [(0.0, 0.0)] + [(self.s.ring * math.cos(2 * math.pi * k / self.s.ring_n),
                                self.s.ring * math.sin(2 * math.pi * k / self.s.ring_n))
                               for k in range(self.s.ring_n)]
        for _ in range(3):
            pts, floor = [], 0
            for ex, ey in ring:
                z = self.touch(cx + ex, cy + ey, self.over(self.s.start))
                depth = self.top - z
                if depth > hole_depth - 0.25:
                    floor += 1      # the tip on the floor: the cone is too thin for this hole
                elif depth > 0.03:
                    pts.append((cx + ex, cy + ey, z))
            if len(pts) < 5:
                raise PlotError(f'hole {i} (dia {dia}): {floor} touches on the floor, {len(pts)} on the rim')
            x, y, zc, g, rms = fit_v(pts, (cx, cy))
            moved = math.hypot(x - cx, y - cy)
            cx, cy = x, y
            if moved < self.s.ring / 2:
                break
        out = {'x': round(x, 4), 'y': round(y, 4), 'zc': round(zc, 4), 'slope': round(g, 3),
           'rms': round(rms, 4), 'n': len(pts), 'floor': floor}
        self.note(kind='hole', i=i, **out)
        return out

    def leave(self):
        self.p.run('\n'.join(self.pending + [self.g1(z=self.s.safe_z, f=self.s.feed_z)]))
        self.pending = []


def survey(t):
    '''Maps the strip with the carried pen: top, each square's centre from the middle lanes, then
    every lane of every rim (the turn goes into rot, the rest into corr), the centres again, the
    holes. Updates t.strip.'''
    sp = t.strip
    sp.corr, sp.found = {}, {}
    t.find_top()
    mid = len(sp.lanes) // 2
    (sp.x, sp.y), *_ = t.centre(mid)    # first the middle lanes: the lanes then sit where pens touch
    for k in range(1, len(sp.squares)):
        sp.found[f's{k}'] = [round(v, 4) for v in t.centre(mid, k)[0]]
    d = {k: {r: [t.rim(r, lane, k)[0] for lane in sp.lanes] for r in RIMS} for k in range(len(sp.squares))}
    turn = st.mean(TURN[r] * line_fit(sp.lanes, ds)[0] for dk in d.values() for r, ds in dk.items())
    sp.corr = {str(k): {r: [round(v - ds[mid] - TURN[r] * turn * lane, 4) for v, lane in zip(ds, sp.lanes)]
                        for r, ds in dk.items()} for k, dk in d.items()}
    for k, dk in d.items():
        (cx, cy), (dx, dy) = sp.square(k), sp.vec((dk['-x'][mid] - dk['+x'][mid]) / 2,
                                                  (dk['-y'][mid] - dk['+y'][mid]) / 2)
        if k == 0:
            sp.x, sp.y = cx + dx, cy + dy
        else:
            sp.found[f's{k}'] = [round(cx + dx, 4), round(cy + dy, 4)]
    sp.rot += math.degrees(turn)
    sp.top = t.top
    holes = {}
    for i in range(len(sp.holes)):
        try:
            h = t.hole(i)
            sp.found[str(i)] = [h['x'], h['y']]
            holes[i] = h
        except PlotError as e:
            holes[i] = {'error': str(e)}
    sp.surveyed = time.strftime('%Y-%m-%d %H:%M')
    t.leave()
    return {'x': round(sp.x, 4), 'y': round(sp.y, 4), 'rot': round(sp.rot, 4), 'top': round(sp.top, 4),
            'squares': {k: v for k, v in sp.found.items() if k[0] == 's'},
            'cone_r': round(st.mean(ds[mid] for ds in d[0].values()), 4), 'holes': holes, 'touches': t.n}


def measure(t, tool, holes=(), squares=()):
    '''The carried pen on the strip: its top, A's centre in its lane, the other squares and the holes
    asked for.'''
    sp, lane = t.strip, t.strip.lane(tool)
    t.find_top(sp.lanes[lane])
    located = t.prior.get('located')    # this pen's last measure had to locate A: its rims are around that
    located = tuple(located) if located and t.prior.get('top') is not None else None
    try:
        (x, y), cone_r, d, raw = t.centre(lane, 0, located)
    except PlotError as e:          # its rims weren't near where they should be: find the square first
        t.note(kind='lost', error=str(e)[:300])
        located = t.locate(0)
        t.prior = {}                # rims of another place: from scratch around the located centre
        (x, y), cone_r, d, raw = t.centre(lane, 0, located)
        if math.dist((x, y), located) > t.s.locate_agree:
            raise PlotError(f'square A: the rims put its centre {math.dist((x, y), located):.2f} mm from where '
                            f'the scan found it ({located[0]:.2f}, {located[1]:.2f})')
    shift = (x - sp.x, y - sp.y) if sp.corr else (0.0, 0.0)
    held = {r: g for r, g in t.held.items() if g is not None}     # square A's rims (side mode)
    out = {'tool': tool, 'at': time.strftime('%Y-%m-%d %H:%M'), 'top': round(t.top, 4), 'held': held,
           'a': [round(x, 4), round(y, 4)], 'cone_r': round(cone_r, 4), 'tip': t.tip, 'squares': {}, 'holes': {},
           'rims': {f'{sp.lanes[lane]:g}': {r: round(v, 4) for r, v in raw.items()}}}
    if located:
        out['located'] = [round(v, 4) for v in located]
    for k in squares:
        if k == 0:
            continue
        cx, cy = sp.square(k)
        try:
            (bx, by), *_ = t.centre(lane, k, (cx + shift[0], cy + shift[1]))
            out['squares'][str(k)] = [round(bx, 4), round(by, 4)]
        except PlotError as e:
            out['squares'][str(k)] = {'error': str(e)}
    for i in holes:
        try:
            out['holes'][str(i)] = t.hole(i, shift)
        except PlotError as e:
            out['holes'][str(i)] = {'error': str(e)}
    t.leave()
    out['touches'] = t.n
    return out


def mean_offset(off):
    '''offsets() -> (dx, dy): the squares' mean (A and the others measured; holes only logged).'''
    ds = [off['a']] + [v for k, v in off.items() if k[0] == 's']
    return round(st.mean(x for x, _ in ds), 4), round(st.mean(y for _, y in ds), 4)


def tag_write(off):
    '''The carried tool's tag from its offset (mean_offset): _APPLY_OFFSETS' G-code offset moves
    the carriage by +dx, so the tag is the opposite of where the tip lands.'''
    dx, dy = off
    return f'TOOL_TAG_WRITE DX={-dx:.2f} DY={-dy:.2f}'


def offsets(pen, ref):
    '''Where the pen's tip lands against ref's for the same command, from A, the other squares and
    each hole both measured (a tip landing +X finds the strip at -X):
    {'a': (dx, dy), 's1': .., '0': .., 'dz': ..}'''
    out = {'a': (round(ref['a'][0] - pen['a'][0], 4), round(ref['a'][1] - pen['a'][1], 4)),
           'dz': round(pen['top'] - ref['top'], 4)}
    for k, b in pen.get('squares', {}).items():
        r = ref.get('squares', {}).get(k)
        if isinstance(b, list) and isinstance(r, list):
            out[f's{k}'] = (round(r[0] - b[0], 4), round(r[1] - b[1], 4))
    for i, h in pen['holes'].items():
        r = ref['holes'].get(i, {})
        if 'x' in h and 'x' in r:
            out[i] = (round(r['x'] - h['x'], 4), round(r['y'] - h['y'], 4))
    return out


def main():
    import argparse
    ap = argparse.ArgumentParser(description='pen-to-pen offsets on the touch strip')
    ap.add_argument('cmd', choices=['place', 'survey', 'measure'])
    ap.add_argument('xy', nargs='*', type=float, help='place: X Y of A\'s centre')
    ap.add_argument('--rot', type=float, default=0.0, help='place: deg ccw')
    ap.add_argument('--top', type=float, help='place: raw z of the top, roughly (else found from safe_z)')
    ap.add_argument('--tool', type=int, help='the carried tool (default: Klipper\'s currently_docked_tool)')
    ap.add_argument('--dock', type=int, help='DOCK T=this first, UNDOCK after')
    ap.add_argument('--ref', type=int, help='measure: offsets against this tool\'s last measure')
    ap.add_argument('--squares', default='', help='measure: squares besides A, e.g. 1 (B)')
    ap.add_argument('--holes', default='', help='measure: hole indexes, e.g. 0,1')
    ap.add_argument('--tip', type=float, help='a needle tip\'s radius, mm (fineliners): rims by the drop')
    ap.add_argument('--depth0', type=float, help='A: rims compared this deep (Settings.depth0)')
    ap.add_argument('--window', help='A: lo,hi depths on the ramp (Settings.window); the 11-17 Stabilo (45) '
                                     'on the A5 frame: 0.1,0.4 (its nib, then a shoulder: a cliff)')
    ap.add_argument('--drop', type=float, help='needle: a touch this deep has dropped (Settings.drop); the 11-17 '
                                         'Stabilo (45) on the A5 frame: --tip 0.3 --drop 0.8, its shoulder\'s cliff')
    ap.add_argument('--write-tag', action='store_true', help='measure: the offset against --ref into the '
                    'carried tool\'s tag (for G-code plots: _APPLY_OFFSETS); the reference itself gets 0')
    ap.add_argument('--out', type=Path, default=OUT)
    ap.add_argument('--moon', default='https://limn.lan.malow.im')
    ap.add_argument('--sim', action='store_true', help='on plot.xysim\'s fake strip and pen')
    a = ap.parse_args()
    path = a.out / 'strip.json'
    if a.cmd == 'place':
        Strip(*a.xy, rot=a.rot, top=a.top).save(path)
        print(f'strip at {a.xy} rot {a.rot}: {path}')
        return
    strip = Strip.load(path)
    if a.sim:
        from plot.xysim import demo
        printer, tool = demo(strip, a.tool), a.tool or 43
    else:
        printer = Moonraker(a.moon)
        if a.dock:
            printer.run(f'DOCK T={a.dock}')
        tool = a.tool or a.dock or int(printer.query('save_variables')['save_variables']['variables']
                                       .get('currently_docked_tool', 0))
        if not tool:
            raise SystemExit('no tool on the head (--dock T)')
    a.out.mkdir(parents=True, exist_ok=True)
    name = f'{a.cmd}-{tool}-{time.strftime("%Y%m%d-%H%M%S")}'
    with open(a.out / f'{name}.jsonl', 'w') as log:
        printer.run(f'LIT_LOG START=1 NAME=xy-{name}')
        try:
            st_ = Settings()
            if a.depth0 is not None:
                st_.depth0 = a.depth0
            if a.drop is not None:
                st_.drop = a.drop
            if a.window:
                st_.window = tuple(float(v) for v in a.window.split(','))
            pens = a.out / 'pens.json'
            allp = json.loads(pens.read_text()) if pens.exists() else {}
            last = {k: v for k, v in allp.get(str(tool), {}).items() if k != 'top'}   # rims only: the pen may be another
            t = Touch(printer, strip, st_, log=log, tip=a.tip, prior=last if a.cmd == 'measure' else None)
            if a.cmd == 'survey':
                res = survey(t)
                if not a.sim:           # the sim's strip is fake: keep the real one
                    strip.save(path)
            else:
                res = measure(t, tool, [int(i) for i in a.holes.split(',') if i],
                              [int(k) for k in a.squares.split(',') if k])
                allp[str(tool)] = res
                if not a.sim:
                    pens.write_text(json.dumps(allp, indent=1) + '\n')
                if a.ref and str(a.ref) in allp and a.ref != tool:
                    res['offsets'] = offsets(res, allp[str(a.ref)])
                if a.write_tag:
                    if not (a.ref and (a.ref == tool or 'offsets' in res)):
                        raise SystemExit('--write-tag needs --ref (a measured reference; the reference itself: 0)')
                    off = (0.0, 0.0) if a.ref == tool else mean_offset(res['offsets'])
                    printer.run(tag_write(off))
                    res['tag'] = [-off[0], -off[1]]
                    print(f'tag written: {tag_write(off)}')
            log.write(json.dumps({'kind': a.cmd, **res}) + '\n')
        finally:
            printer.run('LIT_LOG START=0')
            if a.dock and not a.sim:
                printer.run('UNDOCK')
    print(json.dumps(res, indent=1))


if __name__ == '__main__':
    main()
