# Limn KiCad generator - sheets: vacuum
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# References: vacuum 12xx.
from . import boards
from .core import g
from .sheets_a import gnd
from .sheets_b import own_board
from .sheets_c import _field

PI, PO, P, I, O, B = 'power_in', 'power_out', 'passive', 'input', 'output', 'bidirectional'
GND12 = 'GND_12V'


def gnd12(s, pt):
    s.power_at('GND', pt, net=GND12)


def vacuum_sheet(s):
    '''The vacuum bed's fans (2026-12-01): two 5015s in series behind the dock, 12 V from the power box's Wago
    through a Pololu latching pushbutton switch, an ATtiny1616 seesaw on LIT's Qwiic over three PC817. Nothing on
    the Melzi. A perfboard of its own, like LIT (not drawn yet). Refs 12xx.'''
    s.title_text('VACUUM: the bed\'s two fans, on a Qwiic cable and the 12 V', 15.24, 15.24)
    s.text('LIT\'s i2c() drives the seesaw as it is: ON and OFF are ~100 ms pulses (the switch latches), never both. STATE low = the fans have 12 V.\n'
           'The user\'s choices, 2026-12-01: the pushbutton Pololu, the opto readback, the beam slide\'s seesaw moved here. Plan: lab Projects/limn/Vacuum bed handoff.',
           15.24, 22.86)
    R, C = s.use('Device', 'R'), s.use('Device', 'C_Polarized')
    J2, opto, ds = s.use('Connector_Generic', 'Conn_01x02'), s.use('Isolator', 'PC817'), s.use('Device', 'D_Schottky')

    start = len(s.items)

    # the seesaw and the BMP180, one bus
    gap, high = [None] * 7, [None] * 11
    T = s.add_block(*boards.block('ATtiny1616_seesaw_vacuum', 'Adafruit ATtiny1616 breakout, seesaw firmware, I2C 0x49 '
                                  '(its Qwiic connector); seesaw pin numbers. Used pins only',
                                  left=[('VIN', PI), None, ('SCL', I), None, ('SDA', B), None, ('GND', P)],
                                  right=[('0 ON', O)] + gap + [('1 OFF', O)] + gap + [('2 STATE', I)],
                                  value='ATtiny1616 seesaw (0x49)'))
    s.place(T, 'U1201', 'Adafruit ATtiny1616 seesaw (0x49)', 63.5, 96.52)
    M = s.add_block(*boards.block('BMP180_module', 'BMP180 pressure module, I2C 0x77, 3.3 V',
                                  left=[('VIN', PI), None, ('SCL', I), None, ('SDA', B), None, ('GND', P)],
                                  value='BMP180 module (0x77)'))
    s.place(M, 'U1206', 'BMP180 module (0x77)', 63.5, 162.56)
    for pin, lane in (('VIN', 20.32), ('SCL', 15.24), ('SDA', 10.16), ('GND', 5.08)):
        a, b = s.P('U1201', pin), s.P('U1206', pin)
        x = g(min(a[0], b[0]) - lane)
        s.wire(a, (x, a[1]), chamfer=0)
        s.wire((x, a[1]), (x, b[1]), chamfer=0)
        s.wire((x, b[1]), b, chamfer=0)
        if pin == 'VIN':
            s.power_at('+3V3', (x, a[1]), net='+3V3_PH')
        elif pin == 'GND':
            s.power_at('GND', (x, b[1]))
        else:
            end = (g(min(a[0], b[0]) - 25.4), a[1])
            s.wire((x, a[1]), end)
            s.junction((x, a[1]))
            s.glabel_at('QWIIC_' + pin, end, 180, 'input' if pin == 'SCL' else 'bidirectional')

    # ON and OFF: never both, so one LED resistor and one from the 12 V between them
    for ref, name, y in (('U1202', 'ON', 78.74), ('U1203', 'OFF', 99.06)):
        s.place(opto, ref, f'PC817 ({name})', 114.3, y)
        s.wire(s.P('U1201', f'{0 if name == "ON" else 1} {name}'), s.P(ref, '1'))
    s.place(opto, 'U1204', 'PC817 (STATE)', 114.3, 114.3, rot=180)
    s.wire(s.P('U1201', '2 STATE'), s.P('U1204', '4'))
    for ref in ('U1202', 'U1203', 'U1204'):
        x, y = s.refs[ref][1:3]
        _field(s, ref, 'Reference', x - 2.54, y - 6.35)
        _field(s, ref, 'Value', x - 5.08, y + 6.35)
    k1, k2 = s.P('U1202', '2'), s.P('U1203', '2')
    lane = g(k1[0] - 5.08)
    s.wire(k1, (lane, k1[1]), (lane, k2[1]))
    s.wire(k2, (lane, k2[1]))
    s.place(R, 'R1201', '1k', lane, g(k2[1] + 3.81), left=True)
    s.junction((lane, k2[1]))
    e = s.P('U1204', '3')
    s.wire(s.P('R1201', '2'), (lane, e[1]))
    s.wire(e, (lane, e[1]))
    s.junction((lane, e[1]))
    s.power_at('GND', (lane, e[1]), show=False)
    c1, c2 = s.P('U1202', '4'), s.P('U1203', '4')
    rail = g(c1[0] + 5.08)
    s.place(R, 'R1202', '22k', rail, g(c1[1] - 3.81))
    s.wire(c1, (rail, c1[1]))
    s.wire((rail, c1[1]), (rail, c2[1]))
    s.junction((rail, c1[1]))
    s.wire((rail, c2[1]), c2)

    # the switch
    W = s.add_block(*boards.block('Pololu_pushbutton_switch', 'Pololu Mini Pushbutton Power Switch with reverse voltage '
                                  'protection (#2808 LV 2.2-16 V, #2809 SV 4.5-32 V): latching; ON / OFF > ~1 V (10k in series, '
                                  '10k down, inside); CTRL open when not used. Pads by role, not in order',
                                  left=[('VIN', P, 1)] + high + [('ON', I, 3)] + gap + [('OFF', I, 4), None, ('CTRL', P, 5), None, ('GND', P, 2)],
                                  right=[('VOUT', P, 6)] + high + [('A', P, 7), None, ('B', P, 8)] + [None] * 9 + [('GND', P, 9)],
                                  value='Pololu pushbutton switch'))
    s.place(W, 'U1205', 'Pololu mini pushbutton #2808 LV / #2809 SV', 185.42, 81.28)
    vin, vout = s.P('U1205', 'VIN'), s.P('U1205', 'VOUT')
    s.wire(s.P('U1202', '3'), s.P('U1205', 'ON'))
    s.wire(s.P('U1203', '3'), s.P('U1205', 'OFF'))
    for n in ('CTRL', 'A', 'B'):
        s.nc('U1205', n)

    # 12 V in: Wago, fuse, bulk
    y = vin[1]
    s.place(J2, 'J1201', '12 V from the Wago (1 GND, 2 +12 V)', 68.58, g(y + 2.54), rot=180)
    gp, hot = s.P('J1201', '1'), s.P('J1201', '2')
    _field(s, 'J1201', 'Reference', 66.04, g(y - 6.35))
    _field(s, 'J1201', 'Value', 66.04, g(y - 3.81))
    s.wire(gp, (g(gp[0] + 5.08), gp[1]))
    s.wire((g(gp[0] + 5.08), gp[1]), (g(gp[0] + 5.08), g(gp[1] + 2.54)))
    gnd12(s, (g(gp[0] + 5.08), g(gp[1] + 2.54)))
    s.flag_at((g(gp[0] + 5.08), gp[1]))             # driven from the supply, not on this sheet
    p12 = (g(hot[0] + 10.16), y)
    s.wire(hot, p12)
    s.power_at('+12V', p12)
    s.place(s.use('Device', 'Polyfuse'), 'F1201', 'wire link (no fuse yet)', g(p12[0] + 13.97), y, rot=90)
    s.wire(p12, s.P('F1201', '1'))
    s.junction(p12)
    top = s.P('R1202', '1')
    cx = g(rail - 10.16)
    s.place(C, 'C1201', '220u 25V', cx, g(y + 3.81), left=True)
    s.wire(s.P('F1201', '2'), (cx, y))
    s.wire((cx, y), (rail, y))
    s.wire((rail, y), vin)
    s.wire(top, (rail, y))
    s.junction((cx, y))
    s.junction((rail, y))
    gnd12(s, s.P('C1201', '2'))

    # the fans, the state LED
    a, b, c = (g(vout[0] + d) for d in (10.16, 20.32, 33.02))
    j1 = g(c + 30.48)
    s.wire(vout, (a, y))
    s.wire((a, y), (b, y))
    s.wire((b, y), (c, y))
    y2 = g(y + 25.4)
    for k, (jref, dref, dx, jy, val) in enumerate((('J1202', 'D1201', b, y, 'fan 1 (+, GND)'),
                                                   ('J1203', 'D1202', g(c + 7.62), y2, 'fan 2 (+, GND)'))):
        s.place(J2, jref, val, j1, jy)
        _field(s, jref, 'Reference', g(j1 + 5.08), g(jy - 1.27))
        _field(s, jref, 'Value', g(j1 + 12.7), g(jy + 1.27))
        s.place(ds, dref, 'SS14', dx, g(jy + 3.81), rot=270)
        _field(s, dref, 'Reference', g(dx + 5.08), g(jy + 2.54), 90)
        _field(s, dref, 'Value', g(dx + 5.08), g(jy + 5.08), 90)
        gnd12(s, s.P(dref, 'A'))
        n = s.P(jref, '2')
        s.wire(n, (g(n[0] - 2.54), n[1]))
        s.wire((g(n[0] - 2.54), n[1]), (g(n[0] - 2.54), g(n[1] + 2.54)))
        gnd12(s, (g(n[0] - 2.54), g(n[1] + 2.54)))
    s.wire((c, y), s.P('J1202', '1'))
    s.wire((c, y), (c, y2), (g(c + 7.62), y2))
    s.wire((g(c + 7.62), y2), s.P('J1203', '1'))
    for pt in ((a, y), (b, y), (c, y), (g(c + 7.62), y2)):
        s.junction(pt)
    an, ca = s.P('U1204', '1'), s.P('U1204', '2')
    low = g(an[1] + 7.62)
    s.place(R, 'R1203', '4k7', 144.78, low, rot=90)
    s.wire(an, (g(an[0] + 7.62), an[1]), (g(an[0] + 7.62), low), s.P('R1203', '1'))
    s.wire(s.P('R1203', '2'), (a, low), (a, y))
    t = (g(ca[0] + 25.4), ca[1])
    s.wire(ca, t)
    s.wire(t, s.P('U1205', '2'))
    s.junction(t)
    gnd12(s, t)
    g9 = s.P('U1205', '9')
    gnd12(s, (g(g9[0] + 2.54), g9[1]))
    s.wire(g9, (g(g9[0] + 2.54), g9[1]))

    s.enclose(22.86, 38.1, 294.64, 139.7, 'Vacuum board (perfboard, like LIT): behind the dock')
    s.enclose(22.86, 142.24, 88.9, 182.88, 'On the fan box')
    s.text('The seesaw\'s pins: ON / OFF straight to the opto LEDs, one 1k for both\n(~2 mA); they float at power-up = no pulse. STATE: its own pull-up.\n'
           'ON / OFF at the Pololu: 12 V through one 22k (~0.35 mA, ~4 V there); it\nhas 10k in series and 10k down inside, so no pulls here. The button on\nthe module works too: STATE tells.',
           96.52, 147.32)
    s.text('GND_12V = the fans\' return, to the Wago only; GND = the Qwiic\'s. They meet\nat the supply, not on this board: keep them apart on the perfboard where\n'
           'it can be done (only the PC817 cross), cut strips under them.\nTwo fans in series in the air path, one switch: both together.',
           96.52, 168.91)
    s.text('J1201: the Wago is on the switched side of the 12 V slide switch. F1201: LIT\'s\n1 A PTCs are 6 V parts (a tripped one takes the whole 12 V), none other in\nstock: a wire link, a >= 16 V fuse later. SS14 across each fan. 220u: the fans\' ripple.\n'
           'BMP180: over a hole into the fan box\'s first chamber (bed pressure less\nthe duct\'s loss).', 190.5, 147.32)
    s.text('To fill in: the Pololu\'s pad order; the fans\' current; that the switch comes\nup off at 12 V (it may come up on near the top of its range: LV 16 V, SV 32 V);\n'
           'the seesaw\'s chip (its ID read 0x87). One seesaw: this is the one\ndrawn on the Beam slide sheet (same 0x49).', 190.5, 168.91)
    s.shift(start, 12.7, 0)
    own_board(s, {'Package_DIP:DIP-4_W7.62mm': 'U1202 U1203 U1204',
                  'Resistor_SMD:R_0805_2012Metric': 'R1201 R1202 R1203',
                  'Diode_SMD:D_SMA': 'D1201 D1202', 'Fuse:Fuse_1812_4532Metric': 'F1201',
                  'Capacitor_THT:CP_Radial_D8.0mm_P3.50mm': 'C1201',
                  'Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical': 'J1201 J1202 J1203'})
