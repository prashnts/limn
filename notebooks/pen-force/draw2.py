# Pen force drawing, second run (2026-11-08): the tool docked by the extension (docking.py), LIT
# owned by Klipper, so all through Moonraker: G-code moves, the force from printer.limn.lit,
# LIT_LOG for every sample with the toolhead's position.
#   draw2.py contact            5 contact points -> plane2-<stamp>.json
#   draw2.py draw <plane.json>  3 rows (press 0.1/0.2/0.3): a line, a W, a circle, dots
import json
import math
import sys
import time
import urllib.request

M = 'https://limn.nb.malow.im'
AREA = (14, 54, 105, 150)                   # X0 X1 Y0 Y1, machine mm (user: blank, 2026-11-08)
POINTS = [(20, 110), (48, 110), (34, 127), (20, 145), (48, 145)]
HOP, STOP_G, TOUCH_G = 1.0, 4.0, 2.0
PRESSES, ROWS_Y = (0.1, 0.2, 0.3), (108, 122, 136)
MOVED_G = 10.0          # the hovering tool's weight changing by more than this: it moved on the head
STAMP = time.strftime('%Y%m%d-%H%M%S')


def gc(script, timeout=300):
    req = urllib.request.Request(f'{M}/printer/gcode/script', json.dumps({'script': script}).encode(),
                                 {'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def grams(n=5, dt=0.06):
    vals = []
    for _ in range(n):
        time.sleep(dt)
        with urllib.request.urlopen(f'{M}/printer/objects/query?limn', timeout=5) as r:
            vals.append(json.load(r)['result']['status']['limn']['lit']['grams'])
    return sum(vals) / len(vals)


def z_at(z, f=120):
    gc(f'G1 Z{z:.3f} F{f}\nM400')
    time.sleep(0.15)
    return grams()


def contact(x, y, start=3.5):
    '''Coarse 0.1 steps down to STOP_G over the hover, back 0.3, fine 0.02 to TOUCH_G -> z.'''
    gc(f'G90\nG1 Z{start + 1:.3f} F600\nG1 X{x} Y{y} F6000\nG1 Z{start:.3f} F300\nM400')
    time.sleep(0.4)
    base, z = grams(8), start
    while z > -2.5:
        z = round(z - 0.1, 3)
        if z_at(z) - base > STOP_G:
            break
    else:
        raise RuntimeError(f'no contact at {x},{y} down to {z}')
    z = round(z + 0.3, 3)
    z_at(z, 300)
    time.sleep(0.3)
    base = grams(8)
    while True:
        z = round(z - 0.02, 3)
        g = z_at(z, 60) - base
        if g > TOUCH_G:
            break
    gc(f'G1 Z{z + HOP:.3f} F300\nM400')
    print(f'contact {x},{y}: z {z:.3f} ({g:+.1f} g)', flush=True)
    return z


def fit(pts):
    '''z = a + b x + c y, least squares.'''
    n = len(pts)
    sx = sum(p[0] for p in pts); sy = sum(p[1] for p in pts); sz = sum(p[2] for p in pts)
    sxx = sum(p[0] ** 2 for p in pts); syy = sum(p[1] ** 2 for p in pts); sxy = sum(p[0] * p[1] for p in pts)
    sxz = sum(p[0] * p[2] for p in pts); syz = sum(p[1] * p[2] for p in pts)
    m = [[n, sx, sy, sz], [sx, sxx, sxy, sxz], [sy, sxy, syy, syz]]
    for i in range(3):              # Gauss-Jordan
        piv = m[i][i]
        m[i] = [v / piv for v in m[i]]
        for j in range(3):
            if j != i:
                f = m[j][i]
                m[j] = [a - f * b for a, b in zip(m[j], m[i])]
    return m[0][3], m[1][3], m[2][3]


def strokes(y0):
    '''(kind, [(x, y)]) of one row at y0.'''
    w = [(36 + 2.5 * i, y0 + (3 if i % 2 else -3)) for i in range(5)]
    circle = [(25 + 4 * math.cos(t / 24 * 2 * math.pi), y0 + 8 + 4 * math.sin(t / 24 * 2 * math.pi))
              for t in range(25)]
    dots = [('dot', [(x, y0 + 8)]) for x in (40, 44, 48)]
    return [('line', [(16, y0), (34, y0)]), ('w', w), ('circle', circle)] + dots


def draw(plane, speed=20):
    a, b, c = plane['a'], plane['b'], plane['c']
    zp = lambda x, y: a + b * x + c * y
    x0, y0 = POINTS[2]
    gc(f'G90\nG1 Z{zp(x0, y0) + 3:.3f} F600\nG1 X{x0} Y{y0} F6000\nG1 Z{zp(x0, y0) + HOP:.3f} F300\nM400')
    time.sleep(0.5)
    hover = grams(8)
    gc(f'LIT_LOG START=1 NAME=draw-45-{STAMP}')
    marks = []
    try:
        for press, yr in zip(PRESSES, ROWS_Y):
            for kind, pts in strokes(yr):
                (xs, ys), dz = pts[0], -press
                g = [f'G1 Z{zp(xs, ys) + HOP:.3f} F300', f'G1 X{xs:.3f} Y{ys:.3f} F6000',
                     f'G1 Z{zp(xs, ys) + dz:.3f} F300']
                if kind == 'dot':
                    g.append('G4 P300')
                for x, y in pts[1:]:
                    g.append(f'G1 X{x:.3f} Y{y:.3f} Z{zp(x, y) + dz:.3f} F{speed * 60}')
                xe, ye = pts[-1]
                g += [f'G1 Z{zp(xe, ye) + HOP:.3f} F300', 'M400']
                t0 = time.time()
                gc('\n'.join(g))
                marks.append({'press': press, 'kind': kind, 't0': t0, 't1': time.time()})
                now = grams(5)
                print(f'press {press} {kind}: hover {now - hover:+.1f} g', flush=True)
                if abs(now - hover) > MOVED_G:
                    print('STOP: the tool moved on the head', flush=True)
                    return marks
    finally:
        gc('LIT_LOG START=0')
        gc(f'G1 Z{zp(x0, y0) + 4:.3f} F600\nG1 X60 Y80 F6000\nM400')
        json.dump({'plane': plane, 'marks': marks, 'log': f'draw-45-{STAMP}'},
                  open(f'draw2-{STAMP}.json', 'w'), indent=1)
    return marks


if __name__ == '__main__':
    if sys.argv[1] == 'contact':
        pts = [(x, y, contact(x, y)) for x, y in POINTS]
        a, b, c = fit(pts)
        res = max(abs(z - (a + b * x + c * y)) for x, y, z in pts)
        json.dump({'a': a, 'b': b, 'c': c, 'pts': pts, 'residual': res}, open(f'plane2-{STAMP}.json', 'w'))
        print(f'plane z = {a:.3f} + {b:.4f} x + {c:.4f} y, residual {res:.3f} -> plane2-{STAMP}.json')
        gc('G1 Z6 F600\nM400')
    elif sys.argv[1] == 'draw':
        draw(json.load(open(sys.argv[2])))
