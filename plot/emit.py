# Limn plot - the G-code of a job
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# Tool by tool, nearest path next, over all objects. Between strokes the
# tool travels:
# - short hops (under hop_distance) at the tool's lift over the surface,
# - longer ones at least at z_travel,
# - over a zone or an object that is in the way, `clearance` above its top,
# - off the paper (the draw area), or leaving it, at least at safe_z: the pen
#   is never under safe_z off the paper. Drawings are clipped to the paper,
#   and every move written is checked for it (Result.unsafe),
# - never above z_max: a travel that would need to is a problem.
# It goes up where it is, across, and down only where it arrives.
# Every z is kept inside the machine's and the tool's z limits; a z that had
# to be clamped is a problem too.
import collections
import math
import os
import multiprocessing
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from .gcode import Writer, num
from .order import improve, join, order
from . import ink, knife, poster, svg
from .preview import parse, stats
from .profile import clear_area, holder_tools, load_machine, load_pens, load_tools, plan_pens, press_variants, reach, with_tags
from .slicer import PCB_EDGE, Cache, cut, goes_under, lightness, pcb_fill, slice_object
from .tools import DRAW

KEEP_OUT = math.inf


class ZoneObstacle:
    def __init__(self, zone):
        self.name = zone.name
        self.poly = box(*zone.rect)
        self.z = KEEP_OUT if zone.z is None else zone.z

    def top(self, geom):
        return self.z if self.poly.intersects(geom) else None


class ObjectObstacle:
    '''A placed object that isn't flat: travels go clear of its surface.'''

    def __init__(self, obj, surface, placement=None):
        self.name = obj.id
        self.placement = placement or obj.placement
        self.surface = surface
        fp = np.asarray(surface.footprint.exterior.coords)
        self.poly = Polygon(self.placement.apply(fp)[:, :2])

    def top(self, geom):
        if not self.poly.intersects(geom):
            return None
        pts = self.placement.local(np.asarray(geom.coords)[:, :2])
        a, b = pts[0], pts[-1]
        return self.surface.max_along(a, b)


def on_paper(machine, p):
    '''Whether the point (x, y, ..) is on the paper: the draw area. None: not known.'''
    if p[0] is None or p[1] is None:
        return False
    x0, y0, x1, y1 = machine.draw_area
    return x0 - 1e-6 <= p[0] <= x1 + 1e-6 and y0 - 1e-6 <= p[1] <= y1 + 1e-6


def clip(pts, rect):
    '''The parts of the polyline `pts` (n, 3) inside `rect`, z carried along.'''
    x0, y0, x1, y1 = rect
    if len(pts) == 1:
        inside = x0 <= pts[0][0] <= x1 and y0 <= pts[0][1] <= y1
        return [pts] if inside else []
    parts, cur = [], []
    for a, b in zip(pts[:-1], pts[1:]):
        d = b - a
        t0, t1 = 0.0, 1.0
        for p, q in ((-d[0], a[0] - x0), (d[0], x1 - a[0]), (-d[1], a[1] - y0), (d[1], y1 - a[1])):
            if abs(p) < 1e-12:
                if q < 0:
                    t0, t1 = 1.0, 0.0
            elif p < 0:
                t0 = max(t0, q / p)
            else:
                t1 = min(t1, q / p)
        if t0 > t1:                                 # all of it off the paper
            if len(cur) > 1:
                parts.append(np.array(cur))
            cur = []
            continue
        s, e = a + d * t0, a + d * t1
        if not cur or np.abs(cur[-1] - s).max() > 1e-9:
            if len(cur) > 1:
                parts.append(np.array(cur))
            cur = [s]
        cur.append(e)
        if t1 < 1.0:                                # leaves the paper here
            parts.append(np.array(cur))
            cur = []
    if len(cur) > 1:
        parts.append(np.array(cur))
    return [p for p in parts if np.abs(p[-1] - p[0]).max() > 1e-9 or len(p) > 2]


def unsafe(machine, moves):
    '''The moves that go under safe_z off the paper, or that can't be told not to.'''
    out = []
    for a, b in moves:
        if a[2] is None or b[2] is None or None in a[:2] or None in b[:2]:
            out.append(f'a move to ({b[0]}, {b[1]}, {b[2]}) from where a macro left the tool: '
                       f'its height off the paper is not known')
        elif not (on_paper(machine, a) and on_paper(machine, b)) and min(a[2], b[2]) < machine.safe_z - 1e-9:
            p = b if not on_paper(machine, b) else a
            out.append(f'the tool goes to z {num(min(a[2], b[2]))} at ({num(p[0])}, {num(p[1])}), off the paper: '
                       f'under safe_z {num(machine.safe_z)}')
    return out


