# Notebooks

Experiments on the plotter: the write-ups, the scripts that ran them, and the drawings they plotted.
Raw run data (`*.jsonl`, `*.txt`, `*.out`, logs, G-code, sheet state, measured JSON, and since 2026-12-07 any new
`*.png` / `*.jpg` / `*.npy` / `*.npz` / `*.json` / `*.wkt`: add -f a figure a write-up shows) stays out of git;
the scripts expect it next to them. Photos live outside the repo (`$LIMN_SHOTS`, default `~/limn-shot`).

Most scripts talk to Moonraker and expect to run from the repo root (`uv run python notebooks/<dir>/<script>.py`).

## Calibration, 2026-09 → 10 (FSR bed, cameras)
| | |
|---|---|
| `act1-grids.ipynb`, `act3-synthetic-calib.ipynb`, `act-5-z-calib.ipynb` | first calibration grids and Z, synthetic data |
| `act-6-fsr-alignment.md` … `act-11-fsr-survey-depth.md` | tool XY/Z on the BED_5 FSR film; act-8 is the checkpoint that changed the approach (fix the estimator, not thresholds) |
| `act-7-camera-ladder.md` | pen-down Z from photos of a Z ladder |
| `stack.md` | BED_3 plan: resistive panel + FSR side by side (superseded by the load cell) |
| `pinout.md` | every MCU pin as the code declared it, 2026-10-08 |

## Load-cell head, 2026-10 → 11
| | |
|---|---|
| `load-cell-runs.md`, `cell-test/` | the head cell's builds and runs, plots |
| `key-lock/` | key lock vs pogo pins: forces, plate lead-ins |
| `pen-force/` | drawing force per stroke, line widths, holder scans |
| `dock-cal/` | dock calibration of the 5 holders by force ladders |
| `pen-probe-20261115/` | the pen as the Z probe: repeatability, speed, paper meshes |
| `micron-force-20261115/` | press vs force ladders (force follows the place, not the press) |
| `flex-20261116/` | head cable pulling on the cell with Z |
| `pointer-20261116/` | a fixed toolhead pointer as Z reference (removed the same day) |

## Live plots and XY, 2026-11
| | |
|---|---|
| `plot-20261116/` | first big sheet plotted with the pen's own mesh |
| `live-20261117/` | live plot v1 cards (Z from touches, no mesh) |
| `bump-20261117/` | XY from touches on a rim; touch strip drawing (`strip_svg.py`) |
| `reg-20261117/`, `xy-20261117/` | registration cards; first XY survey on the A5 frame |
| `xy-20261118/`, `xy-20261119/`, `xy-20261119b/` | multi-pen sheets with XY on the strip |
| `xyprobe-20261119/` | `PROBE_XY` bench: sideways touches |
| `v24-20261119/` | the limn 2.4 card |
| `pcb-20261117/` | marker resist on copper clad from KiCad footprints |
| `xmas-cards-20261115/` | card templates and pens |
| `xmas-cards-20261205/` | cards over an inkjet print: designs, A4 print sheets, camera registration (marks → fit → plot), `registration.md`: how well the print and the pens line up |
| `xyair-20261209/` | strip XY after the 12-09 fix (PROBE_XY held 30 ms + held force): `air.py` (a pen measured on the strip again and again, then free-air side probes, old rule vs new), `reg3.py` (each pen's crosses 5 mm beside T1's printed ones), `pair.py` / `scale.py` (two sets in one picture; the picture's scale from the printed circle), `centred.py` (the camera centred on each plotted cross: no scale error); runs in `out/` (untracked) |
| `vacbed-20261210/` | the vacuum bed's first mesh (one touch a point, 10 mm, raw Z): `mesh.py` (live.py's mesh first with the carried pen, kept on), `surface.py` (plane, X bow, map, against the old bed's card touches); 4x flatter than the old bed, an X bow ~0.26 mm likely the axis; why retouches and by force failed here; runs in `out/` (untracked) |
| `dock-recal-20261210/` | the rack after the vacuum bed: `calib.py` (the 12-08 approach per slot from `_DOCK_TOOL` slots, one tool moved with SWAP_HOLDER); ~0.15-0.3 lower, X as before, only 43's pick changed (X 174.6, Z 8.25); runs in `run/` (untracked) |

## Docking, 2026-12
| | |
|---|---|
| `dock-sim-20261207/` | the dock sim's bench on holders 41/42 (`bench.py`): approach and ride profiles, the holder switch, switch-led unlocks (trials A-D) and the unlock ladder (back off, lift); records in `run-20261207/` (untracked) |
