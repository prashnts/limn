# Limn plot - a printed sheet on the bed: its marks found by the tool camera, the page -> bed fit, the cuts
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# A half of a printed sheet (sheet/printed/<stamp>.json: what is on the paper, whatever the layout became
# since) lies on the A5 frame in a pass (sheet.py). The empty head goes over each of its 4 marks (from -X -Y,
# a fresh undistorted picture: bed mm, +X right, +Y up), the marker found by its id (upscaled 2-3x when not
# found as is: a blurred mark with glints beside it at the paper's edge), an affine fit page -> bed (the
# printer stretches the page: 2026-11-29 0.43 / 0.21 %). The stickers this pass cuts go through the fit onto
# the bed, cut by force. Where the knife really cuts (its tag, live.knife_dxy) is live's, not this.
# 2026-11-29 (notebooks/sheet-20261129), thin coated sticker paper over two papers, clamped at the edges only:
# 12-45 g only scored the coating (the sheet floats: 35 g took 0.35 mm here, 1.14 mm 3 mm away); 65 g twice
# cut it clean; 80 g dragged the sheet (a squashed rect); travels at hop 0.8 scraped the print (hop 2, 3).
import io
import threading
import time

import numpy as np
import requests
from shapely.geometry import LineString

from . import knife
from . import sheet as S
from .tools import Knife

PPM = 16.0                  # px/mm the pictures are asked at
APPROACH = 0.5              # mm: each mark from -X -Y (Y backlash)
TRAVEL_Z = 8.0              # the empty head's Z
CUT = dict(g=65.0, passes=2, alternate=False, dig_max=1.5)      # 2026-11-29: what cut the sticker paper clean
# over live's defaults, not the screen's saved settings (mesh_fill there touched the knife on a 10 mm grid)
LIVE = dict(hop=2.0, travel_clear=3.0, keep_knife=False, keep_tool=False, prime=False, spacing=3.0, mesh_fill=False)


def expected(frame, half, turned):
    '''The half's marks: [{id, page: [x, y], bed: [X, Y]}], where they are when the paper is where it should be.'''
    a = frame.to_bed(turned)
    out = []
    for m in S.marks(frame):
        if m['half'] == half:
            u, v = m['x'], m['y'] - half * S.HALF
            out.append(dict(id=m['id'], page=[m['x'], m['y']], bed=[a[0] * u + a[1] * v + a[4], a[2] * u + a[3] * v + a[5]]))
    return out


def find(img, mid):
    '''A marker's middle in a picture (px), None: not there; and every id seen.'''
    import cv2
    grey = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2GRAY) if np.asarray(img).ndim == 3 else np.asarray(img)
    seen = set()
    for up, win in ((1, (3, 23, 10)), (2, (3, 23, 10)), (3, (3, 23, 10)), (2, (11, 91, 20))):
        p = cv2.aruco.DetectorParameters()
        p.adaptiveThreshWinSizeMin, p.adaptiveThreshWinSizeMax, p.adaptiveThreshWinSizeStep = win
        p.polygonalApproxAccuracyRate = 0.08
        p.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
        g = cv2.resize(grey, None, fx=up, fy=up, interpolation=cv2.INTER_CUBIC) if up > 1 else grey
        det = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50), p)
        corners, ids, _ = det.detectMarkers(g)
        if ids is None:
            continue
        seen |= {int(i) for i in ids.ravel()}
        for c, i in zip(corners, ids.ravel()):
            if int(i) == mid:
                return c.reshape(4, 2).mean(0) / up + (up - 1) / (2 * up), sorted(seen)
    return None, sorted(seen)


