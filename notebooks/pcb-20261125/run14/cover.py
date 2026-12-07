# Coverage check: the sliced paths (bed mm) drawn as 0.37 lines over the boards' copper, placed as the job places them
import pickle, json, sys, cv2, numpy as np
R = 50                                  # px / mm
X0, Y0, X1, Y1 = 44.0, 26.0, 105.0, 115.0
W, H = int((X1 - X0) * R), int((Y1 - Y0) * R)
job = json.load(open('pd/job.json'))
place = {o['id']: o['placement'] for o in job['objects']}

def bed_raster(png, oid, wmm, hmm):
    im = cv2.imread(png)
    b, g, r = [im[..., i].astype(int) for i in range(3)]
    copper = ((r > 150) & (g < 110)).astype(np.uint8)
    hole = ((r > 200) & (g > 200) & (b > 200)).astype(np.uint8)
    p = place[oid]; h_, w_ = im.shape[:2]; s = w_ / wmm
    import math
    c, sn = math.cos(math.radians(p['rotate'])), math.sin(math.radians(p['rotate']))
    # image px (u, v) -> object (u/s, hmm - v/s) -> bed -> grid px ((X - X0) R, (Y - Y0) R), grid y = Y up the rows
    A = np.array([[c / s, sn / s, p['x'] - sn * hmm], [sn / s, -c / s, p['y'] + c * hmm]])
    A[0] = A[0]; G = np.array([[R, 0, -X0 * R], [0, R, -Y0 * R]])
    M = G[:, :2] @ A[:, :2], G[:, :2] @ A[:, 2] + G[:, 2]
    M = np.hstack([M[0], M[1][:, None]])
    return (cv2.warpAffine(copper, M, (W, H), flags=cv2.INTER_NEAREST),
            cv2.warpAffine(hole, M, (W, H), flags=cv2.INTER_NEAREST))

cam_c, cam_h = bed_raster('cam50.png', 'camera_board-2', 76.6826, 30.5562)
pan_c, pan_h = bed_raster('pan50.png', 'etch_panel', 25.4762, 84.2010)
copper = (cam_c | pan_c).astype(bool)
steps = pickle.load(open('steps.pkl', 'rb'))
width = float(sys.argv[1]) if len(sys.argv) > 1 else 0.37
inks = {}
for st in steps:
    m = np.zeros((H, W), np.uint8)
    for path in st['paths']:
        pts = np.array([[(x - X0) * R, (y - Y0) * R] for x, y, *_ in path], np.int32)
        if len(pts) == 1:
            cv2.circle(m, tuple(pts[0]), int(width * R / 2), 1, -1)
        cv2.polylines(m, [pts], False, 1, max(1, int(round(width * R))), cv2.LINE_8)
        if len(pts) > 1:
            for q in (pts[0], pts[-1]): cv2.circle(m, tuple(q), int(width * R / 2), 1, -1)
    inks[st['tool']] = m.astype(bool)
allink = np.zeros((H, W), bool)
for k, m in inks.items():
    allink |= m
    print(f'{k:12s} covers {100 * (m & copper).sum() / copper.sum():5.1f} % of the copper, '
          f'{(m & ~copper).sum() / R / R:6.1f} mm2 outside it')
miss = copper & ~allink
print(f'all passes: copper {copper.sum() / R / R:.0f} mm2, bare {miss.sum() / R / R:.2f} mm2 ({100 * miss.sum() / copper.sum():.2f} %)')
n, lab, st_, cen = cv2.connectedComponentsWithStats(miss.astype(np.uint8))
big = [(st_[i, 4] / R / R, cen[i]) for i in range(1, n) if st_[i, 4] / R / R > 0.02]
print(f'  bare spots > 0.02 mm2: {len(big)}', sorted([(round(a, 3), (round(c[0] / R + X0, 1), round(c[1] / R + Y0, 1))) for a, c in big], reverse=True)[:12])
# bridges: ink outside copper joining two copper islands (nets as drawn); holes count as outside
nc, clab = cv2.connectedComponents(copper.astype(np.uint8))
n2, lab2 = cv2.connectedComponents((copper | allink).astype(np.uint8))
pairs = {}
for comp in range(1, n2):
    ids = np.unique(clab[(lab2 == comp) & copper])
    if len(ids) > 1:
        ys, xs = np.nonzero((lab2 == comp) & ~copper & allink)
        pairs[comp] = (len(ids), (round(xs.mean() / R + X0, 1), round(ys.mean() / R + Y0, 1)) if len(xs) else None)
print(f'copper islands {nc - 1}, merged by ink: {len(pairs)}', list(pairs.values())[:15])
hole = (cam_h | pan_h).astype(bool)
print(f'ink in drill holes: {(allink & hole).sum() / R / R:.3f} mm2')
np.save('cover_maps.npy', np.stack([copper, allink, miss]))
