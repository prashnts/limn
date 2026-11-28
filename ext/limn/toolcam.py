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
import json
import logging
import threading
import urllib.request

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

    def cmd_TOOLCAM_STATUS(self, gcmd):
        s = self._try(gcmd, 'GET', '')
        exp = '0x%03x' % s['exposure'] if s.get('exposure') is not None else '?'
        gain = '%.2fx' % s['gain'] if s.get('gain') is not None else '?'
        gcmd.respond_info(
            f"[Toolcam] {'connected' if s.get('connected') else 'not connected'}, LEDs {led_names(s.get('leds', 0))}, "
            f"regs {s.get('regs')} (exposure {exp}, gain {gain}), {s.get('frames')} frames"
            + (f", {s['busy']}" if s.get('busy') else '') + (f"; {s['error']}" if s.get('error') else '')
            + (f"; {s['note']}" if s.get('note') else ''))
