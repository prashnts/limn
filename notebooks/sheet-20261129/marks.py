# A printed sheet's half on the bed: its 4 marks found with the tool camera, the page -> bed fit.
#   uv run python notebooks/sheet-20261129/marks.py PRINTED HALF PASS [--dry]
# PRINTED: a plot-data sheet/printed/*.json; HALF 1|2; PASS A|B. The empty head goes over each mark's
# expected place (from -X -Y, Z8), a fresh undistorted picture (/api/toolcam/rectified.jpg, bed mm,
# +X right +Y up), the marker found by its id -> its middle on the bed. Fit: affine page -> bed.
import argparse
import io
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import requests
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from limn_cam.moonraker import Moonraker  # noqa: E402
from plot import profile  # noqa: E402
from plot import sheet as S  # noqa: E402

MR = 'https://limn.nb.malow.im'
PLOT = 'http://127.0.0.1:4221'     # this PC's plot server (python won't take the underscore name's cert)
HERE = Path(__file__).parent
PPM = 16.0


def expected(frame, half, turned):
    out = []
    for m in S.marks(frame):
        if m['half'] != half:
            continue
        u, v = m['x'], m['y'] - half * S.HALF
        a = frame.to_bed(turned)
        out.append(dict(id=m['id'], page=[m['x'], m['y']], bed=[a[0] * u + a[1] * v + a[4], a[2] * u + a[3] * v + a[5]]))
    return out


def find(img, mid):
    '''The marker's middle in the picture (px), None: not there. Upscaled when not found as is: a blurred
    mark with glints beside it (the paper's edge) only shows 2-3x up.'''
    grey = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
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


def fit_marks(marks):
    got = [m for m in marks if 'found' in m]
    if len(got) < 3:
        return None
    P = np.array([m['page'] for m in got])
    B = np.array([m['found'] for m in got])
    A = np.c_[P, np.ones(len(P))]
    sol, *_ = np.linalg.lstsq(A, B, rcond=None)
    res = A @ sol - B
    fit = dict(matrix=sol.T.tolist(), rms=float(np.sqrt((res ** 2).sum(1).mean())), residuals=res.round(4).tolist(),
               n=len(got))
    sx, sy = np.linalg.norm(sol[:2], axis=1)
    print(f'fit on {len(got)}: rms {fit["rms"]:.3f} mm, scale page x {sx:.4f} y {sy:.4f}, residuals {fit["residuals"]}')
    return fit


def again(run):
    '''A run's pictures read again (no moves): the marks and the fit.'''
    data = json.loads((run / 'marks.json').read_text())
    off = np.subtract(data['marks'][0]['bed'], data['marks'][0]['head'])
    for m in data['marks']:
        img = np.asarray(Image.open(run / f"mark-{m['id']}.png").convert('RGB'))
        hw = img.shape[1] / 2, img.shape[0] / 2
        centre = np.array(m['head']) + off
        px, m['seen'] = find(img, m['id'])
        m.pop('found', None)
        if px is not None:
            m['found'] = [centre[0] + (px[0] - hw[0]) / PPM, centre[1] - (px[1] - hw[1]) / PPM]
            print(f"mark {m['id']}: off {np.round(np.subtract(m['found'], m['bed']), 3).tolist()} mm")
        else:
            print(f"mark {m['id']}: not found")
    data['fit'] = fit_marks(data['marks'])
    (run / 'marks.json').write_text(json.dumps(data, indent=1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('printed')
    ap.add_argument('half', type=int, choices=(1, 2))
    ap.add_argument('pass_', choices=('A', 'B'))
    ap.add_argument('--dry', action='store_true', help='only say where the marks should be')
    ap.add_argument('--again', help='a run folder: its pictures read again, no moves')
    a = ap.parse_args()
    if a.again:
        return again(Path(a.again))
    frame = S.Frame(profile.load_machine('limn'))
    half, turned = a.half - 1, a.pass_ == 'B'
    marks = expected(frame, half, turned)
    lens = requests.get(f'{PLOT}/api/toolcam/lens', timeout=10).json()
    off = np.array(lens['offset'])
    for m in marks:
        m['head'] = (np.array(m['bed']) - off).round(3).tolist()
        print(f"mark {m['id']}: bed {np.round(m['bed'], 2).tolist()}, head {m['head']}")
    if a.dry:
        return
    mr = Moonraker(MR)
    v = mr.query(save_variables='variables')['save_variables']['variables']
    if int(v.get('currently_docked_tool', 0) or 0):
        sys.exit('a tool is carried: the empty head only')
    run = HERE / f"marks-{time.strftime('%H%M%S')}-h{a.half}{a.pass_}"
    run.mkdir(parents=True)
    mr.gcode('LAZY_HOME\nG90\nG1 Z8 F600\nM400', timeout=300)
    for m in marks:
        x, y = m['head']
        mr.gcode(f'G1 X{x - 0.5:.3f} Y{y - 0.5:.3f} F4000\nG1 X{x:.3f} Y{y:.3f} F1200\nM400\nG4 P400', timeout=120)
        r = requests.get(f'{PLOT}/api/toolcam/rectified.jpg', params=dict(ppm=PPM, view='color', fresh=1), timeout=120)
        r.raise_for_status()
        img = np.asarray(Image.open(io.BytesIO(r.content)).convert('RGB'))
        Image.fromarray(img).save(run / f"mark-{m['id']}.png")
        hw = img.shape[1] / 2, img.shape[0] / 2
        centre = np.array([x, y]) + off           # where the picture's middle is on the bed
        px, seen = find(img, m['id'])
        m['seen'] = seen
        if px is None:
            print(f"mark {m['id']}: not found (saw {seen})")
            continue
        m['found'] = [centre[0] + (px[0] - hw[0]) / PPM, centre[1] - (px[1] - hw[1]) / PPM]
        d = np.subtract(m['found'], m['bed'])
        print(f"mark {m['id']}: found {np.round(m['found'], 3).tolist()}, off {np.round(d, 3).tolist()} mm")
    fit = fit_marks(marks)
    (run / 'marks.json').write_text(json.dumps(dict(printed=a.printed, half=a.half, pass_=a.pass_, marks=marks,
                                                    fit=fit), indent=1))
    mr.gcode(f'G1 X{marks[0]["head"][0]:.2f} Y{max(marks[0]["head"][1], 60):.2f} F4000')
    print(run)


if __name__ == '__main__':
    main()
