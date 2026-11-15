# FSR reading vs the head cell's grams: T45 on an FSR cell, PROBE for contact, then 20 um steps to 60 g.
import json, re, statistics as st, sys, time, urllib.request
sys.path.insert(0, str(__import__('pathlib').Path(__file__).parent))
from zlit import gc, lit, move, OUT, MOON
from speed import guarded, console_since

CELLS = [(1, 6), (2, 5), (1, 4)]
STAMP = time.strftime('%Y%m%d-%H%M%S')
out = open(f'{OUT}/fsrforce-{STAMP}.jsonl', 'w')


def center(r, c):
    return 111.0 + (r + 0.5) * 2.5, 59.6 - (c + 0.5) * 2.5


def grams(n=5):
    return st.mean([lit()['grams'] for _ in range(n) if not time.sleep(0.06)])


def fsr_cells():
    t0 = time.time()
    gc('LRT_FSR_MATRIX SECONDS=0.4')
    line = next((m for m in console_since(t0 - 0.2) if 'hop 1 cells:' in m), '')
    return {(int(a), int(b)): int(v) for a, b, v in re.findall(r'\((\d), (\d)\)=(\d+)', line)}


if '--carried' not in sys.argv:
    gc('G28')
    gc('TOOL_PICK T=45')
gc('G90\nG1 X60 F3000\nM400\nG1 Z6 F600\nM400')
try:
    for r, c in CELLS:
        x, y = center(r, c)
        gc(f'G1 X{x:.2f} Y{y:.2f} F3000\nM400')
        msgs, peak, _ = guarded('PROBE')
        zc = float(next(m for m in msgs if m.startswith('// probe: at')).rsplit('=', 1)[1])
        print(f'cell ({r},{c}) at {x:.2f},{y:.2f}: contact z {zc:.3f} (peak {peak:.1f} g)', flush=True)
        move(zc + 0.3); time.sleep(0.4); gc('LIT_TARE'); base = fsr_cells().get((r, c), 0)
        z = zc + 0.1
        while z > zc - 1.0:
            z = round(z - 0.02, 3)
            move(z, 30); time.sleep(0.3)
            g = grams(); cells = fsr_cells()
            top = max(cells, key=cells.get) if cells else None
            row = {'cell': [r, c], 'z': z, 'dz': round(z - zc, 3), 'g': round(g, 2), 'fsr': cells.get((r, c), 0),
                   'base': base, 'top': list(top) if top else None, 'cells': {f'{a},{b}': v for (a, b), v in cells.items()}}
            out.write(json.dumps(row) + '\n'); out.flush()
            print(f'  dz {z - zc:+.2f}  {g:6.1f} g  fsr {row["fsr"]:4d}  top {top}', flush=True)
            if g > 60:
                break
        move(zc + 2)
finally:
    gc('G1 Z7 F600\nM400')
    gc('G1 X60 F3000\nM400')
gc('TOOL_RETURN T=45')
print('DONE', flush=True)
