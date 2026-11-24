# Unicorn HAT HD Qwiic + Touch pHAT adapter (2026-11-24): a single-sided bodge board on the HAT's
# underside next to its SMD header, FR4 against the HAT, copper toward the Pi, etched with limn.
#
# Frame: the HAT seen from below (lab Inventory/Unicorn Hat HD, photo 1), mm, origin = the mounting
# hole at the header's pin-1 end, x towards the HAT's edge, y towards its pin-1 end (the Pi 4's
# LED/USB-C corner). Copper as seen from the copper side = KiCad's top view, no mirroring.
#   Header: inner-row (odd) leg tips at x -3.76, pins 1 3 5 7 9 at y -4.94 - 2.54 k.
#   Keep-outs: SOT-23 x -9.05..-5.22 y -9.95..-6.96; 0603s y -4..-1; MCU above y -21.2; 0603 at y -24.
# From the header in copper: SDA (pin 3, the J hook down the gap past the SOT-23) and GND (pin 9).
# SDA and SCL can't both reach a Qwiic facing the pin-1 end on one layer (they'd cross), so SCL,
# 3V3 and 5V are pads for short wires (pin 5, pin 1/17, the HAT's 5V pad); with SDA and GND they
# are the Touch pHAT's 5 pads. Qwiic: JST SH SM04B-SRSS-TB, opening to the pin-1 end, tabs on GND.
#
#   python gen.py   -> unicorn_qwiic.kicad_pcb (and .kicad_pro)
import uuid
from pathlib import Path

HERE = Path(__file__).parent
OX, OY = 100.0, 100.0           # the frame's origin on the KiCad page
W = 0.6                          # track width (the Staedtler draws 0.37)
NETS = ['', 'GND', '+3V3', 'SDA', 'SCL', '+5V']
N = {n: i for i, n in enumerate(NETS)}

OUTLINE = [(-19.5, -20.5), (-3.9, -20.5), (-3.9, -6.6), (-5.15, -6.6), (-5.15, -10.9), (-19.5, -10.9)]
# (ref, value, net, x0, y0, x1, y1): pads as rectangles
PADS = [
    ('H3', 'pin 3 SDA', 'SDA', -4.75, -8.1, -3.9, -6.8),     # the hook's tip, against pin 3's leg
    ('H9', 'pin 9 GND', 'GND', -4.9, -16.0, -3.9, -14.6),    # against pin 9's leg
    ('TP_5V', '5V', '+5V', -19.2, -20.2, -16.0, -16.6),      # wire: the HAT's 5V pad; Touch pHAT 5V
    ('TP_GND', 'GND', 'GND', -19.2, -15.8, -14.7, -11.3),    # Touch pHAT GND, the Qwiic's big GND
    ('TP_3V3', '3V3', '+3V3', -12.3, -19.1, -9.9, -17.2),    # wire: pin 1 or 17; Touch pHAT 3V3
    ('TP_SCL', 'SCL', 'SCL', -9.4, -19.1, -6.8, -17.3),      # wire: pin 5; Touch pHAT SCL
    ('TP_SDA', 'SDA', 'SDA', -6.9, -12.9, -4.5, -11.3),      # Touch pHAT SDA
]
J1 = (-10.6, -13.9)              # JST SH footprint origin, rotation 0: pads 1-4 at y -2, tabs at y +1.875
J1_PADS = [('1', 'GND', -1.5, -2, 0.6, 1.55), ('2', '+3V3', -0.5, -2, 0.6, 1.55), ('3', 'SDA', 0.5, -2, 0.6, 1.55),
           ('4', 'SCL', 1.5, -2, 0.6, 1.55), ('MP', 'GND', -2.8, 1.875, 1.2, 1.8), ('MP', 'GND', 2.8, 1.875, 1.2, 1.8)]
