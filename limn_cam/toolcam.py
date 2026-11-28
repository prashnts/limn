# Limn cam - the tool camera: its board over USB, the sensor's registers, a capture loop
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# The board runs micropython/limn_toolcam.py: command lines in, `!LRT>>kind>>json>>` lines out
# (lib/bridge.py), a capture as a `bulk` line and its raw bytes, sent while it is taken. With the ADC
# at 72 MHz and a sample every 125 of its cycles (ADC_FAST), a capture is 0.57 s of samples that fill
# the whole frame (ovm.equivalent; at 48 MHz, step 101: 0.69 s, 91 %), ~0.73 s with the fold.
#
# Layers:
#   Board   the serial protocol, one command at a time.
#   Sensor  frames, the registers (read back from the frame, written over VOUT), the power cycle.
#   Camera  a thread that owns the Sensor: captures one after another, keeps the last few frames,
#           runs the jobs (registers, auto exposure, dark/flat, LEDs) between captures, draws pictures.
import io
import json
import threading
import time
import traceback
import zlib
from collections import deque
from pathlib import Path

import numpy as np
import serial
from PIL import Image, ImageDraw, ImageEnhance, ImageFont

from . import ovm

TAG = '!LRT>>'
HZ = 4_000_000              # VCLK: 36 cycles at 144 MHz, locked to the ADC's 48 MHz
STEP = 101                  # ADC cycles a sample: every phase of a VCLK visited (ovm.clock_grid)
# The ADC from pll_sys / 2 = 72 MHz (out of spec; measured 2026-11-28: black noise +12 %, levels and
# read-back the same) and the step that then fills every pixel in one capture: (src, div, step)
ADC_FAST = (1, 2, 125)
LED_SETTLE_S = 0.05         # LEDs lit: the frame being exposed was lit only in part
LED_MIN = 5                 # ‰: the dimmest level (the P4's floor); levels are linear (measured 2026-11-28)
EXPOSURE_MAX = 0x180        # 0x1ff lost the read-back: past the frame?
TARGET = 0.6                # auto exposure: the picture's 99th percentile, V above black
LINEAR_V = 1.0              # V above black where the sensor stops being linear (2026-11-28, paper + LEDs:
                            # the light halved took the top 1.08 -> 0.95 -> 0.49 V; thin lines washed out
                            # near the top): the ladder's 100 %; was 0.9 aimed, in the knee
GAINS = (0x00, 0x08, 0x10, 0x18, 0x1F)  # REG2 steps, 1x .. 3.9x
LEDS = 'WNES'               # LED k = bit k (nodes/toolcam.json "leds")
LEASE_S = 10                # captures go on this long after a viewer's frame or picture
SLEEP_AFTER_S = 600         # idle this long: the sensor sleeps (a wake + registers ~4 s)
IMU_PER_G = 4096            # the head's MPU at +-8 g (micropython/limn_toolcam.py imu_init), 1 kHz
SAT_V = 2.3                 # a sample this high (V) is at the sensor's top (~2.4 V): clipped
# What a still is for -> the settings it sets. marks: lines and registration marks, black on white,
# each pixel its own sample (ovm.luma); colour: inks; raw: the mosaic as sampled; preview: framing, fast.
MODES = {
    'marks': dict(view='marks', average=1, resolution='full', sharpen=0.0),
    'colour': dict(view='color', average=3, resolution='full', sharpen=0.5),
    'raw': dict(view='mosaic', average=1, resolution='full', sharpen=0.0),
    'preview': dict(view='grey', average=1, resolution='half', sharpen=0.0),
}
SETTINGS = dict(MODES['marks'], mode='marks', saturation=1.5, gamma=1.0, white='grey-world', calibrated=True,
                rotate=0, flip=False, undistort=False)     # undistort: pictures shown through the lens' fit
CHOICES = {'view': ('marks', 'color', 'grey', 'mosaic', 'frame'), 'mode': tuple(MODES), 'resolution': ('full', 'half'),
           'white': ('grey-world', 'reference'), 'rotate': (0, 90, 180, 270)}
VIEWS = CHOICES['view']     # frame and mosaic: raw, no white balance or tone


class BoardError(RuntimeError):
    pass


