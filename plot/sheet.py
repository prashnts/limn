# Limn plot - a sheet: stickers laid out on an A4 page, printed, then cut on the bed half by half
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# The page is mm, y down. It is cut in two halves (210 x 148.5); a half goes on the A5 frame as the
# paper does there: its top edge along the frame's low X, its left edge along low Y (pass A), or
# turned 180 degrees (pass B). The knife reaches an L of the half in each (the touch strip covers a
# corner): a sticker is cut in a pass that holds the whole of its cut. Marks (ArUco 4x4, ids 30-37)
# sit where the tool camera sees them in both passes: the fit from the print to the bed.
# The page is each sticker's own SVG nested (vector), its ids, classes and styles prefixed so two
# files don't clash (rsvg makes an <image> of an SVG a 25 ppi picture).
import itertools
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from shapely import affinity
from shapely.geometry import MultiPolygon, Polygon, box
from shapely.ops import unary_union

from . import cuts, profile, svg

PAGE = (210.0, 297.0)
HALF = PAGE[1] / 2
A5 = (148.0, 210.0)         # the frame's recess, bed X and Y: the window is its middle
MARK = 5.0                  # mm, a mark's side (6 cells, its black border in them)
MARK_ID = 30                # half h, corner k: MARK_ID + 4h + k (the calibration board has 0-23)
CAMERA = (-29.61, 5.05)     # the tool camera's view from the head (lens.json offset, 2026-11-28)
REACH_IN = 0.5              # mm a cut keeps inside the knife's reach (its lead, the blade's offset)


