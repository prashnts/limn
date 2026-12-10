# PCB mode (Obj.pcb, slicer.slice_pcb): copper filled with nothing left bare, shorts told; the clad outline
import numpy as np
import pytest
import shapely
from fastapi.testclient import TestClient
from shapely.geometry import LineString, Point, box

from plot import server
from plot.emit import pcb_tools, plot
from plot.geometry import resist, split_corners
from plot.job import Group, Job, Obj, Pcb, Placement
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
    rings = slice_object(obj.model_copy(update={'pcb': Pcb(fill='concentric', coats=1)}), tools, tmp_path).paths['T0']
    two = slice_object(obj.model_copy(update={'pcb': Pcb(fill='concentric', coats=2)}), tools, tmp_path)
    assert len(two.paths['T0']) == 2 * len(rings)


def test_scan_passes(tmp_path):
    '''scan: the fill straight lines (two points each), the edges after them never turning more than
    the corner limit, nothing bare; as presses of the pen when the job has them (emit.pcb_tools).'''
    (tmp_path / 'b.svg').write_text(BOARD)
    groups = {'fill #000000': {'tool': 'T0'}, 'stroke #000000': {'tool': 'T0'}, 'fill #ffffff': {'mask': True}}
    obj = Obj(id='b', svg='b.svg', groups=groups, pcb=Pcb(fill='scan', press=0.07, coats=1))
    job = Job(objects=[obj])
    tools = pcb_tools({'T0': Pen(id='T0', width=0.5, color='#000000', press=0.1)}, job)
    assert tools['T0@pcb'].press == 0.07 and tools['T0@pcb-edge'].press == pytest.approx(0.09 - 0.015)    # lifted
    assert tools['T0@pcb'].rank < tools['T0@pcb-edge'].rank and not tools['T0@pcb-edge'].joins
    s = slice_object(obj, tools, tmp_path)
    fill, edge = s.paths['T0@pcb'], s.paths['T0@pcb-edge']
    assert fill and edge and 'T0' not in s.paths
    assert all(len(p) == 2 for p in fill)
    for p in edge:
        v = np.diff(p[:, :2], axis=0)
        if len(v) > 1:
            turn = np.degrees(np.abs(np.arctan2(v[:-1, 0] * v[1:, 1] - v[:-1, 1] * v[1:, 0], (v[:-1] * v[1:]).sum(1))))
            assert turn.max() <= 60 + 1e-6
    got = ink(fill + edge, 0.5)
    for x, y in ((2.3, 12 - 2.8), (4.6, 12 - 3.5), (12, 12 - 5), (12, 12 - 8), (12, 12 - 10), (24.8, 12 - 6)):
        assert got.contains(Point(x, y)), (x, y)
    assert not got.contains(Point(24, 6))
    two = obj.model_copy(update={'pcb': Pcb(fill='scan', coats=2, dry=90)})   # dry given: the default is 0
    t2 = pcb_tools({'T0': Pen(id='T0', width=0.5, color='#000000', press=0.1)}, Job(objects=[two]))
    assert t2['T0@pcb'].rank < t2['T0@pcb2'].rank < t2['T0@pcb-edge'].rank
    assert (t2['T0@pcb'].dry, t2['T0@pcb2'].dry, t2['T0@pcb-edge'].dry) == (0, 90, 90)
    assert (t2['T0@pcb'].press, t2['T0@pcb2'].press, t2['T0@pcb-edge'].press) == (0.07, 0.055, pytest.approx(0.06))
    s2 = slice_object(two, t2, tmp_path)
    assert len(s2.paths['T0@pcb']) == len(fill) and len(s2.paths['T0@pcb-edge']) == len(edge)
    a, b = s2.paths['T0@pcb'][0], s2.paths['T0@pcb2'][0]     # the second coat crosses the first
    da, db = a[-1, :2] - a[0, :2], b[-1, :2] - b[0, :2]
    assert abs(da @ db) < 1e-6 * np.hypot(*da) * np.hypot(*db)
    assert s2.keep == {'T0@pcb', 'T0@pcb2'}
    assert len(slice_object(two, tools, tmp_path).paths['T0@pcb']) > len(fill)  # no T0@pcb2: with the first


def test_scan_interlace():
    '''interlace 2: every other line over the whole area, then the rest; together the same lines.'''
    from plot.geometry import scan
    area = shapely.union_all([box(0, 0, 10, 3), box(0, 5, 10, 8)])
    one, two = scan(area, 0.37, 0.22, 0.0), scan(area, 0.37, 0.22, 0.0, interlace=2)
    key = lambda p: (round(float(p[0][1]), 3), round(float(min(p[0][0], p[-1][0])), 3))
    assert sorted(map(key, one)) == sorted(map(key, two))
    ys = [round(float(p[0][1]), 3) for p in two]
    half = len(two) // 2
    assert set(ys[:half]).isdisjoint(ys[half:])     # no line next to one of its own set
    assert all(abs(a - b) > 0.3 for a, b in zip(ys[:half], ys[1:half]) if abs(a - b) < 2)


def test_split_corners():
    sq = np.array([(0, 0), (10, 0), (10, 10), (0, 10), (0, 0)], float)
    parts = split_corners(sq)
    assert len(parts) == 4 and all(len(p) == 2 for p in parts)
    assert sum(np.hypot(*np.diff(p, axis=0).T).sum() for p in parts) == pytest.approx(40)
    arc = np.array([(np.cos(t), np.sin(t)) for t in np.linspace(0, np.pi, 30)]) * 5
    assert len(split_corners(arc)) == 1
    assert len(split_corners(np.array([(0, 0), (130, 0)]), cap=60)) == 3


