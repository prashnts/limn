# The rack after the vacuum bed (2026-12-10)

The dock was taken off for the vacuum bed and put back. The 12-08 approach (dock-sim-20261208 `session.py`: an empty
head, K open, into the seated tool along X at pick Z and around it, 0.1 mm steps, to 95 g or a skip, re-home after
each pass) per slot from today's `_DOCK_TOOL` slots, the same tool (41's th7, a dry Stabilo 88) moved between slots
with `SWAP_HOLDER`.

    LIMN_PI_SSH=pi@<limn pi> PYTHONPATH=. uv run python notebooks/dock-recal-20261210/calib.py 43 --dz 0 0.3 -0.3

- Against 12-08's passes (X where the push passes -40 g): the rack sits ~0.15-0.3 lower (41 ~0.25, 42 ~0.15,
  43 ~0.3, 45 ~0.15: today's Z matches 12-08's Z + that), the wall's X as before (41 Z7.4: 174.4 / 174.7).
- Every pick and return worked with the 12-08 numbers (SWAP_HOLDER 41->42->43->44->45->41) but **43's pick**: K ran
  to its end, nothing clamped, at Z8.4 and Z8.1 (recovered: out, K open, G28 X Y). Today its passes at Z8.1 / 8.4 went
  in clean to X174.5-174.6 (the wall ~174.3), its pick X was 174.0 -> **43: pick X 174.6, pick Z 8.25** (picked).
- 44: Z8.2 / 8.5 rode up (+46..+53 g, stopped at X174.1) where 12-08's Z8.2 went in clean; its pick at 8.5 worked.
- 41's first pass at Z7.4 read +83 g from X168.2 (a one-off: again, the wall at X174.4, -96 g).
- Runs in `run/` (untracked).