class Item(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str
    name: str
    svg: str                        # its file, relative to the data dir
    x: float = PAGE[0] / 2          # page mm: where the middle of its ink goes
    y: float = HALF / 2
    rotate: int = 0                 # degrees clockwise on the page, quarter turns
    scale: float = Field(1.0, gt=0)
    cut: Literal['contour', 'outline', 'none'] = 'contour'  # round its ink `margin` out; its outermost shapes
    margin: float = Field(1.5, ge=0, le=10)


class Sheet(BaseModel):
    model_config = ConfigDict(extra='forbid')
    items: list[Item] = []
    marks: bool = True
    gap: float = Field(2.0, ge=0, le=20)    # mm kept between two stickers' cuts


# Where things are: half (u, v) mm from its top left <-> bed (X, Y). Affine [a, b, d, e, xoff, yoff].

class Frame:
    '''The A5 frame on the bed, from the machine profile: the paper's corner, the knife's reach,
    what the tool camera sees (empty head), each as the halves see them in both passes.'''

    def __init__(self, machine, camera=CAMERA):
        # A sheet goes on the A5 frame whatever bed the job has (the Pi's job: BED_5)
        beds = profile._beds_module(machine)
        table = getattr(beds, 'BEDS', {})
        name = machine.bed_id if (table.get(machine.bed_id) or {}).get('paper') else getattr(beds, 'DEFAULT_BED', None)
        bed = table.get(name) or {}
        if not bed.get('paper'):
            raise ValueError(f'{machine.bed_id}: no paper frame to put a sheet on')
        wx0, wy0, wx1, wy1 = bed['paper']
        self.window = box(wx0, wy0, wx1, wy1)
        self.corner = (wx0 - (A5[0] - (wx1 - wx0)) / 2, wy0 - (A5[1] - (wy1 - wy0)) / 2)
        covered = unary_union([box(*c['rect']) for c in bed.get('cutouts', []) if c.get('top', 0) > 0])
        paper = box(*profile._inside(profile.bed_papers(machine)[name], profile.reach(machine)))
        low = unary_union([box(*r) for r in bed.get('low_areas', [])]) or paper
        self.knife = paper.intersection(low).difference(covered)
        barred = unary_union([box(*z.rect) for z in machine.zones if z.z is None and not z.carried])
        head = box(*machine.travel_area).difference(barred)
        self.camera = affinity.translate(head, *camera).intersection(self.window).difference(covered)

    def to_bed(self, turned):
        cx, cy = self.corner
        return [0, -1, -1, 0, cx + HALF, cy + PAGE[0]] if turned else [0, 1, 1, 0, cx, cy]

    def to_half(self, turned):
        cx, cy = self.corner
        return [0, -1, -1, 0, cy + PAGE[0], cx + HALF] if turned else [0, 1, 1, 0, -cy, -cx]

    def region(self, turned):
        '''The knife's reach on a half (half mm).'''
        g = affinity.affine_transform(self.knife, self.to_half(turned))
        return g.intersection(box(0, 0, PAGE[0], HALF)).buffer(-REACH_IN)

    def seen(self):
        '''Where the camera sees a mark whole in both passes (half mm).'''
        a, b = (affinity.affine_transform(self.camera, self.to_half(t)) for t in (False, True))
        return a.intersection(b).buffer(-(MARK / 2 + 1.5), join_style='mitre').simplify(0.5)


def mark_spots(frame):
    '''Four spots per half as far apart as the camera allows (the largest hull of the area's corners).'''
    area = frame.seen()
    polys = list(area.geoms) if isinstance(area, MultiPolygon) else [area]
    pts = [tuple(p) for g in polys if not g.is_empty for p in np.round(g.exterior.coords[:-1], 2)]
    if len(pts) < 4:
        return []
    best = max(itertools.combinations(pts, 4), key=lambda q: Polygon(q).convex_hull.area)
    return [tuple(p) for p in Polygon(best).convex_hull.exterior.coords[:-1]]


@lru_cache(maxsize=4)
def _aruco_cells(mid):
    import cv2
    d = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    return tuple(tuple(int(c < 128) for c in row) for row in cv2.aruco.generateImageMarker(d, mid, 6))


def marks(frame):
    '''Each half's marks on the page: {id, half, x, y (its middle), cells (6x6, 1 = black)}.'''
    if not hasattr(frame, '_spots'):
        frame._spots = mark_spots(frame)
    out = []
    for h in (0, 1):
        for k, (u, v) in enumerate(frame._spots):
            mid = MARK_ID + 4 * h + k
            out.append({'id': mid, 'half': h, 'x': u, 'y': v + h * HALF, 'cells': _aruco_cells(mid)})
    return out


def mark_d(m):
    c, x0, y0 = MARK / 6, m['x'] - MARK / 2, m['y'] - MARK / 2
    return ''.join(f'M{x0 + i * c:.3f} {y0 + j * c:.3f}h{c:.3f}v{c:.3f}h{-c:.3f}z'
                   for j, row in enumerate(m['cells']) for i, on in enumerate(row) if on)


# A sticker: its drawing, where it goes on the page, its cut

def drawing(data, item):
    return svg.load_cached(Path(data) / item.svg)


def ink(d):
    '''Its ink box, the drawing's mm, y down.'''
    pts = [p[:, :2] for sh in d.shapes if not sh.background for p in sh.paths if len(p)]
    pts += [im.corners() for im in d.images]
    if not pts:
        return (0.0, 0.0, *d.size)
    a = np.vstack(pts)
    return float(a[:, 0].min()), float(a[:, 1].min()), float(a[:, 0].max()), float(a[:, 1].max())


def matrix(item, d):
    '''Its mm (y down) -> page mm, [a, b, d, e, xoff, yoff]; the SVG transform says the same.'''
    x0, y0, x1, y1 = ink(d)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    r = np.radians(item.rotate)
    c, s = np.cos(r) * item.scale, np.sin(r) * item.scale
    return [c, -s, s, c, item.x - c * cx + s * cy, item.y - s * cx - c * cy]


def transform(item, d):
    x0, y0, x1, y1 = ink(d)
    return (f'translate({item.x:.3f} {item.y:.3f}) rotate({item.rotate}) scale({item.scale:.5f}) '
            f'translate({-(x0 + x1) / 2:.3f} {-(y0 + y1) / 2:.3f})')


@lru_cache(maxsize=256)
def _cut_rings(path, mtime, mode, margin):
    d = svg.load_cached(path)
    if mode == 'contour':
        return tuple(map(tuple, (np.round(r, 3) for r in cuts.contour(d.shapes, margin=margin))))
    held = set(cuts.outermost(d.shapes))
    rings = []
    for sh in d.shapes:
        if sh.index in held:
            polys = [Polygon(p).buffer(0) for p, c in zip(sh.paths, sh.closed) if (c or sh.fill) and len(p) >= 3]
            polys = [q for q in polys if q.area > 0]
            if polys:
                g = max(polys, key=lambda q: q.area)
                g = max(getattr(g, 'geoms', [g]), key=lambda q: q.area)
                rings.append(np.round(np.asarray(g.exterior.coords)[:, :2], 3))
    return tuple(map(tuple, rings))


def cut_rings(data, item, d):
    '''Its cut lines on the page: [(n, 2)]. none: its ink box (where it is, for the checks).'''
    path = Path(data) / item.svg
    if item.cut == 'none':
        x0, y0, x1, y1 = ink(d)
        rings = [np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]])]
    else:
        rings = [np.array(r) for r in _cut_rings(str(path), path.stat().st_mtime_ns, item.cut, item.margin / item.scale)]
    m = matrix(item, d)
    return [np.c_[m[0] * r[:, 0] + m[1] * r[:, 1] + m[4], m[2] * r[:, 0] + m[3] * r[:, 1] + m[5]] for r in rings]


