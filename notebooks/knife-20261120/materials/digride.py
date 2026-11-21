# 2026-11-20 night: dig, then ride (the user's scalpel way), on LIT's trips (firmware 55a25b0, ext 506c8f1).
# A straight cut A -> B: touches along it every `touch_every` mm; tared in the air over the lead's start;
# DIG: a guarded ramp-in over the lead (lead mm before A) down to dig_max under the surface, stopped by LIT
# at dig_g (MODE=above): the blade is in before A (the ramps "missed on approach"); RIDE: guarded segments
# to B along the touched surface, `ride_extra` deeper than the dig's press, stopped when the force leaves
# [lo, hi]: under lo it digs again from there, over hi it rides `ease` shallower. LIT_LOG RAW=1 all along.
# Copper ramps (force.py, IMG_7722): the slit opens at press ~0.38 / ~7 g (+Y), beads from ~0.5 / ~10 g (-X).
# PYTHONPATH=../../.. ../../../.venv/bin/python digride.py paper|copper [--go]
import json
import math
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np

from plot import live as lv

URL = 'https://limn.nb.malow.im'
OUT = Path(__file__).parent / 'run-digride'
TRAVEL_Z = 8.0
D = 0.5                 # the 60° blade's trail


class Rig:
    def __init__(self):
        self.p = lv.Moonraker(URL)

    def run(self, script):
        self.p.run(script)

    def status(self, key):
        return self.p.query(f'limn={key}')['limn'][key]

    def touch(self, x, y, frm):
        self.run(f'G90\nG1 Z{TRAVEL_Z} F600\nG1 X{x:.3f} Y{y:.3f} F6000\nG1 Z{frm:.3f} F600')
        z1 = self.p.probe()
        self.run(f'G1 Z{z1 + 0.6:.3f} F600')
        z2 = self.p.probe()
        self.run(f'G1 Z{z2 + 0.6:.3f} F600')
        return z2

    def guarded(self, x, y, z, f, mode, **kw):
        args = ' '.join(f'{k.upper()}={v:g}' for k, v in kw.items())
        self.run(f'GUARDED_MOVE X={x:.4f} Y={y:.4f} Z={z:.4f} F={f:g} MODE={mode} {args}')
        return self.status('guard')


def cut_line(rig, a, b, p, log):
    '''One straight cut, the tip from a to b; p: dig_g, dig_max, lead, lo, hi, ride_extra, ease, feed,
    dig_feed, touch_every. -> its events.'''
    a, b = np.array(a, float), np.array(b, float)
    u = (b - a) / np.linalg.norm(b - a)
    length = float(np.linalg.norm(b - a))
    s_t = sorted(set(np.round(np.r_[np.arange(-p['lead'], length, p['touch_every']), length], 3)))
    zs = [rig.touch(*(a + s * u), frm=3.0) for s in s_t]
    surf = lambda s: float(np.interp(s, s_t, zs))
    ax = lambda s: a + (s + D) * u
    ev = [{'kind': 'touches', 's': s_t, 'z': zs}]
    s0 = -p['lead']
    x0, y0 = ax(s0)
    rig.run(f'G1 Z{TRAVEL_Z} F600\nG1 X{x0:.4f} Y{y0:.4f} F6000\nG1 Z{surf(s0) + 0.5:.4f} F300\nG4 P800\nLIT_TARE\n'
            f'G4 P300\nG1 Z{surf(s0) + 0.05:.4f} F120')

    def dig(s_from, s_to):
        x, y = ax(s_to)
        g = rig.guarded(x, y, surf(s_to) - p['dig_max'], p['dig_feed'], 'above', HI=p['dig_g'])
        s_at = float((np.array([g['x'], g['y']]) - a - D * u) @ u)
        press = surf(s_at) - g['z']
        ev.append({'kind': 'dig', 'from': s_from, 'to': s_to, 'tripped': g['tripped'], 's': round(s_at, 3),
                   'press': round(press, 3), 'grams': g['grams']})
        log(ev[-1])
        return s_at, press

    s, press = dig(s0, 0.0)
    if not ev[-1]['tripped']:
        press = p['dig_max']
    ride = press + p['ride_extra']
    redigs = eases = 0
    while s < length - 1e-3:
        nxt = min(length, s + p['seg'])
        x, y = ax(nxt)
        g = rig.guarded(x, y, surf(nxt) - ride, p['feed'], 'band', LO=p['lo'], HI=p['hi'])
        s_at = float((np.array([g['x'], g['y']]) - a - D * u) @ u)
        ev.append({'kind': 'ride', 'to': round(nxt, 3), 's': round(s_at, 3), 'press': round(ride, 3),
                   'tripped': g['tripped'], 'grams': g['grams']})
        log(ev[-1])
        if not g['tripped']:
            s = nxt
            continue
        if g['grams'] is not None and g['grams'] >= p['hi'] * 0.8:
            ride = max(0.0, ride - p['ease'])          # too hard: shallower
            eases += 1
            rig.run(f'G1 Z{g["z"] + p["ease"]:.4f} F60')
            s = max(s_at, s + 0.05)
        else:
            redigs += 1                                # rode out: dig again here
            if redigs > p['redig_max']:
                ev.append({'kind': 'stop', 'why': 'redigs', 's': round(s_at, 3)})
                break
            s_d, press = dig(s_at, min(length, s_at + p['lead']))
            ride = (press if ev[-1]['tripped'] else p['dig_max']) + p['ride_extra']
            s = max(s_d, s_at + 0.05)
    x, y = ax(min(length + p['overcut'], length + p['overcut']))
    rig.run(f'G1 X{x:.4f} Y{y:.4f} F{p["feed"]:g}\nG1 Z{surf(length) + 2.0:.4f} F300\nG1 Z{TRAVEL_Z} F600')
    ev.append({'kind': 'end', 'redigs': redigs, 'eases': eases})
    return ev


