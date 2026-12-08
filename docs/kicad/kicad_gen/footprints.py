# Limn KiCad generator - footprints for the modules (limn.pretty), for a perfboard layout
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# Pads on the 2.54 mm grid, top view (the module's components up). Pad numbers = the symbols' pin
# numbers (boards.py). Outlines are approximate (from photos): the pads are what counts.

def _font(size=1.0):
    return f'(effects (font (size {size} {size}) (thickness {size * 0.15:.3f})))'


# castellated pads (kind: dx, dy, w, h): 1.5 wide on 2.54 (1.04 gaps for the 0.5 pen), 1.0 under the module's edge
CAST = {'castL': (-0.9, 0, 3.0, 1.5), 'castR': (0.9, 0, 3.0, 1.5), 'castB': (0, 0.9, 1.5, 3.0),
        'castL5': (-1.9, 0, 5.0, 1.5), 'castR5': (1.9, 0, 5.0, 1.5), 'castB5': (0, 1.9, 1.5, 5.0),   # 3 mm out
        'castL35': (-1.15, 0, 3.5, 1.5), 'castR35': (1.15, 0, 3.5, 1.5)}                               # 1.5 mm out


def _fp(name, descr, ref_at, pads, outline, texts=(), smd=False, model=None, extra=()):
    x1, y1, x2, y2 = outline
    out = [f'(footprint "{name}"', '\t(version 20241229)', '\t(generator "limn_gen")', '\t(layer "F.Cu")',
           f'\t(descr "{descr}")',
           f'\t(property "Reference" "REF**" (at {ref_at[0]} {ref_at[1]} 0) (layer "F.SilkS") {_font()})',
           f'\t(property "Value" "{name}" (at {ref_at[0]} {y2 + 1.5:.2f} 0) (layer "F.Fab") {_font()})',
           f'\t(attr {"smd" if smd else "through_hole"})']
    for layer, w in (('F.SilkS', 0.12), ('F.Fab', 0.1)):
        out.append(f'\t(fp_rect (start {x1} {y1}) (end {x2} {y2}) (stroke (width {w}) (type solid)) (fill no) (layer "{layer}"))')
    out.append(f'\t(fp_rect (start {x1 - 0.25:.2f} {y1 - 0.25:.2f}) (end {x2 + 0.25:.2f} {y2 + 0.25:.2f}) '
               '(stroke (width 0.05) (type solid)) (fill no) (layer "F.CrtYd"))')
    for x, y, s, size in texts:
        out.append(f'\t(fp_text user "{s}" (at {x} {y} 0) (layer "F.Fab") {_font(size)})')
    out.extend(extra)
    for num, x, y, kind in pads:
        if kind == 'smd':           # a connector on the module (no hole): the cable, not soldered
            out.append(f'\t(pad "{num}" smd rect (at {x} {y}) (size 1 1) (layers "F.Cu" "F.Mask"))')
        elif kind in CAST:          # a castellated hole soldered flat: a pad from under the edge, out past it
            dx, dy, w, h = CAST[kind]
            out.append(f'\t(pad "{num}" smd rect (at {round(x + dx, 2)} {round(y + dy, 2)}) (size {w} {h}) '
                       '(layers "F.Cu" "F.Paste" "F.Mask"))')
        elif kind == 'wire':        # a fine wire up through the board, soldered on a big pad: the hole at one end
            out.append(f'\t(pad "{num}" thru_hole rect (at {x} {y}) (size 1.7 4.0) (drill 0.8 (offset 0 1.0)) '
                       '(layers "*.Cu" "*.Mask"))')
        elif kind == 'flat':        # a plated hole soldered flat from above: a round pad under it
            out.append(f'\t(pad "{num}" smd circle (at {x} {y}) (size 1.7 1.7) (layers "F.Cu" "F.Paste" "F.Mask"))')
        elif kind == 'pogo':        # a pogo pin's flat base (D 2.0) soldered on
            out.append(f'\t(pad "{num}" smd circle (at {x} {y}) (size 2.4 2.4) (layers "F.Cu" "F.Paste" "F.Mask"))')
        elif kind == 'slot':        # a flat solder tab through a slot
            out.append(f'\t(pad "{num}" thru_hole oval (at {x} {y}) (size 1.2 2.0) (drill oval 0.6 1.4) (layers "*.Cu" "*.Mask"))')
        elif kind in ('npth', 'm25', 'tie'):   # a mounting hole, M3 or M2.5; a cable tie's hole (a perfboard hole)
            d = {'npth': 3.3, 'm25': 2.7, 'tie': 1.0}[kind]
            out.append(f'\t(pad "" np_thru_hole circle (at {x} {y}) (size {d} {d}) (drill {d}) (layers "*.Cu" "*.Mask"))')
        else:
            shape = 'rect' if num == '1' else 'circle'
            d, size = (1.3, 2.4) if kind == 'big' else (1.0, 1.7)
            out.append(f'\t(pad "{num}" thru_hole {shape} (at {x} {y}) (size {size} {size}) (drill {d}) (layers "*.Cu" "*.Mask"))')
    if model:                       # (file, offset): the module's STEP in limn.3dshapes, offset in mm, y up
        f, (ox, oy, oz) = model
        out.append(f'\t(model "${{KIPRJMOD}}/limn.3dshapes/{f}" (offset (xyz {ox} {oy} {oz})) (scale (xyz 1 1 1)) (rotate (xyz 0 0 0)))')
    out.append(')')
    return '\n'.join(out) + '\n'


P = 2.54


def ads1220_module():
    # top view: DRDY..DGND down the left (1-8), AGND..AIN0 up the right (9-16), rows 0.7" apart
    left = ['DRDY', 'MISO', 'MOSI', 'SCLK', 'CS', 'CLK', 'DVDD', 'DGND']
    right = ['AIN0', 'AIN1', 'AIN2', 'AIN3', 'REFN0', 'REFP0', 'AVDD', 'AGND']
    pads = [(str(i + 1), 0, round(i * P, 2), 'th') for i in range(8)]
    pads += [(str(16 - i), round(7 * P, 2), round(i * P, 2), 'th') for i in range(8)]
    texts = [(2.2, round(i * P, 2), n, 0.6) for i, n in enumerate(left)]
    texts += [(round(7 * P - 2.4, 2), round(i * P, 2), n, 0.6) for i, n in enumerate(right)]
    return _fp('ADS1220_module', 'ADS1220 breakout (purple, Wolles Elektronikkiste type), 2 x 8 pins, rows 17.78 mm '
               'apart, top view; pads = the symbol pins (DIP order)', (8.89, -3.0), pads, (-1.8, -1.8, 19.6, 19.6), texts)


