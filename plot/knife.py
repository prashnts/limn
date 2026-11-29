# Limn plot - drag knife: the path the holder's axis takes so the blade's tip cuts the line
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# The blade swivels freely in its bearing and trails the axis by its offset d: drawn
# along a line, the tip is d behind the axis. So the axis runs d ahead of the line,
# and where the line turns more than `swivel` degrees it circles the corner point at
# radius d, the tip staying on the corner while the blade turns round. The heading
# (where the blade points) carries from one cut to the next: a cut starts by swivelling
# from the last heading, the tip on its first point.
#
# A blade only turns round by being drawn: pushed the wrong way in the card it jams (2026-11-20: a
# line plunged at its start went 10 -> 160 g in 1.7 mm). So every cut goes in moving: a closed one
# over its ramp, an open one over a `lead` before its start; and corners lift (swivel_lift).
#
# Depth: no spring nor foot on the holder, the carriage is the spring (~250 g/mm of
# press, Load cell), so a cut is shallow passes, each a little deeper. A closed cut
# ramps in over `ramp` mm (the blade finds its heading before it goes deep), runs past
# its start by the ramp and `overcut`, and starts on its longest straight. The ramp
# is a lift over the surface: z + (1 - fraction) * press, so it rides along as z.
#
# Order: inside out (a hole before the piece round it, which comes loose last), the
# nearest next within a level; every cut's first pass before any second (pass-major).
import math

import numpy as np
from shapely import STRtree
from shapely.geometry import Point, Polygon

CLOSED = 1e-6       # a path whose ends are this close is closed
ARC_STEP = 10.0     # degrees per segment of a swivel arc


def _clean(pts):
    '''Without repeated points.'''
    pts = np.asarray(pts, float)
    if len(pts) < 2:
        return pts
    keep = np.r_[True, np.linalg.norm(np.diff(pts[:, :2], axis=0), axis=1) > 1e-9]
    return pts[keep]


def closed(pts):
    return len(pts) > 2 and math.dist(pts[0][:2], pts[-1][:2]) < CLOSED


def _unit(v):
    n = math.hypot(*v)
    return (v[0] / n, v[1] / n) if n else (1.0, 0.0)


def _angle(a, b):
    '''Signed degrees from heading a to heading b (-180..180).'''
    return math.degrees(math.atan2(a[0] * b[1] - a[1] * b[0], a[0] * b[0] + a[1] * b[1]))


def start_on_straight(pts):
    '''A closed path (last == first) started in the middle of its longest segment.'''
    ring = pts[:-1]
    seg = np.linalg.norm(np.diff(pts[:, :2], axis=0), axis=1)
    i = int(np.argmax(seg))
    mid = (pts[i] + pts[i + 1]) / 2
    out = np.vstack([mid, ring[i + 1:], ring[:i + 1], mid])
    return _clean(out)


def extend(pts, length):
    '''A closed path (last == first) running on past its start for `length` mm.'''
    out, run = [pts], 0.0
    for a, b in zip(pts[:-1], pts[1:]):
        d = math.dist(a[:2], b[:2])
        if run + d >= length:
            out.append([a + (b - a) * ((length - run) / d)])
            break
        out.append([b])
        run += d
    return _clean(np.vstack(out))


