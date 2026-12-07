# Run 11 (pens by force, 2026-11-25): each ride's force on the board, to set beside the photo.
# python forces.py [live log] -> /models/outbox/pcb-run11-forces.png + a summary per pass
import json
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt     # noqa: E402
import numpy as np                  # noqa: E402

LOG = Path(sys.argv[1]) if len(sys.argv) > 1 else sorted((Path.home() / 'repo/limn/.plot-data/live').glob('live-*.jsonl'))[-1]
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else Path('/models/outbox/pcb-run11-forces.png')

rides, anchors = defaultdict(list), defaultdict(list)
for line in LOG.open():
    e = json.loads(line)
    if e['kind'] == 'ride' and e.get('g'):
        rides[e['tool']].append((np.array(e['pts']), e['g'][1], e['g'][2], e.get('redigs', 0), e.get('eases', 0)))
    elif e['kind'] == 'anchor':
        anchors[e['tool']].append((e['at'], e.get('grams'), e['tripped']))
    elif e['kind'] in ('ride_left', 'ride_stuck'):
        print(e['kind'], e['tool'], e.get('at'))

passes = list(rides)
fig, axes = plt.subplots(1, len(passes) + 1, figsize=(5 * len(passes) + 5, 9), squeeze=False)
norm = plt.Normalize(0, 60)
for ax, tool in zip(axes[0], passes):
    for pts, med, top, *_ in rides[tool]:
        ax.plot(pts[:, 1], pts[:, 0], color=plt.cm.viridis(norm(med)), lw=1.2)
    miss = [a for a, g, t in anchors[tool] if not t]
    if miss:
        ax.plot([a[1] for a in miss], [a[0] for a in miss], 'rx', ms=5)
    g = np.array([r[1] for r in rides[tool]])
    ax.set_title(f'{tool}: {len(g)} rides, g median {np.median(g):.0f} (p10 {np.percentile(g, 10):.0f}, p90 {np.percentile(g, 90):.0f})')
    ax.set_aspect('equal')
    ax.set_xlabel('Y'), ax.set_ylabel('X')
    ax.invert_yaxis()           # as the photo: low X on top
    print(f'{tool}: rides {len(g)}, g median {np.median(g):.1f}, p10 {np.percentile(g, 10):.1f}, p90 {np.percentile(g, 90):.1f}, '
          f'max {g.max():.1f}, redigs {sum(r[3] for r in rides[tool])}, eases {sum(r[4] for r in rides[tool])}, '
          f'anchors missed {sum(1 for a in anchors[tool] if not a[2])}')
ax = axes[0][-1]
for tool in passes:
    ax.hist([r[1] for r in rides[tool]], bins=30, range=(0, 70), histtype='step', label=tool)
ax.set_xlabel('ride g (median of its moves)'), ax.legend()
fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap='viridis'), ax=axes[0][:-1].tolist(), label='g', shrink=0.6)
fig.savefig(OUT, dpi=110)
print(OUT)
