# 2026-11-19: PROBE_XY (54627ab) on the touch strip's square A, against the drop method.
# The pen's strip measure (xytouch, drops), then sideways probes from inside the pocket onto each rim,
# in the pen's lane, at depths under the top: repeatability, and the centre both ways. LIT's log on.
# PYTHONPATH=. .venv/bin/python notebooks/xyprobe-20261119/bench.py --holder 45 [--tip 0.3 --drop 0.8]
import argparse
import json
import statistics as st
import time
from pathlib import Path

from plot.live import Moonraker, PlotError
from plot.xytouch import RIMS, Settings, Strip, Touch, measure

HERE = Path(__file__).resolve().parent
DATA = HERE.parents[1] / '.plot-data' / 'xy'
URL = 'https://limn.nb.malow.im'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--holder', type=int, default=45)
    ap.add_argument('--tip', type=float, default=0.3)
    ap.add_argument('--drop', type=float, default=0.8)
    ap.add_argument('--depths', default='0.4,0.8,1.2')
    ap.add_argument('--reps', type=int, default=3)
    ap.add_argument('--clear', type=float, default=0.4, help='mm short of the expected contact a probe starts')
    ap.add_argument('--over', type=float, default=0.3, help='mm past it a probe may go')
    ap.add_argument('--g', type=float, default=2.0, help='PROBE_XY G: the touch line trips here')
    ap.add_argument('--speeds', default='0.5', help='PROBE_XY SPEEDs, mm/s: the rims at each (2026-11-19 eve)')
    a = ap.parse_args()
    m = Moonraker(URL)
    strip = Strip.load(DATA / 'strip.json')
    pens = json.loads((DATA / 'pens.json').read_text())
    out = open(HERE / f'bench-{a.holder}-{time.strftime("%H%M%S")}.jsonl', 'w')

    def note(**kw):
        out.write(json.dumps({'t': round(time.time(), 3), **kw}) + '\n')
        out.flush()
        print(kw, flush=True)

    m.run('G28')
    m.run(f'DOCK T={a.holder}\nLRT_PROBE_TIP TIP=pen\nBED_MESH_CLEAR')
    m.run(f'LIT_LOG START=1 NAME=xyprobe-{a.holder}-{time.strftime("%H%M%S")}')
    try:
        s = Settings(drop=a.drop)
        prior = {k: v for k, v in pens.get(str(a.holder), {}).items() if k != 'top'}
        t = Touch(m, strip, s, tip=a.tip, prior=prior)
        t0 = time.time()
        res = measure(t, a.holder)
        note(kind='drops', a=res['a'], top=res['top'], rims=res['rims'], touches=res['touches'],
             s=round(time.time() - t0, 1))
        lane = strip.lanes[strip.lane(a.holder)]
        rims = next(iter(res['rims'].values()))
        h = strip.squares[0][2] / 2
        cx, cy = strip.square(0)
        top = res['top']

        def probe(rim, depth, speed=0.5):
            '''From `clear` inside the drop point, `depth` under the top, out onto the rim.'''
            (nx, ny), (ax, ay) = RIMS[rim]
            d_in = rims[rim] + a.clear + depth          # a cone grows with height: start further in
            dx, dy = strip.vec(nx * (h - d_in) + ax * lane, ny * (h - d_in) + ay * lane)
            x, y = cx + dx, cy + dy
            ox, oy = strip.vec(nx, ny)
            axis, i = ('X', 0) if abs(ox) > abs(oy) else ('Y', 1)
            sign = 1 if (ox, oy)[i] > 0 else -1
            t.go(x, y, top + 0.3)
            t.go(x, y, top - depth)
            m.run('\n'.join(['G90', *t.pending]))
            t.pending = []
            try:
                t1 = time.time()
                m.run(f'PROBE_XY AXIS={axis} DIR={sign} DIST={a.clear + depth + a.over:.3f} BACK=0.3 G={a.g} '
                      f'SPEED={speed:g}')
                dt = round(time.time() - t1, 2)
                got = dict(m.query('limn=probe_xy')['limn']['probe_xy'], s=dt)
            except PlotError as e:
                got = {'error': str(e)[:200]}
                m.run(f'G90\nG1 X{x:.3f} Y{y:.3f} F300')     # off the wall first
            t.xy = None                                     # PROBE_XY moved the head: go() starts over
            t.gz_now = None
            m.run(f'G90\nG1 Z{t.gz(x, y, top + 0.5):.3f} F300')
            note(kind='probe', rim=rim, depth=depth, speed=speed, start=[round(x, 3), round(y, 3)], **got)
            return got

        depths = [float(v) for v in a.depths.split(',')]
        for depth in depths:
            for _ in range(a.reps):
                probe('+x', depth)
        best = depths[len(depths) // 2]
        for speed in [float(v) for v in a.speeds.split(',')]:
            got = {r: [probe(r, best, speed) for _ in range(a.reps)] for r in RIMS}
            note(kind='rims', depth=best, speed=speed, got=got)
    finally:
        m.run('LIT_LOG START=0')
        t.leave() if 't' in dir() else None
        m.run('G90\nG1 Z6 F600\nUNDOCK\nLRT_PROBE_TIP TIP=probe')
        out.close()


if __name__ == '__main__':
    main()
