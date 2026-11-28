# Limn - what is on each bed, and where
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# The Dock reads the bed id from its ID resistor (see micropython/lrt_dock_mcu.py).
# Coordinates are plotter coordinates in mm. Heights are raw machine z (no
# mesh applied), like the moves the routines make.

PANEL_ZHOME = 9     # travel height over the beds
PAPER_ZHOME = 6     # travel height over the paper

REFERENCE_TOOL = 45     # T4: the beds are calibrated with it, its tag says so (REFERENCE=1)

# No bed on the plotter: the whole bed, as [bed_mesh] in printer.cfg has it.
NO_BED_MESHES = [{'profile': 'default'}]

# Test marks (marks.py) stay inside the lrt_paper mesh, short of the tool holders
# and the tag reader, and are only drawn with offsets like these on the tag.
MARKS_MAX_X = 110
TOOL_MAX_DXY = 5            # mm, |dx| and |dy|
TOOL_DZ = (-0.5, 3.0)       # over the probe's z, the reference tool is ~1.0

# No ID read (no resistor, no bed MCU): the basic bed is assumed. The paper is held; a bare
# plotter is the operator's error.
DEFAULT_BED = 'BED_A5'

BEDS = {
    # The basic bed: the A5 paper frame (Limn-A5-Paper-Frame-Base v1.step), no pogo pins, no
    # sensor. A5 sheet clamped under it (window 141 x 203); its touch strip sits on the frame in
    # a notch of the window. Placed turned 180 degrees: square A (frame -30.1, -66.5) surveyed at
    # X99.98 Y160.12 (plot-data/xy/strip.json, 2026-11-17), so X = 69.88 - fx, Y = 93.62 - fy.
    # `paper`: the window; `edge`: mm kept off its walls (3 mm frame, a pen's 45 degree cone);
    # `cutouts`: frame inside the window, `top` mm over the paper (top 0: paper kept for something
    # else, nothing drawn, travels cross it); `low_areas`: where a carried pen may go under
    # carried_safe_z (Klipper's guard): the window up to X125 (the dock's approach line: a carried
    # tool clear of the docked ones; was 130, 2026-11-28), with the strip, to Y172 (the reach: holder
    # 45 is at Y176.5). The notch side past Y150, left of the strip, is the purge band (PRIME_PEN's
    # rows, klipper/prime.cfg: X12-79.5, Y153-170). Every rect is (x0, y0, x1, y1).
    'BED_A5': {
        'sensor': None,
        'paper': (-0.62, -7.88, 140.38, 195.12),
        'edge': 3.0,
        'cutouts': [{'name': 'A5 frame: touch strip', 'rect': (82.48, 151.42, 140.38, 195.12), 'top': 3.0},
                    {'name': 'purge band', 'rect': (3.0, 153.0, 79.48, 192.12), 'top': 0.0}],
        'low_areas': [(0, 0, 125, 168), (0, 168, 82.48, 172)],
        'meshes': [{'origin': (5, 5), 'size': (120, 140), 'profile': 'lrt_paper', 'probe_count': '4,6'}],
    },

    # Resistive touch panel.
    'BED_3': {
        'sensor': 'rtp',
        'meshes': [
            {'origin': (5, 100), 'size': (110, 75), 'profile': 'lrt_paper', 'probe_count': '3,3'},
            {'origin': (25, 35), 'size': (60, 50), 'profile': 'lrt_panel', 'probe_count': '3,3'},
        ],
        # Centres of the + of the test marks, row by row; `arm`: length of each line.
        'marks': {'nx': 6, 'ny': 3, 'xrange': (20, 100), 'yrange': (120, 150), 'arm': 4},
        'rtp': {
            'z_park': PANEL_ZHOME,
            # Reference grid, probed with the probe (the carriage empty) and with the reference tool.
            'grid': {'nx': 4, 'ny': 3, 'xrange': (30, 90), 'yrange': (42, 65)},
            'paper_grid': {'nx': 4, 'ny': 4, 'xrange': (30, 90), 'yrange': (110, 160), 'z_park': PAPER_ZHOME},
            # Three points for the raw -> plotter transform (Atmel AVR341).
            'touch_points': [(100, 52), (65, 40), (25, 70)],
            'touch_samples': 4,     # probes per touch point
            'ref_samples': 2,       # accepted probes per grid point, reference tool
            'tool_samples': 3,      # accepted probes per grid point, other tools
            'max_spread': 5,        # mm, readings of one probe further apart are retried
            'tool_points': 12,      # grid points probed for a tool, in random order
        },
    },

    # One FSR array, on the chain Dock -> hop 1.
    'BED_5': {
        'sensor': 'fsr',
        'meshes': [
            # Not to y 59: the sheet's edge (the array ends at 59.6), its row probed 0.2mm
            # under the rest while the pen found the sheet flat there to 0.02, and the taps
            # that follow the mesh went 0.07 out around col 1 (2026-10-07)
            {'origin': (111, 40), 'size': (7.5, 17), 'profile': 'lrt_fsr', 'probe_count': '4,5'},
            {'origin': (0, 30), 'size': (93, 130), 'profile': 'lrt_paper', 'probe_count': '4,6'},
        ],
        # The sheet (marks.py, geometry.sheet_layout; LRT_MARK draws by hand, LRT_MARKS RESET=1 on a
        # new sheet). Each pen purges, then draws its test mark. The mark is a └ at one point and
        # a ┐ at the next; the next pen's └ there makes a + with it, whose steps show the two
        # pens' offsets apart. `area`: the lrt_paper mesh less TOOL_MAX_DXY all round, so a pen
        # with any offset stays on it. Marks on a `step` grid down Y from the top-left corner as
        # the IR Top camera sees it (high X, high Y, by the dock), then on the grid shifted half a
        # step: 70 + 54. `ticks`: beside each └, one tick per holder number (41: 1 .. 45: 5).
        # `purge`: an L along the low X and low Y edges, `share` of the area (13mm wide here):
        # each pen a full-length line down each band and a circle in their corner, lines `pitch`
        # apart then halfway between (25), the circles `ring_pitch` from `r_min` then halfway (21),
        # `gap` from the marks.
        # Full (either): the pens go on over the first slots, the UI says the sheet is full.
        'marks': {'area': ((5, 35), (88, 155)), 'step': 10, 'arm': 3, 'ticks': True,
                  'purge': {'share': 0.25, 'pitch': 1.0, 'ring_pitch': 0.5, 'gap': 3, 'r_min': 1.0}},
        # The wipe area (marks.py): off the paper towards the dock, where a pen is primed (a
        # short zigzag, TOOL_PREPARE PRIME=1 and TOOL_PRIME) before it plots, and where the test
        # mark of a pen probed mid-plot goes (the paper has the plot on it). Slots `nx` across X
        # and `ny` along Y, used one after another and remembered per placement of the bed like
        # the test marks (lrt_wipe); full, LRT_WIPE RESET=1 once it has a fresh pad. Drawn as the
        # marks are: the pen at Z1 with the lrt_paper mesh, which holds its edge's heights past
        # X93: the pad has to sit level with the paper's edge. A placeholder (2026-10-10), not
        # measured on the plotter yet: `enabled` once it is.
        'wipe': {'enabled': False, 'origin': (96, 40), 'size': (12, 120), 'nx': 2, 'ny': 15},
        'fsr': {
            'z_park': PANEL_ZHOME,
            # origin: outer corner of cell (row 0, col 0); col_dir / row_dir:
            # plotter direction of increasing col / row. Check with LRT_FSR_Z
            # that the cell you aim at is the one that lights up. Mapped with
            # light presses on 2026-09-28 (the cols run towards -Y), to ~0.5mm.
            # dead_rows: rows never read. None: on the new sheet (2026-10-07) row 3 answers
            # like the others (230-490 pressed), it only lifts more with presses up its column
            # (~0.35 of them, rows 0-2 ~0.15) and reads 30-50 with the pen over the sheet. On
            # the old sheet it lifted to ~500 with any press in its column: dead then.
            # The new sheet sits ~1mm further +X and ~0.15mm +Y than `origin` (a light-tap map,
            # ~/limn-shot/fsr-2026-10-07-new-sheet-map.png); its columns 4-7 didn't answer
            # (presses there read as (3, 0)): its ribbon, to check before the origin is set.
            # faulty_cols: columns never read, like the dead rows. None on a fresh sheet:
            # after a swap LRT_FSR_SURVEY finds the faulty cells of this one (and the aim).
            # The sheet before (2026-09 to 10-07, a glue void from its transfer) had cols 3
            # and 4 faulty and its aim at col 6.3: the tests keep it as OLD_SHEET.
            # crosstalk_rows: a press in a column lifts row 0 too, less; with a
            # fine tip split on an edge, as much as the pressed cells (fsr.py, touched).
            # lifted_rows: row 3 (no series resistor) reads 30-65 with any press up its
            # column, as much as a fine tip's own cell: never the tip under `sure` while
            # another row of the column answers (locate named (3, 4) for (1, 4), 2026-10-12).
            # lifted_cols: col 0 the same along its row: (1, 0) read 86-110 under presses on row 1
            # and outread (1, 3), (1, 7), so the survey of 2026-10-13 called them faulty.
            # aim: (row, col), in cells from the origin, where the tip first
            # comes down (fsr.py, locate). Mid cell, so a tool that is about
            # right lands clear of the dead zones. A tool whose tip is further
            # off than the array reaches from there is not found: here -3.75..
            # +3.75mm in X (rows 0-2), -6.25..+13.75mm in Y (8 cols). This machine's pens
            # (tips ~2mm off in X and Y) come down around (2, 4). A survey moves it onto a good
            # cell of the sheet there is (judge_survey).
            'arrays': [
                {'hop': 1, 'origin': (111.0, 59.6), 'col_dir': (0, -1), 'row_dir': (1, 0), 'aim': (1.5, 5.5),
                 'dead_rows': (), 'faulty_cols': (), 'crosstalk_rows': (0,), 'lifted_rows': (3,), 'lifted_cols': (0,)},
            ],
            'pitch': 2.5,
            # z and the edges on the sheet's strong cells (a survey warns when one of them is
            # weak or faulty on the sheet there is). The survey of 2026-10-09 (0.04/0.08mm in):
            # (1, 6) 165/216, (2, 6) 136/168, (1, 7) 159/201, (2, 5) 176/196, (3, 5) 161/186,
            # (1, 3) 165/201, (1, 4) 154/187. Until 2026-10-11 all on (1, 1) 56/72 and (1, 2)
            # 40/56, two of the weakest: the Stabilo never reached press_strength by 0.2mm there.
            'z_cell': (1, 1, 6),                # hop, row, col used for z
            # hop, (row, col) of a cell, (row, col) of its neighbour. The rows
            # run along X here: an edge between rows gives X, between cols Y.
            # Two borders an axis, averaged (fsr.py, measure): one cell's ripple or a stray
            # tap counts half, and the two disagreeing shows in the sigma.
            'x_edges': [(1, (1, 6), (2, 6)), (1, (2, 5), (3, 5))],
            'y_edges': [(1, (1, 6), (1, 7)), (1, (1, 3), (1, 4))],
            # Where a tool can touch, over the probe's z (like DZ on the tool
            # tags; the reference tool is ~1.0). The jog starts above the top
            # and never goes below the bottom.
            'tool_z': (-0.5, 3.0),
            'step': 0.1,            # mm, coarse z steps: a step can go this far past contact before it is seen
            'confirm': 5,           # fine steps on past a touch at most: it must grow by then, or it was a reading in the air
            # mm off every dz the FSR writes to a tag, the reference's and the pens' alike (DZ_TRIM=):
            # contact is where the sheet starts to rise, and the reference at Z1 there drew nothing
            # (2026-10-09). A guess to tune with the test marks: more, every pen presses deeper.
            # 0.3: the user's choice for the Stabilo on 2026-10-09 (dz 0.31, its marks complete).
            # 0.1 until 2026-10-11, when the Stabilo's mark at dz 0.52 (touch 0.620, trim 0.1)
            # didn't touch the paper; pens probed without DZ_TRIM= got 0.1 meanwhile (act-9).
            'dz_trim': 0.3,
            'back_off': 0.4,        # mm up after finding contact: clear of it, a tip on an edge registers ~0.2 deep
            'approach': 0.1,        # mm over a known contact: fast down to there, JOG_SPEED below (edge taps, z repeats)
            'fine_step': 0.02,      # mm, fine z steps
            'settle': 0.08,         # s, after a move before reading (one FSR frame + the link)
            'alive': 0.25,          # s, no frame from the array for this long: stop
            # The strengths below are for the sheet with its 47k loads (2026-10-09, `fsr_load`): ~5x
            # less than before at a depth. 0 at rest; a Stabilo on (1, 1) ~45 at first touch, ~65 at
            # 0.05mm, ~135 at 0.1, ~200 at 0.2, flat ~230 from 0.25 (the Z axis lifts in its play,
            # 2026-10-11, ~/limn-shot/acc-2026-10-11.jsonl); a Micron 01 0-80 at 0.1 (act-9). Before
            # the loads: respond 150, early 60, sure 450, press_limit 950, press_strength 450,
            # locate_strength 180.
            'respond': 60,          # strength (0..1000) that counts as touched
            'early': 30,            # coarse descents stop at this, then fine steps to `respond`; the
                                    # survey sets it from the noise at rest (30 on 2026-10-09)
            # A press lifts the other rows of its column too, row 3 (no series
            # resistor on its ADC line) to ~530 while the pressed cell is ~880:
            # A press also lifts the rest of its row: with a fine tip pressing weakly
            # (a Micron on (1,5) at 355) (1,3) read 259, 0.73 of it, 2026-09-29.
            'dominance': 0.9,       # a cell responds only this close to the strongest
            'sure': 150,            # another cell this strong: the tip is there, not crosstalk
            'press_limit': 600,     # strength that means pressing too hard: lift now (~2.5x the most seen)
            # The XY taps press past contact until the cell reads press_strength,
            # `press` mm at most (fsr.py, press_depth): a felt tip ~0.05mm, a fine
            # one up to 0.3. Deeper only adds force, and 0.3mm taps with a Stabilo
            # (~670) left marks on the sheet, 2026-09-29.
            'press_strength': 120,  # a Stabilo by ~0.1mm; a fine tip goes the whole cap (ext/limn TAP_PRESS)
            'locate_strength': 70,  # locate's taps: enough to tell the cell
            'locate_taps': 8,       # taps around locate's cell at most, to find the tip's (fsr.py, _find_cell)
            'locate_reach': (1.5, -1.5),    # rows either way locate also comes down at, by turns (fsr.py, locate)
            'reach_after': 0.3,     # mm past where the reference touched, with no answer, before it does
            'identify': 0.06,       # mm past contact at least for locate's tap: past the first-touch crosstalk
            'press': 0.3,           # mm below contact for the XY taps, at most, when nothing else says
                                    # (ext/limn: the pen's own press, pens.toml; PRESS=)
            'prior_margin': 0.4,    # mm below an expected contact z the search may go
            # The taps follow the sheet with this mesh (the moves are raw, no mesh):
            # it drops ~0.05mm per mm towards -Y, a fine tip lost 0.25 of its 0.3mm
            # press over a 5mm search on 2026-09-28.
            'surface_mesh': 'lrt_fsr',
            # Between two pens the sheet is wiped (fsr.py, wait_clean): the carried
            # pen parks at `park`, over the paper and clear of the holders, until
            # presses on `wipe_cells` cells are seen and then `quiet` s without any.
            'clean': {'park': (60, 100), 'wipe_cells': 3, 'quiet': 2.0, 'timeout': 600},
            # The edges: taps `sweep[0]` apart over three cells' width, then `sweep[1]` apart
            # within `sweep[2]` of the border they show (fsr.py, find_edge and border)
            'sweep': (0.25, 0.05, 0.4),     # (0.5, ...): ~30 taps a pen fewer, less sure on a patchy sheet
            'off_cell': 0.02,       # mm less sure of a contact z another cell answered first for
            'max_sigma': 0.15,      # mm: a pen measured less sure than this is written, but said as rough (probe_tool)
            # Borders an axis, at random each time (fsr.py, pick_edges): the reference's, and a pen's of
            # the reference's. More cells pressed, less of each; one border's own error averages out.
            # x_edges / y_edges above: LRT_FSR_MEASURE and the survey only.
            'edges': (4, 4),        # a pen on all of the reference's: more borders, a smaller sigma
            'repeats': 3,           # z measurements, median
        },
    },
}
