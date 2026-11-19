# Rails vs motion (2026-11-19 night)

LIT's cell input opens (rails) on the first long fast run to the back after the head was far right in X:
a tool change (5/5) or X150 Y5 (2/2), then (0,0) -> (102,167) at Z6, 50 mm/s: the rail starts at X80-82 Y130-135
going out, 0.2-2.4 s; the repeats run clean. Dock corner X125 Y176 (0/4), a 30 s rest (0/4), the K motor
alone (0/2): none. No tool effect in the same move (tool 41 = empty carriage). The cable chain's fold.

ab.py (empty / t41, 5 round trips), ab2.py (dock corner, rest), ab3.py (tool changes), ab4.py (UNDOCK vs the
K motor), ab5.py (X150 Y5). LIT logs: limn-cell/ab*.jsonl on the Pi.
