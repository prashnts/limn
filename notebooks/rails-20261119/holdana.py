# hold-<h>-dock.jsonl: the force near the dock (x > 160) vs the tare, binned by x (0.25 mm), still samples only
import json, sys
import numpy as np
for path in sys.argv[1:]:
    rows = [json.loads(l) for l in open(path)][1:]
    a = np.array([[r[0], r[1], r[2]] + [np.nan if v is None else v for v in r[3:]] for r in rows], float)
    t, g, fl, x, y, z, v = a.T
    near = (x > 160) & (v < 0.5)
    if not near.any(): continue
    # the tare: TOOL_PICK tares at lock_x - 3, so take the first still samples near the dock as zero
    first = np.flatnonzero(near)[:10]; g0 = np.median(g[first])
    print(f'\n{path.split("/")[-1]}  y {np.nanmedian(y[near]):.2f}  zero {g0:+.0f}')
    seq = np.flatnonzero(near)
    seg, out = [], []
    for i in seq:
        k = (round(x[i] * 4) / 4, round(z[i], 2))
        if not out or out[-1][0] != k:
            out.append([k, []])
        out[-1][1].append(g[i] - g0)
    print('  ' + '  '.join(f'X{k[0]:g}/Z{k[1]:g}:{np.median(v):+.0f}' for k, v in out if len(v) > 2))
