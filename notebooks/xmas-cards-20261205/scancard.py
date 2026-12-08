# Christmas cards 2026-12-08: the whole card seen by the tool camera, one picture: a grid of rectified shots (peek.py's,
# 16 px/mm, the clean middle of each) pasted at their card mm. Empty head, Z8 (moves the printer).
# PYTHONPATH=. .venv/bin/python notebooks/xmas-cards-20261205/scancard.py [out.png] [--step 14] [--ppm 8]
import io
import sys
import time
from pathlib import Path

import numpy as np
import requests
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cards  # noqa: E402
import register  # noqa: E402
from peek import gcode  # noqa: E402
from plot import sheet_bed as B  # noqa: E402


def main():
    args = sys.argv[1:]
    out = Path(next((a for a in args if a.endswith('.png')), cards.OUT / 'scan' / f"card-{time.strftime('%Y%m%d-%H%M%S')}.png"))
    step = float(args[args.index('--step') + 1]) if '--step' in args else 14.0
    ppm = float(args[args.index('--ppm') + 1]) if '--ppm' in args else 8.0
    st = register.latest()
    (a, b, c), (d, e, f) = st['fit']['matrix']
    off = np.array(requests.get(f'{register.TOOLCAM}/api/toolcam/lens', timeout=10).json()['offset'])
    q = requests.get(f'{register.MOONRAKER}/printer/objects/query', params={'save_variables': 'variables'}, timeout=5)
    if int(q.json()['result']['status']['save_variables']['variables'].get('currently_docked_tool') or 0):
        raise SystemExit('a tool is carried: scan with the empty head')
    W, H = 100.0, 140.0                                         # the card trim, card mm
    us = np.arange(step / 2, W + step / 2 - 0.01, step)
    vs = np.arange(step / 2, H + step / 2 - 0.01, step)
    big = Image.new('RGB', (int(W * ppm), int(H * ppm)), 'white')
    half = int(round(step * B.PPM / 2)) + 4                     # the shot's middle, a little over a step
    gcode(f'LAZY_HOME\nG90\nG1 Z{B.TRAVEL_Z:.1f} F600\nM400')
    t0 = time.monotonic()
    for i, v in enumerate(vs):
        for u in (us if i % 2 == 0 else us[::-1]):
            x0, y0 = cards.a5.TRIM[0] + u, cards.a5.TRIM[1] + v
            x, y = a * x0 + b * y0 + c, d * x0 + e * y0 + f
            hx, hy = x - off[0], y - off[1]
            gcode(f'G1 X{hx - B.APPROACH:.3f} Y{hy - B.APPROACH:.3f} F4000\nG1 X{hx:.3f} Y{hy:.3f} F1200\nM400\nG4 P300')
            r = requests.get(f'{register.TOOLCAM}/api/toolcam/rectified.jpg', params=dict(ppm=B.PPM, view='color', fresh=1),
                             timeout=120)
            r.raise_for_status()
            im = Image.open(io.BytesIO(r.content)).convert('RGB')
            cx, cy = im.width // 2, im.height // 2
            tile = im.crop((cx - half, cy - half, cx + half, cy + half))
            n = int(round(2 * half * ppm / B.PPM))
            tile = tile.resize((n, n), Image.LANCZOS)
            big.paste(tile, (int(round(u * ppm - n / 2)), int(round((H - v) * ppm - n / 2))))
    gcode(f'G1 Y{max(60.0, hy):.2f} F4000')                     # out of the way
    out.parent.mkdir(parents=True, exist_ok=True)
    big.save(out)
    print(f'{len(us) * len(vs)} shots, {time.monotonic() - t0:.0f} s -> {out}')


if __name__ == '__main__':
    main()
