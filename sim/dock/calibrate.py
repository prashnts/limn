# The key's torque budget, fitted to what the machine showed (v2, 2026-12-07 night). v1's six bench facts (all
# with the tool in or at its holder) left K's stall traded against the cam's load; the free-air bench (kfree, 42)
# and the push-back bracket split them:
#   pick       today's macro picks 41: seated, K's switch open after K_LOCK (stopped on the tool, mid-stroke)
#   boop       a return led by the switch, unlocked 0.2 past it at the carried Z (-80..-92 g): opens, stays (A, B, D)
#   back       the same 0.8 mm backed off: opens, stays (C)
#   low        carried 1.05 low (the tool rides the holder): shut at the switch and 0.3 back, opens on the lift
#   early      today's macro return, low, opening 4.2 out on a holder 1.8 mm further: the tool comes back
#   air        free air (kfree): K_UNLOCK opens (switch triggered), the tool stays on the head; K_LOCK takes it
#              again and stops on it (switch open), seated
#   weak       42's push-back that night was ~half 41's (-44 g at the switch): K stayed shut there
#   deep       ... and 1.9 past the switch (-84 g) it opened, the tool stayed
# Each combination of the uncertain numbers runs all of them; the score is how many it gets right.
#   python -m dock.calibrate        -> build/atlas/calibrate.json, the best combinations printed
import itertools

from .atlas import Case, run_cases, save

GRID = {
    'key__stall_lock_N': (1.2, 1.5, 1.8),
    'key__stall_unlock_N': (1.8, 2.4, 3.0),
    'cam__overlap_flat_mm': (0.15, 0.25),
    'cam__stiffness_N_per_mm': (10.0, 20.0),
    'cam__mu_dowel': (0.2, 0.35),
    'head_magnets__pull_N': (0.4, 0.8),
}
WEAK = (('dock__cradle_N_per_mm', 0.44 * 0.55), ('dock__cradle_per_mm_height', 0.37 * 0.55))


def tests(card):
    weak = card + WEAK
    return [
        ('pick', Case(flow='macro', act='pick', card=card)),
        ('boop', Case(flow='bench_unlock', act='return', card=card, tag='b0.0')),
        ('back', Case(flow='bench_unlock', act='return', card=card, tag='b0.8')),
        ('low', Case(flow='proposed', act='return', zc=7.4, card=card)),
        ('early', Case(flow='macro', act='return', zc=7.4, dx=1.8, card=card)),
        ('air', Case(flow='free_air', act='return', card=card, tag='air')),
        ('weak', Case(flow='bench_unlock', act='return', card=weak, args=(('boop', 0.2),), tag='weak')),
        ('deep', Case(flow='bench_unlock', act='return', card=weak, args=(('boop', 1.9),), tag='deep')),
    ]


def passed(name, r):
    v, log = r['verdict'], r.get('log') or {}
    if name == 'pick':
        return v == 'ok' and not r.get('k_switch') and r.get('max_tilt_deg', 9) < 1.5
    if name in ('boop', 'back'):
        return v == 'ok'
    if name == 'low':
        rungs = log.get('rungs', [])
        return v == 'ok' and len(rungs) >= 3 and rungs[2] == 'lift'
    if name == 'early':
        return v in ('came_along', 'stuck', 'hung')
    if name == 'air':
        return bool(log.get('opened') and log.get('on_head') and log.get('relocked_mid') and log.get('seated'))
    if name == 'weak':
        return log.get('opened') is False
    if name == 'deep':
        return bool(log.get('opened')) and v == 'ok'
    return False


def main():
    keys = list(GRID)
    combos = [tuple(zip(keys, values)) for values in itertools.product(*GRID.values())
              if dict(zip(keys, values))['key__stall_lock_N'] <= dict(zip(keys, values))['key__stall_unlock_N']]
    cases, names = [], []
    for card in combos:
        for name, case in tests(card):
            cases.append(case)
            names.append(name)
    print(len(combos), 'combinations,', len(cases), 'runs')
    rows = run_cases(cases)
    for name, row in zip(names, rows):
        row['test'] = name
        row['passed'] = passed(name, row)
    save(rows, 'calibrate-v2')
    scores = {}
    for row in rows:
        scores.setdefault(tuple(tuple(x) for x in row['card'] if tuple(x) not in WEAK), []).append(
            (row['test'], row['passed'], row['verdict']))
    ranked = sorted(scores.items(), key=lambda kv: -sum(p for _, p, _ in kv[1]))
    for card, results in ranked[:10]:
        print(sum(p for _, p, _ in results), '/', len(results), {k.split('__')[1]: v for k, v in card},
              ' '.join(f'{t}:{v}{"" if p else "!"}' for t, p, v in results))


if __name__ == '__main__':
    main()