def compensate(pts, d, swivel=15.0, heading=None):
    '''The axis's path for the tip to cut pts ((n, 3): x, y, z), d the blade's offset.
    heading: where the blade points before it (None: as the first segment goes).
    -> ((m, 3) axis points, (m,) mm of the cut the tip is at, (m,) True inside a swivel arc,
    its heading after).'''
    pts = _clean(pts)
    if len(pts) < 2 or d <= 0:
        at = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(pts[:, :2], axis=0), axis=1))]
        return pts.copy(), at, np.zeros(len(pts), bool), heading
    dirs = [_unit(b[:2] - a[:2]) for a, b in zip(pts[:-1], pts[1:])]
    cum = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(pts[:, :2], axis=0), axis=1))]
    out, at, arc = [], [], []

    def put(p, h, s, turning=False):
        out.append((p[0] + d * h[0], p[1] + d * h[1], p[2]))
        at.append(s)
        arc.append(turning)

    def turn(p, h0, h1, s):
        '''The axis round p from heading h0 to h1, the tip on p.'''
        a = _angle(h0, h1)
        if abs(a) <= swivel:
            return
        n = max(1, math.ceil(abs(a) / ARC_STEP))
        a0 = math.atan2(h0[1], h0[0])
        for k in range(1, n):
            t = a0 + math.radians(a) * k / n
            put(p, (math.cos(t), math.sin(t)), s, True)

    h = dirs[0] if heading is None else _unit(heading)
    put(pts[0], h, 0.0)
    turn(pts[0], h, dirs[0], 0.0)
    put(pts[0], dirs[0], 0.0)
    for i in range(1, len(pts) - 1):
        put(pts[i], dirs[i - 1], cum[i])
        turn(pts[i], dirs[i - 1], dirs[i], cum[i])
        put(pts[i], dirs[i], cum[i])
    put(pts[-1], dirs[-1], cum[-1])
    out = np.asarray(out, float)
    keep = np.r_[True, np.linalg.norm(np.diff(out[:, :2], axis=0), axis=1) > 1e-9]
    return out[keep], np.asarray(at)[keep], np.asarray(arc)[keep], dirs[-1]


def prepare(pts, ramp=0.0, overcut=0.0, lead=0.0):
    '''A cut as the tip goes: a closed one from its longest straight, on past its start
    by the ramp and the overcut; an open one from `lead` mm before its start, along its first
    segment, going in over it (full depth at the start). -> (pts, ramp length used).'''
    pts = _clean(pts)
    if not closed(pts):
        if lead <= 0 or len(pts) < 2:
            return pts, 0.0
        u = _unit(pts[1][:2] - pts[0][:2])
        first = pts[0].copy()
        first[:2] -= np.asarray(u) * lead
        return np.vstack([first, pts]), lead
    pts = start_on_straight(pts)
    return extend(pts, ramp + overcut), ramp


def depth(at, ramp):
    '''The fraction of the pass's press at each point (mm along the cut `at`): 0 to 1 over the ramp.'''
    if ramp <= 0:
        return np.ones(len(at))
    return np.clip(np.asarray(at) / ramp, 0.0, 1.0)


def levels(paths):
    '''How many closed paths each path lies inside (its first point).'''
    rings = [(i, Polygon(p[:, :2])) for i, p in enumerate(paths) if closed(p) and len(p) > 3]
    rings = [(i, g if g.is_valid else g.buffer(0)) for i, g in rings]
    rings = [(i, g) for i, g in rings if not g.is_empty and g.area > 0]
    out = [0] * len(paths)
    if not rings:
        return out
    tree = STRtree([g for _, g in rings])
    for k, p in enumerate(paths):
        q, mine = Point(p[0][:2]), 0.0
        if closed(p) and len(p) > 3:        # a point inside it (a ring's centroid may be outside)
            g = Polygon(p[:, :2])
            g = g if g.is_valid else g.buffer(0)
            q, mine = g.representative_point(), g.area
        out[k] = sum(1 for j in tree.query(q, predicate='within')
                     if rings[j][0] != k and rings[j][1].area > mine)
    return out


def order(paths, start=(0.0, 0.0)):
    '''Inside out (deepest first), the nearest next within a level: a closed path may
    start anywhere (prepare() picks), an open one is cut from its nearer end.'''
    paths = [_clean(p) for p in paths if len(p) > 1]
    lv = levels(paths)
    out, at = [], np.asarray(start[:2], float)
    for level in sorted(set(lv), reverse=True):
        left = [p for p, v in zip(paths, lv) if v == level]
        while left:
            def dist(p):
                if closed(p):
                    return float(np.min(np.linalg.norm(p[:, :2] - at, axis=1)))
                return min(math.dist(p[0][:2], at), math.dist(p[-1][:2], at))
            k = min(range(len(left)), key=lambda i: dist(left[i]))
            p = left.pop(k)
            if not closed(p) and math.dist(p[-1][:2], at) < math.dist(p[0][:2], at):
                p = p[::-1]
            out.append(p)
            at = p[-1][:2]
    return out


