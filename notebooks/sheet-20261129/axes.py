# Which way the rectified picture moves when the head moves (empty head): its axes vs the bed's.
#   uv run python notebooks/sheet-20261129/axes.py X Y [STEP]
import io
import sys

import cv2
import numpy as np
import requests
from PIL import Image

sys.path.insert(0, __import__('pathlib').Path(__file__).resolve().parents[2].as_posix())
from limn_cam.moonraker import Moonraker  # noqa: E402

MR = 'https://limn.nb.malow.im'
PLOT = 'http://127.0.0.1:4221'


def shot(mr, x, y):
    mr.gcode(f'G1 X{x - 0.5:.3f} Y{y - 0.5:.3f} F4000\nG1 X{x:.3f} Y{y:.3f} F1200\nM400\nG4 P400', timeout=120)
    r = requests.get(f'{PLOT}/api/toolcam/rectified.jpg', params=dict(ppm=16, view='color', fresh=1), timeout=120)
    r.raise_for_status()
    return np.asarray(Image.open(io.BytesIO(r.content)).convert('L'), np.float32)


def main():
    x, y = float(sys.argv[1]), float(sys.argv[2])
    step = float(sys.argv[3]) if len(sys.argv) > 3 else 2.0
    mr = Moonraker(MR)
    if int(mr.query(save_variables='variables')['save_variables']['variables'].get('currently_docked_tool', 0) or 0):
        sys.exit('a tool is carried: the empty head only')
    mr.gcode('G90\nG1 Z8 F600', timeout=60)
    a = shot(mr, x, y)
    win = cv2.createHanningWindow(a.shape[::-1], cv2.CV_32F)
    for dx, dy in ((step, 0), (0, step)):
        b = shot(mr, x + dx, y + dy)
        (sx, sy), resp = cv2.phaseCorrelate(a, b, win)
        print(f'head +({dx}, {dy}) mm: picture content moved ({sx / 16:+.2f}, {sy / 16:+.2f}) mm '
              f'(px right, down), response {resp:.2f}')
    print('bed-true picture (+X right, +Y up): head +X -> content moves left (-x); head +Y -> content moves down (+y)')


if __name__ == '__main__':
    main()
