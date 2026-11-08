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

## Two-stage lock ladder (holder 45, slotted test tool, no pogo force)
`ladder.py`: grab = the macro's nudge + push 0.3 + K_LOCK; second lock A air (X160), B holder
at lock X, C lean +0.5, D half out (-3.5), F lean to -45 g; return at its own Z, stepping in
until the switch, unlock x2 (+0 or +0.5 deeper). Paths: the config's (X125, then X only).
- 13/13 pickups; 11 returns by the script, 2 (A, while finding the return Z) by hand. Lock 1 pulls ~-14 g (key grabs); lock 2 in air barely shows (+2 g).
  D (half out) pulls +16 g: the key draws the tool in.
- After the full lock the tool sits ~0.5-1 deeper and rides the holder's front lip on return:
  +70..+115 g rel. carried from X166 at Z7.5; Z7.7/7.9 never reach the switch (wall at 174.5).
- Smooth returns (+6..+50 rel.) in 2/13 (both C); force lean F at -45 g: 0/3. The cause is
  something else (tool twist on the key?). Unlock +0.5 deeper: no visible change on this tool.
- Data: data/ladder-*.jsonl (LIT_LOG 100 Hz + trapq), data/ladder-45.out (per-cycle summary).
- Side camera (overhead cam moved to the dock's end, 2026-11-08): `penangle.py` = the Stabilo's
  tilt by colour, ±0.1°. In holder +0.25°; grabbed and carried in air -0.9..-1.3°; lock 2 pulls
  it to the head's seat -0.2..-0.45° (in air or in the holder alike). Fully locked returns ride
  the front lip +40..+90 g and close the switch hard (A at 175.25, -147 g): the ~0.5° holder/head
  mismatch is the dock's margin. Pogo test next: tape the tool's slots, rerun A vs C.
- Pogo (tool slots taped, polyimide), 1 C + 5 A + 5 C, 11/11 picked and home, no drops: grab
  -52..-64 g (slotted -8..-26). Pose after lock 2: A (air) +0.03 ± 0.28°, C (holder) -0.40 ±
  0.09° = the slotted seat. Returns C ~15 g gentler; unlock in C -21..-40 g (pogos push the tool
  home). **Pogo tools: second lock in the holder, leaning.** One tape stiffness, holder 45 only.

## In the extension (2026-11-08)
`ext/limn/docking.py` (tests: `ext/tests/test_docking.py`, a simulated holder with these shapes):
TOOL_PICK / TOOL_RETURN are DOCK's / UNDOCK's moves when `_DOCK_HOME` engine is 'ext' (else
`_DOCK_TOOL_MACRO`, the old moves); lock 2 by `second_lock` (auto: TOOL_ID → holder). DOCK_CALIBRATE
(TOOL_HOLDER_CALIBRATE): coarse Y ±2, Z climb, Y band ±1, a 0.25 pass for the lock X (deepest
≤ 70 g, ≤ 1.5 past contact), a pickup + return for the carried Z; saved as `dock_holders`.
An approach scores reach − mean|g|/20 (holder 42: Z8.05 > Z8.5 > Y55.5).

## First DOCK / UNDOCK by the extension (holder 45, slotted test tool)

![dock-45](dock-45.png)

`plot_dock.py`. DOCK 40 s: travel 3.7, K open x2 8.8 (unknown after a restart; skipped after an
UNDOCK), in + 7 guarded steps 5.0 (0.4 s each: the holder read over LIT), grab + ID 4.3, out 1.7,
lock 2 in the air 4.8, tag read 4.4, G28 7.4. UNDOCK 21 s.
Key points of holder 45: empty head clean to X171; carried, the lip ride starts at X162 (+70 g
rel.), +93 at 172-174, switch at 175; carried weight -20 g (-30 in the morning).
Toward speed (user): unguarded moves, the force read at a few key points per holder (from such a
graph, once); probe lines later; return = into the switch and unlock (the magnets pull the tool
home), done; G28 after pickup kept for now (HOME=0 later, once steps aren't lost).
Calibration passes skipped an X step at each 50 g wall (user heard it): 40 g guard, re-home after
any contact > 25 g.

## DOCK_CALIBRATE T=45 (2026-11-08 evening, slotted tool)
12 passes + a pickup and a return: **Y176.5 Z7.4 lock X175.25, carried Z7.4** (hand-found in the
morning: Y176.5 Z7.5 lock 175.5). Coarse Y skipped 177.5/178.5 (axis max 177); Y175.5 knocks the
tool every time; Z7.3 pushes up (+32 g), Z7.6/7.7 press down and knock, Z7.4 best (to X177.5).
Proof: switch at 175, ride 125 g. Force log `data/cal-45-3.jsonl`.

## Macro vs extension, holder 45 (2026-11-08 evening)
Time at X ≥ 160 / peak g / deepest X: DOCK ext 9.2 s, +69/-86, 175.55; macro 5.3 s, +34/-122,
175.80. UNDOCK ext 12.6 s, +132/-45, 175.00; macro 5.2 s, +85/-155, 175.50. Whole: DOCK 29.4 s
both; UNDOCK macro 11.7, ext 18.1 (its 2nd unlock: 3.2 s). The macro rams the hard stop (the
-120..-155 g that skip X steps, hence its G28); the extension stops at the switch, slower. Next:
the macro's continuous moves + checks at key points, stop at the switch/wall, unlock twice only
when K is unknown; lock deeper + a slow first few mm after lock 1 (user: the grab was lucky).
