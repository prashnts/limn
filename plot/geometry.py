# Limn plot - areas, fills and lines
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# Fills keep the ink inside the shape: the tool's centre runs half its width
# in from the edge, so the edge of the ink is the edge of the shape.
import hashlib
import math
from collections import OrderedDict

import numpy as np
import shapely
from shapely import affinity
from shapely.geometry import LinearRing, LineString, MultiLineString, Polygon
from shapely.ops import polygonize, unary_union

CAPS = {'butt': 'flat', 'round': 'round', 'square': 'square'}
JOINS = {'miter': 'mitre', 'miter-clip': 'mitre', 'arcs': 'round', 'round': 'round', 'bevel': 'bevel'}


def lines_of(geom) -> list[np.ndarray]:
    '''Every line of `geom` as (n, 2) arrays, polygons as their rings, points as dots.'''
    if geom is None or geom.is_empty:
        return []
    t = geom.geom_type
    if t in ('LineString', 'LinearRing'):
        out = [np.asarray(geom.coords)[:, :2]]
    elif t == 'Polygon':
        out = [np.asarray(r.coords)[:, :2] for r in (geom.exterior, *geom.interiors)]
    elif t == 'Point':
        c = np.asarray(geom.coords)[:, :2]
        out = [np.vstack([c, c])]
    else:
        out = [p for g in geom.geoms for p in lines_of(g)]
    return [p for p in out if len(p) >= 2]


def region(rings, rule='nonzero'):
    '''The area closed rings enclose, by the SVG fill rule.'''
    rings = [r for r in rings if len(r) >= 4]
    if not rings:
        return Polygon()
    if len(rings) == 1:
        return shapely.make_valid(Polygon(rings[0])).buffer(0)
    polys = [shapely.make_valid(Polygon(r)) for r in rings]
    signs = [1 if LinearRing(r).is_ccw else -1 for r in rings]
    for p in polys:
        shapely.prepare(p)
    faces = polygonize(unary_union([LinearRing(r) for r in rings]))
    keep = []
    for f in faces:
        pt = f.representative_point()
        w = sum(s for p, s in zip(polys, signs) if p.contains(pt))
        if (w != 0) if rule == 'nonzero' else (w % 2):
            keep.append(f)
    return unary_union(keep)


def stroke_area(paths, closed, width, cap='butt', join='miter'):
    geoms = [LinearRing(p) if c else LineString(p) for p, c in zip(paths, closed)]
    return unary_union([g.buffer(width / 2, cap_style=CAPS.get(cap, 'flat'),
                                 join_style=JOINS.get(join, 'mitre'), mitre_limit=4) for g in geoms])


def centerlines(paths, closed):
    return MultiLineString([p for p in paths if len(p) >= 2])


def inset(area, d):
    return area.buffer(-d, join_style='mitre', mitre_limit=5) if d else area


def margin(area, d):
    '''`area` kept `d` mm inside its own edge, its corners rounded. A part too small for
    the rounding (it would lose a neck or a tip) keeps sharp corners; one too small for
    any margin stays as it is.'''
    if not d or d <= 0 or area is None or area.is_empty:
        return area
    out = []
    for part in polygons(area):
        sharp = part.buffer(-d, join_style='mitre', mitre_limit=5)
        if sharp.is_empty:
            out.append(part)
            continue
        smooth = part.buffer(-2 * d, join_style='round').buffer(d, join_style='round')
        same = not smooth.is_empty and len(polygons(smooth)) == len(polygons(sharp)) and smooth.area >= 0.8 * sharp.area
        out.append(smooth if same else sharp)
    return unary_union(out)


def polygons(geom):
    '''The polygons of a geometry, whatever it is.'''
    if geom is None or geom.is_empty:
        return []
    if geom.geom_type == 'Polygon':
        return [geom]
    return [p for g in getattr(geom, 'geoms', []) for p in polygons(g)]


