# The web UI's API, and texts in their own font or a line font
import time
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from plot import server
from plot.fonts import FontStore
from plot.job import Job, Obj, Placement, TextSpec
from plot.slicer import slice_object
from plot.svg import load

FONT = Path('/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf')
needs_font = pytest.mark.skipif(not FONT.exists(), reason='no Liberation Sans here')

METRO = '''<svg xmlns="http://www.w3.org/2000/svg" width="60mm" height="40mm" viewBox="0 0 60 40">
<path d="M5 20 H55" stroke="#ff0000" stroke-width="0.5" fill="none"/>
<path d="M30 5 V35" stroke="#21ff06" stroke-width="2" fill="none"/>
<circle cx="30" cy="20" r="2" fill="#ffffff"/>
<text x="5" y="10" font-family="Liberation Sans" font-size="5" fill="#000000">Hi</text>
</svg>'''


@pytest.fixture
def client(tmp_path):
    app = server.create_app(tmp_path / 'ws')
    return TestClient(app)


def add(client, body=METRO, name='metro.svg'):
    r = client.post('/api/objects', files={'file': (name, body.encode(), 'image/svg+xml')})
    assert r.status_code == 200, r.text
    return r.json()


def test_add_move_paint_slice(client):
    r = add(client)
    oid, st = r['id'], r['state']
    assert oid == 'metro'
    keys = [g['key'] for g in st['objects'][oid]['groups']]
    assert {'stroke #ff0000', 'stroke #21ff06', 'fill #ffffff', 'fill #000000'} <= set(keys)
    # Placed inside the draw area
    o = st['job']['objects'][0]
    x0, y0, x1, y1 = st['machine']['draw_area']
    assert x0 <= o['placement']['x'] and o['placement']['x'] + 60 * o['scale'] <= x1 + 1e-6

    s1 = client.post('/api/slice').json()
    assert not [p for p in s1['problems'] if 'outside' in p]
    assert s1['stats']['draw_mm'] > 0

    # Moving doesn't slice again
    ws = client.app.state.ws
    before = ws.cache.slices
    client.patch(f'/api/objects/{oid}', json={'placement': {**o['placement'], 'x': o['placement']['x'] + 3}})
    s2 = client.post('/api/slice').json()
    assert ws.cache.slices == before
    assert s2['stats']['draw_mm'] == pytest.approx(s1['stats']['draw_mm'])
    assert s2['bounds'][oid][0] == pytest.approx(s1['bounds'][oid][0] + 3)

    # Paint the red line (shape 0) with T4: only that shape
    st = client.post(f'/api/objects/{oid}/paint', json={'index': 0, 'to': 'T4', 'target': 'stroke', 'scope': 'shape'}).json()
    assert st['job']['objects'][0]['shapes']['0']['stroke']['tool'] == 'T4'
    s3 = client.post('/api/slice').json()
    assert 'T4' in s3['stats']['tools']
    # The whole green colour to mask
    st = client.post(f'/api/objects/{oid}/paint', json={'index': 1, 'to': 'mask', 'target': 'both', 'scope': 'colour'}).json()
    assert st['job']['objects'][0]['groups']['stroke #21ff06']['mask'] is True
    # Reset the shape
    st = client.post(f'/api/objects/{oid}/paint', json={'index': 0, 'to': 'reset', 'target': 'stroke'}).json()
    assert st['job']['objects'][0]['shapes'] == {}


def test_shapes_and_gcode(client):
    oid = add(client)['id']
    sh = client.get(f'/api/objects/{oid}/shapes').json()
    assert sh['size'][0] > 0 and len(sh['shapes']) >= 4
    assert any(s['text'] for s in sh['shapes'])                 # the text, in a line font
    g = client.get('/api/gcode')
    assert g.status_code == 200 and 'attachment' in g.headers['content-disposition']
    assert g.text.startswith('; limn-plot 1')


def test_bed_and_z_overrides(client):
    add(client)
    st = client.patch('/api/job', json={'machine_overrides': {'bed_id': 'BED_5', 'z_travel': 4.5}}).json()
    assert st['machine']['draw_area'] == [5, 30, 93, 160]         # its paper, within reach of every tool
    assert st['machine']['mesh'] == 'lrt_paper' and st['machine']['z_travel'] == 4.5
    assert 'MESH=lrt_paper' in client.get('/api/gcode?inline=1').text or client.post('/api/slice') and \
        'MESH=lrt_paper' in client.get('/api/gcode?inline=1').text
    st = client.patch('/api/job', json={'machine_overrides': {'bed_id': None, 'z_travel': None}}).json()
    from plot.profile import load_machine
    assert st['machine']['bed_id'] == 'BED_A5' and st['machine']['z_travel'] == load_machine().z_travel
    assert client.patch('/api/job', json={'machine_overrides': {'z_max': 'high'}}).status_code == 400


