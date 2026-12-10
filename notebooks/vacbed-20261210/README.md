# The vacuum bed's surface (2026-12-10)

First mesh of the vacuum bed (v3, BMP280 suction ~290 Pa through the run), the sheet from the cards on it,
a dry Stabilo 88 docked in holder 41's slot (T0), raw machine Z (no Klipper mesh), X5-120 Y5-145 (short of
the touch strip and the purge band), 10 mm pitch, 194 points, one PROBE each (~4 s a point).

    PYTHONPATH=. uv run python notebooks/vacbed-20261210/mesh.py --pitch 10 --single --slope 0.05
    uv run python notebooks/vacbed-20261210/surface.py out/live-mesh-135030.jsonl --svg ~/limn-shot/vacbed-mesh-20261210.svg

| | points | tilt X / Y mm per 100 | after the plane: rms / p-p |
|---|---|---|---|
| vacuum bed X5-120 Y5-145 | 194 | +0.05 / +0.56 | 0.102 / 0.611 mm |
| vacuum bed, the old cards' box | 126 | -0.12 / +0.59 | **0.054 / 0.238** |
| old bed (A5 frame + mat), cards' sheet.json X8-99 Y12-166 | 83 | -0.21 / +0.90 | 0.231 / 0.884 |

- What is left after the plane is mostly a **bow along X**: both X ends ~0.26 mm over the middle (X5-120), the
  same in every row. The old bed had one the same way (+0.22 over X8-99): likely the X axis (the head's height
  along the gantry), not the bed; a straightedge on the bed tells. Plane + X bow taken out: rms 0.050 mm.
- One local dip, X110 Y145 (-0.38 under the plane); corners X120 Y5 +0.23. No hole or groove pattern at this
  pitch (Ø1.2 holes need a finer line).
- How not to mesh it (the first two runs, stopped):
  - touches until two agree (live.py mesh_touch): every retouch landed 0.08-0.24 lower, 5 tries, never
    agreeing; each touch pressed 0.1 further (verify, 24-27 g) and the next one met that dent;
  - by force at 10 g (mesh_force_g): the guard tripped in the air at the start of the Z move: LIT reads
    +9..+12 g for a moment when Z starts down at F300, and the guard has no sustain. PROBE (40 ms) doesn't see it.
- The fans in LIT's signal, pen in the air (`out/noise-fans-*.jsonl`): sd 0.53 g on vs 0.21 off, a 155 Hz line;
  over 50 ms (a sustained trip) the peaks are the same, 0.20 vs 0.25 g.