class Planner:
    def __init__(self, machine, obstacles=()):
        self.m = machine
        self.obstacles = list(obstacles)

    def off_paper(self, here, to):
        return here is None or not on_paper(self.m, here) or not on_paper(self.m, to)

    def z_for(self, here, to, lo):
        '''z to travel from `here` (None: unknown) to `to` at, at least `lo`; and why not.'''
        m, why = self.m, []
        if here is None:
            z, geom = max(lo, m.z_travel), Point(to[:2])
        else:
            d = math.dist(here[:2], to[:2])
            z = lo if d <= m.hop_distance else max(lo, m.z_travel)
            geom = LineString([here[:2], to[:2]]) if d > 0 else Point(to[:2])
        if self.off_paper(here, to):
            z = max(z, m.safe_z)
        for ob in self.obstacles:
            top = ob.top(geom)
            if top is None:
                continue
            if top == KEEP_OUT:
                why.append(f'a travel to ({num(to[0])}, {num(to[1])}) crosses {ob.name}, keep out')
                continue
            z = max(z, top + m.clearance)
        if z > m.z_max + 1e-9:
            why.append(f'a travel to ({num(to[0])}, {num(to[1])}) needs z {num(z)}, over z_max {num(m.z_max)}')
            z = m.z_max
        return z, why


class Emitter:
    '''What the tools see (tools.py): g, m, clamp(), travel(), drawn, state.'''

    def __init__(self, machine, planner):
        self.m = machine
        self.g = Writer()
        self.planner = planner
        self.drawn = {}             # mm drawn per tool
        self.state = {}             # the tools' own
        self.problems = []
        self.surface_z = 0.0

    def problem(self, text):
        if text not in self.problems:
            self.problems.append(text)

    def clamp(self, tool, z):
        lo, hi = tool.z_limits(self.m)
        if z < lo - 1e-9 or z > hi + 1e-9:
            self.problem(f'{tool.id}: z {num(z)} outside its limits [{num(lo)}, {num(hi)}], clamped')
        return min(max(z, lo), hi)

    def travel(self, tool, p):
        g, m = self.g, self.m
        here = None if g.x is None or g.y is None else (g.x, g.y)
        lo = max(self.surface_z, p[2]) + tool.lift(self, here)
        z, why = self.planner.z_for(here, p, lo)
        for w in why:
            self.problem(w)
        z = self.clamp(tool, z)
        if self.planner.off_paper(here, p) and z < m.safe_z:
            z = m.safe_z                    # the tool's own limits don't take it under safe_z
            if z > m.z_max + 1e-9:
                self.problem(f'safe_z {num(m.safe_z)} is over z_max {num(m.z_max)}')
        if g.z is None or z > g.z:
            g.rapid(z=z, f=m.feed_z)
        g.rapid(x=p[0], y=p[1], f=m.feed_travel)
        if g.z > z:
            g.rapid(z=z, f=m.feed_z)
        self.surface_z = p[2]

    def stroke(self, tool, pts):
        self.travel(tool, pts[0])
        tool.engage(self, pts[0])
        tool.draw(self, pts)
        tool.disengage(self)
        self.surface_z = pts[-1][2]


@dataclass
class Result:
    gcode: str
    problems: list[str] = field(default_factory=list)
    stats: dict = field(default_factory=dict)
    unsafe: list[str] = field(default_factory=list)     # it must not be sent to the plotter
    sim: object = None          # preview.Sim: the G-code read back
    plan: list = field(default_factory=list)    # the steps, in order: start, swap (by hand), tool, end
    layout: object = None       # a poster's: poster.Layout
    sheets: list = field(default_factory=list)  # a poster's sheets as plotted: {n, first, last} G-code lines
    # plot.live's: {tool, call, press, feed, swap, z, paths} per tool in order, paths as drawn (xy lists)
    steps: list = field(default_factory=list)
    calls: dict = field(default_factory=dict)   # holder -> what picks its tool up (T2): a step can be sent there


def _fields(machine, tool, tools):
    digits = ''.join(c for c in (tool.call if tool.swap else tool.id) if c.isdigit())
    # {prepare}: once the tool is picked up, before its offsets are applied: probed on the bed's
    # sensor when its tag has no offsets (or it was swapped in to be), primed in the wipe area
    prepare = 'TOOL_PREPARE CALIBRATE=' + ('1' if tool.calibrate else 'auto') + f' PRIME={int(machine.prime and tool.inks)}'
    return {'tool': tool, 'machine': machine, 'index': digits or '0',
            'mesh': f' MESH={machine.mesh}' if machine.mesh else '', 'prepare': prepare if tool.touches else ''}


def swaps(machine, tools, used, problems):
    '''The plan pens swapped into a holder by hand (profile.plan_pens): each gets its holder,
    one picked when the job leaves it (a holder whose pen this plot doesn't use, else the one
    whose pen is done first), and comes after that holder's own pen and the swaps before it.
    -> (tools, the order they draw in).'''
    real = holder_tools(tools, machine.holders)         # holder -> its tool
    out = dict(tools)
    into = {}                                           # holder -> the plan pens swapped into it
    for tid in used:
        t = tools[tid]
        if t.source != 'plan' or t.alias or t.of:
            continue
        h = t.swap
        if h is None:
            def cost(h):
                own = tools[real[h]]
                return (not own.draws, real[h] in used, used.index(real[h]) if real[h] in used else 0,
                        len(into.get(h, [])), machine.holders.index(h))
            if not real:
                problems.append(f'{tid}: no holder to swap it into')
                continue
            h = min(real, key=cost)
        into.setdefault(h, []).append(tid)
        out[tid] = t.model_copy(update={'swap': h, 'holder': h, 'macro': tools[real[h]].call if h in real else None})
    order, left = [], list(used)
    while left:                                         # each in its order, once what must go first went
        for tid in left:
            t = out[tid]
            if not t.swap:
                break
            first = [real.get(t.swap)] + into[t.swap][:into[t.swap].index(tid)]
            if all(f not in left for f in first):
                break
        else:
            tid = left[0]
        left.remove(tid)
        order.append(tid)
    return out, order