def test_tool_overrides(client):
    add(client)
    st = client.patch('/api/job', json={'tool_overrides': {'T3': {'width': 0.3, 'color': '#123456'}}}).json()
    assert st['tools']['T3']['width'] == 0.3 and st['tools']['T3']['color'] == '#123456'
    st = client.patch('/api/job', json={'tool_overrides': {'T3': {'width': None, 'color': None}}}).json()
    assert st['tools']['T3']['width'] == 0.5 and 'T3' not in st['job']['tool_overrides']


def test_bad_uploads(client):
    assert client.post('/api/objects', files={'file': ('x.svg', b'not svg', 'image/svg+xml')}).status_code == 400
    assert client.post('/api/fonts', files={'file': ('x.ttf', b'nope', 'font/ttf')}).status_code == 400
    assert client.post('/api/fonts', files={'file': ('x.exe', b'nope', 'x')}).status_code == 400


@needs_font
def test_font_upload_draws_the_source_font(client):
    oid = add(client)['id']
    s_line = client.post('/api/slice').json()
    assert not any('no font' in p for p in s_line['problems'])      # auto: a line font, no complaint
    r = client.post('/api/fonts', files={'file': (FONT.name, FONT.read_bytes(), 'font/ttf')}).json()
    assert r['font']['family'] == 'Liberation Sans' and r['font']['kind'] == 'outline'
    t = r['state']['objects'][oid]['texts'][0]
    assert t['found'] == FONT.name and t['text'] == 'Hi'
    s_src = client.post('/api/slice').json()
    assert s_src['stats']['draw_mm'] != pytest.approx(s_line['stats']['draw_mm'])
    # Forced to a line font again
    st = client.patch(f'/api/objects/{oid}', json={'texts': {str(t['index']): {'mode': 'line', 'line_font': 'scripts'}}}).json()
    assert st['job']['objects'][0]['texts'][str(t['index'])]['line_font'] == 'scripts'
    assert client.delete(f'/api/fonts/{FONT.name}').json()['fonts'] == []


@needs_font
def test_fonts_upload_many_at_once(client):
    data = FONT.read_bytes()
    r = client.post('/api/fonts', files=[('files', ('a.ttf', data, 'font/ttf')), ('files', ('b.ttf', data, 'font/ttf')),
                                         ('files', ('c.ttf', b'nope', 'font/ttf'))]).json()
    assert [f['file'] for f in r['fonts']] == ['a.ttf', 'b.ttf'] and len(r['bad']) == 1
    assert sorted(f['file'] for f in r['state']['fonts']) == ['a.ttf', 'b.ttf']


def test_printer(client, monkeypatch):
    add(client)
    sent = {}

    class R:
        def __init__(self, j): self._j = j
        def raise_for_status(self): pass
        def json(self): return self._j

    def get(url, params=None, timeout=None):
        return R({'result': {'status': {'print_stats': {'state': 'standby'}, 'limn': {'bed': 'BED_3',
                 'tool_holder': {'occupied': [41, 42]}}, 'virtual_sdcard': {'progress': 0}, 'toolhead': {'homed_axes': 'xyz'}}}})

    def post(url, files=None, data=None, timeout=None):
        sent.update(url=url, name=files['file'][0], body=files['file'][1], data=data)
        return R({'item': {'path': files['file'][0]}})

    monkeypatch.setattr(server.requests, 'get', get)
    monkeypatch.setattr(server.requests, 'post', post)
    p = client.get('/api/printer').json()
    assert p['ok'] and p['bed'] == 'BED_3' and p['occupied'] == [41, 42]
    r = client.post('/api/printer/upload', json={'start': True}).json()
    assert r['started'] and sent['url'].endswith('/server/files/upload') and sent['data'] == {'print': 'true'}
    assert sent['body'].startswith(b'; limn-plot 1')


def test_printer_offline(client, monkeypatch):
    def get(*a, **k):
        raise ConnectionError('refused')
    monkeypatch.setattr(server.requests, 'get', get)
    assert client.get('/api/printer').json() == {'ok': False, 'url': 'http://localhost:7125', 'error': 'refused',
                                                 'job': None, 'run': None, 'klippy': None}


# The fonts on their own

def run_of(tmp_path, text='Hi', family='Liberation Sans', size=10, anchor=None):
    p = tmp_path / 't.svg'
    a = f' text-anchor="{anchor}"' if anchor else ''
    p.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="50mm" viewBox="0 0 100 50">'
                 f'<text x="50" y="30" font-family="{family}" font-size="{size}"{a} fill="#000000">{text}</text></svg>')
    return p, load(p).texts[0]


@needs_font
def test_line_font_takes_the_source_cap_height(tmp_path):
    from plot.fonts import cap_height, line_text
    p, run = run_of(tmp_path, 'H')
    cap = cap_height(FONT, run.size)
    strokes = line_text(run, 'futural', cap)
    ys = np.vstack(strokes)[:, 1]
    assert ys.max() == pytest.approx(30, abs=1e-4)           # on the baseline
    assert ys.max() - ys.min() == pytest.approx(cap, rel=1e-6)


