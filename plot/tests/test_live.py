# plot.live against plot.livesim: synthetic papers, real failure cases
import math

import pytest

from plot.live import Live, Mesh, Model, PlotError, Settings, big_a, scout_points
from plot.livesim import Sim, grid_mesh


def plane(x, y):
    return -1.5 + 0.2 * (x - 46) / 90 + 0.05 * (y - 95) / 120     # the head's X tilt + a little Y


def bowl(x, y):
    # second differences ~0.1 over 17 mm (the 11-16 pointer mesh): f'' ~3.5e-4/mm
    return plane(x, y) + 1.7e-4 * ((x - 46) ** 2 + (y - 95) ** 2)


def bump(at, amp=0.15, sigma=12.0, base=bowl):
    return lambda x, y: base(x, y) + amp * math.exp(-0.5 * (math.dist((x, y), at) / sigma) ** 2)


def run(surface, mesh_of=None, s=None, strokes=None, **kw):
    s = s or Settings()
    sim = Sim(surface, grid_mesh(mesh_of or surface), s, **kw)
    live = Live(sim, s)
    live.run(strokes or big_a())
    return sim, live


def test_mesh_bilinear():
    m = Mesh([[0, 1], [2, 3]], (0, 0), (10, 10))
    assert m.z(0, 0) == 0 and m.z(10, 10) == 3
    assert m.z(5, 5) == pytest.approx(1.5)
    assert m.z(-5, 20) == 2         # clamped to the edge, as Klipper


def test_scout_points_end_to_start():
    pts = scout_points([(0, 0), (40, 0)], Model(), 10)
    assert pts[-1] == (0, 0) and pts[0][0] == pytest.approx(40)
    assert all(math.dist(a, b) == pytest.approx(10) for a, b in zip(pts, pts[1:]))


def test_scout_skips_known_ground():
    m = Model()
    for x in range(0, 41, 10):
        m.add(x, 0, 0.0)
    assert scout_points([(0, 0), (40, 0)], m, 10) == [(0, 0)]


def test_plane_exact_mesh():
    sim, live = run(plane)
    assert sim.press_error() < 0.005
    assert not sim.drags
    assert live.touches < 30


def test_bowl_coarse_mesh():
    # 4x6 mesh, bilinear: ~0.03 off between its points; the touches take it out
    sim, live = run(bowl)
    assert sim.press_error() < 0.02


def test_paper_moved_after_mesh():
    for shift in (0.25, -0.25):
        sim, _ = run(lambda x, y: bowl(x, y) + shift, mesh_of=bowl)
        assert sim.press_error() < 0.02, shift
        assert not sim.drags


def test_bump_under_a_leg():
    sim, _ = run(bump((31, 90)), mesh_of=bowl)
    assert sim.press_error() < 0.04


def test_noise_and_first_touch_bias():
    one, _ = run(bowl, noise=0.007, first_bias=0.07)
    two, _ = run(bowl, s=Settings(samples=2), noise=0.007, first_bias=0.07)
    # one touch a point (the default): the anchor's bias stays local
    assert one.press_error() > 0.06         # the first touch's bias goes straight into the press
    assert two.press_error() < 0.04


def test_false_air_touches_are_retouched():
    sim, live = run(bowl, noise=0.005, false_every=7)
    assert sim.press_error() < Settings().reject


def test_missed_trigger_stops_with_the_pen_up():
    sim = Sim(lambda x, y: -3.5, grid_mesh(lambda x, y: -2.8))
    with pytest.raises(PlotError, match='No trigger'):
        Live(sim, Settings()).run(big_a())
    assert sim.g[2] == Settings().safe_z
    assert not sim.drawn


def test_surface_far_up_stops_before_drawing():
    # paper 1.6 over the mesh: the anchor touch starts in it, PROBE refuses
    sim = Sim(lambda x, y: bowl(x, y) + 1.6, grid_mesh(bowl))
    with pytest.raises(PlotError, match='prior to movement'):
        Live(sim, Settings()).run(big_a())
    assert not sim.drawn


def test_another_pen_length_is_anchored():
    for d in (0.9, -0.8):       # a pen shorter / longer than the mesh's
        sim, _ = run(lambda x, y, d=d: bowl(x, y) + d, mesh_of=bowl)
        assert sim.press_error() < 0.02, d


def test_never_deeper_than_the_clamp():
    # the paper sinks 0.6 after the anchor: draws 0.3 under the anchor at most (the pen floats, no crash)
    s, box = Settings(), {}
    sim = Sim(lambda x, y: bowl(x, y) - (0.6 if box['sim'].probes > 1 else 0), grid_mesh(bowl), s)
    box['sim'] = sim
    live = Live(sim, s)
    live.run(big_a())
    assert sim.lowest >= live.anchor - s.clamp - s.press - 1e-3     # G-code has 3 decimals


def test_higher_paper_is_followed():
    sim, _ = run(lambda x, y: bowl(x, y) + 0.35, mesh_of=bowl)
    assert sim.press_error() < 0.02


@pytest.mark.parametrize('spacing', [5, 10, 20, 30])
def test_spacing_vs_a_bump(spacing, capsys):
    # the theory case: how much a 12 mm bump not in the mesh costs per touch spacing
    sim, live = run(bump((31, 90)), mesh_of=bowl, s=Settings(spacing=spacing))
    with capsys.disabled():
        print(f'\nspacing {spacing:>2}: {live.touches:>3} touches, press error {sim.press_error():.3f}')
