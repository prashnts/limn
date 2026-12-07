'''A ChArUco board for the tool camera's lens, printed on the B1 (203 dpi = 8 dots/mm): 4 mm squares,
3 mm DICT_4X4_100 markers (0.5 mm cells = 4 dots), every edge on the dot grid. -> charuco.svg (mm)'''
from pathlib import Path

import cv2

SQ, MK, NX, NY = 4.0, 3.0, 10, 18          # squares x, y; board 40 x 72 mm
W, H = 50.0, 80.0                           # the label
DICT = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_100)
ox, oy = (W - NX * SQ) / 2, (H - NY * SQ) / 2   # 5, 4: on the grid
cells = MK / 6                              # 4 data + 2 border cells
rects, k = [], 0
for j in range(NY):
    for i in range(NX):
        x, y = ox + i * SQ, oy + j * SQ
        if (i + j) % 2 == 0:                # black square (OpenCV's: the top-left one black)
            rects.append((x, y, SQ, SQ))
            continue
        bits = cv2.aruco.generateImageMarker(DICT, k, 6)      # 6 x 6, the border included
        k += 1
        mx, my = x + (SQ - MK) / 2, y + (SQ - MK) / 2
        for r in range(6):
            for c in range(6):
                if bits[r, c] == 0:
                    rects.append((mx + c * cells, my + r * cells, cells, cells))
body = '\n'.join(f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}"/>' for x, y, w, h in rects)
text = (f'<text x="{W / 2:g}" y="{H - 1.2:g}" font-size="2.4" text-anchor="middle" font-family="sans-serif">'
        f'ChArUco 4X4_100 {NX}x{NY} sq {SQ:g} mk {MK:g} mm</text>')
svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:g}mm" height="{H:g}mm" viewBox="0 0 {W:g} {H:g}" '
       f'shape-rendering="crispEdges">\n<g fill="#000">\n{body}\n</g>\n{text}\n</svg>\n')
(Path(__file__).parent / 'charuco.svg').write_text(svg)
print(len(rects), 'rects,', k, 'markers')
