# Dock recalibration with the head cell (2026-11-08)

One test tool (slotted, pogo pads), moved by hand from holder to holder. No DOCK macros: my
own moves. LIT via Klipper (lit.py): + = nose pushed up. `xprof.py <holder> <y> <z> <x0> <x1>
[step] [limit_g]`: X steps of 0.5, stops at the limit or when the holder switch opens.
Data: `data/<holder>-*.txt`. Photos: ~/limn-shot/dock-cal-20261108/.

## Results

| T | holder | Y (macro) | Z (macro) | contact / lock X / hard stop | pickup | return |
|---|--------|-----------|-----------|------------------------------|--------|--------|
| 0 | 41 | **16** (16) | **7.3** (8) | wall 175 / **175.5** / ~176 | ok | ok, switch at 174 |
| 1 | 42 | **56.5** (56) | **8.05** (8) | wall 173.5 / **174** / 174 | ok | ok, switch at 173 |
| 2 | 43 | **96.5** (96) | **7.5** empty, **7.8** carried (8) | wall 174.5 / **175** / 175.5 | ok, out drags +96 g | at 7.5 +105 g on the lip; at 7.8 ok, switch 174.5, hard 175 |
| 3 | 44 | **136.5** (136) | **8.6** (8) | wall 175 / **175** / ~175.5 (-120 g) | ok | ok, switch at 173, smooth |
| 4 | 45 | **176.5** (176) | **7.5** (8) | soft 173.5-176.5 / **175.5** / 177 | ok, ≤ -14 g in | ok, switch at 175 |

Macro values (x stays 125, dx = lock X - 125, dy = dz = 0):

    tool_41: y 16    z 7.3   dx 50.5
    tool_42: y 56.5  z 8.05  dx 49
    tool_43: y 96.5  z 7.5   dx 50     (carried: 7.8 in/out)
    tool_44: y 136.5 z 8.6   dx 50
    tool_45: y 176.5 z 7.5   dx 50.5

Holder Z spread 1.3 mm (7.3-8.6), Y +0.5 except 41, lock X 174-175.5.

Carried vs empty: the hanging tool wants Z ~+0.3 at 43 (pulling out and returning). 41/42 were
fine carried at the empty Z (42 return +40 g). Idea: raise Z +0.3 after the lock, before leaving.

Lessons (2026-11-08): **K's switch says nothing about the lock**: K_UNLOCK twice (overdrive)
before probing, judge a pickup by the holder switch + ~-30 g carried. Stops at 60-120 g lose
X steps (belts): re-home X/Y after any stop, else the X numbers drift ~2-3 mm. Holder 42's
first runs were unhomed after stops and maybe with the key locked; its X (177) is suspect.
Holder 41: Z 7.55 drags (-), Z 7.1 walls (+), Y16 Z7.3 clean to 173, wall 175 → 176.

## How it reads (holder 42)
- Y off-centre: a hard wall 3-5 mm early (Y ≤ 55: X 167.5) or a rattle, ± swings and the tool
  knocked off its switch (Y ≥ 58). Clean band Y 55.75-57.25: centre 56.5.
- Z low (7.5-8): + wall at ~170.5, the nose hits the tool's lower part. Z high (9): -20..-35 g
  all the way, pressing on the tool. Z 8.5: ±13 g to 176, -10..-19 g pogo 176.3-177.5, hard
  stop ~177.8 (-120 g at 178.25).
- The tool moves in its cradle: after the knocks its face came 1.5-2 mm closer, and later
  passes seated it again. Each probe pass changes the next one.
- Camera (800x600 now, ~0.6 mm/px at the dock) said the opposite Y sign, ±1 mm: coarse only.
- Pickup: K_UNLOCK outside, in at F300 to 177 (-18 g), K_LOCK, out: -30 g carried, switch empty.
- Return: in carried ≤ 30 g, switch at 176.5, K_UNLOCK IN_HOLDER=1 at 177, out clean.

## Load-cell docking, always (notes for the talk after the 5 holders)
- Every dock = force-guarded X approach: stop/back off on a wall instead of a fixed dx; a
  wall before the expected X = off in Y or Z → retreat, step, retry (no crash, no lost steps).
- Signatures seen: early + wall = Z low; steady − = Z high; early wall/rattle = Y off; pogo
  soft zone then hard stop = seated. Lock where the pogo zone starts + ~0.7.
- Learn per holder: keep the measured X/Y/Z of each good dock (save_variables), nudge toward
  the clean band; the holders' tilt and cradle play make a fixed table drift.
- Seat checks: holder switch + carried weight (~-30 g with this tool) after pickup; ≈0 after
  return. A tool hanging wrong reads different.
- Speed: now ~0.5 s per 0.5 mm (Moonraker round trips). In Klipper: LIT touch line as an
  endstop (PA4) + a homing move toward X (like probing), or lit.py reacting to the stream
  in the reactor. Fast path F3000 to ~6 mm short, then the guarded crawl.
