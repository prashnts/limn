# Limn - the tool camera's G-code commands: its LEDs, exposure, a snapshot after the head stops
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# The camera's USB belongs to the plot server on the Pi (limn_cam/toolcam_web.py): pictures never
# pass through Klipper. These commands call its API on localhost, from a thread; the G-code waits
# by reactor.pause, so the reactor keeps running through a snapshot (a few seconds).
#
# [limn]
#   toolcam_url: http://127.0.0.1:4219     # the plot server with LIMN_TOOLCAM set ('' : no commands)
#   toolcam_imu_axes: y, -x, z             # the head's MPU (on the camera board) in machine axes
#
# The MPU is an accelerometer for Klipper as `toolcam_imu`: [resonance_tester] accel_chip: toolcam_imu,
# then TEST_RESONANCES / SHAPER_CALIBRATE. A measurement records on the board (1 kHz) from its start to
# finish_measurements; the samples come over HTTP with wall times, made print times here.
import base64
import json
import logging
import threading
import time
import urllib.request

import numpy as np

G = 9806.65                     # mm/s^2, as Klipper's accelerometers

LEDS = 'WNES'


def led_mask(params, current=0):
    '''{'W': '1', 'N': '0'} / {'ALL': '1'} / {'MASK': '5'} -> the new mask; letters left out keep their state.'''
    if 'MASK' in params:
        return int(params['MASK'], 0) & 0xF
    if 'ALL' in params:
        return 0xF if int(params['ALL']) else 0
    mask = current
    for k, letter in enumerate(LEDS):
        if letter in params:
            mask = mask | 1 << k if int(params[letter]) else mask & ~(1 << k)
    return mask


def led_names(mask):
    return ''.join(c for k, c in enumerate(LEDS) if mask >> k & 1) or 'off'


def led_levels(params):
    '''{'LEVEL': '250'} -> [250] * 4; {'LEVELS': '1000,0,250,250'} (W N E S) -> those; neither -> None.
    Per mille: the LEDs' PWM, a sensor line a period (no bands); the light is linear in it.'''
    if 'LEVELS' in params:
        levels = [int(v, 0) for v in str(params['LEVELS']).replace(' ', '').split(',')]
    elif 'LEVEL' in params:
        levels = [int(str(params['LEVEL']), 0)] * len(LEDS)
    else:
        return None
    if len(levels) != len(LEDS) or not all(0 <= v <= 1000 for v in levels):
        raise ValueError(f'LEVEL=0..1000 or LEVELS= {len(LEDS)} of them (W,N,E,S), per mille')
    return levels


