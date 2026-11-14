"""LIT perfboard map from limn.kicad_pcb: strip side (KiCad front) and module side (KiCad back,
mirrored), hole grid columns 1-38 / rows A-Q, nets coloured, plus a part table."""
import sys
import pcbnew
from PIL import Image, ImageDraw, ImageFont

PCB = str(__import__('pathlib').Path(__file__).with_name('limn.kicad_pcb'))
OUT = sys.argv[1] if len(sys.argv) > 1 else '.'  # eg. ~/limn-shot/lit-pcb/map
S = 36                                  # px per mm
X0, X1, Y0, Y1 = 17.0, 169.0, 44.0, 97.0
GX, GY, PITCH, NX, NY = 50.8, 50.8, 2.54, 38, 17
ROWS = 'ABCDEFGHIJKLMNOPQ'

FONT = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
BOLD = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'
MONO = '/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf'
f_ref, f_val, f_pin, f_grid, f_title = (ImageFont.truetype(BOLD, 30), ImageFont.truetype(FONT, 22),
                                        ImageFont.truetype(MONO, 17), ImageFont.truetype(BOLD, 22),
                                        ImageFont.truetype(BOLD, 40))
NET_COL = {
    'GND': (60, 60, 60), '+3V3_PH': (230, 120, 0), 'BED_PROBE': (220, 0, 160), 'BED_PROBE_IN': (220, 0, 160),
    'BED_IO': (0, 150, 220), 'BED_DATA': (0, 150, 220), 'BED_DETECT': (0, 160, 60), 'BED_DET_IN': (0, 160, 60),
    'PROBE_A4': (130, 50, 220),
}
def net_col(n):
    if n in NET_COL:
        return NET_COL[n]
    if n.startswith('+5V') or n in ('BED_PWR',):
        return (210, 30, 30)
    return (120, 120, 150)

def short(n):
    return n.replace('/Plot bed board/', '').replace('Net-(', '(')

b = pcbnew.LoadBoard(PCB)
mm = pcbnew.ToMM
def grid(x, y):
    c, r = round((x - GX) / PITCH), round((y - GY) / PITCH)
    if 0 <= c < NX and 0 <= r < NY:
        return '%s%d' % (ROWS[r], c + 1)
    return None
def near_grid(x, y):
    c = min(max(round((x - GX) / PITCH), 0), NX - 1)
    r = min(max(round((y - GY) / PITCH), 0), NY - 1)
    exact = abs(x - (GX + c * PITCH)) < 0.3 and abs(y - (GY + r * PITCH)) < 0.3
    return '%s%d' % (ROWS[r], c + 1) + ('' if exact else '~')

def strip_nets():
    '''{frozenset(holes): set(nets)} from the strip links on User.Drawings + pads/track ends.'''
    par = {}
    def find(a):
        while par.setdefault(a, a) != a:
            a = par[a]
        return a
    nh = lambda x, y: (round((y - GY) / PITCH), round((x - GX) / PITCH))
    for s in b.GetDrawings():
        if s.GetClass() == 'PCB_SHAPE' and s.ShowShape() == 'Line' and mm(s.GetWidth()) > 0.2:
            par[find(nh(mm(s.GetStart().x), mm(s.GetStart().y)))] = find(nh(mm(s.GetEnd().x), mm(s.GetEnd().y)))
    touch = {}
    def add(x, y, net, tol=0.9):
        c, r = round((x - GX) / PITCH), round((y - GY) / PITCH)
        if (0 <= r < NY and 0 <= c < NX and abs(x - GX - c * PITCH) < tol and abs(y - GY - r * PITCH) < tol
                and net and not net.startswith('unconnected')):
            touch.setdefault((r, c), set()).add(short(net))
    for f in b.GetFootprints():
        for p in f.Pads():
            add(mm(p.GetPosition().x), mm(p.GetPosition().y), p.GetNetname())
    ends = {}
    for t in b.GetTracks():
        if t.GetClass() != 'PCB_VIA':
            for pt in (t.GetStart(), t.GetEnd()):
                k = (t.GetNetname(), round(mm(pt.x), 2), round(mm(pt.y), 2))
                ends[k] = ends.get(k, 0) + 1
    for (net, x, y), n in ends.items():
        if n == 1:                          # a wire's end (soldered), not a bend between two segments
            add(x, y, net, 0.3)
    groups = {}
    for r in range(NY):
        for c in range(NX):
            groups.setdefault(find((r, c)), []).append((r, c))
    return [(hs, set().union(*[touch.get(h, set()) for h in hs])) for hs in groups.values()]

