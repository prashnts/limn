# Static vs moving force at one spot (Micron 005, holder 43): contact from 4 touches (median of the
# last 3), then per press: hold, read; draw 10 mm along +X at 2000 mm/min, read. e-stop at LIMIT (argv 3, 40 g)
# on the press and the move, stops pressing past 0.8 x LIMIT. python3 statdyn.py X Y [LIMIT]
import json, statistics as st, sys, threading, time, urllib.request
sys.path.insert(0, '../pen-probe-20261115')
from zlit import gc, lit, MOON
from speed import guarded

X, Y = float(sys.argv[1]), float(sys.argv[2])
PRESSES = [0, 0.03, 0.06, 0.09, 0.12, 0.15]
LIMIT = float(sys.argv[3]) if len(sys.argv) > 3 else 40
stamp = time.strftime('%Y%m%d-%H%M%S')
gc('DOCK T=43 HOME=1')
gc(f'G90\nG1 Z8 F600\nM400\nG1 X{X} Y{Y} F4000\nM400\nG1 Z2 F300\nM400')
zs = []
for i in range(4):
    msgs, peak, _ = guarded('PROBE PROBE_SPEED=2\nM400', limit=40)
    zs += [float(m.rsplit('=', 1)[1]) for m in msgs if 'probe: at' in m]
    gc('G91\nG1 Z0.5 F300\nG90\nM400')
c = st.median(zs[1:])
print('touches', zs, 'contact', round(c, 4), flush=True)
gc('LIT_TARE')            # zero with the pen 0.5 over the paper, standing
gc(f'LIT_LOG START=1 NAME=statdyn-{stamp}')
res = []
try:
    for k, p in enumerate(PRESSES):
        y = Y + 3 * k
        gc(f'G1 Z{c + 0.5:.4f} F300\nG1 X{X} Y{y} F3000\nM400')
        guarded(f'G1 Z{c - p:.4f} F120\nM400', limit=LIMIT)     # the press itself watched too (2026-11-15: 61 g)
        time.sleep(1.0)
        s = [lit()['grams'] for _ in range(10)]
        hold = st.median(s)
        if hold > LIMIT * 0.8:
            print(f'press {p:.2f}: hold {hold:.1f} g, near the limit: stop', flush=True)
            break
        msgs, peak, _ = guarded(f'G1 X{X + 10} F2000\nM400', limit=LIMIT)
        time.sleep(0.5)
        after = st.median([lit()['grams'] for _ in range(6)])
        res.append({'press': p, 'z': c - p, 'hold': hold, 'peak_move': peak, 'after_move': after, 'y': y})
        print(f'press {p:.2f}: hold {hold:5.1f} g  moving peak {peak:5.1f}  stopped after {after:5.1f}', flush=True)
        gc(f'G1 Z{c + 0.5:.4f} F300\nM400')
finally:
    gc('G1 Z8 F600\nM400\nLIT_LOG START=0')
    json.dump({'contact': c, 'touches': zs, 'rows': res}, open(f'statdyn-{stamp}.json', 'w'), indent=1)