def feed(tool, k):
    '''The feed of pass k (plan's order): the scoring pass its own.'''
    return tool.score_feed if k == 0 and tool.score and tool.score < passes(tool.depth, tool.passes)[0] else tool.feed


def passes(depth_mm, n):
    '''The press of each pass: equal steps down to depth_mm.'''
    n = max(1, int(n))
    return [round(depth_mm * (k + 1) / n, 4) for k in range(n)]


def _bad(v, avoid, cone):
    '''Whether heading v (a direction) is within `cone` degrees of one of `avoid` (degrees, 0 = +X).'''
    a = math.degrees(math.atan2(v[1], v[0]))
    return any(abs((a - b + 180) % 360 - 180) <= cone for b in avoid)


def _at(pts, cum, s):
    '''The point at arc length s along pts (cum: its arc lengths), z interpolated.'''
    i = min(max(int(np.searchsorted(cum, s, side='right')) - 1, 0), len(pts) - 2)
    d = cum[i + 1] - cum[i]
    return pts[i] + (pts[i + 1] - pts[i]) * ((s - cum[i]) / d if d > 0 else 0.0)


def _span(pts, cum, a, b):
    '''The path from arc length a to b, either way round (b < a: backwards).'''
    lo, hi = min(a, b), max(a, b)
    inner = pts[(cum > lo + 1e-9) & (cum < hi - 1e-9)]
    out = np.vstack([_at(pts, cum, lo), inner, _at(pts, cum, hi)])
    return out if b >= a else out[::-1]


def avoiding(pts, avoid=(0.0,), cone=30.0, lead=1.5, join=0.3, merge=1.0):
    '''A cut split so that no part of it goes within `cone` of an `avoid` heading: such runs are cut
    backwards (2026-11-20: the head dug in going +X, every time; a diamond and the other edges ran
    clean). Each run goes in over up to `lead` mm of the path before it (its neighbour's line, only
    where that way isn't to be avoided either) and ends `join` mm past its end, so the runs meet.
    Runs under `merge` mm go with their neighbours. -> [(pts, ramp)], or None: nothing to avoid.'''
    pts = _clean(pts)
    if len(pts) < 2 or not avoid:
        return None
    loop = closed(pts)
    seg = np.linalg.norm(np.diff(pts[:, :2], axis=0), axis=1)
    bad = [_bad(b[:2] - a[:2], avoid, cone) for a, b in zip(pts[:-1], pts[1:])]
    if not any(bad):
        return None
    # runs of one kind: [start index, end index (exclusive), bad], short ones merged into what is round them
    runs = []
    for i, b in enumerate(bad):
        if runs and runs[-1][2] == b:
            runs[-1][1] = i + 1
        else:
            runs.append([i, i + 1, b])
    changed = True
    while changed and len(runs) > 1:
        changed = False
        for k, (i0, i1, b) in enumerate(runs):
            if seg[i0:i1].sum() < merge:
                runs[k][2] = not b
                changed = True
                break
        merged = []
        for r in runs:
            if merged and merged[-1][2] == r[2]:
                merged[-1][1] = r[1]
            else:
                merged.append(list(r))
        if loop and len(merged) > 1 and merged[0][2] == merged[-1][2]:
            merged[0][0] = merged[-1][0] - len(bad)
            merged.pop()
        runs = merged
    if len(runs) == 1:
        if not runs[0][2]:
            return None
        return [prepare(pts[::-1], 0.0, 0.0, lead)] if not loop else [(prepare(pts[::-1], lead, 1.0)[0], lead)]
    cum = np.r_[0.0, np.cumsum(seg)]
    total = cum[-1]
    if loop:            # three times round: a run may start before 0 or go on past the end
        pts3 = np.vstack([pts[:-1], pts[:-1], pts])
        cum3 = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(pts3[:, :2], axis=0), axis=1))]
        bad3 = bad * 3
    out = []
    for i0, i1, b in runs:
        s0, s1 = cum[i0] if i0 >= 0 else cum[i0 % len(bad)] - total, cum[i1 % len(bad)] if i1 % len(bad) else total
        if s1 <= s0:
            s1 += total
        if loop:
            P, C, B, off = pts3, cum3, bad3, total
        else:
            P, C, B, off = pts, cum, bad, 0.0
        a, z = (s0, s1) if not b else (s1, s0)          # the way it is cut
        sign = 1 if not b else -1

        def ok(s):
            '''Going this run's way over the segment at arc length s is fine.'''
            j = min(max(int(np.searchsorted(C, s + off, side='right')) - 1, 0), len(B) - 1)
            return (not B[j]) if sign > 0 else not _bad(P[j][:2] - P[j + 1][:2], avoid, cone)

        back = 0.0                                       # the lead: back over the path, where fine
        while back < lead - 1e-9:
            s = a - sign * (back + 0.05)
            if (not loop and not 0.0 <= s <= total) or not ok(s):
                break
            back = min(lead, back + 0.1)
        on = 0.0                                         # the join: on past its end, where fine
        while on < join - 1e-9:
            s = z + sign * (on + 0.05)
            if (not loop and not 0.0 <= s <= total) or not ok(s):
                break
            on = min(join, on + 0.1)
        start = a - sign * back
        end = z + sign * on
        if not loop:
            start, end = min(max(start, 0.0), total), min(max(end, 0.0), total)
        out.append((_span(P, C, start + off, end + off), back))
    return out


