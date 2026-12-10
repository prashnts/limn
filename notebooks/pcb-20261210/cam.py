'''Inkjet v1 boards on a fresh clad (2026-12-10): the tool camera over bed spots, empty head at Z8, rectified
pictures (their middle = the spot, +X right, +Y up, PPM px/mm). Moves the printer.
Glare: the LEDs' mirror images on copper are bright where the light comes from one side, so each spot is shot once
per LED pair (W+E, then N+S) and the pictures are joined by the darker pixel: a glare spot is bright in one of them
only (2026-12-10: a glare spot on a corner's edge moved its fit 1.4 mm). The LEDs are put back as they were.
    PYTHONPATH=. .venv/bin/python notebooks/pcb-20261210/cam.py NAME x,y [x,y ...] [--plain] [--tool-on]
        -> out/cam/<stamp>-NAME-i.png (the joined one; -i-WE / -i-NS kept), <stamp>-NAME.json
'''
import io
import json
import sys
import time
from pathlib import Path

import requests
import numpy as np
from PIL import Image

from plot import sheet_bed as B

MOON = 'https://limn.lan.malow.im'
TC = 'http://localhost:4221'
OUT = Path(__file__).resolve().parent / 'out' / 'cam'


def gcode(script, timeout=180):
    r = requests.post(f'{MOON}/printer/gcode/script', json={'script': script}, timeout=timeout)
    r.raise_for_status()


PAIRS = {'WE': 0b0101, 'NS': 0b1010}     # LED bits: W N E S = 0 1 2 3 (limn_cam/toolcam.py LEDS)


def picture():
    r = requests.get(f'{TC}/api/toolcam/rectified.jpg', params=dict(ppm=B.PPM, view='color', fresh=1), timeout=120)
    r.raise_for_status()
    return Image.open(io.BytesIO(r.content)).convert('RGB')


def leds(mask):
    requests.post(f'{TC}/api/toolcam/leds', json={'mask': mask}, timeout=30).raise_for_status()


def snap(name, spots, plain=False, tool_on=False):
    off = requests.get(f'{TC}/api/toolcam/lens', timeout=10).json()['offset']
    q = requests.get(f'{MOON}/printer/objects/query', params={'save_variables': 'variables'}, timeout=5)
    carried = int(q.json()['result']['status']['save_variables']['variables'].get('currently_docked_tool') or 0)
    if carried and not tool_on:
        raise SystemExit('a tool is carried: --tool-on (travels at Z9.2, pictures at Z8: a pen tip ~5.8 over the clad)')
    travel = 9.2 if carried else B.TRAVEL_Z      # with a pen on: over the strip and frame (12-09: travel Z9 after a pick)
    gcode(f'LAZY_HOME\nG90\nG1 Z{travel:.1f} F600\nM400')
    OUT.mkdir(parents=True, exist_ok=True)
    stamp, done = time.strftime('%Y%m%d-%H%M%S'), []
    was = requests.get(f'{TC}/api/toolcam', timeout=10).json()['leds']
    try:
        for i, (x, y) in enumerate(spots):
            hx, hy = x - off[0], y - off[1]
            gcode(f'G1 Z{travel:.1f} F600\nG1 X{hx - B.APPROACH:.3f} Y{hy - B.APPROACH:.3f} F4000\n'
                  f'G1 X{hx:.3f} Y{hy:.3f} F1200\nG1 Z{B.TRAVEL_Z:.1f} F600\nM400\nG4 P400')
            p = OUT / f'{stamp}-{name}-{i}.png'
            if plain:
                picture().save(p)
            else:
                shots = []
                for pair, mask in PAIRS.items():
                    leds(mask)
                    im = picture()
                    im.save(OUT / f'{stamp}-{name}-{i}-{pair}.png')
                    shots.append(np.asarray(im))
                Image.fromarray(np.minimum.reduce(shots)).save(p)
            done.append({'x': x, 'y': y, 'ppm': B.PPM, 'png': p.name})
            print(f'({x:.2f}, {y:.2f}) -> {p}')
    finally:
        if not plain:
            leds(was)
    (OUT / f'{stamp}-{name}.json').write_text(json.dumps(done, indent=1) + '\n')


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    snap(args[0], [tuple(float(t) for t in s.split(',')) for s in args[1:]], plain='--plain' in sys.argv,
         tool_on='--tool-on' in sys.argv)
