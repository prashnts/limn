# The tool camera's host side (limn_cam/toolcam.py): its board's lines and bulk answers, pictures from a frame
import io
import json
import zlib

import numpy as np
import pytest
from PIL import Image

from limn_cam import ovm, toolcam
from limn_cam.toolcam import Board, BoardError, Camera


class FakeSerial:
    '''Answers each command line from a script: {command: [bytes to send back]}.'''

    def __init__(self, script):
        self.script, self.out, self.sent = script, b'', []

    def write(self, data):
        cmd = data.decode().strip()
        self.sent.append(cmd)
        self.out += b''.join(self.script[cmd])

    def reset_input_buffer(self):
        self.out = b''

    def readline(self):
        i = self.out.find(b'\n')
        line, self.out = (self.out, b'') if i < 0 else (self.out[:i + 1], self.out[i + 1:])
        return line

    def read(self, n):
        data, self.out = self.out[:n], self.out[n:]
        return data

    def close(self):
        pass


def line(kind, data):
    return f'!LRT>>{kind}>>{json.dumps(data)}>>\r\n'.encode()


def board(script):
    b = Board.__new__(Board)
    b.port, b.serial, b.log = 'fake', FakeSerial(script), toolcam.deque(maxlen=50)
    return b


def test_reply_and_stray_lines():
    b = board({'info()': [b'debug text\r\n', line('hello', {'hop': 0, 'role': 'toolcam'}),
                          line('reply', {'cmd': 'info', 'ok': {'leds': 5}})]})
    assert b.call('info') == {'leds': 5}
    assert b.log[0] == 'debug text' and b.log[1].startswith('hello')


def test_bulk():
    body = bytes(range(256)) * 10
    b = board({'snap(0, 101, 8)': [line('bulk', {'n': len(body), 'crc': zlib.crc32(body), 'clk': 12}), body]})
    data, meta = b.call('snap', 0, 101, 8)
    assert data == body and meta['clk'] == 12


def test_bulk_crc():
    body = b'\x01' * 100
    b = board({'snap()': [line('bulk', {'n': 100, 'crc': 1}), body]})
    with pytest.raises(BoardError, match='crc'):
        b.call('snap')


def test_error_reply():
    b = board({'drive(4000000)': [line('reply', {'cmd': 'drive(4000000)', 'error': "ValueError('power off')"})]})
    with pytest.raises(BoardError, match='power off'):
        b.call('drive', 4_000_000)


def test_no_answer():
    b = board({'info()': []})
    with pytest.raises(BoardError, match='no answer'):
        b.call('info')


def test_regs_helpers():
    regs = [0x01, 0x80, 0x10, 0x23, 0x89, 0x01, 0, 0]
    assert toolcam.exposure_of(regs) == 0x180 and toolcam.gain_of(regs) == 2.0
    assert toolcam.exposure_of(toolcam.with_exposure(regs, 0x0FF)) == 0xFF
    assert toolcam.with_exposure(regs, 0x0FF)[2:] == regs[2:]


@pytest.mark.parametrize('e, gain, hi, want_e, want_gain', [
    (0x100, 0x00, 0.376, 0x132, 0x10),      # 2026-11-27 bench: 613 > 0x180 x 1.5 -> 2x
    (0x180, 0x00, 0.570, 0x12F, 0x10),
    (0x100, 0x00, 0.45, 0x155, 0x08),       # 512: 1.5x is enough
    (0x180, 0x08, 0.88, None, None),        # close enough
    (0x180, 0x10, 1.6, 0x180, 0x00),        # saturated: half the light, gain dropped first
    (0x010, 0x00, 1.8, 0x008, 0x00),
    (0x180, 0x1F, 0.01, None, None),        # nothing more to give
])
def test_exposure_plan(e, gain, hi, want_e, want_gain):
    regs = toolcam.with_exposure([0x01, 0x80, gain, 0x23, 0x89, 0x01, 0, 0], e)
    out = toolcam.exposure_plan(regs, hi)
    if want_e is None:
        assert out is None
        return
    assert (toolcam.exposure_of(out), out[2]) == (want_e, want_gain)
    assert out[3:] == regs[3:]


def test_want_kept(tmp_path):
    '''The registers asked for outlive the server: after a restart a wake still writes them.'''
    regs = [0x01, 0x31, 0x10, 0x23, 0x89, 0x01, 0, 0]
    cam = Camera('fake', tmp_path)
    assert cam.want is None
    cam.sensor = type('S', (), {'write_regs': lambda self, r: 0})()
    cam.write(regs)
    assert Camera('fake', tmp_path).want == regs
    (tmp_path / 'regs.json').write_text('garbage')
    assert Camera('fake', tmp_path).want is None


def test_idle_unless_asked(tmp_path, monkeypatch):
    '''Idle: LEDs off, no captures; a lease lights them for captures; long idle puts the sensor to sleep,
    and a lease wakes it.'''
    calls = []
    cam = Camera('fake', tmp_path)
    cam.board = type('B', (), {'call': lambda self, *a: calls.append(a)})()
    cam.sensor = type('S', (), {'grab': lambda self: ({'forced': True}, None, {}),
                                'sleep': lambda self: calls.append(('sleep',))})()
    cam.idle()
    cam.idle()
    assert calls == [('led', 0)]                    # once, not every pass
    cam.keep()
    cam.capture()
    assert calls[-1] == ('led', 0xF)
    cam.set_leds(0b0101)
    assert calls[-1] == ('led', 0b0101)             # lit: at once
    cam.idle()
    assert calls[-1] == ('led', 0) and not cam.asleep
    cam.set_leds(0xF)
    assert calls[-1] == ('led', 0)                  # dark: kept for the next capture
    monkeypatch.setattr(toolcam, 'SLEEP_AFTER_S', -1)
    cam.idle()
    assert cam.asleep and calls[-1] == ('sleep',)
    cam.keep()
    assert [n for n, _ in cam.jobs] == ['wake']


@pytest.mark.parametrize('view', toolcam.VIEWS)
def test_render(tmp_path, view):
    f = np.full((ovm.FRAME_LINES, ovm.LINE_CLK), 0.8)
    for k, v in enumerate((0.1, 0.4, 0.4, 0.2)):
        f[12 + k:ovm.WRITE_LINE:4, 72:276] += v
    cam = Camera('fake', tmp_path)
    im = Image.open(io.BytesIO(cam.render(view, frame=f)))
    assert im.size == ((ovm.LINE_CLK, ovm.FRAME_LINES) if view == 'frame' else (408, 404))


def test_render_dark_scene(tmp_path):
    '''A black frame with one lit spot: grey-world can't judge it, the picture isn't black.'''
    f = np.full((ovm.FRAME_LINES, ovm.LINE_CLK), 0.8)
    f[400:440, 150:170] += 0.5
    cam = Camera('fake', tmp_path)
    a = np.asarray(Image.open(io.BytesIO(cam.render('color', frame=f))))
    assert a.max() > 200
