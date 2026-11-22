# a LIT_LOG jsonl -> force along the path: binned by y on moves (v>1), rails (flag 0x40) where
import json, sys
import numpy as np
for path in sys.argv[1:]:
    rows = [json.loads(l) for l in open(path)][1:]
    a = np.array([[r[0], r[1], r[2]] + [np.nan if v is None else v for v in r[3:]] for r in rows], float)
    t, g, fl, x, y, z, v = a.T
    rail = (fl.astype(int) & 0x40) > 0
    mv = (v > 1) & ~rail
    still = (v < 0.1) & ~rail & ~np.isnan(v)
    print(f'{path.split("/")[-1]}: {len(a)} samples, rail samples {rail.sum()}, still g med {np.median(g[still]):+.1f} sd {g[still].std():.2f}')
    if rail.any():
        r = np.flatnonzero(np.diff(np.r_[0, rail.astype(int)]) == 1)
        print('  rail onsets at', [(round(x[i]), round(y[i])) for i in r[:12]])
    for lo in range(0, 180, 20):
        m = mv & (y >= lo) & (y < lo + 20)
        if m.sum() > 5:
            print(f'  y {lo:3d}-{lo+20:3d}: n {m.sum():4d} g {np.median(g[m]):+6.1f}  [{np.percentile(g[m],5):+6.1f} .. {np.percentile(g[m],95):+6.1f}]')
