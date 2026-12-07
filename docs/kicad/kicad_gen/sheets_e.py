# Limn KiCad generator - sheets: the inkjet tool (an HP 302 cartridge on its own boards)
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# References: inkjet driver board 13xx, fire board v0 14xx, fire board v1 15xx, power board 16xx.
#
# A stack on the cartridge's lid (user, 2026-12-07), every board plotted + etched on limn or perfboard, mounting and
# soldering the user's:
# - the driver board, bottom, bonded to the lid: the direct link to the cart's copper-tape flex, 5 x TC4427, 9 V,
#   the thermal-sense input; the RP2350B Core's DOWN pins;
# - the RP2350B Core (Waveshare Core2350B) on it;
# - the power board over the module: the coupling (5 V, ID + link, USB), the soft switch, the 16 V boost, the sense
#   dividers; the module's UP pins;
# - the fire board on top (the unknowns: v0 RC feed, v1 switched), swapped by hand.
# One spine (9 pads, the same place on every board) ties them: +16V, F3, GND, F5, GND, F3_EN, F5_EN, FX_IO, FX_ADC.
from . import boards
from .core import g
from .footprints import CORE2350B, CORE2350B_INNER, CORE_DOWN, CORE_UP, LINK
from .sheets_a import gnd
from .sheets_b import _pin_rail, own_board
from .sheets_c import _field

P, I, O, PI, PO, B = 'passive', 'input', 'output', 'power_in', 'power_out', 'bidirectional'
R0805 = 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder'
C0805 = 'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder'
C1210 = 'Capacitor_SMD:C_1210_3225Metric_Pad1.33x2.70mm_HandSolder'
SOT23 = 'limn:SOT-23_HandSolder'
SPINE_FP = 'limn:Pads_1x09_P2.54'

# The Core2350B's holes: name -> position (outer ring 1-36, inner 37-64, top view); GND has several
POS = {name: n for n, c, r, name in CORE2350B + CORE2350B_INNER if name != 'GND'}
NAME = {n: name for n, c, r, name in CORE2350B + CORE2350B_INNER}

# DOWN to the driver board: the PIO stream (one state machine, OUT pins GP2..GP29: the outer-ring pins in it set to PIO,
# the inner ones unused), the cart's thermal sense on an ADC, the module's 3V3 for its bias, GND
STREAM = [('GP2', 'S1'), ('GP4', 'S2'), ('GP6', 'S3'), ('GP8', 'S4'), ('GP10', 'S5'), ('GP12', 'DCLK'),
          ('GP14', 'D1'), ('GP15', 'D2'), ('GP17', 'D3'), ('GP19', 'CSYNC')]
# UP to the power board: power, USB and control, the boost, the tool link, the sense ADCs, and the fire board's lines
# (F3_EN/F5_EN in the stream's window: the same PIO words), passed on through the spine
UP = [('GP21', 'INK_F3_EN', 'g'), ('GP23', 'INK_F5_EN', 'g'), ('GP25', 'FX_IO', 'g'), ('GP45', 'FX_ADC', 'g'), None,
      ('GP32', 'TOOL_RX', 'l'), ('GP34', 'TOOL_TX', 'l'), ('GP36', 'BOOST_RUN', 'l'), ('GP38', 'BOOST_EN', 'l'),
      ('GP40', 'V16_SENSE', 'l'), ('GP42', 'V5_SENSE', 'l')]
assert {POS[gp] for gp, _ in STREAM} | {POS['GP44'], POS['3V3'], 28, 19} == set(CORE_DOWN)
assert {POS[x[0]] for x in UP if x} | {POS[n] for n in ('VBUS', 'RUN', 'USB_DP', 'USB_DM', 'BOOTSEL')} | {1, 10} == set(CORE_UP)

# Five TC4427 (dual, non-inverting, 4.5-18 V, 3.3 V inputs): 2 lines each. 16 V: S1-S5 + DCLK, 9 V: D1-D3 + CSYNC
DRIVERS = [('U1304', '+16V_INK', 'S1', 'S2'), ('U1305', '+16V_INK', 'S3', 'S4'), ('U1306', '+16V_INK', 'S5', 'DCLK'),
           ('U1307', '+9V_INK', 'D1', 'D2'), ('U1308', '+9V_INK', 'D3', 'CSYNC')]

# The direct link: one pad per copper-tape lane, left to right facing the cart's face (the plate side first)
LINK_NETS = {i: ('GND' if n == 'GND' else 'CART_TS' if n == 'TS' else f'INK_{n}') for i, (n, x) in enumerate(LINK, 1)}
# The cart's 16 contacts in Sprite_tm's J4 order (magicbrush printcart.sch, CC BY-SA 4.0): 8 = ID (masked), 13 = TS
SPRITE_J4 = {1: 'INK_S5', 2: 'INK_D3', 3: 'INK_CSYNC', 4: 'INK_F5', 5: 'INK_S1', 6: 'INK_S4', 7: 'INK_S2', 8: None,
             9: 'GND', 10: 'INK_S3', 11: 'INK_DCLK', 12: 'INK_D1', 13: 'CART_TS', 14: 'INK_D2', 15: 'INK_F3', 16: 'GND'}
# The spine, the same 9 pads on every board: the pulse path (F3, GND, F5) by the 16 V, then the fire board's lines
SPINE = {1: '+16V_INK', 2: 'INK_F3', 3: 'GND', 4: 'INK_F5', 5: 'GND', 6: 'INK_F3_EN', 7: 'INK_F5_EN', 8: 'FX_IO',
         9: 'FX_ADC'}
