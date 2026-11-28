# Limn cam - scanning a region with a camera tool: focus by height, tiles, a mosaic
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# Positions are where the image's middle is on the bed: the camera's `center`
# (mm from the tool point) is taken off when it moves, so a scan lines up with
# what a pen draws at the same x, y.
#
# The camera tool (plot/tools.py, Camera) works in the machine's own Z: once
# it is picked up, the tag offsets and the mesh are cleared. It moves sideways
# only at its `clear_z` or higher (clear of the bed's raised parts; home is Z8)
# and goes down only over the spot it shoots, never under its `z_min`. It is
# focused by height: at `focus_z` what lies there is sharpest, and one shot
# takes `fov` mm. A region is covered by tiles `overlap` apart, in rows that
# snake back and forth (a tethered camera moves as little as it can), each shot
# still for `settle` s. Every z comes from above: the Z axis has play.
#
# Scans live in a folder each (ScanStore): the tiles, meta.json with where each
# was taken, a mosaic and thumbnails made when asked for. Only the newest `keep`,
# and no more than `max_mb` in all. On the Pi the folders are in RAM (/dev/shm,
# capture_root()): an SD card doesn't like a few hundred shots a scan. They are
# gone after a reboot: upload them (limn_cam/nas.py) to keep them.
import io
import json
import math
import os
import shutil
import threading
import time
from dataclasses import dataclass, asdict
from pathlib import Path

import numpy as np
from PIL import Image

from . import flicker
from .image import load


