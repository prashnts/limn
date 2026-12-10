'''The rack after the vacuum bed (2026-12-10: the dock was taken off and put back): the 12-08 approach
(notebooks/dock-sim-20261208 session.py: an empty head, K open, into the seated tool along X at pick Z and
around it, 0.1 mm steps, to 95 g or a skip, re-home after each pass) on each slot, from today's slot table
(_DOCK_TOOL slots, not the old dock_holders), with the same tool in every slot (41's th7, a dry Stabilo 88).
The walk may go 1 mm past the old pick X: the wall may sit further back now.

    LIMN_PI_SSH=pi@<limn pi> PYTHONPATH=. uv run python notebooks/dock-recal-20261210/calib.py <slot> [--dz 0 0.3 -0.3]
'''
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'dock-sim-20261208'))
import session  # noqa: E402  (patches bench: re-homes, skips, the IMU)
import bench    # noqa: E402

bench.RUNS = HERE / 'run'


def slot_holder(moon, tool):
    slots = moon.query('gcode_macro%20_DOCK_TOOL')['gcode_macro _DOCK_TOOL']['slots']
    s = slots.get(str(tool)) or slots.get(tool)
    return bench.Holder(tool, float(s['y']), float(s['pick_z']), float(s['carried_z']), float(s['pick_x'])), s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('slot', type=int)
    ap.add_argument('--dz', type=float, nargs='*', default=[0.0, 0.3, -0.3, 0.6, -0.6])
    ap.add_argument('--past', type=float, default=1.0, help='mm the walk may go past the old pick X')
    a = ap.parse_args()
    b = bench.Bench()
    h, s = slot_holder(b.moon, a.slot)
    print('slot', a.slot, s)
    st = b.status()
    print('status', st)
    if st['carried'] or a.slot not in st['occupied']:
        sys.exit(f'needs an empty head and the tool in {a.slot}: {st}')
    b.k_open()
    b.approach(h, a.dz, end_x=h.lock_x + a.past)     # prints each pass; run/approach-<slot>.json

if __name__ == '__main__':
    main()
