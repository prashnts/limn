# Limn KiCad generator - sheets: toolhead camera
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# References: toolhead camera 11xx.
from . import boards
from .core import g, num, Q
from .sheets_a import gnd
from .sheets_b import _pin_rail, own_board

P, I, O, PO = 'passive', 'input', 'output', 'power_out'
TIPS = ('1: down', '2: front (later)', None, '4: dev header')   # 2026-11-21: tip 3 gone (its ADC2 = tip 2 now)
VOUT = {1: 1, 2: 2, 4: 2}           # tip -> VOUT_n: the dev header (DNP) shares tip 2's channel
LEDS = 'NESW'
# 2026-11-24 (user): two pieces, the head (the LEDs at the lens) and the main board (the Zero flat + the drivers),
# one ribbon soldered on pads at both ends. The tips' own wires go straight to the main board (user, evening), so
# the ribbon is the LEDs only. Its wires, pin 1 first: head: 5V out between W and S, the cathodes round the ring
# clockwise; main: up its right edge, 5V round the bottom, the driver rows above it
RIBBON = ('+5V_CAM', 'LEDK_S', 'LEDK_E', 'LEDK_N', 'LEDK_W')
GATES = 'WNES'      # LED1-4 = GP0-3, the driver rows top to bottom (the Zero flat, 2026-11-24)


def _field(s, ref, name, x, y, ang=0):
    '''Move a placed part's Reference/Value text.'''
    for it in s.items:
        if it[0] == 'symbol' and any(isinstance(f, list) and f[:3] == ['property', Q('Reference'), Q(ref)] for f in it):
            for f in it:
                if isinstance(f, list) and f[:2] == ['property', Q(name)]:
                    f[3] = ['at', num(g(x)), num(g(y)), str(ang)]


