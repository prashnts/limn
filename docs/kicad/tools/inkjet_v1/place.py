# Place a v1 board's parts from a table, set the outline (the cartridge's top) and export the pads for the router.
#   /usr/bin/python3 place.py board.kicad_pcb placement.json pads.json
# placement.json: {"origin": [100, 100], "size": [48, 31.8], "parts": {ref: [x, y, rot]}} (x, y local mm, y down)
import json
import sys
import pcbnew

src, table, out = sys.argv[1:4]
T = json.load(open(table))
ox, oy = T['origin']
W, H = T['size']
mode = sys.argv[4] if len(sys.argv) > 4 else 'place'
b = pcbnew.LoadBoard(src)
if mode == 'place':
    missing = []
    for fp in b.GetFootprints():
        ref = fp.GetReference()
        if ref not in T['parts']:
            missing.append(ref)
            continue
        x, y, rot = T['parts'][ref]
        fp.SetOrientationDegrees(rot)
        fp.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(ox + x), pcbnew.FromMM(oy + y)))
    b.Save(src)
    import re                                            # the outline as text: the bindings break on new shapes
    text = open(src).read()
    text = re.sub(r'\n\t\(gr_(rect|line)\b(?:(?!\n\t\().)*?"Edge\.Cuts".*?\n\t\)', '', text, flags=re.S)
    rect = (f'\t(gr_rect (start {ox} {oy}) (end {ox + W} {oy + H}) (stroke (width 0.1) (type solid)) (fill no) '
            f'(layer "Edge.Cuts") (uuid "4a1e5c1e-0000-4000-8000-0000000000{"01" if "driver" in src else "02"}"))')
    i = text.rstrip().rfind(')')
    open(src, 'w').write(text[:i] + rect + '\n' + text[i:])
    print('placed', len(T['parts']), 'missing', missing)
    sys.exit(0)
pads, courts = [], []
for fp in b.GetFootprints():
    ref = fp.GetReference()
    cy = fp.GetCourtyard(pcbnew.F_CrtYd)
    if cy.OutlineCount():
        bb = cy.BBox()
        courts.append([ref, pcbnew.ToMM(bb.GetX()) - ox, pcbnew.ToMM(bb.GetY()) - oy,
                       pcbnew.ToMM(bb.GetRight()) - ox, pcbnew.ToMM(bb.GetBottom()) - oy])
    for p in fp.Pads():
        bb = p.GetBoundingBox()
        q = p.GetPosition()
        circ = p.GetShape(pcbnew.F_Cu) == pcbnew.PAD_SHAPE_CIRCLE
        pads.append(dict(ref=ref, num=p.GetNumber(), net=p.GetNetname(), x=pcbnew.ToMM(q.x) - ox, y=pcbnew.ToMM(q.y) - oy,
                         x0=pcbnew.ToMM(bb.GetX()) - ox, y0=pcbnew.ToMM(bb.GetY()) - oy,
                         x1=pcbnew.ToMM(bb.GetRight()) - ox, y1=pcbnew.ToMM(bb.GetBottom()) - oy,
                         r=pcbnew.ToMM(p.GetSize(pcbnew.F_Cu).x) / 2 if circ else 0))
json.dump(dict(size=[W, H], pads=pads, courts=courts), open(out, 'w'))
print('pads', len(pads))