class Board:
    '''One command, one answer: a `reply` line, or a `bulk` line and its bytes.'''

    def __init__(self, port, timeout=10):
        self.port = port
        self.serial = serial.Serial(port, timeout=timeout)
        self.log = deque(maxlen=50)         # the board's other lines: hello, log, errors
        self.rest = b''                     # drain(): a line not ended yet

    def close(self):
        self.serial.close()

    def _parse(self, raw):
        '''A line -> (kind, data), or None (logged). The tag is looked for anywhere: a line the board
        cut short runs into the next one, maybe the reply waited for.'''
        text = raw.decode(errors='replace').strip()
        i = text.rfind(TAG)
        if i < 0:
            if text:
                self.log.append(text)
            return None
        if i > 0:
            self.log.append(text[:i])
            text = text[i:]
        kind, _, body = text[len(TAG):].partition('>>')
        body = body[:-2] if body.endswith('>>') else body
        try:
            return kind, json.loads(body)
        except ValueError:
            self.log.append(text)
            return None

    def _line(self):
        while True:
            raw = self.serial.readline()
            if not raw:
                raise BoardError('no answer from the tool camera')
            got = self._parse(raw)
            if got:
                return got

    def drain(self):
        '''Reads what came unasked (a hello every 12 s). Unread, they fill the port's buffer in ~10 min:
        the board's writes then give up mid-line, and its next reply runs into the cut line.'''
        n = self.serial.in_waiting
        if not n:
            return
        *lines, self.rest = (self.rest + self.serial.read(n)).split(b'\n')
        for raw in lines:
            got = self._parse(raw)
            if got:
                self.log.append(f'{got[0]} {got[1]}')

    def request(self, cmd):
        '''-> the reply's value, or (bytes, meta) for a bulk answer. A streamed one (sent while taken):
        the bytes first, then the reply with their crc and the meta.'''
        self.serial.reset_input_buffer()
        self.rest = b''
        self.serial.write((cmd + '\n').encode())
        body = None
        while True:
            kind, data = self._line()
            if kind == 'reply':
                if 'error' in data:
                    raise BoardError(f"{cmd}: {data['error']}")
                if body is None:
                    return data.get('ok')
                meta = data.get('ok') or {}
                if zlib.crc32(body) != meta.get('crc'):
                    raise BoardError(f'{cmd}: crc mismatch')
                return body[:meta['samples'] << (meta['bits'] != 8)], meta
            if kind == 'bulk':
                body = self.serial.read(data['n'])
                if len(body) != data['n']:
                    raise BoardError(f'{cmd}: {len(body)}/{data["n"]} bytes')
                if data.get('stream'):
                    continue
                if zlib.crc32(body) != data['crc']:
                    raise BoardError(f'{cmd}: crc mismatch')
                return body, data
            self.log.append(f'{kind} {data}')

    def call(self, name, *args):
        return self.request(f"{name}({', '.join(str(int(a)) for a in args)})")


