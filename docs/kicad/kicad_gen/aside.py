# Limn KiCad generator - set aside: drawings of ideas not in the machine now (2026-10-23). Not in gen.py's SHEETS:
# kept so an idea can come back as it was drawn. Each function draws onto a sheet at its old place.
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
#   plot_bed_sheet   the bed on three load-cell feet (docs/load-cell.md): the cell went to the toolchanger (2026-10-16)
#   rtp_node         on sheet Calibration bed: the resistive touch node and its panel, gone
#   toolhead_mcu     on sheet Toolhead: a toolhead MCU by the coupling (K, its endstop, ADXL345, ...), not explored
#   qre              on sheet Plot bed board: the QRE1113 on the toolhead (tool seated), gone from the toolchanger
#   beam_bed_sheet   sheet Beam bed: the detachable beam bed on the pogo, became the beam slide (2026-11-09)
#   aux_sheet        sheet Aux MCU: the Aux PCB (RP2040-Zero, LEDs, buzzer), gone 2026-11-09: the MPU9250 to the Pi,
#                    the LEDs and the buzzer to LIT, the UI matrix a Unicorn HAT HD on the Pi
import json
from . import boards
from .core import g
from .sheets_a import gnd
from .sheets_b import NODES, avdd_entry, pro_micro_mcu, touch_line, _pin_rail, own_board


def rtp_node(s):
    '''On sheet Calibration bed, first in the chain before the FSR node (whose GP0/GP1 were then UART0 to it).'''
    T1 = s.add_block(*boards.rp2040_zero('RP2040_Tiny_rtp', 'RP2040-Tiny: the RTP node (lrt_resistive_touch.py). Used pins only',
                                         'RP2040-Tiny (RTP)',
                                         [('GP0 data (PIO)', 'bidirectional'), ('GP2 probe', 'output'), None,
                                          ('GP4 UART1 TX', 'output'), ('GP5 UART1 RX', 'input'), None,
                                          ('GP26 XM', 'bidirectional'), ('GP27 YP', 'bidirectional'),
                                          ('GP28 XP', 'bidirectional'), ('GP29 YM', 'bidirectional')]))
    s.place(T1, 'U801', 'RP2040-Tiny (RTP node)', 132.08, 66.04)
    s.glabel('BED_DATA', 'U801', 'GP0 data (PIO)', stub=12.7)
    s.glabel('BED_PROBE', 'U801', 'GP2 probe', shape='output', stub=12.7)
    s.glabel('BED_PWR', 'U801', '5V', shape='input', stub=7.62)
    s.nc('U801', '3V3')
    gnd(s, 'U801', 'GND', stub=5.08)
    s.nc('U801', 'USB')
    s.label('CHAIN_TX', 'U801', 'GP4 UART1 TX', stub=12.7)
    s.label('CHAIN_RX', 'U801', 'GP5 UART1 RX', stub=12.7)
    P = s.add_block(*boards.rtp_panel())
    s.place(P, 'U802', 'resistive touch panel', 213.36, 83.82)
    for gp, pp, net in (('GP28 XP', 'X+', 'PANEL_XP'), ('GP26 XM', 'X-', 'PANEL_XM'), ('GP27 YP', 'Y+', 'PANEL_YP'), ('GP29 YM', 'Y-', 'PANEL_YM')):
        s.label(net, 'U801', gp, stub=7.62)
        s.label(net, 'U802', pp, stub=5.08)
    s.enclose(91.44, 33.02, 241.3, 106.68, 'Going: the RTP node and its panel', planned=True)