def plan(paths, tool, start=(0.0, 0.0), heading=None):
    '''Every pass of every cut, in order: [(press, [((m, 3) axis points, (m,) lift over z: the ramp,
    and in a swivel arc `swivel_lift` of the press: the blade turns near the top, then goes back in)])].
    tool: a Knife (d, swivel, swivel_lift, ramp, overcut, depth, passes).'''
    cuts = []
    for p in order(paths, start):
        runs = avoiding(p, tool.avoid, tool.avoid_cone, tool.lead, tool.join)
        cuts += runs if runs is not None else [prepare(p, tool.ramp, tool.overcut, tool.lead)]
    out = []
    deepest = tool.depth if tool.press_max is None else min(tool.depth, tool.press_max)
    presses = passes(deepest, tool.passes)
    if tool.score and tool.score < presses[0]:     # a light, fast scoring pass first: the groove guides the rest
        presses = [tool.score] + presses
    for press in presses:
        done = []
        for pts, ramp in cuts:
            axis, at, arc, heading = compensate(pts, tool.d, tool.swivel, heading)
            lift = (1 - depth(at, ramp)) * press
            # a corner: at the score's depth (the blade still grips and turns, in its groove), else lifted
            turn = press - min(press, tool.score) if tool.score else tool.swivel_lift * press
            done.append((axis, np.where(arc, np.maximum(lift, turn), lift)))
        out.append((press, done))
    return out


