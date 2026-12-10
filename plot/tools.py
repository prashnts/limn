# Limn plot - tool kinds: how a tool comes down, draws and goes up
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# A tool in tools.toml is an instance of a kind; its keys are the kind's fields.
#
# How hard a pen goes down is `press`: mm past where it first touches the paper,
# machine.z_touch (the tags are written so each pen touches there). Pressing
# lifts the Z axis within its play (GEOMETRY.md), so the lift after a stroke is
# its press, then `play.clear`, then what the play adds there (profile.Play).
# `press_max` is never passed: a fineliner is delicate. Without `press` a pen
# goes down to its `z_down` and hops `hop` over it, as before.
# The emitter (emit.py) travels between strokes, a kind only says how high it
# hops (lift), and what it does at the start of a stroke (engage), along it
# (draw) and at its end (disengage). Points are (x, y, z) with z the surface
# under the tool, 0 on paper; the kind adds its own heights.
#
# A kind of your own, in a file listed in `plugins` of tools.toml:
#
#     from plot.tools import Pen, kind
#
#     @kind('marker')
#     class Marker(Pen):
#         press: float = 0.2          # a new key for tools.toml
#
#         def down(self, ctx, z):
#             return z + self.z_down - self.press
import importlib
import importlib.util
import math
from pathlib import Path
from typing import ClassVar, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict

REGISTRY: dict[str, type['Tool']] = {}
# How a tool draws, apart from what its pen is: the job's `draw` gives them to every
# tool (a kind without the field ignores it), its tool_overrides to one tool.
DRAW = ('feed', 'plunge_feed', 'overlap', 'link', 'fill', 'angle', 'border', 'stroke', 'bleed', 'small', 'layers',
        'dense', 'overdraw', 'tone')


def kind(name):
    '''Register a tool kind under `name`, for `kind = "name"` in tools.toml.'''
    def register(cls):
        REGISTRY[name] = cls
        return cls
    return register


def resolve(name):
    if name in REGISTRY:
        return REGISTRY[name]
    if ':' in name:
        module, attr = name.split(':', 1)
        return getattr(importlib.import_module(module), attr)
    raise ValueError(f"no tool kind {name!r}, known: {', '.join(sorted(REGISTRY))}")