@needs_font
def test_source_text_anchor_and_kerning(tmp_path):
    from plot.fonts import outline_text, shape_outline
    p, run = run_of(tmp_path, 'AV', anchor='middle')
    rings, width = outline_text(run, FONT)
    xs = np.vstack(rings)[:, 0]
    assert (xs.min() + xs.max()) / 2 == pytest.approx(50, abs=0.3)
    glyphs, w, _ = shape_outline(FONT, 'AV', 10)
    ga, _, _ = shape_outline(FONT, 'A', 10)
    assert glyphs[1][1] < shape_outline(FONT, 'A', 10)[1]     # V is kerned under the A


@needs_font
def test_text_modes_in_the_slicer(tmp_path, tools):
    p, run = run_of(tmp_path, 'Hi')
    fonts = FontStore(tmp_path / 'fonts')
    obj = Obj(id='t', svg=str(p))
    line = slice_object(obj, tools, fonts=fonts)
    fonts.add(FONT.name, FONT.read_bytes())
    src = slice_object(obj, tools, fonts=fonts)
    assert line.paths and src.paths
    skip = slice_object(obj.model_copy(update={'text': TextSpec(mode='skip')}), tools, fonts=fonts)
    assert not skip.paths
    forced = slice_object(obj.model_copy(update={'text': TextSpec(mode='source')}), tools, fonts=FontStore(tmp_path / 'none'))
    assert any('no font for Liberation Sans' in p for p in forced.problems) and forced.paths


def test_undo_redo(client):
    oid = add(client)['id']
    o = client.get('/api/state').json()['job']['objects'][0]
    client.patch(f'/api/objects/{oid}', json={'placement': {**o['placement'], 'x': 1}})
    client.delete(f'/api/objects/{oid}')
    assert client.get('/api/state').json()['job']['objects'] == []
    r = client.post('/api/undo').json()
    assert r['changed'] and r['state']['job']['objects'][0]['placement']['x'] == 1
    assert client.post('/api/slice').status_code == 200          # its SVG is still there
    r = client.post('/api/undo').json()
    assert r['state']['job']['objects'][0]['placement']['x'] == o['placement']['x']
    r = client.post('/api/redo').json()
    assert r['state']['job']['objects'][0]['placement']['x'] == 1
    client.post('/api/undo'); client.post('/api/undo')
    assert client.post('/api/undo').json()['changed'] is False    # before the upload: nothing left


TAGS = {'41': {'name': 'Fineliner 0.05', 'pen': None, 'color': None, 'dx': -2.4, 'dy': -0.14, 'dz': 0.75,
               'stale': False},
        '43': {'name': 'Micron 01 Blue', 'pen': 'mic-01', 'color': '#1f4aa8', 'dx': -4.44,
               'dy': -0.27, 'dz': 1.45, 'stale': False},
        '44': {'name': 'Micron 01 Green', 'pen': 'mic-01', 'color': None, 'dx': 0, 'dy': 0, 'dz': 0,
               'stale': True}}


def test_tags_make_the_tools():
    from plot.profile import load_machine, load_pens, load_tools, with_tags
    m, pens = load_machine(), load_pens()
    tools = with_tags(load_tools(), pens, TAGS, m.holders)
    t0, t2, t3, t4 = tools['T0'], tools['T2'], tools['T3'], tools['T4']
    # a pen on the tag: that pen of the library, its colour, the tag's name
    assert (t2.pen, t2.width, t2.color, t2.name, t2.holder, t2.source) == \
        ('mic-01', pens['mic-01']['width'], '#1f4aa8', 'Micron 01 Blue', 43, 'tag')
    assert t2.macro is None and t2.feed == pens['mic-01']['feed']
    # no colour on the tag: the pen's first; a hand on the holder since: stale
    assert t3.color == list(pens['mic-01']['colors'].values())[0] and t3.source == 'stale'
    # format 1: tools.toml, named as the tag
    assert (t0.pen, t0.name, t0.width, t0.source) == (None, 'Fineliner 0.05', load_tools()['T0'].width, 'tag')
    assert t4 == load_tools()['T4']                  # no tag