def clip_out(pts, rect):
    '''The parts of the polyline `pts` (n, 3) outside `rect`: clip's complement.'''
    parts, cur = [], []

    def flush():
        if len(cur) > 1:
            parts.append(np.array(cur))

    for a, b in zip(pts[:-1], pts[1:]):
        inner = clip(np.array([a, b]), rect)
        if not inner:
            cur = cur or [a]
            cur.append(b)
            continue
        s, e = inner[0][0], inner[0][-1]
        if np.abs(s - a).max() > 1e-9:
            cur = cur or [a]
            cur.append(s)
        flush()
        cur = [e, b] if np.abs(e - b).max() > 1e-9 else []
    flush()
    return parts


def _on_paper(machine, oid, tid, paths, placement, problems, quiet=False):
    '''The paths placed, and clipped to the paper less the zones on it (a frame's cutouts);
    a problem when that cut any (not `quiet`: a poster's sheets cut every drawing that goes on
    to the next).'''
    if not paths:
        return []
    starts = np.cumsum([0] + [len(p) for p in paths[:-1]])
    pts = placement.apply(np.vstack(paths))     # all at once: a picture's lines are tens of thousands
    x0, y0, x1, y1 = machine.draw_area
    bad = ((pts[:, 0] < x0 - 1e-6) | (pts[:, 0] > x1 + 1e-6) | (pts[:, 1] < y0 - 1e-6) | (pts[:, 1] > y1 + 1e-6))
    holes = [z.rect for z in machine.zones
             if z.rect[0] < x1 and z.rect[2] > x0 and z.rect[1] < y1 and z.rect[3] > y0]
    for zx0, zy0, zx1, zy1 in holes:
        bad |= (pts[:, 0] > zx0) & (pts[:, 0] < zx1) & (pts[:, 1] > zy0) & (pts[:, 1] < zy1)
    off = np.logical_or.reduceat(bad, starts)
    out = []
    for p, cut_, a in zip(np.split(pts, starts[1:]), off, starts):
        if not cut_:
            out.append(p)
            continue
        if not quiet and not any(q.startswith(f'{oid}: {tid} draws') for q in problems):
            x, y = pts[a + int(np.argmax(bad[a:a + len(p)])), :2]
            problems.append(f'{oid}: {tid} draws at ({num(x)}, {num(y)}), outside the draw area '
                            f'{list(machine.draw_area)}: only the part on the paper is drawn')
        kept = clip(p, machine.draw_area)
        for h in holes:
            kept = [q for k in kept for q in clip_out(k, h)]
        out += kept
    return out


def _placed(geom, src, dst):
    '''geom in the coordinates of a drawing placed at `src`, in those of one at `dst`.'''
    g = affinity.translate(affinity.rotate(geom, src.rotate, origin=(0, 0)), src.x, src.y)
    return affinity.rotate(affinity.translate(g, -dst.x, -dst.y), -dst.rotate, origin=(0, 0))


def hidden(job, tools, sliced):
    '''Drawings hide what is under them, like the SVGs do inside one: the later in the
    job (sent to the front) over the earlier, where they paint opaque (occlude on).
    -> {object id: {tool: the area of it hidden, its own mm}}, kept the tool's bleed
    clear of what another tool (or a mask) draws over it.'''
    out = {}
    objs = job.objects
    for i, lo in enumerate(objs):
        s = sliced[lo.id]
        if not s.paths or not s.bounds:
            continue
        x0, y0, x1, y1 = s.bounds
        mine = box(x0, y0, x1, y1)
        tops = []
        for hi in objs[i + 1:]:
            if not hi.occlude:
                continue
            for t, geom in sliced[hi.id].cover.items():
                g = _placed(geom, hi.placement, lo.placement)
                if g.intersects(mine):
                    tops.append((t, g))
        if not tops:
            continue
        hide = {}
        for tid in s.paths:
            tool = tools.get(tid)
            if tool is not None and not tool.inks:
                continue                        # a cut goes through what is drawn over it
            bleed = tool.bleed if tool is not None else 0
            gs = [g.buffer(bleed) if bleed > 0 and t != tid else g for t, g in tops
                  if not goes_under(tool, tools.get(t))]
            if gs:
                hide[tid] = unary_union(gs)
        out[lo.id] = hide
    return out


def drawing_order(s, tid, budget):
    '''The slice's paths of a tool in the order they are drawn, object mm: kept on the
    slice (cached with it), as moving or turning a drawing doesn't change how far apart
    its paths are. Nearest next from its corner, then improved for `budget` seconds.'''
    k = (tid, budget)
    if tid in s.keep:
        return s.paths[tid]
    if k not in s.orders:
        start = s.bounds[:2] if s.bounds else (0, 0)
        s.orders[k] = improve(order(s.paths[tid], start), start, budget)
    return s.orders[k]


def counts(job, sliced):
    out = {}
    for obj in job.objects:
        for tid, paths in sliced[obj.id].paths.items():
            out[tid] = out.get(tid, 0) + len(paths)
    return out


