# Limn plot - live: the pen touches the paper where it is about to draw (dynamic Z)
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# The host drives the plot stroke by stroke over Moonraker and finds the paper
# as it goes: it scouts each stroke with touches every `spacing` mm, walking
# back to its start so the last touch is the pen-down, and draws it over the
# sheet's surface model (Model: a plane + bumps, every pen's touches in it, over
# Klipper's mesh if one is loaded: the prior). Each pen picked up touches once
# near known ground for its length. Fail safe: never deeper than the touches
# around less `clamp`. Touches leave dots under the ink. Strokes are polylines
# of the pen tip in machine mm. A job's plot: `python -m plot live job.json`.
#
# uv run python -m plot.live a|line|mix|touch [--dry] [--moon URL]
import json
import math
import re
import socket
import statistics as st
import threading
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

PRESS = ' ; press'      # ends a G1 meant to press the tip under the surface (see plot_job)
DESCEND = ' ; descend'  # ends a GUARDED_MOVE that is a touch's way down (a probe), not a cut or a ride
# mm/min at most for a guarded Z descent: Z is 6400 steps/mm, and the Melzi keeps 10 mm/s (64 k steps/s) on a plain
# G1 but not while it also samples the guard's endstop: 2026-12-10 a descent at feed_z 600 (clad-force) shut it
# down, 'Rescheduled timer in the past'
GUARD_FEED_MAX = 300.0


@dataclass
class Settings:
    spacing: float = 10.0       # mm between touches along a stroke
    press: float = 0.15         # mm past the touch while drawing (a tool's own press wins)
    descend_g: float = 20.0     # g: a touch where the model doesn't know the ground (a sheet's first, a far box) goes
                                # down to its start by a guarded move, stopped over this, not a G1 that presses the pen
                                # into a surface higher than thought (2026-12-09 sim: 0.47 and 2.97 mm into the paper)
    unknown_z: float = 9.0      # gcode z of a pen's first travel after its pick (its length unknown; Z max 10): the
                                # user, 2026-12-09: 'we don't really know its height: travel at max z'
    surface_jump: float = 2.0   # mm: that descent stopped further over its start than this: not a plausible ground
                                # (an object, another sheet, a bed swapped): the plot stops
    approach: float = 0.4       # fast down to the model + this, then PROBE (from 1.5+: 35-100 um high)
    seek: float = 1.0           # a touch that fell further than this is touched again from approach over it,
    seek_max: int = 12          #   until one falls less: LIT reads ~1.2 g a mm of Z travel in the air (2026-11-24,
                                #   tared at the start), so a long fall trips in the air (the knife's 4 mm: 2-3.5 high)
    verify: float = 0.1         # a touch the model can't vouch for is pressed this much further: ground pushes back
    verify_g: float = 1.0       #   >= verify_g more (kapton ~7 g, the strip 20, clad on paper ~3), air ~0.1 (the
    verify_ms: int = 250        #   drift): air -> the search goes on from there (user's idea, 2026-11-24). 0: off
    feel_step: float = 0.1      # after a touch in the air: down this a step, LIT read each, re-tared every mm, until
    feel_max: float = 6.0       #   a step jumps verify_g (ground), then touched again from feel_over over it (00:xx:
    feel_over: float = 0.15     #   re-touching from the trip only crept 0.07-0.25 a touch, 12 got 1.8 of 3.3 mm)
    hop: float = 0.8            # pen-up over the model between touches and strokes
    travel_clear: float = 1.5   # long travels: this much more over the highest touch (2026-11-21: the knife ran into a
                                # glass slide ~1 mm over all it had touched)
    clamp: float = 0.3          # never draws deeper than the touches around it less this (higher is always followed)
    reject: float = 0.1         # a touch this far off the model is touched again
    agree: float = 0.05         # two touches this close agree
    first_from: float = 2.0     # the sheet's first touch starts at this z over the prior (raw touches -0.6..+0.6)
    length_from: float = 1.5    # a pen's first touch after its pick: this far over the surface (any pen length)
    retry_up: float = 1.0       # a touch that triggers before moving (started in the paper): this much up, twice
    skip_near: float = 2.5      # a pen-down this close to a touch comes down to the model, untouched
    verify_unknown: bool = False  # a second touch on unknown ground
    samples: int = 1            # touches per scout point, the last one counts (2: to see the first's bias)
    xy_side: bool = False       # the strip's rims by PROBE_XY (the touch stops a sideways move), not drops
    dab_lift: float = 0.2       # up this much right after a touch, in its script (the pen sat on the paper
                                # for the result's query, ~0.3 s: a dot); not at a pen-down: the stroke goes on from it
    seg: float = 2.0            # mm, strokes split so the correction follows
    safe_z: float = 6.0         # over the mesh, first, last and for tool changes (the move guard's carried_safe_z)
    xy_max: float = 3.0         # mm: a pen's XY offset on the touch strip over this stops the plot (a bad measure)
    xy_far: float = 6.0         # the same for a pen the strip had to locate first (its rims far off: a Posca 4.34)
    xy_cone_max: float = 0.6    # mm: a wider cone = the pen never met a rim (2026-12-08, user saw it: soft tips read
                                # 0.76-1.18, side touches tripped in the air; good reads -0.05..0.47): again, then stop
    xy_round_max: float = 0.4   # mm: side mode, a round nib's X and Y radii further apart = a rim missed (12-08 Posca:
                                # 1.22 / 0.31, its cone 0.76 passed): again, then stop
    xy_radius_min: float = -0.1 # mm: side mode, a radius under this can't be (a pen isn't thinner than nothing; the
                                # square printed ~0.05 off): the pen gave way, the head went past the wall (12-09: a
                                # Micron in a loose holder read -0.24..-0.40; good reads -0.05 and up): again, then stop
    xy_held_min: float = 0.5    # g: side mode, a rim whose contact held less after the stop: the pen gave way there (12-09,
                                # that Micron's -x rims: -1.9..+0.1 g; walls held 2-21 g): again, then stop
    xy_squares: str = ''        # touch strip squares besides A, e.g. "1" (B): the offset is their mean with A's
    xy_holes: str = ''          # touch strip holes measured too (logged; the offset is the squares'), e.g. "0"
    feed: float = 1500          # mm/min drawing (a tool's own feed wins)
    feed_travel: float = 6000
    feed_z: float = 300         # max_z_velocity 5
    prime: bool = True          # each pen primed after its pick (PRIME_PEN: a zigzag above the strip's notch;
                                # a job's purge box: straight lines there, Live.purge)
    purge_lines: int = 8        # a purge: this many lines, purge_gap apart, along the box's long side
    purge_gap: float = 0.5
    purge_len: float = 12.0     # mm at most
    redab_lines: int = 2        # a purge mid-pass (a step's redab: every so many mm drawn): this many lines
    purge_loops: int = 0        # > 0: a purge is circles instead (one per 4 lines, at least one), this many loops of
    purge_r: float = 1.2        #   purge_r mm round, walking the box: a fibre nib wets only the side a straight line
                                #   drags (2026-11-25: by hand it took ~5 circles before ink came; straight purges starved it)
    purge_eights: int = 2       #   then this many figure eights (∞) as wide: the crossing dislodges dried ink (user)
    paper_loops: int = 3        # a full purge (a pick, a pass's start) with the job's paper box: first this many
    paper_w: float = 16.0       #   loops of one long ∞ paper_w mm wide on the paper (user, 2026-11-25: on copper the
    paper_first: int = 2        #   ink took long to flow; long and curvy, not short); paper_first of them after a pick
    dry_dab: float = 30.0       # s: while a pass's ink dries (a step's dry), a purge this often (0: none)
    squish: float = 0.0         # mm more press for every pen (the classic bed-mesh squish: paper under a clad gives,
                                # a mesh between its touches guesses high; 2026-11-24: 0.12)
    mesh_fill: bool = False     # mesh first over the whole box of what it draws, not only near the ink
    mesh_hop: float = 2.0       # mm: mesh first travels this far over the higher of the last touch and the
                                # next point's guess (the drawing hop is for a known surface; 2026-11-24 it dragged)
    mesh_slope: float = 0.1     # mm/mm the surface may rise from the last touch to the next point: the probe starts
                                # that much higher too (descents stay short: long ones trip in the air)
    probe_settle: float = 0.0   # s still before each PROBE arms LIT (it tares then: ringing from the Z move just
                                # made trips it in the air, 2026-11-24 mesh: false touches 0.25 mm into the descent)
    mesh_force_g: float = 0.0   # > 0: mesh first by force (pens): each point tared just over its guess, then one guarded
                                #   move down until LIT reads this many grams (run 14: 8.5 s a point by touches: seeks,
                                #   felts, the clad sinking 0.1 a touch); not reached in mesh_force_max: touched instead.
                                #   Its surface is pressed (g / stiffness): pens by force (pen_ride_g) keep the same
    mesh_force_max: float = 1.5     # mm under the guess the descent may go
    mesh_force_sustain: float = 30.0    # ms over mesh_force_g before the descent stops (GUARDED_MOVE SUSTAIN), its
                                # result put back by the feed x this. 2026-12-10 vacuum bed: LIT reads +9..+12 g for a
                                # moment as Z starts down at F300; at 10 g with no sustain each point tripped in the air
    mesh_pitch: float = 0.0     # mm, > 0: mesh first (a clad, 2026-11-24): a grid of touches this far apart over
                                # all the run still draws, after the first pick; then strokes ride it, touched
                                # only where no touch is within this (0: touched as they go)
    vacuum: bool = True         # the vacuum bed's fans (klipper/vacuum.cfg VACUUM) on before the run's first move, off
                                # at its end, a stop or a failure; pauses and swaps keep them on (2026-12-10, user:
                                # on before the plot, never left running after it). A printer without them: nothing
    vacuum_settle: float = 3.0  # s after the fans come on before the first move (2026-12-10: 0 -> 170 Pa < 1 s,
                                # steady < 3 s)
    ui: bool = True             # the phase and progress on the UI matrix (leds.cfg _UI live / live_p, dipanel)
    demo: bool = False          # a show for a camera: the buzzer's tunes at the phases (DEMO_TUNES), a reveal park
    park_end: tuple | None = None   # X, Y the empty head goes to at the end; None: 0, 0 (off the sheet, away from
                                    #   the holders: 2026-11-24 it stayed at the dock, then idled out unhomed)
    jam_max: int = 3            # a knife's jams (LIT past knife_crash_g, 110 g: Klipper shuts down) recovered in a run;
                                # one more stops it. A jammed stroke is left for this pass, the next goes on
    keep_knife: bool = False    # a knife stays on at the end, a stop and pauses (2026-11-20: docked by hand; 2026-11-29: the dock
                                # picks and returns it, holder 44 tuned)
    keep_tool: bool = False     # the tool stays on at the end, a stop and pauses (one seated by hand: its holder
                                # can't take it, 2026-11-20 the knife came back out with the head)
    pump_g: float = 100.0       # a valve pen's first push stops at this force (crash_g 150: a dried blob under it
                                # took 0.9 mm to 139 g, 2026-11-20); the other pumps go as deep as it got
    boop: bool = True           # a double tap on the head (ext boop.py) pauses: BOOP_PARK, a boop again resumes
    boop_piece: float = 20.0    # mm: a pen's strokes go in pieces this long, a boop stops after the one going
                                # (a knife's go whole: its blade turns on the way in, it can't start mid-cut)
    boop_overlap: float = 2.0   # mm: a stroke a boop stopped goes on from this far back, over what it drew
    boop_measure: bool = True   # after a boop: the pen measured again (XY on the strip, its length); the
                                # coupling seats it the same, this is to be safe
    boop_guard_g: float = 40.0  # BOOP_PARK's crash limit, either sign: a pen caught on the way home
    boop_hands_s: float = 3.0   # the boop that resumes: this long hands off first (BOOP_HANDS_OFF)
    # Pens by force (2026-11-25: a worn nib from ~500 mesh touches, Z from touches drifting on clad on paper): > 0,
    # each pen stroke rides a force as a knife's cut does (ride()): tared in the air over its start, down until LIT
    # reads pen_ride_g, then guarded moves of pen_ride_seg mm held in [pen_ride_lo, pen_ride_hi] g, the press nudged
    # toward pen_ride_g; under lo (off the copper) down again, over hi shallower. The press settings don't apply.
    pen_ride_g: float = 0.0
    pen_ride_lo: float = 6.0
    pen_ride_hi: float = 60.0
    pen_ride_seg: float = 10.0  # mm a guarded move: each stops a moment (the round trip), so long ones for ink
    pen_ride_max: float = 0.8   # mm under the touches the pen may go to reach pen_ride_g
    pen_ride_nudge: float = 0.03    # mm a guarded move may move the press toward pen_ride_g. 0: the press its dig
                                    #   found at rest is kept, the band only a safety (2026-11-26, Micron on paper:
                                    #   drag reads as force, -Y strokes 47-65 g vs +Y 15-30 g at one target: nudged off)
    pen_tare_s: float = 0.4     # s still in the air before LIT tares (a knife's: 0.8)
    pen_tare_every: float = 10.0    # s: a pen tares again only this long after its last tare (its strokes sit within
                                    # ~1 mm of Z: the cable's drift; a tare a stroke was ~1 s of its ~4.3, run 11)
    pen_dig_feed: float = 300.0     # mm/min down to pen_ride_g (120 was ~0.5 s a stroke)
    pen_anchor_near: float = 3.0    # mm: a pen stroke starting this near an earlier one's touch by force is drawn as
                                    # a plain stroke at the press that touch found (one script, fast); 0: all ride.
                                    # Run 11: fill lines 0.2-0.5 apart each touched by force, ~5 s a stroke


def settings_doc():
    '''Every live setting, for the UI to list them all: [{key, type, default, help}], help = its comment in
    Settings (a comment at the class's indent leads the next field's help: a section's words).'''
    import inspect
    from dataclasses import fields
    groups, of, lead = [], {}, []           # a sentence may run over several fields: '#   ' goes on the one before
    for line in inspect.getsource(Settings).splitlines()[1:]:
        m = re.match(r'^    (\w+)\s*:[^=]+=[^#]*(?:#( *)(.*))?$', line)
        if m:
            if m.group(3) is not None and len(m.group(2)) > 1 and groups and not lead:
                groups[-1].append(m.group(3).strip())
            else:
                groups.append(lead + ([m.group(3).strip()] if m.group(3) else []))
            of[m.group(1)], lead = len(groups) - 1, []
            continue
        c = re.match(r'^(\s*)#\s?(.*)$', line)
        if c and len(c.group(1)) == 4:
            lead.append(c.group(2).strip())
        elif c and groups:
            groups[-1].append(c.group(2).strip())
    return [{'key': f.name, 'type': type(f.default).__name__ if f.default is not None else 'xy',
             'default': f.default, 'help': ' '.join(groups[of[f.name]]) if f.name in of else ''}
            for f in fields(Settings)]