def weeding(paths, tool):
    '''Cuts that chop the waste round the shapes into small bits (weed, weed_grid, weed_margin): a ring
    weed mm round the shapes' outside, the weed box's edge, and lines weed_grid apart (along X and Y) across
    what lies between, ending on the ring. Holes (a letter's counter) get the lines too. -> (n, 3) paths.'''
    from shapely.geometry import LineString, MultiLineString, box
    from shapely.ops import unary_union
    if tool.weed <= 0 and tool.weed_grid <= 0:
        return []
    rings = [Polygon(p[:, :2]) for p in paths if closed(p) and len(p) > 3]
    rings = [r if r.is_valid else r.buffer(0) for r in rings]
    if not rings:
        return []
    shapes = unary_union(rings)                     # holes stay holes: a ring inside another is its hole
    keep = shapes.buffer(max(tool.weed, 0.0))
    x0, y0, x1, y1 = shapes.bounds
    m = max(tool.weed_margin, tool.weed)
    outer = box(x0 - m, y0 - m, x1 + m, y1 + m)
    out = []

    def lines(g):
        geoms = getattr(g, 'geoms', [g])
        return [np.column_stack([np.asarray(l.coords), np.zeros(len(l.coords))]) for l in geoms
                if isinstance(l, LineString) and l.length > 0.5]
    if tool.weed > 0:
        out += lines(keep.boundary)
        out += lines(outer.boundary)
    if tool.weed_grid > 0:
        waste = outer.difference(keep) if tool.weed > 0 else outer.difference(shapes)
        for g in getattr(shapes, 'geoms', [shapes]):  # a hole's inside is waste too
            for h in g.interiors:
                waste = waste.union(Polygon(h).buffer(-max(tool.weed, 0.3)))
        k = tool.weed_grid
        grid = [LineString([(x, y0 - m), (x, y1 + m)]) for x in np.arange(x0 - m + k, x1 + m, k)]
        grid += [LineString([(x0 - m, y), (x1 + m, y)]) for y in np.arange(y0 - m + k, y1 + m, k)]
        out += lines(MultiLineString(grid).intersection(waste))
    return out


def halves(pts, avoid=(0.0,), cone=45.0, lead=1.5, join=0.3, eps=0.02):
    '''A closed cut as two chains, each from its far end along the avoided heading to its near end (+X: the
    right end to the left): neither goes the avoided way where the shape is convex along it. Both start in
    the middle of that far end (a rect's straight right side, not a corner), each going in over `lead` mm of
    the other's first stretch (on the outline: never off it), and run `join` mm past the near end, so they
    meet. 2026-11-29: avoiding() split a rounded rect into a +X run cut backwards and the rest, started
    mid-corner with no lead; the swivels at those starts hooked the paper ~2 mm off the outline and the rects
    came out wedges. -> [(pts, ramp)], None: not closed, or a chain would go the avoided way (concave there:
    avoiding() as before).'''
    pts = _clean(pts)
    if not avoid or len(pts) < 4 or not closed(pts):
        return None
    pts = np.vstack([pts[:-1], pts[:1]])
    h = np.array([math.cos(math.radians(avoid[0])), math.sin(math.radians(avoid[0]))])
    cum = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(pts[:, :2], axis=0), axis=1))]
    total = cum[-1]
    proj = pts[:-1, :2] @ h

    def middle(sel):
        '''The arc-length middle of the ring's points picked (one stretch of them, maybe over the start).'''
        s = cum[:-1][sel]
        if len(s) == 1:
            return float(s[0])
        gaps = np.diff(np.r_[s, s[0] + total])
        k = int(np.argmax(gaps))                    # the stretch runs from after the biggest gap round to it
        s0, s1 = s[(k + 1) % len(s)], s[k]
        return float(((s0 + (s1 + total if s1 < s0 else s1)) / 2) % total)

    far, near = middle(proj >= proj.max() - eps), middle(proj <= proj.min() + eps)
    if near < far:
        near += total
    P = np.vstack([pts[:-1], pts[:-1], pts[:-1], pts[:1]])     # three times round: spans may cross the start
    C = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(P[:, :2], axis=0), axis=1))]
    far, near = far + total, near + total
    back_near = near - total                       # the near end, the other way round from far

    def heading_ok(a, b):
        '''Going from arc length a to b (either way) never heads the avoided way.'''
        q = _span(P, C, a, b)
        return not any(_bad(v[:2], avoid, cone) for v in np.diff(q, axis=0) if np.hypot(*v[:2]) > 1e-9)

    if not (heading_ok(far, near) and heading_ok(far, back_near)):
        return None

    def reach(a, sign, most, toward=False):
        '''How far from a, sign-wise round, stays clear of the avoided heading (to `most` mm), cut away from a,
        or toward it (a lead: cut from its far end into a).'''
        got = 0.0
        while got < most - 1e-9:
            nxt = min(most, got + 0.1)
            ends = (a + sign * nxt, a + sign * got) if toward else (a + sign * got, a + sign * nxt)
            if not heading_ok(*ends):
                break
            got = nxt
        return got

    lf, lb = reach(far, -1, lead, True), reach(far, 1, lead, True)     # leads: in over the other chain's start
    jf, jb = reach(near, 1, join), reach(back_near, -1, join)          # joins: on past the near end
    return [(_span(P, C, far - lf, near + jf), lf), (_span(P, C, far + lb, back_near - jb), lb)]


