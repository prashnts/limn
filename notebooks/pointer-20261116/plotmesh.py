# Pointer mesh vs the 11-15 pen mesh (T45): heights, and the shape difference (means removed)
import json, sys
import numpy as np
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
from scipy.interpolate import RegularGridInterpolator

rows = [json.loads(l) for l in open(sys.argv[1])]
xs, ys = sorted({r['x'] for r in rows}), sorted({r['y'] for r in rows})
Z = np.array([[next((r['z'] if r['z'] is not None else np.nan) for r in rows if r['x'] == x and r['y'] == y) for x in xs] for y in ys])
pen = json.load(open('../pen_paper-20261115.json')); m = pen['mesh_params']
P = np.array(pen['points'])
f = RegularGridInterpolator((np.linspace(m['min_y'], m['max_y'], m['y_count']),
                             np.linspace(m['min_x'], m['max_x'], m['x_count'])), P, bounds_error=False, fill_value=None)
Pp = np.array([[f((min(y, 155), min(x, 87.98))) for x in xs] for y in ys])
D = (Z - np.nanmean(Z)) - (Pp - Pp.mean())
fig, ax = plt.subplots(1, 2, figsize=(10, 6))
for a, data, title, cmap in ((ax[0], Z, f'pointer contact Z (range {np.nanmax(Z) - np.nanmin(Z):.2f})', 'viridis'),
                             (ax[1], D, f'pointer − pen 11-15, shape (rms {np.sqrt(np.nanmean(D**2))*1000:.0f} µm)', 'RdBu_r')):
    im = a.imshow(data, origin='lower', extent=(xs[0], xs[-1], ys[0], ys[-1]), aspect='auto', cmap=cmap,
                  **({'vmin': -np.nanmax(abs(D)), 'vmax': np.nanmax(abs(D))} if cmap == 'RdBu_r' else {}))
    for j, y in enumerate(ys):
        for i, x in enumerate(xs):
            a.text(x, y, f'{data[j, i]:+.2f}', ha='center', va='center', fontsize=7)
    a.set_title(title, fontsize=9); a.set_xlabel('paper X'); a.set_ylabel('Y'); fig.colorbar(im, ax=a)
fig.tight_layout(); fig.savefig(sys.argv[2], dpi=110)
print('range', np.nanmax(Z) - np.nanmin(Z).round(3), 'min', np.nanmin(Z).round(3), 'max', np.nanmax(Z).round(3), 'shape rms', np.sqrt(np.nanmean(D**2)).round(3), 'max', np.nanmax(abs(D)).round(3))
