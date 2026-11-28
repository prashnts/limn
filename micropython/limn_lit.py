# Limn LIT - the plot bed board: the head's load cell, the touch line, the bed dock
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# LIT (lit, bed in French) is the board at the back of the frame (KiCad sheet
# *Plot bed board*, docs/kicad): a Pro Micro RP2040 and one ADS1220.
#   - the cell: the full bridge in the toolchanger connector (CAT6, AIN0-AIN1),
#     read continuously (~330/s) in a hard IRQ on DRDY, which decides the touch
#     and sets the line: USB prints and GC hold the main loop for 3-25 ms, an
#     IRQ runs through them. The main loop drains the samples it left (tare,
#     jobs, streaming) and does everything else.
#   - the bed dock (what the Dock MCU did, lrt_dock_mcu.py stays as it was):
#     the bed's ID resistor on BED_DETECT, its power through a Pololu switch
#     (BED_EN, a level: on while high), its trigger on BED_PROBE (high = OK).
#     Q952 puts BED_PROBE in series with the touch line in hardware; GP1 only
#     reports it. BED_DATA (GP0): the chain to the bed's nodes on one wire,
#     half duplex ("down": {"pin": 0}, lib/halfwire.py), LIT takes the lead;
#     no turns while the bed is off.
#   - +5V_SW (SW_5V_EN): the LEDs and extras, off until sw5v(on).
#   - the tool's ID on GP26 against R957 (10k), read with GP27 (R958) off.
# The touch line goes to a Klipper endstop through an NPN (open collector):
# `touch_out` high = OK, low = touched. It also reads touched while taring,
# without samples, railed, or with the RP2040 off, so a probe never starts blind.
# Rails (2026-11-19): in fast travel the reading sat at full scale for 0.05-1 s (~ -7570 g), an
# open input. An arm whose tare caught one read +361 g after (a crash watch shutdown), one inside
# it +7539 g until LIT restarted. A sample at full scale, or one that jumps over JUMP_G from the
# average, stays out of the average, tares and drift; BAD_HOLD of them in a row hold the line
# touched and set LOAD_RAIL; a tare window with one starts again; RAIL_FAULT_MS of them: a fault.
#
# Commands (USB, or down the chain like the other nodes):
#   tare()  calibrate()  calibrate(<g>)  threshold(<g>[, <release g>[, <negative g>]]): negative
#   g trips on a pull too (0 = + only, the node's neg_threshold_g when left out; Z probes drift -35 g)
#   stream(on|off)  rate(<Hz>)  arm(lit)  disarm()  diag()  ping()  reset()
#   i2c(id,addr,w<hex>|r<n>,..)  i2c_scan(id): the Qwiic port (holders, tag reader, buzzer)
#   tune(addr,delay,hz:ms:at,..): Modulino notes timed here, `at` ms after `delay` ms from now
#   flip(): the cell's sign the other way (kept in cal.json); + must be the bed
#   pushing the pen up, the touch line only fires on +
#   debug_on()  debug_off()  power_on()  power_off()  read_bed_id()  sw5v(on|off)
#   tool()  stall(<ms>): a test, the main loop busy while the IRQ keeps the line going
#   px(<first>,<hex>,..)  px(off): the indockator strip behind the status pixel ("strip" in node.json)
import json
import random
import time
from array import array
import binascii
from machine import ADC, I2C, PWM, Pin, SPI, Timer, WDT, reset, disable_irq, enable_irq
from neopixel import NeoPixel
from link import load_node, from_config, pack_load, Guard, T_CMD, T_HELLO, T_LOG, T_DATA
from link import S_CALIBRATING, S_CAL_FAILED, S_CALIBRATED, S_SAMPLE
from link import LOAD_TOUCH, LOAD_ARMED, LOAD_CAL, LOAD_SUM_OK, LOAD_TARING, LOAD_RAIL
from bridge import Bridge, teeprint
from ads1220 import ADS1220


try:
    import micropython
    micropython.alloc_emergency_exception_buf(100)
except (ImportError, AttributeError):
    pass

wdt = WDT(timeout=5000)
NODE = load_node()
ROLE = NODE.get('role', 'lit')
EMBLEM = 'Limn - LIT v1'
CAL_FILE = 'cal.json'

# Grams before calibrate(<g>), rough: the strips give ~29 µV per 40 g
# (TODO.md, the connector's cell), ~0.73 µV/g; a count at gain 128 with the
# 3.3 V reference is 2 x 3.3 V / 128 / 2^24 (~3.1 nV).
EST_CELL = 236.0        # counts per gram
TAU_S = 5               # drift tracking time constant, while untouched
TARE_MS = 240           # arm(): whole mains periods
TARE_ALL_MS = 700       # tare()
CAL_MS = 1500
NOISE_MS = 2000
RETRY_MS = 3000         # setup again of a chip that is missing or stalled
STALL_MS = 200          # no samples this long: a fault (flash writes stall ~50 ms)
RAIL = (1 << 23) - 256  # a reading this near full scale: the input is open or overdriven
ZERO = 64               # ... or this near 0 counts (2026-11-19: an open input sat at -1/0, steady, settled,
ZERO_TARE = 65536       #   read -161 g): bad when the cell's own zero (tare) is further than ZERO_TARE from it.
MAX_G = 1500            # ... or further than this from the tare: no force on the head is (crashes read hundreds;
                        #   2026-11-20: an open input settled mid-range, -3753 g, in the air at Z8)
                        #   A real force crosses the band (~0.06 g wide) within a sample or two
RAIL_FAULT_MS = 2000    # railed this long: a fault (setup again every RETRY_MS)
CLEAN_WAIT_MS = 2000    # a tare window with a railed sample starts again, this long at most
REG_CHECK_MS = 1000     # the ADC's registers read back this often

# The bed's ID resistor against R966 (10k to 3V3): the Dock's table.
BEDS = [
    # name, resistor, ADC min, ADC max
    ('BED_1', 2200,  10000, 13500),
    ('BED_2', 4700,  18000, 24000),
    ('BED_3', 10000, 28000, 36000),
    ('BED_4', 15000, 37000, 42000),
    ('BED_5', 22000, 43000, 47500),
    ('BED_6', 33000, 48000, 53000),
]
NO_BED = 55000
BED_CONFIRM_MS = 1000   # the same bed this long: power it
REMOVED_MS = 250        # "no bed" this long: cut its power
BED_READ_MS = 20
NO_TOOL = 60000         # GP26 over this: open, no tool

# Klipper remembers meshes and test marks per placement of a bed. `placed` counts
# the beds placed and removed since boot; a new BOOT_ID says the count started over.
BOOT_ID = '%08x' % random.getrandbits(32)

