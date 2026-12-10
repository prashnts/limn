'''Inkjet v1 boards (2026-12-10): the VOBOR UV solder mask's photomask, as big as the clad (user: easier to apply),
mirrored (ink side down on the board), for the S marker on film:
- pads black: each board's F.Mask grown MASK_GROW a side (alignment by hand, the pen's ±0.2-0.3 between picks),
- the 8 cut-guide corner squares and the 3 rings (outlines) to line the film up on the etched copper,
- the clad's outline (camera-measured corners) to cut the film to,
- "limn 2.4 noop.pw" (user) in the power board's GND pour: copper letters through the mask.
Everything in the clad's frame as drawn: board copper landed at the plan + COPPER_OFF (rings by the camera).
    PYTHONPATH=. .venv/bin/python notebooks/pcb-20261210/maskfilm.py [--at X,Y]
        -> maskfilm-pads.svg (copper colour: a PCB object), maskfilm-lines.svg (strokes), maskfilm.json (origins),
           ~/limn-shot/pcb-20261210/maskfilm-preview.png (unmirrored over the copper)
--at: the film position of the clad's low corner (bed mm), default the clad's own. --ink-up: not mirrored, for the
ink side up, away from the wet mask (it can dissolve marker ink; the film stays reusable) -> maskfilm-up-*.svg
'''
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import shapely
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from plot import kicad, svg
from plot.fonts import _line_strokes
from plot.geometry import region

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BOARDS = {'inkjet_v1_driver_board': (28.0, 29.0), 'inkjet_v1_power_board': (28.0, 65.0)}   # ui_job.py
SIZE = (48.0, 31.8)
COPPER_OFF = (-0.82, 0.65)          # where the S's ink landed vs the plan (camera on the 3 rings, 2026-12-10)
MASK_GROW = 0.1
RINGS = [(23.0, 31.0), (81.0, 31.0), (23.0, 118.0)]
SQ = 1.2
TEXT, CAP = 'limn 2.4 noop.pw', 1.6
NO_MIRROR = False


def layer_shapes(board, layers, grow=None):
    '''A board's layers as polygons in its own mm (y up, low corner of its outline at 0,0); grow: a copy with
    pad_to_mask_clearance set (KiCad grows F.Mask by it).'''
    src = ROOT / 'docs' / 'kicad' / f'{board}.kicad_pcb'
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        if grow is not None:
            text = re.sub(r'\(pad_to_mask_clearance [\d.]+\)', f'(pad_to_mask_clearance {grow})', src.read_text())
            (tmp / src.name).write_text(text)
            src = tmp / src.name
        f = kicad.to_svgs(src, tmp / 'svg', layers=layers + ['Edge.Cuts'])[0]
        d = svg.load(f)
    h = d.size[1]
    polys, outline = [], None
    for sh in d.shapes:
        rings = [np.column_stack([p[:, 0], h - p[:, 1]]) for p in sh.paths if len(p) > 2]
        if not rings:
            continue
        if sh.fill:
            polys.append(region([r if c else np.vstack([r, r[:1]]) for r, c in zip(rings, sh.closed)], sh.rule))
        else:
            pts = np.vstack(rings)
            b = (pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max())
            if b[2] - b[0] > 40:            # the board outline (Edge.Cuts)
                outline = b
    area = unary_union(polys)
    return affinity.translate(area, -outline[0], -outline[1]), outline


def text_strokes(text, cap):
    pts, c, w = _line_strokes('futural', text, None)
    k = cap / c
    out = []
    for p in pts:
        q = np.column_stack([p[:, 0] * k, -p[:, 1] * k])           # y up from the baseline
        if np.ptp(q, axis=0).max() < 0.5:                          # a dot ('.'): too small to draw, the slicer
            m = q.mean(axis=0)                                     # leaves it out; a 0.45 mm dash instead
            q = np.array([m - [0.225, 0], m + [0.225, 0]])
        out.append(q)
    return out, w * k


