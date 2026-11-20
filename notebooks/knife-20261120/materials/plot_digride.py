# Plots for digride.py runs (raw LIT logs, 600/s): each dig's force against its press, each ride's force
# along the cut (raw + a 20 ms mean), from the run's json + its raw log.
# env -u VIRTUAL_ENV uv run --no-project --with matplotlib --with numpy python plot_digride.py RUN.json OUT.png
import json
import sys
from pathlib import Path

import matplotlib
import numpy as np

matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402

D = 0.5


def main(run, out):
    run = Path(run)
    res = json.load(open(run))
    head, *rows = [json.loads(l) for l in open(run.parent / 'lit' / f'{run.stem}.jsonl')]
    a = np.array([r for r in rows if r[3] is not None and len(r) == 8], float).T
    t, g, fl, x, y, z, v, n = a
    fig, ax = plt.subplots(1, 2, figsize=(15, 5.5))
    for c, cut in zip(plt.cm.tab10.colors, res):
        A, B = np.array(cut['a']), np.array(cut['b'])
        u = (B - A) / np.linalg.norm(B - A)
        s = (np.column_stack([x, y]) - (A + D * u)) @ u
        off = np.abs((np.column_stack([x, y]) - A) @ np.array([-u[1], u[0]]))
        tch = next(e for e in cut['events'] if e['kind'] == 'touches')
        press = np.interp(s, tch['s'], tch['z']) - z
        on = (off < 0.05) & (s > -cut['p']['lead'] - 0.01) & (s < np.linalg.norm(B - A) + 0.6) & (press > -0.2)
        moving = on & (v > 0.3)
        lab = f"{cut['a'][0]:g},{cut['a'][1]:g} -> {cut['b'][1]:g} dig {cut['p']['dig_g']:g} g"
        dg = moving & (s < 0.05)
        ax[0].plot(press[dg], g[dg], '.', ms=2, color=c, label=lab)
        rd = moving & (s >= 0.05)
        k = np.argsort(t[rd])
        ax[1].plot(s[rd][k], g[rd][k], '-', lw=0.4, color=c, alpha=0.35)
        mean = np.convolve(g[rd][k], np.ones(12) / 12, mode='same')
        ax[1].plot(s[rd][k], mean, '-', lw=1.3, color=c, label=lab + f", ride {press[rd].mean():.2f}")
    ax[0].set(xlabel='press under the touched surface (mm)', ylabel='grams (raw, 600/s)', title='Digs (1 mm/s ramp-in over the lead)')
    ax[1].set(xlabel='mm along the cut', ylabel='grams', title='Rides (2 mm/s): raw and 20 ms mean')
    for q in ax:
        q.grid(alpha=.3)
        q.legend(fontsize=7)
    plt.tight_layout()
    plt.savefig(out, dpi=85)


if __name__ == '__main__':
    main(*sys.argv[1:3])