class ToolCam:
    def __init__(self, printer, url, timeout=30.):
        self.printer = printer
        self.reactor = printer.get_reactor()
        self.url = url.rstrip('/') + '/api/toolcam'
        self.timeout = timeout

    def _http(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.url + path, data=data, method=method,
                                     headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read() or b'null')
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors='replace')
            try:
                detail = json.loads(detail).get('detail', detail)
            except ValueError:
                pass
            raise RuntimeError(f'{e.code}: {detail}')

    def call(self, method, path, body=None):
        '''The request in a thread, the G-code waiting without holding the reactor.'''
        out = {}

        def run():
            try:
                out['ok'] = self._http(method, path, body)
            except Exception as e:
                out['error'] = e

        t = threading.Thread(target=run, daemon=True)
        t.start()
        while t.is_alive():
            self.reactor.pause(self.reactor.monotonic() + 0.05)
        if 'error' in out:
            raise out['error']
        return out['ok']

    def register(self, gcode):
        for name, handler, desc in (
                ('TOOLCAM_LED', self.cmd_TOOLCAM_LED,
                 "TOOLCAM_LED [W=1] [N=0] [E=1] [S=1] | ALL=0|1 | MASK= [LEVEL=0..1000 | LEVELS=w,n,e,s]: "
                 "the tool camera's LEDs (others kept) and their level in per mille (kept)"),
                ('TOOLCAM_SNAP', self.cmd_TOOLCAM_SNAP,
                 "TOOLCAM_SNAP [MODE=marks|colour|raw|preview] [FRAMES=] [NAME=] [LEDS=WNES] [LEVEL=0..1000]: "
                 "after the moves, fresh frames (default: the mode's average) averaged and saved"),
                ('TOOLCAM_EXPOSURE', self.cmd_TOOLCAM_EXPOSURE,
                 "TOOLCAM_EXPOSURE [E=0x100] [GAIN=0x10] | AUTO=1: the sensor's registers, checked by its read-back"),
                ('TOOLCAM_SLEEP', self.cmd_TOOLCAM_SLEEP,
                 "TOOLCAM_SLEEP [ON=1|0]: the sensor powered down (it forgets its registers) or woken (they are written again)"),
                ('TOOLCAM_RESET', self.cmd_TOOLCAM_RESET,
                 "TOOLCAM_RESET: power the sensor off and on (its registers back to power-up)"),
                ('TOOLCAM_CALIBRATE', self.cmd_TOOLCAM_CALIBRATE,
                 "TOOLCAM_CALIBRATE [BOARD=a5-frame] [STOP=1] | FIT=<run> | OFFSET=1 X= Y= Z= [PITCH=6]: the lens, from "
                 "a sweep of the empty head over a ChArUco board (the plot server moves it; progress: TOOLCAM_STATUS); "
                 "FIT= refits a kept run; OFFSET=1: the camera's offset + the paper's scale from a 3 x 3 grid of crosses "
                 "the reference pen plotted around X, Y (PITCH apart) on paper at Z (its touches)"),
                ('TOOLCAM_STATUS', self.cmd_TOOLCAM_STATUS, "TOOLCAM_STATUS: the tool camera's state")):
            gcode.register_command(name, handler, desc=desc)

    def _try(self, gcmd, method, path, body=None):
        try:
            return self.call(method, path, body)
        except Exception as e:
            logging.info('[Toolcam] %s %s: %s', method, path, e)
            raise gcmd.error(f'[Toolcam] {e}')

    def cmd_TOOLCAM_LED(self, gcmd):
        params = {k.upper(): v for k, v in gcmd.get_command_parameters().items()}
        try:
            levels = led_levels(params)
        except ValueError as e:
            raise gcmd.error(f'[Toolcam] {e}')
        state = self._try(gcmd, 'GET', '')
        body = {}
        if any(k in params for k in ('MASK', 'ALL') + tuple(LEDS)):
            body['mask'] = led_mask(params, state.get('leds', 0))
        if levels is not None:
            body['levels'] = levels
        if body:
            self._try(gcmd, 'POST', '/leds', body)
        mask = body.get('mask', state.get('leds', 0))
        levels = levels or state.get('levels')
        gcmd.respond_info(f'[Toolcam] LEDs {led_names(mask)}' + (f", levels {levels} per mille" if levels else ''))

    def cmd_TOOLCAM_SNAP(self, gcmd):
        frames = gcmd.get_int('FRAMES', None, minval=1, maxval=8)
        mode = gcmd.get('MODE', None)
        name = gcmd.get('NAME', None)
        leds = gcmd.get('LEDS', None)
        level = gcmd.get_int('LEVEL', None, minval=0, maxval=1000)
        self.printer.lookup_object('toolhead').wait_moves()
        light = {}
        if leds is not None:                # exactly these on, the others off (LEDS=OFF: none)
            light['mask'] = sum(1 << k for k, c in enumerate(LEDS) if c in leds.upper().replace('OFF', ''))
        if level is not None:
            light['level'] = level
        if light:
            self._try(gcmd, 'POST', '/leds', light)
        body = {k: v for k, v in (('frames', frames), ('mode', mode and mode.lower()), ('name', name)) if v}
        out = self._try(gcmd, 'POST', '/snap', body)
        gcmd.respond_info(f"[Toolcam] saved {out['saved']}")

    def cmd_TOOLCAM_EXPOSURE(self, gcmd):
        if gcmd.get_int('AUTO', 0):
            self._try(gcmd, 'POST', '/auto_exposure')
            gcmd.respond_info('[Toolcam] auto exposure queued')
            return
        e, g = gcmd.get('E', None), gcmd.get('GAIN', None)
        if e is None and g is None:
            raise gcmd.error('[Toolcam] E= and/or GAIN=, or AUTO=1')
        self._try(gcmd, 'POST', '/regs', {'exposure': e, 'gain': g})
        gcmd.respond_info('[Toolcam] registers queued (read back before they count)')

    def cmd_TOOLCAM_SLEEP(self, gcmd):
        on = bool(gcmd.get_int('ON', 1))
        self._try(gcmd, 'POST', '/sleep', {'on': on})
        gcmd.respond_info(f"[Toolcam] {'sleep' if on else 'wake'} queued")

    def cmd_TOOLCAM_RESET(self, gcmd):
        self._try(gcmd, 'POST', '/reset')
        gcmd.respond_info('[Toolcam] sensor power cycle queued')

    def cmd_TOOLCAM_CALIBRATE(self, gcmd):
        '''Starts the plot server's job and returns: its moves come through Moonraker, after this.'''
        if gcmd.get_int('STOP', 0):
            self._try(gcmd, 'POST', '/calibrate/stop')
            gcmd.respond_info('[Toolcam] calibration: stop asked')
            return
        run = gcmd.get('FIT', None)
        if run:
            rep = self._try(gcmd, 'POST', '/calibrate/fit', {'run': run})
            gcmd.respond_info(f"[Toolcam] {lens_line(rep)}")
            return
        if gcmd.get_int('OFFSET', 0):
            body = {'x': gcmd.get_float('X'), 'y': gcmd.get_float('Y'), 'z': gcmd.get_float('Z'),
                    'pitch': gcmd.get_float('PITCH', 6.0, above=0.)}
            st = self._try(gcmd, 'POST', '/calibrate/offset', body)
            gcmd.respond_info(f"[Toolcam] offset from the crosses around {body['x']:g}, {body['y']:g}: "
                              f"{st['n']} shots, run {st['run']} (TOOLCAM_STATUS: progress)")
            return
        st = self._try(gcmd, 'POST', '/calibrate', {'board': gcmd.get('BOARD', 'a5-frame')})
        gcmd.respond_info(f"[Toolcam] calibrating on {st['board']}: {st['n']} shots, run {st['run']} "
                          "(TOOLCAM_STATUS: progress; TOOLCAM_CALIBRATE STOP=1)")

    def cmd_TOOLCAM_STATUS(self, gcmd):
        s = self._try(gcmd, 'GET', '')
        exp = '0x%03x' % s['exposure'] if s.get('exposure') is not None else '?'
        gain = '%.2fx' % s['gain'] if s.get('gain') is not None else '?'
        gcmd.respond_info(
            f"[Toolcam] {'connected' if s.get('connected') else 'not connected'}, LEDs {led_names(s.get('leds', 0))}, "
            f"regs {s.get('regs')} (exposure {exp}, gain {gain}), {s.get('frames')} frames"
            + (f", {s['busy']}" if s.get('busy') else '') + (f"; {s['error']}" if s.get('error') else '')
            + (f"; {s['note']}" if s.get('note') else ''))
        c, lens = s.get('calibration'), s.get('lens')
        if c and not c.get('done'):
            gcmd.respond_info(f"[Toolcam] calibrating ({c['what']}): {c['i']}/{c['n']} shots")
        elif c and c.get('error'):
            gcmd.respond_info(f"[Toolcam] calibration {c['run']}: {c['error']}")
        elif c and c.get('what') == 'offset' and c.get('report'):
            r = c['report']
            gcmd.respond_info(f"[Toolcam] offset {r['offset'][0]:.3f}, {r['offset'][1]:.3f} mm, paper scale "
                              f"{r['h']:.4f}: rms {r['rms_mm']:.3f} mm over {r['crosses']} crosses")
        if lens:
            gcmd.respond_info(f"[Toolcam] lens {lens['date']} on {lens['board']}: rms {lens['rms_mm']:.3f} mm, "
                              f"{lens['px_per_mm']:.1f} px/mm; offset "
                              + ('not measured' if not any(lens['offset']) else
                                 '%.2f, %.2f%s' % (*lens['offset'], ' (lens before: re-measure)' if lens['offset_stale'] else ''))
                              + ('' if lens['picture_ok'] else '; picture turned since: recalibrate'))
        else:
            gcmd.respond_info('[Toolcam] no lens yet: TOOLCAM_CALIBRATE')


