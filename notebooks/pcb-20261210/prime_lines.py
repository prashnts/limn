'''Inkjet v1 boards (2026-12-10): prime the S by hand between coat 2 and the edges (user: a few straight lines in X
and Y prime it better than purges): with the live run paused (pen on, head at safe Z), plain G1 lines on clean copper
at the sheet model's surface + the pen's length - PRESS, then back to where the run left the head. --dry prints.
    PYTHONPATH=. .venv/bin/python notebooks/pcb-20261210/prime_lines.py [--dry]
'''
import json
import sys
from pathlib import Path

import requests

from plot.live import Model

ROOT = Path(__file__).resolve().parents[2]
MOON = 'https://limn.lan.malow.im'
PRESS, HOP, FEED = 0.05, 1.2, 600
LINES = [((78, y), (83, y)) for y in (42, 44, 46, 48)] + [((x, 51), (x, 60)) for x in (78, 79.667, 81.333, 83)]
# set 2 (user: not primed enough): longer, slower, a bit firmer, the left margin (driver board copper from X29)
LINES2 = [((x, 36), (x, 61)) for x in (21.5, 22.3, 23.1, 23.9, 24.7, 25.5)] + [((21.5, y), (26, y)) for y in (64, 66, 68, 70, 72, 74)]


def main(dry, lines=LINES, press=PRESS, feed=FEED):
    sheet = json.loads((ROOT / '.plot-data' / 'live' / 'sheet.json').read_text())
    m = Model(10.0, pts=[tuple(p[:3]) for p in sheet['pts']])
    log = sorted((ROOT / '.plot-data' / 'live').glob('live-*.jsonl'))[-1]
    length = [json.loads(l)['length'] for l in open(log) if '"kind": "length"' in l][-1]
    q = requests.get(f'{MOON}/printer/objects/query', params={'toolhead': 'position', 'bed_mesh': 'profile_name'}, timeout=5).json()
    x0, y0, z0 = q['result']['status']['toolhead']['position'][:3]
    if q['result']['status']['bed_mesh']['profile_name']:
        raise SystemExit('a Klipper mesh is loaded: the sheet is over none')
    z = lambda x, y: m.predict(x, y)[0] + length
    g = ['G90']
    for (ax, ay), (bx, by) in lines:
        g += [f'G1 Z{max(z0, z(ax, ay) + HOP):.3f} F600' if not g[1:] else f'G1 Z{z(ax, ay) + HOP:.3f} F600',
              f'G1 X{ax:.3f} Y{ay:.3f} F6000', f'G1 Z{z(ax, ay) - press:.3f} F300', 'G4 P300',
              f'G1 X{bx:.3f} Y{by:.3f} Z{z(bx, by) - press:.3f} F{feed}', f'G1 Z{z(bx, by) + HOP:.3f} F600']
    g += [f'G1 Z{z0:.3f} F600', f'G1 X{x0:.3f} Y{y0:.3f} F6000', 'M400']
    print(f'length {length:+.4f}, head was ({x0:.3f}, {y0:.3f}, {z0:.3f}); surface here {z(80, 50) - length:.3f}')
    print('\n'.join(g))
    if not dry:
        requests.post(f'{MOON}/printer/gcode/script', json={'script': '\n'.join(g)}, timeout=300).raise_for_status()
        print('done')


if __name__ == '__main__':
    if '--set2' in sys.argv:
        main('--dry' in sys.argv, LINES2, 0.08, 300)
    else:
        main('--dry' in sys.argv)
