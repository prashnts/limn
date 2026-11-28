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

    @property
    def in_waiting(self):
        return len(self.out)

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
    b.port, b.serial, b.log, b.rest = 'fake', FakeSerial(script), toolcam.deque(maxlen=50), b''
    return b


def test_reply_and_stray_lines():
    b = board({'info()': [b'debug text\r\n', line('hello', {'hop': 0, 'role': 'toolcam'}),
                          line('reply', {'cmd': 'info', 'ok': {'leds': 5}})]})
    assert b.call('info') == {'leds': 5}
    assert b.log[0] == 'debug text' and b.log[1].startswith('hello')


def test_reply_after_a_cut_line():
    '''Writes the board gave up mid-line (nobody read its port): the reply runs into the cut line, still found.'''
    cut = b'!LRT>>hello>>{"hop": 0, "ro'
    b = board({'info()': [cut + line('reply', {'cmd': 'info', 'ok': {'leds': 1}})]})
    assert b.call('info') == {'leds': 1}
    assert b.log[-1] == cut.decode()


def test_drain():
    '''Unasked lines read while idle, a line not ended yet kept for the next read.'''
    b = board({})
    hello = line('hello', {'hop': 0, 'role': 'toolcam'})
    b.serial.out = hello + b'debug\r\n' + hello[:9]
    b.drain()
    assert list(b.log) == ["hello {'hop': 0, 'role': 'toolcam'}", 'debug'] and b.serial.out == b''
    b.serial.out = hello[9:]
    b.drain()
    assert b.log[-1].startswith('hello') and len(b.log) == 3 and b.rest == b''
    b.drain()
    assert len(b.log) == 3


def test_bulk():
    body = bytes(range(256)) * 10
    b = board({'snap(0, 101, 8)': [line('bulk', {'n': len(body), 'crc': zlib.crc32(body), 'clk': 12}), body]})
    data, meta = b.call('snap', 0, 101, 8)
    assert data == body and meta['clk'] == 12


def test_stream():
    '''Sent while taken: the bytes first, then the reply with their crc and the meta (samples: how many are real).'''
    body = bytes(range(256)) * 10
    meta = {'crc': zlib.crc32(body), 'samples': 2000, 'bits': 8, 'clk': 12, 'us': 690000}
    b = board({'stream(0, 101, 8)': [line('bulk', {'n': len(body), 'stream': 1}), body,
                                     line('reply', {'cmd': 'stream', 'ok': meta})]})
    data, got = b.call('stream', 0, 101, 8)
    assert data == body[:2000] and got['us'] == 690000


def test_stream_error_after_the_bytes():
    '''An error while sampling: zeros up to n, then the error; a bad crc fails too.'''
    b = board({'stream()': [line('bulk', {'n': 100, 'stream': 1}), bytes(100),
                            line('reply', {'cmd': 'stream()', 'error': "ValueError('ADC FIFO overflow')"})]})
    with pytest.raises(BoardError, match='overflow'):
        b.call('stream')
    b = board({'stream()': [line('bulk', {'n': 100, 'stream': 1}), bytes(100),
                            line('reply', {'cmd': 'stream', 'ok': {'crc': 1, 'samples': 100, 'bits': 8}})]})
    with pytest.raises(BoardError, match='crc'):
        b.call('stream')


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


def test_start_fast_adc_and_wake():
    '''A board with `adc`: 72 MHz and step 125; asleep (XVCLK held high): clocked at once, no wait high.'''
    ok = lambda cmd, v=None: line('reply', {'cmd': cmd, 'ok': v})
    info = {'stream': True, 'adc_hz': 48_000_000, 'power': True, 'drive': None, 'asleep': True}
    b = board({'info()': [ok('info', info)], 'adc(1, 2)': [ok('adc', {'hz': 72_000_000})],
               'drive(4000000, 36, 0)': [ok('drive', 4e6)]})
    s = toolcam.Sensor(b)
    s.start()
    assert b.serial.sent == ['info()', 'adc(1, 2)', 'drive(4000000, 36, 0)']
    assert (s.step, s.capture) == (125, 'stream')
    old = board({'info()': [ok('info', {'power': True, 'drive': [4_000_000, 36, 500]})]})
    s = toolcam.Sensor(old)
    s.start()
    assert old.serial.sent == ['info()'] and (s.step, s.capture) == (toolcam.STEP, 'snap')