def reaching(s, tid, budget, placement, rect):
    '''Which of the slice's paths of a tool (in drawing order) can reach `rect` (bed mm) as the
    drawing is placed: their boxes (object mm, kept on the slice) against the rect brought into
    the drawing's frame. A poster's sheet only places and clips those.'''
    k = ('boxes', tid, budget)
    if k not in s.orders:
        ps = drawing_order(s, tid, budget)
        s.orders[k] = np.array([[p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max()] for p in ps]) \
            if ps else np.zeros((0, 4))
    b = s.orders[k]
    x0, y0, x1, y1 = rect
    c = placement.local([[x0, y0], [x1, y0], [x1, y1], [x0, y1]])
    lx0, ly0 = c.min(axis=0) - 1e-6
    lx1, ly1 = c.max(axis=0) + 1e-6
    return np.flatnonzero((b[:, 2] >= lx0) & (b[:, 0] <= lx1) & (b[:, 3] >= ly0) & (b[:, 1] <= ly1))


def chain(blocks, start):
    '''Blocks of paths in their order, one after another: the nearest next, drawn from
    its last path back when that end is nearer.'''
    out, pos, left = [], np.asarray(start[:2], float), [b for b in blocks if b]
    while left:
        d = [(min(math.dist(pos, b[0][0, :2]), math.dist(pos, b[-1][-1, :2])), i) for i, b in enumerate(left)]
        b = left.pop(min(d)[1])
        if math.dist(pos, b[-1][-1, :2]) < math.dist(pos, b[0][0, :2]):
            b = [p[::-1] for p in reversed(b)]
        out += b
        pos = b[-1][-1, :2]
    return out


def cut_passes(e, tool, step, steps, blocks, start):
    '''A knife's cuts (knife.py), pass by pass: a step each (live: no tool change between them,
    paths as [x, y, lift]: the ramp over the pass's press), the G-code the same.'''
    g = e.g
    if tool.cut == 'force':
        return force_passes(e, tool, step, steps, blocks, start)
    paths = [p for b in blocks for p in b]
    for k, (press, cuts) in enumerate(knife.plan(paths + knife.weeding(paths, tool), tool, start)):
        t = tool.model_copy(update={'press': press, 'feed': knife.feed(tool, k)})
        g.comment(f'pass {k + 1}: press {num(press)}')
        st = {**step, 'press': press, 'feed': t.feed, 'pass': k + 1, 'paths': [], 'dxy': (tool.dx, tool.dy), 'inks': False,
              'length_from': tool.reach}
        steps.append(st)
        for axis, lift in cuts:
            p = np.column_stack([axis[:, :2] - (tool.dx, tool.dy), axis[:, 2] + lift])     # live: Live.at
            e.stroke(t, p)
            st['paths'].append(np.round(np.column_stack([axis[:, :2], lift]), 4).tolist())
            st['z'] = max(st['z'], float(np.abs(axis[:, 2]).max()))


def force_passes(e, tool, step, steps, blocks, start):
    '''A knife cutting by force: a step per ride, paths [x, y, dig fraction, arc] (knife.plan_force), its
    settings in step['force'] for live (Live.ride). The G-code can't feel: it cuts the same paths by press
    (depth, the ramp as a lift), so a file run is the press cut.'''
    press = tool.depth if tool.press_max is None else min(tool.depth, tool.press_max)
    t = tool.model_copy(update={'press': press})
    paths = [p for b in blocks for p in b]
    for k, cuts in enumerate(knife.plan_force(paths + knife.weeding(paths, tool), tool, start)):
        e.g.comment(f'ride {k + 1}: by force {tool.material or ""} dig {num(tool.dig_g)} g (this file: press {num(press)})')
        st = {**step, 'press': press, 'feed': tool.ride_feed, 'pass': k + 1, 'paths': [], 'dxy': (tool.dx, tool.dy),
              'inks': False, 'length_from': tool.reach, 'force': knife.force(tool)}
        steps.append(st)
        for c in cuts:
            e.stroke(t, np.column_stack([c[:, :2] - (tool.dx, tool.dy), c[:, 2] * press]))
            st['paths'].append(np.round(c, 4).tolist())


def mesh_box(machine, by_tool, margin=3.0, pitch=15.0, least=10.0):
    '''The start's {mesh_min} {mesh_max} {mesh_count} {mesh_center}: a box around what is
    drawn, `margin` over it, inside the draw area, at least `least` mm a side, a point every
    `pitch` mm or so (4 to 7 a side).'''
    pts = [p[:, :2] for bs in by_tool.values() for b in bs for p in b if len(p)]
    if not pts:
        return {}
    pts = np.concatenate(pts)
    lo, hi = pts.min(axis=0) - margin, pts.max(axis=0) + margin
    a0, a1 = np.array(machine.draw_area[:2], float), np.array(machine.draw_area[2:], float)
    side = np.maximum(hi - lo, least)
    mid = (lo + hi) / 2
    lo, hi = np.maximum(mid - side / 2, a0), np.minimum(mid + side / 2, a1)
    n = np.clip(np.ceil((hi - lo) / pitch) + 1, 4, 7).astype(int)
    c = (lo + hi) / 2
    return {'mesh_min': f'{lo[0]:.1f},{lo[1]:.1f}', 'mesh_max': f'{hi[0]:.1f},{hi[1]:.1f}',
            'mesh_count': f'{n[0]},{n[1]}', 'mesh_center': f'X{c[0]:.1f} Y{c[1]:.1f}'}


