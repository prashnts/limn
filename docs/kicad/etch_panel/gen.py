# Etch panel (2026-11-25): small single-sided boards that are useful and prove the marker-resist
# method + prep, in a 25.4 x 84 column beside the camera board on one fresh clad, plus a test coupon.
#   A  Qwiic -> 4 wire pads (30 AWG), one M3 hole; SparkFun's 0.5" x 1" form, x2
#   B  Qwiic -> 4-pin 2.54 header (TH), same form
#   C  SOIC-8 -> 2 x 4 pins 2.54, rows 0.6" apart (breadboard): soic(), not on this clad
#   D  SOT-23 -> 3 pins 2.54, 0.5" square, x2
#   T  coupon: a letter table, track widths, gaps, text
# Qwiic: JST SH SM04B-SRSS-TB, opening flush with the board's top edge; 1 GND, 2 3V3, 3 SDA, 4 SCL.
# Its signal pads narrowed 0.6 -> 0.5 (gaps 0.5, the pen's floor; still solders). Edge.Cuts is
# plotted too: a copper line to cut along. Copper as seen from the copper side, no mirroring.
#
#   /usr/bin/python3 gen.py   -> etch_panel.kicad_pcb (+ .kicad_pro); kicad-cli drc after
from pathlib import Path
import pcbnew

HERE = Path(__file__).resolve().parent
OUT = HERE / 'etch_panel.kicad_pcb'
LIB = Path('/usr/share/kicad/footprints')
OX, OY = 100.0, 100.0          # the panel's origin on the page
NARROW, TRACK = 0.5, 0.8       # fan-out by fine pads, else
QW = (12.7, 25.4)              # SparkFun 0.5" x 1"

board = None
TAG = ''                       # the board being drawn: its nets are its own
nets = {}


def mm(v):
    return pcbnew.FromMM(v)


def pt(x, y):
    return pcbnew.VECTOR2I(mm(OX + x), mm(OY + y))


def net(name):
    name = name + TAG
    if name not in nets:
        nets[name] = pcbnew.NETINFO_ITEM(board, name)
        board.Add(nets[name])
    return nets[name]


def footprint(lib, name, ref, x, y, rot=0.0):
    fp = pcbnew.FootprintLoad(str(LIB / f'{lib}.pretty'), name)
    fp.SetFPID(pcbnew.LIB_ID(lib, name))
    fp.SetReference(ref)
    fp.Reference().SetVisible(False)
    fp.Value().SetVisible(False)
    board.Add(fp)
    fp.SetPosition(pt(x, y))
    fp.SetOrientationDegrees(rot)
    return fp


def pad_xy(fp, num, i=0):
    p = [p for p in fp.Pads() if p.GetNumber() == num][i].GetPosition()
    return pcbnew.ToMM(p.x) - OX, pcbnew.ToMM(p.y) - OY


def track(pts, name, w=TRACK):
    for a, b in zip(pts, pts[1:]):
        t = pcbnew.PCB_TRACK(board)
        t.SetStart(pt(*a))
        t.SetEnd(pt(*b))
        t.SetWidth(mm(w))
        t.SetLayer(pcbnew.F_Cu)
        t.SetNet(net(name))
        board.Add(t)


def smd(ref, x, y, w, h, name):
    '''A lone rectangular pad (a wire pad) as a one-pad footprint.'''
    fp = pcbnew.FOOTPRINT(board)
    fp.SetReference(ref)
    fp.Reference().SetVisible(False)
    fp.Value().SetVisible(False)
    p = pcbnew.PAD(fp)
    p.SetNumber('1')
    p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
    p.SetShape(pcbnew.PAD_SHAPE_ROUNDRECT)
    p.SetRoundRectRadiusRatio(0.15)
    p.SetSize(pcbnew.VECTOR2I(mm(w), mm(h)))
    p.SetLayerSet(p.SMDMask())
    fp.Add(p)
    board.Add(fp)
    fp.SetPosition(pt(x, y))
    p.SetNet(net(name))
    return fp


def th(ref, x, y, ring, drill, name, square=False):
    fp = pcbnew.FOOTPRINT(board)
    fp.SetReference(ref)
    fp.Reference().SetVisible(False)
    fp.Value().SetVisible(False)
    p = pcbnew.PAD(fp)
    p.SetNumber('1')
    p.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
    p.SetShape(pcbnew.PAD_SHAPE_RECTANGLE if square else pcbnew.PAD_SHAPE_CIRCLE)
    p.SetSize(pcbnew.VECTOR2I(mm(ring), mm(ring)))
    p.SetDrillSize(pcbnew.VECTOR2I(mm(drill), mm(drill)))
    p.SetLayerSet(p.PTHMask())
    fp.Add(p)
    board.Add(fp)
    fp.SetPosition(pt(x, y))
    if name:
        p.SetNet(net(name))
    return fp