def toolhead_mcu(s):
    '''On sheet Toolhead, beside the coupling (U505), when the coupling still had EN/PWM pins.'''
    TM = s.add_block(*boards.toolhead_mcu())
    s.place(TM, 'U506', 'toolhead MCU', 340.36, 147.32, dnp=True)
    for p, net in (('TOOL_EN', 'TOOL_EN'), ('TOOL_PWM', 'TOOL_PWM')):
        s.label(net, 'U506', p, stub=5.08)
    for p in ('TOOL_ID', 'EN_5V', 'LOCK', 'USB', '5V'):
        s.nc('U506', p)
    gnd(s, 'U506', 'GND', stub=5.08)
    s.text('A toolhead MCU (K, its endstop, ADXL345, HX711, lock sensor) by the coupling.', 241.3, 190.5)



def qre(s, V='+3V3_PH'):
    '''On sheet Plot bed board (2026-10-18 to 10-23): a QRE1113 on the toolhead\'s back, 1-2 mm from a white label on
    the tool (seated, any tool), DC (its LED steady). J954 was 4 pins (in place of the 1-pin J954), CAT6 pads 2/6/7
    (white-brown = 3V3, green = QRE_OUT, brown = GND) to J952, an RC into GP28 (QRE_ADC). Footprints: R961, C957 0805.'''
    R, C = s.use('Device', 'R'), s.use('Device', 'C')
    s.place(s.use('Connector_Generic', 'Conn_01x04'), 'J954', 'MX1.25', 88.9, 132.08, on_board=False, note='MX1.25 4-pin: ID + QRE')
    _pin_rail(s, 'J954', '1', '+3V3', V)
    s.glabel('TOOL_ID', 'J954', '2', stub=7.62)
    s.label('QRE_OUT', 'J954', '3', stub=2.54)
    _pin_rail(s, 'J954', '4', 'GND', up=False)
    QRE = s.add_block(*boards.qre1113_breakout())
    s.place(QRE, 'U954', 'QRE1113', 55.88, 134.62, on_board=False)
    q = s.P('U954', 'VCC')
    s.wire(q, (g(q[0] - 2.54), q[1]), (g(q[0] - 2.54), g(q[1] - 5.08)), chamfer=0)
    s.power_at('+3V3', (g(q[0] - 2.54), g(q[1] - 5.08)), net=V)
    s.label('QRE_OUT', 'U954', 'OUT', stub=2.54)
    gnd(s, 'U954', 'GND', stub=2.54)
    s.place(R, 'R961', '1k', 200.66, 139.7, rot=90)
    s.label('QRE_OUT', 'R961', '1')
    s.place(C, 'C957', '100n', 228.6, g(139.7 + 3.81))
    gnd(s, 'C957', '2')
    s.wire(s.P('R961', '2'), s.P('C957', '1'), (238.76, 139.7))
    s.junction(s.P('C957', '1'))
    s.label_at('QRE_ADC', (238.76, 139.7), 0)


