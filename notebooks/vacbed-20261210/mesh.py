'''The vacuum bed's surface (2026-12-10): a touch grid with the carried pen (live.py's mesh first, mesh_fill),
raw machine Z (BED_MESH_CLEAR first), paper held by the vacuum. The pen stays on (keep_tool: the dock isn't
re-calibrated yet), no priming (a dry pen).

    uv run python notebooks/vacbed-20261210/mesh.py --dry            # the G-code, no moves
    uv run python notebooks/vacbed-20261210/mesh.py --pitch 10 [--force-g 10]   # the run; out/live-*.jsonl
'''
import argparse
import time
from pathlib import Path

from plot.live import DryRun, Live, Moonraker, Settings

HERE = Path(__file__).parent

ap = argparse.ArgumentParser()
ap.add_argument('--moon', default='https://limn.lan.malow.im')
ap.add_argument('--dry', action='store_true')
ap.add_argument('--pitch', type=float, default=10.0)
# > 0: by force (mesh_force_g): one guarded descent a point to this many g. 2026-12-10 by touches (the
# default) every point's retouches walked down 0.08-0.24 mm each, 5 tries, never agreeing (~17 s a point)
ap.add_argument('--force-g', type=float, default=0.0)
# one touch a point (PROBE, LIT's 40 ms sustain): by force 10 g tripped in the air on the Z move's start (+9..+12 g
# for a moment at F300, no sustain); retouches each pressed 0.1 further (verify) and the next landed in that dent
ap.add_argument('--single', action='store_true')
# mm/mm the next point may rise: its touch starts slope x pitch + approach over the last; over seek (1 mm) it is
# a long fall and touched twice (live.py's 0.1: 1.4 mm). 0.05: 0.9 (the old bed tilted ~0.009)
ap.add_argument('--slope', type=float, default=0.1)
# inside BED_A5's low area (X<=125), short of the touch strip (X>=82.5 from Y151.4) and the purge band (Y>=153)
ap.add_argument('--box', type=lambda v: tuple(map(float, v.split(','))), default=(5.0, 5.0, 120.0, 145.0))
a = ap.parse_args()

x0, y0, x1, y1 = a.box
# two 0.5 mm strokes at opposite corners: their box is the grid's (mesh_fill: the whole box, not near ink)
strokes = [[(x0, y0), (x0 + 0.5, y0)], [(x1 - 0.5, y1), (x1, y1)]]
s = Settings(mesh_pitch=a.pitch, mesh_fill=True, prime=False, keep_tool=True, mesh_force_g=a.force_g,
             mesh_slope=a.slope)
moon = Moonraker(a.moon)


class OneTouch(Live):
    def mesh_touch(self, x, y, frm, tries=5):
        r = self.touch(x, y, frm)
        self.model.add(x, y, r - self.length)
        return r


Live = OneTouch if a.single else Live
if a.dry:
    Live(DryRun(moon), s).run(strokes)
    raise SystemExit
out = HERE / 'out'
out.mkdir(exist_ok=True)
name = f'mesh-{time.strftime("%H%M%S")}'
moon.run('BED_MESH_CLEAR')
print('mesh profile:', moon.check())
with open(out / f'live-{name}.jsonl', 'w') as log:
    moon.run(f'LIT_LOG START=1 NAME=vacbed-{name}')
    try:
        live = Live(moon, s, log)
        live.run(strokes)
        print(f'{live.touches} touches, log {out}/live-{name}.jsonl')
    finally:
        moon.run('LIT_LOG START=0')
