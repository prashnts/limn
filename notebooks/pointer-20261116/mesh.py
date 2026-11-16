# Pointer mesh of the paper (deployed offsets are 0: head = pointer target - DX). 4 touches a
# point, median of the last 3 (the first after travel lands high); travel 1.5 over the last contact.
import json, statistics as st, sys, time
sys.path.insert(0, '../pen-probe-20261115')
from zlit import gc
from speed import guarded
from ptr import DX

XS = [5 + i * 17 for i in range(6)]          # 5..90
YS = [35 + i * 120 / 7 for i in range(8)]    # 35..155
name = f'mesh-{time.strftime("%Y%m%d-%H%M%S")}'
out = open(f'{name}.jsonl', 'w')
gc(f'G90\nG1 Z8 F600\nM400\nG1 X{XS[0] - DX:.3f} Y{YS[0]:.3f} F3000\nM400\nG1 Z-0.5 F300\nM400')
last, t0 = -2.0, time.time()
for j, y in enumerate(YS):
    for x in (XS if j % 2 == 0 else XS[::-1]):
        gc(f'G1 Z{last + 1.5:.3f} F600\nM400\nG1 X{x - DX:.3f} Y{y:.3f} F3000\nM400')
        try:
            msgs, peak, _ = guarded('PROBE_ACCURACY SAMPLES=4', limit=60)
        except Exception as e:      # no trigger by position_min: out of reach
            out.write(json.dumps({'x': x, 'y': round(y, 2), 'z': None}) + '\n'); out.flush()
            print(f'({x:3d},{y:6.1f}) out of reach (Z-3)', flush=True)
            last = -2.0
            continue
        zs = [float(m.rsplit('=', 1)[1]) for m in msgs if m.startswith('// probe: at')]
        z = st.median(zs[1:])
        last = z
        out.write(json.dumps({'x': x, 'y': round(y, 2), 'z': round(z, 4), 'zs': zs, 'peak': round(peak, 1)}) + '\n'); out.flush()
        print(f'({x:3d},{y:6.1f}) {z:+.3f}  first {zs[0] - z:+.3f}  spread {max(zs[1:]) - min(zs[1:]):.3f}  {peak:.1f} g', flush=True)
gc('G1 Z8 F600\nM400')
print(f'{name}: {time.time() - t0:.0f} s')
