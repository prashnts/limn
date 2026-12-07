# The sim against the bench (2026-12-07, notebooks/dock-sim-20261207): the same walks, the same steps, the cell
# read the same way, plotted over the machine's numbers.
#
#   approach   empty head into a docked tool at the pick Z and around it (41)
#   ride       a carried tool into its holder at the carried Z and around it (41)
#   unlock     the switch-led unlock trials A-D (41) and the ladder (42, low)
#
# python -m dock.validate [--out DIR]    -> validate-approach.png, validate-ride.png, validate.json
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt   # noqa: E402

from .atlas import Case, run_cases   # noqa: E402
from .frames import HOLDERS   # noqa: E402
from .run import Sim   # noqa: E402

BENCH = Path(__file__).resolve().parents[2] / 'notebooks' / 'dock-sim-20261207' / 'run-20261207'
OUT = Path('/models/outbox/sim')


def walk(sim, x_from, x_to, step):
    '''bench.Bench.walk: a step at 2 mm/s, then the cell read.'''
    rows = []
    n = max(1, round(abs(x_to - x_from) / step))
    for i in range(1, n + 1):
        x = x_from + (x_to - x_from) * i / n
        sim.g1(x=x, f=120)
        sim.dwell(0.1)
        rows.append({'x': round(x, 3), 'g': round(sim.grams(), 1)})
    return rows


def approach(dz):
    h = HOLDERS[41]
    sim = Sim(start='docked')
    z = h.z + dz
    sim.g1(z=9.2, f=600)
    sim.g1(x=125, y=h.y, f=6000)
    sim.g1(z=z, f=600)
    sim.k_unlock()
    sim.g1(x=168.0, f=3000)
    sim.dwell(0.4)
    sim.tare()
    sim.g1(x=h.lock_x - 6.5, f=120)
    return {'z': z, 'rows': walk(sim, h.lock_x - 6.5, h.lock_x, 0.1)}


def ride(dz):
    h = HOLDERS[41]
    sim = Sim(start='carried')
    z = h.zc + dz
    sim.g1(z=9.2, f=600)
    sim.g1(x=125, y=h.y, f=6000)
    sim.g1(z=z, f=600)
    sim.g1(x=150.0, f=3000)
    sim.dwell(0.4)
    sim.tare()
    return {'z': z, 'rows': walk(sim, 150.0, h.lock_x - 1.0, 0.2)}


def _bench(name):
    path = BENCH / f'{name}.json'
    return json.loads(path.read_text()) if path.exists() else None


def plot(kind, sims, bench, path):
    fig, ax = plt.subplots(figsize=(10, 5))
    colours = plt.rcParams['axes.prop_cycle'].by_key()['color']
    for i, s in enumerate(sims):
        c = colours[i % len(colours)]
        ax.plot([r['x'] for r in s['rows']], [r['g'] for r in s['rows']], '-', color=c, lw=1.6,
                label=f"sim Z{s['z']:.2f}")
        match = next((p for p in (bench or {}).get('passes', []) if abs(p['z'] - s['z']) < 0.01), None)
        if match:
            ax.plot([r['x'] for r in match['rows']], [r['g'] for r in match['rows']], '.', color=c, ms=3,
                    label=f"bench Z{match['z']:.2f}")
    ax.axvline(HOLDERS[41].lock_x, color='k', lw=0.5)
    ax.set_xlabel('X (mm), holder 41')
    ax.set_ylabel('cell (g), from its tare')
    ax.set_title(f'{kind}: sim (lines) vs bench 2026-12-07 (dots)')
    ax.grid(lw=0.3)
    ax.legend(fontsize=7, ncol=2)
    fig.tight_layout()
    tmp = path.with_name('.' + path.name + '.part')
    fig.savefig(tmp, dpi=110, format='png')
    tmp.replace(path)
    plt.close(fig)


def trials():
    '''The unlock trials and the ladder: what the sim does where the bench did them.'''
    cases = [Case(flow='bench_unlock', act='return', tag='b0.0'),
             Case(flow='bench_unlock', act='return', tag='b0.8'),
             Case(flow='proposed', act='return', zc=7.4, dx=1.8, tag='ladder 42 low'),
             Case(flow='macro', act='return', zc=7.4, dx=1.8, tag='12-06: 42 low, open 4.2 out'),
             Case(flow='macro', act='pick', dx=1.0, tag='16:42: 42 picked 1 mm short')]
    bench = ['A/B/D: stayed (4 of 4)', 'C: stayed', 'stuck, stuck, opened on the lift, stayed',
             'came back on the head (12-06 log)', 'held, close to falling off (user)']
    rows = run_cases(cases)
    return [{'case': c.tag, 'bench': b, 'sim': r['verdict'], 'rungs': (r.get('log') or {}).get('rungs'),
             'key_deg': r.get('key_deg'), 'tilt_deg': r.get('max_tilt_deg')} for c, b, r in zip(cases, bench, rows)]


def main(out=OUT):
    out.mkdir(parents=True, exist_ok=True)
    from multiprocessing import Pool
    with Pool(9) as pool:
        apps = pool.map(approach, (0.0, 0.3, -0.3, 0.6, -0.6))
        rides = pool.map(ride, (0.0, -0.3, -0.6, 0.3))
    plot('approach, empty head into a docked tool', apps, _bench('approach-41'), out / 'validate-approach.png')
    plot('ride, a carried tool into its holder', rides, _bench('ride-41'), out / 'validate-ride.png')
    table = trials()
    (out / 'validate.json').write_text(json.dumps({'approach': apps, 'ride': rides, 'trials': table}))
    for t in table:
        print(f"{t['case']:32s} bench: {t['bench']:42s} sim: {t['sim']} {t['rungs'] or ''} key {t['key_deg']} tilt {t['tilt_deg']}")


if __name__ == '__main__':
    main(Path(sys.argv[sys.argv.index('--out') + 1]) if '--out' in sys.argv else OUT)