_debug = False
_stream = True
_hello_due = False


def _now():
    return time.ticks_ms()

def _since(t):
    return time.ticks_diff(_now(), t)

def _shift(rate):
    '''Drift tracking as a shift: alpha = 1 / (rate x TAU_S) ~ 2^-shift.'''
    n, shift = rate * TAU_S, 0
    while (1 << shift + 1) <= n:
        shift += 1
    return shift


class Channel:
    '''One bridge reading: raw counts, a tare, counts per gram, the sign.
    The tare is kept x256 so the slow drift tracking keeps its fractions.'''

    def __init__(self, name, adc, mux, sign, k):
        self.name = name
        self.adc = adc
        self.mux = tuple(mux)
        self.sign = sign
        self.k = k
        self.raw = 0
        self.tare_q = None      # tare x 256, None until the first tare
        self.at = _now()        # last sample
        self.count = 0          # samples since the last diag()

    def sample(self, raw):
        self.raw = raw
        self.at = _now()
        self.count += 1

    def counts(self, raw=None):
        if self.tare_q is None:
            return 0
        raw = self.raw if raw is None else raw
        return self.sign * ((raw << 8) - self.tare_q) / 256

    def grams(self, raw=None):
        return self.counts(raw) / self.k

    def track(self, shift):
        if self.tare_q is not None:
            self.tare_q += ((self.raw << 8) - self.tare_q) >> shift


class Collect:
    '''Gathers samples for `ms`, then calls done(self).
    Sums are ints: MicroPython floats are 32 bit, too short for 24 bit counts.'''

    def __init__(self, ms, done):
        self.t0 = _now()
        self.ms = ms
        self.done = done
        self.acc = [0, 0, 0]
        self.bad = 0            # railed or jumped samples in the window (not in acc)
        self.first = self.t0    # the first window's start, kept by its retries

    def add(self, raw):
        acc = self.acc
        acc[0] += 1
        acc[1] += raw
        acc[2] += raw * raw

    def finished(self):
        return _since(self.t0) >= self.ms

    def mean(self):
        n, s, _ = self.acc
        return s // n if n else None

    def rms(self):
        n, s, ss = self.acc
        if n < 2:
            return None
        return ((n * ss - s * s) / (n * (n - 1))) ** 0.5


# Hardware
spec = NODE['spi']
spi = SPI(spec['id'], baudrate=spec.get('baud', 1000000), polarity=0, phase=1,
          sck=Pin(spec['sck']), mosi=Pin(spec['mosi']), miso=Pin(spec['miso']))
CELL_SPEC = NODE['cell_adc']
VREF = NODE.get('vref_volts', 3.3)
adc = ADS1220(spi, CELL_SPEC['cs'], CELL_SPEC['drdy'], sps=CELL_SPEC.get('sps', 330),
              mux=tuple(CELL_SPEC['mux']), vref_volts=VREF, continuous=True)
