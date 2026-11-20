# Plots for force.py's runs: indentation curves (load/unload) and ramp traces (100 Hz LIT log).
# env -u VIRTUAL_ENV uv run --no-project --with matplotlib --with numpy python plot_survey.py INDENT.json RAMP.json OUT.png
import json
import sys
from pathlib import Path

import matplotlib
import numpy as np

matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).parent / 'run-force'


def lit(name):
    rows = [json.loads(l) for l in open(HERE / 'lit' / f'{name}.jsonl')]
    return np.array([x for x in rows[1:] if isinstance(x, list) and x[3] is not None], float).T


def main(indent, ramp, out):
    fig, ax = plt.subplots(1, 2, figsize=(14, 5.5))
    for s, c in zip(json.load(open(indent)), ['#222', '#1f77b4', '#d62728', '#ff7f0e']):
        L, U = np.array(s['load'], float), np.array(s['unload'], float)
        lab = f"{s['what']} X{s['x']:g} Y{s['y']:g}"
        ax[0].plot(L[:, 0], L[:, 1], '-', color=c, label=lab + ' load')
        if len(U):
            ax[0].plot(U[:, 0], U[:, 1], ':', color=c, label=lab + ' unload')
    ax[0].set(xlabel='press past the touch (mm)', ylabel='grams (LIT, 0.25 s mean)', title='Pressed straight down, 0.025 steps')
    ax[0].grid(alpha=.3)
    ax[0].legend(fontsize=7)
    t, g, fl, x, y, z, v = lit(Path(ramp).stem)
    R = json.load(open(ramp))
    for rr, c in zip(R, ['#d62728', '#2ca02c', '#9467bd']):
        A, B = np.array(rr['a']), np.array(rr['b'])
        u = (B - A) / np.linalg.norm(B - A)
        s = (np.column_stack([x, y]) - (A + 0.5 * u)) @ u
        off = np.abs((np.column_stack([x, y]) - A) @ np.array([-u[1], u[0]]))
        k = (off < 0.05) & (s > 2.5) & (s < 17.5) & (np.abs(v - rr['feed'] / 60) < 0.3)
        ax[1].plot(s[k], g[k], '.', ms=1.5, color=c, label=rr['name'])
    p = R[0]['p_max']
    sp = np.linspace(0, 20, 200)
    ax2 = ax[1].twinx()
    ax2.plot(sp, [0.02 if q <= 3 else 0.02 + (p - 0.02) * min(1, (q - 3) / 14) for q in sp], '--', color='gray')
    ax2.set_ylabel('press (mm, dashed)')
    ax[1].set(xlabel='mm along the cut', ylabel='grams (100 Hz)', title=f'Copper: ramp cuts, press 0.02 -> {p:g}')
    ax[1].grid(alpha=.3)
    ax[1].legend(fontsize=8)
    plt.tight_layout()
    plt.savefig(out, dpi=90)


if __name__ == '__main__':
    main(*sys.argv[1:4])
