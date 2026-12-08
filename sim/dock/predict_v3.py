# v3 (fitted to the 2026-12-08 live test): the user's dock sequence on each slot, with margins.
#   return   open in free air 14 mm before the mate, in to the switch + 0.2, straight out (no Z drop)
#   pick     smooth to the wall + 0.5 at the pick Z, K_LOCK, out, K_LOCK again in free air (lock 2)
# Each slot's truth and gap from slots-20261208.json (fit_live); the flows use the machine's numbers measured
# that day (switch X, wall X, pick Z, carried Z), shifted by the margin. A pick's peak cell force past ~100 g
# means X skips on the machine (12-08: 105-115 g).
#
#   python -m dock.predict_v3      -> build/predict-v3.json, a table
import json
import sys
from multiprocessing import Pool
from pathlib import Path

from .frames import Holder
from .live import Y
from .outcome import judge
from .params import load
from .run import Sim, SimError
from .sequences import open_near, proposed

HERE = Path(__file__).resolve().parent
SLOTS = json.loads((HERE / 'slots-20261208.json').read_text())['slots']
SKIP_G = 100.0
MARGINS = {'return': [(0, 0), (-0.3, 0), (0.3, 0), (0, -0.3), (0, 0.3)],
           'pick': [(0, 0), (-0.3, 0), (0.3, 0), (0, -0.15), (0, 0.15)]}


def run(job):
    slot, act, dx, dz = job
    s = SLOTS[str(slot)]
    m = s['machine']
    card = {'dock__magnet_gap_mm': s['gap_mm']}
    if s['pitch_deg']:
        card['errors__holder_pitch_deg'] = s['pitch_deg']
    p = load().but(**card)
    truth = Holder(slot, lock_x=s['lock_x'], y=Y[slot], z=s['z'], zc=m['carried_z'])
    try:
        if act == 'return':
            saved = Holder(slot, lock_x=m['switch_x'] + 2.2 + dx, y=Y[slot], z=m['pick_z'], zc=m['carried_z'] + dz)
            sim = Sim(params=p, holder=saved, truth=truth, start='carried')
            log = open_near(sim, 'return', before=14.0, into='switch', drop_z=False)
        else:
            # proposed() pushes 0.3 past its lock_x: lock_x = wall + 0.2 puts the push at the wall + 0.5
            saved = Holder(slot, lock_x=m['wall_x'] + 0.2 + dx, y=Y[slot], z=m['pick_z'] + dz, zc=m['carried_z'])
            sim = Sim(params=p, holder=saved, truth=truth, start='docked')
            log = proposed(sim, 'pick', lock2=True)
        v = judge(sim, act, log)
        peak = max((abs(r.grams) for r in sim.trace), default=0.0)
        return {'slot': slot, 'act': act, 'dx': dx, 'dz': dz, 'verdict': v['verdict'], 'peak_g': round(peak, 1),
                'skip': peak > SKIP_G, 'tilt': v.get('max_tilt_deg'), 'key_deg': v.get('key_deg'),
                'k_switch': v.get('k_switch'), 'log': {k: (round(float(x), 1) if isinstance(x, float) or hasattr(x, 'dtype') else x)
                                                       for k, x in (log or {}).items() if k != 'rungs'}}
    except SimError as e:
        return {'slot': slot, 'act': act, 'dx': dx, 'dz': dz, 'verdict': 'unstable', 'error': str(e)}


def main():
    jobs = [(int(s), act, dx, dz) for s in SLOTS for act, ms in MARGINS.items() for dx, dz in ms]
    with Pool(min(30, len(jobs))) as pool:
        rows = pool.map(run, jobs, chunksize=1)
    out = HERE.parent / 'build' / 'predict-v3.json'
    out.write_text(json.dumps(rows, indent=1, default=str))
    for r in rows:
        lg = r.get('log', {})
        extra = (f"in {lg.get('in_g')} out {lg.get('out_g')} stayed {lg.get('stayed')} opened {lg.get('opened')}"
                 if r['act'] == 'return' else f"locked {lg.get('locked_on_tool')} lock2 {lg.get('lock2_on_tool')}")
        print(f"{r['slot']} {r['act']:6s} dx{r['dx']:+.2f} dz{r['dz']:+.2f}: {r['verdict']:10s} peak {r.get('peak_g')} g"
              f"{' SKIP' if r.get('skip') else ''} tilt {r.get('tilt')} key {r.get('key_deg')}  {extra}")


if __name__ == '__main__':
    main()