def lens_line(rep):
    out = (f"lens: rms {rep['rms_mm']:.3f} mm, p95 {rep['p95_mm']:.3f}, {rep['corners']} corners in "
           f"{rep['shots']} shots, {rep['px_per_mm']:.1f} px/mm, board print x {rep['print_scale'][0]:.4f} "
           f"y {rep['print_scale'][1]:.4f}")
    return out + (f"; {rep['refused']}" if rep.get('refused') else f"; saved {rep['saved']}" if rep.get('saved') else '')


def axes_map(text):
    '''"y, -x, z" -> ((1, 1.), (0, -1.), (2, 1.)): per machine axis, the chip's axis and its sign.'''
    out = []
    for part in text.replace(' ', '').lower().split(','):
        sign = -1. if part.startswith('-') else 1.
        out.append(('xyz'.index(part.lstrip('-')), sign))
    if len(out) != 3 or sorted(a for a, _ in out) != [0, 1, 2]:
        raise ValueError(f'axes map: x, y and z once each, e.g. "y, -x, z", not {text!r}')
    return tuple(out)


def to_machine(xyz, axes):
    '''n x 3 chip g -> n x 3 machine mm/s^2.'''
    xyz = np.asarray(xyz, float).reshape(-1, 3)
    return np.stack([xyz[:, a] * s for a, s in axes], 1) * G