def test_scan_and_write_through_moonraker(client, monkeypatch):
    add(client)
    sent = []

    class R:
        status_code = 200
        def __init__(self, j): self._j = j
        def raise_for_status(self): pass
        def json(self): return self._j

    def get(url, params=None, timeout=None):
        return R({'result': {'status': {'print_stats': {'state': 'standby'}, 'limn': {'tools': TAGS}}}})

    def post(url, json=None, timeout=None, **kw):
        sent.append(json['script'])
        return R({'result': 'ok'})

    monkeypatch.setattr(server.requests, 'get', get)
    monkeypatch.setattr(server.requests, 'post', post)
    p = client.get('/api/printer').json()               # the UI polls this: it brings the tags
    assert p['tools_changed'] and p['tools'] == TAGS
    assert client.get('/api/printer').json()['tools_changed'] is False
    st = client.get('/api/state').json()
    assert st['holders'][2] == {'t': 'T2', 'holder': 43, 'tag': TAGS['43']}
    assert st['tools']['T2']['name'] == 'Micron 01 Blue' and 'mic-01' in st['pens']
    r = client.post('/api/holders/42/tag', json={'pen': 'mic-01', 'color': '#6A2C8F', 'name': 'Micron 01 Purple'})
    assert r.status_code == 200, r.text
    for _ in range(50):
        if client.get('/api/printer').json()['job']['done']:
            break
        time.sleep(0.02)
    assert sent[-1] == 'TOOL_TAG_SET T=42 PEN=mic-01 COLOR=6a2c8f NAME="Micron 01 Purple"'
    assert client.post('/api/scan', json={'holders': [41, 43]}).status_code == 200
    for _ in range(50):
        if client.get('/api/printer').json()['job']['done']:
            break
        time.sleep(0.02)
    assert sent[-1] == 'TOOL_SCAN T=41,43'
    for bad in ({'pen': 'crayon'}, {'color': 'blue'}, {'name': 'x"; G28'}, {}):
        assert client.post('/api/holders/42/tag', json=bad).status_code == 400, bad
    assert client.post('/api/holders/40/tag', json={'name': 'x'}).status_code == 404


def test_no_tag_writes_while_printing(client, monkeypatch):
    class R:
        def json(self): return {'result': {'status': {'print_stats': {'state': 'printing'}}}}
    monkeypatch.setattr(server.requests, 'get', lambda *a, **k: R())
    r = client.post('/api/scan', json={})
    assert r.status_code == 409 and 'printing' in r.text


def test_pen_keys_fit_a_tag():
    '''The key goes on the tag: up to 8 of a-z 0-9 - _ . (tool_holder.py encode_pen).'''
    from plot.profile import load_pens
    ok = set('abcdefghijklmnopqrstuvwxyz0123456789-_.')
    for key, pen in load_pens().items():
        assert len(key) <= 8 and set(key) <= ok, key
        assert len(pen.get('short', '')) <= 20, key
        if pen.get('kind', 'pen') != 'camera':
            assert pen.get('width', 0) > 0, key


@pytest.fixture
def pens_file(tmp_path, monkeypatch):
    from plot import profile
    p = tmp_path / 'pens.toml'
    p.write_text(profile.PENS.read_text())
    monkeypatch.setattr(profile, 'PENS', p)
    return p


def test_pen_library_add_edit_delete(client, pens_file):
    import tomllib
    before = pens_file.read_text()
    new = {'name': 'Uni Pin 0.1', 'short': 'Uni Pin 01', 'width': 0.2, 'feed': 2000,
           'colors': {'black': '#111111', 'dark grey': '#555555'}}
    st = client.put('/api/pens/uni-01', json=new).json()
    assert st['pens']['uni-01'] == new and 'pen' in st['kinds'] and 'z_down' in st['kinds']['pen']
    # Changed: the other lines keep their comments, the rest of the file stays
    mic = {**tomllib.loads(before)['mic-01'], 'width': 0.3, 'hop': 1.5}
    mic['colors'] = {**mic['colors'], 'teal': '#008080'}
    st = client.put('/api/pens/mic-01', json=mic).json()
    assert st['pens']['mic-01']['width'] == 0.3 and st['pens']['mic-01']['colors']['teal'] == '#008080'
    text = pens_file.read_text()
    assert 'width = 0.3                 # Sakura: 01 draws 0.25 mm' in text
    assert text.startswith(before.split('[mic-01]')[0]) and '# Sakura: 005 draws 0.20 mm' in text
    # A key taken off goes: back to the kind's default
    del mic['hop']
    assert 'hop' not in client.put('/api/pens/mic-01', json=mic).json()['pens']['mic-01']
    for key, bad in (('Too-Long-Key', new), ('uni-01', {**new, 'name': ''}), ('uni-01', {**new, 'widht': 1}),
                     ('uni-01', {**new, 'colors': {'black': 'black'}}), ('uni-01', {**new, 'kind': 'crayon'}),
                     ('uni-01', {**new, 'short': 'x' * 21})):
        assert client.put(f'/api/pens/{key}', json=bad).status_code == 400, bad
    assert 'uni-01' not in client.delete('/api/pens/uni-01').json()['pens']
    assert client.delete('/api/pens/uni-01').status_code == 404
    assert tomllib.loads(pens_file.read_text())['stb-88'] == tomllib.loads(before)['stb-88']


def test_pencil_kind_in_the_library(client, pens_file):
    st = client.put('/api/pens/hb', json={'name': 'HB pencil', 'kind': 'pencil', 'width': 0.3, 'wear': 0.05}).json()
    assert st['pens']['hb'] == {'name': 'HB pencil', 'kind': 'pencil', 'width': 0.3, 'wear': 0.05}
    assert 'wear' in st['kinds']['pencil'] and 'wear' not in st['kinds']['pen']


