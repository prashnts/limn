# The camera board's copper and the two passes of run #2 (2026-11-23).
#
# Run #1 (11-21): coats 2 at press 0.15, F3000, coat 2 = coat 1 reversed: the order chained each
# ring to its own reverse, so the nib went straight back over the line it had just laid, and the
# pours' rings were linked into strokes up to 0.9 m long (the nib starves on copper).
# Here: pass A rings from the edge in (the edge ring first), each copper piece apart; pass B half a
# pitch off pass A's rings, inside the edge ring, chained into one stroke per piece where the step
# from ring to ring stays on copper; same order as A, lighter.
import json
import math
import sys
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import LineString, Polygon

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT)]
from plot import geometry, slicer             # noqa: E402
from plot.emit import load                    # noqa: E402
from plot.job import Job, Pcb                 # noqa: E402

DATA = ROOT / '.plot-data'
LINK = 3.0                  # mm: pass B stays down over copper across jumps up to this
HERE = Path(__file__).parent


def board_job():
    '''The 11-21 job, its first board alone, one coat (the copper is what we want).'''
    j = json.loads((DATA / 'job.json').read_text())
    j['objects'] = [o for o in j['objects'] if o['id'] == 'camera_board']
    j['objects'][0]['pcb'] = {'coats': 1, 'spread': 0.05, 'fill': 'concentric'}
    job = Job(**j)
    job._root = DATA
    return job


def copper(spread=0.05):
    '''The board's copper in its own mm (y up), holes out, kept `spread` in (as slice_pcb does).'''
    job = board_job()
    obj = job.objects[0]
    obj.pcb = Pcb(coats=1, spread=spread, fill='concentric')
    _, tools = load(job, None)
    tools = dict(tools)
    if 'T1' not in tools:
        raise SystemExit('no T1 in the tools')
    got = {}
    real = geometry.resist

    def grab(area, *a, **kw):
        got['cu'] = area
        return []
    geometry.resist = grab
    try:
        slicer.slice_object(obj, tools, job.root)
    finally:
        geometry.resist = real
    return got['cu'], obj.placement


def rings_of(piece, d):
    '''The rings of `piece` d in from its edge, as closed (n, 2) arrays, outer first.'''
    g = geometry.inset(piece, d)
    return [np.asarray(r.coords) for q in shapely.get_parts(g) if not q.is_empty
            for r in (q.exterior, *q.interiors)]


def pass_a(cu, width, pitch):
    '''Per copper piece: its edge rings (outer + holes) at width/2 in, then rings inward every
    pitch, the middle on its centre line (geometry.resist does all this; we keep its order but
    the piece by piece split, so B can follow A).'''
    out = []
    for piece in sorted(shapely.get_parts(cu), key=lambda q: (-q.centroid.y, q.centroid.x)):
        if piece.area < 1e-3:
            continue
        out.append(geometry.resist(piece, width, pitch, 'concentric'))
    return out


def _entry(p, a):
    '''p entered at its point nearest a: a closed ring rotated to start there, an open line from
    its nearer end. -> (distance, the path as drawn).'''
    p = np.asarray(p, float)
    if len(p) > 2 and np.allclose(p[0], p[-1]):
        k = int(np.argmin(np.hypot(*(p[:-1] - a).T)))
        return float(np.hypot(*(p[k] - a))), np.vstack([p[k:-1], p[:k + 1]])
    d0, d1 = math.dist(a, p[0]), math.dist(a, p[-1])
    return (d0, p) if d0 <= d1 else (d1, p[::-1])


def chain(paths, zone, gap):
    '''One stroke as long as the next path is within `gap` and the jump stays on `zone` (the
    pen stays down over copper it inks anyway); greedy, the nearest next. Lifts only when no
    path left can be reached that way.'''
    pool = [np.asarray(p, float) for p in paths if len(p)]
    if not pool:
        return []
    shapely.prepare(zone)
    out, cur = [], pool.pop(0)
    while pool:
        a = cur[-1]
        cands = sorted((_entry(p, a) + (i,) for i, p in enumerate(pool)), key=lambda c: c[0])
        hit = next((c for c in cands if c[0] <= gap and (c[0] < 1e-9 or zone.covers(LineString([a, c[1][0]])))),
                   None)
        if hit:
            cur = np.vstack([cur, hit[1]])
        else:
            out.append(cur)
            hit = cands[0]
            cur = hit[1]
        pool.pop(hit[2])
    out.append(cur)
    return out


