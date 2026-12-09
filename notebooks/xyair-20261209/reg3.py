# Strip XY check on paper (2026-12-09): T1's printed crosses, each pen's own crosses 5 mm beside them, one direction a
# pen (+X, +Y, -X, -Y), 9 crosses (3 x 3 over the card): measure.py --beside du,dv gives each pen's plotted - printed
# in the same camera picture, so pen-to-pen = the difference, whatever the camera's centre. Pens in the run's order:
# the first is the strip's reference (a new sheet).
# PYTHONPATH=. .venv/bin/python notebooks/xyair-20261209/reg3.py "Micron red" "Lumocolor green" "Posca gold"
#   -> notebooks/xmas-cards-20261205/out/T1-reg3.svg, then to_ui.py out/T1-reg3.svg --pens ... --load
# One pen, two runs on the same sheet (re-picked between: its strip XY against the first run's):
#   reg3.py "Stabilo brown@5,0" --name T1-brownA; reg3.py "Stabilo brown@0,5" --name T1-brownB
# Other T1 crosses (a sheet already used round the 3 x 3): --spots "30,30 70,30 30,90 70,90 30,110 70,110"
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'xmas-cards-20261205'))
import cards  # noqa: E402

a5 = cards.a5
SPOTS = [(u, v) for v in (10, 70, 130) for u in (10, 50, 90)]
BESIDE = [(5.0, 0.0), (0.0, 5.0), (-5.0, 0.0), (0.0, -5.0)]


def reg_pens(labels, name='T1-reg3', spots=None):
    '''labels: "Brand colour" (beside in BESIDE's order) or "Brand colour@du,dv"; spots: card mm (T1's crosses)'''
    spots = spots or SPOTS
    if not 1 <= len(labels) <= len(BESIDE):
        raise SystemExit(f'1 to {len(BESIDE)} pens')
    at = [tuple(float(v) for v in lb.split('@')[1].split(',')) if '@' in lb else d for lb, d in zip(labels, BESIDE)]
    labels = [lb.split('@')[0] for lb in labels]
    art = ''
    for label, (du, dv) in zip(labels, at):
        c = cards.pen(label)
        body = ''.join(f'<polyline points="{a5.pts(q)}" stroke="{c}" stroke-width="{cards.width(c)}" fill="none"/>'
                       for u, v in spots for q in ([(u + du - 2.5, v + dv), (u + du + 2.5, v + dv)],
                                                   [(u + du, v + dv - 2.5), (u + du, v + dv + 2.5)]))
        art += a5.layer(f'{label.replace(" ", "-")} {c}', body)
    pens, a5.PENS = a5.PENS, []
    path = cards.OUT / f'{name}.svg'
    path.write_text(a5.page(art, marks=False))
    a5.PENS = pens
    for label, (du, dv) in zip(labels, at):
        print(f'{label}: measure.py --beside {du:g},{dv:g}')
    print(f"peek spots: {' '.join(f'{u},{v}' for u, v in spots)}")
    return path


if __name__ == '__main__':
    args = sys.argv[1:]
    opt = {k: args[args.index(k) + 1] for k in ('--name', '--spots') if k in args}
    spots = [tuple(float(t) for t in x.split(',')) for x in opt['--spots'].split()] if '--spots' in opt else None
    labels = [a for i, a in enumerate(args) if a not in opt and (i == 0 or args[i - 1] not in opt)]
    print(reg_pens(labels, opt.get('--name', 'T1-reg3'), spots))
