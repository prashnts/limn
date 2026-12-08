# A grid router for a one-sided plotted board: F = copper, B = wire links (straight insulated wires between two
# link pads). Each net grows a tree from one pad; each step is a Dijkstra from the tree to the nearest unrouted pad.
# Clearances from distance transforms (0.1 mm grid). A link costs a lot, tapping an existing link of the same net
# (a bus wire) less; a link may land on a part's pad (a pad tap). Tracks start and end in a pad's core (no necks).
#   python3 router.py pads.json routes.json [options.json]        (numpy + scipy; pads.json from place.py dump)
# options: width {net: mm}, default_w, power_w (+nets, GND), order [nets first], skip / only [nets], attempts,
#   margin (over the 0.5 gap), bend (links may bend), buses [{net, taps: [ref.pad, ...]}] (wires laid first),
#   via_ok_under [refs], novia_bodies [refs or 1-letter prefixes: no link pad in their courtyards; absent = all],
#   no_via [[x0, y0, x1, y1]], pre_routes (a routes.json kept), preload [board, net, ox, oy] (a filled zone as copper)
import heapq
import json
import math
import sys
import numpy as np
from scipy import ndimage

RES = 0.1
CLR, MARGIN, EDGE = 0.5, 0.04, 1.0
VIA_R, LINK_W = 1.0, 0.5               # a link pad (via) 2.0 across; a link's "track" on B
VIA_COST, TAP_COST = 320.0, 60.0       # in grid steps (0.1 mm): a new link ~ 26 mm of track, a tap ~ 9 mm
PADTAP_COST, PADTAP_R, PADTAP_MIN = 30.0, 0.6, 1.1   # a link soldered onto a pad (>= 1.1 across)
B_STEP = 3.0
HOLE_GAP = 1.8                         # hole centres apart: 1.0 + 0.4 + 0.4 (2.0 / 0.8 link pads)
B_TURN = 40.0
TURN = 0.4

D = json.load(open(sys.argv[1]))
W, H = D['size']
NX, NY = int(round(W / RES)), int(round(H / RES))
OPT = json.load(open(sys.argv[3])) if len(sys.argv) > 3 else {}
WIDTH = OPT.get('width', {})           # net -> track width
DEFAULT_W = OPT.get('default_w', 0.6)
POWER_W = OPT.get('power_w', 1.0)
NO_VIA = OPT.get('no_via', [])         # [x0, y0, x1, y1] boxes where no link pad may sit
ORDER = OPT.get('order', [])
BEND = bool(OPT.get('bend', False))
MARGIN = float(OPT.get('margin', MARGIN))
SKIP = set(OPT.get('skip', []))
ONLY = set(OPT.get('only', []))           # route these nets only (the rest: pre-routes)

nets = sorted({p['net'] for p in D['pads'] if p['net'] and not p['net'].startswith('unconnected')})
NID = {n: i + 1 for i, n in enumerate(nets)}


def width(net):
    if net in WIDTH:
        return WIDTH[net]
    return POWER_W if net.startswith('+') or net == 'GND' else DEFAULT_W


xs = (np.arange(NX) + 0.5) * RES
ys = (np.arange(NY) + 0.5) * RES
XX, YY = np.meshgrid(xs, ys)
ownF = np.zeros((NY, NX), np.int32)    # copper owner (net id), -1 = an unconnected pad (an obstacle to all)
ownB = np.zeros((NY, NX), np.int32)
padcells = []                          # per pad: a boolean mask
padcore = []
CORE_IN = float(OPT.get('core_in', 0.2))


def paint(own, mask, nid):
    own[mask & (own == 0)] = nid


for p in D['pads']:
    nid = NID.get(p['net'], -1)
    if p['r']:
        m = (XX - p['x']) ** 2 + (YY - p['y']) ** 2 <= p['r'] ** 2
    else:
        m = (XX >= p['x0']) & (XX <= p['x1']) & (YY >= p['y0']) & (YY <= p['y1'])
    if not m.any():                    # a tiny pad: at least its centre cell
        m = np.zeros_like(ownF, bool)
        m[min(NY - 1, int(p['y'] / RES)), min(NX - 1, int(p['x'] / RES))] = True
    ownF[m] = nid
    padcells.append(m)
    # the pad's core: its bbox less the rounded corners, where a track may start or end (no neck, no corner miss)
    e = min(CORE_IN, (p['x1'] - p['x0']) / 2 - RES, (p['y1'] - p['y0']) / 2 - RES) if not p['r'] else 0
    c = m if p['r'] else (XX >= p['x0'] + e) & (XX <= p['x1'] - e) & (YY >= p['y0'] + e) & (YY <= p['y1'] - e)
    c = c.copy()
    c[min(NY - 1, int(p['y'] / RES)), min(NX - 1, int(p['x'] / RES))] = True
    padcore.append(c & m if (c & m).any() else c)

