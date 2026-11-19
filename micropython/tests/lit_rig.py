# Runs limn_lit.py (LIT's firmware) in this process on a virtual clock, with fakes for the RP2040
# and the parts around it that a test can break: the ADS1220 (force, noise, rails, glitches, a
# stall, registers that change, missing), the Qwiic bus (devices that time out or NAK, a held
# bus), the bed's ID resistor. The DRDY IRQ runs at each conversion, between main-loop passes
# or inside them (sleeps, I2C timeouts), held off while the firmware disables IRQs.
#
#   rig = Rig()                 # booted, tared, streaming
#   rig.adc.grams = 12          # the bed pushes the pen up
#   rig.run(50)                 # ms of main loop, a pass every loop_us
#   assert rig.touched
import importlib.util
import json
import os
import random
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
MP = os.path.dirname(HERE)
LIB = os.path.join(MP, 'lib')
FIRMWARE = os.path.join(MP, 'limn_lit.py')
NODE = json.load(open(os.path.join(MP, 'nodes', 'lit.json')))

PERIOD = 1 << 30            # MicroPython's ticks_ms / ticks_us wrap here


class Reset(Exception):
    '''machine.reset(), or the watchdog biting.'''


class Clock:
    def __init__(self, rig, start_ms):
        self.rig = rig
        self.us = start_ms * 1000

    def ticks_ms(self):
        return self.us // 1000 % PERIOD

    def ticks_us(self):
        return self.us % PERIOD

    @staticmethod
    def ticks_diff(a, b):
        return (a - b + PERIOD // 2) % PERIOD - PERIOD // 2

    @staticmethod
    def ticks_add(a, b):
        return (a + b) % PERIOD

    def sleep_us(self, us):
        self.rig.elapse(us)

    def sleep_ms(self, ms):
        self.rig.elapse(ms * 1000)

    def sleep(self, s):
        self.rig.elapse(int(s * 1e6))

    def time(self):
        return self.us / 1e6


class FakeADS1220:
    '''Registers as the datasheet, continuous conversions at the rate in REG1, a 24 bit two's
    complement result: tare - grams x k (+ = the bed pushing the pen up, LIT's sign -1).
    Faults: rail = +1 / -1 (full scale), glitches (raws for the next conversions), stopped (no
    DRDY), missing (reads all ones), regs changed by poke().'''
    RATES = (20, 45, 90, 175, 330, 600, 1000)
    FULL = (1 << 23) - 1

    def __init__(self, rig, k, zero=350000, noise=150, seed=1):
        self.rig = rig
        self.k = k                  # counts per gram, as the firmware's calibration
        self.zero = zero            # raw with no force
        self.noise = noise          # counts rms
        self.grams = 0.0
        self.drift = 0.0            # counts added to zero (slow drift)
        self.rail = 0
        self.glitches = []
        self.stopped = False
        self.missing = False
        self.regs = [0, 0, 0, 0]
        self.running = False
        self.next_us = None         # the next conversion
        self.data = 0
        self.conversions = 0
        self.rand = random.Random(seed)
        self._rreg = None

    def poke(self, reg, value):
        '''A register changed behind the firmware's back (a glitch on the bus, a brown-out).'''
        self.regs[reg] = value

    def period_us(self):
        return 1e6 / self.RATES[self.regs[1] >> 5 & 7]

    def raw(self):
        if self.glitches:
            return self.glitches.pop(0)
        if self.rail:
            return self.FULL if self.rail > 0 else -self.FULL - 1
        v = self.zero + self.drift - self.grams * self.k + self.rand.gauss(0, self.noise)
        return max(-self.FULL - 1, min(self.FULL, int(v)))

    def due(self, until_us):
        '''Conversion times up to until_us; each sets the data and makes DRDY fall.'''
        if self.stopped or self.missing:
            if self.running:
                self.next_us = max(self.next_us, until_us)     # no catch-up burst afterwards
            return
        while self.running and self.next_us <= until_us:
            t = self.next_us
            self.next_us += self.period_us()
            yield t

    def convert(self):
        self.data = self.raw()
        self.conversions += 1

    # SPI, CS low for the whole transfer
    def transfer(self, out, n_in):
        if self.missing:
            return b'\xff' * n_in
        if out:
            cmd = out[0]
            if cmd & 0xFE == 0x06:
                self.regs, self.running = [0, 0, 0, 0], False
            elif cmd & 0xFE == 0x08:
                self.running = True
                self.next_us = self.rig.clock.us + self.period_us()
            elif cmd & 0xF0 == 0x20:
                self._rreg = (cmd >> 2 & 3, (cmd & 3) + 1)
            elif cmd & 0xF0 == 0x40:
                first, n = cmd >> 2 & 3, (cmd & 3) + 1
                for i, b in enumerate(out[1:1 + n]):
                    self.regs[first + i] = b
                if self.running:                    # a WREG restarts the conversion
                    self.next_us = self.rig.clock.us + self.period_us()
        if not n_in:
            return b''
        if self._rreg:
            first, n = self._rreg
            self._rreg = None
            return bytes(self.regs[first:first + n])[:n_in]
        v = self.data & 0xFFFFFF
        return bytes([v >> 16, v >> 8 & 0xFF, v & 0xFF])[:n_in]


class Device:
    '''A Qwiic device: answers reads with `reply`, keeps writes; `fail`: 'nak' (OSError 5) or
    'timeout' (OSError 110 after the bus timeout); hold: it keeps SDA low after a timeout.'''

    def __init__(self, reply=b'\x00', fail=None, hold=False):
        self.reply = reply
        self.fail = fail
        self.hold = hold
        self.writes = []            # (ms, bytes)


class Machine:
    '''The fake `machine` module, bound to a rig.'''

    def __init__(self, rig):
        r = self.rig = rig

        class Pin:
            IN, OUT, OPEN_DRAIN = 0, 1, 3
            PULL_UP, PULL_DOWN = 1, 2
            IRQ_FALLING, IRQ_RISING = 4, 8

            def __init__(self, id, mode=None, pull=None, value=None):
                self.id = id
                if mode is not None:
                    self.init(mode, pull, value)

            def init(self, mode=None, pull=None, value=None):
                r.modes[self.id] = (mode, pull)
                if value is not None:
                    self.value(value)

            def value(self, v=None):
                if v is None:
                    return r.pin_in(self.id)
                r.pin_out(self.id, 1 if v else 0)

            def __call__(self, v=None):
                return self.value(v)

            def irq(self, handler=None, trigger=None, hard=False):
                if handler:
                    r.irqs[self.id] = handler
                else:
                    r.irqs.pop(self.id, None)

        class ADC:
            def __init__(self, pin):
                self.pin = pin.id

            def read_u16(self):
                return r.analog.get(self.pin, 65535)

        class SPI:
            def __init__(self, id, **kw):
                pass

            def write(self, data):
                if r.selected():
                    r.adc.transfer(bytes(data), 0)

            def readinto(self, buf, write=0):
                buf[:] = r.adc.transfer(b'', len(buf)) if r.selected() else b'\xff' * len(buf)

        class I2C:
            def __init__(self, id, sda=None, scl=None, freq=100000, timeout=50000):
                self.timeout = timeout
                r.i2c_opens.append(timeout)

            def _dev(self, addr):
                if r.bus_held:
                    r.elapse(self.timeout)
                    raise OSError(110)
                dev = r.devices.get(addr)
                if dev is None or dev.fail == 'nak':
                    raise OSError(5)
                if dev.fail == 'timeout':
                    r.elapse(self.timeout)
                    if dev.hold:
                        r.bus_held = True
                    raise OSError(110)
                return dev

            def writeto(self, addr, buf, stop=True):
                dev = self._dev(addr)
                dev.writes.append((r.clock.ticks_ms(), bytes(buf)))
                r.elapse(100 * (len(buf) + 1))          # ~9 bits a byte at 100 kHz
                return len(buf)

            def readfrom(self, addr, n, stop=True):
                dev = self._dev(addr)
                r.elapse(100 * (n + 1))
                return (dev.reply * n)[:n]

            def scan(self):
                return [a for a in sorted(r.devices) if r.devices[a].fail is None]

        class Timer:
            PERIODIC, ONE_SHOT = 1, 0

            def __init__(self, id=-1):
                pass

            def init(self, period=1000, mode=1, callback=None):
                r.timers.append([r.clock.us + period * 1000, period * 1000, callback, self])

            def deinit(self):
                r.timers[:] = [t for t in r.timers if t[3] is not self]

        class WDT:
            def __init__(self, timeout=5000):
                r.wdt_ms = timeout
                r.fed_us = r.clock.us

            def feed(self):
                r.elapse(10)            # a busy loop that feeds moves time on
                r.fed_us = r.clock.us

        class PWM:
            def __init__(self, pin, freq=50):
                self.pin = pin

            def duty_ns(self, ns):
                r.pwm.append((r.clock.ticks_ms(), ns))

        def reset():
            raise Reset('machine.reset()')

        def disable_irq():
            r.irq_off += 1
            return r.irq_off

        def enable_irq(state):
            r.irq_off -= 1
            if not r.irq_off and r.irq_pending:
                r.irq_pending = False
                r.fire()

        self.module = types.ModuleType('machine')
        for name, value in dict(Pin=Pin, ADC=ADC, SPI=SPI, I2C=I2C, Timer=Timer, WDT=WDT, PWM=PWM,
                                reset=reset, disable_irq=disable_irq, enable_irq=enable_irq).items():
            setattr(self.module, name, value)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Rig:

    def __init__(self, node=None, k=1000.0, start_ms=1000, loop_us=1000, boot=True, seed=1, cal=True):
        self.node = dict(NODE, **(node or {}))
        self.clock = Clock(self, start_ms)
        self.loop_us = loop_us      # a main-loop pass every this long in run()
        self.modes, self.levels, self.irqs, self.timers = {}, {}, {}, []
        self.analog = {self.node['bed_detect']: 65535, self.node['tool_id']: 65535}
        self.devices = {0x1e: Device(), 0x20: Device(), 0x24: Device(b'\x01')}
        self.bus_held = False       # a device holds SDA low; SCL clocks free it,
        self.bus_stuck = False      #   unless it is stuck (the PN532 held SCL: a power cycle)
        self.i2c_opens = []
        self.pwm = []
        self.irq_off = 0
        self.irq_pending = False
        self.in_irq = False
        self.wdt_ms, self.fed_us = None, 0
        self.frames = []            # (ms, type, payload) the firmware sent up
        self.host_lines = []        # (ms, kind, data) host() lines on USB
        self.line_log = []          # (ms, level) each change of touch_out
        self._commands = []
        self.adc = FakeADS1220(self, k, seed=seed)
        self.tmp = tempfile.mkdtemp(prefix='lit-rig-')
        if cal:
            with open(os.path.join(self.tmp, 'cal.json'), 'w') as fp:
                json.dump({'cell': k, 'sign': self.node['cell_adc'].get('sign', -1)}, fp)
        self.fw = self._load_firmware()
        self.fw.CAL_FILE = os.path.join(self.tmp, 'cal.json')
        if boot:
            self.fw.on_boot()
            self.run(1500)
            assert self.fw.CELL.tare_q is not None, self.logs()

    # -- loading --------------------------------------------------------

    def _load_firmware(self):
        rig = self
        machine = Machine(self).module
        fake_time = types.ModuleType('time')
        for name in ('ticks_ms', 'ticks_us', 'ticks_diff', 'ticks_add', 'sleep_us', 'sleep_ms', 'sleep', 'time'):
            setattr(fake_time, name, getattr(self.clock, name))
        neopixel = types.ModuleType('neopixel')

        class NeoPixel(list):
            def __init__(self, pin, n):
                super().__init__([(0, 0, 0)] * n)

            def write(self):
                rig.leds = list(self)
        neopixel.NeoPixel = NeoPixel
        bridge = types.ModuleType('bridge')

        class Bridge:
            def __init__(self, link):
                pass

            def read_command(self):
                return None

            def from_host(self, cmd, handle):
                pass
        bridge.Bridge = Bridge
        bridge.teeprint = lambda kind, data: self.host_lines.append((self.clock.ticks_ms(), kind, json.loads(data)))

        names = ('machine', 'time', 'neopixel', 'bridge', 'link', 'ads1220', 'micropython')
        saved = {n: sys.modules.get(n) for n in names}
        try:
            sys.modules.update(machine=machine, time=fake_time, neopixel=neopixel, bridge=bridge)
            sys.modules['micropython'] = None
            link = _load('link', os.path.join(LIB, 'link.py'))
            self.link = link

            class FakeLink(link.Link):
                def __init__(self):
                    super().__init__()
                    self.tap = lambda f: rig.frames.append((rig.clock.ticks_ms(), f.type, bytes(f.payload)))

                def poll(self):
                    out, rig._commands[:] = list(rig._commands), []
                    return out
            link.from_config = lambda node: FakeLink()
            link.load_node = lambda root='': dict(self.node)
            sys.modules['link'] = link
            sys.modules['ads1220'] = _load('ads1220', os.path.join(LIB, 'ads1220.py'))
            fw = types.ModuleType('limn_lit')
            fw.__file__ = FIRMWARE
            fw.__name__ = '__lit_rig__'
            with open(FIRMWARE) as fp:
                exec(compile(fp.read(), FIRMWARE, 'exec'), fw.__dict__)
        finally:
            for n, m in saved.items():
                if m is None:
                    sys.modules.pop(n, None)
                else:
                    sys.modules[n] = m
        return fw

    # -- pins -----------------------------------------------------------

    def pin_out(self, pin, v):
        if pin == self.node['touch_out'] and self.levels.get(pin) != v:
            self.line_log.append((self.clock.ticks_ms(), v))
        if pin == self.node['i2c']['scl'] and v and self.bus_held and not self.bus_stuck:
            self.bus_held = False
        self.levels[pin] = v

    def pin_in(self, pin):
        mode = self.modes.get(pin, (0, None))[0]
        if mode in (1, 3) and pin in self.levels:       # OUT, OPEN_DRAIN: what it drives
            if mode == 3 and pin == self.node['i2c']['sda'] and self.bus_held:
                return 0
            return self.levels[pin]
        if pin in (self.node['i2c']['sda'], self.node['i2c']['scl']):
            return 0 if self.bus_held else 1
        if pin == self.node['cell_adc']['drdy']:
            return 0
        if pin == self.node['bed_probe']:
            return self.levels.get('bed_probe_in', 1)
        return self.levels.get(pin, 0)

    def selected(self):
        return self.levels.get(self.node['cell_adc']['cs'], 1) == 0

    # -- time -----------------------------------------------------------

    def fire(self):
        handler = self.irqs.get(self.node['cell_adc']['drdy'])
        if handler is None:
            return
        if self.irq_off or self.in_irq:
            self.irq_pending = True     # an edge while IRQs are off runs once they are back on
            return
        self.in_irq = True
        try:
            handler(None)
        finally:
            self.in_irq = False

    def elapse(self, us):
        '''Time passes: conversions (and their IRQ), timers, the watchdog.'''
        end = self.clock.us + int(us)
        for t in self.adc.due(end):
            self.clock.us = max(self.clock.us, int(t))
            self.adc.convert()
            self.fire()
        self.clock.us = max(self.clock.us, end)
        for t in self.timers:
            while t[0] <= self.clock.us:
                t[0] += t[1]
                t[2](t[3])
        if self.wdt_ms and self.clock.us - self.fed_us > self.wdt_ms * 1000:
            raise Reset('watchdog: no feed for %d ms' % ((self.clock.us - self.fed_us) // 1000))

    def run(self, ms, loop_us=None, busy_us=0):
        '''ms of main loop: a pass, then loop_us (and busy_us more: a slow pass) of time.'''
        end = self.clock.us + int(ms * 1000)
        while self.clock.us < end:
            self.fw.turn()
            self.elapse(min((loop_us or self.loop_us) + busy_us, end - self.clock.us) or 1)

    def stall(self, ms):
        '''The main loop held up (USB prints, GC, a long I2C timeout): only the IRQ runs.'''
        self.elapse(ms * 1000)

    def run_until(self, check, ms=5000):
        end = self.clock.us + ms * 1000
        while self.clock.us < end:
            self.run(1)
            if check():
                return True
        return False

    # -- the host side ----------------------------------------------------

    def cmd(self, text, ms=0):
        '''A command as the host sends it, handled at the next pass.'''
        self._commands.append(self.link.Frame(self.link.T_CMD, 0, 0, text.encode()))
        if ms:
            self.run(ms)

    def logs(self, prefix=None, since=0):
        out = [p.decode() for t, kind, p in self.frames if kind == self.link.T_LOG and t >= since]
        return [s[len(prefix) + 2:] for s in out if s.startswith(prefix + '>>')] if prefix else out

    def samples(self, since=0):
        '''(ms, state, flags, grams, raw) of each data frame.'''
        out = []
        for t, kind, p in self.frames:
            if kind == self.link.T_DATA and t >= since:
                _, state, (flags, mg, raw, _) = self.link.unpack_data(p)
                out.append((t, state, flags, mg / 1000.0, raw))
        return out

    def last(self):
        return self.samples()[-1]

    def replies(self, kind, since=0):
        return [d for t, k, d in self.host_lines if k == kind and t >= since]

    @property
    def now(self):
        return self.clock.ticks_ms()

    @property
    def touched(self):
        '''The touch line as Klipper reads it: touch_out low = touched.'''
        return self.levels.get(self.node['touch_out'], 0) == 0

    def arm(self, ms=600):
        t = self.now
        self.cmd('arm(lit)', ms)
        got = self.replies('armed', t)
        return got[-1]['armed'] if got else None
