# The copper ramps (force.py ramp, 2026-11-20 night) against the user's photo IMG_7722 (the +Y line peeled a
# bit): the slit's shadow width along the line, the press and the force there (100 Hz LIT log, the cut only).
# env -u VIRTUAL_ENV uv run --no-project --with matplotlib --with numpy --with opencv-python-headless python shadow.py
import json
from pathlib import Path

import cv2
import matplotlib
import numpy as np

matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).parent / 'run-force'
RAMP = HERE / 'force-ramp-205129.json'
PHOTO = Path.home() / 'limn-shot' / 'IMG_7722.JPG'
S = 2.5                 # photo px per px of the 0.4 view the positions were read on
Y45, PX_MM = 590.0, 20.5        # the -Y line's top end (Y45) in that view, px/mm along Y (its 18 mm)


def cut_samples(r):
    head, *rows = [json.loads(l) for l in open(HERE / 'lit' / f'{RAMP.stem}.jsonl')]
    a = np.array([x for x in rows if isinstance(x, list) and x[3] is not None], float).T
    mono0 = head['monotonic'] + (r['t0'] - head['started'])
    mono1 = head['monotonic'] + (r['t1'] - head['started'])
    t, g, fl, x, y, z, v = a
    A, B = np.array(r['a']), np.array(r['b'])
    u = (B - A) / np.linalg.norm(B - A)
    s = (np.column_stack([x, y]) - (A + 0.5 * u)) @ u
    k = (t > mono0) & (t < mono1) & (v > 0.5) & (s > -1) & (s < np.linalg.norm(B - A) + 0.2)
    return s[k], g[k], z[k]


def press(r, s):
    L = np.linalg.norm(np.array(r['b']) - np.array(r['a']))
    rl = L - r['lead'] - r['hold']
    return np.where(s <= r['lead'], 0.02, 0.02 + (r['p_max'] - 0.02) * np.clip((s - r['lead']) / rl, 0, 1))


def shadow():
    '''The +Y line (X107, Y45 -> 63): dark px across it per row -> (s, width mm).'''
    gray = cv2.cvtColor(cv2.imread(str(PHOTO)), cv2.COLOR_BGR2GRAY).astype(float)
    x0, x1 = int(670 * S), int(730 * S)
    out = []
    for r in range(int(580 * S), int(990 * S), 4):
        band = gray[r:r + 4, x0:x1].mean(axis=0)
        w = (band < 0.55 * np.median(band)).sum() / S / PX_MM
        out.append(((r / S - Y45) / PX_MM, w))
    return np.array(out)


def main():
    R = json.load(open(RAMP))
    fig, ax = plt.subplots(3, 1, figsize=(11, 9), sharex=True)
    sh = shadow()
    for i, r in enumerate(R):
        s, g, z = cut_samples(r)
        bins = np.arange(0, 20.01, 0.5)
        idx = np.digitize(s, bins)
        med = [np.median(g[idx == k]) if (idx == k).sum() > 3 else np.nan for k in range(1, len(bins))]
        ax[i].plot(s, g, '.', ms=1.5, color='#bbb')
        ax[i].plot(bins[:-1] + 0.25, med, '-', color='#d62728', label='grams, 0.5 mm median')
        a2 = ax[i].twinx()
        a2.plot(bins, press(r, bins), '--', color='gray', label='press')
        a2.set_ylabel('press mm (dashed)')
        if r['name'] == '+Y':
            a2.fill_between(sh[:, 0], 0, sh[:, 1] * 2, color='#1f77b4', alpha=.35, label='shadow (slit opening ×2, mm)')
            a2.legend(loc='upper left', fontsize=8)
        ax[i].set_ylabel(f"{r['name']}: grams")
        ax[i].grid(alpha=.3)
        ax[i].set_ylim(0, 22)
    ax[0].set_title('Copper ramps, 2 mm/s: force along the cut; +Y: where the peeled slit opens (IMG_7722)')
    ax[-1].set_xlabel('mm along the cut (lead 0-3, ramp, hold)')
    plt.tight_layout()
    out = Path.home() / 'limn-shot' / 'knife-20261120' / 'force-shadow.png'
    plt.savefig(out, dpi=85)
    print(out)


if __name__ == '__main__':
    main()