def load_plugin(path: Path):
    spec = importlib.util.spec_from_file_location(f'limn_plot_plugin_{path.stem}', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Tool(BaseModel):
    model_config = ConfigDict(extra='forbid')

    id: str
    kind: str
    name: str = ''
    color: str = '#000000'
    width: float = 0.5          # mm, the line it leaves
    overlap: float = 0.15       # fills: how much of its width neighbouring lines share
    feed: float = 3000          # mm/min, drawing
    macro: str | None = None    # picks the tool up; default: its id (T0 -> DOCK T=41)
    begin: str | None = None    # instead of the machine's tool_begin / tool_end
    end: str | None = None
    z_min: float | None = None  # narrow the machine's z limits for this tool
    z_max: float | None = None
    link: float | None = None   # stays down across gaps up to this; default half its width
    pen: str | None = None      # the pen library's key (pens.toml), from the tool's tag
    holder: int | None = None   # the holder it is in, when its tag says what it is
    here: bool | None = None    # that holder's switch: closed, or the pen is on the head; None: not known
    source: str = 'profile'     # profile: tools.toml; tag: its tag; stale: a tag from before a hand was there;
                                # declared: the user said what it is (rack.py); ignored: the user said to leave
                                # its holder alone (no colour goes to it, Use loaded skips it);
                                # plan: a pen of the job's plan (job.pens), T5 on: in no holder yet
    # A pen of the plan goes to the plotter one of two ways (profile.plan_pens): drawn by a tool
    # in a holder as it is (alias: the holder's tool id, a pen of the same kind and colour is
    # there), or swapped into a holder by hand mid-plot (swap: the holder), when that holder's
    # own pen is done.
    alias: str | None = None
    swap: int | None = None
    calibrate: bool = False     # swapped in: probed on the bed's sensor whatever its tag says
    press: float | None = None      # mm past first touch (machine.z_touch); None: z_down as it is
    press_max: float | None = None  # never more, whatever a job asks: fineliners are delicate
    tip: float | None = None        # mm, a needle tip's radius (fineliners): the touch strip finds where it drops off
                                    # a rim instead of a cone's ramp
    drop: float | None = None       # mm: a touch this deep has dropped off a rim (xytouch Settings.drop);
                                    # a short nib then a shoulder (Stabilo 88: tip 0.3, drop 0.8) reads the cliff
    pump: float | None = None       # mm past its touch a valve pen (Posca) is pushed to bring paint down, after its pick
    pumps: int = 5                  # (2026-11-20, PC-1MR: 1.0 mm took 120 g; live caps it at 1.0)
    pump_every: float | None = None # mm drawn between pumps (ink use, kept per tag: plot-data ink.json); None: at the pick only
    # (press, grams) as measured drawing on paper (pens.toml): a colour can ask for grams (T2@15g)
    force: list[tuple[float, float]] = []
    of: str | None = None       # a press of another tool (T2@0.06, T2@15g): drawn by it, no tool change
    rank: int = 0               # among a tool's presses: drawn in this order first (PCB passes: fill, edges)
    joins: bool = True          # paths that meet are drawn as one (False: PCB edges, cut at corners on purpose)
    # Live, a marker's ink on copper (PCB passes, Pcb's): the rest at a pen-down (s), mm drawn between primes
    # on the purge box, a stroke slow x its feed after slow_after mm, s from the last pass's end before this one
    dwell: float = 0.0
    redab: float | None = None
    slow_after: float | None = None
    slow: float = 1.0
    dry: float = 0.0
    # How it draws, whatever the pen: the job's `draw` sets them for every tool, its
    # tool_overrides for one (DRAW). A colour's own fill/stroke settings win over these.
    fill: Literal['hatch', 'crosshatch', 'concentric', 'none'] = 'hatch'
    angle: float = 45           # fills: degrees
    border: bool = True         # fills: outline the area too
    stroke: Literal['auto', 'centerline', 'width'] = 'auto'     # width: fill the stroke's area
    bleed: float = 0.0          # mm kept clear around what another tool (or a mask) draws on top
    layers: bool = False        # a darker ink over it doesn't cut it: it goes under (light first, dark over it)
    small: Literal['skip', 'warn', 'draw'] = 'skip'     # shapes too small or too dense for its line
    dense: Literal['exact', 'merge'] = 'exact'          # merge: small shapes whose inks touch, filled as one (ink.py)
    overdraw: Literal['cut', 'warn', 'draw'] = 'cut'    # lines over ink already on top of them (ink.py)
    tone: Literal['solid', 'screen'] = 'solid'          # fills: solid, or lines spaced to the colour's lightness (mix.py)

    @property
    def call(self):
        return self.macro or self.id

    @property
    def spacing(self):
        return self.width * (1 - self.overlap)

    @property
    def link_gap(self):
        return self.width / 2 if self.link is None else self.link

    def z_limits(self, machine):
        lo = machine.z_min if self.z_min is None else max(machine.z_min, self.z_min)
        hi = machine.z_max if self.z_max is None else min(machine.z_max, self.z_max)
        return lo, hi

    touches: ClassVar[bool] = True      # a laser doesn't: the play never comes into it
    draws: ClassVar[bool] = True        # a camera doesn't: nothing is painted with it
    inks: ClassVar[bool] = True         # a knife doesn't: nothing hides it, it hides nothing, no ink checks

    @property
    def pressed(self):
        '''The press used: press, never over press_max. None: no press, z_down.'''
        if self.press is None:
            return None
        return min(self.press, self.press_max) if self.press_max is not None else self.press

    def lift(self, ctx=None, at=None):
        '''How high over the surface a short hop between strokes goes, leaving
        from `at` (x, y): where the pen was pressed, and the play lifted the axis.'''
        raise NotImplementedError

    def engage(self, ctx, p):
        raise NotImplementedError

    def draw(self, ctx, pts):
        raise NotImplementedError

    def disengage(self, ctx):
        raise NotImplementedError


@kind('pen')
class Pen(Tool):
    kind: str = 'pen'
    z_down: float = 1.0         # over the surface, touching (as the test marks: Z1)
    hop: float = 1.2            # over z_down between strokes, the mesh applied.
                                # 2026-09-29, Stabilo on BED_5: 0.8 drags, 1.0 clears
    plunge_feed: float = 300

    def pen_z(self, ctx):
        '''Over the surface, drawing: z_touch less the press, or z_down.'''
        p = self.pressed
        return self.z_down if p is None or ctx is None else ctx.m.z_touch - p

    def rise(self, ctx, at=None):
        '''How far up from drawing until the tip has let go of the paper and is
        `clear` over it: the press, the clearance, and the play's lift at `at`.'''
        p = self.pressed
        if p is None or ctx is None:
            return self.hop
        play = ctx.m.play
        return p + play.clear + (play.extra(at, p) if at is not None else play.worst(p))

    def lift(self, ctx=None, at=None):
        return self.pen_z(ctx) + self.rise(ctx, at)

    def down(self, ctx, z):
        '''z of the tool drawing over a surface at z.'''
        return z + self.pen_z(ctx)

    def engage(self, ctx, p):
        ctx.g.line(z=ctx.clamp(self, self.down(ctx, p[2])), f=self.plunge_feed)

    def draw(self, ctx, pts):
        if type(self).down is not Pen.down:     # a kind's own heights (a pencil's wear): point by point
            for a, b in zip(pts[:-1], pts[1:]):
                ctx.drawn[self.id] = ctx.drawn.get(self.id, 0.0) + math.dist(a[:2], b[:2])
                ctx.g.line(x=b[0], y=b[1], z=ctx.clamp(self, self.down(ctx, b[2])), f=self.feed)
            return
        pts = np.asarray(pts, float)            # all at once: a picture's lines have hundreds of thousands
        ctx.drawn[self.id] = ctx.drawn.get(self.id, 0.0) + float(np.hypot(*np.diff(pts[:, :2], axis=0).T).sum())
        z = pts[1:, 2] + self.pen_z(ctx)
        lo, hi = self.z_limits(ctx.m)
        for v in z[(z < lo - 1e-9) | (z > hi + 1e-9)][:1]:
            ctx.clamp(self, float(v))           # says so
        ctx.g.polyline(np.column_stack([pts[1:, :2], np.clip(z, lo, hi)]), self.feed)

    def disengage(self, ctx):
        at = None if ctx.g.x is None or ctx.g.y is None else (ctx.g.x, ctx.g.y)
        ctx.g.rapid(z=ctx.clamp(self, ctx.g.z + self.rise(ctx, at)), f=ctx.m.feed_z)


@kind('pencil')
class Pencil(Pen):
    '''A pen whose lead wears: it goes lower the more it has drawn.'''
    kind: str = 'pencil'
    wear: float = 0.0           # mm lower per metre drawn

    def down(self, ctx, z):
        return z + self.pen_z(ctx) - self.wear * ctx.drawn.get(self.id, 0.0) / 1000


@kind('brush')
class Brush(Pen):
    '''A pen that runs dry: back to the paint well every `reload_every` mm.'''
    kind: str = 'brush'
    reload_every: float = 150
    well: tuple[float, float] = (100, 20)
    well_z: float = 0.5         # brush z in the well
    dips: int = 2

    def _load(self, ctx):
        return ctx.state.setdefault(self.id, {'load': 0.0})

    def reload(self, ctx, p):
        ctx.travel(self, (*self.well, 0.0))
        for _ in range(self.dips):
            ctx.g.line(z=ctx.clamp(self, self.well_z), f=self.plunge_feed)
            ctx.g.rapid(z=ctx.clamp(self, self.well_z + self.hop), f=ctx.m.feed_z)
        self._load(ctx)['load'] = self.reload_every
        ctx.travel(self, p)

    def engage(self, ctx, p):
        if self._load(ctx)['load'] <= 0:
            self.reload(ctx, p)
        super().engage(ctx, p)

    def draw(self, ctx, pts):
        load = self._load(ctx)
        for a, b in zip(pts[:-1], pts[1:]):
            a, b = np.asarray(a, float), np.asarray(b, float)
            # Dry part way along: draw up to there, reload, and carry on from there
            while math.dist(a[:2], b[:2]) > load['load']:
                t = load['load'] / math.dist(a[:2], b[:2])
                mid = a + (b - a) * t
                super().draw(ctx, [a, mid])
                self.disengage(ctx)
                self.reload(ctx, mid)
                super().engage(ctx, mid)
                a = mid
            super().draw(ctx, [a, b])
            load['load'] -= math.dist(a[:2], b[:2])


@kind('knife')
class Knife(Pen):
    '''A drag knife (knife.py): cuts the outlines of what it is given, never fills. The axis runs
    `d` ahead of the blade, round the corners; `passes` down to `depth` (mm past its touch, as a
    pen's press: the carriage is the spring, ~250 g/mm).'''
    kind: str = 'knife'
    width: float = 0.1
    feed: float = 600
    plunge_feed: float = 120
    blade: float = 45.0         # degrees, its edge to the paper (30, 45, 60: the cap's colour); the UI draws it
    d: float = 0.25             # mm the tip trails the axis (45° blade ~0.25, 60° ~0.5): measure it
    swivel: float = 15.0        # degrees: a sharper turn circles the corner, a softer one just goes on
    swivel_lift: float = 1.0    # without a score pass: of the press lifted while it circles a corner (1: at the
                                # touch). With one: corners at the score's depth (a blade lifted clear can't turn)
    depth: float = 0.2          # mm past the touch, the last pass (the crash watch's 150 g: ~0.6)
    passes: int = 2             # each this much deeper: depth / passes
    score: float = 0.02         # mm: a first pass this light, fast (score_feed): the blade still turns round,
    score_feed: float = 1500    # then the groove guides the deeper passes (user, 2026-11-20); 0: none
    ramp: float = 2.0           # mm a closed cut takes to go down; run again at full depth at its end
    overcut: float = 1.0        # mm past the ramp, so the piece comes free
    lead: float = 1.5           # mm an open cut starts before its start, going in: the blade lines up first
    avoid: list[float] = [0.0]  # headings (degrees, 0 = +X) never cut along: such stretches are cut backwards
    avoid_cone: float = 45.0    #   within this many degrees (2026-11-20: going +X the head digs in, every time; 30
                                #   let card 001 trip at a corner heading ~40° off +X)
    join: float = 0.3           # mm a split cut's run goes past its end, so the runs meet
    press_max: float | None = 0.45
    reach: float = 4.0          # mm over the paper its first touch starts: the blade sits lower than a pen
                                # (~2.5 under a Stabilo's tip, as screwed out): from 1.5 it would go in
    weed: float = 0.0           # mm: a ring this far round every cut shape (0: none), so the waste peels in small bits
    weed_grid: float = 0.0      # mm between chop lines across the waste, out to the weed box (0: none)
    weed_margin: float = 5.0    # mm the weed box reaches past the shapes (its edge is cut too)
    dx: float = 0.0             # mm the tip cuts off where the pens draw (the vernier, knife.py):
    dy: float = 0.0             # a coupling screw moves it
    # Cut by force (live only; the G-code file cuts by press): the blade digs in over the lead or ramp until
    # LIT reads dig_g, then rides the touched surface in seg-mm guarded moves, its press nudged toward ride_g,
    # stopped by LIT out of band = [lo, hi] (under: dig again, over: shallower). Press isn't force: the slip
    # at 19 g, a tented tape ~10 g/mm, card ~70 (2026-11-20). A material (materials.toml, T3@copper-tape)
    # sets these; T3@25g digs at 25 g.
    cut: Literal['press', 'force'] = 'press'
    material: str | None = None     # its materials.toml key, for the logs and the UI
    dig_g: float = 12.0         # grams the dig stops at: the blade is in
    ride_g: float | None = None # grams the ride aims for; None: dig_g
    band: tuple[float, float] = (5.0, 45.0)     # grams; out of it a ride's segment stops
    dig_max: float = 0.6        # mm under the touch at most (a dig that never reaches dig_g rides there)
    dig_feed: float = 60        # mm/min
    ride_feed: float = 120
    seg: float = 2.0            # mm of path per guarded move
    nudge: float = 0.1          # mm the ride's press moves at most per segment (and eases over the band)
    stiff: float | None = None  # g/mm, how much press a gram is worth; None: as read (grams / press)
    ride_above: float = 0.05    # mm the ride may go over the touch: a touch triggers at a few grams (2026-11-21: 4 g
                                # wanted, 6-8 g at press 0 on copper)
    redig_max: int = 6          # digs again a cut may take before it is left (the next pass cuts it)
    rides: int = 1              # force: passes along the cut (the press `passes` don't count)

    inks: ClassVar[bool] = False

    def model_post_init(self, _):
        # Outlines on their line, whatever a job's `draw` says for the pens
        for k, v in (('fill', 'none'), ('stroke', 'centerline'), ('small', 'draw'), ('overdraw', 'draw'),
                     ('bleed', 0.0), ('layers', False), ('dense', 'exact'), ('tone', 'solid')):
            object.__setattr__(self, k, v)


@kind('laser')
class Laser(Tool):
    '''Stays at its focus over the surface, on while drawing.'''
    kind: str = 'laser'
    focus: float = 5.0
    power: int = 255
    on: str = 'M3 S{power}'
    off: str = 'M5'

    touches: ClassVar[bool] = False

    def lift(self, ctx=None, at=None):
        return self.focus

    def engage(self, ctx, p):
        ctx.g.rapid(z=ctx.clamp(self, p[2] + self.focus), f=ctx.m.feed_z)
        ctx.g.raw(self.on.format(power=self.power), moves=False)

    def draw(self, ctx, pts):
        for b in pts[1:]:
            ctx.g.line(x=b[0], y=b[1], z=ctx.clamp(self, b[2] + self.focus), f=self.feed)

    def disengage(self, ctx):
        ctx.g.raw(self.off, moves=False)


@kind('camera')
class Camera(Tool):
    """A camera on a tool, for scanning (limn_cam/scan.py): it neither draws nor
    touches. Its heights are the machine's own Z, no mesh and no tag dz (they are
    cleared once it is picked up): Z8 is home. It moves sideways only at
    `clear_z` or higher, clear of everything raised on the bed, and goes down
    only over the spot it shoots, never under `z_min` (4 unless its library entry
    says). It is focused by height: at `focus_z` what lies on the bed is
    sharpest, and one shot takes `fov` mm."""
    kind: str = 'camera'
    webcam: str = ''                    # its name in Moonraker's webcams
    fov: tuple[float, float] = (16.0, 9.0)      # mm across the image (its x) and down it (its y), at focus_z
    clear_z: float = 7.5                # moving sideways: clear of the bed's raised parts (home is Z8)
    focus_z: float = 7.5                # until found: as high as it travels
    turn: float = 0.0                   # degrees the image is turned from the machine's axes
    center: tuple[float, float] = (0.0, 0.0)    # mm from the tool point to the image's middle: a pen
                                                # draws where the camera sees at x, y by going to x, y
    settle: float = 0.4                 # s still before a shot (the tether, the frame the stream has queued)
    fixed: bool = False                 # on the carriage for good (the endoscope, its URL in the settings): never
                                        # picked up, its Z never moved: the plot tool takes the position as it is
    moves_z: bool = True                # False: Z carries the pen, not this camera (the tool camera): never moved for it
    on_head: bool = False               # part of the carriage, no tool (the tool camera): zones for a carried tool don't
                                        # bind it, once no tool is carried (checked before its jobs)
    touches: ClassVar[bool] = False
    draws: ClassVar[bool] = False
    Z_TOP: ClassVar[float] = 9.8        # the Z axis's position_max 10, less a little

    def lift(self, ctx=None, at=None):
        return self.clear_z

    def z_limits(self, machine=None):
        """Machine Z, not the plot's G-code limits (those leave room for a pen's dz)."""
        lo = 4.0 if self.z_min is None else self.z_min
        hi = self.Z_TOP if self.z_max is None else min(self.z_max, self.Z_TOP)
        return lo, hi
