# Limn - LIT, the head's load cell board, on its own USB serial; and its Qwiic I2C (LitBus)
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# LIT (micropython/limn_lit.py) streams `data` lines of kind 6: [flags, milligrams, raw, ..],
# + = pushing the pen up. It answers tare() / threshold() with `log` lines and arm(lit) with
# an `armed` line. Its touch line (an NPN into a Klipper endstop) is what a probe uses; this
# file is the host side: the force for the UI, tare / arm / threshold, the debug lines, and the
# force log (each sample with where the toolhead was, from Klipper's trapq).
import collections
import json
import logging
import os
import re
import time

from .dock import Dock

READ_INTERVAL = 0.01    # s: samples are stamped when read
KIND_LOAD = 6
TOUCH, ARMED, CAL, SUM_OK, TARING, RAIL = 0x01, 0x02, 0x04, 0x08, 0x20, 0x40     # micropython/lib/link.py LOAD_*
TRIP = 0x80             # limn_lit.py LOAD_TRIP: a trip mode (trip()) latched
SPS = 600               # LIT's ADC: raw samples are numbered at this rate
STREAM_HZ = 25          # LIT's own default
LOG_HZ = 100            # while a log runs (one mains period averaged per sample: ~25 Hz of bandwidth)
RECENT = 2.0            # s of samples kept for the UI and the debug lines
REPLY_TIMEOUT = 3.0
RESET_WAIT = 12.0       # s: LIT's reset() -> USB back, booted, tared (~3 s)


