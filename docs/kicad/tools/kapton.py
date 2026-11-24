# Kapton mask v2 (2026-11-24, user: few pieces to weed, no slits): one window per part (its pads' box + 0.1; a
# part's pads further than PART apart = separate windows, e.g. the Zero's two rows); where two windows would leave a
# slit < STRIP a bridge rectangle joins them (rectangles may overlap: their inner cuts fall in kapton that comes
# off; merging into boxes cascaded over whole areas); squares for vias (link pads), fiducials, holes;
# the knife cuts User.1 (the plot tool loads it); User.2 "Kapton trim" = the outlines and the Zero's window, for
# reference (the knife never runs along the board's edge; the window goes with its cut-out). The old User.1/2
# drawings go first, as text (pcbnew's Remove crashes under 3.14).
# Run it with the system python (pcbnew), -I:  python3 -I tools/kapton.py camera_board.kicad_pcb
import os, re, sys, pcbnew
F, M = pcbnew.FromMM, pcbnew.ToMM
MARGIN, PART, STRIP, HOLE = 0.1, 2.0, 0.8, 0.3


def strip_user1(p):
    '''The board's top-level drawings on User.1 and User.2 out of its file.'''
    t, out, i = open(p).read(), [], 0
    while True:
        k = t.find('\n\t(gr_', i)
        if k < 0:
            out.append(t[i:])
            break
        depth, j = 0, k + 2
        while depth or j == k + 2:
            depth += (t[j] == '(') - (t[j] == ')')
            j += 1
        out.append(t[i:k] if '(layer "User.1")' in t[k:j] or '(layer "User.2")' in t[k:j] else t[i:j])
        i = j
    t = ''.join(out)
    a = t.index('\n\t(layers')
    end = t.index('\n\t)', a)
    for num, name in ((39, 'User.1'), (41, 'User.2')):     # KiCad hides drawings on layers the board lacks
        if f'"{name}"' not in t[a:end]:
            t = t[:end] + f'\n\t\t({num} "{name}" user)' + t[end:]
            end = t.index('\n\t)', a)
    open(p, 'w').write(t)


strip_user1(sys.argv[1])
b = pcbnew.LoadBoard(sys.argv[1])


def box(bb, m):
    return [M(bb.GetLeft()) - m, M(bb.GetTop()) - m, M(bb.GetRight()) + m, M(bb.GetBottom()) + m]


def gap(a, c):
    return max(max(a[0], c[0]) - min(a[2], c[2]), max(a[1], c[1]) - min(a[3], c[3]))


def merge(rects, limit):
    rects = [list(r) for r in rects]
    again = True
    while again:
        again = False
        for i in range(len(rects)):
            for j in range(i + 1, len(rects)):
                a, c = rects[i], rects[j]
                if gap(a, c) < limit:
                    rects[i] = [min(a[0], c[0]), min(a[1], c[1]), max(a[2], c[2]), max(a[3], c[3])]
                    del rects[j]
                    again = True
                    break
            if again:
                break
    return rects


rects = []
for f in b.GetFootprints():
    cu = [p for p in f.Pads() if p.GetAttribute() != pcbnew.PAD_ATTRIB_NPTH and p.IsOnLayer(pcbnew.F_Cu)]
    rects += merge([box(p.GetBoundingBox(), MARGIN) for p in cu], PART)
    rects += [box(p.GetBoundingBox(), HOLE) for p in f.Pads() if p.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH]
for t in b.GetTracks():
    if t.GetClass() == 'PCB_VIA':
        x, y, r = M(t.GetPosition().x), M(t.GetPosition().y), M(t.GetWidth(pcbnew.F_Cu)) / 2 + MARGIN
        rects.append([x - r, y - r, x + r, y + r])
bridges = []
for i, a in enumerate(rects):
    for c in rects[i + 1:]:
        gx, gy = max(a[0], c[0]) - min(a[2], c[2]), max(a[1], c[1]) - min(a[3], c[3])
        if 0 < max(gx, gy) < STRIP:                 # a slit between them (overlapping ones need nothing)
            if gx >= gy:                            # side by side: the gap across, their shared height
                y0, y1 = max(a[1], c[1]), min(a[3], c[3])
                if y1 > y0:
                    bridges.append([min(a[2], c[2]), y0, max(a[0], c[0]), y1])
            else:
                x0, x1 = max(a[0], c[0]), min(a[2], c[2])
                if x1 > x0:
                    bridges.append([x0, min(a[3], c[3]), x1, max(a[1], c[1])])
windows = len(rects)
rects += bridges
print('bridges', len(bridges))
trim = [box(d.GetBoundingBox(), 0) for d in b.GetDrawings() if d.GetLayer() == pcbnew.Edge_Cuts]
trim += [box(g.GetBoundingBox(), 0) for f in b.GetFootprints() for g in f.GraphicalItems()   # the Zero's window
         if g.GetLayer() == pcbnew.Edge_Cuts]
for layer, rs in ((pcbnew.User_1, rects), (pcbnew.User_2, trim)):
    for x1, y1, x2, y2 in rs:
        s = pcbnew.PCB_SHAPE(b)
        s.SetShape(pcbnew.SHAPE_T_RECT)
        s.SetStart(pcbnew.VECTOR2I(F(round(x1, 2)), F(round(y1, 2))))
        s.SetEnd(pcbnew.VECTOR2I(F(round(x2, 2)), F(round(y2, 2))))
        s.SetLayer(layer)
        s.SetWidth(F(0.1))
        b.Add(s)
b.Save(sys.argv[1])
t = open(sys.argv[1]).read()
t = re.sub(r'\((\d+) "User\.1" user( "[^"]*")?\)', r'(\1 "User.1" user "Kapton")', t, count=1)
t = re.sub(r'\((\d+) "User\.2" user( "[^"]*")?\)', r'(\1 "User.2" user "Kapton trim")', t, count=1)
open(sys.argv[1], 'w').write(t)
print('windows', windows, 'cut rects', len(rects), 'trim', len(trim), flush=True)
os._exit(0)