def pro_micro_rp2040():
    # top view, USB-C up: 1-12 down the left, 13-24 down the right, rows 0.6" apart; 29 = the USB-C
    pads = [(str(i + 1), 0, round(i * P, 2), 'th') for i in range(12)]
    pads += [(str(i + 13), round(6 * P, 2), round(i * P, 2), 'th') for i in range(12)]
    pads.append(('29', round(3 * P, 2), -4.0, 'smd'))                     # the USB-C (a marker, on the connector)
    # underneath, at the USB-C edge (SparkFun's photo, ~/limn-shot/limn_pcb_lit/18288-...-04.webp): four pads
    # ~1.69 apart, centred between the rows: G, D+, D-, V from the TX side (top view). Wires: D+ 30, D- 31
    pads += [('30', 6.77, -2.09, 'smd'), ('31', 8.47, -2.09, 'smd')]
    pads.append(('32', 14.8, -2.54, 'smd'))     # DO: the onboard pixel's data out, a pad at the RAW corner (photo)
    pads += [(str(25 + i), round(3.81 + 2.54 * i, 2), 29.4, 'smd') for i in range(4)]   # the Qwiic (not wired)
    texts = [(round(3 * P, 2), 1.0, 'USB-C', 0.8), (round(3 * P, 2), 27.6, 'Qwiic (not wired)', 0.6),
             (5.08, -0.6, 'G', 0.5), (6.77, -0.6, 'D+', 0.5), (8.47, -0.6, 'D-', 0.5), (10.16, -0.6, 'V', 0.5)]
    return _fp('SparkFun_Pro_Micro_RP2040', 'SparkFun Pro Micro RP2040 (DEV-18288), 2 x 12 pins, rows 15.24 mm apart, '
               'top view; pad 29 = the USB-C, 30/31 = D+/D- underneath (wires; G D+ D- V at the USB-C edge, ~1.69 apart), 25-28 = the Qwiic (connectors, not soldered)', (7.62, -4.5), pads, (-1.27, -2.54, 16.51, 30.48), texts)


def mini_buck():
    # the user's mini 3 A buck: 11 x 7 perf dots, a terminal in each corner (top view, as the photo)
    pads = [('1', round(10 * P, 2), 0, 'big'), ('2', round(10 * P, 2), round(6 * P, 2), 'big'),
            ('3', 0, 0, 'big'), ('4', 0, round(6 * P, 2), 'big')]
    texts = [(22.0, 0, 'IN+', 0.8), (22.0, round(6 * P, 2), 'IN-', 0.8), (3.4, 0, 'OUT+', 0.8),
             (3.4, round(6 * P, 2), 'OUT-', 0.8), (12.7, 7.62, 'set the 5 V jumper', 0.8)]
    return _fp('Mini_buck_3A', 'Mini 3 A adjustable buck module (default 1.25 V, jumpers 1.5/1.8/2.5/3.3/5 V), '
               '11 x 7 dots on 2.54 mm, terminals in the corners', (12.7, -3.0), pads, (-1.27, -1.27, 26.67, 16.51), texts)


def pololu_slide_switch():
    # the user's map, seen from the BACK with the switch head to the left:
    #   top    Sw0 Sw1 GND GND VOUT VOUT      middle (vertical): Sw0 Sw1 ON (for an external switch: not used)
    #   bottom  -  ON  GND GND VIN  VIN       rows 6 dots apart (12.7 mm)
    # mirrored here into the top view (KiCad's), so the head faces right. Pad numbers = the symbol's:
    # VIN 1, ON 2, GND 3, VOUT 4; Sw0/Sw1 unnumbered (no net).
    top = ['4', '4', '3', '3', '', '']             # VOUT VOUT GND GND Sw1 Sw0
    bottom = ['1', '1', '3', '3', '2', None]       # VIN VIN GND GND ON (no pin)
    pads, n = [], 0
    for row, y in ((top, 0), (bottom, round(5 * P, 2))):
        for i, num in enumerate(row):
            if num is not None:
                pads.append((num, round(i * P, 2), y, 'th'))
    names = (['VOUT', 'VOUT', 'GND', 'GND', 'Sw1', 'Sw0'], ['VIN', 'VIN', 'GND', 'GND', 'ON', ''])
    texts = [(round(i * P, 2), y + d, nm, 0.5) for (row, y, d) in ((names[0], 0, 1.6), (names[1], round(5 * P, 2), -1.6))
             for i, nm in enumerate(row) if nm]
    texts.append((6.35, 6.35, 'slide at OFF (head ->)', 0.6))
    return _fp('Pololu_Mini_MOSFET_Slide_Switch', 'Pololu Mini MOSFET Slide Switch (#2810/#2811), 0.6 x 0.6 in, '
               'top view (mirrored from the back); the middle Sw0/Sw1/ON holes not drawn', (6.35, -3.0), pads,
               (-1.27, -1.27, 13.97, 13.97), texts)


def rp2040_zero(tiny=False):
    # top view, USB up; Waveshare's numbering (boards.RP2040_ZERO_PADS): GP0-GP8 = 1-9 down the right, GP9-GP13 =
    # 10-14 along the bottom (right to left), GP14/15, GP26-29 = 15-20 up the left, then 3V3 21, GND 22, 5V 23;
    # 24 = the USB (Zero: its USB-C; Tiny: the FPC to its adapter). Holes from Waveshare's STEP (23.5 x 18 board)
    right = [(str(i + 1), round(6 * P, 2), round(i * P, 2), 'th') for i in range(9)]
    bottom = [(str(10 + i), round((5 - i) * P, 2), round(8 * P, 2), 'th') for i in range(5)]
    left = [(str(23 - i), 0, round(i * P, 2), 'th') for i in range(9)]
    edge = 1.38 if tiny else 1.33               # hole centre to the board's side / bottom edge
    top = 1.59 if tiny else 1.49
    names = ['5V', 'GND', '3V3', 'GP29', 'GP28', 'GP27', 'GP26', 'GP15', 'GP14']
    texts = [(1.9, round(i * P, 2), n, 0.6) for i, n in enumerate(names)]
    texts += [(round(6 * P - 2.0, 2), round(i * P, 2), f'GP{i}', 0.6) for i in range(9)]
    texts.append((round(3 * P, 2), 0.6, 'FPC (USB)' if tiny else 'USB-C', 0.8))
    name = 'Waveshare_RP2040_Tiny' if tiny else 'Waveshare_RP2040_Zero'
    descr = ('Waveshare RP2040-Tiny (the module, its USB on the FPC adapter)' if tiny else 'Waveshare RP2040-Zero') + \
        ', 23 castellated holes on 2.54 mm, rows 15.24 mm apart, top view; pads = Waveshare\'s pin numbers, 24 = the USB'
    pads = right + bottom + left + [('24', round(3 * P, 2), -0.5, 'smd')]
    oy = 21.91 if tiny else 22.01
    return _fp(name, descr, (7.62, -3.0), pads, (-edge, -top, round(18 - edge, 2), round(8 * P + (1.59 if tiny else 1.69), 2)),
               texts, model=(f'{name}.stpZ', (-edge, -oy, 0)))


