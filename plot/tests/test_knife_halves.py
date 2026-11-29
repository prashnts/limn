import numpy as np
import pytest
from shapely.geometry import Point, Polygon, box

from plot import knife


def ring(g):
    p = np.asarray(g.exterior.coords)
    return np.column_stack([p, np.zeros(len(p))])


def headings(c):
    d = np.diff(c[:, :2], axis=0)
    d = d[np.hypot(*d.T) > 1e-9]
    return np.degrees(np.arctan2(d[:, 1], d[:, 0]))


SHAPES = {
    'rounded rect': box(-2.5, -1, 2.5, 1).buffer(1.5, quad_segs=6),
    'rounded rect, turned': box(-1, -2.5, 1, 2.5).buffer(1.5, quad_segs=6),
    'circle': Point(0, 0).buffer(6, quad_segs=16),
    'triangle': Polygon([(0, 0), (12, 0), (6, 10)]).buffer(1.5, quad_segs=6),
    'rect, sharp': box(0, 0, 8, 5),
}


@pytest.mark.parametrize('name', SHAPES)
@pytest.mark.parametrize('flip', [False, True])
def test_two_chains_never_go_plus_x_and_stay_on_the_outline(name, flip):
    g = SHAPES[name]
    pts = ring(g)[::-1] if flip else ring(g)
    out = knife.halves(pts, (0.0,), 45.0, 1.5, 0.3)
    assert out is not None and len(out) == 2
    covered = 0.0
    for c, ramp in out:
        h = headings(c)
        assert np.min(np.abs((h + 180) % 360 - 180)) > 45          # never within the cone of +X
        assert max(g.exterior.distance(Point(p[:2])) for p in c) < 1e-6    # on the outline: no lead off it
        assert 0 <= ramp <= 1.5
        covered += np.hypot(*np.diff(c[:, :2], axis=0).T).sum() - ramp
    assert covered >= g.exterior.length - 1e-6                     # together all the way round
    # both start at the far (+X) end, both end at the near one
    xs = [c[0, 0] for c, _ in out] + [c[-1, 0] for c, _ in out]
    minx, _, maxx, _ = g.bounds
    assert min(xs[:2]) > maxx - 2.0 and max(xs[2:]) < minx + 2.0


def test_concave_falls_back():
    c = box(0, 0, 10, 10).difference(box(3, 3, 12, 7))
    assert knife.halves(ring(c), (0.0,), 45.0, 1.5, 0.3) is None


def test_runs_use_halves_for_a_convex_cut():
    from plot.tools import Knife
    t = Knife(id='T3', d=0.5, cut='force', dig_g=65, band=(26, 91), dig_max=1.5)
    cuts = knife.runs([ring(SHAPES['rounded rect'])], t)
    assert len(cuts) == 2 and all(r > 0 for _, r in cuts)
