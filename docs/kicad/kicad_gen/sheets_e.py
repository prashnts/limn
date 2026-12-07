# Limn KiCad generator - sheets: the inkjet tool (an HP 302 cartridge on its own boards)
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# References: inkjet driver board 13xx, fire board v0 14xx, fire board v1 15xx.
#
# Three boards, plotted and etched on limn (single-sided, SMD only, gaps >= 0.6 mm except where noted):
# - the driver board: the coupling (5 V, GND, ID, USB), an RP2350B Core, the 16 V boost, 9 V, ten level-shifted
#   lines (5 x TC4427), the cart's connector, the fire header and a spare header;
# - a fire board on the 6-pin fire header: what powers F3/F5 (the nozzles' power). The unknowns live there:
#   v0 = an RC feed (no switch, energy set by a cap) for the first fire, v1 = switched (P-FET, hardware time limit).
# The cartridge with its pigtail soldered on is a module of its own (off the boards).
from . import boards
from .core import g
from .sheets_a import gnd
from .sheets_b import _pin_rail, own_board
from .sheets_c import _field

P, I, O, PI, PO, B = 'passive', 'input', 'output', 'power_in', 'power_out', 'bidirectional'
R0805 = 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder'
C0805 = 'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder'
C1210 = 'Capacitor_SMD:C_1210_3225Metric_Pad1.33x2.70mm_HandSolder'
SOT23 = 'limn:SOT-23_HandSolder'

# The RP2350B Core's pads (Waveshare Core2350B, 25.4 mm square, two rings at 2.54): only the outer ring is
# used (soldered flat, a window under it); pad numbers = the outer ring clockwise from the top-left corner,
# top view (limn:Waveshare_Core2350B_flat). Inner ring: GP1/3-13/16-28/31-43/46, 3V3, ADC_VREF, SWD: not used.
CORE = {'GND': (1, 10, 19, 28), 'GP0': 2, 'VBUS': 3, '3V3_EN': 4, 'RUN': 5, 'USB_DP': 6, 'USB_DM': 7, 'BOOTSEL': 8,
        'GP47': 9, 'GP45': 11, 'GP44': 12, 'GP42': 13, 'GP40': 14, 'GP38': 15, 'GP36': 16, 'GP34': 17, 'GP32': 18,
        'GP30': 20, 'GP29': 21, 'GP27': 22, 'GP25': 23, 'GP23': 24, 'GP21': 25, 'GP19': 26, 'GP17': 27,
        'GP15': 29, 'GP14': 30, 'GP12': 31, 'GP10': 32, 'GP8': 33, 'GP6': 34, 'GP4': 35, 'GP2': 36}

# The PIO stream: one state machine, OUT pins GP2..GP29 (28 bits). Only the outer-ring pins in it are set to
# PIO (left column even, GP15, bottom row odd); the inner ones stay unused. F3_EN/F5_EN ride in the same words.
STREAM = [('GP2', 'S1'), ('GP4', 'S2'), ('GP6', 'S3'), ('GP8', 'S4'), ('GP10', 'S5'), ('GP12', 'DCLK'),
          ('GP14', 'D1'), ('GP15', 'D2'), ('GP17', 'D3'), ('GP19', 'CSYNC')]
OTHER = [('GP21', 'INK_F3_EN', 'g'), ('GP23', 'INK_F5_EN', 'g'), ('GP25', 'BOOST_EN', 'l'), ('GP27', 'TOOL_TX', 'l'),
         ('GP29', 'TOOL_RX', 'l'), ('GP32', 'EXP_A', 'l'), ('GP34', 'EXP_B', 'l'), ('GP36', 'EXP_C', 'l'),
         ('GP40', 'V16_SENSE', 'l'), ('GP42', 'V5_SENSE', 'l'), ('GP44', 'EXP_AN', 'l'), ('GP45', 'BOOST_RUN', 'l')]

