'''Contact by steps (drift-proof): T0 carried; at x, y from z0 down by 0.1, re-tare every 1 mm in the air,
contact = > JUMP g in one step. Each step a GUARDED_MOVE (HI=15 over the tare) as the safety.'''
import json
import sys
import time
from urllib.request import Request, urlopen

MOON = 'https://limn.nb.malow.im'
JUMP = 1.5


def gc(script):
    req = Request(MOON + '/printer/gcode/script', json.dumps({'script': script}).encode(), {'Content-Type': 'application/json'})
    return json.load(urlopen(req, timeout=120))


def q(*objs):
    return json.load(urlopen(MOON + '/printer/objects/query?' + '&'.join(objs), timeout=10))['result']['status']


def stepdown(x, y, z0=3.0, floor=0.5):
    gc(f'G90\nG0 Z6 F600\nG0 X{x} Y{y} F3000\nG0 Z{z0} F300\nM400\nG4 P300\nLIT_TARE')
    z, prev, rows = z0, 0.0, []
    while z > floor:
        z = round(z - 0.1, 2)
        gc(f'GUARDED_MOVE X={x} Y={y} Z={z:.2f} F=60 MODE=above HI=15\nG4 P250')
        g = q('limn=guard')['limn']['guard']
        time.sleep(0.15)
        grams = g['grams']
        rows.append((z, grams, g['tripped']))
        print(f'  Z {z:.2f}: {grams} g{" TRIP" if g["tripped"] else ""}', flush=True)
        if g['tripped'] or (grams is not None and grams - prev > JUMP):
            gc('G0 Z6 F600')
            return z, rows
        prev = grams or prev
        if abs((z0 - z) % 1.0) < 1e-6 or abs((z0 - z) % 1.0 - 1.0) < 1e-6:
            gc('G4 P300\nLIT_TARE'); prev = 0.0
    gc('G0 Z6 F600')
    return None, rows


if __name__ == '__main__':
    x, y = float(sys.argv[1]), float(sys.argv[2])
    z, rows = stepdown(x, y, *(float(a) for a in sys.argv[3:5]))
    print('contact', z)
