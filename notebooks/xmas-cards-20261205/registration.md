# Registration: plotting over an inkjet print, and how well the pens land (2026-12-05)

The Christmas cards are printed first (soft or dark fills, Canon GX6100) and limn plots the lines over the print. The
print never lies exactly where the template says: the printer is ~1 mm off centre, the sheet is cut by hand and set in
the A5 frame by hand. So the tool camera finds four marks printed with the art, an affine fit takes the template onto
the bed, and every stroke goes through it. Two tests on a printed registration sheet tell how well it works, and what
the pens' XY calibration (the touch strip) adds or misses. Z needs no test: every pen touches the paper as it draws.

Scripts here: `register.py` (marks, fit), `peek.py` (the camera over a template spot), `plot_cards.py` (a card through
the fit), `measure.py` (plotted against printed crosses, from peek's pictures), `templates.py` (the sheets, the cross
plots). Pictures: `$LIMN_SHOTS/xmas-cards-20261205/registration/`.

## How it works

- **Marks**: ArUco 4x4 ids 40-43, 5 mm, printed with the art at machine (14, 173), (70, 173), (118, 140), (118, 16) when
  the half sits as the template says: where the tool camera sees them, outside the card. Every card and template half
  has the same four (`cards.MARKS`).
- **Find** (`register.py`): the empty head at Z8 over each mark, a fresh undistorted picture, the marker by its id
  (`plot/sheet_bed.Finder`, the Sheet tab's), the found centres to bed mm through the camera's calibration
  (lens + centre offset, `TOOLCAM_CALIBRATE`). ~40 s. Least-squares affine from the 4 marks (3 needed).
- **Plot** (`plot_cards.py`): the card's art layers, each colour to the holder whose tag has it, every point through the
  fit, then a normal live plot (each pen's XY from the touch strip, Z by touch).
- **Measure** (`measure.py`): the camera over a printed cross; the plotted cross is in the same picture, on it (red) or
  5 mm beside it (silver). The printed one by its circle (no plotted line touches it), the plotted one by its arms
  (each line's middle between its half-height edges, over the paper's local level: the picture's edge has a purple
  vignette). Both in one picture: the difference doesn't depend on where the head or the camera think they are.

## The fits

| sheet on the frame | marks off (mm)                  | turn       | scale (X, Y)     | rms (mm) |
| ------------------ | ------------------------------- | ---------- | ---------------- | -------- |
| a card half        | +0.8..+2.9, -0.9..+0.7          | ~0.5-0.8 ° | 1.0037, 1.0038   | 0.028    |
| T1 half            | -1.2..-1.5, +1.5..+2.0          | ~0.1-0.2 ° | 1.0036, 1.0040   | 0.016    |
| T1 half, again     | same                            | same       | 1.0041, 1.0041   | 0.023    |

The printer stretches the page ~0.4 % (0.5 mm over a card) about equally in X and Y; the hand placement adds up to 3 mm
and most of a degree. Blind, the lines would miss the print by that much.

## Test 1: Micron 01 red over the printed crosses

T1 half: 35 printed crosses (5 x 7, 20 mm apart, each in a 1.5 mm circle); the same crosses plotted in red through the
fit (`T1-reg-red`, holder 41, 474 s, 153 touches). Five measured, plotted - printed:

| cross (card mm) | dx (mm) | dy (mm) |
| --------------- | ------- | ------- |
| 10, 130         | -0.19   | +0.12   |
| 90, 130         | -0.16   | +0.13   |
| 50, 70          | -0.25   | +0.06   |
| 10, 10          | -0.25   | -0.05   |
| 90, 10          | -0.23   | -0.05   |
| mean (std)      | -0.21 (0.04) | +0.04 (0.08) |

The plot follows the print over the whole card: the spread is under 0.1 mm, so shift, turn and stretch are all taken
out. What is left is common to every cross: 0.21 mm toward -X, less than the line (0.25).

## Test 2: Posca PC-1MR silver beside them

The same T1 half, the Posca in a new holder (th7 + clamp v5) in the same slot, its crosses 5 mm right of the printed
ones so both show in one picture (`T1-reg-silver5`, 610 s, 154 touches). Plotted - printed - (5, 0):

| cross (card mm) | dx (mm) | dy (mm) |
| --------------- | ------- | ------- |
| 10, 130         | +1.08   | +0.34   |
| 90, 130         | +0.95   | +0.47   |
| 50, 70          | +0.99   | +0.51   |
| 10, 10          | +0.75   | +0.44   |
| 90, 10          | +0.97   | +0.54   |
| mean (std)      | +0.95 (0.11) | +0.46 (0.07) |

Again it follows the print (spread ~0.1, the thick 0.7 line measures less sharply), but it sits ~1 mm off.

## The pens' XY: what the strip does and doesn't do

Each live plot measures the carried pen on the A5 frame's touch strip (side touches on a square): `a` = where the head
must be for the tip to sit on the square. A pen's correction is its `a` against the *sheet's reference pen, the first
one measured* (`live.measure_xy`, `xy_ref`). Both runs had one pen, so that pen was its own reference: `d = (0, 0)`,
nothing corrected.

| pen             | strip `a` (mm)       | tip cone r | camera: plotted - printed |
| --------------- | -------------------- | ---------- | ------------------------- |
| Micron 01 red   | (101.395, 161.324)   | 0.08       | (-0.21, +0.04)            |
| Posca silver    | (100.626, 160.653)   | 0.40       | (+0.95, +0.46)            |
| silver - red    | tips (+0.77, +0.67) apart | | (+1.16, +0.42) apart        |

- On a blank sheet that is right: the pens agree with each other and nothing else counts. Over a print, each pen's
  absolute offset counts: the camera's frame (its centre was calibrated against a reference pen's crosses, 2026-11-28)
  against this pen's tip. Today: -0.2 mm (red) and +1.0 / +0.5 mm (silver).
- The strip and the camera agree on the red-to-silver difference within 0.4 / 0.25 mm. The Posca's tip is a valve on a
  spring: the strip's side touches push it sideways (its touches read a 0.40 mm cone, the Micron's 0.08), drawing
  doesn't. A stiff pen should agree better.