def fit(marks):
    '''Affine page -> bed from the marks found (3 at least; 4: a check): {matrix 2x3, rms, residuals, n}.'''
    got = [m for m in marks if m.get('found')]
    if len(got) < 3:
        return None
    P = np.array([m['page'] for m in got])
    B = np.array([m['found'] for m in got])
    A = np.c_[P, np.ones(len(P))]
    sol, *_ = np.linalg.lstsq(A, B, rcond=None)
    res = A @ sol - B
    sx, sy = np.linalg.norm(sol[:2], axis=1)
    return dict(matrix=sol.T.round(6).tolist(), rms=round(float(np.sqrt((res ** 2).sum(1).mean())), 4),
                residuals=res.round(4).tolist(), n=len(got), scale=[round(float(sx), 5), round(float(sy), 5)])


def similar(marks):
    '''Shift + turn + one scale, page -> bed, from the marks found (2 at least; 3 or more: a check): the printer
    stretches evenly (0.36-0.40 % in X and Y, 2026-12-05), 4 numbers hold better than an affine's 6.
    {matrix 2x3, rms, residuals, n, scale, rot, shift}'''
    got = [m for m in marks if m.get('found')]
    if len(got) < 2:
        return None
    P = np.array([m['page'] for m in got], float)
    B = np.array([m['found'] for m in got], float)
    pc, bc = P.mean(0), B.mean(0)
    zp, zb = (P - pc) @ (1, 1j), (B - bc) @ (1, 1j)
    z = (np.conj(zp) @ zb) / (np.conj(zp) @ zp).real            # b = z p: z = s e^{i th}
    R = np.array([[z.real, -z.imag], [z.imag, z.real]])
    t = bc - R @ pc
    res = P @ R.T + t - B
    return dict(matrix=np.c_[R, t].round(6).tolist(), rms=round(float(np.sqrt((res ** 2).sum(1).mean())), 4),
                residuals=res.round(4).tolist(), n=len(got), scale=round(float(abs(z)), 6),
                rot=round(float(np.degrees(np.angle(z))), 4), shift=np.round(bc - pc, 4).tolist())


def to_bed(matrix, pts):
    m = np.asarray(matrix)
    return np.asarray(pts) @ m[:, :2].T + m[:, 2]


def stickers(sheet, data, frame, half, pass_, matrix):
    '''What this pass cuts: [{id, name, rings (bed)}], and what it leaves: {id: why}.'''
    checks = S.check(sheet, data, frame)
    reach = frame.knife.buffer(-0.3)
    out, left = [], {}
    for it in sheet.items:
        c = checks[it.id]
        if c['half'] != half:
            continue
        if c['problems']:
            left[it.id] = ', '.join(c['problems'])
            continue
        if pass_ not in c['fits']:
            left[it.id] = f"pass {'/'.join(c['fits'])}"
            continue
        rings = [to_bed(matrix, r) for r in c['cuts']]
        if not all(reach.contains(LineString(r)) for r in rings):
            left[it.id] = 'out of reach after the fit (the paper sits off)'
            continue
        out.append(dict(id=it.id, name=it.name, rings=[r.round(3).tolist() for r in rings]))
    return out, left


def knife_steps(items, tool, g=CUT['g'], passes=CUT['passes'], alternate=CUT['alternate'], dig_max=CUT['dig_max']):
    '''Live steps cutting each sticker by force, `passes` times (the later ones in the first's groove; alternate:
    each the other way round). tool: the knife's (holder, pen, d, name).'''
    steps = []
    band = (round(0.4 * g, 1), round(min(95.0, 1.4 * g), 1))      # the crash watch stops at 110 g
    for it in items:
        for k in range(passes):
            t = Knife(id=tool['id'], d=tool['d'], cut='force', material=f"sticker {it['name']} {g:g} g, pass {k + 1}",
                      dig_g=g, band=band, dig_max=dig_max)
            paths = [np.column_stack([np.asarray(r)[::-1] if alternate and k % 2 else np.asarray(r), np.zeros(len(r))])
                     for r in it['rings']]
            (cuts,) = knife.plan_force(paths, t, start=tuple(paths[0][0, :2]))
            steps.append({'tool': tool['id'], 'call': tool['call'], 'holder': tool['holder'], 'press': 0.2,
                          'feed': t.ride_feed, 'kind': 'knife', 'name': tool['name'], 'pen': tool['pen'],
                          'color': tool['color'], 'inks': False, 'dxy': (0.0, 0.0), 'length_from': t.reach, 'z': 0.0,
                          'force': knife.force(t), 'paths': [np.round(c, 4).tolist() for c in cuts]})
    return steps


