# Run #2 (2026-11-23): the camera board on the half clad, live, Staedtler perm in T1 (holder 42).
#   ladder: on the scrap board: widths per press x feed, and the second pass over a line (photo it)
#   board:  prime on the scrap, pass A (rings, press_a), pass B (half-pitch spirals, press_b), same order
# The sheet model starts from find_clad's touches (same pen, no mesh). Every probe descends <= ~1.8
# (approach 0.4; first_from 1.8): a longer probe trips in the air (known).
#
# uv run python notebooks/pcb-20261123/run.py ladder [--dry]
# uv run python notebooks/pcb-20261123/run.py board --width 0.37 [--press-a 0.07 --press-b 0.04 --feed 800] [--dry]
import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE)]
import board                                    # noqa: E402
from plot import live as lv                     # noqa: E402
from plot.job import Placement                  # noqa: E402

OUT = HERE / 'live'
BOARD = (84.0, 30.0)        # outline, board mm (copper 1.1..83.1 x 1.09..29.4)
SCRAP = (78.0, 67.0)        # middle of the scrap board (overhead cam: X ~63..93, Y ~20..114): set from its photo
# clad-top touches of the edge runs before ('ends' keeps only its own lines): Y62 the last of each stair
EXTRA = [[22.0, 62.0, 0.7534], [24.0, 62.0, 0.6486], [26.0, 62.0, 0.7097], [28.0, 62.0, 0.6823], [23.0, 112.0, 1.1283]]
BASE = {'tool': 'T1', 'call': 'T1', 'holder': 42, 'tip': 0.3, 'drop': 0.8, 'pump': None, 'pumps': 5,
        'pump_every': None, 'swap': None, 'name': 'Staedtler Permanent', 'kind': 'pen', 'z': 0.0, 'base': 'T1',
        'aliases': [], 'pen': 'std-perm', 'color': '#1e7b45', 'chosen': True}


def settings(**kw):
    # descents stay short (a probe descending > ~1.3 mm trips in the air, 2026-11-23): approach 0.4, the
    # length touch from 0.8; touches on ground the model doesn't know are checked by a second
    return lv.Settings(hop=1.6, travel_clear=2.5, approach=0.4, first_from=1.8, length_from=0.8, spacing=15.0,
                       skip_near=4.0, verify_unknown=True, prime=True, feed=800, **kw)


def seed():
    '''find_clad's touches on the clad (and the paper's), as a sheet: the model knows the surface.'''
    f = json.loads((HERE / 'clad-found.json').read_text())
    pts = []
    for lines in f['edges'].values():     # the clad's top only: paper points would pull its edges down
        for ln in lines:
            low = ln['seen'][0][1]
            for v, z in ln['seen']:
                x, y = (ln['at'], v) if ln['axis'] == 'x' else (v, ln['at'])
                if z > low + 0.3:
                    pts.append([x, y, z])
    pts += [list(p) for p in f.get('scrap', [])]
    pts += EXTRA
    for ln in f.get('tape', []):
        for v, z in ln['seen']:
            pts.append([ln['at'], v, z])
    return f, {'prior': '', 'pts': pts}


def placement(f):
    '''The board turned 90 (its x along machine Y), centred across the clad and between the tapes.'''
    x0, x1 = f['x']
    y0, y1 = f.get('room', f['y'])
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    # rotate 90: (u, v) -> (-v + px, u + py); board centre (42, 15) -> (cx, cy)
    p = Placement(x=cx + BOARD[1] / 2, y=cy - BOARD[0] / 2, rotate=90.0)
    room = (y1 - y0 - BOARD[0]) / 2
    return p, {'clad_x': f['x'], 'room_y': [y0, y1], 'margin_x': round((x1 - x0 - BOARD[1]) / 2, 2),
               'margin_y': round(room, 2), 'centre': [round(cx, 3), round(cy, 3)]}


def step(paths, press, feed, **kw):
    return {**BASE, 'press': press, 'feed': feed, 'paths': [np.asarray(p, float)[:, :2].round(4).tolist() for p in paths], **kw}