def pass_b(cu, width, pitch):
    '''Per piece: rings half a pitch off A's, from just inside the edge ring (width/2 + pitch/2)
    inward, chained; the parts too thin for that on their centre line (they are A's centre
    lines again: a thin trace gets its second coat there, lightly).'''
    out = []
    for piece in sorted(shapely.get_parts(cu), key=lambda q: (-q.centroid.y, q.centroid.x)):
        if piece.area < 1e-3:
            continue
        rings, d = [], width / 2 + pitch / 2
        while True:
            r = rings_of(piece, d)
            if not r:
                break
            rings += r
            d += pitch
        # what B's rings don't reach: the thin parts, on their centre line
        reach = shapely.union_all([LineString(r).buffer(width / 2) for r in rings]) if rings else Polygon()
        left = piece.difference(reach).difference(geometry.inset(piece, 0).boundary.buffer(width * 0.6))
        extra = []
        for q in shapely.get_parts(left):
            if q.area > width * width:
                extra += geometry.centerline(q, width / 8) or []
        zone = geometry.inset(piece, width / 2) if not geometry.inset(piece, width / 2).is_empty else piece
        out.append(chain(rings + extra, zone.buffer(1e-3), LINK) if (rings or extra) else [])
    return out


def pass_c(cu, width):
    '''Edges again (2026-11-23, after A: edges thin and soft): per piece its rings width/2 in (outer and
    holes), where that leaves nothing its centre line; the rings of a piece chained.'''
    out = []
    for piece in sorted(shapely.get_parts(cu), key=lambda q: (-q.centroid.y, q.centroid.x)):
        if piece.area < 1e-3:
            continue
        rings = rings_of(piece, width / 2)
        core = geometry.inset(piece, width / 2)
        reach = shapely.union_all([LineString(r).buffer(width / 2) for r in rings]) if rings else Polygon()
        # thin parts only: what an opening by ~a line width takes away, and the rings don't cover
        thin_part = piece.difference(piece.buffer(-width, join_style='mitre').buffer(width, join_style='mitre'))
        extra = []
        for q in shapely.get_parts(thin_part.difference(reach.buffer(width * 0.1))):
            if q.area > width * width / 2:
                extra += geometry.centerline(q, width / 8) or []
        paths = rings + extra
        if not paths:
            paths = geometry.lines_of(piece.representative_point())
        zone = core.buffer(1e-3) if not core.is_empty else piece
        out.append(chain(paths, zone, 1.0))
    return out


def pass_hatch(cu, width, pitch, angle=45.0):
    '''A coat across (2026-11-23, user: another angle): per piece a hatch at `angle` inside its edge
    ring (width/2 + pitch/2 in), linked into zigzags where the turn stays on copper.'''
    out = []
    for piece in sorted(shapely.get_parts(cu), key=lambda q: (-q.centroid.y, q.centroid.x)):
        inner = geometry.inset(piece, width / 2 + pitch / 2)
        if piece.area < 1e-3 or inner.is_empty:
            continue
        lines = geometry.hatch(inner, pitch, angle)
        if lines:
            lines = geometry.order(lines, lines[0][0]) if hasattr(geometry, 'order') else lines
            out.append(chain(lines, geometry.inset(piece, width / 2).buffer(1e-3), pitch * 3))
    return out


def to_machine(paths, placement):
    return [placement.apply(np.asarray(p, float)) for p in paths]


if __name__ == '__main__':
    cu, pl = copper()
    w = 0.45
    A = pass_a(cu, w, 0.27)
    B = pass_b(cu, w, 0.27)
    la = sum(len(x) for x in A)
    lb = sum(len(x) for x in B)
    mm = lambda P: sum(float(np.hypot(*np.diff(p, axis=0).T).sum()) for x in P for p in x)
    print(f'copper {cu.area:.0f} mm2, {len(shapely.get_parts(cu))} pieces, bounds {[round(v, 2) for v in cu.bounds]}')
    print(f'A: {la} strokes {mm(A):.0f} mm; B: {lb} strokes {mm(B):.0f} mm; placement {pl}')
