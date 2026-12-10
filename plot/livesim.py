# Limn plot - a fake Klipper for plot.live: a hidden paper surface under the pen
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# Runs the G-code plot.live sends (G1, PROBE) with Klipper's mesh and gcode
# offset applied, touches the hidden surface with noise, a first-touch bias
# and false air touches, and records how deep the tip is along every move
# (0.25 mm samples): `drawn` at the drawing feed, `drags` = travels under the paper, `crashes` = any move but a
# drawing one or one tagged as a press (plot.live.PRESS) that takes the tip under the paper (plot/tests/conftest.py
# fails every test that makes one: 2026-12-09, the tests had checked results, never moves).
import math
import random

from plot.live import Mesh, PlotError, Settings


def grid_mesh(f, lo=(5, 35), hi=(88, 155), count=(4, 6)):
    '''A Klipper-like mesh of f: probed at count points (no upsampling).'''
    nx, ny = count
    xs = [lo[0] + (hi[0] - lo[0]) * i / (nx - 1) for i in range(nx)]
    ys = [lo[1] + (hi[1] - lo[1]) * j / (ny - 1) for j in range(ny)]
    return Mesh([[f(x, y) for x in xs] for y in ys], lo, hi)


class Sim:
    def __init__(self, surface, mesh, s=None, noise=0.0, first_bias=0.0, false_every=0,
                 z_min=-3.0, off=0.0, seed=1, pens=None, jam_at=(), stiff=70.0):
        self.f = surface            # f(x, y) -> raw z of the paper; may change as the plot goes (self.probes)
        self.m, self.s = mesh, s or Settings()
        self.noise, self.first_bias, self.false_every = noise, first_bias, false_every
        self.z_min, self.off = z_min, off
        self.rng = random.Random(seed)
        self.g = [0.0, 0.0, 8.0]    # gcode position
        self.feed = 0.0
        self.probes = 0
        self.lifts = []             # each touch's lift right after it
        self.moved = True           # XY moved since the last touch: the next one lands high by first_bias
        self.drawn, self.drags = [], []     # (x, y, depth past the surface)
        self.lowest = math.inf      # lowest raw z - mesh while drawing
        self.pens = pens or {}      # tool macro -> its tip's length (touches that much higher)
        self.pen = 0.0
        self.cmds = []              # everything but G1 and the UI's (ui: the phases, M117)
        self.ui = []
        self.scripts = []           # each request's script
        self.jam_at = set(jam_at)   # these strokes (1 = the first script that draws) jam a knife: Klipper shuts down
        self.strokes = 0
        self.shut = None            # the shutdown message, while shut down
        self.restarts = 0
        self.stiff = stiff          # g/mm under the surface: what LIT reads in a guarded move (f(x, y, depth) too)
        self.guards = []            # every GUARDED_MOVE's result (but descents)
        self.descents = []          # the GUARDED_MOVEs that were a touch's way down (DESCEND)
        self.crash_tol = 0.06       # mm under the paper a move may put the tip: a light touch (paper ~30-70 g/mm: a few g,
                                    # under LIT's touch), not a crash
        self.crashes = []

    # the printer interface plot.live uses
    def mesh(self):
        return self.m

    def offset_z(self):
        return self.off

    def raw(self, x, y, gz):
        return gz + self.off + self.m.z(x, y)

    def shutdown_reason(self):
        return self.shut

    def firmware_restart(self):
        self.shut, self.restarts = None, self.restarts + 1
        self.cmds.append('FIRMWARE_RESTART')

    def run(self, script):
        if self.shut:
            raise PlotError(f'{script.splitlines()[0]}: Unknown')
        self.scripts.append(script)
        draws = any(line.startswith('G1 X') and f' F{self.s.feed_travel:.0f}' not in line
                    or line.startswith('GUARDED_MOVE') and 'descend' not in line for line in script.splitlines())
        if draws:
            self.strokes += 1
            if self.strokes in self.jam_at:
                self.shut = 'LIT: +120 g on the head with a knife on (knife_crash_g 110): a jam? Look, then FIRMWARE_RESTART'
                raise PlotError(f'{script.splitlines()[0]}: Unknown')
        for line in script.splitlines():
            line, _, note = line.partition(';')
            w = line.split()
            if w and w[0] == 'G1':
                self.move({t[0]: float(t[1:]) for t in w[1:]}, press='press' in note, line=line.strip())
            elif w and w[0] == 'GUARDED_MOVE':
                self.cmds.append(line)
                self.guarded({k: v for k, v in (t.split('=', 1) for t in w[1:])}, descend='descend' in note)
            elif w and (w[0] == 'M117' or line.startswith('SET_GCODE_VARIABLE MACRO=_UI ')):
                self.ui.append(line)
            elif w:
                self.cmds.append(line)
                if w[0] in self.pens:
                    self.pen = self.pens[w[0]]

    def move(self, a, press=False, line=''):
        '''A G1: the tip's depth under the paper along it. Drawing (XY at a drawing feed) and tagged presses may go
        under; anything else that goes deeper under than it started is a crash (a travel under it: a drag too).'''
        self.feed = a.get('F', self.feed)
        end = [a.get('X', self.g[0]), a.get('Y', self.g[1]), a.get('Z', self.g[2])]
        xy = math.dist(self.g[:2], end[:2])
        n = max(1, math.ceil(max(xy / 0.25, abs(end[2] - self.g[2]) / 0.02)))
        drawing = xy and self.feed not in (self.s.feed_travel, self.s.feed_z)
        start = self.f(self.g[0], self.g[1]) + self.pen - self.raw(*self.g)
        worst = None
        for k in range(1, n + 1):
            p = [self.g[i] + (end[i] - self.g[i]) * k / n for i in range(3)]
            z = self.raw(p[0], p[1], p[2])
            if z < self.z_min:
                raise PlotError(f'Move out of range: z {z:.3f}')
            depth = self.f(p[0], p[1]) + self.pen - z
            if drawing:
                self.drawn.append((p[0], p[1], depth))
                self.lowest = min(self.lowest, z - self.m.z(p[0], p[1]))
            elif xy and depth > 0.001:
                self.drags.append((p[0], p[1], depth))
            if not (drawing or press) and (worst is None or depth > worst[0]):
                worst = (depth, p[0], p[1])
        if worst and worst[0] > self.crash_tol and worst[0] > start + 0.01:
            self.crashes.append({'line': line, 'under': round(worst[0], 3), 'at': [round(worst[1], 2), round(worst[2], 2)]})
        if xy:
            self.moved = True
        self.g = end

    def grams(self, x, y, z):
        '''LIT's reading with the tip at raw z: the surface springs back stiff g/mm.'''
        depth = self.f(x, y) + self.pen - z
        k = self.stiff(x, y, depth) if callable(self.stiff) else self.stiff
        return max(0.0, depth) * k

    def lit_grams(self):
        '''LIT now, with the tip where the head is: 0 in the air.'''
        x, y = self.g[:2]
        return self.grams(x, y, self.raw(x, y, self.g[2]))

    def guarded(self, a, descend=False):
        '''GUARDED_MOVE: toolhead X Y Z (raw), stopped where the grams leave the mode's band. descend: a touch's way
        down (live's DESCEND tag): like a probe, kept apart (descents), nothing drawn.'''
        start = [self.g[0], self.g[1], self.raw(*self.g)]
        end = [float(a.get(k, start[i])) for i, k in enumerate('XYZ')]
        mode, lo, hi = a.get('MODE', 'band'), float(a.get('LO', 0.0)), float(a.get('HI', 40.0))
        # SUSTAIN ms out of the band before LIT trips: the move goes on F x SUSTAIN past where the grams left it
        over = float(a.get('F', 120.0)) / 60 * float(a.get('SUSTAIN', 0.0)) / 1000
        whole = math.dist(start, end)
        n = max(1, math.ceil(whole / 0.02))
        p, g, reached, tripped, out_at = start, self.grams(*start), False, False, None
        d = 0.0
        while d < whole - 1e-12:
            # 0.02 steps; with SUSTAIN, the stop exactly `over` past where the grams left the band
            d = min(whole, d + whole / n, out_at + over if out_at is not None else whole)
            p = [start[i] + (end[i] - start[i]) * d / whole for i in range(3)]
            if p[2] < self.z_min:
                raise PlotError(f'Move out of range: z {p[2]:.3f}')
            g = self.grams(*p)
            depth = self.f(p[0], p[1]) + self.pen - p[2]
            if depth > -0.05 and not descend:      # touching: drawn (a knife's ride, a pen by force)
                self.drawn.append((p[0], p[1], depth))
            reached = reached or g >= lo
            if g > hi or (mode == 'band' and reached and lo > 0 and g < lo):
                out_at = out_at if out_at is not None else d
                if d - out_at >= over - 1e-9:
                    tripped = True
                    break
            else:
                out_at = None
        self.g = [p[0], p[1], p[2] - self.off - self.m.z(p[0], p[1])]
        self.moved = True
        self.last_guard = {'tripped': tripped, 'mode': mode, 'x': p[0], 'y': p[1], 'z': p[2],
                           'travel': math.dist(start, p), 'of': whole, 'grams': round(g, 2)}
        (self.descents if descend else self.guards).append(self.last_guard)

    def guard(self):
        return self.last_guard

    def probe(self, pre='', args='', lift=0.0):
        if pre:
            self.run(pre)
        x, y = self.g[:2]
        top = self.raw(x, y, self.g[2])
        self.probes += 1
        hit = self.f(x, y) + self.pen + self.rng.gauss(0, self.noise) + (self.first_bias if self.moved else 0.0)
        if self.false_every and self.probes % self.false_every == 0:
            hit = top - self.rng.uniform(0.05, 0.3)     # the cable: a touch in the air
        if hit >= top:
            raise PlotError('Probe triggered prior to movement')
        if hit < self.z_min:
            self.g[2] = self.z_min - self.off - self.m.z(x, y)
            raise PlotError('No trigger on probe after full movement')
        self.moved = False
        self.g[2] = hit - self.off - self.m.z(x, y) + lift
        self.lifts.append(lift)
        return hit

    # results
    def press_error(self):
        '''max |depth - press| over the drawn samples (mm)'''
        return max(abs(d - self.s.press) for *_, d in self.drawn)
