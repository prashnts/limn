# Limn cam - stitching a scan's tiles into one picture
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# Every tile knows where the camera was sent (meta.json), and the camera's
# `fov` and `turn`. Stood upright (image x along +X, its y down along -Y), the
# tiles would join where they were sent, but the carriage lands a little off
# (the belts, the Z play, the tether). So each pair of neighbours is compared
# where they overlap (phase correlation): how far the second sits from where it
# should, against the first. A least squares over every pair puts each tile
# where they agree (the first stays), pairs that disagree too much or match too
# weakly left out. Then they are drawn at the resolution asked for, each seam
# a cross-fade over the overlap.
#
# A calibrated scan (the tool camera: its tiles undistorted onto true mm, placed
# by its lens and offset to ~0.05 mm) is not registered: its places are better
# than what overlaps of plain paper would say. Its tiles are blended (blend()):
# every pixel the weighted mean of the tiles that saw it, each weighted by how
# far in from its edge it is (the lens and the light best in the middle) and
# down when it is much brighter than the darkest of them: a glint (the LEDs
# mirrored in a glossy sticker) sits at the same place in every tile, so on the
# bed it moves from tile to tile and the others out-vote it. Overlap 50 %: each
# spot is seen ~4 times.
import json
import math

import numpy as np
from PIL import Image

from .image import load

REGISTER_PPM = 25.0         # px/mm the overlaps are compared at: quick, and good to ~0.05mm
MAX_OFF = 1.5               # mm: a pair further off than this doesn't count
MIN_PEAK = 0.04             # a weaker match doesn't count
MAX_MP = 90                 # megapixels a stitch may take: the Pi's memory


def _axes(fov, turn):
    '''The shot's mm along X and Y once upright: swapped for an odd quarter turn
    (by the nearest one: a camera 0.8 degree askew is still upside down, not sideways).'''
    return tuple(fov[::-1]) if round(turn / 90) % 2 else tuple(fov)


def upright(im, turn):
    '''The tile turned so its x runs along +X (PIL turns counter-clockwise): quarter
    turns exactly, what is left over (the camera mounted a little askew, eg. -179.2)
    about the middle, the size kept.'''
    k = round(turn / 90) % 4
    if k:
        im = im.transpose([None, Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_180, Image.Transpose.ROTATE_270][k])
    rest = turn - round(turn / 90) * 90
    if abs(rest) > 0.05:
        im = im.rotate(rest, resample=Image.BICUBIC, expand=False)
    return im


def flat_field(images, size=(96, 54)):
    '''How the light falls off across a shot (vignetting), from many shots of
    different things: their median, smoothed, 1 at its brightest -> (h, w, 3), or None.'''
    if len(images) < 4:
        return None
    small = np.stack([np.asarray(im.convert('RGB').resize(size, Image.BILINEAR), np.float32) for im in images])
    med = np.median(small, axis=0)
    from .image import box_blur
    med = np.stack([box_blur(med[..., c], 6) for c in range(3)], axis=-1)
    return med / max(med.max(), 1e-3)


def flatten(im, flat):
    '''The shot divided by the light's fall-off.'''
    if flat is None:
        return im
    f = np.asarray(Image.fromarray((flat * 255).astype(np.uint8)).resize(im.size, Image.BILINEAR), np.float32) / 255
    a = np.asarray(im.convert('RGB'), np.float32) / np.maximum(f, 0.2)
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def _corr(a, b):
    '''b's content moved from a's -> (dx, dy, peak): pixels, and how clear the match is.'''
    win = np.outer(np.hanning(a.shape[0]), np.hanning(a.shape[1]))
    fa, fb = np.fft.fft2((a - a.mean()) * win), np.fft.fft2((b - b.mean()) * win)
    x = fb * np.conj(fa)
    r = np.fft.ifft2(x / (np.abs(x) + 1e-9)).real
    iy, ix = np.unravel_index(np.argmax(r), r.shape)
    h, w = r.shape

    def sub(c, m, n):
        if not 0 < c < n - 1:
            return 0.0
        d = m[c - 1] - 2 * m[c] + m[c + 1]
        return 0.5 * (m[c - 1] - m[c + 1]) / d if d else 0.0
    dx, dy = ix + sub(ix, r[iy, :], w), iy + sub(iy, r[:, ix], h)
    return (dx - w if dx > w / 2 else dx), (dy - h if dy > h / 2 else dy), float(r[iy, ix])


