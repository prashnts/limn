# Write the router's tracks and link pads into the board (text): F.Cu tracks, B.Cu links (with their bends) split at
# every link pad they pass (a bus wire's taps), vias = link pads (2.0 / 0.8) or pad taps (1.2 / 0.5). Removes earlier
# tracks and vias first.
#   python3 apply.py board.kicad_pcb routes.json [ox oy]
import json
import re
import sys
import uuid

src, rt = sys.argv[1], sys.argv[2]
ox, oy = (float(sys.argv[3]), float(sys.argv[4])) if len(sys.argv) > 4 else (100.0, 100.0)
t = open(src).read()
t = re.sub(r'\n\t\((segment|via|arc)\b.*?\n\t\)', '', t, flags=re.S)        # multi-line items
t = re.sub(r'\n\t\((segment|via) [^\n]*\)', '', t)                          # one-line items
num = {name: n for n, name in re.findall(r'\n\t\(net (\d+) "([^"]*)"\)', t)}
R = json.load(open(rt))
f = lambda v: f'{v:.4f}'.rstrip('0').rstrip('.')
out = []
vias = R['vias']
for layer, net, w, pts in R['tracks']:
    if layer == 'B':                                   # split a link (each of its legs) at the link pads of its net
        out_pts = [pts[0]]
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            L2 = (x2 - x1) ** 2 + (y2 - y1) ** 2
            cuts = []
            for vn, vx, vy, *_ in vias:
                if vn != net or L2 == 0:
                    continue
                s = ((vx - x1) * (x2 - x1) + (vy - y1) * (y2 - y1)) / L2
                px, py = x1 + s * (x2 - x1), y1 + s * (y2 - y1)
                if 0.001 < s < 0.999 and (px - vx) ** 2 + (py - vy) ** 2 < 0.05 ** 2:
                    cuts.append(s)
            out_pts += [(x1 + s * (x2 - x1), y1 + s * (y2 - y1)) for s in sorted(cuts)] + [(x2, y2)]
        pts = out_pts
    for (a, b), (c, d) in zip(pts, pts[1:]):
        out.append(f'\t(segment (start {f(a + ox)} {f(b + oy)}) (end {f(c + ox)} {f(d + oy)}) (width {w}) '
                   f'(layer "{"F.Cu" if layer == "F" else "B.Cu"}") (net {num[net]}) (uuid "{uuid.uuid4()}"))')
seen = set()
for net, x, y, r in vias:
    k = (net, round(x, 3), round(y, 3))
    if k in seen:
        continue
    seen.add(k)
    size, drill = (2.0, 0.8) if r >= 1.0 else (1.2, 0.5)       # a pad tap: a small link pad on the pad
    out.append(f'\t(via (at {f(x + ox)} {f(y + oy)}) (size {size}) (drill {drill}) (layers "F.Cu" "B.Cu") (net {num[net]}) '
               f'(uuid "{uuid.uuid4()}"))')
i = t.rstrip().rfind(')')
t = t[:i] + '\n'.join(out) + '\n' + t[i:]
open(src, 'w').write(t)
print('wrote', len(out), 'items')