JOBS = {
    # in the air over bare paper, then a straight dig on paper (the trip stops Z): a check of the trips
    'paper': [((30.0, 166.0), (22.0, 166.0), {'dig_g': 15.0, 'dig_max': 0.6, 'lead': 1.5, 'lo': 7.0, 'hi': 45.0,
                                             'ride_extra': 0.0, 'ease': 0.05})],
    # copper, the free block X116.5-127 Y44-63.5: vertical lines 3 mm apart, both ways, two dig forces
    'copper': [((118.0, 62.0), (118.0, 46.0), {'dig_g': 12.0}),
               ((121.0, 46.0), (121.0, 62.0), {'dig_g': 12.0}),
               ((124.0, 62.0), (124.0, 46.0), {'dig_g': 16.0}),
               ((127.0, 46.0), (127.0, 62.0), {'dig_g': 16.0, 'ride_extra': 0.1})],
}


def force_ladder():
    '''2026-11-21: the other materials, 4 vertical lines each (both ways, +X avoided), dug at 8/12/18/25 g:
    the peel says which force frees the face and which goes through. Spots clear of the ladders + pieces.'''
    spots = {'label': (42.0, 115.0), 'label_kapton': (42.0, 93.0), '3m': (94.0, 113.0),
             'yellow': (31.0, 35.0), 'black': (70.0, 27.0)}
    out = []
    for m, (x0, y0) in spots.items():
        for k, g in enumerate((8.0, 12.0, 18.0, 25.0)):
            x = x0 + 3.0 * k
            a, b = ((x, y0), (x, y0 + 10.0)) if k % 2 else ((x, y0 + 10.0), (x, y0))
            out.append((a, b, {'dig_g': g, 'lo': min(5.0, g / 2), 'hi': 45.0 if g < 20 else 60.0,
                               'dig_max': 0.6, 'mat': m}))
    return out


JOBS['mats'] = force_ladder()
BASE = {'dig_g': 12.0, 'dig_max': 1.0, 'lead': 1.5, 'lo': 5.0, 'hi': 40.0, 'ride_extra': 0.05, 'ease': 0.05,
        'feed': 120.0, 'dig_feed': 60.0, 'touch_every': 3.0, 'seg': 2.0, 'redig_max': 6, 'overcut': 0.5}


def main():
    job = sys.argv[1]
    for a, b, kw in JOBS[job]:
        assert max(a[0], b[0]) <= 128.0, 'past the reach'
    if '--go' not in sys.argv:
        for a, b, kw in JOBS[job]:
            print(a, '->', b, {**BASE, **kw})
        return
    OUT.mkdir(exist_ok=True)
    rig = Rig()
    rig.run(lv.start_script() + '\nLRT_PROBE_TIP TIP=pen')
    name = f'digride-{job}-{time.strftime("%H%M%S")}'
    rig.run(f'LIT_LOG START=1 NAME={name} RAW=1')
    res = []
    flog = open(OUT / f'{name}.events.jsonl', 'w')

    def log(e):
        print(json.dumps(e), flush=True)
        flog.write(json.dumps(e) + '\n')
        flog.flush()
    try:
        for a, b, kw in JOBS[job]:
            p = {**BASE, **kw}
            log({'kind': 'cut', 'a': a, 'b': b, 'p': p, 't': time.time()})
            res.append({'a': a, 'b': b, 'p': p, 'events': cut_line(rig, a, b, p, log)})
    finally:
        rig.run(f'G1 Z{TRAVEL_Z} F600')
        rig.run('LIT_LOG START=0')
        (OUT / 'lit').mkdir(exist_ok=True)
        with urllib.request.urlopen(f'{URL}/server/files/logs/limn-cell/{name}.jsonl', timeout=60) as r:
            (OUT / 'lit' / f'{name}.jsonl').write_bytes(r.read())
        (OUT / f'{name}.json').write_text(json.dumps(res, indent=1) + '\n')
        flog.close()
        print('saved', name)


if __name__ == '__main__':
    main()
