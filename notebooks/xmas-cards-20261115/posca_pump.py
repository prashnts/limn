# 2026-11-20: can the head pump a Posca (valve nib: pushed in to let paint down)? T4 (holder 45), on holder 44's
# free prime band. Touch, then down in STEP mm steps reading LIT until CAP g (crash_g is 150) or DMAX past the
# touch; up; PUMPS times; then a zigzag to see the paint. Every reading -> run-20261120/pump-<time>.jsonl.
# PYTHONPATH=. .venv/bin/python notebooks/xmas-cards-20261115/posca_pump.py [--pumps N] [--cap G]
import json
import sys
import time
from pathlib import Path

from plot import live as lv

URL = 'https://limn.nb.malow.im'
AT = (32.0, 166.0)              # holder 44's band, second row: nothing there yet
CAP, DMAX, STEP = 120.0, 2.5, 0.05
SAFE, APPROACH = 6.0, 4.0
arg = lambda k, d: type(d)(sys.argv[sys.argv.index(k) + 1]) if k in sys.argv else d
PUMPS, CAP = arg('--pumps', 5), arg('--cap', CAP)
out = Path(__file__).parent / 'run-20261120' / f"pump-{time.strftime('%H%M%S')}.jsonl"
log = out.open('w')
p = lv.Moonraker(URL)


def grams():
    return p.query('limn')['limn']['lit']['grams']


def note(**kw):
    log.write(json.dumps({'t': round(time.time(), 2), **kw}) + '\n')
    log.flush()


def push(z0, k):
    '''Down from the touch until CAP or DMAX -> [(d, g)]; ends 1 mm over the touch.'''
    curve, d = [], 0.0
    try:
        while d < DMAX:
            d = round(d + STEP, 3)
            p.run(f'G1 Z{z0 - d:.3f} F60\nM400')
            time.sleep(0.15)        # LIT's next means (600/s, 12 a mean)
            g = grams()
            curve.append((d, g))
            note(kind='push', pump=k, d=d, g=g)
            if g is None or g > CAP:
                break
    finally:
        p.run(f'G1 Z{z0 + 1:.3f} F300\nM400')
    return curve


p.run('G90\nLAZY_HOME\nT4\nLRT_PROBE_TIP TIP=pen')
p.run(f'G90\nG1 Z{SAFE} F300\nG1 X{AT[0]} Y{AT[1]} F6000\nG1 Z{APPROACH} F300\nM400')
z0 = p.probe()
note(kind='touch', z=z0)
print(f'touch z {z0:.3f}', flush=True)
p.run(f'G1 Z{z0 + 1:.3f} F300\nM400')
for k in range(PUMPS):
    c = push(z0, k)
    print(f'pump {k + 1}: ' + ' '.join(f'{d:.2f}:{g:.0f}' for d, g in c[::4] + c[-1:]), flush=True)
    time.sleep(1.0)
# a zigzag 12 x 6 mm at 0.15 past the touch: paint or not
x0, y0 = AT[0] - 6, AT[1] - 3
pts = [(x0 + (12 if i % 2 else 0), y0 + i * 0.8) for i in range(8)]
p.run(f'G1 X{pts[0][0]} Y{pts[0][1]} F3000\nG1 Z{z0 - 0.15:.3f} F300\n'
      + '\n'.join(f'G1 X{x} Y{y:.2f} F1200' for x, y in pts[1:]) + f'\nG1 Z{SAFE} F300\nM400')
note(kind='zigzag', pts=pts)
p.run('UNDOCK\nLRT_PROBE_TIP TIP=probe')
print('done, log', out)