def test_unsafe_gcode_is_not_sent(client, monkeypatch):
    add(client)
    client.post('/api/slice')
    ws = client.app.state.ws
    ws.unsafe = ['the tool goes to z 0.5 at (150, 100), off the paper: under safe_z 5']
    monkeypatch.setattr(server.requests, 'post', lambda *a, **k: (_ for _ in ()).throw(AssertionError('sent')))
    r = client.post('/api/printer/upload', json={'start': True})
    assert r.status_code == 409 and 'too low off the paper' in r.text
    assert client.post('/api/slice').json()['unsafe'] is False


def test_clear_all_and_undo(client):
    add(client), add(client, name='two.svg')
    assert len(client.get('/api/state').json()['job']['objects']) == 2
    assert client.delete('/api/objects').json()['job']['objects'] == []
    assert len(client.post('/api/undo').json()['state']['job']['objects']) == 2   # one step back: both again


def test_camera_docked_by_hand(client, monkeypatch):
    '''A camera tool docked by hand (printer.limn.tools['90']) whose pen has its own URL: a fixed camera,
    its stream among the webcams.'''
    tags = {'90': {'uid': '04aa', 'name': 'Pi HQ', 'pen': 'picam', 'color': '', 'dx': 0, 'dy': 0, 'dz': 0,
                   'reference': False, 'stale': False, 'by': 'hand'}}

    class R:
        status_code = 200
        def __init__(self, j): self._j = j
        def raise_for_status(self): pass
        def json(self): return self._j

    def get(url, params=None, timeout=None):
        if url.endswith('/server/webcams/list'):
            return R({'result': {'webcams': []}})
        return R({'result': {'status': {'print_stats': {'state': 'standby'}, 'limn': {'tools': tags}}}})

    monkeypatch.setattr(server.requests, 'get', get)
    client.get('/api/printer')
    cams = client.get('/api/camera').json()['cameras']
    assert cams['manual']['fixed'] and cams['manual']['name'] == 'Pi HQ'
    assert cams['manual']['webcam'].endswith('/capture.jpg')
    w = {c['name']: c for c in client.get('/api/webcams').json()['webcams']}
    assert w['Pi HQ']['stream_url'] == 'http://limn-picam.local:4250/stream.mjpg'


def test_a_job_saved_as_a_file_opens_again_here_or_elsewhere(client, tmp_path):
    add(client)
    oid = client.get('/api/state').json()['job']['objects'][0]['id']
    client.patch(f'/api/objects/{oid}', json={'placement': {'x': 33, 'y': 44, 'rotate': 0}})
    client.patch('/api/job', json={'tool_order': ['T3', 'T0']})
    r = client.get('/api/job/file')
    assert r.status_code == 200 and '.limnplot.json' in r.headers['content-disposition']
    saved = r.content
    client.delete('/api/objects')
    st = client.post('/api/job/file', files={'file': ('a.limnplot.json', saved, 'application/json')}).json()['state']
    assert st['job']['tool_order'] == ['T3', 'T0'] and st['job']['objects'][0]['placement']['x'] == 33
    # On another machine: the SVG comes with it. A different SVG of the same name there stays
    other = TestClient(server.create_app(tmp_path / 'other'))
    add(other, METRO.replace('</svg>', '<circle cx="5" cy="5" r="2" fill="#ff0000"/></svg>'))
    st = other.post('/api/job/file', files={'file': ('a.limnplot.json', saved, 'application/json')}).json()['state']
    svgs = [o['svg'] for o in st['job']['objects']]
    assert len(svgs) == 1 and svgs[0] != 'uploads/metro.svg' and (tmp_path / 'other' / svgs[0]).exists()
    assert other.post('/api/undo').json()['changed']             # one step back: its own drawing again
    assert other.post('/api/job/file', files={'file': ('x.json', b'{"a": 1}', 'application/json')}).status_code == 400


def test_replace_svg_keeps_placement(client):
    oid = add(client)['id']
    before = client.get('/api/state').json()['job']['objects'][0]
    st = client.post(f'/api/objects/{oid}/svg', files={'file': ('m.svg', METRO.replace('#ff0000', '#0000ff').encode(),
                                                                 'image/svg+xml')}).json()['state']
    after = st['job']['objects'][0]
    assert after['svg'] != before['svg'] and after['placement'] == before['placement']
    assert 'stroke #0000ff' in [g['key'] for g in st['objects'][oid]['groups']]
    assert client.post(f'/api/objects/{oid}/svg', files={'file': ('x.svg', b'nope', 'image/svg+xml')}).status_code == 400
    assert client.post('/api/objects/none/svg', files={'file': ('x.svg', METRO.encode(), 'image/svg+xml')}).status_code == 404