def runs(paths, tool, start=(0.0, 0.0)):
    '''Every cut as the tip goes, in order, never the avoided way (+X): a closed cut convex along it in two
    halves (halves), else its +X stretches cut backwards (avoiding): [(pts, ramp mm)].'''
    out = []
    for p in order(paths, start):
        r = halves(p, tool.avoid, tool.avoid_cone, tool.lead, tool.join)
        if r is None:
            r = avoiding(p, tool.avoid, tool.avoid_cone, tool.lead, tool.join)
        out += r if r is not None else [prepare(p, tool.ramp, tool.overcut, tool.lead)]
    return out


def plan_force(paths, tool, start=(0.0, 0.0), heading=None):
    '''Cut by force (live.Live.ride): `rides` passes of every cut, each [(m, 4) axis x, y, the dig's
    fraction (1 at the lead's or ramp's start, 0 from where the blade is in), 1 in a swivel arc].'''
    cuts = runs(paths, tool, start)
    out = []
    for _ in range(max(1, tool.rides)):
        done = []
        for pts, ramp in cuts:
            axis, at, arc, heading = compensate(pts, tool.d, tool.swivel, heading)
            done.append(np.column_stack([axis[:, :2], 1 - depth(at, ramp), arc.astype(float)]))
        out.append(done)
    return out


def weigh(cut, weight, d, step=0.1):
    '''A plan_force cut [(m, 4)] with a 5th value per point, live.Live.ride's force weight: weight(x, y) where
    the blade's tip is (a caster d behind the axis: it trails the axis's path; the axis points densified to
    step mm). A stretch takes the lighter of its two ends' weights. 2026-11-25: Kapton over etched copper,
    lighter over the copper, by the drawing.'''
    cut = np.asarray(cut, float)
    pts = [cut[0]]
    for a, b in zip(cut, cut[1:]):
        n = max(1, int(np.ceil(np.hypot(*(b[:2] - a[:2])) / step)))
        pts += [a + (b - a) * k / n for k in range(1, n + 1)]
    pts = np.array(pts)
    first = next((p[:2] - pts[0, :2] for p in pts[1:] if np.hypot(*(p[:2] - pts[0, :2])) > 1e-9), np.array([1.0, 0.0]))
    tip = pts[0, :2] - d * first / np.hypot(*first)
    ws = []
    for p in pts:
        v = p[:2] - tip
        if np.hypot(*v) > 1e-9:
            tip = p[:2] - d * v / np.hypot(*v)
        ws.append(weight(*tip))
    ws = np.minimum(ws, np.concatenate([[ws[0]], ws[:-1]]))
    return np.column_stack([pts, ws])


def force(tool):
    '''A force cut's settings, as a live step carries them.'''
    return {'material': tool.material, 'dig_g': tool.dig_g, 'ride_g': tool.ride_g or tool.dig_g,
            'band': list(tool.band), 'dig_max': tool.dig_max, 'dig_feed': tool.dig_feed, 'ride_feed': tool.ride_feed,
            'seg': tool.seg, 'nudge': tool.nudge, 'stiff': tool.stiff, 'redig_max': tool.redig_max,
            'ride_above': tool.ride_above}


# The vernier: where the knife cuts against the pens, to 0.1 mm. The pen draws ticks 1 mm apart,
# the knife cuts slits 0.9 mm apart that go on from them; where slit k meets tick j the knife
# cuts j - 0.9 k mm off (+: right, up on the bed). Tick 0 and slit 0 are long, every 5th longer.
# One scale reads x (slits cut along y), one reads y (slits cut along x): the blade's d doesn't
# come into the reading. Set the holder's dx, dy (tools.toml) to that.
PEN, CUT = '#000000', '#ff0000'


