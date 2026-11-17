# 2026-11-17: can the head cell feel a sideways bump? Stabilo on the head, BED_5's borders.
# profile(): Z touches across an edge (ground truth). bump(): 0.05 mm steps into the edge at a
# height over the paper, grams per step, out again. Everything under an e-stop watchdog on LIT.
import json
import statistics as st
import sys
import threading
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / 'pen-probe-20261115'))
from zlit import MOON, gc, lit, post  # noqa: E402

HERE = Path(__file__).parent
LOG = open(HERE / f'bump-{time.strftime("%Y%m%d-%H%M%S")}.jsonl', 'a')


def rec(**kw):
    kw['t'] = time.time()
    LOG.write(json.dumps(kw) + '\n')
    LOG.flush()


def q(obj):
    with urllib.request.urlopen(f'{MOON}/printer/objects/query?{obj}', timeout=10) as r:
        return json.load(r)['result']['status']


class Watch:
    '''E-stops the printer when |grams| passes the limit, while the block runs.'''

    def __init__(self, limit):
        self.limit, self.peak, self.stop = limit, 0.0, threading.Event()

    def run(self):
        while not self.stop.is_set():
            g = lit()['grams'] or 0.0
            self.peak = max(self.peak, abs(g))
            if abs(g) > self.limit:
                post('/printer/emergency_stop', {})
                print(f'!!! EMERGENCY STOP at {g:.1f} g', flush=True)
                return
            time.sleep(0.02)

    def __enter__(self):
        self.th = threading.Thread(target=self.run, daemon=True)
        self.th.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.th.join()


def grams(n=4, gap=0.05):
    gs = []
    for _ in range(n):
        gs.append(lit()['grams'] or 0.0)
        time.sleep(gap)
    return st.mean(gs)


def pos():
    return q('toolhead=position')['toolhead']['position'][:3]


def probe(z_from, limit=40):
    gc(f'G90\nG1 Z{z_from:.3f} F600\nM400')
    with Watch(limit) as w:
        gc('PROBE PROBE_SPEED=2')
    z = q('probe=last_z_result')['probe']['last_z_result']
    return z, w.peak


def touch(x, y, z_from, travel):
    '''Touch at (x, y): lift to travel, move, probe; again from 1.5 over a touch more than
    1.6 below the start (flex drift on long descents), until two touches agree.'''
    gc(f'G90\nG1 Z{travel:.3f} F600\nG1 X{x:.3f} Y{y:.3f} F1200\nM400')
    zs = []
    for _ in range(5):
        z, peak = probe(z_from)
        zs.append(round(z, 4))
        if z_from - z <= 1.6 and len(zs) > 1 and abs(zs[-1] - zs[-2]) < 0.05:
            break
        z_from = z + (1.5 if z_from - z > 1.6 else 1.0)
    rec(kind='touch', x=x, y=y, z=zs[-1], tries=zs, peak=round(peak, 2))
    print(f'touch x{x:7.2f} y{y:7.2f}  z {zs[-1]:+.3f}  {zs}', flush=True)
    gc(f'G1 Z{zs[-1] + 1.0:.3f} F600\nM400')
    return zs[-1]


def profile(xs, y, start_z=4.0):
    '''Touches along X at one Y, from the high side outward.'''
    out, top = [], None
    for x in xs:
        travel = max(start_z, (top or 0) + 1.5)
        z = touch(x, y, min(travel, (out[-1][1] + 1.5) if out else travel), travel)
        top = z if top is None else max(top, z)
        out.append((x, z))
    return out


def bump(x0, x_end, y, z, step=0.05, stop_g=3.0, hard_g=8.0, limit=25, axis='X'):
    '''Steps from x0 towards x_end along axis (y = the other coordinate) at height z, grams per
    step; past stop_g goes on until hard_g (or 0.3 mm), then steps back out to x0.'''
    d = 1 if x_end > x0 else -1
    other = 'Y' if axis == 'X' else 'X'
    gc(f'G90\nG1 Z{z + 2:.3f} F600\nG1 {axis}{x0:.3f} {other}{y:.3f} F1200\nG1 Z{z:.3f} F300\nM400')
    time.sleep(0.5)
    gc('LIT_TARE')
    time.sleep(0.3)
    rows, hit = [], None
    with Watch(limit):
        x = x0
        while d * (x_end - x) > -1e-6:
            gc(f'G1 {axis}{x:.3f} F60\nM400')
            time.sleep(0.1)
            g = grams()
            rows.append(('in', round(x, 3), round(g, 2)))
            if hit is None and abs(g) >= stop_g:
                hit = x
            if hit is not None and (abs(g) >= hard_g or d * (x - hit) >= 0.3):
                break
            x = round(x + d * step, 3)
        while d * (x - x0) > 1e-6:
            x = round(x - d * step, 3)
            gc(f'G1 {axis}{x:.3f} F60\nM400')
            time.sleep(0.1)
            g = grams()
            rows.append(('out', round(x, 3), round(g, 2)))
            if abs(g) < 0.5 and hit is not None and d * (hit - x) > 0.3:
                break
    gc(f'G1 Z{z + 2:.3f} F600\nM400')
    rec(kind='bump', axis=axis, y=y, z=z, x0=x0, x_end=x_end, hit=hit, rows=rows)
    line = ' '.join(f'{x:.2f}:{g:+.1f}' for _, x, g in rows)
    print(f'bump {axis} at {y} z{z:+.2f} from x{x0}: hit {hit}\n  {line}', flush=True)
    return hit, rows
