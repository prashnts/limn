# PCB run #3 (2026-11-24): the camera board again on run 2's clad (not moved, wiped with acetone).
# Run 2: the Staedtler lifts its own ink where it turns or slows (B's spirals), long straight strokes
# stay full. Here:
#   P  prime on the scrap (run 1's etched board, X ~63..93): straight lines + a small coupon (dashes
#      vs scanlines) for a photo; no PRIME_PEN (its band is on the paper)
#   F  fill: straight lines along the board's x (machine Y), each its own stroke: lift at both ends,
#      never a turn on the copper
#   C  edges last: the rings, split at sharp corners (lift, not turn)
# Placement: run 2's, 2.5 mm to -Y (the board's x=0 end; its x=84 end's trace ran onto the tape).
#
# uv run python notebooks/pcb-20261124/run3.py [--dry] [--only P,F,C]
import argparse
import json
import math
import socket
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlparse

import numpy as np
import shapely

HERE = Path(__file__).parent
RUN2 = HERE.parent / 'pcb-20261123'
sys.path[:0] = [str(HERE.parents[1]), str(RUN2)]
import board                                    # noqa: E402
import run as run2                              # noqa: E402
from plot import geometry                       # noqa: E402
from plot import live as lv                     # noqa: E402

OUT = HERE / 'live'
SHIFT_Y = -2.5
PRIME = (74.0, 60.0)        # the scrap's low corner of the prime area (X 74..86, Y 60..74)


def placement():
    f, _ = run2.seed()
    pl, info = run2.placement(f)
    pl = pl.model_copy(update={'y': pl.y + SHIFT_Y})
    info.update(shift_y=SHIFT_Y, placement=pl.model_dump())
    return pl, info


def prime_paths():
    '''Purge: 8 lines 12 mm along Y, 0.5 apart, each its own stroke. Coupon (6 x 6 each, for a
    photo): (a) dashes 3.5 mm along Y with 0.3 gaps, brick offset; (b) scanlines along Y, lift at each end.'''
    x, y = PRIME
    out = [[(x + 0.5 * i, y), (x + 0.5 * i, y + 12)] for i in range(8)]
    ax, pitch, d = x + 6, 0.22, 3.5
    for k in range(int(6 / pitch)):          # (a) Y y..y+6
        t = -(k % 2) * d / 2
        while t < 6:
            a, b = max(t, 0), min(t + d - 0.3, 6)
            if b - a > 0.8:
                out.append([(ax + k * pitch, y + a), (ax + k * pitch, y + b)])
            t += d
    for k in range(int(6 / pitch)):          # (b) Y y+7..y+13
        ln = [(ax + k * pitch, y + 7), (ax + k * pitch, y + 13)]
        out.append(ln if k % 2 == 0 else ln[::-1])
    return out


def fill(cu, w, pitch, min_len=0.6):
    '''Per piece: hatch along the board's x inside w/2, each line its own stroke, boustrophedon.'''
    out = []
    for piece in sorted(shapely.get_parts(cu), key=lambda q: (-q.centroid.y, q.centroid.x)):
        inner = geometry.inset(piece, w / 2)
        if piece.area < 1e-3 or inner.is_empty:
            continue
        lines = [np.asarray(p, float) for p in geometry.hatch(inner, pitch, 0.0)]
        lines = [p for p in lines if np.hypot(*(p[-1] - p[0])) >= min_len]
        lines.sort(key=lambda p: (round(p[:, 1].mean() / pitch), p[:, 0].min()))
        for i, p in enumerate(lines):
            p = p[np.argsort(p[:, 0])]
            out.append(p if i % 2 == 0 else p[::-1])
    return out


def split_corners(p, max_turn=60.0, cap=60.0):
    '''A path cut where it turns more than max_turn degrees at a vertex: each piece drawn alone.'''
    p = np.asarray(p, float)
    if len(p) < 3:
        return [p]
    v = np.diff(p, axis=0)
    keep = np.hypot(*v.T) > 1e-6
    p = np.vstack([p[:1], p[1:][keep]])
    if len(p) < 3:
        return [p]
    v = np.diff(p, axis=0)
    ang = np.degrees(np.abs(np.arctan2(v[:-1, 0] * v[1:, 1] - v[:-1, 1] * v[1:, 0], (v[:-1] * v[1:]).sum(1))))
    cuts = [i + 1 for i in np.nonzero(ang > max_turn)[0]]
    closed = np.allclose(p[0], p[-1])
    if closed and cuts:                       # start the ring at a corner: no piece across the seam
        k = cuts[0]
        p = np.vstack([p[k:-1], p[:k + 1]])
        cuts = [c - k + (len(p) - 1 if c < k else 0) for c in cuts[1:]]
    out, a = [], 0
    for k in cuts + [len(p) - 1]:
        if k > a:
            out += _cap(p[a:k + 1], cap)
        a = k
    return out