def test_job_profiles(client):
    '''The UI's job on other profiles (live plots: limn-loadcell / tools-loadcell); names only.'''
    r = client.patch('/api/job', json={'machine': 'limn-loadcell', 'tools': 'tools-loadcell'})
    assert r.status_code == 200, r.text
    assert (r.json()['job']['machine'], r.json()['job']['tools']) == ('limn-loadcell', 'tools-loadcell')
    assert client.patch('/api/job', json={'tools': '../x'}).status_code == 400


def test_the_rack_says_what_a_holder_has(client):
    st = client.get('/api/state').json()
    h = st['holders'][1]['holder']
    pen, spec = next((k, p) for k, p in st['pens'].items() if p.get('colors'))
    color = next(iter(spec['colors'].values()))
    st = client.put(f'/api/rack/{h}', json={'pen': pen, 'color': color}).json()
    assert st['tools']['T1']['pen'] == pen and st['tools']['T1']['source'] == 'declared'
    assert st['holders'][1]['tag']['declared']
    st = client.post('/api/plan', json={'from': 'rack', 'holders': [h]}).json()
    pid, plan = next(iter(st['job']['pens'].items()))
    assert plan['pen'] == pen and st['tools'][pid]['alias'] == 'T1'     # it draws, no swap
    st = client.delete(f'/api/rack/{h}').json()
    assert st['tools'][pid]['source'] == 'plan' and not st['tools'][pid]['alias']       # it would be swapped in
    assert client.put('/api/rack/999', json={'pen': pen, 'color': color}).status_code == 404


def test_a_holder_left_alone_or_holding_a_knife(client):
    '''2026-12-10 (user): a single pen plotted with old pens (or the knife) still registered in the other holders:
    a holder can be left alone (no colour goes to it, Use loaded skips it), and any tool of the library can be
    said to be in one (a knife: no colour needed), not only pens.'''
    add(client)
    st = client.get('/api/state').json()
    h0, h1 = st['holders'][0]['holder'], st['holders'][1]['holder']
    for h, color in ((h0, '#1b1b1b'), (h1, '#c8102e')):
        st = client.put(f'/api/rack/{h}', json={'pen': 'mic-01', 'color': color}).json()
    st = client.put(f'/api/rack/{h1}', json={'ignore': True}).json()
    assert st['tools']['T1']['source'] == 'ignored' and st['holders'][1]['tag']['ignore']
    oid = st['job']['objects'][0]['id']
    autos = {g['default']['tool'] for g in st['objects'][oid]['groups']} - {None}
    assert 'T1' not in autos and 'T0' in autos               # every colour to the pen still used
    st = client.post('/api/plan', json={'from': 'rack', 'holders': [h0, h1]}).json()
    assert [p['color'] for p in st['job']['pens'].values()] == ['#1b1b1b']     # Use loaded: 41 alone
    st = client.put(f'/api/rack/{h1}', json={'pen': 'knife-60'}).json()          # a knife: no colour asked
    assert st['tools']['T1']['kind'] == 'knife' and st['tools']['T1']['source'] == 'declared'
    st = client.delete(f'/api/rack/{h1}').json()
    assert st['holders'][1]['tag'] is None                                       # back to nothing said


def test_camera_marks_found_fit_the_plot(tmp_path, monkeypatch):
    '''2026-12-10 (user): the camera's correction exposed: the job's marks (a preset or by hand), Find marks (the tool
    camera; faked here), the fit kept in the job (one undo step), on or off; other marks drop the fit.'''
    import math
    import time
    from plot import sheet_bed as B
    app = server.create_app(tmp_path / 'ws')
    client = TestClient(app)
    presets = client.get('/api/marks/presets').json()
    marks = [dict(id=i, x=x, y=y) for i, x, y in presets['cards-a5']['marks']]
    st = client.patch('/api/job', json={'marks': marks}).json()
    assert [m['id'] for m in st['job']['marks']] == [40, 41, 42, 43] and st['job']['fit'] is None
    assert client.patch('/api/job', json={'marks': [dict(id=1, x=0, y=0)] * 2}).status_code == 400
    assert client.post('/api/job/marks/find').status_code == 409          # no tool camera
    app.state.toolcam = 'http://toolcam.invalid'
    th = math.radians(0.4)

    def fake_run(self):             # where a turned, shifted sheet put the marks
        for m in self.marks:
            x, y = m['page']
            m['found'] = [math.cos(th) * x - math.sin(th) * y + 1.0, math.sin(th) * x + math.cos(th) * y - 0.5]
        self.state.update(fit=self.fit_with(self.marks), done=True)
    monkeypatch.setattr(B.Finder, '_run', fake_run)
    assert client.post('/api/job/marks/find').status_code == 200
    for _ in range(100):
        if client.get('/api/state').json()['job']['fit']:
            break
        time.sleep(0.02)
    job = client.get('/api/state').json()['job']
    assert job['fit']['rot'] == pytest.approx(0.4, abs=1e-3) and job['fit']['n'] == 4 and job['fit_on']
    assert client.get('/api/job/marks/find').json()['age_s'] < 5
    assert client.patch('/api/job', json={'fit_on': False}).json()['job']['fit_on'] is False
    assert client.post('/api/undo').status_code == 200 and client.get('/api/state').json()['job']['fit_on']
    st = client.patch('/api/job', json={'marks': marks[:3]}).json()
    assert st['job']['fit'] is None                                       # other marks: the old fit is gone


