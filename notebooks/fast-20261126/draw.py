'''Fast mode: mesh by force (10 mm, near the ink) then pens by force, anchors 10 mm: draw.py fast [names].
Over tape (an edge to cross): draw.py tape [names]: every stroke ridden, guarded in 2-25 g, no mesh.'''
import sys

import art
from common import run, settings, step

mode, names = sys.argv[1], sys.argv[2:]
if mode == 'fast':
    s = settings(mesh_force_g=8.0)
    names = names or ['topo', 'rosette', 'flow', 'sphere']
else:
    s = settings(mesh_pitch=0.0, pen_anchor_near=0.0)
    names = names or ['ridges']
run([step(getattr(art, n)()) for n in names], s, new=True)