RIM = np.logical_or.reduce([m & ~c for m, c in zip(padcells, padcore)])
padtap = np.zeros((NY, NX), np.int32)  # pad centre cells a link may land on (net id)
for p in D['pads']:
    big = min(p['x1'] - p['x0'], p['y1'] - p['y0']) >= PADTAP_MIN and p['ref'][0] in 'RCDJ'
    src = p['net'] == 'GND' and p['ref'][0] == 'Q'           # a transistor's GND pad: a bus wire's tap
    if p['net'] in NID and (big or src):
        padtap[min(NY - 1, int(p['y'] / RES)), min(NX - 1, int(p['x'] / RES))] = NID[p['net']]
if OPT.get('preload'):                 # a filled zone's polygons (from KiCad) as the net's copper
    import re
    from PIL import Image, ImageDraw
    bpath, pnet, pox, poy = OPT['preload']
    bt = open(bpath).read()
    img = Image.new('L', (NX, NY), 0)
    dr = ImageDraw.Draw(img)
    for zone in re.findall(r'\(zone\b.*?\n\t\)', bt, re.S):
        if f'(net_name "{pnet}")' not in zone:
            continue
        for poly in re.findall(r'\(filled_polygon\s*\(layer "F\.Cu"\)\s*\(pts(.*?)\)\s*\)', zone, re.S):
            pts = [((float(a) - pox) / RES - 0.5, (float(b) - poy) / RES - 0.5) for a, b in re.findall(r'\(xy ([-\d.]+) ([-\d.]+)\)', poly)]
            if len(pts) > 2:
                dr.polygon(pts, fill=1)
    zm = np.array(img, bool)
    ownF[zm & (ownF == 0)] = NID[pnet]
    print('preloaded', int(zm.sum()), 'cells of', pnet)
edge = np.minimum.reduce([XX, W - XX, YY, H - YY])
novia = np.zeros((NY, NX), bool)
for x0, y0, x1, y1 in NO_VIA:
    novia |= (XX >= x0) & (XX <= x1) & (YY >= y0) & (YY <= y1)
BODIES = OPT.get('novia_bodies')        # None: no link pad in any courtyard; else only these refs / ref prefixes'
for ref, x0, y0, x1, y1 in D['courts']:
    body = BODIES is None or any(ref == b or (len(b) == 1 and ref.startswith(b)) for b in BODIES)
    if body and ref not in OPT.get('via_ok_under', []):
        novia |= (XX >= x0 - 0.2) & (XX <= x1 + 0.2) & (YY >= y0 - 0.2) & (YY <= y1 + 0.2)

tracks, vias = [], []                  # tracks: (layer, net, w, [(x, y), ...]); vias: (net, x, y)


def disk(own, x, y, r, nid):
    m = (XX - x) ** 2 + (YY - y) ** 2 <= r ** 2
    paint(own, m, nid)


def seg_mask(a, b, r):
    (x1, y1), (x2, y2) = a, b
    dx, dy = x2 - x1, y2 - y1
    L2 = dx * dx + dy * dy
    if L2 == 0:
        return (XX - x1) ** 2 + (YY - y1) ** 2 <= r * r
    t = np.clip(((XX - x1) * dx + (YY - y1) * dy) / L2, 0, 1)
    return (XX - (x1 + t * dx)) ** 2 + (YY - (y1 + t * dy)) ** 2 <= r * r


def free_dist(own, nid):
    '''Distance (mm) from each cell to the nearest copper that isn't this net's.'''
    other = (own != 0) & (own != nid)
    if not other.any():
        return np.full(own.shape, 1e9)
    return ndimage.distance_transform_edt(~other) * RES


DIRS = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]


