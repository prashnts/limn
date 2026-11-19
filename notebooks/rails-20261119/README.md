# Rails vs motion (2026-11-19 night)

LIT's cell input opens (rails) on the first long fast run to the back after the head was far right in X:
a tool change (5/5) or X150 Y5 (2/2), then (0,0) -> (102,167) at Z6, 50 mm/s: the rail starts at X80-82 Y130-135
going out, 0.2-2.4 s; the repeats run clean. Dock corner X125 Y176 (0/4), a 30 s rest (0/4), the K motor
alone (0/2): none. No tool effect in the same move (tool 41 = empty carriage). The cable chain's fold.

ab.py (empty / t41, 5 round trips), ab2.py (dock corner, rest), ab3.py (tool changes), ab4.py (UNDOCK vs the
K motor), ab5.py (X150 Y5). LIT logs: limn-cell/ab*.jsonl on the Pi.

ab6.py: after the trigger (X150 Y5) the first run at 50 mm/s, 25 mm/s, accel 500, or along X150 then left: all
rail (11/12). Onsets X72-76 Y118-125 on the diagonal whatever the speed (slower: longer rails), the X150 route
at its turn (X150 Y167). Positional, not the jerk: a gentler move doesn't help; the settle run (one pass while
nothing is measured, ae1c2a2) does. The fix: slack / strain relief for the chain's far-right fold.