def footprint(rings):
    return unary_union([Polygon(r).buffer(0) for r in rings if len(r) >= 3])


def check(sheet, data, frame):
    '''Each item: its cut on the page, the pass(es) it fits, what is wrong.'''
    regions = {t: frame.region(t).buffer(0.02) for t in (False, True)}   # a hair: a spot found on the edge
    ms = marks(frame) if sheet.marks else []
    spots = [box(m['x'] - MARK / 2 - 1, m['y'] - MARK / 2 - 1, m['x'] + MARK / 2 + 1, m['y'] + MARK / 2 + 1) for m in ms]
    out, feet = {}, {}
    for it in sheet.items:
        d = drawing(data, it)
        rings = cut_rings(data, it, d)
        foot = footprint(rings)
        feet[it.id] = foot
        problems, fits = [], []
        c = foot.centroid
        h = 0 if c.y < HALF else 1
        if foot.is_empty:
            problems.append('nothing to cut')
        elif not box(0, h * HALF, PAGE[0], (h + 1) * HALF).contains(foot):
            problems.append('off its half' if box(0, 0, *PAGE).contains(foot) else 'off the page')
        else:
            local = affinity.translate(foot, 0, -h * HALF)
            fits = [p for p, t in (('A', False), ('B', True)) if regions[t].contains(local)]
            if not fits:
                problems.append('out of reach in both passes')
        if any(foot.intersects(s) for s in spots):
            problems.append('on a mark')
        out[it.id] = {'half': h, 'fits': fits, 'pass': fits[0] if fits else None, 'problems': problems,
                      'cuts': [r.round(3).tolist() for r in rings], 'w': (ink(d)[2] - ink(d)[0]) * it.scale,
                      'h': (ink(d)[3] - ink(d)[1]) * it.scale}
    near = {k: f.buffer(sheet.gap / 2) for k, f in feet.items()}
    for a, b in itertools.combinations(near, 2):
        if near[a].intersects(near[b]):
            out[a]['problems'].append(f'too close to {b}')
            out[b]['problems'].append(f'too close to {a}')
    return out


def _polys(g):
    return [q for q in getattr(g, 'geoms', [g]) if q.geom_type == 'Polygon' and not q.is_empty]


def _raster(g, x0, y0, res, w, h):
    '''A geometry as cells (h, w) of `res` mm from (x0, y0): 1 inside.'''
    import cv2
    img = np.zeros((h, w), np.float32)
    px = lambda ring: [np.round((np.asarray(ring.coords)[:, :2] - [x0, y0]) / res * 16).astype(np.int32)]
    for q in _polys(g):
        cv2.fillPoly(img, px(q.exterior), 1.0, cv2.LINE_8, 4)
        for r in q.interiors:
            cv2.fillPoly(img, px(r), 0.0, cv2.LINE_8, 4)
    return img