def route(net, tree_cells, target_mask):
    '''Dijkstra from the tree (layer, y, x) to any cell of target_mask on F. Returns the node path or None.'''
    nid = NID[net]
    hw = width(net) / 2
    dF = free_dist(ownF, nid)
    dB = free_dist(ownB, nid)
    okF = (dF > CLR + MARGIN + hw) & (edge > EDGE + hw)
    okF |= (ownF == nid)                                  # inside own copper (pads, tracks)
    okF &= ownF != -1
    okB = (dB > CLR + MARGIN + LINK_W / 2) & (edge > EDGE + LINK_W / 2)
    okB |= ownB == nid
    okV = (dF > CLR + MARGIN + VIA_R) & (dB > CLR + MARGIN + VIA_R) & (edge > EDGE + VIA_R) & ~novia
    tapB = ownB == nid
    okV |= tapB & (dF > CLR + MARGIN + VIA_R) & ~novia
    okP = (padtap == nid) & (dB > CLR + MARGIN + PADTAP_R) & (dF > CLR + MARGIN + PADTAP_R)
    # holes: a new one >= HOLE_GAP from every other (KiCad hole to hole 1.0 + the drills); an existing one of the
    # net may be used again at its centre
    if vias:
        vc = np.zeros((NY, NX), bool)
        same = np.zeros((NY, NX), bool)
        for vn, vx, vy, _ in vias:
            iy, ix = min(NY - 1, int(vy / RES)), min(NX - 1, int(vx / RES))
            vc[iy, ix] = True
            if vn == net:
                same[iy, ix] = True
        near = ndimage.distance_transform_edt(~vc) * RES < HOLE_GAP
        okV = (okV & ~near) | same
        okP = (okP & ~near) | (same & (padtap == nid))
    okB |= okP
    INF = float('inf')
    dist = {}
    prev = {}
    pq = []
    for node in tree_cells:
        if node[0] == 1:
            for k in range(8):
                n2 = (1, node[1], node[2], k)
                dist[n2] = 0.0
                heapq.heappush(pq, (0.0, n2, k))
        else:
            dist[node] = 0.0
            heapq.heappush(pq, (0.0, node, -1))
    while pq:
        d, node, ldir = heapq.heappop(pq)
        if d > dist.get(node, INF):
            continue
        L, y, x = node[:3]
        if L == 0 and target_mask[y, x]:
            path = [node]
            while node in prev:
                node = prev[node]
                path.append(node)
            return [n[:3] for n in path[::-1]]
        ok = okF if L == 0 else okB
        base = 1.0 if L == 0 else B_STEP
        for k, (dx, dy) in enumerate(DIRS):
            if L == 1 and k != node[3] and not BEND:          # a link runs straight (8 directions)
                continue
            nx_, ny_ = x + dx, y + dy
            if not (0 <= nx_ < NX and 0 <= ny_ < NY) or not ok[ny_, nx_]:
                continue
            step = base * (1.414 if dx and dy else 1.0)
            if L == 1:
                if tapB[y, x] != tapB[ny_, nx_]:
                    continue
                if tapB[ny_, nx_]:
                    step = 0.05
            turn = 0.0 if ldir in (-1, k) else (TURN if L == 0 else B_TURN)
            nd = d + step + turn
            nn = (L, ny_, nx_) if L == 0 else (1, ny_, nx_, k)
            if nd < dist.get(nn, INF):
                dist[nn] = nd
                prev[nn] = node
                heapq.heappush(pq, (nd, nn, k))
        if okV[y, x] or okP[y, x]:                         # a link pad here (or a pad tap): change layer
            cost = PADTAP_COST if okP[y, x] else TAP_COST if tapB[y, x] else VIA_COST
            for nn in ([(1, y, x, k) for k in range(8)] if L == 0 else [(0, y, x)]):
                nd = d + cost
                if nd < dist.get(nn, INF):
                    dist[nn] = nd
                    prev[nn] = node
                    heapq.heappush(pq, (nd, nn, nn[3] if L == 0 else -1))
    return None


def simplify(pts):
    out = [pts[0]]
    for i in range(1, len(pts) - 1):
        (x0, y0), (x1, y1), (x2, y2) = out[-1], pts[i], pts[i + 1]
        if (x1 - x0) * (y2 - y1) - (y1 - y0) * (x2 - x1) != 0:
            out.append(pts[i])
    out.append(pts[-1])
    return out


def _proj(p, a, b):
    (x, y), (x1, y1), (x2, y2) = p, a, b
    dx, dy = x2 - x1, y2 - y1
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / L2))
    return (x1 + t * dx, y1 + t * dy)


