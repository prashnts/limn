'''Empty head over a pose grid under the loupe: tags 8/30 (carriage) and 190 (Z) vs commanded XYZ -> headgrid.json.'''
import json
import time
from urllib.request import Request, urlopen

import cv2
import numpy as np

import loupe

MOON = 'https://limn.nb.malow.im'


def gcode(script):
    req = Request(MOON + '/printer/gcode/script', json.dumps({'script': script}).encode(), {'Content-Type': 'application/json'})
    return json.load(urlopen(req, timeout=120))


def tags(im):
    g0 = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    out = {}
    for s in (0.35, 0.25, 1.0):
        g = cv2.resize(g0, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else g0
        det = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_1000), cv2.aruco.DetectorParameters())
        c, ids, _ = det.detectMarkers(g)
        for i, q in zip([] if ids is None else ids.ravel(), c):
            out.setdefault(int(i), (q.reshape(-1, 2) / s).tolist())
    return out


poses = [(x, y, 8) for y in (140, 155, 170) for x in (60, 80, 100)] + [(80, 155, 10), (80, 155, 6)]
rows = []
for x, y, z in poses:
    gcode(f'G90\nG0 Z{z} F600\nG0 X{x} Y{y} F3000\nM400')
    time.sleep(1.5)
    im = loupe.still(f'head-x{x}-y{y}-z{z}')
    t = tags(im)
    rows.append({'x': x, 'y': y, 'z': z, 'tags': t})
    print(x, y, z, sorted(t), flush=True)
gcode('G0 Z8 F600')
json.dump(rows, open('headgrid.json', 'w'))