def rp2040_zero_smd():
    # the Zero soldered flat on a plotted carrier (2026-11-19, the toolhead camera): its castellated holes on SMD
    # pads, nothing to drill; Waveshare's numbers as rp2040_zero (the RP2350A-Zero: the same pinout, to check).
    # The two long sides only (2026-11-19): the bottom row (10-14, GP9-13) varies between Waveshare's boards, so
    # it gets no pads and the boards that match on the sides all fit. 2026-11-21: the pads run 3 mm out past the
    # module (wires to the spare pins later), and a window under it (Edge.Cuts): the user's Zero has parts on both sides.
    # 2026-11-21 (one board): the bottom row back on (user), its pads 3 mm out too; the window stops 1.2 short of them
    right = [(str(i + 1), round(6 * P, 2), round(i * P, 2), 'castR5') for i in range(9)]
    left = [(str(23 - i), 0, round(i * P, 2), 'castL5') for i in range(9)]
    bottom = [(str(10 + i), round((5 - i) * P, 2), round(8 * P, 2), 'castB5') for i in range(5)]
    names = ['5V', 'GND', '3V3', 'GP29', 'GP28', 'GP27', 'GP26', 'GP15', 'GP14']
    texts = [(1.9, round(i * P, 2), n, 0.6) for i, n in enumerate(names)]
    texts += [(round(6 * P - 2.0, 2), round(i * P, 2), f'GP{i}', 0.6) for i in range(9)]
    texts += [(round(3 * P, 2), 0.6, 'USB-C', 0.8), (round(3 * P, 2), round(4 * P, 2), 'window: cut out', 0.6)]
    pads = right + bottom + left + [('24', round(3 * P, 2), -0.5, 'smd')]
    window = '\t(fp_rect (start 1.6 1.0) (end 13.64 18.5) (stroke (width 0.1) (type solid)) (fill no) (layer "Edge.Cuts"))'
    return _fp('Waveshare_RP2040_Zero_SMD', 'Waveshare RP2040-Zero / RP2350A-Zero soldered flat: the 23 castellated holes '
               '(sides + bottom row) on SMD pads (2.54, rows 15.24 apart) running 3 mm out past the module, top view; '
               'pads = Waveshare\'s pin numbers, 24 = the USB (a marker); a window cut out under the module',
               (7.62, -3.0), pads, (-1.33, -1.49, 16.67, round(8 * P + 1.69, 2)),
               texts, smd=True, model=('Waveshare_RP2040_Zero.stpZ', (-1.33, -22.01, 0)), extra=[window])


def rp2040_zero_flat():
    # 2026-11-24 (two-piece camera): the Zero soldered flat on the copper side over a window (parts under it), only
    # the pins the camera uses on pads (1-4, 17-23), 1.5 mm out past the module
    right = [(str(i + 1), round(6 * P, 2), round(i * P, 2), 'castR35') for i in range(4)]
    left = [(str(23 - i), 0, round(i * P, 2), 'castL35') for i in range(7)]
    names = ['5V', 'GND', '3V3', 'GP29', 'GP28', 'GP27', 'GP26']
    texts = [(1.9, round(i * P, 2), n, 0.6) for i, n in enumerate(names)]
    texts += [(round(6 * P - 2.0, 2), round(i * P, 2), f'GP{i}', 0.6) for i in range(4)]
    texts += [(round(3 * P, 2), 0.6, 'USB-C', 0.8), (round(3 * P, 2), round(4 * P, 2), 'window: cut out', 0.6)]
    pads = right + left
    window = '\t(fp_rect (start 1.6 1.0) (end 13.64 18.5) (stroke (width 0.1) (type solid)) (fill no) (layer "Edge.Cuts"))'
    usb = f'\t(pad "24" smd rect (at {round(3 * P, 2)} -0.5) (size 0.5 0.5) (layers "B.Cu"))'      # a marker, not etched
    return _fp('Waveshare_RP2040_Zero_flat', 'Waveshare RP2040-Zero / RP2350A-Zero soldered flat over a window: the '
               'used castellated holes (1-4, 17-23) on SMD pads 1.5 mm out, top view; 24 = the USB (a marker)',
               (7.62, -3.0), pads, (-1.33, -1.49, 16.67, round(8 * P + 1.69, 2)),
               texts, smd=True, model=('Waveshare_RP2040_Zero.stpZ', (-1.33, -22.01, 0)), extra=[window, usb])


def _smd_fp(name, descr, pads, body, court, texts=()):
    # small SMD parts for hand soldering (2026-11-21): body on F.Fab/F.SilkS, courtyard around the pads too;
    # pads (num, x, y, w, h, paste)
    out = [f'(footprint "{name}"', '\t(version 20241229)', '\t(generator "limn_gen")', '\t(layer "F.Cu")',
           f'\t(descr "{descr}")',
           f'\t(property "Reference" "REF**" (at 0 {court[1] - 1.0:.2f} 0) (layer "F.SilkS") {_font(0.8)})',
           f'\t(property "Value" "{name}" (at 0 {court[3] + 1.0:.2f} 0) (layer "F.Fab") {_font(0.8)})', '\t(attr smd)']
    x1, y1, x2, y2 = body
    out.append(f'\t(fp_rect (start {x1} {y1}) (end {x2} {y2}) (stroke (width 0.1) (type solid)) (fill no) (layer "F.Fab"))')
    x1, y1, x2, y2 = court
    out.append(f'\t(fp_rect (start {x1} {y1}) (end {x2} {y2}) (stroke (width 0.05) (type solid)) (fill no) (layer "F.CrtYd"))')
    for x, y, s, size in texts:
        out.append(f'\t(fp_text user "{s}" (at {x} {y} 0) (layer "F.Fab") {_font(size)})')
    for num, x, y, w, h, paste in pads:
        layers = '"F.Cu" "F.Paste" "F.Mask"' if paste else '"F.Cu" "F.Mask"'
        out.append(f'\t(pad "{num}" smd rect (at {x} {y}) (size {w} {h}) (layers {layers}))')
    out.append(')')
    return '\n'.join(out) + '\n'


def sot23_hand():
    # SOT-23 (1 G / B, 2 S / E, 3 D / C) with pads 2.2 long, 1.1 apart: an ordinary iron tip, no needle
    return _smd_fp('SOT-23_HandSolder', 'SOT-23, pads 2.2 x 0.8 running out past the leads, for hand soldering',
                   [('1', -1.5, -0.95, 2.2, 0.8, True), ('2', -1.5, 0.95, 2.2, 0.8, True), ('3', 1.5, 0, 2.2, 0.8, True)],
                   (-0.7, -1.5, 0.7, 1.5), (-2.85, -1.6, 2.85, 1.6))


def led3528_hand():
    # PLCC2 3528 (3.5 x 2.8), 1 = K (the notched corner / mark), 2 = A; pads 0.75 past the body's ends for the
    # iron, paste optional
    return _smd_fp('LED_3528_PLCC2_HandSolder', 'PLCC2 3528 LED (3.5 x 2.8), K = 1, pads 1.8 x 2.4 running past '
                   'the ends, for hand soldering or paste', [('1', -1.6, 0, 1.8, 2.4, True), ('2', 1.6, 0, 1.8, 2.4, True)],
                   (-1.75, -1.4, 1.75, 1.4), (-2.75, -1.65, 2.75, 1.65), [(-1.6, -2.0, 'K', 0.6)])


def wire_pads_smd(n, pitch=P):
    # n fine wires on flat pads (2026-11-21: no holes on the plotted board), 1.7 x 3.5, 0.84 gaps; tie the
    # bundle down with tape or glue
    end = round((n - 1) * pitch, 2)
    return _smd_fp(f'Wire_pads_1x{n:02d}_SMD', f'{n} fine wires on 1.7 x 3.5 SMD pads, {pitch} apart (pin 1 left)',
                   [(str(i + 1), round(i * pitch - end / 2, 2), 0, 1.7, 3.5, False) for i in range(n)],
                   (round(-end / 2 - 0.85, 2), -1.75, round(end / 2 + 0.85, 2), 1.75),
                   (round(-end / 2 - 1.1, 2), -2.0, round(end / 2 + 1.1, 2), 2.0),
                   [(round(i * pitch - end / 2, 2), 2.6, str(i + 1), 0.6) for i in range(n)])