def _neighbours(tiles):
    at = {(t['row'], t['col']): i for i, t in enumerate(tiles) if 'row' in t}
    for (r, c), i in at.items():
        for nb in ((r, c + 1), (r + 1, c)):
            if nb in at:
                yield i, at[nb]


def register(tiles, load_image, fov, turn, ppm=REGISTER_PPM, scales=None, deglint=None):
    '''Where each tile really is -> ([(x, y) mm], [pair]). tiles: meta.json's,
    load_image(file) -> PIL image. pair: {a, b, off (mm), peak, used}. scales: each
    tile drawn that many times its fov (a calibrated scan's heights: tile_scales()). deglint: mm, bright
    spots smaller than this taken out first (a grey opening): glints sit at the same place in every tile,
    and where two tiles' glints land on one spot they would match each other.'''
    fx, fy = _axes(fov, turn)
    k = scales if scales is not None else [1.0] * len(tiles)
    imgs = {}

    def gray(i):
        if i not in imgs:
            size = (max(8, round(fx * k[i] * ppm)), max(8, round(fy * k[i] * ppm)))
            g = load(upright(load_image(tiles[i]['file']), turn).resize(size))
            if deglint:
                import cv2
                n = 2 * int(deglint * ppm / 2) + 1
                g = cv2.morphologyEx(g.astype(np.float32), cv2.MORPH_OPEN, np.ones((n, n), np.uint8))
            imgs[i] = g
        return imgs[i]

    pairs, eqs = [], []
    for a, b in _neighbours(tiles):
        ta, tb = tiles[a], tiles[b]
        # The overlap, mm, where they were sent
        x0 = max(ta['x'] - fx * k[a] / 2, tb['x'] - fx * k[b] / 2)
        x1 = min(ta['x'] + fx * k[a] / 2, tb['x'] + fx * k[b] / 2)
        y0 = max(ta['y'] - fy * k[a] / 2, tb['y'] - fy * k[b] / 2)
        y1 = min(ta['y'] + fy * k[a] / 2, tb['y'] + fy * k[b] / 2)
        if x1 - x0 < 1 or y1 - y0 < 1:
            continue

        def crop(i, img):
            t = tiles[i]
            u0, u1 = (x0 - (t['x'] - fx * k[i] / 2)) * ppm, (x1 - (t['x'] - fx * k[i] / 2)) * ppm
            v0, v1 = ((t['y'] + fy * k[i] / 2) - y1) * ppm, ((t['y'] + fy * k[i] / 2) - y0) * ppm
            return img[int(round(v0)):int(round(v1)), int(round(u0)):int(round(u1))]
        ca, cb = crop(a, gray(a)), crop(b, gray(b))
        h, w = min(ca.shape[0], cb.shape[0]), min(ca.shape[1], cb.shape[1])
        if h < 8 or w < 8:
            continue
        dx, dy, peak = _corr(ca[:h, :w], cb[:h, :w])
        off = (-dx / ppm, dy / ppm)         # b's content moved (dx, dy): b was (-dx, +dy)/ppm off, x, y
        used = peak >= MIN_PEAK and math.hypot(*off) <= MAX_OFF
        pairs.append({'a': a, 'b': b, 'off': [round(off[0], 3), round(off[1], 3)], 'peak': round(peak, 3), 'used': used})
        if used:
            eqs.append((a, b, off, peak))
    n = len(tiles)
    err = np.zeros((n, 2))
    if eqs:
        # e_b - e_a = off, weighted by the match; e_0 = 0
        A = np.zeros((len(eqs) + 1, n))
        B = np.zeros((len(eqs) + 1, 2))
        for k, (a, b, off, peak) in enumerate(eqs):
            A[k, a], A[k, b] = -peak, peak
            B[k] = np.array(off) * peak
        A[-1, 0] = 1.0
        err = np.linalg.lstsq(A, B, rcond=None)[0]
        # Tiles no pair reached keep where they were sent
        seen = {0} | {a for a, *_ in eqs} | {b for _, b, *_ in eqs}
        for i in range(n):
            if i not in seen:
                err[i] = 0
    return [(t['x'] + float(e[0]), t['y'] + float(e[1])) for t, e in zip(tiles, err)], pairs


