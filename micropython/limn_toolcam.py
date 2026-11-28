# Tool camera - an OVM6946 tip read by the RP2350's own ADC, LEDs round the lens
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# The sensor (4 wires: AVDD, AGND, XVCLK, VOUT) gets its clock from one PIO pin
# and puts out its pixels as an analog level on VOUT. The chip's ADC samples
# VOUT far slower than the pixels, but locked to the clock (both come from the
# same crystal), so each frame sees other pixels and the host puts them
# together (equivalent time). The registers (exposure, gain) are written by
# driving VOUT itself for a few bits in the vertical blank.
#
# Clocks: sys 144 MHz = 3 x the ADC's 48 MHz; VCLK 4 MHz = 36 PIO cycles.
#   SM0 VCLK, all the time while driving.
#   SM2 ticks once a frame, SM3 writes the registers' bits onto VOUT (`arm`).
#   The ADC by DMA into BUF (`snap`).
# AVDD: straight from GPIOs (node "power"), switched together: off stops the
# clock first (never a clock into an unpowered sensor). Off + on = registers
# back to power-up.
#
# Commands (USB):
#   led(<mask>[, <level>..])  bit k = LED k of node "leds"; a level per LED in ‰ (PWM a line long)
#   power(0|1)
#   drive(<hz>)  stop()      VCLK on/off (drive wakes the sensor: XVCLK high `wake_ms`, then the clock)
#   sleep()                  XVCLK held high: the sensor powers down; drive() wakes it
#   snap(<samples>, <step>, <bits>)  -> a `bulk` line + the raw samples (lib/bridge.py)
#   stream(<samples>, <step>, <bits>)  the same, sent while sampling: `bulk` {n, stream}, the bytes,
#                            then the reply {crc, samples, us, ..}; info() has stream: true
#   adc(<src>, <div>)        the ADC's clock: 0 = pll_usb 48 MHz, 1 = pll_sys / div (72 MHz at 2)
#   arm(<ticks>, <offset>, <bits>, <word>..)  one register write onto VOUT
#   tip(<k>)                 VOUT of tip k into the ADC (node "vout")
#   wiring()                 which tip wires reach the sensor: pulls with it on, and the diode clamp with it off
#   imu_scan()  imu_who()    the head's MPU-9250/9255 (node "imu": I2C bus, pins, address): the bus, WHO_AM_I
#   imu_read(<n>)            accel x, y, z (raw, +-8 g: 4096 a g), the mean of n reads, and the temperature
#   imu(<ms>)                accel streamed from the FIFO at 1 kHz until ms or any line from the host: per
#                            read an `imu` line {n, us: the count's time} then n bytes (x, y, z int16
#                            big-endian a sample; the oldest first, at most 84: a read takes ~13 ms);
#                            the reply {samples, us, overflow}
#   info()  ping()  reset()  debug_on()  debug_off()
# Status pixel (node "led", LIT's colours): idle warm = asleep or not clocked, dim = awake,
# teal = a capture, white = a register write pending, red = a command failed (5 s).
import sys
import json
import time
import binascii
import rp2
import machine
from array import array
from machine import Pin, Timer, WDT, PWM, reset
from neopixel import NeoPixel
from link import load_node, from_config, Guard, T_CMD, T_HELLO, T_LOG
from bridge import Bridge, teeprint, bulk


wdt = WDT(timeout=8000)
NODE = load_node()
ROLE = NODE.get('role', 'toolcam')
EMBLEM = 'Limn - Tool Camera v0'

SYS = 144_000_000
ADC_HZ = 48_000_000
FRAME_VCLK = 924 * 144      # measured: a line 144 VCLKs, a frame 924 lines