# Five TC4427 (dual, non-inverting, 4.5-18 V, 3.3 V inputs): 2 lines each. 16 V: S1-S5 + DCLK, 9 V: D1-D3 + CSYNC
DRIVERS = [('U1304', '+16V_INK', 'S1', 'S2'), ('U1305', '+16V_INK', 'S3', 'S4'), ('U1306', '+16V_INK', 'S5', 'DCLK'),
           ('U1307', '+9V_INK', 'D1', 'D2'), ('U1308', '+9V_INK', 'D3', 'CSYNC')]

# The cart connector (J1303, 2 x 8, 2.54): our order (the pigtail maps the cart's pads onto it). F next to GND
CART_CONN = {1: 'INK_F3', 2: 'INK_F5', 3: 'GND', 4: 'GND', 5: 'INK_S1', 6: 'INK_S2', 7: 'INK_S3', 8: 'INK_S4',
             9: 'INK_S5', 10: 'INK_DCLK', 11: 'INK_D1', 12: 'INK_D2', 13: 'INK_D3', 14: 'INK_CSYNC',
             15: 'CART_X8', 16: 'CART_X13'}
# The cart's 16 contacts in Sprite_tm's J4 order (magicbrush printcart.sch, CC BY-SA 4.0); 8 and 13 unused there
SPRITE_J4 = {1: 'INK_S5', 2: 'INK_D3', 3: 'INK_CSYNC', 4: 'INK_F5', 5: 'INK_S1', 6: 'INK_S4', 7: 'INK_S2', 8: 'CART_X8',
             9: 'GND', 10: 'INK_S3', 11: 'INK_DCLK', 12: 'INK_D1', 13: 'CART_X13', 14: 'INK_D2', 15: 'INK_F3', 16: 'GND'}
FIRE = {1: '+16V_INK', 2: 'INK_F3_EN', 3: 'INK_F3', 4: 'GND', 5: 'INK_F5', 6: 'INK_F5_EN'}   # the 6-pin fire header:
# F3, GND, F5 side by side (the pulse loop), each EN by its line, the boost's 16 V on the end pin
GLOBAL = {'INK_F3', 'INK_F5', 'INK_F3_EN', 'INK_F5_EN', 'TOOL_ID', 'TOOL_USB_DP', 'TOOL_USB_DN'}
RAIL = {'+5V_TOOL': '+5V', '+5V_INK': '+5V', '+5V_BOOST': '+5V', '+16V_INK': '+15V', '+9V_INK': '+9V'}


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