def emit(job, machine, tools, sliced, marks=None, quiet=False, count=None) -> Result:
    '''marks: paths (bed mm, (n, 3)) the darkest pen it uses draws too, a poster sheet's crop marks.
    quiet: a poster's sheet: drawings cut by the paper's edge are not a problem, and only their
    paths that reach the paper are placed. count: paths of each tool, over the whole poster (its
    ordering time is shared out by them: every sheet orders a drawing the same, once).'''
    problems = []
    by_tool: dict[str, list[list[np.ndarray]]] = {}     # tool -> each drawing's paths, in order
    obstacles = [ZoneObstacle(z) for z in machine.zones]
    under = hidden(job, tools, sliced)
    if count is None:           # paths of each tool: its ordering time is shared out by them
        count = counts(job, sliced)
    for obj in job.objects:
        s = sliced[obj.id]
        problems += [p for p in s.problems if p not in problems]
        if s.surface.max_z > 0:
            obstacles.append(ObjectObstacle(obj, s.surface, job.placement_of(obj)))
        for tid in s.paths:
            if tid not in tools:
                problems.append(f'{obj.id}: no tool {tid}')
                continue
            if not tools[tid].draws:
                problems.append(f'{obj.id}: {tid} is a {tools[tid].kind}, it doesn\'t draw: not drawn')
                continue
            budget = round(machine.order_time * len(s.paths[tid]) / count[tid], 3)
            paths = drawing_order(s, tid, budget)
            if quiet:
                paths = [paths[i] for i in reaching(s, tid, budget, obj.placement, machine.draw_area)]
                if not paths:
                    continue
            if tid in under.get(obj.id, {}):        # cut in order: the pieces stay in it
                paths = [s.surface.drape(p) for p in cut([p[:, :2] for p in paths], under[obj.id][tid])]
            placed = _on_paper(machine, obj.id, tid, paths, job.placement_of(obj), problems, quiet)
            by_tool.setdefault(tools[tid].alias or tid, []).append(placed)     # a plan pen a holder has: its tool

    # The order asked for (the Layers panel; a plan pen a holder has: its tool), else light first:
    # where inks overlap uncut (text in a line font over a fill) the dark goes over the light
    by_tool = {t: bs for t, bs in by_tool.items() if any(bs)}
    if marks and by_tool:
        dark = min(by_tool, key=lambda t: lightness(tools[t].color))
        by_tool[dark].append(list(marks))
    if job.tool_order:
        first = list(dict.fromkeys(tools[t].alias or t if t in tools else t for t in job.tool_order))
    else:
        first = sorted(tools, key=lambda t: -lightness(tools[t].color))
    used = [t for t in first if by_tool.get(t)] + [t for t in by_tool if t not in first]
    if any(tools[t].layers for t in used):
        used.sort(key=lambda t: -lightness(tools[t].color))     # light first: the slice drew it whole, under
    # a tool's presses (T2@0.06) right after it, lightest first (a knife's forces too): drawn by it, no tool change
    bases = list(dict.fromkeys(tools[t].of or t for t in used))
    used = [t for b in bases for t in sorted((u for u in used if (tools[u].of or u) == b),
                                             key=lambda u: (tools[u].of is not None, tools[u].rank, tools[u].pressed or 0,
                                                            getattr(tools[u], 'dig_g', 0) if getattr(tools[u], 'cut', '') == 'force' else 0))]
    used = [t for t in used if tools[t].inks] + [t for t in used if not tools[t].inks]     # the knife after every pen
    tools, used = swaps(machine, tools, used, problems)
    e = Emitter(machine, Planner(machine, obstacles))
    g = e.g
    g.comment('limn-plot 1')
    for tid in used:
        t = tools[tid]
        g.comment(f'tool {tid}: {t.kind} {t.name!r} {num(t.width)}mm {t.color}'
                  + (f' press {num(t.pressed)}' if t.pressed is not None else '')
                  + (f', swapped into holder {t.swap} by hand' if t.swap else ''))
        if t.press is not None and t.press_max is not None and t.press > t.press_max:
            problems.append(f'{tid} asks for a press of {num(t.press)}, its pen takes {num(t.press_max)} at most: '
                            f'{num(t.press_max)} it is')
    if not used:
        problems.append('nothing to draw')
        return Result(g.text(), problems)
    if '{prepare}' not in machine.tool_begin and machine.prime:
        problems.append('the machine\'s tool_begin has no {prepare}: the pens are not primed (nor probed when new)')

    plan = [{'kind': 'start', 'line': len(g.lines) + 1}]
    steps = []
    drawn = []                  # (tool, path) as written: the ink check's
    g.raw(machine.start.format(**_fields(machine, tools[tools[used[0]].of or used[0]], tools),
                               **mesh_box(machine, by_tool), stamp=time.strftime('%Y%m%d-%H%M%S')))
    held = {h: t for h, t in holder_tools(tools, machine.holders).items()}     # what each holder has now
    home = {t: h for h, t in held.items()}      # tool -> its holder
    for i, tid in enumerate(used):
        tool = tools[tid]
        b = tool.of or tid                      # the tool that picks it up: a press variant's own
        pick = tools[b]
        same = i > 0 and (tools[used[i - 1]].of or used[i - 1]) == b
        if same:
            g.comment(f'--- {tid}: press {num(tool.pressed)}')
        else:
            if pick.swap:
                out = tools.get(held.get(pick.swap))
                g.comment(f'--- swap: holder {pick.swap} gets {b} {pick.name}' + (f' for {out.name}' if out else ''))
                plan.append({'kind': 'swap', 'tool': b, 'holder': pick.swap, 'out': out.id if out else None,
                             'out_name': out.name if out else '', 'line': len(g.lines) + 1})
                name = ''.join(c for c in pick.name if c not in '"#;\n')[:20]
                g.raw('UNDOCK\n' + f'TOOL_SWAP T={pick.swap}' + (f' PEN={pick.pen}' if pick.pen else '')
                      + f' COLOR={pick.color.lstrip("#")} NAME="{name}"' + (' CALIBRATE=1' if pick.calibrate else ''))
                held[pick.swap] = b
            g.comment(f'--- {tid} {tool.name}')
            plan.append({'kind': 'tool', 'tool': tid, 'holder': pick.holder, 'line': len(g.lines) + 1,
                         'aliases': [p for p, t in tools.items() if t.alias == b],
                         'prime': machine.prime and pick.inks and '{prepare}' in (pick.begin or machine.tool_begin)})
            g.raw((pick.begin or machine.tool_begin).format(**_fields(machine, pick, tools)))
        g.comment(f'tool {tid}')                # the preview: drawn by this tool, whatever macro picked it up
        if not same:
            g.at(*machine.park)
            e.surface_z = 0.0
        start = (g.x, g.y) if same and g.x is not None else machine.park[:2]
        step = {'tool': tid, 'call': pick.call, 'holder': pick.swap or home.get(b) or pick.holder, 'press': tool.pressed, 'feed': getattr(tool, 'feed', None),
                'tip': tool.tip, 'drop': tool.drop, 'pump': tool.pump, 'pumps': tool.pumps, 'pump_every': tool.pump_every, 'swap': pick.swap, 'name': pick.name, 'kind': tool.kind, 'z': 0.0, 'paths': [],
                'base': b, 'aliases': [p for p, t in tools.items() if t.alias == b], 'pen': pick.pen, 'color': pick.color,
                'purge': list(job.purge) if job.purge and tool.inks else None,
                'paper': list(job.paper_purge) if job.paper_purge and job.purge and tool.inks else None,
                'dwell': tool.dwell, 'redab': tool.redab, 'slow_after': tool.slow_after, 'slow': tool.slow, 'dry': tool.dry}
        if not tool.inks:
            cut_passes(e, tool, step, steps, by_tool[tid], start)
        else:
            steps.append(step)
            ordered = chain(by_tool[tid], start)
            for p in (join(ordered, link=tool.link_gap) if tool.joins else ordered):
                e.stroke(tool, p)
                drawn.append((tid, p))
                step['paths'].append(np.round(p[:, :2], 4).tolist())
                step['z'] = max(step['z'], float(np.abs(p[:, 2]).max()))
        if i + 1 < len(used) and (tools[used[i + 1]].of or used[i + 1]) == b:
            continue                            # its next press: no tool change
        g.rapid(z=e.clamp(tool, max(g.z, min(machine.z_travel, machine.z_max))), f=machine.feed_z)
        end = pick.end if pick.end is not None else machine.tool_end
        if end.strip():
            g.raw(end.format(**_fields(machine, pick, tools)))
    plan.append({'kind': 'end', 'line': len(g.lines) + 1})
    g.raw(machine.end.format(**_fields(machine, tools[used[-1]], tools)))
    text = g.text()
    sim = parse(text)
    x0, y0, x1, y1 = reach(machine)
    ends = sim.segs[:, 3:5]
    bad = (ends[:, 0] < x0 - 1e-6) | (ends[:, 0] > x1 + 1e-6) | (ends[:, 1] < y0 - 1e-6) | (ends[:, 1] > y1 + 1e-6)
    if bad.any():
        x, y = ends[bad][0]
        problems.append(f'a move to ({num(x)}, {num(y)}) is within {num(machine.tool_max_dxy)} of the travel limits: '
                        f'with a tool\'s offset Klipper could refuse it ({int(bad.sum())} such moves)')
    bad = unsafe(machine, g.moves)
    if bad:
        problems.append(f'UNSAFE, not for the plotter: {bad[0]}' + (f' (and {len(bad) - 1} more)' if len(bad) > 1 else ''))
    st = stats(sim, machine, tools)
    # The ink as it goes on the paper: too much of it in one spot, or two inks meeting (ink.py)
    ink_problems, st['ink'] = ink.check(drawn, {k: v for k, v in tools.items() if v.draws and v.inks}, goes_under)
    problems += ink_problems
    for step in plan:
        if step['kind'] == 'tool':
            step.update(st['tools'].get(step['tool'], {'draw_mm': 0.0, 'strokes': 0, 'time_s': 0.0}))
    calls = {h: tools[t].call for h, t in holder_tools(tools, machine.holders).items()}
    return Result(text, problems + e.problems, st, bad, sim, plan, steps=steps, calls=calls)


