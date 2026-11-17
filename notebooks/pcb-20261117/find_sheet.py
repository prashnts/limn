# Where the copper sheet is on the bed: touches across each of its edges with the carried pen
#
# uv run python notebooks/pcb-20261117/find_sheet.py [--tool T3] [--dry]
# The sheet stands over the paper (its thickness): along a line from outside to inside, the first
# touch up by more than `rise` is on it; the edge is bisected between the last low and the first
# high touch. Two lines an edge, away from the taped corners -> edges, the sheet's centre, turn.
# The pen's cone touches the edge before its tip is over it: every edge comes out ~a tip radius
# outward alike, the centre and the turn don't care. The same pen (its offsets) plots after.
import argparse
import json
import math
import time
from pathlib import Path

from plot.live import Moonraker
from plot.xytouch import Settings, Strip, Touch

# estimate from IMG_7650 (2026-11-17): X 11..81, Y 43..143; (fixed coordinate, start, end): lines run
# from outside (paper) to inside (copper)
LINES = {
    'left':   [('y', 70, (4, 20)), ('y', 115, (4, 20))],
    'right':  [('y', 70, (88, 72)), ('y', 115, (88, 72))],
    'bottom': [('x', 30, (36, 52)), ('x', 45, (36, 52))],
    'top':    [('x', 45, (152, 134)), ('x', 65, (152, 134))],
}
OUT = Path(__file__).with_name('sheet-found.json')


def edge(t, axis, fixed, a, b, rise=0.3, coarse=1.0, tol=0.05):
    '''Along a line from a (outside) to b (inside): the edge between low and high touches.'''
    at = (lambda v: (fixed, v)) if axis == 'x' else (lambda v: (v, fixed))
    sgn = 1 if b > a else -1
    v, low = a, None
    seen = []

    def touch(x, y, base):
        t.go(x, y, base + t.s.hop)          # hop clears the sheet: over the paper, 3 mm
        return t.probe(x, y, base + t.s.start)
    while sgn * (b - v) >= 0:
        x, y = at(v)
        z = touch(x, y, low if low is not None else t.top)
        seen.append((round(v, 3), round(z, 4)))
        if low is None:
            low = z
        elif z > low + rise:
            break
        last_low = v
        v += sgn * coarse
    else:
        raise SystemExit(f'no edge from {a} to {b} at {axis}={fixed}: {seen}')
    lo, hi = last_low, v
    while abs(hi - lo) > tol:
        m = (lo + hi) / 2
        x, y = at(m)
        z = touch(x, y, low)
        seen.append((round(m, 3), round(z, 4)))
        lo, hi = (lo, m) if z > low + rise else (m, hi)
    return (lo + hi) / 2, seen


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tool', default='T3')
    ap.add_argument('--moon', default='https://limn.nb.malow.im')
    a = ap.parse_args()
    m = Moonraker(a.moon)
    m.run('LAZY_HOME')
    m.run(a.tool)
    t = Touch(m, Strip(0.0, 0.0), Settings(hop=3.0, start=2.5))      # the sheet: up to ~1.6 over the paper
    t.top = 0.0
    t.gz_now = None
    found = {}
    try:
        for name, lines in LINES.items():
            found[name] = []
            for axis, fixed, (s, e) in lines:
                if t.gz_now is not None:
                    t.leave()
                # the first touch of a line comes down from safe_z
                t.top = t.s.safe_z + t.off - t.s.hop
                pos, seen = edge(t, axis, fixed, s, e)
                found[name].append({'at': fixed, 'edge': round(pos, 3), 'seen': seen})
                print(name, axis, fixed, '->', round(pos, 3), flush=True)
    finally:
        t.leave()
    L, R = [p['edge'] for p in found['left']], [p['edge'] for p in found['right']]
    B, T = [p['edge'] for p in found['bottom']], [p['edge'] for p in found['top']]
    turn_lr = [math.degrees(math.atan2(-(v[1] - v[0]), 115 - 70)) for v in (L, R)]   # x drift along +y
    turn_bt = [math.degrees(math.atan2(v[1] - v[0], 15 if v is B else 20)) for v in (B, T)]
    res = {'at': time.strftime('%Y-%m-%d %H:%M'), 'tool': a.tool, 'edges': found,
           'x': [min(L), max(R)], 'y': [min(B), max(T)],
           'size': [round(st - lo, 2) for lo, st in ((sum(L) / 2, sum(R) / 2), (sum(B) / 2, sum(T) / 2))],
           'centre': [round((sum(L) + sum(R)) / 4, 3), round((sum(B) + sum(T)) / 4, 3)],
           'turn_deg': {'from x edges': [round(v, 3) for v in turn_lr], 'from y edges': [round(v, 3) for v in turn_bt]}}
    OUT.write_text(json.dumps(res, indent=1) + '\n')
    print(json.dumps({k: v for k, v in res.items() if k != 'edges'}, indent=1))


if __name__ == '__main__':
    main()