def main(at=None):
    clad = json.loads((HERE / 'clad.json').read_text())
    corners = clad['corners']
    poly_clad = [corners['minX minY'], corners['maxX minY'], corners['maxX maxY'], corners['minX maxY']]
    pads, copper = [], {}
    for b, (x, y) in BOARDS.items():
        m, _ = layer_shapes(b, ['F.Mask'], grow=MASK_GROW)
        cu, _ = layer_shapes(b, ['F.Cu'])
        pads.append(affinity.translate(m, x + COPPER_OFF[0], y + COPPER_OFF[1]))
        copper[b] = affinity.translate(cu, x + COPPER_OFF[0], y + COPPER_OFF[1])
    squares = []
    for b, (x, y) in BOARDS.items():
        x0, y0, x1, y1 = x + COPPER_OFF[0], y + COPPER_OFF[1], x + SIZE[0] + COPPER_OFF[0], y + SIZE[1] + COPPER_OFF[1]
        squares += [box(x0 - SQ, y0 - SQ, x0, y0), box(x1, y0 - SQ, x1 + SQ, y0), box(x0 - SQ, y1, x0, y1 + SQ),
                    box(x1, y1, x1 + SQ, y1 + SQ)]
    black = unary_union(pads + squares)
    # the text: each part in a copper area of the power board (GND pour first), 0.35 mm of copper round its ink,
    # clear of the pad openings and of each other (user: different places are fine; one line didn't fit the band)
    pour = copper['inkjet_v1_power_board']
    pieces = sorted(shapely.get_parts(pour), key=lambda q: -q.area)[:4]
    text, taken, spots = [], [], []
    for part in TEXT.split('  ') if '  ' in TEXT else ['limn 2.4', 'noop.pw']:
        strokes, tw = text_strokes(part, CAP)
        ink = unary_union([LineString(s).buffer(0.2) if len(s) > 1 else Point(s[0]).buffer(0.2) for s in strokes])
        spot = None
        for piece in pieces:
            x0, y0, x1, y1 = piece.bounds
            for ty in np.arange(y1 - CAP - 0.6, y0, -0.1):          # from the top of the piece down
                for tx in np.arange(x0 + 0.4, x1 - tw, 0.2):
                    t = affinity.translate(ink, tx, ty)
                    if piece.contains(t.buffer(0.35)) and not t.buffer(0.3).intersects(black) \
                            and not any(t.buffer(1.0).intersects(o) for o in taken):
                        spot = (tx, ty)
                        break
                if spot:
                    break
            if spot:
                break
        if spot is None:
            raise SystemExit(f'no room for {part!r} in the pour')
        taken.append(affinity.translate(ink, *spot))
        spots.append([round(spot[0], 2), round(spot[1], 2), part])
        text += [s + np.array(spot) for s in strokes]
    spot, tw = spots, sum(text_strokes(s[2], CAP)[1] for s in spots)
    rings = [(x + COPPER_OFF[0], y + COPPER_OFF[1]) for x, y in RINGS]
    # mirrored about the clad's middle (ink side down), then moved to `at`
    cx = np.mean([p[0] for p in poly_clad])
    sgn = 1 if NO_MIRROR else -1      # ink side up (no mirror): wet mask resin can dissolve marker ink
    mir = lambda g: affinity.scale(g, sgn, 1, origin=(cx, 0))
    mx = lambda p: np.column_stack([cx + sgn * (p[:, 0] - cx), p[:, 1]])
    clad_m = mx(np.array(poly_clad + [poly_clad[0]]))
    low = clad_m.min(axis=0)
    dx, dy = (0.0, 0.0) if at is None else (at[0] - low[0], at[1] - low[1])
    T = lambda g: affinity.translate(mir(g), dx, dy)
    Tp = lambda p: mx(p) + np.array([dx, dy])
    black_m = T(black)
    lines = [Tp(clad_m * 0 + np.array(poly_clad + [poly_clad[0]]))]        # the clad's outline
    for x, y in rings:
        a = np.linspace(0, 2 * np.pi, 49)
        lines.append(Tp(np.column_stack([x + 1.8 * np.cos(a), y + 1.8 * np.sin(a)])))
    lines += [Tp(s) for s in text]
    # SVGs in bed mm: origin = their box's low corner
    allpts = np.vstack([np.array(black_m.bounds).reshape(2, 2)] + lines)
    ox, oy = np.floor(allpts.min(axis=0)) - 1
    W, H = np.ceil(allpts.max(axis=0) - [ox, oy]) + 1

    def path_d(g):
        out = []
        for p in shapely.get_parts(g):
            for r in [p.exterior, *p.interiors]:
                c = np.array(r.coords)
                out.append('M ' + ' L '.join(f'{x - ox:.3f},{H - (y - oy):.3f}' for x, y in c) + ' Z')
        return ' '.join(out)
    stem = 'maskfilm-up' if NO_MIRROR else 'maskfilm'
    (HERE / f'{stem}-pads.svg').write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}mm" height="{H}mm" viewBox="0 0 {W} {H}">\n'
        f'<path d="{path_d(black_m)}" style="fill:#C83434;fill-rule:evenodd;stroke:none"/>\n</svg>\n')
    (HERE / f'{stem}-lines.svg').write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}mm" height="{H}mm" viewBox="0 0 {W} {H}">\n' + '\n'.join(
            '<polyline points="' + ' '.join(f'{x - ox:.3f},{H - (y - oy):.3f}' for x, y in l)
            + '" style="fill:none;stroke:#000000;stroke-width:0.3"/>' for l in lines) + '\n</svg>\n')
    meta = {'origin': [float(ox), float(oy)], 'size': [float(W), float(H)], 'text_at': spot,
            'text_w': round(tw, 2), 'mirror_x': round(float(cx), 3), 'moved': [round(dx, 3), round(dy, 3)],
            'pads': len(shapely.get_parts(unary_union(pads)))}
    (HERE / f'{stem}.json').write_text(json.dumps(meta, indent=1, default=str) + '\n')
    print(meta)
    # preview, unmirrored, over the copper: what the board will look like
    S = 12
    x0, y0 = 14.0, 22.0
    Wp, Hp = 78.0, 106.0
    def pd(g):
        return ' '.join('M ' + ' L '.join(f'{(x - x0) * S:.1f},{(Hp - (y - y0)) * S:.1f}' for x, y in np.array(r.coords)) + ' Z'
                        for p in shapely.get_parts(g) for r in [p.exterior, *p.interiors])
    body = [f'<rect width="{Wp * S}" height="{Hp * S}" fill="#2e6b3a"/>',                       # the mask (green)
            f'<path d="{pd(unary_union(list(copper.values())))}" fill="#3f8a4c" fill-rule="evenodd"/>',   # copper under it
            f'<path d="{pd(black)}" fill="#c87533" fill-rule="evenodd"/>']                     # mask open: copper shows
    for s in text:
        body.append('<polyline points="' + ' '.join(f'{(x - x0) * S:.1f},{(Hp - (y - y0)) * S:.1f}' for x, y in s)
                    + f'" fill="none" stroke="#c87533" stroke-width="{0.3 * S}" stroke-linecap="round"/>')
    pc = np.array(poly_clad + [poly_clad[0]])
    body.append('<polyline points="' + ' '.join(f'{(x - x0) * S:.1f},{(Hp - (y - y0)) * S:.1f}' for x, y in pc)
                + '" fill="none" stroke="#111" stroke-width="3"/>')
    prev = Path.home() / 'limn-shot' / 'pcb-20261210' / 'maskfilm-preview.svg'
    prev.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{Wp * S}" height="{Hp * S}">\n' + '\n'.join(body) + '\n</svg>\n')
    subprocess.run(['rsvg-convert', '-o', str(prev.with_suffix('.png')), str(prev)], check=True)
    print(prev.with_suffix('.png'))


if __name__ == '__main__':
    at = None
    NO_MIRROR = '--ink-up' in sys.argv
    if '--at' in sys.argv:
        at = tuple(float(v) for v in sys.argv[sys.argv.index('--at') + 1].split(','))
    main(at)