CELL = Channel('cell', adc, CELL_SPEC['mux'], CELL_SPEC.get('sign', -1), EST_CELL)
SHIFT = _shift(adc.sps)
# Samples averaged for the touch decision and the stream: one mains period
# (20 ms, 12 at 600/s) cancels the 50 Hz the frame picks up (~2 g rms, 2026-10-25).
AVG = CELL_SPEC.get('avg', max(1, adc.sps // 50))
# A sample this far from the average and from the one before is a glitch, not a force: a hit
# changes <= ~50 g a sample.
# 2026-11-28: one-sample spikes of ~120 g (+/- pairs, as Z starts moving) passed 500, went into the
# average (-9.9 g in it) and tripped probes 0.85 mm in the air; paper contact rises ~1 g a sample, a
# knife's ride stays within ~45 g of its mean, and a crash still trips (BAD_HOLD bad ones in a row hold)
JUMP_G = CELL_SPEC.get('jump_g', 60)
BAD_HOLD = 3            # bad samples in a row before the line holds touched (a glitch is one)
SETTLE = AVG            # after that many: trusted again only after this many in a row that agree

# GP high = the NPN conducts = the Klipper pin reads low = OK.
touch_out = Pin(NODE['touch_out'], Pin.OUT, value=0)
bed_en = Pin(NODE['bed_en'], Pin.OUT, value=0)
sw_5v = Pin(NODE['sw_5v'], Pin.OUT, value=0)
bed_probe = Pin(NODE['bed_probe'], Pin.IN)      # R970 pulls it up: OK with no bed
bed_detect = ADC(Pin(NODE['bed_detect']))
tool_pu = Pin(NODE['tool_pu'], Pin.IN)          # high only for the tool's link, later
tool_id = ADC(Pin(NODE['tool_id']))
STRIP = NODE.get('strip', 0)        # the indockator strip behind the status pixel (pixel 0), DO pad
npx = NeoPixel(Pin(NODE.get('led', 25)), 1 + STRIP)
SERVO_PIN = NODE.get('servo_pin', 3)    # beam slide servo, R980 on J981.2
servo_pwm = None
_servo_off_at = None
# The Qwiic port (I2C0, GP16/17): the holders' MCP23017, the PN532 tag reader, the Modulino
# buzzer (2026-11-08: moved off the Pi's bus). The host drives them through i2c() below.
I2C_SPEC = NODE.get('i2c')
qwiic = None


QWIIC_TIMEOUT = I2C_SPEC.get('timeout_us', 25000) if I2C_SPEC else 0
_qwiic_timeout = None


def qwiic_open(timeout=None):
    global qwiic, _qwiic_timeout
    _qwiic_timeout = timeout or QWIIC_TIMEOUT
    qwiic = I2C(I2C_SPEC['id'], sda=Pin(I2C_SPEC['sda']), scl=Pin(I2C_SPEC['scl']),
                freq=I2C_SPEC.get('freq', 100000), timeout=_qwiic_timeout)


def qwiic_lines():
    '''(sda, scl), 1 = high. Reading them takes the pins: the I2C gets them back.'''
    lines = (Pin(I2C_SPEC['sda'], Pin.IN, Pin.PULL_UP).value(), Pin(I2C_SPEC['scl'], Pin.IN, Pin.PULL_UP).value())
    qwiic_open()
    return lines


def qwiic_idle():
    '''Both lines high: nobody holds the bus.'''
    return all(qwiic_lines())


def qwiic_recover():
    '''After a failed transaction (2026-11-08: the PN532 kept SDA low after a timeout and every
    transaction after it timed out): clock SCL until the device lets SDA go, a STOP, a new I2C.'''
    scl = Pin(I2C_SPEC['scl'], Pin.OPEN_DRAIN, value=1)
    sda = Pin(I2C_SPEC['sda'], Pin.IN, Pin.PULL_UP)
    for _ in range(9):
        if sda.value():
            break
        scl.value(0)
        time.sleep_us(10)
        scl.value(1)
        time.sleep_us(10)
    sda = Pin(I2C_SPEC['sda'], Pin.OPEN_DRAIN, value=0)       # STOP: SDA up while SCL is high
    time.sleep_us(10)
    sda.value(1)
    time.sleep_us(10)
    qwiic_open()


if I2C_SPEC:
    qwiic_open()
link = from_config(NODE)
if link.down:
    link.down.active = False    # the bed's off: nobody to give the turn to
bridge = Bridge(link)

# The bed heard from: a frame or the token back, for the LED (powered: blinks until the bed answers)
_heard_at = None
if link.down:
    _down_frames = link.down.frames

    def _frames_heard():
        global _heard_at
        was = link.down.mine
        out = _down_frames()
        if out or link.down.mine and not was:
            _heard_at = _now()
        return out
    link.down.frames = _frames_heard       # the host on USB, see lib/bridge.py

# GRB
LED_IDLE = (0x13, 0x9, 0x5)
LED_BED = (0x30, 0x0, 0x10)
LED_ACT = (0x0, 0x6D, 0x70)
LED_TOUCH = (0x91, 0x3A, 0x1B)
LED_FAULT = (0x0, 0x60, 0x0)
LED_HEARD = (0x30, 0x30, 0x30)
LED_OFF = (0x0, 0x0, 0x0)

threshold_g = NODE.get('threshold_g', 5.0)
release_g = NODE.get('release_g', threshold_g * 0.7)
NEG_THRESHOLD_G = NODE.get('neg_threshold_g', 0.0)
neg_threshold_g = NEG_THRESHOLD_G
stream_ms = int(1000 / NODE.get('stream_hz', 25))
calibrated = False

touching = False
armed = False
job = None              # the Collect running, at most one
job_name = ''
_fault = 'not set up'   # why the ADC is not usable, '' when it is
_setup_at = 0
_stream_at = 0
_line = None
_led = None
_loop_max = 0
_diag_at = _now()
_rail = None            # the bad run now (main loop's view): [since, samples, lowest raw, highest raw]
_rails = 0              # bad runs since diag()
_regs_at = _now()

bed_power = False
placed = 0
_bed_candidate = None
_bed_seen_at = 0
_bed_missing_at = None
_bed_read_at = 0
_probe_ok = None


def log(text):
    if _debug:
        print(text)
    link.send(T_LOG, text.encode())

def hello():
    link.send(T_HELLO, (ROLE + '>>' + EMBLEM).encode())

def host(kind, data):
    '''A line for the host on USB, once it talked to us (bridge.from_host).'''
    if link.tap:
        teeprint(kind, json.dumps(data))


# Calibration, kept across updates (mcu.py only sends the files it knows)
def load_cal():
    global calibrated
    try:
        with open(CAL_FILE) as fp:
            cal = json.load(fp)
    except (OSError, ValueError):
        return
    if cal.get('cell'):
        CELL.k = cal['cell']
        calibrated = True
    if cal.get('sign'):
        CELL.sign = cal['sign']

def save_cal():
    with open(CAL_FILE + '.new', 'w') as fp:
        json.dump({'cell': CELL.k if calibrated else None, 'sign': CELL.sign}, fp)
    import os
    try:
        os.remove(CAL_FILE)
    except OSError:
        pass
    os.rename(CAL_FILE + '.new', CAL_FILE)


# The ADC
def setup_adc():
    global _fault, _setup_at
    _setup_at = _now()
    adc.drdy.irq(handler=None)
    state = disable_irq()
    try:
        ok, why = adc.setup()
    finally:
        enable_irq(state)
    if ok:
        _iv[3] = 0          # refill the average
        adc.drdy.irq(handler=_on_sample, trigger=Pin.IRQ_FALLING, hard=True)
        adc.start()
        CELL.at = _now()
    fault = '' if ok else why
    if fault != _fault:
        log('adc>>' + ('ok' if ok else why))
    _fault = fault
    if ok and CELL.tare_q is None:
        start_job('tare', TARE_ALL_MS, tare_done)

def check_adc():
    '''A chip that stops delivering, or whose registers changed, is a fault (and the touch
    line fails safe); a faulty or missing one is set up again every RETRY_MS.'''
    global _fault, _regs_at
    if not _fault and _since(CELL.at) > max(STALL_MS, 20 * adc.period_ms()):
        _fault = 'no samples'
        log('adc>>no samples for %d ms' % _since(CELL.at))
    if not _fault and _since(_regs_at) >= REG_CHECK_MS:
        _regs_at = _now()
        state = disable_irq()           # the IRQ reads on the same bus
        try:
            regs = adc.read_regs()
            if regs != adc.regs:
                regs = adc.read_regs()  # once more before calling it a fault
        finally:
            enable_irq(state)
        if regs != adc.regs:
            _fault = 'registers changed'
            log('adc>>registers %s, set %s' % (_hex(regs), _hex(adc.regs)))
    if _fault and _since(_setup_at) > RETRY_MS:
        setup_adc()

def _hex(data):
    return ' '.join('%02x' % b for b in data) if data else '-'

# Shared with the IRQ: only ints in arrays, no allocation there.
RING = 128              # samples kept for the main loop (~210 ms at 600/s)
WRAP = 0x0FFFFFF        # sample counter wraps here (small ints only in the IRQ)
_ring = array('i', [0] * RING)
_bad = bytearray(RING)  # 1: that sample was railed or jumped, left out of everything
_avg = array('i', [0] * AVG)
# 0 count  1 avg index  2 avg sum  3 avg fill  4 tare  5 sign  6 on counts
# 7 off counts  8 hold (line touched whatever the force)  9 touching  10 edge
# 11 bad run (railed or jumped samples in a row)  12 jump counts  13 negative on counts (0: off)
# 14 negative off counts  15 bad samples (wraps)  16 settling: samples that must still agree
# 17 the last sample (settling compares each with it)  18 a reading near 0 counts is bad (the tare is far)
# 19 counts from the tare past which a reading is bad (MAX_G; 0: no tare yet)
# Trip modes (trip(), the knife, 2026-11-20): 20 mode (0 the threshold, 1 band, 2 pierce)
# 21 band lo / pierce min  22 band hi / pierce drop  23 pierce flat samples (0: no plateau trip)
# 24 lo / min reached  25 pierce rise reference  26 samples since the last rise  27 tripped (latched)
# 28 pierce rise counts  29 pierce max so far  30 pierce hard max (0: none)
# 31 band: out-of-band samples in a row  32 band sustain (samples out in a row that trip, >= 1)
# 33 band ramp (counts per sample << 10: hi rises by it)  34 the ramp's fraction (<< 10)  35 hi's rise (counts)
_iv = array('i', [0, 0, 0, 0, 0, CELL.sign, 1 << 28, 1 << 28, 1, 0, 0, 0, 1 << 28, 0, 0, 0, 0, 0, 0, 0,
                  0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0])
TRIP_MODES = ('off', 'band', 'pierce')
LOAD_TRIP = 0x80        # flags: the trip latched (link.py's LOAD_* end at 0x40)
_read = 0               # next ring sample the main loop takes
_overruns = 0
# raw(on): each good sample's grams (mg from the tare, not averaged) with its number, sent with the next
# stream frame as its `feet` pairs [mg, n], the newest RAW_KEEP: the host filters and times them (2026-11-20)
RAW_KEEP = 16
_raw_on = False
_raw_mg = array('i', [0] * RAW_KEEP)
_raw_n = array('i', [0] * RAW_KEEP)
_raw_at = 0             # next slot
_raw_len = 0
_raw_kmg = 0            # mg per count << 10, for CELL.k = _raw_k
_raw_k = None

def _on_sample(pin):
    '''Hard IRQ, DRDY fell: read, check, average, decide, set the line.'''
    v = _iv
    raw = adc.read()
    n = v[0]
    i = n % RING
    _ring[i] = raw
    v[0] = (n + 1) & WRAP
    bad = raw >= RAIL or raw <= -RAIL or v[18] and -ZERO < raw < ZERO \
        or v[19] and (raw - v[4] > v[19] or v[4] - raw > v[19])
    if bad:
        v[16] = SETTLE if v[11] + 1 >= BAD_HOLD else v[16]
    elif v[16]:
        # after a bad run: a flapping wire reads partial values between its rails (2026-11-19:
        # -5360 g passed as real). Only SETTLE samples in a row that agree count: a real step does
        d = raw - v[17]
        v[16] = SETTLE if d > v[12] or -d > v[12] else v[16] - 1
        bad = v[16] > 0
        if not bad:
            v[3] = 0        # trusted: the average starts again from here
    elif v[3] >= AVG:
        # a glitch is far from the average AND from the sample before it: a fast real press runs ahead
        # of the lagging average but moves ~10 g a sample; a real step is taken from its 2nd sample
        d = raw - v[2] // AVG
        e = raw - v[17]
        bad = (d > v[12] or -d > v[12]) and (e > v[12] or -e > v[12])
    v[17] = raw
    if bad:
        _bad[i] = 1
        v[11] += 1
        v[15] = (v[15] + 1) & WRAP
        if v[11] >= BAD_HOLD:
            if v[11] == BAD_HOLD:
                v[10] = 1
                v[16] = SETTLE
            touch_out(0)
        return
    _bad[i] = 0
    if v[11]:
        if v[11] >= BAD_HOLD:
            v[10] = 1
        v[11] = 0
    j = v[1]
    total = v[2] - _avg[j] + raw
    _avg[j] = raw
    v[2] = total
    v[1] = (j + 1) % AVG
    if v[3] < AVG:
        v[3] += 1
        return
    f = (total // AVG - v[4]) * v[5]
    was = v[9]
    if v[20]:
        # a trip mode instead of the threshold, latched until trip(off) or an arm
        if v[27]:
            now = 1
        elif v[20] == 1:
            # band: over hi; under lo once lo was reached (lo 0: no low side). hi rises by the ramp
            # (a descent's cable drift, 2026-11-22); out for `sustain` samples in a row trips (a knock rings)
            if v[33]:
                r = v[34] + v[33]
                v[35] += r >> 10
                v[34] = r & 1023
            out = 0
            if f > v[22] + v[35]:
                out = 1
            elif v[24]:
                out = 1 if f < v[21] else 0
            elif v[21] and f >= v[21]:
                v[24] = 1
            v[31] = v[31] + 1 if out else 0
            now = 1 if v[31] >= v[32] else 0
        else:
            # pierce: from min on, a drop from the highest, or no rise of v[28] for v[23] samples; over max
            now = 0
            if v[30] and f > v[30]:
                now = 1
            elif v[24]:
                if f > v[29]:
                    v[29] = f
                if f >= v[25] + v[28]:
                    v[25] = f
                    v[26] = 0
                else:
                    v[26] += 1
                if v[29] - f >= v[22] or v[23] and v[26] >= v[23]:
                    now = 1
            elif f >= v[21]:
                v[24] = 1
                v[25] = f
                v[29] = f
                v[26] = 0
        if now:
            v[27] = 1
    elif was:
        now = 1 if f > v[7] or v[14] and f < -v[14] else 0
    else:
        now = 1 if f > v[6] or v[13] and f < -v[13] else 0
    v[9] = now
    if now != was:
        v[10] = 1
    touch_out(0 if now or v[8] else 1)

def sync_irq():
    '''Tare, thresholds in counts and the hold flag, for the IRQ.'''
    v = _iv
    v[4] = 0 if CELL.tare_q is None else CELL.tare_q >> 8
    v[5] = CELL.sign
    v[6] = int(threshold_g * CELL.k)
    v[7] = int(release_g * CELL.k)
    v[8] = 1 if hold() else 0
    v[12] = int(JUMP_G * CELL.k)
    v[13] = int(neg_threshold_g * CELL.k)
    v[14] = int(neg_threshold_g * 0.7 * CELL.k)
    v[18] = 1 if v[4] > ZERO_TARE or v[4] < -ZERO_TARE else 0
    v[19] = 0 if CELL.tare_q is None else int(MAX_G * CELL.k)

def drain():
    '''The samples the IRQ left: tare jobs, drift tracking, rails, the stall check.'''
    global _read, _fault, _overruns, touching
    n = _iv[0]
    behind = (n - _read) & WRAP
    if not behind:
        return
    if behind > RING:
        _overruns += behind - RING
        _read = (n - RING) & WRAP
    if _fault == 'no samples':
        _fault = ''
        log('adc>>samples again')
        sync_irq()
    track = not _iv[9] and not _iv[11] and not armed and not job and abs(CELL.grams(average())) < release_g / 2
    while _read != n:
        i = _read % RING
        raw = _ring[i]
        num = _read
        _read = (_read + 1) & WRAP
        if _bad[i]:
            rail_sample(raw)
            track = False
            if job:
                job.bad += 1
            continue
        if _rail:
            rail_end()
        CELL.sample(raw)
        if _raw_on:
            raw_keep(num, raw)
        if job:
            job.add(raw)
        if track:
            CELL.track(SHIFT)
    if track:
        _iv[4] = CELL.tare_q >> 8 if CELL.tare_q is not None else 0
    touching = bool(_iv[9])
    if _iv[10]:
        _iv[10] = 0
        send_sample()       # the edge right away, not at the next stream tick


def raw_keep(num, raw):
    '''One good sample for raw(on): mg from the IRQ's tare, its number.'''
    global _raw_at, _raw_len, _raw_kmg, _raw_k
    if _raw_k is not CELL.k:
        _raw_k = CELL.k
        _raw_kmg = int(1024000 / CELL.k)
    _raw_mg[_raw_at] = ((raw - _iv[4]) * _iv[5] * _raw_kmg) >> 10
    _raw_n[_raw_at] = num
    _raw_at = (_raw_at + 1) % RAW_KEEP
    if _raw_len < RAW_KEEP:
        _raw_len += 1

def raw_take():
    '''The kept samples, oldest first, as [mg, n] pairs; empties the keep.'''
    global _raw_len
    out = [(_raw_mg[(_raw_at - _raw_len + j) % RAW_KEEP], _raw_n[(_raw_at - _raw_len + j) % RAW_KEEP])
           for j in range(_raw_len)]
    _raw_len = 0
    return out

def rail_sample(raw):
    '''A railed or jumped sample: the ADC still delivers; a run of them past RAIL_FAULT_MS is a fault.'''
    global _rail, _fault
    CELL.at = _now()
    r = _rail
    if r is None:
        r = _rail = [_now(), 0, raw, raw, 0, 0, 0]
    r[1] += 1
    if raw >= RAIL:
        r[4] += 1
    elif raw <= -RAIL:
        r[5] += 1
    elif -ZERO < raw < ZERO:
        r[6] += 1
    if raw < r[2]:
        r[2] = raw
    if raw > r[3]:
        r[3] = raw
    if not _fault and _since(r[0]) >= RAIL_FAULT_MS:
        _fault = 'railed'
        log('adc>>railed for %d ms (raw %d..%d): the cell\'s wires?' % (_since(r[0]), r[2], r[3]))

def rail_end():
    '''-> `rail>>+|-|0|.. <ms> ms, <n> samples, raw <lo>..<hi>`: at full scale + / -, near 0 counts 0;
    jump: none of those, a glitch. The samples include the ones that settled it.'''
    global _rail, _rails, _fault
    r, _rail = _rail, None
    _rails += 1
    kind = ('+' if r[4] else '') + ('-' if r[5] else '') + ('0' if r[6] else '') or 'jump'
    log('rail>>%s %d ms, %d samples, raw %d..%d' % (kind, _since(r[0]), r[1], r[2], r[3]))
    if _fault == 'railed':
        _fault = ''
        log('adc>>samples again')


def average():
    '''The IRQ's average of the last AVG samples (the last one until it filled).'''
    return _iv[2] // AVG if _iv[3] >= AVG else CELL.raw


# The touch line
def hold():
    '''The line reads touched whatever the force: taring, no samples, no tare.'''
    return job_name.startswith('tare') or bool(_fault) or CELL.tare_q is None

def line_touched():
    return bool(_iv[9]) or _iv[11] >= BAD_HOLD or hold()

def update_line():
    '''The IRQ sets the line on every sample; this covers the hold changing
    and the times without samples.'''
    global _line
    h = 1 if hold() else 0
    if h != _iv[8]:
        _iv[8] = h
    touched = line_touched()
    if touched != _line:
        state = disable_irq()
        touch_out.value(0 if line_touched() else 1)
        enable_irq(state)
        _line = touched

def flags():
    f = 0
    if line_touched():
        f |= LOAD_TOUCH
    if armed:
        f |= LOAD_ARMED
    if calibrated:
        f |= LOAD_CAL
    if not _fault:
        f |= LOAD_SUM_OK
    if job_name.startswith('tare'):
        f |= LOAD_TARING
    if _iv[11] >= BAD_HOLD or _fault == 'railed':
        f |= LOAD_RAIL
    if _iv[27]:
        f |= LOAD_TRIP
    return f

def send_sample(state=S_SAMPLE):
    global _stream_at
    _stream_at = _now()
    raw = average()
    link.send(T_DATA, pack_load(state, flags(), int(CELL.grams(raw) * 1000), raw, raw_take() if _raw_on else []))


# Jobs: tare, calibrate, the noise check. One at a time, the loop keeps going.
def start_job(name, ms, done, first=None):
    global job, job_name
    if job:
        log('%s>>busy with %s' % (name, job_name))
        return False
    job, job_name = Collect(ms, done), name
    if first is not None:
        job.first = first
    send_sample(S_CALIBRATING)
    return True

def _again(c, name, ms):
    '''A window with railed or jumped samples starts over, for CLEAN_WAIT_MS at most.'''
    if not c.bad or _since(c.first) >= CLEAN_WAIT_MS:
        return False
    return start_job(name, ms, c.done, c.first)

def stop_job():
    global job, job_name
    job, job_name = None, ''

def run_job():
    global job, job_name
    if job and job.finished():
        done, finished = job.done, job
        job, job_name = None, ''
        done(finished)

def _tare(c):
    mean = c.mean()
    if c.bad:
        log('tare>>failed: %d railed samples for %d ms (the cell\'s wires?), tare kept' % (c.bad, _since(c.first)))
        send_sample(S_CAL_FAILED)
        return False
    if mean is None:
        log('tare>>failed: no samples')
        send_sample(S_CAL_FAILED)
        return False
    CELL.tare_q = (c.acc[1] << 8) // c.acc[0]
    return True

def tare_done(c):
    if _again(c, 'tare', TARE_ALL_MS):
        return
    if _tare(c):
        log('tare>>%d' % (CELL.tare_q >> 8))
        send_sample(S_CALIBRATED)

def arm_done(c):
    global armed
    if _again(c, 'tare_arm', TARE_MS):
        return
    armed = _tare(c)
    host('armed', {'hop': 0, 'role': ROLE, 'armed': armed})
    send_sample(S_CALIBRATED if armed else S_CAL_FAILED)

def calibrate(grams):
    def done(c):
        global calibrated
        mean = c.mean()
        if c.bad > 2:               # a glitch or a step's first sample is no rail (left out of the mean)
            return fail('%d railed samples' % c.bad)
        if mean is None or CELL.tare_q is None:
            return fail('no samples, or no tare')
        k = CELL.counts(mean) / grams
        if k < EST_CELL / 20:
            return fail('%.1f counts/g: no weight, or the sign is wrong (flip())' % k)
        CELL.k = k
        calibrated = True
        log('calibrate>>%.1f counts/g' % k)
        save_cal()
        send_sample(S_CALIBRATED)

    def fail(why):
        log('calibrate>>failed: ' + why)
        send_sample(S_CAL_FAILED)

    if grams <= 0:
        return fail('calibrate(<grams>)')
    start_job('calibrate', CAL_MS, done)

def noise_done(c):
    rms = c.rms()
    if rms is None:
        log('diag>>noise: no samples')
        return
    log('diag>>noise rms %.1f counts = %.3f uV = %.2f g (%d samples, %d railed)' % (
        rms, adc.volts(rms) * 1e6, rms / CELL.k, c.acc[0], c.bad))


# The bed dock
def read_bed_id(val=None):
    if val is None:
        val = bed_detect.read_u16()
    if val > NO_BED:
        return 'NONE', None
    for spec in BEDS:
        if spec[2] <= val <= spec[3]:
            return spec[0], list(spec)
    return 'UNKNOWN', None

def placement():
    return {'boot': BOOT_ID, 'placed': placed, 'powered': bed_power}

def power(on, why=''):
    global bed_power
    bed_en.value(1 if on else 0)
    bed_power = on
    if link.down:
        link.down.active = on
    log('bed>>power %s%s' % ('on' if on else 'off', why))
    host('power', {'hop': 0, 'on': on})

def check_bed():
    '''Powers the bed once the same bed id is read for BED_CONFIRM_MS, and cuts
    power once it reads missing for REMOVED_MS.'''
    global _bed_candidate, _bed_seen_at, _bed_missing_at, _bed_read_at, placed
    if _since(_bed_read_at) < BED_READ_MS:
        return
    _bed_read_at = _now()
    bed_id = read_bed_id()
    if bed_id[1]:
        _bed_missing_at = None
        if not bed_power:
            if _bed_candidate != bed_id[0]:
                host('bed_detected', list(bed_id))
                _bed_candidate = bed_id[0]
                _bed_seen_at = _now()
            elif _since(_bed_seen_at) >= BED_CONFIRM_MS:
                placed += 1
                power(True, ', ' + bed_id[0])
        return
    _bed_candidate = None
    if not bed_power:
        return
    if _bed_missing_at is None:
        _bed_missing_at = _now()
    elif _since(_bed_missing_at) >= REMOVED_MS:
        host('bed_removed', list(bed_id))
        placed += 1
        _bed_missing_at = None
        power(False, ', removed')

def check_probe():
    '''BED_PROBE: the bed's trigger, already in series with the touch line.'''
    global _probe_ok
    ok = bool(bed_probe.value())
    if ok != _probe_ok:
        _probe_ok = ok
        host('bed_probe', {'hop': 0, 'ok': ok})
        if _debug:
            log('bed>>probe ' + ('ok' if ok else 'triggered'))

def tool():
    val = tool_id.read_u16()
    kind = 'none' if val > NO_TOOL else 'passive' if val < 2000 else 'id'
    host('tool', {'hop': 0, 'adc': val, 'kind': kind})
    return val, kind


def diag():
    global _loop_max, _diag_at, _rails
    secs = max(_since(_diag_at), 1) / 1000
    regs = _hex(adc.regs)
    log('diag>>adc: %s, regs %s, %d sps set, %.1f/s measured' % (_fault or 'ok', regs, adc.sps, CELL.count / secs))
    log('diag>>tare %s, %.1f counts/g (%s)' % (None if CELL.tare_q is None else CELL.tare_q >> 8, CELL.k,
                                             'calibrated' if calibrated else 'estimate'))
    log('diag>>threshold %.2f g, release %.2f g, armed %s, line %s, loop max %d ms' % (
        threshold_g, release_g, armed, 'touched' if line_touched() else 'ok', _loop_max))
    log('diag>>samples behind the IRQ ring: %d since boot' % _overruns)
    log('diag>>rails %d since the last diag, %d bad samples since boot; negative trip %.2f g' % (
        _rails, _iv[15], neg_threshold_g))
    log('diag>>bed %s (adc %d), power %s, probe %s; +5V_SW %s; tool %s (adc %d)' % (
        read_bed_id()[0], bed_detect.read_u16(), bed_power, 'ok' if bed_probe.value() else 'triggered',
        'on' if sw_5v.value() else 'off', tool()[1], tool_id.read_u16()))
    log('diag>>bed link: %s' % json.dumps(link.stats()))
    log('diag>>longest, us: ' + ', '.join('%s %d' % (n, v) for n, v in zip(SECTIONS, _sect)))
    for i in range(len(_sect)):
        _sect[i] = 0
    _loop_max, _diag_at, _rails = 0, _now(), 0
    CELL.count = 0
    start_job('noise', NOISE_MS, noise_done)


# Commands
def parse(cmd):
    '''b'calibrate(100)' -> ('calibrate', ['100'])'''
    i = cmd.find(b'(')
    if i < 0 or not cmd.endswith(b')'):
        return cmd.decode(), []
    inner = cmd[i + 1:-1].decode().strip()
    return cmd[:i].decode(), [a.strip() for a in inner.split(',')] if inner else []

# The host's I2C, one transaction per command (like Linux's I2C_RDWR): i2c(id,addr,part,..), each
# part w<hex> to write or r<n> to read, repeated starts between them; a first part t<us> sets the
# timeout for this one (a PN532 stretches the clock while it wakes: cut off mid-byte, it holds the
# bus). -> an `i2c` line: id, ok, and the hex of each read or the error.
def i2c_transfer(args):
    rid, addr, parts = args[0], int(args[1]), args[2:]
    if qwiic is None:
        host('i2c', {'id': rid, 'ok': False, 'error': 'no i2c in the node'})
        return
    timeout = QWIIC_TIMEOUT
    if parts and parts[0][0] == 't':
        timeout, parts = int(parts[0][1:]), parts[1:]
    if timeout != _qwiic_timeout:
        qwiic_open(timeout)
    out = []
    try:
        for i, part in enumerate(parts):
            stop = i == len(parts) - 1
            if part[0] == 'w':
                qwiic.writeto(addr, binascii.unhexlify(part[1:]), stop)
            else:
                out.append(binascii.hexlify(qwiic.readfrom(addr, int(part[1:]), stop)).decode())
    except (OSError, ValueError) as e:
        qwiic_recover()
        host('i2c', {'id': rid, 'ok': False, 'error': repr(e)})
        return
    host('i2c', {'id': rid, 'ok': True, 'data': out})


def i2c_scan(rid):
    '''The addresses that answer. Not while the bus is held: 112 timeouts outlast the watchdog.'''
    if qwiic is None:
        host('i2c', {'id': rid, 'ok': False, 'error': 'no i2c in the node', 'scan': []})
        return
    if not qwiic_idle():
        qwiic_recover()
    if not qwiic_idle():
        sda, scl = qwiic_lines()
        host('i2c', {'id': rid, 'ok': False, 'error': 'the bus is held low', 'scan': [], 'sda': sda, 'scl': scl})
        return
    try:
        host('i2c', {'id': rid, 'ok': True, 'scan': qwiic.scan()})
    except OSError as e:
        qwiic_recover()
        host('i2c', {'id': rid, 'ok': False, 'error': repr(e), 'scan': []})


def trip_set(mode, a=0, b=0, flat=0, rise=0, top=0, sustain=1, ramp=0):
    '''The IRQ's trip mode and its state, all at once.'''
    v = _iv
    state = disable_irq()
    v[21], v[22], v[23], v[28], v[30] = a, b, flat, rise, top
    v[32], v[33] = max(1, sustain), ramp
    v[24] = v[25] = v[26] = v[27] = v[29] = v[31] = v[34] = v[35] = 0
    v[20] = mode
    enable_irq(state)

def trip(args):
    '''trip(off) | trip(band,<lo g>,<hi g>[,<sustain ms>[,<ramp g/s>]]) |
    trip(pierce,<min g>,<drop g>,<flat ms>[,<rise g>[,<max g>]]):
    the touch line's rule instead of the threshold (the knife, 2026-11-20), latched once it trips, until
    trip(off) or an arm. band, a cut's guard: touched over hi, and under lo once lo was reached (lo 0: no
    low side); out of band for `sustain` ms in a row (0: at once), hi rising by `ramp` g/s from now. pierce, a dig: from min on, touched on a drop of `drop` from the highest, or when the force
    has not risen by `rise` (drop / 2) for `flat` ms (0: no plateau trip), or over max (0: none).'''
    k = CELL.k
    try:
        a = [float(x) for x in args[1:]]
    except ValueError:
        a = None
    mode = args[0]
    if mode == 'off' and not a:
        trip_set(0)
        log('trip>>off')
    elif mode == 'band' and a is not None and 2 <= len(a) <= 4 and 0 <= a[0] < a[1] \
            and (len(a) < 3 or a[2] >= 0) and (len(a) < 4 or 0 <= a[3] <= 1000):
        sustain = a[2] if len(a) > 2 else 0.0
        ramp = a[3] if len(a) > 3 else 0.0
        trip_set(1, int(a[0] * k), int(a[1] * k), sustain=int(sustain * adc.sps / 1000),
                 ramp=int(ramp * k * 1024 / adc.sps))
        log('trip>>band %.2f..%.2f g' % (a[0], a[1])
            + (', sustain %d ms, ramp %.2f g/s' % (sustain, ramp) if len(a) > 2 else ''))
    elif mode == 'pierce' and a is not None and 3 <= len(a) <= 5 and a[0] > 0 and a[1] > 0 and a[2] >= 0 \
            and (len(a) < 4 or a[3] >= 0) and (len(a) < 5 or a[4] == 0 or a[4] > a[0]):
        rise = a[3] if len(a) > 3 else a[1] / 2
        top = a[4] if len(a) > 4 else 0.0
        trip_set(2, int(a[0] * k), int(a[1] * k), int(a[2] * adc.sps / 1000), int(rise * k), int(top * k))
        log('trip>>pierce from %.2f g, drop %.2f g, flat %d ms, rise %.2f g, max %.2f g' % (a[0], a[1], a[2], rise, top))
    else:
        log('trip>>refused: %s' % ', '.join(args))

def handle(frame):
    global _debug, _stream, stream_ms, threshold_g, release_g, neg_threshold_g, armed, _raw_on, _raw_len
    if frame.type != T_CMD:
        return
    name, args = parse(frame.payload)
    if name == 'ping':
        hello()
    elif name == 'reset':
        reset()
    elif name == 'debug_on':
        _debug = True
    elif name == 'debug_off':
        _debug = False
    elif name == 'diag':
        diag()
    elif name == 'tare' or name == 'calibrate' and not args:
        start_job('tare', TARE_ALL_MS, tare_done)
    elif name == 'calibrate':
        calibrate(float(args[0]))
    elif name == 'threshold' and args:
        g = float(args[0])
        release = float(args[1]) if len(args) > 1 else g * 0.7
        neg = float(args[2]) if len(args) > 2 else NEG_THRESHOLD_G
        if not 0 < release <= g or neg < 0:
            log('threshold>>refused: %s (0 < release <= threshold, negative >= 0)' % ', '.join(args))
            return
        threshold_g, release_g, neg_threshold_g = g, release, neg
        log('threshold>>%.2f g, release %.2f g, negative %.2f g' % (threshold_g, release_g, neg_threshold_g))
    elif name == 'flip':
        CELL.sign = -CELL.sign
        _iv[5] = CELL.sign
        save_cal()
        log('flip>>sign %d' % CELL.sign)
    elif name == 'stream' and args:
        _stream = args[0] == 'on'
    elif name == 'trip' and args:
        trip(args)
    elif name == 'raw' and args:
        _raw_on = args[0] == 'on'
        _raw_len = 0
        log('raw>>' + ('on' if _raw_on else 'off'))
    elif name == 'rate' and args:
        stream_ms = max(10, int(1000 / float(args[0])))
    elif name == 'arm' and args:
        if args[0] in (ROLE, 'all') and job_name != 'tare_arm':     # one arming: one reply
            armed = False
            if _iv[20]:
                trip_set(0)             # a probe's arm: the threshold's rule again
                log('trip>>off (arm)')
            if job_name == 'noise':     # diag()'s 2 s check gives way (it held arms off: no reply)
                stop_job()
                log('diag>>noise check stopped by arm')
            if not start_job('tare_arm', TARE_MS, arm_done):
                host('armed', {'hop': 0, 'role': ROLE, 'armed': False})
    elif name == 'stall' and args:
        # A test: the main loop busy for <ms>; the touch line must keep working.
        t = _now()
        while _since(t) < int(args[0]):
            wdt.feed()
    elif name == 'disarm':
        armed = False
        if job_name == 'tare_arm':
            stop_job()
        host('armed', {'hop': 0, 'role': ROLE, 'armed': False})
    elif name == 'power_on':
        power(True, ', by hand')
    elif name == 'power_off':
        power(False, ', by hand')
    elif name == 'read_bed_id':
        host('read_bed_id', list(read_bed_id()) + [placement()])
    elif name == 'sw5v' and args:
        sw_5v.value(1 if args[0] == 'on' else 0)
        log('sw5v>>' + ('on' if sw_5v.value() else 'off'))
    elif name == 'i2c' and len(args) >= 2:
        i2c_transfer(args)
    elif name == 'i2c_scan':
        i2c_scan(args[0] if args else '')
    elif name == 'servo' and len(args) == 2:
        servo(int(args[0]), int(args[1]))
    elif name == 'pins' and args:
        pin_probe([int(a) for a in args])
    elif name == 'px' and args:
        px(args)
    elif name == 'tune' and len(args) >= 2:
        tune(args)
    elif name == 'tool':
        val, kind = tool()
        log('tool>>%s (adc %d)' % (kind, val))


# The buzzer's notes, timed here (2026-11-19): the host's timers stall behind a dwell longer than
# Klipper's 1 s buffer, so a tune came out as its last notes. A note written this late is shortened;
# one with under TUNE_LATE_MS left is dropped. -> a `tune>>` line when the queue runs out.
TUNE_MAX = 256
TUNE_LATE_MS = 20
_notes = []                     # (due ticks, addr, hz, ms), in time order
_tune_stats = [0, 0, 0]         # played, dropped, latest ms


def tune(args):
    now = _now()
    base = time.ticks_add(now, int(args[1]))
    for a in args[2:]:
        hz, ms, at = (int(x) for x in a.split(':'))
        _notes.append((time.ticks_add(base, at), int(args[0]), hz, ms))
    _notes.sort(key=lambda n: time.ticks_diff(n[0], now))
    del _notes[:-TUNE_MAX]


def check_tune():
    if not _notes or time.ticks_diff(_now(), _notes[0][0]) < 0:
        return
    while _notes and time.ticks_diff(_now(), _notes[0][0]) >= 0:
        due, addr, hz, ms = _notes.pop(0)
        late = time.ticks_diff(_now(), due)
        left = ms - late
        _tune_stats[2] = max(_tune_stats[2], late)
        if left < TUNE_LATE_MS or qwiic is None:
            _tune_stats[1] += 1
            continue
        if _qwiic_timeout != QWIIC_TIMEOUT:
            qwiic_open()
        try:
            qwiic.writeto(addr, hz.to_bytes(4, 'little') + left.to_bytes(4, 'little'))
            _tune_stats[0] += 1
        except OSError:
            qwiic_recover()
            _tune_stats[1] += 1
    if not _notes:
        log('tune>>played %d, dropped %d, late %d ms' % tuple(_tune_stats))
        _tune_stats[:] = [0, 0, 0]


# Bench command (2026-11-14): servo(<us>,<ms>) one timed pulse train on GP3, then off.
def servo(us, ms):
    global servo_pwm, _servo_off_at
    if servo_pwm is None:
        servo_pwm = PWM(Pin(SERVO_PIN), freq=50)
    servo_pwm.duty_ns(max(500, min(2500, us)) * 1000)
    _servo_off_at = time.ticks_add(_now(), max(0, min(3000, ms)))
    log('servo>>%d us for %d ms' % (us, ms))

def check_servo():
    global _servo_off_at
    if _servo_off_at is not None and time.ticks_diff(_now(), _servo_off_at) >= 0:
        servo_pwm.duty_ns(0)
        _servo_off_at = None
        log('servo>>off')

def pin_probe(pins):
    '''Each pin read with the internal pull-up, then the pull-down (~50k): a pin that follows
    both floats; one that holds against them is driven or loaded outside. Pins are left plain
    inputs: reset() afterwards (GP0 belongs to the link's PIO).'''
    out = []
    for n in pins:
        p = Pin(n, Pin.IN, Pin.PULL_UP)
        time.sleep_us(500)
        up = p.value()
        p.init(Pin.IN, Pin.PULL_DOWN)
        time.sleep_us(500)
        out.append('GP%d up>%d down>%d' % (n, up, p.value()))
        p.init(Pin.IN)
    log('pins>>' + ', '.join(out))

def px(args):
    '''px(<first>,<hex>,..): strip pixels from <first> (0 = the strip's first, not the status
    pixel); px(off) clears. Capped at 0.2: F980 shares +5V_LOAD with the servo.'''
    global _led
    if args[0] == 'off':
        first, colors = 0, ['000000'] * STRIP
    else:
        first, colors = int(args[0]), args[1:]
    rgb = None
    for i, c in enumerate(colors):
        if 0 <= first + i < STRIP:
            rgb = tuple(int(c[k:k + 2], 16) * 51 // 255 for k in (0, 2, 4))
            npx[1 + first + i] = rgb
    _led = None             # set_led() writes pixel 0 and the chain with it, once
    log('px>>%d from %d, last %s' % (len(colors), first, rgb))


def on_hello_timer(t):
    global _hello_due
    _hello_due = True

def set_led():
    global _led
    if _fault:
        color = LED_FAULT
    elif job:
        color = LED_ACT
    elif line_touched():
        color = LED_TOUCH
    elif bed_power and _heard_at is not None and _since(_heard_at) < 500:
        color = LED_HEARD
    elif bed_power:
        color = LED_BED if _now() // 250 % 2 else LED_OFF
    else:
        color = LED_IDLE
    if color != _led:
        npx[0] = color
        npx.write()
        _led = color

def on_boot():
    load_cal()
    hello()
    timer_hello.init(period=12345, mode=Timer.PERIODIC, callback=on_hello_timer)
    update_line()
    setup_adc()             # starts the first tare once it works

SECTIONS = ('host', 'adc', 'check', 'job', 'bed', 'stream', 'led')
_sect = [0] * len(SECTIONS)     # longest of each part of step(), µs, since diag()

def _mark(i, t):
    now = time.ticks_us()
    d = time.ticks_diff(now, t)
    if d > _sect[i]:
        _sect[i] = d
    return now

def step():
    global _hello_due, _loop_max
    t0 = _now()
    t = time.ticks_us()
    for frame in link.poll():
        handle(frame)
    cmd = bridge.read_command()
    if cmd:
        bridge.from_host(cmd, handle)
    if _hello_due:
        _hello_due = False
        hello()
    t = _mark(0, t)

    drain()
    t = _mark(1, t)
    check_adc()
    t = _mark(2, t)
    run_job()
    sync_irq()              # tare, thresholds, hold: cheap enough every loop
    update_line()
    t = _mark(3, t)
    check_bed()
    check_probe()
    check_servo()
    check_tune()
    t = _mark(4, t)

    if _stream and _since(_stream_at) >= stream_ms:
        send_sample()
    t = _mark(5, t)
    set_led()
    wdt.feed()
    _mark(6, t)
    _loop_max = max(_loop_max, _since(t0))


def turn():
    '''One pass of the main loop. An error is reported; the line reads touched until a pass goes through.'''
    global _line
    try:
        step()
        guard.ok()
    except Exception as e:
        touch_out.value(0)
        _line = None
        guard.error(e)

def main():
    on_boot()
    while True:
        turn()


timer_hello = Timer(-1)
guard = Guard(log)
if __name__ != '__lit_rig__':       # micropython/tests/lit_rig.py runs it on a virtual clock
    main()