def hatch(area, spacing, angle):
    '''Parallel lines `spacing` apart at `angle` degrees, clipped to `area`, on a
    grid that doesn't depend on the area (neighbouring shapes line up).'''
    if area.is_empty:
        return []
    r = affinity.rotate(area, -angle, origin=(0, 0))
    x0, y0, x1, y1 = r.bounds
    ks = np.arange(math.ceil(y0 / spacing), math.floor(y1 / spacing) + 1)
    if not len(ks):
        return []
    lines = MultiLineString([[(x0 - 1, k * spacing), (x1 + 1, k * spacing)] for k in ks])
    cut = r.intersection(lines)
    return lines_of(affinity.rotate(cut, angle, origin=(0, 0)))


def concentric(area, spacing):
    out, g, last = [], area, None
    while not g.is_empty:
        out += lines_of(g)
        last, g = g, inset(g, spacing)
    # What the last ring leaves in its middle, less than a step wide: half a step more
    if last is not None:
        out += lines_of(inset(last, spacing / 2))
    return out


def centerline(area, step):
    '''The middle of a thin area: the Voronoi edges of its outline that stay
    clear of the outline (the spurs into corners don't).'''
    edge = shapely.segmentize(area.boundary, step)
    pts = shapely.MultiPoint(shapely.get_coordinates(edge))
    edges = shapely.get_parts(shapely.voronoi_polygons(pts, only_edges=True))
    shapely.prepare(area)
    keep = [e for e in edges if area.contains(e) and area.boundary.distance(e) > step / 4]
    if not keep:
        return []
    lines = lines_of(shapely.line_merge(MultiLineString(keep)))
    # Spurs shorter than a step (into a wobble of the outline) break it into pieces: the pen lifts
    long = [p for p in lines if np.hypot(*np.diff(p, axis=0).T).sum() >= step]
    if long and len(long) < len(lines):
        lines = lines_of(shapely.line_merge(MultiLineString(long)))
    return lines


def thin(area, inner, width):
    '''What of `area` the tool's centre can't get into (thinner than the tool):
    drawn on its centre line, a dot when it is small.'''
    left = area if inner.is_empty else area.difference(
        inner.buffer(width / 2, join_style='mitre', mitre_limit=5).buffer(width * 0.05))
    out = []
    for piece in shapely.get_parts(left):
        if piece.area < (width * width) / 4:
            continue
        if piece.area < width * width:
            out += lines_of(piece.centroid)
        else:
            out += centerline(piece, width / 4) or lines_of(piece.centroid)
    return out


def link(paths, area, max_gap):
    '''Join consecutive paths whose gap is short and inside `area`: hatches become zigzags.'''
    if not paths:
        return []
    zone = area.buffer(1e-6)
    shapely.prepare(zone)
    out = [paths[0]]
    for p in paths[1:]:
        a, b = out[-1][-1], p[0]
        if math.dist(a, b) <= max_gap and zone.covers(LineString([a, b])):
            out[-1] = np.vstack([out[-1], p])
        else:
            out.append(p)
    return out


FILLS = OrderedDict()   # the fills made, by their area and settings: most of a slice's time,
FILLS_KEPT = 4096       # and the same again when only something else of the drawing changed


def fill(area, width, spacing, pattern='hatch', angle=45, border=True):
    '''Paths that cover `area` with a tool of `width`, lines `spacing` apart.'''
    if area.is_empty:
        return []
    k = (hashlib.sha1(shapely.to_wkb(area)).digest(), width, spacing, pattern, angle, border)
    if k in FILLS:
        FILLS.move_to_end(k)
    else:
        FILLS[k] = _fill(area, width, spacing, pattern, angle, border)
        if len(FILLS) > FILLS_KEPT:
            FILLS.popitem(last=False)
    return list(FILLS[k])