GLOBAL = {'INK_F3', 'INK_F5', 'INK_F3_EN', 'INK_F5_EN', 'FX_IO', 'FX_ADC', 'TOOL_ID', 'TOOL_USB_DP', 'TOOL_USB_DN'}
RAIL = {'+5V_TOOL': '+5V', '+5V_INK': '+5V', '+5V_BOOST': '+5V', '+16V_INK': '+15V', '+9V_INK': '+9V',
        '+3V3_INK': '+3V3'}


def _net(s, ref, pin, net, stub=2.54, side=False):
    '''Put a net on a pin: GND, a rail (up, or out then up; side: a sideways symbol at the stub's end, for a
    connector's inner pins), a global or a local label.'''
    if net is None:
        return
    if net == 'GND':
        gnd(s, ref, pin, stub=stub if s.away(ref, pin) in (0, 180) else 0)
    elif net in RAIL:
        if s.away(ref, pin) == 90:
            s.power(RAIL[net], ref, pin, net=net)
        elif side:
            s.power(RAIL[net], ref, pin, net=net, stub=5.08)
        else:
            _pin_rail(s, ref, pin, RAIL[net], net)
    elif net in GLOBAL:
        s.glabel(net, ref, pin, stub=stub)
    else:
        s.label(net, ref, pin, stub=stub)


def _two(s, sym, ref, val, x, y, top, bot, **kw):
    '''A standing 2-pin part (pin 1 on top) and its two nets.'''
    s.place(sym, ref, val, x, y, **kw)
    _net(s, ref, '1', top, stub=0 if top in RAIL or top == 'GND' else 2.54)
    _net(s, ref, '2', bot, stub=0 if bot in RAIL or bot == 'GND' else 2.54)


def _flat(s, ref, val, x, y, left, right, sym=None, **kw):
    '''A lying 2-pin part (R/C/fuse turned 90: pin 1 left) and its two nets.'''
    s.place(sym or s.use('Device', 'R'), ref, val, x, y, rot=90, **kw)
    a, b = sorted(('1', '2'), key=lambda n: s.P(ref, n)[0])
    _net(s, ref, a, left)
    _net(s, ref, b, right)


def _fet(s, ref, val, x, y, d, sn, gate, kind='N'):
    '''A SOT-23 FET standing (D up, S down, G left) and its nets.'''
    s.place(s.use('Transistor_FET', 'Q_NMOS_GSD' if kind == 'N' else 'Q_PMOS_GSD'), ref, val, x, y)
    _net(s, ref, '3', d, stub=0 if d in RAIL else 2.54)
    _net(s, ref, '2', sn, stub=0)
    _net(s, ref, '1', gate, stub=5.08)


def _conn(s, ref, val, n, x, y, nets, **kw):
    s.place(s.use('Connector_Generic', f'Conn_01x{n:02d}'), ref, val, x, y, **kw)
    for k in range(1, n + 1):
        if k == n and nets.get(k) == 'GND':           # the last pin's GND: out 2.54, then down
            a = s.P(ref, str(k))
            end = (g(a[0] + (-2.54 if s.away(ref, str(k)) == 180 else 2.54)), g(a[1] + 5.08))
            s.wire(a, (end[0], a[1]), end, chamfer=0)
            s.power_at('GND', end)
            continue
        _net(s, ref, str(k), nets.get(k), stub=5.08, side=k > 1)
        if nets.get(k) is None:
            s.nc(ref, str(k))


def _fields(s, ref, x, y, dy=2.54, ang=0):
    '''Reference and Value stacked at (x, y), out of the part's way (ang = the part's rotation: level text).'''
    _field(s, ref, 'Reference', x, y, ang)
    _field(s, ref, 'Value', x, g(y + dy), ang)


def _spine(s, ref, x, y, used, value='spine (9 pads, every board)'):
    '''The spine's pads on one board: the pins it uses get their nets, the rest are pass-throughs (no-connect here).'''
    _conn(s, ref, value, 9, x, y, {k: v for k, v in SPINE.items() if k in used})


def _module(s, ref, half, x, y, left, right, bottom):
    '''One half of the RP2350B Core: a block with the pins this board gets (pin numbers = hole positions).'''
    sym = boards.block(
        f'Waveshare_Core2350B_{half}', f'Waveshare Core2350B (RP2350B, 16 MB flash, 25.4 x 25.4, 64 holes in two rings): '
        f'the {half.upper()} pins only (pin number = hole position: outer 1-36, inner 37-64, top view). The other half is '
        f'on the {"power" if half == "down" else "driver"} board',
        left=left, right=right, bottom=bottom, value=f'Core2350B ({half} pins)')
    s.place(s.add_block(*sym), ref, f'Waveshare Core2350B, {half.upper()} pins', x, y)


