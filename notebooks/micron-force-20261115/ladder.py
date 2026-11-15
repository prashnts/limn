# The press -> grams ladder (machine mm). Per press: 3 lines along X, 3 along Y, i+1 ticks to tell
# them apart; one colour a press, mapped to T2@<press>. python3 ladder.py [X0 Y0 [compact]] > maps.txt
# 1st run 14:16: 20 40 (long); 2nd: 47 110 compact.
import sys

PRESSES = [0, 0.03, 0.06, 0.09, 0.12]
COLS = ['#e6194b', '#3cb44b', '#4363d8', '#f58231', '#911eb4']


def layout(x0=20, y0=40, compact=False):
    '''[(press, 'x'|'y'|'tick', x0, y0, x1, y1)] in machine mm.'''
    lx, ly, pitch, gap = (20, 6, 9, 3) if compact else (30, 10, 14, 5)
    out = []
    for i, p in enumerate(PRESSES):
        yb = y0 + pitch * i
        out += [(p, 'x', x0, yb + k * 1.5, x0 + lx, yb + k * 1.5) for k in range(3)]
        xa = x0 + lx + gap
        out += [(p, 'y', xa + k * 1.5, yb, xa + k * 1.5, yb + ly) for k in range(3)]
        xt = xa + 3 + 4
        out += [(p, 'tick', xt, yb + k * 1.5, xt + 3, yb + k * 1.5) for k in range(i + 1)]
    return out


if __name__ == '__main__':
    x0, y0 = (float(sys.argv[1]), float(sys.argv[2])) if len(sys.argv) > 2 else (20, 40)
    segs = layout(x0, y0, len(sys.argv) > 3)
    X1 = max(max(s[2], s[4]) for s in segs); Y1 = max(max(s[3], s[5]) for s in segs)
    W, H = X1 - x0, Y1 - y0
    f = lambda x, y: (x - x0, H - (y - y0))          # svg: x right = machine X, y down = machine -Y
    lines = []
    for p, _, a, b, c, d in segs:
        (u, v), (w, z) = f(a, b), f(c, d)
        col = COLS[PRESSES.index(p)]
        lines.append(f'<line x1="{u:.2f}" y1="{v:.2f}" x2="{w:.2f}" y2="{z:.2f}" stroke="{col}" stroke-width="0.2"/>')
    open('ladder.svg', 'w').write(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.2f}mm" height="{H:.2f}mm" '
                                  f'viewBox="0 0 {W:.2f} {H:.2f}">' + ''.join(lines) + '</svg>\n')
    print('\n'.join(f'--map={c}=T2@{p:g}' for p, c in zip(PRESSES, COLS)))
