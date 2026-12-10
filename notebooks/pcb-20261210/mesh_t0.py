'''Inkjet v1 boards (2026-12-10): the clad's mesh by T0, a dry Stabilo 88 that leaves no mark (user's idea: no dots
on the copper, the S marker's fine nib spared ~90 touches), into the plot UI's sheet (.plot-data/live/sheet.json),
so the S plots on the same sheet: one touch for its length, no new mesh touches.
Picked by the dock (holder 41), XY on the strip (T0 = the sheet's XY reference), one PROBE a point (vacbed-20261210:
retouches walk into their own dents; by force trips on the Z move's start), 10 mm over the clad's inner box (cam.py +
corners.py, clad.json) less 3 mm. First touch from Z4: the clad stands over the paper the dock-picked pens touched
at raw 0.6-1.7 today (first_from 2.0 could start under its top). Moves the printer.
    PYTHONPATH=. .venv/bin/python notebooks/pcb-20261210/mesh_t0.py --dry | --go
'''
import argparse
import json
import shutil
import time
from pathlib import Path

from plot.live import DryRun, Live, Moonraker, Settings, load_strip, plot_job

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LIVE = ROOT / '.plot-data' / 'live'
STRIP = ROOT / '.plot-data' / 'xy' / 'strip.json'

ap = argparse.ArgumentParser()
ap.add_argument('--moon', default='https://limn.lan.malow.im')
ap.add_argument('--dry', action='store_true')
ap.add_argument('--go', action='store_true')
ap.add_argument('--pitch', type=float, default=10.0)
ap.add_argument('--inset', type=float, default=3.0)
ap.add_argument('--box', type=lambda v: tuple(map(float, v.split(','))), default=None)   # x0,y0,x1,y1: not the clad's
a = ap.parse_args()

x0, y0, x1, y1 = json.loads((HERE / 'clad.json').read_text())['inner_box']
x0, y0, x1, y1 = x0 + a.inset, y0 + a.inset, x1 - a.inset, y1 - a.inset
if a.box:
    x0, y0, x1, y1 = a.box
strokes = [[(x0, y0), (x0 + 0.5, y0)], [(x1 - 0.5, y1), (x1, y1)]]     # their box = the grid's (mesh_fill)
steps = [{'tool': 'T0', 'call': 'DOCK T=41', 'holder': 41, 'name': 'T0 Stabilo 88 (dry)', 'pen': 'stb-88',
          'tip': 0.3, 'drop': 0.8, 'paths': strokes}]
s = Settings(mesh_pitch=a.pitch, mesh_fill=True, prime=False, mesh_slope=0.05, xy_side=True, first_from=4.0)


class OneTouch(Live):
    def mesh_touch(self, x, y, frm, tries=5):
        r = self.touch(x, y, frm)
        self.model.add(x, y, r - self.length)
        return r


import plot.live as lv  # noqa: E402
lv.Live = OneTouch          # plot_job makes its Live by name
moon = Moonraker(a.moon)
print(f'box X{x0:.2f}-{x1:.2f} Y{y0:.2f}-{y1:.2f}, pitch {a.pitch}')
if a.dry:
    OneTouch(DryRun(moon), s).plot(steps)
    raise SystemExit
if not a.go:
    raise SystemExit('--dry or --go')
sheet = LIVE / 'sheet.json'
if sheet.exists():
    keep = LIVE / f'sheet-before-pcb-{time.strftime("%Y%m%d-%H%M%S")}.json'
    shutil.copy2(sheet, keep)
    print('old sheet kept:', keep)
live, logp = plot_job(moon, steps, s, out=LIVE, new=True, prior='', strip=load_strip(STRIP))
print('log', logp, 'touches', live.touches, 'sheet points', len(live.model.pts), 'lengths', live.lengths)
