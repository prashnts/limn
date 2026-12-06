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
- `sweep.py`: the head moved along the docking axis, first contacts and what touches.
- `pyproject.toml`: the sim's own environment (`uv sync` here; MuJoCo, trimesh, scipy, fcl; Python 3.13).

Notes, plan and findings: the lab's limn/Sim note.
