# Inkjet v1 boards on a clad (2026-12-10)

Both inkjet v1 boards (docs/kicad `inkjet_v1_driver_board`, `inkjet_v1_power_board`) as marker resist on a
70 × 100 clad on the vacuum bed (a paper sheet with a hole round the clad, tape under it), Lumocolor 313 S in
holder 42 (the double-lock tool). Pictures and run logs stay in `out/` (untracked).

| step | how | result |
|---|---|---|
| clad found | `cam.py` (tool camera over each corner, then centred on it), `corners.py` | corners within ~0.1 mm; 70 × 100.5, turned ~1°, ~0.4° out of square |
| mesh | `mesh_t0.py`: T0 = a dry Stabilo 88 (no mark), one PROBE a point, 10 mm, into the UI's sheet | 87 points, 5.7 min; bow 0.87 mm, edges curl up |
| coupon + rings | `extras.py`, `ui_job.py` (the UI job), the S at mesh_pitch 14 (no touches of its own) | gaps 0.4-0.7 open, tracks ~0.05 mm narrower a side; rings all (-0.82, +0.65) from plan |
| boards | `ui_job.py only inkjet_v1`, 2 coats + edges (before the 1-coat default) | coats fine; the edges ran dry → redone by `run_edges.py` after the user primed by hand |
| cut guides | `cutmarks.py` | corner squares + one line on each board's outline |

Found on the way:
- A guarded descent at 10 mm/s (clad-force's feed_z 600) shut the Melzi down ("Rescheduled timer in the past"):
  capped at F300 in plot/live.py.
- The S's first length touch was taken for "in the air" (the 1 g verify) and the retry tared while pressing: the
  model sat 0.3+ mm low, rides at 35-55 g. Runs after it with `verify` 0: anchors at the surface, 15-25 g.
- The pen dries in every wait (dry 90 s, camera looks, pauses); my G-code priming lines (`prime_lines.py`) left no
  ink. What works (user): prime by hand, then straight X/Y lines on clean copper right before drawing
  (`starter*.svg`), never over old lines, passes back to back.
- Glare on copper moved a corner fit 1.4 mm: `cam.py` now shoots W+E and N+S LED pairs and keeps the darker
  pixel; `corners.py` flags a corner > 0.4 mm off the rectangle through all four.
- `meshmap.py` (the mesh as a map), `mosaic.py` (camera tiles on the bed).