class Sensor:
    '''The OVM6946 on the board: frames, registers, power.'''

    def __init__(self, board, hz=HZ, step=STEP):
        self.board, self.hz, self.step = board, hz, step
        self.capture = 'snap'               # 'stream' where the firmware has it: sent while taken
        self.dim = False                    # the firmware takes LED levels (line-locked PWM)

    def start(self):
        '''VCLK on, unless it runs already (a restart loses the frame tick of a register write); the ADC
        at 72 MHz where the firmware has `adc`.'''
        info = self.board.call('info')
        self.capture = 'stream' if info.get('stream') else 'snap'
        self.dim = 'levels' in info
        if 'adc_hz' in info:
            src, div, self.step = ADC_FAST
            self.board.call('adc', src, div)
        if not info.get('power', True):
            self.board.call('power', 1)
        if not info.get('drive') or info['drive'][0] != self.hz:
            if info.get('asleep'):          # powered down by XVCLK held high: clocked at once, frames found
                self.board.call('drive', self.hz, 36, 0)    # from the first capture (2026-11-28)
                time.sleep(0.1)
            else:
                self.board.call('drive', self.hz)
                time.sleep(0.5)             # the sensor's PLL: a few frames

    def grab(self):
        '''One capture -> (ovm.equivalent's dict, the samples, meta). 924 lines forced if the start isn't found.'''
        body, meta = self.board.call(self.capture, 0, self.step, 8)
        x = np.frombuffer(body, np.uint8)
        meta = dict(meta, step=self.step, hz=self.hz)
        out = ovm.equivalent(x, self.step, meta['clk'])
        if out['frame_lines'] != ovm.FRAME_LINES:
            out = ovm.equivalent(x, self.step, meta['clk'], ovm.FRAME_LINES)
            out['forced'] = True
        return out, x, meta

    def frame(self):
        '''-> the frame in volts, or None if its start wasn't found (too bright, or scrambled).'''
        out, _, _ = self.grab()
        return None if out.get('forced') else ovm.to_volts(out['frame'], 8)

    def read_regs(self, reads=3):
        '''REG0..7: done once two captures agree, else by majority of `reads` per bit (one capture
        loses a bit now and then).'''
        got = []
        for _ in range(reads):
            out, _, _ = self.grab()
            r = ovm.read_regs(ovm.to_volts(out['frame'], 8))
            if r in got:
                return r
            if r:
                got.append(r)
        if len(got) * 2 <= reads:
            return None
        return [sum(1 << b for b in range(8) if 2 * sum(r[i] >> b & 1 for r in got) > len(got)) for i in range(8)]

    def locate(self, tries=3):
        '''Where a write with offset 1 lands in the frame (clocks): a low probe pulse found in a capture.'''
        frame_clk = ovm.FRAME_LINES * ovm.LINE_CLK
        got = []
        for _ in range(tries):
            self.board.call('arm', 5, 1, 64, 0, 0, 0)
            out, x, meta = self.grab()
            p = ovm.probe_at(x, out['at'], 64, frame_clk, meta['step'] / (meta['clk'] // 2))
            if p is not None:
                got.append(p)
        if not got:
            raise BoardError('the probe pulse was not found: is the sensor running?')
        d = [(g - got[0] + frame_clk / 2) % frame_clk - frame_clk / 2 for g in got]
        return (got[0] + float(np.median(d))) % frame_clk

    def write_regs(self, regs, nudges=(0, -3, 3, -6, 6)):
        '''Writes REG0..7 and reads them back; placed anew each try (a write moves the frame), nudged by a
        few clocks if the read-back differs. -> the nudge that took.'''
        n, words = ovm.payload(regs)
        got = None
        for d in nudges:
            at = self.locate()
            target = ovm.WRITE_LINE * ovm.LINE_CLK + ovm.WRITE_CLK + d
            offset = int(round((target - at) % (ovm.FRAME_LINES * ovm.LINE_CLK))) * 18 + 1  # 18 cycles a clock
            self.board.call('arm', 2, offset, n, *words)
            time.sleep(0.2)
            got = self.read_regs()
            if got == list(regs):
                return d
        raise BoardError(f'the read-back differs: {hexs(got)} (reset the sensor)')

    def sleep(self):
        '''XVCLK held high: the sensor powers down (supply ~0) and forgets its registers; start() wakes it.'''
        self.board.call('sleep')

    def reset(self):
        '''Power off and on: the registers back to power-up (exposure 0: nearly black).'''
        self.board.call('power', 0)
        time.sleep(0.2)
        self.board.call('power', 1)
        self.start()


def imu_samples(chunks, per_g=IMU_PER_G):
    '''The MPU's stream -> dict(t0 wall s, dt s, xyz in g: n x 3). chunks: (arrival, us, bytes), `us`
    the board's time when the chunk's newest sample was in. The chip's clock is its own: dt from a
    line through (newest sample's index, us); the board's time to the wall by the chunk that came
    soonest (the least USB delay).'''
    if not chunks:
        return dict(t0=None, dt=None, xyz=np.zeros((0, 3)))
    xyz = np.frombuffer(b''.join(c[2] for c in chunks), '>i2').reshape(-1, 3) / per_g
    last = np.cumsum([len(c[2]) // 6 for c in chunks]) - 1
    us = np.array([c[1] for c in chunks], float)
    if len(chunks) > 1 and last[-1] > last[0]:
        dt, a = np.polyfit(last, us, 1)
    else:
        dt, a = 1000.0, us[0] - 1000.0 * last[0]
    wall = float(np.min(np.array([c[0] for c in chunks]) - (a + dt * last) * 1e-6))
    return dict(t0=wall + a * 1e-6, dt=dt * 1e-6, xyz=xyz)


def hexs(regs):
    return ' '.join('%02x' % v for v in regs) if regs else 'none'


def exposure_of(regs):
    return (regs[0] & 1) << 8 | regs[1]


def gain_of(regs):
    return 2 ** (regs[2] >> 4 & 1) * (16 + (regs[2] & 15)) / 16


def with_exposure(regs, e):
    regs = list(regs)
    regs[0], regs[1] = regs[0] & ~1 | e >> 8 & 1, e & 0xFF
    return regs


def settings_for(light):
    '''exposure x gain = light -> (exposure, gain register): exposure first; past EXPOSURE_MAX the
    smallest GAINS step that gets there (gain adds noise; measured: 0x10 = 1.98x).'''
    step = next((s for s in GAINS if light <= EXPOSURE_MAX * gain_of([0, 0, s])), GAINS[-1])
    return max(4, min(EXPOSURE_MAX, round(light / gain_of([0, 0, step])))), step


def exposure_plan(regs, hi):
    '''Registers taking the picture's top `hi` (V above black) toward TARGET, or None when close enough.'''
    e, g = exposure_of(regs), gain_of(regs)
    light = e * g / 2 if hi > 1.4 else max(e, 4) * g * TARGET / max(hi, 0.02)
    want, step = settings_for(light)
    out = with_exposure(regs, want)
    out[2] = step
    if out == list(regs) or abs(light - e * g) <= max(2, e * g / 10):
        return None
    return out


WORDS = ((0.10, 'very dark'), (0.30, 'dark, noisy'), (0.50, 'dim'), (0.75, 'good'), (0.95, 'bright'))
FACTORS = {-3: '×⅛', -2: '×¼', -1: '×½', 0: 'now', 1: '×2', 2: '×4', 3: '×8'}


def ladder(regs, top=None, black=None, clipped=0.0, stops=tuple(FACTORS)):
    '''Brightness choices round the setting now, a stop (x2 the light) apart: each one's exposure and
    gain, and what the picture's brightest part (its top 1 %) should come to as a share of what the
    sensor takes before it clips: the signal is linear in exposure x gain (auto exposure lands in one
    step on that). From the picture there now; clipped now: the brighter ones clip, the darker are
    at least that (the real top is unknown). Exposure 0 (power-up): round 0x100, no forecast.'''
    if not regs:
        return []
    e0, g0 = exposure_of(regs), regs[2]
    now = e0 * gain_of(regs)
    full = LINEAR_V
    known = now > 0 and top is not None and top > 0.005
    clips = clipped > 0.01
    out = []
    for k in stops:
        e, g = (e0, g0) if k == 0 else settings_for((now or 0x100) * 2.0 ** k)
        if any((o['exposure'], o['gain']) == (e, g) for o in out):
            continue                        # the ends: clamped to one setting
        light = e * gain_of([0, 0, g])
        share = top * light / now / full if known else None
        if not now:                         # black: no factor to go by
            factor = f'0x{e:03x} at {gain_of([0, 0, g]):.2g}×' if k else 'now: exposure 0, black'
        elif k:                             # its real factor: the ends are clamped (most: 0x180 at 3.9x)
            r = np.log2(light / now)
            factor = FACTORS[round(r)] if abs(r - round(r)) < 0.1 and round(r) in FACTORS else f'×{light / now:.2g}'
        else:
            factor = 'now'
        if share is None:
            expect = ''
        elif share >= 0.95 or (clips and k >= 0):
            expect = 'clips: white areas flat'
        elif clips:                         # a bound: the top now is past the range, how far unknown
            expect = f"brightest ≥{share * 100:.0f} %{': may still clip' if share >= 0.5 else ''}"
        else:
            word = next(w for lim, w in WORDS if share < lim)
            expect = f'brightest ~{share * 100:.0f} %: {word}'
        out.append(dict(stops=k, exposure=e, gain=g, share=share, light=light,
                        label=f'{factor} — {expect}' if expect else factor,
                        title=f'exposure 0x{e:03x}, gain {gain_of([0, 0, g]):.2g}×'))
    out.sort(key=lambda o: o['light'])
    if known and not clips:                 # where Auto would go
        aim = min(out, key=lambda o: abs(o['share'] - TARGET / full))
        aim['label'] += ' (Auto aims here)'
    return out


def describe(regs):
    return f'{hexs(regs)}  exposure 0x{exposure_of(regs):03x}, gain {gain_of(regs):.2f}x'


def levels(frame):
    '''Black, and the picture's 99th percentile above it (V).'''
    return ovm.black_level(frame), float(np.nanpercentile(ovm.picture(frame, ovm.WIN), 99))


def clean(changes):
    '''Settings from a request (JSON or form strings) -> typed, checked; ValueError on a bad one.'''
    out = {}
    for k, v in changes.items():
        if k not in SETTINGS:
            continue
        d = SETTINGS[k]
        v = (str(v).lower() in ('1', 'true', 'on', 'yes')) if isinstance(d, bool) else type(d)(v)
        if k in CHOICES and v not in CHOICES[k]:
            raise ValueError(f'{k}: one of {CHOICES[k]}')
        if k == 'average' and not 1 <= v <= 8:
            raise ValueError('average: 1..8')
        out[k] = v
    return out


class Camera:
    '''A thread owns the board: captures, jobs between them, pictures drawn from the averaged frame.
    Idle unless asked: captures (LEDs lit) only while a snap, a job or a viewer's lease wants them; idle
    the LEDs are off, and after SLEEP_AFTER_S the sensor sleeps. data: dark/flat, saved shots, regs.json.'''

    def __init__(self, port, data):
        self.port, self.data = port, Path(data)
        self.lock = threading.Lock()
        self.changed = threading.Condition(self.lock)   # notified when `seq` moves (the MJPEG stream waits on it)
        self.frames = deque(maxlen=8)
        self.frame = None           # the average of the last `average` frames, volts
        self.live = None            # the newest frame, its gaps from the ones before (the stream)
        self.last = None            # the newest capture's samples + meta (the raw download)
        self.seq = 0
        self.frame_at = None        # when the newest capture ended (time.time())
        self.regs = None
        self.want = self.load_want()  # the registers asked for: written again after a wake, a reset or a reconnect
        self.asleep = False
        self.leds, self.levels = self.load_light()  # the LEDs asked for (lit only while capturing), ‰ each
        self.lit = None             # what the board has (None: unknown)
        self.lit_levels = None
        self.want_until = 0.0       # captures until (monotonic): a viewer's lease
        self.count = 0              # captures done (seq also moves when a setting changes)
        self.want_count = 0         # captures until `count` gets there: a snap's, none after it
        self.active_at = time.monotonic()
        self.settings, self.white = self.load_settings()
        self.cal = self.load_cal()
        self.jobs = deque()
        self.busy = self.error = self.note = ''
        self.paused = self.capturing = False
        self.times = deque(maxlen=10)
        self.board = self.sensor = None
        self.stop = threading.Event()
        self.poke = threading.Event()   # set by a lease or a job: the idle thread goes at once
        self.imu_rec = None         # an IMU recording: its chunks, events
        self.thread = threading.Thread(target=self.run, daemon=True, name='toolcam')

    # the thread

    def open(self):
        self.board = Board(self.port)
        self.sensor = Sensor(self.board)
        self.lit = None
        self.light(False)
        self.sensor.start()

    def connect(self):
        self.open()
        if self.asleep:             # put to sleep before the reconnect: kept asleep
            self.sensor.sleep()
            return
        self.restore()

    def run(self):
        while not self.stop.is_set():
            try:
                if self.board is None:
                    self.connect()
                    self.error = ''
                if self.jobs:
                    name, fn = self.jobs.popleft()
                    self.busy, self.error = name, ''
                    try:
                        fn()
                    except Exception as e:
                        self.error = f'{name}: {e}'
                        traceback.print_exc()
                    self.busy = ''
                elif self.paused:
                    self.board.drain()
                    self.wait()
                elif self.count < self.want_count or time.monotonic() < self.want_until:
                    self.capture()
                else:
                    self.idle()
            except (serial.SerialException, OSError, BoardError) as e:
                self.error = f'{type(e).__name__}: {e}'
                if self.board is not None and not isinstance(e, BoardError):
                    self.board.close()
                    self.board = None
                time.sleep(2)

    def keep(self, seconds=LEASE_S):
        '''Captures for `seconds` more (a viewer, a snap); a sleeping sensor is woken.'''
        self.want_until = max(self.want_until, time.monotonic() + seconds)
        self.active_at = time.monotonic()
        if self.asleep:
            self.queue('wake', lambda: self.sleep(False))
        self.poke.set()

    def ask(self, n, moved=True):
        '''n new captures, and none after them (a time lease ran on into one more, LEDs lit, that the
        next snap after a move then waited out). moved: one under way began before: not counted.
        -> the `count` they end at'''
        with self.lock:
            want = self.count + n + (moved and self.capturing)
            self.want_count = max(self.want_count, want)
        self.keep(0)                # a sleeping sensor woken
        return want

    def unask(self, want):
        '''A snap over (or timed out): its captures no longer asked for, unless a later one asks more.'''
        with self.lock:
            if self.want_count == want:
                self.want_count = self.count

    def wait(self):
        '''Up to 0.1 s, less if a lease or a job comes.'''
        self.poke.wait(0.1)
        self.poke.clear()

    def idle(self):
        self.light(False)
        self.board.drain()
        if not self.asleep and time.monotonic() - self.active_at > SLEEP_AFTER_S:
            self.sleep(True)
            self.note = 'asleep (idle)'
        self.wait()

    def light(self, on):
        mask, levels = self.leds if on else 0, tuple(self.levels)
        dim = getattr(self.sensor, 'dim', False)        # the firmware takes levels
        if self.lit != mask or (dim and mask and self.lit_levels != levels):
            self.board.call('led', mask, *(levels if dim else ()))
            if mask:                # the frame being exposed was lit only in part: its lines darker
                time.sleep(LED_SETTLE_S)
            self.lit, self.lit_levels = mask, levels

    def capture(self):
        '''-> False if the frame's start wasn't found (the capture dropped).'''
        self.light(True)
        self.active_at = t0 = time.monotonic()
        self.capturing = True
        try:
            out, x, meta = self.sensor.grab()
        finally:
            self.capturing = False
        if out.get('forced'):
            self.note = 'no frame start found: too much light? (or the sensor is scrambled: reset)'
            return False
        self.note = ''
        with self.lock:
            self.frames.append(ovm.to_volts(out['frame'], 8))
            self.last = dict(x=x, regs=self.regs or [], leds=self.leds, **meta)
            self.times.append(time.monotonic() - t0)
            self.frame_at = time.time()
            self.count += 1
            self.update()
        return True

    def update(self):
        frames = list(self.frames)
        n = max(1, min(int(self.settings['average']), len(frames)))
        self.frame = ovm.average(frames[-n:]) if frames else None
        self.live = ovm.newest(frames) if frames else None
        self.seq += 1
        self.changed.notify_all()

    def queue(self, name, fn, wake=False):
        '''wake: the job needs the sensor running (captures, writes): a sleeping one is woken first.'''
        if wake and self.asleep:
            self.queue('wake', lambda: self.sleep(False))
        if not any(n == name for n, _ in self.jobs) and self.busy != name:
            self.jobs.append((name, fn))
        self.poke.set()

    def wait_job(self, name, fn, timeout=30.0, wake=False):
        '''A job run by the thread, waited for: -> its value (its error raised here).'''
        done, out = threading.Event(), {}

        def run():
            try:
                out['value'] = fn()
            except Exception as e:
                out['error'] = e
                raise
            finally:
                done.set()
        self.queue(name, run, wake)
        if not done.wait(timeout):
            raise BoardError(f'{name}: not done in {timeout:.0f} s')
        if 'error' in out:
            raise out['error']
        return out.get('value')

    # the head's MPU on the board: read and recorded by the thread (no captures meanwhile)

    def imu_read(self, n=64):
        '''-> accel x, y, z in g (the chip's axes), the mean of n reads, and its temperature.'''
        r = self.wait_job('imu read', lambda: self.board.call('imu_read', n))
        return dict(x=r['x'] / r['per_g'], y=r['y'] / r['per_g'], z=r['z'] / r['per_g'], temp=r['temp'])

    def imu_start(self, max_s=600):
        '''Streams the MPU until imu_stop (or max_s): -> once the first samples are in.'''
        if self.imu_rec and not self.imu_rec['done'].is_set():
            raise BoardError('the IMU records already')
        rec = self.imu_rec = dict(chunks=[], meta=None, started=threading.Event(), stop=threading.Event(),
                                  done=threading.Event())
        self.queue('imu', lambda: self._imu_record(rec, max_s))
        if not rec['started'].wait(10):
            rec['stop'].set()
            raise BoardError('no IMU samples: ' + (self.error or 'not started'))

    def imu_stop(self, timeout=10):
        '''-> imu_samples of the recording, + the board's meta (samples, overflow).'''
        rec = self.imu_rec
        if not rec:
            raise BoardError('the IMU is not recording')
        rec['stop'].set()
        if not rec['done'].wait(timeout):
            raise BoardError('the IMU recording did not end')
        self.imu_rec = None
        return dict(imu_samples(rec['chunks']), meta=rec['meta'])

    def _imu_record(self, rec, max_s):
        b = self.board
        try:
            self.light(False)
            b.serial.reset_input_buffer()
            b.rest = b''
            b.serial.write(f'imu({int(max_s * 1000)})\n'.encode())
            stopping = False
            while True:
                if rec['stop'].is_set() and not stopping:
                    b.serial.write(b'stop\n')     # any line ends it
                    stopping = True
                kind, data = b._line()
                if kind == 'imu':
                    body = b.serial.read(data['n'])
                    rec['chunks'].append((time.time(), data['us'], body))
                    rec['started'].set()
                elif kind == 'reply':
                    if 'error' in data:
                        raise BoardError(f"imu: {data['error']}")
                    rec['meta'] = data.get('ok')
                    return
                else:
                    b.log.append(f'{kind} {data}')
        finally:
            rec['done'].set()

    def fresh(self):
        with self.lock:
            self.frames.clear()

    # jobs (run by the thread)

    def set_leds(self, mask=None, levels=None):
        '''Which LEDs, and/or their levels (‰ each): kept over restarts.'''
        if mask is not None:
            self.leds = mask & 0xF
        if levels is not None:
            self.levels = [max(0, min(1000, int(v))) for v in levels]
        self.save_settings()
        if self.lit:                # capturing: now, else at the next capture
            self.light(True)
        self.fresh()

    def write(self, regs):
        try:
            self.sensor.write_regs(regs)
        except BoardError as e:
            if 'probe pulse' not in str(e):
                raise
            self.reboot_board()     # seen once: only a reboot of the board cleared it (2026-11-27)
            self.sensor.write_regs(regs)
        self.regs = self.want = list(regs)
        self.fresh()
        p = self.data / 'regs.json'     # kept over server restarts and unplugs (the sensor forgets them)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.want))

    def reboot_board(self, timeout=20):
        '''The board restarted (its firmware, and the sensor with its supply), then opened again.'''
        self.note = 'writes failed: rebooting the board'
        try:
            self.board.serial.write(b'reset()\n')    # no answer: it is gone
        except (serial.SerialException, OSError):
            pass
        self.board.close()
        self.board = None
        end = time.monotonic() + timeout
        time.sleep(2)
        while True:
            try:
                self.open()
                break
            except (serial.SerialException, OSError, BoardError):
                if self.board is not None:
                    self.board.close()
                    self.board = None
                if time.monotonic() > end:
                    raise BoardError('the board did not come back after a reboot')
                time.sleep(1)
        self.note = 'rebooted the board after failed writes'

    def load_want(self):
        try:
            regs = json.loads((self.data / 'regs.json').read_text())
        except (OSError, ValueError):
            return None
        return regs if isinstance(regs, list) and len(regs) == 8 else None

    def restore(self, lost=False):
        '''The registers asked for, if the sensor lost them. lost: known lost (a wake, a reset), written
        without reading them first; else read, and written if they differ.'''
        if not lost:
            self.regs = self.sensor.read_regs()
        if self.want and (lost or self.regs != self.want):
            self.write(self.want)
        elif lost:
            self.regs = self.sensor.read_regs()

    def sleep(self, on=True):
        '''Asleep: no captures, the sensor powered down (it forgets its registers). Awake: woken, registers restored.'''
        if on:
            self.paused = True
            self.sensor.sleep()
            self.asleep = True
            self.regs = None        # forgotten: power-up values once woken
            self.fresh()
            self.note = 'asleep'
            return
        self.sensor.start()
        self.asleep = self.paused = False   # capturing again even if the restore fails (the error says so)
        self.note = ''
        self.restore(lost=True)

    def set_regs(self, exposure=None, gain=None):
        regs = self.regs or self.sensor.read_regs()
        if not regs:
            raise BoardError('no read-back: reset the sensor')
        if exposure is not None:
            regs = with_exposure(regs, max(0, min(0x1FF, int(exposure))))
        if gain is not None:
            regs = list(regs)
            regs[2] = int(gain) & 0xFF
        self.write(regs)

    def reset_sensor(self):
        self.sensor.reset()
        self.regs = None
        self.fresh()
        self.restore(lost=True)

    def auto_exposure(self, steps=8):
        '''Toward TARGET, a capture a step. The lit LEDs' level is instant (no register write) and light
        costs no noise, gain does: too dark, the LEDs up to 1000 ‰ first, then exposure, then gain; too
        bright, the gain down to 1x first, then the LEDs to LED_MIN, then exposure (exposure_plan does
        the registers). The LEDs only while they move the picture as much as their level (the room light
        may outweigh them). As the P4, but gain before light when too bright.'''
        led = bool(getattr(self.sensor, 'dim', False) and self.leds)
        last = None
        for _ in range(steps):
            self.fresh()
            if not self.capture() or self.frame is None:     # else the frame before it, stale
                raise BoardError('no frame: too much light? Dim it, then try again')
            black, hi = levels(self.frame)
            if last:                # did the picture follow the LEDs?
                h0, l0, l1 = last
                led = abs(np.log(max(hi, 1e-3) / max(h0, 1e-3))) >= 0.5 * abs(np.log(l1 / l0))
                last = None
            r = 0.5 if hi > 1.4 else TARGET / max(hi, 0.02)
            if abs(r - 1) <= 0.15:
                return
            lit = [k for k in range(4) if self.leds >> k & 1]
            lv = max(self.levels[k] for k in lit) if lit else 0
            new = max(LED_MIN, min(1000, round(lv * min(max(r, 0.5), 2)))) if lv else 0
            if led and new != lv and (r > 1 or not self.regs or gain_of(self.regs) <= 1):
                self.set_leds(levels=[max(1, round(v * new / lv)) if k in lit else v
                                      for k, v in enumerate(self.levels)])     # their ratios kept
                last = (hi, lv, new)
                continue
            regs = exposure_plan(self.regs, hi)
            if regs is None:
                return
            self.write(regs)

    def white_ref(self):
        with self.lock:
            if self.frame is None:
                raise BoardError('no frame yet')
            m = np.nanmedian(ovm.color(self.frame, (1, 1, 1))[20:180, 20:190].reshape(-1, 3), 0)
        self.white = [float(m[1] / max(v, 1e-6)) for v in m]
        self.settings['white'] = 'reference'
        self.save_settings()

    # settings: kept in <data>/settings.json with the white reference

    def load_settings(self):
        try:
            got = json.loads((self.data / 'settings.json').read_text())
        except (OSError, ValueError):
            got = {}
        settings = dict(SETTINGS)
        try:
            settings.update(clean(got.get('settings', {})))
        except (TypeError, ValueError):
            pass
        white = got.get('white')
        return settings, white if isinstance(white, list) and len(white) == 3 else None

    def load_light(self):
        '''The LEDs and their levels asked for last (all on, full, if none).'''
        try:
            got = json.loads((self.data / 'settings.json').read_text())['light']
            levels = [max(0, min(1000, int(v))) for v in got['levels']]
            if len(levels) == 4:
                return int(got['mask']) & 0xF, levels
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return 0xF, [1000] * 4

    def save_settings(self):
        '''The settings, the white reference and the light.'''
        p = self.data / 'settings.json'
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({'settings': self.settings, 'white': self.white,
                                 'light': {'mask': self.leds, 'levels': self.levels}}))

    def set_settings(self, changes):
        '''Some settings (bad values raise ValueError); a mode first sets its own, then the rest.'''
        changes = clean(changes)
        if 'mode' in changes:
            self.settings.update(MODES[changes['mode']])
        self.settings.update(changes)
        self.save_settings()
        with self.lock:
            self.update()

    def calib(self, what):
        '''8 captures averaged as the dark (lens covered) or flat (an even light) frame; with both: the fixed pattern.'''
        self.fresh()
        for _ in range(8):
            self.capture()
        with self.lock:
            frame = ovm.average(list(self.frames))
        d = self.data / 'calib'
        d.mkdir(parents=True, exist_ok=True)
        np.save(d / f'{what}.npy', frame)
        np.save(d / f'{what}-regs.npy', np.array(self.regs or []))
        note = [f'{what}: stripes {ovm.stripes(frame) * 1000:.1f} mV, regs {hexs(self.regs)}']
        if all((d / f'{w}.npy').exists() for w in ('dark', 'flat')):
            dark, flat = (np.load(d / f'{w}.npy') for w in ('dark', 'flat'))
            cal = ovm.calibration(dark, flat)
            np.savez(d / 'calib.npz', regs=np.load(d / 'flat-regs.npy'), **cal)
            self.cal = self.load_cal()
            note.append(f'flat stripes -> {ovm.stripes(ovm.calibrate(flat, cal)) * 1000:.1f} mV')
        else:
            note.append('now the other one (dark: the lens covered, flat: an even light)')
        self.note = ' · '.join(note)

    def load_cal(self):
        p = self.data / 'calib' / 'calib.npz'
        if not p.exists():
            return None
        z = np.load(p)
        return dict(dark=z['dark'], gain=z['gain'], black=float(z['black']), regs=z['regs'].tolist())

    def save(self, name=None):
        '''The newest capture's samples + the averaged frame + the pictures -> data/shots. -> the files' stem.'''
        with self.lock:
            last, frame = self.last, self.frame
        if frame is None:
            raise BoardError('no frame yet')
        d = self.data / 'shots'
        d.mkdir(parents=True, exist_ok=True)
        stem = d / (name or time.strftime('%Y%m%d-%H%M%S'))
        np.savez(f'{stem}-raw.npz', **last)
        np.save(f'{stem}-frame.npy', frame)
        for view in ('color', 'frame'):
            Path(f'{stem}-{view}.png').write_bytes(self.render(view, frame=frame))
        self.note = f'saved {stem}-*'
        return str(stem)

    # pictures

    def render(self, view=None, fmt='PNG', quality=90, frame=None, live=False):
        '''live: the newest frame (a capture behind), not the average of `average` (that many behind).'''
        if frame is None:
            with self.lock:
                frame = self.live if live else self.frame
        if frame is None:
            return None
        s = self.settings
        view = view or s['view']
        if view == 'frame':                 # the whole frame as sampled: markers, blanking, the read-back
            a, b = np.nanpercentile(frame, [0.5, 99.5])
            img = np.nan_to_num(np.clip((frame - a) / max(b - a, 1e-9), 0, 1)) * 255
            im = Image.fromarray(img.astype(np.uint8))
        elif view == 'mosaic':              # the Bayer mosaic, linear, no white balance
            m = ovm.mosaic(frame)
            b = np.nanpercentile(m, 99.5)       # every channel (a [::2, ::2] sample is the B sites only)
            im = Image.fromarray((np.nan_to_num(np.clip(m / max(b, 1e-9), 0, 1)) * 255).astype(np.uint8))
        else:
            if self.cal and s['calibrated']:
                frame = ovm.calibrate(frame, self.cal)
            gains = self.white if s['white'] == 'reference' and self.white else None
            half = s['resolution'] == 'half'
            if view == 'marks':
                img = ovm.luma(ovm.mosaic(frame), gains)
            else:
                rgb = ovm.color(frame, gains) if half else ovm.demosaic(ovm.mosaic(frame), gains)
                img = np.nanmean(rgb, -1) if view == 'grey' else ovm.vivid(rgb, s['saturation'], 3 if half else 5)
            img = ovm.sharpen(img, s['sharpen'])
            b = np.nanpercentile(img if img.ndim == 2 else np.nanmean(img, -1), 99.5)
            img = (ovm.srgb(img / max(b, 1e-9)) ** s['gamma'] * 255).astype(np.uint8)
            im = Image.fromarray(img, 'L' if img.ndim == 2 else 'RGB')
        if view != 'frame':                 # as mounted: turned, mirrored
            if s['flip']:
                im = im.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            if s['rotate']:
                im = im.rotate(-s['rotate'], expand=True)       # clockwise
        buf = io.BytesIO()
        im.save(buf, fmt, **({'quality': quality} if fmt == 'JPEG' else {}))
        return buf.getvalue()

    def why_still(self):
        '''Why no new frames come (a viewer's card), or None while they do.'''
        if self.error:
            return f'error: {self.error}'
        if self.board is None:
            return 'not connected'
        if self.busy == 'imu' or (self.imu_rec and not self.imu_rec['done'].is_set()):
            return 'IMU recording: camera paused'
        if self.busy:
            return f'{self.busy}…'
        if self.asleep:
            return 'asleep: a snap or Live wakes it (~5 s)'
        if self.paused:
            return 'paused'
        return None

    def card(self, body, text, fmt='JPEG', quality=85):
        '''A rendered picture (or none) dimmed, `text` and the frame's age over it.'''
        im = Image.open(io.BytesIO(body)).convert('RGB') if body else Image.new('RGB', (408, 404), (40, 40, 40))
        im = ImageEnhance.Brightness(im).enhance(0.35)
        d = ImageDraw.Draw(im)
        try:
            font = ImageFont.load_default(size=18)
        except TypeError:                   # Pillow < 10.1: one size
            font = ImageFont.load_default()
        lines = [text]
        if self.frame_at:
            age = time.time() - self.frame_at
            lines.append('last frame ' + (f'{age:.0f} s' if age < 120 else f'{age / 60:.0f} min') + ' ago')
        y = im.height // 2 - 14 * len(lines)
        for line in lines:
            w = d.textlength(line, font=font)
            d.text(((im.width - w) / 2, y), line, fill=(255, 255, 255), font=font)
            y += 28
        buf = io.BytesIO()
        im.save(buf, fmt, **({'quality': quality} if fmt == 'JPEG' else {}))
        return buf.getvalue()

    def state(self):
        with self.lock:
            frame, n = self.frame, len(self.frames)
        black, hi = levels(frame) if frame is not None else (None, None)
        if frame is not None:
            (r0, r1), (c0, c1) = ovm.WIN['rows'], ovm.WIN['cols']
            win = frame[r0:r1, c0:c1]
            filled = float(np.mean(~np.isnan(win)))
            clipped = float(np.mean(np.nan_to_num(win) > SAT_V))
        else:
            filled = clipped = None
        return {
            'port': self.port, 'seq': self.seq, 'busy': self.busy, 'error': self.error, 'note': self.note,
            'paused': self.paused, 'asleep': self.asleep, 'connected': self.board is not None,
            'regs': hexs(self.regs) if self.regs else None,
            'exposure': exposure_of(self.regs) if self.regs else None,
            'gain': gain_of(self.regs) if self.regs else None,
            'leds': self.leds, 'levels': self.levels, 'dim': bool(getattr(self.sensor, 'dim', False)),
            'lit': bool(self.lit), 'live': time.monotonic() < self.want_until,
            'black': black, 'top': hi, 'frames': n, 'filled': filled, 'clipped': clipped, 'capturing': self.capturing,
            'ladder': ladder(self.regs, hi, black, clipped or 0.0), 'frame_at': self.frame_at,
            'capture_s': sum(self.times) / len(self.times) if self.times else None,
            'settings': self.settings, 'white': self.white, 'views': VIEWS, 'modes': MODES, 'choices': CHOICES,
            'cal': {'regs': hexs(self.cal['regs']), 'same': self.cal['regs'] == self.regs} if self.cal else None,
            'board_log': list(self.board.log)[-5:] if self.board else [],
            'still': self.why_still(), 'imu': bool(self.imu_rec and not self.imu_rec['done'].is_set()),
        }
