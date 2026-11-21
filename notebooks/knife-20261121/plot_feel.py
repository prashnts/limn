# Force against depth for feel.py's ramps: LIT's raw samples (toolhead xyz) along each ramp, depth = the
# touched surface (interpolated) - z at the tip (d behind the axis), 20 ms means. -> PNG
# uv run --no-project --with matplotlib --with numpy python plot_feel.py run-feel/feel-ramps-X.json OUT.png
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

COL = {30: '#2a78d6', 60: '#eb6834', 240: '#1baf7a', 600: '#eda100'}
D = 0.5


def curves(run, lit):
    head, *rows = lit
    a = np.array([r for r in rows if r[1] is not None and r[5] is not None], float)   # t g flags x y z v n
    out = []
    for r in run:
        x, y0, y1 = r['x'], r['y0'], r['y1']
        u = np.sign(y1 - y0)
        ys, zs = np.array([t[0] for t in r['touches']]), np.array([t[1] for t in r['touches']])
        o = np.argsort(ys)
        t0 = r['t0'] - head['started'] + head['monotonic']       # the guarded move: from its request to its end
        m = (a[:, 0] >= t0) & (a[:, 0] <= r['guard']['at']) & (np.abs(a[:, 3] - x) < 0.02) \
            & ((a[:, 4] - u * D - y0) * u >= -0.01)
        s = a[m]
        tip = s[:, 4] - u * D
        depth = np.interp(tip, ys[o], zs[o]) - s[:, 5]
        k = max(1, int(0.02 * 600))
        n = len(s) // k * k
        out.append((r['zone'], r['feed'], depth[:n].reshape(-1, k).mean(1), s[:n, 1].reshape(-1, k).mean(1)))
    return out


def main():
    run = json.loads(Path(sys.argv[1]).read_text())
    lit = [json.loads(l) for l in (Path(sys.argv[1]).parent / 'lit' / (Path(sys.argv[1]).stem + '.jsonl')).open()]
    cs = curves(run, lit)
    zones = list(dict.fromkeys(c[0] for c in cs))
    fig, axs = plt.subplots(1, len(zones), figsize=(3.2 * len(zones), 3.4), sharey=True)
    for ax, z in zip(axs, zones):
        for zone, f, d, g in cs:
            if zone == z:
                ax.plot(d, g, color=COL.get(f, '#888'), lw=1.5, label=f'F{f}')
        ax.set_title(z, fontsize=10, loc='left')
        ax.set_xlabel('depth under the touch (mm)', fontsize=8)
        ax.grid(alpha=0.25, lw=0.5)
        ax.set_xlim(-0.05, 0.75)
        for sp in ('top', 'right'):
            ax.spines[sp].set_visible(False)
        ax.tick_params(labelsize=8)
        ax.legend(fontsize=7, frameon=False, loc='upper left')
    axs[0].set_ylabel('force on the blade (g, 20 ms mean)', fontsize=8)
    fig.suptitle('Ramp cuts 0 → 0.7 mm: force against depth, by feed (mm/min)', fontsize=10, x=0.01, ha='left')
    fig.tight_layout()
    fig.savefig(sys.argv[2], dpi=130)


if __name__ == '__main__':
    main()
