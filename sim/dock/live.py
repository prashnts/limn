# The sim against the 2026-12-08 live test: one tool (41's th7) in every slot (41-45), each slot its own truth
# (where its mate and its slot really are) and strengths, one tool card for all (the user: same mechanics,
# different intensities; the sim reproduces the traces, the machine isn't fitted to the sim).
#
# Every measured pass is replayed as the bench ran it (notebooks/dock-sim-20261208/session.py): the same tare
# point, the same X steps at 2 mm/s, the cell read after each, from the measured start to where the machine
# stopped. -> per pass the sim's grams next to the machine's, and an error.
#
#   approach   empty head into the docked tool, 5 Z per slot (41: the morning's 95 g passes)
#   ride       41's tool carried and locked into each slot at its carried Z, to 95 g
#   return     the user's return (open in free air at switch - 11.8, in to switch + 0.2, straight out 3 mm)
#
#   python -m dock.live [--slots 41,42] [--card k=v ...] [--out DIR]    -> live-<slot>.png, live.json
import json
import sys
from dataclasses import dataclass, field
from multiprocessing import Pool
from pathlib import Path

import numpy as np

from .frames import Holder
from .params import load
from .run import Sim, SimError
from .sequences import open_near

RUNS = Path(__file__).resolve().parents[2] / 'notebooks' / 'dock-sim-20261208' / 'run-20261208'
OUT = Path('/models/outbox/sim/live-20261208')
Y = {41: 16.0, 42: 56.5, 43: 96.25, 44: 136.75, 45: 176.0}


@dataclass
class Slot:
    '''A slot's truth in machine mm: the head at the mate (lock_x) with its pin centred in the tool's slot (z),
    and its own strengths (card changes).'''
    slot: int
    lock_x: float
    z: float
    zc: float
    switch_x: float
    card: dict = field(default_factory=dict)

    def holder(self):
        return Holder(self.slot, lock_x=self.lock_x, y=Y[self.slot], z=self.z, zc=self.zc)


# first guesses from the bench (switch + 2.2 = the sim's mate; z = the window's centre; zc as run)
SLOTS = {41: Slot(41, 174.8, 7.4, 8.45, 172.6), 42: Slot(42, 174.5, 8.4, 9.30, 172.3),
         43: Slot(43, 174.5, 8.4, 8.85, 172.3), 44: Slot(44, 174.85, 8.5, 9.55, 172.65),
         45: Slot(45, 175.8, 6.75, 7.65, 173.6)}


def _json(name):
    p = RUNS / f'{name}.json'
    return json.loads(p.read_text()) if p.exists() else None


def measured(slot):
    '''The slot's passes with 41's tool: approaches, the ride, the returns.'''
    if slot == 41:
        app = _json('approach-41')
    elif slot == 42:
        app = _json('approach-42-tool41')
    else:
        app = _json(f'approach-{slot}')
        low = _json(f'approach-{slot}-low')
        if low:
            app = {'passes': low['passes'] + app['passes']}
    ride = _json('ride-41-z8.45') if slot == 41 else _json(f'ride-{slot}-z{SLOTS[slot].zc:.2f}')
    rets = []
    for p in sorted(RUNS.glob(f'open_near-{slot}-*.json')):
        r = json.loads(p.read_text())
        log = r.get('log') or {}
        if 'in_g' in log and log.get('drop_z') is False:
            rets.append({'name': p.stem, **{k: log.get(k) for k in ('z', 'target', 'open_g', 'in_g', 'out_g', 'stayed',
                                                                       'switch', 'opened')}})
    return {'approach': (app or {}).get('passes', []), 'ride': ride, 'returns': rets}


def _sim(s, start, card):
    p = load().but(**{**s.card, **card}) if (s.card or card) else load()
    h = s.holder()
    return Sim(params=p, holder=h, truth=h, start=start)


def replay_walk(sim, z, tare_x, xs, from_x=None):
    '''The bench's walk: to Z at X125, out to tare_x, tare, crawl to the first step, then each step + a read.'''
    sim.g1(z=9.2, f=600)
    sim.g1(x=125.0, f=6000)
    sim.g1(z=z, f=600)
    sim.g1(x=tare_x, f=3000)
    sim.dwell(0.4)
    sim.tare()
    if from_x is not None:
        sim.g1(x=from_x, f=120)
    rows = []
    for x in xs:
        sim.g1(x=x, f=120)
        sim.dwell(0.1)
        rows.append(round(sim.grams(), 1))
    return rows


def run_pass(job):
    kind, slot, data, card = job[:4]
    s = job[4] if len(job) > 4 else SLOTS[slot]
    try:
        if kind == 'approach':
            sim = _sim(s, 'docked', card)
            xs = [r['x'] for r in data['rows']]
            g = replay_walk(sim, data['z'], 163.0, xs, from_x=xs[0] - 0.1)
            return {'kind': kind, 'slot': slot, 'z': data['z'], 'x': xs, 'sim': g,
                    'machine': [r['g'] for r in data['rows']], 'end': data.get('end')}
        if kind == 'ride':
            sim = _sim(s, 'carried', card)
            xs = [r['x'] for r in data['rows']]
            tare_x = 163.0 if slot == 41 else 158.0
            g = replay_walk(sim, data['z'], tare_x, xs, from_x=163.0 if tare_x != 163.0 else None)
            return {'kind': kind, 'slot': slot, 'z': data['z'], 'x': xs, 'sim': g,
                    'machine': [r['g'] for r in data['rows']],
                    'switch_sim': next((row.cmd[0] for row in sim.trace if row.holder_switch), None),
                    'switch_machine': (data.get('switch_x'))}
        if kind == 'return':
            sim = _sim(s, 'carried', card)
            h = s.holder()
            sim.h = Holder(slot, lock_x=s.switch_x + 2.2, y=Y[slot], z=s.z, zc=data['z'])
            log = open_near(sim, 'return', before=14.0, into='switch', drop_z=False)
            return {'kind': kind, 'slot': slot, 'z': data['z'], 'name': data['name'], 'sim': log,
                    'machine': {k: data.get(k) for k in ('open_g', 'in_g', 'out_g', 'stayed')}}
    except SimError as e:
        return {'kind': kind, 'slot': slot, 'z': data.get('z'), 'error': str(e)}


