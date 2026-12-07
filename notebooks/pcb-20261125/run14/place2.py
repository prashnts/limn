import cv2, numpy as np, sys
im = cv2.imread(sys.argv[1]); g = cv2.GaussianBlur(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), (5, 5), 0).astype(int)
def edge(seq):  # index of the first dark->bright step (dark < 120 just before, bright > 170 after)
    for i in range(8, len(seq) - 8):
        if seq[i - 8:i - 3].max() < 150 and seq[i + 3:i + 8].min() > 170: return i
    return None
T, B, L, R = [], [], [], []
for x in range(450, 1900, 25):
    i = edge(g[200:900, x]); i is not None and T.append((x, 200 + i))
for x in range(1100, 1850, 25):     # bottom: right of the notch, scanning upward
    i = edge(g[2600:3000, x][::-1]); i is not None and B.append((x, 2999 - i))
for y in range(700, 2300, 25):
    i = edge(g[y, 150:800]); i is not None and L.append((150 + i, y))
    i = edge(g[y, 1700:2200][::-1]); i is not None and R.append((2199 - i, y))
def fit(pts):
    pts = np.array(pts, np.float32)
    best = None
    rng = np.random.default_rng(0)
    for _ in range(300):        # ransac: the line most points sit within 3 px of
        a, b = pts[rng.choice(len(pts), 2, replace=False)]
        d = (b - a) / (np.linalg.norm(b - a) + 1e-9); n = np.array([-d[1], d[0]])
        inl = np.abs((pts - a) @ n) < 3
        if best is None or inl.sum() > best.sum(): best = inl
    pts = pts[best]; vx, vy, x0, y0 = cv2.fitLine(pts, cv2.DIST_L2, 0, 0.01, 0.01).ravel()
    p, d = np.array([x0, y0]), np.array([vx, vy]); n = np.array([-vy, vx])
    print(len(pts), 'resid px', np.abs((pts - p) @ n).max().round(1)); return p, d

print({k: len(v) for k, v in dict(T=T, B=B, L=L, R=R).items()})
lines = {k: fit(v) for k, v in dict(T=T, B=B, L=L, R=R).items()}
def cross(a, b):
    (p, d), (q, e) = lines[a], lines[b]; t = np.linalg.solve(np.array([d, -e]).T, q - p); return p + t[0] * d
src = np.array([cross('T', 'L'), cross('T', 'R'), cross('B', 'R'), cross('B', 'L')], np.float32)
dst = np.array([(140.38, -7.88), (-0.62, -7.88), (-0.62, 195.12), (140.38, 195.12)], np.float32)
print('corners', src.round(1).tolist()); H = cv2.getPerspectiveTransform(src, dst); np.save('H.npy', H)
for k, (p, d) in lines.items(): print(k, p.round(1), d.round(4))
