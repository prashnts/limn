# Z speed sweep (2026-11-25, after run 14): does Z lose steps at faster hops? The pen (T0, holder 41)
# touches the touch strip's square A (rigid plastic, no clad give) between sets of 50 hop cycles at
# each speed; lost steps show as the touch height creeping (touches repeat ~5 um on the strip).
# Needs max_z_velocity >= the fastest speed in printer.cfg. Logs to zsweep-<time>.jsonl here.
#   .venv/bin/python notebooks/pcb-20261125/zsweep.py [speeds mm/s ...]
import json
import math
import os
import sys
import time
from dataclasses import fields
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from plot import live as lv    # noqa: E402

HERE = Path(__file__).parent
URL = os.environ.get('LIMN_MOONRAKER', 'http://10.0.1.204:7125')
A = (99.98, 160.12)            # square A's centre (plot-data/xy/strip.json)
TOP = None                     # the strip's top: found by the first touch (run 14's xy_top 4.67 is in another frame)
CYCLES, AMP = 50, 2.2          # a stroke's hop: ~1.2 + the pen's ~0.34 in the clad, up and down
SPEEDS = [float(v) for v in sys.argv[1:]] or [5.0, 7.5, 10.0, 12.5]


def main():
    got = json.loads((HERE.parents[1] / '.plot-data' / 'settings.json').read_text())['live']
    s = lv.Settings(**{k: v for k, v in got.items() if k in {f.name for f in fields(lv.Settings)}})
    log = open(HERE / f'zsweep-{time.strftime("%H%M%S")}.jsonl', 'w')
    live = lv.Live(lv.Moonraker(URL), s, log=log)
    live.ensure_homed()
    carried = (live.p.query('save_variables')['save_variables']['variables'] or {}).get('currently_docked_tool')
    if int(carried or 0) == 41:     # still on from a stopped sweep: the pen as the probe again, no pick
        live.send('LRT_PROBE_TIP TIP=pen')
        live.sense()
        live.picked, live.call, live.holder = True, 'T0', 41
    else:
        live.pick({'call': 'T0', 'holder': 41, 'tool': 'T0'})
    x, y = A
    pos = live.p.query('toolhead')['toolhead']['position']
    top = live.touch(x, y, max(pos[2], 3.0) if math.dist(pos[:2], A) < 0.5 else 8.0, dab=False)
    print(f'strip top {top:.4f}', flush=True)
    global TOP
    TOP = top
    live.go(x, y, live.gz(TOP + 2.0))

    def touches(n, label):
        rs = [live.touch(x, y, TOP + 0.6, dab=False) for _ in range(n)]
        print(f'{label:>10s}: ' + ' '.join(f'{r:.4f}' for r in rs), flush=True)
        log.write(json.dumps({'kind': 'set', 'label': label, 'rs': rs, 't': time.time()}) + '\n')
        return rs

    base = touches(5, 'baseline')
    ref = sum(base) / len(base)
    for v in SPEEDS:
        lo, hi = live.gz(TOP + 0.3), live.gz(TOP + 0.3 + AMP)
        f = v * 60
        live.p.run('G90\n' + '\n'.join(f'G1 Z{hi:.3f} F{f:.0f}\nG1 Z{lo:.3f} F{f:.0f}' for _ in range(CYCLES)) + '\nM400')
        rs = touches(3, f'{v:g} mm/s')
        print(f'{"":>10s}  drift {1000 * (sum(rs) / 3 - ref):+.1f} um', flush=True)
    touches(3, 'end')
    live.away()


if __name__ == '__main__':
    main()
