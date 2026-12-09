# Strip XY check after the 2026-12-09 fix (PROBE_XY 2 g held 30 ms + held force after the stop): the carried pen
# on the touch strip's square A, measured `--repeat` times (xytouch, side mode), then sideways probes in free air from
# its own centre, 1.5 mm out each way (the walls ~3.5 mm away): the old rule (SUSTAIN=0) against the new one, AIR=0 so
# a trip in the air is an error and counted. 12-08: 42 of 57 side contacts on the cards were the old rule's air trips.
# PYTHONPATH=. .venv/bin/python notebooks/xyair-20261209/air.py --pen mic-01 [--holder 41] [--repeat 3] [--rounds 3]
#   [--sim]   (moves the printer: the pen on, LAZY_HOME, over the strip; UNDOCK after when it docked)
import argparse
import json
import math
import statistics as st
import time
import tomllib
from pathlib import Path

from plot import live as lv
from plot import xytouch as X

HERE = Path(__file__).resolve().parent
OUT = HERE / 'out'
DATA = Path('.plot-data')
PENS = Path('plot/profiles/pens.toml')
DIST = 1.5          # each free-air probe, mm: from the pen's centre the walls are 4 - its radius away


def pen_lib(key):
    lib = tomllib.loads(PENS.read_text())
    if key not in lib:
        raise SystemExit(f'no pen {key} in {PENS}')
    return lib[key]


def outcome(p, args):
    '''One PROBE_XY: 'clean' (no trigger: nothing in the way, as it should be), 'air' (a trip the held force check
    caught), 'wall' (a contact held: something there), or the error.'''
    try:
        p.run(f'PROBE_XY {args}')
    except lv.PlotError as e:
        msg = str(e)
        if 'No trigger' in msg:
            return 'clean'
        if 'in the air' in msg:
            return 'air'
        return f'error: {msg[:120]}'
    return 'wall'


