# 2026-11-25 night: the Kapton windows (User.1, tools/kapton.py) cut by force with the knife docked by hand, each
# board placed as fit.json says (photo.py: the copper seen against the knife's own squares).
# PYTHONPATH=../../..:. ../../../.venv/bin/python cut.py [panel|cam|both] [--g 20] [--manual] [--go] [--skip N]
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from shapely.geometry import box
from shapely.ops import unary_union

import fid
import geo
from plot.register import moved

HERE = Path(__file__).parent
OFF = {'camera_board-2': (99.125, 96.1518), 'etch_panel': (99.95, 99.95)}     # board mm - svg mm (holes, 8 µm)


GROW = 0.1         # mm more round every window (pads + 0.2): the photo fit is good to ~0.1-0.3
JOIN = 0.9         # mm: windows closer than this become one (user, 23:55: join where the mask isn't that useful: the slivers; 1.3 bared the Zero's whole fan-out)


def windows(key, placement, grow=GROW, join=JOIN):
    '''the board's User.1 rectangles, merged (grown, gaps under join closed), on the bed: shapely polygons'''
    B = json.loads((HERE / 'tmp/board.json').read_text())[key]
    o = geo.objs()[key]
    h = geo.svg.load_cached(geo.DATA / o.svg, o.tolerance).size[1] * o.scale
    ox, oy = OFF[key]
    out = []
    u = unary_union([box(*r).buffer(grow + join / 2, join_style=2) for r in B['rects']]).buffer(-join / 2, join_style=2)
    u = u.simplify(0.01)
    for g in getattr(u, 'geoms', None) or [u]:
        pts = np.asarray(g.exterior.coords)
        local = np.column_stack([pts[:, 0] - ox, h - (pts[:, 1] - oy)])
        out.append(placement.apply(local))
    return out


W_CU = 0.8         # over copper: 16 g of 20 (12 g: too shallow, tore when weeded; 20 g: scraped the copper)
STEP = 0.035       # mm the copper sits higher under the Kapton: Z up by it too at each edge
MARGIN = 0.3       # mm round the drawn copper: the etch's slop + the fit's (~0.1-0.3 tonight)


def copper_weight(pl, w_cu=W_CU, margin=MARGIN):
    '''weight(x, y): w_cu over the boards' copper (as fitted, grown by margin), 1 over the board'''
    cu = geo.copper_bed(pl)
    k = 2 * int(round(margin * geo.PX)) + 1
    cu = cv2.dilate(cu, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))

    def w(x, y):
        c, r = int(round((x - geo.BED0[0]) * geo.PX)), int(round((y - geo.BED0[1]) * geo.PX))
        return w_cu if 0 <= r < cu.shape[0] and 0 <= c < cu.shape[1] and cu[r, c] else 1.0
    return w


def order(polys, start=(60.0, 150.0)):
    left, at, out = list(polys), np.array(start), []
    while left:
        i = min(range(len(left)), key=lambda k: np.linalg.norm(left[k].mean(axis=0) - at))
        p = left.pop(i)
        out.append(p)
        at = p.mean(axis=0)
    return out


def placements():
    O = geo.objs()
    f = json.loads((HERE / 'fit.json').read_text())['fits'] if (HERE / 'fit.json').exists() else {}
    return {k: (moved(O[k].placement, f[k]) if k in f else O[k].placement) for k in OFF}, f


if __name__ == '__main__':
    which = next((a for a in sys.argv[1:] if a in ('panel', 'cam', 'both')), 'panel')
    g = float(sys.argv[sys.argv.index('--g') + 1]) if '--g' in sys.argv else fid.G
    keys = {'panel': ['etch_panel'], 'cam': ['camera_board-2'], 'both': ['etch_panel', 'camera_board-2']}[which]
    pl, f = placements()
    print('fit', f)
    polys = order([p for k in keys for p in windows(k, pl[k])])
    allp = np.concatenate(polys)
    print(len(polys), 'windows; X', allp[:, 0].min().round(2), allp[:, 0].max().round(2), 'Y', allp[:, 1].min().round(2), allp[:, 1].max().round(2))
    assert 27 < allp[:, 1].min() and allp[:, 1].max() < 116, 'a window near the masking tape'
    weight = copper_weight(pl)
    st = [fid.step([np.column_stack([p, np.zeros(len(p))])], g, weight) for p in polys]
    for s_ in st:
        s_['force']['step'] = STEP
    seg = [(np.hypot(*np.diff(np.asarray(c)[:, :2], axis=0).T), np.asarray(c)[1:, 4]) for s_ in st for c in s_['paths']]
    total = sum(l.sum() for l, _ in seg)
    light = sum(l[w < 1].sum() for l, w in seg)
    print(f'cut length {total:.0f} mm, over copper (lighter) {light:.0f} mm = {100 * light / total:.0f} %')
    skip = int(sys.argv[sys.argv.index('--skip') + 1]) if '--skip' in sys.argv else 0
    fid.run(st[skip:], f'run-cut-{which}')