import colorsys, zlib
def net_col(n):
    if n in NET_COL:
        return NET_COL[n]
    if n.startswith('+5V') or n in ('BED_PWR',):
        return (210, 30, 30)
    h = (zlib.crc32(n.encode()) % 1000) / 1000
    r, g, bb = colorsys.hls_to_rgb(h, 0.55, 0.45)
    return (int(r * 255), int(g * 255), int(bb * 255))

def vtext(im, xy, txt, font, col, above):
    w = int(font.getlength(txt)) + 8
    t = Image.new('RGBA', (w, 26), (0, 0, 0, 0))
    ImageDraw.Draw(t).text((4, 13), txt, font=font, fill=col, anchor='lm', stroke_width=3, stroke_fill=(0, 0, 0))
    t = t.rotate(90, expand=True)
    x, y = int(xy[0] - t.width / 2), int(xy[1] - t.height if above else xy[1])
    im.paste(t, (x, y), t)

def render(side):
    mirror = side == 'module'
    W, H = int((X1 - X0) * S), int((Y1 - Y0) * S) + 70
    im = Image.new('RGB', (W, H), (250, 248, 240))
    d = ImageDraw.Draw(im)
    def P(x, y):
        return (((X1 - x) if mirror else (x - X0)) * S, (y - Y0) * S + 70)
    title = ('STRIP SIDE (resistors, wires; KiCad front)' if not mirror else
             'MODULE SIDE (Pro Micro, ADS1220, Pololus; KiCad back, mirrored)')
    d.text((20, 15), 'LIT  ' + title, font=f_title, fill=(0, 0, 0))
    # board + grid labels
    x0, y0 = P(GX - 1.8, GY - 1.8); x1, y1 = P(GX + (NX - 1) * PITCH + 1.8, GY + (NY - 1) * PITCH + 1.8)
    d.rectangle([min(x0, x1), y0, max(x0, x1), y1], fill=(28, 32, 28))
    for c in range(NX):
        px, py = P(GX + c * PITCH, GY - 3.2)
        d.text((px, py), str(c + 1), font=f_grid, fill=(0, 0, 0), anchor='mm')
        px, py = P(GX + c * PITCH, GY + (NY - 1) * PITCH + 3.2)
        d.text((px, py), str(c + 1), font=f_grid, fill=(0, 0, 0), anchor='mm')
    for r in range(NY):
        for xx in (GX - 3.4, GX + (NX - 1) * PITCH + 3.4):
            px, py = P(xx, GY + r * PITCH)
            d.text((px, py), ROWS[r], font=f_grid, fill=(0, 0, 0), anchor='mm')
    strip_labels = []
    for hs, nets in STRIPS:
        col = (150, 120, 40) if not nets else net_col(sorted(nets)[0]) if len(nets) == 1 else (255, 40, 40)
        if len(nets) == 1:
            col = tuple(int(0.55 * v + 0.45 * 90) for v in col)
        for (r, c) in hs:
            for (r2, c2) in hs:
                if abs(r - r2) + abs(c - c2) == 1:
                    d.line([P(GX + c * PITCH, GY + r * PITCH), P(GX + c2 * PITCH, GY + r2 * PITCH)],
                           fill=col, width=int(1.5 * S))
        if nets:
            txt = '+'.join(sorted(nets)) if len(nets) > 1 else sorted(nets)[0]
            r, c = sorted(hs)[0] if len(hs) < 4 else sorted(hs)[len(hs) // 2]
            vert = len({h[1] for h in hs}) == 1 and len(hs) > 1
            x, y = GX + c * PITCH, GY + (r + 0.5) * PITCH if vert else GY + r * PITCH - 0.95
            strip_labels.append((P(x, y), ('!! ' if len(nets) > 1 else '') + txt[:14]))
    for s in b.GetDrawings():
        if s.GetClass() != 'PCB_SHAPE' or s.GetLayerName() != 'User.Drawings':
            continue
        if s.ShowShape() == 'Line' and mm(s.GetWidth()) > 0.2:
            pass
        elif s.ShowShape() == 'Line':
            d.line([P(mm(s.GetStart().x), mm(s.GetStart().y)), P(mm(s.GetEnd().x), mm(s.GetEnd().y))],
                   fill=(255, 255, 255), width=3)
    for s in b.GetDrawings():
        if s.GetClass() == 'PCB_SHAPE' and s.ShowShape() == 'Circle':
            cx, cy = P(mm(s.GetCenter().x), mm(s.GetCenter().y))
            d.ellipse([cx - 0.55 * S, cy - 0.55 * S, cx + 0.55 * S, cy + 0.55 * S], fill=(200, 160, 60))
            d.ellipse([cx - 0.35 * S, cy - 0.35 * S, cx + 0.35 * S, cy + 0.35 * S], fill=(20, 20, 20))
    for (x, y), txt in strip_labels:
        d.text((x, y), txt, font=f_pin, fill=(255, 255, 255), anchor='mm', stroke_width=3, stroke_fill=(0, 0, 0))
    # tracks = wires / solder bridges on that side
    layer = 'F.Cu' if not mirror else 'B.Cu'
    for t in b.GetTracks():
        if t.GetClass() == 'PCB_VIA':
            cx, cy = P(mm(t.GetPosition().x), mm(t.GetPosition().y))
            d.ellipse([cx - 9, cy - 9, cx + 9, cy + 9], outline=(255, 255, 255), width=3)
            continue
        if t.GetLayerName() != layer:
            continue
        d.line([P(mm(t.GetStart().x), mm(t.GetStart().y)), P(mm(t.GetEnd().x), mm(t.GetEnd().y))],
               fill=net_col(t.GetNetname()), width=7)
    labels, vlabels = [], []
    for f in b.GetFootprints():
        ref, val = f.GetReference(), f.GetValue()
        on_back = f.IsFlipped()
        ours = on_back == mirror
        bb = f.GetBoundingBox(False)
        bx0, by0 = P(mm(bb.GetLeft()), mm(bb.GetTop())); bx1, by1 = P(mm(bb.GetRight()), mm(bb.GetBottom()))
        box = [min(bx0, bx1), min(by0, by1), max(bx0, bx1), max(by0, by1)]
        wire = f.GetFPID().GetLibItemName() == 'Wire_pad'
        tie = ref.startswith('H9')
        if tie:
            continue
        smd_other = (not ours) and all(p.GetAttribute() == pcbnew.PAD_ATTRIB_SMD for p in f.Pads())
        if smd_other:
            continue                                   # not visible from this side
        big = ref.startswith('U')
        if ours or big:
            d.rectangle(box, outline=(255, 255, 255) if ours else (140, 140, 140), width=4 if big and ours else 2)
        for p in f.Pads():
            n = p.GetNetname()
            px, py = P(mm(p.GetPosition().x), mm(p.GetPosition().y))
            sz = p.GetSize(); w, h = mm(sz.x) * S / 2, mm(sz.y) * S / 2
            if p.GetOrientationDegrees() % 180 == 90:
                w, h = h, w
            col = net_col(n)
            if p.GetAttribute() == pcbnew.PAD_ATTRIB_SMD:
                d.rectangle([px - w, py - h, px + w, py + h], fill=col, outline=(255, 255, 255), width=2)
            else:
                d.ellipse([px - 0.8 * S, py - 0.8 * S, px + 0.8 * S, py + 0.8 * S], fill=col,
                          outline=(255, 255, 255), width=3)
            if big and p.GetPinFunction():
                txt = p.GetPinFunction().split('/')[0]
                txt += ' ' + short(n) if n and not n.startswith('unconnected') else ''
                c = (255, 255, 255) if ours else (190, 190, 190)
                if box[2] - box[0] > box[3] - box[1] and X0 < mm(p.GetPosition().x) < X1 and GX - 3 < mm(p.GetPosition().x) < GX + NX * PITCH + 3:
                    above = mm(p.GetPosition().y) < mm(f.GetPosition().y)
                    vlabels.append(((px, py - 0.85 * S if above else py + 0.85 * S), txt, c, above))
                else:
                    labels.append(((px, py + 0.95 * S), txt, f_pin, c))
        if wire:
            px, py = P(mm(f.GetPosition().x), mm(f.GetPosition().y))
            net = short(list(f.Pads())[0].GetNetname())
            labels.append(((px, py - 1.3 * S), '%s %s' % (ref, net), f_pin, (255, 230, 120)))
            continue
        if ours or big:
            cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
            if big:
                labels.append(((cx, box[1] + 22), '%s  %s' % (ref, val[:30]), f_val, (255, 255, 255)))
            else:
                labels.append(((cx, cy - 34), ref, f_ref, (255, 255, 255)))
                labels.append(((cx, cy + 34), val, f_val, (220, 220, 220)))
    for xy, txt, col, above in vlabels:
        vtext(im, xy, txt, f_pin, col, above)
    for (x, y), txt, font, col in labels:
        d.text((x, y), txt, font=font, fill=col, anchor='mm', stroke_width=3, stroke_fill=(0, 0, 0))
    if not mirror:
        for (cx, cy), note in BRIDGES:
            x, y = P(cx, cy)
            d.ellipse([x - 1.9 * S, y - 1.9 * S, x + 1.9 * S, y + 1.9 * S], outline=(255, 0, 0), width=8)
            d.text((x + 2.2 * S, y - 3.0 * S), note, font=f_ref, fill=(255, 0, 0), anchor='lm',
                   stroke_width=4, stroke_fill=(255, 255, 255))
    # legend
    lx, ly = 30, H - 60
    for name, col in (('GND', NET_COL['GND']), ('+3V3', NET_COL['+3V3_PH']), ('+5V', (210, 30, 30)),
                      ('BED_PROBE', NET_COL['BED_PROBE']), ('BED_DATA/IO', NET_COL['BED_IO']),
                      ('BED_DETECT', NET_COL['BED_DETECT']), ('PROBE_A4', NET_COL['PROBE_A4']),
                      ('other', (120, 120, 150))):
        d.rectangle([lx, ly, lx + 30, ly + 30], fill=col)
        d.text((lx + 40, ly + 15), name, font=f_val, fill=(0, 0, 0), anchor='lm')
        lx += 60 + d.textlength(name, font=f_val)
    d.text((lx + 30, ly + 15), 'white rings = wire to the other side (via);  holes: column 1-38, row A-Q',
           font=f_val, fill=(0, 0, 0), anchor='lm')
    return im

def table():
    rows = []
    for f in sorted(b.GetFootprints(), key=lambda f: f.GetReference()):
        ref = f.GetReference()
        if ref.startswith('H9'):
            continue
        pads = []
        for p in f.Pads():
            if not p.GetNumber():
                continue
            g = near_grid(mm(p.GetPosition().x), mm(p.GetPosition().y))
            fn = p.GetPinFunction().split('/')[0] if ref.startswith('U') else p.GetNumber()
            pads.append('%s=%s@%s' % (fn, short(p.GetNetname()) or '-', g))
        side = 'module side' if f.IsFlipped() else 'strip side'
        rows.append('%-7s %-28s %-11s %s' % (ref, f.GetValue()[:28], side, '  '.join(pads)))
    return '\n'.join(rows)

STRIPS = strip_nets()
# F2/G2 (BED_PROBE) bridged to F3/G3 (GND, Q952 S): the photo zoom_gp1.jpeg, 2026-11-14
BRIDGES = [((GX + 1.5 * PITCH, GY + 5.5 * PITCH), 'SHORT seen 2026-11-14: BED_PROBE (col 2) <-> GND (col 3)')]
render('strip').save(OUT + '/lit-map-strip-side.png')
render('module').save(OUT + '/lit-map-module-side.png')
open(OUT + '/lit-map-parts.txt', 'w').write(
    'LIT parts from limn.kicad_pcb. pad=net@hole (row A-Q, column 1-38; ~ = between holes)\n'
    'Strip side = KiCad front. Module side = KiCad back (mirrored on its map).\n\n' + table() + '\n')