RP2350 = 'RP2350' in getattr(__import__('sys').implementation, '_machine', '')
ADC_BASE, DREQ_ADC = (0x400A0000, 48) if RP2350 else (0x4004C000, 36)
ADC_CS, ADC_FCS, ADC_FIFO, ADC_DIV = (ADC_BASE + o for o in (0x00, 0x08, 0x0C, 0x10))
CLK_ADC_CTRL, CLK_ADC_DIV, DIV_SHIFT = (0x4001006C, 0x40010070, 16) if RP2350 else (0x40008060, 0x40008064, 8)
SIO_SET, SIO_CLR = (0xD0000018, 0xD0000020) if RP2350 else (0xD0000014, 0xD0000018)
PADS = 0x40038000 if RP2350 else 0x4001C000     # PADS_BANK0, GPIOn at 4 + 4n
PWM_BASE = 0x400A8000 if RP2350 else 0x40050000  # slice s at + 0x14 s: CSR DIV CTR CC TOP

XVCLK = NODE['xvclk']
VOUT = NODE['vout']                 # one ADC pin per tip
LED_PINS = NODE.get('leds', [])
LEDS = [Pin(p, Pin.OUT, value=0) for p in LED_PINS]    # gates without pull-downs: low first, then PWM
POWER = NODE.get('power', [])
WAKE_MS = NODE.get('wake_ms', 0)   # XVCLK high before the clock starts (drive)
npx = NeoPixel(Pin(NODE['led']), 1) if 'led' in NODE else None
LED_IDLE = (0x13, 0x9, 0x5)         # as limn_lit.py
LED_AWAKE = (0x30, 0x0, 0x10)
LED_ACT = (0x0, 0x6D, 0x70)
LED_FAULT = (0x0, 0x60, 0x0)
LED_HEARD = (0x30, 0x30, 0x30)
FAULT_MS = 5000
CHUNK = 4096                        # stream(): USB writes this big
ZERO = memoryview(bytes(256))       # stream(): what pads a capture cut short (BUF leaves little heap)

IMU = NODE.get('imu')                # {"i2c": 1, "sda": 10, "scl": 11, "int": 12, "addr": 104}
IMU_FIFO = bytearray(504)           # 84 samples: under the chip's 512-byte FIFO, whole samples
_i2c = None

BUF = None
for kb in (400, 320, 256, 192, 128):
    try:
        BUF = bytearray(kb * 1024)
        break
    except MemoryError:
        pass

link = from_config(NODE)
bridge = Bridge(link)
_debug = False
_hello_due = False


