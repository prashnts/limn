'''Inkjet v1 boards (2026-12-10): the clad's surface as the live plot models it (sheet.json's touches through
plot.live.Model), a map for the lab's Excalidraw: bed axes (+X right, +Y up), one-hue ramp (light = low), the
touches, the clad by the camera, the boards, coupon, rings and purge strip on top.
    PYTHONPATH=. .venv/bin/python notebooks/pcb-20261210/meshmap.py [sheet.json] -> ~/limn-shot/pcb-20261210/mesh-*.svg/png
'''
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

from plot.live import Model

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = Path.home() / 'limn-shot' / 'pcb-20261210'
RAMP = ['#cce3fd', '#b6d5f8', '#9dc8f7', '#84b9f3', '#6aabf1', '#519ced', '#338ced', '#257de0', '#2370cd',
        '#1b64be', '#1757ac', '#0f4a96', '#0e3d7e']     # dataviz sequential blue 100..700
INK, INK2, SURF = '#191919', '#666666', '#ffffff'
X0, Y0, X1, Y1 = 10.0, 18.0, 96.0, 132.0                # bed mm shown
S = 8.0                                                  # px per mm
ML, MT, MR, MB = 70, 70, 190, 60                         # margins px


def main(sheet_path):
    sheet = json.loads(Path(sheet_path).read_text())
    pts = [tuple(p[:3]) for p in sheet['pts']]
    m = Model(10.0, pts=list(pts))
    clad = json.loads((HERE / 'clad.json').read_text())
    c = clad['corners']
    poly = [c['minX minY'], c['maxX minY'], c['maxX maxY'], c['minX maxY']]
    zs = np.array([p[2] for p in pts])
    lo, hi = float(zs.min()), float(zs.max())
    W, H = int((X1 - X0) * S) + ML + MR, int((Y1 - Y0) * S) + MT + MB

    def px(x, y):
        return ML + (x - X0) * S, MT + (Y1 - y) * S

    def colour(z):
        t = min(max((z - lo) / (hi - lo), 0.0), 1.0)
        return RAMP[min(int(t * len(RAMP)), len(RAMP) - 1)]

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
           f'font-family="Inter, Helvetica, Arial, sans-serif">', f'<rect width="{W}" height="{H}" fill="{SURF}"/>']
    # the model on 1 mm cells inside the clad's inner box (it is what the plot believes, not only the touches)
    bx0, by0, bx1, by1 = clad['inner_box']
    out.append('<g shape-rendering="crispEdges">')
    for x in np.arange(bx0, bx1, 1.0):
        for y in np.arange(by0, by1, 1.0):
            z = m.predict(x + 0.5, y + 0.5)[0]
            a, b = px(x, y + 1)
            out.append(f'<rect x="{a:.1f}" y="{b:.1f}" width="{S + 0.3:.1f}" height="{S + 0.3:.1f}" fill="{colour(z)}"/>')
    out.append('</g>')
    # clad outline (camera)
    out.append('<polygon points="' + ' '.join('%.1f,%.1f' % px(*q) for q in poly)
               + f'" fill="none" stroke="{INK}" stroke-width="2"/>')
    # what is drawn: boards, coupon, purge strip, rings; keep-out
    boxes = [('driver board', (28, 29, 76, 60.8)), ('power board', (28, 65, 76, 96.8)), ('coupon', (24, 102, 48, 114)),
             ('purge', (54, 102, 74, 114))]
    for name, (a0, b0, a1, b1) in boxes:
        a, b = px(a0, b1)
        out.append(f'<rect x="{a:.1f}" y="{b:.1f}" width="{(a1 - a0) * S:.1f}" height="{(b1 - b0) * S:.1f}" fill="none" '
                   f'stroke="{INK}" stroke-width="1.5"/>')
        tx, ty = px((a0 + a1) / 2, (b0 + b1) / 2)
        out.append(f'<text x="{tx:.1f}" y="{ty + 5:.1f}" font-size="15" text-anchor="middle" fill="{INK}" '
                   f'stroke="{SURF}" stroke-width="4" paint-order="stroke">{name}</text>')
    for x, y in [(23, 31), (81, 31), (23, 118)]:
        a, b = px(x, y)
        out.append(f'<circle cx="{a:.1f}" cy="{b:.1f}" r="{1.8 * S:.1f}" fill="none" stroke="{INK}" stroke-width="1.5"/>')
    k0, l0, k1, l1 = clad['keep_out']['hand marks (user test strokes)']
    a, b = px(k0, l1)
    out.append(f'<rect x="{a:.1f}" y="{b:.1f}" width="{(k1 - k0) * S:.1f}" height="{(l1 - l0) * S:.1f}" fill="none" '
               f'stroke="{INK2}" stroke-width="1.5" stroke-dasharray="5 4"/>')
    ex, ey = px(k1, (l0 + l1) / 2)
    out.append(f'<text x="{ex + 8:.1f}" y="{ey + 5:.1f}" font-size="13" fill="{INK2}">hand marks</text>')
    # touches: a 2px surface ring round each dot
    for x, y, z in pts:
        a, b = px(x, y)
        out.append(f'<circle cx="{a:.1f}" cy="{b:.1f}" r="4" fill="{INK}" stroke="{SURF}" stroke-width="2"/>')
    # axes: ticks every 10 mm
    for x in range(10, 100, 10):
        a, b = px(x, Y0)
        out.append(f'<line x1="{a:.1f}" y1="{b:.1f}" x2="{a:.1f}" y2="{b + 6:.1f}" stroke="{INK2}"/>'
                   f'<text x="{a:.1f}" y="{b + 22:.1f}" font-size="13" text-anchor="middle" fill="{INK2}">{x}</text>')
    for y in range(20, 140, 10):
        a, b = px(X0, y)
        out.append(f'<line x1="{a - 6:.1f}" y1="{b:.1f}" x2="{a:.1f}" y2="{b:.1f}" stroke="{INK2}"/>'
                   f'<text x="{a - 10:.1f}" y="{b + 4:.1f}" font-size="13" text-anchor="end" fill="{INK2}">{y}</text>')
    a, b = px(X1, Y0)
    out.append(f'<text x="{a:.1f}" y="{b + 42:.1f}" font-size="13" text-anchor="end" fill="{INK2}">bed X, mm</text>')
    a, b = px(X0, Y1)
    out.append(f'<text x="{a - 10:.1f}" y="{b - 12:.1f}" font-size="13" text-anchor="end" fill="{INK2}">bed Y</text>')
    out.append(f'<text x="{ML}" y="30" font-size="20" font-weight="600" fill="{INK}">Inkjet v1 clad: surface by T0 (dry Stabilo), 2026-12-10</text>')
    out.append(f'<text x="{ML}" y="52" font-size="14" fill="{INK2}">{len(pts)} touches, one probe each, vacuum on; '
               f'colour = the live model, outline = the clad by the tool camera</text>')
    # legend: the ramp from low to high, mm over the lowest touch
    lx, ly, lh = W - MR + 40, MT + 20, 300
    out.append(f'<text x="{lx}" y="{ly - 8}" font-size="13" fill="{INK}">height, mm</text>')
    n = len(RAMP)
    for i, col in enumerate(RAMP):
        out.append(f'<rect x="{lx}" y="{ly + (n - 1 - i) * lh / n:.1f}" width="22" height="{lh / n + 0.5:.1f}" fill="{col}"/>')
    for t in (0.0, 0.25, 0.5, 0.75, 1.0):
        yy = ly + (1 - t) * lh
        out.append(f'<line x1="{lx + 22}" y1="{yy:.1f}" x2="{lx + 28}" y2="{yy:.1f}" stroke="{INK2}"/>'
                   f'<text x="{lx + 32}" y="{yy + 4:.1f}" font-size="13" fill="{INK2}">+{t * (hi - lo):.2f}</text>')
    out.append(f'<text x="{lx}" y="{ly + lh + 24}" font-size="12" fill="{INK2}">over the lowest</text>'
               f'<text x="{lx}" y="{ly + lh + 40}" font-size="12" fill="{INK2}">touch (raw Z {lo:.2f})</text>')
    out.append('</svg>')
    OUT.mkdir(parents=True, exist_ok=True)
    svg = OUT / 'mesh-t0-20261210.svg'
    svg.write_text('\n'.join(out) + '\n')
    png = svg.with_suffix('.png')
    subprocess.run(['rsvg-convert', '-z', '1.5', '-o', str(png), str(svg)], check=True)
    print(svg, png, f'z {lo:.3f}..{hi:.3f}')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else ROOT / '.plot-data' / 'live' / 'sheet.json')
