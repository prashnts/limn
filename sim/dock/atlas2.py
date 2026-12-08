# The v2 atlas (2026-12-07 night): every dock flow on holders 41 and 42 as they are tonight, against the build's
# errors one at a time and all together (Monte Carlo), with the holder's unlock rule's threshold swept over its
# measured bracket. -> build/atlas/atlas2.json (one row per run) and a summary printed per flow.
#
#   41   its bench numbers (mate 175.5, pick Z 7.4, carried 8.45); pogo slots (with pads its picks hang: 6/6 picked)
#   42   saved 174.0 / 8.05 / 9.1; really mate ~175.0 (+1.0, the pick tonight) and pick Z ~8.4 (+0.35, the empty
#        head pressed the slot's bottom at 8.05); pogo slots (an open tool held and relocked in free air)
#
#   python -m dock.atlas2 [one|mc|all] [--n N]
import json
import random
import sys
import time
from dataclasses import replace

from .atlas import Case, run_cases, save

HOLDER_TRUTH = {41: dict(dx=0.0, dz=0.0, card=(('pogo__mode', 'slot'),)),     # pads: a variant (picks hang)
                42: dict(dx=1.0, dz=0.35, card=(('pogo__mode', 'slot'),))}

RETURNS = [('old_macro', ()), ('macro', ()), ('proposed', ()),
           ('force_led', (('g', -90.0),)), ('force_led', (('g', -70.0),)),
           ('open_near', (('before', 14.0), ('into', 'switch'))), ('open_near', (('before', 14.0), ('into', 'mate')))]
PICKS = [('old_macro', ()), ('macro', ()), ('proposed', ())]

# one at a time: (tag, card changes, case changes)
ONE = [('nominal', (), {}),
       ('dx-0.5', (), {'dx': -0.5}), ('dx+0.5', (), {'dx': 0.5}), ('dz-0.25', (), {'dz': -0.25}), ('dz+0.25', (), {'dz': 0.25}),
       ('yaw-0.4', (('errors__holder_yaw_deg', -0.4),), {}), ('yaw+0.4', (('errors__holder_yaw_deg', 0.4),), {}),
       ('pitch-0.3', (('errors__holder_pitch_deg', -0.3),), {}), ('pitch+0.3', (('errors__holder_pitch_deg', 0.3),), {}),
       ('ball0+0.12', (('errors__ball_depth_mm', (0.12, 0, 0)),), {}), ('ball0-0.12', (('errors__ball_depth_mm', (-0.12, 0, 0)),), {}),
       ('ball1+0.12', (('errors__ball_depth_mm', (0, 0.12, 0)),), {}), ('ball2+0.12', (('errors__ball_depth_mm', (0, 0, 0.12)),), {}),
       ('balls+0.1 tight', (('errors__ball_depth_mm', (0.1, 0.1, 0.1)),), {}),
       ('balls-0.1 loose', (('errors__ball_depth_mm', (-0.1, -0.1, -0.1)),), {}),
       ('ball0 dy0.08', (('errors__ball_dy_mm', (0.08, 0, 0)),), {}), ('ball1 dz0.08', (('errors__ball_dz_mm', (0, 0.08, 0)),), {}),
       ('key tilt y0.4', (('errors__key_tilt_y_deg', 0.4),), {}), ('key tilt z0.4', (('errors__key_tilt_z_deg', 0.4),), {}),
       ('dowel tilt 0.8', (('errors__dowel_tilt_deg', 0.8),), {}), ('dowel off 0.25', (('errors__dowel_offset_mm', 0.25),), {}), ('dowel perp 0.2', (('errors__dowel_offset_perp_mm', 0.2),), {}),
       ('P*0.45', (('key__holder_unlock_N', 0.45),), {}), ('P*0.65', (('key__holder_unlock_N', 0.65),), {}),
       ('pads', (('pogo__mode', 'pad'),), {}), ('slots', (('pogo__mode', 'slot'),), {}),
       ('mass47', (('tool__mass_g', 47.0),), {})]