def _feather(w, h, ramps):
    '''An L mask, 255 inside, falling to 0 over `ramps` px at each edge (left, top, right, bottom).'''
    m = np.ones((h, w), np.float32)
    left, top, right, bottom = ramps
    if left:
        m[:, :left] *= np.linspace(0, 1, left, endpoint=False)[None, :]
    if right:
        m[:, w - right:] *= np.linspace(1, 0, right, endpoint=False)[None, :]
    if top:
        m[:top, :] *= np.linspace(0, 1, top, endpoint=False)[:, None]
    if bottom:
        m[h - bottom:, :] *= np.linspace(1, 0, bottom, endpoint=False)[:, None]
    return Image.fromarray((m * 255).astype(np.uint8), 'L')


def size_at(tiles, fov, turn, ppm, positions=None):
    fx, fy = _axes(fov, turn)
    pos = positions or [(t['x'], t['y']) for t in tiles]
    xs, ys = [p[0] for p in pos], [p[1] for p in pos]
    return (int(round((max(xs) - min(xs) + fx) * ppm)), int(round((max(ys) - min(ys) + fy) * ppm)))


def compose(tiles, load_image, fov, turn, ppm, positions=None, max_mp=MAX_MP, flat=None):
    '''The tiles as one picture at `ppm` px/mm, where `positions` put them (default:
    where they were sent), each seam faded over its overlap -> (image, (x0, y0, x1, y1) mm).'''
    fx, fy = _axes(fov, turn)
    pos = positions or [(t['x'], t['y']) for t in tiles]
    W, H = size_at(tiles, fov, turn, ppm, pos)
    if W * H > max_mp * 1e6:
        full = W * H / 1e6
        raise ValueError(f'{full:.0f} megapixels at {ppm:g} px/mm, more than {max_mp}: '
                         f'try {ppm * math.sqrt(max_mp / full):.0f} px/mm or less')
    x0 = min(p[0] for p in pos) - fx / 2
    y1 = max(p[1] for p in pos) + fy / 2
    canvas = Image.new('RGB', (W, H), 'black')
    tw, th = max(1, int(round(fx * ppm))), max(1, int(round(fy * ppm)))
    placed = []                             # mm boxes already drawn
    for t, (x, y) in zip(tiles, pos):
        box = (x - fx / 2, y - fy / 2, x + fx / 2, y + fy / 2)
        # Fade in over whatever of the neighbours is already there, on each side
        ramps = [0, 0, 0, 0]                 # left (-X), top (+Y), right (+X), bottom (-Y), px
        for b in placed:
            ox = min(box[2], b[2]) - max(box[0], b[0])
            oy = min(box[3], b[3]) - max(box[1], b[1])
            if ox <= 0 or oy <= 0:
                continue
            if b[0] < box[0] and ox < fx * 0.9:
                ramps[0] = max(ramps[0], int(ox * ppm))
            if b[2] > box[2] and ox < fx * 0.9:
                ramps[2] = max(ramps[2], int(ox * ppm))
            if b[3] > box[3] and oy < fy * 0.9:
                ramps[1] = max(ramps[1], int(oy * ppm))
            if b[1] < box[1] and oy < fy * 0.9:
                ramps[3] = max(ramps[3], int(oy * ppm))
        im = upright(flatten(load_image(t['file']).convert('RGB'), flat), turn).resize((tw, th), Image.LANCZOS)
        left = int(round((box[0] - x0) * ppm))
        top = int(round((y1 - box[3]) * ppm))
        canvas.paste(im, (left, top), _feather(tw, th, ramps))
        placed.append(box)
    return canvas, (x0, y1 - H / ppm, x0 + W / ppm, y1)