def place_free(sheet, data, frame, item, res=0.5):
    '''A spot for an item: the first (half, pass, row, column) where it fits that pass and clears
    the others and the marks; None: nowhere (it stays where it is). On a grid of `res` mm: the free
    cells correlated with the item's (OpenCV's filter2D, by FFT for a kernel this size), the spot
    then checked exactly.'''
    import cv2
    d = drawing(data, item)
    others = [footprint(cut_rings(data, o, drawing(data, o))).buffer(sheet.gap) for o in sheet.items if o.id != item.id]
    others += [box(m['x'] - MARK / 2 - 1, m['y'] - MARK / 2 - 1, m['x'] + MARK / 2 + 1, m['y'] + MARK / 2 + 1)
               for m in (marks(frame) if sheet.marks else [])]
    taken = unary_union(others) if others else Polygon()
    foot = footprint(cut_rings(data, item.model_copy(update={'x': 0.0, 'y': 0.0}), d))
    if foot.is_empty:
        return None
    grown = foot.buffer(res)                    # the cells see it a cell bigger: never too close
    kx0, ky0, kx1, ky1 = grown.bounds
    kernel = _raster(grown, kx0, ky0, res, int(np.ceil((kx1 - kx0) / res)) + 1, int(np.ceil((ky1 - ky0) / res)) + 1)
    for h in (0, 1):
        for t in (False, True):
            reg = affinity.translate(frame.region(t).buffer(-0.05), 0, h * HALF)
            rx0, ry0, rx1, ry1 = reg.bounds
            w, hh = int(np.ceil((rx1 - rx0) / res)) + 1, int(np.ceil((ry1 - ry0) / res)) + 1
            if kernel.shape[0] > hh or kernel.shape[1] > w:
                continue
            blocked = 1 - _raster(reg.buffer(-res), rx0, ry0, res, w, hh) + _raster(taken, rx0, ry0, res, w, hh)
            hits = cv2.filter2D(blocked, -1, kernel, anchor=(0, 0), borderType=cv2.BORDER_CONSTANT)
            hits = hits[:hh - kernel.shape[0] + 1, :w - kernel.shape[1] + 1]
            for j, i in np.argwhere(hits < 0.5)[:200]:
                x, y = rx0 + i * res - kx0, ry0 + j * res - ky0
                f = affinity.translate(foot, x, y)
                if reg.contains(f) and not f.intersects(taken):
                    return round(float(x), 2), round(float(y), 2)
    return None


# The page: every sticker's SVG nested, prefixed

_ROOT = re.compile(r'<svg\b[^>]*>', re.S)
_ATTR = lambda name: re.compile(rf'\s{name}\s*=\s*(["\'])(.*?)\1', re.S)
PX = {'px': 1, '': 1, 'mm': 96 / 25.4, 'cm': 960 / 25.4, 'in': 96, 'pt': 96 / 72, 'pc': 16}


def _px(v):
    m = re.match(r'\s*([-+.\deE]+)\s*([a-z]*)', v or '')
    return float(m.group(1)) * PX.get(m.group(2), 1) if m else None


def _prefix_css(css, p):
    '''Selectors scoped to the sticker's root, its classes and ids prefixed; declarations kept.'''
    def sel(m):
        parts = []
        for s in m.group(1).split(','):
            s = re.sub(r'([.#])(-?[A-Za-z_][\w-]*)', lambda q: q.group(1) + p + q.group(2), s.strip())
            parts.append(s if s.startswith('@') or not s else f'#{p}root {s}')
        return ', '.join(parts) + '{'
    return re.sub(r'([^{}]+)\{', sel, css)


def nested(text, w, h, p):
    '''A sticker's SVG as a nested <svg> w x h (the page's mm) at 0, 0, everything named prefixed by p.'''
    text = re.sub(r'<\?xml.*?\?>|<!DOCTYPE[^>]*>|<!--.*?-->', '', text, flags=re.S)
    m = _ROOT.search(text)
    end = text.rfind('</svg>')
    root, body = m.group(0), text[m.end():end]
    vb = _ATTR('viewBox').search(root)
    if not vb:
        width, height = (_ATTR(k).search(root) for k in ('width', 'height'))
        vw, vh = (_px(a.group(2)) if a else None for a in (width, height))
        root = root[:-1] + f' viewBox="0 0 {vw or w * 96 / 25.4} {vh or h * 96 / 25.4}">'
    root = re.sub(r'\s(width|height|x|y|id|version)\s*=\s*(["\']).*?\2', '', root, flags=re.S)
    root = re.sub(r'\sxmlns\s*=\s*(["\']).*?\1', '', root)
    root = root[:-1].rstrip('/') + f' id="{p}root" x="0" y="0" width="{w:.4f}" height="{h:.4f}">'
    body = re.sub(r'(<style\b[^>]*>)(.*?)(</style>)', lambda q: q.group(1) + _prefix_css(q.group(2), p) + q.group(3),
                  body, flags=re.S)
    out = root + body + '</svg>'
    out = re.sub(r'(\sid\s*=\s*)(["\'])(.*?)\2', lambda q: f'{q.group(1)}{q.group(2)}{p}{q.group(3)}{q.group(2)}', out)
    out = out.replace(f'id="{p}{p}root"', f'id="{p}root"')
    out = re.sub(r'url\(\s*(["\']?)#', lambda q: f'url({q.group(1)}#{p}', out)
    out = re.sub(r'(href\s*=\s*)(["\'])#', lambda q: f'{q.group(1)}{q.group(2)}#{p}', out)
    out = re.sub(r'(\sclass\s*=\s*)(["\'])(.*?)\2',
                 lambda q: q.group(1) + q.group(2) + ' '.join(p + c for c in q.group(3).split()) + q.group(2), out)
    return out