def npth(ref, x, y, d):
    fp = pcbnew.FOOTPRINT(board)
    fp.SetReference(ref)
    fp.Reference().SetVisible(False)
    fp.Value().SetVisible(False)
    p = pcbnew.PAD(fp)
    p.SetNumber('')
    p.SetAttribute(pcbnew.PAD_ATTRIB_NPTH)
    p.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
    p.SetSize(pcbnew.VECTOR2I(mm(d), mm(d)))
    p.SetDrillSize(pcbnew.VECTOR2I(mm(d), mm(d)))
    p.SetLayerSet(p.UnplatedHoleMask())
    fp.Add(p)
    board.Add(fp)
    fp.SetPosition(pt(x, y))
    return fp


def text(s, x, y, h, thick=None, justify=0):
    t = pcbnew.PCB_TEXT(board)
    t.SetText(s)
    t.SetLayer(pcbnew.F_Cu)
    t.SetTextSize(pcbnew.VECTOR2I(mm(h), mm(h)))
    t.SetTextThickness(mm(thick or max(0.4, round(h * 0.17, 2))))
    t.SetHorizJustify([pcbnew.GR_TEXT_H_ALIGN_CENTER, pcbnew.GR_TEXT_H_ALIGN_LEFT][justify])
    t.SetPosition(pt(x, y))
    board.Add(t)


def rect(x0, y0, x1, y1, layer=pcbnew.Edge_Cuts, w=0.1, fill=False):
    s = pcbnew.PCB_SHAPE(board)
    s.SetShape(pcbnew.SHAPE_T_RECT)
    s.SetStart(pt(x0, y0))
    s.SetEnd(pt(x1, y1))
    s.SetLayer(layer)
    s.SetWidth(mm(w))
    s.SetFilled(fill)
    board.Add(s)


def circle(x, y, r, layer=pcbnew.F_Cu, w=0.1, fill=True):
    s = pcbnew.PCB_SHAPE(board)
    s.SetShape(pcbnew.SHAPE_T_CIRCLE)
    s.SetCenter(pt(x, y))
    s.SetEnd(pt(x + r, y))
    s.SetLayer(layer)
    s.SetWidth(mm(w))
    s.SetFilled(fill)
    board.Add(s)


def qwiic(tag, x0, y0, header=False):
    '''A: Qwiic -> wire pads; B (header): -> 4 TH pins. Left to right seen from the copper:
    SCL SDA 3V3 GND under the connector (it opens up, rotated 180), the same order below.'''
    global TAG
    TAG = f'/{tag}'
    w, h = QW
    cx = x0 + w / 2
    j = footprint('Connector_JST', 'JST_SH_SM04B-SRSS-TB_1x04-1MP_P1.00mm_Horizontal', f'J{tag}', cx, y0 + 3.4, 180)      # 0.4 in: its tabs clear the plotted outline
    order = [('4', 'SCL'), ('3', 'SDA'), ('2', '+3V3'), ('1', 'GND')]
    for p in j.Pads():
        if p.GetNumber() != 'MP':
            p.SetSize(pcbnew.VECTOR2I(mm(0.5), p.GetSize().y))
            p.SetNet(net(dict(order)[p.GetNumber()]))
    tabs = sorted((p for p in j.Pads() if p.GetNumber() == 'MP'), key=lambda p: p.GetPosition().x)
    tabs[1].SetNet(net('GND'))                              # the one by GND; the other is only held
    py = y0 + 13.0
    xs = [cx + d for d in (-3.81, -1.27, 1.27, 3.81)]
    for (num, name), x, label in zip(order, xs, 'CD3G'):
        (th(f'P{tag}{num}', x, py, 1.9, 0.9, name, square=name == 'GND') if header
         else smd(f'P{tag}{num}', x, py, 1.5, 2.6, name))
        px, pyy = pad_xy(j, num)
        top = py - (0.95 if header else 1.3)
        out = x - px                                        # outer pads leave first, inner ones later
        ys = pyy + 0.9 + (0.0 if abs(out) > 1.5 else 1.0)
        yd = ys + abs(out)
        track([(px, pyy), (px, ys), (x, yd)], name, NARROW)
        track([(x, yd), (x, top)], name)
        gnd_yd = yd
        text(label, x, y0 + 17.2, 2.0, 0.45)
    # the GND tab on the GND side into the GND line
    tx, ty = max((pad_xy(j, 'MP', i) for i in (0, 1)), key=lambda p: p[0])
    track([(tx, ty), (xs[3], ty + abs(xs[3] - tx)), (xs[3], gnd_yd)], 'GND')
    th(f'H{tag}', cx, y0 + h - 3.4, 5.0, 3.2, None)         # M3, a drill guide ring
    rect(x0, y0, x0 + w, y0 + h)


