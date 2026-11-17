# LEDs

The extension sets the tool holder and UI LEDs from what it knows. `klipper/leds.cfg` has how each state looks (`_led_styles`); `TOOL_LEDS` redraws them and lists the states.

**The UI matrix** is a Pimoroni Unicorn HAT HD since 2026-11-11: 16 × 16 RGB on SPI0, a plain matrix (no plate). Klipper doesn't draw it: the extension exports what each part says (`printer.limn.leds`, `leds.py`; `lit`, `tools`, `tag`) and **dipanel** (disinfo `libs/dipanel`, `python -m dipanel.limn` on the Pi) draws it (`dipanel/limn/view.py`, looks in `styles.py`). Macros reach it through `[gcode_macro _UI]` (`prompt` 1: the amber triangle) and `M117` (scrolls by).

```
SSSSSSS.KKKKKK.L   S  the sign: red octagon stop, amber triangle look here (its ! blinks yellow),
SSSSSSS.KKKKKK.L      rounded box fine (green, a check: ready), busy (blue, its edge marching), plotting
SSSSSSS.KKKKKK.L   K  the key as built: the pinion's dowel turns 90° in the plate's slot;
SSSSSSS.KKKKKK.L      along it open (teal), across it locked (gold), grey not known (_K_STATE)
SSSSSSS.KKKKKK.L   L  LIT's load cell: force up the column, a flash on a touch, a dot scanning
SSSSSSS.KKKKKK.L      while it tares, a blue tip while armed
................
.HH.HH.HH.HH.HH.   H  holders 41-45: warm a pen home, green picked (amber: tag not read),
RRRRRRRRRRRRRRRR      blue the change's target, red failed, dim missing, amber to red drying
PPPPPPPPPPPPPPPP   R  the rail: marches while busy, fills with a plot's progress, a touch ripples it
PPPPPPPPPPPPPPPP   P  the stage, 16 x 7: one page at a time, sliding in (below)
```

With Klipper not ready its message scrolls by under a red octagon; without Moonraker a grey box marches. Calm and unchanged for 10 min, it dims. Film strips of every state: `python -m dipanel.limn --strip DIR`.

**The stage** shows, the first of: a message going by (bitocra7: `M117`, an activity starting, a tag failing, a plot starting); a tool change (the target's number, chevrons to or off the dock, the traffic light); the tag reader (a card, waves out: reading cyan, writing gold; in: listening for a pen held to it; a check: read, taken); an activity's icon with the tool's number (calibrate, probe, mesh, mark, wipe, the sheet full, a drop for pens drying); else slides: a plot's percent, its file, the carried tool and its pen in the tag's ink; idle, the carried tool and the clock.

| Where | State | Means |
|---|---|---|
| Dock strip, per holder | green | tool in its holder |
| | off | holder empty (its tool on the carriage, or missing), or holders unreadable |
| | red | the check at this holder failed |
| Fluidd tool buttons `T0`..`T4` | dot colour / highlight | green home, no dot empty, red failed / the carried tool (`tool_holder_macros` in `[limn]`) |
| UI digit | the tool's number: T0 (holder 41) shows 0 | |
| | blue, breathing | tool being changed |
| | amber / white | carried tool, tag not read / tag applied |
| UI traffic light (red, yellow, green) | red, yellow, green blinking, green | tool change: travelling, at the holder, leaving, done. Red blinking: failed, until the next change or `DOCK_RESET` |
| UI tag (top right) | blue blink / green / red blink | reading / applied / failed |
| | dim cyan, breathing / cyan, quick blink | listening for a pen held to the reader (a hand was on the holders) / a pen was scanned: into its holder now |
| | green / red blink | a holder took the scanned pen / it went in too late, or into two holders at once |
| UI stage, icons (blue, by turns with the tool's number) | chevrons closing in (> <) / an arrow down onto a line / a chevron down onto an uneven surface / an arrow right (the pen drawing) | calibrating / probing the pen / meshing / purging and marking |
| UI stage, icons (held) | amber ↔ over a line, breathing / the same, green | wipe the FSR sheet / wiped enough: take your hand off |
| UI stage, icons | amber arrow up off a line (take the sheet off), by turns with the tool's number | the test sheet is full: pens go on over its first slots. A new sheet, then `LRT_MARKS RESET=1` (the plot UI's *New sheet*) |
| | a diamond (a drop), amber to red, by turns with the drying pens' numbers | a pen is drying out |
| UI bottom row | blue, filling left to right | a plot's progress |
| UI alert (top left 4 x 4), most urgent first | red, fast then slow blink | a check failed or the holders can't be read (fast for the first 3 s) |
| | blue spinner, faster near the holder | tool change: travelling, at the holder, leaving |
| | cyan spinner | reading or writing a tag |
| | amber, breathing (2 s) | waiting for the FSR sheet to be wiped |
| | blue spinner, slow | calibrating, probing, meshing, marking |
| | green, quick blink | a tool change just went well |
| | amber blink, slowing down over 5 s | a hand was on the holders |
| | blue, breathing slowly | plotting |
| | amber, breathing | a tool is unaccounted for, the carried tool's tag failed, or the test sheet is full |
| | green, breathing | carrying a tool with its tag read: ready |
| | dim green, slow | all tools home |
| Holder, UI digit, UI alert | amber, orange, red, blinking faster; the alert's edge goes round red and amber | a known pen has been out of its cap too long: its pen's `dry` minutes in `plot/profiles/pens.toml` (fineliners 10, the Stabilo 88's dry-safe ink 240), else 10 min (`tool_dry_idle`). The clock only runs while the machine leaves the pens alone: a print, G-code running (a calibration, a homing) or a tool change stops it, and the pen on the carriage starts afresh while it draws; a paused print doesn't. It beeps as a pen gets worse and once a minute meanwhile (`tool_dry_beep`). `TOOL_DRY` shows the clocks, `TOOL_DRY RESET=1 T=41` restarts one (primed), `SILENCE=1` stops the beeps; taking the pen out by hand stops its clock |