def pen_force(s, feed, g=None):
    '''A pen's ride by force (Settings.pen_ride_*), as a knife's step['force'] (knife.force); g: a step's own
    grams (its ride_g) instead of pen_ride_g, the band widened around it.'''
    g = g or s.pen_ride_g
    band = [min(s.pen_ride_lo, 0.6 * g), max(s.pen_ride_hi, 3.0 * g)]
    return {'pen': True, 'dig_g': g, 'ride_g': g, 'band': band, 'dig_max': s.pen_ride_max,
            'dig_feed': s.pen_dig_feed, 'ride_feed': feed, 'tare_every': s.pen_tare_every, 'seg': s.pen_ride_seg, 'nudge': s.pen_ride_nudge, 'redig_max': 3,
            # clad on paper ~30 g/mm (run 5's LIT log); the touches may sit deep (crept): over them up to 1 mm
            'stiff': 30.0, 'ride_above': 1.0, 'start': 0.3, 'tare_s': s.pen_tare_s}


# The buzzer's own tunes (klipper/buzzer.cfg) at a demo's phases; the end's is DEMO_END
DEMO_TUNES = {'start': '_BUZZ_711', 'pick': '_BUZZ_DOOP', 'xy': '_BUZZ_TOUCH', 'prime': '_BUZZ_ACT',
              'draw': '_BUZZ_DROP', 'home': '_BUZZ_DOOP'}
DEMO_END = '_BUZZ_FMART'


class PlotError(Exception):
    pass


class Stopped(PlotError):
    pass


class Mesh:
    '''Klipper's active bed mesh: bilinear over mesh_matrix (already upsampled), as ZMesh.calc_z.
    No mesh loaded: flat 0, named "".'''

    def __init__(self, matrix, mesh_min, mesh_max, name=''):
        self.m = [list(map(float, row)) for row in matrix]
        self.min, self.max = tuple(mesh_min), tuple(mesh_max)
        self.name = name

    @classmethod
    def flat(cls):
        return cls([[0.0, 0.0], [0.0, 0.0]], (0, 0), (1, 1))

    @classmethod
    def from_status(cls, s):
        if not s.get('mesh_matrix') or not s['mesh_matrix'][0]:
            return cls.flat()
        return cls(s['mesh_matrix'], s['mesh_min'], s['mesh_max'], s.get('profile_name') or '')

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
    '''The sheet's surface over the prior mesh (touch - mesh - the pen's length), every pen's
    touches in it: a plane through them (it goes on past the last touch: the paper slopes on),
    plus local bumps near each touch.'''
    spacing: float = 10.0
    prior_weight: float = 0.02  # pulls the bumps to the plane where touches are sparse
    tilt_scale: float = 2.0     # mm: the plane tilts once the touches spread wider than this (ridge)
    pts: list = field(default_factory=list)    # (x, y, s), oldest first

    def __post_init__(self):
        self._plane = None

    def add(self, x, y, s):
        near = self.spacing / 3     # a newer touch replaces older ones next to it: the surface may change
        self.pts = [p for p in self.pts if math.dist(p[:2], (x, y)) > near]
        self.pts.append((x, y, s))
        self._plane = None

    def plane(self):
        '''(x0, y0, c, a, b): s = c + a (x - x0) + b (y - y0), least squares, the tilt held
        towards 0 by a ridge (a line of touches doesn't tilt across itself).'''
        if self._plane is None:
            n = len(self.pts)
            x0, y0 = sum(p[0] for p in self.pts) / n, sum(p[1] for p in self.pts) / n
            c = sum(p[2] for p in self.pts) / n
            lam = n * self.tilt_scale ** 2
            sxx = sum((p[0] - x0) ** 2 for p in self.pts) + lam
            syy = sum((p[1] - y0) ** 2 for p in self.pts) + lam
            sxy = sum((p[0] - x0) * (p[1] - y0) for p in self.pts)
            sxs = sum((p[0] - x0) * (p[2] - c) for p in self.pts)
            sys_ = sum((p[1] - y0) * (p[2] - c) for p in self.pts)
            det = sxx * syy - sxy * sxy
            self._plane = (x0, y0, c, (sxs * syy - sys_ * sxy) / det, (sys_ * sxx - sxs * sxy) / det)
        return self._plane

    def predict(self, x, y):
        '''(s, distance to the nearest touch): the plane, plus a plane through the touches near x, y
        (weighted, gaussian spacing / 2) fitted to what is off the plane: no pull to the middle at the
        edge of the touched ground, and the local slope goes on past it.'''
        if not self.pts:
            return 0.0, math.inf
        x0, y0, c, a, b = self.plane()
        n = [[self.prior_weight, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]
        rhs, near = [0.0, 0.0, 0.0], math.inf
        for px, py, s in self.pts:
            d = math.dist((px, py), (x, y))
            near = min(near, d)
            w = math.exp(-0.5 * (2 * d / self.spacing) ** 2)
            if w < 1e-6:
                continue
            v, res = (1.0, px - x, py - y), s - (c + a * (px - x0) + b * (py - y0))
            for i in range(3):
                rhs[i] += w * res * v[i]
                for j in range(3):
                    n[i][j] += w * v[i] * v[j]
        lam = n[0][0] * self.tilt_scale ** 2        # the local tilt held towards the plane's
        n[1][1] += lam
        n[2][2] += lam
        return c + a * (x - x0) + b * (y - y0) + _solve3(n, rhs)[0], near

    def floor(self, x, y, radius):
        '''The lowest touch within radius (else the nearest one): None with no touches.'''
        if not self.pts:
            return None
        near = [p[2] for p in self.pts if math.dist(p[:2], (x, y)) <= radius]
        return min(near) if near else min(self.pts, key=lambda p: math.dist(p[:2], (x, y)))[2]

    def high(self):
        return max((p[2] for p in self.pts), default=0.0)


class _Tagged:
    '''A log whose lines' kind gets a prefix (xytouch's touches in a live log).'''

    def __init__(self, log, prefix):
        self.log, self.prefix = log, prefix

    def write(self, line):
        if self.log and line.strip():
            d = json.loads(line)
            d['kind'] = self.prefix + d.get('kind', '')
            self.log.write(json.dumps(d) + '\n')

    def flush(self):
        if self.log:
            self.log.flush()


def _solve3(m, v):
    '''m x = v, 3x3 (Cramer).'''
    def det(a):
        return (a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1]) - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
                + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0]))
    d = det(m)
    return [det([[v[r] if c == k else m[r][c] for c in range(3)] for r in range(3)]) / d for k in range(3)]


def ride_chunk(path, i, cur, seg, stop=None, tol=0.03):
    '''The furthest point j >= i of path one straight guarded move from cur takes: within seg mm, the
    points it passes within tol of its line (a swivel arc's too: r 0.5 in 45° chords), never past `stop`,
    nor past a change of force weight (a point's 5th value, if any: the move's guard is the weight's).'''
    j = i
    while j + 1 < len(path) and (stop is None or j + 1 <= stop):
        b = path[j + 1][:2]
        if math.dist(cur, b) > seg or any(_off_line(cur, b, path[k][:2]) > tol for k in range(i, j + 1)):
            break
        if len(path[j + 1]) > 4 and path[j + 1][4] != path[i][4]:
            break
        j += 1
    return j


def _off_line(a, b, p):
    '''How far p is from the segment a-b.'''
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = dx * dx + dy * dy
    t = 0.0 if n == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / n))
    return math.dist(p, (a[0] + t * dx, a[1] + t * dy))


def densify(pts, step):
    '''Points no further apart than step (xy); any more values (a knife's lift) follow along.'''
    out = [tuple(pts[0])]
    for a, b in zip(pts, pts[1:]):
        n = max(1, math.ceil(math.dist(a[:2], b[:2]) / step))
        out += [tuple(u + (v - u) * k / n for u, v in zip(a, b)) for k in range(1, n + 1)]
    return out


def back_along(pts, k, mm):
    """The rest of the polyline pts after its point k, starting mm before it: a stroke a boop
    stopped at k goes on over what it drew."""
    head, i, left = [tuple(pts[k])], k, mm
    while i > 0 and left > 1e-9:
        a, b = pts[i - 1], pts[i]
        d = math.dist(a[:2], b[:2])
        if d >= left:
            f = left / d
            head.insert(0, tuple(v + (u - v) * f for u, v in zip(a, b)))
            break
        head.insert(0, tuple(a))
        left -= d
        i -= 1
    return head + [tuple(p) for p in pts[k + 1:]]


def pieces(n, pts, mm):
    """Line indices 0..n-1 of a densified stroke split where the drawn length passes each mm."""
    cuts, run = [0], 0.0
    for k in range(1, n):
        run += math.dist(pts[k - 1][:2], pts[k][:2])
        if mm and run >= mm and k < n - 1:
            cuts.append(k + 1)
            run = 0.0
    return list(zip(cuts, cuts[1:] + [n]))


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


def scout_points(stroke, model, spacing, skip_near=0.0):
    '''Points along the stroke needing a touch, equally spaced (<= spacing), from its end back to its
    start (the pen-down: touched unless a touch is within skip_near). Points with a touch within
    spacing / 2 are known ground, and so are those that close to a touched pen-down (a closed
    stroke's end is its start).'''
    pts = [tuple(p[:2]) for p in stroke]
    length = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
    n = math.ceil(length / spacing - 0.5)       # strokes under spacing / 2: the start is enough
    marks = along(pts, [length * k / n for k in range(1, n + 1)]) if n > 0 and len(pts) > 1 else []
    keep = [p for p in marks if model.predict(*p)[1] > spacing / 2]
    if not skip_near or model.predict(*pts[0])[1] > skip_near:
        keep = [pts[0]] + [p for p in keep if math.dist(p, pts[0]) > spacing / 2]
    return keep[::-1]


def nearest_known(paths, model, step=5.0):
    '''The point the paths draw through nearest a touch (a start when there are none).'''
    if not model.pts:
        return tuple(paths[0][0][:2])
    cands = (p for path in paths for p in densify([tuple(q[:2]) for q in path], step))
    return min(cands, key=lambda p: model.predict(*p)[1])