def inkjet_driver_sheet(s, standalone=False):
    '''The inkjet tool's driver board (2026-12-07): the bottom of the stack, refs 13xx. Its own board:
    inkjet_driver_board.kicad_pcb.'''
    s.paper = 'A2'
    R, C = s.use('Device', 'R'), s.use('Device', 'C')
    s.title_text('INKJET TOOL: DRIVER BOARD, bottom of the stack (an HP 302 on limn, refs 13xx)', 15.24, 15.24)
    s.text('The stack on the cartridge\'s lid (user, 2026-12-07): this board (bonded to the lid) / the RP2350B Core / the power\n'
           'board (sheet Inkjet power) / the fire board on top (the unknowns, sheets Inkjet fire v0, v1). One spine of 9 pads\n'
           'joins them. This board: the direct link to the cart\'s copper-tape flex, ten lines through 5 x TC4427 (16 V: S1-S5,\n'
           'DCLK; 9 V: D1-D3, CSYNC), 9 V, the thermal sense. The module\'s DOWN pins land here. Plotted + etched on limn,\n'
           'mounting and soldering the user\'s. Plan, numbers, decisions: lab Projects/limn/Inkjet tool.', 15.24, 22.86)

    # --- the module, its DOWN pins ---------------------------------------------------------------------------
    s.title_text('RP2350B CORE: DOWN PINS (to this board)', 20.32, 53.34)
    right = [(gp, B, POS[gp]) for gp, _ in STREAM] + [None, ('GP44', I, POS['GP44'])]
    _module(s, 'U1301', 'down', 76.2, 114.3, left=[('3V3', PO, POS['3V3'])], right=right,
            bottom=[('GND', PI, 28), ('GND', PI, 19)])
    _net(s, 'U1301', str(POS['3V3']), '+3V3_INK')
    for gp, line in STREAM:
        s.label(f'LS_{line}', 'U1301', str(POS[gp]), stub=5.08)
    s.label('TS_ADC', 'U1301', str(POS['GP44']), stub=5.08)
    for n in (28, 19):
        gnd(s, 'U1301', str(n))
    s.text('14 of the 64 holes: the stream (left edge + GP17/19), GND (the bottom\ncorners), GP44 (ADC4: the cart\'s TS), '
           '3V3 (inner, for TS\'s bias).\nOne PIO SM: OUT pins GP2..GP29; F3_EN/F5_EN (GP21/23) go UP but ride\nin the same '
           'words. Low parts may sit under the module.', 20.32, 160.02)
    s.enclose(17.78, 48.26, 152.4, 180.34, 'RP2350B Core (down)')

    # --- 9 V and the thermal sense ---------------------------------------------------------------------------
    s.title_text('9 V (D1-D3, CSYNC)', 162.56, 53.34)
    s.place(s.use('Regulator_Linear', 'L78L09_SOT89'), 'U1303', 'L78L09ABUTR', 190.5, 71.12)
    _fields(s, 'U1303', 194.31, 80.01)
    _net(s, 'U1303', '3', '+16V_INK')
    _net(s, 'U1303', '1', '+9V_INK')
    gnd(s, 'U1303', '2')
    s.text('Two TC4427s, a few mA. Dropout ~1.7 V:\nfrom 11 V up (a lower 16 V on the bench).\n'
           'No caps of its own: place it between U1306 and\nU1307, their 1u (C1315 in, C1317 out) are its caps.', 162.56, 91.44)
    s.title_text('THERMAL SENSE (pad 13, TS)', 162.56, 109.22)
    _two(s, R, 'R1316', '1k (DNP: after probing)', 167.64, 127.0, '+3V3_INK', 'CART_TS', dnp=True)
    _flat(s, 'R1315', '10k', 195.58, 137.16, 'CART_TS', 'TS_ADC')
    _two(s, C, 'C1321', '100n', 215.9, 144.78, 'TS_ADC', 'GND')
    s.text('TS through 10k into ADC4 (safe if the pad sits higher than\n3.3 V); the 1k bias only once a meter says it is a '
           'sense\nresistor to GND (Sprite left it open).', 162.56, 157.48)
    s.enclose(160.02, 48.26, 254.0, 180.34, '9 V, thermal sense')

    # --- the direct link and the spine -----------------------------------------------------------------------
    s.title_text('DIRECT LINK (J1303) AND THE SPINE (J1304)', 264.16, 53.34)
    _conn(s, 'J1303', 'direct link to the flex, 15 pads', 15, 299.72, 109.22, LINK_NETS)
    _spine(s, 'J1304', 383.54, 96.52, used=(1, 2, 3, 4, 5))
    s.text('J1303: the board\'s edge at the cart\'s face; each copper-tape lane comes over the lid\'s end onto its pad\n'
           '(0.8 wide at the lanes\' own x, gaps >= 0.6; pad 1 = F3, the plate side). A solder dot joins them: the\n'
           'cartridge, its flex and this board are one unit.\n'
           'J1304: the spine at the same edge (F3/F5 stay short to J1303): 1 +16V, 2 F3, 3 GND, 4 F5, 5 GND here;\n'
           '6-9 pass through (F3_EN, F5_EN, FX_IO, FX_ADC: the power board to the fire board).', 264.16, 157.48)
    s.enclose(261.62, 48.26, 563.88, 180.34, 'Link and spine')

    # --- the line drivers ------------------------------------------------------------------------------------
    s.title_text('LINE DRIVERS: 5 x TC4427 (3.3 V in, 16 V / 9 V out)', 20.32, 236.22)
    tc = s.use('Driver_FET', 'TC4427xOA')
    for i, (ref, rail, a, b) in enumerate(DRIVERS):
        x, y = g(63.5 + 101.6 * (i % 5)), 274.32
        s.place(tc, ref, 'TC4427 (SOIC-8)', x, y)
        _fields(s, ref, g(x + 10.16), g(y - 13.97))
        _net(s, ref, '6', rail)
        gnd(s, ref, '3')
        s.nc(ref, '1')
        s.nc(ref, '8')
        k = 20 + 2 * i
        for pin_in, pin_out, line, j in (('2', '7', a, 0), ('4', '5', b, 1)):
            s.label(f'LS_{line}', ref, pin_in, stub=5.08)
            s.label(f'DRV_{line}', ref, pin_out, stub=5.08)
            _two(s, R, f'R13{k + j + 10}', '47R', g(x + 27.94 + 10.16 * j), g(y + 20.32), f'DRV_{line}', f'INK_{line}')
        _two(s, C, f'C13{11 + 2 * i}', '1u', g(x - 20.32), g(y - 22.86), rail, 'GND')
    s.text('Per line: 47R in series out (the flex rings: scope it, 0R if clean). No input pull-downs (user, 2026-12-07): while\n'
           'the MCU boots its pads pull down and R1606 holds the boost off, so the drivers have no VDD and sit low. Per chip:\n'
           'one 1u 25 V X7R at VDD. Push-pull, ~30 ns edges, no static current (an AO3400 + pull-up per line would need ~1k for\n'
           '0.4 us edges: ~16 mA a line while low). D lines: 0 = fire (Sprite). Idle: every line low, F3/F5 off; always low\n'
           'while 16 V is off (inputs <= VDD + 0.3).', 20.32, 312.42)
    s.enclose(17.78, 231.14, 538.48, 327.66, 'Level shifting')

    # --- the cart module (off the board) ---------------------------------------------------------------------
    s.title_text('THE CARTRIDGE\'S FLEX (off the board)', 20.32, 342.9)
    _conn(s, 'J1307', 'HP 302 pads (Sprite\'s J4 order)', 16, 60.96, 373.38, SPRITE_J4, on_board=False,
          note='a Kapton mask with windows, copper-tape lanes up the face to J1303, a solder dot per pad')
    s.text('The cart\'s contact face: a Kapton mask (windows 1.0 on the 1.2 pads), copper-tape lanes (0.8, gaps >= 0.6) up\n'
           'the face and over the lid\'s end onto J1303, a solder dot per pad and per link pad (~/limn-shot/inkjet/hp302_flex.py,\n'
           'views in the lab note). Pad 8 (ID): masked. Pad 13 (TS): on a lane, to R1315.', 83.82, 355.6)
    s.enclose(17.78, 337.82, 254.0, 403.86, 'Cart flex (off the board)')

    s.title_text('OPEN', 271.78, 342.9)
    s.text('- the cart\'s pad positions on its face (calipers): the flex and J1303 follow\n'
           '- TS on a meter before R1316\n'
           '- the boards\' outlines from the lid (30 x 46 usable) and the stack\'s order\n'
           '- the fire board: v0 (RC) first, v1 (switched) after the bench', 271.78, 350.52)

    if standalone:
        s.flag_at(s.out('J1304', '1', 2.54))               # +16V_INK: from the power board, through the spine
        s.flag_at(s.out('J1304', '3', 5.08))               # GND
    own_board(s, {
        'limn:Waveshare_Core2350B_down': 'U1301', 'limn:SOT-89-3_Etch': 'U1303',
        'Package_SO:SOIC-8_3.9x4.9mm_P1.27mm': 'U1304 U1305 U1306 U1307 U1308',
        R0805: 'R1315 R1316 ' + ' '.join(f'R13{n}' for n in range(30, 40)),
        C0805: 'C1321 ' + ' '.join(f'C13{n}' for n in range(11, 21, 2)),
        'limn:Link_pads_1x15_HP302': 'J1303', SPINE_FP: 'J1304'},
        standalone=standalone)


