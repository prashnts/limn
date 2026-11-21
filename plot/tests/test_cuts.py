# Cutting outlines into pieces (plot/cuts.py), and painting the pieces
import numpy as np
import pytest

from plot import cuts

SQUARE = np.array([[0, 0], [10, 0], [10, 10], [0, 10]], float)      # 40 round
LINE = np.array([[0, 0], [10, 0], [20, 0]], float)


def test_an_open_path_in_pieces():
    got = cuts.pieces(LINE, False, [0.25, 0.75])
    assert [t for t, _ in got] == [0, 0.25, 0.75]
    assert got[0][1].tolist() == [[0, 0], [5, 0]]
    assert got[1][1].tolist() == [[5, 0], [10, 0], [15, 0]]
    assert got[2][1].tolist() == [[15, 0], [20, 0]]
    assert len(cuts.pieces(LINE, False, [])) == 1 and len(cuts.pieces(LINE, False, [0])) == 1


def test_a_closed_path_needs_two_cuts():
    one = cuts.pieces(SQUARE, True, [0.125])                  # opened at (5, 0), round to it
    assert len(one) == 1 and one[0][1][0].tolist() == [5, 0] and one[0][1][-1].tolist() == [5, 0]
    two = cuts.pieces(SQUARE, True, [0.125, 0.625])            # (5, 0) and (5, 10)
    assert [t for t, _ in two] == [0.125, 0.625]
    assert two[0][1].tolist() == [[5, 0], [10, 0], [10, 10], [5, 10]]
    assert two[1][1].tolist() == [[5, 10], [0, 10], [0, 0], [5, 0]]       # round past the start


def test_where_a_click_falls():
    k, t, d = cuts.nearest([LINE, SQUARE + 30], [False, True], (12, 1))
    assert (k, d) == (0, 1) and t == pytest.approx(0.6)
    k, t, d = cuts.nearest([LINE, SQUARE + 30], [False, True], (30, 35))
    assert k == 1 and t == pytest.approx(0.875) and d == 0
    assert cuts.point(SQUARE, True, 0.875).tolist() == [0, 5]
    assert cuts.key(1, 0.875) == '1@0.8750'


# The Cut page: shapes cut whatever inks them, the outermost, a contour round the ink
from fastapi.testclient import TestClient  # noqa: E402

from plot import server  # noqa: E402

CARD = '''<svg xmlns="http://www.w3.org/2000/svg" width="60mm" height="40mm" viewBox="0 0 60 40">
<rect x="2" y="2" width="56" height="36" fill="#ffd400" stroke="#000000" stroke-width="0.5"/>
<circle cx="15" cy="20" r="5" fill="#e2001a"/>
<path d="M30 10 H50" stroke="#0000ff" stroke-width="0.5" fill="none"/>
</svg>'''


@pytest.fixture
def client(tmp_path):
    app = server.create_app(tmp_path / 'ws')
    app.state.ws.tags = {'44': {'pen': 'knife-60', 'name': 'Sir Cuts-a-Lot', 'color': '#ff0000', 'dx': 0, 'dy': 0, 'dz': 0}}
    c = TestClient(app)
    r = c.post('/api/objects', files={'file': ('card.svg', CARD.encode(), 'image/svg+xml')})
    assert r.status_code == 200, r.text
    return c


def knife(client):
    tools = client.get('/api/state').json()['tools']
    return next(t for t, v in tools.items() if v.get('kind') == 'knife' and '@' not in t)


def test_outermost_and_toggle(client):
    k = knife(client)
    r = client.post('/api/objects/card/cut', json={'which': 'outermost', 'to': f'{k}@25g'})
    assert r.status_code == 200, r.text
    assert r.json()['cut'] == [0]                       # the card's rect, not the dot in it
    o = r.json()['state']['job']['objects'][0]
    assert o['shapes']['0']['cut'] == f'{k}@25g'
    s = client.post('/api/slice').json()
    assert f'{k}@25g' in s['stats']['tools'] and s['stats']['tools'][f'{k}@25g']['draw_mm'] > 180    # 2 x (56 + 36)
    assert any(t != f'{k}@25g' for t in s['stats']['tools'])     # still inked
    r = client.post('/api/objects/card/cut', json={'index': 0, 'to': f'{k}@25g'})        # again: uncut
    assert '0' not in r.json()['state']['job']['objects'][0]['shapes']
    assert client.post('/api/objects/card/cut', json={'index': 0, 'to': 'T0'}).status_code == 400   # a pen


def test_contour(client):
    k = knife(client)
    r = client.post('/api/objects/card/contour', json={'margin': 2, 'to': f'{k}@25g'})
    assert r.status_code == 200, r.text
    st = r.json()['state']
    objs = {o['id']: o for o in st['job']['objects']}
    assert objs['card-cut']['group'] == objs['card']['group'] and objs['card-cut']['placement'] == objs['card']['placement']
    s = client.post('/api/slice').json()
    mm = s['stats']['tools'][f'{k}@25g']['draw_mm']
    assert 2 * (60 + 40) < mm < 2 * (60 + 40) + 2 * np.pi * 2 + 1      # the rect's 0.25 stroke + 2 mm, round corners
    assert client.post('/api/objects/card/contour', json={'margin': 1, 'to': f'{k}@25g'}).status_code == 200
    assert [o['id'] for o in client.get('/api/state').json()['job']['objects']].count('card-cut') == 1
