'''Job A: the force ladder over tape B: 3/6/10/15/20 g, every stroke ridden by force (no anchors reused).'''
import art
from common import run, settings, step

steps = [step(art.ladder(g, k), ride_g=g) for k, g in enumerate(art.FORCES)]
run(steps, settings(mesh_pitch=0.0, pen_anchor_near=0.0))