def _fill(area, width, spacing, pattern, angle, border):
    from .order import order
    inner = inset(area, width / 2)
    out = thin(area, inner, width)
    if inner.is_empty:
        return out
    if border:
        # Where the area is too thin for a ring (its two sides nearer than a spacing: the pen
        # would go twice over its middle), one line down its middle; the ring round the rest
        core = inner.buffer(-spacing / 2, join_style='mitre', mitre_limit=5).buffer(
            spacing / 2, join_style='mitre', mitre_limit=5).intersection(inner)
        narrow = inner if core.is_empty else inner.difference(core.buffer(width * 0.05))
        for piece in shapely.get_parts(narrow):
            if piece.area < (spacing * spacing) / 8 and not core.is_empty and piece.distance(core) < width * 0.1:
                continue        # a sliver along the ring: its ink is there already
            out += centerline(piece, spacing / 4) or lines_of(piece.centroid)
        inner = core
        if inner.is_empty:
            return out
    out += lines_of(inner) if border else []
    # Inside a border, a spacing in from it (ink doesn't go twice along the edge, nor a thin
    # area's border get hatched over: it is filled already)
    rest = inset(inner, spacing) if border else inner
    if pattern == 'concentric':
        out += concentric(rest, spacing)
    elif pattern in ('hatch', 'crosshatch'):
        lines = hatch(rest, spacing, angle)
        if pattern == 'crosshatch':
            lines += hatch(rest, spacing, angle + 90)
        start = lines[0][0] if lines else (0, 0)
        out += link(order(lines, start), rest, spacing * 2.5)
    return out


def resist(area, width, spacing, pattern='concentric', angle=45, corner=None):
    '''Paths that leave no part of `area` bare (PCB resist): rings from its edge in (or a hatch
    inside a ring), then what is still bare drawn on its centre line, a dot when it is small.
    The ink stays inside but where the copper is thinner than the line. A corner the round
    nib can't reach (less than `corner` mm², default a tenth of the nib's area) stays bare.'''
    if area.is_empty:
        return []
    corner = width * width * 0.08 if corner is None else corner
    core = inset(area, width / 2)
    if pattern == 'concentric':
        out = concentric(core, spacing) if not core.is_empty else []
    else:
        out = lines_of(core) + fill(inset(core, spacing), width, spacing, pattern, angle, border=False) \
            if not core.is_empty else []
    for _ in range(3):              # the centre lines leave less each time
        ink = shapely.union_all([shapely.buffer(shapely.LineString(p) if len(p) > 1 and np.ptp(p, axis=0).any()
                                                else shapely.Point(p[0]), width / 2, quad_segs=6) for p in out]) \
            if out else Polygon()
        left = [q for q in shapely.get_parts(area.difference(ink)) if q.area > corner]
        if not left:
            break
        for q in left:
            if q.area < width * width / 2 or max(q.bounds[2] - q.bounds[0], q.bounds[3] - q.bounds[1]) < width:
                out += lines_of(q.representative_point())
            else:
                out += centerline(q, width / 8) or lines_of(q.representative_point())
    return out


def long_axis(area):
    '''Degrees along an area's longer side (its smallest turned box), 0-180.'''
    r = np.asarray(shapely.minimum_rotated_rectangle(area).exterior.coords)
    a, b = r[1] - r[0], r[2] - r[1]
    v = a if np.hypot(*a) >= np.hypot(*b) else b
    return math.degrees(math.atan2(v[1], v[0])) % 180


def scan(area, width, pitch, angle=None, keep_in=0.05, least=0.6, turn=0.0, interlace=1):
    '''PCB fill by straight lines (run 3, 2026-11-24): each its own stroke, the pen lifts at both ends
    and never turns on the copper (a turn drags the marker's ink off). `pitch` apart, the ends
    width/2 + keep_in in (the dot a pen-down leaves stays inside, no stairs on a slanted edge), along
    `angle` or each piece's long side, `turn` more (a crossing coat: 90); lines under `least` mm are
    left to the edges. interlace n: every nth line over the whole area, then the next set (neighbours
    overlap: one is dry before the other goes next to it).'''
    sets = [[] for _ in range(interlace)]
    for piece in sorted(polygons(area), key=lambda q: (-q.centroid.y, q.centroid.x)):
        core = inset(piece, width / 2 + keep_in)
        if core.is_empty:
            continue
        a = (long_axis(piece) if angle is None else angle) + turn
        lines = [p for p in hatch(core, pitch, a) if len(p) > 1 and np.hypot(*(p[-1] - p[0])) >= least]
        for k in range(interlace):
            sets[k] += [p if j % 2 == 0 else p[::-1] for j, p in enumerate(lines[k::interlace])]
    return [p for s in sets for p in s]