def plot_bed_sheet(s):
    '''The load-cell board (docs/load-cell.md): Pro Micro, two ADS1220 modules, the feet, the
    filters and the sum, the touch stage. Its pins from micropython/nodes/plot_bed.json.'''
    node = json.loads((NODES / 'plot_bed.json').read_text())
    R, C = s.use('Device', 'R'), s.use('Device', 'C')
    V = '+3V3_PB'

    def p3(ref, number, stub=0, show=True):
        s.power('+3V3', ref, number, net=V, stub=stub, show=show)

    s.title_text('FEET (on the bars)', 22.86, 22.86)
    J3 = s.use('Connector_Generic', 'Conn_01x03')
    for i in range(3):
        y0 = g(38.1 + i * 27.94)
        top, bot, j = f'SG{901 + 2 * i}', f'SG{902 + 2 * i}', f'J{901 + i}'
        s.place(R, top, 'BF350 top', 33.02, y0, on_board=False, left=True, note=f'foot {i + 1}: top of the bar, off the board')
        s.place(R, bot, 'BF350 under', 33.02, g(y0 + 7.62), on_board=False, left=True, note=f'foot {i + 1}: under the bar')
        s.place(J3, j, f'foot {i + 1}', 68.58, g(y0 + 3.81))
        p3(top, '1')
        gnd(s, bot, '2')
        mid = s.P(top, '2')
        s.wire(mid, s.P(j, '2'))
        s.junction(mid)
        s.label_at(f'M{i + 1}_RAW', (g(mid[0] + 2.54), mid[1]), 0)
        p1, p3_ = s.P(j, '1'), s.P(j, '3')
        s.wire(p1, (55.88, p1[1]), (55.88, s.P(top, '1')[1]), s.P(top, '1'))
        s.wire(p3_, (55.88, p3_[1]), (55.88, s.P(bot, '2')[1]), s.P(bot, '2'))
    s.title_text('COMPLETION PAIR', 22.86, 124.46)
    s.place(R, 'R904', '350 matched', 33.02, 137.16, left=True)
    s.place(R, 'R905', '350 matched', 33.02, g(137.16 + 7.62), left=True)
    p3('R904', '1')
    gnd(s, 'R905', '2')
    mid = s.P('R904', '2')
    s.wire(mid, (g(mid[0] + 7.62), mid[1]))
    s.junction(mid)
    s.label_at('MC_RAW', (g(mid[0] + 7.62), mid[1]), 0)

    s.title_text('RC FILTERS', 88.9, 22.86)
    for i, (raw, f) in enumerate((('M1_RAW', 'M1'), ('M2_RAW', 'M2'), ('M3_RAW', 'M3'), ('MC_RAW', 'MC'))):
        y = g(38.1 + i * 22.86)
        r, c1 = f'R{906 + i}', f'C{901 + i}'
        s.place(R, r, '1k', 99.06, y, rot=90)
        s.label(raw, r, '1')
        n = s.P(r, '2')
        s.place(C, c1, '4n7 C0G', 109.22, g(y + 3.81))
        gnd(s, c1, '2')
        end = (139.7, y)
        if f != 'MC':
            c5 = f'C{905 + i}'
            s.place(C, c5, '47n', 121.92, g(y + 3.81))
            s.label('MC', c5, '2')
            s.wire(n, s.P(c1, '1'), s.P(c5, '1'), end)
            s.junction(s.P(c1, '1'))
            s.junction(s.P(c5, '1'))
        else:
            s.wire(n, s.P(c1, '1'), end)
            s.junction(s.P(c1, '1'))
        s.label_at(f, end, 0)

    s.title_text('SUM', 88.9, 132.08)
    ys = [g(144.78 + 10.16 * i) for i in range(3)]
    for i, y in enumerate(ys):
        r = f'R{910 + i}'
        s.place(R, r, '47k', 99.06, y, rot=90)
        s.label(f'M{i + 1}', r, '1')
        s.wire(s.P(r, '2'), (109.22, y))
    s.wire((109.22, ys[0]), (109.22, ys[1]), (109.22, ys[2]))
    s.junction((109.22, ys[1]))
    s.place(C, 'C908', '10n', 119.38, g(ys[0] + 3.81))
    s.label('MC', 'C908', '2')
    s.place(C, 'C909', '1n C0G', 129.54, g(ys[0] + 3.81))
    gnd(s, 'C909', '2')
    s.wire((109.22, ys[0]), s.P('C908', '1'), s.P('C909', '1'), (139.7, ys[0]))
    for pt in ((109.22, ys[0]), s.P('C908', '1'), s.P('C909', '1')):
        s.junction(pt)
    s.label_at('S', (139.7, ys[0]), 0)

    spi, feet, total = node['spi'], node['feet_adc'], node['sum_adc']
    s.title_text('ADS1220 MODULES', 160.02, 22.86)
    ADS = s.add_block(*boards.ads1220_module())
    for ref, x, y, ins, cs, drdy, what in (
            ('U902', 182.88, 60.96, {'AIN0': 'M1', 'AIN1': 'M2', 'AIN2': 'M3', 'AIN3': 'MC'}, 'CS1', 'DRDY1', 'feet'),
            ('U903', 182.88, 130.81, {'AIN0': 'S', 'AIN1': 'MC'}, 'CS2', 'DRDY2', 'sum')):
        s.place(ADS, ref, f'ADS1220 module ({what})', x, y)
        for name in ('AIN0', 'AIN1', 'AIN2', 'AIN3'):
            s.label(ins[name], ref, name) if name in ins else s.nc(ref, name)
        for name in ('AVDD', 'DVDD', 'REFP0'):
            p3(ref, name, show=name == 'AVDD')          # one rail name over the three
        for name in ('AGND', 'DGND', 'REFN0'):
            gnd(s, ref, name)
        for name, net in (('MISO', 'CIPO'), ('MOSI', 'COPI'), ('SCLK', 'SCK'), ('CS', cs), ('DRDY', drdy)):
            s.label(net, ref, name)
        s.nc(ref, 'CLK')

    s.title_text('SPARKFUN PRO MICRO RP2040', 241.3, 22.86)
    nets = {spi['sck']: 'SCK', spi['mosi']: 'COPI', spi['miso']: 'CIPO', feet['cs']: 'CS1', feet['drdy']: 'DRDY1',
            total['cs']: 'CS2', total['drdy']: 'DRDY2', node['touch_out']: 'TOUCH_GP',
            0: 'UART0_TX', 1: 'UART0_RX', 4: 'UART1_TX', 5: 'UART1_RX', 2: 'PM_I2C1_SDA', 3: 'PM_I2C1_SCL',
            26: 'ADC0', 27: 'ADC1', 28: 'ADC2', 29: 'ADC3'}
    pro_micro_mcu(s, 'U901', 274.32, 86.36, nets)
    s.title_text('AVDD_A ENTRY', 241.3, 137.16)
    avdd_entry(s, 'C910', 'C911', 251.46, 152.4)
    touch_line(s, 'Q901', 'R913', 'R914', 'J905', 322.58, 22.86)

    s.title_text('SPARE HEADERS (optional)', 322.58, 101.6)
    J8 = s.use('Connector_Generic', 'Conn_01x08')
    J6 = s.use('Connector_Generic', 'Conn_01x06')
    s.place(J8, 'J907', 'UART0 / UART1 / I2C1', 345.44, 127.0, dnp=True)
    for number, net in enumerate(('UART0_TX', 'UART0_RX', 'UART1_TX', 'UART1_RX', 'PM_I2C1_SDA', 'PM_I2C1_SCL'), 1):
        s.label(net, 'J907', str(number))
    s.place(J6, 'J908', 'ADC0-3', 383.54, 124.46, dnp=True)
    for number, net in enumerate(('ADC0', 'ADC1', 'ADC2', 'ADC3'), 1):
        s.label(net, 'J908', str(number))
    for jref, pv, pg in (('J907', '7', '8'), ('J908', '5', '6')):
        a, b = s.P(jref, pv), s.P(jref, pg)
        s.wire(a, (g(a[0] - 2.54), a[1]), (g(a[0] - 2.54), g(a[1] + 2.54)), (g(a[0] - 15.24), g(a[1] + 2.54)),
               (g(a[0] - 15.24), g(a[1] - 2.54)))
        s.power_at('+3V3', (g(a[0] - 15.24), g(a[1] - 2.54)), net=V)
        s.wire(b, (g(b[0] - 1.27), b[1]), (g(b[0] - 1.27), g(b[1] + 7.62)))
        s.power_at('GND', (g(b[0] - 1.27), g(b[1] + 7.62)))

    notes = [
        (22.86, 'FEET AND BRIDGES', 'A BF350 on top of each 6061 bar, one underneath: a half bridge.\nWired top-to-EXC+ on all three: pressing lowers the midpoint (sign -1).\nR904/R905: 2 x 350R matched, or a dummy BF350 pair on an offcut.'),
        (110.49, 'FILTERS AND THE SUM', '1k in series, 4n7 (C0G) to GND per input; 47n each foot to MC.\nS = the mean of the filtered mids: 47k each, 10n S-MC, 1n S-GND.\n47k, not 10k: ~1.3 % of a foot leaks into the others (10k: ~6 %).'),
        (198.12, 'ADCs AND SUPPLY', 'ADS #1 (feet): M1/M2/M3 vs MC, one conversion each, 20/s.\nADS #2 (sum): S vs MC, 330/s; DRDY2 is the touch IRQ.\nRatiometric: REFP0/REFN0 across the bridges\' 3V3. Module pins: not the header\'s.'),
        (288.29, 'PINS', 'From micropython/nodes/plot_bed.json. Check the Pro Micro\'s\nheader order on its silkscreen. Grounds: one star point.'),
    ]
    for x, head, body in notes:
        s.title_text(head, x, 190.5)
        s.text(body, x, 195.58)
    s.enclose(15.24, 17.78, 152.4, 182.88, 'Front end (on the board, feet off it)')
    s.enclose(154.94, 17.78, 314.96, 182.88, 'The ADCs and the MCU')


