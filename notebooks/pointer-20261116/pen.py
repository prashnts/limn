# T45 Stabilo: same FSR spot as the pointer + paper P1 -> pointer vs pen dz (pointer stays clear: ~3 mm up)
import sys
sys.path.insert(0, '../pen-probe-20261115')
from zlit import gc
from ptr import touch

gc('G90\nG1 Z8 F600\nM400')
gc('DOCK T=45')
try:
    touch('pen fsr', 114.75, 48.5, 4.8, n=4, tip=0)
    touch('pen P1', 60, 100, 1.8, n=4, tip=0)
finally:
    gc('G90\nG1 Z8 F600\nM400')
gc('UNDOCK')
print('DONE')
