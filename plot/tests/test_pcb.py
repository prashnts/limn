# PCB mode (Obj.pcb, slicer.slice_pcb): copper filled with nothing left bare, shorts told; the clad outline
import shapely
from fastapi.testclient import TestClient
from shapely.geometry import LineString, Point, box

from plot import server
from plot.geometry import resist
from plot.job import Obj, Pcb
from plot.slicer import slice_object
from plot.tools import Pen

BOARD = '''<svg xmlns="http://www.w3.org/2000/svg" width="30mm" height="12mm" viewBox="0 0 30 12">
<rect x="2" y="2" width="0.6" height="1.6" fill="#000000"/>
<rect x="4" y="2" width="1.2" height="3" fill="#000000"/>
<path d="M5 5 H20" stroke="#000000" stroke-width="0.8" fill="none"/>
<path d="M5 8 H20" stroke="#000000" stroke-width="1.2" fill="none"/>
<path d="M5 10 H20" stroke="#000000" stroke-width="0.3" fill="none"/>
<circle cx="24" cy="6" r="1" fill="#000000"/><circle cx="24" cy="6" r="0.4" fill="#ffffff"/>
</svg>'''


def ink(paths, w):
    return shapely.union_all([LineString(p[:, :2]).buffer(w / 2) if len(p) > 1 else Point(p[0][:2]).buffer(w / 2)
                              for p in paths])


def test_resist_leaves_nothing_bare():
    w = 0.5
    for area in (box(0, 0, 0.8, 15), box(0, 0, 1.2, 15), box(0, 0, 0.6, 1.6), box(0, 0, 5, 3),
                 Point(0, 0).buffer(1).difference(Point(0, 0).buffer(0.4))):
        paths = resist(area, w, w * 0.85)
        bare = area.difference(ink(paths, w))
        assert bare.area < 0.02 * 4, (area.bounds, bare.area)       # its four corners at most
        assert ink(paths, w).difference(area).area < 0.6 * area.length * w / 2 + 1e-6


def test_slice_pcb(tmp_path):
    (tmp_path / 'b.svg').write_text(BOARD)
    tools = {'T0': Pen(id='T0', width=0.5, color='#000000')}
    obj = Obj(id='b', svg='b.svg', groups={'fill #000000': {'tool': 'T0'}, 'stroke #000000': {'tool': 'T0'},
                                           'fill #ffffff': {'mask': True}}, pcb=Pcb())
    s = slice_object(obj, tools, tmp_path)
    paths = s.paths['T0']
    got = ink(paths, 0.5)
    # Every feature inked, the 0.3 trace too (on its centre line), the hole left bare
    for x, y in ((2.3, 12 - 2.8), (4.6, 12 - 3.5), (12, 12 - 5), (12, 12 - 8), (12, 12 - 10), (24.8, 12 - 6)):
        assert got.contains(Point(x, y)), (x, y)
    assert not got.contains(Point(24, 6))
    assert any('thinner than' in p for p in s.problems)
    two = slice_object(obj.model_copy(update={'pcb': Pcb(coats=2)}), tools, tmp_path)
    assert len(two.paths['T0']) == 2 * len(paths)


def test_short_told(tmp_path):
    (tmp_path / 's.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg" width="20mm" height="5mm" viewBox="0 0 20 5">'
                                    '<path d="M1 1 H19 M1 1.6 H19" stroke="#000000" stroke-width="0.3" fill="none"/></svg>')
    tools = {'T0': Pen(id='T0', width=0.5, color='#000000')}
    s = slice_object(Obj(id='s', svg='s.svg', groups={'stroke #000000': {'tool': 'T0'}}, pcb=Pcb()), tools, tmp_path)
    assert any('short' in p for p in s.problems)


def test_clad(tmp_path):
    c = TestClient(server.create_app(tmp_path / 'ws'))
    r = c.post('/api/objects', files={'file': ('b.svg', BOARD.encode(), 'image/svg+xml')})
    assert r.status_code == 200, r.text
    assert c.patch('/api/objects/b', json={'pcb': {'coats': 2}}).status_code == 200
    assert c.post('/api/objects/b/clad', json={'w': 5, 'h': 5}).status_code == 400        # smaller than the board
    r = c.post('/api/objects/b/clad', json={'w': 40, 'h': 20})
    assert r.status_code == 200, r.text
    objs = {o['id']: o for o in r.json()['state']['job']['objects']}
    assert objs['b']['group'] and objs['b']['group'] == objs['b-clad']['group']
    assert objs['b']['pcb']['coats'] == 2
    r = c.post('/api/objects/b/clad', json={'w': 42, 'h': 20})          # again: the same outline, resized
    assert [o['id'] for o in r.json()['state']['job']['objects']].count('b-clad') == 1
