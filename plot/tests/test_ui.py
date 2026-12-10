# The web UI in a browser (Firefox): uv run --group ui pytest plot/tests/test_ui.py
# (once: uv run --group ui playwright install firefox). Skipped without Playwright.
import os
import socket
import time
from pathlib import Path

import pytest
import requests

pytest.importorskip('playwright')
from playwright.sync_api import sync_playwright

with sync_playwright() as _p:
    if not Path(_p.firefox.executable_path).exists():
        pytest.skip('no Firefox for Playwright: uv run --group ui playwright install firefox', allow_module_level=True)

from .test_server import METRO

ROOT = Path(__file__).resolve().parents[2]
THIN = '''<svg xmlns="http://www.w3.org/2000/svg" width="60mm" height="40mm" viewBox="0 0 60 40">
<path d="M5 20 H55" stroke="#ff0000" stroke-width="0.05" fill="none"/>
<path d="M5 30 H55" stroke="#0000ff" stroke-width="0.05" fill="none"/>
</svg>'''


@pytest.fixture(scope='module')
def served(tmp_path_factory):
    '''The app in this process (so a test can give it tags, a fake printer), on a free port.'''
    import threading
    import uvicorn
    from plot import server
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    old = os.environ.get('LIMN_MOONRAKER')
    os.environ['LIMN_MOONRAKER'] = 'http://127.0.0.1:9'
    app = server.create_app(tmp_path_factory.mktemp('ws'))
    srv = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='warning'))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    yield f'http://127.0.0.1:{port}', app
    srv.should_exit = True
    t.join(5)
    if old is None:
        os.environ.pop('LIMN_MOONRAKER', None)
    else:
        os.environ['LIMN_MOONRAKER'] = old


@pytest.fixture
def base(served):
    return served[0]


@pytest.fixture
def drawing(base):
    def place(body=METRO, name='d.svg'):
        for o in requests.get(base + '/api/state').json()['job']['objects']:
            requests.delete(f"{base}/api/objects/{o['id']}")
        return requests.post(base + '/api/objects', files={'file': (name, body.encode(), 'image/svg+xml')}).json()['id']
    return place


def painted(base):
    return requests.get(base + '/api/state').json()['job']['objects'][0]['shapes']


def screen_point(page, i, along=0.5, off=(0, 0)):
    '''A point on shape i's outline, in page px, moved by `off` px.'''
    return page.evaluate('''([i, along, off]) => {
        const p = document.querySelector(`g.obj path.shape[data-i="${i}"]`);
        const q = p.getPointAtLength(p.getTotalLength() * along), m = p.getScreenCTM();
        return [q.x * m.a + q.y * m.c + m.e + off[0], q.x * m.b + q.y * m.d + m.f + off[1]] }''', [i, along, list(off)])


def test_paint_a_hairline_near_miss(page, base, drawing):
    drawing(THIN)
    page.goto(base + '/')
    page.wait_for_selector('g.obj path.shape')
    page.keyboard.press('Shift+Digit4')
    # 3px beside a 0.05mm line: still that line
    with page.expect_response(lambda r: '/paint' in r.url):
        page.mouse.click(*screen_point(page, 0, off=(0, 3)))
    assert painted(base)['0']['stroke']['tool'] == 'T4'
    assert '1' not in painted(base)
    # Hovering shows which shape a click paints
    page.mouse.move(*screen_point(page, 1, off=(0, -2)))
    page.wait_for_selector('path.shape.hot[data-i="1"]')


def test_paint_miss_says_so(page, base, drawing):
    drawing(THIN)
    page.goto(base + '/')
    page.wait_for_selector('g.obj path.shape')
    page.keyboard.press('Shift+Digit4')
    page.mouse.click(*screen_point(page, 0, off=(0, -25)))       # inside the drawing, far from both lines
    assert 'No shape here' in page.text_content('#hint')
    assert painted(base) == {}


def test_paths_view_hides_the_drawing(page, base, drawing):
    drawing()
    page.goto(base + '/')
    page.wait_for_selector('g.obj path.shape')
    page.click('#views button[data-view="paths"]')
    page.wait_for_selector('#paths-layer polyline', state='attached')
    assert not page.is_visible('#design-layer')
    shown(page, '#show-drawing')
    assert page.is_visible('#design-layer')
    assert page.get_attribute('g.obj path.shape[data-i="1"]', 'fill') == 'none'


# --- the Scan tab ----------------------------------------------------------------------
CAMERA_TAG = {'41': {'pen': 'cam-u20', 'name': 'Camera U20', 'dx': 0, 'dy': 0, 'dz': 0.5}}


@pytest.fixture
def scanning(served, monkeypatch):
    '''The camera tool in holder 41, a fake printer, a region; the page on the Scan tab.'''
    import limn_cam.moonraker as mrmod
    from limn_cam.tests.test_scan import FakeMoonraker
    url, app = served
    fake = FakeMoonraker()
    monkeypatch.setattr(mrmod, 'Moonraker', lambda u: fake)
    app.state.ws.tags = dict(CAMERA_TAG)
    app.state.ws.camera_job = None
    requests.patch(url + '/api/camera', json={'tool': 'T0', 'region': [30, 60, 60, 80], 'z': 5.0, 'settle': 0})
    return url


def go(page, name):
    page.click(f'#ribbon [data-page="{name}"]')


def dock_tab(page, side, tab):
    '''The page, dialog or fold that has this.'''
    if tab == 'layers':
        go(page, 'plot')
        page.click('details[data-panel="layers"] summary')
    elif tab == 'printer':
        go(page, 'machine')
    else:
        go(page, 'pens')
        page.click('[data-dialog="dlg-tools"]')


def shown(page, sel, on=True):
    '''A checkbox of the Show menu.'''
    page.click('[data-pop="pop-view"]')
    page.set_checked(sel, on)
    page.keyboard.press('Escape')


def paper_menu(page):
    '''The Paper fold of the Draw page is open by default.'''
    page.wait_for_selector('#paper')


def open_scan(page, url):
    page.goto(url + '/')
    page.click('#ribbon [data-tab="scan"]')
    page.wait_for_selector('#s-film')


def region(url):
    return requests.get(url + '/api/camera').json()['settings']['region']


def test_corners_set_the_region_edges(page, scanning):
    open_scan(page, scanning)
    page.click('#camera-job [data-act="corners"]')
    page.wait_for_selector('#viewer svg[data-corner="tl"]', timeout=20000)
    box = page.locator('#viewer svg[data-corner="tl"]').bounding_box()
    # A quarter of the shot right of and below its middle: the region's top left corner goes there
    page.mouse.click(box['x'] + box['width'] * 0.75, box['y'] + box['height'] * 0.75)
    for _ in range(50):
        if region(scanning)[0] != 30:
            break
        time.sleep(0.1)
    cam = requests.get(scanning + '/api/camera').json()['cameras']['T0']
    import math
    t = math.radians(cam['turn'])
    fx = cam['fov'][0] * abs(math.cos(t)) + cam['fov'][1] * abs(math.sin(t))      # what one shot covers, upright
    fy = cam['fov'][0] * abs(math.sin(t)) + cam['fov'][1] * abs(math.cos(t))
    r = region(scanning)
    assert r[0] == pytest.approx(30 + fx / 4, abs=0.1) and r[3] == pytest.approx(80 - fy / 4, abs=0.1)
    assert r[1:3] == [60, 60]
    page.wait_for_selector(f'#viewer .corner .note:has-text("X {r[0]:g}")')