def fine_pads(n, hole=None, pitch=1.5, hole_x=0.0, below=False):
    # 2026-11-24 (the camera in two pieces): n fine wires on 0.8 x 3.0 pads, 1.5 apart (0.7 gaps: a 0.8 track runs
    # straight in), pin 1 left. A ribbon: its wires split apart at the end, any pitch. hole: a cable hole (D)
    # above the pads at hole_x: the copper side faces the bed, a bare tip's wires come down through it
    # (below: under the pads instead)
    end = round((n - 1) * pitch, 2)
    name = f'Fine_pads_1x{n:02d}' + (f'_P{pitch}' if pitch != 1.5 else '') + ('_hole' if hole else '') \
        + ('_below' if hole and below else '')
    pads = [(str(i + 1), round(i * pitch - end / 2, 2), 0, 0.8, 3.0, False) for i in range(n)]
    cable = f'up through a {hole} hole below them' if below else f'down through a {hole} hole above them'
    court = (-1.75, hole + 2.6) if hole and below else (-(hole + 2.6) if hole else -1.75, 2.55)
    fp = _smd_fp(name, f'{n} fine wires on 0.8 x 3.0 SMD pads, {pitch} apart (pin 1 left)'
                 + (f', the cable {cable}' if hole else ''), pads,
                 (round(-end / 2 - 0.4, 2), -1.5, round(end / 2 + 0.4, 2), 1.5),
                 (round(-end / 2 - 0.65, 2), court[0], round(end / 2 + 0.65, 2), court[1]),
                 [(round(i * pitch - end / 2, 2), -3.0 if below else 3.0, str(i + 1), 0.5) for i in range(n)])
    if hole:
        y = (hole / 2 + 2.1) * (1 if below else -1)
        fp = fp.replace('\n)\n', f'\n\t(pad "" np_thru_hole circle (at {hole_x} {y:.2f}) (size {hole} {hole}) '
                        f'(drill {hole}) (layers "*.Cu" "*.Mask"))\n)\n')
    return fp


def rp2040_zero_back():
    # 2026-11-24 (user): the Zero flat on the BARE side of a plotted board, wired from behind: a short wire through
    # each of its holes and a drilled 0.8 hole under it, soldered on both sides. Seen from the copper side, so
    # mirrored (5V column on the right). Only the pins the camera uses (3/5/7/9, 17-23): GND runs between them
    pads = [(str(i + 1), 0, round(i * P, 2)) for i in (2, 4, 6, 8)] + \
           [(str(23 - i), round(6 * P, 2), round(i * P, 2)) for i in range(7)]
    x1, y1, x2, y2 = -1.43, -1.49, 16.57, round(8 * P + 1.69, 2)
    out = [f'(footprint "Waveshare_RP2040_Zero_back"', '\t(version 20241229)', '\t(generator "limn_gen")',
           '\t(layer "F.Cu")', '\t(descr "Waveshare RP2040-Zero / RP2350A-Zero on the bare side, seen from the copper '
           'side (mirrored), wired through 0.8 holes; the used pins only (3/5/7/9, 17-23); 24 = the USB (a marker, B.Cu)")',
           f'\t(property "Reference" "REF**" (at 7.62 -3.0 0) (layer "F.SilkS") {_font()})',
           f'\t(property "Value" "Waveshare_RP2040_Zero_back" (at 7.62 {y2 + 1.5:.2f} 0) (layer "F.Fab") {_font()})',
           '\t(attr through_hole)',
           f'\t(fp_rect (start {x1} {y1}) (end {x2} {y2}) (stroke (width 0.1) (type dash)) (fill no) (layer "F.Fab"))',
           f'\t(fp_rect (start {x1 - 0.25:.2f} {y1 - 0.25:.2f}) (end {x2 + 0.25:.2f} {y2 + 0.25:.2f}) '
           '(stroke (width 0.05) (type solid)) (fill no) (layer "B.CrtYd"))',
           f'\t(fp_text user "Zero behind, USB up" (at 7.62 {y2 - 1.0:.2f} 0) (layer "F.Fab") {_font(0.7)})']
    names = {'3': 'GP2', '5': 'GP4', '7': 'GP6', '9': 'GP8', '17': 'GP26', '18': 'GP27', '19': 'GP28', '20': 'GP29',
             '21': '3V3', '22': 'GND', '23': '5V'}
    for num, x, y in pads:
        shape = 'rect' if num == '23' else 'circle'
        out.append(f'\t(pad "{num}" thru_hole {shape} (at {x} {y}) (size 1.8 1.8) (drill 0.8) (layers "*.Cu" "*.Mask"))')
        out.append(f'\t(fp_text user "{names[num]}" (at {x + (1.8 if x == 0 else -1.8)} {y} 0) (layer "F.Fab") {_font(0.5)})')
    out.append(f'\t(pad "24" smd rect (at 7.62 -0.5) (size 0.5 0.5) (layers "B.Cu"))')
    out.append(')')
    return '\n'.join(out) + '\n'


def wire_pads(n, pitch=P):
    # n fine wires (a bare camera tip's, 2026-11-19: strong pads, close, no fan-out): each up through a 0.8 hole at
    # the pad's +y end, soldered on a 1.7 x 4.0 pad (0.84 gaps); two 1.0 holes beside the row for a tie across the bundle
    end = round((n - 1) * pitch, 2)
    pads = [(str(i + 1), round(i * pitch, 2), 0, 'wire') for i in range(n)]
    pads += [('', -2.6, 1.0, 'tie'), ('', round(end + 2.6, 2), 1.0, 'tie')]
    return _fp(f'Wire_pads_1x{n:02d}_strong', f'{n} fine wires through 0.8 holes on 1.7 x 4.0 pads, {pitch} apart '
               '(pin 1 left), tie holes either side', (round(end / 2, 2), -3.2), pads, (-3.4, -2.25, round(end + 3.4, 2), 2.25))


def usb_pads(name, descr, size):
    # four wires as holes in a row, as the symbol numbers them: VBUS 1, D+ 2, D- 3, GND 4; 5 = the cable (a marker)
    w, h = size
    pads = [(str(i + 1), round(i * P, 2), 0, 'th') for i in range(4)] + [('5', round(1.5 * P, 2), round(h - 2.5, 2), 'smd')]
    texts = [(round(i * P, 2), 1.6, n, 0.5) for i, n in enumerate(['VBUS', 'D+', 'D-', 'GND'])]
    return _fp(name, descr, (round(1.5 * P, 2), -3.0), pads, (round(1.5 * P - w / 2, 2), -1.5, round(1.5 * P + w / 2, 2), round(h - 1.5, 2)), texts)


def usb_c_breakout():
    return usb_pads('Adafruit_USB_C_breakout', 'Adafruit USB-C breakout (5.1k on CC: a device): VBUS, D+, D-, GND '
                    'as holes in a row; the board\'s own pin order to check against the part', (19.0, 12.0))


def usb_cable():
    return usb_pads('USB_cable_pads', 'A USB cable cut and soldered in: VBUS, D+, D-, GND (VBUS left open where cut)', (9.5, 5.0))


