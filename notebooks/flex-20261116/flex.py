# 2026-11-16, flex cable adjusted, bare head (no tool, no pointer): grams vs Z after a tare at Z8
# (steps, still), then a 2 mm/s descent Z8 -> Z0 polled for LIT's touch line (the false trigger).
import json, statistics as st, sys, threading, time
sys.path.insert(0, '../pen-probe-20261115')
from zlit import gc, lit, move

out = open(f'flex-{time.strftime("%Y%m%d-%H%M%S")}.jsonl', 'w')
gc('G28'); gc('G90\nG1 Z8 F600\nM400\nG1 X60 Y100 F3000\nM400')
for run in (1, 2):
    gc('LIT_ARM'); time.sleep(0.5)
    rows = []
    for z in [8 - 0.5 * i for i in range(17)] + [0.5 * i for i in range(1, 17)]:
        move(z, 600); time.sleep(0.5)
        g = st.mean(lit()['grams'] for _ in range(5))
        rows.append((z, round(g, 2))); out.write(json.dumps({'run': run, 'step': True, 'z': z, 'g': g}) + '\n')
    print(f'steps {run}:', ' '.join(f'{z:g}:{g:+.1f}' for z, g in rows), flush=True)
for run in (1, 2, 3):
    gc('LIT_ARM'); time.sleep(0.5)
    t0, first, peak, stop = time.time(), [], [], threading.Event()

    def poll():
        while not stop.is_set():
            s = lit(); peak.append(s['grams'] or 0)
            if s['touch'] and not first:
                first.append(time.time() - t0)
    th = threading.Thread(target=poll, daemon=True); th.start()
    gc('G1 Z0 F120\nM400'); stop.set(); th.join()
    zt = 8 - 2 * first[0] if first else None
    out.write(json.dumps({'run': run, 'descent': True, 'touch_s': first[0] if first else None,
                          'touch_z': zt, 'max_g': max(peak)}) + '\n')
    print(f'descent {run}: touch at ~Z{zt:.2f}' if zt else f'descent {run}: no touch', f'max {max(peak):.1f} g', flush=True)
    move(8, 600)
