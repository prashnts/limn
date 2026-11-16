# After the glue (2026-11-16): fresh spot x8, P1 x6 (expect ~-1.75), then a full mesh (mesh.py)
import sys
sys.path.insert(0, '../pen-probe-20261115')
from zlit import gc
from speed import guarded
from ptr import DX

gc('G28')
for label, (px, py), n in [('fresh', (30, 130), 8), ('P1', (60, 100), 6)]:
    gc(f'G90\nG1 Z8 F600\nM400\nG1 X{px - DX:.3f} Y{py} F3000\nM400\nG1 Z-0.5 F300\nM400')
    msgs, peak, _ = guarded(f'PROBE_ACCURACY SAMPLES={n}', limit=60)
    zs = [round(float(m.rsplit('=', 1)[1]), 3) for m in msgs if m.startswith('// probe: at')]
    print(label, (px, py), zs, f'range after 2: {max(zs[2:]) - min(zs[2:]):.3f}', flush=True)
gc('G1 Z8 F600\nM400')
