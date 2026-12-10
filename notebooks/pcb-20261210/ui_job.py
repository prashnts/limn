'''Inkjet v1 boards (2026-12-10): the plot UI's job for the S marker (T1, holder 42): both boards (docs/kicad
inkjet_v1_*_board.kicad_pcb, F.Cu as copper, Edge.Cuts not drawn) side by side in Y over the clad measured by the
tool camera (clad.json), the extras (extras.py: coupon + 3 Kapton rings) at their bed mm, the copper purge strip.
The UI's job before is saved first (out/ui-job-before-*.limnplot.json). Moves nothing.
    PYTHONPATH=. .venv/bin/python notebooks/pcb-20261210/ui_job.py              # build it
    PYTHONPATH=. .venv/bin/python notebooks/pcb-20261210/ui_job.py only extras  # boards' copper off (coupon run)
    PYTHONPATH=. .venv/bin/python notebooks/pcb-20261210/ui_job.py only all     # everything's copper on T1
'''
import json
import time
from pathlib import Path

import requests

from plot import poster, svg

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
UI = 'http://localhost:4221'
KICAD = ROOT / 'docs' / 'kicad'
TOOL, HOLDER = 'T1', 42
BOARDS = {'inkjet_v1_driver_board': (28.0, 29.0), 'inkjet_v1_power_board': (28.0, 65.0)}   # bed mm, board's low corner
EXTRAS_AT = (20.0, 27.0)            # extras.py ORIGIN
PURGE = [54.0, 102.0, 74.0, 114.0]  # copper circles, the clad's margin beside the coupon
PCB = {'coats': 1, 'spread': 0.05, 'fill': 'scan', 'pitch': None, 'angle': None, 'press': 0.07, 'feed': 600.0,
       'edges': True, 'edge_in': 0.15, 'edge_press': 0.09, 'edge_feed': 500.0, 'corner': 60.0, 'cap': 60.0,
       'tape': [0.0, 0.0, 0.0, 0.0], 'cross': True, 'interlace': 2, 'dwell': 0.3,
       'redab': 150.0,              # user 2026-12-10: fewer purges this time (runs 13-15: 80)
       'slow_after': 30.0, 'slow': 0.75,
       'dry': 0.0,                  # user 2026-12-10: the 90 s wait dries the S out; a pass over both boards is ~30 min
       'lift': 0.015}


def ok(r):
    if r.status_code >= 400:
        raise SystemExit(f'{r.request.method} {r.url}: {r.status_code} {r.text[:400]}')
    return r.json() if r.headers.get('content-type', '').startswith('application/json') else r


GROUP = {'tool': None, 'mask': False, 'stroke': None, 'fill': None, 'angle': None, 'border': None, 'spacing': None,
         'inset': None, 'tone': None, 'mix': False}


def groups(gs):
    '''Every colour said (a missing one goes to the nearest tool by colour: Edge.Cuts' grey went to T0).'''
    out = {k: dict(GROUP) for k in ('fill #c83434', 'stroke #c83434', 'stroke #d0d2cd', 'fill #ffffff')}
    out.update({k: {**GROUP, **g} for k, g in gs.items()})
    for k, g in out.items():
        g.update(tool=TOOL if k.endswith('#c83434') else None, mask=k == 'fill #ffffff')
    return out


def main():
    out = HERE / 'out'
    out.mkdir(exist_ok=True)
    before = out / f'ui-job-before-{time.strftime("%Y%m%d-%H%M%S")}.limnplot.json'
    r = requests.get(f'{UI}/api/job/file', timeout=30)
    r.raise_for_status()
    before.write_bytes(r.content)
    print('UI job saved:', before)
    ok(requests.delete(f'{UI}/api/objects', timeout=30))
    ids = {}
    for name in BOARDS:
        with open(KICAD / f'{name}.kicad_pcb', 'rb') as f:
            r = ok(requests.post(f'{UI}/api/objects', files={'file': (f'{name}.kicad_pcb', f)},
                                 data={'layers': 'F.Cu,Edge.Cuts', 'pcb': '1'}, timeout=180))
        ids[name] = r['id']
    with open(HERE / 'extras.svg', 'rb') as f:
        ids['extras'] = ok(requests.post(f'{UI}/api/objects', files={'file': ('inkjet-extras.svg', f)}, timeout=60))['id']
    state = ok(requests.get(f'{UI}/api/state', timeout=30))
    objs = {o['id']: o for o in state['job']['objects']}
    changes = {}
    for name, oid in ids.items():
        o = objs[oid]
        if name == 'extras':
            at = {'x': EXTRAS_AT[0], 'y': EXTRAS_AT[1], 'rotate': 0.0}
        else:
            d = svg.load_cached(ROOT / '.plot-data' / o['svg'], o['tolerance'])
            bx0, by0, bx1, by1 = poster.ink_box(d, 1.0)
            print(f'{name}: ink {bx1 - bx0:.2f} x {by1 - by0:.2f} mm')
            x, y = BOARDS[name]
            at = {'x': round(x - bx0, 4), 'y': round(y - by0, 4), 'rotate': 0.0}
        changes[oid] = {'placement': at, 'scale': 1.0, 'groups': groups(o['groups']), 'pcb': PCB, 'group': 'pcb-inkjet-v1'}
    ok(requests.patch(f'{UI}/api/objects', json=changes, timeout=30))
    ok(requests.patch(f'{UI}/api/job', json={'purge': PURGE, 'program': [{'kind': 'pen', 'tool': TOOL, 'holder': HOLDER, 'note': ''}]},
                      timeout=30))
    state = ok(requests.get(f'{UI}/api/state', timeout=30))
    for o in state['job']['objects']:
        d = svg.load_cached(ROOT / '.plot-data' / o['svg'], o['tolerance'])
        from plot.job import Obj
        print(o['id'], [round(v, 2) for v in poster.placed_box(Obj(**o), poster.ink_box(d, o['scale']))],
              {k: (g['tool'], g['mask']) for k, g in o['groups'].items()})
    print('purge', state['job']['purge'], 'paper_purge', state['job']['paper_purge'], 'program', state['job']['program'])


def only(which):
    '''The boards' copper off (which = extras) or every object's on (all); the rest as it is.'''
    state = ok(requests.get(f'{UI}/api/state', timeout=30))
    changes = {}
    for o in state['job']['objects']:
        on = which == 'all' or o['id'].startswith(which) or 'extras' in o['id'] and which == 'extras'
        gs = groups(o['groups'])
        if not on:
            for k in gs:
                gs[k].update(tool=None, mask=False)
        changes[o['id']] = {'groups': gs}
        print(o['id'], 'on' if on else 'off')
    ok(requests.patch(f'{UI}/api/objects', json=changes, timeout=30))


if __name__ == '__main__':
    import sys
    if len(sys.argv) > 2 and sys.argv[1] == 'only':
        only(sys.argv[2])
    else:
        main()