def fe11s_hub():
    # pads as the symbol numbers them: 5V 1, GND 2, UP D+ 3, UP D- 4 down the left; DN1-DN4 D+/D- (5-12) down the
    # right, a gap between ports. Which breakout: not in the notes yet: map the real pads before soldering
    left = [(str(i + 1), 0, round(i * P, 2), 'th') for i in range(4)]
    right = []
    for k in range(4):
        for j in range(2):
            right.append((str(5 + 2 * k + j), round(7 * P, 2), round((3 * k + j) * P, 2), 'th'))
    texts = [(2.0, round(i * P, 2), n, 0.6) for i, n in enumerate(['5V', 'GND', 'UP D+', 'UP D-'])]
    texts += [(round(7 * P - 2.6, 2), round((3 * k + j) * P, 2), f'DN{k + 1} D{"+-"[j]}', 0.6) for k in range(4) for j in range(2)]
    return _fp('FE1.1s_USB_hub_breakout', 'FE1.1s 4-port USB hub breakout: 5V, GND, UP D+/D-, DN1-4 D+/D- as the symbol '
               'numbers them; pad positions a placeholder: map the board\'s pads', (8.89, -3.0), left + right,
               (-1.8, -1.8, 19.6, 25.9), texts)


def ch334f_hub():
    # Adafruit #5997, from its EAGLE board (Adafruit-CH334F-Breakout-PCB, ~/limn-shot/ada_usb_hub): 20.32 x 30.48,
    # top view, the USB-C at the top edge, the USBHOST header at the bottom. Origin: the board's top-left corner.
    # Pads as the symbol numbers them: 5V 1 (VBUS, x5), GND 2 (x5), UP D+ 3, UP D- 4, DN1-DN4 D+/D- 5-12.
    # Each 4-pin header reads 5V, D+, D-, GND from pin 1; PORT1/2 top left/right, PORT3/4 bottom left/right
    H = 30.48

    def at(x, y):                               # EAGLE (y up, origin bottom-left) to KiCad
        return round(x, 2), round(H - y, 2)

    pads = [(n, *at(x, 2.54), 'th') for n, x in (('1', 13.97), ('3', 11.43), ('4', 8.89), ('2', 6.35))]
    for (x, yc), port in (((2.54, 20.32), 1), ((17.78, 20.32), 2), ((2.54, 10.16), 3), ((17.78, 10.16), 4)):
        dp, dn = str(3 + 2 * port), str(4 + 2 * port)
        pads += [(n, *at(x, yc + 3.81 - i * P), 'th') for i, n in enumerate(('1', dp, dn, '2'))]
    pads += [('', *at(x, y), 'm25') for x in (2.54, 17.78) for y in (2.54, 27.94)]
    texts = [(10.16, 2.0, 'USB-C (unused)', 0.6), (10.16, 25.6, 'GND D- D+ 5V', 0.6)]
    texts += [(round(x, 2), round(H - y, 2), f'P{p}', 0.6)
              for (x, y), p in (((4.6, 20.32), 1), ((15.7, 20.32), 2), ((4.6, 10.16), 3), ((15.7, 10.16), 4))]
    return _fp('Adafruit_CH334F_hub', 'Adafruit CH334F Mini 4-Port USB Hub Breakout (#5997), 20.32 x 30.48, from '
               'Adafruit\'s EAGLE board; pads = the symbol pins (5V and GND x5 each), M2.5 holes at the corners; '
               'the model on 2.54 header plastic', (10.16, -1.5), pads, (0, 0, 20.32, H), texts,
               model=('Adafruit_CH334F_hub.stpZ', (0, -H, 2.54)))


def wire_pad():
    # one wire soldered in (a pigtail's wire, a cable's): a bare pad, no silk, the reference small on F.Fab
    return '\n'.join([
        '(footprint "Wire_pad"', '\t(version 20241229)', '\t(generator "limn_gen")', '\t(layer "F.Cu")',
        '\t(descr "One wire soldered in: a 1.7 mm pad, D 1.0; no silk, so a row of them stays quiet on the board")',
        '\t(property "Reference" "REF**" (at 0 -1.4 0) (layer "F.Fab") (effects (font (size 0.5 0.5) (thickness 0.08))))',
        '\t(property "Value" "Wire_pad" (at 0 1.4 0) (layer "F.Fab") (hide yes) (effects (font (size 0.5 0.5) (thickness 0.08))))',
        '\t(attr through_hole)',
        '\t(fp_circle (center 0 0) (end 1.1 0) (stroke (width 0.05) (type solid)) (fill no) (layer "F.CrtYd"))',
        '\t(pad "1" thru_hole circle (at 0 0) (size 1.7 1.7) (drill 1.0) (layers "*.Cu" "*.Mask"))',
        ')']) + '\n'


def cable_tie(pitches):
    # where a cable enters the board: two holes `pitches` x 2.54 apart for a zip tie (or a thread) over the
    # bundle; the cable arrives from -y (the arrow on F.Fab), its wires land on Wire_pads past the tie.
    # Origin: the left hole. The silk: the strap between the holes and the value (the cable's name), nothing else
    w = round(pitches * P, 2)
    name = f'Cable_tie_{w:.2f}'
    out = [f'(footprint "{name}"', '\t(version 20241229)', '\t(generator "limn_gen")', '\t(layer "F.Cu")',
           f'\t(descr "A cable\'s entry: two holes {w} mm apart for a zip tie over the bundle (strain relief); '
           'the cable comes from -y, its wires land on Wire_pads past it")',
           '\t(property "Reference" "REF**" (at {0} 1.6 0) (layer "F.Fab") (effects (font (size 0.5 0.5) (thickness 0.08))))'.format(w / 2),
           f'\t(property "Value" "{name}" (at {w / 2} -1.5 0) (layer "F.SilkS") (effects (font (size 0.8 0.8) (thickness 0.12))))',
           '\t(attr through_hole exclude_from_bom)',
           f'\t(fp_line (start 0.8 0) (end {w - 0.8:.2f} 0) (stroke (width 0.2) (type solid)) (layer "F.SilkS"))',
           f'\t(fp_line (start {w / 2} -4) (end {w / 2} -0.6) (stroke (width 0.1) (type solid)) (layer "F.Fab"))',
           f'\t(fp_line (start {w / 2 - 0.6} -1.4) (end {w / 2} -0.6) (stroke (width 0.1) (type solid)) (layer "F.Fab"))',
           f'\t(fp_line (start {w / 2 + 0.6} -1.4) (end {w / 2} -0.6) (stroke (width 0.1) (type solid)) (layer "F.Fab"))',
           f'\t(fp_rect (start -0.8 -0.8) (end {w + 0.8:.2f} 0.8) (stroke (width 0.05) (type solid)) (fill no) (layer "F.CrtYd"))',
           f'\t(pad "" np_thru_hole circle (at 0 0) (size 1.0 1.0) (drill 1.0) (layers "*.Cu" "*.Mask"))',
           f'\t(pad "" np_thru_hole circle (at {w} 0) (size 1.0 1.0) (drill 1.0) (layers "*.Cu" "*.Mask"))', ')']
    return '\n'.join(out) + '\n'


