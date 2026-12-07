# 2026-11-25 night: IR Top lens calibration on the toolhead's ArUco (4x4_50 id 8): the head driven over a grid at a
# safe Z, a frame each; every marker seen is logged (fixed ones: 6 0 11 plate, 5 29 dock; moving: 8 head, 30 9
# gantry). -> calib.json. Needs a homed machine (the knife may stay on: Z safe).
# PYTHONPATH=../../..:. ../../../.venv/bin/python calib.py [--go]
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import cv2
import numpy as np

URL = 'https://limn.nb.malow.im'
CAM = 'http://10.0.1.204/webcam4/?action=snapshot'
HERE = Path(__file__).parent
XS = [15, 37, 59, 81, 103]           # a hand-docked tool: X <= 110
YS = [5, 35, 65, 95, 125, 155]
Z = 9.0
DET = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50), cv2.aruco.DetectorParameters())


def gcode(s):
    q = urllib.parse.urlencode({'script': s})
    with urllib.request.urlopen(urllib.request.Request(f'{URL}/printer/gcode/script?{q}', method='POST'), timeout=120) as r:
        return r.read()


def frame():
    with urllib.request.urlopen(CAM, timeout=10) as r:
        return cv2.imdecode(np.frombuffer(r.read(), np.uint8), cv2.IMREAD_COLOR)


def markers(im):
    g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    c, ids, _ = DET.detectMarkers(g)
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 50, 0.01)
    out = {}
    for i, cc in zip([] if ids is None else ids.ravel(), c):
        p = cv2.cornerSubPix(g, cc[0].astype(np.float32).copy(), (3, 3), (-1, -1), crit)
        out[int(i)] = p.tolist()
    return out


def main():
    go = '--go' in sys.argv
    pts = [(x, y) for i, x in enumerate(XS) for y in (YS if i % 2 == 0 else YS[::-1])]
    print(len(pts), 'positions')
    if not go:
        return
    out = HERE / 'calib'
    out.mkdir(exist_ok=True)
    rows = []
    gcode(f'G90\nG1 Z{Z} F600')
    for x, y in pts:
        gcode(f'G1 X{x} Y{y} F6000\nM400')
        time.sleep(0.8)
        frame()                     # the stream lags a frame or two
        im = frame()
        cv2.imwrite(str(out / f'{x:03d}-{y:03d}.jpg'), im)
        m = markers(im)
        rows.append({'x': x, 'y': y, 'm': m})
        print(x, y, sorted(m), flush=True)
    (HERE / 'calib.json').write_text(json.dumps(rows))


if __name__ == '__main__':
    main()
