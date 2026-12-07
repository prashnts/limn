# sim

limn's head, toolchanger and dock as a physical model, built from the Fusion STEP assembly: to predict what
needs calibrating (and how precisely), and to try dock sequences and parts before the machine does.

## Model

- **Bodies** from the STEP (`fc_export.py`, FreeCAD headless): meshes, global placements, volumes; masses from
  materials (PLA, PLA-CF, steel screws and rods, NdFeB magnets), centres of mass from the geometry.
- **Chain**: frame → Y gantry → X rider → Z rider (bushings, lead screw) → load cell → toolchanger (base, lock,
  K rack + slider, K switch) → tool → pen. Rack: comb with jaws, five dock items (switch, magnets).
- **Joints**: an ideal axis each, plus play, stiffness and friction (the user's estimates, then fitted).
- **Magnets**: pull against gap (dipole model, or measured pull-offs). **Gravity** on the real centres of mass.
- **Drives**: X/Y/Z/K moved as Klipper moves them (speeds, accelerations, the K stroke).
- **Sensors** as the machine has them: the cell (LIT) at 100 Hz, holder switches, K switch.

Physics in MuJoCo (rigid bodies, soft contacts with friction, joint springs and play, actuators).

## Validation (2026-12-06 logs)

- Holder 41, empty head at Y16 Z7.3-7.4: a lip at X169.5-171.6 (+5..+19 g), free to 173.8, the seated tool met
  at 174.2 (-34 g), -170..-217 g at 175.5-175.8 (the old macro's lock X).
- Holder 42, carried: ride +64..+93 g at Z8.05, +11..+17 g at Z9.1 (by hand, key open).
- The key lock: -240 g (macro pick). K won't reach its unlock end 4.2 mm before the seat (41 at Z8.45, 42 at 8.05).
- A top-heavy th7 tool on the head's magnets alone (key open) drops in the guarded return's stop-and-go steps.

## Files

- `step_tree.py`: the assembly tree from the STEP's text (no kernel).
- `fc_export.py`: bodies → `build/geometry/` (meshes + `parts.json`), `freecad.cmd sim/fc_export.py`.
- `register_tool.py`: a new tool body placed by fitting it onto an old one (the th7 holder onto the old pen body).
- `fc_stage.py`: **the stage** (pass 1): the assembly rigged in FreeCAD, `build/limn-stage.FCStd` (a copy in
  /models/outbox/sim). The `Machine` spreadsheet drives it: X (gantry), Y (carriage), Z (head), Key (deg),
  Carried (the holder whose tool is on the head, 0: none). th7 pen tools in 41-43, laser 44, cutter 45.
  STEP +Y = machine +X, STEP -X = machine +Y; the STEP pose is machine X10.9 Y21.95 Z11.22 (anchored on 41).
- `fc_rig_base.py`, `fc_rig.py`: **the rig**: the STEP as it is, as a FreeCAD Assembly (rigid groups + joints) to
  drag with the mouse or play (`Tour`); `build/rig/limn-rig.FCStd`, a copy in /models/outbox/sim. Run both through
  `vgui.sh` (FreeCAD's GUI on a private invisible desktop). What ships locked and why: the header of `fc_rig.py`.
- `sweep.py`: the head moved along the docking axis, first contacts and what touches.
- `pyproject.toml`: the sim's own environment (`uv sync` here; MuJoCo, trimesh, scipy, fcl; Python 3.13).

Notes, plan and findings: the lab's limn/Sim note.

## The dock sim (`dock/`, 2026-12-07)

One holder, the head and a tool as a physical model in MuJoCo, built from the STEP's measured faces and fitted
to the bench of 2026-12-07 (`notebooks/dock-sim-20261207`): which pick and return flows hold, drop or jam a tool,
and why. Readings as the machine's (the cell in g, the holder's switch, K's switch).

- `frames.py` STEP and dock frames, a holder's calibration · `parts.py` the exported meshes · `features.py` what
  the geometry decides (coupling, the key's cam table, the K pin in the slot, pogo pins, the U's and the tool's
  faces) · `params.toml` + `params.py` **the model card**: every other number with its source (measured, fitted,
  notes, guess) · `model.py` the MJCF of one case · `forces.py` the cam, K's stepper (loses steps when held),
  pogo pins, magnets, the holder's push-back (friction), the head's sag · `run.py` the simulator, driven like
  Klipper (`g1`, `k_lock`, `tare`, `grams`, `holder_switch`, `k_switch`) · `sequences.py` the flows: the old
  macro (709170e), today's macro (a0f93d3), the ext (docking.py), the proposed one, probes · `outcome.py` how a
  run ended · `atlas.py` many cases in parallel · `calibrate.py` the key's torque budget fitted to the bench ·
  `validate.py` the bench walks replayed · `report.py` figures and tables · `view.py` MuJoCo's viewer ·
  `trace.py` + `../fc_replay.py` a run played on the FreeCAD stage.
- `evidence.py`: the dock logs (limn-cell, polls, klippy) → fixtures in `data/` (untracked).

Rebuild from the STEP (`uv sync` once; FreeCAD 1.1 snap):

    freecad.cmd $PWD/fc_export.py                      # STEP 2.4 -> build/geometry (~1 min)
    uv run python -m dock.features                      # -> build/dock/features.json, cam.npz
    PYTHONPATH=. uv run pytest tests                    # the geometry and the bench facts (~30 s)
    uv run python -m dock.validate                      # sim vs bench -> /models/outbox/sim/validate-*.png
    uv run python -m dock.calibrate                     # the torque budget fit (~2 min, all cores)
    uv run python -m dock.atlas && uv run python -m dock.report    # 231 cases, ~30 s -> atlas-calibration.png
    uv run python -m dock.view proposed return          # watch one
    uv run python -m dock.trace proposed return --out run.json     # then fc_replay.py in FreeCAD (stage open)

### v2 (2026-12-07 night)

- **Key as geometry** (`forces.CamGeo`): the dowel sampled along its length on the key's own pose against the plate's
  back face as a 2-D height map (`features.cam_table`, `cam.npz`), so the key's tilt in its bore (`bore_*` joints,
  O-ring give along x), the dowel's tilt and offset, the tool's tilt act; friction along the turn is a bristle (a
  stalled key holds; smoothed Coulomb let it creep through the detent).
- **Build errors** on the card (`[errors]`): each coupling button head's depth and dome offset, key tilt, dowel
  tilt/offset, holder yaw/pitch. `atlas2.py` sweeps them one at a time and all together.
- **K per direction** (`stall_lock_N` 0.8, `stall_unlock_N` 1.8): free air opens and relocks mid-stroke (kfree).
- **Push-back** `locked_x`: elastic while the key holds the tool, gone once released (bench trial C), by the
  commanded height. **Holder rule** (`key.holder_unlock_N` 0.55, measured, not modelled): in its holder a locked
  key opens only past that push-back on the cell; the sim's holder does not load the key by itself.
- Fit (`calibrate.py`, 8 facts incl. free air and 42's bracket): 7/8 (the low ladder's lift rung reads ~-40 g, bench
  -66). Rides read 15-25 g less than the bench near the switch.

    uv run python -m dock.atlas2 all --n 40           # 1320 runs, ~7 min, all cores -> build/atlas/atlas2-all.json

What it can't say yet (the lab's Sim note): why the holder loads the key (the rule stands in), the push-back's
source (measured, not in the CAD), whether the rule holds riding low at the mate (the old macro).