def inkjet_power_sheet(s, standalone=False):
    '''The inkjet tool's power board (2026-12-07): over the RP2350B Core, refs 16xx. Its own board:
    inkjet_power_board.kicad_pcb.'''
    s.paper = 'A2'
    R, C = s.use('Device', 'R'), s.use('Device', 'C')
    s.title_text('INKJET TOOL: POWER BOARD, over the RP2350B Core (refs 16xx)', 15.24, 15.24)
    s.text('A tool of class USB: 5 V + GND + ID on the coupling\'s screws, D+/D- + GND + ID on its pogo pins (sheet Toolhead),\n'
           'wired from the tool plate. 5 V budget 1.2 A, off before undocking (unpowered in the dock). This board: the\n'
           'coupling, the soft switch, the 16 V boost, the sense dividers, the tool\'s ID + link; the module\'s UP pins land here\n'
           'and its F3_EN/F5_EN go on to the fire board through the spine. Plotted + etched on limn, mounting the user\'s.', 15.24, 22.86)

    # --- the coupling: 5 V in, ID + link, USB -------------------------------------------------------------
    s.title_text('COUPLING: 5 V IN, ID, USB', 20.32, 53.34)
    _conn(s, 'J1601', 'coupling wires', 5, 50.8, 76.2,
          {1: '+5V_TOOL', 2: 'TOOL_ID', 3: 'TOOL_USB_DP', 4: 'TOOL_USB_DN', 5: 'GND'}, note='5 wires from the tool plate')
    _flat(s, 'F1601', 'MF-NSMF110-2', 71.12, 68.58, '+5V_TOOL', '+5V_INK', sym=s.use('Device', 'Polyfuse'))
    _fields(s, 'F1601', 73.66, 72.39, ang=90)
    s.place(s.use('Diode', 'SMF5V0A'), 'D1601', 'SMF5.0A', 83.82, 86.36, rot=270)
    _net(s, 'D1601', '1', '+5V_INK')
    _net(s, 'D1601', '2', 'GND')
    _two(s, C, 'C1601', '10u', 93.98, 86.36, '+5V_INK', 'GND')
    _two(s, R, 'R1612', '10k', 104.14, 86.36, '+5V_INK', 'V5_SENSE')
    _two(s, R, 'R1613', '10k', 114.3, 86.36, 'V5_SENSE', 'GND')
    _two(s, C, 'C1608', '100n', 124.46, 86.36, 'V5_SENSE', 'GND')
    s.text('F1601: the tool\'s own fuse (LIT has F953). C1601 <= 10 uF\n(the coupling\'s rule): the boost\'s caps sit behind the soft\n'
           'switch. D1601: ESD at the screws. V5_SENSE = 5 V / 2.\nBench: a cut USB cable on J1601 (5 V, GND, D+, D-), ID open.', 20.32, 104.14)
    _two(s, R, 'R1601', '22k', 27.94, 132.08, 'TOOL_ID', 'GND')
    _fet(s, 'Q1601', 'AO3400A', 66.04, 132.08, 'TOOL_ID', 'GND', 'TOOL_TX')
    _two(s, R, 'R1602', '100k', 86.36, 142.24, 'TOOL_TX', 'GND')
    _two(s, R, 'R1603', '100k', 109.22, 132.08, 'TOOL_ID', 'TOOL_RX')
    s.text('ID: 22k to GND = "id" on LIT (ADC between ~0.3k and ~110k; >= 4.7k for a talking tool:\nLIT\'s 1k pull-up holds the '
           'link high through it). Link (later, half duplex): TX = Q1601\nopen drain, RX through 100k. Unpowered: Q1601 off (R1602), '
           'RX leaks < 40 uA.', 20.32, 152.4)
    s.enclose(17.78, 48.26, 132.08, 162.56, 'Coupling')

    # --- the module, its UP pins -----------------------------------------------------------------------------
    s.title_text('RP2350B CORE: UP PINS (to this board)', 139.7, 53.34)
    left = [('VBUS', PI, POS['VBUS']), None, ('USB_DP', B, POS['USB_DP']), ('USB_DM', B, POS['USB_DM']), None,
            ('RUN', I, POS['RUN']), ('BOOTSEL', I, POS['BOOTSEL'])]
    right = [None if x is None else (x[0], B, POS[x[0]]) for x in UP]
    _module(s, 'U1601', 'up', 190.5, 114.3, left=left, right=right, bottom=[('GND', PI, 1), ('GND', PI, 10)])
    _net(s, 'U1601', str(POS['VBUS']), '+5V_INK')
    s.glabel('TOOL_USB_DP', 'U1601', str(POS['USB_DP']), stub=5.08)
    s.glabel('TOOL_USB_DN', 'U1601', str(POS['USB_DM']), stub=5.08)
    s.label('MCU_RUN', 'U1601', str(POS['RUN']), stub=5.08)
    s.label('MCU_BOOT', 'U1601', str(POS['BOOTSEL']), stub=5.08)
    for n in (1, 10):
        gnd(s, 'U1601', str(n))
    for x in UP:
        if x:
            gp, net, kind = x
            (s.glabel(net, 'U1601', str(POS[gp]), stub=5.08) if kind == 'g' else s.label(net, 'U1601', str(POS[gp]), stub=5.08))
    s.text('17 of the 64 holes: the top row (VBUS: 5 V in, its LDO makes the 3V3; USB D+/D-, 27R on\nthe module; RUN, '
           'BOOTSEL; the GND corners), the right edge (tool link, boost, sense ADCs:\nGP40 ADC0 = 16 V/11, GP42 ADC2 = 5 V/2), '
           'GP21/23/25 + GP45 (ADC5) on to the fire board.\nAvoid: GP47 (PSRAM CS), GP30, GP39 (module parts: check).', 139.7, 165.1)
    _conn(s, 'J1606', 'service pads', 3, 152.4, 205.74, {1: 'MCU_RUN', 2: 'MCU_BOOT', 3: 'GND'})
    s.text('J1606: RUN / BOOTSEL to GND with\ntweezers (no buttons on the module).', 160.02, 200.66)
    s.enclose(134.62, 48.26, 264.16, 213.36, 'RP2350B Core (up)')

    # --- the boost: soft switch + MIC2288 ------------------------------------------------------------------
    s.title_text('16 V: SOFT SWITCH + BOOST (MIC2288)', 276.86, 53.34)
    q = s.place(s.use('Transistor_FET', 'Q_PMOS_GSD'), 'Q1602', 'AO3407A', 299.72, 81.28, rot=270)
    _fields(s, q, 279.4, 83.82, ang=270)
    src = s.P(q, 'S')
    v5_ink = (g(src[0] - 5.08), src[1])
    s.wire(src, v5_ink)
    s.power_at('+5V', v5_ink, net='+5V_INK')
    d = s.P(q, 'D')
    s.wire(d, (g(d[0] + 5.08), d[1]))
    s.power_at('+5V', (g(d[0] + 5.08), d[1]), net='+5V_BOOST')
    s.flag_at((g(d[0] + 5.08), d[1]))
    gt = s.P(q, 'G')
    s.wire(gt, (gt[0], g(gt[1] - 5.08)))
    s.label_at('SS_GATE', (gt[0], g(gt[1] - 5.08)), 90)
    _two(s, R, 'R1604', '100k', 287.02, 99.06, '+5V_INK', 'SS_GATE')
    _two(s, C, 'C1602', '1u', 299.72, 99.06, '+5V_BOOST', 'SS_GATE')
    _two(s, R, 'R1605', '10k', 312.42, 99.06, 'SS_GATE', 'SS_PULL')
    _fet(s, 'Q1603', 'AO3400A', 342.9, 101.6, 'SS_PULL', 'GND', 'BOOST_EN')
    _two(s, R, 'R1606', '4.7k', 327.66, 119.38, 'BOOST_EN', 'GND')
    s.text('Q1602: 5 V to the boost, off at reset (R1606, R1604).\nRamp ~10 ms (R1605 into C1602 on the Miller plateau):\n'
           'inrush into ~150 uF stays ~0.1 A. Off = the 16 V rail at 0 V\n(a plain boost passes ~4.6 V when disabled).\n'
           'Order: BOOST_EN, ~20 ms, then BOOST_RUN (bursts\nat first = a soft start); stop: BOOST_RUN low at once.\n'
           'R1606 4.7k: the one guard while the MCU isn\'t driving\n(the line drivers and BOOST_RUN have no pull-downs);\n'
           'stiff against RP2350-E9 (A2 chips: a weak pull-down\ncan leave a released pin at ~2 V).',
           276.86, 132.08)
    U = s.add_block(*boards.block(
        'MIC2288', 'Microchip MIC2288: 1.2 MHz boost, 34 V / 1.2 A switch, FB 1.24 V, SOT-23-5: 1 SW, 2 GND, 3 FB, 4 EN, '
        '5 VIN (check the datasheet)', left=[('VIN', PI, 5), ('EN', I, 4)], right=[('SW', P, 1), ('FB', I, 3)],
        bottom=[('GND', PI, 2)], value='MIC2288YD5'))
    s.place(U, 'U1602', 'MIC2288YD5 (SOT-23-5)', 393.7, 81.28)
    _fields(s, 'U1602', 388.62, 60.96)
    _net(s, 'U1602', '5', '+5V_BOOST')
    s.label('BOOST_RUN', 'U1602', '4', stub=7.62)
    s.label('BOOST_SW', 'U1602', '1', stub=5.08)
    s.label('BOOST_FB', 'U1602', '3', stub=5.08)
    gnd(s, 'U1602', '2')
    _two(s, C, 'C1603', '22u', 363.22, 101.6, '+5V_BOOST', 'GND')
    _two(s, s.use('Device', 'L'), 'L1601', '10uH', 375.92, 101.6, '+5V_BOOST', 'BOOST_SW')
    s.place(s.use('Device', 'D_Schottky'), 'D1602', 'SS14', 421.64, 71.12)
    _fields(s, 'D1602', 416.56, 66.04)
    _net(s, 'D1602', '1', '+16V_INK')
    s.label('BOOST_SW', 'D1602', '2', stub=5.08)
    _two(s, C, 'C1604', '22u', 416.56, 101.6, '+16V_INK', 'GND')
    _two(s, C, 'C1605', '22u', 429.26, 101.6, '+16V_INK', 'GND')
    s.place(R, 'R1607', '118k', 441.96, 101.6)
    _net(s, 'R1607', '1', '+16V_INK')
    s.place(R, 'R1608', '10k', 441.96, 116.84)
    gnd(s, 'R1608', '2')
    fb = s.P('R1608', '1')
    s.wire(s.P('R1607', '2'), fb)
    s.place(C, 'C1606', 'DNP', 454.66, 101.6, dnp=True)
    _net(s, 'C1606', '1', '+16V_INK')
    corner = (s.P('C1606', '2')[0], fb[1])
    s.wire(fb, corner, s.P('C1606', '2'), chamfer=0)   # a square corner: the label sits on it
    s.label_at('BOOST_FB', corner, 0)
    s.place(s.use('Diode', 'SMAJ16A'), 'D1603', 'SMAJ16A', 467.36, 101.6, rot=270)
    _net(s, 'D1603', '1', '+16V_INK')
    _net(s, 'D1603', '2', 'GND')
    s.place(R, 'R1609', '10k', 480.06, 101.6)
    _net(s, 'R1609', '1', '+16V_INK')
    s.place(s.use('Device', 'LED'), 'D1604', 'red: 16 V', 480.06, 116.84, rot=90)
    _fields(s, 'D1604', 486.36, 115.57, ang=90)
    s.wire(s.P('R1609', '2'), s.P('D1604', '2'))
    gnd(s, 'D1604', '1')
    _two(s, R, 'R1610', '100k', 497.84, 101.6, '+16V_INK', 'V16_SENSE')
    _two(s, R, 'R1611', '10k', 510.54, 101.6, 'V16_SENSE', 'GND')
    _two(s, C, 'C1607', '100n', 523.24, 101.6, 'V16_SENSE', 'GND')
    _conn(s, 'J1602', 'bench 16 V', 2, 546.1, 76.2, {1: '+16V_INK', 2: 'GND'})
    s.flag_at(s.out('J1602', '1', 2.54))
    s.text('16 V = 1.24 x (1 + 118k/10k) = 15.9 V. L1601 SRN4018-100M (Isat >= 1 A), D1602 SS14 (the 0805 kit). 22u = 25 V X7R 1210.\n'
           'Out ~0.3 A max from 5 V (1.2 A switch); average < 0.1 A printing (a guess: measure).\n'
           'D1603: a runaway (open R1607) clamps at ~18 V and trips F1601. Firmware: V16_SENSE in band\n'
           'before any fire, else BOOST_EN low. C1606: feed-forward, per the datasheet if it rings.\n'
           'J1602: the bench supply on the rail, BOOST_EN low (the diode blocks it from the boost).\n'
           'SOT-23-5 has 0.95 pitch on one side: 0.45 pads = 0.5 gaps, under the 0.6 rule: on a coupon first.',
           363.22, 132.08)
    s.enclose(271.78, 48.26, 563.88, 162.56, '5 V -> 16 V')

    # --- the spine ---------------------------------------------------------------------------------------
    s.title_text('THE SPINE (J1604)', 276.86, 175.26)
    _spine(s, 'J1604', 312.42, 210.82, used=(1, 3, 5, 6, 7, 8, 9))     # 2, 4 (F3, F5): pass through, no copper here
    s.text('J1604: 16 V down to the driver board and up to the fire board;\nF3/F5 pass through (fire board <-> link); F3_EN, '
           'F5_EN, FX_IO,\nFX_ADC from the module (GP21, GP23, GP25, GP45 ADC5) up to the\nfire board. Pins 2, 4: no copper on this board.', 340.36, 193.04)
    s.enclose(271.78, 170.18, 563.88, 231.14, 'Spine')

    if standalone:
        s.flag_at(v5_ink)                                  # +5V_INK (the coupling drives it through F1601)
        s.flag_at(s.P('U1602', '2'))                       # GND
        s.flag_at(s.out('J1601', '1', 2.54))               # +5V_TOOL (from the coupling)
    else:
        s.flag_at(v5_ink)                                  # +5V_INK: F1601 (passive) drives it
    own_board(s, {
        'limn:Waveshare_Core2350B_up': 'U1601', 'limn:SOT-23-5_Narrow': 'U1602', SOT23: 'Q1601 Q1602 Q1603',
        R0805: 'R1601 R1602 R1603 R1604 R1605 R1606 R1607 R1608 R1609 R1610 R1611 R1612 R1613',
        C0805: 'C1601 C1602 C1606 C1607 C1608', C1210: 'C1603 C1604 C1605',
        'Inductor_SMD:L_Bourns-SRN4018': 'L1601', 'Diode_SMD:D_SMA': 'D1602 D1603', 'Diode_SMD:D_SOD-123F': 'D1601',
        'LED_SMD:LED_0805_2012Metric_Pad1.15x1.40mm_HandSolder': 'D1604',
        'Fuse:Fuse_1206_3216Metric_Pad1.42x1.75mm_HandSolder': 'F1601',
        'limn:Wire_pads_1x05_SMD': 'J1601', 'limn:Wire_pads_1x02_SMD': 'J1602', 'limn:Wire_pads_1x03_SMD': 'J1606',
        SPINE_FP: 'J1604'},
        standalone=standalone)