class Lit:

    def __init__(self, reactor, port, say, log_dir='~/printer_data/logs/limn-cell'):
        self.reactor = reactor
        self.say = say
        self.link = Dock(reactor, port, say=say, interval=READ_INTERVAL, name='LIT')
        self.link.on('data', self._on_data)
        self.link.on('log', self._on_log)
        self.link.on('armed', self._on_armed)
        self.link.on('i2c', self._on_i2c)
        self.log_dir = os.path.expanduser(log_dir)
        self.recent = collections.deque()       # (eventtime, grams, flags)
        self.flags = 0
        self.touches = 0            # TOUCH's rising edges: the UI sees touches shorter than its updates
        self.grams = None
        self.at = 0.0
        self.armed_reply = None
        self.logs = collections.deque(maxlen=20)        # LIT's own log lines, the last few
        self.nlogs = 0                                  #   and how many came in all
        self.debug_every = 0.0
        self.debug_timer = None
        self.log = None             # the force log while one runs: {'file', 'path', 'n', 'where'}
        self.i2c_replies = {}       # request id -> its `i2c` line
        self._i2c_id = 0
        self._i2c_busy = False      # one transaction on the bus at a time
        self._i2c_waiting = None    # its request id
        self.on_sample = None       # callback(grams) on every good sample: the host's crash watch
        self.on_rail = None         # callback(seconds) on every railed one (LIT can't read the force)
        self.rails = 0              # rails seen (LOAD_RAIL rising): a probe during one is no probe
        self.rail_since = None
        self.resetting = False      # reset(): the crash watch skips LIT until it streams again
        self.raw_on = False         # raw(on): each frame carries LIT's samples since the last, numbered
        self.raw_last = None        # (eventtime, number) of the newest raw sample
        self.sinks = []             # callback(row) for each sample: [t, g, flags, n or None] (the API dump)

    # -- the stream -------------------------------------------------------

    def connect(self):
        '''Opens the port. LIT only talks to a host that talked to it: tell it the stream rate.'''
        was = self.link.connected
        ok = self.link.connect()
        if ok and not was:
            self.rate(STREAM_HZ if not self.log and not self.sinks else LOG_HZ)
            if self.raw_on:
                self.link.send('raw(on)')       # a LIT that restarted starts with it off
        return ok

    def _on_data(self, data):
        if not isinstance(data, dict) or data.get('kind') != KIND_LOAD or data.get('hop', 0) != 0:
            return
        flags, mg = data['values'][0], data['values'][1]
        now = self.reactor.monotonic()
        self.touches += bool(flags & TOUCH and not self.flags & TOUCH)
        if flags & RAIL and (self.rail_since is None or not self.flags & RAIL):
            self.rails += 1
            self.rail_since = now
        elif not flags & RAIL:
            self.rail_since = None
        self.flags, self.grams, self.at = flags, mg / 1000.0, now
        self.recent.append((now, self.grams, flags))
        while self.recent and self.recent[0][0] < now - RECENT:
            self.recent.popleft()
        batch = data['values'][3] if len(data['values']) > 3 else None
        if self.raw_on and batch:
            self._raw_rows(now, flags, batch)
        else:
            if self.log and not self.log.get('raw'):
                self._log_sample(now, self.grams, flags)
            for sink in self.sinks:
                sink([now, self.grams, flags, None])
        if self.resetting:
            self._fresh = self._fresh or not flags & (TARING | RAIL)
        elif flags & RAIL:
            if self.on_rail:
                self.on_rail(now - self.rail_since)
        elif self.on_sample and not flags & TARING:
            self.on_sample(self.grams)

    def _raw_rows(self, now, flags, batch):
        '''A frame's raw samples ([[mg, number], ..], oldest first): each stamped from its number, the
        newest at the frame's read time (USB adds a few ms to all: the spacing is LIT's own clock).'''
        last_n = batch[-1][1]
        for mg, n in batch:
            back = ((last_n - n) & 0x0FFFFFF) / SPS
            row = [now - back, mg / 1000.0, flags, n]
            if self.log and self.log.get('raw'):
                self._log_sample(row[0], row[1], flags, n)
            for sink in self.sinks:
                sink(row)
        self.raw_last = (now, last_n)

    def _on_log(self, data):
        text = data.get('text', '') if isinstance(data, dict) else str(data)
        if text.startswith('tune>>'):
            logging.info("[Buzzer] LIT %s", text[6:])
        elif text.startswith(('rail>>', 'adc>>', 'tare>>failed')):
            logging.info("[LIT] %s", text.replace('>>', ' ', 1))     # rails: the cell's wiring (2026-11-19)
        self.logs.append(text)
        self.nlogs += 1

    def _on_armed(self, data):
        self.armed_reply = bool(data.get('armed')) if isinstance(data, dict) else False

    def mean(self, seconds=0.25):
        '''Mean grams over the last `seconds` (not while taring); None without samples.'''
        since = self.reactor.monotonic() - seconds
        g = [s[1] for s in self.recent if s[0] >= since and not s[2] & TARING]
        return sum(g) / len(g) if g else None

    # -- commands to LIT --------------------------------------------------

    def _wait_log(self, cmd, prefix, timeout=REPLY_TIMEOUT):
        '''Sends cmd, waits (letting Klipper run) for LIT's `prefix>>..` log line, returns its text.'''
        n0 = self.nlogs
        self.link.send(cmd)
        end = self.reactor.monotonic() + timeout
        while True:
            new = min(self.nlogs - n0, len(self.logs))
            for text in list(self.logs)[len(self.logs) - new:]:
                if text.startswith(prefix + '>>'):
                    return text[len(prefix) + 2:]
            now = self.reactor.monotonic()
            if now >= end:
                raise TimeoutError(f"LIT: no {prefix} reply to {cmd}")
            self.reactor.pause(now + READ_INTERVAL)

    def tare(self):
        reply = self._wait_log('tare()', 'tare')
        if reply.startswith('failed'):
            raise RuntimeError(f"LIT tare {reply}")
        return reply

    def arm(self, timeout=REPLY_TIMEOUT):
        '''Tare, then arm the touch line (LIT does both: arm(lit)). False: not armed.'''
        self.armed_reply = None
        self.link.send('arm(lit)')
        end = self.reactor.monotonic() + timeout
        while self.armed_reply is None:
            now = self.reactor.monotonic()
            if now >= end:
                raise TimeoutError("LIT: no armed reply")
            self.reactor.pause(now + READ_INTERVAL)
        return self.armed_reply

    def tune(self, address, delay, notes):
        '''Notes LIT plays on its own clock (its tune()): [(Hz, ms, at ms)] from `delay` s from
        now. In lines under LIT's 1024 bytes, each with its own delay.'''
        if not self.link.connected:
            raise OSError("LIT: not connected")
        start = self.reactor.monotonic() + delay
        items = [f'{round(hz)}:{int(ms)}:{int(at)}' for hz, ms, at in notes]
        while items:
            head = f'tune({address},{round((start - self.reactor.monotonic()) * 1000)}'
            line = []
            while items and len(head) + sum(len(i) + 1 for i in line) + len(items[0]) < 900:
                line.append(items.pop(0))
            self.link.send(head + ''.join(',' + i for i in line) + ')')

    def px(self, first=0, colors=None):
        '''The indockator strip behind LIT's status pixel: colors (hex RRGGBB) from strip pixel
        `first`; colors None: all off. LIT caps them at 0.2.'''
        if colors is None:
            return self._wait_log('px(off)', 'px')
        bad = [c for c in colors if not re.fullmatch(r'[0-9a-fA-F]{6}', c)]
        if bad or not colors:
            raise ValueError(f"LIT px: colours are RRGGBB hex, not {bad or 'none'}")
        return self._wait_log(f"px({int(first)},{','.join(colors)})", 'px')

    def servo(self, us, ms):
        '''One timed pulse train on LIT's GP3 (the beam slide's servo, continuous: us sets speed and
        direction), then PWM off. LIT clamps us to 500-2500 and ms to 3000.'''
        return self._wait_log(f'servo({int(us)},{int(ms)})', 'servo')

    def threshold(self, grams, release=None, negative=None):
        '''LIT's touch line trips over `grams` (+ = the pen pushed up), lets go under `release`
        (0.7 x), and with `negative` on a pull under -negative too (None: LIT's node default, + only).'''
        args = [grams] + ([grams * 0.7 if release is None else release, negative] if negative is not None
                          else [] if release is None else [release])
        reply = self._wait_log(f"threshold({','.join(f'{a:g}' for a in args)})", 'threshold')
        if reply.startswith('refused'):
            raise ValueError(f"LIT threshold {reply}")
        return reply

    def reset(self):
        '''LIT's reset(): the MCU restarts (its USB goes and comes back), reads its saved threshold and
        calibration, tares on boot. For a LIT in a bad state (2026-11-19: 7539 g stuck after a crash,
        the crash watch shut each restart down on its first sample). Its samples don't reach the crash
        watch until one after the boot's tare. -> True once it streams again.'''
        self.resetting, self._fresh = True, False
        try:
            self.link.send('reset()')
        except ConnectionError:
            pass                    # not there: maybe it is restarting already
        self.link.disconnect()
        now = self.reactor.monotonic()
        end = now + RESET_WAIT
        self.reactor.pause(now + 1.0)
        try:
            while self.reactor.monotonic() < end:
                if self.link.connected or self.connect_quiet():
                    if self._fresh:
                        return True
                now = self.reactor.monotonic()
                self.reactor.pause(now + 0.25)
            return False
        finally:
            self.resetting = False

    def connect_quiet(self):
        '''connect() without the "Unable to connect" line every try while LIT restarts.'''
        say, self.link.say = self.link.say, logging.info
        try:
            return self.connect()
        finally:
            self.link.say = say

    def rate(self, hz):
        self.link.send(f'rate({hz})')

    def trip(self, mode, *values):
        '''LIT's trip mode for its touch line (limn_lit.py trip()): ('off'), ('band', lo, hi),
        ('pierce', min, drop, flat_ms[, rise[, max]]): latched once it trips, until off or an arm.'''
        reply = self._wait_log(f"trip({','.join([mode] + [f'{v:g}' for v in values])})", 'trip')
        if reply.startswith('refused'):
            raise ValueError(f"LIT trip {reply}")
        return reply

    def raw(self, on):
        '''Each stream frame carries LIT's samples (600/s, unaveraged) since the last.'''
        reply = self._wait_log(f"raw({'on' if on else 'off'})", 'raw')
        self.raw_on = reply == 'on'
        return self.raw_on

    def tool(self):
        '''The carried tool's ID line (GP26): ('none'|'passive'|'id', adc). 'none' is open: a slotted
        tool or no tool; a resistor to GND across the pogo pins reads 'passive' or 'id'.'''
        reply = self._wait_log('tool()', 'tool')          # "passive (adc 1234)"
        kind, _, rest = reply.partition(' (adc ')
        return kind.strip(), int(rest.rstrip(')') or 0) if rest else None

    # -- the Qwiic port ---------------------------------------------------

    def _on_i2c(self, data):
        '''Only the reply in flight (or a scan's): a late one to a request that timed out would sit
        here until the ids came round (9999) and answer another request (2026-11-21 shutdown).'''
        if isinstance(data, dict) and str(data.get('id')) in (self._i2c_waiting, 'scan'):
            self.i2c_replies[str(data['id'])] = data

    def i2c(self, addr, *parts, timeout=REPLY_TIMEOUT, bus_timeout_us=None):
        '''One I2C transaction on LIT's Qwiic port, as i2c.Bus.transfer: each part bytes to write
        or a count to read -> [bytes read]. bus_timeout_us: LIT's I2C timeout for this one (None:
        its default). Raises OSError (the bus or LIT not answering).'''
        if not self.link.connected:
            raise OSError("LIT: not connected")
        end = self.reactor.monotonic() + timeout
        while self._i2c_busy:
            now = self.reactor.monotonic()
            if now >= end:
                raise OSError("LIT: the I2C bus stays busy")
            self.reactor.pause(now + READ_INTERVAL / 4)
        self._i2c_busy = True
        try:
            self._i2c_id = self._i2c_id % 9999 + 1
            rid = self._i2c_waiting = str(self._i2c_id)
            cmd = [rid, str(addr)] + ([f't{int(bus_timeout_us)}'] if bus_timeout_us else []) \
                + [f'r{p}' if isinstance(p, int) else 'w' + bytes(p).hex() for p in parts]
            self.link.send(f"i2c({','.join(cmd)})")
            while rid not in self.i2c_replies:
                now = self.reactor.monotonic()
                if now >= end:
                    raise OSError(f"LIT: no I2C reply (0x{addr:02x})")
                self.reactor.pause(now + READ_INTERVAL / 4)
            reply = self.i2c_replies.pop(rid)
        finally:
            self._i2c_busy = False
            self._i2c_waiting = None
        if not reply.get('ok'):
            raise OSError(f"LIT I2C 0x{addr:02x}: {reply.get('error')}")
        data = reply.get('data', [])
        reads = [p for p in parts if isinstance(p, int)]
        if len(data) != len(reads) or any(len(h) != 2 * n for h, n in zip(data, reads)):
            raise OSError(f"LIT I2C 0x{addr:02x}: {data} back for reads of {reads}")
        return [bytes.fromhex(h) for h in data]

    def i2c_probe(self, skip=()):
        '''The addresses answering a 1-byte read, `skip` left alone. Unlike i2c_scan (LIT's
        scan(): zero-length writes, bit-banged on the RP2040), safe near the PN532: one of those
        probes left it holding SCL low until a power cycle (2026-11-19 10:14, 2026-11-08 too).'''
        found = []
        for addr in range(0x08, 0x78):
            if addr in skip:
                continue
            try:
                self.i2c(addr, 1)
                found.append(addr)
            except OSError as e:
                if 'OSError(110' in str(e) or not self.link.connected:
                    raise OSError(f"LIT I2C: the bus is stuck at 0x{addr:02x} ({e})")
        return found

    def i2c_scan(self, timeout=REPLY_TIMEOUT):
        '''The addresses answering on the Qwiic port (LIT's scan(): it probes every address).'''
        self.i2c_replies.pop('scan', None)
        self.link.send('i2c_scan(scan)')
        end = self.reactor.monotonic() + timeout
        while 'scan' not in self.i2c_replies:
            now = self.reactor.monotonic()
            if now >= end:
                raise OSError("LIT: no I2C scan reply")
            self.reactor.pause(now + READ_INTERVAL)
        reply = self.i2c_replies.pop('scan')
        if not reply.get('ok'):
            lines = ''.join(f", {k} {'high' if reply[k] else 'LOW'}" for k in ('sda', 'scl') if k in reply)
            raise OSError(f"LIT I2C scan: {reply.get('error')}{lines}")
        return reply.get('scan', [])

    # -- debug lines ------------------------------------------------------

    def debug(self, every):
        '''Every `every` s a console line with the force; 0: off.'''
        self.debug_every = every
        if self.debug_timer:
            self.reactor.unregister_timer(self.debug_timer)
            self.debug_timer = None
        if every > 0:
            self.debug_timer = self.reactor.register_timer(self._debug_line, self.reactor.NOW)

    def _debug_line(self, eventtime):
        g = self.mean(min(self.debug_every, 0.5))
        if g is None:
            self.say("[LIT] no samples")
        else:
            lo = min(s[1] for s in self.recent if s[0] >= eventtime - self.debug_every)
            hi = max(s[1] for s in self.recent if s[0] >= eventtime - self.debug_every)
            self.say(f"[LIT] {g:+7.2f} g  ({lo:+.1f}..{hi:+.1f}){self._flag_text()}")
        return eventtime + self.debug_every

    def _flag_text(self):
        f = self.flags
        return ''.join(t for bit, t in ((TOUCH, ' TOUCH'), (ARMED, ' armed'), (TARING, ' taring'), (RAIL, ' RAILED'))
                       if f & bit) + \
            ('' if f & SUM_OK else ' ADC-FAULT')

    # -- the force log ----------------------------------------------------

    def log_start(self, name, where, raw=False):
        '''Each sample to <log_dir>/<name>.jsonl with `where(eventtime)` -> (x, y, z, v) or None.
        raw: LIT's own samples (600/s, unaveraged, numbered: a row more, `n`), not the frames' means.'''
        if self.log:
            self.log_stop()
        os.makedirs(self.log_dir, exist_ok=True)
        path = os.path.join(self.log_dir, f'{name}.jsonl')
        f = open(path, 'w')
        f.write(json.dumps({'started': time.time(), 'monotonic': self.reactor.monotonic(), 'raw': raw,
                            'row': ['t', 'g', 'flags', 'x', 'y', 'z', 'v'] + (['n'] if raw else [])}) + '\n')
        self.log = {'file': f, 'path': path, 'n': 0, 'where': where, 'raw': raw}
        self.rate(LOG_HZ)
        if raw:
            self.raw(True)
        return path

    def _log_sample(self, now, grams, flags, n=None):
        log = self.log
        pos = log['where'](now)
        row = [round(now, 4), round(grams, 3), flags] + ([round(v, 4) for v in pos] if pos else [None] * 4)
        if n is not None:
            row.append(n)
        log['file'].write(json.dumps(row) + '\n')
        log['n'] += 1

    def log_stop(self):
        log, self.log = self.log, None
        if not log:
            return None
        log['file'].close()
        if log.get('raw') and not self.sinks:
            self.raw(False)
        self.rate(STREAM_HZ if not self.sinks else LOG_HZ)
        return log['path'], log['n']

    def status(self, eventtime):
        g = self.mean()
        return {
            'connected': self.link.connected,
            'grams': None if g is None else round(g, 2),
            'age': round(eventtime - self.at, 2) if self.at else None,
            'touch': bool(self.flags & TOUCH),
            'touches': self.touches,
            'taring': bool(self.flags & TARING),
            'armed': bool(self.flags & ARMED),
            'calibrated': bool(self.flags & CAL),
            'adc_ok': bool(self.flags & SUM_OK),
            'railed': bool(self.flags & RAIL),
            'rails': self.rails,
            'debug': self.debug_every,
            'logging': self.log['path'] if self.log else None,
            'tripped': bool(self.flags & TRIP),
            'raw': self.raw_on,
        }


