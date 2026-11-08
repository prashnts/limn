# Pen force while drawing (2026-11-07)

T3 Stabilo (stb-88, worn), holder 44, new ramp plate. Head cell on LIT at 100 Hz plus Klipper's trapq on one clock (`penrec.py`), so every sample has a position and speed. Each stroke is drawn once 0.6 mm above contact (the air pass, the baseline) and then inked. Z follows a plane fitted to 5 contact points (knee of a 0.02 ladder, repeats ≤ 0.04, residual ≤ 0.04).

First drawing run with the force logged all along: lines, W, circles and dots, Z following the fitted plane.

![drawing](drawing.png)

Each sample painted where the head was (trapq), minus the stroke's air pass, in the photo's orientation (`drawing.py`). Darker = heavier: the 0.3 circle and the + strokes; the 0.1 circle stays ~5 g and inks only part of it. Blobs in the photo = touchdowns.

![trace](trace.png)

Touchdown at 5 mm/s overshoots, up to +26 g at press 0.3: that's the blob at stroke starts. Force also climbs along this Y+ stroke (0.3: 20 → 35 g), so the plane is off by ~0.1 along Y or the tool tilts.

![press](press.png)

~4 / 9.5 / 27 g at 0.1 / 0.2 / 0.3, non-linear (the soft toe). Speed barely matters. Direction does: + strokes are heavier, by up to 1.7× at 0.3. Ripple is 1–3 g sd, up to 5 g on pulled strokes at 0.3. No resonance within the cell's ~25 Hz.

![heading](heading.png)

Heading explains the circle: 33 ± 10 g, heaviest toward +X/+Y (~70°), residual sd 1.8 g. Tool tilt or drag torque on the cell? Not separated yet. At press 0.1 the circle inks only part of the loop.

![width](width.png)

Width from the phone photo (`~/limn-shot/IMG_7490.JPG`, `widths.py`, 39.6 px/mm). Width follows speed, not force: ×3 force adds ~0.03 mm, 10× speed halves the line. A worn felt tip is limited by ink flow.

First run: the DOCK pickup left the tool ~1.1 mm high. A 6 g X− stroke knocked it into its seat, then strokes pressed 110–170 g and the tool came off. Pen contact height can check the seat after a pickup.

Holder 44 dock scans (carried tool, empty holder, `dockscan.py`): Y ≈ 135.3 (macro 136), Z ≈ 8.2 (8), switch at X ~175.5 (176). ±50–70 g floor from sag and the cradle self-centring.

Files: `pen-draw-*.jsonl` (`['c', t, g, flags]` samples, `['q', …]` trapq), `pen-contact-*.jsonl`, `plane.json`. `uv run --with numpy --with matplotlib python plots.py`.

## Plan (2026-11-07, agreed)
1. Probe: LIT touch out → PA4 (old BLTouch pin), `[probe]`, `LIT_ARM` as activate_gcode.
2. `ext/limn/lit.py`: LIT_TARE / LIT_ARM / LIT_THRESHOLD / CELL_LOG, as macros for the UI; LIT_DEBUG to follow the force.
3. Paper mesh with the carried pen (dots); later a fixed pointer on the toolchanger.
4. Seat check after pickup, a log per plot, press in grams.
5. Slicer: split strokes for touchdown/heading trims.
6. Offsets: beam break for XY, the cell for Z where needed (variable lines, Posca).

## Second run (2026-11-08 evening): tool 45 docked by the extension
`draw2.py` (all through Moonraker: Klipper owns LIT now; LIT_LOG for the samples), area X14-54
Y105-150. Contact: 0.1 steps to 4 g, then 0.02 to 2 g; 5 points, plane residual 0.068.

![draw2-map](draw2-map.png)

0.1 / 0.2 / 0.3 press: line 16 / 49 / 57 g, W 36 / 54 / 59, circle 15 / 30 / 41, dots 38-47 /
52-58 / 57-64 (yesterday's Stabilo T3: 4 / 9.5 / 27). The force grows with X, dots too (no
motion): the paper is higher at X40-48 than the plane says; the 2 g contact also sits deeper than
yesterday's knee. The tool stayed put (hover within 2.4 g over 18 strokes).
