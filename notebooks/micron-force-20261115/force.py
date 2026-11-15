# Grams while drawing, per press, from a ladder's LIT_LOG (rows t g flags x y z v): on its lines,
# 2 mm in from their ends, at the drawing feed. python3 force.py log.jsonl X0 Y0 [compact]
import json, sys
import numpy as np
from ladder import PRESSES, layout

rows = np.array([r for r in map(json.loads, open(sys.argv[1])) if isinstance(r, list)], float)
g, x, y, z, v = rows[:, 1], rows[:, 3], rows[:, 4], rows[:, 5], rows[:, 6]
segs = layout(float(sys.argv[2]), float(sys.argv[3]), len(sys.argv) > 4)
draw = (v > 25) & (v < 40) & (z < 1.5)
out = {}
for p in PRESSES:
    r = {}
    for kind in ('x', 'y'):
        m = np.zeros(len(g), bool)
        for q, k, a, b, c, d in segs:
            if q != p or k != kind:
                continue
            if kind == 'x':
                m |= (np.abs(y - b) < 0.05) & (x > min(a, c) + 2) & (x < max(a, c) - 2)
            else:
                m |= (np.abs(x - a) < 0.05) & (y > min(b, d) + 2) & (y < max(b, d) - 2)
        s = g[m & draw]
        r[kind] = dict(n=int(s.size), med=float(np.median(s)), p5=float(np.percentile(s, 5)),
                       p95=float(np.percentile(s, 95))) if s.size else None
    out[p] = r
    print(f'press {p:.2f}: ' + ' | '.join(f'along {k} n {d["n"]:4d} median {d["med"]:5.1f} g ({d["p5"]:5.1f}-{d["p95"]:5.1f})'
                                           for k, d in r.items() if d), flush=True)
json.dump(out, open(sys.argv[1].replace('.jsonl', '-summary.json'), 'w'), indent=1)
