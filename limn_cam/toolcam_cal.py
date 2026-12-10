# Limn cam - calibrating the tool camera on the plotter: TOOLCAM_CALIBRATE's job (limn_cam/lenscal.py's fit)
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# The head goes over a board (boards.toml) point by point of its grid, each from the same side (Y has
# ~0.08 mm of backlash: from both sides the shots disagree by that), still for `settle` s, then a fresh
# capture. The shots (marks view PNG + head XY) are kept in <data>/calib/runs/<run>/, the fit refused over
# lenscal.MAX_RMS, else saved as <data>/calib/lens.json (the one before kept). The offset (the camera from
# the head) can't come from a board: the one in force is carried over, marked as from the lens before.
#
# The offset: crosses a pen plotted at known places (a 3 x 3 grid, `pitch` apart, the reference pen) are
# shot from a 3 x 3 grid of heads around them, each cross's centre found (the peaks of its ink's row and
# column sums: a pen's tail beside it moves them little), and the offset + the paper's scale fitted
# (lenscal.fit_offset): saved into lens.json with the paper's z (its touches).
import io
import json
import threading
import time
from pathlib import Path

import numpy as np
from PIL import Image

from . import lenscal

APPROACH = 0.5          # mm: every point from -X -Y by this much
SETTLE = 0.4            # s still before a shot
TRAVEL_Z = 8.0          # the empty head's Z (home)
GUESS_OFFSET = (-29.0, 4.5)     # the camera from the head, by eye (2026-11-28): before any offset is measured
REACH = (0.0, 0.0, 157.0, 177.0)    # the empty head's XY for a sweep: past X160 only docking goes (X157 seen clear at
                                    # Y160-177, 2026-11-28)


def placed(board, at, lens=None):
    '''A board put down at `at` (its centre, bed mm), the sweep around it from where the camera looks (the lens's
    offset, else the guess); ValueError when the sweep leaves the empty head's reach.'''
    off = lens.offset if lens is not None and any(lens.offset) else GUESS_OFFSET
    b = board.placed((float(at[0]), float(at[1])), off)
    x0, y0, x1, y1 = REACH
    if b.head_x[0] - APPROACH < x0 or b.head_x[1] > x1 or b.head_y[0] - APPROACH < y0 or b.head_y[1] > y1:
        lo = (x0 + APPROACH + b.span + off[0], y0 + APPROACH + b.span + off[1])
        hi = (x1 - b.span + off[0], y1 - b.span + off[1])
        raise ValueError(f'board {board.name} at {at[0]:.1f}, {at[1]:.1f}: the head would leave its reach; its centre '
                         f'from X {lo[0]:.0f} to {hi[0]:.0f}, Y {lo[1]:.0f} to {hi[1]:.0f}')
    return b


def picture(cam, frame):
    '''The marks view of a frame, uint8 grey, as the camera's settings turn it.'''
    return np.asarray(Image.open(io.BytesIO(cam.render('marks', 'PNG', frame=frame))).convert('L'))


def shots_of(folder, board):
    '''A run's shots, detected again (shots.json + the PNGs).'''
    import cv2
    folder = Path(folder)
    out = []
    for s in json.loads((folder / 'shots.json').read_text()):
        px, ids, nm = lenscal.detect(cv2.imread(str(folder / s['file']), cv2.IMREAD_GRAYSCALE), board)
        out.append(lenscal.Shot(s['file'], tuple(s['head']), px, ids, nm))
    return out


def fit_run(cam, folder, board, save=True):
    '''Fit a run's shots -> (lens, report); saved as the lens in force when good enough.'''
    folder = Path(folder)
    shots = shots_of(folder, board)
    lens, pose, rep = lenscal.fit(shots, board, size=picture_size(cam))
    rep['run'] = folder.name
    s = cam.settings
    lens.picture.update(rotate=s.get('rotate'), flip=s.get('flip'), view='marks')
    old = lenscal.load(cam.data / 'calib')
    lens.meta.update(board=board.name, run=folder.name, date=time.strftime('%Y-%m-%d %H:%M:%S'),
                     regs=' '.join(f'{v:02x}' for v in cam.regs) if cam.regs else None,
                     leds=cam.leds, levels=cam.levels, report=rep, pose=pose)
    if old is not None and any(old.offset):
        lens.offset = old.offset            # the camera's place: kept, but measured with the lens before
        lens.lens_z = old.lens_z
        lens.meta['offset_from'] = old.meta.get('offset_date') or old.meta.get('date')
        lens.meta['offset_stale'] = True
    (folder / 'fit.json').write_text(json.dumps(lens.to_json(), indent=1))
    rep['saved'] = None
    if save and rep['rms_mm'] <= lenscal.MAX_RMS:
        rep['saved'] = str(lenscal.save(lens, cam.data / 'calib'))
    elif rep['rms_mm'] > lenscal.MAX_RMS:
        rep['refused'] = f"rms {rep['rms_mm']:.3f} mm > {lenscal.MAX_RMS}: not saved"
    return lens, rep


