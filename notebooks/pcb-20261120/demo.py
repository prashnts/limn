# 2026-11-20 demo: the 11-17 resist boards in PCB mode (Obj.pcb) on the reg sheet's free band (X 8-105, Y 2-32).
# Two drawings: copper.svg (the copper, the Staedtler in PCB mode) and marks.svg (the clad's outline in blue,
# the boards' edges in black, labels in red). PYTHONPATH=../.. python demo.py
import importlib.util
from pathlib import Path

from shapely import affinity
from shapely.ops import unary_union

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('pcb', HERE.parent / 'pcb-20261117' / 'pcb.py')
pcb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pcb)

W, H = 97.0, 28.0
CLAD = 1.5          # the copper clad's margin round a board (where the blue outline goes)
BLUE, BLACK, RED, CU = '#3a4fb8', '#1b1b1b', '#c8102e', '#000000'
BOARDS = [('QWIIC-PI', pcb.adapter), ('SOIC-8', pcb.soic8), ('SOT-23', pcb.sot23),
          ('WIDTHS', pcb.test_strip)]


def layout():
    x, out = CLAD, []
    for name, make in BOARDS:
        b = make()
        out.append((name, b, x, CLAD))
        x += b.w + 2 * CLAD + 0.8
    if x - 0.8 - CLAD > W:
        raise SystemExit(f'{x:.1f} mm wide, the band is {W}')
    return out


def svg(body):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}mm" height="{H}mm" viewBox="0 0 {W} {H}">\n'
            f'{body}</svg>\n')


def main():
    placed = layout()
    cu = unary_union([affinity.translate(b.copper(), x, y) for _, b, x, y in placed])
    (HERE / 'copper.svg').write_text(svg(f'<path d="{pcb.svg_path(cu)}" fill="{CU}" fill-rule="evenodd"/>\n'))
    clad = ''.join(f'<rect x="{x - CLAD:.2f}" y="{y - CLAD:.2f}" width="{b.w + 2 * CLAD:.2f}" '
                   f'height="{b.h + 2 * CLAD:.2f}"/>' for _, b, x, y in placed)
    edge = ''.join(f'<rect x="{x:.2f}" y="{y:.2f}" width="{b.w}" height="{b.h}"/>' for _, b, x, y in placed)
    text = ''.join(f'<text x="{x:.2f}" y="{y + b.h + CLAD + 2.6:.2f}" font-size="2.4" font-family="sans-serif">{n}</text>'
                   for n, b, x, y in placed)
    (HERE / 'marks.svg').write_text(svg(
        f'<g fill="none" stroke="{BLUE}" stroke-width="0.4">{clad}</g>\n'
        f'<g fill="none" stroke="{BLACK}" stroke-width="0.1">{edge}</g>\n'
        f'<g fill="{RED}">{text}</g>\n'))
    print(' '.join(f'{n} {b.w}x{b.h}' for n, b, _, _ in placed))


if __name__ == '__main__':
    main()
