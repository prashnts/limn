# Can the refitted pointer (P1 at Z-2.98) reach the paper's low side before position_min -3?
import json, sys, time
sys.path.insert(0, '../pen-probe-20261115')
from zlit import gc
from speed import guarded
from ptr import DX

out = open(f'reach-{time.strftime("%Y%m%d-%H%M%S")}.jsonl', 'w')
for px, py in [(10, 40), (45, 40), (85, 40), (10, 100), (85, 100), (45, 155)]:
    gc(f'G90\nG1 Z8 F600\nM400\nG1 X{px - DX:.3f} Y{py} F3000\nM400\nG1 Z-1.5 F300\nM400')
    try:
        msgs, peak, _ = guarded('PROBE', limit=60)
        z = float(next(m for m in msgs if m.startswith('// probe: at')).rsplit('=', 1)[1])
    except Exception as e:
        z, peak = None, 0
    out.write(json.dumps({'x': px, 'y': py, 'z': z}) + '\n')
    print(f'pointer ({px},{py}):', f'Z{z:.3f}' if z is not None else 'NO TOUCH by Z-3', flush=True)
gc('G1 Z8 F600\nM400')
