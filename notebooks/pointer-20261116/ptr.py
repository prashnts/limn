# 2026-11-16: the toolhead pointer (CAD: X -29.903 from the pen, Y 0, ~2 mm shorter). Deployed offsets
# are still 0, so the head is placed at pointer target - offset here. Empty carriage.
import json, re, sys, time
sys.path.insert(0, str(__import__('pathlib').Path(__file__).parents[1] / 'pen-probe-20261115'))
from zlit import gc
from speed import guarded

DX = -32.403   # 2026-11-16 pm: refitted pointer (was -29.903)
OUT = open(str(__import__('pathlib').Path(__file__).parent / f'ptr-{time.strftime("%Y%m%d-%H%M%S")}.jsonl'), 'w')


def touch(label, px, py, start, n=4, tip=DX):
    '''Pointer (tip=DX) or pen (tip=0) at px,py: travel at Z8, down to start, PROBE_ACCURACY n.'''
    gc(f'G90\nG1 Z8 F600\nM400\nG1 X{px - tip:.3f} Y{py:.3f} F3000\nM400\nG1 Z{start:.3f} F300\nM400')
    msgs, peak, dt = guarded(f'PROBE_ACCURACY SAMPLES={n}', limit=60)
    zs = [float(m.rsplit('=', 1)[1]) for m in msgs if m.startswith('// probe: at')]
    r = dict(label=label, x=px, y=py, start=start, zs=zs, peak=round(peak, 1), s=round(dt, 1))
    OUT.write(json.dumps(r) + '\n'); OUT.flush()
    print(f'{label:10s} ({px},{py}) from Z{start}: {[round(z, 4) for z in zs]} peak {peak:.1f} g', flush=True)
    gc('G1 Z8 F600\nM400')
    return zs


if __name__ == '__main__':
    for label, px, py, start in [('fsr', 114.75, 48.5, 4.5), ('paper P1', 60, 100, 0.8),
                                 ('paper P2', 30, 100, 0.8), ('paper P1b', 60, 100, 0.8)]:
        touch(label, px, py, start)