def clocks(n):
    '''VCLK alone on one side-set pin: high for the first half of n cycles.'''
    h = n // 2
    s = [(lv, k) for lv, t in ((1, h), (0, n - h)) for k in [7] * (t // 8) + ([t % 8 - 1] if t % 8 else [])]
    @rp2.asm_pio(sideset_init=rp2.PIO.OUT_LOW)
    def prog():
        wrap_target()
        for side, delay in s:
            nop().side(side)[delay]
        wrap()
    return prog


@rp2.asm_pio()
def tick():
    '''IRQ 4 once a frame: x + 3 cycles a pass.'''
    pull(block)
    wrap_target()
    mov(x, osr)
    irq(4)
    label('d')
    jmp(x_dec, 'd')
    wrap()


@rp2.asm_pio(out_init=rp2.PIO.OUT_LOW, set_init=rp2.PIO.OUT_LOW, out_shiftdir=rp2.PIO.SHIFT_LEFT,
             autopull=True, pull_thresh=32, fifo_join=rp2.PIO.JOIN_TX)
def writer():
    '''Waits ticks + 1 frames and offset + 1 cycles, then bits + 1 bits of 144 cycles (4 VCLKs).'''
    wrap_target()
    set(pindirs, 0)
    out(x, 32)                  # ticks
    out(y, 32)                  # offset
    irq(clear, 4)
    label('t')
    wait(1, irq, 4)
    jmp(x_dec, 't')
    label('d')
    jmp(y_dec, 'd')
    out(x, 32)                  # bits
    set(pindirs, 1)
    label('b')
    out(pins, 1)    [31]
    nop()           [31]
    nop()           [31]
    nop()           [31]
    jmp(x_dec, 'b') [15]
    out(null, 32)               # the rest of the last word
    wrap()


_sm0 = _prog = _drive = _period = None
_sm2 = _sm3 = None
_resume = None
_tip = 0
_powered = False
_asleep = False
_led = None
_failed_at = None


def _unarm():
    global _sm2, _sm3
    if _sm3:
        for sm in (_sm2, _sm3):
            sm.active(0)
        for prog in (tick, writer):
            rp2.PIO(0).remove_program(prog)
        Pin(VOUT[_tip], Pin.IN)
    _sm2 = _sm3 = None


def stop():
    global _sm0, _prog, _drive, _period, _asleep
    _unarm()
    if _sm0:
        _sm0.active(0)
        rp2.PIO(0).remove_program(_prog)
    _sm0 = _prog = _drive = _period = None
    _asleep = False
    Pin(XVCLK, Pin.IN)


def drive(hz=4_000_000, n=36, wake_ms=-1):
    '''VCLK at hz (n PIO cycles a pixel, the divider kept whole). Returns the real rate.
    wake_ms: XVCLK held high this long first (-1: node "wake_ms"). The sensor powers down while
    XVCLK is high and runs when clocked from there; clocked from low or floating it was seen to
    stay idle (VOUT ~0.29 V, no lines; 2026-11-27).'''
    global _sm0, _prog, _drive, _period
    if POWER and not _powered:
        raise ValueError('power off')
    stop()
    if wake_ms < 0:
        wake_ms = WAKE_MS
    if wake_ms:
        Pin(XVCLK, Pin.OUT, value=1)
        time.sleep_ms(wake_ms)
    div = max(1, round(machine.freq() / (hz * n)))
    _prog = clocks(n)
    _sm0 = rp2.StateMachine(0, _prog, freq=machine.freq() // div, sideset_base=Pin(XVCLK))
    _sm0.active(1)
    if 144 * div * n <= 0x10000:
        led_period(144 * div * n)   # the LEDs' PWM a line long
    _drive, _period = (hz, n, wake_ms), div * n
    return machine.freq() / div / n


def sleep():
    '''The sensor powers down while XVCLK is held high (its supply ~0); drive() wakes it.'''
    global _asleep
    if POWER and not _powered:
        raise ValueError('power off')
    stop()
    Pin(XVCLK, Pin.OUT, value=1)
    _asleep = True


def power(on=1):
    global _resume, _powered
    if not POWER:
        raise ValueError('no power pins')
    if _drive:
        _resume = _drive
    stop()
    machine.mem32[SIO_SET if on else SIO_CLR] = sum(1 << p for p in POWER)
    _powered = bool(on)
    if on and _resume:
        time.sleep_ms(10)
        drive(*_resume)


def tip(k):
    global _tip
    pin = VOUT[k]                   # a bad k fails here, before anything changes
    _unarm()
    _tip = k
    return pin


def arm(ticks, offset, bits, *words):
    '''One write onto VOUT, locked to the frames: the tick runs from the first arm until `stop`.'''
    global _sm2, _sm3
    if _period != 36:
        raise ValueError('drive 4 MHz first')
    if not 0 < bits < 32 * len(words) or len(words) > 5:
        raise ValueError('0 < bits < 32 x words')
    if not _sm3:
        _sm2 = rp2.StateMachine(2, tick, freq=machine.freq())
        _sm3 = rp2.StateMachine(3, writer, freq=machine.freq(), out_base=Pin(VOUT[_tip]), set_base=Pin(VOUT[_tip]))
        _sm2.put(FRAME_VCLK * _period - 3)
        _sm2.active(1)
        _sm3.active(1)
    for w in (ticks - 1, offset - 1, bits - 1) + words:
        _sm3.put(w & 0xFFFFFFFF)
    return _sm3.tx_fifo()


def snap(samples=0, step=101, bits=8, timeout_ms=3000, send=None):
    '''VOUT by the chip's ADC, a sample every `step` cycles of its 48 MHz (96 at least). Needs VCLK
    locked to the ADC. A lost sample would shift every later one: an overflow is an error.
    send(chunk): the samples as they come (USB keeps up with the ADC). -> (data, {samples, us, clk})'''
    if not _period or ADC_HZ * _period % machine.freq():
        raise ValueError('drive first')
    clk = ADC_HZ * _period // machine.freq()
    if step < 96:
        raise ValueError('step >= 96')
    size = 0 if bits == 8 else 1
    count = len(BUF) >> size
    if samples:
        count = min(samples, count)
    pin = VOUT[_tip]
    set_led(LED_ACT)
    machine.ADC(pin)
    if _sm3:
        Pin(pin, Pin.ALT, alt=Pin.ALT_PIO0)     # the writer keeps the pad; the ADC still sees it
    m = machine.mem32
    m[ADC_CS] = 1 | (pin - 26) << 12            # on, AINSEL, not running yet
    while not m[ADC_CS] & 1 << 8:
        pass
    m[ADC_DIV] = (step - 1) << 8
    m[ADC_FCS] = 1 | (bits == 8) << 1 | 1 << 3 | 1 << 24 | 1 << 11
    while not m[ADC_FCS] & 1 << 8:
        m[ADC_FIFO]
    mv = memoryview(BUF)
    sent = 0
    halt_cs = array('I', [1 | (pin - 26) << 12])  # START_MANY off
    dma, halt = rp2.DMA(), rp2.DMA()
    try:
        # the last sample in stops the ADC (a chained channel writes CS): else it went on into a FIFO
        # nobody drained while the CPU was sending, and the overflow flag meant nothing
        halt.config(read=halt_cs, write=ADC_CS, count=1, ctrl=halt.pack_ctrl(inc_read=False, inc_write=False))
        ctrl = dma.pack_ctrl(size=size, inc_read=False, treq_sel=DREQ_ADC, chain_to=halt.channel)
        dma.config(read=ADC_FIFO, write=BUF, count=count, ctrl=ctrl, trigger=True)
        t0 = time.ticks_us()
        m[ADC_CS] = 1 | (pin - 26) << 12 | 1 << 3   # START_MANY
        while dma.active() and time.ticks_diff(time.ticks_us(), t0) < timeout_ms * 1000:
            # a chunk once the DMA is past it (64 bytes behind its count: writes in flight)
            if send and ((count - dma.count) << size) - 64 - sent >= CHUNK:
                send(mv[sent:sent + CHUNK])
                sent += CHUNK
        us = time.ticks_diff(time.ticks_us(), t0)
        m[ADC_CS] = 1                           # stopped already, unless timed out
        over = m[ADC_FCS] & 1 << 11             # sticky: a sample lost while capturing
        done = count - dma.count
    finally:
        for ch in (dma, halt):
            ch.active(0)
            ch.close()
        m[ADC_FCS] = 0
        m[ADC_DIV] = 0
    data = mv[:done << size]
    if send:
        for i in range(sent, len(data), CHUNK):
            send(data[i:i + CHUNK])
    if over:
        raise ValueError('ADC FIFO overflow')
    return data, {'samples': done, 'us': us, 'clk': clk, 'bits': bits, 'tip': _tip}


def adc(src=0, div=1):
    '''The ADC's clock: src 0 = pll_usb (48 MHz, the datasheet's), 1 = pll_sys / div (144 MHz: 48 at 3,
    locked to the PIO's clock; 72 at 2, out of spec). -> {hz, ctrl, div}'''
    global ADC_HZ
    hz = (48_000_000 if src == 0 else machine.freq()) // div
    if src not in (0, 1) or not 1 <= div <= 3 or hz > 72_000_000:
        raise ValueError('src 0 (pll_usb) or 1 (pll_sys), div 1..3, 72 MHz at most')
    m = machine.mem32
    m[ADC_CS] = 0                       # the ADC off, then its clock (the aux mux isn't glitchless)
    m[CLK_ADC_CTRL] = 0
    time.sleep_us(10)
    m[CLK_ADC_DIV] = div << DIV_SHIFT
    m[CLK_ADC_CTRL] = src << 5
    m[CLK_ADC_CTRL] = 1 << 11 | src << 5
    time.sleep_us(10)
    ADC_HZ = hz
    return {'hz': hz, 'ctrl': m[CLK_ADC_CTRL], 'div': m[CLK_ADC_DIV]}


def stream(samples=0, step=101, bits=8):
    '''snap() sent while it is taken (a capture = its sampling, not + the transfer): a `bulk` line
    {n, stream}, the n bytes, then the reply with their crc32 and the meta. An error: zeros up to n,
    then the error reply.'''
    size = 0 if bits == 8 else 1
    n = (min(samples, len(BUF) >> size) if samples else len(BUF) >> size) << size
    teeprint('bulk', json.dumps({'n': n, 'stream': 1}))
    out = sys.stdout.buffer
    crc = sent = 0

    def send(chunk):
        nonlocal crc, sent
        out.write(chunk)
        crc = binascii.crc32(chunk, crc)
        sent += len(chunk)
        wdt.feed()
    try:
        _, meta = snap(samples, step, bits, send=send)
    finally:
        while sent < n:
            send(ZERO[:min(len(ZERO), n - sent)])
    meta['crc'] = crc
    return meta


def wiring():
    '''Which tip wires reach the sensor, nothing driven: each pin's level by the ADC (digital input off: no
    RP2350 pull-down latch) under the pad's weak pull-up, pull-down, none, with the sensor on; then with it
    off (AVDD held at 0), pulled up. On, the VOUT holds its level whatever the pull; XVCLK follows it.
    Off, a VOUT wire that reaches the sensor clamps at one diode (~0.65 V) into its dead supply; an open
    one floats to ~3.1 V. XVCLK floats either way: the OVM6946's clock input has no diode to AVDD
    (2026-11-27). Its wire shows in the supply instead: XVCLK held high powers the sensor down.
    -> {name: {'on': [up, down, none], 'off_up': V}}'''
    stop()
    pins = [('xvclk', XVCLK)] + [('vout%d' % k, v) for k, v in enumerate(VOUT)]
    out = {}

    def read(p, pull):
        adc = machine.ADC(p)
        r = PADS + 4 + 4 * p
        machine.mem32[r] = machine.mem32[r] & ~0b1100 | pull
        time.sleep_ms(10)
        v = round(sum(adc.read_u16() for _ in range(8)) * 3.3 / 8 / 65535, 2)
        machine.mem32[r] = machine.mem32[r] & ~0b1100
        return v
    for name, p in pins:
        out[name] = {'on': [read(p, pull) for pull in (0b1000, 0b0100, 0)]}
    if POWER and _powered:
        power(0)
        time.sleep_ms(200)
        for name, p in pins:
            out[name]['off_up'] = read(p, 0b1000)
        power(1)
    return out


_lit = 0
_levels = [1000] * len(LED_PINS)    # per LED, in ‰ (1000: on all the time)


def _slice(p):
    return PWM_BASE + 0x14 * (p >> 1 & 7)


def led_period(cycles):
    '''The LEDs' PWM period, sys cycles: one sensor line (144 VCLKs). A row integrates whole lines, so
    whole periods: every row gets the same light at any level (as the P4). PWM not locked to the lines
    beats with them: bands (the old "never PWM").'''
    for p in LED_PINS:
        machine.mem32[_slice(p) + 0x04] = 1 << 4      # DIV 1.0 (8.4 fixed point)
        machine.mem32[_slice(p) + 0x10] = cycles - 1  # TOP
    _led_apply()


def _led_apply():
    for k, p in enumerate(LED_PINS):
        a = _slice(p)
        cc = (machine.mem32[a + 0x10] + 1) * _levels[k] // 1000 if _lit >> k & 1 else 0
        v = machine.mem32[a + 0x0C]                   # CC: channel A low half, B high
        machine.mem32[a + 0x0C] = v & 0xFFFF0000 | cc if not p & 1 else v & 0xFFFF | cc << 16


def led(mask=0, *levels):
    '''bit k = LED k of node "leds" lit; levels: each one's in ‰, kept for the masks after. -> both'''
    global _lit
    if levels:
        if len(levels) != len(LED_PINS) or not all(0 <= v <= 1000 for v in levels):
            raise ValueError('a level per LED, 0..1000')
        _levels[:] = levels
    _lit = mask & (1 << len(LED_PINS)) - 1
    _led_apply()
    return {'mask': _lit, 'levels': _levels}


def set_led(color=None):
    '''The status colour: `color`, or the one the state asks for.'''
    global _led
    if npx is None:
        return
    if color is None:
        if _failed_at is not None and time.ticks_diff(time.ticks_ms(), _failed_at) < FAULT_MS:
            color = LED_FAULT
        elif _sm3 and _sm3.tx_fifo():
            color = LED_HEARD
        elif _drive and not _asleep:
            color = LED_AWAKE
        else:
            color = LED_IDLE
    if color != _led:
        npx[0] = color
        npx.write()
        _led = color


def _bus():
    global _i2c
    if not IMU:
        raise ValueError('no "imu" in the node')
    if _i2c is None:
        _i2c = machine.I2C(IMU.get('i2c', 1), sda=Pin(IMU['sda']), scl=Pin(IMU['scl']), freq=IMU.get('hz', 400_000))
    return _i2c


def _imu_w(reg, v):
    _bus().writeto_mem(IMU.get('addr', 0x68), reg, bytes((v,)))


def _imu_r(reg, n):
    return _bus().readfrom_mem(IMU.get('addr', 0x68), reg, n)


def _s16(b, i):
    v = b[i] << 8 | b[i + 1]
    return v - 0x10000 if v & 0x8000 else v


def imu_scan():
    return _bus().scan()


def imu_who():
    '''WHO_AM_I: 0x71 MPU-9250, 0x73 MPU-9255.'''
    return _imu_r(0x75, 1)[0]


def imu_init():
    '''Reset; accel only, +-8 g, 1 kHz (DLPF 218 Hz), FIFO on with accel only.'''
    _imu_w(0x6B, 0x80)              # PWR_MGMT_1: reset
    time.sleep_ms(100)
    _imu_w(0x6B, 0x01)              # PLL clock
    _imu_w(0x6C, 0x07)              # PWR_MGMT_2: gyro off
    _imu_w(0x1A, 0x01)              # CONFIG: DLPF 1 -> 1 kHz internal
    _imu_w(0x19, 0x00)              # SMPLRT_DIV: 1 kHz
    _imu_w(0x1C, 0x10)              # ACCEL_CONFIG: +-8 g
    _imu_w(0x1D, 0x01)              # ACCEL_CONFIG2: 1 kHz, 218 Hz bandwidth
    time.sleep_ms(20)
    _imu_w(0x23, 0x00)              # FIFO_EN off
    _imu_w(0x6A, 0x04)              # USER_CTRL: FIFO reset
    time.sleep_ms(2)


def imu_read(n=16):
    imu_init()
    time.sleep_ms(30)
    acc = [0, 0, 0]
    for _ in range(n):
        b = _imu_r(0x3B, 8)
        for k in range(3):
            acc[k] += _s16(b, 2 * k)
        time.sleep_ms(2)
    t = _s16(_imu_r(0x41, 2), 0) / 333.87 + 21
    return {'x': acc[0] / n, 'y': acc[1] / n, 'z': acc[2] / n, 'per_g': 4096, 'temp': round(t, 1)}


def imu(ms=600_000):
    '''The FIFO streamed (see the header) until `ms` or a line from the host.'''
    imu_init()
    _imu_w(0x6A, 0x40)              # FIFO enable
    _imu_w(0x23, 0x08)              # accel into the FIFO
    out = sys.stdout.buffer
    t0 = time.ticks_us()
    total = over = 0
    mv = memoryview(IMU_FIFO)
    try:
        while time.ticks_diff(time.ticks_us(), t0) < ms * 1000:
            if _imu_r(0x3A, 1)[0] & 0x10:   # INT_STATUS: FIFO overflowed (read clears it)
                over += 1
            us = time.ticks_diff(time.ticks_us(), t0)     # when the FIFO's newest sample was in (~1 ms)
            c = _imu_r(0x72, 2)
            n = min((c[0] << 8 | c[1]) // 6 * 6, len(IMU_FIFO))
            if n:
                _bus().readfrom_mem_into(IMU.get('addr', 0x68), 0x74, mv[:n])
                teeprint('imu', json.dumps({'n': n, 'us': us}))
                out.write(mv[:n])
                total += n // 6
            wdt.feed()
            if bridge.read_command():
                break
            if n < len(IMU_FIFO):
                time.sleep_ms(20)
    finally:
        _imu_w(0x23, 0x00)
        _imu_w(0x6A, 0x04)
        _imu_w(0x6B, 0x40)          # sleep
    return {'samples': total, 'us': time.ticks_diff(time.ticks_us(), t0), 'overflow': over}


def info():
    return {'freq': machine.freq(), 'buf': len(BUF), 'drive': _drive, 'power': _powered, 'tip': _tip,
            'leds': _lit, 'levels': _levels, 'armed': bool(_sm3), 'asleep': _asleep,
            'stream': True, 'adc_hz': ADC_HZ, 'imu': bool(IMU),
            'led_period': machine.mem32[_slice(LED_PINS[0]) + 0x10] + 1 if LED_PINS else None}


def log(text):
    if _debug:
        print(text)
    link.send(T_LOG, text.encode())


def hello():
    link.send(T_HELLO, (ROLE + '>>' + EMBLEM).encode())


def parse(cmd):
    '''b'snap(0, 101, 8)' -> ('snap', [0, 101, 8])'''
    i = cmd.find(b'(')
    if i < 0 or not cmd.endswith(b')'):
        return cmd.decode(), []
    inner = cmd[i + 1:-1].decode().strip()
    return cmd[:i].decode(), [int(a, 0) for a in inner.split(',')] if inner else []


COMMANDS = {'led': led, 'power': power, 'drive': drive, 'stop': stop, 'arm': arm, 'tip': tip, 'wiring': wiring, 'sleep': sleep, 'info': info,
            'stream': stream, 'adc': adc, 'imu_scan': imu_scan, 'imu_who': imu_who, 'imu_read': imu_read, 'imu': imu}


def handle(frame):
    '''Every command answers one `reply` line (or `bulk` for snap): the host waits for it.'''
    global _debug, _failed_at
    if frame.type != T_CMD:
        return
    try:
        name, args = parse(frame.payload)
        if name == 'snap':
            data, meta = snap(*args)
            bulk(meta, data, feed=wdt.feed)
            return
        if name == 'ping':
            hello()
            return
        if name == 'reset':
            reset()
        elif name in ('debug_on', 'debug_off'):
            _debug = name == 'debug_on'
            out = None
        else:
            out = COMMANDS[name](*args)
        teeprint('reply', json.dumps({'cmd': name, 'ok': out}))
    except Exception as e:
        _failed_at = time.ticks_ms()
        teeprint('reply', json.dumps({'cmd': frame.payload.decode(), 'error': repr(e)}))


def on_hello_timer(t):
    global _hello_due
    _hello_due = True


def step():
    global _hello_due
    for frame in link.poll():
        handle(frame)
    cmd = bridge.read_command()
    if cmd:
        bridge.from_host(cmd, handle)
    if _hello_due:
        _hello_due = False
        hello()
    set_led()
    wdt.feed()


machine.freq(SYS)
for p in POWER:                     # low first, then outputs: never one high against one low
    Pin(p, Pin.OUT, value=0)
    machine.mem32[PADS + 4 + 4 * p] |= 3 << 4      # 12 mA (no drive kwarg on rp2)
for p in VOUT:
    Pin(p, Pin.IN)
Pin(XVCLK, Pin.IN)
LED_PWM = [PWM(p, freq=SYS // (144 * 36), duty_u16=0) for p in LEDS]   # still low: CC 0
led_period(144 * 36)                # a line at 4 MHz VCLK; drive() sets it for its own
if POWER:
    power(1)

timer_hello = Timer(-1)
guard = Guard(log)
hello()
timer_hello.init(period=12345, mode=Timer.PERIODIC, callback=on_hello_timer)

while True:
    try:
        step()
        guard.ok()
    except Exception as e:
        guard.error(e)
