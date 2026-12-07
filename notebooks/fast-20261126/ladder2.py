'''Ladder v2: the same forces, the press its dig found held (pen_ride_nudge 0), band 1.5-100 g a safety.'''
import art
from common import run, settings, step

steps = [step(art.ladder(g, k, x0=76.0, y0=120.0, y1=150.0), ride_g=g) for k, g in enumerate(art.FORCES)]
run(steps, settings(mesh_pitch=0.0, pen_anchor_near=0.0, pen_ride_nudge=0.0, pen_ride_lo=1.5, pen_ride_hi=100.0))