def cross_centre(grey, guess, half=26):
    '''A plotted cross near `guess` (px) -> its centre px, None when cut by the picture's edge or not there.'''
    import cv2
    x0, y0 = int(round(guess[0])) - half, int(round(guess[1])) - half
    if x0 < 0 or y0 < 0 or x0 + 2 * half >= grey.shape[1] or y0 + 2 * half >= grey.shape[0]:
        return None
    w = cv2.GaussianBlur(grey, (0, 0), 1.5)[y0:y0 + 2 * half, x0:x0 + 2 * half].astype(float)
    ink = np.clip(np.median(w) - w, 0, None)
    if ink.max() < 25:
        return None

    def peak(v):
        i = int(np.argmax(v))
        if 0 < i < len(v) - 1:
            a, b, c = v[i - 1:i + 2]
            return i + 0.5 * (a - c) / (a - 2 * b + c + 1e-12)
        return float(i)
    return np.array([x0 + peak(ink.sum(0)), y0 + peak(ink.sum(1))])


def grid_sites(x, y, pitch=6.0, n=3):
    a = (np.arange(n) - (n - 1) / 2) * pitch
    return [(float(x + dx), float(y + dy)) for dx in a for dy in a]


def picture_size(cam):
    s = cam.settings
    return (404, 408) if s.get('rotate') in (90, 270) else (408, 404)


class Calibration:
    '''The sweep in a thread: `state` says how it goes, stop() ends it between shots.'''

    def __init__(self, cam, mr, board, approach=APPROACH, settle=SETTLE, z=TRAVEL_Z):
        self.cam, self.mr, self.board = cam, mr, board
        self.approach, self.settle, self.z = approach, settle, z
        self.run_name = time.strftime('%Y%m%d-%H%M%S') + f'-{board.name}'
        self.folder = cam.data / 'calib' / 'runs' / self.run_name
        self.points = board.sweep()
        self.state = dict(what='lens', board=board.name, run=self.run_name, i=0, n=len(self.points), done=False,
                          error=None, started=time.time(), ended=None, report=None, corners=[])
        self._stop = False
        self.thread = threading.Thread(target=self._run, daemon=True, name='toolcam-calibrate')

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self._stop = True

    def check_empty(self):
        '''The board's sweep is for the empty head only (boards.toml tool = false).'''
        if self.board.tool:
            return
        v = self.mr.query(save_variables='variables')['save_variables']['variables']
        carried = int(v.get('currently_docked_tool', 0) or 0)
        if carried:
            raise RuntimeError(f'board {self.board.name}: the empty head only, tool {carried} is carried')

    def shoot(self, timeout=40.0):
        '''A fresh capture (none begun before the head stopped) -> its frame.'''
        cam = self.cam
        cam.fresh()
        want = cam.ask(1, True)
        try:
            with cam.changed:
                if not cam.changed.wait_for(lambda: cam.count >= want, timeout):
                    raise RuntimeError(cam.error or 'no new frame in time')
                return cam.frame
        finally:
            cam.unask(want)

    def _run(self):
        try:
            self.check_empty()
            self.folder.mkdir(parents=True, exist_ok=True)
            self.mr.gcode(f'LAZY_HOME\nG90\nG1 Z{self.z:.2f} F600\nM400', timeout=300)
            shots = []
            a = self.approach
            for i, (x, y) in enumerate(self.points):
                if self._stop:
                    raise RuntimeError('stopped')
                self.mr.gcode(f'G1 X{x - a:.3f} Y{y - a:.3f} F4000\nG1 X{x:.3f} Y{y:.3f} F1200\nM400\n'
                              f'G4 P{int(self.settle * 1000)}', timeout=120)
                grey = picture(self.cam, self.shoot())
                name = f'x{x:.2f}-y{y:.2f}.png'
                Image.fromarray(grey).save(self.folder / name)
                px, ids, _ = lenscal.detect(grey, self.board)
                shots.append(dict(file=name, head=[x, y], corners=len(ids)))
                self.state['i'], self.state['corners'] = i + 1, [s['corners'] for s in shots]
            (self.folder / 'shots.json').write_text(json.dumps(shots, indent=0))
            self.state['what'] = 'fitting'
            _, rep = fit_run(self.cam, self.folder, self.board)
            self.state['report'] = rep
            if rep.get('refused'):
                self.state['error'] = rep['refused']
        except Exception as e:
            self.state['error'] = str(e)
        finally:
            self.state['done'], self.state['ended'] = True, time.time()


