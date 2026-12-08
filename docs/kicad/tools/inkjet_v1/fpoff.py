# Pad offsets (rot 0, relative to the footprint position) and nets of every footprint on a board: JSON for planning.
import json, sys, pcbnew
b = pcbnew.LoadBoard(sys.argv[1])
out = {}
for fp in b.GetFootprints():
    fp.SetOrientationDegrees(0)
    p0 = fp.GetPosition()
    cy = fp.GetCourtyard(pcbnew.F_CrtYd).BBox()
    out[fp.GetReference()] = dict(
        pads=[(p.GetNumber(), p.GetNetname(), round(pcbnew.ToMM(p.GetPosition().x - p0.x), 3), round(pcbnew.ToMM(p.GetPosition().y - p0.y), 3),
               round(pcbnew.ToMM(p.GetSize(pcbnew.F_Cu).x), 2), round(pcbnew.ToMM(p.GetSize(pcbnew.F_Cu).y), 2)) for p in fp.Pads()],
        court=[round(pcbnew.ToMM(v), 3) for v in (cy.GetX() - p0.x, cy.GetY() - p0.y, cy.GetRight() - p0.x, cy.GetBottom() - p0.y)])
json.dump(out, open(sys.argv[2], 'w'), indent=0)