def inkjet_driver_sheet(s, standalone=False):
    '''The inkjet tool's driver board (2026-12-07): refs 13xx. Its own board: inkjet_driver_board.kicad_pcb.'''
    s.paper = 'A2'
    R, C = s.use('Device', 'R'), s.use('Device', 'C')
    s.title_text('INKJET TOOL: DRIVER BOARD (an HP 302 on limn, refs 13xx)', 15.24, 15.24)
    s.text('A tool of class USB: 5 V + GND + ID on the coupling\'s screws, D+/D- + GND + ID on its pogo pins (sheet Toolhead).\n'
           '5 V budget 1.2 A, off before undocking (unpowered in the dock). The MCU streams Sprite_tm\'s waveform from one PIO\n'
           'state machine; TC4427s lift it to 16 V (S1-S5, DCLK) and 9 V (D1-D3, CSYNC). F3/F5 (the nozzles\' power, up to ~1 A\n'
           'for us) come from the fire board on J1304: the unknowns (energy, switch, misfires) live there, not here.\n'
           'Every board is plotted + etched on limn (single-sided, SMD, gaps >= 0.6 mm) or perfboard; no converter modules.\n'
           'Plan, numbers, decisions: lab Projects/limn/Inkjet tool.', 15.24, 22.86)

    # --- the coupling: 5 V in, ID + link, USB -------------------------------------------------------------
    s.title_text('COUPLING: 5 V IN, ID, USB', 20.32, 53.34)
    _conn(s, 'J1301', 'coupling wires', 5, 50.8, 76.2,
          {1: '+5V_TOOL', 2: 'TOOL_ID', 3: 'TOOL_USB_DP', 4: 'TOOL_USB_DN', 5: 'GND'}, note='5 wires from the tool plate')
    _flat(s, 'F1301', 'MF-NSMF110-2', 71.12, 68.58, '+5V_TOOL', '+5V_INK', sym=s.use('Device', 'Polyfuse'))
    _fields(s, 'F1301', 73.66, 72.39, ang=90)
    s.place(s.use('Diode', 'SMF5V0A'), 'D1301', 'SMF5.0A', 83.82, 86.36, rot=270)
    _net(s, 'D1301', '1', '+5V_INK')
    _net(s, 'D1301', '2', 'GND')
    _two(s, C, 'C1301', '10u', 93.98, 86.36, '+5V_INK', 'GND')
    _two(s, R, 'R1312', '10k', 104.14, 86.36, '+5V_INK', 'V5_SENSE')
    _two(s, R, 'R1313', '10k', 114.3, 86.36, 'V5_SENSE', 'GND')
    _two(s, C, 'C1308', '100n', 124.46, 86.36, 'V5_SENSE', 'GND')
    s.text('F1301: the tool\'s own fuse (LIT has F953). C1301 <= 10 uF\n(the coupling\'s rule): the boost\'s caps sit behind the soft\n'
           'switch. D1301: ESD at the screws. V5_SENSE = 5 V / 2.\nBench: a cut USB cable on J1301 (5 V, GND, D+, D-), ID open.', 20.32, 104.14)

    _two(s, R, 'R1301', '22k', 27.94, 132.08, 'TOOL_ID', 'GND')
    _fet(s, 'Q1301', 'AO3400A', 66.04, 132.08, 'TOOL_ID', 'GND', 'TOOL_TX')
    _two(s, R, 'R1302', '100k', 86.36, 142.24, 'TOOL_TX', 'GND')
    _two(s, R, 'R1303', '100k', 109.22, 132.08, 'TOOL_ID', 'TOOL_RX')
    s.text('ID: 22k to GND = "id" on LIT (ADC between ~0.3k and ~110k; >= 4.7k for a talking tool:\nLIT\'s 1k pull-up holds the '
           'link high through it). Link (later, half duplex): TX = Q1301\nopen drain, RX through 100k. Unpowered: Q1301 off (R1302), '
           'RX leaks < 40 uA.', 20.32, 152.4)
    s.enclose(17.78, 48.26, 132.08, 162.56, 'Coupling')

    # --- the MCU -------------------------------------------------------------------------------------------
    s.title_text('MCU: WAVESHARE CORE2350B (RP2350B)', 139.7, 53.34)
    right = [(gp, B, CORE[gp]) for gp, _ in STREAM] + [None] + [(gp, B, CORE[gp]) for gp, _, _ in OTHER]
    left = [('VBUS', PI, CORE['VBUS']), None, ('USB_DP', B, CORE['USB_DP']), ('USB_DM', B, CORE['USB_DM']), None,
            ('RUN', I, CORE['RUN']), ('BOOTSEL', I, CORE['BOOTSEL'])]
    bottom = [('GND', PI, n) for n in CORE['GND']]
    M = s.add_block(*boards.block(
        'Waveshare_Core2350B', 'Waveshare Core2350B: RP2350B, 16 MB flash, 25.4 x 25.4, 64 pads in two rings (2.54). '
        'Outer ring only, soldered flat over a window; pin numbers = the outer ring clockwise from the top-left corner',
        left=left, right=right, bottom=bottom, value='Waveshare Core2350B'))
    s.place(M, 'U1301', 'Waveshare Core2350B (RP2350B)', 190.5, 114.3)
    _net(s, 'U1301', str(CORE['VBUS']), '+5V_INK')
    s.glabel('TOOL_USB_DP', 'U1301', str(CORE['USB_DP']), stub=5.08)
    s.glabel('TOOL_USB_DN', 'U1301', str(CORE['USB_DM']), stub=5.08)
    s.label('MCU_RUN', 'U1301', str(CORE['RUN']), stub=5.08)
    s.label('MCU_BOOT', 'U1301', str(CORE['BOOTSEL']), stub=5.08)
    for n in CORE['GND']:
        gnd(s, 'U1301', str(n))
    for gp, line in STREAM:
        s.label(f'LS_{line}', 'U1301', str(CORE[gp]), stub=5.08)
    for gp, net, kind in OTHER:
        (s.glabel(net, 'U1301', str(CORE[gp]), stub=5.08) if kind == 'g' else s.label(net, 'U1301', str(CORE[gp]), stub=5.08))
    s.text('5 V on VBUS (its own LDO, ME6217: 3V3 for the RP2350). USB: the tool\'s D+/D- (27R on the module).\n'
           'GP2-GP19: one PIO SM, OUT pins GP2..GP29 (the inner-ring pins in that range stay unused).\n'
           'F3_EN/F5_EN in the same words. GP25 BOOST_EN (soft switch), GP45 BOOST_RUN (the MIC2288).\nGP40/42 ADC: 16 V/11, 5 V/2.\n'
           'Avoid: GP47 (PSRAM CS), GP30, GP39 (module parts: check). Inner ring: no pads.', 139.7, 172.72)
    _conn(s, 'J1306', 'service pads', 3, 152.4, 205.74, {1: 'MCU_RUN', 2: 'MCU_BOOT', 3: 'GND'})
    s.text('J1306: RUN / BOOTSEL to GND with\ntweezers (no buttons on the module).', 160.02, 200.66)
    s.enclose(134.62, 48.26, 264.16, 213.36, 'MCU')

    # --- the boost: soft switch + MIC2288 ------------------------------------------------------------------
    s.title_text('16 V: SOFT SWITCH + BOOST (MIC2288)', 276.86, 53.34)
    q = s.place(s.use('Transistor_FET', 'Q_PMOS_GSD'), 'Q1302', 'AO3407A', 299.72, 81.28, rot=270)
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
    _two(s, R, 'R1304', '100k', 287.02, 99.06, '+5V_INK', 'SS_GATE')
    _two(s, C, 'C1302', '1u', 299.72, 99.06, '+5V_BOOST', 'SS_GATE')
    _two(s, R, 'R1305', '10k', 312.42, 99.06, 'SS_GATE', 'SS_PULL')
    _fet(s, 'Q1303', 'AO3400A', 342.9, 101.6, 'SS_PULL', 'GND', 'BOOST_EN')
    _two(s, R, 'R1306', '100k', 327.66, 119.38, 'BOOST_EN', 'GND')
    s.text('Q1302: 5 V to the boost, off at reset (R1306, R1304).\nRamp ~10 ms (R1305 into C1302 on the Miller plateau):\n'
           'inrush into ~150 uF stays ~0.1 A. Off = the 16 V rail at 0 V\n(a plain boost passes ~4.6 V when disabled).\n'
           'Order: BOOST_EN, ~20 ms, then BOOST_RUN (bursts\nat first = a soft start); stop: BOOST_RUN low at once.',
           276.86, 132.08)

    U = s.add_block(*boards.block(
        'MIC2288', 'Microchip MIC2288: 1.2 MHz boost, 34 V / 1.2 A switch, FB 1.24 V, SOT-23-5: 1 SW, 2 GND, 3 FB, 4 EN, '
        '5 VIN (check the datasheet)', left=[('VIN', PI, 5), ('EN', I, 4)], right=[('SW', P, 1), ('FB', I, 3)],
        bottom=[('GND', PI, 2)], value='MIC2288YD5'))
    s.place(U, 'U1302', 'MIC2288YD5 (SOT-23-5)', 393.7, 81.28)
    _fields(s, 'U1302', 388.62, 60.96)
    _net(s, 'U1302', '5', '+5V_BOOST')
    s.label('BOOST_RUN', 'U1302', '4', stub=7.62)
    _two(s, R, 'R1314', '100k', 358.14, 68.58, 'BOOST_RUN', 'GND')
    s.label('BOOST_SW', 'U1302', '1', stub=5.08)
    s.label('BOOST_FB', 'U1302', '3', stub=5.08)
    gnd(s, 'U1302', '2')
    _two(s, C, 'C1303', '22u', 363.22, 101.6, '+5V_BOOST', 'GND')
    _two(s, s.use('Device', 'L'), 'L1301', '10uH', 375.92, 101.6, '+5V_BOOST', 'BOOST_SW')
    s.place(s.use('Device', 'D_Schottky'), 'D1302', 'SS14', 421.64, 71.12)
    _fields(s, 'D1302', 416.56, 66.04)
    _net(s, 'D1302', '1', '+16V_INK')
    s.label('BOOST_SW', 'D1302', '2', stub=5.08)
    _two(s, C, 'C1304', '22u', 416.56, 101.6, '+16V_INK', 'GND')
    _two(s, C, 'C1305', '22u', 429.26, 101.6, '+16V_INK', 'GND')
    s.place(R, 'R1307', '118k', 441.96, 101.6)
    _net(s, 'R1307', '1', '+16V_INK')
    s.place(R, 'R1308', '10k', 441.96, 116.84)
    gnd(s, 'R1308', '2')
    fb = s.P('R1308', '1')
    s.wire(s.P('R1307', '2'), fb)
    s.place(C, 'C1306', 'DNP', 454.66, 101.6, dnp=True)
    _net(s, 'C1306', '1', '+16V_INK')
    corner = (s.P('C1306', '2')[0], fb[1])
    s.wire(fb, corner, s.P('C1306', '2'), chamfer=0)   # a square corner: the label sits on it
    s.label_at('BOOST_FB', corner, 0)
    s.place(s.use('Diode', 'SMAJ16A'), 'D1303', 'SMAJ16A', 467.36, 101.6, rot=270)
    _net(s, 'D1303', '1', '+16V_INK')
    _net(s, 'D1303', '2', 'GND')
    s.place(R, 'R1309', '10k', 480.06, 101.6)
    _net(s, 'R1309', '1', '+16V_INK')
    s.place(s.use('Device', 'LED'), 'D1304', 'red: 16 V', 480.06, 116.84, rot=90)
    _fields(s, 'D1304', 486.36, 115.57, ang=90)
    s.wire(s.P('R1309', '2'), s.P('D1304', '2'))
    gnd(s, 'D1304', '1')
    _two(s, R, 'R1310', '100k', 497.84, 101.6, '+16V_INK', 'V16_SENSE')
    _two(s, R, 'R1311', '10k', 510.54, 101.6, 'V16_SENSE', 'GND')
    _two(s, C, 'C1307', '100n', 523.24, 101.6, 'V16_SENSE', 'GND')
    _conn(s, 'J1302', 'bench 16 V', 2, 546.1, 76.2, {1: '+16V_INK', 2: 'GND'})
    s.flag_at(s.out('J1302', '1', 2.54))
    s.text('16 V = 1.24 x (1 + 118k/10k) = 15.9 V. L1301 SRN4018-100M (Isat >= 1 A), D1302 SS14 (the 0805 kit). 22u = 25 V X7R 1210.\n'
           'Out ~0.3 A max from 5 V (1.2 A switch); average < 0.1 A printing (a guess: measure).\n'
           'D1303: a runaway (open R1307) clamps at ~18 V and trips F1301. Firmware: V16_SENSE in band\n'
           'before any fire, else BOOST_EN low. C1306: feed-forward, per the datasheet if it rings.\n'
           'J1302: the bench supply on the rail, BOOST_EN low (the diode blocks it from the boost).\n'
           'SOT-23-5 has 0.95 pitch on one side: 0.45 pads = 0.5 gaps, under the 0.6 rule: on a coupon first.',
           363.22, 132.08)
    s.enclose(271.78, 48.26, 563.88, 162.56, '5 V -> 16 V')

    # --- 9 V -------------------------------------------------------------------------------------------------
    s.title_text('9 V (D1-D3, CSYNC)', 276.86, 175.26)
    s.place(s.use('Regulator_Linear', 'L78L09_SOT89'), 'U1303', 'L78L09ABUTR', 304.8, 193.04)
    _fields(s, 'U1303', 308.61, 201.93)
    _net(s, 'U1303', '3', '+16V_INK')
    _net(s, 'U1303', '1', '+9V_INK')
    gnd(s, 'U1303', '2')
    _two(s, C, 'C1309', '1u', 284.48, 200.66, '+16V_INK', 'GND')
    _two(s, C, 'C1310', '1u', 325.12, 200.66, '+9V_INK', 'GND')
    s.text('A few mA: two TC4427s. Dropout ~1.7 V:\nworks from 11 V up (a lower 16 V on the bench).', 276.86, 213.36)
    s.enclose(271.78, 170.18, 363.22, 223.52, '16 V -> 9 V')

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
            _two(s, R, f'R13{k + j}', '10k', g(x - 38.1 + 10.16 * j), g(y + 20.32), f'LS_{line}', 'GND')
            _two(s, R, f'R13{k + j + 10}', '47R', g(x + 27.94 + 10.16 * j), g(y + 20.32), f'DRV_{line}', f'INK_{line}')
        _two(s, C, f'C13{11 + 2 * i}', '1u', g(x - 20.32), g(y - 22.86), rail, 'GND')
        _two(s, C, f'C13{12 + 2 * i}', '100n', g(x - 10.16), g(y - 22.86), rail, 'GND')
    s.text('Per line: 10k pull-down on the input (defined while the MCU boots; the boost is off then anyway), 47R in\n'
           'series out (the pigtail rings). Per chip: 1u 25 V + 100n at VDD. Push-pull, ~30 ns edges, no static current\n'
           '(an AO3400 + pull-up per line would need ~1k for 0.4 us edges: ~80 mA from the 16 V).\n'
           'D lines: 0 = fire (Sprite). Idle: the MCU holds every line low, F3/F5 off; always low while 16 V is off (inputs <= VDD + 0.3).',
           20.32, 312.42)
    s.enclose(17.78, 231.14, 538.48, 325.12, 'Level shifting')

    # --- connectors: the cart, the fire board, the spare header ----------------------------------------------
    s.title_text('CART (J1303), FIRE (J1304), SPARE (J1305)', 375.92, 175.26)
    s.place(s.use('Connector_Generic', 'Conn_02x08_Odd_Even'), 'J1303', 'cart pigtail, 2 x 8', 403.86, 200.66)
    _fields(s, 'J1303', 398.78, 185.42)
    for k, net in CART_CONN.items():
        _net(s, 'J1303', str(k), net, stub=5.08)
    _conn(s, 'J1304', 'fire board header, 1 x 6', 6, 467.36, 195.58, FIRE)
    _conn(s, 'J1305', 'spare: EXP', 6, 520.7, 195.58,
          {1: '+5V_INK', 2: 'EXP_A', 3: 'EXP_B', 4: 'EXP_C', 5: 'EXP_AN', 6: 'GND'})
    s.text('J1303: F3/F5 by the two GNDs, logic after. 15/16 = the cart\'s unused\npads (8, 13 in Sprite\'s J4): wired through, '
           'probe later.\nJ1304: 1 +16V, 2 F3_EN, 3 F3, 4 GND, 5 F5, 6 F5_EN (all fire boards).\nJ1305: the dock\'s anti-drying '
           'is LIT\'s (the tool is unpowered docked);\nspare GPIOs (GP32/34/36) + ADC (GP44) for whatever the tool needs.',
           375.92, 213.36)
    s.enclose(370.84, 170.18, 563.88, 228.6, 'Connectors')

    # --- the cart module (off the board) ---------------------------------------------------------------------
    s.title_text('CART MODULE: HP 302 + PIGTAIL (off the board)', 20.32, 342.9)
    _conn(s, 'J1307', 'HP 302 pads (Sprite\'s J4 order)', 16, 60.96, 373.38, SPRITE_J4, on_board=False,
          note='16 wires (30 AWG) soldered on the pads, a thin jig on the contact face, a 2 x 8 housing')
    s.text('The cartridge with 16 wires soldered on its pads (the user, 2026-12-07), spread by a 2-3 mm jig on\n'
           'the contact face, into a 2 x 8 Dupont housing in J1303\'s order: cart + pigtail = a plug-in module.\n'
           'Pad -> J4 numbers: TO FILL IN from a photo of the contact face (Sprite\'s netlist names only).\n'
           'Pads 8 and 13: unused by Sprite; brought out on J1303 15/16.', 83.82, 355.6)
    s.enclose(17.78, 337.82, 236.22, 403.86, 'Cart module (cartridge + pigtail)')

    s.title_text('OPEN', 254.0, 342.9)
    s.text('- the Core2350B\'s bottom side (photo): parts there? the window fits them\n'
           '- the cart\'s pad map (J4 numbers), which pads are GND\n'
           '- the MIC2288 pinout vs its datasheet; SOT-23-5 on an etch coupon\n'
           '- the fire board: v0 (RC, sheet Inkjet fire v0) first, v1 (switched) after the bench\n'
           '- 15 V vs 16 V (the bench sweep): R1307 sets it\n'
           '- the boards\' outlines: after the tool body\'s CAD', 254.0, 350.52)

    if standalone:
        s.flag_at(v5_ink)                                  # +5V_INK (the coupling drives it through F1301)
        s.flag_at(s.P('U1302', '2'))                       # GND
        s.flag_at(s.out('J1301', '1', 2.54))               # +5V_TOOL (from the coupling)
    else:
        s.flag_at(v5_ink)                                  # +5V_INK: F1301 (passive) drives it
    own_board(s, {
        'limn:Waveshare_Core2350B_flat': 'U1301', 'limn:SOT-23-5_Narrow': 'U1302',
        'limn:SOT-89-3_Etch': 'U1303',
        'Package_SO:SOIC-8_3.9x4.9mm_P1.27mm': 'U1304 U1305 U1306 U1307 U1308',
        SOT23: 'Q1301 Q1302 Q1303',
        R0805: 'R1301 R1302 R1303 R1304 R1305 R1306 R1307 R1308 R1309 R1310 R1311 R1312 R1313 R1314 ' +
               ' '.join(f'R13{n}' for n in range(20, 40)),
        C0805: 'C1301 C1302 C1306 C1307 C1308 C1309 C1310 ' + ' '.join(f'C13{n}' for n in range(11, 21)),
        C1210: 'C1303 C1304 C1305',
        'Inductor_SMD:L_Bourns-SRN4018': 'L1301', 'Diode_SMD:D_SMA': 'D1302 D1303', 'Diode_SMD:D_SOD-123F': 'D1301',
        'LED_SMD:LED_0805_2012Metric_Pad1.15x1.40mm_HandSolder': 'D1304',
        'Fuse:Fuse_1206_3216Metric_Pad1.42x1.75mm_HandSolder': 'F1301',
        'limn:Wire_pads_1x05_SMD': 'J1301', 'limn:Wire_pads_1x02_SMD': 'J1302', 'limn:Wire_pads_1x03_SMD': 'J1306',
        'Connector_PinHeader_2.54mm:PinHeader_2x08_P2.54mm_Vertical_SMD': 'J1303',
        'Connector_PinHeader_2.54mm:PinHeader_1x06_P2.54mm_Vertical_SMD_Pin1Left': 'J1304 J1305'},
        standalone=standalone)