def test_scan_emits_fill_then_edges(write_svg, job_of):
    '''Live steps: the fill's press and feed, then the edges' (no tool change), the edges' pieces not
    joined back at their corners; the purge box goes with each pen's step.'''
    p = write_svg('<rect x="2" y="2" width="8" height="5" fill="#000000"/>', 20, 20)
    job = job_of(p, groups={'fill #000000': Group(tool='T1')}, pcb=Pcb(press=0.07, feed=800, edge_feed=600, coats=1))
    job.purge = (70, 60, 80, 70)
    r, _ = plot(job)
    st = [s for s in r.steps if s['paths']]
    assert [s['tool'] for s in st] == ['T1@pcb', 'T1@pcb-edge']
    assert (st[0]['press'], st[0]['feed'], st[1]['press'], st[1]['feed']) == (0.07, 800, pytest.approx(0.075), 600)
    assert len(st[1]['paths']) >= 4 and r.stats['tool_changes'] <= 1
    assert st[0]['purge'] == [70, 60, 80, 70]


def test_two_copies_coat_by_coat(write_svg, job_of):
    '''Two copies, two coats: both copies' first coat, then both second coats, then the edges; the
    passes carry the ink settings (dwell, redab, slow, dry) and the fill its interlaced order.'''
    p = write_svg('<rect x="2" y="2" width="8" height="5" fill="#000000"/>', 20, 20)
    job = job_of(p, groups={'fill #000000': Group(tool='T1')}, pcb=Pcb(coats=2, dry=90))
    job.objects.append(job.objects[0].model_copy(update={'id': 'd2', 'placement': Placement(x=40, y=40)}))
    r, sliced = plot(job)
    st = [s for s in r.steps if s['paths']]
    assert [s['tool'] for s in st] == ['T1@pcb', 'T1@pcb2', 'T1@pcb-edge']
    for s in st[:2]:
        xs = [q[0] for p in s['paths'] for q in p]
        assert min(xs) < 25 < max(xs)       # both copies in each coat
    assert [s['dry'] for s in st] == [0, 90, 90] and all(s['dwell'] == 0.3 and s['redab'] == 80 for s in st)
    assert (st[0]['slow_after'], st[0]['slow']) == (30, 0.75)
    ys = [round(p[0][1], 2) for p in st[0]['paths']]
    assert len(ys) > 4 and all(abs(a - b) > 0.3 for a, b in zip(ys, ys[1:]) if abs(a - b) < 1)   # never a neighbour next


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


def test_clad_on_the_bed_fits_the_board(tmp_path):
    '''A clad already on the bed: its size and low corner; the outline goes there undrawn and the board
    is centred in it less the tape, turned when that leaves more room; a purge box for the job.'''
    c = TestClient(server.create_app(tmp_path / 'ws'))
    assert c.post('/api/objects', files={'file': ('b.svg', BOARD.encode(), 'image/svg+xml')}).status_code == 200
    assert c.patch('/api/objects/b', json={'pcb': {'tape': [0, 0, 8, 8]}}).status_code == 200
    r = c.post('/api/objects/b/clad', json={'w': 20, 'h': 50, 'x': 30, 'y': 40})     # 20 wide: the board turns
    assert r.status_code == 200, r.text
    assert r.json()['room'] > 0
    objs = {o['id']: o for o in r.json()['state']['job']['objects']}
    assert objs['b-clad']['groups']['stroke #3a4fb8']['tool'] is None
    assert objs['b']['placement']['rotate'] % 180 == 90
    assert c.patch('/api/objects/b', json={'pcb': {'tape': [0, 0, 20, 20]}}).status_code == 200
    assert c.post('/api/objects/b/fit').status_code == 409          # 10 mm left for a 30 mm board
    assert c.patch('/api/job', json={'purge': [70, 60, 82, 66]}).json()['job']['purge'] == [70, 60, 82, 66]
    assert c.patch('/api/job', json={'purge': [70, 60, 70.5, 66]}).status_code == 400
    assert c.patch('/api/job', json={'purge': None}).json()['job']['purge'] is None


def test_fit_two_copies(tmp_path):
    '''copies 2: the board and b-2 in a row in the clad less the tape, the gaps all the same; back to
    one, the copy goes.'''
    c = TestClient(server.create_app(tmp_path / 'ws'))
    assert c.post('/api/objects', files={'file': ('b.svg', BOARD.encode(), 'image/svg+xml')}).status_code == 200
    assert c.post('/api/objects/b/clad', json={'w': 70, 'h': 100, 'x': 0, 'y': 33}).status_code == 200
    r = c.post('/api/objects/b/fit', json={'copies': 2})
    assert r.status_code == 200, r.text
    objs = {o['id']: o for o in r.json()['state']['job']['objects']}
    assert {'b', 'b-2', 'b-clad'} <= set(objs) and objs['b-2']['group'] == objs['b']['group']
    a, b = objs['b']['placement'], objs['b-2']['placement']
    assert a['rotate'] == b['rotate'] and (a['x'], a['y']) != (b['x'], b['y'])
    assert r.json()['room'] > 0
    assert c.post('/api/objects/b/fit', json={'copies': 9}).status_code == 400
    assert c.patch('/api/objects/b', json={'pcb': {'tape': [10, 10, 20, 20]}}).status_code == 200
    assert c.post('/api/objects/b/fit', json={'copies': 8}).status_code == 409    # ink 23 x 8: 8 need 64 mm, 50 x 60 left
    one = c.post('/api/objects/b/fit').json()['state']['job']['objects']
    assert 'b-2' not in {o['id'] for o in one}