def sharpness(img, width=480):
    '''How sharp a shot is: the variance of its Laplacian, over the middle 80%,
    at `width` px across (noise matters less, and it's quick).'''
    a = load(img)
    step = max(1, a.shape[1] // width)
    a = a[::step, ::step]
    h, w = a.shape
    a = a[h // 10:h - h // 10, w // 10:w - w // 10]
    lap = 4 * a[1:-1, 1:-1] - a[:-2, 1:-1] - a[2:, 1:-1] - a[1:-1, :-2] - a[1:-1, 2:]
    return float(lap.var() * 1e4)


def shift(a, b, width=640):
    '''How far `b`'s picture has moved from `a`'s, pixels at full size (phase
    correlation, sub-pixel by a parabola) -> (dx, dy). Up to half a frame.'''
    ga, gb = load(a), load(b)
    step = max(1, ga.shape[1] // width)
    ga, gb = ga[::step, ::step], gb[::step, ::step]
    win = np.outer(np.hanning(ga.shape[0]), np.hanning(ga.shape[1]))
    fa, fb = np.fft.fft2((ga - ga.mean()) * win), np.fft.fft2((gb - gb.mean()) * win)
    r = np.fft.ifft2(fb * np.conj(fa) / (np.abs(fb * np.conj(fa)) + 1e-9)).real
    iy, ix = np.unravel_index(np.argmax(r), r.shape)
    h, w = r.shape

    def sub(c, m, n):
        if not 0 < c < n - 1:
            return 0.0
        d = m[c - 1] - 2 * m[c] + m[c + 1]
        return 0.5 * (m[c - 1] - m[c + 1]) / d if d else 0.0
    dx = ix + sub(ix, r[iy, :], w)
    dy = iy + sub(iy, r[:, ix], h)
    dx = dx - w if dx > w / 2 else dx
    dy = dy - h if dy > h / 2 else dy
    return dx * step, dy * step


CAL_STEP = 0.5      # mm: calibrate()'s first moves, small enough for a shot of a few mm
CAL_AGREE = 0.08    # its two measures of px/mm may differ by this much

# A cross for the camera to find (cross_centre), 12 mm square, its middle at (6, 6) (MARK_MID)
MARK_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="12mm" height="12mm" viewBox="0 0 12 12">'
            '<path d="M1 6 H11 M6 1 V11" stroke="#000000" stroke-width="0.4" fill="none"/></svg>')
MARK_MID = (6.0, 6.0)
# The tool camera's offset (toolcam_cal.Offset): a 3 x 3 grid of crosses 6 mm apart, 3 mm across, the same middle
MARK_GRID_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="18mm" height="18mm" viewBox="0 0 18 18">'
                 + ''.join(f'<path d="M{x - 1.5:g} {y:g} H{x + 1.5:g} M{x:g} {y - 1.5:g} V{y + 1.5:g}"/>'
                           for x in (3, 9, 15) for y in (3, 9, 15))
                 .replace('<path ', '<path stroke="#000000" stroke-width="0.25" fill="none" ') + '</svg>')
MARK_GRID_MID = (9.0, 9.0)


def px_to_mm(du, dv, ppm, turn):
    '''An offset in the image (px, its y down) as mm on the bed (X, Y). turn: the
    angle machine +X makes in the image (calibrate()): +Y is +X turned a quarter
    the other way, the image's y running down.'''
    t = math.radians(turn)
    ex, ey = np.array([math.cos(t), math.sin(t)]), np.array([math.sin(t), -math.cos(t)])
    d = np.array([du, dv], float)
    return float(d @ ex / ppm), float(d @ ey / ppm)


def cross_centre(img, band=0.08, turn=0.0):
    '''Where a drawn cross (+) is in a shot -> (u, v) px, None without one: the row and
    the column the most ink lies along (its arms), refined around their peaks. turn: the
    angle machine +X makes in the image (calibrate()): a cross drawn along X and Y is
    straightened first, its arms along the rows and columns.'''
    a = load(img)
    if abs(math.sin(math.radians(2 * turn))) > 1e-3:      # not a multiple of 90: turned
        h, w = a.shape
        bg = float(np.median(a))
        a = np.asarray(Image.fromarray(a.astype(np.float32), 'F').rotate(turn, Image.BILINEAR, fillcolor=bg))
        c = cross_centre_straight(a, band)
        if c is None:
            return None
        du, dv, t = c[0] - w / 2, c[1] - h / 2, math.radians(turn)
        return w / 2 + du * math.cos(t) - dv * math.sin(t), h / 2 + du * math.sin(t) + dv * math.cos(t)
    return cross_centre_straight(a, band)


def cross_centre_straight(a, band=0.08):
    '''cross_centre() of a picture (a 2-D array, 0..1) whose cross is along its rows and columns.'''
    k = max(3, a.shape[1] // 80)
    ink = np.clip(0.5 - a / np.maximum(np.median(a), 1e-3) * 0.5, 0, None)     # darker than the paper
    ink[ink < 0.08] = 0
    rows, cols = ink.sum(axis=1), ink.sum(axis=0)
    if rows.max() <= 0 or cols.max() <= 0:
        return None

    def peak(p):
        p = np.convolve(p, np.ones(k) / k, mode='same')
        i = int(np.argmax(p))
        # The arm's whole width (over half its height above the other arm's floor): its middle, not
        # wherever the top of a wide line happens to peak
        q = p - np.median(p)
        lo, hi = i, i + 1
        while lo > 0 and q[lo - 1] > q[i] / 2:
            lo -= 1
        while hi < len(p) and q[hi] > q[i] / 2:
            hi += 1
        w = q[lo:hi]
        return float((np.arange(lo, hi) * w).sum() / w.sum()), float(p[i] / (p.mean() + 1e-9))
    v, rv = peak(rows)
    u, ru = peak(cols)
    if min(rv, ru) < 2.0:                   # no line stands out: no cross
        return None
    return u, v


def calibrate(size, moved_x, moved_y, step):
    '''One shot's size and turn from the picture's shift for a move of `step` mm
    along X (moved_x, px) and along Y (moved_y). size: the image (w, h) px.
    -> {px_per_mm, fov: (w, h) mm, turn: degrees, mirrored}'''
    sx, sy = np.array(moved_x) / step, np.array(moved_y) / step      # px per mm of move
    ppm = (np.linalg.norm(sx) + np.linalg.norm(sy)) / 2
    # The scene moves the other way: the camera going +X moves it -sx in the image
    turn = math.degrees(math.atan2(-sx[1], -sx[0]))
    # From above, +X right and +Y up the image (image y runs down): the cross is < 0. More: mirrored
    mirrored = bool(np.cross(-sx, -sy) > 0)
    return {'px_per_mm': round(float(ppm), 2), 'fov': (round(size[0] / ppm, 2), round(size[1] / ppm, 2)),
            'turn': round(turn, 1), 'mirrored': mirrored,
            'skew': round(float(abs(np.dot(sx, sy)) / (np.linalg.norm(sx) * np.linalg.norm(sy))), 3)}


def footprint(fov, turn):
    '''mm the shot spans along X and Y, the image turned `turn` degrees (its bounding box).'''
    w, h = fov
    c, s = abs(math.cos(math.radians(turn))), abs(math.sin(math.radians(turn)))
    return w * c + h * s, w * s + h * c


def coverage(fov, turn):
    '''mm along X and Y the shot surely covers: the largest upright rectangle inside the turned shot. Tiles go by
    it (by the bounding box, a square turned 45 degrees left gaps between tiles: seen 2026-10-04 with the
    endoscope). 0 or 180 degrees: the whole shot.'''
    w, h = fov
    c, s = abs(math.cos(math.radians(turn))), abs(math.sin(math.radians(turn)))
    if s < 1e-9 or c < 1e-9:
        return (w, h) if s < 1e-9 else (h, w)
    long_, short = max(w, h), min(w, h)
    if short <= 2 * s * c * long_ or abs(s - c) < 1e-10:
        x = short / 2
        return (x / s, x / c) if w >= h else (x / c, x / s)
    c2 = c * c - s * s
    return (w * c - h * s) / c2, (h * c - w * s) / c2


def tiles(region, fov, overlap=0.2, turn=0.0):
    '''Shot centres covering `region` (x0, y0, x1, y1 mm), `overlap` of a shot shared
    with the next, rows along X that snake -> [(row, col, x, y)].'''
    x0, y0, x1, y1 = region
    fx, fy = coverage(fov, turn)

    def centres(a, b, f):
        span = b - a
        if span <= f:
            return [(a + b) / 2]
        n = math.ceil((span - f) / (f * (1 - overlap))) + 1
        return list(np.linspace(a + f / 2, b - f / 2, n))
    xs, ys = centres(x0, x1, fx), centres(y0, y1, fy)
    out = []
    for r, y in enumerate(ys):
        row = list(enumerate(xs))
        for c, x in (row if r % 2 == 0 else row[::-1]):
            out.append((r, c, round(float(x), 3), round(float(y), 3)))
    return out


@dataclass
class Settings:
    '''The Scan tab's, kept in the workspace (scan.json).'''
    tool: str = ''                                  # the camera tool: T0 ..
    region: tuple[float, float, float, float] | None = None
    z: float | None = None                          # None: the camera's focus_z
    overlap: float = 0.2
    refocus: float = 0.0                            # mm up and down around z at each tile, 0: none
    refocus_step: float = 0.1
    settle: float | None = None                     # None: the camera's
    sweep: tuple[float, float, float] | None = None # the focus sweep: from, to, step; None: clear_z down 2.5
    low: bool = False                               # stay at the shooting z between tiles (flat regions only)
    flicker: str = 'auto'                           # a flickering light's bands: auto (when a shot has them), always, off
    flicker_frames: int = 3                         # frames of a spot, the brightest of them kept (limn_cam/flicker.py)

    def to_dict(self):
        return asdict(self)


def capture_root(data):
    '''Where scans go: LIMN_CAPTURES, else RAM (/dev/shm) where there is one, else
    the workspace `data`.'''
    if os.environ.get('LIMN_CAPTURES'):
        return Path(os.environ['LIMN_CAPTURES'])
    if Path('/dev/shm').is_dir():
        return Path('/dev/shm/limn-captures')
    return Path(data) / 'captures'


class ScanStore:
    def __init__(self, root, keep=30, max_mb=2048):
        self.root = Path(root)
        self.keep = keep
        self.max_mb = max_mb

    @property
    def volatile(self):
        '''In RAM: lost on a reboot.'''
        return str(self.root.resolve()).startswith('/dev/shm')

    def size(self, sid=None):
        root = self.dir(sid) if sid else self.root
        return sum(p.stat().st_size for p in root.rglob('*') if p.is_file()) if root.exists() else 0

    def new(self, meta):
        '''A capture, its id. A look is only for now: the next capture, whatever it is, deletes it.'''
        self.root.mkdir(parents=True, exist_ok=True)
        for d in self.root.iterdir():
            try:
                if self.meta(d.name).get('kind') == 'look':
                    shutil.rmtree(d, ignore_errors=True)
            except (KeyError, ValueError):
                pass
        sid = time.strftime('%Y%m%d-%H%M%S')
        d = self.root / sid
        n = 1
        while d.exists():
            n += 1
            d = self.root / f'{sid}-{n}'
        d.mkdir()
        (d / 'meta.json').write_text(json.dumps({**meta, 'id': d.name, 'tiles': []}, indent=1))
        self.prune()
        return d.name

    def dir(self, sid):
        d = self.root / sid
        if '/' in sid or '..' in sid or not (d / 'meta.json').exists():
            raise KeyError(sid)
        return d

    def meta(self, sid):
        return json.loads((self.dir(sid) / 'meta.json').read_text())

    def add(self, sid, name, jpeg, info):
        d = self.dir(sid)
        (d / name).write_bytes(jpeg)
        meta = self.meta(sid)
        meta['tiles'].append({'file': name, **info})
        (d / 'meta.json').write_text(json.dumps(meta, indent=1))

    def update(self, sid, **fields):
        meta = {**self.meta(sid), **fields}
        (self.dir(sid) / 'meta.json').write_text(json.dumps(meta, indent=1))

    def list(self):
        if not self.root.exists():
            return []
        out = []
        for d in sorted(self.root.iterdir(), reverse=True):
            try:
                m = self.meta(d.name)
            except (KeyError, ValueError):
                continue
            from .nas import up_to_date, uploaded
            up = uploaded(self, d.name)
            out.append({k: m.get(k) for k in ('id', 'kind', 'region', 'z', 'camera', 'started', 'done', 'error')}
                       | {'count': len(m.get('tiles', [])),
                          'uploaded': ('all' if up_to_date(self, d.name) else 'some') if up else None})
        return out

    def delete(self, sid):
        shutil.rmtree(self.dir(sid))

    def prune(self):
        '''Only the newest `keep`, and the oldest go while all of them take more than
        max_mb (the newest stays whatever its size: it may be scanning).'''
        scans = sorted((d for d in self.root.iterdir() if (d / 'meta.json').exists()), reverse=True)
        for d in scans[self.keep:]:
            shutil.rmtree(d, ignore_errors=True)
        scans = scans[:self.keep]
        sizes = [sum(p.stat().st_size for p in d.rglob('*') if p.is_file()) for d in scans]
        while len(scans) > 1 and sum(sizes) > self.max_mb * 1e6:
            shutil.rmtree(scans.pop(), ignore_errors=True)
            sizes.pop()

    def file(self, sid, name):
        p = self.dir(sid) / name
        if '/' in name or '..' in name or not p.exists():
            raise KeyError(name)
        return p

    def thumb(self, sid, name, width=320):
        '''A smaller copy of a shot, kept. name `latest`: the newest shot.'''
        d = self.dir(sid)
        if name == 'latest':
            shots = self.meta(sid).get('tiles') or []
            if not shots:
                raise KeyError('no shot yet')
            name = shots[-1]['file']
        t = d / f'thumb-{width}-{name}'
        if not t.exists():
            im = Image.open(self.file(sid, name))
            im.thumbnail((width, width * 4))
            im.convert('RGB').save(t, quality=85)
        return t

    def mosaic(self, sid, px_per_mm=12.0):
        '''The tiles placed where they were taken, one image (no blending: the later
        tile on top). Made once, kept.'''
        d = self.dir(sid)
        meta = self.meta(sid)
        out = d / f'mosaic-{px_per_mm:g}.jpg'
        if out.exists() and out.stat().st_mtime >= (d / 'meta.json').stat().st_mtime:
            return out
        tiles_ = meta.get('tiles', [])
        if not tiles_:
            raise KeyError('no tiles yet')
        from .stitch import compose             # where they were sent, no registering: quick
        canvas, _ = compose(tiles_, lambda f: Image.open(d / f), meta['fov'], meta.get('turn', 0.0), px_per_mm)
        canvas.save(out, quality=90)
        return out


class Job:
    '''One thing the camera does on the plotter, in the background: `state` says how
    it goes, stop() asks it to stop between shots.'''

    def __init__(self, what, mr, camera, machine, store, settings):
        self.mr = mr
        self.camera = camera            # plot.tools.Camera, from the tags
        self.machine = machine
        self.store = store
        self.s = settings
        self.state = {'what': what, 'done': False, 'error': None, 'i': 0, 'n': 0,
                      'started': time.time(), 'scan': None, 'result': None}
        self._stop = False
        self._thread = None
        self.on_done = None             # called when it ends, however it ends
        self.flicker = None             # the last shot's bands, taken out (shot())
        self.z = None                   # where the camera is, once known
        self.xy = None

    def start(self, fn):
        def run():
            try:
                fn()
            except Exception as e:
                self.state['error'] = str(e)
            finally:
                if self.z is not None and self.z < self.clear():
                    try:                            # never left low over the bed
                        self.mr.gcode(f'G90\nG1 Z{self.clear():.3f} F300\nM400', timeout=60)
                        self.z = self.clear()
                    except Exception:
                        pass
                self.state['done'], self.state['ended'] = True, time.time()
                if self.state['scan']:
                    try:
                        self.store.update(self.state['scan'], done=True, error=self.state['error'])
                    except KeyError:
                        pass
                if self.on_done:
                    try:
                        self.on_done(self)
                    except Exception as e:
                        self.state['error'] = self.state['error'] or str(e)
        self._thread = threading.Thread(target=run, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        self._stop = True

    def _check(self):
        if self._stop:
            raise RuntimeError('stopped')

    # On the plotter
    def carry(self):
        '''The camera on the carriage, in the machine's own Z (no offsets, no mesh),
        at clear_z. A fixed camera (the endoscope) is there already: homed, nothing else.'''
        if self.camera.fixed:
            self.mr.gcode('LAZY_HOME', timeout=300)
            self.z = None               # unknown until it goes down over the paper
            return
        holder = self.camera.holder
        carried = int(self.mr.query(save_variables='variables')['save_variables']['variables']
                      .get('currently_docked_tool', 0) or 0)
        clear = self.clear()
        if carried != holder:
            self.mr.gcode(f'LAZY_HOME\n_CLEAR_OFFSETS HOME=1\n{self.camera.call}\n_CLEAR_OFFSETS\n'
                          f'G90\nG1 Z{clear:.3f} F300\nM400', timeout=600)
        else:
            self.mr.gcode('LAZY_HOME', timeout=300)         # Klipper may have restarted since
            st = self.mr.query(gcode_move='homing_origin', bed_mesh='profile_name')
            if any(abs(v) > 1e-6 for v in st['gcode_move']['homing_origin'][:3]) \
                    or (st.get('bed_mesh') or {}).get('profile_name'):
                self.mr.gcode('_CLEAR_OFFSETS', timeout=300)
            self.mr.gcode(f'G90\nG1 Z{clear:.3f} F300\nM400', timeout=120)
        self.z = clear

    def z_limits(self):
        return self.camera.z_limits(self.machine)

    def clear(self):
        lo, hi = self.z_limits()
        return min(max(self.camera.clear_z, lo), hi)

    def sweep(self):
        '''The focus sweep's z, high to low, within the camera's limits.'''
        lo, hi = self.z_limits()
        a, b, step = self.s.sweep or (self.clear() - 2.5, self.clear(), 0.25)
        a, b = max(min(a, b), lo), min(max(a, b), hi)
        return sorted(np.arange(a, b + step / 2, step), reverse=True)

    def over_paper(self, x, y):
        '''Is the camera's spot over the paper (the machine's draw_area): where a fixed camera may change Z.'''
        x0, y0, x1, y1 = self.machine.draw_area
        cx, cy = self.camera.center
        return x0 <= x - cx <= x1 and y0 <= y - cy <= y1

    def goto(self, x, y, z, lift=True):
        '''There, still. Sideways only at clear_z or higher (or, not `lift`, at the
        height it is at: stepping down in place, or `low` between tiles); down
        onto z from above (the play); then settle. A fixed camera (the endoscope) changes Z only over the
        paper (the user: never outside it), and only when a z is asked for; elsewhere X, Y at the height it is
        (lifted back to clear_z first if it was down).'''
        if self.camera.fixed:
            settle = self.s.settle if self.s.settle is not None else self.camera.settle
            cx, cy = self.camera.center
            down = z is not None and getattr(self.camera, 'moves_z', True) and self.over_paper(x, y)
            there = self.xy is not None and abs(self.xy[0] - x) < 1e-6 and abs(self.xy[1] - y) < 1e-6
            lines = ['G90']
            if self.z is not None and not there and (lift or not down):
                lines.append(f'G1 Z{self.clear():.3f} F300')
                self.z = None
            if not there:
                lines.append(f'G1 X{x - cx:.3f} Y{y - cy:.3f} F4000')
            if down:
                lo, hi = self.z_limits()
                z = min(max(z, lo), hi)
                if self.z is not None and z > self.z:
                    lines.append(f'G1 Z{z + 0.3:.3f} F300')     # up: overshoot, then down onto it (the play)
                lines.append(f'G1 Z{z:.3f} F300')
                self.z = z
            lines += ['M400', f'G4 P{int(settle * 1000)}']
            self.mr.gcode('\n'.join(lines), timeout=120)
            self.xy = (x, y)
            return z if down else None

        lo, hi = self.z_limits()
        z = min(max(z, lo), hi)
        settle = self.s.settle if self.s.settle is not None else self.camera.settle
        lines = ['G90']
        there = self.xy is not None and abs(self.xy[0] - x) < 1e-6 and abs(self.xy[1] - y) < 1e-6
        cx, cy = getattr(self.camera, 'center', (0.0, 0.0))
        if lift and not there:
            lines.append(f'G1 Z{max(self.clear(), z):.3f} F300')
        if not there:
            lines.append(f'G1 X{x - cx:.3f} Y{y - cy:.3f} F4000')      # the tool point: the image's middle is at x, y
        if not lift and self.z is not None and z > self.z:
            lines.append(f'G1 Z{z + 0.3:.3f} F300')             # up: overshoot, then down onto it
        lines += [f'G1 Z{z:.3f} F300', 'M400', f'G4 P{int(settle * 1000)}']
        self.mr.gcode('\n'.join(lines), timeout=120)
        self.z, self.xy = z, (x, y)
        return z

    def shot(self):
        '''A photo where the camera is. With a light that flickers (its bands found in
        the shot, or flicker 'always'), a few frames of it and the brightest of each
        pixel: the bands left out. self.flicker: what was done, for the tile's info.'''
        jpeg = self.mr.snapshot(self.camera.webcam)
        self.flicker = None
        if self.s.flicker == 'off':
            return jpeg
        b = flicker.bands(jpeg)
        if self.s.flicker != 'always' and not flicker.found(b):
            return jpeg
        frames = [jpeg]
        for _ in range(max(1, self.s.flicker_frames) - 1):
            time.sleep(0.12)                        # another frame, its bands elsewhere
            frames.append(self.mr.snapshot(self.camera.webcam))
        jpeg = flicker.merged(frames)
        after = flicker.bands(jpeg)
        self.flicker = {'period': b['period'], 'before': b['ripple'], 'after': after['ripple'], 'frames': len(frames)}
        seen = self.state.get('flicker') or {'shots': 0, 'before': 0.0, 'after': 0.0}
        self.state['flicker'] = {'shots': seen['shots'] + 1, 'period': b['period'], 'frames': len(frames),
                                 'before': max(seen['before'], b['ripple']), 'after': max(seen['after'], after['ripple'])}
        return jpeg

    def best_of(self, x, y, zs, lift=True, count=False):
        '''The sharpest of shots at these z, from the top down -> (z, jpeg, [(z, score)]).
        count: each shot is a step of the job's progress.'''
        curve, best = [], None
        for z in sorted(zs, reverse=True):
            self._check()
            if count:
                self.state['i'] = len(curve)
            z = self.goto(x, y, z, lift=lift and not curve)
            jpeg = self.shot()
            score = sharpness(jpeg)
            curve.append((round(z, 3), round(score, 2)))
            if best is None or score > best[2]:
                best = (z, jpeg, score, self.flicker)
        self.flicker = best[3]
        return best[0], best[1], curve

    # What it does
    def focus(self, x, y):
        '''Sweep z over (x, y), keep the sharpest.'''
        if self.camera.fixed and not self.over_paper(x, y):
            raise RuntimeError(f'{self.camera.name}: focus only over the paper (Z is not moved elsewhere)')
        zs = self.sweep()
        self.state['n'] = len(zs)
        self.carry()
        sid = self.store.new(self._meta('focus', (x, y, x, y)))
        self.state['scan'] = sid
        z, jpeg, curve = self.best_of(x, y, zs, count=True)
        self.state['i'] = len(zs)
        self.store.add(sid, 'best.jpg', jpeg, {'x': x, 'y': y, 'z': z})
        self.store.update(sid, curve=curve, z=z)
        self.state['result'] = {'z': z, 'curve': curve}

    def look(self, x, y, z):
        self.carry()
        sid = self.store.new(self._meta('look', (x, y, x, y), z=z))
        self.state['scan'] = sid
        z = self.goto(x, y, z)
        jpeg = self.shot()
        self.store.add(sid, 'look.jpg', jpeg, {'x': x, 'y': y, 'z': z, 'sharpness': None, 'flicker': self.flicker})

    def corners(self):
        '''A shot centred on each corner of the region: where the region's edges
        lie on what is there (a film frame's edges), to set them by.'''
        x0, y0, x1, y1 = self.s.region
        z = self.s.z if self.s.z is not None or self.camera.fixed else self.camera.focus_z
        spots = [('tl', x0, y1), ('tr', x1, y1), ('br', x1, y0), ('bl', x0, y0)]     # around, the shortest way
        self.state['n'] = len(spots)
        self.carry()
        sid = self.store.new(self._meta('corners', self.s.region, z=z))
        self.state['scan'] = sid
        for i, (name, x, y) in enumerate(spots):
            self._check()
            z = self.goto(x, y, z, lift=i == 0 or not self.s.low)
            jpeg = self.shot()
            self.store.add(sid, f'{name}.jpg', jpeg, {'corner': name, 'x': x, 'y': y, 'z': z if z is None else round(z, 3),
                                                      'flicker': self.flicker})
            self.state['i'] = i + 1

    def calibrate(self, x, y, mark=False):
        '''Measures the camera over (x, y), for its pen's fov, turn, focus_z and, with `mark` (a cross drawn
        at x, y: MARK_SVG), its center. Nothing is saved: the result is the job's, the app saves it.
        1. the focus: the sweep, the sharpest z;
        2. how far the picture moves for a small move along X and along Y (shift(), phase correlation):
           CAL_STEP mm first, then a quarter of the shot as that measured it (more pixels, less error),
           the two agreeing within CAL_AGREE;
        3. the cross's place in the picture: how far the image's middle is from where it was asked to be,
           so the center; then a look with it, where the cross should be in the middle (its residual).'''
        if self.camera.fixed and not self.over_paper(x, y):
            raise RuntimeError(f'{self.camera.name}: calibrate over the paper (Z is not moved elsewhere)')
        zs = self.sweep()
        self.state['n'] = len(zs) + 5 + (2 if mark else 0)
        self.carry()
        sid = self.store.new(self._meta('calibrate', (x, y, x, y)))
        self.state['scan'] = sid
        z, _, curve = self.best_of(x, y, zs, count=True)
        self.state['i'] = len(zs)

        def at(dx, dy, name):
            self._check()
            self.xy = None                          # shot again even where it was: from above, settled
            self.goto(x + dx, y + dy, z)
            jpeg = self.shot()
            self.store.add(sid, name, jpeg, {'x': x + dx, 'y': y + dy, 'z': round(z, 3), 'flicker': self.flicker})
            self.state['i'] += 1
            return jpeg

        base = at(0, 0, 'base.jpg')
        size = Image.open(io.BytesIO(base)).size

        def measure(step):
            mx, my = shift(base, at(step, 0, f'x{step:g}.jpg')), shift(base, at(0, step, f'y{step:g}.jpg'))
            if min(math.hypot(*mx), math.hypot(*my)) < 3:
                raise RuntimeError(f'the picture hardly moved for {step:g} mm ({mx[0]:.1f}, {mx[1]:.1f} px; '
                                   f'{my[0]:.1f}, {my[1]:.1f} px): nothing to see there? Calibrate over the cross')
            return calibrate(size, mx, my, step)
        first = measure(CAL_STEP)
        step = round(min(max(CAL_STEP, 0.25 * min(first['fov'])), 10.0), 2)
        cal = measure(step) if step > CAL_STEP * 1.5 else first
        if abs(cal['px_per_mm'] - first['px_per_mm']) > CAL_AGREE * cal['px_per_mm']:
            raise RuntimeError(f'the moves don\'t agree: {first["px_per_mm"]:g} px/mm for {CAL_STEP:g} mm, '
                               f'{cal["px_per_mm"]:g} for {step:g}: the correlation was fooled (a regular grid, glare). '
                               f'Calibrate over the cross on plain paper')
        if cal['mirrored']:
            raise RuntimeError('the picture is mirrored: flip it at the camera (limn_picam: hflip in its settings; '
                               'the endoscope: ?flip=1) and again')
        if mark and cross_centre(base, turn=cal['turn']) is None:
            raise RuntimeError(f'no cross in sight at ({x:g}, {y:g}): the camera\'s center is too far off to see it. '
                               f'Set a rough center in its pen (a ruler: mm from the tool point to the lens) and again')
        out = {'pen': self.camera.pen, 'focus_z': round(float(z), 2), 'fov': [float(v) for v in cal['fov']],
               'turn': float(cal['turn']),
               'px_per_mm': cal['px_per_mm'], 'skew': cal['skew'], 'steps': [CAL_STEP, step],
               'center': None, 'residual': None}
        if mark:
            w, h = size

            def off(jpeg):
                c = cross_centre(jpeg, turn=cal['turn'])
                if c is None:
                    raise RuntimeError('lost the cross')
                return px_to_mm(c[0] - w / 2, c[1] - h / 2, cal['px_per_mm'], cal['turn'])
            dx, dy = off(base)                  # the cross's place from the image's middle, mm
            cx, cy = self.camera.center
            center = (round(float(cx - dx), 2), round(float(cy - dy), 2))
            self.camera = self.camera.model_copy(update={'center': center, 'turn': cal['turn'], 'fov': cal['fov']})
            rx, ry = off(at(0, 0, 'check.jpg'))
            out.update(center=list(center), residual=round(float(math.hypot(rx, ry)), 3))
        self.store.update(sid, curve=curve, z=z, calibration=out)
        self.state['result'] = {'z': float(z), 'curve': curve, 'calibration': out}

    def scan(self):
        region = self.s.region
        z0 = self.s.z if self.s.z is not None or self.camera.fixed else self.camera.focus_z     # fixed: no z, no Z
        plan = tiles(region, self.camera.fov, self.s.overlap, self.camera.turn)
        self.state['n'] = len(plan)
        self.carry()
        sid = self.store.new(self._meta('scan', region, z=z0))
        self.state['scan'] = sid
        for i, (r, c, x, y) in enumerate(plan):
            self._check()
            lift = i == 0 or not self.s.low
            if self.s.refocus > 0 and z0 is not None and (not self.camera.fixed or self.over_paper(x, y)):
                step = self.s.refocus_step
                zs = list(np.arange(z0 - self.s.refocus, z0 + self.s.refocus + step / 2, step))
                z, jpeg, curve = self.best_of(x, y, zs, lift=lift)
            else:
                z = self.goto(x, y, z0, lift=lift)
                jpeg, curve = self.shot(), None
            self.store.add(sid, f'r{r:02d}c{c:02d}.jpg', jpeg,
                           {'row': r, 'col': c, 'x': x, 'y': y, 'z': z if z is None else round(z, 3), 'curve': curve,
                            'flicker': self.flicker})
            self.state['i'] = i + 1

    def _meta(self, kind, region, z=None):
        c = self.camera
        return {'kind': kind, 'region': list(region), 'z': z, 'camera': c.name, 'tool': c.id, 'webcam': c.webcam,
                'fov': list(c.fov), 'turn': c.turn, 'overlap': self.s.overlap, 'started': time.time(), 'done': False,
                'calibrated': c.source == 'lens'}     # tiles already on true mm where they are (the tool camera)
