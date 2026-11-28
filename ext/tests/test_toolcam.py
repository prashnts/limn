# uv run python ext/tests/test_toolcam.py
# TOOLCAM_* against a stand-in of the plot server's API on a local port.
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from fakes import FakeReactor, run_tests
import numpy as np

from limn.toolcam import G, ToolCam, axes_map, led_levels, led_mask, led_names, to_machine


class Api(BaseHTTPRequestHandler):
    state = {'leds': 0, 'connected': True, 'regs': '01 00 10 23 89 01 00 00', 'exposure': 0x100, 'gain': 2.0,
             'frames': 3, 'busy': '', 'error': '', 'note': ''}
    calls = []

    def _reply(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.calls.append(('GET', self.path, None))
        self._reply(200, self.state)

    def do_POST(self):
        n = int(self.headers.get('Content-Length') or 0)
        body = json.loads(self.rfile.read(n) or b'null')
        self.calls.append(('POST', self.path, body))
        if self.path.endswith('/leds'):
            self.state['leds'] = body.get('mask', self.state['leds'])
            if 'levels' in body or 'level' in body:
                self.state['levels'] = body.get('levels') or [body['level']] * 4
        if self.path.endswith('/snap'):
            return self._reply(200, {'saved': '/data/toolcam/shots/' + body.get('name', 'x')})
        if self.path.endswith('/regs') and body.get('exposure') == 'bad':
            return self._reply(400, {'detail': 'exposure: a number'})
        self._reply(200, self.state)

    def log_message(self, *args):
        pass


class Printer:
    def __init__(self):
        self.reactor = FakeReactor()
        self.waited = 0

    def get_reactor(self):
        return self.reactor

    def lookup_object(self, name):
        printer = self

        class Toolhead:
            def wait_moves(self):
                printer.waited += 1
        return Toolhead()


class Gcmd:
    def __init__(self, **params):
        self.params = {k: str(v) for k, v in params.items()}
        self.said = []

    def get_command_parameters(self):
        return self.params

    def get(self, name, default=None):
        return self.params.get(name, default)

    def get_int(self, name, default=None, minval=None, maxval=None):
        return int(self.params[name]) if name in self.params else default

    def respond_info(self, text):
        self.said.append(text)

    def error(self, text):
        return RuntimeError(text)


def serve():
    server = HTTPServer(('127.0.0.1', 0), Api)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Api.calls.clear()
    Api.state['leds'] = 0
    Api.state.pop('levels', None)
    printer = Printer()
    return server, printer, ToolCam(printer, f'http://127.0.0.1:{server.server_port}/', timeout=5)


def test_led_mask():
    assert led_mask({'W': '1', 'S': '1'}) == 0b1001
    assert led_mask({'N': '0'}, 0b0110) == 0b0100
    assert led_mask({'ALL': '1'}) == 0xF and led_mask({'ALL': '0'}, 0xF) == 0
    assert led_mask({'MASK': '0x5'}) == 5
    assert led_names(0b1001) == 'WS' and led_names(0) == 'off'


def test_led_levels():
    assert led_levels({'LEVEL': '250'}) == [250] * 4
    assert led_levels({'LEVELS': '1000, 0,250,5'}) == [1000, 0, 250, 5]
    assert led_levels({'W': '1'}) is None
    for bad in ({'LEVEL': '1001'}, {'LEVELS': '1,2'}):
        try:
            led_levels(bad)
            assert False, bad
        except ValueError:
            pass


def test_led_level_alone_keeps_the_mask():
    server, printer, cam = serve()
    Api.state['leds'] = 0b0101
    g = Gcmd(LEVEL=250)
    cam.cmd_TOOLCAM_LED(g)
    assert ('POST', '/api/toolcam/leds', {'levels': [250] * 4}) in Api.calls
    assert g.said == ['[Toolcam] LEDs WE, levels [250, 250, 250, 250] per mille']
    server.shutdown()


def test_led_keeps_the_others():
    server, printer, cam = serve()
    Api.state['leds'] = 0b0001
    g = Gcmd(E=1)
    cam.cmd_TOOLCAM_LED(g)
    assert ('POST', '/api/toolcam/leds', {'mask': 0b0101}) in Api.calls
    assert g.said == ['[Toolcam] LEDs WE']
    server.shutdown()


def test_snap_waits_for_the_moves_and_sets_the_leds():
    server, printer, cam = serve()
    g = Gcmd(FRAMES=2, NAME='part', LEDS='NS')
    cam.cmd_TOOLCAM_SNAP(g)
    assert printer.waited == 1
    posts = [(p, b) for m, p, b in Api.calls if m == 'POST']
    assert posts == [('/api/toolcam/leds', {'mask': 0b1010}), ('/api/toolcam/snap', {'frames': 2, 'name': 'part'})]
    cam.cmd_TOOLCAM_SNAP(Gcmd(LEDS='W', LEVEL=300))
    assert ('POST', '/api/toolcam/leds', {'mask': 0b0001, 'level': 300}) in Api.calls
    assert g.said == ['[Toolcam] saved /data/toolcam/shots/part']
    server.shutdown()


def test_errors_reach_the_gcode():
    server, printer, cam = serve()
    try:
        cam.cmd_TOOLCAM_EXPOSURE(Gcmd(E='bad'))
        assert False, 'no error'
    except RuntimeError as e:
        assert '400: exposure: a number' in str(e)
    server.shutdown()


def test_no_server():
    printer = Printer()
    cam = ToolCam(printer, 'http://127.0.0.1:9', timeout=1)
    try:
        cam.cmd_TOOLCAM_STATUS(Gcmd())
        assert False, 'no error'
    except RuntimeError as e:
        assert str(e).startswith('[Toolcam]')


def test_sleep_and_wake():
    server, printer, cam = serve()
    g = Gcmd()
    cam.cmd_TOOLCAM_SLEEP(g)
    cam.cmd_TOOLCAM_SLEEP(Gcmd(ON=0))
    assert [b for m, p, b in Api.calls if p == '/api/toolcam/sleep'] == [{'on': True}, {'on': False}]
    assert g.said == ['[Toolcam] sleep queued']
    server.shutdown()


def test_status():
    server, printer, cam = serve()
    g = Gcmd()
    cam.cmd_TOOLCAM_STATUS(g)
    assert g.said == ['[Toolcam] connected, LEDs off, regs 01 00 10 23 89 01 00 00 (exposure 0x100, gain 2.00x), 3 frames',
                      '[Toolcam] no lens yet: TOOLCAM_CALIBRATE']
    server.shutdown()


def test_imu_axes():
    '''The MPU turned 180 degrees in XY from the old mount (-y, x, z): y, -x, z.'''
    axes = axes_map('y, -x, z')
    assert axes == ((1, 1.), (0, -1.), (2, 1.))
    a = to_machine([[0.5, -0.25, 1.0]], axes)[0]
    assert np.allclose(a, [-0.25 * G, -0.5 * G, G])
    for bad in ('x, y', 'x, x, z', 'x, y, w'):
        try:
            axes_map(bad)
        except ValueError:
            continue
        raise AssertionError(bad)


if __name__ == '__main__':
    run_tests(globals())