GLINT = 0.06                # blend(): a sample this much brighter (0..1) than the darkest there weighs 1/e
BLEND_MP = 30               # megapixels blend() takes at most (its sums: ~20 bytes a pixel), else compose()
DEGLINT = 1.2               # mm: calibrated scans' overlaps compared without bright spots this small (glints)
SMOOTH = 2.0                # tile_scales(): neighbours' scales kept alike this strongly (the paper bends slowly)


def tile_scales(tiles, pairs, smooth=SMOOTH):
    '''Each tile's scale from its overlaps (register() at scale 1): a calibrated tile is true mm only on the
    plane its lens was measured on; paper higher shows bigger (lens ~12 mm up: 1 mm ~ 9 %), so neighbours
    then disagree by a share of their step. off_ab = step_ab (s_a + s_b) / 2, neighbours' s alike, s -> 0
    where nothing was matched (blank paper) -> [k = 1 / (1 + s)]: draw each tile k x its fov.'''
    n = len(tiles)
    c = np.array([[t['x'], t['y']] for t in tiles], float)
    rows, rhs = [], []
    for p in pairs:
        if not p['used']:
            continue
        a, b = p['a'], p['b']
        step = c[b] - c[a]
        for ax in (0, 1):
            if abs(step[ax]) > 1e-6:
                r = np.zeros(n)
                r[a] = r[b] = step[ax] / 2 * p['peak']
                rows.append(r)
                rhs.append(p['off'][ax] * p['peak'])
    if not rows:
        return [1.0] * n
    rows, rhs = np.array(rows), np.array(rhs)
    w = max(np.abs(rows).max(), 1e-6) * smooth
    smooth_rows = []
    for a, b in _neighbours(tiles):
        r = np.zeros(n)
        r[a], r[b] = w, -w
        smooth_rows.append(r)
    fixed = np.vstack(smooth_rows + [np.eye(n) * w * 1e-3]) if smooth_rows else np.eye(n) * w * 1e-3
    keep = np.ones(len(rows), bool)
    for _ in range(3):                          # pairs far off the rest (two tiles' glints matched): out
        A = np.vstack([rows[keep], fixed])
        B = np.concatenate([rhs[keep], np.zeros(len(fixed))])
        s = np.linalg.lstsq(A, B, rcond=None)[0]
        res = np.abs(rows @ s - rhs)
        new = res <= max(3 * np.median(res[keep]), 0.05 * np.abs(rows).max())
        if (new == keep).all() or new.sum() < 2:
            break
        keep = new
    return [float(1 / (1 + v)) for v in np.clip(s, -0.3, 0.3)]      # off = step (1 / k - 1)