def inkjet_fire_v0_sheet(s, standalone=False):
    '''Fire board v0 (2026-12-07): no switch. Each F line sits on a cap charged from 16 V through 10k: a fire takes
    at most 1/2 C V^2, a stuck nozzle gets 1.6 mA. Refs 14xx. In the machine it is the bench board (DNP): v1 is the
    tool's. Its own board: inkjet_fire_v0_board.kicad_pcb.'''
    R, C = s.use('Device', 'R'), s.use('Device', 'C')
    dnp = not standalone
    s.title_text('INKJET TOOL: FIRE BOARD v0, RC FEED (first fire, refs 14xx)', 15.24, 15.24)
    s.text('The first fire with the fewest unknowns in the way: no switch, no timing on F3/F5. Each F line is a cap charged from\n'
           '16 V through 10k. When the head selects nozzles, they take the cap\'s charge: energy per fire <= 1/2 C V^2\n'
           '(47n: 6 uJ, 100n: 13 uJ, 220n: 28 uJ at 16 V), refilled in ~3 x 10k x C (1.4 ms at 47n). Start small, step C (the\n'
           'second pad) or the bench volts until drops come. A stuck nozzle gets 16 V / 10k = 1.6 mA. Risk: nozzles may take\n'
           'charge while bits shift (stray dots): what v1\'s switches are for. On the spine: 16 V, F3, GND, F5 only.', 15.24, 22.86)
    _spine(s, 'J1401', 45.72, 83.82, used=(1, 2, 3, 4, 5))
    for i, (line, r, c1, c2) in enumerate((('F3', 'R1401', 'C1401', 'C1402'), ('F5', 'R1402', 'C1403', 'C1404'))):
        x = g(88.9 + 50.8 * i)
        _two(s, R, r, '10k', x, 76.2, '+16V_INK', f'INK_{line}', dnp=dnp)
        _two(s, C, c1, '47n', g(x + 15.24), 96.52, f'INK_{line}', 'GND', dnp=dnp)
        _two(s, C, c2, 'step', g(x + 27.94), 96.52, f'INK_{line}', 'GND', dnp=True)
    s.text('C1402/C1404: the energy step, fitted by hand on the bench.\nC0G/X7R 25 V; record C, volts and what printed.', 88.9, 116.84)
    if standalone:
        s.flag_at(s.out('J1401', '1', 2.54))
        s.flag_at(s.out('J1401', '3', 5.08))            # GND: at its symbol, the stub's end
    s.enclose(25.4, 50.8, 203.2, 127.0, 'Fire board v0 (bench)', planned=not standalone)
    own_board(s, {R0805: 'R1401 R1402', C0805: 'C1401 C1402 C1403 C1404', SPINE_FP: 'J1401'}, standalone=standalone)
    if dnp:
        _dnp(s, ('J1401',))


