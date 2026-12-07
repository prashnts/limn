# copper of the job's boards in bed mm: polygons (filled red shapes), white = holes
import json, numpy as np
from pathlib import Path
from plot import svg
from plot.job import Obj, Placement
DATA = Path('/home/noop/repo/limn/.plot-data')

def objs():
    j = json.load(open(DATA / 'job.json'))
    return {o['id']: Obj(**o) for o in j['objects']}

def shapes(o, placement=None):
    '''[(fill, [bed polygon arrays])] for an Obj'''
    d = svg.load_cached(DATA / o.svg, o.tolerance)
    p = placement or o.placement
    out = []
    for sh in d.shapes:
        polys = []
        for path in sh.paths:
            a = np.asarray(path, float)[:, :2] * o.scale
            a[:, 1] = d.size[1] * o.scale - a[:, 1]
            polys.append(p.apply(a))
        out.append(((sh.fill or '').lower(), (sh.stroke or '').lower(), polys, d))
    return out

import subprocess, cv2
PX = 20.0                       # bed raster px/mm
BED0 = (30.0, 10.0)             # bed raster origin (mm)
BEDWH = (90.0, 120.0)

def svg_png(o, out):
    subprocess.run(['rsvg-convert', '-d', str(PX * 25.4), '-p', str(PX * 25.4), '-b', 'black', str(DATA / o.svg), '-o', out], check=True)
    return cv2.imread(out)

def svg_to_bed(o, placement=None):
    '''2x3 affine: svg raster px -> bed mm'''
    d = svg.load_cached(DATA / o.svg, o.tolerance)
    p = placement or o.placement
    r = np.radians(p.rotate); c, s = np.cos(r), np.sin(r); k = o.scale / PX; h = d.size[1] * o.scale
    # local (u, h - v) then rotate + shift
    return np.array([[c * k, s * k, -s * h + p.x], [s * k, -c * k, c * h + p.y]])

def bed_px(A):
    '''compose bed mm affine -> bed raster px'''
    B = np.array([[PX, 0, -BED0[0] * PX], [0, PX, -BED0[1] * PX], [0, 0, 1]])
    return (B @ np.vstack([A, [0, 0, 1]]))[:2]

def copper_bed(placements=None, tmp=str(Path(__file__).parent / 'tmp')):
    '''bed raster of copper (255) for both boards'''
    O = objs(); out = np.zeros((int(BEDWH[1] * PX), int(BEDWH[0] * PX)), np.uint8)
    for k in ('camera_board-2', 'etch_panel'):
        o = O[k]; im = svg_png(o, f'{tmp}/{k}.png')
        b, g, r = cv2.split(im)
        cu = (((r > 150) & (g < 120)) | ((r > 180) & (g > 180) & (b > 170) & (b < 230))).astype(np.uint8) * 255
        M = bed_px(svg_to_bed(o, (placements or {}).get(k)))
        out = np.maximum(out, cv2.warpAffine(cu, M, out.shape[::-1], flags=cv2.INTER_AREA))
    return out

def to_bed(x, y):
    return BED0[0] + x / PX, BED0[1] + y / PX