def fpc20_breakout():
    # top view, the FFC connector at the bottom edge (the photo, ~/limn-shot/Capture d’écran 2026-10-29 à 18.02.34.png):
    # odd contacts 1-19 on the lower row right to left, even 2-20 on the upper row; the board 33 x 26 mm, the
    # header centred, two holes (~D 3.3) 17 mm down; the connector across 7-25 mm. Origin: pad 1. 21 = the FFC
    pads = [(str(n), -round((n - 1) // 2 * P, 2), 0 if n % 2 else -P, 'th') for n in range(1, 21)]
    x1, y1 = -round(9 * P + (33 - 9 * P) / 2, 2), -5.74
    x2, y2 = round(x1 + 33, 2), round(y1 + 26, 2)
    pads += [('', round(x1 + 2.9, 2), round(y1 + 17.0, 2), 'npth'), ('', round(x2 - 2.9, 2), round(y1 + 17.0, 2), 'npth'),
             ('21', round(x1 + 16.5, 2), round(y1 + 21.8, 2), 'smd')]
    texts = [(round(x1 + 16.5, 2), round(y1 + 24.5, 2), 'FFC 20P 0.5 mm in', 0.8), (-1.27, 1.8, '1', 0.6), (-1.27, -4.3, '2', 0.6),
             (round(-9 * P, 2), -4.3, '20', 0.6)]
    return _fp('FPC20_breakout', 'FPC-20P 0.5 mm to 2 x 10 DIP 2.54 mm breakout (commercial, 33 x 26 mm), top view; '
               'pads = the printed contact numbers, 21 = the FFC connector (marker); hole and connector places from '
               'the photo: check against the board', (round(x1 + 16.5, 2), round(y1 - 1.5, 2)), pads, (x1, y1, x2, y2), texts)


def pogo_pin():
    return _fp('Pogo_pin_D2.0_L5.0', 'Pogo pin, D 2.0 flat base, 5.0 mm (3.5 barrel + 1.5 plunger), soldered on its base',
               (0, -2.2), [('1', 0, 0, 'pogo')], (-1.2, -1.2, 1.2, 1.2), smd=True, model=('Pogo_pin_5mm.stpZ', (0, 0, 0)))


def micro_limit_sw_inline():
    # the user's model (micro-limit-sw-inline): the body 5.8 x 10 x 4.3, the actuator nub up, two flat tabs
    # 0.2 thick under the body at x 1.8, y 0 and -3.1 (model y up: here +3.1); the body on the board
    texts = [(-1.0, 0, 'key', 0.6)]
    return _fp('Micro_limit_sw_inline', 'Inline micro limit switch (the key\'s switch), 5.8 x 10 mm; its two tabs '
               'in slots, from the user\'s model: check against the part', (0, -6.2),
               [('1', 1.8, 3.1, 'slot'), ('2', 1.8, 0, 'slot')], (-2.9, -5.0, 2.9, 5.0), texts,
               model=('Micro_limit_sw_inline.stpZ', (0, 0, 2.15)))


def stepper_slider():
    # the 5 mm stepper slider (the K lock): its base 13.7 x 22.5 (the user's model); its flex has the four
    # pads on one side, here on four pogo pins: white (the outermost) 1, green 2, yellow 3, purple 4.
    # The pads' pitch and place on the flex: not measured yet (3.0 apart past the motor's end, a placeholder)
    ys = [round(-4.5 + i * 3.0, 2) for i in range(4)]        # 3.0 apart: D 2.4 pads keep 0.6
    pads = [(str(i + 1), 9.5, y, 'pogo') for i, y in enumerate(ys)]
    texts = [(12.4, y, c, 0.5) for y, c in zip(ys, ('white', 'green', 'yellow', 'purple'))]
    texts.append((0, 0, 'K lock motor', 0.8))
    return _fp('Stepper_slider_5mm_flex4', '5 mm micro stepper slider (the K lock), its flex on 4 pogo pins (D 2.0, '
               '5 mm; one per pad): white 1, green 2, yellow 3, purple 4; the flex pads\' pitch and place are a '
               'placeholder', (0, -12.5), pads, (-7.08, -11.25, 14.5, 11.25), texts, smd=True,
               model=('Stepper_slider_5mm.stpZ', (0, 0, 5.8)))


# the Core2350B's outer ring (pad, col, row, name), clockwise from the top-left corner, top view, 2.54 grid
CORE2350B = [(1, 0, 0, 'GND'), (2, 1, 0, 'GP0'), (3, 2, 0, 'VBUS'), (4, 3, 0, '3V3_EN'), (5, 4, 0, 'RUN'),
             (6, 5, 0, 'USB_DP'), (7, 6, 0, 'USB_DM'), (8, 7, 0, 'BOOTSEL'), (9, 8, 0, 'GP47'), (10, 9, 0, 'GND'),
             (11, 9, 1, 'GP45'), (12, 9, 2, 'GP44'), (13, 9, 3, 'GP42'), (14, 9, 4, 'GP40'), (15, 9, 5, 'GP38'),
             (16, 9, 6, 'GP36'), (17, 9, 7, 'GP34'), (18, 9, 8, 'GP32'), (19, 9, 9, 'GND'), (20, 8, 9, 'GP30'),
             (21, 7, 9, 'GP29'), (22, 6, 9, 'GP27'), (23, 5, 9, 'GP25'), (24, 4, 9, 'GP23'), (25, 3, 9, 'GP21'),
             (26, 2, 9, 'GP19'), (27, 1, 9, 'GP17'), (28, 0, 9, 'GND'), (29, 0, 8, 'GP15'), (30, 0, 7, 'GP14'),
             (31, 0, 6, 'GP12'), (32, 0, 5, 'GP10'), (33, 0, 4, 'GP8'), (34, 0, 3, 'GP6'), (35, 0, 2, 'GP4'),
             (36, 0, 1, 'GP2')]

# the inner ring (pad, col, row, name), clockwise from its own top-left corner (37-64), top view
CORE2350B_INNER = [(37, 1, 1, 'GP1'), (38, 2, 1, '3V3'), (39, 3, 1, 'GND'), (40, 4, 1, 'ADC_VREF'), (41, 5, 1, 'SWCLK'),
                   (42, 6, 1, 'GND'), (43, 7, 1, 'SWDIO'), (44, 8, 1, 'GP46'), (45, 8, 2, 'GP43'), (46, 8, 3, 'GP41'),
                   (47, 8, 4, 'GP39'), (48, 8, 5, 'GP37'), (49, 8, 6, 'GP35'), (50, 8, 7, 'GP33'), (51, 8, 8, 'GP31'),
                   (52, 7, 8, 'GP28'), (53, 6, 8, 'GP26'), (54, 5, 8, 'GP24'), (55, 4, 8, 'GP22'), (56, 3, 8, 'GP20'),
                   (57, 2, 8, 'GP18'), (58, 1, 8, 'GP16'), (59, 1, 7, 'GP13'), (60, 1, 6, 'GP11'), (61, 1, 5, 'GP9'),
                   (62, 1, 4, 'GP7'), (63, 1, 3, 'GP5'), (64, 1, 2, 'GP3')]
# The stack (user, 2026-12-07; mounting and soldering: the user's): pins in the holes we use, DOWN to the driver
# board under the module or UP to the power board over it; the rest stay bare (traces pass between them).
# Pad numbers = hole positions (outer 1-36, inner 37-64).
CORE_DOWN = [36, 35, 34, 33, 32, 31, 30, 29, 27, 26, 28, 19, 12, 38]        # the stream, GND, TS's ADC, 3V3
CORE_UP = [3, 5, 6, 7, 8, 1, 10, 13, 14, 15, 16, 17, 18, 25, 24, 23, 11]   # VBUS, USB, RUN/BOOT, GND, power/link, F_EN
# the copper-tape lanes on the cart's face, left to right facing it (the plate side first): x in mm, ~/limn-shot/inkjet/
# hp302_flex.py; the driver board's direct-link pads land on their ends
LINK = [('F3', -10.5), ('GND', -9.1), ('D2', -7.7), ('TS', -6.3), ('D1', -4.9), ('DCLK', -3.5), ('S3', -1.96), ('F5', 1.15),
        ('S5', 2.79), ('D3', 4.49), ('CSYNC', 5.89), ('S1', 7.29), ('S4', 8.69), ('S2', 10.09), ('GND', 11.49)]


def _core_pos():
    return {n: (c, r, name) for n, c, r, name in CORE2350B + CORE2350B_INNER}


def _module_fp(name, descr, pads, labels):
    # the module's outline (silk + fab) and its name; no courtyard: parts under 2.5 mm may sit beneath it
    out = [f'(footprint "{name}"', '\t(version 20241229)', '\t(generator "limn_gen")', '\t(layer "F.Cu")',
           f'\t(descr "{descr}")',
           f'\t(property "Reference" "REF**" (at 11.43 -2.8 0) (layer "F.SilkS") {_font()})',
           f'\t(property "Value" "{name}" (at 11.43 25.6 0) (layer "F.Fab") {_font()})', '\t(attr smd)']
    e0, e1 = -1.27, round(9 * P + 1.27, 2)
    for layer, w in (('F.SilkS', 0.12), ('F.Fab', 0.1)):
        out.append(f'\t(fp_rect (start {e0} {e0}) (end {e1} {e1}) (stroke (width {w}) (type solid)) (fill no) (layer "{layer}"))')
    out.append(f'\t(fp_circle (center {e0 - 0.6} {e0 - 0.6}) (end {e0 - 0.3} {e0 - 0.6}) (stroke (width 0.12) (type solid)) '
               '(fill no) (layer "F.SilkS"))')
    for x, y, t in labels:
        out.append(f'\t(fp_text user "{t}" (at {x} {y} 0) (layer "F.Fab") {_font(0.4)})')
    out.extend(pads)
    out.append(')')
    return '\n'.join(out) + '\n'


def core2350b_down():
    # the driver board's half: a round 1.6 pad (0.94 gaps) under each DOWN pin; how it's joined is the user's
    pos = _core_pos()
    pads, labels = [], []
    for n in CORE_DOWN:
        c, r, name = pos[n]
        x, y = round(c * P, 2), round(r * P, 2)
        pads.append(f'\t(pad "{n}" smd circle (at {x} {y}) (size 1.6 1.6) (layers "F.Cu" "F.Paste" "F.Mask"))')
        labels.append((x, round(y + 1.15, 2), name))
    return _module_fp('Waveshare_Core2350B_down', 'Waveshare Core2350B, the board under it: pads at the DOWN pins only (pad '
                      '= hole position: outer ring 1-36, inner 37-64, top view); low parts may sit beneath it', pads, labels)


def core2350b_up():
    # the power board's half, over the module: a round 1.6 pad at each UP pin, same origin as _down (top view)
    pos = _core_pos()
    pads, labels = [], []
    for n in CORE_UP:
        c, r, name = pos[n]
        x, y = round(c * P, 2), round(r * P, 2)
        pads.append(f'\t(pad "{n}" smd circle (at {x} {y}) (size 1.6 1.6) (layers "F.Cu" "F.Paste" "F.Mask"))')
        labels.append((x, round(y - 1.15, 2), name))
    return _module_fp('Waveshare_Core2350B_up', 'Waveshare Core2350B, the board over it: pads at the UP pins only (pad = hole '
                      'position, top view, same origin as _down); how it\'s joined is the user\'s', pads, labels)


def pads_row(n, pitch=P):
    # n round 1.7 pads in a row (the spine through the stack): neutral, how each board joins it is the user's
    pads = [(str(i + 1), round(i * pitch, 2), 0, 1.7, 1.7, False) for i in range(n)]
    end = round((n - 1) * pitch, 2)
    return _smd_fp(f'Pads_1x{n:02d}_P2.54', f'{n} round 1.7 pads on 2.54 (a spine through the stack), pin 1 left', pads,
                   (-1.0, -1.0, end + 1.0, 1.0), (-1.1, -1.1, end + 1.1, 1.1), [(0, -1.5, '1', 0.6)])


def link_pads():
    # the driver board's edge: one pad per copper-tape lane, 0.8 x 3.0 at the lanes' own x (gaps >= 0.6), pad 1 = F3
    pads = [(str(i), x, 0, 0.8, 3.0, False) for i, (name, x) in enumerate(LINK, 1)]
    texts = [(x, 2.2, name, 0.45) for name, x in LINK]
    return _smd_fp('Link_pads_1x15_HP302', 'Direct link to the HP 302 flex: 15 pads on the copper-tape lanes (0.8 wide, '
                   'gaps >= 0.6), the board edge on the pads\' -y side', pads, (-11.0, -1.5, 12.0, 1.5), (-11.15, -1.75, 12.15, 1.75), texts)


def core2350b_flat():
    # 2026-12-07 (inkjet driver board): the Waveshare Core2350B (25.4 square, 64 plated holes in two rings) soldered
    # flat from above through its outer ring's holes onto round pads (1.7 on 2.54: 0.84 gaps); its inner ring and
    # its underside parts over a window (Edge.Cuts) inside the ring. From Waveshare's photos + schematic
    pads = [(str(n), round(c * P, 2), round(r * P, 2), 'flat') for n, c, r, _ in CORE2350B]
    texts = [(round(c * P + (1.3 if c == 0 else -1.3 if c == 9 else 0), 2),
              round(r * P + (1.3 if r == 0 else -1.3 if r == 9 else 0), 2), name, 0.4) for _, c, r, name in CORE2350B]
    texts.append((round(4.5 * P, 2), round(4.5 * P, 2), 'window: cut out', 0.8))
    lo, hi = 1.9, round(9 * P - 1.9, 2)          # 1.05 clear of the pads (edge rule 1.0)
    window = f'\t(fp_rect (start {lo} {lo}) (end {hi} {hi}) (stroke (width 0.1) (type solid)) (fill no) (layer "Edge.Cuts"))'
    return _fp('Waveshare_Core2350B_flat', 'Waveshare Core2350B (RP2350B) soldered flat from above: the outer ring '
               '(36 pads, numbered clockwise from the top-left corner, top view) on round pads; the inner ring and the '
               'underside over a window', (11.43, -2.8), pads, (-1.27, -1.27, round(9 * P + 1.27, 2), round(9 * P + 1.27, 2)),
               texts, smd=True, extra=[window])


def sot235_narrow():
    # SOT-23-5 (1-3 left, 4-5 right, top view) for the plotted etch: pads 0.45 wide (0.5 gaps on the 0.95 side,
    # under the 0.6 rule: a coupon first), 2.2 long out past the leads as SOT-23_HandSolder
    pads = [('1', -1.5, -0.95, 2.2, 0.45, True), ('2', -1.5, 0, 2.2, 0.45, True), ('3', -1.5, 0.95, 2.2, 0.45, True),
            ('4', 1.5, 0.95, 2.2, 0.45, True), ('5', 1.5, -0.95, 2.2, 0.45, True)]
    return _smd_fp('SOT-23-5_Narrow', 'SOT-23-5, pads 0.45 x 2.2 for a plotted etch (0.5 gaps), hand soldering',
                   pads, (-0.8, -1.5, 0.8, 1.5), (-2.85, -1.7, 2.85, 1.7), [(-1.5, -1.7, '1', 0.5)])


def sot89_etch():
    # SOT-89-3 (78Lxx: 1 OUT, 2 GND/tab, 3 IN; leads on the left, top view) for a plotted etch: lead pads 0.8 wide on
    # 1.5 (0.7 gaps), the tab's pad kept 0.6 off pads 1 and 3 (KiCad's wraps to 0.35); pad 2's lead runs into it
    pads = [('1', -2.2, -1.5, 1.8, 0.8, True), ('2', -1.85, 0, 2.5, 0.8, True), ('3', -2.2, 1.5, 1.8, 0.8, True),
            ('2', 0.6, 0, 2.6, 1.7, True)]
    return _smd_fp('SOT-89-3_Etch', 'SOT-89-3 for a plotted etch: 0.6 mm gaps or more, hand soldering', pads,
                   (-1.25, -2.25, 1.25, 2.25), (-3.35, -2.5, 2.15, 2.5), [(-2.2, -2.3, '1', 0.5)])


def l_drum():
    # an open drum power inductor (the user's 470 / 101 off old boards, 2026-12-08): long pads that take a CD54
    # (terminals ~2.0-2.9 out) or a CD75 (~3.0-3.9 out); a bigger drum stands on its leads over the pads
    return _smd_fp('L_Drum_CD54-CD75', 'Open drum power inductor, CD54 to CD75 size (pads 3.0 x 2.4, 3.2 apart); '
                   'larger ones on their leads', [('1', -3.1, 0, 3.0, 2.4, True), ('2', 3.1, 0, 3.0, 2.4, True)],
                   (-3.9, -3.5, 3.9, 3.5), (-4.85, -3.75, 4.85, 3.75), [(0, 0, 'L', 0.8)])


def wire_pad_smd():
    # one fine wire soldered flat (v1 inkjet: the cart's pigtail, a wire per line, 2026-12-08): no hole
    return _smd_fp('Wire_pad_SMD_1.7x3.0', 'One fine wire on a flat 1.7 x 3.0 pad (no hole)',
                   [('1', 0, 0, 1.7, 3.0, False)], (-0.85, -1.5, 0.85, 1.5), (-1.1, -1.75, 1.1, 1.75))


# the inkjet v1 boards (2026-12-08): only the holes v1 uses get pads (the stream + the GND corners down; power, USB,
# RUN/BOOT, the boost, the sense and the fire enables up), so traces run where the unused pins would be
CORE_DOWN_V1 = [36, 35, 34, 33, 32, 31, 30, 29, 27, 26, 28, 19]
CORE_UP_V1 = [1, 3, 5, 6, 7, 8, 10, 11, 22, 25, 53, 62]


def _core_v1(which):
    pos = _core_pos()
    pads, labels = [], []
    for n in (CORE_DOWN_V1 if which == 'down' else CORE_UP_V1):
        c, r, name = pos[n]
        x, y = round(c * P, 2), round(r * P, 2)
        pads.append(f'\t(pad "{n}" smd circle (at {x} {y}) (size 1.6 1.6) (layers "F.Cu" "F.Paste" "F.Mask"))')
        labels.append((x, round(y + (1.15 if which == 'down' else -1.15), 2), name))
    return _module_fp(f'Waveshare_Core2350B_{which}_v1', f'Waveshare Core2350B, the inkjet v1 board {"under" if which == "down" else "over"} '
                      f'it: pads at the pins v1 uses only (pad = hole position, top view, the same origin as the phase 2 halves)',
                      pads, labels)


ALL = {'FPC20_breakout': fpc20_breakout, 'Pogo_pin_D2.0_L5.0': pogo_pin, 'Micro_limit_sw_inline': micro_limit_sw_inline,
       'Stepper_slider_5mm_flex4': stepper_slider,
       'Waveshare_RP2040_Zero': rp2040_zero, 'Waveshare_RP2040_Zero_SMD': rp2040_zero_smd,
       'Waveshare_RP2040_Zero_back': rp2040_zero_back, 'Waveshare_RP2040_Zero_flat': rp2040_zero_flat, 'Fine_pads_1x10': lambda: fine_pads(10),
       'Fine_pads_1x05_hole': lambda: fine_pads(5, hole=1.5, hole_x=2.25), 'Fine_pads_1x05': lambda: fine_pads(5),
       'Fine_pads_1x05_hole_below': lambda: fine_pads(5, hole=1.5, below=True),
       'Fine_pads_1x05_P3.8': lambda: fine_pads(5, pitch=3.8),
       'Wire_pads_1x04_strong': lambda: wire_pads(4), 'Wire_pads_1x04_SMD': lambda: wire_pads_smd(4),
       'SOT-23_HandSolder': sot23_hand, 'LED_3528_PLCC2_HandSolder': led3528_hand,'Waveshare_RP2040_Tiny': lambda: rp2040_zero(tiny=True),
       'Adafruit_USB_C_breakout': usb_c_breakout, 'USB_cable_pads': usb_cable, 'FE1.1s_USB_hub_breakout': fe11s_hub,
       'Adafruit_CH334F_hub': ch334f_hub, 'Wire_pad': wire_pad,
       'Waveshare_Core2350B_flat': core2350b_flat, 'SOT-23-5_Narrow': sot235_narrow, 'SOT-89-3_Etch': sot89_etch,
       'Waveshare_Core2350B_down': core2350b_down, 'Waveshare_Core2350B_up': core2350b_up,
       'Link_pads_1x15_HP302': link_pads, 'Wire_pads_1x07_SMD': lambda: wire_pads_smd(7),
       'Pads_1x09_P2.54': lambda: pads_row(9),
       'Wire_pads_1x05_SMD': lambda: wire_pads_smd(5), 'Wire_pads_1x03_SMD': lambda: wire_pads_smd(3),
       'Wire_pads_1x02_SMD': lambda: wire_pads_smd(2),
       'Cable_tie_5.08': lambda: cable_tie(2), 'Cable_tie_7.62': lambda: cable_tie(3), 'Pololu_Mini_MOSFET_Slide_Switch': pololu_slide_switch, 'ADS1220_module': ads1220_module, 'SparkFun_Pro_Micro_RP2040': pro_micro_rp2040, 'Mini_buck_3A': mini_buck, 'L_Drum_CD54-CD75': l_drum, 'Wire_pad_SMD_1.7x3.0': wire_pad_smd, 'Pads_1x05_P2.54': lambda: pads_row(5),
       'Waveshare_Core2350B_down_v1': lambda: _core_v1('down'), 'Waveshare_Core2350B_up_v1': lambda: _core_v1('up')}