class ImuClient:
    '''What Klipper's resonance tester asks of an accelerometer's client (as adxl345.AccelQueryHelper):
    recording from now; finish_measurements() ends it with the moves; then the samples.'''

    def __init__(self, imu):
        self.imu = imu
        toolhead = imu.printer.lookup_object('toolhead')
        self.request_start_time = self.request_end_time = toolhead.get_last_move_time()
        self.samples = []
        imu.cam.call('POST', '/imu/start', {'max_s': 900})

    def finish_measurements(self):
        toolhead = self.imu.printer.lookup_object('toolhead')
        self.request_end_time = toolhead.get_last_move_time()
        toolhead.wait_moves()
        out = self.imu.cam.call('POST', '/imu/stop', None)
        t = self.imu.print_times(out['t0'] + out['dt'] * np.arange(out['n']))
        raw = np.frombuffer(base64.b64decode(out['data']), '>i2').reshape(-1, 3) / out['per_g']
        acc = to_machine(raw, self.imu.axes)
        keep = (t >= self.request_start_time) & (t <= self.request_end_time)
        self.samples = [(float(a), float(b), float(c), float(d))
                        for a, (b, c, d) in zip(t[keep], acc[keep])]
        meta = out.get('meta') or {}
        if meta.get('overflow'):
            logging.info('[Toolcam] IMU FIFO overflowed %s times', meta['overflow'])

    def has_valid_samples(self):
        return len(self.samples) > 100

    def get_samples(self):
        return self.samples

    def write_to_file(self, filename):
        with open(filename, 'w') as f:
            f.write('#time,accel_x,accel_y,accel_z\n')
            for row in self.samples:
                f.write('%.6f,%.6f,%.6f,%.6f\n' % row)


class ToolcamImu:
    '''The head's MPU as an accelerometer for Klipper (`toolcam_imu`).'''

    def __init__(self, printer, cam, axes):
        self.printer, self.cam, self.axes = printer, cam, axes
        self.name = 'toolcam_imu'

    def start_internal_client(self):
        return ImuClient(self)

    def print_times(self, wall):
        '''Wall times (the Pi's, from the plot server) -> Klipper print times.'''
        reactor = self.printer.get_reactor()
        mcu = self.printer.lookup_object('mcu')
        now_wall, now = time.time(), reactor.monotonic()
        return np.array([mcu.estimated_print_time(now + w - now_wall) for w in np.asarray(wall, float)])

    def register(self, gcode):
        gcode.register_command('TOOLCAM_IMU', self.cmd_TOOLCAM_IMU, desc=(
            "TOOLCAM_IMU [SECONDS=0]: the head's MPU now (machine axes, mm/s^2 and g); SECONDS=: a recording "
            "that long, its mean, spread and peak per axis"))

    def cmd_TOOLCAM_IMU(self, gcmd):
        seconds = gcmd.get_float('SECONDS', 0., minval=0., maxval=60.)
        try:
            if not seconds:
                r = self.cam.call('GET', '/imu')
                a = to_machine([[r['x'], r['y'], r['z']]], self.axes)[0]
                gcmd.respond_info('[Toolcam] IMU x %.0f y %.0f z %.0f mm/s^2 (|a| %.3f g), %.1f C' % (
                    *a, np.linalg.norm(a) / G, r['temp']))
                return
            client = self.start_internal_client()
            self.printer.lookup_object('toolhead').dwell(seconds)
            client.finish_measurements()
        except Exception as e:
            raise gcmd.error(f'[Toolcam] IMU: {e}')
        acc = np.array([s[1:] for s in client.samples])
        if not len(acc):
            raise gcmd.error('[Toolcam] IMU: no samples in the window')
        gcmd.respond_info('[Toolcam] IMU %d samples: ' % len(acc) + ', '.join(
            '%s mean %.0f sd %.0f peak %.0f' % (n, acc[:, k].mean(), acc[:, k].std(), np.abs(acc[:, k]).max())
            for k, n in enumerate('xyz')) + ' mm/s^2')