def test_read_regs_two_agree(monkeypatch):
    '''Done once two captures agree; a lost bit in one is outvoted by the next two.'''
    reads = iter([[1, 2, 3, 0, 0, 0, 0, 0], [1, 2, 3, 0, 0, 0, 0, 0], None])
    s = toolcam.Sensor(None)
    monkeypatch.setattr(s, 'grab', lambda: ({'frame': np.zeros((2, 2))}, None, {}))
    monkeypatch.setattr(ovm, 'read_regs', lambda f: next(reads))
    assert s.read_regs() == [1, 2, 3, 0, 0, 0, 0, 0] and next(reads) is None    # 2 captures, not 3
    reads = iter([[1, 2, 3, 0, 0, 0, 0, 0], [1, 2, 7, 0, 0, 0, 0, 0], [1, 2, 3, 0, 0, 0, 0, 0]])
    assert s.read_regs() == [1, 2, 3, 0, 0, 0, 0, 0]


def test_restore_lost_writes_without_reading(tmp_path):
    '''After a wake or a reset the registers are power-up: the wanted ones written at once.'''
    cam = Camera('fake', tmp_path)
    cam.want = [0x01, 0x31, 0x10, 0x23, 0x89, 0x01, 0, 0]
    calls = []
    cam.sensor = type('S', (), {'write_regs': lambda self, r: calls.append('write'),
                                'read_regs': lambda self: calls.append('read')})()
    cam.restore(lost=True)
    assert calls == ['write'] and cam.regs == cam.want
    calls.clear()
    cam.restore()                   # a reconnect: read first, written only if they differ
    assert calls == ['read', 'write']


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
def test_exposure_plan(monkeypatch, e, gain, hi, want_e, want_gain):
    monkeypatch.setattr(toolcam, 'TARGET', 0.9)     # the numbers worked out for this aim
    regs = toolcam.with_exposure([0x01, 0x80, gain, 0x23, 0x89, 0x01, 0, 0], e)
    out = toolcam.exposure_plan(regs, hi)
    if want_e is None:
        assert out is None
        return
    assert (toolcam.exposure_of(out), out[2]) == (want_e, want_gain)
    assert out[3:] == regs[3:]


def test_ladder():
    '''Brightness steps round the setting now, forecast linear in exposure x gain: clamped ends merged and
    labelled by their real factor; clipped now: the brighter clip, the darker at least; exposure 0: no forecast.'''
    regs = [0x01, 0x62, 0x18, 0x23, 0x89, 0x01, 0, 0]       # 0x162 at 3x
    lad = toolcam.ladder(regs, 0.5 * toolcam.LINEAR_V, 0.8)
    now = next(o for o in lad if o['stops'] == 0)
    assert (now['exposure'], now['gain']) == (0x162, 0x18) and abs(now['share'] - 0.5) < 0.01
    assert [o['light'] for o in lad] == sorted(o['light'] for o in lad)
    assert lad[-1]['exposure'] == toolcam.EXPOSURE_MAX and lad[-1]['label'].startswith('×1.4')
    half = next(o for o in lad if o['stops'] == -1)
    assert abs(half['share'] - 0.25) < 0.01 and half['label'].startswith('×½') and half['gain'] == 0x08
    assert sum('Auto aims here' in o['label'] for o in lad) == 1
    clipped = toolcam.ladder(regs, 1.5, 0.8, clipped=0.05)
    assert all('clips' in o['label'] for o in clipped if o['stops'] >= 0)
    assert '≥' in next(o for o in clipped if o['stops'] == -1)['label']
    black = toolcam.ladder([0, 0, 0, 0x23, 0x89, 1, 0, 0], 0.01, 0.8)
    assert black[0]['label'].startswith('now') and all(o['share'] is None for o in black)
    assert toolcam.ladder(None) == []


def test_light_levels(tmp_path):
    '''Levels go to the board with the mask (lit: at once), and are kept over a restart.'''
    calls = []
    cam = Camera('fake', tmp_path)
    cam.board = type('B', (), {'call': lambda self, *a: calls.append(a)})()
    cam.sensor = type('S', (), {'dim': True})()
    cam.set_leds(0b0011, [500, 250, 1000, 1000])
    assert calls == []                      # not capturing: at the next capture
    cam.light(True)
    assert calls[-1] == ('led', 3, 500, 250, 1000, 1000)
    cam.set_leds(levels=[100] * 4)
    assert calls[-1] == ('led', 3, 100, 100, 100, 100)
    again = Camera('fake', tmp_path)
    assert (again.leds, again.levels) == (3, [100] * 4)


