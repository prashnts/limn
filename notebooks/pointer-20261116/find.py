# Pointer contact from high, safely: PROBE (stops at ~5 g) until two touches agree; prints lift over T45
import sys
sys.path.insert(0, '../pen-probe-20261115')
from zlit import gc
from speed import guarded
from ptr import DX

PX, PY, PEN = 60, 100, -0.16      # P1; T45 Stabilo touched there at -0.16
gc(f'G90\nG1 Z8 F600\nM400\nG1 X{PX - DX:.3f} Y{PY} F3000\nM400')
zs = []
for i in range(6):
    msgs, peak, _ = guarded('PROBE', limit=60)
    z = float(next(m for m in msgs if m.startswith('// probe: at')).rsplit('=', 1)[1])
    zs.append(z); print(f'touch {i}: Z{z:.3f} peak {peak:.1f} g', flush=True)
    if len(zs) > 1 and abs(zs[-1] - zs[-2]) < 0.02:
        break
    gc(f'G1 Z{z + 0.5:.3f} F300\nM400')
print(f'pointer contact Z{zs[-1]:.3f} -> {PEN - zs[-1]:+.2f} mm above the Stabilo tip')
gc('G1 Z8 F600\nM400')
