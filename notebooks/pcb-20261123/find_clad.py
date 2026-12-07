# The half clad (~35.4 x 100.6, tape over both short ends) by touches with the carried pen, then the
# tapes' inner edges (the room the 84 mm board has). Overhead cam (top-0-setup.jpg, the paper's red
# corner marks = the 11-21 clad's touched corners as reference): clad X ~22..57, Y ~37..137; the
# scrap board at X ~63..93 (keep the high-X lines off it). Starts at Y >= 31 (move guard Y30).
#
# uv run python notebooks/pcb-20261123/find_clad.py [--tool T1] [--phase edges|tape|all]
import argparse
import json
import sys
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parents[1] / 'pcb-20261117')]

from plot.live import Moonraker                 # noqa: E402
from plot.xytouch import Settings, Strip, Touch     # noqa: E402

# (fixed axis, fixed value, (outside, inside))
EDGES = {
    'lowx':  [('y', 62, (16, 30)), ('y', 112, (17, 30))],
    'highx': [('y', 62, (61, 48)), ('y', 112, (61, 48))],
    'lowy':  [('x', 39.5, (31, 46))],
    'highy': [('x', 39.5, (145, 128))],
}
OUT = Path(__file__).with_name('clad-found.json')
SCRAP_PTS = [(78.0, 67.0), (86.0, 62.0), (70.0, 72.0)]   # the scrap board's middle (cam: X ~63..93, Y ~20..114)
STAIR = True
PAPER = 0.2                 # raw z of the paper here (X14 Y64-68, 2026-11-23 21:58); clad ~1.8
# 2026-11-23: a PROBE descending more than ~2 mm trips in the air (known: from <= 1.5-1.8 over contact); start 1.8


def stair(t, x, y, frm, back=0.25, agree=0.04, most=6, edge=False):
    '''A touch that doesn't trust one trip: each PROBE tares at its start, and something pulls the cell
    ~2.3 g/mm along Z (2026-11-23, a cable? wear): a descent past ~1.3 mm trips in the air. Touch, back up
    `back`, touch again, until two agree: a trip in the air goes on down, a contact repeats.'''
    r = t.probe(x, y, frm)
    for _ in range(most):
        r2 = t.probe(x, y, r + back)
        if abs(r2 - r) < agree:
            return r2
        r = r2
    if edge:                # on the clad's edge the cone slides down its corner: the last one, it's an edge anyway
        print(f'   no agreeing touch at {x:.2f} {y:.2f}: {r:.3f} kept (an edge)', flush=True)
        return r
    raise SystemExit(f'no agreeing touch at {x:.2f} {y:.2f} from {frm:.2f}')


def edge(t, axis, fixed, a, b, rise=0.3, coarse=1.0, tol=0.05):
    '''Along a line from a (outside) to b (inside): the edge between low and high touches (find_sheet's,
    with stair touches).'''
    at = (lambda v: (fixed, v)) if axis == 'x' else (lambda v: (v, fixed))
    sgn = 1 if b > a else -1
    v, low, seen, last_low = a, None, [], None

    def touch(x, y, base, edge=False):
        t.go(x, y, base + t.s.hop)
        if not STAIR:           # one touch from start over the last low (short: no trip in the air)
            return t.probe(x, y, base + t.s.start)
        return stair(t, x, y, base + t.s.start, edge=edge)
    while sgn * (b - v) >= 0:
        x, y = at(v)
        z = touch(x, y, low if low is not None else t.top)
        seen.append((round(v, 3), round(z, 4)))
        print('  ', seen[-1], flush=True)
        if low is None and z > PAPER + 1.0:      # a trip in the air that agreed with itself: once more
            z = touch(x, y, PAPER)
            seen.append((round(v, 3), round(z, 4)))
            print('  again', seen[-1], flush=True)
        if low is None:
            low = z
        elif z > low + rise:
            break
        last_low = v
        v += sgn * coarse
    else:
        raise SystemExit(f'no edge from {a} to {b} at {axis}={fixed}: {seen}')
    if last_low is None:
        raise SystemExit(f'{axis}={fixed}: the first touch is already high: {seen}')
    lo, hi = last_low, v
    while abs(hi - lo) > tol:
        m = (lo + hi) / 2
        x, y = at(m)
        z = touch(x, y, low, edge=True)
        seen.append((round(m, 3), round(z, 4)))
        lo, hi = (lo, m) if z > low + rise else (m, hi)
    return (lo + hi) / 2, seen