def _fire_header(s, ref, x, y, used):
    '''The fire board's half of the 6-pin header (a socket): the pins it uses get their nets.'''
    _conn(s, ref, 'fire header (socket), 1 x 6', 6, x, y, {k: v for k, v in FIRE.items() if k in used})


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
           'charge while bits shift (stray dots): what v1\'s switches are for. F3_EN/F5_EN: not used here.', 15.24, 22.86)
    _fire_header(s, 'J1401', 45.72, 81.28, used=(1, 3, 4, 5))
    for i, (line, r, c1, c2) in enumerate((('F3', 'R1401', 'C1401', 'C1402'), ('F5', 'R1402', 'C1403', 'C1404'))):
        x = g(88.9 + 50.8 * i)
        _two(s, R, r, '10k', x, 76.2, '+16V_INK', f'INK_{line}', dnp=dnp)
        _two(s, C, c1, '47n', g(x + 15.24), 96.52, f'INK_{line}', 'GND', dnp=dnp)
        _two(s, C, c2, 'step', g(x + 27.94), 96.52, f'INK_{line}', 'GND', dnp=True)
    s.text('C1402/C1404: the energy step, fitted by hand on the bench.\nC0G/X7R 25 V; record C, volts and what printed.', 88.9, 116.84)
    if standalone:
        s.flag_at(s.out('J1401', '1', 2.54))
        s.flag_at(s.out('J1401', '4', 5.08))            # GND: at its symbol, the stub's end
    s.enclose(25.4, 50.8, 203.2, 127.0, 'Fire board v0 (bench)', planned=not standalone)
    own_board(s, {R0805: 'R1401 R1402', C0805: 'C1401 C1402 C1403 C1404',
                  'Connector_PinSocket_2.54mm:PinSocket_1x06_P2.54mm_Vertical_SMD_Pin1Left': 'J1401'},
              standalone=standalone)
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
    _fire_header(s, 'J1501', 45.72, 71.12, used=(1, 2, 3, 4, 5, 6))
    s.text('J1501: the socket on the driver\'s J1304,\nshort traces: F3/GND/F5 carry the pulses.', 22.86, 86.36)
    for i, line in enumerate(('F3', 'F5')):
        y0, k = g(106.68 + 66.04 * i), 10 * i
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
        _two(s, C, f'C152{j}', '22u', g(63.5 + 12.7 * j), 238.76, '+16V_INK', 'FIRE_RTN')
    _two(s, s.use('Device', 'C_Polarized'), 'C1524', '220u', 116.84, 238.76, '+16V_INK', 'FIRE_RTN', dnp=True)
    _two(s, R, 'R1520', '0.1R', 134.62, 238.76, 'FIRE_RTN', 'GND')
    _conn(s, 'J1502', 'scope: shunt', 2, 162.56, 236.22, {1: 'FIRE_RTN', 2: 'GND'})
    s.text('Bank: 4 x 22u 25 V X7R 1210 (~45 uF at 16 V): one group (~2 uC) droops ~45 mV; the boost refills between\n'
           'columns. C1524 (220u 35 V, DNP): the bench\'s bulk, if needed. R1520 (WSL1206): 1 A = 0.1 V on J1502.',
           55.88, 256.54)
    if standalone:
        s.flag_at(s.out('J1501', '1', 2.54))              # +16V_INK: the rail's corner
        s.flag_at(s.out('J1501', '4', 5.08))              # GND: at its symbol, the stub's end
    s.enclose(20.32, 50.8, 228.6, 264.16, 'Fire board v1 (the tool\'s)')
    own_board(s, {SOT23: 'Q1501 Q1502 Q1511 Q1512',
                  R0805: 'R1501 R1502 R1503 R1511 R1512 R1513',
                  'Resistor_SMD:R_1206_3216Metric_Pad1.30x1.75mm_HandSolder': 'R1520',
                  C0805: 'C1501 C1502 C1511 C1512', C1210: 'C1520 C1521 C1522 C1523',
                  'Capacitor_SMD:CP_Elec_8x10': 'C1524', 'Diode_SMD:D_SOD-123': 'D1501 D1511',
                  'limn:Wire_pads_1x02_SMD': 'J1502',
                  'Connector_PinSocket_2.54mm:PinSocket_1x06_P2.54mm_Vertical_SMD_Pin1Left': 'J1501'},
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