def split_corners(p, corner=60.0, cap=60.0):
    '''A path cut where it turns more than `corner` degrees (each piece drawn alone: the pen lifts
    there, it doesn't turn in place), a closed one starting at a corner; pieces `cap` mm at most.'''
    p = np.asarray(p, float)[:, :2]
    if len(p) > 1:
        p = np.vstack([p[:1], p[1:][np.hypot(*np.diff(p, axis=0).T) > 1e-6]])
    if len(p) < 3:
        return _capped(p, cap) if len(p) > 1 else [p] if len(p) else []
    v = np.diff(p, axis=0)
    turn = np.degrees(np.abs(np.arctan2(v[:-1, 0] * v[1:, 1] - v[:-1, 1] * v[1:, 0], (v[:-1] * v[1:]).sum(1))))
    cuts = [i + 1 for i in np.flatnonzero(turn > corner)]
    if np.allclose(p[0], p[-1]):
        w = np.diff(p[[-2, 0, 1]], axis=0)       # the seam's own turn
        seam = abs(math.degrees(math.atan2(w[0, 0] * w[1, 1] - w[0, 1] * w[1, 0], (w[0] * w[1]).sum())))
        if cuts and seam <= corner:              # start at a corner, not across the seam
            k = cuts[0]
            p = np.vstack([p[k:-1], p[:k + 1]])
            cuts = sorted(c - k + (len(p) - 1 if c < k else 0) for c in cuts[1:])
    out, a = [], 0
    for k in cuts + [len(p) - 1]:
        if k > a:
            out += _capped(p[a:k + 1], cap)
        a = k
    return out


def _capped(p, cap):
    s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])
    n = math.ceil(s[-1] / cap) if cap else 1
    if n <= 1:
        return [p]
    out = []
    for a, b in zip(np.linspace(0, s[-1], n + 1)[:-1], np.linspace(0, s[-1], n + 1)[1:]):
        ends = [[np.interp(t, s, p[:, 0]), np.interp(t, s, p[:, 1])] for t in (a, b)]
        out.append(np.vstack([ends[0], p[(s > a) & (s < b)], ends[1]]))
    return out


def edges(area, width, inset_by=0.15, corner=60.0, cap=60.0):
    '''PCB edges, the last pass: each piece's outline `inset_by` in (split_corners), the parts too thin
    for it on their centre line.'''
    out = []
    for piece in polygons(area):
        ring = inset(piece, inset_by)
        rings = [r for q in polygons(ring) for r in (q.exterior, *q.interiors)]
        reach = unary_union([r.buffer(width / 2) for r in rings]) if rings else Polygon()
        opened = piece.buffer(-width, join_style='mitre').buffer(width, join_style='mitre')
        lines = [np.asarray(r.coords) for r in rings]
        for q in polygons(piece.difference(opened).difference(reach.buffer(width * 0.1))):
            if q.area > width * width / 2:
                lines += centerline(q, width / 8) or []
        out += [s for r in lines for s in split_corners(r, corner, cap)]
    return out


def bare(area, paths, width, corner=None):
    '''What `paths` leave of `area`, drawn on its centre line, a dot when it is small (resist's mending).'''
    corner = width * width * 0.08 if corner is None else corner
    out = []
    for _ in range(2):
        drawn = list(paths) + out
        ink = shapely.union_all([shapely.buffer(LineString(p) if len(p) > 1 and np.ptp(p, axis=0).any()
                                                else shapely.Point(p[0]), width / 2, quad_segs=6) for p in drawn]) \
            if drawn else Polygon()
        left = [q for q in shapely.get_parts(area.difference(ink)) if q.area > corner]
        if not left:
            break
        for q in left:
            if q.area < width * width / 2 or max(q.bounds[2] - q.bounds[0], q.bounds[3] - q.bounds[1]) < width:
                out += lines_of(q.representative_point())
            else:
                out += centerline(q, width / 8) or lines_of(q.representative_point())
    return out