def test_the_program_is_kept_in_the_job(client):
    prog = [{'kind': 'pen', 'tool': 'T0'}, {'kind': 'pause', 'note': 'tape'}, {'kind': 'pen', 'tool': 'T0'}]
    st = client.patch('/api/job', json={'program': prog}).json()
    assert [p['kind'] for p in st['job']['program']] == ['pen', 'pause', 'pen']
    assert client.patch('/api/job', json={'program': [{'kind': 'nope'}]}).status_code == 400


def test_jog_is_absolute_and_stays_inside(client, monkeypatch):
    sent = []

    class R:
        status_code = 200

        def __init__(self, d=None):
            self.d = d

        def raise_for_status(self):
            pass

        def json(self):
            return self.d
    st = {'toolhead': {'homed_axes': 'xyz', 'axis_minimum': [0, 0, -3, 0], 'axis_maximum': [180, 177, 10, 0]},
          'gcode_move': {'gcode_position': [1.0, 20.0, 5.0, 0], 'homing_origin': [0, 0, 0, 0]}}
    monkeypatch.setattr(server.requests, 'get', lambda *a, **k: R({'result': {'status': st}}))
    monkeypatch.setattr(server.requests, 'post', lambda u, json=None, **k: sent.append(json['script']) or R({}))
    assert client.post('/api/printer/jog', json={'axis': 'x', 'd': -5}).json() == {'at': 0}
    assert sent == ['G90\nG1 X0.000 F6000'] and 'G91' not in sent[0]
    st['toolhead']['homed_axes'] = 'z'
    assert client.post('/api/printer/jog', json={'axis': 'Y', 'd': 1}).status_code == 409


def test_live_settings_are_kept_and_checked(client):
    assert client.put('/api/settings', json={'live': {'spacing': 6}}).json()['live'] == {'spacing': 6.0}
    assert client.get('/api/settings').json()['live_defaults']['spacing'] == 10.0
    assert client.put('/api/settings', json={'live': {'nope': 1}}).status_code == 400
    assert client.put('/api/settings', json={'live': {'spacing': None}}).json()['live'] == {}
    assert client.put('/api/settings', json={'live': {'verify_unknown': True}}).json()['live'] == {'verify_unknown': True}
    assert client.put('/api/settings', json={'live': {'verify_unknown': 1}}).status_code == 400


def test_every_live_setting_is_listed_and_can_be_set(client):
    '''2026-12-10 (user): all of a plot's settings in the UI (purge, ...): each with its help from live.Settings.'''
    from dataclasses import fields
    from plot.live import Settings
    doc = client.get('/api/settings').json()['live_doc']
    assert [d['key'] for d in doc] == [f.name for f in fields(Settings)]
    by = {d['key']: d for d in doc}
    assert 'purge_gap' in by['purge_lines']['help'] and by['prime']['type'] == 'bool' and by['park_end']['type'] == 'xy'
    assert 'loops of purge_r' in by['purge_eights']['help']           # a sentence over three fields: theirs all
    ok = {'xy_squares': '1', 'park_end': [5, 7.5], 'xy_radius_min': -0.2, 'vacuum': False, 'purge_lines': 4}
    live = client.put('/api/settings', json={'live': ok}).json()['live']
    assert live == {**ok, 'park_end': [5.0, 7.5]}
    for bad in ({'xy_squares': 'a'}, {'park_end': [1]}, {'xy_radius_min': 'x'}, {'purge_gap': -1}, {'prime': 'yes'}):
        assert client.put('/api/settings', json={'live': bad}).status_code == 400, bad
    assert client.post('/api/printer/live', json={'settings': {'nope': 1}}).status_code == 400


def test_live_presets(client):
    presets = client.get('/api/settings/live-presets').json()
    assert {'paper', 'clad', 'clad-force'} <= set(presets)
    r = client.post('/api/settings/live-preset', json={'name': 'clad'}).json()
    assert r['live']['mesh_fill'] is True and r['live']['hop'] == 1.2 and r['live']['squish'] == 0.12
    assert r['live_mode'] == 'clad' and r['live_changed']['mesh_fill'] is True
    # paper: side touches on the strip (12-08: the defaults' drops can't read a Stabilo or a Posca)
    r = client.post('/api/settings/live-preset', json={'name': 'paper'}).json()
    assert r['live'] == {'xy_side': True} and r['live_mode'] == 'paper' and r['live_changed'] == {'xy_side': True}
    r = client.post('/api/settings/live-preset', json={'name': 'clad-force'}).json()
    assert r['live']['mesh_force_g'] == 10.0 and r['live']['pen_ride_g'] == 10.0 and 'squish' not in r['live']
    assert client.post('/api/settings/live-preset', json={'name': 'nope'}).status_code == 400


