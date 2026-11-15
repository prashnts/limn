# Find contact from high: PROBE from Z8, then from 1.0 over each result, until 3 agree in 20 um.
# A false touch (flex drift) stops high and is just a step down. python3 contact.py X Y
import statistics as st, sys
sys.path.insert(0, '../pen-probe-20261115')
from zlit import gc
from speed import guarded

X, Y = float(sys.argv[1]), float(sys.argv[2])
gc('LAZY_HOME')
gc('DOCK T=43 HOME=1')
gc(f'G90\nG1 Z8 F600\nM400\nG1 X{X} Y{Y} F4000\nM400')
zs = []
for i in range(12):
    msgs, peak, _ = guarded('PROBE PROBE_SPEED=2\nM400', limit=40)
    z = [float(m.rsplit('=', 1)[1]) for m in msgs if 'probe: at' in m]
    if not z:
        print('no touch:', msgs[-3:]); break
    zs.append(z[0])
    print(f'{i}: {z[0]:.4f} peak {peak:.1f} g', flush=True)
    gc(f'G1 Z{min(z[0] + 1.0, 8):.3f} F300\nM400')
    if len(zs) >= 3 and max(zs[-3:]) - min(zs[-3:]) < 0.02:
        print('contact', round(st.median(zs[-3:]), 4)); break
gc('G1 Z8 F600\nM400')