def inkjet_fire_v1_sheet(s, standalone=False):
    '''Fire board v1 (2026-12-07): F3/F5 switched from a ceramic bank by P-FETs, each gate pulled by an AO3400 whose
    gate is AC-coupled from F_EN (a hardware limit ~10 us, as Sprite_tm's), a snubber on each output, a shunt in the
    bank's return for the scope. Refs 15xx. Its own board: inkjet_fire_v1_board.kicad_pcb.'''
    R, C = s.use('Device', 'R'), s.use('Device', 'C')
    s.title_text('INKJET TOOL: FIRE BOARD v1, SWITCHED (refs 15xx)', 15.24, 15.24)
    s.text('F3/F5 = 16 V pulses (~1-2 us, up to ~1 A) from a ceramic bank next to the switches. High side AO3407A (Vgs +-20 V:\n'
           'the gate sees -16 V); its gate pulled down by an AO3400, up by 470R (off in ~0.7 us). The AO3400\'s gate is AC-coupled:\n'
           '10n + 1k = a hardware limit of ~10 us however long F_EN stays high (a hung MCU can\'t cook a heater); 1N4148W\n'
           'restores it after each pulse, so the on level holds at any duty. Snubber 2.7R + 10n per output (Sprite).\n'
           'R1520 (0.1R) in the bank\'s return: the pulse current on the scope (J1502). After v0 (energy, misfires) is known.',
           15.24, 22.86)
    _spine(s, 'J1501', 45.72, 78.74, used=(1, 2, 3, 4, 5, 6, 7, 8, 9))
    _conn(s, 'J1504', 'experiments: FX_IO, FX_ADC, GND', 3, 45.72, 99.06, {1: 'FX_IO', 2: 'FX_ADC', 3: 'GND'})
    s.text('J1501: the top of the spine (F3/GND/F5\ncarry the pulses). J1504: a GPIO + ADC5\nfor whatever the bench asks.', 22.86, 109.22)
    for i, line in enumerate(('F3', 'F5')):
        y0, k = g(129.54 + 60.96 * i), 10 * i
        qp, qn, rp, cc, rg, dc, rs, cs = (f'Q15{1 + k:02d}', f'Q15{2 + k:02d}', f'R15{1 + k:02d}', f'C15{1 + k:02d}',
                                          f'R15{2 + k:02d}', f'D15{1 + k:02d}', f'R15{3 + k:02d}', f'C15{2 + k:02d}')
        s.title_text(f'{line}', 27.94, g(y0 - 5.08))
        _flat(s, cc, '10n', 63.5, g(y0 + 25.4), f'INK_{line}_EN', f'{line}_PG', sym=C)
        _two(s, R, rg, '1k', 78.74, g(y0 + 33.02), f'{line}_PG', 'GND')
        s.place(s.use('Diode', '1N4148W'), dc, '1N4148W', 91.44, g(y0 + 33.02), rot=270)
        _net(s, dc, '1', f'{line}_PG')
        _net(s, dc, '2', 'GND')
        _fet(s, qn, 'AO3400A', 116.84, g(y0 + 20.32), f'{line}_GATE', 'GND', f'{line}_PG')
        _two(s, R, rp, '470R', 129.54, g(y0 + 5.08), '+16V_INK', f'{line}_GATE')
        s.place(s.use('Transistor_FET', 'Q_PMOS_GSD'), qp, 'AO3407A', 152.4, y0, rot=180)
        _fields(s, qp, 157.48, g(y0 + 6.35))
        _net(s, qp, '2', '+16V_INK')
        _net(s, qp, '3', f'INK_{line}', stub=5.08)
        _net(s, qp, '1', f'{line}_GATE', stub=5.08)
        s.place(R, rs, '2.7R', 185.42, g(y0 + 7.62))
        _net(s, rs, '1', f'INK_{line}')
        s.place(C, cs, '10n', 185.42, g(y0 + 20.32))
        s.wire(s.P(rs, '2'), s.P(cs, '1'))
        gnd(s, cs, '2')
    # the bank on the 16 V rail, its return through the shunt
    for j in range(4):
        _two(s, C, f'C152{j}', '22u', g(63.5 + 12.7 * j), 254.0, '+16V_INK', 'FIRE_RTN')
    _two(s, s.use('Device', 'C_Polarized'), 'C1524', '220u', 116.84, 254.0, '+16V_INK', 'FIRE_RTN', dnp=True)
    _two(s, R, 'R1520', '0.1R', 134.62, 254.0, 'FIRE_RTN', 'GND')
    _conn(s, 'J1502', 'scope: shunt', 2, 162.56, 251.46, {1: 'FIRE_RTN', 2: 'GND'})
    s.text('Bank: 4 x 22u 25 V X7R 1210 (~45 uF at 16 V): one group (~2 uC) droops ~45 mV; the boost refills between\n'
           'columns. C1524 (220u 35 V, DNP): the bench\'s bulk, if needed. R1520 (WSL1206): 1 A = 0.1 V on J1502.',
           55.88, 271.78)
    if standalone:
        s.flag_at(s.out('J1501', '1', 2.54))              # +16V_INK: the rail's corner
        s.flag_at(s.out('J1501', '3', 5.08))              # GND: at its symbol, the stub's end
    s.enclose(20.32, 50.8, 228.6, 281.94, 'Fire board v1 (the tool\'s)')
    own_board(s, {SOT23: 'Q1501 Q1502 Q1511 Q1512',
                  R0805: 'R1501 R1502 R1503 R1511 R1512 R1513',
                  'Resistor_SMD:R_1206_3216Metric_Pad1.30x1.75mm_HandSolder': 'R1520',
                  C0805: 'C1501 C1502 C1511 C1512', C1210: 'C1520 C1521 C1522 C1523',
                  'Capacitor_SMD:CP_Elec_8x10': 'C1524', 'Diode_SMD:D_SOD-123': 'D1501 D1511',
                  'limn:Wire_pads_1x02_SMD': 'J1502', 'limn:Wire_pads_1x03_SMD': 'J1504', SPINE_FP: 'J1501'},
              standalone=standalone)


def _dnp(s, refs):
    '''Mark placed parts DNP (a bench board drawn in the machine's project).'''
    from .core import stable, find
    ids = {stable('part', s.file, r) for r in refs}
    for it in s.items:
        if it[0] == 'symbol' and str(find(it, 'uuid')[0][1]) in ids:
            for x in it:
                if isinstance(x, list) and x[0] == 'dnp':
                    x[1] = 'yes'
