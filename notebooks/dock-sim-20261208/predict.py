# Dock sim live test 2026-12-08: the sim's predictions, written before each run (Closing v1 amendment c).
# Today's holder numbers enter as the sim's frame: its flows work from the mate (the switch 2.2 before it), so a
# run on the machine at today's mate is the sim's run at its saved mate. -> sheet.json, one entry per case:
# the prediction now; the bench fills the measured values next to it after the run.
#
# uv run --project sim python notebooks/dock-sim-20261208/predict.py <holder> [flow ...]   (from the repo root)
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / 'sim'))
from dock.atlas import Case, run_cases  # noqa: E402
from dock.atlas2 import HOLDER_TRUTH  # noqa: E402

SHEET = HERE / 'sheet.json'
ZC = {41: 8.45, 42: 9.45}       # today's carried Z (41 saved; 42 kfree)
FLOWS = {'open_near_switch': ('open_near', (('before', 14.0), ('into', 'switch'))),
         'open_near_mate': ('open_near', (('before', 14.0), ('into', 'mate'))),
         'open_near_nodrop': ('open_near', (('before', 14.0), ('into', 'switch'), ('drop_z', False))),
         'force_led_70': ('force_led', (('g', -70.0),)),
         'old_macro': ('old_macro', ())}
KEEP = ('verdict', 'max_tilt_deg', 'opened', 'open_gap_mm', 'fallen_at_open', 'switch', 'in_g', 'stayed', 'out_g', 'peak_g',
        'unlock_x_past_switch', 'unlock_g', 'slips')


def cases(holder, names):
    t = HOLDER_TRUTH[holder]
    out = []
    for name in names:
        flow, args = FLOWS[name]
        for dzc in (0.0, -0.35, 0.5):
            out.append(Case(flow=flow, act='return', holder=holder, dx=t['dx'], dz=t['dz'],
                            zc=ZC[holder] + dzc,
                            card=t['card'], args=args, tag=f'{name} zc{dzc:+.2f}'))
    return out


def main(holder, names):
    rows = run_cases(cases(holder, names))
    sheet = json.loads(SHEET.read_text()) if SHEET.exists() else {}
    for r in rows:
        key = f"{holder} {r['tag']}"
        pred = {k: v for k, v in {**r, **(r.get('log') or {})}.items() if k in KEEP}
        sheet.setdefault(key, {})['predicted'] = pred
        sheet[key]['predicted_at'] = time.strftime('%Y-%m-%d %H:%M:%S')
        print(key, json.dumps(pred))
    SHEET.write_text(json.dumps(sheet, indent=1))


if __name__ == '__main__':
    h = int(sys.argv[1])
    main(h, sys.argv[2:] or list(FLOWS))