def blend(tiles, load_image, fov, ppm, positions=None, glint=GLINT, flat=None, scales=None):
    '''Upright tiles (turn 0) on one canvas at `ppm`, each drawn `scales` x its fov: per pixel the mean of
    every tile there, weighted by the distance in from the tile's edge, and down for a glint (much brighter
    than the darkest there: glints of several tiles can land on one spot, a mean would keep them; the tiles
    first at their scales, else the darkest doubles every line). Black tile pixels (past the lens' fit) count as unseen.
    -> (image, (x0, y0, x1, y1) mm).'''
    fx, fy = fov
    pos = positions or [(t['x'], t['y']) for t in tiles]
    k = scales if scales is not None else [1.0] * len(tiles)
    x0 = min(p[0] - fx * kk / 2 for p, kk in zip(pos, k))
    x1 = max(p[0] + fx * kk / 2 for p, kk in zip(pos, k))
    y0 = min(p[1] - fy * kk / 2 for p, kk in zip(pos, k))
    y1 = max(p[1] + fy * kk / 2 for p, kk in zip(pos, k))
    W, H = int(round((x1 - x0) * ppm)), int(round((y1 - y0) * ppm))
    if W * H > BLEND_MP * 1e6:
        raise ValueError('too big to blend')

    def placed():
        for t, (x, y), kk in zip(tiles, pos, k):
            tw, th = max(1, int(round(fx * kk * ppm))), max(1, int(round(fy * kk * ppm)))
            im = load_image(t['file']).convert('RGB')
            seen = np.asarray(im.resize((tw, th)), np.float32).max(-1) > 5     # past the lens' fit: black
            a = np.asarray(flatten(im, flat).resize((tw, th), Image.LANCZOS), np.float32) / 255
            yy, xx = np.mgrid[0:th, 0:tw].astype(np.float32)
            edge = np.clip(np.minimum(np.minimum(xx + 0.5, tw - 0.5 - xx) / (tw / 2),
                                      np.minimum(yy + 0.5, th - 0.5 - yy) / (th / 2)), 0.02, 1.0) * seen
            left, top = int(round((x - fx * kk / 2 - x0) * ppm)), int(round((y1 - (y + fy * kk / 2)) * ppm))
            sl = (slice(max(top, 0), min(top + th, H)), slice(max(left, 0), min(left + tw, W)))
            ts = (slice(sl[0].start - top, sl[0].stop - top), slice(sl[1].start - left, sl[1].stop - left))
            yield sl, a[ts], a[ts].mean(-1), edge[ts]
    darkest = np.full((H, W), np.inf, np.float32)
    for sl, _, lum, e in placed():
        darkest[sl] = np.where(e > 0, np.minimum(darkest[sl], lum), darkest[sl])
    acc, wsum = np.zeros((H, W, 3), np.float32), np.zeros((H, W), np.float32)
    for sl, a, lum, e in placed():
        w = e * np.exp(-np.maximum(lum - darkest[sl], 0) / glint)
        acc[sl] += a * w[..., None]
        wsum[sl] += w
    out = acc / np.maximum(wsum, 1e-6)[..., None]
    img = Image.fromarray((np.clip(out, 0, 1) * 255).astype(np.uint8))
    return img, (x0, y0, x1, y1)


def info(store, sid, ppm=None):
    '''Where the scan's tiles really are (registered, kept in stitch.json) and, with
    `ppm`, how big a stitch would be -> {used, of, moved_max, extent, width, height, mp}.'''
    d = store.dir(sid)
    meta = store.meta(sid)
    tiles = meta.get('tiles') or []
    if not tiles:
        raise KeyError('no tiles yet')
    fov, turn = meta['fov'], meta.get('turn', 0.0)
    got = _registered(d, tiles, fov, turn, calibrated=bool(meta.get('calibrated')))
    out = {k: got[k] for k in ('used', 'of', 'moved_max') if k in got}
    out.update({k: got[k] for k in ('scale', 'residual_mm') if k in got})
    out['extent'] = _extent(got, fov, turn)
    out['native_ppm'] = round(max(Image.open(d / tiles[0]['file']).size) / max(fov), 1)
    if ppm:
        x0, y0, x1, y1 = out['extent']
        w, h = int(round((x1 - x0) * ppm)), int(round((y1 - y0) * ppm))
        out.update(width=w, height=h, mp=round(w * h / 1e6, 1), px_per_mm=ppm, too_big=w * h > MAX_MP * 1e6)
    return out


