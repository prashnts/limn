'''Fast-mode paper demos, 2026-11-26: T0 = red Micron 005 in holder 41 on the run-14/15 sheet (paper + tape).'''
import json
import sys
from pathlib import Path
from urllib.request import urlopen

LIMN = Path.home() / 'repo/limn'
NB = LIMN / 'notebooks'
sys.path[:0] = [str(LIMN), str(NB / 'pcb-20261124')]
from plot import live as lv             # noqa: E402
import run3                             # noqa: E402  (net_retry)

HERE = Path(__file__).parent
OUT = HERE / 'sheet'
PAPER = [5.0, 105.0, 20.0, 140.0]       # paper box: the long ∞ primes (low-X paper strip)
PURGE = [5.0, 50.0, 20.0, 100.0]        # purge circles, paper too
T0 = {'tool': 'T0', 'call': 'T0', 'holder': 41, 'tip': 0.5, 'drop': 0.8, 'pump': None, 'pumps': 5,
      'pump_every': None, 'swap': None, 'name': 'Micron 01 Red', 'kind': 'pen', 'z': 0.0, 'base': 'T0',
      'aliases': [], 'pen': 'mic-01', 'color': '#c8102e', 'chosen': True, 'purge': PURGE, 'paper': PAPER}


def settings(**kw):
    '''The PC's live settings (the fast ones: mesh by force, pens by force, anchors 10 mm), set for paper.'''
    live = json.load(urlopen('http://127.0.0.1:4221/api/settings'))['live']
    live.update(squish=0.0, mesh_fill=False, hop=1.0)
    # a Micron (user: expensive, be careful): 8 g, every move guarded in 2-25 g (the ladder's rides
    # peaked 50-150 g: 15-20 g targets, a held press onto the tape's edge at F2000)
    live.update(pen_ride_g=8.0, pen_ride_lo=2.0, pen_ride_hi=25.0)
    live.update(kw)
    return lv.Settings(**live)


def step(paths, feed=1000, **kw):
    return {**T0, 'press': 0.1, 'feed': feed, 'paths': [[[round(x, 4), round(y, 4)] for x, y, *_ in p] for p in paths], **kw}


def run(steps, s, new=False, **kw):
    mo = lv.Moonraker('https://limn.nb.malow.im')
    live, log = lv.plot_job(mo, steps, s, OUT, new=new, setup=run3.net_retry,
                            progress=lambda l: print(f'{l.done}/{l.total} strokes, {l.touches} touches', flush=True), **kw)
    print('done', live.done, 'strokes', live.touches, 'touches, log', log)
    return live, log
