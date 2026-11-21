# 2026-11-21 pm: feeling through paper toward the mat (the sheet = 2x 300 gsm over the cutting mat), knife-60
# in 44 seated by hand (keep_tool). Not over the glass slide (X12-92, Y113-145).
#   ramps: straight cuts along -Y whose depth goes 0 -> 0.7 mm under the touches over 20 mm (GUARDED_MOVE
#          above, stopped at 90 g), feeds 30-600, LIT logging raw at 600/s: force against depth through each layer.
#   rects: closed rounded rects by force (plot.live's ride), overcut 2, 40/60 g, ride_feed 60 (slow) / 300 (fast).
# The blade is ~0.5 out of its nose: past that the nose rides the paper (expect a steep wall, not the mat).
# PYTHONPATH=../..:. ../../.venv/bin/python feel.py ramps|rects [--go]
import json
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
from shapely.geometry import box

from plot import knife, live as lv
from plot.tools import Knife

import sheet

URL = 'https://limn.nb.malow.im'
HERE = Path(__file__).parent
TRAVEL_Z = 8.0
D = 0.5

# (zone, x, y from, y to, feed)
RAMPS = [('paper', 114, 143, 123, 30), ('paper', 117, 143, 123, 60), ('paper', 120, 143, 123, 240),
         ('paper', 123, 143, 123, 600),
         ('label', 24, 52, 32, 60), ('label', 28, 52, 32, 600),
         ('sticker', 120, 52, 32, 60), ('sticker', 124, 52, 32, 600),
         ('copper', 92, 112, 92, 60), ('copper', 95, 112, 92, 600)]
# (zone, x0, y0, g, ride_feed): 5 (X) x 8 (Y) rects, r1
RECTS = [('paper', 114, 99, 40, 60), ('paper', 121, 99, 40, 300), ('paper', 114, 110, 60, 60), ('paper', 121, 110, 60, 300),
         ('label', 33, 20, 40, 60), ('label', 40, 20, 40, 300), ('label', 33, 40, 60, 60), ('label', 40, 40, 60, 300),
         ('sticker', 119, 10, 40, 60), ('sticker', 119, 20, 60, 60),
         ('copper', 100, 75, 40, 60), ('copper', 100, 87, 60, 60), ('copper', 100, 99, 60, 300)]


class Rig:
    def __init__(self):
        self.p = lv.Moonraker(URL)

    def run(self, script):
        self.p.run(script)

    def touch(self, x, y):
        self.run(f'G90\nG1 Z{TRAVEL_Z} F600\nG1 X{x:.3f} Y{y:.3f} F6000\nG1 Z3.0 F600')
        z1 = self.p.probe()
        self.run(f'G1 Z{z1 + 0.6:.3f} F600')
        z2 = self.p.probe()
        self.run(f'G1 Z{z2 + 0.6:.3f} F600')
        return z2


def ramps(go):
    for zone, x, y0, y1, f in RAMPS:
        assert x <= 128 and not (12 <= x <= 92 and 113 <= min(y0, y1) <= 145), (zone, x)
    if not go:
        for r in RAMPS:
            print(r)
        return
    rig, out = Rig(), []
    rig.run(lv.start_script() + '\nLRT_PROBE_TIP TIP=pen')
    name = f'feel-ramps-{time.strftime("%H%M%S")}'
    rig.run(f'LIT_LOG START=1 NAME={name} RAW=1')
    try:
        for zone, x, y0, y1, f in RAMPS:
            u = np.sign(y1 - y0)
            ys = np.arange(y0 - 2 * u, y1 + u * 0.01, u * 3.0)
            zs = [rig.touch(x, y) for y in ys]
            o = np.argsort(ys)
            surf = lambda y, o=o, ys=ys, zs=np.asarray(zs): float(np.interp(y, ys[o], zs[o]))
            ax0, ax1 = y0 + u * D, y1 + u * D                   # the axis d ahead of the tip
            rig.run(f'G1 Z{TRAVEL_Z} F600\nG1 X{x:.3f} Y{ax0 - 2 * u:.3f} F6000\nG1 Z{surf(y0) + 0.5:.3f} F300\n'
                    f'G4 P800\nLIT_TARE\nG4 P300\nG1 Z{surf(y0) + 0.02:.3f} F120\nG1 Y{ax0:.3f} F120')
            t0 = time.time()
            rig.run(f'GUARDED_MOVE X={x:.3f} Y={ax1:.3f} Z={surf(y1) - 0.7:.4f} F={f} MODE=above HI=90')
            g = rig.p.query('limn=guard')['limn']['guard']
            rig.run(f'G1 Z{TRAVEL_Z} F300')
            rec = {'zone': zone, 'x': x, 'y0': y0, 'y1': y1, 'feed': f, 'touches': list(zip(ys.tolist(), zs)),
                   't0': t0, 't1': time.time(), 'guard': g}
            out.append(rec)
            print(json.dumps({k: rec[k] for k in ('zone', 'x', 'feed', 'guard')}), flush=True)
    finally:
        rig.run(f'G1 Z{TRAVEL_Z} F600')
        rig.run('LIT_LOG START=0')
        d = HERE / 'run-feel'
        (d / 'lit').mkdir(parents=True, exist_ok=True)
        (d / f'{name}.json').write_text(json.dumps(out, indent=1) + '\n')
        with urllib.request.urlopen(f'{URL}/server/files/logs/limn-cell/{name}.jsonl', timeout=120) as r:
            (d / 'lit' / f'{name}.jsonl').write_bytes(r.read())
        print('saved', name)


def rect_step(zone, x0, y0, g, feed):
    t = Knife(id='T3', d=0.5, cut='force', material=f'feel {zone} {g}g F{feed}', dig_g=g, band=(10.0, g + 30.0),
              dig_max=0.8, ride_feed=feed, overcut=2.0)
    shape = box(x0, y0, x0 + 5, y0 + 8).buffer(-1).buffer(1, quad_segs=4)
    paths = sheet.ring(shape)
    (cuts,) = knife.plan_force(paths, t, start=tuple(paths[0][0, :2]))
    st = sheet.step(t.material, g, [shape], 0.8)
    st['force'] = knife.force(t)
    st['feed'] = feed
    st['paths'] = [np.round(c, 4).tolist() for c in cuts]
    return st


def rects(go):
    st = [rect_step(*r) for r in RECTS]
    for s_ in st:
        pts = np.array([p for path in s_['paths'] for p in path])
        assert pts[:, 0].max() <= 128 and not ((pts[:, 0] > 11) & (pts[:, 0] < 93) & (pts[:, 1] > 112) & (pts[:, 1] < 146)).any()
    s = lv.Settings(keep_tool=True, spacing=3.0)
    if not go:
        from plot.livesim import Sim, grid_mesh
        sim = Sim(lambda x, y: 0.25, grid_mesh(lambda x, y: 0.0), s, stiff=60.0)
        live = lv.Live(sim, s)
        live.plot(st)
        print(len(st), 'rects; sim:', live.touches, 'touches,', len(sim.guards), 'guarded moves')
        return
    t0 = time.monotonic()
    live, log = lv.plot_job(lv.Moonraker(URL), st, s, HERE / 'run-feel-rects', new=True,
                            progress=lambda l: print(f'{round(time.monotonic() - t0)} s: {l.done}/{l.total}', flush=True))
    print('done', round(time.monotonic() - t0), 's', live.touches, 'touches', live.jams, 'jams', log)


if __name__ == '__main__':
    {'ramps': ramps, 'rects': rects}[sys.argv[1]]('--go' in sys.argv)
