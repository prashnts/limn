'''Prime T0 on paper: the pick's paper ∞s + purge circles, then a 10 mm zigzag (new sheet).'''
from common import run, settings, step

zig = [(6 + (i % 2) * 8, 102 + i * 0.5) for i in range(5)]
run([step([zig])], settings(mesh_pitch=0.0, paper_first=2), new=True)