def vernier_svg(n=15, gap=12.0):
    lines = []

    def tick(a, b, colour, w):
        lines.append(f'<path d="M{a[0]:.3f} {a[1]:.3f} L{b[0]:.3f} {b[1]:.3f}" stroke="{colour}" '
                     f'stroke-width="{w}" fill="none"/>')

    def scale(at, horizontal):
        x0, y0 = at
        for k in range(-n, n + 1):
            big = 3.0 if k == 0 else 1.5 if k % 5 == 0 else 0.0
            for pitch, colour, w, a0, a1 in ((1.0, PEN, 0.3, -4 - big, 0.0), (0.9, CUT, 0.1, 0.0, 4 + big)):
                u = k * pitch
                if horizontal:          # reads x: ticks along y, the paper's y down in the SVG
                    tick((x0 + u, y0 - a0), (x0 + u, y0 - a1), colour, w)
                else:                   # reads y
                    tick((x0 + a0, y0 - u), (x0 + a1, y0 - u), colour, w)

    w = 2 * n + 2 * gap
    scale((n + 2, 10), True)
    scale((n + 2 + gap + 8, 10 + gap + n), False)
    h = 10 + 2 * gap + 2 * n
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w + 12:.0f}mm" height="{h:.0f}mm" '
            f'viewBox="0 0 {w + 12:.0f} {h:.0f}">' + ''.join(lines) + '</svg>\n')


# The force ladder: what force a stack wants. Per force (left to right, rising) a line 8 mm along y and a
# 4 mm square under it, each in its own colour: give colour k to T<n>@<force k>g, cut, peel, then put the
# force that freed the layer (and not the one under it) in materials.toml.
LADDER = ('#e6194b', '#3cb44b', '#4363d8', '#f58231', '#911eb4', '#42d4f4', '#f032e6', '#9a6324')


def ladder_svg(forces, pitch=6.0, line=8.0, side=4.0):
    if not 1 <= len(forces) <= len(LADDER):
        raise ValueError(f'1 to {len(LADDER)} forces')
    parts = []
    for k, _ in enumerate(forces):
        x, c = 3 + pitch * k + side / 2, LADDER[k]
        parts.append(f'<path d="M{x:.2f} 2 L{x:.2f} {2 + line:.2f}" stroke="{c}" stroke-width="0.1" fill="none"/>')
        parts.append(f'<rect x="{x - side / 2:.2f}" y="{4 + line:.2f}" width="{side}" height="{side}" rx="0.5" '
                     f'fill="none" stroke="{c}" stroke-width="0.1"/>')
    w, h = 6 + pitch * len(forces), 6 + line + side
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.0f}mm" height="{h:.0f}mm" viewBox="0 0 {w:.0f} {h:.0f}">'
            + ''.join(parts) + '</svg>\n')


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog='python -m plot.knife', description='knife test drawings')
    ap.add_argument('what', choices=['vernier', 'ladder'])
    ap.add_argument('forces', nargs='*', type=float, help='ladder: grams, rising (default 6 9 12 16 20 25)')
    ap.add_argument('-t', '--tool', default='T3', help='ladder: the knife\'s tool id')
    ap.add_argument('-o', '--out', default='-')
    a = ap.parse_args(argv)
    forces = a.forces or [6, 9, 12, 16, 20, 25]
    text = vernier_svg() if a.what == 'vernier' else ladder_svg(forces)
    if a.out == '-':
        print(text, end='')
    elif a.what == 'vernier':
        open(a.out, 'w').write(text)
        print(f'{a.out}: black {PEN} on a pen, red {CUT} on the knife; slit k meets tick j: offset j - 0.9 k')
    else:
        open(a.out, 'w').write(text)
        print(f'{a.out}: left to right')
        for c, g in zip(LADDER, forces):
            print(f'  stroke {c} -> {a.tool}@{g:g}g')


if __name__ == '__main__':
    main()