def soic(tag, x0, y0):
    '''C: SOIC-8 in the middle, pins 1-4 down the left (pin 1 square, top), 5-8 up the right.'''
    global TAG
    TAG = ''
    w, h = 19.6, 12.6
    cx, cy = x0 + w / 2, y0 + h / 2
    u = footprint('Package_SO', 'SOIC-8_3.9x4.9mm_P1.27mm', f'U{tag}', cx, cy)
    for k in range(8):
        side = -1 if k < 4 else 1
        row = k if k < 4 else 7 - k
        name = f'{tag}{k + 1}'
        hx, hy = cx + side * 7.62, cy - 3.81 + 2.54 * row
        th(f'P{tag}{k + 1}', hx, hy, 2.0, 0.9, name, square=k == 0)
        px, py = pad_xy(u, str(k + 1))
        u.FindPadByNumber(str(k + 1)).SetNet(net(name))
        ex = px + side * 0.975                              # the pad's outer end
        dy = hy - py
        xs = ex + side * (0.15 if abs(dy) > 1 else 1.1)     # outer rows bend first
        track([(px, py), (xs, py), (xs + side * abs(dy), hy), (hx, hy)], name, 0.6)
    rect(x0, y0, x0 + w, y0 + h)


def sot23(tag, x0, y0):
    '''D: SOT-23 (1, 2 on the left, 3 on the right) -> 3 pins in a row, 1 2 3 left to right.'''
    global TAG
    TAG = ''
    w, h = 12.7, 12.7
    cx = x0 + w / 2
    u = footprint('Package_TO_SOT_SMD', 'SOT-23', f'Q{tag}', cx, y0 + 3.6, 90)   # 1 bottom-left, 2 bottom-right, 3 top
    hy = y0 + 9.4
    for k, dx in zip('123', (-2.54, 0.0, 2.54)):
        name = f'{tag}{k}'
        hx = cx + dx
        th(f'P{tag}{k}', hx, hy, 2.0, 0.9, name, square=k == '1')
        u.FindPadByNumber(k).SetNet(net(name))
        px, py = pad_xy(u, k)
        if k == '3':                                        # over the top and down the right
            track([(px, py), (px, y0 + 1.3), (hx, y0 + 1.3), (hx, hy)], name, 0.6)
        else:
            ys = py + 0.9
            track([(px, py), (px, ys), (hx, ys + abs(hx - px)), (hx, hy)], name, 0.6)
    rect(x0, y0, x0 + w, y0 + h)


def coupon(x0, y0, w, h):
    '''T: a letter table in 0.5 lines, widths 0.3-0.8 (thin to thick, top down), gaps 0.3-0.6
    between pad pairs (left to right), a line of text.'''
    global TAG
    TAG = ''
    rect(x0, y0, x0 + w, y0 + h)
    tx, ty, c = x0 + 1.2, y0 + 1.2, 4.6
    cols, rows = 5, 4
    for k in range(cols + 1):
        track([(tx + k * c, ty), (tx + k * c, ty + rows * c)], 'grid', 0.5)
    for r in range(rows + 1):
        track([(tx, ty + r * c), (tx + cols * c, ty + r * c)], 'grid', 0.5)
    table = [('ABCDE', 2.8, 0.5), ('GHKMS', 2.5, 0.45), ('abdeh', 2.5, 0.45), ('01234', 2.0, 0.4)]
    for r, (chars, size, thick) in enumerate(table):
        for k, ch in enumerate(chars):
            text(ch, tx + k * c + c / 2, ty + r * c + c / 2, size, thick)
    y = ty + rows * c + 1.6
    for i, tw in enumerate((0.3, 0.4, 0.5, 0.6, 0.8)):
        track([(tx + 0.3, y + i * 1.6), (tx + 9.5, y + i * 1.6)], f'w{i}', tw)
    for i, g in enumerate((0.3, 0.4, 0.5, 0.6)):
        xx = tx + 11.5 + i * 3.0
        rect(xx, y - 0.4, xx + 2.0, y + 2.6, pcbnew.F_Cu, 0.1, True)
        rect(xx, y + 2.6 + g, xx + 2.0, y + 5.6 + g, pcbnew.F_Cu, 0.1, True)
    text('LIMN 25.11.26', x0 + w / 2, y0 + h - 1.6, 1.8, 0.4)


def main():
    global board
    cam = (HERE.parent / 'camera_board.kicad_pcb').read_text().splitlines(keepends=True)
    head = ''.join(cam[:cam.index('\t(net 0 "")\n')])
    OUT.write_text(head + '\t(net 0 "")\n\t(embedded_fonts no)\n)\n')
    (HERE / 'etch_panel.kicad_pro').write_text('{"meta": {"filename": "etch_panel.kicad_pro", "version": 3}}\n')
    board = pcbnew.LoadBoard(str(OUT))
    # a 25.4 column beside the camera board (76.7 x 30.6, its own object); boards share cut lines
    qwiic('1', 0.0, 0.0)
    qwiic('2', 12.7, 0.0)
    qwiic('3', 0.0, 25.4, header=True)
    sot23('4', 12.7, 25.4)
    sot23('5', 12.7, 38.1)
    coupon(0.0, 50.8, 25.4, 33.2)
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    board.Save(str(OUT))
    print(OUT.name, 'written')


if __name__ == '__main__':
    main()