# LIT's I2C timeout per device, µs: the PN532 stretches the clock while it wakes; cut off mid-byte
# by the default 25 ms it held the bus until a power cycle (2026-11-08, twice at startup).
SLOW_DEVICES = {0x24: 250000}


class LitBus:
    '''LIT's Qwiic port as an i2c.Bus: the holders' MCP23017 and the PN532 work over it unchanged.'''

    def __init__(self, lit, slow=None):
        self.lit = lit
        self.slow = SLOW_DEVICES if slow is None else slow

    def open(self):
        pass

    def close(self):
        pass

    def transfer(self, addr, *parts):
        return self.lit.i2c(addr, *parts, bus_timeout_us=self.slow.get(addr))


# The Modulino buzzer on the Qwiic port: 8 bytes, the frequency and the length in ms (uint32, LE)
BUZZER_ADDRESS = 0x1E


def tone(lit, freq, ms, address=BUZZER_ADDRESS):
    lit.i2c(address, int(freq).to_bytes(4, 'little') + int(ms).to_bytes(4, 'little'))


def set_address(lit, new, address=BUZZER_ADDRESS):
    '''A Modulino moves with 40 bytes: 'CF', then the new address doubled. It resets at once,
    so this write may report an error even when it worked: scan afterwards.'''
    lit.i2c(address, b'CF' + bytes([new * 2]) + bytes(37))