## Found on the way

- **Which sheet**: every printed half carries the same four marks, so the fit can't tell a card from a template. The
  first find ran on a card half left on the frame; a picture of the centre showed fills, not the T1 cross, nothing was
  plotted. Now: register, `peek.py 50,70`, then plot.
- **Purges on the paper**: the job's purge (8 prime lines after each pick) and paper purge (figure eights for a dry nib)
  lie on the A5 sheet (X45.5-76 Y105-113, X3-35 Y22-50): the first test drew them on the card's area. `plot_cards.py`
  moves both to the purge band over the card (Y151.5-168, X8-78; the print ends at Y149).
- **Stale fits**: a fit older than 20 min is refused (most likely another sheet's).
- **Small details**: the slicer left out the cards' snow dots, i's dots and little stars as too small for the pen;
  the card tools get `small = draw`, `dense = exact`.
- **Tags**: a bare `TOOL_PICK` didn't record the carried tool, so a tag written then wasn't filed under its holder (the
  plot kept the holder's old pen) and "empty head" checks passed with a tool on. `TOOL_PICK` / `TOOL_RETURN` now keep
  `currently_docked_tool` as `DOCK` / `UNDOCK` do (`8c09a4d`); `TOOL_SCAN T=` reads a holder's tag into the table.
- **Paper height**: the printed crosses sit up to 0.5 mm from where the fit (from the edge marks) puts them, most in the
  middle of the card. Plotted and printed move together there (they're in the same picture), so it's likely the camera
  seeing a card that bows (1 mm higher paper looks ~9 % bigger, and shifted if the lens isn't quite vertical), not the plot.

## Next

- Per-pen absolute XY for printed sheets: either the camera measures each pen once (crosses over T1, as here) and the
  offset goes on its tag (`TOOL_TAG_WRITE DX= DY=`), or the strip's reference becomes the camera's calibration pen
  (stored), so every pen's `d` is against the camera's frame instead of the sheet's first pen.
- A second stiff pen (a Micron) to split the red's -0.21 mm between the camera's centre and the pen.
- Flat paper (the vacuum bed) for the camera's view in the middle of the card.

## Camera scale: "beside" crosses are read off (2026-12-09)

A pen's crosses 5 mm beside the printed ones are measured in one picture at peek's 16 px/mm. That holds only at the
paper height the camera was calibrated at: on 2026-12-09 T1's printed circles (r 1.5 mm) read the pictures ~5 % small
(paper ~0.5 mm lower), so a 5 mm gap read ~0.25-0.5 mm short, along the offset's axis, more where the sheet sat lower.
Same pen twice (a Stabilo 88 re-picked, crosses at +5,0 then 0,+5): `measure.py --beside` said B - A = +0.54, -0.48
with a gradient over the card; the camera centred on each plotted cross (`../xyair-20261209/centred.py`, offsets in the
picture ~1 mm, the scale barely counts) said +0.13, -0.02, spread 0.06 / 0.05. The 12-05 red test ("over", no offset) is
not affected; the silver one (+5, 0) may be by ~0.25-0.5 in X. `camxy.py` measures beside: centre on each cross instead.