def _near(job, name):
    p = job.root / name
    return str(p) if p.suffix == '.toml' and p.exists() else name


def job_machine(job):
    '''The job's machine with its overrides, no tools (2026-11-24: load() without the tags read the
    profile's T1, a pen, while a knife's tag made it T1@8g: every call wanting the machine failed).'''
    return load_machine(_near(job, job.machine), job.machine_overrides)


def load(job, tags=None):
    '''The job's machine and tools, with its overrides. tags: printer.limn.tools, what the
    tools' tags say they are (with_tags). Then the job's own pens (plan_pens): one a holder
    has is that holder's tool as it is, tuning and all.'''
    def near(name):
        return _near(job, name)
    machine = job_machine(job)
    tools = load_tools(near(job.tools))
    pens = load_pens()
    if tags:
        tools = with_tags(tools, pens, tags, machine.holders)
    bad = set(job.draw) - set(DRAW)
    if bad:
        raise ValueError(f'draw: no setting {", ".join(sorted(bad))} (there are {", ".join(DRAW)})')
    draw = {k: v for k, v in job.draw.items() if v is not None}

    def tuned(tools, only=None):
        if draw:
            tools = {tid: type(t)(**{**t.model_dump(), **{k: v for k, v in draw.items() if k in type(t).model_fields}})
                     if only is None or tid in only else t for tid, t in tools.items()}
        for tid, over in job.tool_overrides.items():
            if tid in tools and over and (only is None or tid in only):
                if 'press_max' in over:
                    raise ValueError(f'{tid}: press_max comes from the pen library, a job cannot raise it')
                t = tools[tid]
                tools[tid] = type(t)(**{**t.model_dump(), **over})
        return tools
    tools = tuned(tools)
    if job.pens:
        tools = plan_pens(tools, pens, job.pens, machine.holders)
        tools = tuned(tools, {pid for pid in job.pens if not tools[pid].alias})
    return machine, pcb_tools(press_variants(tools, used_ids(job)), job)


