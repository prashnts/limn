# Pen tilt from the side camera (2026-11-08): the tool's Stabilo is a long lever, so its angle
# in the image shows the tool's pitch. The pen is the one saturated yellow-orange thing in the
# box (the wall, cupboard and head are grey/white/green; exposure changes when the head comes).
# penangle.py <img> [x0 x1 y0 y1] -> deg (+ = top leans to image right), x of the pen's centre
import math, sys
from PIL import Image

BOX = (280, 470, 0, 192)


def is_pen(r, g, b):
    return r > 120 and r - b > 45 and r >= g


def pen_line(path, box=BOX):
    px = Image.open(path).convert('RGB').load()
    x0, x1, y0, y1 = box; pts = []
    for y in range(y0, y1, 2):
        xs = [x for x in range(x0, x1) if is_pen(*px[x, y])]
        if len(xs) >= 6 and xs[-1] - xs[0] < 40:       # one narrow run: the pen
            pts.append((y, (xs[0] + xs[-1]) / 2))
    for _ in range(3):          # fit, drop points over 2 px off, refit
        n = len(pts)
        if n < 15:
            return None
        my = sum(p[0] for p in pts) / n; mx = sum(p[1] for p in pts) / n
        a = sum((p[0] - my) * (p[1] - mx) for p in pts) / sum((p[0] - my) ** 2 for p in pts)
        pts = [p for p in pts if abs(p[1] - mx - a * (p[0] - my)) < 2]
    res = (sum((p[1] - mx - a * (p[0] - my)) ** 2 for p in pts) / len(pts)) ** 0.5
    return {'deg': round(-math.degrees(math.atan(a)), 2), 'x': round(mx, 1), 'n': len(pts), 'rms_px': round(res, 2)}


if __name__ == '__main__':
    box = tuple(int(v) for v in sys.argv[2:6]) if len(sys.argv) > 5 else BOX
    print(pen_line(sys.argv[1], box))