def toolhead_camera_sheet(s, standalone=False):
    '''Still cameras on the carriage (2026-11-19): bare OVM6946 tips on one MCU, equivalent-time capture on its
    ADC, one tip at a time, stills over USB to the Pi. The MCU is a block of roles (abstract), its pin numbers the
    RP2350A-Zero's pads. Refs 11xx. Its own board: camera_board.kicad_pcb (standalone: that project's root).'''
    s.title_text('TOOLHEAD CAMERA: OVM6946 tips on one MCU, stills over USB', 15.24, 15.24)
    s.text('One MCU under the carriage, 1-4 bare OVM6946 tips (~10 cm wires, never past the steppers), ~30 mm over the bed, fixed.\n'
           'Equivalent-time capture on the MCU\'s ADC (the Pico driver, 2026-10-03), one tip at a time; every tip clocked + powered.\n'
           'Stills over USB (12 Mbit/s) in the chain, straight to the Pi: CAT6 with a DIY USB-C plug into the Zero (W201, sheet Host).\n'
           'Plan, numbers, decisions: lab Projects/endoscope/Toolhead camera.', 15.24, 22.86)
    R, C = s.use('Device', 'R'), s.use('Device', 'C')

    M = s.add_block(*boards.block(
        'Camera_MCU', 'Camera MCU, abstract: pins by role, GPIOs set in firmware. Any RP2040/RP2350 board with USB, '
        '1-4 ADC pins and PIO. Planned: Waveshare RP2350A-Zero (ADC GP26-29, USB-C on the board, castellated)',
        left=[('USB', P, 24)], top=[('5V', PO, 23), None, ('3V3', PO, 21)], bottom=[('GND', P, 22)],
        right=[('ADC0', I, 17), ('ADC2', I, 19), None, ('XVCLK', O, 18), ('CAM_EN', O, 20), None,
               ('LED1', O, 1), ('LED2', O, 2), ('LED3', O, 3), ('LED4', O, 4)],
        value='Camera MCU (abstract)'))
    s.place(M, 'U1101', 'Camera MCU (abstract; RP2350A-Zero planned)', 76.2, 96.52)
    s.glabel('USB_ENDO', 'U1101', 'USB', stub=7.62)
    s.power('+5V', 'U1101', '5V', net='+5V_CAM')
    s.power('+3V3', 'U1101', '3V3', net='+3V3_CAM')
    gnd(s, 'U1101', 'GND')
    if standalone:                         # its own project: nothing else drives GND
        s.flag_at(s.P('U1101', 'GND'))
    s.label('VOUT_1', 'U1101', 'ADC0', stub=5.08)
    s.label('VOUT_2', 'U1101', 'ADC2', stub=5.08)
    for i in range(4):
        s.label(f'LED_{GATES[i]}', 'U1101', f'LED{i + 1}', stub=5.08)
    s.label('XVCLK', 'U1101', 'XVCLK', stub=5.08)
    s.label('CAM_EN', 'U1101', 'CAM_EN', stub=5.08)
    s.text('5V = the USB\'s VBUS (the LEDs), 3V3 = the board\'s\nregulator. XVCLK: one PIO pin, 4 MHz, for all tips.\n'
           'ADC0/2: one per tip, also driven (100R) to write\nthe registers. LED1-4: one group each, DC.\n\n'
           'RP2350A-Zero (Waveshare pads, as the RP2040-Zero), 2026-11-21\nin pad order for a plain layout: CAM_EN = GP29 (20),\n'
           'VOUT_2 = GP28 (19), XVCLK = GP27 (18; 1-pin side-set),\nVOUT_1 = GP26 (17), LED1-4 = GP0-3 (1-4) = W N E S,\n5V 23, 3V3 21, '
           'GND 22. XVCLK between the VOUTs: if it shows in the\npicture, move it to GP15 (16) and add a wire link.\n'
           'Bottom row (GP9-13) on pads too (2026-11-21), unused.', 45.72, 129.54)
    s.enclose(35.56, 50.8, 124.46, 156.21, 'The MCU board')

    # the tips' AVDD: ferrite + 10u off the MCU's 3V3, a high-side P-FET (CAM_EN low = on)
    s.title_text('TIP POWER (AVDD)', 25.4, 160.02)
    s.place(s.use('Device', 'FerriteBead'), 'FB1101', 'ferrite or 4.7uH', 38.1, 190.5, rot=90)
    v = (31.75, 190.5)
    s.wire(s.P('FB1101', '1'), v)
    s.power_at('+3V3', v, net='+3V3_CAM')
    q = s.place(s.use('Transistor_FET', 'AO3401A'), 'Q1101', 'AO3401A', 71.12, 187.96, rot=270)
    _field(s, q, 'Reference', 78.74, 184.15, 270)
    _field(s, q, 'Value', 78.74, 186.69, 270)
    a = (50.8, 190.5)
    s.wire(s.P('FB1101', '2'), a)
    s.wire(a, s.P(q, 'S'))
    s.junction(a)
    s.place(C, 'C1101', '10u', a[0], g(a[1] + 3.81))
    gnd(s, 'C1101', '2')
    s.place(R, 'R1101', '10k', a[0], g(a[1] - 3.81))
    gate = s.P(q, 'G')
    s.wire(s.P('R1101', '1'), gate)
    s.wire(gate, (gate[0], g(gate[1] - 5.08)))
    s.junction(gate)
    s.label_at('CAM_EN', (gate[0], g(gate[1] - 5.08)), 90)
    d = s.P(q, 'D')
    rail, flag = (g(d[0] + 12.7), d[1]), (g(d[0] + 17.78), d[1])
    s.wire(d, rail)
    s.wire(rail, flag)
    s.power_at('+3V3', rail, net='+3V3_TIP')
    s.flag_at(flag)
    s.text('Off the MCU\'s 3V3 through a ferrite + 10u (its digital\nnoise stays out of VOUT). R1101 keeps the tips off\n'
           'until the firmware runs; CAM_EN high = off: a power\ncycle resets the sensors\' registers, no unplugging.', 25.4, 205.74)

    # the tips: VOUT 100R to its ADC pin, XVCLK 47R from the shared clock, 100n + 1u at the tip
    for i, name in enumerate(TIPS):
        if name is None:
            continue
        n, fitted = i + 1, i == 0
        jx, jy = g(208.28 + 55.88 * i), 76.2
        j = s.place(s.use('Connector_Generic', 'Conn_01x04'), f'J110{n}', 'dev camera' if n == 4 else f'tip {n}', jx, jy,
                    dnp=not fitted, note='wire pads: AVDD, AGND, VOUT, XVCLK (check the tip\'s colours)')
        _pin_rail(s, j, '1', '+3V3', '+3V3_TIP')
        gnd(s, j, '2', stub=2.54)
        rc, rv = f'R111{n}', f'R112{n}'
        s.place(R, rv, '100R', g(jx - 17.78), g(jy + 2.54), rot=90, dnp=not fitted)
        s.wire(s.P(rv, '2'), s.P(j, '3'))
        s.label(f'VOUT_{VOUT[n]}', rv, '1', stub=2.54)
        if n < 4:                          # the tip side: the tips' pads (J1103) on the main board
            s.label(f'TIP_VOUT_{n}', j, '3')
            s.label('TIP_XVCLK', j, '4')
        if n != 2:                         # tip 2 shares tip 1's 47R (one clock pad)
            s.place(R, rc, '47R', g(jx - 17.78), g(jy + 10.16), rot=90, dnp=not fitted)
            s.connect(j, '4', rc, '2')
            s.label('XVCLK', rc, '1', stub=2.54)
        for k, (ref, val) in enumerate(((f'C111{n}', '100n'), (f'C112{n}', '1u'))):
            s.place(C, ref, val, g(jx - 33.02 + 12.7 * k), g(jy - 12.7), dnp=not fitted or ref == 'C1121')  # 2026-11-24: one fits: the 100n (known good)
            s.power('+3V3', ref, '1', net='+3V3_TIP')
            gnd(s, ref, '2')
        s.enclose(jx - 40.64, jy - 30.48, jx + 12.7, jy + 17.78, f'Tip {name}' + ('' if fitted else ' (DNP)'),
                  planned=not fitted)
    s.text('Per tip: VOUT through 100R into its own ADC pin (the MCU writes the registers back through it, as on the\n'
           'Pico), XVCLK through 47R from the one clock pin (tips 1 + 2: one 47R), 100n + 1u at the tip\'s pads. Meter AVDD, VOUT, XVCLK to AGND\n'
           'on the bare tip before power. Tip 2 = the front tip (pens), later. J1104: a dev camera on Dupont leads\n'
           '(same order), DNP and off the board (2026-11-21), on tip 2\'s channel. Wire pads only, SMD (no holes).',
           172.72, 101.6)

    # the LEDs: 4 groups around tip 1, DC (never PWM), low-side AO3400, 100k pull-down
    led, nfet = s.use('Device', 'LED'), s.use('Transistor_FET', 'Q_NMOS_GSD')
    for i, side in enumerate(LEDS):
        lx = g(185.42 + 45.72 * i)
        rl, d, ql, rp = f'R113{i + 1}', f'D113{i + 1}', f'Q113{i + 1}', f'R114{i + 1}'
        s.place(led, d, f'3528 4500K ({side})', lx, 138.43, rot=90, note=f'around tip 1, {side}, behind the diffuser')
        s.power('+5V', d, 'A', net='+5V_CAM')
        s.place(R, rl, '100R', lx, 149.86)               # on the cathode side (2026-11-21): the LED piece = LEDs only
        s.wire(s.P(d, 'K'), s.P(rl, '1'))
        s.label(f'LEDK_{side}', d, 'K')                   # through the ribbon (2026-11-24)
        s.place(nfet, ql, 'AO3400', g(lx - 2.54), 162.56)
        s.wire(s.P(rl, '2'), s.P(ql, 'D'))
        gnd(s, ql, 'S')
        gate = s.P(ql, 'G')
        node = (g(gate[0] - 5.08), gate[1])
        s.wire(gate, node)
        s.place(R, rp, '100k', node[0], g(node[1] + 3.81), left=True, dnp=True)   # 2026-11-24: not fitted (space)
        gnd(s, rp, '2')
        lab = (g(node[0] - 5.08), node[1])
        s.wire(node, lab)
        s.junction(node)
        s.label_at(f'LED_{side}', lab, 180)
    s.text('3528 PLCC2 neutral white (4500 K) LEDs, off-axis around tip 1 behind a diffuser: all on for a still, or one\n'
           'group at a time (shading shows the relief). DC only, never PWM: PWM aliases into equivalent time. Each\n'
           '~(5 - 3.1) / 100R = 19 mA (3528: ~20 mA rated), 75 mA all on, from VBUS. 100k: not fitted (2026-11-24, space): the pads reset pulled down. Two a group: one 100R each.\n'
           'The 100R on the cathode side, by its FET; N, W, S in 1206: GND runs between their pads through the driver rows (one board, 2026-11-21).\n'
           'They must outshine the room (fixed white balance); polariser film over LEDs + tip if prints glare.', 162.56, 180.34)
    s.enclose(160.02, 121.92, 345.44, 177.8, 'LEDs: four groups around tip 1 (N, E, S, W)')

    # the ribbon: head piece <-> main board, its wires soldered on fine pads at both ends (2026-11-24)
    conn = s.use('Connector_Generic', f'Conn_01x{len(RIBBON):02d}')
    for ref, val, x in (('J1106', 'ribbon: main end', 233.68), ('J1105', 'ribbon: head end', 299.72)):
        s.place(conn, ref, val, x, 226.06)
        for k, net in enumerate(RIBBON, 1):
            if net == 'GND':
                gnd(s, ref, str(k), stub=2.54)
            elif net.startswith('+'):
                s.power('+5V' if net == '+5V_CAM' else '+3V3', ref, str(k), net=net, stub=2.54)
            else:
                s.label(net, ref, str(k), stub=5.08)
    s.text('Head piece (at the lens): the LEDs, J1105. Main board: the Zero flat, AVDD switch, 47R/100R,\n'
           'the tips\' pads (J1103, their wires straight from the lens), LED drivers, J1106. One ribbon\n'
           'between: 5 wires (30 AWG), 5V + the four cathodes, split apart at the ends onto fine pads.', 205.74, 250.19)
    s.enclose(200.66, 203.2, 335.28, 261.62, 'Ribbon: head piece <-> main board')

    # 2026-11-24: one pad group for both tips (on the main board since the evening): tip 2's AVDD/AGND/XVCLK wires
    # on tip 1's pads (J1101/J1102 = the tips' wires, off the board)
    jp = s.place(s.use('Connector_Generic', 'Conn_01x05'), 'J1103', 'tip pads', 368.3, 226.06)
    gnd(s, jp, '1', stub=2.54)
    s.power('+3V3', jp, '2', net='+3V3_TIP', stub=2.54)
    for k, net in enumerate(('TIP_VOUT_2', 'TIP_XVCLK', 'TIP_VOUT_1'), 3):
        s.label(net, jp, str(k), stub=5.08)
    s.text('J1103: the tips\' pads on the main\nboard (AGND, AVDD, VOUT2, XVCLK,\nVOUT1), the cable up a hole.', 345.44, 243.84)

    s.title_text('TO FILL IN', 25.4, 228.6)
    s.text('- the RP2350A-Zero\'s real pinout vs the RP2040-Zero\'s (the map in the MCU box)\n'
           '- the tip\'s wire colours vs AVDD/AGND/XVCLK/VOUT\n- the LEDs\' Vf at 20 mA (100R assumes ~3.1 V; Lumonic 3528, 4500 K)\n'
           '- a carrier PCB or parts on the breakout (user, 2026-11-19); one spare GPIO for a line laser if wanted',
           25.4, 236.22)
    # its own board, plotted (camera_board.kicad_pcb): tips 1 and 2 on it, the dev header (DNP) off it. Off limn.kicad_pcb
    # 2026-11-24: two pieces in one file (the head, the main board), cut apart after the etch
    own_board(s, {'limn:Waveshare_RP2040_Zero_flat': 'U1101', 'limn:Fine_pads_1x05_hole_below': 'J1103',
                  'limn:Fine_pads_1x05': 'J1105', 'limn:Fine_pads_1x05_P3.8': 'J1106',
                  'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder': 'R1101 R1111 R1121 R1122 '
                                                    'R1131 R1132 R1133 R1134',
                  'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder': 'C1101 C1111',
                  'Inductor_SMD:L_0805_2012Metric_Pad1.05x1.20mm_HandSolder': 'FB1101',
                  'limn:SOT-23_HandSolder': 'Q1101 Q1131 Q1132 Q1133 Q1134',
                  'limn:LED_3528_PLCC2_HandSolder': 'D1131 D1132 D1133 D1134'},
              standalone=standalone)