def pcb_tools(tools, job):
    '''A scan PCB's passes as presses of its pens (T1@pcb its fill, T1@pcb2 a second coat, T1@pcb-edge
    its edges): no tool change between them, in that order (every copy's pass before the next pass),
    each its own press and feed; the edges aren't joined back where they are cut at corners, the fill's
    lines aren't linked. Each pass after the first waits for the ink to dry (Pcb.dry), Pcb.lift higher.'''
    out = dict(tools)
    for obj in job.objects:
        spec = obj.pcb
        if spec is None or spec.fill != 'scan':
            continue
        for tid in {g.tool for g in obj.groups.values() if g.tool and g.tool in tools and '@' not in g.tool}:
            t = tools[tid]
            press = t.pressed if spec.press is None else spec.press
            def lifted(pr, k):          # the kth pass after the first: k lifts higher
                return None if pr is None else round(max(0.0, pr - k * spec.lift), 4)
            ink = {'of': tid, 'link': 0.0, 'dwell': spec.dwell, 'redab': spec.redab, 'slow_after': spec.slow_after,
                   'slow': spec.slow}
            for c in range(spec.coats):
                fid = pcb_fill(tid, c)
                out[fid] = t.model_copy(update={**ink, 'id': fid, 'press': lifted(press, c), 'feed': spec.feed or t.feed,
                                                'rank': 1 + c, 'dry': spec.dry if c else 0.0})
            if spec.edges:
                ep = spec.edge_press if spec.edge_press is not None else None if press is None else round(press + 0.02, 4)
                out[tid + PCB_EDGE] = t.model_copy(update={
                    **ink, 'id': tid + PCB_EDGE, 'press': lifted(ep, spec.coats), 'feed': spec.edge_feed or t.feed, 'rank': 1 + spec.coats,
                    'joins': False, 'dry': spec.dry})
    return out


def used_ids(job):
    '''The tools the job's colours, shapes and sets name (press variants among them).'''
    ids = set()
    for obj in job.objects:
        groups = [*obj.groups.values(), *(p for s in obj.shapes.values() for p in (s.stroke, s.fill)),
                  *(p for s in obj.sets for p in (s.stroke, s.fill))]
        ids |= {g.tool for g in groups if g is not None and g.tool}
        ids |= {s.cut for s in obj.shapes.values() if s.cut}
    return ids


def plot(job, cache=None, fonts=None, tags=None) -> tuple[Result, dict]:
    '''Slice what isn't sliced yet (cache), and write the job's G-code.'''
    machine, tools = load(job, tags)
    cache = cache or Cache()
    # the drawings not sliced yet, side by side: in processes of their own (the slicer is Python
    # as much as shapely's C), else threads
    todo = [o for o in job.objects if not cache.has(o, tools, job.root, fonts)]
    if len(todo) > 1:
        for o, s in zip(todo, _slice_many(todo, tools, job.root, fonts)):
            cache.put(o, tools, job.root, fonts, s)
    sliced = {obj.id: cache.get(obj, tools, job.root, fonts) for obj in job.objects}
    if job.poster:
        return emit_poster(job, machine, tools, sliced), sliced
    return emit(job, machine, tools, sliced), sliced


_POOL = None


