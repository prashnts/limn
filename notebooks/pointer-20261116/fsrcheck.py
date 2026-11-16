# Pointer on the FSR: contact, then a small press, FSR cells (which cell = where the tip really is)
import re, sys, time
sys.path.insert(0, '../pen-probe-20261115')
from zlit import gc, lit, move
from speed import console_since
from ptr import touch, DX


def cells():
    t0 = time.time(); gc('LRT_FSR_MATRIX SECONDS=0.4')
    line = next((m for m in console_since(t0 - 0.2) if 'cells:' in m), '')
    return line


zs = touch('fsr', 114.75, 48.5, 2.0, n=3)
zc = zs[-1]
move(zc + 0.5); time.sleep(0.4); print('air  ', cells())
for d in (0.03, 0.06, 0.09):
    move(zc - d, 30); time.sleep(0.4)
    print(f'-{d:.2f} {lit()["grams"]:5.1f} g', cells(), flush=True)
    if lit()['grams'] > 40:
        break
move(8, 600)
