# The key's torque budget, fitted to what the bench showed (2026-12-07, notebooks/dock-sim-20261207):
#   pick      the old macro and today's both pick 41 (bench: 4 picks); K's switch reads open after a lock on a
#             tool (it stopped mid-stroke)
#   boop      a return led by the switch, unlocked 0.2 past it at the carried Z, opens and leaves the tool
#             (trials A, B, D)
#   back      the same 0.8 mm backed off from the switch: opens (trial C)
#   low       carried 1.05 low (the pick Z: the tool rides the holder): K stays shut at the switch and 0.3 back,
#             opens once lifted 0.5 (holder 42's ladder)
#   early     today's macro return, low, the key opened 4.2 mm out, on a holder whose saved lock X is 1.8 mm short
#             (42's, bench approach to X176.6): the tool comes back on the head (12-06, 42)
#   carry     a carried tool stays seated through the moves to and from the dock (3000 mm/s2)
# Each combination of the uncertain numbers runs all of them; the score is how many it gets right.
#   python -m dock.calibrate        -> build/atlas/calibrate.json, the best combinations printed
import itertools
import sys

from .atlas import Case, run_cases, save

# round 1 (2026-12-07, 162 combinations) found overlap 0.32, cam 20 N/mm, stall 1.8 N, coupling 0.006 s,
# mu 0.3 the best (5/6); round 2 added the magnets; round 3 (the holder's push-back as friction, forces.Cradle)
# narrows round round 2's best and fits the friction's strength too
GRID = {
    'cam__overlap_flat_mm': (0.25, 0.32),
    'key__stall_rack_N': (1.5, 1.8, 2.2),
    'coupling__contact_timeconst_s': (0.002, 0.004),
    'head_magnets__pull_N': (0.3, 0.4),
    'dock__magnet_pull_N': (0.5,),
    'dock__cradle_N_per_mm': (0.3, 0.44, 0.6),
}


def tests(card):
    return [
        ('pick_old', Case(flow='old_macro', act='pick', card=card)),
        ('pick_now', Case(flow='macro', act='pick', card=card)),
        ('boop', Case(flow='bench_unlock', act='return', card=card, tag='b0.0')),
        ('back', Case(flow='bench_unlock', act='return', card=card, tag='b0.8')),
        ('low', Case(flow='proposed', act='return', zc=7.4, card=card)),
        ('early', Case(flow='macro', act='return', zc=7.4, dx=1.8, card=card)),
    ]


def passed(name, r):
    v, log = r['verdict'], r.get('log') or {}
    if name.startswith('pick'):
        return v == 'ok' and not r.get('k_switch') and r.get('max_tilt_deg', 9) < 1.5
    if name in ('boop', 'back'):
        return v == 'ok'
    if name == 'low':
        rungs = log.get('rungs', [])
        return v == 'ok' and len(rungs) >= 3 and rungs[2] == 'lift'
    if name == 'early':
        return v in ('came_along', 'stuck', 'hung')
    return False


def main():
    keys = list(GRID)
    combos = [tuple(zip(keys, values)) for values in itertools.product(*GRID.values())]
    cases, names = [], []
    for card in combos:
        for name, case in tests(card):
            cases.append(case)
            names.append(name)
    rows = run_cases(cases)
    for name, row in zip(names, rows):
        row['test'] = name
        row['passed'] = passed(name, row)
    save(rows, 'calibrate')
    scores = {}
    for row in rows:
        scores.setdefault(row['card'], []).append((row['test'], row['passed'], row['verdict']))
    ranked = sorted(scores.items(), key=lambda kv: -sum(p for _, p, _ in kv[1]))
    for card, results in ranked[:6]:
        print(sum(p for _, p, _ in results), '/', len(results), dict(card),
              ' '.join(f'{t}:{v}{"" if p else "!"}' for t, p, v in results))


if __name__ == '__main__':
    main()