def _slice_many(objs, tools, root, fonts):
    global _POOL
    try:
        if _POOL is None:
            _POOL = ProcessPoolExecutor(WORKERS, mp_context=multiprocessing.get_context('spawn'))
        return list(_POOL.map(slice_object, objs, [tools] * len(objs), [root] * len(objs),
                              [None] * len(objs), [fonts] * len(objs)))
    except (BrokenProcessPool, OSError, RuntimeError):
        _POOL = None
        with ThreadPoolExecutor(min(len(objs), WORKERS)) as ex:
            return list(ex.map(lambda o: slice_object(o, tools, root, fonts=fonts), objs))


def ink_boxes(job):
    '''{object id: what of it is drawn, object mm}: the poster's grid goes round them.'''
    return {o.id: poster.ink_box(svg.load_cached(job.root / o.svg, o.tolerance), o.scale) for o in job.objects}


# A poster's sheets as they were written, by everything that makes them: a change that leaves a
# sheet as it was (a drawing moved elsewhere on the poster, a lock) doesn't write it again
SHEETS = collections.OrderedDict()
SHEETS_KEEP = 400
WORKERS = max(1, min(8, (os.cpu_count() or 2) - 1))     # threads slicing drawings, writing sheets


def _sheet_key(sj, sh, machine, tools, sliced, marks):
    return (tuple(sh.rect), marks, machine.model_dump_json(),
            tuple(sorted((t, v.model_dump_json()) for t, v in tools.items())),
            tuple(o.model_dump_json() for o in sj.objects), sj.tool_order and tuple(sj.tool_order))


def emit_poster(job, machine, tools, sliced) -> Result:
    '''The poster's sheets one after another (poster.py), SHEET_NEXT between them. Each sheet is
    a plot of its own (PLOT_END puts the pen away): the plan says where each starts; the Result's
    `sheets` where each sheet's lines are, to put them back onto the poster.'''
    P = job.poster
    machine = machine.model_copy(update={'draw_area': clear_area(machine)})   # the sheets clear of the zones
    turned = P.sheet == 'landscape'
    boxes = ink_boxes(job)
    lay = poster.layout(P, machine, job.objects, boxes)
    problems, unsafe_, plan, texts, sheets, inks = [], [], [], [], [], []
    line = 0
    count = counts(job, sliced)
    jobs = [(sliced[o.id], tid, round(machine.order_time * len(sliced[o.id].paths[tid]) / count[tid], 3), o.placement)
            for o in job.objects for tid in sliced[o.id].paths if tid in tools and tools[tid].draws]
    with ThreadPoolExecutor(WORKERS) as ex:     # the drawing orders first, once: the sheets share them
        list(ex.map(lambda a: reaching(a[0], a[1], a[2], a[3], machine.draw_area), jobs))

    def one(sh):
        sj = poster.sheet_job(job, sh, machine, turned, boxes)
        k = _sheet_key(sj, sh, machine, tools, sliced, P.marks)
        made_of = [sliced[o.id] for o in sj.objects]        # the very slices (kept with it: an id isn't enough)
        hit = SHEETS.get(k)
        if hit and len(hit[1]) == len(made_of) and all(a is b for a, b in zip(hit[1], made_of)):
            return k, hit[0], made_of, True
        return k, emit(sj, machine, tools, sliced, marks=poster.marks(sh, machine, turned) if P.marks else None,
                       quiet=True, count=count), made_of, False
    with ThreadPoolExecutor(WORKERS) as ex:
        done = list(ex.map(one, lay.sheets))
    results = []
    for sh, (k, r, made_of, was) in zip(lay.sheets, done):
        if was:
            SHEETS.move_to_end(k)
        else:
            SHEETS[k] = (r, made_of)
            while len(SHEETS) > SHEETS_KEEP:
                SHEETS.popitem(last=False)
        if r.problems == ['nothing to draw'] or not r.sim or not len(r.sim.segs):
            problems.append(f'sheet {sh.n}: nothing on it, left out')
            continue
        results.append((sh, r))
    if not results:
        return Result('', problems + ['nothing to draw'])
    for k, (sh, r) in enumerate(results):
        if k:
            nxt = f'SHEET_NEXT N={sh.n} OF={len(lay.sheets)}'
            texts.append(nxt)
            line += 1
            plan.append({'kind': 'sheet', 'sheet': sh.n, 'line': line})
        elif len(results) > 1 or len(lay.sheets) > 1:
            plan.append({'kind': 'sheet', 'sheet': sh.n, 'line': line + 1})
        n = r.gcode.count('\n') + (0 if r.gcode.endswith('\n') else 1)
        sheets.append({'n': sh.n, 'first': line + 1, 'last': line + n})
        plan += [{**st, 'line': st['line'] + line, 'sheet': sh.n} for st in r.plan]
        problems += [f'sheet {sh.n}: {p}' if p.startswith(('UNSAFE', 'a move')) else p for p in r.problems if p not in problems]
        unsafe_ += r.unsafe
        inks.append(r.stats.get('ink'))
        texts.append(r.gcode.rstrip('\n'))
        line += n
    text = '\n'.join(texts) + '\n'
    sim = parse(text)
    st = stats(sim, machine, tools)
    st['ink'] = inks
    st['sheets'] = len(results)
    st['time_s'] += (len(results) - 1) * getattr(machine, 'sheet_time', 60)
    return Result(text, problems, st, unsafe_, sim, plan, lay, sheets)
