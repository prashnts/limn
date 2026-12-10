# Limn - the vacuum bed's chamber pressure: a BMP280 (or a BME280) on LIT's Qwiic port
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# The sensor sits in chamber L, under the paper. Suction = the room's pressure - the chamber's; the
# room's is the chamber's own once the fans have been off for AMBIENT_SETTLE s (kept while they run,
# its age reported: the weather moves it ~10-100 Pa an hour, the fans pull a few hundred).
# The chip runs on its own (normal mode, its IIR filter on); a read is one 6-byte burst.
import logging
import struct

ID_REG, RESET_REG, CTRL_HUM, CTRL_MEAS, CONFIG_REG, DATA_REG, CALIB_REG = 0xD0, 0xE0, 0xF2, 0xF4, 0xF5, 0xF7, 0x88
CHIPS = {0x58: 'BMP280', 0x60: 'BME280'}
# Pressure x8, temperature x1, normal mode; 125 ms standby, IIR filter 4: a sample every ~145 ms,
# ~0.5 Pa noise, a step settles to 90 % in ~1 s
MEAS = (0b001 << 5) | (0b100 << 2) | 0b11
CONFIG = (0b010 << 5) | (0b010 << 2)
READ_EVERY = 0.5            # s between reads
RETRY_EVERY = 10.0          # s between setups while the chip doesn't answer
AMBIENT_SETTLE = 5.0        # s with the fans off before the chamber reads the room


def compensate(raw, cal):
    '''(Pa, °C) from the 6 data bytes (0xF7..0xFC) and the 24 calibration bytes (0x88..0x9F),
    the datasheet's floating-point formulas (BMP280 3.11.3, BME280 8.1).'''
    t1, t2, t3, p1, p2, p3, p4, p5, p6, p7, p8, p9 = struct.unpack('<HhhHhhhhhhhh', bytes(cal[:24]))
    adc_p = (raw[0] << 12) | (raw[1] << 4) | (raw[2] >> 4)
    adc_t = (raw[3] << 12) | (raw[4] << 4) | (raw[5] >> 4)
    v1 = (adc_t / 16384. - t1 / 1024.) * t2
    v2 = (adc_t / 131072. - t1 / 8192.) ** 2 * t3
    t_fine = v1 + v2
    v1 = t_fine / 2. - 64000.
    v2 = v1 * v1 * p6 / 32768. + v1 * p5 * 2.
    v2 = v2 / 4. + p4 * 65536.
    v1 = (p3 * v1 * v1 / 524288. + p2 * v1) / 524288.
    v1 = (1. + v1 / 32768.) * p1
    if v1 == 0:
        raise ValueError("BMP280: calibration reads zero")
    p = (1048576. - adc_p - v2 / 4096.) * 6250. / v1
    p += (p9 * p * p / 2147483648. + p * p8 / 32768. + p7) / 16.
    return p, t_fine / 5120.


class Bmp280:
    '''The chip on an i2c.Bus (transfer(addr, *parts)). Raises OSError (the bus), ValueError (the chip).'''

    def __init__(self, bus, address=0x76):
        self.bus, self.address = bus, address
        self.chip = None
        self.cal = None

    def setup(self):
        cid = self.bus.transfer(self.address, bytes([ID_REG]), 1)[0][0]
        if cid not in CHIPS:
            raise ValueError(f"0x{self.address:02x} is no BMP280/BME280 (id 0x{cid:02x})")
        self.cal = self.bus.transfer(self.address, bytes([CALIB_REG]), 24)[0]
        # config is only taken in sleep mode
        self.bus.transfer(self.address, bytes([CTRL_MEAS, 0]))
        if cid == 0x60:
            self.bus.transfer(self.address, bytes([CTRL_HUM, 0]))      # humidity skipped
        self.bus.transfer(self.address, bytes([CONFIG_REG, CONFIG]))
        self.bus.transfer(self.address, bytes([CTRL_MEAS, MEAS]))
        self.chip = CHIPS[cid]

    def read(self):
        '''(Pa, °C), the chip's newest sample.'''
        raw = self.bus.transfer(self.address, bytes([DATA_REG]), 6)[0]
        if raw[:3] == b'\x80\x00\x00':
            raise ValueError("BMP280: no sample yet")       # the reset value: not measured
        return compensate(raw, self.cal)