def commit(net, path, target_center):
    nid = NID[net]
    hw = width(net) / 2
    runs, cur = [], [path[0]]
    for a, b in zip(path, path[1:]):
        if a[0] != b[0]:
            runs.append(cur)
            cur = [b]
        else:
            cur.append(b)
    runs.append(cur)
    # a short copper hop between two links (two holes too close): one bent wire instead, no holes at the bend
    hops = {i for i in range(1, len(runs) - 1) if runs[i][0][0] == 0 and runs[i - 1][0][0] == 1 and runs[i + 1][0][0] == 1
            and len(runs[i]) * RES < HOLE_GAP}
    busB = ownB == nid
    for i in hops:
        (_, ya, xa), (_, yb, xb) = runs[i - 1][-1], runs[i + 1][0]
        a, b = ((xa + 0.5) * RES, (ya + 0.5) * RES), ((xb + 0.5) * RES, (yb + 0.5) * RES)
        if a != b:
            tracks.append(('B', net, LINK_W, [a, b]))
            paint(ownB, seg_mask(a, b, LINK_W / 2), nid)
    for i, run in enumerate(runs):
        L = run[0][0]
        if i in hops:
            continue
        if L == 1 and all(busB[y, x] for _, y, x in run):
            continue                                        # along an existing bus wire: nothing new
        g = [(x, y) for _, y, x in run]
        g = simplify(g) if (L == 0 or BEND) else [g[0], g[-1]]   # a link: straight, or with its few bends
        pts = [((x + 0.5) * RES, (y + 0.5) * RES) for x, y in g]
        if L == 0 and i == len(runs) - 1 and target_center:
            pts.append(target_center)                       # finish on the pad's centre
        if L == 0 and i == 0:                               # starting inside a track of the net: start on its centre line
            best = None
            for lay, n2, w2, tp in tracks:
                if lay != 'F' or n2 != net:
                    continue
                for a, b in zip(tp, tp[1:]):
                    q = _proj(pts[0], a, b)
                    dd = math.dist(q, pts[0])
                    if dd < w2 / 2 + 0.05 and (best is None or dd < best[0]):
                        best = (dd, q)
            if best and best[0] > 0.01:
                pts.insert(0, best[1])
        if len(pts) >= 2 and pts[0] != pts[-1]:
            tracks.append(('F' if L == 0 else 'B', net, width(net) if L == 0 else LINK_W, pts))
            for a, b in zip(pts, pts[1:]):
                paint(ownF if L == 0 else ownB, seg_mask(a, b, hw if L == 0 else LINK_W / 2), nid)
    bend_at = set()
    for i in hops:                                          # the hop's two layer changes make no hole
        bend_at.add(runs[i - 1][-1])
        bend_at.add(runs[i][-1])
    for a, b in zip(path, path[1:]):
        if a[0] != b[0]:
            if a in bend_at:
                continue
            x, y = (a[2] + 0.5) * RES, (a[1] + 0.5) * RES
            small = padtap[a[1], a[2]] == nid
            vias.append((net, x, y, PADTAP_R if small else VIA_R))
            if not small:
                disk(ownF, x, y, VIA_R, nid)
            disk(ownB, x, y, PADTAP_R if small else VIA_R, nid)


def cells_of(mask, L=0):
    ys_, xs_ = np.nonzero(mask)
    return [(L, int(y), int(x)) for y, x in zip(ys_, xs_)]


pads_by_net = {}
for i, p in enumerate(D['pads']):
    if p['net'] in NID:
        pads_by_net.setdefault(p['net'], []).append(i)

order = [n for n in ORDER if n in pads_by_net] + sorted(
    (n for n in pads_by_net if n not in ORDER),
    key=lambda n: (n == 'GND', len(pads_by_net[n]),
                   max(D['pads'][i]['x'] for i in pads_by_net[n]) - min(D['pads'][i]['x'] for i in pads_by_net[n]) +
                   max(D['pads'][i]['y'] for i in pads_by_net[n]) - min(D['pads'][i]['y'] for i in pads_by_net[n])))

PRE = OPT.get('buses', [])
padxy = {f"{p['ref']}.{p['num']}": (p['x'], p['y']) for p in D['pads']}