class Finder:
    '''The marks found in a thread: the empty head over each, a fresh undistorted picture. state: how it goes.
    The Sheet tab's half (frame, half, turned), or marks of their own: [{id, page, bed}] (a job's camera marks:
    page = bed = where each is when the sheet lies as designed), fitted by `fit_with` (fit: affine, similar).'''

    def __init__(self, moonraker, toolcam, frame=None, half=0, turned=False, keep=None, marks=None, fit_with=None):
        self.mr, self.tc = moonraker.rstrip('/'), toolcam.rstrip('/')
        self.marks = [dict(m) for m in marks] if marks is not None else expected(frame, half, turned)
        self.fit_with = fit_with or fit
        self.keep = keep                # a folder: the pictures kept there
        self.state = dict(done=False, error=None, i=0, n=len(self.marks), marks=self.marks, fit=None,
                          started=time.time())
        self.thread = threading.Thread(target=self._run, daemon=True, name='sheet-marks')

    def gcode(self, script, timeout=300):
        r = requests.post(f'{self.mr}/printer/gcode/script', json={'script': script}, timeout=timeout)
        r.raise_for_status()

    def _run(self):
        from PIL import Image
        try:
            q = requests.get(f'{self.mr}/printer/objects/query', params={'save_variables': 'variables'}, timeout=5)
            carried = q.json()['result']['status']['save_variables']['variables'].get('currently_docked_tool')
            if int(carried or 0):
                raise RuntimeError(f'tool {carried} is carried: the marks are found with the empty head')
            off = np.array(requests.get(f'{self.tc}/api/toolcam/lens', timeout=10).json()['offset'])
            self.gcode(f'LAZY_HOME\nG90\nG1 Z{TRAVEL_Z:.1f} F600\nM400')
            for i, m in enumerate(self.marks):
                x, y = np.array(m['bed']) - off
                m['head'] = [round(float(x), 3), round(float(y), 3)]
                self.gcode(f'G1 X{x - APPROACH:.3f} Y{y - APPROACH:.3f} F4000\nG1 X{x:.3f} Y{y:.3f} F1200\nM400\nG4 P400', 120)
                r = requests.get(f'{self.tc}/api/toolcam/rectified.jpg', params=dict(ppm=PPM, view='color', fresh=1),
                                 timeout=120)
                r.raise_for_status()
                img = Image.open(io.BytesIO(r.content)).convert('RGB')
                if self.keep:
                    self.keep.mkdir(parents=True, exist_ok=True)
                    img.save(self.keep / f"mark-{m['id']}.png")
                px, m['seen'] = find(img, m['id'])
                if px is not None:
                    w, h = img.size
                    m['found'] = [round(float(x + off[0] + (px[0] - w / 2) / PPM), 4),
                                  round(float(y + off[1] - (px[1] - h / 2) / PPM), 4)]
                    m['off'] = np.round(np.subtract(m['found'], m['bed']), 3).tolist()
                self.state['i'] = i + 1
            fit_with = getattr(self, 'fit_with', fit)      # a subclass that sets its own marks (notebooks): affine
            self.state['fit'] = fit_with(self.marks)
            if self.state['fit'] is None:
                least = 2 if fit_with is similar else 3
                raise RuntimeError(f"{sum(bool(m.get('found')) for m in self.marks)} of {len(self.marks)} marks found: "
                                   f"{least} at least")
            self.gcode(f'G1 Y{max(self.marks[0]["head"][1], 60):.2f} F4000')     # out of the way
        except Exception as e:
            self.state['error'] = str(e)
        finally:
            self.state['done'], self.state['ended'] = True, time.time()