def toucher(m, tool):
    m.run('LAZY_HOME')
    m.run(tool)
    return Touch(m, Strip(0.0, 0.0), Settings(hop=3.0, start=2.0))


def run_lines(t, lines, **kw):
    out = []
    for axis, fixed, (s, e) in lines:
        if t.gz_now is not None:
            t.leave()
        t.top = PAPER                       # first touch from paper + start: from Z5.5+ the probe trips in the air
        pos, seen = edge(t, axis, fixed, s, e, **kw)
        out.append({'axis': axis, 'at': fixed, 'edge': round(pos, 3), 'seen': seen})
        print(axis, fixed, '->', round(pos, 3), 'first', seen[0], flush=True)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tool', default='T1')
    ap.add_argument('--moon', default='https://limn.nb.malow.im')
    ap.add_argument('--phase', default='all', choices=['edges', 'ends', 'tape', 'scrap', 'all'])
    a = ap.parse_args()
    m = Moonraker(a.moon)
    res = json.loads(OUT.read_text()) if OUT.exists() and a.phase in ('tape', 'scrap') else {}
    t = toucher(m, a.tool)
    try:
        if a.phase in ('edges', 'all'):
            res = {'at': time.strftime('%Y-%m-%d %H:%M'), 'tool': a.tool, 'edges': {}}
            for name, lines in EDGES.items():
                res['edges'][name] = run_lines(t, lines, coarse=2.0)
            e = {k: sum(p['edge'] for p in v) / len(v) for k, v in res['edges'].items()}
            res['x'], res['y'] = [round(e['lowx'], 3), round(e['highx'], 3)], [round(e['lowy'], 3), round(e['highy'], 3)]
            res['size'] = [round(e['highx'] - e['lowx'], 2), round(e['highy'] - e['lowy'], 2)]
            lx, hx = res['edges']['lowx'], res['edges']['highx']
            res['skew_mm_per_50'] = [round(lx[1]['edge'] - lx[0]['edge'], 3), round(hx[1]['edge'] - hx[0]['edge'], 3)]
            OUT.write_text(json.dumps(res, indent=1) + '\n')
            print(json.dumps({k: v for k, v in res.items() if k != 'edges'}))
        if a.phase == 'ends':           # 2026-11-23 23:00: the low-X edge from the edges runs, the width nominal
            global STAIR
            STAIR, t.s.start = False, 1.0       # stairs never agree tonight (each touch reads lower)
            res = {'at': time.strftime('%Y-%m-%d %H:%M'), 'tool': a.tool, 'edges': {}}
            for name in ('lowy', 'highy'):
                res['edges'][name] = run_lines(t, EDGES[name], coarse=1.5)
            lowx = 21.47                # Y62: 21.453, 21.484 (two runs); Y112: between 21 and 23
            res['x'] = [lowx, round(lowx + 35.44, 3)]
            res['y'] = [res['edges']['lowy'][0]['edge'], res['edges']['highy'][0]['edge']]
            res['size'] = [35.44, round(res['y'][1] - res['y'][0], 2)]
            res['room'] = [round(res['y'][0] + 5.7, 2), round(res['y'][1] - 7.5, 2)]    # micropore tape, phone photo
            OUT.write_text(json.dumps(res, indent=1) + '\n')
            print(json.dumps({k: v for k, v in res.items() if k != 'edges'}), flush=True)
        if a.phase in ('tape', 'all'):
            x = res['x'][0] + 1.3           # the margin strip: outside the 30 mm board, its dabs etch away
            y0, y1 = res['y']
            lines = [('x', x, (y0 + 13, y0 + 2)), ('x', x, (y1 - 13, y1 - 2))]
            res['tape'] = run_lines(t, lines, rise=0.04, coarse=1.0, tol=0.1)
            res['room'] = [res['tape'][0]['edge'], res['tape'][1]['edge']]
            OUT.write_text(json.dumps(res, indent=1) + '\n')
            print('room between tapes', res['room'], round(res['room'][1] - res['room'][0], 2))
        if a.phase in ('scrap', 'all'):
            res['scrap'] = []
            for x, y in SCRAP_PTS:          # from 3.0 (scrap ~1.6 over paper ~0.4): stairs take the long way down
                if t.gz_now is not None:
                    t.leave()
                t.go(x, y, 3.5)
                z = stair(t, x, y, 3.0)
                res['scrap'].append([x, y, round(z, 4)])
                print('scrap', x, y, '->', round(z, 4), flush=True)
            OUT.write_text(json.dumps(res, indent=1) + '\n')
    finally:
        t.leave()


if __name__ == '__main__':
    main()