def test_region_drags_and_nudges(page, scanning):
    open_scan(page, scanning)
    page.click('#scan-rail [data-sact="region"]')            # zoomed to it
    rect = page.locator('#scan-layer rect.scan-region').bounding_box()
    # Its right edge, dragged 1/6 of its width further right
    x, y = rect['x'] + rect['width'], rect['y'] + rect['height'] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + rect['width'] / 6, y, steps=4)
    page.mouse.up()
    time.sleep(0.3)
    r = region(scanning)
    assert r[0] == 30 and r[2] == pytest.approx(65, abs=0.3)
    page.keyboard.press('ArrowUp')
    time.sleep(0.3)
    assert region(scanning)[1] == pytest.approx(61) and region(scanning)[3] == pytest.approx(81)
    page.keyboard.press('Alt+ArrowLeft')
    time.sleep(0.3)
    assert region(scanning)[0] == pytest.approx(29.9)


def test_film_format_around_the_region(page, scanning):
    open_scan(page, scanning)
    page.fill('#s-margin', '2')
    page.dispatch_event('#s-margin', 'change')
    page.select_option('#s-film', '24x36')
    time.sleep(0.3)
    assert region(scanning) == pytest.approx([45 - 14, 70 - 20, 45 + 14, 70 + 20])


def test_hugin_from_the_viewer(page, scanning, tmp_path):
    from limn_cam import hugin
    if hugin.missing():
        pytest.skip('no Hugin here')
    from limn_cam.scan import ScanStore, capture_root
    from limn_cam.tests.test_hugin import make_scan
    store, sid = make_scan(Path(capture_root(tmp_path)).parent / 'made')
    import shutil
    shutil.copytree(store.dir(sid), Path(capture_root(tmp_path)) / sid)
    open_scan(page, scanning)
    page.click(f'#captures li[data-id="{sid}"] .name')
    page.click('#viewer [data-view="hugin"]')
    page.click('#viewer [data-act="hugin"]')
    page.wait_for_selector('#viewer img.big', timeout=60000)
    assert 'matches over' in page.text_content('#viewer .stitchbar')


def test_cameras_overlay_and_fluidd(page, served, monkeypatch):
    url, app = served
    import plot.server as srv

    class R:
        def raise_for_status(self):
            pass

        def json(self):
            return {'result': {'webcams': [
                {'name': 'top', 'stream_url': '/webcam/?action=stream', 'snapshot_url': '/webcam/?action=snapshot', 'enabled': True},
                {'name': 'tool', 'stream_url': '/webcam2/?action=stream', 'snapshot_url': '/webcam2/?action=snapshot', 'enabled': True}]}}
    real = srv.requests.get
    monkeypatch.setattr(srv.requests, 'get', lambda u, **kw: R() if 'webcams/list' in u else real(u, **kw))
    page.goto(url + '/')
    go(page, 'machine')
    page.click('#cams-button')
    page.wait_for_selector('#cams [data-cam="top"].on')
    # Moonraker on 127.0.0.1 (the UI on the Pi): the cameras and Fluidd are at this page's host
    # (no stream there in a test: the picture says it doesn't answer; its link shows where it went)
    opened = lambda: page.get_attribute('#cams a.button:has-text("open")', 'href')
    assert opened() == 'http://127.0.0.1/webcam/?action=stream'
    assert page.get_attribute('#fluidd-link', 'href').rstrip('/') == 'http://127.0.0.1'
    page.click('#cams [data-cam="tool"]')
    assert opened().endswith('/webcam2/?action=stream')
    page.click('#cams [data-act="cams-close"]')
    assert page.locator('#cams *').count() == 0                # the stream is closed


def test_drawings_hide_but_still_plot(page, base, drawing):
    oid = drawing()
    page.goto(base + '/')
    page.wait_for_selector('g.obj path.shape')
    page.click(f'#objects li[data-id="{oid}"] [data-act="eye"]')
    assert not page.is_visible(f'g.obj[data-id="{oid}"]')
    assert 'still plots' in page.text_content('#objects')
    assert requests.get(base + '/api/state').json()['job']['objects']      # still on the bed, in the job
    page.reload()
    page.wait_for_selector(f'#objects li.hidden[data-id="{oid}"]')       # remembered
    page.click(f'#objects li[data-id="{oid}"] [data-act="eye"]')
    assert page.is_visible(f'g.obj[data-id="{oid}"]')


def looks(tmp_path, n=2):
    '''n focus captures in the capture store, one shot each (not looks: the next capture deletes a look).'''
    from limn_cam.scan import ScanStore, capture_root
    from limn_cam.tests.test_scan import jpeg, pattern
    store = ScanStore(capture_root(tmp_path))
    ids = []
    for i in range(n):
        sid = store.new({'kind': 'focus', 'fov': [16, 9], 'turn': 0})
        store.add(sid, 'look.jpg', jpeg(pattern(i)), {'x': 40 + 30 * i, 'y': 80, 'z': 5})
        ids.append(sid)
        time.sleep(1.05)                    # ids are by the second
    return ids


def test_scans_show_and_hide(page, scanning, tmp_path):
    a, b = looks(tmp_path)
    open_scan(page, scanning)
    page.wait_for_function('() => document.querySelectorAll("#scan-layer image.shot").length === 2')
    page.click(f'#captures li[data-id="{a}"] [data-eye]')
    page.wait_for_function('() => document.querySelectorAll("#scan-layer image.shot").length === 1')
    assert 'hidden' in page.get_attribute(f'#captures li[data-id="{a}"]', 'class')
    # Both under the plot, then one hidden, then one unpinned
    page.evaluate(f'() => localStorage.setItem("limn-plot:scanUnders", JSON.stringify(["{a}", "{b}"]))')
    page.click('#ribbon [data-tab="plot"]')
    dock_tab(page, 'left', 'layers')
    page.wait_for_function('() => document.querySelectorAll("#scan-under image").length === 2')
    assert page.locator('#unders li').count() == 2
    page.click(f'#unders li[data-under="{a}"] [data-act="eye"]')
    page.wait_for_function('() => document.querySelectorAll("#scan-under image").length === 1')
    page.click(f'#unders li[data-under="{b}"] [data-act="unpin"]')
    page.wait_for_function('() => document.querySelectorAll("#unders li").length === 1')
    assert page.locator('#scan-under image').count() == 0       # the one left is hidden


def viewbox(page):
    return [float(v) for v in page.get_attribute('#canvas', 'viewBox').split()]