class Vacuum:
    '''Reads the chamber every READ_EVERY s in a reactor timer; fans_on() -> the fans' state (the
    `output_pin vacuum`), None: unknown. say(text) for the console.'''

    def __init__(self, reactor, sensor, fans_on=lambda: None, say=None):
        self.reactor, self.sensor, self.fans_on = reactor, sensor, fans_on
        self.say = say or (lambda text: None)
        self.timer = None
        self.ok = False
        self.pa = self.c = self.at = None
        self.ambient = self.ambient_at = None
        self.off_since = None
        self.error = None
        self.reads = self.errors = 0

    def start(self):
        if self.timer is None:
            self.timer = self.reactor.register_timer(self._tick, self.reactor.NOW)

    def stop(self):
        if self.timer is not None:
            self.reactor.unregister_timer(self.timer)
            self.timer = None

    def _tick(self, eventtime):
        try:
            if not self.ok:
                self.sensor.setup()
                self.ok, self.error = True, None
                self.say(f"[Vacuum] {self.sensor.chip} at 0x{self.sensor.address:02x}")
                return eventtime + READ_EVERY      # its first sample is ~0.15 s away
            pa, c = self.sensor.read()
        except (OSError, ValueError, TimeoutError) as e:
            self.errors += 1
            if self.ok:
                self.ok = False
                self.say(f"[Vacuum] lost the pressure sensor: {e}")
            elif self.error is None:
                logging.info("[Vacuum] no pressure sensor: %s", e)
            self.error = str(e)
            return eventtime + RETRY_EVERY
        self.reads += 1
        self.pa, self.c, self.at = pa, c, eventtime
        if self.fans_on():
            self.off_since = None
        else:
            if self.off_since is None:
                self.off_since = eventtime
            if eventtime - self.off_since >= AMBIENT_SETTLE:
                self.ambient, self.ambient_at = pa, eventtime
        return eventtime + READ_EVERY

    def suction(self):
        '''Pa the chamber is under the room, None: not known.'''
        if self.pa is None or self.ambient is None:
            return None
        return self.ambient - self.pa

    def status(self, eventtime):
        s = self.suction()
        return {
            'ok': self.ok,
            'chip': self.sensor.chip,
            'on': self.fans_on(),
            'pa': None if self.pa is None else round(self.pa, 1),
            'c': None if self.c is None else round(self.c, 2),
            'age': None if self.at is None else round(eventtime - self.at, 1),
            'ambient': None if self.ambient is None else round(self.ambient, 1),
            'ambient_age': None if self.ambient_at is None else round(eventtime - self.ambient_at),
            'suction': None if s is None else round(s, 1),
            'error': self.error,
        }

    def describe(self, eventtime):
        st = self.status(eventtime)
        fans = {True: 'fans on', False: 'fans off', None: 'fans ?'}[st['on']]
        if not st['ok']:
            return f"[Vacuum] {fans}, no pressure sensor ({st['error'] or 'not read yet'})"
        if st['pa'] is None:
            return f"[Vacuum] {fans}, {st['chip']} found, no reading yet"
        room = 'room not read yet (fans off 5 s reads it)' if st['ambient'] is None else \
            f"room {st['ambient']:.0f} Pa {st['ambient_age'] // 60} min ago"
        suction = '' if st['suction'] is None else f"suction {st['suction']:.0f} Pa, "
        return f"[Vacuum] {fans}, {suction}chamber {st['pa']:.0f} Pa, {room}, {st['c']:.1f} °C"
