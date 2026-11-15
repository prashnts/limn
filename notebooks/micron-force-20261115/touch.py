# Micron 005 (holder 43): where does it touch? DOCK, over the paper high, PROBE x3 (40 g e-stop).
import re, sys
sys.path.insert(0, '../pen-probe-20261115')
from zlit import gc
from speed import guarded

X, Y = float(sys.argv[1]), float(sys.argv[2])
gc('DOCK T=43 HOME=1')
gc(f'G90\nG1 Z8 F600\nM400\nG1 X{X} Y{Y} F4000\nM400')
for i in range(3):
    msgs, peak, dt = guarded('PROBE PROBE_SPEED=2\nM400', limit=40)
    z = [m for m in msgs if 'probe: at' in m or 'rror' in m or 'No trigger' in m]
    print(i, z, f'peak {peak:.1f} g', flush=True)
    gc('G91\nG1 Z1.5 F300\nG90\nM400')
gc('G1 Z8 F600\nM400')
