# Limn KiCad generator - sheets: the inkjet tool v1, "from the drawer" (2026-12-08)
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# References: v1 driver board 17xx, v1 power board 18xx. Two boards of their own (inkjet_v1_*_board), not in the
# machine's sheets: the phase 2 boards (sheets_e) stay the machine's plan.
#
# v1 (user, 2026-12-08): software first, every part from the drawer (kits + LIT spares), phase 2 swaps in the good
# parts block by block. The same stack on the lid as phase 2 (sheets_e): the driver board bonded to the lid, the
# RP2350B Core, the power board over it; the same Core pins (DOWN / UP), the same 15 link pads, the same spine (1
# +16V, 3 GND, 5 GND, 6 F3_EN, 7 F5_EN here; 2, 4, 8, 9 unused). Lab: Projects/limn/Inkjet tool, "v1: drawer build".
from . import boards
from .core import g, block
from .sheets_a import gnd
from .sheets_b import _pin_rail, own_board
from .sheets_e import POS, _fields, _module, R0805, C0805, SOT23

P, I, O, PI, PO, B = 'passive', 'input', 'output', 'power_in', 'power_out', 'bidirectional'
RAIL = {'+5V_TOOL': '+5V', '+5V_SW': '+5V', '+16V_INK': '+15V', '+9V_INK': '+9V'}
GLOBAL = {'INK_F3_EN', 'INK_F5_EN', 'TOOL_ID', 'TOOL_USB_DP', 'TOOL_USB_DN'}
SOD123, SOD123F, SMA = 'Diode_SMD:D_SOD-123', 'Diode_SMD:D_SOD-123F', 'Diode_SMD:D_SMA'
L_DRUM = 'limn:L_Drum_CD54-CD75'
# the ten lines: (line, Core pin via STREAM, rail of its pull-up); 0 = fire on D (Sprite)
# board order: the 16 V lines on the odd rows (the right column of cells), the 9 V lines on the even rows (the left
# column): each column's pull-ups then share one rail, one bus wire along their rail pads
STREAM_V1 = [('GP2', 'S1'), ('GP4', 'D1'), ('GP6', 'S2'), ('GP8', 'D2'), ('GP10', 'S3'), ('GP12', 'D3'),
             ('GP14', 'S4'), ('GP15', 'CSYNC'), ('GP17', 'S5'), ('GP19', 'DCLK')]
LINES = [(line, gp, '+9V_INK' if line in ('D1', 'D2', 'D3', 'CSYNC') else '+16V_INK') for gp, line in STREAM_V1]
# the cart's pigtail: one wire per pad (v1 solders the wires, user 2026-12-07), placed where each line's cell is
# the wires that get pads (the top strip, over the module's edge): the pulse path (F5, GND, GND, F3); the ten line
# wires land on their drain pads (the hand-solder SOT-23 pad runs ~1.4 mm past the lead)
CART = [('J1721', 'GND'), ('J1722', 'INK_F3'), ('J1723', 'INK_F5'), ('J1724', 'GND')]
# the v1 spine: 5 pads at the bottom edge, past the module (16 V, GND, the fire enables)
SPINE_V1 = {1: 'INK_F5_EN', 2: 'GND', 3: '+16V_INK', 4: 'INK_F3_EN', 5: 'GND'}   # the enables under GP21, GP27
SPINE_V1_FP = 'limn:Pads_1x05_P2.54'
WIRE_PAD = 'limn:Wire_pad_SMD_1.7x3.0'
LM339_PINS = dict(OUT2=1, OUT1=2, VCC=3, IN1M=4, IN1P=5, IN2M=6, IN2P=7, IN3M=8, IN3P=9, IN4M=10, IN4P=11, GND=12,
                  OUT4=13, OUT3=14)


def _net(s, ref, pin, net, stub=2.54, side=False):
    '''GND, a rail (up, or out then up), a global or a local label on a pin; None = no-connect.'''
    if net is None:
        s.nc(ref, pin)
    elif net == 'GND':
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
    '''A standing 2-pin part (pin 1 on top) and its nets.'''
    s.place(sym, ref, val, x, y, **kw)
    _net(s, ref, '1', top, stub=0 if top in RAIL or top == 'GND' else 2.54)
    _net(s, ref, '2', bot, stub=0 if bot in RAIL or bot == 'GND' else 2.54)