def test_pan_and_zoom_by_mouse_and_trackpad(page, base, drawing):
    drawing()
    page.goto(base + '/')
    page.wait_for_selector('g.obj path.shape')
    box = page.locator('#canvas').bounding_box()
    page.mouse.move(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
    v0 = viewbox(page)
    page.mouse.wheel(0, 100)                                    # a mouse wheel's notch: zoom out
    page.wait_for_timeout(100)
    v1 = viewbox(page)
    assert v1[2] > v0[2]
    page.wait_for_timeout(500)
    page.mouse.wheel(30, 12)                                    # two fingers on a trackpad: pan, same zoom
    page.wait_for_timeout(100)
    v2 = viewbox(page)
    assert v2[2] == pytest.approx(v1[2]) and v2[0] > v1[0] and v2[1] > v1[1]
    page.keyboard.down('Control')                               # a pinch: the browser sends Ctrl+wheel
    page.mouse.wheel(0, -20)
    page.keyboard.up('Control')
    page.wait_for_timeout(100)
    assert viewbox(page)[2] < v2[2]
    # The right button (a two-finger press) drags the canvas; no menu, nothing selected
    v3 = viewbox(page)
    x, y = box['x'] + box['width'] * 0.6, box['y'] + box['height'] * 0.3        # clear of the rail and the zoom buttons
    page.mouse.move(x, y)
    page.mouse.down(button='right')
    page.mouse.move(x + 80, y + 40, steps=4)
    page.mouse.up(button='right')
    v4 = viewbox(page)
    assert v4[2] == pytest.approx(v3[2]) and v4[0] < v3[0] and v4[1] < v3[1]


def test_a_scan_preview_zooms(page, scanning, tmp_path):
    a, = looks(tmp_path, 1)
    open_scan(page, scanning)
    page.click(f'#captures li[data-id="{a}"] .name')
    page.click('#viewer .grid-tiles img')
    page.wait_for_selector('#viewer .zoombox img.big')
    box = page.locator('#viewer .zoombox').bounding_box()
    page.mouse.move(box['x'] + box['width'] * 0.3, box['y'] + box['height'] * 0.4)
    page.mouse.wheel(0, -200)                                   # a mouse wheel notch the other way: zoom in
    page.wait_for_selector('#viewer .zoombox.zoomed')
    assert 'scale(' in page.get_attribute('#viewer .zoombox > img.big', 'style')
    assert '%' in page.text_content('#viewer .zoombadge')
    page.mouse.dblclick(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
    page.wait_for_selector('#viewer .zoombox:not(.zoomed)')


def test_corners_set_precisely_when_zoomed(page, scanning):
    open_scan(page, scanning)
    page.click('#camera-job [data-act="corners"]')
    page.wait_for_selector('#viewer svg[data-corner="tl"]', timeout=20000)
    cell = page.locator('#viewer .corner.zoombox').first
    b = cell.bounding_box()
    cx, cy = b['x'] + b['width'] / 2, b['y'] + b['height'] / 2
    page.mouse.move(cx, cy)
    page.keyboard.down('Control')                               # a pinch, 4x about the middle
    for _ in range(14):
        page.mouse.wheel(0, -10)
    page.keyboard.up('Control')
    k = page.evaluate('() => +getComputedStyle(document.querySelector("#viewer .corner .zin")).transform.split("(")[1].split(",")[0]')
    assert k > 3
    page.mouse.click(cx + 40, cy)                               # 40 px right of the middle, zoomed: k times less on the bed
    for _ in range(50):
        if region(scanning)[0] != 30:
            break
        time.sleep(0.1)
    cam = requests.get(scanning + '/api/camera').json()['cameras']['T0']
    import math
    t = math.radians(cam['turn'])
    fx = cam['fov'][0] * abs(math.cos(t)) + cam['fov'][1] * abs(math.sin(t))
    assert region(scanning)[0] == pytest.approx(30 + 40 / (b['width'] * k) * fx, abs=0.02)
    assert region(scanning)[3] == pytest.approx(80, abs=0.1)


def test_the_head_on_the_canvas(page, served, monkeypatch):
    url, app = served
    import plot.server as srv

    class R:
        def __init__(self, st):
            self.st = st

        def raise_for_status(self):
            pass

        def json(self):
            return {'result': {'status': self.st}}
    at = {'head': [60.0, 90.0, 9.4]}
    real = srv.requests.get

    def get(u, params=None, **kw):
        if params and 'motion_report' in params:
            return R({'motion_report': {'live_position': at['head'] + [0]}, 'toolhead': {'homed_axes': 'xyz'},
                      'gcode_move': {'homing_origin': [-2.5, -1.0, 0.2, 0]}})
        return real(u, params=params, **kw)
    monkeypatch.setattr(srv.requests, 'get', get)
    assert requests.get(url + '/api/toolhead.svg').text.count('id="toolhead"') == 1
    page.goto(url + '/')
    page.wait_for_selector('#head-layer .head-label')
    assert page.text_content('#head-layer .head-label') == 'X 62.5 Y 91 Z 9.4'        # the tip: less the tool's offset
    assert page.get_attribute('#head-layer .head-outline', 'transform') == 'translate(60 90) scale(1,-1)'
    at['head'] = [70.0, 90.0, 9.4]                                                     # it moves: it follows
    page.wait_for_function('() => document.querySelector("#head-layer .head-label").textContent.startsWith("X 72.5")')
    shown(page, '#show-head', False)
    assert page.locator('#head-layer *').count() == 0


# --- the layout: panels over the canvas, windows, the LED display ------------------------
def drag(page, frm, to, steps=8):
    page.mouse.move(*frm)
    page.mouse.down()
    page.mouse.move(*to, steps=steps)
    page.mouse.up()


def test_windows_move_and_resize(page, served, monkeypatch):
    url, app = served
    import plot.server as srv

    class R:
        def raise_for_status(self):
            pass

        def json(self):
            return {'result': {'webcams': [{'name': 'top', 'stream_url': '/webcam/?action=stream', 'snapshot_url': '/s', 'enabled': True}]}}
    real = srv.requests.get
    monkeypatch.setattr(srv.requests, 'get', lambda u, **kw: R() if 'webcams/list' in u else real(u, **kw))
    page.goto(url + '/')
    page.evaluate('() => localStorage.removeItem("limn-plot:windows")')
    page.reload()
    go(page, 'machine')
    page.click('#cams-button')
    win = page.locator('.win[data-win="cams"]')
    page.wait_for_selector('.win[data-win="cams"] .vbar')
    b0 = win.bounding_box()
    bar = page.locator('.win[data-win="cams"] .vbar .grow').bounding_box()        # the bar, clear of its buttons
    cx, cy = bar['x'] + bar['width'] / 2, bar['y'] + bar['height'] / 2
    drag(page, (cx, cy), (cx - 200, cy - 100))
    b1 = win.bounding_box()
    assert b1['x'] == pytest.approx(b0['x'] - 200, abs=3) and b1['y'] == pytest.approx(b0['y'] - 100, abs=3)
    drag(page, (b1['x'] + b1['width'] - 6, b1['y'] + b1['height'] - 6), (b1['x'] + b1['width'] + 94, b1['y'] + b1['height'] + 44))
    b2 = win.bounding_box()
    assert b2['width'] == pytest.approx(b1['width'] + 100, abs=3) and b2['height'] == pytest.approx(b1['height'] + 50, abs=3)
    assert page.evaluate('() => JSON.parse(localStorage.getItem("limn-plot:windows")).cams.w') == pytest.approx(b2['width'], abs=1)


def test_the_led_display_shows_klipper(page, served, monkeypatch):
    url, app = served
    import plot.server as srv
    ui = [[0, 0, 0]] * 32
    ui = [[0.5, 0.3, 0] if i in (0, 1, 8, 9) else [0, 0.4, 0] if i == 26 else [0, 0, 0] for i in range(32)]

    class R:
        def raise_for_status(self):
            pass

        def json(self):
            return {'result': {'status': {'neopixel picam': {'color_data': [c + [0] for c in ui]},
                                          'neopixel indockator': {'color_data': [[0, 0.3, 0.1]] * 30},
                                          'limn': {'leds': {'ui_alert': 'warn', 'ui_tool_43': 'carried', 'ui_tag': 'listening'}}}}}
    real = srv.requests.get
    monkeypatch.setattr(srv.requests, 'get', lambda u, params=None, **kw: R() if params and 'neopixel picam' in params else real(u, params=params, **kw))
    page.goto(url + '/')
    dock_tab(page, 'right', 'printer')
    page.click('[data-dialog="dlg-display"]')
    page.wait_for_selector('#leds .ledmatrix rect.led.lit')
    assert page.locator('#leds .ledmatrix rect.led.lit').count() == 5
    assert page.locator('#leds .dockstrip rect.led.lit').count() == 30
    legend = page.text_content('#leds .ledlegend')
    assert 'a tool is unaccounted for' in legend and 'T2 carried' in legend and 'listening' in legend


def test_two_fingers_pinch_the_canvas(page, base, drawing):
    drawing()
    page.goto(base + '/')
    page.wait_for_selector('g.obj path.shape')
    v0 = viewbox(page)
    # Two touch pointers 100 px apart, then 200: zoomed in twice; their middle moved 30 px right: panned
    page.evaluate('''() => {
        const svg = document.querySelector('#canvas'), r = svg.getBoundingClientRect();
        const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
        const ev = (type, id, x, y) => svg.dispatchEvent(new PointerEvent(type, { pointerId: id, pointerType: 'touch', clientX: x, clientY: y,
            bubbles: true, cancelable: true, isPrimary: id === 1, button: 0, buttons: 1 }));
        ev('pointerdown', 1, cx - 50, cy); ev('pointerdown', 2, cx + 50, cy);
        ev('pointermove', 1, cx - 100 + 30, cy); ev('pointermove', 2, cx + 100 + 30, cy);
        ev('pointerup', 1, cx - 70, cy); ev('pointerup', 2, cx + 130, cy);
    }''')
    v1 = viewbox(page)
    assert v1[2] == pytest.approx(v0[2] / 2, rel=0.02)
    assert requests.get(base + '/api/state').json()['job']['objects'][0]['placement'] == \
        page.evaluate('() => S.job.objects[0].placement')                    # nothing was moved by the fingers


# --- 2026-10-02: a phone, the drawings' order, masks, keys, how every tool draws, macros ----
def objects(base):
    return requests.get(base + '/api/state').json()['job']['objects']


def place_three(base, drawing):
    drawing(THIN, 'a.svg')
    for n in 'bc':
        requests.post(base + '/api/objects', files={'file': (f'{n}.svg', THIN.encode(), 'image/svg+xml')})
    return [o['id'] for o in objects(base)]


def test_order_drawings_from_the_list_and_keys(page, base, drawing):
    a, b, c = place_three(base, drawing)
    page.goto(base + '/')
    page.wait_for_selector(f'#objects li[data-id="{c}"]')
    assert page.eval_on_selector_all('#objects li[data-id]', 'ls => ls.map(l => l.dataset.id)') == [c, b, a]   # top first
    page.click(f'#objects li[data-id="{a}"] .name')
    with page.expect_response(lambda r: '/order' in r.url):
        page.click(f'#objects li[data-id="{a}"] [data-order="front"]')
    assert [o['id'] for o in objects(base)] == [b, c, a]
    page.wait_for_function(f'() => [...document.querySelectorAll("#design-layer g.obj")].pop().dataset.id === "{a}"')
    page.mouse.click(5, 400)                                    # off the panels: keys go to the canvas
    page.click(f'#objects li[data-id="{a}"] .name')
    with page.expect_response(lambda r: '/order' in r.url):
        page.keyboard.press('BracketLeft')
    assert [o['id'] for o in objects(base)] == [b, a, c]
    with page.expect_response(lambda r: '/order' in r.url):
        page.keyboard.press('Shift+BracketLeft')
    assert [o['id'] for o in objects(base)] == [a, b, c]
    # Tab: the next in the list; Q W E: the views; ?: the shortcuts
    page.keyboard.press('Tab')
    assert page.get_attribute('#objects li.on', 'data-id') == c
    page.keyboard.press('e')
    assert 'on' in page.get_attribute('#views [data-view="paths"]', 'class')
    page.keyboard.press('q')
    assert 'on' in page.get_attribute('#views [data-view="original"]', 'class')
    page.keyboard.press('w')
    page.keyboard.press('Shift+Slash')
    assert page.is_visible('#keys-help') and 'Bring forward'.lower() in page.text_content('#keys-help').lower()
    page.keyboard.press('Escape')
    assert not page.is_visible('#keys-help')
    page.keyboard.press('Shift+Digit4')
    assert page.evaluate('paintTo') == 'T4'
    page.keyboard.press('Escape')


def test_mask_a_region_with_the_mask_tool(page, base, drawing):
    oid = drawing(THIN)
    page.goto(base + '/')
    page.wait_for_selector('g.obj path.shape')
    page.click(f'#objects li[data-id="{oid}"] .name')
    page.keyboard.press('m')
    assert 'on' in page.get_attribute('#rail [data-mode="mask"]', 'class')
    # Over the middle of both lines: they are cut there
    p0, p1 = screen_point(page, 0, 0.4, (0, -40)), screen_point(page, 1, 0.6, (0, 40))
    with page.expect_response(lambda r: f'/api/objects/{oid}' in r.url and r.request.method == 'PATCH'):
        drag(page, p0, p1)
    masks = objects(base)[0]['masks']
    assert len(masks) == 1 and len(masks[0]) == 4
    page.wait_for_selector('g.obj path.objmask')
    page.wait_for_function('() => !document.querySelector("#paths-layer").classList.contains("stale")')
    gcode = requests.get(base + '/api/gcode?inline=1').text
    assert gcode.count('\nG1 X') >= 4                                    # 2 lines, each in 2 pieces
    # Click the region, Del: drawn there again
    box = page.locator('g.obj path.objmask').bounding_box()
    page.mouse.click(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
    with page.expect_response(lambda r: r.request.method == 'PATCH'):
        page.keyboard.press('Delete')
    assert objects(base)[0]['masks'] == []
    page.keyboard.press('Escape')


def test_how_every_tool_draws(page, base, drawing):
    drawing()
    page.goto(base + '/')
    go(page, 'settings')
    page.wait_for_selector('#drawset [data-dk="bleed"]')
    page.fill('#drawset [data-dk="bleed"]', '0.3')
    with page.expect_response(lambda r: '/api/job' in r.url):
        page.press('#drawset [data-dk="bleed"]', 'Enter')
        page.locator('#drawset [data-dk="bleed"]').blur()
    st = requests.get(base + '/api/state').json()
    assert st['job']['draw'] == {'bleed': 0.3} and st['tools']['T1']['bleed'] == 0.3
    with page.expect_response(lambda r: '/api/job' in r.url):
        page.select_option('#drawset [data-dk="small"]', 'warn')
    assert requests.get(base + '/api/state').json()['job']['draw'] == {'bleed': 0.3, 'small': 'warn'}
    page.click('#drawset [data-act="reset-draw"]')
    page.wait_for_function('() => !document.querySelector("#drawset [data-act=reset-draw]")')
    assert requests.get(base + '/api/state').json()['job']['draw'] == {}


def test_colour_buttons_are_round(page, base, drawing):
    drawing()
    page.goto(base + '/')
    page.wait_for_selector('.pen .swatch')
    dock_tab(page, 'right', 'all')
    page.click('#tools .tile[data-t="T1"] > .head .tname')                 # a tool's tile opens its setup
    for sel in ('.pen .swatch', '#tools .sws input[type=color]'):
        b = page.locator(sel).first.bounding_box()
        assert abs(b['width'] - b['height']) < 1, sel
    page.select_option('#tools .tool select[data-d="pen"]', index=1)
    b = page.locator('#tools .sws .sw').first.bounding_box()
    assert abs(b['width'] - b['height']) < 1 and b['width'] >= 24


def test_macro_buttons_run_on_klipper(page, served, monkeypatch):
    url, app = served
    import plot.server as srv
    sent = []

    class R:
        status_code = 200

        def __init__(self, result):
            self.result = result

        def raise_for_status(self):
            pass

        def json(self):
            return {'result': self.result}

    def get(u, **kw):
        if u.endswith('/printer/gcode/help'):
            return R({'G28': 'Home', 'LAZY_HOME': '', 'T0': '', 'T1': '', 'UNDOCK': '', 'BED_MESH_CLEAR': '', 'TOOL_DRY': ''})
        if 'objects/query' in u:
            return R({'status': {'print_stats': {'state': 'standby'}}})
        raise requests.ConnectionError('no')
    monkeypatch.setattr(srv.requests, 'get', get)
    monkeypatch.setattr(srv.requests, 'post', lambda u, json=None, **kw: sent.append(json['script']) or R({}))
    app.state.ws.gcode_help = None
    try:
        page.goto(url + '/')
        dock_tab(page, 'right', 'printer')
        page.wait_for_selector('#macros button[data-gcode="G28"]')
        assert page.locator('#macros button[data-gcode="LIMN_CALIBRATE_ALL"]').count() == 0     # Klipper hasn't it
        assert page.locator('#macros button[data-gcode="T0"] .swatch').count() == 1
        page.click('#macros button[data-gcode="G28"]')
        assert page.locator('#macros button[data-gcode="G28"].armed').count() == 1 and not sent    # armed, not sent
        page.click('#macros button[data-gcode="G28"]')
        page.wait_for_function('() => document.querySelector("#toast").textContent.includes("G28 sent")')
        for _ in range(50):
            if sent:
                break
            time.sleep(0.05)
        assert sent == ['G28']
        # One without a question
        page.click('#macros button[data-gcode="BED_MESH_CLEAR"]')
        for _ in range(50):
            if len(sent) > 1:
                break
            time.sleep(0.05)
        assert sent[-1] == 'BED_MESH_CLEAR'
        app.state.ws.printer_job = None
        page.click('#macros button[data-gcode="TOOL_DRY ON=0"]')     # the pens capped: the dry watch off
        for _ in range(50):
            if len(sent) > 2:
                break
            time.sleep(0.05)
        assert sent[-1] == 'TOOL_DRY ON=0'
    finally:
        app.state.ws.gcode_help = None
        app.state.ws.printer_job = None


def test_where_fluidd_is_for_the_cameras(page, served, monkeypatch):
    url, app = served
    import plot.server as srv

    class R:
        def raise_for_status(self):
            pass

        def json(self):
            return {'result': {'webcams': [{'name': 'top', 'stream_url': '/webcam4/?action=stream', 'enabled': True}]}}
    real = srv.requests.get
    monkeypatch.setattr(srv.requests, 'get', lambda u, **kw: R() if 'webcams/list' in u else real(u, **kw))
    try:
        page.goto(url + '/')
        go(page, 'settings')
        page.wait_for_selector('#printer-url-in')
        page.fill('#printer-url-in', 'https://limn.example')
        page.click('#printer-url [data-act="save-url"]')
        go(page, 'machine')
        page.wait_for_function('() => document.querySelector("#fluidd-link").href.startsWith("https://limn.example")')
        page.click('#cams-button')
        page.wait_for_selector('#cams [data-cam="top"]')
        assert page.get_attribute('#cams a.button:has-text("open")', 'href') == 'https://limn.example/webcam4/?action=stream'
    finally:
        requests.put(url + '/api/settings', json={'printer_url': ''})


def test_clear_all_takes_two_presses(page, base, drawing):
    drawing()
    page.goto(base + '/')
    page.wait_for_selector('#objects li[data-id]')
    page.click('#clear-objects')
    assert page.locator('#clear-objects.armed').count() == 1                  # yellow: nothing done yet
    assert page.inner_text('#clear-objects') == 'Press again'
    assert len(requests.get(base + '/api/state').json()['job']['objects']) == 1
    page.click('#clear-objects')
    page.wait_for_function('() => !document.querySelector("#objects li[data-id]")')
    assert requests.get(base + '/api/state').json()['job']['objects'] == []
    # one press, then too late: it disarms
    drawing()
    page.reload()
    page.wait_for_selector('#objects li[data-id]')
    page.click('#clear-objects')
    time.sleep(4.2)
    assert page.locator('#clear-objects.armed').count() == 0
    assert page.inner_text('#clear-objects') == 'Clear'                    # its label back
    page.click('#clear-objects')
    assert len(requests.get(base + '/api/state').json()['job']['objects']) == 1    # armed again, not cleared


def test_captures_hide_all_and_delete_all(page, scanning, tmp_path):
    looks(tmp_path)
    open_scan(page, scanning)
    page.wait_for_function('() => document.querySelectorAll("#scan-layer image.shot").length === 2')
    page.click('#captures-eye')
    page.wait_for_function('() => document.querySelectorAll("#scan-layer image.shot").length === 0')
    assert page.text_content('#captures-eye') == 'Show all'
    page.click('#captures-eye')
    page.wait_for_function('() => document.querySelectorAll("#scan-layer image.shot").length === 2')
    page.click('#captures-clear')                               # twice: it asks first
    page.click('#captures-clear')
    page.wait_for_function('() => !document.querySelector("#captures li[data-id]")')
    assert requests.get(scanning + '/api/captures').json() == []


def test_an_svg_with_a_picture_asks_what_to_do_with_it(page, base, tmp_path):
    from .test_layers import gradient_svg
    p = tmp_path / 'pic.svg'
    p.write_text(gradient_svg())
    page.goto(base + '/')
    page.wait_for_selector('#svg-input', state='attached')
    page.set_input_files('#svg-input', str(p))
    page.click('#image-ask [data-raster="lines"]')
    page.wait_for_selector('#object-panel #r-pitch')
    o = next(o for o in requests.get(base + '/api/state').json()['job']['objects'] if o['id'].startswith('pic'))
    assert o['raster']['mode'] == 'lines'
    page.select_option('#r-mode', 'skip')                       # left out after all
    page.wait_for_selector('#object-panel #r-pitch', state='detached')


def test_the_drawings_settings_are_in_tabs(page, base, drawing):
    drawing()
    page.goto(base + '/')
    page.wait_for_selector('#objects li')
    page.click('#objects li .name')
    page.wait_for_selector('#object-panel .otabs [data-otab="layers"]')
    assert page.is_visible('#object-panel [data-opane="layers"]') and not page.is_visible('#object-panel [data-opane="masks"]')
    page.click('#object-panel .otabs [data-otab="masks"]')
    assert page.is_visible('#object-panel [data-opane="masks"]') and not page.is_visible('#object-panel [data-opane="layers"]')
    page.reload()
    page.click('#objects li .name')
    page.wait_for_selector('#object-panel [data-opane="masks"]')
    assert page.is_visible('#object-panel [data-opane="masks"]')          # the tab left on


def test_a_pen_of_the_plan_tunes_like_a_holders_tool(page, base, drawing):
    drawing()
    requests.patch(base + '/api/job', json={'pens': {'T5': {'pen': 'mic-01', 'color': '#123456'}}})
    try:
        page.goto(base + '/')
        dock_tab(page, 'right', 'tools')
        page.click('#tools .tile[data-t="T5"] > .head .tname')
        page.wait_for_selector('#tools .tile[data-t="T5"] [data-k="feed"]')
        with page.expect_response(lambda r: '/api/job' in r.url):
            page.fill('#tools .tile[data-t="T5"] [data-k="feed"]', '1234')
            page.press('#tools .tile[data-t="T5"] [data-k="feed"]', 'Enter')
            page.locator('#tools .tile[data-t="T5"] [data-k="feed"]').blur()
        st = requests.get(base + '/api/state').json()
        assert st['job']['tool_overrides']['T5'] == {'feed': 1234} and st['tools']['T5']['feed'] == 1234
        page.wait_for_selector('#tools .tile[data-t="T5"] .badge:has-text("tuned 1")')
    finally:
        requests.patch(base + '/api/job', json={'pens': {'T5': None}, 'tool_overrides': {'T5': {'feed': None}}})


def test_a_layers_shapes_show_boxed_and_chips_go_to_a_pen_together(page, base, drawing):
    drawing()
    page.goto(base + '/')
    page.wait_for_selector('#objects li')
    page.click('#objects li .name')
    page.wait_for_selector('#object-panel .chip')
    # Under the pointer: a box round its shapes, the rest faded
    page.hover('#object-panel .layer[data-layer="T3"] > .lhead .lname')
    page.wait_for_selector('#design-layer .spot-boxes rect.all')
    assert page.locator('#design-layer path.shape.spot-on').count() >= 1
    page.mouse.move(700, 450)                                             # off the panel: gone
    page.wait_for_selector('#design-layer .spot-boxes', state='detached')
    # Two chips picked (Shift-click), one pen for both
    chips = page.locator('#object-panel .chip')
    keys = [chips.nth(i).get_attribute('data-chip') for i in (0, 1)]
    chips.nth(0).click(modifiers=['Shift'])
    chips.nth(1).click(modifiers=['Shift'])
    assert page.locator('#object-panel .chip.picked').count() == 2
    with page.expect_response(lambda r: '/api/objects/' in r.url):
        page.select_option('#object-panel .bulk select', 'T4')
    groups = requests.get(base + '/api/state').json()['job']['objects'][0]['groups']
    assert all(groups[k]['tool'] == 'T4' for k in keys)
    page.wait_for_selector('#object-panel .bulk', state='detached')


def test_a_poster_is_sheets_of_the_paper_and_its_lock_holds(page, base, tmp_path):
    from .test_poster import FRAME
    from .conftest import svg_text
    for o in requests.get(base + '/api/state').json()['job']['objects']:
        requests.delete(f"{base}/api/objects/{o['id']}")
    requests.post(base + '/api/objects', files={'file': ('f.svg', svg_text(FRAME, 300, 200).encode(), 'image/svg+xml')})
    try:
        page.goto(base + '/')
        paper_menu(page)
        page.wait_for_selector('#paper [data-paper="poster"]')
        assert page.locator('#bed-layer .sheet').count() == 0
        page.click('#paper [data-paper="poster"]')
        page.wait_for_selector('#bed-layer .sheet')
        assert page.locator('#bed-layer .sheet').count() == 1            # scaled to fit one at upload
        assert page.is_disabled('#show-art')                              # no bed to show the art of
        page.click('#paper [data-act="full-size"]')
        page.wait_for_function('() => document.querySelectorAll("#bed-layer .sheet").length >= 4')
        n = page.locator('#bed-layer .sheet').count()
        assert page.locator('#bed-layer .sheet-cut').count() > 0
        # Locked: the sheets and the drawing stay; a drag doesn't move it
        page.click('#p-lock')
        page.wait_for_selector('#p-lock.on')
        page.click('#objects li .name')
        x0 = requests.get(base + '/api/state').json()['job']['objects'][0]['placement']['x']
        b = page.locator('#design-layer g.obj').bounding_box()
        drag((page), (b['x'] + b['width'] / 2, b['y'] + b['height'] / 2), (b['x'] + b['width'] / 2 + 80, b['y'] + b['height'] / 2))
        page.wait_for_selector('#hint:has-text("locked")', timeout=3000)
        assert requests.get(base + '/api/state').json()['job']['objects'][0]['placement']['x'] == x0
        assert page.locator('#bed-layer .sheet').count() == n
        assert page.is_disabled('#f-x')
        # Back to one sheet: the bed again
        page.click('#p-lock')
        page.click('#p-lock')                                             # twice(): unlocking asks
        page.wait_for_selector('#p-lock:not(.on)')
        paper_menu(page)
        page.click('#paper [data-paper="one"]')
        page.wait_for_selector('#bed-layer .sheet', state='detached')
    finally:
        requests.patch(base + '/api/job', json={'poster': None})


def test_pages_keep_their_tools_apart(page, base, drawing):
    drawing()
    page.goto(base + '/')
    go(page, 'draw')
    assert page.is_visible('#objects') and page.is_visible('#penstrip') and not page.is_visible('#rack')
    go(page, 'pens')
    assert page.is_visible('#rack') and page.is_visible('#colours') and not page.is_visible('#objects')
    go(page, 'plot')
    assert page.is_visible('#program') and page.is_visible('#scrubber')
    assert 'on' in page.get_attribute('#views [data-view="paths"]', 'class')
    go(page, 'machine')
    assert page.is_visible('#con-input') and not page.is_visible('#stage') and not page.is_visible('#penstrip')
    page.reload()
    page.wait_for_selector('#con-input')                                    # the page is remembered
    assert page.is_visible('#con-input')
    go(page, 'draw')


def test_a_holder_is_told_its_pen_and_the_plan_follows(page, base, drawing):
    drawing()
    page.goto(base + '/')
    go(page, 'pens')
    page.click('#rack .holder[data-h]')
    page.fill('#pp-q', 'micron')
    with page.expect_response(lambda r: '/api/rack/' in r.url):
        page.click('#pp-list button.sw')
    st = requests.get(base + '/api/state').json()
    assert st['holders'][0]['tag']['declared'] and st['tools']['T0']['source'] == 'declared'
    requests.delete(f"{base}/api/rack/{st['holders'][0]['holder']}")
    go(page, 'draw')


def test_a_program_has_passes_and_pauses(page, base, drawing):
    drawing()
    page.goto(base + '/')
    go(page, 'plot')
    page.wait_for_selector('#program li[data-i] [data-act="again"]')
    with page.expect_response(lambda r: '/api/job' in r.url):
        page.click('#program li[data-i="0"] [data-act="again"]')
    page.wait_for_selector('#program .badge:has-text("pass 2")')
    with page.expect_response(lambda r: '/api/job' in r.url):
        page.click('#prog-pause')
    page.wait_for_selector('#program li.pause input')
    with page.expect_response(lambda r: '/api/job' in r.url):
        page.fill('#program li.pause input', 'tape')
        page.keyboard.press('Tab')
    prog = requests.get(base + '/api/state').json()['job']['program']
    assert prog[0] == prog[1] and prog[-1]['kind'] == 'pause' and prog[-1]['note'] == 'tape'
    requests.patch(base + '/api/job', json={'program': []})
    go(page, 'draw')


def test_find_and_keys_reach_everything(page, base, drawing):
    drawing()
    page.goto(base + '/')
    go(page, 'draw')
    page.wait_for_selector('.pen')
    page.keyboard.press('g')
    page.keyboard.press('p')
    assert page.is_visible('#rack')
    page.keyboard.press('Control+k')
    page.keyboard.type('library')
    page.keyboard.press('Enter')
    assert page.is_visible('#dlg-pens')
    page.keyboard.press('Escape')
    page.keyboard.press('g')
    page.keyboard.press('d')
    page.keyboard.press('1')
    assert page.evaluate('paintTo') and page.locator('.pen.on').count() == 1
    page.keyboard.press('Escape')
    page.keyboard.press('`')
    assert page.is_visible('#con-input') and page.locator('.win[data-win="console"] #con-input').count() == 1
    page.keyboard.press('`')
    assert not page.is_visible('#con-input')


def test_what_stops_or_moves_takes_two_presses(page, base):
    page.goto(base + '/')
    go(page, 'machine')
    page.wait_for_selector('#dockpad [data-d="unlock"]')
    for sel in ('#estop', '#dockpad [data-d="unlock"]'):
        page.click(sel)
        assert 'armed' in page.get_attribute(sel, 'class')
        page.evaluate('[...armed.keys()].forEach(disarm)')
    go(page, 'draw')


def test_a_phone_gets_one_column_and_can_still_zoom(page, base, drawing):
    drawing()
    page.set_viewport_size({'width': 390, 'height': 844})
    page.goto(base + '/')
    go(page, 'draw')
    stage, side = page.locator('#stage').bounding_box(), page.locator('#side').bounding_box()
    assert side['y'] >= stage['y'] + stage['height'] - 1 and side['width'] > 340
    assert page.evaluate('document.documentElement.scrollWidth') <= 391
    meta = page.get_attribute('meta[name=viewport]', 'content')
    assert 'user-scalable' not in meta and 'maximum-scale' not in meta
    go(page, 'machine')
    assert page.evaluate('document.documentElement.scrollWidth') <= 391
    page.set_viewport_size({'width': 1280, 'height': 720})                   # zoomed out: the wide layout
    page.wait_for_function('getComputedStyle(document.querySelector("#machine-page")).position === "fixed"')
    go(page, 'draw')
    page.wait_for_function('getComputedStyle(document.querySelector("#side")).position === "fixed"')


def test_a_long_list_stays_open_and_finds(page, base, drawing):
    drawing()
    page.goto(base + '/')
    go(page, 'draw')
    page.wait_for_selector('.pen')
    added = page.evaluate("""() => { const s = document.createElement('select'); s.id = 'long';
        for (let i = 0; i < 12; i++) s.add(new Option('pen ' + i, 'v' + i)); document.querySelector('#objects').before(s);
        s.addEventListener('change', () => { s.dataset.got = s.value; }); return s.options.length; }""")
    assert added == 12
    page.click('#long')
    page.wait_for_timeout(150)
    assert page.is_visible('#combo-pop li')                                # still open after the button came up
    page.keyboard.type('11')
    page.keyboard.press('Enter')
    assert page.get_attribute('#long', 'data-got') == 'v11'
    page.evaluate("document.querySelector('#long').remove()")


def test_one_press_on_a_desktop_unless_asked(page, base):
    page.goto(base + '/')
    go(page, 'settings')
    page.uncheck('#set-two')
    assert page.evaluate("twice('x', null, 'x')") is True
    assert page.evaluate("twice('run-forget', null, 'x')") is False        # what nothing brings back: always two
    page.evaluate('[...armed.keys()].forEach(disarm)')
    page.check('#set-two')
    assert page.evaluate("twice('x', null, 'x')") is False
    page.evaluate('[...armed.keys()].forEach(disarm)')
    go(page, 'draw')


def test_the_view_turns_clockwise(page, base, drawing):
    drawing()
    page.goto(base + '/')
    go(page, 'settings')
    page.check('#set-rotate')
    go(page, 'draw')
    got = page.evaluate("""() => { const m = world.getScreenCTM();
        const scr = (x, y) => [m.a * x + m.c * y + m.e, m.b * x + m.d * y + m.f];
        const o = scr(0, 0), x = scr(10, 0), y = scr(0, 10);
        return { xDown: x[1] - o[1], xSide: x[0] - o[0], yRight: y[0] - o[0], yUp: y[1] - o[1], px: mmPerPx() }; }""")
    assert got['xDown'] > 0 and got['yRight'] > 0 and abs(got['xSide']) < 1e-6 and abs(got['yUp']) < 1e-6
    assert got['px'] > 0
    b = page.locator('g.obj').first.bounding_box()                         # fitted: the drawing is on the canvas
    box = page.locator('#canvas').bounding_box()
    assert box['x'] < b['x'] < box['x'] + box['width'] and box['y'] < b['y'] < box['y'] + box['height']
    go(page, 'settings')
    page.uncheck('#set-rotate')
    go(page, 'draw')


def test_the_settings_page_has_the_plotters_settings(page, base):
    page.goto(base + '/')
    go(page, 'settings')
    assert page.is_visible('#machine') and page.is_visible('#drawset') and page.is_visible('#printer-url')
    page.wait_for_selector('#ls-spacing')
    with page.expect_response(lambda r: '/api/settings' in r.url and r.request.method == 'PUT'):
        page.fill('#ls-spacing', '7')
        page.keyboard.press('Tab')
    assert requests.get(base + '/api/settings').json()['live'] == {'spacing': 7.0}
    requests.put(base + '/api/settings', json={'live': {'spacing': None}})
    go(page, 'draw')


def test_live_shows_the_plan_and_settings_before_it_goes(page, base, drawing):
    '''2026-12-10 (user): Live plot opens a dialog with the run's steps and its settings; Start sends what was
    picked there, the switches for this run only.'''
    drawing()
    page.goto(base + '/')
    page.wait_for_selector('#live:not([disabled])')
    page.click('#live')
    page.wait_for_selector('#dlg-live[open] .ld-steps tbody td.mono')
    assert page.locator('#dlg-live .ld-steps tbody tr').count() >= 1
    sent = []

    def fake(route):
        sent.append(route.request.post_data_json)
        route.fulfill(json={'job': None, 'run': None})
    page.route('**/api/printer/live', fake)
    page.uncheck('#dlg-live [data-ld-own="vacuum"]')
    page.click('#dlg-live [data-ld="start"]')
    page.wait_for_function('!document.querySelector("#dlg-live").open')
    assert sent[0]['settings'] == {'vacuum': False} and sent[0]['same_sheet'] is False
    assert requests.get(base + '/api/settings').json()['live'] == {}         # saved: unchanged


def test_camera_marks_and_their_fit_on_the_plot_page(page, served, drawing):
    '''2026-12-10 (user): the camera's correction exposed: a preset's marks, the fit (set here: no camera) shown
    with each mark's offset, the drawings as plotted through it, on or off.'''
    import math
    import time
    from plot.job import CameraFit
    base, app = served
    drawing()
    page.goto(base + '/')
    go(page, 'plot')
    page.click('#marks-box > summary')
    page.click('#marks [data-mk-preset="cards-a5"]')
    page.wait_for_selector('#marks .mk-table tbody tr >> nth=3')
    assert page.locator('#marks-layer .mk-want').count() == 4
    ws = app.state.ws
    th = math.radians(0.5)
    m = [[math.cos(th), -math.sin(th), 1.0], [math.sin(th), math.cos(th), -0.5]]
    found = {str(k.id): (m[0][0] * k.x + m[0][1] * k.y + 1.0, m[1][0] * k.x + m[1][1] * k.y - 0.5) for k in ws.job.marks}
    ws.job = ws.job.model_copy(update={'fit': CameraFit(matrix=m, n=4, rot=0.5, at=time.time(), found=found)})
    ws.job._root = ws.data
    page.reload()
    go(page, 'plot')
    if not page.is_visible('#marks .mk-fit'):
        page.click('#marks-box > summary')
    page.wait_for_selector('#marks .mk-fit')
    assert page.locator('#marks-layer .mk-got').count() == 4 and page.locator('#marks-layer .mk-fitted').count() == 1
    with page.expect_response(lambda r: '/api/job' in r.url and r.request.method == 'PATCH'):
        page.uncheck('#marks [data-mk-act="on"]')
    assert requests.get(base + '/api/state').json()['job']['fit_on'] is False
    requests.patch(base + '/api/job', json={'marks': [], 'fit_on': True})


TEXTS = '''<svg xmlns="http://www.w3.org/2000/svg" width="80mm" height="60mm" viewBox="0 0 80 60">
<path d="M5 5 H70" fill="none" stroke="#000000"/>
<text x="10" y="20" font-size="5" fill="#000000">Hello there</text>
<text x="10" y="45" font-size="2" fill="#000000">tiny label</text></svg>'''


def test_a_text_label_goes_to_the_text(page, base, drawing):
    drawing(TEXTS)
    page.goto(base + '/')
    page.wait_for_selector('g.obj path.shape')
    page.wait_for_selector('.layer .ltexts [data-go-text]')
    assert 'tiny label' in page.text_content('.layer .ltexts')
    before = page.evaluate('vb.w')
    page.click('.layer .ltexts [data-go-text]:has-text("tiny label")')
    page.wait_for_selector('.text-run.flash-in')
    i = int(page.get_attribute('.text-run.flash-in', 'data-i'))
    assert page.evaluate('[mode, [...shapeSel.idx]]') == ['shapes', [i]]
    assert page.evaluate('vb.w') < before                       # zoomed to it
    page.wait_for_timeout(1000)                                 # the list has scrolled under the pointer: it stays lit
    assert page.get_attribute('g.obj path.shape.spot-on', 'data-i') == str(i)
    assert page.text_content('.text-list [data-go-text="%d"] .tx' % i) == 'tiny label'


@pytest.fixture(autouse=True)
def quick_failures(request):
    '''A control that isn't there fails in seconds, not half a minute.'''
    if 'page' in request.fixturenames:
        page = request.getfixturevalue('page')
        page.set_default_timeout(4000)
        page.add_init_script("""if (!localStorage.getItem('limn-plot:ui'))
            localStorage.setItem('limn-plot:ui', JSON.stringify({rotate: false, font: 'system', twoPress: true, bedArt: true}))""")


def test_a_knifes_blades_drawn_and_chosen(page, served, tmp_path):
    # Sir Cuts-a-Lot in holder 44 (T3), its tag a 45° knife: the blades of the library drawn, its own picked;
    # picking the 60° makes it the tag's pen to write
    url, app = served
    app.state.ws.tags = {'44': {'pen': 'knife-45', 'name': 'Sir Cuts-a-Lot', 'color': '#ff0000', 'dx': 0, 'dy': 0, 'dz': 0}}
    try:
        page.goto(url + '/')
        dock_tab(page, 'right', 'tools')
        page.click('#tools .tile[data-t="T3"] > .head .tname')
        page.wait_for_selector('#tools .tile[data-t="T3"] .blades .blade svg .edge')
        blades = page.locator('#tools .tile[data-t="T3"] .blade')
        assert blades.count() >= 3
        assert page.get_attribute('#tools .tile[data-t="T3"] .blade.on', 'data-blade') == 'knife-45'
        assert page.locator('#tools .tile[data-t="T3"] [data-k="depth"]').count() == 1      # a knife's tuning
        page.click('#tools .tile[data-t="T3"] .blade[data-blade="knife-60"]')
        page.wait_for_selector('#tools .tile[data-t="T3"] .blade.on[data-blade="knife-60"]')
        assert 'primary' in page.get_attribute('#tools .tile[data-t="T3"] [data-act="write"]', 'class')
        assert page.input_value('#tools .tile[data-t="T3"] [data-d="name"]') == 'Sir Cuts-a-Lot'     # its own name stays
        shot = Path.home() / 'limn-shot' / 'knife-20261120'
        if shot.exists():
            page.locator('#tools .tile[data-t="T3"]').screenshot(path=str(shot / 'ui-blades.png'))
    finally:
        app.state.ws.tags = {}


CARD = '''<svg xmlns="http://www.w3.org/2000/svg" width="60mm" height="40mm" viewBox="0 0 60 40">
<rect x="2" y="2" width="56" height="36" fill="none" stroke="#000000" stroke-width="0.5"/>
<circle cx="15" cy="20" r="5" fill="#e2001a"/>
<path d="M30 10 H50" stroke="#0000ff" stroke-width="0.5" fill="none"/>
</svg>'''


def test_cut_page(page, base, served, drawing):
    # The Cut page: a line clicked is cut (dashed), again uncut; Outermost picks the card's edge; a contour
    url, app = served
    app.state.ws.tags = {'44': {'pen': 'knife-60', 'name': 'Sir Cuts-a-Lot', 'color': '#ff0000', 'dx': 0, 'dy': 0, 'dz': 0}}
    try:
        drawing(CARD)
        page.goto(base + '/')
        page.wait_for_selector('g.obj path.shape')
        go(page, 'cut')
        page.select_option('#cut-how', 'g')
        page.fill('#cut-g', '20')
        page.dispatch_event('#cut-g', 'change')
        with page.expect_response(lambda r: '/cut' in r.url):
            page.mouse.click(*screen_point(page, 2, off=(0, 2)))         # the blue line
        assert painted(base)['2']['cut'] == 'T3@20g'
        page.wait_for_selector('path.cutline[data-i="2"]')
        with page.expect_response(lambda r: '/cut' in r.url):
            page.mouse.click(*screen_point(page, 2, off=(0, 2)))
        assert '2' not in painted(base)
        with page.expect_response(lambda r: '/cut' in r.url):
            page.keyboard.press('o')
        assert set(painted(base)) == {'0'}                               # the card's edge only
        page.wait_for_selector('#cuts li[data-id] >> text=1 line')
        with page.expect_response(lambda r: '/contour' in r.url):
            page.click('#cut-contour')
        ids = [o['id'] for o in requests.get(base + '/api/state').json()['job']['objects']]
        assert any(i.endswith('-cut') for i in ids)
        page.wait_for_selector('#cuts li[data-id$="-cut"] >> text=1 line')     # round the frame and all in it
        shot = Path.home() / 'limn-shot' / 'knife-20261121'
        if shot.exists():
            page.wait_for_timeout(300)
            page.screenshot(path=str(shot / 'ui-cut-page.png'))
    finally:
        app.state.ws.tags = {}