def free_air(p, t, a, rounds, log):
    """From the pen's centre at A (machine XY `a`), side_depth under the top: probes out X+, Y+, X-, Y-, old rule then
    new, `rounds` times each. Down into the pocket only by a touch from over it (t.pocket), straight up after each
    probe, nothing sideways under the top but PROBE_XY (2026-12-09: this script lowered blind and crashed a tip)."""
    s = t.s
    got = {}
    for rule, extra in (('old', ' SUSTAIN=0'), ('new', '')):
        res = []
        for k in range(rounds):
            for axis, sign in (('X', 1), ('Y', 1), ('X', -1), ('Y', -1)):
                if t.pocket(*a) is None:
                    raise lv.PlotError(f'no pocket under the centre {a} (a touch {t.last_pocket:.2f} deep)')
                o = outcome(p, f'AXIS={axis} DIR={sign} DIST={DIST} BACK=0 G={s.side_g:g} SPEED={s.side_speed:g} '
                               f'AIR=0{extra}')
                res.append(o)
                log.write(json.dumps({'t': round(time.time(), 3), 'kind': 'free_air', 'rule': rule, 'axis': axis,
                                      'dir': sign, 'got': o}) + '\n')
                log.flush()
                t.xy, t.gz_now = tuple(a), None         # about there, 1.5 mm out at most: straight up
                p.run('G90\n' + t.g1(z=t.gz(*a, t.over(s.drop_hop)), f=s.feed_z))
        got[rule] = res
    return got


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--pen', required=True, help='the carried pen, pens.toml key (its tip, drop)')
    ap.add_argument('--holder', type=int, help='DOCK T=this first (else the carried tool), UNDOCK after')
    ap.add_argument('--repeat', type=int, default=3)
    ap.add_argument('--rounds', type=int, default=3, help='free-air probes: 4 directions x this, per rule')
    ap.add_argument('--moon', default='https://limn.lan.malow.im')
    ap.add_argument('--speed', type=float, help='side probes mm/s (Settings.side_speed, 2): the push past 2 g scales with it')
    ap.add_argument('--sim', action='store_true', help="xysim's strip and pen, air trips at 1/mm")
    a = ap.parse_args()
    lib = pen_lib(a.pen)
    strip = lv.load_strip(DATA / 'xy' / 'strip.json')
    if strip is None:
        raise SystemExit('no surveyed strip in .plot-data/xy')
    if a.sim:
        from plot.xysim import Pen, StripSim
        p = StripSim(X.Strip(strip.x + 0.1, strip.y - 0.1, rot=strip.rot), Pen(needle=lib.get('tip') or 0.0,
                     ox=0.3, oy=-0.2), wobble=0.01, top=strip.top or 2.95)
        p.air_per_mm = 1.0
        holder = a.holder or 41
    else:
        p = lv.Moonraker(a.moon)
        if a.holder:
            p.run(f'G90\nLAZY_HOME\nDOCK T={a.holder}')
        holder = a.holder or int(p.query('save_variables')['save_variables']['variables']
                                 .get('currently_docked_tool') or 0)
        if not holder:
            raise SystemExit('no tool on the head: --holder')
    OUT.mkdir(exist_ok=True)
    name = (f"air-{holder}-{a.pen}-{time.strftime('%Y%m%d-%H%M%S')}{f'-v{a.speed:g}' if a.speed else ''}"
            f"{'-sim' if a.sim else ''}")
    allp = json.loads((DATA / 'xy' / 'pens.json').read_text()) if (DATA / 'xy' / 'pens.json').exists() else {}
    last = allp.get(str(holder))
    prior = last if last and last.get('pen') == a.pen and last.get('rims') else None
    s = X.Settings(mode='side')
    if a.speed:
        s.side_speed = a.speed
    if lib.get('drop') is not None:
        s.drop = lib['drop']
    with open(OUT / f'{name}.jsonl', 'w') as log:
        if not a.sim:
            p.run(f'LIT_LOG START=1 NAME=xyair-{name}')
        try:
            t = X.Touch(p, strip, s, log=log, tip=lib.get('tip'), prior=prior)
            ms = []
            for _ in range(a.repeat):
                m = X.measure(t, holder)
                rims = next(iter(m['rims'].values()))
                m['radii'] = [round((rims['+x'] + rims['-x']) / 2, 4), round((rims['+y'] + rims['-y']) / 2, 4)]
                ms.append(m)
                t.prior = {**m, 'pen': a.pen}
                print(f"measure: a {m['a']} cone {m['cone_r']:.3f} radii {m['radii']} touches {m['touches']}")
            ax, ay = st.mean(m['a'][0] for m in ms), st.mean(m['a'][1] for m in ms)
            spread = max(math.dist(m['a'], (ax, ay)) for m in ms)
            air = free_air(p, t, (ax, ay), a.rounds, log)
            t.leave()
        finally:
            if not a.sim:
                p.run('LIT_LOG START=0')
                if a.holder:
                    p.run('UNDOCK')
    notes = [json.loads(ln) for ln in open(OUT / f'{name}.jsonl')]
    sides = [n for n in notes if n.get('kind') == 'side']
    summary = {'pen': a.pen, 'holder': holder, 'a': [round(ax, 4), round(ay, 4)], 'spread': round(spread, 4),
               'measures': [{k: m[k] for k in ('a', 'cone_r', 'radii', 'touches')} for m in ms],
               'held': [n.get('held') for n in sides], 'air_in_measures': sum(len(n.get('air') or []) for n in sides),
               'free_air': {r: {o: v.count(o) for o in sorted(set(v))} for r, v in air.items()}}
    (OUT / f'{name}-summary.json').write_text(json.dumps(summary, indent=1) + '\n')
    print(json.dumps({k: summary[k] for k in ('pen', 'holder', 'a', 'spread', 'air_in_measures', 'free_air')}))
    print('held after each side contact (g):', summary['held'])


if __name__ == '__main__':
    main()
