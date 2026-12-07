'''The loupe camera (Pi 4 + HQ + Kowa, http://10.0.1.157) over limn's paper, 2026-11-27.
H.npy: bed mm (paper plane, Z0) -> still pixels (4056x3040), fitted by fit.py on the fast-20261126 ink.
~30 px/mm (0.034 mm/px), image right = -X, down = +Y, turned ~15 deg. Frame top (Z3) reads ~1.5 mm off.'''
import json
from pathlib import Path
from urllib.request import urlopen

import cv2
import numpy as np

URL = 'http://10.0.1.157'
HERE = Path(__file__).parent
SHOTS = Path.home() / 'limn-shot/feedback-20261127'
H = np.load(HERE / 'H.npy')
HI = np.linalg.inv(H)


def to_img(xy):
    return cv2.perspectiveTransform(np.float32(xy).reshape(-1, 1, 2), H).reshape(-1, 2)


def to_mm(px):
    return cv2.perspectiveTransform(np.float32(px).reshape(-1, 1, 2), HI).reshape(-1, 2)


def state():
    return json.load(urlopen(URL + '/api/state', timeout=10))


def still(name):
    '''A full-res still into SHOTS/<name>.jpg; returns the image.'''
    data = urlopen(URL + '/still.jpg', timeout=60).read()
    path = SHOTS / f'{name}.jpg'
    path.write_bytes(data)
    return cv2.imread(str(path))


def rectify(im, box, ppm=30):
    '''Bed box (x0, y0, x1, y1) mm as a top view, X up, Y left (like IR Top), ppm px per mm.'''
    x0, y0, x1, y1 = box
    w, h = int((y1 - y0) * ppm), int((x1 - x0) * ppm)
    dst = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    src = to_img([(x1, y1), (x1, y0), (x0, y0), (x0, y1)])
    return cv2.warpPerspective(im, cv2.getPerspectiveTransform(src, dst), (w, h))


def grid(im, step=10):
    im = im.copy()
    for x in range(-40, 121, step):
        cv2.polylines(im, [to_img([(x, y) for y in range(40, 191, 5)]).astype(np.int32)], False, (255, 120, 0), 2)
        cv2.putText(im, f'X{x}', tuple(to_img([(x, 60)])[0].astype(int)), 0, 1.2, (255, 120, 0), 2)
    for y in range(40, 191, step):
        cv2.polylines(im, [to_img([(x, y) for x in range(-40, 121, 5)]).astype(np.int32)], False, (0, 160, 0), 2)
        cv2.putText(im, f'Y{y}', tuple(to_img([(40, y)])[0].astype(int)), 0, 1.2, (0, 160, 0), 2)
    return im