def _extent(got, fov, turn):
    fx, fy = _axes(fov, turn)
    k = got.get('scales') or [1.0] * len(got['positions'])
    pos = got['positions']
    return [min(p[0] - fx * s / 2 for p, s in zip(pos, k)), min(p[1] - fy * s / 2 for p, s in zip(pos, k)),
            max(p[0] + fx * s / 2 for p, s in zip(pos, k)), max(p[1] + fy * s / 2 for p, s in zip(pos, k))]


def _registered(d, tiles, fov, turn, refine=True, calibrated=False):
    '''Where the tiles are (stitch.json, kept): registered by their overlaps, or for a calibrated scan
    (the tool camera) where they were sent, each at its scale (tile_scales()), the overlaps' disagreement
    left at that reported (residual_mm: the median pair's).'''
    info_path = d / 'stitch.json'
    if info_path.exists() and info_path.stat().st_mtime >= (d / 'meta.json').stat().st_mtime:
        got = json.loads(info_path.read_text())
        if not calibrated or 'scales' in got or len(tiles) < 2:     # from before the scales: again
            return got
    load_image = lambda f: Image.open(d / f)
    sent = [(t['x'], t['y']) for t in tiles]
    got = {'positions': sent, 'pairs': [], 'used': 0, 'of': 0, 'moved_max': 0.0}
    if calibrated and len(tiles) > 1:
        _, pairs = register(tiles, load_image, fov, turn, deglint=DEGLINT)
        scales = tile_scales(tiles, pairs)
        _, after = register(tiles, load_image, fov, turn, scales=scales, deglint=DEGLINT)
        used = [p for p in after if p['used']]
        got.update(scales=scales, pairs=after, used=len(used), of=len(after), scale=[min(scales), max(scales)],
                   residual_mm=round(float(np.median([math.hypot(*p['off']) for p in used])) if used else 0.0, 3))
    elif refine and len(tiles) > 1:
        positions, pairs = register(tiles, load_image, fov, turn)
        used = [p for p in pairs if p['used']]
        got.update(positions=positions, pairs=pairs, used=len(used), of=len(pairs),
                   moved_max=round(max((math.hypot(px - t['x'], py - t['y']) for t, (px, py) in zip(tiles, positions)),
                                       default=0.0), 3))
    info_path.write_text(json.dumps(got))
    return got


def stitch(store, sid, ppm, refine=True):
    '''The scan `sid` stitched at `ppm` px/mm, kept in its folder -> (path, info).'''
    d = store.dir(sid)
    meta = store.meta(sid)
    tiles = meta.get('tiles') or []
    if not tiles:
        raise KeyError('no tiles yet')
    out = d / f'stitch-{ppm:g}.jpg'
    load_image = lambda f: Image.open(d / f)
    fov, turn = meta['fov'], meta.get('turn', 0.0)
    calibrated = bool(meta.get('calibrated')) and abs(turn) < 1e-6
    info = _registered(d, tiles, fov, turn, refine, calibrated)
    fresh = lambda p: p.exists() and p.stat().st_mtime >= (d / 'stitch.json').stat().st_mtime
    if not fresh(out):
        flat = flat_field([load_image(t['file']) for t in tiles[:40]])
        if calibrated:
            x0, y0, x1, y1 = _extent(info, fov, turn)
            at = min(ppm, math.sqrt(BLEND_MP * 1e6 / max((x1 - x0) * (y1 - y0), 1e-6)))   # too big: coarser
            img, _ = blend(tiles, load_image, fov, at, info['positions'], flat=flat, scales=info.get('scales'))
        else:
            img, _ = compose(tiles, load_image, fov, turn, ppm, info['positions'], flat=flat)
        img.save(out, quality=92)
    w, h = Image.open(out).size
    keys = ('used', 'of', 'moved_max', 'scale', 'residual_mm')
    return out, {**{k: info[k] for k in keys if k in info}, 'width': w, 'height': h, 'px_per_mm': ppm}