def _q(s, ref, val, x, y, top, bot, ctl, kind):
    '''A standing SOT-23 transistor (top pin up, bottom down, control left): kind N/P = AO3400/P-FET, npn/pnp.'''
    lib = {'N': ('Transistor_FET', 'Q_NMOS_GSD'), 'npn': ('Transistor_BJT', 'Q_NPN_BEC'),
           'pnp': ('Transistor_BJT', 'Q_PNP_BEC')}[kind]
    s.place(s.use(*lib), ref, val, x, y)
    t, b, c = ('3', '2', '1')                            # D/C up (3), S/E down (2), G/B left (1)
    _net(s, ref, t, top, stub=0 if top in RAIL else 2.54)
    _net(s, ref, b, bot, stub=0 if bot in RAIL or bot == 'GND' else 2.54)
    _net(s, ref, c, ctl, stub=5.08)


def _wire_pads(s, ref, val, n, x, y, nets, note=''):
    s.place(s.use('Connector_Generic', f'Conn_01x{n:02d}'), ref, val, x, y, note=note)
    for k in range(1, n + 1):
        _net(s, ref, str(k), nets.get(k), stub=5.08, side=k > 1)


def _spine_v1(s, ref, x, y):
    '''The v1 spine: 5 pads, the same place on both v1 boards (F5_EN, GND, 16 V, F3_EN, GND).'''
    s.place(s.use('Connector_Generic', 'Conn_01x05'), ref, 'spine v1 (5 pads, both boards)', x, y)
    for k in range(1, 6):
        _net(s, ref, str(k), SPINE_V1[k], stub=5.08, side=k > 1)