def test_live_mode_says_which_preset_the_settings_are(client):
    # 2026-12-08: clad's settings and a hand-set pen ride stayed on for a card; nothing showed it
    client.post('/api/settings/live-preset', json={'name': 'clad'})
    got = client.get('/api/settings').json()
    assert got['live_mode'] == 'clad'
    r = client.put('/api/settings', json={'live': {'pen_ride_g': 10}}).json()
    assert r['live_mode'] is None and r['live_changed']['pen_ride_g'] == 10.0     # set by hand: no preset's
    assert client.get('/api/settings').json()['live_mode'] is None
    client.put('/api/settings', json={'live': {'pen_ride_g': None}})
    assert client.get('/api/settings').json()['live_mode'] == 'clad'
    client.put('/api/settings', json={'live': {k: None for k in client.get('/api/settings').json()['live']}})
    got = client.get('/api/settings').json()
    assert got['live_mode'] is None and got['live_changed'] == {}           # the bare defaults: no preset now


def test_every_preset_is_live_settings_and_none_equal():
    import tomllib
    from dataclasses import asdict
    from pathlib import Path
    from plot import live as lv
    presets = tomllib.loads((Path(lv.__file__).parent / 'profiles' / 'live.toml').read_text())
    known = asdict(lv.Settings())
    made = {}
    for name, p in presets.items():
        assert set(p) <= set(known), name
        made[name] = asdict(lv.Settings(**p))
    assert len({str(sorted(v.items())) for v in made.values()}) == len(made)   # each one its own mode


def test_a_moved_pen_is_found_where_it_is():
    from plot.job import PlanPen
    from plot.profile import load_machine, load_pens, load_tools, matching, with_tags
    machine, pens = load_machine('limn-loadcell'), load_pens()
    pen = {'pen': 'mic-005', 'color': '#1b1b1b', 'name': 'Black'}
    tags = {'41': {**pen, 'stale': True, 'here': False}, '43': {**pen, 'here': True}}
    tools = with_tags(load_tools('tools-loadcell'), pens, tags, machine.holders)
    assert matching(PlanPen(pen='mic-005', color='#1b1b1b'), tools, machine.holders) == 'T2'
    tags = {'41': {**pen, 'here': False}, '43': {**pen, 'stale': True, 'here': True}}
    tools = with_tags(load_tools('tools-loadcell'), pens, tags, machine.holders)
    assert matching(PlanPen(pen='mic-005', color='#1b1b1b'), tools, machine.holders) == 'T2'


def test_a_tag_pumping_beats_the_library():
    # 2026-11-20: tag format 4 carries a valve pen's own pumping; 0 / missing: the library's (pens.toml pc-1mr)
    from plot.profile import load_machine, load_pens, load_tools, with_tags
    m, pens = load_machine('limn-loadcell'), load_pens()
    base = {'pen': 'pc-1mr', 'color': '#1f8a8a', 'name': 'Posca teal'}
    lib = with_tags(load_tools('tools-loadcell'), pens, {'45': base}, m.holders)['T4']
    own = with_tags(load_tools('tools-loadcell'), pens, {'45': {**base, 'pump': 0.6, 'pumps': 3, 'pump_every': None}},
                    m.holders)['T4']
    assert (lib.pump, lib.pumps, lib.pump_every) == (0.9, 5, 400)
    assert (own.pump, own.pumps, own.pump_every) == (0.6, 3, 400)


def test_tags_off_and_a_pen_taken_out(tmp_path):
    '''2026-12-09: RFID optional. Tags off (printer.limn.tags_on False): the pens are the rack's alone; a pen
    taken out of its holder (not in a run) clears what was said of it.'''
    ws = server.Workspace(tmp_path / 'ws')
    tag = {'pen': 'knife-60', 'color': '#ff0000', 'name': 'Sir Cuts-a-Lot'}
    ws.rack.put(41, 'mic-01', '#1b1b1b', 'black')
    ws.see_holders({'41': tag, '43': tag}, [41, 43], 0, True)
    assert ws.tags['43']['pen'] == 'knife-60' and ws.tags['41']['pen'] == 'mic-01'
    assert ws.see_holders({'41': tag, '43': tag}, [41, 43], 0, False)          # switched: the plan may change
    assert set(ws.tags) == {'41'} and ws.tags['41']['declared'] and ws.tags['41']['here']
    assert ws.see_holders({}, [43], 0, False) and '41' not in ws.rack.pens       # 41's pen out: said no more
    ws.rack.put(42, 'mic-01', '#c8102e', 'red')                                  # said before it goes in: kept
    ws.see_holders({}, [43], 0, False)
    assert '42' in ws.rack.pens and not ws.tags['42']['here']
