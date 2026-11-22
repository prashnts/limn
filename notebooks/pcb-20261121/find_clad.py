# The clad stuck down already (2026-11-21, ~70 x 100, as 11-17): its top (+X) and left (+Y) edges
# by touches with the carried pen (find_sheet.edge), away from the tape; the other two from the
# 11-17 size (same clad size, same pen kind: the cone's outward bias is in both). The low-Y edge
# sits under Y30, where a carried pen can't go down (move guard). One line checks the low-X edge.
#
# uv run python notebooks/pcb-20261121/find_clad.py [--tool T1]
import argparse
import json
import math
import sys
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parents[1] / 'pcb-20261117')]
from find_sheet import edge                     # noqa: E402

from plot.live import Moonraker                 # noqa: E402
from plot.xytouch import Settings, Strip, Touch     # noqa: E402

SIZE = (70.88, 100.59)          # 11-17, same clad
# overhead cam estimate (top-1-start.jpg, strip squares as scale): X ~2..78, Y ~25..128;
# tape over the top edge at Y 72-110, low-X corners taped
LINES = {
    'top':  [('y', 45, (90, 66)), ('y', 62, (90, 66))],
    'left': [('x', 40, (145, 112)), ('x', 60, (145, 112))],
}
CHECK = ('y', 75, (0.5, 14))    # low-X edge, from the paper in
OUT = Path(__file__).with_name('clad-found.json')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tool', default='T1')
    ap.add_argument('--moon', default='https://limn.nb.malow.im')
    a = ap.parse_args()
    m = Moonraker(a.moon)
    m.run('LAZY_HOME')
    m.run(a.tool)
    t = Touch(m, Strip(0.0, 0.0), Settings(hop=3.0, start=2.5))
    found, lows = {}, []
    try:
        for name, lines in [*LINES.items(), ('bottom', [CHECK])]:
            found[name] = []
            for axis, fixed, (s, e) in lines:
                if t.gz_now is not None:
                    t.leave()
                t.top = t.s.safe_z + t.off - t.s.hop
                pos, seen = edge(t, axis, fixed, s, e, coarse=2.0)
                lows.append(seen[0][1])
                found[name].append({'at': fixed, 'edge': round(pos, 3), 'seen': seen})
                print(name, axis, fixed, '->', round(pos, 3), 'first', seen[0], flush=True)
    finally:
        t.leave()
    T, L = [p['edge'] for p in found['top']], [p['edge'] for p in found['left']]
    top, left = sum(T) / 2, sum(L) / 2
    res = {'at': time.strftime('%Y-%m-%d %H:%M'), 'tool': a.tool, 'edges': found,
           'x': [round(top - SIZE[0], 3), round(top, 3)], 'y': [round(left - SIZE[1], 3), round(left, 3)],
           'bottom_check': found['bottom'][0]['edge'], 'bottom_from_size': round(top - SIZE[0], 3),
           'centre': [round(top - SIZE[0] / 2, 3), round(left - SIZE[1] / 2, 3)],
           'turn_deg': {'from top': round(math.degrees(math.atan2(T[1] - T[0], 62 - 45)), 3),
                        'from left': round(math.degrees(math.atan2(-(L[1] - L[0]), 60 - 40)), 3)},
           'paper_first': lows}
    OUT.write_text(json.dumps(res, indent=1) + '\n')
    print(json.dumps({k: v for k, v in res.items() if k != 'edges'}, indent=1))


if __name__ == '__main__':
    main()
