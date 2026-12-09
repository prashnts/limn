# Limn plot - a fake Klipper for plot.xytouch: a cone pen over the sunk touch strip
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# The strip as built (its true pose, rims that wobble) and a pen: its tip off the commanded XY by
# (ox, oy), touching dz higher, a cone of `cone` mm radius per mm of height up to `r_max` (past it
# the pen is narrower: the 11-17 Stabilo, cone ~1.0 to r 1.4). A touch is where the cone first
# meets the surface: exact, with noise and the first touch after a move landing high.
import math
import random
from dataclasses import dataclass

from plot.live import Mesh, PlotError
from plot.xytouch import Strip


@dataclass
class Pen:
    ox: float = 0.0
    oy: float = 0.0
    dz: float = 0.0
    cone: float = 1.0           # mm of radius per mm of height
    r_max: float = 1.4
    needle: float = 0.0         # a needle's radius: a flat end, needle_len long, then the cone
    needle_len: float = 1.0


class StripSim:
    def __init__(self, strip, pen=None, top=2.95, wobble=0.0, noise=0.002, first_bias=0.08,
                 mesh=None, off=0.0, z_min=-3.0, seed=1, late=0.0):
        self.strip, self.pen, self.top = strip, pen or Pen(), top
        self.wobble = wobble        # mm, the squares' rims wavy along their length
        self.noise, self.first_bias = noise, first_bias
        self.late = late            # mm: a touch triggers up to this late, the head lower than the contact (Z play: the
                                    # pen stays on the surface, the head sinks into the gap; 2026-12-09 five walked 0.19)
        self.m, self.off, self.z_min = mesh or Mesh.flat(), off, z_min
        self.rng = random.Random(seed)
        self.g = [0.0, 0.0, 8.0]
        self.moved = True
        self.probes = 0
        self.lifts = []             # each touch's lift right after it
        self.cmds = []
        self.xy_at = []             # raw z of every XY move
        # a clock: requests, moves and probes at their speed
        # 11-19: a G-code request ~0.02 s; an object query 0.25 (Klipper's status tick); LIT_ARM tares 0.24
        self.lat, self.query_lat, self.tare = 0.02, 0.25, 0.3
        self.probe_speed, self.z_speed, self.xy_speed = 2.0, 5.0, 50.0
        self.last_hit = None
        self.store = True           # PROBE's z read from the G-code store (fast), not a query
        self.requests, self.clock = 0, 0.0
        # every G1 checked along its way: the tip under the surface (the pen's contact there) by more than crash_tol
        # is a crash (2026-12-09: the side mode's blind lowering crashed a Micron's tip 5+ times on the plotter)
        self.crash_tol = 0.05
        self.crashes = []

    def mesh(self):
        return self.m

    def offset_z(self):
        return self.off

    def run(self, script, counted=True):
        if counted:
            self.requests += 1
            self.clock += self.lat
        for line in script.splitlines():
            w = line.split()
            if w and w[0] == 'G1':
                a = {t[0]: float(t[1:]) for t in w[1:]}
                self.clock += (abs(a.get('Z', self.g[2]) - self.g[2]) / self.z_speed
                               + math.hypot(a.get('X', self.g[0]) - self.g[0], a.get('Y', self.g[1]) - self.g[1])
                               / self.xy_speed)
                if ('X' in a and a['X'] != self.g[0]) or ('Y' in a and a['Y'] != self.g[1]):
                    self.moved = True
                    self.xy_at.append(a.get('Z', self.g[2]) + self.off + self.m.z(*self.g[:2]))
                to = [a.get('X', self.g[0]), a.get('Y', self.g[1]), a.get('Z', self.g[2])]
                self.check_move(self.g, to, line)
                self.g = to
            elif w and w[0] == 'PROBE_XY':
                self.probe_xy(dict(t.split('=') for t in w[1:]))
            elif w and w[0] != 'G90':
                self.cmds.append(line)

    # Sideways motion's noise trips the touch line in the air, on average every 1/air_per_mm mm (2026-12-08, a
    # plain 2 g: 41 of 57 side contacts; 2 g held 30 ms: none in 38 mm of those traces). held=True: limn's
    # PROBE_XY since then (a trip with no force held after the stop goes on, AIR=2 times, then an error);
    # False: the one before (the trip is the contact)
    air_per_mm = 0.0
    held = True

    def probe_xy(self, a):
        '''PROBE_XY: the pen's side (its needle, else its cone at the depth) meets a rim while the tip is
        under the top; at most DIST, then the error (the head at the end, as Klipper leaves it).'''
        i, sign, dist = 'XY'.index(a['AXIS']), int(a['DIR']), float(a['DIST'])
        p = self.pen
        z = self.g[2] + self.off + self.m.z(*self.g[:2]) - p.dz       # the tip itself
        r = p.needle or min(p.cone * max(self.top - z, 0.05), p.r_max)
        self.requests += 1
        self.clock += dist / self.probe_speed
        landed = self.landed()
        air, trips = [], int(a.get('AIR', 2))
        noise = self.rng.expovariate(self.air_per_mm) if self.air_per_mm else math.inf
        for k in range(1, int(dist / 0.0125) + 1):
            g = list(self.g[:2])
            g[i] += sign * k * 0.0125
            if landed and k * 0.0125 >= self.drag_mm:      # lowered onto a rim's top: its drag trips it
                break
            floor, d = self.surface_under(g[0] + p.ox, g[1] + p.oy)
            if z < self.top and d <= r:
                break
            if k * 0.0125 >= noise:
                if not self.held:
                    break                                  # the trip taken for the contact
                air.append(round(k * 0.0125, 4))
                if len(air) > trips:
                    self.g[:2] = g
                    raise PlotError(f"PROBE_XY: {len(air)} trips in the air, no wall within {dist:.3f} mm")
                noise = k * 0.0125 + self.rng.expovariate(self.air_per_mm)
        else:
            self.g[:2] = g
            self.moved = True
            raise PlotError(f"PROBE_XY AXIS={a['AXIS']}: No trigger on probe after full movement")
        self.last_xy = {'x': round(g[0], 4), 'y': round(g[1], 4), 'z': round(self.g[2], 4), 'travel': round(k * 0.0125, 4)}
        if self.held:
            self.last_xy.update(held=3.0, air=air)
        self.xy_air = getattr(self, 'xy_air', 0) + len(air)
        g[i] -= sign * float(a.get('BACK', 0.2))
        self.g[:2] = g
        self.moved = True

    drag_mm = 0.3               # a pen lowered onto a rim trips PROBE_XY by its drag after this

    def landed(self):
        '''The tip commanded under where the pen rests here: it sits on something (a rim's edge).'''
        p = self.pen
        z = self.g[2] + self.off + self.m.z(*self.g[:2]) - p.dz
        return z < self.contact(*self.g[:2]) - 0.02

    def check_move(self, a, b, line):
        '''A G1 from gcode position a to b: the pen's tip along the way against where it would touch there. A crash:
        deeper than crash_tol, and deeper than it started (a move out of a contact is no new crash).'''
        n = max(2, int(max(math.dist(a[:2], b[:2]), abs(b[2] - a[2])) / 0.02) + 1)
        worst, start = None, None
        for i in range(n + 1):
            t = i / n
            x, y, z = (a[k] + (b[k] - a[k]) * t for k in range(3))
            under = self.contact(x, y) - (z + self.off + self.m.z(x, y) - self.pen.dz)
            start = under if start is None else start
            if worst is None or under > worst[0]:
                worst = (under, x, y)
        if worst[0] > self.crash_tol and worst[0] > start + 0.01:
            self.crashes.append({'line': line, 'under': round(worst[0], 3), 'at': [round(worst[1], 3), round(worst[2], 3)]})

    def query(self, *objs):
        return {'limn': {'probe_xy': getattr(self, 'last_xy', None),
                         'lit': {'grams': 30.0 if self.landed() else 0.0}}}

    def local(self, x, y):
        s, a = self.strip, math.radians(-self.strip.rot)
        dx, dy = x - s.x, y - s.y
        return dx * math.cos(a) - dy * math.sin(a), dx * math.sin(a) + dy * math.cos(a)

    def edge(self, k, rim, t):
        '''square k's half size at rim, at t along it'''
        ph = {'+x': 1.0, '-x': 2.3, '+y': 3.1, '-y': 4.7}[rim] + 0.9 * k
        return self.strip.squares[k][2] / 2 + self.wobble * math.sin(ph + 2 * math.pi * t / 6)

    def surface_under(self, x, y):
        '''(floor's raw z, distance to the top around it) for a tip at x, y'''
        s = self.strip
        u0, v0 = self.local(x, y)
        for k, (su, sv, _, depth) in enumerate(s.squares):
            u, v = u0 - su, v0 - sv
            d = [self.edge(k, '+x', v) - u, self.edge(k, '-x', v) + u,
                 self.edge(k, '+y', u) - v, self.edge(k, '-y', u) + v]
            if min(d) > 0:
                return self.top - depth, min(d)
        for hu, hv, dia, depth in s.holes:
            r = math.hypot(u0 - hu, v0 - hv)
            if r < dia / 2:
                return self.top - depth, dia / 2 - r
        return self.top, 0.0

    def contact(self, x, y):
        p = self.pen
        floor, d = self.surface_under(x + p.ox, y + p.oy)
        if p.needle and d <= p.needle:
            return self.top         # its flat end still on the top
        d, lift = (d - p.needle, p.needle_len) if p.needle else (d, 0.0)
        on_rim = self.top - lift - d / p.cone if d <= p.r_max else -math.inf
        return max(floor, on_rim)

    def probe(self, pre='', args='', lift=0.0):
        '''PROBE after `pre`, then the query for its z: two requests.'''
        if pre:
            self.run(pre, counted=False)
        self.requests += 2
        self.clock += self.lat + (self.lat if self.store else self.query_lat)
        x, y = self.g[:2]
        start = self.g[2] + self.off + self.m.z(x, y)
        self.probes += 1
        hit = (self.contact(x, y) + self.pen.dz + self.rng.gauss(0, self.noise)
               + (self.first_bias if self.moved else 0.0) - (self.rng.uniform(0, self.late) if self.late else 0.0))
        if hit >= start:
            raise PlotError('Probe triggered prior to movement')
        if hit < self.z_min:
            raise PlotError('No trigger on probe after full movement')
        self.moved = False
        t = (start - hit) / self.probe_speed + 0.5 / self.z_speed + self.tare   # tare, down, the retract
        if 'DROP_FIRST=0' not in args and (self.last_hit is None or start - self.last_hit > 1.0):
            t *= 2                  # limn's probe_drop_first: a touch dropped first
        self.clock += t
        self.last_hit = hit
        self.g[2] = hit - self.off - self.m.z(x, y) + lift
        self.lifts.append(lift)
        return hit


def demo(strip, tool=None):
    '''`xytouch --sim`: the strip as placed, 0.3 mm and 0.4 deg off, a Stabilo-like pen.'''
    true = Strip(strip.x + 0.3, strip.y - 0.2, rot=strip.rot + 0.4)
    return StripSim(true, Pen(ox=0.12 * ((tool or 43) - 43), oy=-0.05), wobble=0.02, seed=None)
