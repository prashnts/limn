# uv run python ext/tests/test_vacuum.py
import struct

from fakes import FakeReactor, run_tests
from limn.vacuum import Bmp280, Vacuum, compensate, AMBIENT_SETTLE, RETRY_EVERY, CTRL_MEAS, MEAS

# The BMP280 datasheet's example (3.12): T1..P9, adc_T 519888, adc_P 415148 -> 25.08 °C, 100653.27 Pa
CAL = struct.pack('<HhhHhhhhhhhh', 27504, 26435, -1000, 36477, -10685, 3024, 2855, 140, -7, 15500, -14600, 6000)


def raw(adc_p, adc_t):
    return bytes([adc_p >> 12, (adc_p >> 4) & 0xFF, (adc_p & 0xF) << 4, adc_t >> 12, (adc_t >> 4) & 0xFF, (adc_t & 0xF) << 4])


class Chip:
    '''A BMP280 on a bus: answers its id, calibration and data; `data` is what 0xF7 reads.'''

    def __init__(self, cid=0x58):
        self.cid, self.data, self.writes, self.gone = cid, raw(415148, 519888), [], False

    def transfer(self, addr, *parts):
        if self.gone or addr != 0x76:
            raise OSError("LIT I2C 0x%02x: OSError(5)" % addr)
        reg = parts[0][0]
        if len(parts) == 1:
            self.writes.append(bytes(parts[0]))
            return []
        return [{0xD0: bytes([self.cid]), 0x88: CAL, 0xF7: self.data}[reg][:parts[1]]]


def test_datasheet_example():
    pa, c = compensate(raw(415148, 519888), CAL)
    assert round(c, 2) == 25.08
    assert abs(pa - 100653.27) < 0.01, pa


def test_setup_writes_config_in_sleep_then_runs():
    chip = Chip()
    sensor = Bmp280(chip)
    sensor.setup()
    assert sensor.chip == 'BMP280'
    assert chip.writes[0] == bytes([CTRL_MEAS, 0]) and chip.writes[-1] == bytes([CTRL_MEAS, MEAS])
    assert abs(sensor.read()[0] - 100653.27) < 0.01


def test_not_a_bmp280():
    try:
        Bmp280(Chip(cid=0x55)).setup()
        assert False
    except ValueError as e:
        assert 'id 0x55' in str(e)


def test_suction_from_the_room_read_with_the_fans_off():
    reactor, chip, fans, said = FakeReactor(), Chip(), [False], []
    vac = Vacuum(reactor, Bmp280(chip), lambda: fans[0], said.append)
    vac.start()
    reactor.pause(2.0)
    assert vac.ok and said == ['[Vacuum] BMP280 at 0x76'] and vac.ambient is None      # not off long enough
    reactor.pause(AMBIENT_SETTLE + 1)
    assert abs(vac.ambient - 100653.27) < 0.01 and abs(vac.suction()) < 0.01
    fans[0] = True
    chip.data = raw(415148 + 3000, 519888)          # the chamber pulled down (a higher adc_P is lower)
    reactor.pause(reactor.t + 2)
    st = vac.status(reactor.t)
    assert st['on'] is True and 300 < st['suction'] < 1000, st
    assert abs(st['ambient'] - 100653.27) < 0.1        # held while the fans run
    fans[0] = False
    chip.data = raw(415148 + 100, 519888)           # the weather moved while they ran
    reactor.pause(reactor.t + AMBIENT_SETTLE + 1)
    assert abs(vac.suction()) < 0.01 and vac.ambient < 100653.27


def test_lost_and_found():
    reactor, chip, said = FakeReactor(), Chip(), []
    vac = Vacuum(reactor, Bmp280(chip), lambda: False, said.append)
    vac.start()
    reactor.pause(1.0)
    chip.gone = True
    reactor.pause(2.0)
    assert not vac.ok and said[-1].startswith('[Vacuum] lost the pressure sensor')
    assert 'no pressure sensor' in vac.describe(reactor.t)
    chip.gone = False
    reactor.pause(2.0 + RETRY_EVERY + 1)
    assert vac.ok and said[-1] == '[Vacuum] BMP280 at 0x76'


if __name__ == '__main__':
    run_tests(globals())