def aux_sheet(s):
    '''The Aux PCB, next version (the user, 2026-10-20): smaller, a Waveshare RP2040-Zero (Klipper [mcu rpi]) for
    the LEDs, the buzzer and the accelerometer's I2C. Since 2026-11-09 no buck: +5V_AUX (the charger's C2, via the hub board)
    for the MCU, the LEDs and the buzzer.'''
    s.title_text('AUX MCU: Klipper [mcu rpi], an RP2040-Zero on the Aux PCB', 15.24, 15.24)
    Z = s.add_block(*boards.rp2040_zero('RP2040_Zero_aux', 'Waveshare RP2040-Zero: Klipper [mcu rpi] on the Aux PCB. '
                                        'Used pins only', 'RP2040-Zero (rpi)',
                                        [('GP4 MPU_SCL', 'output'), ('GP5 MPU_SDA', 'bidirectional'), None, ('GP9 BUZZER', 'output'),
                                         None, ('GP13 INDOCK', 'output'), ('GP14 LAMP', 'output'), ('GP15 UI', 'output')]))
    s.place(Z, 'U601', 'RP2040-Zero (rpi)', 101.6, 88.9)
    _pin_rail(s, 'U601', '5V', '+5V', '+5V_AUX')
    s.power('+3V3', 'U601', '3V3', net='+3V3_AUX', stub=10.16)
    gnd(s, 'U601', 'GND', stub=5.08)
    s.glabel('USB_AUX', 'U601', 'USB', stub=7.62)
    s.text('USB: the hub\'s DN4, data only (VBUS cut): the\nZero runs from +5V_AUX on its 5V pin, which is\n'
           'its USB VBUS too: flash it on USB with J601 out.\n+3V3_AUX: the MPU9250 (sheet Toolhead).', 35.56, 111.76)
    s.glabel('MPU_SCL', 'U601', 'GP4 MPU_SCL', shape='output', stub=12.7)
    s.glabel('MPU_SDA', 'U601', 'GP5 MPU_SDA', stub=12.7)
    s.glabel('NEOPIXEL_INDOCK', 'U601', 'GP13 INDOCK', shape='output', stub=12.7)
    fet = s.use('Transistor_FET', '2N7000')
    s.place(fet, 'Q601', '2N7000', 172.72, 76.2)
    s.connect('U601', 'GP9 BUZZER', 'Q601', 'G')
    gnd(s, 'Q601', 'S', stub=2.54)
    bz = s.use('Device', 'Buzzer')
    s.place(bz, 'BZ601', 'buzzer', 177.8, 63.5)
    s.wire(s.P('Q601', 'D'), (g(s.P('Q601', 'D')[0]), g(s.P('BZ601', '2')[1])), s.P('BZ601', '2'))
    s.power('+5V', 'BZ601', '1', net='+5V_AUX', stub=5.08)
    s.text('[pwm_cycle_time beeper], gpio9, 1 ms.\nBuzzer at +5V_AUX; a flyback diode\nif it is a magnetic one.', 190.5, 55.88)
    W1 = s.add_block(*boards.ws2812(32, 'Pimoroni Unicorn pHAT: 8 x 4 WS2812, GRB: the UI matrix', 'Unicorn pHAT (32 px)'))
    s.place(W1, 'U602', 'Unicorn pHAT, 32 px GRB (picam)', 297.18, 104.14)
    s.connect('U601', 'GP15 UI', 'U602', 'DIN', lane=1)
    s.power('+5V', 'U602', '5V', net='+5V_AUX', stub=7.62)
    gnd(s, 'U602', 'GND', stub=5.08)
    W2 = s.add_block(*boards.ws2812(30, 'WS2812-type strip, 30 px, GRBW: the lamp', 'WS2812 x 30 GRBW (lamp)', name='WS2812_30_GRBW'))
    s.place(W2, 'U603', 'lamp, 30 px GRBW', 297.18, 132.08)
    s.connect('U601', 'GP14 LAMP', 'U603', 'DIN', lane=-1)
    s.power('+5V', 'U603', '5V', net='+5V_AUX', stub=7.62)
    gnd(s, 'U603', 'GND', stub=5.08)
    s.text('GP13: the indockator, sheet Tool dock.\nAll at +5V_AUX: brightness <= 0.2\n(full white ~5 A, C2 gives ~2.1 A). 3.3 V data: borderline.', 266.7, 152.4)
    s.enclose(266.7, 86.36, 360.68, 144.78, 'LEDs (off the board)')
    s.place(s.use('Connector_Generic', 'Conn_01x02'), 'J601', '5 V in (+5V_AUX)', 43.18, 147.32)
    _pin_rail(s, 'J601', '1', '+5V', '+5V_AUX')
    _pin_rail(s, 'J601', '2', 'GND', up=False)
    s.text('J601: +5V_AUX from the hub board\'s J1001 (the charger\'s\nC2, no buck since 2026-11-09). 47-100 uF here; the\nLED current on its own wires, not past the Zero.', 66.04, 144.78)
    s.text('Pins for the new version: lamp GP16 -> GP14 (GP16 is the Zero\'s own RGB LED), indockator\n'
           'GP17 -> GP13 (no header pin on the Zero). klipper/leds.cfg changes with the board.', 30.48, 170.18)
    s.enclose(25.4, 45.72, 248.92, 162.56, 'Aux PCB (next version): Klipper rpi, the buzzer')
    # its own perfboard (aux_board.kicad_pcb); the LEDs off the board
    own_board(s, {'limn:Waveshare_RP2040_Zero': 'U601',
                  'Package_TO_SOT_THT:TO-92_Inline_Wide': 'Q601', 'Buzzer_Beeper:Buzzer_12x9.5RM7.6': 'BZ601',
                  'Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical': 'J601'})