def inkjet_v1_driver_sheet(s, standalone=True):
    '''v1 driver board (2026-12-08), on the lid under the RP2350B Core, refs 17xx: ten AO3400 line shifters, the 9 V
    follower, the two fire switches, the link pads to the cart. Its own board: inkjet_v1_driver_board.kicad_pcb.'''
    s.paper = 'A2'
    R, C = s.use('Device', 'R'), s.use('Device', 'C')
    s.title_text('INKJET TOOL v1 (from the drawer): DRIVER BOARD, on the lid under the RP2350B Core (refs 17xx)', 15.24, 15.24)
    s.text('v1 (user, 2026-12-08): software first, parts from the drawer, phase 2 swaps the good parts in block by block.\n'
           'The stack: this board (bonded to the lid) / the RP2350B Core / the v1 power board. One spine joins the boards: 1 +16V,\n'
           '3 GND, 5 GND, 6 F3_EN, 7 F5_EN (2, 4, 8, 9 unused on v1). Only low parts here (SOT-23, 0805, SOD-123): the module sits\n'
           'over them. Lab: Projects/limn/Inkjet tool, "v1: drawer build"; poster: Excalidraw "Limn inkjet v1 drawer build".',
           15.24, 22.86)

    # --- the module's DOWN pins ---------------------------------------------------------------------------
    s.title_text('RP2350B CORE: DOWN PINS', 20.32, 53.34)
    right = [(gp, B, POS[gp]) for gp, _ in STREAM_V1]
    sym = boards.block('Waveshare_Core2350B_down_v1', 'Waveshare Core2350B: the DOWN pins the v1 driver board uses '
                       '(pin number = hole position: outer 1-36, top view)', right=right,
                       bottom=[('GND', PI, 28), ('GND', PI, 19)], value='Core2350B (down pins, v1)')
    s.place(s.add_block(*sym), 'U1701', 'Waveshare Core2350B, DOWN pins', 76.2, 114.3)
    for gp, line in STREAM_V1:
        s.label(f'G_{line}', 'U1701', str(POS[gp]), stub=5.08)
    for n in (28, 19):
        gnd(s, 'U1701', str(n))
    s.text('The stream (one PIO SM, OUT pins GP2..GP29, as phase 2): a high\npin pulls its line low, so the pads are '
           'inverted (OUTOVER) and the\nPIO stays positive logic. The pads reset with pull-downs: lines idle\n'
           'high, no current. Only the pins v1 uses get pads (v1 footprints).', 20.32, 160.02)
    s.enclose(17.78, 48.26, 152.4, 180.34, 'RP2350B Core (down)')

    # --- the ten lines ---------------------------------------------------------------------------------------
    s.title_text('LINES: AO3400 OPEN DRAIN + 4.7k PULL-UP (x 10)', 162.56, 53.34)
    for i, (line, gp, rail) in enumerate(LINES):
        x = g(172.72 + 25.4 * (i % 5))
        y = g(83.82 + 50.8 * (i // 5))
        _two(s, R, f'R17{i + 1:02d}', '4.7k', g(x + 7.62), g(y - 17.78), rail, f'INK_{line}')
        _q(s, f'Q17{i + 1:02d}', 'AO3400A', x, y, f'INK_{line}', 'GND', f'G_{line}', 'N')
    s.text('16 V: S1-S5, DCLK; 9 V: D1-D3, CSYNC. A low line draws 3.4 mA (16 V), only while shifting. Rise ~0.2 us\n'
           '(4.7k into ~40 pF, est.): the shift phases run x 3 slower than Sprite\'s (a column ~170 us of 850 us at\n'
           '50 mm/s). Short of AO3400s: a 3904 (4.7k || 100 pF base, 10k B-E).', 162.56, 175.26)
    s.enclose(160.02, 48.26, 299.72, 190.5, 'Lines')

    # --- 9 V -----------------------------------------------------------------------------------------------------
    s.title_text('9 V: S8050 FOLLOWER', 312.42, 53.34)
    _q(s, 'Q1711', 'S8050', 330.2, 88.9, '+16V_INK', '+9V_INK', 'V9_BASE', 'npn')
    _two(s, R, 'R1711', '4.7k', 314.96, 76.2, '+16V_INK', 'V9_BASE')
    _two(s, R, 'R1712', '6.8k', 314.96, 104.14, 'V9_BASE', 'GND')
    _two(s, C, 'C1711', '10u 25 V', 347.98, 104.14, '+9V_INK', 'GND')
    s.text('16 V x 6.8 / 11.5 - 0.65 = 8.8 V; tracks the bank\n(the cart\'s 9 V side: a few mA + 4 pull-ups).', 312.42, 119.38)
    s.enclose(309.88, 48.26, 381.0, 129.54, '9 V')

    # --- the fire switches -------------------------------------------------------------------------------------
    s.title_text('FIRE SWITCHES: S8550 HIGH SIDE, 2222A DRIVE AC-COUPLED (F3, F5)', 312.42, 147.32)
    for i, line in enumerate(('F3', 'F5')):
        x0, k = g(322.58 + 127.0 * i), 13 + 4 * i
        q_hi, q_dr = f'Q17{12 + 2 * i}', f'Q17{13 + 2 * i}'
        _q(s, q_hi, 'S8550', g(x0 + 66.04), 175.26, f'INK_{line}', '+16V_INK', f'{line}_B', 'pnp')
        _two(s, R, f'R17{k}', '1k', g(x0 + 50.8), 167.64, '+16V_INK', f'{line}_B')
        _two(s, R, f'R17{k + 1}', '220', g(x0 + 50.8), 190.5, f'{line}_B', f'{line}_PULL')
        _q(s, q_dr, 'MMBT2222A', g(x0 + 30.48), 213.36, f'{line}_PULL', 'GND', f'{line}_DRV', 'npn')
        s.place(C, f'C17{13 + i}', '4.7n', x0, 213.36, rot=90)
        a, b = sorted(('1', '2'), key=lambda n: s.P(f'C17{13 + i}', n)[0])
        _net(s, f'C17{13 + i}', a, f'{line}_CPL')
        _net(s, f'C17{13 + i}', b, f'{line}_DRV')
        _two(s, R, f'R17{k + 2}', '1k', g(x0 - 15.24), 205.74, f'INK_{line}_EN', f'{line}_CPL')
        _two(s, R, f'R17{k + 3}', '10k', g(x0 + 12.7), 228.6, f'{line}_DRV', 'GND')
        s.place(s.use('Diode', '1N4148W'), f'D17{1 + i:02d}', '1N4148W', g(x0 + 2.54), 228.6, rot=90)
        _net(s, f'D17{1 + i:02d}', '1', f'{line}_DRV')
        _net(s, f'D17{1 + i:02d}', '2', 'GND')
    s.text('F_EN high -> 2222A -> S8550 on: 16 V on F (us pulses; ~1 A peak for the whole cart, a line carries part: measure).\n'
           'AC coupling 1k + 4.7n (~5 us): a pin stuck high lets go in ~15 us (1 ms kills a heater). 1N4148W restores the cap\n'
           'between pulses. Vce(sat) goes into the fire-time calibration. A 2nd S8550 in parallel if the scope says > 0.5 A.\n'
           'Off at reset: the 1k pull-ups hold the bases at 16 V.', 312.42, 243.84)
    s.enclose(309.88, 142.24, 579.12, 259.08, 'Fire switches')

    # --- the bank, the link, the spine ---------------------------------------------------------------------------
    s.title_text('CART WIRES (J1721-J1724), SPINE (J1704), LOCAL BANK', 20.32, 200.66)
    for j in range(2):
        _two(s, C, f'C17{15 + j}', '4.7u 50 V', g(35.56 + 12.7 * j), 233.68, '+16V_INK', 'GND')
    one = s.use('Connector_Generic', 'Conn_01x01')
    for i, (ref, net) in enumerate(CART):
        s.place(one, ref, f'cart wire {net.replace("INK_", "")}', g(76.2 + 12.7 * (i % 7)), g(218.44 + 17.78 * (i // 7)))
        _net(s, ref, '1', net, stub=5.08)
    _spine_v1(s, 'J1704', 165.1, 233.68)
    s.text('J1721-24: the cart\'s pulse wires (F5, GND, GND, F3) on pads; the ten line wires land on their drain pads.\n'
           'Any order (the GPIOs map in software); TS, ID not wired. Phase 2\'s direct link stays.\n'
           'J1704: the v1 spine (F5_EN, GND, 16 V, F3_EN, GND) from the power board; the enables from GP21 / GP27.\n'
           'C1715-16: the fire switches\' local bank (the power board holds the bulk).', 20.32, 266.7)
    s.enclose(17.78, 195.58, 299.72, 279.4, 'Link, spine, bank')

    if standalone:
        s.flag_at(s.out('J1704', '3', 5.08))               # +16V_INK: from the power board, through the spine
        s.flag_at(s.out('J1704', '2', 5.08))               # GND
        s.flag_at(s.P('Q1711', '2'))                        # +9V_INK: the follower's emitter (passive)
    own_board(s, {
        'limn:Waveshare_Core2350B_down_v1': 'U1701', SOT23: ' '.join(f'Q17{n:02d}' for n in range(1, 16)),
        R0805: ' '.join(f'R17{n:02d}' for n in range(1, 21)),
        C0805: 'C1711 C1713 C1714 C1715 C1716', SOD123: 'D1701 D1702',
        WIRE_PAD: ' '.join(r for r, n in CART), SPINE_V1_FP: 'J1704'},
        standalone=standalone)


def inkjet_v1_power_sheet(s, standalone=True):
    '''v1 power board (2026-12-08), over the RP2350B Core, refs 18xx: the coupling, the soft switch, the software
    boost with its peak latch, the bank, the 16 V sense and the comparator guard. Its own board:
    inkjet_v1_power_board.kicad_pcb.'''
    s.paper = 'A2'
    R, C, CP = s.use('Device', 'R'), s.use('Device', 'C'), s.use('Device', 'C_Polarized')
    s.title_text('INKJET TOOL v1 (from the drawer): POWER BOARD, over the RP2350B Core (refs 18xx)', 15.24, 15.24)
    s.text('The 16 V comes from a boost the RP2350 clocks itself (PIO1 on GP26): no converter chip, no LDO. The firmware sets\n'
           'each fire\'s time from the bank volts (E = V^2 t / R). Hardware bounds the software: a peak latch ends every pulse at\n'
           '~0.4 A, a comparator holds the gate low over ~18 V, a stuck pin latches off. Tall parts\n'
           'are fine here (over the module). Lab: Projects/limn/Inkjet tool, "v1: drawer build".', 15.24, 22.86)

    # --- the coupling -------------------------------------------------------------------------------------------
    s.title_text('COUPLING: 5 V, ID, USB', 20.32, 53.34)
    _wire_pads(s, 'J1801', 'coupling wires', 5, 33.02, 81.28,
               {1: '+5V_TOOL', 2: 'TOOL_ID', 3: 'GND', 4: 'TOOL_USB_DP', 5: 'TOOL_USB_DN'}, note='5 wires from the tool plate')
    _two(s, R, 'R1801', '22k', 66.04, 104.14, 'TOOL_ID', 'GND')
    s.place(s.use('Diode', 'SMF5V0A'), 'D1801', 'SMF5.0A (optional)', 81.28, 104.14, rot=270)
    _net(s, 'D1801', '1', '+5V_TOOL')
    _net(s, 'D1801', '2', 'GND')
    s.text('ID 22k to GND = "id" on LIT. The tool\'s 5 V sits behind LIT\'s\nPTC (F953). D1801: spikes / ESD at the wires (optional).',
           20.32, 121.92)
    s.enclose(17.78, 48.26, 127.0, 132.08, 'Coupling')

    # --- the module's UP pins -----------------------------------------------------------------------------------
    s.title_text('RP2350B CORE: UP PINS', 139.7, 53.34)
    used = {'GP21': 'INK_F5_EN', 'GP27': 'INK_F3_EN', 'GP26': 'BOOST_DRV', 'GP7': 'PWR_EN', 'GP45': 'V16_SENSE'}
    left = [('VBUS', PI, POS['VBUS']), None, ('USB_DP', B, POS['USB_DP']), ('USB_DM', B, POS['USB_DM']), None,
            ('RUN', I, POS['RUN']), ('BOOTSEL', I, POS['BOOTSEL'])]
    right = [(gp, B, POS[gp]) for gp in ('GP7', 'GP45', 'GP21', 'GP26', 'GP27')]
    sym = boards.block('Waveshare_Core2350B_up_v1', 'Waveshare Core2350B (RP2350B, 25.4 x 25.4, 64 holes in two rings): '
                       'the UP pins the v1 power board uses (pin number = hole position: outer 1-36, inner 37-64, top view)',
                       left=left, right=right, bottom=[('GND', PI, 1), ('GND', PI, 10)], value='Core2350B (up pins, v1)')
    s.place(s.add_block(*sym), 'U1801', 'Waveshare Core2350B, UP pins', 190.5, 114.3)
    _net(s, 'U1801', str(POS['VBUS']), '+5V_TOOL', side=True)
    s.glabel('TOOL_USB_DP', 'U1801', str(POS['USB_DP']), stub=5.08)
    s.glabel('TOOL_USB_DN', 'U1801', str(POS['USB_DM']), stub=5.08)
    _net(s, 'U1801', str(POS['RUN']), None, stub=5.08)          # service pads: nothing else on this board
    _net(s, 'U1801', str(POS['BOOTSEL']), None, stub=5.08)
    for n in (1, 10):
        gnd(s, 'U1801', str(n))
    for gp in ('GP7', 'GP45', 'GP21', 'GP26', 'GP27'):
        _net(s, 'U1801', str(POS[gp]), used[gp], stub=5.08)
    s.text('Each signal on the hole next to its part: GP7 PWR_EN (inner ring, by the soft switch), GP26 the boost (PIO1, inner ring),\n'
           'GP45 (ADC5) 16 V / 5.7 (top right, by its divider), GP21 / GP27\n'
           'F5_EN / F3_EN (PIO0 with the stream) straight down the spine. USB and 5 V: the coupling pads sit right under their pins.\n'
           'RUN / BOOTSEL: their own pads are the service pads (RUN to the coupling\'s GND pad beside it, BOOTSEL to\n'
           'pad 10, with tweezers).', 139.7, 165.1)
    s.enclose(134.62, 48.26, 264.16, 213.36, 'RP2350B Core (up)')

    # --- soft switch + boost --------------------------------------------------------------------------------------
    s.title_text('SOFT SWITCH + SOFTWARE BOOST', 276.86, 53.34)
    _q(s, 'Q1801', 'S8550', 297.18, 83.82, '+5V_SW', '+5V_TOOL', 'SS_BASE', 'pnp')
    _two(s, R, 'R1802', '10k', 284.48, 99.06, '+5V_TOOL', 'SS_BASE')
    _two(s, C, 'C1801', '10u (Miller)', 312.42, 99.06, '+5V_SW', 'SS_BASE')
    _two(s, R, 'R1803', '1k', 297.18, 116.84, 'SS_BASE', 'SS_PULL')
    _q(s, 'Q1802', 'AO3400A', 297.18, 137.16, 'SS_PULL', 'GND', 'PWR_EN', 'N')
    _two(s, C, 'C1802', '10u', 330.2, 99.06, '+5V_SW', 'GND')
    _two(s, s.use('Device', 'L'), 'L1801', '47u or 100u (470 / 101)', 347.98, 81.28, '+5V_SW', 'BOOST_SW')
    s.place(s.use('Device', 'D_Schottky'), 'D1802', 'SS14', 370.84, 71.12)
    _fields(s, 'D1802', 365.76, 66.04)
    _net(s, 'D1802', '1', '+16V_INK')
    _net(s, 'D1802', '2', 'BOOST_SW')
    _q(s, 'Q1803', 'AO3400A', 365.76, 106.68, 'BOOST_SW', 'BOOST_SENSE', 'BOOST_GATE', 'N')
    _two(s, R, 'R1804', '470', 347.98, 116.84, 'BOOST_DRV', 'BOOST_GATE')
    _two(s, R, 'R1805', '1.5', 378.46, 127.0, 'BOOST_SENSE', 'GND')
    s.text('PWR_EN high -> Q1802 -> Q1801 on, its base ramped by C1801 (Miller):\n5V_SW up in ~12 ms, inrush <= 0.2 A. '
           'Off at reset (R1802).\nGP26 high -> Q1803 on, L1801 charges; low -> it dumps into the\nbank through D1802. '
           'L1801: the user\'s drums, 470 (47 uH) or 101\n(100 uH); any L is safe behind the latch.', 276.86, 154.94)

    # the peak latch: Q1804 (3904) + Q1805 (3906) as an SCR from BOOST_GATE to GND, fired by R1805's drop
    _q(s, 'Q1805', 'MMBT3906', 421.64, 91.44, 'LATCH_B', 'BOOST_GATE', 'LATCH_K', 'pnp')
    _two(s, R, 'R1806', '10k', 408.94, 76.2, 'BOOST_GATE', 'LATCH_K')
    _q(s, 'Q1804', 'MMBT3904', 421.64, 127.0, 'LATCH_K', 'GND', 'LATCH_B', 'npn')
    _two(s, R, 'R1807', '470', 396.24, 119.38, 'BOOST_SENSE', 'LATCH_B')
    _two(s, C, 'C1803', '220p (optional)', 406.4, 139.7, 'LATCH_B', 'GND')
    s.text('The peak latch: at ~0.4 A R1805 reaches ~0.6 V, Q1804 + Q1805\nlatch and clamp BOOST_GATE (~0.9 V) until '
           'GP26 drops: every\npulse ends at ~0.4 A whatever L or t_on; a pin stuck high trips\nit once and stays off. '
           'C1803: blanking, only if spikes trip it.', 391.16, 154.94)
    s.enclose(271.78, 48.26, 487.68, 175.26, 'Soft switch, boost, latch')

    # --- the bank, the sense, the guard -------------------------------------------------------------------------
    s.title_text('BANK, 16 V SENSE, OVERVOLTAGE GUARD (LM339)', 276.86, 193.04)
    _two(s, CP, 'C1804', '100u 25 V', 289.56, 220.98, '+16V_INK', 'GND')
    _two(s, C, 'C1805', '4.7u 50 V', 302.26, 220.98, '+16V_INK', 'GND')
    _two(s, C, 'C1806', '4.7u 50 V', 314.96, 220.98, '+16V_INK', 'GND')
    _two(s, R, 'R1808', '47k', 332.74, 213.36, '+16V_INK', 'V16_SENSE')
    _two(s, R, 'R1809', '10k', 332.74, 238.76, 'V16_SENSE', 'GND')
    _two(s, R, 'R1812', '5.1k', 368.3, 213.36, '+5V_SW', 'OVP_REF')
    _two(s, R, 'R1813', '9.1k', 368.3, 238.76, 'OVP_REF', 'GND')
    U = s.add_block(*block('LM339_SOIC14', 'LM339 quad comparator, open collector, SOIC-14 (TI pinout): 1 OUT2, 2 OUT1, '
                           '3 VCC, 4 IN1-, 5 IN1+, 6 IN2-, 7 IN2+, 8 IN3-, 9 IN3+, 10 IN4-, 11 IN4+, 12 GND, 13 OUT4, 14 OUT3',
                           left=[('IN1-', I, 4), ('IN1+', I, 5), ('IN2-', I, 6), ('IN2+', I, 7), ('IN3-', I, 8), ('IN3+', I, 9),
                                 ('IN4-', I, 10), ('IN4+', I, 11)],
                           right=[('OUT1', O, 2), ('OUT2', O, 1), ('OUT3', O, 14), ('OUT4', O, 13)],
                           top=[('VCC', PI, 3)], bottom=[('GND', PI, 12)], value='LM339'))
    s.place(U, 'U1802', 'LM339 (SOIC-14, the kit)', 411.48, 226.06)
    for pin, net in ((6, 'V16_SENSE'), (7, 'OVP_REF'), (4, '+5V_SW'), (5, 'V16_SENSE'), (1, 'BOOST_GATE'), (2, None),
                     (8, 'GND'), (9, 'GND'), (10, 'GND'), (11, 'GND'), (14, None), (13, None)):
        _net(s, 'U1802', str(pin), net, stub=5.08)
    _net(s, 'U1802', '3', '+5V_SW')
    gnd(s, 'U1802', '12')
    s.text('C1804 (100u 25 V, 6.3 x 7.7) + C1805-06 (4.7u 50 V 0805): a column (28 uC)\nsags ~0.28 V: the firmware sets each '
           'column\'s fire time from the volts read. V16_SENSE = 16 V / 5.7.\nGuard: V16_SENSE vs OVP_REF = 5V_SW x 9.1 / 14.2 '
           '(3.2 V): over ~18.3 V\n(17.4-19.2 V over USB\'s 4.75-5.25 V; C1804 is 25 V), OUT2 pulls BOOST_GATE low. '
           'VCC = 5V_SW\n(it guards while the boost can run; its inputs take 36 V unpowered). It shares\nR1808-09 with the ADC: '
           'an open R1808 reads 0 V, so the firmware caps the pulses\nper charge. Comparator 2 guards. Unused: 1 (inputs on their neighbours 5V_SW / V16: its open\noutput sits low, one layer needs no GND there), 3, 4 (inputs to GND).',
           276.86, 256.54)
    s.enclose(271.78, 187.96, 487.68, 284.48, 'Bank, sense, guard')

    # --- the spine -------------------------------------------------------------------------------------------------
    s.title_text('THE SPINE (J1804)', 20.32, 147.32)
    _spine_v1(s, 'J1804', 45.72, 182.88)
    s.text('16 V + GND down to the driver board;\nF3_EN, F5_EN (GP27, GP21) down to its\nfire switches (the v1 spine, 5 pads).',
           60.96, 167.64)
    s.enclose(17.78, 142.24, 127.0, 213.36, 'Spine')

    if standalone:
        s.flag_at(s.P('D1801', '1'))                        # +5V_TOOL (from the coupling)
        s.flag_at(s.out('J1801', '3', 5.08))               # GND
        s.flag_at(s.P('Q1801', '3'))                        # +5V_SW: the soft switch's collector (passive)
        s.flag_at(s.P('D1802', '1'))                        # +16V_INK: the boost's diode (passive)
    own_board(s, {
        'limn:Waveshare_Core2350B_up_v1': 'U1801', SOT23: 'Q1801 Q1802 Q1803 Q1804 Q1805',
        R0805: ' '.join(f'R18{n:02d}' for n in range(1, 14) if n not in (10, 11)),
        C0805: 'C1801 C1802 C1803 C1805 C1806', 'Capacitor_SMD:CP_Elec_6.3x7.7': 'C1804', L_DRUM: 'L1801',
        SMA: 'D1802', SOD123F: 'D1801', 'Package_SO:SOIC-14_3.9x8.7mm_P1.27mm': 'U1802',
        'limn:Wire_pads_1x05_SMD': 'J1801', SPINE_V1_FP: 'J1804'},
        standalone=standalone)
