# Find the touch strip's squares A and B on the A5 frame: lines of touches with the carried pen.
# uv run python notebooks/xy-20261117/find_a.py y|x [--at V] [--lo L --hi H --step S]
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from plot.live import Moonraker  # noqa: E402
from plot.xytouch import Settings, Strip, Touch  # noqa: E402

OUT = Path(__file__).parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('axis', choices=['x', 'y'], help='the line runs along this axis')
    ap.add_argument('--at', type=float, help='the other coordinate')
    ap.add_argument('--lo', type=float)
    ap.add_argument('--hi', type=float)
    ap.add_argument('--step', type=float, default=1.0)
    ap.add_argument('--top', type=float, help='raw z of the frame top, roughly (else the first touch from safe_z)')
    a = ap.parse_args()
    p = Moonraker('https://limn.nb.malow.im')
    p.run('LAZY_HOME\nSET_GCODE_OFFSET X=0 Y=0 Z=0\nBED_MESH_CLEAR\nLRT_PROBE_TIP TIP=pen')
    t = Touch(p, Strip(100.9, 157.0, rot=180.0), Settings(tries=3))
    n = int(round((a.hi - a.lo) / a.step)) + 1
    pts = [(a.lo + i * a.step, a.at) if a.axis == 'x' else (a.at, a.lo + i * a.step) for i in range(n)]
    name = OUT / f'line-{a.axis}{a.at:g}-{time.strftime("%H%M%S")}.jsonl'
    top = a.top
    with open(name, 'w') as log:
        t.log = log
        for x, y in pts:
            if top is None:
                frm = t.s.safe_z
                z = t.touch(x, y, frm, up=frm)
                top = z
            else:
                z = t.touch(x, y, top + 0.5, up=top + 0.8)
            print(f'{x:7.2f} {y:7.2f} {z:+.3f} {z - top:+.3f}', flush=True)
        t.go(*pts[-1], t.s.safe_z)
    print(name)


if __name__ == '__main__':
    main()