def jobs(slots, card=None):
    out = []
    for slot in slots:
        m = measured(slot)
        out += [('approach', slot, p, card or {}) for p in m['approach']]
        if m['ride']:
            out.append(('ride', slot, {'z': m['ride']['z'], 'rows': m['ride']['rows'], 'switch_x': m['ride'].get('switch_x')},
                        card or {}))
        out += [('return', slot, r, card or {}) for r in m['returns']]
    return out


def error(res):
    '''RMS grams over the walk rows (approach, ride); returns by their in/out grams.'''
    if 'error' in res:
        return None
    if res['kind'] in ('approach', 'ride'):
        a, b = np.array(res['sim'], float), np.array(res['machine'], float)
        if res.get('end') == 'skip':        # the machine's last row is after the skip: X lost
            a, b = a[:-1], b[:-1]
        return float(np.sqrt(np.mean((a - b) ** 2)))
    m, s = res['machine'], res['sim']
    return float(np.sqrt(np.mean([(s.get('in_g', 0) - (m['in_g'] or 0)) ** 2, (s.get('out_g', 0) - (m['out_g'] or 0)) ** 2])))


def plot(results, out):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    slots = sorted({r['slot'] for r in results})
    fig, axes = plt.subplots(2, len(slots), figsize=(4.2 * len(slots), 7.5), squeeze=False)
    colours = plt.rcParams['axes.prop_cycle'].by_key()['color']
    for j, slot in enumerate(slots):
        ax = axes[0][j]
        apps = sorted((r for r in results if r['slot'] == slot and r['kind'] == 'approach' and 'error' not in r),
                      key=lambda r: r['z'])
        for i, r in enumerate(apps):
            c = colours[i % len(colours)]
            ax.plot(r['x'], r['machine'], '.', color=c, ms=3)
            ax.plot(r['x'], r['sim'], '-', color=c, lw=1.2, label=f"Z{r['z']:.2f} rms {error(r):.0f}")
        ax.set_title(f'slot {slot}: approach (dots machine, lines sim)', fontsize=9)
        ax.grid(lw=0.3)
        ax.legend(fontsize=6)
        ax = axes[1][j]
        for r in results:
            if r['slot'] == slot and r['kind'] == 'ride' and 'error' not in r:
                ax.plot(r['x'], r['machine'], '.', ms=3, color='k', label='machine')
                ax.plot(r['x'], r['sim'], '-', lw=1.2, color='C3', label=f"sim rms {error(r):.0f}")
        rets = [r for r in results if r['slot'] == slot and r['kind'] == 'return' and 'error' not in r]
        txt = '\n'.join(f"{r['name'].split('-')[-1]} Z{r['z']:.2f}: in {r['machine']['in_g']:+.0f}/{r['sim'].get('in_g', float('nan')):+.0f}"
                        f" out {r['machine']['out_g']:+.0f}/{r['sim'].get('out_g', float('nan')):+.0f}"
                        f" stayed {r['machine']['stayed']}/{r['sim'].get('stayed')}" for r in rets)
        ax.text(0.02, 0.02, 'returns machine/sim\n' + txt, transform=ax.transAxes, fontsize=6, va='bottom', family='monospace')
        ax.set_title(f'slot {slot}: ride carried (41\'s tool)', fontsize=9)
        ax.grid(lw=0.3)
        ax.legend(fontsize=6)
    fig.tight_layout()
    out.mkdir(parents=True, exist_ok=True)
    path = out / 'live.png'
    tmp = path.with_name('.live.png.part')
    fig.savefig(tmp, dpi=100, format='png')
    tmp.replace(path)
    plt.close(fig)
    return path


def main(argv):
    slots = [41, 42, 43, 44, 45]
    card, out = {}, OUT
    i = 0
    while i < len(argv):
        if argv[i] == '--slots':
            slots = [int(s) for s in argv[i + 1].split(',')]
            i += 2
        elif argv[i] == '--card':
            k, v = argv[i + 1].split('=')
            card[k] = float(v) if v.replace('.', '', 1).replace('-', '', 1).isdigit() else v
            i += 2
        elif argv[i] == '--out':
            out = Path(argv[i + 1])
            i += 2
        else:
            raise SystemExit(f'unknown {argv[i]}')
    js = jobs(slots, card)
    with Pool() as pool:
        results = pool.map(run_pass, js, chunksize=1)
    out.mkdir(parents=True, exist_ok=True)
    (out / 'live.json').write_text(json.dumps(results))
    for r in results:
        e = error(r)
        print(r['kind'], r['slot'], f"Z{r['z']:.2f}" if r.get('z') else '', 'ERR ' + r['error'] if 'error' in r else f'rms {e:.1f} g')
    print(plot(results, out))


if __name__ == '__main__':
    main(sys.argv[1:])