def _cap(p, cap):
    '''A piece longer than cap in pieces of at most cap (a long stroke starves the nib, run 1).'''
    s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])
    n = int(math.ceil(s[-1] / cap))
    if n <= 1:
        return [p]
    cut = np.linspace(0, s[-1], n + 1)
    out = []
    for a, b in zip(cut[:-1], cut[1:]):
        inner = (s > a) & (s < b)
        q = np.vstack([[np.interp(a, s, p[:, 0]), np.interp(a, s, p[:, 1])], p[inner],
                       [np.interp(b, s, p[:, 0]), np.interp(b, s, p[:, 1])]])
        out.append(q)
    return out


def edges(cu, w):
    return [q for x in board.pass_c(cu, w) for p in x for q in split_corners(p)]


def net_retry(live, tries=5):
    '''Network blips (2026-11-24: DNS gone for a moment at stroke 726): the request never reached
    Moonraker, so it goes again once the name resolves; anything else stops the plot.'''
    left = [tries]

    def on_error(lv_, e):
        r = getattr(e, 'reason', e)
        if not isinstance(e, URLError) or not isinstance(r, (socket.gaierror, ConnectionRefusedError)) or not left[0]:
            return None
        left[0] -= 1
        for _ in range(60):
            try:
                socket.getaddrinfo(urlparse(lv_.p.url).hostname, 443)
                break
            except OSError:
                time.sleep(2)
        print(f'\nnetwork: {e}, again ({left[0]} left)', flush=True)
        return 'retry'
    live.on_error = on_error


def length(ps):
    return sum(float(np.hypot(*np.diff(p, axis=0).T).sum()) for p in ps)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--moon', default='https://limn.nb.malow.im')
    ap.add_argument('--dry', action='store_true')
    ap.add_argument('--resume', action='store_true', help="on from sheet.json's done")
    ap.add_argument('--only', default='P,F,C')
    ap.add_argument('--width', type=float, default=0.37)
    ap.add_argument('--pitch', type=float, default=0.22)
    ap.add_argument('--press-f', type=float, default=0.07)
    ap.add_argument('--feed-f', type=float, default=800)
    ap.add_argument('--width-c', type=float, default=0.30)
    ap.add_argument('--press-c', type=float, default=0.09)
    ap.add_argument('--feed-c', type=float, default=600)
    ap.add_argument('--press-p', type=float, default=0.07)
    a = ap.parse_args()
    pl, info = placement()
    m = lambda ps: board.to_machine(ps, pl)
    steps = {}
    steps['P'] = run2.step(prime_paths(), a.press_p, 800)
    steps['F'] = run2.step(m(fill(board.copper(spread=0.05)[0], a.width, a.pitch)), a.press_f, a.feed_f)
    steps['C'] = run2.step(m(edges(board.copper(spread=0.0)[0], a.width_c)), a.press_c, a.feed_c)
    allp = np.vstack(steps['F']['paths'] + steps['C']['paths'])
    info['ink_bounds'] = [round(float(v), 2) for v in (*allp.min(0), *allp.max(0))]
    print(json.dumps(info))
    for k, s_ in steps.items():
        ps = [np.asarray(p) for p in s_['paths']]
        print(f"{k}: press {s_['press']} feed {s_['feed']}: {len(ps)} strokes {length(ps):.0f} mm, "
              f"longest {max(length([p]) for p in ps):.1f}")
    run = [steps[k] for k in a.only.split(',')]
    (HERE / 'steps.json').write_text(json.dumps({'info': info, 'steps': steps}) + '\n')
    if a.dry:
        return
    OUT.mkdir(exist_ok=True)
    if not (OUT / 'sheet.json').exists():     # run 2's touches on this clad: the model knows it
        old = json.loads((RUN2 / 'live' / 'sheet.json').read_text())
        (OUT / 'sheet.json').write_text(json.dumps({'prior': '', 'pts': old['pts']}) + '\n')
    s = run2.settings()
    s.prime = False                           # P primes on the scrap
    mo = lv.Moonraker(a.moon)

    def progress(live):
        print(f'\r{live.done}/{live.total} strokes, {live.touches} touches', end='', flush=True)
    live, log = lv.plot_job(mo, run, s, OUT, new=False, progress=progress, resume=a.resume, setup=net_retry)
    print(f'\n{live.touches} touches, lengths {live.lengths}, log {log}')


if __name__ == '__main__':
    main()