class Live:
    '''Runs a plot on a printer (Moonraker or the sim), stroke by stroke, and logs every touch
    and stroke. sheet: the touches of an earlier run on this sheet (dump()), reused.'''

    def __init__(self, printer, s=None, log=None, sheet=None, strip=None):
        self.p, self.s = printer, s or Settings()
        self.model = Model(self.s.spacing)
        self.prior = None           # the mesh profile the sheet's touches are over
        self.strip = strip          # xytouch.Strip, surveyed: each pick measures the pen's XY on it
        self.xy_ref = None          # xytouch.measure of the sheet's reference pen (its first): offsets against it
        if sheet:
            self.model.pts = [tuple(p) for p in sheet['pts']]
            self.prior = sheet.get('prior', '')
            self.xy_ref = sheet.get('xy_ref')
        self.sheet_pts = set(self.model.pts)   # touches from the sheet's earlier runs
        self.log = log
        self.touches = 0
        self.seeks = 0              # touches again after a long fall (Settings.seek): not in `touches`
        self.felts = 0              # touches pressed further to tell ground from air (Settings.verify)
        self.pending = []           # moves sent with the next PROBE or stroke: one request
        self.length = None          # the carried pen's length over the sheet's surface (None: not touched)
        self.lengths = []           # (tool, length) per pick
        self.jams = 0               # a knife's, recovered (cut())
        self.knife = False          # the tool on is a knife (its step's inks False)
        self.force = None           # its step's force settings: it cuts by force (ride())
        self.tared_at = None        # monotonic s of the last tare a ride made (a pen's: again after tare_every)
        self.anchors = []           # (call, x, y, press under r()): where a pen touched down by force (ride())
        self.lit_log = None         # LIT's log name (plot_job): started again after a jam's restart
        self.press, self.feed = self.s.press, self.s.feed
        self.length_from = None     # the step's own first-touch height (a knife), else s.length_from
        self.tool, self.call, self.picked = None, None, False
        self.holder = None          # the carried pen's holder, None: not known
        self.phase, self.ui_q = None, None     # what the UI matrix was told: phase, progress in 64ths
        self.ink_path = None        # ink.json: mm drawn per pen (its tag's uid) since its last pump, and in all
        self.ink, self.ink_key = {}, None
        self.z = None               # gcode z now (None: unknown, go to safe_z first)
        self.xy = None              # where the tip is (drawing mm: the pen's XY offset taken out)
        self.dxy = (0.0, 0.0)       # the carried pen's tip against the reference pen's: commands go to X - dx
        self.stop = False           # set from another thread: stops before the next stroke
        self.on_progress = None     # f(live) after every stroke
        self.purge_due = None       # the step whose pen is to be primed on its purge box before it draws
        self.since_dab = 0.0        # mm drawn since the last purge (a step's redab)
        self.pass_end = None        # time.monotonic() its last step ended (a step's dry)
        self.dwell, self.slow = 0.0, None   # the step's rest at a pen-down (s), (mm, x feed) on long strokes
        self.sleep = time.sleep
        self.dry_left = None        # s of a dry wait left (the UI), None: not waiting
        self.meshed = False         # mesh first (Settings.mesh_pitch): the grid is touched
        self.purged = (sheet or {}).get('purged', 0)    # purge lines drawn on this sheet's box
        self.papered = (sheet or {}).get('papered', 0)  # paper purges drawn on this sheet's paper box
        self.paper_call = None      # the pick the last paper purge was for (its first is longer)
        self.no_scout = False       # a paper purge's ∞: its surface known from three touches
        self.done = self.total = 0
        self.paused = None          # why it waits (a pause, a pen to swap by hand), None: it doesn't
        self.problem = None         # the trouble it waits on (run.classify), None: none
        self.action = None          # what the user chose for it
        self.on_error = None        # f(live, error) -> 'retry', 'skip', None: give up
        self.on_swap = None         # f(live, step) once a pen is in its holder by hand
        self.on_wait = None         # f(live, why) when it starts waiting for the user
        self.want_pause = False     # set from another thread: waits before the next stroke
        self.steps, self.op = [], 0     # the steps, the one it is on
        self.swaps, self.swapped, self._swaps_at = {}, set(), 0.0
        self.on_pause = None        # f(live, why) blocking until it may go on (the CLI); None: resume()
        self._go = threading.Event()
        self.sense()

    def sense(self):
        '''Klipper's mesh and gcode offset now (after a tool change too: DOCK clears the mesh).'''
        self.mesh, self.off = self.p.mesh(), self.p.offset_z()
        if self.prior is not None and self.model.pts and self.mesh.name != self.prior:
            raise PlotError(f'the sheet\'s touches are over mesh {self.prior!r}, Klipper has {self.mesh.name!r}')
        self.prior = self.mesh.name

    def dump(self):
        return {'prior': self.prior, 'pts': [[round(v, 4) for v in p] for p in self.model.pts],
                'lengths': self.lengths, 'xy_ref': self.xy_ref, 'done': self.done, 'purged': self.purged, 'papered': self.papered,
                'saved': round(time.time(), 1)}

    def wait(self, why, until=None, soft=False):
        '''Pen up, then wait until resume() (or on_pause returns, or until() says so); stop() still
        stops. soft: the printer may be in trouble, a pen-up that fails doesn't matter.'''
        try:
            self.up_safe()
        except Exception:
            if not soft:
                raise
        self.paused = why
        was = self.phase
        self.ui('swap' if why.startswith('put ') else 'pause')
        self.note(kind='pause', why=why, done=self.done)
        if self.on_wait:
            self.on_wait(self, why)
        try:
            if self.on_pause:
                self.on_pause(self, why)
            else:
                while not self._go.wait(0.5):
                    if self.stop:
                        raise Stopped('stopped')
                    if until and until():
                        break
            if self.stop:       # the stop that ended the wait (resume('stop')): not one more touch (2026-12-08)
                raise Stopped('stopped')
        finally:
            self._go.clear()
            self.paused = None
        self.ui(was)
        self.note(kind='resume', done=self.done)

    def boop_pause(self, step):
        '''A boop stopped the stroke: the head home slowly (BOOP_PARK, Z up first), then waits for a boop
        again (hands off for boop_hands_s, else it waits on) or the UI's resume. The tag read after: a
        different one holds for the user; the pen measured again (boop_measure).'''
        self.up_safe()
        self.ui('home')
        self.send(f'BOOP_PARK G={self.s.boop_guard_g:g}')
        self.z, self.xy = None, None
        uid = self.tag_uid()
        seen = [self.boops()]

        def again():
            n = self.boops()
            if n <= seen[0]:
                return False
            seen[0] = n
            try:
                self.send(f'BOOP_HANDS_OFF S={self.s.boop_hands_s:g}')
            except PlotError as e:
                self.note(kind='boop_hands', error=str(e)[:200])
                return False
            return True
        self.wait('booped: boop again to go on', until=again)
        self.note(kind='boop_resume', done=self.done)
        try:
            self.send('TOOL_TAG_READ')
            now = self.tag_uid()
        except PlotError as e:
            self.note(kind='tag', error=str(e)[:200])
            now = uid
        self.z, self.xy = None, None
        if uid and now and now != uid:
            self.note(kind='boop_tag', was=uid, now=now)
            self.hold(f'another tag is on ({now}, it was {uid}): resume to plot on with it', 'tag')
        if self.s.boop_measure or now != uid:
            self.length = None
            if self.strip and step.get('inks', True) is not False:
                self.ui('xy')
                self.measure_xy(step)
        self.ui('draw')

    def boops(self):
        f = getattr(self.p, 'boops', None)
        return f() if f else 0

    def tag_uid(self):
        f = getattr(self.p, 'tag_uid', None)
        return f() if f else None

    def resume(self, action=None):
        self.action = action
        self._go.set()

    def hold(self, why, problem):
        '''Trouble it can go on from: waits for what the user decides -> their action.'''
        self.problem, self.action = problem, None
        try:
            self.wait(why, soft=True)
        finally:
            self.problem = None
        return self.action or 'retry'

    def away(self):
        '''The pen back in its holder, the head off the paper and out of the way of a hand.'''
        self.up_safe()
        if self.keeps():
            return
        if self.picked:
            self.p.run('UNDOCK\nLRT_PROBE_TIP TIP=probe')
        self.picked, self.call, self.holder = False, None, None
        self.z, self.xy = None, None

    def occupied(self):
        '''The holders whose switch is closed, None: not known.'''
        f = getattr(self.p, 'occupied', None)
        return f() if f else None

    def carried(self):
        f = getattr(self.p, 'carried', None)
        return f() if f else None

    def ensure_homed(self):
        '''Homed before anything moves: Klipper's idle timeout (motors off) unhomes it between runs. Only an
        empty head homes by itself (G28 lifts Z first, then X, Y); with a tool on, a hand first.'''
        f = getattr(self.p, 'homed', None)
        if f is None or set('xyz') <= set(f()):
            return
        tool = self.carried()
        if tool:
            raise PlotError(f'not homed and holder {tool}\'s tool on the head: put it home by hand, then home')
        self.ui('home')
        self.p.run('G28')
        self.note(kind='home')

    def update_swaps(self, force=False):
        '''Swaps to come: a holder is free for one once its pen is home and nothing needs it before
        (another pen drawing meanwhile). The switch going open, then closed, is the swap done.'''
        pending = [(i, st_) for i, st_ in enumerate(self.steps[self.op:], self.op)
                   if st_.get('swap') and i not in self.swapped]
        if not pending or (not force and time.monotonic() - self._swaps_at < 1):
            return
        self._swaps_at = time.monotonic()
        try:
            occ = self.occupied()
        except Exception:
            occ = None
        seen = set()
        for i, st_ in pending:
            h = st_['swap']
            first, seen = h not in seen, seen | {h}
            cur = self.swaps.setdefault(i, {'op': i, 'holder': h, 'tool': st_.get('tool'),
                                            'name': st_.get('name') or st_.get('tool'), 'state': 'wait'})
            busy = not first or self.holder == h or any(x.get('holder') == h and x.get('paths')
                                                        for x in self.steps[self.op:i])
            if cur['state'] == 'wait' and not busy:
                cur['state'] = 'free'
            if occ is not None and cur['state'] == 'free' and h not in occ:
                cur['state'] = 'out'
            elif occ is not None and cur['state'] == 'out' and h in occ:
                cur['state'] = 'done'

    def swap_done(self, holder):
        '''The user says the pen is in. -> whether a swap was open for it.'''
        self.update_swaps(force=True)
        for cur in self.swaps.values():
            if cur['holder'] == holder and cur['state'] in ('free', 'out') and cur['op'] not in self.swapped:
                cur['state'] = 'done'
                return True
        return False

    def do_swap(self, i, step):
        h = step['swap']
        self.update_swaps(force=True)
        cur = self.swaps.get(i) or {}
        if cur.get('state') != 'done':
            if self.call and (self.holder is None or self.holder == h):
                self.away()                 # its own holder, or not known which: out of the way first
                self.update_swaps(force=True)
            def ready():
                self.update_swaps()
                return step.get('swap') != h or (self.swaps.get(i) or {}).get('state') == 'done'
            self.wait(f"put {step.get('name') or step.get('tool')} into holder {h}", until=ready)
            if step.get('swap') != h:       # the user sent this step to another holder meanwhile
                return
        if self.holder == h:
            self.call = None
        self.swapped.add(i)
        self.note(kind='swap', holder=h, op=i)
        if self.on_swap:
            self.on_swap(self, step)

    def load_holder(self, step):
        '''A pen wanted from an empty holder (and not on the head): waits for it to be put in.'''
        h = step.get('holder')
        try:
            occ = self.occupied()
            if not h or occ is None or h in occ or self.carried() == h:
                return
        except Exception:
            return
        def ready():
            try:
                return step.get('holder') != h or h in (self.occupied() or ())
            except Exception:
                return False
        self.wait(f"put {step.get('name') or step.get('tool')} into holder {h}", until=ready)

    def note(self, **kw):
        if self.log:
            self.log.write(json.dumps({'t': round(time.time(), 3), 'tool': self.tool, **kw}) + '\n')
            self.log.flush()

    def surf(self, x, y):
        '''The surface at x, y: the model, under the touches around it by `clamp` at most (fail safe:
        a model gone wrong floats the pen, never pushes it in).'''
        pred = self.model.predict(x, y)[0]
        floor = self.model.floor(x, y, 1.5 * self.s.spacing)
        return pred if floor is None else max(pred, floor - self.s.clamp)

    def r(self, x, y):
        '''The carried pen's tip touching at x, y, over the mesh.'''
        return self.surf(x, y) + (self.length or 0.0)

    def gz(self, r):
        '''gcode z putting the pen tip at mesh + r: Klipper adds the mesh and the gcode offset.'''
        return r - self.off

    def at(self, x, y):
        '''X Y of a move putting the carried pen's tip at x, y.'''
        return f'X{x - self.dxy[0]:.3f} Y{y - self.dxy[1]:.3f}'

    def measure_xy(self, step):
        '''The carried pen on the touch strip: where its tip lands against the reference pen's (the
        sheet's first measured). Leaves the head at safe_z.'''
        from plot import xytouch
        s = xytouch.Settings(mode='side' if self.s.xy_side else 'drop')
        if step.get('drop') is not None:
            s.drop = step['drop']
        t = xytouch.Touch(self.p, self.strip, s, log=_Tagged(self.log, 'xy_'), tip=step.get('tip'),
                          prior=self.xy_prior(step))
        holes = [int(i) for i in self.s.xy_holes.split(',') if i.strip()]
        squares = [int(k) for k in self.s.xy_squares.split(',') if k.strip()]
        m = xytouch.measure(t, step.get('holder'), holes, squares)
        for again in (True, False):         # a cone too wide, radii apart: a rim not met, touches in the air
            why = self.xy_bad(m)
            if why is None:
                break
            self.note(kind='xy_wide', holder=step.get('holder'), cone_r=m.get('cone_r'), why=why, again=again)
            if not again:
                raise PlotError(f"{step.get('tool')}: XY on the touch strip read {why}. Plot it without XY on strip")
            m = xytouch.measure(t, step.get('holder'), holes, squares)
        m['pen'] = step.get('pen')
        self.xy_keep(step, m)
        self.touches += t.n
        if self.xy_ref is None:
            self.xy_ref, d = m, (0.0, 0.0)
        else:
            d = xytouch.mean_offset(xytouch.offsets(m, self.xy_ref))
        self.note(kind='xy', holder=step.get('holder'), a=m['a'], top=m['top'], cone_r=m['cone_r'], d=d,
                  ref=self.xy_ref.get('tool'), touches=t.n)
        most = self.s.xy_far if m.get('located') else self.s.xy_max
        if math.hypot(*d) > most:
            raise PlotError(f"{step.get('tool')}: XY offset {d[0]:+.3f}, {d[1]:+.3f} on the touch strip: over "
                            f'{most} mm, a bad measure?')
        self.dxy = tuple(d)
        self.z, self.xy = None, None

    def xy_bad(self, m):
        '''Why a strip measure can't be trusted, None: it can. A cone wider than any nib (no rim met), or side
        mode's X and Y radii apart (a round nib reads the same both ways: one axis met something else).'''
        cone = m.get('cone_r')
        if cone is not None and cone > self.s.xy_cone_max:
            return f'a {cone:.2f} mm cone (over {self.s.xy_cone_max}): the pen never met a rim'
        rims = next(iter((m.get('rims') or {}).values()), {})
        if self.s.xy_side and len(rims) == 4:
            rx, ry = (rims['+x'] + rims['-x']) / 2, (rims['+y'] + rims['-y']) / 2
            if min(rx, ry) < self.s.xy_radius_min:
                return (f'X and Y radii {rx:.2f} / {ry:.2f} mm: a pen is not thinner than nothing, it gave way at the '
                        f'walls (a loose holder, play?)')
            if abs(rx - ry) > self.s.xy_round_max:
                return f'X and Y radii {rx:.2f} / {ry:.2f} mm (over {self.s.xy_round_max} apart): a rim was missed'
            soft = {r: g for r, g in (m.get('held') or {}).items() if g < self.s.xy_held_min}
            if soft:
                return (f"no force held after the stop at {', '.join(f'{r} ({g:+.1f} g)' for r, g in soft.items())}: "
                        f'the pen gave way there (a loose holder, play?)')
        return None

    def xy_pens(self):
        '''The strip's pens.json (xytouch's last measure per holder) and its path, or ({}, None).'''
        home = getattr(self.strip, 'home', None)
        path = home / 'pens.json' if home else None
        try:
            return (json.loads(path.read_text()) if path and path.exists() else {}), path
        except ValueError:
            return {}, path

    def xy_prior(self, step):
        '''Where to look first on the strip: this holder's last measure (its top only for the same
        pen: a longer one would start in the strip), else the sheet's reference pen's rims.'''
        allp = self.xy_pens()[0]
        last = allp.get(str(step.get('holder')))
        if last and last.get('rims') and step.get('pen') and last.get('pen') == step.get('pen'):
            return last
        # Another pen's rims: the same pen in another holder, else one with the same tip (a Micron after a
        # Micron). Not the holder's last pen as such: a Micron started from a Stabilo's rims (+-0.34
        # vs +-1.3) found no -y rim (2026-11-20). Measures before 0166f28 have no rims.
        cands = [v for v in (last, self.xy_ref, *allp.values()) if v and v.get('rims')]
        src = (next((v for v in cands if step.get('pen') and v.get('pen') == step.get('pen')), None)
               or next((v for v in cands if v.get('tip') == step.get('tip')), None))
        return {k: v for k, v in src.items() if k != 'top'} if src else None

    def xy_keep(self, step, m):
        allp, path = self.xy_pens()
        if path:
            allp[str(step.get('holder'))] = m
            path.write_text(json.dumps(allp, indent=1) + '\n')

    def ui(self, phase):
        '''The plot's phase on the UI matrix (start, pick, prime, xy, draw, dry, pause, swap, home; '' none):
        leds.cfg's _UI live and live_p, which dipanel shows. Best effort: a refused set (an older
        leds.cfg) turns it off, the plot goes on.'''
        if phase == self.phase:
            return
        if self.s.demo and phase in DEMO_TUNES:
            self.ui_run(DEMO_TUNES[phase])
        if not self.s.ui:
            self.phase = phase
            return
        self.phase = phase
        p = self.done / max(1, getattr(self, 'total', 0)) if phase else -1.0
        self.ui_q = round(64 * p) if phase else None
        self.ui_run(f"SET_GCODE_VARIABLE MACRO=_UI VARIABLE=live VALUE='\"{phase}\"'\n"
                    f'SET_GCODE_VARIABLE MACRO=_UI VARIABLE=live_p VALUE={p:.3f}')

    def ui_progress(self):
        '''The progress in 64ths, queued: it goes with the next move's request, no request of its own.'''
        q = round(64 * self.done / max(1, self.total))
        if self.s.ui and self.phase and q != self.ui_q:
            self.ui_q = q
            self.pending.append(f'SET_GCODE_VARIABLE MACRO=_UI VARIABLE=live_p VALUE={q / 64:.3f}')

    def ui_run(self, script):
        try:
            self.p.run(script)
        except Stopped:
            raise
        except Exception as e:
            self.s.ui = False
            self.note(kind='ui', error=str(e)[:200])

    def wet(self, step):
        '''The pen's dry clock (ext drying.py) back to 0: it just inked. Klipper resets it itself only
        while it prints a file, never in a live plot (2026-11-24: overdue after an hour of drawing).'''
        h = step.get('holder') if step.get('inks', True) else None
        if h is None:
            return
        try:
            self.p.run(f'TOOL_DRY RESET=1 T={int(h)}')
        except Stopped:
            raise
        except Exception as e:
            self.note(kind='wet', error=str(e)[:200])

    def send(self, script):
        '''G-code after the moves queued (go, lift), one request.'''
        self.p.run('\n'.join(['G90', *self.pending, script]) if self.pending else script)
        self.pending = []

    def up_safe(self):
        self.pending = []           # moves not sent yet: never made, straight up from here
        self.p.run(f'G90\nG1 Z{self.s.safe_z:.3f} F{self.s.feed_z:.0f}')
        self.z = self.s.safe_z

    def go(self, x, y, up):
        '''Travel to x, y at `up` gcode z, then stay there; the first after a pick goes over at safe_z.
        Queued: sent with the next PROBE or stroke.'''
        q = self.pending
        if self.z is None:              # the first after a pick: its length unknown, over at unknown_z
            z0 = self.s.unknown_z if self.length is None else self.s.safe_z
            q.append(f'G1 Z{z0:.3f} F{self.s.feed_z:.0f}')
            self.z = z0
        if up > self.z:
            q.append(f'G1 Z{up:.3f} F{self.s.feed_z:.0f}')
        q.append(f'G1 {self.at(x, y)} F{self.s.feed_travel:.0f}')
        if up < self.z:
            q.append(f'G1 Z{up:.3f} F{self.s.feed_z:.0f}')
        self.z, self.xy = up, (x, y)

    def lift(self, r):
        z = self.gz(r)
        self.pending.append(f'G1 Z{z:.3f} F{self.s.feed_z:.0f}')
        self.z = z

    def touch(self, x, y, frm, dab=True, verify=True):
        '''One PROBE from r `frm`, with the moves queued; one that triggers before moving (it started
        in the paper) is tried again retry_up higher, twice. dab: up dab_lift right after it. verify: a touch
        the model can't vouch for pressed verify further (False: the caller judges, mesh_touch).
        -> r of the touch.'''
        lift = self.s.dab_lift if dab else 0.0
        m = self.mesh.z(x, y)
        frm = self.guarded_start(x, y, frm)
        for n in range(self.s.seek_max + 1):
            for k in range(3):
                start = frm + k * self.s.retry_up
                self.lift(start)
                settle = [f'G4 P{self.s.probe_settle * 1000:.0f}'] if self.s.probe_settle else []
                pre, self.pending = '\n'.join(['G90', *self.pending, *settle]), []
                try:
                    raw = self.p.probe(pre, lift=lift)
                    break
                except PlotError as e:
                    if 'prior to movement' not in str(e) or k == 2:
                        raise
                    self.note(kind='early', x=round(x, 3), y=round(y, 3), frm=round(start, 3))
            if n:
                self.seeks += 1
            else:
                self.touches += 1
            r = raw - m
            pred = self.r(x, y) if self.model.pts and self.length is not None else None
            if verify and self.s.verify and (pred is None or abs(r - pred) > self.s.reject) \
                    and self.felt(x, y, r, lift) is False:
                self.note(kind='air', x=round(x, 3), y=round(y, 3), frm=round(start, 3), r=round(r, 4))
                frm = self.feel_down(x, y, r - self.s.verify) + self.s.feel_over    # then a short touch onto it
                continue
            if not self.s.seek or start - r <= self.s.seek:
                break
            self.note(kind='seek', x=round(x, 3), y=round(y, 3), frm=round(start, 3), r=round(r, 4))
            self.z = self.gz(r) + lift
            frm = r + self.s.approach       # a long fall: again from just over it (in the air: further down)
        else:
            raise PlotError(f'touch at {x:.2f}, {y:.2f}: still falling {self.s.seek} mm+ after {self.s.seek_max} '
                            f'touches (last at {r:.3f})')
        pred = self.r(x, y) if self.model.pts and self.length is not None else None
        self.note(kind='touch', x=round(x, 3), y=round(y, 3), raw=round(raw, 4), mesh=round(m, 4), r=round(r, 4),
                  pred=None if pred is None else round(pred, 4))
        self.z = self.gz(r) + lift
        return r

    def guarded_start(self, x, y, frm):
        '''A touch's start where the model doesn't know the ground (no touch within spacing) and the tip is higher:
        gone down to by a guarded move (LIT over descend_g stops it), not the G1 touch() queues, which checks
        nothing: PROBE refused to start only after the pen had been pressed into a surface higher than thought.
        Stopped further over frm than surface_jump: not a plausible ground, PlotError. -> where to start from'''
        if self.z is None:
            return frm
        # known: the ground (a touch within 2 spacings) and this pen's length (touched since its pick: a knife 2.5 mm
        # longer than the pens went 0.9 mm into a known sheet, 2026-12-09 sim; the crash watch on the plotter)
        known = (self.length is not None and bool(self.model.pts)
                 and self.model.predict(x, y)[1] <= 2 * self.s.spacing)
        if known or frm >= self.z + self.off - 0.05:
            return frm
        self.pending += ['M400', f'G4 P{1000 * self.s.pen_tare_s:.0f}']       # still in the air: ARM=1 tares there
        tripped, _, _, gr, g = self.guard(x, y, frm, min(self.s.feed_z, GUARD_FEED_MAX), 'above', hi=self.s.descend_g, arm=True,
                                          tag=DESCEND)
        if not tripped:
            return frm
        self.note(kind='descend', x=round(x, 3), y=round(y, 3), frm=round(frm, 4), stopped=round(gr, 4), grams=g)
        if gr - frm > self.s.surface_jump:
            raise PlotError(f'touch at {x:.2f}, {y:.2f}: the ground is {gr - frm:.1f} mm over where its touch was to '
                            f'start (an object? another sheet?): out of reach, stopped')
        return gr + self.s.approach

    def find_length(self, paths):
        '''The carried pen's length over the surface: touched where it draws nearest to known ground,
        twice (the first after a travel lands high). The sheet's first touch is its zero.'''
        x, y = nearest_known(paths, self.model)
        known = bool(self.model.pts)
        above = self.length_from or self.s.length_from      # a knife's own: its blade sits lower
        frm = self.model.predict(x, y)[0] + above if known else self.s.first_from + above - self.s.length_from + self.off
        # this pen's length unknown (a pick): over at the height it is (safe_z after its pick), its touch goes down
        # guarded (guarded_start): a G1 down to frm put a knife 2.5 mm longer 0.9 mm into a known sheet (12-09 sim)
        self.go(x, y, self.z if self.z is not None else self.s.safe_z)
        r1 = self.touch(x, y, frm)
        r = self.touch(x, y, r1 + self.s.approach)
        if abs(r - r1) > 2 * self.s.reject:
            r = st.median([r1, r, self.touch(x, y, max(r1, r) + self.s.approach)])
        if known:
            self.length = r - self.model.predict(x, y)[0]
        else:                       # the surface is in the first pen's frame
            self.length = 0.0
            self.model.add(x, y, r)
        self.lengths.append((self.tool, round(self.length, 4)))
        self.note(kind='length', x=round(x, 3), y=round(y, 3), r=round(r, 4), length=round(self.length, 4))

    def scout(self, x, y, down=False):
        '''Touch(es) at x, y; a touch far off the model is touched again, two that agree win.
        down: the stroke's pen-down, it starts from the touch (one tap: no dab lift).'''
        pred, near = self.model.predict(x, y)
        pred += self.length
        rs = []
        for _ in range(self.s.samples):
            rs.append(self.touch(x, y, (rs[-1] if rs else self.r(x, y)) + self.s.approach, dab=not down))
        r = rs[-1]
        if (self.s.verify_unknown and near >= 2 * self.s.spacing) or (
                near < 2 * self.s.spacing and abs(r - pred) > self.s.reject):
            r2 = self.touch(x, y, r + self.s.approach, dab=not down)
            if abs(r2 - r) > self.s.agree:
                r3 = self.touch(x, y, max(r, r2) + self.s.approach, dab=not down)
                r2 = st.median([r, r2, r3])
            r = r2
            self.note(kind='retouch', x=round(x, 3), y=round(y, 3), r=round(r, 4), pred=round(pred, 4))
        self.model.add(x, y, r - self.length)
        return r

    def stroke(self, pts):
        '''A stroke: [x, y] points, or [x, y, lift] (a knife's ramp: that much less deep). With boop on,
        a pen's goes in boop_piece pieces, each after a BOOP_CHECK (a lost link mid-stroke leaves the pen
        down, still). -> None, or what is left to draw when a boop stopped it (from boop_overlap back).'''
        s = self.s
        pts = [(p[0], p[1], p[2] if len(p) > 2 else 0.0) for p in pts]
        self.approach(pts)
        dense = densify(pts, s.seg)
        lines, zs, run = [], [], 0.0
        for k, (x, y, lift) in enumerate(dense):
            z = self.gz(self.r(x, y) - self.press + lift)
            zs.append(round(z, 4))
            if k == 0:      # down, and the pass's rest there (ink into the nib)
                lines.append(f'G1 Z{z:.3f} F{s.feed_z:.0f}{PRESS}' + (f'\nG4 P{self.dwell * 1000:.0f}' if self.dwell else ''))
                continue
            run += math.dist(dense[k - 1][:2], (x, y))
            feed = self.feed * self.slow[1] if self.slow and run > self.slow[0] else self.feed
            lines.append(f'G1 {self.at(x, y)} Z{z:.3f} F{feed:.0f}')
        ex, ey = pts[-1][:2]
        up = self.gz(self.r(ex, ey) + s.hop)
        lines.append(f'G1 Z{up:.3f} F{s.feed_z:.0f}')
        if not s.boop:
            self.send('\n'.join(lines))    # down, draw, up: one script (a lost link leaves the pen up)
        else:
            cut = pieces(len(lines) - 1, dense, 0 if self.knife else s.boop_piece)
            cut[-1] = (cut[-1][0], len(lines))      # the last piece lifts the pen
            for a, b in cut:
                try:
                    self.send('BOOP_CHECK\n' + '\n'.join(lines[a:b]))
                except PlotError as e:
                    if '[boop]' not in str(e):
                        raise
                    if a == 0:
                        self.note(kind='boop', at=[round(v, 3) for v in pts[0][:2]], before=True)
                        return pts
                    done = dense[a - 1]
                    self.xy = done[:2]
                    self.note(kind='boop', at=[round(v, 3) for v in done[:2]], z=zs[:a])
                    return back_along(dense, a - 1, s.boop_overlap)
        self.z, self.xy = up, (ex, ey)
        self.note(kind='stroke', pts=[[round(a, 3) for a in p[:2]] for p in pts], z=zs)
        return None

    def approach(self, pts):
        '''The touches a stroke needs ahead of it (scout_points), then over its start (queued).'''
        s = self.s
        spacing, skip = (2 * s.mesh_pitch, 1.5 * s.mesh_pitch) if self.meshed else (s.spacing, s.skip_near)
        targets = [] if self.no_scout else scout_points(pts, self.model, spacing, skip)
        for i, (x, y) in enumerate(targets):
            up = self.r(x, y) + s.hop
            if i == 0 or math.dist(targets[i - 1], (x, y)) > 2 * s.spacing:
                up = max(up, self.model.high() + self.length + s.hop + 0.2 + s.travel_clear)     # long travels: over the highest
            self.go(x, y, self.gz(up))
            self.scout(x, y, down=i == len(targets) - 1 and (x, y) == pts[0][:2])
        x0, y0 = pts[0][:2]
        if self.xy is None or math.dist(self.xy, (x0, y0)) > 1e-3:      # the pen-down untouched
            up = self.r(x0, y0) + s.hop
            if self.xy is None or math.dist(self.xy, (x0, y0)) > 2 * s.spacing:
                up = max(up, self.model.high() + self.length + s.hop + 0.2 + s.travel_clear)
            self.go(x0, y0, self.gz(up))

    def guard(self, x, y, r, feed, mode, lo=None, hi=None, then=None, arm=False, tag='', sustain=None):
        '''GUARDED_MOVE (ext) of the tip to x, y at r (over the mesh): LIT stops it out of its band.
        Its target and answer are the toolhead's (no mesh, no offsets). then: r to go up to after it, in
        the same script (no dot while its answer is read). arm: LIT tared first (ARM=1, still in the air); tag: a
        comment on its line (DESCEND: a touch's way down, not a cut). sustain: ms out of the band before it stops
        (LIT's own count; the result is where it stopped). -> (tripped, x, y, r, grams).'''
        tx, ty = x - self.dxy[0], y - self.dxy[1]
        args = ''.join(f' {k}={v:g}' for k, v in (('LO', lo), ('HI', hi), ('SUSTAIN', sustain)) if v is not None)
        lift = '' if then is None else f'\nG1 Z{self.gz(then):.3f} F{self.s.feed_z:.0f}'
        self.send(f'GUARDED_MOVE X={tx:.4f} Y={ty:.4f} Z={r + self.mesh.z(tx, ty):.4f} F={feed:g} MODE={mode}{args}'
                  f'{" ARM=1" if arm else ""}{tag}{lift}')
        g = self.p.guard()
        gr = g['z'] - self.mesh.z(g['x'], g['y'])
        at = (g['x'] + self.dxy[0], g['y'] + self.dxy[1])
        self.z, self.xy = self.gz(gr if then is None else then), at
        return g['tripped'], at[0], at[1], gr, g.get('grams')

    def ride(self, pts):
        '''A knife's cut by force (step['force'], knife.plan_force: [x, y, dig fraction, arc]). Tared in
        the air over its start; the dig (MODE=above at dig_g) goes down the lead or ramp as its fraction
        goes 1 -> 0, to dig_max under the touches at most; then guarded moves of seg mm or less along the
        touched surface (MODE=band; above only in a swivel arc), the press nudged toward ride_g by the
        stiffness the dig read. Out of band: over it shallower by nudge, under it (rode out) dig again.
        A point's 5th value (default 1) weighs the forces of the stretch ending there (dig, anchor, band, ride_g):
        2026-11-25, Kapton over etched copper: 20 g over the board scraped the copper under the cut, so the
        copper is cut lighter. Each weight keeps its own press; a weight met first starts from the press changed
        by the grams' change over the stiffness (f['stiff'], else the dig's) and by f['step'] (the copper's height
        under the Kapton): Z raised before the copper, the blade kept in the tape over its edge, not after a trip.'''
        f, s = self.force, self.s
        lo, hi = f['band']
        pen = f.get('pen', False)       # a pen (pen_force): no lead, no swivel; down to dig_g at its start
        base = [(p[0], p[1], p[2] if len(p) > 2 and not pen else 0.0, p[3] if len(p) > 3 and not pen else 0.0,
                 p[4] if len(p) > 4 else 1.0) for p in pts]
        path = densify([q[:4] for q in base], f['seg'])
        ws = [base[0][4]]               # held at each stretch's own weight (densify would blend them)
        for a, b in zip(base, base[1:]):
            ws += [b[4]] * max(1, math.ceil(math.dist(a[:2], b[:2]) / f['seg']))
        path = [(*q, w) for q, w in zip(path, ws)]
        self.approach([(x, y, 0.0) for x, y, *_ in path])
        x0, y0 = path[0][:2]
        r0 = self.r(x0, y0)
        try:
            tare = 1000 * f.get('tare_s', 0.8)
            fresh = self.tared_at is not None and time.monotonic() - self.tared_at < f.get('tare_every', 0.0)
            down = f'G1 Z{self.gz(r0 + f.get("start", 0.05)):.3f} F{s.feed_z:.0f}'
            self.send(('BOOP_CHECK\n' if s.boop else '') + (down if fresh else
                      f'G1 Z{self.gz(r0 + 0.5):.3f} F{s.feed_z:.0f}\nG4 P{tare:.0f}\nLIT_TARE\nG4 P{min(300, tare / 2):.0f}\n{down}'))
            if not fresh:
                self.tared_at = time.monotonic()
        except PlotError as e:
            if '[boop]' not in str(e):
                raise
            self.note(kind='boop', at=[round(x0, 3), round(y0, 3)], before=True)
            return pts
        self.xy = (x0, y0)
        # anchored first (half the dig force, straight down): a blade swivels only drawn in the stuff; turned at the
        # touch it starts off its line and the cut's two ends miss each other (2026-11-21, the stethoscope)
        anchor_g = f['dig_g'] if pen else max(2.0, f.get('anchor', 0.5) * f['dig_g'] * path[0][4])
        tripped, _, _, tr, g = self.guard(x0, y0, r0 - f['dig_max'], f['dig_feed'], 'above', hi=anchor_g)
        anchor = (r0 - tr if pen else max(0.0, r0 - tr)) if tripped else (f['dig_max'] if pen else 0.0)
        self.note(kind='anchor', at=[round(x0, 3), round(y0, 3)], tripped=tripped, press=round(anchor, 3), grams=g)
        dig_end = next((k for k, p in enumerate(path) if p[2] <= 1e-9), len(path) - 1)
        i, first, digging, press, stiff = 1, True, True, f['dig_max'], f['stiff']     # stiff: the dig's, for the log
        if pen:                         # at dig_g already (or as deep as it may go): ink in, then along
            first, digging, press = False, False, anchor
            if tripped:
                self.anchors.append((self.call, x0, y0, anchor))
            if self.dwell:
                self.send(f'G4 P{self.dwell * 1000:.0f}')
        n = {'digs': 0, 'redigs': 0, 'eases': 0, 'shifts': 0, 'grams': []}
        w_now, presses = path[0][4], {}
        while i < len(path):
            j = ride_chunk(path, i, self.xy, f['seg'], dig_end if digging and first else None)
            x, y, frac, _, w = path[j]
            arc = max(p[3] for p in path[i:j + 1])           # a move through a swivel: no low end
            lo, hi = f['band'][0] * w, f['band'][1] * w
            if w != w_now:                                  # onto another weight: its own press (a dig sets its own)
                if not digging:
                    presses[w_now] = press
                    k = f['stiff'] or stiff or 60.0
                    # f['step']: how much higher the lighter stuff sits (copper under the Kapton): up by it too
                    lift = f.get('step', 0.0) * ((w < 1.0) - (w_now < 1.0))
                    press = presses.get(w, press + f['ride_g'] * (w - w_now) / k - lift)
                    press = max(-f.get('ride_above', 0.0), min(f['dig_max'], press))
                    # set here, where the stretch starts (a move ramps its Z over up to seg mm): up before the
                    # copper, down before the board
                    tripped, tx, ty, tr, g = self.guard(*self.xy, self.r(*self.xy) - press, f['dig_feed'], 'above', hi=hi)
                    if tripped:
                        press = self.r(tx, ty) - tr
                    n['shifts'] += 1
                w_now = w
            if digging:
                d = max(anchor, f['dig_max'] * (1 - frac)) if first else f['dig_max']
                tripped, tx, ty, tr, g = self.guard(x, y, self.r(x, y) - d, f['dig_feed'], 'above', hi=f['dig_g'] * w)
                if not tripped and not first:               # dug again to dig_max, never reached dig_g
                    n['redigs'] += 1
                    if n['redigs'] > f['redig_max']:
                        self.note(kind='ride_left', at=[round(tx, 3), round(ty, 3)], redigs=n['redigs'])
                        break
                    i = j + 1
                    continue
                if tripped or j >= dig_end:
                    press = self.r(tx, ty) - tr if tripped else d
                    if tripped and not f['stiff'] and g:
                        stiff = max(5.0, g / max(press, 0.02))
                    digging, first = False, False
                    n['digs'] += 1
                    self.note(kind='dig', at=[round(tx, 3), round(ty, 3)], tripped=tripped, press=round(press, 3),
                              grams=g, stiff=None if stiff is None else round(stiff, 1))
                # a pen digs straight down at its start: tripped there, the band's first move would go nowhere
                i = j + 1 if not tripped or pen and math.dist((tx, ty), path[j][:2]) < 1e-3 else j
                continue
            tripped, tx, ty, tr, g = self.guard(x, y, self.r(x, y) - press, f['ride_feed'], 'above' if arc > 0.5 else 'band',
                                                lo=None if arc > 0.5 else lo, hi=hi)
            if g is not None:
                n['grams'].append(round(g, 1))
            if not tripped:
                if g is not None and arc <= 0.5:          # toward ride_g, by the stiffness read now
                    k = f['stiff'] or max(5.0, g / max(press + f.get('ride_above', 0.0), 0.02))
                    press += max(-f['nudge'], min(f['nudge'], 0.7 * (f['ride_g'] * w - g) / k))
                    press = max(-f.get('ride_above', 0.0), min(f['dig_max'], press))
                i = j + 1
            elif g is not None and g >= 0.8 * hi:          # too hard: shallower, the same target again
                if press <= -f.get('ride_above', 0.0):
                    self.note(kind='ride_stuck', at=[round(tx, 3), round(ty, 3)], grams=g)
                    break
                ease = max(f['nudge'], 0.03)               # a safety: eases even when the press is held (nudge 0)
                press = max(-f.get('ride_above', 0.0), press - ease)
                n['eases'] += 1
                self.send(f'G1 Z{self.gz(tr + ease):.3f} F60')
            else:                                           # rode out: dig again from here
                n['redigs'] += 1
                if n['redigs'] > f['redig_max']:
                    self.note(kind='ride_left', at=[round(tx, 3), round(ty, 3)], redigs=n['redigs'])
                    break
                digging = True
        ex, ey = self.xy
        up = self.gz(self.r(ex, ey) + max(s.hop, 1.0))
        self.send(f'G1 Z{up:.3f} F{s.feed_z:.0f}')
        self.z = up
        gs = n.pop('grams')
        self.note(kind='ride', pts=[[round(a, 3) for a in p[:2]] for p in pts], press=round(press, 3),
                  g=[min(gs), st.median(gs), max(gs)] if gs else None, **n)

    def pen_force_stroke(self, pts):
        '''A pen by force: near an earlier touch by force (pen_anchor_near), a plain stroke at the press it found;
        else a ride (its touch down kept for the next).'''
        near, (x0, y0) = self.s.pen_anchor_near, pts[0][:2]
        best = min(((math.dist((x, y), (x0, y0)), press) for call, x, y, press in self.anchors if call == self.call),
                   default=None)
        if best is None or best[0] > near:
            return self.ride(pts)
        keep, self.press = self.press, best[1]
        try:
            return self.stroke(pts)
        finally:
            self.press = keep

    def keeps(self):
        '''The tool stays on (keep_tool; a knife with keep_knife).'''
        return self.s.keep_tool or (self.s.keep_knife and self.knife)

    def cut(self, pts):
        '''A knife's stroke. A jam (Klipper shut down by LIT past knife_crash_g) is recovered (recover()) and
        the stroke left for this pass (its path is the axis's for its way round: it can't simply be cut
        backwards); the next passes cut it again. More than jam_max jams in a run: PlotError.'''
        try:
            return self.ride(pts) if self.force else self.stroke(pts)
        except PlotError as e:
            why = self.jammed(e)
            if why is None:
                raise
            self.jams += 1
            self.note(kind='jam', n=self.jams, at=[round(v, 3) for v in pts[0][:2]], why=why[:200])
            if self.jams > self.s.jam_max:
                raise PlotError(f'{self.jams} jams (jam_max {self.s.jam_max}): stopped, the knife still on. {why}') from e
            self.recover()

    def jammed(self, e):
        '''Why Klipper shut down if a knife jam did it (LIT's crash watch), else None.'''
        reason = self.p.shutdown_reason() if hasattr(self.p, 'shutdown_reason') else None
        return reason if reason and reason.startswith('LIT:') else None

    def recover(self):
        '''After a jam: Klipper restarted, the blade lifted out (Z homes up first), LIT tared in the air (it
        tared under the jam's load at the restart: the first full homing would trip again), homed, the pen
        tip as the probe again. The knife stays on; the sheet's model holds (nothing on the bed moved).'''
        self.ui('home')
        self.p.firmware_restart()
        for script in ('G28 Z', 'LIT_TARE', 'G28', 'LIT_TARE', start_script(self.prior), 'LRT_PROBE_TIP TIP=pen'):
            self.send(script)
        if self.lit_log:
            self.send(f'LIT_LOG START=1 NAME={self.lit_log}-r{self.jams}')
        self.z, self.xy = None, None
        self.note(kind='recovered', n=self.jams)
        self.ui('draw')

    def pick(self, step):
        '''A tool change: up to safe_z, the tool's macro (T4: DOCK T=45), the pen as the probe, the
        prior mesh again (DOCK clears it); the pen's length is touched before it draws.'''
        self.up_safe()
        self.ui('pick')
        try:
            # the XY measure after the pickup re-references the pen: no homing after it (DOCK HOME=0;
            # every second pickup still homes, the dock's own rule). Saves ~12 s a pick (2026-11-19)
            self.send(step['call'] + (' HOME=0' if self.strip else ''))
        except PlotError as e:          # a tag that can't be read: the rack knows the pen
            if not re.search(r'\b(tag|RFID|PN532)\b', str(e), re.I) or self.carried() != step.get('holder'):
                raise
            self.note(kind='tag', error=str(e)[:200])
        self.send('LRT_PROBE_TIP TIP=pen')
        self.ink_key = self.ink_of(step) if step.get('pump') else None
        if step.get('pump'):            # a valve pen (Posca): paint down to the tip first
            self.ui('prime')
            self.pump(step)
        if self.s.prime and step.get('inks', True) and step.get('purge'):
            self.purge_due = step       # on the purge box, once the pen is measured (Live.ready)
        elif self.s.prime and step.get('inks', True):   # a knife: no ink (PRIME_PEN clears the mesh, loaded after)
            self.ui('prime')
            self.send('PRIME_PEN')
            self.note(kind='prime', holder=step.get('holder'))
        if self.prior:
            self.send(f'BED_MESH_PROFILE LOAD={self.prior}')
        self.picked = True
        self.call, self.length, self.z, self.xy = step['call'], None, None, None
        self.holder = step.get('holder')
        self.dxy = (0.0, 0.0)
        self.sense()
        self.note(kind='pick', call=step['call'], holder=step.get('holder'))
        if step.get('inks', True) is False:     # a knife: where it cuts against the pens, as measured
            self.dxy = self.knife_dxy(step)     # (tools.toml, else its tag): the strip would dull it
            self.note(kind='xy', holder=step.get('holder'), d=self.dxy, given=True)
        elif self.strip:
            self.ui('xy')
            self.measure_xy(step)

    def pump(self, step):
        '''A valve pen (Posca): pushed `pump` mm past its touch (1.0 at most: 120 g on a PC-1MR, the crash
        watch is 150), `pumps` times, at the start of its holder's second PRIME_PEN row (klipper/prime.cfg:
        x0 79.5, band 13.5, y0 153, row 8.5), where its primes go anyway.'''
        h = step.get('holder') or 41
        ink = self.ink.get(self.ink_key) if self.ink_key else None
        k = (ink or {}).get('pumps', 0) % 5         # a fresh spot each time: dried paint piles up (a blob)
        x, y = 79.5 - 13.5 * (h - 41) - 2.0 - 1.2 * k, 153.0 + 8.5 + 3.75
        depth, n = min(1.0, float(step['pump'])), int(step.get('pumps') or 5)
        fz = f'F{self.s.feed_z:.0f}'
        z = self.p.probe(pre=f'G90\nG1 Z{self.s.safe_z:.3f} {fz}\nG1 X{x:.2f} Y{y:.2f} F{self.s.feed_travel:.0f}\n'
                             f'G1 Z{self.s.safe_z - 2:.3f} {fz}')
        self.touches += 1
        d, g = 0.0, None
        while d < depth - 1e-6:         # the first push in steps, reading the force
            d = round(min(depth, d + 0.1), 3)
            self.p.run(f'G1 Z{z - d:.3f} F120{PRESS}\nM400')
            g = self.grams()
            if g is not None and g > self.s.pump_g:
                break
        down = '\n'.join(f'G1 Z{z + 0.5:.3f} {fz}\nG1 Z{z - d:.3f} F120{PRESS}\nG4 P300' for _ in range(n - 1))
        self.p.run(f'G4 P300\n{down}\nG1 Z{z + 0.5:.3f} {fz}\nG1 Z{self.s.safe_z:.3f} {fz}\nM400')
        self.z, self.xy = self.s.safe_z, None
        ink = self.ink.get(self.ink_key) if self.ink_key else None
        if ink is not None:
            ink['since'], ink['pumps'] = 0.0, ink.get('pumps', 0) + 1
            self.save_ink()
        self.note(kind='pump', holder=h, x=x, y=y, z=z, depth=d, g=g, pumps=n, ink=self.ink_key)

    def felt(self, x, y, r, lift):
        '''The tip pressed `verify` past its touch at r: does the ground push back (LIT >= verify_g more)? A trip in
        the air (the cable's drift) reads ~0.1 g more. Leaves the tip at r + lift. -> True, False, None (no LIT).'''
        read = getattr(self.p, 'lit_grams', None)
        if read is None:
            return None
        z, wait = self.gz(r), f'M400\nG4 P{self.s.verify_ms}'
        self.p.run(f'G90\nG1 Z{z:.3f} F{self.s.feed_z:.0f}\n{wait}')
        g0 = read()
        self.p.run(f'G1 Z{z - self.s.verify:.3f} F60{PRESS}\n{wait}')
        g1 = read()
        self.p.run(f'G1 Z{z + lift:.3f} F{self.s.feed_z:.0f}')
        self.z = z + lift
        self.felts += 1
        if g0 is None or g1 is None:
            return None
        self.note(kind='felt', x=round(x, 3), y=round(y, 3), r=round(r, 4), g=[round(g0, 2), round(g1, 2)])
        return g1 - g0 >= self.s.verify_g

    def feel_down(self, x, y, r):
        '''From r (in the air, known) down feel_step at a time, LIT read after each, re-tared every mm (its drift in
        Z ~1.2 g/mm): the first step that jumps verify_g has met the ground. -> r just over it (the step before).'''
        read = self.p.lit_grams
        wait = f'M400\nG4 P{self.s.verify_ms}'
        self.p.run(f'G90\nG1 Z{self.gz(r):.3f} F{self.s.feed_z:.0f}\n{wait}\nLIT_TARE\nG4 P300')
        prev, tared, start = read(), r, r
        while start - r < self.s.feel_max:
            r -= self.s.feel_step
            self.p.run(f'G1 Z{self.gz(r):.3f} F60{PRESS}\n{wait}')
            g = read()
            if g is not None and prev is not None and g - prev >= self.s.verify_g:
                self.note(kind='feel', x=round(x, 3), y=round(y, 3), frm=round(start, 3), r=round(r, 4),
                          g=[round(prev, 2), round(g, 2)])
                r += self.s.feel_step
                self.p.run(f'G1 Z{self.gz(r):.3f} F{self.s.feed_z:.0f}')
                self.z = self.gz(r)
                return r
            prev = g
            if tared - r >= 1.0 - 1e-9:
                self.p.run('LIT_TARE\nG4 P300')
                prev, tared = read(), r
        self.z = self.gz(r)
        raise PlotError(f'touch at {x:.2f}, {y:.2f}: felt nothing {self.s.feel_max} mm down from {start:.3f}')

    def grams(self):
        '''LIT's force now (from its tare at the last touch), None: not known (no LIT, the sim).'''
        try:
            return (self.p.query('limn')['limn'].get('lit') or {}).get('grams')
        except Exception:
            return None

    def knife_dxy(self, step):
        '''Where a knife cuts against the pens (its tip from where it is sent): its step's (tools.toml), else its
        tag's, read at the pick. The tag holds the opposite (_APPLY_OFFSETS' G-code offset: a file gets it from
        Klipper; live zeroes that offset and moves by this itself). 2026-11-29: knife-60 in 44, +1.25 / +0.97.'''
        given = tuple(step.get('dxy') or (0.0, 0.0))
        if any(given):
            return given
        try:
            tag = (self.p.query('limn')['limn'].get('tools') or {}).get(str(step.get('holder'))) or {}
            return -float(tag.get('dx') or 0.0), -float(tag.get('dy') or 0.0)
        except Exception:
            return given

    def ink_of(self, step):
        '''The carried pen's key in ink.json: its tag's uid (the physical pen), else holder and pen.'''
        uid = None
        try:
            uid = (self.p.query('limn')['limn'].get('tools') or {}).get(str(step.get('holder')), {}).get('uid')
        except Exception:
            pass
        key = uid or f"{step.get('holder')}:{step.get('pen')}"
        if self.ink_path and not self.ink and self.ink_path.exists():
            try:
                self.ink = json.loads(self.ink_path.read_text())
            except ValueError:
                self.ink = {}
        self.ink.setdefault(key, {'pen': step.get('pen'), 'since': 0.0, 'mm': 0.0, 'pumps': 0})
        return key

    def drew(self, step, mm):
        '''A stroke of `mm` drawn: ink used; a valve pen pumped again after `pump_every` mm.'''
        ink = self.ink.get(self.ink_key) if self.ink_key else None
        if ink is None:
            return
        ink['since'] += mm
        ink['mm'] += mm
        if step.get('pump_every') and ink['since'] >= step['pump_every']:
            self.ui('prime')
            self.pump(step)
            self.ui('draw')

    def save_ink(self):
        if self.ink_path and self.ink:
            self.ink_path.write_text(json.dumps({k: {**v, 'since': round(v['since'], 1), 'mm': round(v['mm'], 1)}
                                                 for k, v in self.ink.items()}, indent=1) + '\n')

    def ready(self, paths):
        '''Before drawing `paths`: a purge due (the pen just picked), the pen's length when not known.'''
        if self.purge_due is not None:
            step, self.purge_due = self.purge_due, None
            self.purge(step)
        if self.length is None:
            self.find_length(paths)
        if self.s.mesh_pitch and not self.meshed:
            self.mesh_first(paths)

    def mesh_first(self, paths):
        '''Mesh first: touches on a mesh_pitch grid over what the run still draws (`paths`, the step's
        rest, and the later steps'), each grid point near ink, in rows back and forth; once, then
        strokes ride it (approach). Grid points with a touch within pitch / 2 are known already. A point
        with ink within half a pitch moves onto the nearest ink: its touch leaves a dot, and there the dot is
        under what is drawn anyway (run 5: dots in a clad's gaps etched as islands and bridges).'''
        p = self.s.mesh_pitch
        later = [q for st_ in self.steps[self.op + 1:] for q in st_.get('paths') or []]
        pts = np.vstack([np.asarray(densify([tuple(q[:2]) for q in path], 0.5)) for path in list(paths) + later])
        x0, y0 = pts.min(axis=0)
        x1, y1 = pts.max(axis=0)
        nx, ny = max(1, math.ceil((x1 - x0) / p)), max(1, math.ceil((y1 - y0) / p))
        xs, ys = np.linspace(x0, x1, nx + 1), np.linspace(y0, y1, ny + 1)
        by_force = self.s.mesh_force_g > 0 and not self.knife
        # by force: this run's touches in the box (the pen's length) are dropped after: a touch reads the surface,
        # the force points it pressed, and the mix would bump the model there. They guide the guesses until then.
        drop = [q for q in self.model.pts if q not in self.sheet_pts
                if x0 - p / 2 <= q[0] <= x1 + p / 2 and y0 - p / 2 <= q[1] <= y1 + p / 2] if by_force else []
        kept = Model(self.model.spacing, pts=[q for q in self.model.pts if q not in drop])
        grid = []
        for i, x in enumerate(xs):
            for y in (ys if i % 2 == 0 else ys[::-1]):
                d = np.hypot(pts[:, 0] - x, pts[:, 1] - y)
                j = int(d.argmin())
                tx, ty = (float(pts[j, 0]), float(pts[j, 1])) if d[j] <= p / 2 else (float(x), float(y))
                near_ink = self.s.mesh_fill or d[j] <= 0.75 * p
                if (near_ink and kept.predict(tx, ty)[1] > p / 2
                        and all(math.dist(g, (tx, ty)) > p / 2 for g in grid)):
                    grid.append((tx, ty))
        self.ui('xy')
        self.note(kind='mesh', pitch=p, points=len(grid), force=self.s.mesh_force_g if by_force else None)
        last = None                     # (x, y, r) of the last touch
        for k, (x, y) in enumerate(grid):
            if self.stop:               # a stop or a pause from the UI: not after the whole grid
                raise Stopped('stopped')
            if self.want_pause:
                self.want_pause = False
                self.wait('paused')
            guess = self.r(x, y)
            top = guess if last is None else max(guess, last[2] + self.s.mesh_slope * math.dist(last[:2], (x, y)))
            up = top + self.s.mesh_hop
            if last is None or math.dist(last[:2], (x, y)) > 2 * p:
                up = max(up, self.model.high() + self.length + self.s.mesh_hop + self.s.travel_clear)
            self.go(x, y, self.gz(up))
            r = self.mesh_force_touch(x, y, top, kept) if by_force else self.mesh_touch(x, y, top + self.s.approach)
            last = (x, y, r)
        if drop:
            self.model.pts = [q for q in self.model.pts if q not in drop]
            self.model._plane = None
            self.note(kind='mesh_drop', pts=[[round(v, 3) for v in q] for q in drop])
        self.meshed = True
        self.ui('draw')

    def mesh_force_touch(self, x, y, top, known=None):
        '''A mesh point by force (mesh_force_g): still and tared approach over the guess `top`, then one guarded
        move down to mesh_force_max under it, stopped at the grams, back up to the tare height in the same
        script. Far off what its neighbours say (`known`, a Model of force points: added to): once more, the
        second counts. Never reached: touched (PROBE) from there instead. -> r (pressed to the grams)'''
        s, g = self.s, self.s.mesh_force_g
        frm = top + s.approach
        tare = 1000 * s.pen_tare_s
        known = known if known is not None else self.model
        pred, near = known.predict(x, y)
        r = None
        for k in range(2):
            self.send(f'G1 Z{self.gz(frm):.3f} F{s.feed_z:.0f}\nG4 P{tare:.0f}\nLIT_TARE\nG4 P{min(300, tare / 2):.0f}')
            tripped, _, _, tr, grams = self.guard(x, y, top - s.mesh_force_max, s.pen_dig_feed, 'above', hi=g, then=frm,
                                                  sustain=s.mesh_force_sustain)
            self.touches += 1
            if not tripped:
                self.note(kind='mesh_miss', x=round(x, 3), y=round(y, 3), frm=round(frm, 4), to=round(tr, 4))
                return self.mesh_touch(x, y, tr + s.approach)
            r = tr + s.pen_dig_feed / 60 * s.mesh_force_sustain / 1000     # where it crossed g, not where it stopped
            self.note(kind='mesh_force', x=round(x, 3), y=round(y, 3), r=round(r, 4), grams=grams,
                      pred=None if near > 1.5 * s.mesh_pitch else round(pred + self.length, 4))
            if k or near > 1.5 * s.mesh_pitch or abs(r - (pred + self.length)) <= 3 * s.reject:
                break
        self.model.add(x, y, r - self.length)
        if known is not self.model:
            known.add(x, y, r - self.length)
        return r

    def mesh_touch(self, x, y, frm, tries=5):
        '''A mesh point: a touch from `frm`, then again from just over the last (0.15: a real touch
        repeats, one in the air lands lower next time) until two in a row agree; their mean, into the
        model (2026-11-24: 2.82, 1.36, 0.80 took the median 1.36, its neighbours 0.8). No verify press: the
        point isn't in the model yet, so each touch was off it and pressed 0.1 further (24-27 g), the next one
        landed in that dent; 2026-12-10, vacuum bed: 5 touches a point, each 0.08-0.24 lower, never agreeing.
        Agreeing touches vouch for the ground (one in the air lands high, the next lower). -> r'''
        rs = [self.touch(x, y, frm, verify=False)]
        while len(rs) < tries:
            rs.append(self.touch(x, y, rs[-1] + 0.15, verify=False))
            if abs(rs[-1] - rs[-2]) <= self.s.agree:
                break
        r = (rs[-1] + rs[-2]) / 2 if abs(rs[-1] - rs[-2]) <= self.s.agree else min(rs[-2:])
        if len(rs) > 2:
            self.note(kind='retouch', x=round(x, 3), y=round(y, 3), r=round(r, 4), rs=[round(v, 4) for v in rs])
        self.model.add(x, y, r - self.length)
        return r

    def dry_wait(self, sec, step=None):
        '''The last pass's ink drying (a PCB's coats, Pcb.dry) for `sec` s, said as the 'dry' phase; the
        pen kept wet meanwhile: redab_lines on the step's purge box every dry_dab s (an idle nib dries in
        the air). A stop or a pause cuts it short.'''
        if sec <= 0:
            return
        self.note(kind='dry', s=round(sec, 1))
        self.ui('dry')
        dab = step if step and self.s.prime and self.s.dry_dab and step.get('purge') else None
        since = 0.0
        try:
            while sec > 0 and not self.want_pause:
                if self.stop:
                    raise Stopped('stopped')
                self.dry_left = sec
                if dab and since >= self.s.dry_dab:
                    t = time.monotonic()
                    self.purge(dab, self.s.redab_lines)
                    sec, since = sec - (time.monotonic() - t), 0.0
                    continue
                self.sleep(min(1.0, sec))
                sec, since = sec - 1.0, since + 1.0
        finally:
            self.dry_left = None

    def purge(self, step, lines=None):
        '''The pen primed on the job's purge box (a scrap board, run 3 2026-11-24): purge_lines (or
        `lines`) straight lines along its long side, at the step's press and feed, each purge further on
        (sheet.json's `purged`): across the box, then the next stretch along it (2026-11-24: one 12 mm
        stretch, purged over 5 times, scraped instead of priming), round again when the box is full.'''
        x0, y0, x1, y1 = step['purge']
        x0, x1, y0, y1 = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
        along_x = x1 - x0 >= y1 - y0
        (a0, a1), (b0, b1) = ((x0, x1), (y0, y1)) if along_x else ((y0, y1), (x0, x1))
        n = max(1, int((b1 - b0 - 1) / self.s.purge_gap))
        ln = min(self.s.purge_len, a1 - a0 - 1)
        m = max(1, int((a1 - a0 - 1) // (ln + 1)))     # stretches along the box, 1 mm apart
        out = []
        if self.s.purge_loops > 0:
            out = self.purge_circles(x0, y0, x1, y1, max(1, (lines or self.s.purge_lines) // 4))
        for k in range(0 if out else lines or self.s.purge_lines):
            slot = self.purged % (n * m)
            b = b0 + 0.5 + (slot % n) * self.s.purge_gap
            s0 = a0 + 0.5 + (slot // n) * (ln + 1)
            a = (s0, s0 + ln)[::1 - 2 * (k % 2)]
            out.append([(a[0], b), (a[1], b)] if along_x else [(b, a[0]), (b, a[1])])
            self.purged += 1
        phase = self.phase
        self.ui('prime')
        if self.length is None:
            self.find_length(out)
        if lines is None and step.get('paper'):
            self.paper_prime(step)
        for pts in out:
            if self.force:              # a pen by force: touched down by force there first (an air touch purged
                x, y = pts[0][:2]       # 0.2-0.9 mm over the box in runs 9-12), the purge plain at that press
                if not any(c == self.call and math.dist((ax, ay), (x, y)) <= self.s.pen_anchor_near
                           for c, ax, ay, _ in self.anchors):
                    self.ride([(x, y), (x, y)])
                self.pen_force_stroke(pts)
            else:
                self.stroke(pts)
        self.since_dab = 0.0
        self.wet(step)
        self.note(kind='prime', holder=step.get('holder'), purge=[round(v, 2) for v in (x0, y0, x1, y1)],
                  lines=len(out))
        if phase:
            self.ui(phase)

    def paper_prime(self, step):
        '''A dry nib wicked awake on paper before a full purge's copper circles shed the excess (run 8: a
        purge on paper alone flooded the board's gaps): an ∞ of paper_loops loops on the job's paper box,
        each in the next slot (self.papered); paper_first of them after a pick (user: prime a lot at the
        start). The paper lies a clad's thickness under the copper the touches know: three touches across
        each ∞ into the model, then a pen by force rides it (held at the grams), not scouted.'''
        x0, y0, x1, y1 = step['paper']
        x0, x1, y0, y1 = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
        w = min(self.s.paper_w, x1 - x0 - 1)
        h = w / 2                       # Gerono's eight: as tall as half its width
        cols, rows = max(1, int((x1 - x0 - 1) // (w + 1))), max(1, int((y1 - y0 - 1) // (h + 1)))
        count = self.s.paper_first if self.paper_call != self.call else 1
        self.paper_call = self.call
        k, a = self.s.paper_loops, w / 2
        for _ in range(count):
            slot = self.papered % (cols * rows)
            cx, cy = x0 + 0.5 + w / 2 + (slot % cols) * (w + 1), y0 + 0.5 + h / 2 + (slot // cols) * (h + 1)
            pts = [(round(cx + a * math.cos(t), 4), round(cy + a * math.sin(t) * math.cos(t), 4))
                   for t in np.linspace(0, 2 * math.pi * k, 48 * k + 1)]
            self.papered += 1
            for x, y in ((cx + a, cy), (cx, cy), (cx - a, cy)):    # its ends and middle, where not known yet
                if self.model.predict(x, y)[1] > 3.0:
                    # there first, over the highest touch: touch() only goes down where the head is
                    # (run 15: from the copper box straight down to the paper's height, 153 g)
                    up = max(self.r(x, y), self.model.high() + self.length) + self.s.hop + 0.2 + self.s.travel_clear
                    self.go(x, y, self.gz(up))
                    r = self.touch(x, y, self.r(x, y) + self.s.approach)
                    self.model.add(x, y, r - self.length)
            self.no_scout = True
            try:
                self.ride(pts) if self.force else self.stroke(pts)
            finally:
                self.no_scout = False
            self.note(kind='paper', at=[round(cx, 2), round(cy, 2)], loops=k)

    def purge_circles(self, x0, y0, x1, y1, count):
        '''count purges of purge_loops circles (purge_r) on a grid over the box, each further on (self.purged).'''
        r, loops = self.s.purge_r, self.s.purge_loops
        pitch = 2 * r + 0.8
        cols, rows = max(1, int((x1 - x0 - 1) // pitch)), max(1, int((y1 - y0 - 1) // pitch))
        out = []
        for _ in range(count):
            slot = self.purged % (cols * rows)
            cx, cy = x0 + 0.5 + r + (slot % cols) * pitch, y0 + 0.5 + r + (slot // cols) * pitch
            ring = [(cx + r * math.cos(a), cy + r * math.sin(a)) for a in np.linspace(0, 2 * math.pi * loops, 24 * loops + 1)]
            k = self.s.purge_eights     # Gerono's eight: from the circles' start (cx + r, cy), crossing at the centre
            eight = [(cx + r * math.cos(a), cy + r * math.sin(a) * math.cos(a))
                     for a in np.linspace(0, 2 * math.pi * k, 32 * k + 1)[1:]] if k else []
            out.append([(round(x, 4), round(y, 4)) for x, y in ring + eight])
            self.purged += 1
        return out

    def get_pen(self, i, step, first):
        '''The step's pen on the head; first: nothing of the step is drawn yet. The holder can be
        changed while this waits for a hand (Run.set_holder): it then goes by the new one.'''
        while True:
            was = step.get('holder'), step.get('swap')
            if step.get('swap') and first and i not in self.swapped:
                self.do_swap(i, step)
            elif step.get('call') and step['call'] != self.call:
                self.load_holder(step)
            if was == (step.get('holder'), step.get('swap')):
                break
        if step.get('call') and step['call'] != self.call:
            self.pick(step)

    def do_step(self, i, starts, pauses):
        step = self.steps[i]
        if step.get('pause') is not None:           # programmed: the pen home, the paper free for hands
            if self.done == starts[i]:
                self.away()
                self.wait(step['pause'] or 'paused')
            return
        paths = step['paths'][max(0, self.done - starts[i]):]
        if not paths:
            return
        prev, fresh = self.tool, self.done == starts[i]
        self.tool = step.get('tool')
        if fresh and step.get('dry') and self.pass_end is not None:
            self.dry_wait(step['dry'] - (time.monotonic() - self.pass_end), step)
        self.get_pen(i, step, fresh)
        self.knife = step.get('inks', True) is False
        self.press = self.s.press if step.get('press') is None else step['press']
        if not self.knife:
            self.press += self.s.squish
        self.length_from = step.get('length_from')
        self.feed = step.get('feed') or self.s.feed
        # a knife cutting by force; a pen too with pen_ride_g (ride)
        g = None if self.knife else step.get('ride_g') or self.s.pen_ride_g
        if g and self.force and self.force.get('ride_g') != g:
            self.anchors = []           # another force: an anchor's press was found at the old one
        self.force = step.get('force') if self.knife else pen_force(self.s, self.feed, g) if g else None
        self.dwell = 0.0 if self.knife else step.get('dwell') or 0.0
        slow = step.get('slow') or 1.0
        self.slow = (step['slow_after'], slow) if step.get('slow_after') and slow < 1 and not self.knife else None
        dab = self.s.prime and not self.knife and step.get('purge')
        if dab and fresh and prev not in (None, self.tool) and self.purge_due is None:
            self.purge_due = step       # the same pen's next pass: primed again (a dry nib scratches old ink)
        self.ui('draw')
        self.ready(paths)
        for n, pts in enumerate(paths):
            if self.stop:
                raise Stopped('stopped')
            if self.want_pause:
                self.want_pause = False
                self.wait('paused')
                self.get_pen(i, step, False)
                self.ready(paths[n:])
            mm = sum(math.dist(a[:2], b[:2]) for a, b in zip(pts, pts[1:]))     # before: stroke() takes points off
            rest = pts
            while rest:
                rest = self.cut(rest) if step.get('inks', True) is False else \
                    self.pen_force_stroke(rest) if self.force else self.stroke(rest)
                if rest:
                    self.boop_pause(step)
                    self.get_pen(i, step, False)
                    self.ready([rest] + paths[n + 1:])
            self.done += 1
            self.drew(step, mm)
            self.since_dab += mm
            if dab and step.get('redab') and self.since_dab >= step['redab'] and n + 1 < len(paths):
                self.purge(step, self.s.redab_lines)        # ink down again before the nib runs dry
            self.ui_progress()
            self.update_swaps()
            if self.on_progress:
                self.on_progress(self)
        self.pass_end = time.monotonic()
        self.wet(step)
        if 'each' in pauses or self.tool in pauses:
            self.wait(f'after {self.tool}')

    def plot(self, steps, skip=0, pause_after=(), start=0):
        '''steps: [{tool, call, press, feed, paths, swap}] in order, or {pause: what to do, paths: []};
        call None: the pen carried now. skip: strokes already drawn (a restart: the first `skip` are
        left out), start: the step to start from. pause_after: tools after whose strokes it waits
        (resume()), 'each' (every tool), 'end' (before the last tool goes home). A step with `swap` (a
        pen put into a holder by hand): done early when the holder is free (update_swaps), else it
        waits; only its own holder's pen goes home first. on_error decides what trouble means; without
        it, or when it gives up: the pen up, motors off, raised. Ends at safe_z, the tool put away.'''
        self.steps, self.op = steps, start
        self.total = sum(len(st_['paths']) for st_ in steps)
        self.done = min(skip, self.total)
        starts, n = [], 0
        for st_ in steps:
            starts.append(n)
            n += len(st_['paths'])
        pauses = {pause_after} if isinstance(pause_after, str) else set(pause_after or ())
        self.note(kind='start', settings=asdict(self.s), off=self.off, prior=self.prior, sheet=len(self.model.pts),
                  skip=self.done, op=start, steps=[{k: v for k, v in st_.items() if k != 'paths'} for st_ in steps])
        if self.s.ui:
            self.ui_run('M117')         # cleared: 'plot done' at the end is news again
        self.ui('start')
        try:
            self.vacuum(True)
            self.ensure_homed()
            while self.op < len(steps):
                try:
                    self.do_step(self.op, starts, pauses)
                    self.op += 1
                except Stopped:
                    raise
                except Exception as e:
                    self.note(kind='trouble', error=str(e)[:300], op=self.op, done=self.done)
                    act = self.on_error(self, e) if self.on_error else None
                    if act is None:
                        raise
                    self.z, self.xy = None, None
                    if act == 'skip':
                        self.done = starts[self.op] + len(steps[self.op]['paths'])
                        self.op += 1
            if 'end' in pauses:
                self.wait('the end, before the pen goes home')
        except Exception as e:
            self.note(kind='error', error=str(e), done=self.done)
            try:
                self.up_safe()
                if self.picked and not self.keeps():   # home, guarded (a failed return stays homed, motors on)
                    self.ui('home')
                    self.p.run('UNDOCK\nLRT_PROBE_TIP TIP=probe')     # on (2026-11-19: it hung there, unhomed)
            except Exception:
                pass
            self.vacuum(False)
            self.ui_end('plot stopped' if isinstance(e, Stopped) else 'plot failed')
            self.save_ink()
            raise
        self.up_safe()
        if self.picked and not self.keeps():
            self.ui('home')
            self.p.run('UNDOCK\nLRT_PROBE_TIP TIP=probe')
        park = self.s.park_end or (0.0, 0.0)
        if not self.picked or not self.keeps():     # the empty head off the sheet and the holders
            self.p.run(f'G90\nG1 Z{self.s.safe_z:.3f} F{self.s.feed_z:.0f}\nG1 X{park[0]:.2f} Y{park[1]:.2f} F{self.s.feed_travel:.0f}')
        self.vacuum(False)
        if self.s.demo:
            self.ui_run(f'M400\nG4 P800\n{DEMO_END}')
        self.ui_end('plot done')
        self.save_ink()
        self.note(kind='end', touches=self.touches, lengths=self.lengths)

    def vacuum(self, on):
        '''The vacuum bed's fans (Settings.vacuum): on, settled, before the run moves; off at its end, a stop, a
        failure (never raises then: Klipper may be down, its shutdown turns them off anyway). A printer that
        can't say (a sim) or has none: nothing.'''
        if not self.s.vacuum or not hasattr(self.p, 'vacuum'):
            return
        try:
            now = self.p.vacuum()
        except Exception:
            if on:
                raise
            return
        if now is None or now == on:
            return
        try:
            self.p.run(f'VACUUM ON={int(on)}' + (f'\nG4 P{round(self.s.vacuum_settle * 1000)}' if on and self.s.vacuum_settle > 0 else ''))
            self.note(kind='vacuum', on=on)
        except Exception as e:
            if on:
                raise PlotError(f'the vacuum bed\'s fans: {e}') from e

    def ui_end(self, words):
        '''The phase cleared and the news on the matrix's ticker (M117): never raises.'''
        try:
            if self.s.ui:
                self.ui('')
                self.ui_run(f'M117 {words}')
        except Exception:
            pass

    def run(self, strokes):
        '''Strokes with the pen carried now.'''
        self.plot([{'paths': strokes}])


def unsent(e):
    '''A request that never reached the printer (the name didn't resolve, the connection was
    refused): sending it again can't run anything twice.'''
    r = getattr(e, 'reason', None)
    return isinstance(e, urllib.error.URLError) and not isinstance(e, urllib.error.HTTPError) \
        and isinstance(r, (socket.gaierror, ConnectionRefusedError))


class Moonraker:
    PROBED = re.compile(r'estimate contact at z=(-?[0-9.]+)')    # Klipper 0.13 PROBE's answer
    RETRY_S = 120               # a network blip (2026-11-24: DNS gone twice for a moment mid-plot): waited out

    def __init__(self, url):
        self.url = url.rstrip('/')
        self.seen = None            # time (Pi's clock) of the newest G-code store line read

    def _open(self, req, timeout):
        end = time.monotonic() + self.RETRY_S
        while True:
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    return json.load(r)
            except urllib.error.URLError as e:
                if not unsent(e) or time.monotonic() > end:
                    raise
                time.sleep(2)

    def _post(self, path, body, timeout=600):
        return self._open(urllib.request.Request(self.url + path, json.dumps(body).encode(),
                                                 {'Content-Type': 'application/json'}), timeout)

    def query(self, *objs):
        q = '&'.join(objs)
        return self._open(f'{self.url}/printer/objects/query?{q}', 10)['result']['status']

    def run(self, script):
        try:
            self._post('/printer/gcode/script', {'script': script})
        except urllib.error.HTTPError as e:
            if e.code == 504:       # the proxy gives up after ~60 s, Klipper goes on: wait for idle
                while self.query('idle_timeout')['idle_timeout']['state'] == 'Printing':
                    time.sleep(1)
                return
            text = e.read().decode(errors='replace')
            try:
                text = json.loads(text)['error']['message']
            except (ValueError, KeyError, TypeError):
                pass
            raise PlotError(f'{script.splitlines()[0]}: {text[:300]}') from e

    def store(self, count):
        return self._open(f'{self.url}/server/gcode_store?count={count}', 10)['result']['gcode_store']

    def probe(self, pre='', args='', lift=0.0):
        '''PROBE `args` after `pre` (G-code: the moves to it), up `lift` mm right after it, one
        request. Its z from PROBE's answer in Moonraker's G-code store (~20 ms; an object query waits
        for Klipper's 0.25 s status tick), else the query. -> raw z'''
        if self.seen is None:
            got = self.store(1)
            self.seen = got[-1]['time'] if got else 0.0
        if 'AGREE=' not in args:        # the live plot judges its own touches (seek, verify): one touch each
            args = f'{args} AGREE=0'.strip()
        script = '\n'.join(v for v in (pre, f'PROBE {args}'.strip()) if v)
        if lift:
            script += f'\nG91\nG1 Z{lift:.3f} F600\nG90'
        self.run(script)
        try:
            for e in reversed(self.store(20)):
                if e['time'] <= self.seen:
                    break
                if e['type'] == 'response' and (m := self.PROBED.search(e['message'])):
                    self.seen = e['time']
                    return float(m.group(1))
        except (OSError, ValueError, KeyError):
            pass
        return float(self.query('probe')['probe']['last_z_result'])

    def lit_grams(self):
        '''LIT's force now (from the last tare), g; None: no reading.'''
        try:
            return (self.query('limn')['limn'].get('lit') or {}).get('grams')
        except Exception:
            return None

    def occupied(self):
        got = (self.query('limn=tool_holder')['limn'].get('tool_holder') or {}).get('occupied')
        return None if got is None else set(got)

    def homed(self):
        return self.query('toolhead=homed_axes')['toolhead']['homed_axes']

    def vacuum(self):
        '''The vacuum bed's fans: on (True/False), None: no such pin (vacuum.cfg not included).'''
        got = self.query('output_pin%20vacuum').get('output_pin vacuum') or {}
        return None if 'value' not in got else bool(got['value'])

    def carried(self):
        v = self.query('save_variables')['save_variables']['variables']
        return int(v.get('currently_docked_tool') or 0) or None

    def boops(self):
        '''Boops (double taps on the head) since Klipper started (ext boop.py).'''
        return int((self.query('limn=boop')['limn'].get('boop') or {}).get('count') or 0)

    def tag_uid(self):
        return self.query('save_variables')['save_variables']['variables'].get('tool_tag_uid')

    def shutdown_reason(self):
        '''Klipper's shutdown message when it is shut down, else None.'''
        try:
            with urllib.request.urlopen(f'{self.url}/printer/info', timeout=5) as r:
                info = json.load(r)['result']
        except Exception:
            return None
        return info.get('state_message', '') if info.get('state') == 'shutdown' else None

    def firmware_restart(self, wait=90.0):
        '''FIRMWARE_RESTART, then wait until Klipper is ready.'''
        try:
            self._post('/printer/firmware_restart', {}, timeout=30)
        except urllib.error.HTTPError:
            pass                    # it answers while going down
        end = time.monotonic() + wait
        while time.monotonic() < end:
            time.sleep(1.0)
            if self.klippy() == 'ready':
                return
        raise PlotError(f'FIRMWARE_RESTART: Klipper not ready after {wait:.0f} s')

    def klippy(self):
        '''ready, shutdown, error, startup; None: Moonraker can't be reached.'''
        try:
            with urllib.request.urlopen(f'{self.url}/server/info', timeout=5) as r:
                return json.load(r)['result']['klippy_state']
        except Exception:
            return None

    def mesh(self):
        return Mesh.from_status(self.query('bed_mesh')['bed_mesh'])

    def guard(self):
        '''GUARDED_MOVE's last result (ext): tripped, x, y, z (toolhead), grams.'''
        return self.query('limn=guard')['limn']['guard']

    def offset_z(self):
        return float(self.query('gcode_move')['gcode_move']['homing_origin'][2])

    def check(self):
        s = self.query('toolhead', 'bed_mesh', 'probe')
        if s['toolhead']['homed_axes'] != 'xyz':
            raise PlotError(f"not homed: {s['toolhead']['homed_axes']!r}")
        return Mesh.from_status(s['bed_mesh']).name


class DryRun:
    '''Prints the G-code; touches return the mesh (r 0). No printer: no mesh, offset 0.'''

    def __init__(self, printer=None):
        self.p, self.last = printer, (0.0, 0.0)
        self.m = printer.mesh() if printer else Mesh.flat()

    def mesh(self):
        return self.m

    def offset_z(self):
        return self.p.offset_z() if self.p else 0.0

    def run(self, script):
        for line in script.splitlines():
            print(line)
            for w in line.split()[1:]:
                if w[0] == 'X':
                    self.last = (float(w[1:].lstrip('=')), self.last[1])
                elif w[0] == 'Y':
                    self.last = (self.last[0], float(w[1:].lstrip('=')))
                elif w.startswith('Z='):
                    self.z = float(w[2:])

    def guard(self):
        '''A guarded move never trips here: it got where it went.'''
        return {'tripped': False, 'x': self.last[0], 'y': self.last[1], 'z': getattr(self, 'z', 0.0), 'grams': None}

    def probe(self, pre='', args='', lift=0.0):
        if pre:
            self.run(pre)
        print(f'PROBE {args}'.strip())
        return self.m.z(*self.last)


def at_holder(step, holder, call):
    '''The step's pen is taken from `holder` by `call`: the user's word, drawn as sliced.'''
    step.update(holder=holder, call=call, swap=None, chosen=True)
    return step


def names(step, ids):
    '''Whether `ids` has the step's pen, by any of its ids (T0, or the plan's T6 it draws).'''
    return bool(set(ids) & {step.get('tool'), step.get('base'), *(step.get('aliases') or ())})


def program_steps(steps, program, calls=None):
    '''The steps as the job's program runs them: its order, a pen listed again is another pass, its
    pauses between; a line with a holder takes its pen from there (calls: holder -> its pick).
    Pens it doesn't name come last, none is lost. A pass of a pen whose holder got another one by
    then swaps it back; a swapped pen's next pass finds it there.'''
    if not program:
        return steps
    out, used = [], set()
    for p in program:
        if p.kind == 'pause':
            out.append({'tool': None, 'call': None, 'paths': [], 'pause': p.note, 'kind': 'pause', 'z': 0.0})
            continue
        for i, st_ in enumerate(steps):
            if names(st_, [p.tool]):
                st_ = dict(st_)
                if p.holder is not None:
                    if p.holder not in (calls or {}):
                        raise PlotError(f'{p.tool}: no tool for holder {p.holder}')
                    at_holder(st_, p.holder, calls[p.holder])
                out.append(st_)
                used.add(i)
    out += [dict(st_) for i, st_ in enumerate(steps) if i not in used]
    return fix_swaps(out)


def fix_swaps(steps, start=0, held=None):
    '''Swaps as the holders go: `held` (holder as str -> the pen in it) from step `start` on.'''
    held = held or {}
    for st_ in steps[start:]:
        h, me = st_.get('holder'), st_.get('base') or st_.get('tool')
        if st_.get('pause') is not None or not h or st_.get('chosen'):
            continue
        if st_.get('swap'):
            st_['swap'] = None if held.get(str(h)) == me else h
        elif held.get(str(h)) not in (None, me):
            st_['swap'] = h
        held[str(h)] = me
    return steps


def job_steps(result, only=None, skip=(), program=()):
    '''The sliced plot's steps (emit.Result.steps) in the job's program, checked for what a live plot
    can't do yet. only: these tools' steps alone, skip: not these (a plot of some of the pens).'''
    steps = [st_ for st_ in result.steps
             if st_['paths'] and (not only or names(st_, only)) and not names(st_, skip)]
    if not steps:
        raise PlotError('nothing to draw' + (' (posters: not live yet)' if result.sheets else '')
                        + (f' with {", ".join(sorted(only))}' if only else '')
                        + (f' without {", ".join(sorted(skip))}' if skip else ''))
    for st_ in steps:
        if st_['kind'] not in ('pen', 'pencil'):
            raise PlotError(f"{st_['tool']} is a {st_['kind']}: only pens touch the paper")
        if st_['z'] > 0.01:
            raise PlotError(f"{st_['tool']} draws over a surface {st_['z']:.2f} high: not live yet")
    return program_steps(steps, program, result.calls)


def start_script(prior=''):
    '''Before a live plot: homed, no gcode offset, the prior mesh or none (the touches find the paper).'''
    return 'G90\nLAZY_HOME\nSET_GCODE_OFFSET X=0 Y=0 Z=0\n' + (f'BED_MESH_PROFILE LOAD={prior}' if prior else 'BED_MESH_CLEAR')


class _Known:
    '''Where the touches are, as Model keeps them (a newer touch replaces those within spacing / 3),
    without the surface: the distance to the nearest is all scout_points and nearest_known ask.'''

    def __init__(self, spacing, pts=()):
        self.cell, self.near, self.grid = spacing / 2, spacing / 3, {}
        for p in pts:
            self.add(p[0], p[1])

    @property
    def pts(self):
        return [p for cell in self.grid.values() for p in cell]

    def key(self, x, y):
        return math.floor(x / self.cell), math.floor(y / self.cell)

    def ring(self, x, y, k):
        cx, cy = self.key(x, y)
        for i in range(cx - k, cx + k + 1):
            for j in range(cy - k, cy + k + 1):
                if max(abs(i - cx), abs(j - cy)) == k:
                    yield from self.grid.get((i, j), ())

    def add(self, x, y, s=0.0):
        for k in (0, 1):            # near < cell: the next ring holds every touch within near
            for p in list(self.ring(x, y, k)):
                if math.dist(p, (x, y)) <= self.near:
                    self.grid[self.key(*p)].remove(p)
        self.grid.setdefault(self.key(x, y), []).append((x, y))

    def predict(self, x, y):
        best = math.inf
        for k in range(5):          # a touch past ring k is over k cells away
            best = min([best] + [math.dist(p, (x, y)) for p in self.ring(x, y, k)])
            if best <= k * self.cell:
                return 0.0, best
        return 0.0, min((math.dist(p, (x, y)) for p in self.pts), default=math.inf)


def touch_preview(steps, s=None, strip=None, sheet=None, most=1500):
    '''Where a run will touch, as Live.plot goes (it also touches again what looks wrong, and the
    strip each pen goes to for its XY): each pick's length touches (two) where its paths come nearest
    known ground, then each stroke's scout points. sheet: an earlier run's touches (same sheet).
    -> {touches, steps: [{tool, color, start, n, pts, length}], strip}'''
    s = s or Settings()
    known = _Known(s.spacing, (sheet or {}).get('pts', ()))
    out, total, call, holder, length = [], 0, None, None, False
    for st_ in steps:
        if st_.get('pause') is not None:        # away(): the pen goes home, picked again after
            call = holder = None
        if not st_.get('paths'):
            continue
        if st_.get('swap') and st_['swap'] == holder:      # its own holder's pen out for the swap
            call = None
        if st_.get('call') and st_['call'] != call:         # a pick: its length is touched again
            call, holder, length = st_['call'], st_.get('holder'), False
        n, at = 0, None
        if not length:
            at = nearest_known(st_['paths'], known)
            if not known.pts:                   # the sheet's first touch: its zero
                known.add(*at)
            n, length = 2, True
        pts = []
        for stroke in st_['paths']:
            for p in scout_points(stroke, known, s.spacing, s.skip_near):
                known.add(*p)
                pts.append([round(p[0], 2), round(p[1], 2)])
        n += len(pts)
        total += n
        out.append({'tool': st_.get('tool'), 'color': st_.get('color'), 'name': st_.get('name'), 'n': n,
                    'start': [round(v, 2) for v in st_['paths'][0][0][:2]], 'pts': pts[::len(pts) // most + 1],
                    'length': at and [round(v, 2) for v in at]})
    marks = None
    if strip:
        marks = {'squares': [[round(v, 2) for v in strip.square(k)] + [q[2]] for k, q in enumerate(strip.squares)]}
    return {'touches': total, 'steps': out, 'strip': marks, 'plan': run_plan(steps, s, out)}


def run_plan(steps, s, touched=()):
    '''The run in words for the Live dialog: each step (a pen's pass: its holder, a swap by hand, strokes, mm,
    touches, primed and where) or a pause.'''
    plan, it = [], iter(touched)
    for st_ in steps:
        if st_.get('pause') is not None:
            plan.append({'pause': st_['pause'] or ''})
            continue
        if not st_.get('paths'):
            continue
        t = next(it, {})
        mm = sum(math.dist(a[:2], b[:2]) for p in st_['paths'] for a, b in zip(p, p[1:]))
        plan.append({'tool': st_.get('base') or st_.get('tool'), 'name': st_.get('name'), 'color': st_.get('color'),
                     'holder': st_.get('holder'), 'swap': st_.get('swap'), 'pen': st_.get('pen'),
                     'kind': st_.get('kind'), 'strokes': len(st_['paths']), 'mm': round(mm, 1), 'touches': t.get('n', 0),
                     'press': st_.get('press'), 'feed': st_.get('feed'),
                     'prime': bool(s.prime and st_.get('inks', True)),
                     'purge': st_.get('purge'), 'paper_purge': st_.get('paper')})
    return plan


def load_strip(path):
    '''The touch strip (xytouch.Strip) when it is surveyed, else None: no XY offsets.'''
    from plot.xytouch import Strip
    path = Path(path)
    if not path.exists():
        return None
    strip = Strip.load(path)
    strip.home = path.parent        # its pens.json: the last measure per holder
    return strip if strip.surveyed and strip.top is not None else None


# A move meant to press the tip under the surface says so: PRESS ends its G-code line (Klipper reads ';' on as a
# comment). The simulators (livesim, xysim) take any other move that puts the tip under the surface for a crash,
# and every test fails on one (plot/tests/conftest.py, 2026-12-09: the tests checked results, never moves)
def plot_job(printer, steps, s=None, out='plot-live', new=True, prior='', progress=None, hook=None, strip=None,
             resume=False, pause_after=(), on_pause=None, skip=None, start=0, setup=None):
    '''A live plot: the start, LIT's log, the steps (Live.plot). The sheet's touches are kept in
    out/sheet.json (every few strokes, and at the end however it ends); new=False goes on with them.
    hook(live) once it is made (to stop it from another thread). strip: a surveyed touch strip, each
    pen's XY measured on it after its pick. resume: on the same sheet (new is False), from the
    stroke after the last drawn (sheet.json's `done`), or `skip` strokes and `start` steps on.
    setup(live): before it starts (plot.run's handlers). -> (live, its log's path).'''
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / 'sheet.json'
    old = None if new or not path.exists() else json.loads(path.read_text())
    name = time.strftime('%Y%m%d-%H%M%S')
    logp = out / f'live-{name}.jsonl'
    printer.run(start_script(prior))            # before Live(): it reads the mesh
    with open(logp, 'w') as log:
        printer.run(f'LIT_LOG START=1 NAME=live-{name}')
        live = Live(printer, s, log, old, strip)
        live.lit_log = f'live-{name}'
        live.on_pause = on_pause
        live.ink_path = (strip.home if strip is not None and getattr(strip, 'home', None) else out) / 'ink.json'

        def save():
            path.write_text(json.dumps(live.dump()) + '\n')
            live.save_ink()

        def step(lv):
            if lv.done % 10 == 0:
                save()
            if progress:
                progress(lv)
        live.on_progress = step
        if setup:
            setup(live)
        if hook:
            hook(live)
        if skip is None:
            skip = (old or {}).get('done', 0) if resume else 0
        try:
            live.plot(steps, skip=skip, pause_after=pause_after, start=start)
        finally:
            save()
            printer.run('LIT_LOG START=0')
    return live, logp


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
    ap.add_argument('--moon', default='https://limn.lan.malow.im')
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
