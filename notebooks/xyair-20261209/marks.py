# Two pens' registration on a T1 half (2026-12-09): the reference pen (first, T0) and the other, each as a layer.
# - crosses 5 mm beside T1's printed ones (reference +X, other +Y): centred.py measures each against where it was meant
# - box in box: the reference's 4.0 mm square round the other's 2.8 (0.6 between their lines): uneven gaps = the offset
# - verniers: the reference's ticks 1.0 mm apart, the other's 0.9 butting on them; the pair that lines up reads the
#   other's offset in 0.1 mm steps (X: ticks across X, the other's above; Y: ticks across Y, the other's to the right)
# No line of one pen lies on the other's (the slicer cuts lines over ink).
# PYTHONPATH=. .venv/bin/python notebooks/xyair-20261209/marks.py "Micron brown" "Micron red" [--name T1-marks]
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'xmas-cards-20261205'))
import cards  # noqa: E402

a5 = cards.a5
SPOTS = [(30, 30), (70, 30), (30, 90), (70, 90), (30, 110), (70, 110)]     # T1's crosses none drew on yet
BESIDE = [(5.0, 0.0), (0.0, 5.0)]
BOXES = [(20, 40), (80, 40), (20, 100), (80, 100)]
VERNIER_X = (25, 60)        # card mm: the zero ticks' meeting point
VERNIER_Y = (60, 60)


def poly(c, pts):
    return f'<polyline points="{a5.pts(pts)}" stroke="{c}" stroke-width="{cards.width(c)}" fill="none"/>'


def square(u, v, side):
    h = side / 2
    return [(u - h, v - h), (u + h, v - h), (u + h, v + h), (u - h, v + h), (u - h, v - h)]


def layer_lines(i):
    '''pen i (0: the reference) -> its polylines, card mm'''
    out = []
    du, dv = BESIDE[i]
    for u, v in SPOTS:
        out += [[(u + du - 2.5, v + dv), (u + du + 2.5, v + dv)], [(u + du, v + dv - 2.5), (u + du, v + dv + 2.5)]]
    for u, v in BOXES:
        out.append(square(u, v, 4.0 if i == 0 else 2.8))
    pitch = 1.0 if i == 0 else 0.9
    (xu, xv), (yu, yv) = VERNIER_X, VERNIER_Y
    for k in range(-5, 6):
        long = 1.0 if k == 0 else 0.0
        if i == 0:      # under / left of the meeting line
            out.append([(xu + k * pitch, xv - 3.0 - long), (xu + k * pitch, xv)])
            out.append([(yu - 3.0 - long, yv + k * pitch), (yu, yv + k * pitch)])
        else:           # over / right of it
            out.append([(xu + k * pitch, xv), (xu + k * pitch, xv + 3.0 + long)])
            out.append([(yu, yv + k * pitch), (yu + 3.0 + long, yv + k * pitch)])
    return out


def marks(labels, name='T1-marks'):
    if len(labels) != 2:
        raise SystemExit('two pens: the reference first')
    art = ''
    for i, label in enumerate(labels):
        c = cards.pen(label)
        art += a5.layer(f'{label.replace(" ", "-")} {c}', ''.join(poly(c, q) for q in layer_lines(i)))
    pens, a5.PENS = a5.PENS, []
    path = cards.OUT / f'{name}.svg'
    path.write_text(a5.page(art, marks=False))
    a5.PENS = pens
    for label, (du, dv) in zip(labels, BESIDE):
        print(f'{label} ({cards.pen(label)}): crosses at +{du:g},+{dv:g}')
    print('cross peeks:', ' '.join(f'{u + du:g},{v + dv:g}' for du, dv in BESIDE for u, v in SPOTS))
    print('box peeks:', ' '.join(f'{u},{v}' for u, v in BOXES), '| verniers:', '%g,%g %g,%g' % (*VERNIER_X, *VERNIER_Y))
    return path


if __name__ == '__main__':
    args = sys.argv[1:]
    name = args[args.index('--name') + 1] if '--name' in args else 'T1-marks'
    print(marks([a for i, a in enumerate(args) if a != '--name' and (i == 0 or args[i - 1] != '--name')], name))
