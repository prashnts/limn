# 2026-11-20 night: why the knife only scratches (ladders: 2-5 g median at any press; Load cell note: "press ≠
# force, a 2-8 g plateau"). Copper only, the LIT log at 100 Hz all along (run-force/lit/):
#   indent: the blade pressed straight down in 0.025 steps from its touch (tared 0.3 over it, standing still),
#           the force read each step (lit.grams, a 0.25 s mean), to cap_g or max press, then back up.
#           On the touch strip's top (the A5 frame, hard: the machine alone; X107 between square A and hole 0), bare paper (paper + whatever is under it), copper.
#   ramp:   a slow cut (2 mm/s) in a straight line, lead 3 mm at 0.02, then the press ramping 0.02 -> P over
#           14 mm, held 3 mm, lifted straight up; surface from 3 touches along it. -X, +Y, -Y (never +X).
# PYTHONPATH=../../.. ../../../.venv/bin/python force.py indent|ramp [--go] [--p P]
import json
import math
import sys
import time
from pathlib import Path

import numpy as np

from plot import live as lv

URL = 'https://limn.nb.malow.im'
OUT = Path(__file__).parent / 'run-force'
TRAVEL_Z = 8.0          # over the frame (3 mm over the paper) and everything on it
D = 0.5                 # the 60° blade's trail

INDENT = [('frame', (107.0, 160.1), 60.0), ('paper', (40.0, 160.0), 80.0),
          ('copper', (108.0, 37.5), 80.0), ('copper', (120.0, 37.5), 80.0)]
RAMPS = [('-X', (126.0, 41.0), (106.0, 41.0)), ('+Y', (107.0, 45.0), (107.0, 63.0)),
         ('-Y', (114.0, 63.0), (114.0, 45.0))]       # tip path start -> end (lead 3 + ramp 14 + hold 3 = 20)


class Rig:
    def __init__(self):
        self.p = lv.Moonraker(URL)

    def run(self, script):
        self.p.run(script)

    def grams(self):
        return self.p.query('limn=lit')['limn']['lit']['grams']

    def log(self, name):
        self.run(f'LIT_LOG START=1 NAME={name}')

    def unlog(self, name):
        self.run('LIT_LOG START=0')
        import urllib.request
        (OUT / 'lit').mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(f'{URL}/server/files/logs/limn-cell/{name}.jsonl', timeout=30) as r:
            (OUT / 'lit' / f'{name}.jsonl').write_bytes(r.read())

    def touch(self, x, y, frm):
        '''Twice from frm (the first after a travel lands high): the second.'''
        self.run(f'G90\nG1 Z{TRAVEL_Z} F600\nG1 X{x:.3f} Y{y:.3f} F6000\nG1 Z{frm:.3f} F600')
        z1 = self.p.probe()
        self.run(f'G1 Z{z1 + 0.6:.3f} F600')
        z2 = self.p.probe()
        self.run(f'G1 Z{z2 + 0.6:.3f} F600')
        return z2


def indent(rig, what, x, y, cap, step=0.025, max_press=1.2, frm=None):
    z0 = rig.touch(x, y, frm if frm is not None else 6.0 if what == 'frame' else 3.0)
    rig.run(f'G1 Z{z0 + 0.3:.4f} F300\nG4 P800\nLIT_TARE\nG4 P300')
    load, unload = [], []
    press = -0.1
    while press <= max_press:
        rig.run(f'G1 Z{z0 - press:.4f} F30\nM400\nG4 P350')
        g = rig.grams()
        load.append((round(press, 4), g))
        print(f'  {what} X{x:g} Y{y:g} press {press:+.3f}: {g:6.1f} g', flush=True)
        if g is not None and g >= cap:
            break
        press += step
    for pr, _ in reversed(load[:-1]):
        rig.run(f'G1 Z{z0 - pr:.4f} F30\nM400\nG4 P350')
        unload.append((pr, rig.grams()))
    rig.run(f'G1 Z{TRAVEL_Z} F300')
    return {'what': what, 'x': x, 'y': y, 'z0': z0, 'load': load, 'unload': unload}


def ramp(rig, name, a, b, p_max, feed=120.0, lead=3.0, hold=3.0):
    a, b = np.array(a, float), np.array(b, float)
    u = (b - a) / np.linalg.norm(b - a)
    length = float(np.linalg.norm(b - a))
    ramp_len = length - lead - hold
    s_touch = [lead, lead + ramp_len / 2, length - 0.5]
    zs = [rig.touch(*(a + s * u), frm=3.0) for s in s_touch]
    surf = lambda s: float(np.interp(s, s_touch, zs))
    press = lambda s: 0.02 if s <= lead else 0.02 + (p_max - 0.02) * min(1.0, (s - lead) / ramp_len)
    ax = lambda s: a + (s + D) * u          # the axis runs D ahead of the tip
    x0, y0 = ax(0.0)
    rig.run(f'G1 Z{TRAVEL_Z} F600\nG1 X{x0:.3f} Y{y0:.3f} F6000\nG1 Z{surf(0) + 0.5:.4f} F600\nG4 P800\nLIT_TARE\nG4 P300')
    moves = [f'G1 Z{surf(0) - press(0):.4f} F120']
    for s in np.arange(0.25, length + 1e-9, 0.25):
        x, y = ax(s)
        moves.append(f'G1 X{x:.4f} Y{y:.4f} Z{surf(s) - press(s):.4f} F{feed:g}')
    moves += [f'G1 Z{surf(length) + 2.0:.4f} F300', 'M400']
    t0 = time.time()
    rig.run('\n'.join(moves))
    rig.run(f'G1 Z{TRAVEL_Z} F600')
    return {'name': name, 'a': a.tolist(), 'b': b.tolist(), 'p_max': p_max, 'feed': feed, 'lead': lead,
            'hold': hold, 'touch_s': s_touch, 'touch_z': zs, 't0': t0, 't1': time.time()}


def main():
    what = sys.argv[1]
    if '--go' not in sys.argv:
        print('dry: add --go')
        return
    OUT.mkdir(exist_ok=True)
    rig = Rig()
    rig.run(lv.start_script() + '\nLRT_PROBE_TIP TIP=pen')
    name = f'force-{what}-{time.strftime("%H%M%S")}'
    rig.log(name)
    res = []
    try:
        if what == 'indent':
            for w, (x, y), cap in INDENT:
                res.append(indent(rig, w, x, y, cap))
        else:
            p = float(sys.argv[sys.argv.index('--p') + 1])
            for n, a, b in RAMPS:
                res.append(ramp(rig, n, a, b, p))
                print(n, 'done', flush=True)
    finally:
        rig.run(f'G1 Z{TRAVEL_Z} F600')
        rig.unlog(name)
        (OUT / f'{name}.json').write_text(json.dumps(res, indent=1) + '\n')
        print('saved', name)


if __name__ == '__main__':
    main()