class Offset(Calibration):
    '''The camera's offset + the paper's scale from crosses at `sites` (bed mm) on paper at `z`.'''

    def __init__(self, cam, mr, sites, z, spread=5.0, approach=APPROACH, settle=SETTLE, travel_z=TRAVEL_Z):
        self.cam, self.mr, self.board = cam, mr, None
        self.approach, self.settle, self.z = approach, settle, travel_z
        self.sites, self.z_paper = np.array(sites, float), float(z)
        self.lens = lenscal.load(cam.data / 'calib')
        if self.lens is None:
            raise ValueError('no lens yet: TOOLCAM_CALIBRATE first')
        self.run_name = time.strftime('%Y%m%d-%H%M%S') + '-offset'
        self.folder = cam.data / 'calib' / 'runs' / self.run_name
        mid = self.sites.mean(0) - self.guess_offset()
        a = np.array([-spread, 0, spread])
        self.points = [(float(mid[0] + dx), float(mid[1] + dy)) for dx in a for dy in a]
        self.state = dict(what='offset', run=self.run_name, i=0, n=len(self.points), done=False, error=None,
                          started=time.time(), ended=None, report=None, corners=[])
        self._stop = False
        self.thread = threading.Thread(target=self._run, daemon=True, name='toolcam-offset')

    def guess_offset(self):
        off = np.array(self.lens.offset)
        return off if off.any() else np.array(GUESS_OFFSET)     # lens-only fits have none

    def check_empty(self):
        v = self.mr.query(save_variables='variables')['save_variables']['variables']
        if int(v.get('currently_docked_tool', 0) or 0):
            raise RuntimeError('the empty head only: dock the tool first')

    def _run(self):
        try:
            self.check_empty()
            self.folder.mkdir(parents=True, exist_ok=True)
            self.mr.gcode(f'LAZY_HOME\nG90\nG1 Z{self.z:.2f} F600\nM400', timeout=300)
            lens, off0 = self.lens, self.guess_offset()
            h0 = lens.h(self.z_paper) if lens.lens_z is not None else 1.25
            marks, shots, a = [], [], self.approach
            for i, (x, y) in enumerate(self.points):
                if self._stop:
                    raise RuntimeError('stopped')
                self.mr.gcode(f'G1 X{x - a:.3f} Y{y - a:.3f} F4000\nG1 X{x:.3f} Y{y:.3f} F1200\nM400\n'
                              f'G4 P{int(self.settle * 1000)}', timeout=120)
                grey = picture(self.cam, self.shoot())
                name = f'x{x:.2f}-y{y:.2f}.png'
                Image.fromarray(grey).save(self.folder / name)
                head = np.array([x, y])
                seen = 0
                for site in self.sites:
                    guess = lens.px_of((site - head - off0) / h0)[0]
                    c = cross_centre(grey, guess) if np.isfinite(guess).all() and lens.valid(guess)[0] else None
                    if c is not None and lens.valid(c)[0]:
                        marks.append((c, head, site))
                        seen += 1
                shots.append(dict(file=name, head=[x, y], crosses=seen))
                self.state['i'], self.state['corners'] = i + 1, [s['crosses'] for s in shots]
            if len(marks) < 6:
                raise RuntimeError(f'{len(marks)} crosses seen: 6 or more needed (where are they?)')
            self.state['what'] = 'fitting'
            off, h, rms, keep = lenscal.fit_offset(lens, marks, height=True)
            err = np.hypot(*np.array([m[1] + lens.rel(m[0][None])[0] * h + off - m[2] for m in marks]).T)
            rep = dict(offset=list(off), h=h, rms_mm=rms, max_mm=float(err[keep].max()), crosses=int(keep.sum()),
                       dropped=int((~keep).sum()), z_paper=self.z_paper, run=self.run_name)
            (self.folder / 'shots.json').write_text(json.dumps(dict(shots=shots, sites=self.sites.tolist(),
                                                                    report=rep), indent=0))
            if rms > 0.15:
                raise RuntimeError(f'offset rms {rms:.3f} mm > 0.15: not saved')
            lens.set_plane(off, h, self.z_paper)
            rep['lens_z'] = lens.lens_z
            lens.meta.update(offset_date=time.strftime('%Y-%m-%d %H:%M:%S'), offset_report=rep, offset_stale=False)
            rep['saved'] = str(lenscal.save(lens, self.cam.data / 'calib'))
            self.state['report'] = rep
        except Exception as e:
            self.state['error'] = str(e)
        finally:
            self.state['done'], self.state['ended'] = True, time.time()


def summary(cam):
    '''The lens in force, for the state: age, quality, whether the offset is measured.'''
    lens = lenscal.load(cam.data / 'calib')
    if lens is None:
        return None
    rep = lens.meta.get('report', {})
    s = cam.settings
    same = lens.picture.get('rotate') == s.get('rotate') and lens.picture.get('flip') == s.get('flip')
    return dict(date=lens.meta.get('date'), board=lens.meta.get('board'), run=lens.meta.get('run'),
                rms_mm=rep.get('rms_mm'), p95_mm=rep.get('p95_mm'), px_per_mm=rep.get('px_per_mm'),
                offset=list(lens.offset), offset_date=lens.meta.get('offset_date'),
                offset_stale=bool(lens.meta.get('offset_stale')), lens_z=lens.lens_z, z_cal=lens.z_cal, z_ref=lens.z_ref,
                picture_ok=same, stale=bool(lens.meta.get('stale')))