def beam_bed_sheet(s):
    '''The beam bed (2026-10-21): XY by two IR break-beams in an L, Z from the head's load cell. A detachable bed
    like the FSR bed (pogo, ID resistor, BED_DATA, BED_PROBE) with its own RP2040-Tiny.
    Refs 85x (the calibration beds' 8xx).'''
    s.title_text('BEAM BED: XY by two IR break-beams (Z: the head\'s load cell)', 15.24, 15.24)
    R = s.use('Device', 'R')
    J = s.use('Connector_Generic', 'Conn_01x05')
    s.place(J, 'J851', 'pogo, bed side', 58.42, 88.9)
    for p, net in (('1', 'BED_PWR'), ('3', 'BED_DETECT'), ('4', 'BED_DATA'), ('5', 'BED_PROBE')):
        s.glabel(net, 'J851', p, stub=7.62)
    gnd(s, 'J851', '2', stub=2.54)
    s.place(R, 'R851', 'BED_? (a free ID)', 58.42, 124.46)
    s.glabel('BED_DETECT', 'R851', '1', stub=2.54)
    gnd(s, 'R851', '2', stub=2.54)
    s.text('The bed ID: a free one of BED_1..6\n(the Dock\'s bands end at 33k): to pick.', 25.4, 142.24)

    T = s.add_block(*boards.rp2040_zero('RP2040_Tiny_beam', 'RP2040-Tiny: the beam node. Used pins only',
                                        'RP2040-Tiny (beam)',
                                        [('GP0 data (PIO)', 'bidirectional'), None, ('GP1 probe', 'output'), None,
                                         ('GP6 LED X', 'output'), ('GP7 LED Y', 'output'), None,
                                         ('GP26 ADC0 beam X', 'input'), ('GP27 ADC1 beam Y', 'input')]))
    s.place(T, 'U851', 'RP2040-Tiny (beam node)', 132.08, 66.04)
    for i, (p, net) in enumerate((('GP0 data (PIO)', 'BED_DATA'), ('GP1 probe', 'BED_PROBE'))):
        r = f'R{860 + i}'                    # series 100R: hot plug, and the bed unpowered while the board isn't
        s.place(R, r, '100R', g(s.P('U851', p)[0] + 7.62 + 12.7 * i), s.P('U851', p)[1], rot=90)
        s.wire(s.P('U851', p), s.P(r, '1'))
        s.glabel(net, r, '2', stub=5.08)
    s.glabel('BED_PWR', 'U851', '5V', shape='input', stub=7.62)
    v = s.P('U851', '3V3')                  # out under GND: the rail's name clear of the 5V row
    s.wire(v, (g(v[0] - 7.62), v[1]), (g(v[0] - 7.62), g(v[1] + 12.7)))
    s.power_at('+3V3', (g(v[0] - 7.62), g(v[1] + 12.7)), ang=270, net='+3V3_BEAM')
    gnd(s, 'U851', 'GND', stub=2.54)
    s.nc('U851', 'USB')
    for axis in 'XY':
        s.label(f'LED_{axis}', 'U851', f'GP{6 if axis == "X" else 7} LED {axis}', stub=7.62)
        s.label(f'BEAM_{axis}', 'U851', f'GP{26 if axis == "X" else 27} ADC{0 if axis == "X" else 1} beam {axis}', stub=7.62)
    s.text('GP0: BED_DATA, a half-duplex UART on one wire (PIO).\nGP1: BED_PROBE, high = OK; low when armed and the beam\'s\nedge is seen. On the plot bed board it is in series with\nthe touch line (Q952): Klipper\'s probe pin, no relay in\nfirmware. DETECT: the ID resistor only.\nGP28/29 (ADC2/3): free, for a second pair later.', 91.44, 99.06)

    s.title_text('IR LEDS (940 nm, 1206), pulsed', 210.82, 30.48)
    q, led = s.use('Transistor_FET', 'Q_NMOS_GSD'), s.use('Device', 'LED')
    for i, axis in enumerate('XY'):
        qx, qy = 236.22 + 45.72 * i, 81.28
        rb, rl, qr, d, rg = f'R{852 + 3 * i}', f'R{853 + 3 * i}', f'Q{851 + i}', f'D{852 + i}', f'R{854 + 3 * i}'
        s.place(q, qr, 'AO3400', qx, qy)
        s.place(led, d, f'IR 1206 940 nm ({axis})', g(qx + 2.54), g(qy - 17.78), rot=90, on_board=False,
                note=f'in the {axis} slot, behind its slit')
        s.place(R, rl, '100R', g(qx + 2.54), g(qy - 29.21))
        s.place(R, rb, '100R', g(qx - 12.7), qy, rot=90)
        s.wire(s.P(d, 'K'), s.P(qr, 'D'))
        s.wire(s.P(rl, '2'), s.P(d, 'A'))
        s.glabel('BED_PWR', rl, '1', shape='input', stub=2.54)
        node = s.P(rb, '2')
        s.wire(node, s.P(qr, 'G'))
        s.place(R, rg, '100k', node[0], g(node[1] + 6.35))
        s.wire(node, s.P(rg, '1'))
        s.junction(node)
        gnd(s, rg, '2')
        s.label(f'LED_{axis}', rb, '1', stub=2.54)
        gnd(s, qr, 'S', stub=2.54)
    s.text('AO3400: logic level, the 100k holds it off through a reset.\n~35 mA pulsed from BED_PWR (5 V): (5 - 1.3) / 100R.\nOn minus off at a few kHz cancels room light.\nX and Y on their own pins: only one lit at a time,\nso the X LED can\'t leak into the Y phototransistor.', 210.82, 101.6)

    s.title_text('PHOTOTRANSISTORS (PT1206BS)', 210.82, 119.38)
    pt = s.use('Device', 'Q_Photo_NPN')
    for i, axis in enumerate('XY'):
        px, py = 233.68 + 45.72 * i, 139.7
        qr, rl = f'Q{853 + i}', f'R{858 + i}'
        s.place(pt, qr, f'PT1206BS ({axis} beam)', px, py, on_board=False, note=f'in the {axis} slot, behind its slit')
        s.power('+3V3', qr, 'C', net='+3V3_BEAM', stub=2.54)
        e = s.P(qr, 'E')
        s.place(R, rl, '10k', e[0], g(e[1] + 7.62))
        node = (e[0], g(e[1] + 2.54))
        s.wire(e, node)
        s.wire(node, s.P(rl, '1'))
        s.wire(node, (g(node[0] + 7.62), node[1]))
        s.junction(node)
        s.label_at(f'BEAM_{axis}', (g(node[0] + 7.62), node[1]), 0)
        gnd(s, rl, '2', stub=2.54)
    s.text('Emitter follower into the ADC: more light = higher.\nLoad: 10k to start; 4k7-100k so the open beam\nreads ~2/3 of full scale with its slits in.', 210.82, 165.1)
    s.enclose(91.44, 22.86, 320.04, 180.34, 'Beam node (under the beam block)')

    s.title_text('THE BEAM BLOCK', 15.24, 190.5)
    s.text('Two slots in an L, on the bed outside the paper area (it moves with the bed). Each slot 15 mm long,\n'
           'an IR LED at one end, a PT1206BS at the other (on its side: it is top-view), each behind a slit.\n'
           'X beam: along Y, crossed by moving in X. Y beam: along X, crossed in Y. The pen does the L.\n'
           'Slits: two razor-blade edges, 0.2-0.3 mm apart, narrow across the pen\'s travel. Beam 1-2 mm over the bed:\n'
           'crossed 0.5-1.5 mm over the tip (its z from the load cell). Measure Y first, then cross X at every\n'
           'pen\'s same spot along the beam (a beam off square reads X off by its angle). Notes: limn/TODO.md, break-beam.', 15.24, 198.12)
    # its own board (thin, in the bed: beam_bed_board.kicad_pcb): 0805 resistors, off limn.kicad_pcb
    own_board(s, {'Resistor_SMD:R_0805_2012Metric': ' '.join(f'R{n}' for n in range(851, 862)),
                  'LED_SMD:LED_1206_3216Metric': 'D852 D853 Q853 Q854',
                  'Package_TO_SOT_SMD:SOT-23': 'Q851 Q852',
                  'Connector_PinHeader_2.54mm:PinHeader_1x05_P2.54mm_Vertical': 'J851',
                  'limn:Waveshare_RP2040_Tiny': 'U851'})