def _case(flow, act, holder, args, tag, card=(), **over):
    t = HOLDER_TRUTH[holder]
    base = dict(flow=flow, act=act, holder=holder, dx=t['dx'], dz=t['dz'], args=args, tag=tag)
    for k, v in over.items():
        base[k] = base.get(k, 0.0) + v if k in ('dx', 'dz') else v
    merged = dict(t['card'])
    merged.update(dict(card))
    return Case(card=tuple(merged.items()), **base)


def one_cases():
    cases = []
    for holder in (41, 42):
        for flows, act in ((RETURNS, 'return'), (PICKS, 'pick')):
            for flow, args in flows:
                for tag, card, over in ONE:
                    cases.append(_case(flow, act, holder, args, f'one:{tag}', card, **over))
    return cases


def mc_draw(rng):
    u = lambda a: rng.uniform(-a, a)
    card = (('errors__holder_yaw_deg', u(0.4)), ('errors__holder_pitch_deg', u(0.3)),
            ('errors__ball_depth_mm', tuple(u(0.12) for _ in range(3))),
            ('errors__ball_dy_mm', tuple(u(0.08) for _ in range(3))),
            ('errors__ball_dz_mm', tuple(u(0.08) for _ in range(3))),
            ('errors__key_tilt_y_deg', u(0.4)), ('errors__key_tilt_z_deg', u(0.4)),
            ('errors__dowel_tilt_deg', u(0.8)), ('errors__dowel_offset_mm', u(0.25)), ('errors__dowel_offset_perp_mm', u(0.2)),
            ('key__holder_unlock_N', rng.uniform(0.45, 0.65)))
    return card, {'dx': u(0.5), 'dz': u(0.25)}


def mc_cases(n, seed=7):
    rng = random.Random(seed)
    draws = [mc_draw(rng) for _ in range(n)]
    cases = []
    for holder in (41, 42):
        for flows, act in ((RETURNS, 'return'), (PICKS, 'pick')):
            for flow, args in flows:
                for i, (card, over) in enumerate(draws):
                    cases.append(_case(flow, act, holder, args, f'mc:{i}', card, **over))
    return cases


def name(row):
    args = dict(tuple(a) for a in row['args'])
    extra = ','.join(f'{k}={v}' for k, v in args.items())
    return f"{row['flow']}{'(' + extra + ')' if extra else ''}"


def summary(rows):
    groups = {}
    for r in rows:
        kind = r['tag'].split(':')[0]
        groups.setdefault((r['holder'], r['act'], name(r), kind), []).append(r)
    out = []
    for (holder, act, flow, kind), rr in sorted(groups.items()):
        ok = sum(r['verdict'] == 'ok' for r in rr)
        modes = {}
        for r in rr:
            modes[r['verdict']] = modes.get(r['verdict'], 0) + 1
        fails = [r['tag'].split(':', 1)[1] for r in rr if r['verdict'] != 'ok'] if kind == 'one' else []
        out.append({'holder': holder, 'act': act, 'flow': flow, 'kind': kind, 'n': len(rr), 'ok': ok,
                    'modes': modes, 'fails': fails})
    return out


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else 'all'
    n = int(sys.argv[sys.argv.index('--n') + 1]) if '--n' in sys.argv else 40
    cases = (one_cases() if what in ('one', 'all') else []) + (mc_cases(n) if what in ('mc', 'all') else [])
    t0 = time.time()
    print(len(cases), 'runs', flush=True)
    rows = run_cases(cases)
    path = save(rows, f'atlas2-{what}')
    print(f'{len(rows)} runs in {time.time() - t0:.0f} s -> {path}')
    for s in summary(rows):
        print(f"{s['holder']} {s['act']:6s} {s['flow']:42s} {s['kind']:3s} {s['ok']:3d}/{s['n']:<3d} {s['modes']} "
              f"{'fails: ' + ', '.join(s['fails']) if s['fails'] else ''}")


if __name__ == '__main__':
    main()