def test_leds_api(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from limn_cam.toolcam_web import router
    cam = Camera('fake', tmp_path)
    app = FastAPI()
    app.include_router(router(cam))
    c = TestClient(app)
    assert c.post('/api/toolcam/leds', json={'level': 250}).status_code == 200
    cam.jobs[-1][1]()
    assert cam.levels == [250] * 4 and cam.leds == 0xF
    assert c.post('/api/toolcam/leds', json={'led': 'W', 'on': False, 'levels': [10, 20, 30, 40]}).status_code == 200
    cam.jobs[-1][1]()
    assert cam.leds == 0b1110 and cam.levels == [10, 20, 30, 40]
    for bad in ({'levels': [1, 2]}, {'level': 2000}, {}):
        assert c.post('/api/toolcam/leds', json=bad).status_code == 400


@pytest.mark.parametrize('regs, levels, led, room, want_levels, want_writes', [
    ([0x01, 0x00, 0x00], 1000, 0.008, 0, 500, 0),      # too bright at 1x: the LEDs dim, no write
    ([0x00, 0x80, 0x10], 1000, 0.008, 0, 1000, 1),     # too bright at 2x: the gain down first
    ([0x01, 0x00, 0x00], 250, 0.004, 0, 880, 0),       # too dark: the LEDs up first
    ([0x01, 0x00, 0x00], 1000, 0.0001, 0.008, 500, 1), # the room light rules: dimmed once, then the registers
])
def test_auto_exposure_light_first(tmp_path, monkeypatch, regs, levels, led, room, want_levels, want_writes):
    monkeypatch.setattr(toolcam, 'TARGET', 0.9)     # the numbers worked out for this aim
    cam = Camera('fake', tmp_path)
    cam.sensor = type('S', (), {'dim': True})()
    cam.board = type('B', (), {'call': lambda self, *a: None})()
    cam.regs, cam.leds, cam.levels = regs + [0x23, 0x89, 0x01, 0, 0], 0xF, [levels] * 4
    writes = []

    def top(frame):                         # over black: (LED light x level + room) x exposure x gain, clipped
        e, g = toolcam.exposure_of(cam.regs), toolcam.gain_of(cam.regs)
        return 0.8, min((led * max(cam.levels) / 1000 + room) * e * g, 1.5)
    monkeypatch.setattr(cam, 'capture', lambda: setattr(cam, 'frame', 1) or True)
    monkeypatch.setattr(toolcam, 'levels', top)
    monkeypatch.setattr(cam, 'write', lambda r: (writes.append(r), setattr(cam, 'regs', list(r))))
    cam.auto_exposure()
    assert abs(max(cam.levels) - want_levels) <= 5 and len(writes) == want_writes
    assert abs(top(None)[1] / toolcam.TARGET - 1) <= 0.15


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
    cam.board = type('B', (), {'call': lambda self, *a: calls.append(a), 'drain': lambda self: None})()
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


def test_jobs_wake_first(tmp_path):
    '''Asleep: a job that needs the sensor (captures, writes) wakes it first; an LED change doesn't.'''
    cam = Camera('fake', tmp_path)
    cam.asleep = True
    cam.queue('leds 1', None)
    cam.queue('regs', None, wake=True)
    cam.queue('auto exposure', None, wake=True)
    assert [n for n, _ in cam.jobs] == ['leds 1', 'wake', 'regs', 'auto exposure']


def test_snap_asks_exact_captures(tmp_path):
    '''A snap asks n captures and no more; one under way before a move doesn't count; timed out: none left asked.'''
    cam = Camera('fake', tmp_path)
    cam.count, cam.capturing = 5, True
    want = cam.ask(2)
    assert want == 8 and cam.want_count == 8
    cam.count = 8
    cam.unask(want)
    assert cam.want_count == 8
    want = cam.ask(1, moved=False)
    assert want == 9
    cam.unask(want)                 # timed out at 8
    assert cam.want_count == 8


def test_live_frame_is_the_newest(tmp_path):
    '''The stream's frame: the newest capture, its gaps from the one before; stills: the average.'''
    old, new = np.full((4, 4), 1.0), np.full((4, 4), 3.0)
    new[0, 0] = np.nan
    cam = Camera('fake', tmp_path)
    cam.set_settings({'average': 2})
    cam.frames.extend([old, new])
    with cam.lock:
        cam.update()
    assert cam.live[0, 0] == 1 and cam.live[1, 1] == 3
    assert cam.frame[0, 0] == 1 and cam.frame[1, 1] == 2
    assert np.isnan(new[0, 0])                  # the captures themselves untouched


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


def test_luma_neutral_has_no_bayer_pattern():
    '''A grey card under a coloured light: the channels differ, scaled to green they are one level.'''
    m = np.where(ovm.bayer_channels(40, 40) == 0, 0.2, np.where(ovm.bayer_channels(40, 40) == 1, 0.4, 0.1))
    m[5, 7] = np.nan
    y = ovm.luma(m)
    assert np.allclose(y, 0.4)
    assert np.allclose(ovm.luma(m, (2, 1, 4)), 0.4)


def test_sharpen_steepens_an_edge():
    img = np.zeros((10, 10))
    img[:, 5:] = 1
    s = ovm.sharpen(img, 1.0)
    assert s[3, 4] < 0 and s[3, 5] > 1 and ovm.sharpen(img, 0) is img


def test_modes_and_settings_kept(tmp_path):
    cam = Camera('fake', tmp_path)
    assert cam.settings['mode'] == 'marks' and cam.settings['view'] == 'marks'
    cam.set_settings({'mode': 'preview', 'sharpen': '1.5', 'flip': 'true', 'rotate': 90})
    assert (cam.settings['view'], cam.settings['average'], cam.settings['sharpen']) == ('grey', 1, 1.5)
    cam.white = [1.5, 1, 2]
    cam.save_settings()
    again = Camera('fake', tmp_path)
    assert again.settings == cam.settings and again.white == [1.5, 1, 2]
    for bad in ({'view': 'nope'}, {'rotate': 45}, {'average': 0}, {'mode': 'x'}):
        with pytest.raises(ValueError):
            cam.set_settings(bad)
    (tmp_path / 'settings.json').write_text('{"settings": {"rotate": 45}}')
    assert Camera('fake', tmp_path).settings == toolcam.SETTINGS


def test_render_oriented(tmp_path):
    f = np.full((ovm.FRAME_LINES, ovm.LINE_CLK), 0.8)
    f[12:ovm.WRITE_LINE, 72:276] += 0.3
    cam = Camera('fake', tmp_path)
    cam.set_settings({'rotate': 90, 'resolution': 'half', 'view': 'grey'})
    assert Image.open(io.BytesIO(cam.render(frame=f))).size == (202, 204)


def test_imu_samples_timing():
    '''The chip's own rate from the board's times; the wall time from the chunk with the least delay.'''
    rng = np.random.default_rng(5)
    dt, t0_board, wall0 = 1003e-6, 0.002, 1000.0         # chip 0.3 % slow; board time 0 = wall 1000
    chunks, k = [], 0
    for _ in range(100):
        n = int(rng.integers(10, 30))
        k += n
        us = (t0_board + dt * (k - 1)) * 1e6 + rng.uniform(0, 300)    # the count read up to 0.3 ms late
        arrival = wall0 + us * 1e-6 + 0.004 + rng.exponential(0.003)   # USB 4 ms and more
        body = np.tile(np.array([0, 0, 4096], '>i2'), n).tobytes()
        chunks.append((arrival, us, body))
    out = toolcam.imu_samples(chunks)
    assert out['xyz'].shape == (k, 3) and np.allclose(out['xyz'][:, 2], 1.0)
    assert abs(out['dt'] - dt) < 2e-6
    assert abs(out['t0'] - (wall0 + t0_board + 0.004)) < 0.002


def test_imu_samples_empty():
    assert toolcam.imu_samples([])['xyz'].shape == (0, 3)


def test_card_says_why(tmp_path):
    '''No new frames: the picture dimmed with the reason; none at all: a grey card.'''
    cam = Camera('fake', tmp_path)
    cam.board = object()
    cam.busy = 'imu'
    assert cam.why_still() == 'IMU recording: camera paused'
    cam.busy, cam.asleep = '', True
    assert cam.why_still().startswith('asleep')
    cam.asleep = False
    assert cam.why_still() is None
    for body in (None, cam.card(None, 'x')):
        im = Image.open(io.BytesIO(cam.card(body, 'asleep')))
        assert im.size == (408, 404) and np.asarray(im).max() > 200      # the text, white


def test_snapshot_lease_auto(tmp_path, monkeypatch):
    '''lease=auto: captures only while the client polls fast (a focused Fluidd); slow polls (unfocused,
    1/s) get the last frame, dimmed, "idle".'''
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from limn_cam import toolcam_web
    cam = Camera('fake', tmp_path)
    cam.board = object()
    cam.frame = np.full((ovm.FRAME_LINES, ovm.LINE_CLK), 1.0)
    cam.frame_at = 0.0                          # long ago
    kept = []
    monkeypatch.setattr(cam, 'keep', lambda s=10: kept.append(s))
    app = FastAPI()
    app.include_router(toolcam_web.router(cam))
    c = TestClient(app)
    t = [100.0]
    monkeypatch.setattr(toolcam_web.time, 'monotonic', lambda: t[0])
    assert c.get('/api/toolcam/picture.jpg?lease=auto').status_code == 200 and kept == []
    t[0] += 1.0                                 # idle: 1/s
    assert c.get('/api/toolcam/picture.jpg?lease=auto').status_code == 200 and kept == []
    t[0] += 0.3                                 # focused: fast
    assert c.get('/api/toolcam/picture.jpg?lease=auto').status_code == 200 and kept == [toolcam_web.AUTO_S]
