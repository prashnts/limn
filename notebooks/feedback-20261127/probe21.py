'''One watched touch at X21 Y100 with T0 (where the resume's mesh found nothing): guarded steps down, stills.'''
import json
import sys
import time
from urllib.request import Request, urlopen

import loupe

MOON = 'https://limn.nb.malow.im'
X, Y = float(sys.argv[1]), float(sys.argv[2])


def gc(script):
    req = Request(MOON + '/printer/gcode/script', json.dumps({'script': script}).encode(), {'Content-Type': 'application/json'})
    return json.load(urlopen(req, timeout=120))


def q(*objs):
    return json.load(urlopen(MOON + '/printer/objects/query?' + '&'.join(objs), timeout=10))['result']['status']


if q('toolhead')['toolhead']['homed_axes'] != 'xyz':
    gc('G28')
picked = q('save_variables')['save_variables']['variables']['currently_docked_tool']
if not picked:
    gc('G90\nG0 Z8 F600\nT0\nLRT_PROBE_TIP TIP=pen')
gc(f'BED_MESH_CLEAR\nG90\nG0 Z6 F600\nG0 X{X} Y{Y} F3000\nM400')
time.sleep(1)
loupe.still(f'probe-{X:g}-{Y:g}-z6')
gc('LIT_TARE')
z = 4.0
while z >= 0.0:
    gc(f'GUARDED_MOVE X={X} Y={Y} Z={z:.2f} F=60 MODE=above HI=12')
    g = q('limn=guard')['limn']['guard']
    print(f"Z {z:.2f}: tripped {g['tripped']} at Z {g['z']} grams {g['grams']}", flush=True)
    if g['tripped']:
        loupe.still(f'probe-{X:g}-{Y:g}-trip')
        break
    if z <= 2.5:
        loupe.still(f'probe-{X:g}-{Y:g}-z{z:.2f}')
    z = round(z - (0.5 if z > 2.6 else 0.25), 2)
gc('G0 Z6 F600\nM400')