def place_buses():
    for b in PRE:
        net, nid = b['net'], NID[b['net']]
        pts = [padxy[k] for k in b['taps']]
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            tracks.append(('B', net, LINK_W, [(x1, y1), (x2, y2)]))
            paint(ownB, seg_mask((x1, y1), (x2, y2), LINK_W / 2), nid)
        for (x, y) in pts:
            vias.append((net, x, y, PADTAP_R))
            disk(ownB, x, y, PADTAP_R, nid)


PREROUTES = json.load(open(OPT['pre_routes'])) if OPT.get('pre_routes') else None


def load_preroutes():
    if not PREROUTES:
        return
    for layer, net, w, pts in PREROUTES['tracks']:
        tracks.append((layer, net, w, pts))
        for a, b in zip(pts, pts[1:]):
            paint(ownF if layer == 'F' else ownB, seg_mask(a, b, (w if layer == 'F' else LINK_W) / 2), NID[net])
    for net, x, y, r in PREROUTES['vias']:
        vias.append((net, x, y, r))
        if r >= VIA_R:
            disk(ownF, x, y, VIA_R, NID[net])
        disk(ownB, x, y, r, NID[net])


def route_all(order):
    global tracks, vias
    tracks, vias = [], []
    load_preroutes()
    place_buses()
    fails = []
    for net in order:
        if net in SKIP or len(pads_by_net[net]) < 2 or (ONLY and net not in ONLY):
            continue
        idx = pads_by_net[net]
        nid = NID[net]
        bussed = {k for b in PRE if b['net'] == net for k in b['taps']}
        first = [i for i in idx if f"{D['pads'][i]['ref']}.{D['pads'][i]['num']}" in bussed]
        if not first:                                      # start from the biggest copper of the net (a pour)
            lab, nlab = ndimage.label(ownF == nid, structure=np.ones((3, 3)))
            sizes = ndimage.sum(np.ones_like(lab), lab, index=range(1, nlab + 1)) if nlab else []
            best_i, best_s = idx[0], -1
            for i in idx:
                ls = np.unique(lab[padcells[i] & (lab > 0)])
                s = max((sizes[l - 1] for l in ls), default=0)
                if s > best_s:
                    best_i, best_s = i, s
            first = [best_i]
        done = list(first)
        left = [i for i in idx if i not in done]
        while left:
            lab, nlab = ndimage.label(ownF == nid, structure=np.ones((3, 3)))
            keep = set()
            for i in done:
                keep |= set(np.unique(lab[padcells[i] & (lab > 0)]).tolist())
            tree = np.isin(lab, list(keep)) if keep else np.zeros((NY, NX), bool)
            tree &= ~RIM
            for i in done:
                tree |= padcore[i]
            # pads already joined to the tree by copper (a pour): done without routing
            joined = [i for i in left if (tree & padcells[i]).any()]
            for i in joined:
                left.remove(i)
                done.append(i)
            if not left:
                break
            target = np.logical_or.reduce([padcore[i] for i in left])
            tree &= ~target
            treeB = ownB == nid
            path = route(net, cells_of(tree, 0) + cells_of(treeB, 1), target)
            if path is None:
                fails.append((net, [f"{D['pads'][i]['ref']}.{D['pads'][i]['num']}" for i in left]))
                break
            L, y, x = path[-1]
            hit = next(i for i in left if padcore[i][y, x])
            p = D['pads'][hit]
            commit(net, path, (p['x'], p['y']))
            left.remove(hit)
            done.append(hit)
    return fails


SNAP = (ownF.copy(), ownB.copy())
best = None
for attempt in range(int(OPT.get('attempts', 4))):
    ownF[:], ownB[:] = SNAP[0], SNAP[1]
    fails = route_all(order)
    nfail = sum(len(f[1]) for f in fails)
    nlink = sum(1 for tr in tracks if tr[0] == 'B')
    print(f'attempt {attempt}: unrouted pads {nfail}, links {nlink}, {fails}', flush=True)
    if best is None or (nfail, nlink) < best[0]:
        best = ((nfail, nlink), list(tracks), list(vias), list(fails))
    if not fails:
        break
    failed = [n for n, _ in fails]
    order = failed + [n for n in order if n not in failed]
(_, tracks, vias, fails) = best

json.dump(dict(tracks=tracks, vias=vias, fails=fails), open(sys.argv[2], 'w'))
links = sum(1 for t in tracks if t[0] == 'B')
print(f'tracks {sum(1 for t in tracks if t[0] == "F")}, links {links}, link pads {len(vias)}, fails {fails}')
