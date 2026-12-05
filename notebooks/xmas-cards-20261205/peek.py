# Christmas cards 2026-12-05: the tool camera over a spot of the template (card mm, through the latest fit): one fresh
# undistorted picture, its middle = that spot. To check which sheet lies on the frame, or a plotted cross against the
# printed one. Empty head, Z8 (moves the printer).
# PYTHONPATH=. .venv/bin/python notebooks/xmas-cards-20261205/peek.py u,v [u,v ...]  -> out/peek/<stamp>-u_v.png
import io
import sys
import time
from pathlib import Path

import numpy as np
import requests
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cards  # noqa: E402
import register  # noqa: E402
from plot import sheet_bed as B  # noqa: E402


def gcode(script, timeout=120):
    r = requests.post(f'{register.MOONRAKER}/printer/gcode/script', json={'script': script}, timeout=timeout)
    r.raise_for_status()


def peek(spots):
    st = register.latest()
    if not st:
        raise SystemExit('no camera fit: run register.py first')
    (a, b, c), (d, e, f) = st['fit']['matrix']
    off = np.array(requests.get(f'{register.TOOLCAM}/api/toolcam/lens', timeout=10).json()['offset'])
    q = requests.get(f'{register.MOONRAKER}/printer/objects/query', params={'save_variables': 'variables'}, timeout=5)
    if int(q.json()['result']['status']['save_variables']['variables'].get('currently_docked_tool') or 0):
        raise SystemExit('a tool is carried: peek with the empty head')
    gcode(f'LAZY_HOME\nG90\nG1 Z{B.TRAVEL_Z:.1f} F600\nM400')
    out = cards.OUT / 'peek'
    out.mkdir(parents=True, exist_ok=True)
    for u, v in spots:
        x0, y0 = cards.a5.TRIM[0] + u, cards.a5.TRIM[1] + v            # template machine mm
        x, y = a * x0 + b * y0 + c, d * x0 + e * y0 + f                 # bed mm (fit)
        hx, hy = x - off[0], y - off[1]
        gcode(f'G1 X{hx - B.APPROACH:.3f} Y{hy - B.APPROACH:.3f} F4000\nG1 X{hx:.3f} Y{hy:.3f} F1200\nM400\nG4 P400')
        r = requests.get(f'{register.TOOLCAM}/api/toolcam/rectified.jpg', params=dict(ppm=B.PPM, view='color', fresh=1), timeout=120)
        r.raise_for_status()
        p = out / f"{time.strftime('%Y%m%d-%H%M%S')}-{u:g}_{v:g}.png"
        Image.open(io.BytesIO(r.content)).convert('RGB').save(p)
        print(f'card ({u:g}, {v:g}) -> bed ({x:.2f}, {y:.2f}): {p}')


if __name__ == '__main__':
    peek([tuple(float(t) for t in s.split(',')) for s in sys.argv[1:]])