TRACKS = {
    'SDA': [(-4.32, -7.45), (-4.5, -7.45), (-4.5, -13.8), (-10.1, -13.8), (-10.1, -15.9)],
    'GND': [(-4.4, -15.3), (-4.7, -15.3), (-4.7, -19.9), (-15.0, -19.9), (-15.0, -12.0), (-7.8, -12.0)],
    'GND1': [(-12.1, -15.9), (-12.1, -14.6), (-13.4, -14.6), (-13.4, -12.0)],    # pin 1 to the left tab
    '+3V3': [(-11.1, -15.9), (-11.1, -17.6)],
    'SCL': [(-9.1, -15.9), (-9.1, -17.8)],
}


def u():
    return str(uuid.uuid4())


def at(x, y):
    return f'{OX + x:.3f} {OY + y:.3f}'


def pad_fp(ref, value, net, x0, y0, x1, y1):
    cx, cy, w, h = (x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0
    return f'''	(footprint "limn:Pad_{w:.2f}x{h:.2f}"
		(layer "F.Cu")
		(uuid "{u()}")
		(at {at(cx, cy)})
		(property "Reference" "{ref}" (at 0 0 0) (layer "F.Fab") (uuid "{u()}") (effects (font (size 0.5 0.5) (thickness 0.08))))
		(property "Value" "{value}" (at 0 0 0) (layer "F.Fab") (hide yes) (uuid "{u()}") (effects (font (size 0.5 0.5) (thickness 0.08))))
		(attr smd)
		(pad "1" smd rect (at 0 0) (size {w:.3f} {h:.3f}) (layers "F.Cu" "F.Mask") (net {N[net]} "{net}") (uuid "{u()}"))
	)
'''


def j1():
    pads = ''.join(f'\t\t(pad "{n}" smd roundrect (at {x} {y}) (size {w} {h}) (layers "F.Cu" "F.Mask" "F.Paste") '
                   f'(roundrect_rratio 0.25) (net {N[net]} "{net}") (uuid "{u()}"))\n' for n, net, x, y, w, h in J1_PADS)
    return f'''	(footprint "Connector_JST:JST_SH_SM04B-SRSS-TB_1x04-1MP_P1.00mm_Horizontal"
		(layer "F.Cu")
		(uuid "{u()}")
		(at {at(*J1)})
		(property "Reference" "J1" (at 0 -3.8 0) (layer "F.Fab") (uuid "{u()}") (effects (font (size 0.5 0.5) (thickness 0.08))))
		(property "Value" "Qwiic SM04B-SRSS-TB" (at 0 3.6 0) (layer "F.Fab") (uuid "{u()}") (effects (font (size 0.5 0.5) (thickness 0.08))))
		(attr smd)
		(fp_rect (start -3 -1.785) (end 3 2.685) (stroke (width 0.1) (type solid)) (fill no) (layer "F.Fab") (uuid "{u()}"))
{pads}	)
'''


def tracks():
    out = []
    for name, pts in TRACKS.items():
        net = 'GND' if name.startswith('GND') else name
        for a, b in zip(pts, pts[1:]):
            out.append(f'\t(segment (start {at(*a)}) (end {at(*b)}) (width {W}) (layer "F.Cu") (net {N[net]}) (uuid "{u()}"))\n')
    return ''.join(out)


def edge():
    pts = ' '.join(f'(xy {at(*p)})' for p in OUTLINE)
    return (f'\t(gr_poly (pts {pts}) (stroke (width 0.1) (type solid)) (fill no) (layer "Edge.Cuts") (uuid "{u()}"))\n')


def main():
    cam = (HERE.parent / 'camera_board.kicad_pcb').read_text().splitlines(keepends=True)
    head = ''.join(cam[:cam.index('\t(net 0 "")\n')])          # version, general, layers, setup
    nets = ''.join(f'\t(net {i} "{n}")\n' for i, n in enumerate(NETS))
    body = nets + ''.join(pad_fp(*p) for p in PADS) + j1() + tracks() + edge()
    (HERE / 'unicorn_qwiic.kicad_pcb').write_text(head + body + '\t(embedded_fonts no)\n)\n')
    (HERE / 'unicorn_qwiic.kicad_pro').write_text('{"meta": {"filename": "unicorn_qwiic.kicad_pro", "version": 3}}\n')
    print('unicorn_qwiic.kicad_pcb written')


if __name__ == '__main__':
    main()
