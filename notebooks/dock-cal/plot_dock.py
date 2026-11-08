# Force against X for one DOCK and one UNDOCK (LIT_LOG files: [t, g, flags, x, y, z, v]).
# uv run --with matplotlib python plot_dock.py data/dock-45-ext-1.jsonl data/undock-45-ext-1.jsonl out.png
import json
import sys

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

IN, OUT = '#2a78d6', '#eb6834'       # categorical slots 1 and 2
INK, MUTED, GRID = '#0b0b0b', '#52514e', '#e4e3df'


def load(path):
    rows = [json.loads(line) for line in open(path)][1:]
    rows = [r for r in rows if r[3] is not None]
    # at the dock only, until homing (its moves report positions far out)
    end = next((i for i, r in enumerate(rows) if r[3] > 180 or r[3] < -1), len(rows))
    return [r for r in rows[:end] if r[3] > 120]


def split(rows):
    '''In: up to the deepest X (the locks happen there); out: after it.'''
    deepest = max(range(len(rows)), key=lambda i: rows[i][3])
    last = max(i for i in range(len(rows)) if rows[i][3] >= rows[deepest][3] - 0.01)
    return rows[:last + 1], rows[last + 1:]


def panel(ax, rows, title, notes):
    i, o = split(rows)
    ax.plot([r[3] for r in i], [r[1] for r in i], color=IN, lw=2, label='going in, locks')
    ax.plot([r[3] for r in o], [r[1] for r in o], color=OUT, lw=2, label='coming out')
    for x, y, text in notes:
        ax.annotate(text, (x, y), xytext=(8, 0), textcoords='offset points', ha='left', va='center',
                    fontsize=8.5, color=INK)
    ax.set_title(title, loc='left', fontsize=11, color=INK)
    ax.axhline(0, color=MUTED, lw=0.8)
    ax.grid(axis='y', color=GRID, lw=0.8)
    ax.set_ylabel('force, g (+ = nose pushed up)', fontsize=9, color=MUTED)
    for s in ('top', 'right'):
        ax.spines[s].set_visible(False)
    ax.tick_params(colors=MUTED, labelsize=8.5)
    ax.legend(frameon=False, fontsize=8.5, loc='lower left')
    ax.set_xlim(120, 190)


dock, undock, out = load(sys.argv[1]), load(sys.argv[2]), sys.argv[3]
fig, (a, b) = plt.subplots(2, 1, figsize=(8, 6.4), sharex=True, facecolor='#fcfcfb')
for ax in (a, b):
    ax.set_facecolor('#fcfcfb')
peak = min(dock, key=lambda r: r[1])
panel(a, dock, 'DOCK T=45: clean in, the grab at the lock X, the tool carried out (~-20 g)',
      [(peak[3], peak[1], f'lock 1 + push, {peak[1]:.0f} g')])
ride = max(undock, key=lambda r: r[1])
panel(b, undock, 'UNDOCK: the carried tool rides the holder lip, the switch at X175',
      [(ride[3], ride[1], f'lip ride {ride[1]:+.0f} g')])
b.set_xlabel('X, mm (the holder at 125 + dx)', fontsize=9, color=MUTED)
fig.tight_layout()
fig.savefig(out, dpi=130)
