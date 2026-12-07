# How well test rects came out: the slit (side-lit toolcam pictures, rake.py) against the rounded rect it
# was meant to be. Along the intended outline every 0.25 mm, the darkest high-passed pixel within +-2 mm on
# its normal = where the cut is: + outward. Per side and corner, and an overlay (green: meant, red: cut).
#   uv run python notebooks/sheet-20261129/quality.py RUN tests2.json
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw
from shapely.geometry import box

PPM, W, H, R, SEARCH = 16.0, 8.0, 5.0, 1.5, 2.0


def outline(step=0.25):
    '''The meant rounded rect around 0, 0 (bed mm): points, outward normals, where each is (side / corner).'''
    g = box(-W / 2 + R, -H / 2 + R, W / 2 - R, H / 2 - R).buffer(R, quad_segs=32)
    ring = g.exterior
    n = int(ring.length / step)
    pts = np.array([ring.interpolate(i * step).coords[0] for i in range(n)])
    tang = np.roll(pts, -1, 0) - np.roll(pts, 1, 0)
    norm = np.c_[tang[:, 1], -tang[:, 0]]
    norm /= np.linalg.norm(norm, axis=1, keepdims=True)
    norm *= np.sign((norm * pts).sum(1, keepdims=True))     # outward
    ax, ay = np.abs(pts[:, 0]), np.abs(pts[:, 1])
    where = np.where((ax <= W / 2 - R) & (pts[:, 1] > 0), 'top', np.where((ax <= W / 2 - R) & (pts[:, 1] < 0), 'bottom',
            np.where((ay <= H / 2 - R) & (pts[:, 0] > 0), 'right', np.where((ay <= H / 2 - R) & (pts[:, 0] < 0), 'left',
                     'corner'))))
    return pts, norm, where


def slit(run, tag):
    ims = [np.asarray(Image.open(run / f'rake-{tag}-{n}.png').convert('L'), np.float32) for n in 'WNES']
    hp = np.mean([im - cv2.GaussianBlur(im, (0, 0), 5) for im in ims], 0)
    return cv2.GaussianBlur(hp, (0, 0), 1.0), ims[0]


def main():
    run, which = Path(sys.argv[1]), sys.argv[2]
    pts, norm, where = outline()
    report = []
    for t in json.loads((run / which).read_text()):
        tag = 'at-%.1f-%.1f' % tuple(t['bed'])
        img, look = slit(run, tag)
        h, w = img.shape
        to_px = lambda p: np.c_[w / 2 - 0.5 + p[:, 0] * PPM, h / 2 - 0.5 - p[:, 1] * PPM]     # bed-true: +Y up
        offs = np.arange(-SEARCH, SEARCH + 1e-9, 1 / PPM)
        found = []
        for p, nrm in zip(pts, norm):
            line = to_px(p + offs[:, None] * nrm)
            v = cv2.remap(img, line[:, 0:1].astype(np.float32), line[:, 1:2].astype(np.float32), cv2.INTER_LINEAR).ravel()
            k = int(np.argmin(v))
            found.append((offs[k], v[k]))
        d = np.array([f[0] for f in found])
        depth = np.array([f[1] for f in found])
        seen = depth < np.percentile(depth, 75) * 0 + depth.mean() - 0.5 * depth.std()     # a clear shadow there
        per = {k: (round(float(np.median(d[(where == k) & seen])), 2) if ((where == k) & seen).any() else None)
               for k in ('top', 'bottom', 'left', 'right', 'corner')}
        cut = pts + d[:, None] * norm
        width = np.ptp(cut[seen][:, 0]) if seen.any() else None
        height = np.ptp(cut[seen][:, 1]) if seen.any() else None
        rep = dict(name=t['name'], seen=f'{seen.mean():.0%}', mean=round(float(np.mean(np.abs(d[seen]))), 2),
                   worst=round(float(np.max(np.abs(d[seen]))), 2), sides=per,
                   size=[round(float(width), 2), round(float(height), 2)])
        report.append(rep)
        print(json.dumps(rep))
        over = Image.fromarray(look.astype(np.uint8)).convert('RGB').resize((w * 2, h * 2))
        dr = ImageDraw.Draw(over)
        dr.line([tuple(q * 2) for q in to_px(np.vstack([pts, pts[:1]]))], fill=(0, 200, 0), width=2)
        for q, s in zip(to_px(cut), seen):
            if s:
                dr.ellipse([q[0] * 2 - 2, q[1] * 2 - 2, q[0] * 2 + 2, q[1] * 2 + 2], fill=(230, 30, 30))
        dr.text((8, 8), t['name'], fill=(0, 0, 0))
        over.save(run / f'quality-{tag}.png')
    (run / f'quality-{Path(which).stem}.json').write_text(json.dumps(report, indent=1))


if __name__ == '__main__':
    main()
