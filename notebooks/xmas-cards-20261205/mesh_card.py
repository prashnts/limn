# Christmas cards 2026-12-10: the card's mesh by the pointer pen before the pens (user: cards plot over T0's mesh,
# not by force). T0 = the dry Stabilo 88 in holder 41 (leaves no mark), one PROBE a point, as pcb-20261210/mesh_t0.py,
# into the UI's sheet (.plot-data/live/sheet.json): the pens then run on the same sheet with mesh_pitch >= 1.5x this
# pitch, no touches of their own. Meshed: the card's art (both languages, through the latest camera fit) grown by
# `grow`, and the purge band (plot_cards PURGE + PAPER_PURGE); nothing near the touch strip (X85+, Y150+).
# T0 = the sheet's XY reference (strip). Moves the printer.
#   PYTHONPATH=. .venv/bin/python notebooks/xmas-cards-20261205/mesh_card.py A2 A2-en --dry | --go [--old-fit]
import argparse
import json
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cards  # noqa: E402
import plot_cards as PC  # noqa: E402
import register  # noqa: E402
from plot.live import DryRun, Live, Moonraker, Settings, load_strip, plot_job  # noqa: E402

ROOT = HERE.parents[1]
LIVE = ROOT / '.plot-data' / 'live'
STRIP = ROOT / '.plot-data' / 'xy' / 'strip.json'
Y_MAX_CARD = 147.0      # the card's box stops here: the purge band starts at 151.5, the strip's corner at X85 Y150

ap = argparse.ArgumentParser()
ap.add_argument('cards', nargs='+')
ap.add_argument('--moon', default='https://limn.lan.malow.im')
ap.add_argument('--dry', action='store_true')
ap.add_argument('--go', action='store_true')
ap.add_argument('--sim', action='store_true')    # livesim: a vacuum-bed-like sheet, tip under it = a crash
ap.add_argument('--old-fit', action='store_true')
ap.add_argument('--pitch', type=float, default=10.0)
ap.add_argument('--grow', type=float, default=3.0)
a = ap.parse_args()

fit = register.latest()
if not fit:
    raise SystemExit('no camera fit: run register.py first')
age = time.time() - float(fit.get('ended') or fit.get('started') or 0)
if age > PC.FIT_MAX_AGE and not a.old_fit:
    raise SystemExit(f'the camera fit is {age / 60:.0f} min old: register.py again (or --old-fit)')

xs, ys = [], []
for name in a.cards:
    art, colours = PC.art_only(cards.OUT / f'{name}.svg')
    holders = list(range(41, 41 + len(colours)))
    tags = PC.by_order(colours, holders)
    pens, _ = PC.pens_for(colours, tags, holders)
    steps, _ = PC.build(art, pens, tags)
    for s in PC.through(steps, fit['fit']['matrix']):
        for p in s['paths']:
            xs += [q[0] for q in p]
            ys += [q[1] for q in p]
card = (min(xs) - a.grow, min(ys) - a.grow, max(xs) + a.grow, min(max(ys) + a.grow, Y_MAX_CARD))
band = (PC.PAPER_PURGE[0], PC.PAPER_PURGE[1], PC.PURGE[2], PC.PURGE[3])
boxes = [card, band]


def hatch(b, step=4.0):
    x0, y0, x1, y1 = b
    n = int((y1 - y0) / step) + 1
    return [[(x0, y0 + (y1 - y0) * i / (n - 1)), (x1, y0 + (y1 - y0) * i / (n - 1))] for i in range(n)]


strokes = hatch(card) + hatch(band)     # no ink: T0 only touches; the grid snaps onto these lines
steps = [{'tool': 'T0', 'call': 'DOCK T=41', 'holder': 41, 'name': 'T0 Stabilo 88 (dry)', 'pen': 'stb-88',
          'tip': 0.3, 'drop': 0.8, 'paths': strokes}]
s = Settings(mesh_pitch=a.pitch, mesh_fill=False, prime=False, mesh_slope=0.05, xy_side=True, first_from=4.0)
touched = []


class OneTouch(Live):
    def mesh_touch(self, x, y, frm, tries=5):
        touched.append((x, y))
        r = self.touch(x, y, frm)
        self.model.add(x, y, r - self.length)
        return r

    def stroke(self, pts):          # the hatch lines only steer the grid: T0 never rides them (a dry nib embosses)
        return []


import plot.live as lv  # noqa: E402
lv.Live = OneTouch
print('card box X{0:.1f}-{2:.1f} Y{1:.1f}-{3:.1f}'.format(*card), 'band X{0:.1f}-{2:.1f} Y{1:.1f}-{3:.1f}'.format(*band),
      f'pitch {a.pitch}')
moon = Moonraker(a.moon)
if a.dry:
    OneTouch(DryRun(moon), s).plot(steps)
    out = [p for p in touched if not any(b[0] - 0.5 <= p[0] <= b[2] + 0.5 and b[1] - 0.5 <= p[1] <= b[3] + 0.5
                                         for b in boxes)]
    print(f'{len(touched)} grid touches, ~{len(touched) * 4 / 60:.0f} min; outside the boxes: {out}')
    raise SystemExit(1 if out else 0)
if a.sim:
    import dataclasses
    from plot.livesim import Sim, grid_mesh
    bed = lambda x, y: 0.0056 * y + 0.26 * ((x - 62) / 57) ** 2 + 0.03 * ((x * 7 + y * 3) % 5) / 5    # tilt + X bow
    s2 = dataclasses.replace(s, xy_side=False)          # the strip XY is xysim's (unchanged); here the grid
    sim = Sim(bed, grid_mesh(lambda x, y: 0.0), s2, pens={'DOCK T=41': 0.0}, noise=0.01, first_bias=0.02)
    OneTouch(sim, s2).plot(steps)
    print(f'sim: {len(touched)} touches, crashes {sim.crashes[:5]}, drags {len(sim.drags)}, drawn {len(sim.drawn)}')
    raise SystemExit(1 if sim.crashes else 0)
if not a.go:
    raise SystemExit('--dry or --go')
sheet = LIVE / 'sheet.json'
if sheet.exists():
    keep = LIVE / f'sheet-before-card-{time.strftime("%Y%m%d-%H%M%S")}.json'
    shutil.copy2(sheet, keep)
    print('old sheet kept:', keep)
live, logp = plot_job(moon, steps, s, out=LIVE, new=True, prior='', strip=load_strip(STRIP))
print('log', logp, 'touches', live.touches, 'sheet points', len(live.model.pts), 'lengths', live.lengths)
