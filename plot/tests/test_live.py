# plot.live against plot.livesim: synthetic papers, real failure cases
import math

import pytest

from plot.live import Live, Mesh, Model, PlotError, Settings, Stopped, big_a, place, scout_points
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


def test_surface_far_up_is_touched_from_higher():
    # paper 2.5 over the mesh: the first touch starts in it, PROBE refuses, it goes up and tries again
    sim, live = run(lambda x, y: bowl(x, y) + 2.5, mesh_of=bowl)
    assert sim.press_error() < 0.02


def test_surface_out_of_reach_stops_before_drawing():
    sim = Sim(lambda x, y: bowl(x, y) + 5, grid_mesh(bowl))
    with pytest.raises(PlotError, match='prior to movement'):
        Live(sim, Settings()).run(big_a())
    assert not sim.drawn


def test_another_pen_length_is_anchored():
    for d in (0.9, -0.8):       # a pen shorter / longer than the mesh's
        sim, _ = run(lambda x, y, d=d: bowl(x, y) + d, mesh_of=bowl)
        assert sim.press_error() < 0.02, d


def test_never_deeper_than_the_touches():
    # a steep dip between touches: the model may undershoot, the pen never goes under the lowest
    # touch around it less the clamp
    s = Settings()
    dip = bump((46, 95), amp=-0.8, sigma=4)
    sim, live = run(dip, mesh_of=bowl, s=s)
    lowest = min(p[2] for p in live.model.pts) + live.length
    assert sim.lowest >= lowest - s.clamp - s.press - 1e-3     # G-code has 3 decimals


def test_higher_paper_is_followed():
    sim, _ = run(lambda x, y: bowl(x, y) + 0.35, mesh_of=bowl)
    assert sim.press_error() < 0.02


@pytest.mark.parametrize('spacing', [5, 10, 20, 30])
def test_spacing_vs_a_bump(spacing, capsys):
    # the theory case: how much a 12 mm bump not in the mesh costs per touch spacing
    sim, live = run(bump((31, 90)), mesh_of=bowl, s=Settings(spacing=spacing))
    with capsys.disabled():
        print(f'\nspacing {spacing:>2}: {live.touches:>3} touches, press error {sim.press_error():.3f}')


def hatch(x0=26, x1=66, y0=70, y1=110, pitch=4.0):
    '''A fill's lines, back and forth.'''
    out, y, k = [], y0, 0
    while y <= y1:
        out.append([(x0, y), (x1, y)] if k % 2 == 0 else [(x1, y), (x0, y)])
        y, k = y + pitch, k + 1
    return out


def two_pens(strokes_a, strokes_b):
    return [{'tool': 'T4', 'call': 'T4', 'press': 0.15, 'paths': strokes_a},
            {'tool': 'T2', 'call': 'T2', 'press': 0.15, 'paths': strokes_b}]


def test_plane_model_goes_on_past_the_touches():
    m = Model(10)
    for x in range(0, 41, 10):
        for y in (0, 10):
            m.add(x, y, 0.01 * x)
    assert m.predict(70, 5)[0] == pytest.approx(0.7, abs=0.02)      # v0: flat, 0.4 off
    one = Model(10)
    one.add(0, 0, 0.3)
    assert one.predict(50, 50)[0] == pytest.approx(0.3)


def test_discovers_a_sheet_without_a_mesh():
    # no prior at all: the paper 1 mm across, tilted, a bowl; the touches find it
    sim = Sim(lambda x, y: bowl(x, y) + 0.004 * (x - 46), grid_mesh(lambda x, y: 0.0))
    live = Live(sim, Settings())
    live.run(big_a() + hatch())
    assert sim.press_error() < 0.03
    assert not sim.drags


def test_two_pens_share_the_sheet():
    # T2 is 0.9 longer: its length is touched near T4's ground, then it reuses T4's touches
    s = Settings()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, pens={'T4': 0.0, 'T2': 0.9})
    live = Live(sim, s)
    live.plot(two_pens(big_a(), place(big_a(), (28, 62))))
    assert sim.press_error() < 0.03
    assert live.lengths[1][1] - live.lengths[0][1] == pytest.approx(0.9, abs=0.02)
    assert sim.cmds.count('UNDOCK') == 1 and sim.cmds[-1] == 'LRT_PROBE_TIP TIP=probe'
    alone = Live(Sim(bowl, grid_mesh(lambda x, y: 0.0), s), s)
    alone.run(place(big_a(), (28, 62)))
    assert live.touches - 24 < alone.touches        # the second pen touched less than alone


def test_a_sheet_goes_on_in_the_next_run():
    s = Settings()
    first = Live(Sim(bowl, grid_mesh(lambda x, y: 0.0), s), s)
    first.run(big_a())
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, pens={'T2': -0.7})
    again = Live(sim, s, sheet=first.dump())
    again.plot([{'tool': 'T2', 'call': 'T2', 'paths': big_a()}])
    assert sim.press_error() < 0.03
    assert again.touches <= 4       # its length only: the strokes are known ground


def test_the_sheet_needs_its_mesh():
    s = Settings()
    first = Live(Sim(bowl, grid_mesh(lambda x, y: 0.0), s), s)
    first.run(big_a())
    m = grid_mesh(bowl)
    m.name = 'lrt_paper'
    with pytest.raises(PlotError, match='over mesh'):
        Live(Sim(bowl, m, s), s, sheet=first.dump())


def test_stop_puts_the_pen_away():
    s = Settings()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, pens={'T4': 0.0, 'T2': 0.9})
    live = Live(sim, s)

    def stop(lv):
        lv.stop = lv.done >= 2
    live.on_progress = stop
    with pytest.raises(Stopped):
        live.plot(two_pens(big_a(), big_a()))
    assert sim.g[2] == s.safe_z and sim.cmds[-2:] == ['UNDOCK', 'LRT_PROBE_TIP TIP=probe']


def test_dense_fill_skips_pen_downs_next_to_touches():
    # a 0.4 hatch: every other pen-down comes down to the model; 5 mm ahead of the last touched
    # row the bowl's curve leaves the pen up to 0.05 light, never deeper than 0.02
    n = {}
    for skip in (0.0, 1.0):
        s = Settings(skip_near=skip)
        sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s)
        live = Live(sim, s)
        live.run(hatch(pitch=0.4))
        n[skip] = live.touches
        assert max(d for *_, d in sim.drawn) < s.press + 0.02
        assert sim.press_error() < 0.06
    assert n[1.0] < 0.7 * n[0.0]