def ladder():
    '''Lines along Y, 10 mm, 1.5 apart: press 0.04 / 0.07 / 0.12 at F800, the same at F1500; then two
    lines at 0.07 F800 drawn over again, one at 0.04, one at 0.15 (what a second pass leaves).'''
    x, y = SCRAP
    out, k = [], 0
    for feed in (800, 1500):
        for press in (0.04, 0.07, 0.12):
            xx = x - 6 + 1.5 * k
            out.append(step([[(xx, y - 5), (xx, y + 5)]], press, feed))
            k += 1
    for press2 in (0.04, 0.15):
        xx = x - 6 + 1.5 * k
        out.append(step([[(xx, y - 5), (xx, y + 5)]], 0.07, 800))
        out.append(step([[(xx, y - 5), (xx, y + 5)]], press2, 800))
        k += 1
    return out


def prime(n=6):
    '''A zigzag on the scrap, just off the ladder: ink down to the nib before the board.'''
    x, y = SCRAP[0] + 8, SCRAP[1] - 5
    pts = [(x + (i % 2) * 3, y + i * 0.8) for i in range(n * 2)]
    return [pts]


def board_steps(a):
    f, _ = seed()
    pl, info = placement(f)
    cu, _ = board.copper(spread=0.05)
    w, pitch = a.width, a.pitch or round(0.6 * a.width, 3)
    A = [p for x in board.pass_a(cu, w, pitch) for p in x]
    B = [p for x in board.pass_b(cu, w, pitch) for p in x]
    m = lambda ps: board.to_machine(ps, pl)
    info.update(width=w, pitch=pitch, strokes_a=len(A), strokes_b=len(B), placement=pl.model_dump())
    allp = np.vstack(m(A))
    info['ink_bounds'] = [round(float(v), 2) for v in (*allp.min(0), *allp.max(0))]
    return [step(m(A), a.press_a, a.feed), step(m(B), a.press_b, a.feed)], info


def edge_steps(a):
    '''Pass C: the edges again, the copper as drawn (no spread), rings a ~0.30 line's half in.'''
    f, _ = seed()
    pl, info = placement(f)
    cu, _ = board.copper(spread=0.0)
    H = [p for x in board.pass_hatch(board.copper(spread=0.05)[0], 0.37, 0.2, a.angle) for p in x]
    C = [p for x in board.pass_c(cu, a.width_c) for p in x]
    info.update(width_c=a.width_c, strokes_h=len(H), strokes_c=len(C), angle=a.angle)
    return [step(board.to_machine(H, pl), a.press_h, a.feed_c), step(board.to_machine(C, pl), a.press_c, a.feed_c)], info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('what', choices=['ladder', 'board', 'edges'])
    ap.add_argument('--moon', default='https://limn.nb.malow.im')
    ap.add_argument('--dry', action='store_true')
    ap.add_argument('--width', type=float, default=0.37)
    ap.add_argument('--pitch', type=float, default=0.2)
    ap.add_argument('--press-a', type=float, default=0.07)
    ap.add_argument('--press-b', type=float, default=0.04)
    ap.add_argument('--feed', type=float, default=800)
    ap.add_argument('--width-c', type=float, default=0.30)
    ap.add_argument('--press-c', type=float, default=0.09)
    ap.add_argument('--press-h', type=float, default=0.07)
    ap.add_argument('--angle', type=float, default=45.0)
    ap.add_argument('--feed-c', type=float, default=600)
    a = ap.parse_args()
    if a.what == 'ladder':
        steps, info = ladder(), {'scrap': SCRAP}
    elif a.what == 'edges':
        steps, info = edge_steps(a)
    else:
        steps, info = board_steps(a)
    print(json.dumps(info))
    for s_ in steps:
        print(f"press {s_['press']} feed {s_['feed']}: {len(s_['paths'])} strokes")
    if a.dry:
        return
    OUT.mkdir(exist_ok=True)
    _, sheet = seed()
    if not (OUT / 'sheet.json').exists():
        (OUT / 'sheet.json').write_text(json.dumps(sheet) + '\n')
    m = lv.Moonraker(a.moon)

    def progress(live):
        print(f'\r{live.done}/{live.total} strokes, {live.touches} touches', end='', flush=True)
    live, log = lv.plot_job(m, steps, settings(), OUT, new=False, progress=progress)
    print(f'\n{live.touches} touches, lengths {live.lengths}, log {log}')


if __name__ == '__main__':
    main()