def preview(text, w, h):
    '''The file with its size in mm and a viewBox: an <image> scales it.'''
    m = _ROOT.search(text)
    root = m.group(0)
    if not _ATTR('viewBox').search(root):
        width, height = (_ATTR(k).search(root) for k in ('width', 'height'))
        vw, vh = (_px(a.group(2)) if a else None for a in (width, height))
        root = root[:-1] + f' viewBox="0 0 {vw or w * 96 / 25.4} {vh or h * 96 / 25.4}">'
    root = re.sub(r'\s(width|height)\s*=\s*(["\']).*?\2', '', root, flags=re.S)
    root = root[:-1].rstrip('/') + f' width="{w:.4f}mm" height="{h:.4f}mm">'
    return text[:m.start()] + root + text[m.end():]


def page_svg(sheet, data, frame, stamp=''):
    '''The page to print: the stickers, the marks, ticks where the halves are cut apart, the sheet's name.'''
    parts = []
    for n, it in enumerate(sheet.items):
        d = drawing(data, it)
        text = (Path(data) / it.svg).read_text(errors='replace')
        parts.append(f'<g transform="{transform(it, d)}">{nested(text, *d.size, f"s{n}-")}</g>')
    if sheet.marks:
        parts += [f'<path d="{mark_d(m)}" fill="#000"/>' for m in marks(frame)]
    tick = 'stroke="#999" stroke-width="0.15"'
    parts.append(f'<path d="M5 {HALF}h5M{PAGE[0] - 10} {HALF}h5" {tick}/>')
    if stamp:
        for h, y in ((0, HALF - 1.4), (1, HALF + 2.6)):
            parts.append(f'<text x="12" y="{y}" font-size="1.8" font-family="sans-serif" fill="#999">'
                         f'limn sheet {stamp} · half {h + 1}</text>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'width="{PAGE[0]}mm" height="{PAGE[1]}mm" viewBox="0 0 {PAGE[0]} {PAGE[1]}">\n'
            + '\n'.join(parts) + '\n</svg>\n')


def ring_d(rings):
    return ''.join('M' + 'L'.join(f'{x:.2f} {y:.2f}' for x, y in r) + 'Z' for r in rings)


def geom_d(g, dy=0.0):
    polys = list(g.geoms) if hasattr(g, 'geoms') else [g]
    rings = []
    for q in polys:
        if q.is_empty or q.geom_type != 'Polygon':
            continue
        rings += [np.asarray(q.exterior.coords)] + [np.asarray(r.coords) for r in q.interiors]
    return ring_d([r + [0, dy] for r in rings])


def state(sheet, data, frame):
    checks = check(sheet, data, frame)
    return {
        'page': list(PAGE), 'half': HALF, 'marks_on': sheet.marks, 'gap': sheet.gap, 'mark': MARK,
        'regions': [{'half': h, 'pass': p, 'd': geom_d(frame.region(t), h * HALF)}
                    for h in (0, 1) for p, t in (('A', False), ('B', True))],
        'marks': [{**m, 'd': mark_d(m)} for m in marks(frame)] if sheet.marks else [],
        'items': [{**it.model_dump(), **checks[it.id], 'size': list(drawing(data, it).size),
                   'ink': list(ink(drawing(data, it)))} for it in sheet.items],
    }
