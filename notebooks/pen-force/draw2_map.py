# The force where the pen was down, painted on the sheet (machine X/Y), one colour scale.
# uv run --with matplotlib python draw2_map.py <log.jsonl> <draw2-*.json> <out.png>
import json
import sys

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap

rows = [json.loads(l) for l in open(sys.argv[1])][1:]
rows = [r for r in rows if r[3] is not None]
run = json.load(open(sys.argv[2]))
p = run['plane']
zp = lambda x, y: p['a'] + p['b'] * x + p['c'] * y
up = sorted(r[1] for r in rows if r[5] - zp(r[3], r[4]) > 0.6)
hover = up[len(up) // 2]
down = [r for r in rows if r[5] - zp(r[3], r[4]) < -0.05]
blue = LinearSegmentedColormap.from_list('blue', ['#cde2fb', '#5598e7', '#1c5cab', '#0d366b'])

fig, ax = plt.subplots(figsize=(6, 7), facecolor='#fcfcfb')
ax.set_facecolor('#fcfcfb')
sc = ax.scatter([r[3] for r in down], [r[4] for r in down], c=[r[1] - hover for r in down],
                cmap=blue, vmin=0, vmax=70, s=10, linewidths=0)
for (x, y, z) in run['plane']['pts']:
    ax.plot(x, y, marker='+', color='#52514e', ms=8)
    ax.annotate(f'contact z {z:.2f}', (x, y), xytext=(4, -10), textcoords='offset points', fontsize=7.5,
                color='#52514e')
for press, y in zip((0.1, 0.2, 0.3), (108, 122, 136)):
    ax.annotate(f'press {press}', (12.5, y), ha='right', va='center', fontsize=8.5, color='#0b0b0b')
cb = fig.colorbar(sc, ax=ax, shrink=0.7)
cb.set_label('force over the hover, g', fontsize=9, color='#52514e')
ax.set_xlim(2, 56)
ax.set_ylim(150, 103)               # Y down the page, as the sheet lies
ax.set_aspect('equal')
ax.set_xlabel('X, mm', fontsize=9, color='#52514e')
ax.set_ylabel('Y, mm', fontsize=9, color='#52514e')
ax.set_title('Tool 45 Stabilo, 20 mm/s: force where the pen was down', loc='left', fontsize=10.5)
for s in ('top', 'right'):
    ax.spines[s].set_visible(False)
fig.tight_layout()
fig.savefig(sys.argv[3], dpi=130)
