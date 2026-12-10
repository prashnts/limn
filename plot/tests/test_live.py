# plot.live against plot.livesim: synthetic papers, real failure cases
import json
import math

import re

import numpy as np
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
    # paper 2.5 over the mesh: the first touch's way down (guarded) stops on it and touches from there. Before
    # 2026-12-09 a G1 went down to the touch's start 0.47 mm into the paper, then PROBE refused and it went up
    sim, live = run(lambda x, y: bowl(x, y) + 2.5, mesh_of=bowl)
    assert sim.press_error() < 0.02
    assert sim.descents and sim.descents[0]['tripped']


def test_surface_out_of_reach_stops_before_drawing():
    # 5 mm over the mesh: the guarded way down stops on it, 2.7 mm over the touch's start: not a plausible ground.
    # Before 2026-12-09 a G1 pressed the pen 2.97 mm into it, then PROBE refused (the crash watch on the plotter)
    sim = Sim(lambda x, y: bowl(x, y) + 5, grid_mesh(bowl))
    with pytest.raises(PlotError, match='out of reach'):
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
    assert sim.cmds.count('UNDOCK') == 1 and sim.cmds[-2:] == ['LRT_PROBE_TIP TIP=probe', 'G90']   # then the park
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


class VacSim(Sim):
    '''A plotter with the vacuum bed's fans (klipper/vacuum.cfg): VACUUM ON= switches them.'''
    fans = False

    def vacuum(self):
        return self.fans

    def run(self, script):
        for line in script.splitlines():
            if line.startswith('VACUUM ON='):
                self.fans = line.endswith('1')
        return super().run(script)


@pytest.mark.parametrize('end', ['done', 'stop', 'fail'])
def test_the_vacuum_bed_holds_the_sheet_for_the_run_only(end):
    '''2026-12-10 (user): the fans on before the plot, never left running after it, however it ends.'''
    s = Settings()
    sim = VacSim(bowl, grid_mesh(lambda x, y: 0.0), s, pens={'T4': 0.0, 'T2': 0.9})
    live = Live(sim, s)
    seen = []

    def check(lv):
        seen.append(sim.fans)
        lv.stop = end == 'stop' and lv.done >= 2
        if end == 'fail' and lv.done >= 2:
            raise PlotError('LIT: a crash')
    live.on_progress = check
    if end == 'done':
        live.plot(two_pens(big_a(), big_a()))
    else:
        with pytest.raises(PlotError):
            live.plot(two_pens(big_a(), big_a()))
    assert seen and all(seen) and not sim.fans
    on = next(i for i, c in enumerate(sim.cmds) if c == 'VACUUM ON=1')
    assert sim.cmds[on + 1] == f'G4 P{round(s.vacuum_settle * 1000)}'          # settled before anything moves
    assert not any(c.startswith(('DOCK', 'T2', 'T4', 'PROBE')) for c in sim.cmds[:on])
    assert sim.cmds.count('VACUUM ON=1') == 1 and sim.cmds.count('VACUUM ON=0') == 1


def test_no_vacuum_bed_no_fans():
    s = Settings()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s)
    Live(sim, s).plot(two_pens(big_a(), big_a()))
    assert not any(c.startswith('VACUUM') for c in sim.cmds)
    sim = VacSim(bowl, grid_mesh(lambda x, y: 0.0), Settings(vacuum=False))
    Live(sim, Settings(vacuum=False)).plot(two_pens(big_a(), big_a()))
    assert not any(c.startswith('VACUUM') for c in sim.cmds)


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


class FakeTouch:
    '''xytouch.Touch on no strip: measure() is faked per holder.'''
    def __init__(self, printer, strip, s=None, log=None, tip=None, prior=None):
        self.p, self.n, self.prior = printer, 12, prior


def fake_measure(at):
    def measure(t, tool, holes=(), squares=()):
        t.p.run(f'G1 Z{Settings().safe_z:.3f} F300')       # as xytouch leaves: at safe_z
        return {'tool': tool, 'top': 0.0, 'a': list(at[tool]), 'cone_r': 0.5, 'holes': {}}
    return measure


def two_holders(strokes):
    return [{'tool': 'T4', 'call': 'T4', 'holder': 45, 'press': 0.15, 'paths': strokes},
            {'tool': 'T2', 'call': 'T2', 'holder': 43, 'press': 0.15, 'paths': strokes}]


def test_xy_offsets_from_the_strip(monkeypatch):
    # T2's tip lands 0.2 right and 0.1 down of T4's for the same command (it finds A 0.2 left, 0.1 up):
    # its moves go to X - 0.2, Y + 0.1, so both draw the same line on the paper
    from plot import xytouch
    monkeypatch.setattr(xytouch, 'Touch', FakeTouch)
    monkeypatch.setattr(xytouch, 'measure', fake_measure({45: (60.0, 20.0), 43: (59.8, 20.1)}))
    s = Settings()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, pens={'T4': 0.0, 'T2': 0.9})
    live = Live(sim, s, strip=object())
    marks = []
    live.on_progress = lambda lv: marks.append(len(sim.drawn))
    live.plot(two_holders([[(26, 95), (66, 95)]]))
    a, b = sim.drawn[:marks[0]], sim.drawn[marks[0]:]
    assert min(p[0] for p in b) == pytest.approx(min(p[0] for p in a) - 0.2, abs=1e-3)
    assert b[0][1] == pytest.approx(95.1, abs=1e-3) and a[0][1] == pytest.approx(95, abs=1e-3)
    assert live.dump()['xy_ref']['tool'] == 45
    assert sim.press_error() < 0.03


def test_picks_skip_the_homing_when_the_xy_measure_follows(monkeypatch):
    # the measure re-references the pen: DOCK HOME=0 (~12 s a pick; every second pickup still homes)
    from plot import xytouch
    monkeypatch.setattr(xytouch, 'Touch', FakeTouch)
    monkeypatch.setattr(xytouch, 'measure', fake_measure({45: (60.0, 20.0), 43: (59.8, 20.1)}))
    picks = []
    for strip in (object(), None):
        s = Settings()
        sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, pens={'T4': 0.0, 'T2': 0.9})
        Live(sim, s, strip=strip).plot(two_holders([[(26, 95), (66, 95)]]))
        picks.append([c for c in sim.scripts if re.match(r'T\d\b', c)])
    assert picks[0] and all(c.endswith(' HOME=0') for c in picks[0])
    assert picks[1] and not any('HOME' in c for c in picks[1])


def test_xy_offset_too_big_stops(monkeypatch):
    from plot import xytouch
    monkeypatch.setattr(xytouch, 'Touch', FakeTouch)
    monkeypatch.setattr(xytouch, 'measure', fake_measure({45: (60.0, 20.0), 43: (63.5, 20.0)}))
    s = Settings()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s)
    with pytest.raises(PlotError, match='XY offset'):
        Live(sim, s, strip=object()).plot(two_holders([[(26, 95), (66, 95)]]))
    assert sim.g[2] == s.safe_z


def test_xy_cone_too_wide_measures_again_then_stops(monkeypatch):
    '''2026-12-08: soft tips (Posca, Lumocolor) read 0.76-1.18 mm cones, the touches tripped without a rim.'''
    from plot import xytouch
    monkeypatch.setattr(xytouch, 'Touch', FakeTouch)
    cones = iter([0.9, 0.4])
    wide = fake_measure({45: (60.0, 20.0), 43: (60.2, 20.0)})

    def measure(t, tool, holes=(), squares=()):
        m = wide(t, tool, holes, squares)
        m['cone_r'] = next(cones) if tool == 43 else 0.3
        return m
    monkeypatch.setattr(xytouch, 'measure', measure)
    s = Settings()
    live = Live(Sim(bowl, grid_mesh(lambda x, y: 0.0), s), s, strip=object())
    live.plot(two_holders([[(26, 95), (66, 95)]]))                  # 0.9 then 0.4: measured again, plotted
    assert live.dxy == pytest.approx((-0.2, 0.0))            # the second measure was used
    cones = iter([0.9, 1.1])
    s = Settings()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s)
    with pytest.raises(PlotError, match='never met a rim'):
        Live(sim, s, strip=object()).plot(two_holders([[(26, 95), (66, 95)]]))
    assert sim.g[2] == s.safe_z


def test_xy_round_nib_radii_apart_measure_again_then_stop(monkeypatch):
    '''2026-12-08: the Posca gold's rims (d0, mm) read X radius 1.22, Y 0.31: its cone (0.76) passed.'''
    from plot import xytouch
    monkeypatch.setattr(xytouch, 'Touch', FakeTouch)
    posca = {'+x': 0.3835, '-x': 2.0665, '+y': 1.4068, '-y': -0.7817}
    good = {'+x': 0.31, '-x': 0.29, '+y': 0.33, '-y': 0.27}
    base = fake_measure({45: (60.0, 20.0), 43: (60.2, 20.0)})

    def runs(*rims):
        seq = iter(rims)

        def measure(t, tool, holes=(), squares=()):
            m = base(t, tool, holes, squares)
            m['cone_r'], m['rims'] = 0.3, {'-1.25': next(seq) if tool == 43 else good}
            return m
        return measure
    monkeypatch.setattr(xytouch, 'measure', runs(posca, good))
    s = Settings(xy_side=True)
    live = Live(Sim(bowl, grid_mesh(lambda x, y: 0.0), s), s, strip=object())
    live.plot(two_holders([[(26, 95), (66, 95)]]))                  # apart, then round: measured again, plotted
    assert live.dxy == pytest.approx((-0.2, 0.0))
    monkeypatch.setattr(xytouch, 'measure', runs(posca, posca))
    s = Settings(xy_side=True)
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s)
    with pytest.raises(PlotError, match='radii 1.23 / 0.31'):
        Live(sim, s, strip=object()).plot(two_holders([[(26, 95), (66, 95)]]))
    assert sim.g[2] == s.safe_z
    monkeypatch.setattr(xytouch, 'measure', runs(posca))           # drop mode: the radii aren't a nib's
    s = Settings()
    Live(Sim(bowl, grid_mesh(lambda x, y: 0.0), s), s, strip=object()).plot(two_holders([[(26, 95), (66, 95)]]))


@pytest.mark.parametrize('squares', ['', '1'])
def test_xy_on_the_strip_sim(squares):
    # xytouch for real on xysim's strip: T2's tip lands 0.12 right, 0.05 down of T4's -> commands shifted back
    from plot.xysim import Pen, StripSim
    from plot.xytouch import Strip, Touch, survey
    true, strip, s = Strip(x=111.7, y=96.4, rot=0.6), Strip(x=112.0, y=96.0), Settings(xy_squares=squares)
    survey(Touch(StripSim(true, Pen(), wobble=0.0), strip))
    ref = Live(StripSim(true, Pen(), wobble=0.0), s, strip=strip)
    ref.measure_xy({'tool': 'T4', 'holder': 45})
    pen = Live(StripSim(true, Pen(ox=0.12, oy=-0.05, dz=0.4), wobble=0.0), s, strip=strip,
               sheet={'pts': [], 'xy_ref': ref.xy_ref})
    pen.measure_xy({'tool': 'T2', 'holder': 43})
    assert pen.dxy == pytest.approx((0.12, -0.05), abs=0.01)
    assert pen.at(50, 60) == f'X{50 - pen.dxy[0]:.3f} Y{60 - pen.dxy[1]:.3f}'


def test_resume_skips_the_drawn_strokes():
    s = Settings()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, pens={'T4': 0.0, 'T2': 0.9})
    first = Live(sim, s)

    def fail(lv):
        if lv.done == 3:
            raise PlotError('the touch went wrong')
    first.on_progress = fail
    steps = two_pens(big_a(), place(big_a(), (28, 62)))
    with pytest.raises(PlotError):
        first.plot(steps)
    assert sim.cmds[-2:] == ['UNDOCK', 'LRT_PROBE_TIP TIP=probe'] and 'M84' not in sim.cmds   # an error: the pen home
    assert first.dump()['done'] == 3
    sim2 = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, pens={'T4': 0.0, 'T2': 0.9})
    again = Live(sim2, s, sheet=first.dump())
    drawn = []
    again.on_progress = lambda lv: drawn.append(lv.done)
    again.plot(steps, skip=first.dump()['done'])
    assert again.done == again.total == first.total
    assert drawn == list(range(4, first.total + 1))     # from the 4th stroke on, each once


def test_pause_after_a_tool_waits_for_resume():
    s = Settings()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, pens={'T4': 0.0, 'T2': 0.9})
    live = Live(sim, s)
    waits = []
    live.on_pause = lambda lv, why: waits.append((why, lv.done, sim.g[2]))
    live.plot(two_pens(big_a(), big_a()), pause_after=('T4',))
    assert waits == [('after T4', len(big_a()), s.safe_z)]       # the pen up while it waits


def test_a_stop_during_a_pause_goes_no_further():
    '''2026-12-08: the UI's stop resumes the wait; the mesh loop touched once more before it saw it.'''
    s = Settings()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, pens={'T4': 0.0, 'T2': 0.9})
    live = Live(sim, s)

    def stop(lv, why):
        lv.stop = True
        lv.resume('stop')
    live.on_pause = stop
    with pytest.raises(Stopped):
        live.plot(two_pens(big_a(), big_a()), pause_after=('T4',))
    assert live.done == len(big_a())                                # T2 never drew


def test_a_swap_puts_the_tool_away_and_waits():
    s = Settings()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, pens={'T4': 0.0, 'T5': 0.4})
    live = Live(sim, s)
    waits = []
    live.on_pause = lambda lv, why: waits.append((why, list(sim.cmds)))
    live.plot([{'tool': 'T4', 'call': 'T4', 'paths': big_a()},
               {'tool': 'T5', 'call': 'T4', 'swap': 45, 'name': 'Stabilo red', 'paths': place(big_a(), (28, 62))}])
    assert waits[0][0] == 'put Stabilo red into holder 45' and 'UNDOCK' in waits[0][1]
    assert sim.cmds.count('T4') == 2                # picked again after the swap


def test_only_some_pens():
    from types import SimpleNamespace
    from plot.live import job_steps
    st = lambda t: {'tool': t, 'paths': [[[0, 0], [1, 1]]], 'kind': 'pen', 'z': 0.0, 'swap': None}
    r = SimpleNamespace(calls={}, steps=[st('T0'), st('T1'), st('T4')], sheets=None)
    assert [x['tool'] for x in job_steps(r, only={'T1', 'T4'})] == ['T1', 'T4']
    with pytest.raises(PlotError, match='with T9'):
        job_steps(r, only={'T9'})


def test_pause_at_the_end_before_the_pen_goes_home():
    s = Settings()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, pens={'T4': 0.0, 'T2': 0.9})
    live = Live(sim, s)
    waits = []
    live.on_pause = lambda lv, why: waits.append((why, 'UNDOCK' in sim.cmds))
    live.plot(two_pens(big_a(), big_a()), pause_after=('end',))
    assert waits == [('the end, before the pen goes home', False)] and sim.cmds.count('UNDOCK') == 1


def test_xy_prior_from_the_holders_last(tmp_path):
    # pens.json next to strip.json: a holder's last measure is where its pen looks first, its top
    # only for the same pen; a holder never measured looks where the sheet's reference pen was
    from plot.xysim import Pen, StripSim
    from plot.xytouch import Strip, Touch, survey
    true, strip = Strip(x=111.7, y=96.4, rot=0.6), Strip(x=112.0, y=96.0)
    survey(Touch(StripSim(true, Pen(), wobble=0.0), strip))
    strip.home = tmp_path
    needle = {'tip': 0.15, 'pen': 'mic-01'}
    live = Live(StripSim(true, Pen(needle=0.15), wobble=0.0), Settings(), strip=strip)
    assert live.xy_prior({'holder': 45, **needle}) is None
    live.measure_xy({'tool': 'T4', 'holder': 45, **needle})
    cold = live.touches
    allp = json.loads((tmp_path / 'pens.json').read_text())
    assert allp['45']['pen'] == 'mic-01' and allp['45']['rims']
    assert live.xy_prior({'holder': 45, **needle})['top'] == allp['45']['top']
    assert 'top' not in live.xy_prior({'holder': 45, 'tip': 0.15, 'pen': 'mic-005'})
    assert 'top' not in live.xy_prior({'holder': 43, **needle})       # the sheet's reference
    old = Live(StripSim(true, Pen(), wobble=0.0), Settings(), strip=strip, sheet={'pts': [], 'xy_ref': {'top': 1.0, 'a': [0, 0]}})
    assert old.xy_prior({'holder': 42, **needle})['rims'] == allp['45']['rims']     # an old reference: no rims
    again = Live(StripSim(true, Pen(needle=0.15, ox=0.03), wobble=0.0), Settings(), strip=strip)
    again.measure_xy({'tool': 'T4', 'holder': 45, **needle})
    assert again.touches < cold


def test_one_request_a_touch_and_one_tap_at_the_pen_down():
    # 11-19: a touch was up to 4 requests and sat on the paper ~0.3 s for its result: a dot. The
    # moves go with the PROBE; a scout touch lifts in its own script; a pen-down's stroke goes on
    # from its touch
    sim, live = run(bowl, s=Settings(ui=False), strokes=[[(20, 60), (60, 60)], [(20, 80), (24, 80)]])
    assert len(sim.scripts) <= live.touches + live.seeks + 3 * live.felts + 2 + 3 + 2 * len(sim.descents)
    # (+ presses, strokes, the end; a guarded way down to a touch over unknown ground: its move and its answer)
    # the first stroke's pen-down is the length's touch (dabbed); the second's is touched, not lifted
    assert sim.lifts[-1] == 0.0 and sim.lifts[:-1] == [Settings().dab_lift] * (len(sim.lifts) - 1)
    assert sim.scripts[-3].startswith('BOOP_CHECK\nG1 Z-0.19')     # its stroke: straight down to press


def test_moonraker_reads_the_probe_from_the_gcode_store(monkeypatch):
    from plot.live import Moonraker
    m = Moonraker('http://x')
    store = [{'time': 1.0, 'type': 'response', 'message': '// Result: at 1,2 estimate contact at z=0.5'}]
    sent = []
    monkeypatch.setattr(m, 'store', lambda n: store[-n:])
    monkeypatch.setattr(m, 'query', lambda *o: {'probe': {'last_z_result': 9.0}})

    def run(script):
        sent.append(script)
        store.append({'time': 2.0 + len(sent), 'type': 'command', 'message': script})
        if 'PROBE' in script and len(sent) < 3:
            store.append({'time': 2.5 + len(sent), 'type': 'response',
                          'message': f'// Result: at 10.000,20.000 estimate contact at z={len(sent)}.250000'})
    monkeypatch.setattr(m, 'run', run)
    assert m.probe('G1 X10', lift=0.2) == 1.25                # not the old line at time 1
    assert sent[0] == 'G1 X10\nPROBE AGREE=0\nG91\nG1 Z0.200 F600\nG90'     # the live plot judges its own
    assert m.probe(args='DROP_FIRST=0') == 2.25 and sent[1] == 'PROBE DROP_FIRST=0 AGREE=0'
    assert m.probe() == 9.0                                  # no answer stored: the query


def test_the_ui_hears_the_phases_and_progress():
    # 2026-11-20: the matrix shows a live plot's phase (leds.cfg _UI live) and progress (live_p, with the moves)
    sim, live = run(bowl, strokes=[[(20, 60), (60, 60)], [(20, 80), (24, 80)], [(30, 90), (40, 90)]])
    phases = [re.search(r"VALUE='\"(.*)\"'", c).group(1) for c in sim.ui if 'VARIABLE=live ' in c]
    assert phases[0] == 'start' and 'draw' in phases and phases[-1] == ''
    p = [float(c.split('VALUE=')[1]) for c in sim.ui if 'VARIABLE=live_p' in c]
    assert p[:-1] == sorted(p[:-1]) and p[-2] > 0.6 and p[-1] == -1.0     # rising, then cleared
    assert sim.ui[-1] == 'M117 plot done'
    quiet, _ = run(bowl, s=Settings(ui=False), strokes=[[(20, 60), (60, 60)]])
    assert not quiet.ui


def test_a_valve_pen_is_pumped_after_its_pick():
    # 2026-11-20: a Posca PC-1MR pumped by pushing it in on its prime band before it draws
    s = Settings()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, pens={'T4': 0.0, 'T2': 0.9})
    steps = two_pens(big_a(), place(big_a(), (28, 62)))
    steps[1].update(pump=1.4, pumps=3, holder=45)
    live = Live(sim, s)
    live.plot(steps)
    assert sim.cmds.count('G4 P300') == 3                    # T2 only, three times
    assert sim.press_error() < 0.03


def test_a_far_off_pen_is_located_and_allowed(tmp_path):
    # 2026-11-20: a Posca 4.34 mm off: located on the strip, its offset allowed up to xy_far (not xy_max 3);
    # the next pick starts where it located A (pens.json): no scan again
    from plot.xysim import Pen, StripSim
    from plot.xytouch import Strip, Touch, survey
    true, strip, s = Strip(x=111.7, y=96.4, rot=0.6), Strip(x=112.0, y=96.0), Settings()
    survey(Touch(StripSim(true, Pen(), wobble=0.0), strip))
    strip.home = tmp_path
    needle = {'tip': 0.35, 'pen': 'pc-1mr'}
    ref = Live(StripSim(true, Pen(needle=0.35), wobble=0.0), s, strip=strip)
    ref.measure_xy({'tool': 'T1', 'holder': 42, 'tip': 0.35, 'pen': 'mic-005'})
    far = lambda: Live(StripSim(true, Pen(ox=-4.34, oy=-0.2, needle=0.35), wobble=0.0), s, strip=strip,
                       sheet={'pts': [], 'xy_ref': ref.xy_ref})
    first = far()
    first.measure_xy({'tool': 'T4', 'holder': 45, **needle})
    assert first.dxy == pytest.approx((-4.34, -0.2), abs=0.01)
    again = far()
    again.measure_xy({'tool': 'T4', 'holder': 45, **needle})
    assert again.dxy == pytest.approx((-4.34, -0.2), abs=0.01)
    assert again.touches < first.touches / 3


def test_a_valve_pen_pumps_again_by_ink_use(tmp_path):
    # 2026-11-20: a Posca pumps at its pick, then every pump_every mm drawn; the ink kept per pen (ink.json)
    s = Settings()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, pens={'T4': 0.0, 'T2': 0.9})
    steps = two_pens(big_a(), place(big_a(), (28, 62)))
    drawn = sum(math.dist(a, b) for p in steps[1]['paths'] for a, b in zip(p, p[1:]))
    steps[1].update(pump=0.9, pumps=2, pump_every=drawn / 2.5, holder=45, pen='pc-1mr')
    live = Live(sim, s)
    live.ink_path = tmp_path / 'ink.json'
    live.plot(steps)
    assert sim.cmds.count('G4 P300') == 2 * 3                # at the pick, then twice by ink
    ink = json.loads((tmp_path / 'ink.json').read_text())['45:pc-1mr']
    assert ink['pumps'] == 3 and ink['mm'] == pytest.approx(drawn, abs=0.5) and ink['since'] < drawn / 2.5
    assert sim.press_error() < 0.03


def test_a_pump_stops_at_its_force(monkeypatch):
    # 2026-11-20: 0.9 mm on a dried blob took 139 g and the crash watch (150) shut Klipper down: the first
    # push goes in 0.1 steps until pump_g, the others go as deep as it got
    s = Settings()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, pens={'T4': 0.0, 'T2': 0.9})
    steps = two_pens(big_a(), place(big_a(), (28, 62)))
    steps[1].update(pump=0.9, pumps=3, holder=45)
    forces = iter([50.0, 80.0, 130.0])
    monkeypatch.setattr(Live, 'grams', lambda self: next(forces))
    seen = []
    monkeypatch.setattr(Live, 'note', lambda self, **kw: seen.append(kw))
    Live(sim, s).plot(steps)
    pump = next(n for n in seen if n.get('kind') == 'pump')
    assert pump['depth'] == pytest.approx(0.3) and pump['g'] == 130.0
    assert sim.cmds.count('G4 P300') == 3


def test_a_demo_plays_the_phases_and_parks_for_the_reveal():
    # 2026-11-20: for a camera: the buzzer's tunes at the phases, the empty head to 0, 0 at the end
    s = Settings(demo=True)
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, pens={'T4': 0.0, 'T2': 0.9})
    Live(sim, s).plot(two_pens(big_a(), place(big_a(), (28, 62))))
    tunes = [c for c in sim.cmds if c.startswith('_BUZZ')]
    assert tunes[0] == '_BUZZ_711' and tunes[-1] == '_BUZZ_FMART' and tunes.count('_BUZZ_DROP') == 2
    assert sim.g[:2] == [0.0, 0.0] and sim.cmds.index('UNDOCK') < sim.cmds.index('_BUZZ_FMART')
    quiet = Sim(bowl, grid_mesh(lambda x, y: 0.0), Settings(), pens={'T4': 0.0, 'T2': 0.9})
    Live(quiet, Settings()).plot(two_pens(big_a(), place(big_a(), (28, 62))))
    assert not [c for c in quiet.cmds if c.startswith('_BUZZ')]


def test_knife_step_no_prime_no_strip_its_offset_and_ramp(monkeypatch):
    # a knife after a pen: no PRIME_PEN, never on the strip, moved by its own dxy; its ramp (the
    # third value) goes down from the touch to the pass's press
    from plot import xytouch
    monkeypatch.setattr(xytouch, 'Touch', FakeTouch)
    monkeypatch.setattr(xytouch, 'measure', fake_measure({45: (60.0, 20.0)}))
    s = Settings()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, pens={'T4': 0.0, 'T2': 2.5})
    live = Live(sim, s, strip=object())
    cut = [(40, 90, 0.2), (42, 90, 0.0), (60, 90, 0.0)]
    steps = [{'tool': 'T4', 'call': 'T4', 'holder': 45, 'press': 0.15, 'paths': [[(26, 95), (66, 95)]]},
             {'tool': 'T2', 'call': 'T2', 'holder': 43, 'press': 0.2, 'paths': [cut], 'inks': False,
              'dxy': (0.3, -0.2), 'kind': 'knife'}]
    marks = []
    live.on_progress = lambda lv: marks.append(len(sim.drawn))
    live.plot(steps)
    assert sum(c.startswith('PRIME_PEN') for c in sim.cmds) == 1
    k = sim.drawn[marks[0]:]
    assert min(p[0] for p in k) == pytest.approx(40 - 0.3, abs=0.3) and k[-1][0] == pytest.approx(60 - 0.3, abs=1e-3)
    assert all(p[1] == pytest.approx(90.2, abs=1e-3) for p in k)
    flat = [d for x, _, d in k if x > 42 - 0.3 + 0.3]
    assert max(abs(d - 0.2) for d in flat) < 0.03
    assert min(d for *_, d in k) < 0.1                 # the ramp starts near the touch


def test_a_knife_longer_than_the_pens_starts_its_touch_over_the_paper():
    # its blade 2.5 under the sheet's pen: from length_from (1.5) its touch would start 1 mm in the paper (on the
    # plotter: ~250 g/mm, the crash watch). Before 2026-12-09 a G1 took it there and PROBE refused ('early'); now a
    # new tool's way down is guarded: it stops on the paper (descend) and touches from over it. Its reach: no stop
    import io
    for reach, stopped in ((None, True), (4.0, False)):
        s, log = Settings(), io.StringIO()
        sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, pens={'T4': 0.0, 'T2': 2.5})
        knife = {'tool': 'T2', 'call': 'T2', 'press': 0.1, 'paths': [[(40, 90, 0.0), (60, 90, 0.0)]],
                 'inks': False, 'length_from': reach}
        Live(sim, s, log=log).plot([{'tool': 'T4', 'call': 'T4', 'press': 0.15, 'paths': [[(26, 95), (66, 95)]]}, knife])
        notes = [json.loads(x) for x in log.getvalue().splitlines()]
        assert not any(n['kind'] == 'early' for n in notes)       # no touch ever started in the paper
        assert any(n['kind'] == 'descend' and n['tool'] == 'T2' for n in notes) is stopped
        assert not sim.crashes


def test_keep_tool_leaves_it_on():
    s = Settings(keep_tool=True)
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s)
    Live(sim, s).plot([{'tool': 'T4', 'call': 'T4', 'press': 0.15, 'paths': [[(26, 95), (66, 95)]]}])
    assert 'UNDOCK' not in sim.cmds


def knife_steps(n=4):
    paths = [[(30 + 8 * k, 90, 0.0), (36 + 8 * k, 90, 0.0)] for k in range(n)]
    return [{'tool': 'T2', 'call': 'T2', 'press': 0.1, 'paths': paths, 'inks': False, 'length_from': 4.0, 'kind': 'knife'}]


def test_a_knife_jam_is_recovered_and_the_cut_goes_on():
    import io
    s, log = Settings(keep_tool=True), io.StringIO()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, jam_at={2})
    live = Live(sim, s, log=log)
    live.lit_log = 'live-test'
    live.plot(knife_steps())
    notes = [json.loads(x) for x in log.getvalue().splitlines()]
    assert live.jams == 1 and sim.restarts == 1 and live.done == 4
    jam = next(n for n in notes if n['kind'] == 'jam')
    assert jam['at'] == [38.0, 90.0] and jam['why'].startswith('LIT:')
    after = [c for c in sim.cmds[sim.cmds.index('FIRMWARE_RESTART') + 1:] if c != 'G90']
    assert after[:4] == ['G28 Z', 'LIT_TARE', 'G28', 'LIT_TARE']      # the blade out before the full homing
    assert 'LIT_LOG START=1 NAME=live-test-r1' in sim.cmds
    assert sim.strokes == 4 and 'UNDOCK' not in sim.cmds          # the others cut; the knife stays on


def test_too_many_knife_jams_stop_with_the_knife_on():
    s = Settings(jam_max=1)                                       # keep_knife: no keep_tool needed
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, jam_at={1, 3})
    live = Live(sim, s)
    with pytest.raises(PlotError, match='2 jams'):
        live.plot(knife_steps())
    assert sim.restarts == 1 and 'UNDOCK' not in sim.cmds


def test_a_pen_error_is_not_a_jam():
    s = Settings()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, jam_at={1})
    sim.shut = None
    steps = [{'tool': 'T4', 'call': 'T4', 'press': 0.15, 'paths': [[(26, 95), (66, 95)]]}]
    with pytest.raises(PlotError):
        Live(sim, s).plot(steps)
    assert sim.restarts == 0                                      # a pen's trouble isn't recovered as a jam


def force_step(paths, **kw):
    f = {'material': None, 'dig_g': 12.0, 'ride_g': 12.0, 'band': [5.0, 40.0], 'dig_max': 0.6, 'dig_feed': 60,
         'ride_feed': 120, 'seg': 2.0, 'nudge': 0.1, 'stiff': None, 'redig_max': 6, 'ride_above': 0.05, **kw}
    return {'tool': 'T2', 'call': 'T2', 'press': 0.2, 'paths': paths, 'inks': False, 'length_from': 4.0,
            'kind': 'knife', 'force': f}


def line_cut(x, y0, y1, lead=1.5):
    '''A plan_force cut along x from y0 to y1: in over the lead, then ridden.'''
    from plot import knife
    from plot.tools import Knife
    return knife.plan_force([np.array([[x, y0, 0.0], [x, y1, 0.0]])], Knife(id='T2', d=0.5, avoid=[], lead=lead,
                                                                          cut='force'))[0][0].tolist()


def test_a_force_cut_digs_to_its_grams_and_rides_at_them():
    import io
    s, log = Settings(keep_tool=True), io.StringIO()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, stiff=60.0)
    Live(sim, s, log=log).plot([force_step([line_cut(40, 80, 100)])])
    notes = [json.loads(x) for x in log.getvalue().splitlines()]
    dig = next(n for n in notes if n['kind'] == 'dig')
    ride = next(n for n in notes if n['kind'] == 'ride')
    assert dig['tripped'] and dig['grams'] == pytest.approx(12, abs=1)
    assert dig['press'] == pytest.approx(0.2, abs=0.02) and dig['stiff'] == pytest.approx(60, rel=0.1)
    assert dig['at'][1] < 80                                         # the blade is in before the start
    assert ride['g'][0] > 5 and ride['g'][2] < 15 and ride['redigs'] == 0
    assert 'LIT_TARE' in sim.cmds and 'UNDOCK' not in sim.cmds
    cut = [d for x, y, d in sim.drawn if 80 <= y <= 100]
    assert min(cut) > 0.12 and max(cut) < 0.28                        # in the paper all along, never through


def test_a_force_cut_is_lighter_and_shallower_where_weighed_lighter():
    # Kapton over etched copper (2026-11-25): 20 g over the board, the copper (here y 88-94 under the tip) lighter;
    # the press is raised as the tip gets there, not after a trip
    import io
    from plot import knife
    s, log = Settings(keep_tool=True), io.StringIO()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, stiff=60.0)
    cut = knife.weigh(line_cut(40, 80, 100), lambda x, y: 0.5 if 88 <= y <= 94 else 1.0, d=0.5)
    Live(sim, s, log=log).plot([force_step([cut.tolist()])])
    ride = next(json.loads(x) for x in log.getvalue().splitlines() if '"ride"' in x)
    assert ride['shifts'] == 2 and ride['redigs'] == 0 and ride['eases'] == 0
    light = [dd for x, y, dd in sim.drawn if 89.0 <= y <= 94.0]        # the axis, 0.5 ahead of the tip
    full = [dd for x, y, dd in sim.drawn if 82 <= y <= 87.5 or 95.5 <= y <= 99]
    assert max(light) < min(full) - 0.05
    assert all(g['grams'] < 9 for g in sim.guards if 89.0 <= g['y'] <= 94.0 and g['mode'] == 'band')
    assert knife.weigh(line_cut(40, 80, 100), lambda x, y: 1.0, d=0.5)[:, 4].min() == 1.0


def test_a_force_cut_is_raised_by_the_step_onto_higher_lighter_stuff():
    # the copper sits 35 µm higher under the Kapton: with force step=0.035 the first stretch over it rides at its
    # grams (not 0.035 x 60 g/mm more); the surface steps where the axis is 0.5 ahead of the tip's weights
    import io
    from plot import knife
    on = lambda y: 88.5 <= y <= 94.5
    surface = lambda x, y: bowl(x, y) + (0.035 if on(y) else 0.0)
    firsts = {}
    for step in (0.0, 0.035):
        s, log = Settings(keep_tool=True), io.StringIO()
        sim = Sim(surface, grid_mesh(lambda x, y: 0.0), s, stiff=60.0)
        cut = knife.weigh(line_cut(40, 80, 100), lambda x, y: 0.5 if 88 <= y <= 94 else 1.0, d=0.5)
        Live(sim, s, log=log).plot([force_step([cut.tolist()], step=step, stiff=60.0)])
        firsts[step] = next(g['grams'] for g in sim.guards if g['mode'] == 'band' and on(g['y']))
    assert firsts[0.035] == pytest.approx(6.0, abs=0.6)                  # ride_g 12 x 0.5
    assert firsts[0.0] == pytest.approx(6.0 + 0.035 * 60, abs=0.6)       # the step pressed in


def test_a_force_cut_follows_the_force_when_the_stuff_stiffens():
    # the label (2026-11-21): soft at first, stiffer 8 mm on: a ride at the dig's press went 8 -> 40 g;
    # nudged by the force it keeps near ride_g
    import io
    stiff = lambda x, y, depth: 20.0 if y < 88 else 80.0
    s, log = Settings(keep_tool=True), io.StringIO()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, stiff=stiff)
    Live(sim, s, log=log).plot([force_step([line_cut(40, 80, 100)], dig_g=10.0, ride_g=10.0)])
    ride = next(json.loads(x) for x in log.getvalue().splitlines() if '"ride"' in x)
    assert ride['g'][2] <= 41 and ride['eases'] >= 1 and ride['redigs'] <= 1      # the band's top caught the step
    tail = [g.get('grams') for g in sim.guards[-3:]]
    assert all(5 <= g <= 20 for g in tail)                           # back near 10 g by the end


def test_a_force_cut_rides_round_corners():
    from plot import knife
    from plot.tools import Knife
    sq = np.array([[30, 80, 0], [50, 80, 0], [50, 100, 0], [30, 100, 0], [30, 80, 0]], float)
    cut = knife.plan_force([sq], Knife(id='T2', d=0.5, avoid=[], cut='force'))[0][0].tolist()
    s = Settings(keep_tool=True)
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, stiff=60.0)
    live = Live(sim, s)
    live.plot([force_step([cut])])
    modes = [g['mode'] for g in sim.guards]
    a = sim.guards[0]                                               # anchored straight down at half dig_g first
    assert a['tripped'] and a['grams'] == pytest.approx(6, abs=1) and a['travel'] == pytest.approx(a['of'] - (a['of'] - a['travel']))
    assert 'above' in modes and 'band' in modes and not any(g['tripped'] for g in sim.guards[3:])
    assert live.done == 1


def test_a_force_cut_in_the_air_digs_again_then_gives_up():
    # the stuff ends (a tape's edge): under the band's low end it digs again, at most redig_max times
    import io
    edge = lambda x, y, depth: 60.0 if y < 90 else 0.0
    s, log = Settings(keep_tool=True), io.StringIO()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, stiff=edge)
    Live(sim, s, log=log).plot([force_step([line_cut(40, 80, 100)], redig_max=2)])
    notes = [json.loads(x) for x in log.getvalue().splitlines()]
    assert any(n['kind'] == 'ride_left' for n in notes)
    assert max(d for *_, d in sim.drawn) <= 0.6 + 1e-6               # never past dig_max under the touches


class BoopSim(Sim):
    '''A boop during the long stroke's third piece; the next boop (after the park) resumes.'''

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.checks, self.count, self.uid, self.parked = 0, 0, 'aa', False

    def run(self, script):
        if script.startswith('BOOP_CHECK'):
            self.checks += 1
            if self.checks == 3:
                self.scripts.append(script)
                raise PlotError('BOOP_CHECK: [boop] booped: pausing')
        if script.startswith('BOOP_PARK'):
            self.parked = True
        super().run(script)

    def boops(self):
        if self.parked:                 # the user boops while it waits: every look sees a new one
            self.count += 1
        return self.count

    def tag_uid(self):
        return self.uid


def test_a_boop_parks_the_head_and_goes_on_overlapping():
    s = Settings(ui=False)
    sim = BoopSim(plane, grid_mesh(plane), s)
    live = Live(sim, s)
    live.run([[(10, 60), (110, 60)]])
    sent = '\n'.join(sim.scripts)
    assert 'BOOP_PARK G=40' in sent and 'BOOP_HANDS_OFF S=3' in sent and 'TOOL_TAG_READ' in sent
    xs = [float(m) for m in re.findall(r'G1 X([0-9.]+) Y60\.000 Z-?[0-9.]+ F1500', sent)]
    assert max(xs) == pytest.approx(110)            # drawn to the end
    drawn = sorted(set(round(x, 3) for x in xs))
    assert len(xs) > len(drawn)                     # the overlap drew some again
    assert live.done == 1


def test_pcb_passes_dab_dry_dwell_slow():
    '''A PCB's passes, the same pen: primed on the purge box after the pick, again before the next pass
    (after its dry wait) and every `redab` mm; a rest at each pen-down; slower past slow_after mm.'''
    s = Settings()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s)
    live = Live(sim, s)
    slept = []
    live.sleep = slept.append
    box = [70.0, 60.0, 82.0, 66.0]
    ink = {'call': 'T4', 'holder': 44, 'feed': 800, 'purge': box, 'dwell': 0.2, 'redab': 50, 'slow_after': 30, 'slow': 0.75}
    long_lines = [[(20.0, 40.0 + 2 * k), (60.0, 40.0 + 2 * k)] for k in range(3)]     # 40 mm each
    live.plot([{**ink, 'tool': 'T4@pcb', 'paths': long_lines},
               {**ink, 'tool': 'T4@pcb2', 'dry': 90, 'paths': long_lines}])
    # pick: 8 lines; pass 1: a redab after 2 strokes (80 mm); the dry wait: a dab at 30 s and 60 s;
    # pass 2: 8 again, a redab after 2
    assert live.purged == 2 * s.purge_lines + 2 * s.redab_lines + 2 * s.redab_lines
    assert 85 < sum(slept) <= 90 and live.dry_left is None
    assert any('VALUE=\'"dry"\'' in c for c in sim.ui)
    assert 'TOOL_DRY RESET=1 T=44' in sim.scripts           # its dry clock: it just inked
    sent = '\n'.join(sim.scripts)
    assert 'G4 P200' in sent and ' F600' in sent and ' F800' in sent


def test_purge_box_primes_instead_of_prime_pen():
    '''A step with a purge box (a scrap board): straight lines there after the pick, its length touched
    there, no PRIME_PEN; the next purge on the sheet goes further on (sheet.json's purged).'''
    s = Settings()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s)
    live = Live(sim, s)
    box = [70.0, 60.0, 82.0, 66.0]
    live.plot([{'tool': 'T4', 'call': 'T4', 'feed': 800, 'purge': box, 'paths': big_a()}])
    assert 'PRIME_PEN' not in sim.cmds and live.purged == s.purge_lines
    assert sim.press_error() < 0.05         # the box is away from the drawing: ground of its own
    inside = [(x, y) for x, y, _ in sim.drawn if 70 <= x <= 82 and 60 <= y <= 66]
    assert len(inside) >= s.purge_lines * 2
    again = Live(Sim(bowl, grid_mesh(lambda x, y: 0.0), s), s, sheet=live.dump())
    assert again.purged == s.purge_lines


def test_purge_walks_the_box():
    '''Purges fill the box across, then the next stretch along it (not one stretch over and over).'''
    s = Settings()
    live = Live(Sim(bowl, grid_mesh(lambda x, y: 0.0), s), s)
    box = [76.0, 35.0, 98.0, 88.0]                 # 22 across, 53 along: 42 lines a stretch, 4 stretches
    starts = []
    for purged in (0, 41, 42, 167, 168):
        live.purged = purged
        live.stroke = lambda pts: starts.append(pts[0])
        live.length = 0.0
        live.purge({'purge': box, 'tool': 'T4'}, 1)
    assert [round(y, 1) for _, y in starts] == [35.5, 35.5, 48.5, 74.5, 35.5]
    assert [round(x, 1) for x, _ in starts] == [76.5, 97.0, 76.5, 97.0, 76.5]


def test_mesh_first_then_no_touches_while_drawing():
    '''mesh_pitch: after the pick a grid of touches over all the run draws; the strokes then ride it,
    no touch among them; the drawing is as deep as when touched as it goes.'''
    s = Settings(mesh_pitch=10.0)
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s)
    live = Live(sim, s)
    lines = [[(20.0 + 0.5 * k, 50.0), (20.0 + 0.5 * k, 90.0)] for k in range(40)]
    live.plot([{'tool': 'T4', 'call': 'T4', 'feed': 800, 'paths': lines[:20]},
               {'tool': 'T4@2', 'call': 'T4', 'feed': 800, 'paths': lines[20:]}])
    assert live.meshed and 10 <= live.touches <= 40         # a 20 x 40 mm area at 10 mm: ~15 points
    assert sim.press_error() < 0.05


def test_squish_presses_every_pen_deeper():
    s = Settings(squish=0.12)
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s)
    live = Live(sim, s)
    live.plot([{'tool': 'T4', 'call': 'T4', 'feed': 800, 'press': 0.07, 'paths': big_a()}])
    assert live.press == pytest.approx(0.19)


def test_mesh_fill_covers_the_whole_box():
    lines = [[(20.0, 50.0), (60.0, 50.0)], [(20.0, 90.0), (60.0, 90.0)]]     # an empty middle
    counts = []
    for fill in (False, True):
        s = Settings(mesh_pitch=10.0, mesh_fill=fill)
        live = Live(Sim(bowl, grid_mesh(lambda x, y: 0.0), s), s)
        live.plot([{'tool': 'T4', 'call': 'T4', 'feed': 800, 'paths': lines}])
        counts.append(live.touches)
    assert counts[1] > counts[0] + 10          # 5 x 5 instead of two rows


def test_mesh_touches_land_on_the_ink_near_them():
    # run 5: mesh dots in a clad's gaps etched as islands; a grid point with ink within pitch / 2 is touched on it
    import io
    lines = [[(20.0 + 0.7 * k, 50.0), (20.0 + 0.7 * k, 72.0)] for k in range(40)][::3]     # strips 2.1 apart
    s, log = Settings(mesh_pitch=10.0, mesh_fill=True), io.StringIO()
    Live(Sim(bowl, grid_mesh(lambda x, y: 0.0), s), s, log=log).plot([{'tool': 'T4', 'call': 'T4', 'feed': 800, 'paths': lines}])
    xs = {round(ln[0][0], 3) for ln in lines}
    touches = [json.loads(x) for x in log.getvalue().splitlines()]
    touches = [(n['x'], n['y']) for n in touches if n['kind'] == 'touch']
    assert touches and all(min(abs(x - a) for a in xs) < 0.01 for x, _ in touches)


def test_mesh_travels_clear_of_a_rising_surface():
    '''Mesh first on a surface rising 0.08 mm/mm (the 11-24 clad on paper): no travel under it, each
    point touched twice or more and the model near it after.'''
    s = Settings(mesh_pitch=6.0, mesh_fill=True, hop=0.5)
    ramp = lambda x, y: 0.08 * (y - 40)
    sim = Sim(ramp, grid_mesh(lambda x, y: 0.0), s)
    live = Live(sim, s)
    lines = [[(20.0, 45.0), (40.0, 45.0)], [(20.0, 100.0), (40.0, 100.0)]]
    live.plot([{'tool': 'T4', 'call': 'T4', 'feed': 800, 'paths': lines}])
    assert not sim.drags
    assert sim.press_error() < 0.05


def test_mesh_touch_until_two_agree():
    '''2026-11-24, X46 Y62: 2.82 (in the air), 1.36, 0.80: on until two in a row agree, their mean.'''
    s = Settings()
    live = Live(Sim(bowl, grid_mesh(lambda x, y: 0.0), s), s)
    live.length = 0.0
    seq = iter([2.82, 1.36, 0.80, 0.81])
    verifies = []
    live.touch = lambda x, y, frm, dab=True, verify=True: verifies.append(verify) or next(seq)
    assert live.mesh_touch(46.0, 62.0, 3.0) == pytest.approx(0.805)
    seq = iter([0.70, 0.72])
    assert live.mesh_touch(40.0, 62.0, 1.0) == pytest.approx(0.71)
    # 2026-12-10: no verify press on a mesh point (each pressed 0.1 further and the next touch met its dent)
    assert verifies and not any(verifies)


def test_mesh_by_force_one_guarded_descent_a_point():
    # run 14: mesh points by touches took 8.5 s each (seeks, felts, retouches); by force (mesh_force_g): tared over
    # the guess, one guarded move down to the grams. The pen's length touch in the box is dropped after (a touch
    # reads the surface, the force points it pressed); pens by force then ride near what the mesh found
    import io
    s = Settings(mesh_pitch=10.0, mesh_fill=True, mesh_force_g=10.0, pen_ride_g=10.0, hop=1.2)
    log = io.StringIO()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, stiff=30.0)
    live = Live(sim, s, log=log)
    lines = [[(20.0 + 0.5 * k, 50.0), (20.0 + 0.5 * k, 80.0)] for k in range(40)]
    live.plot([{'tool': 'T4', 'call': 'T4', 'press': 0.07, 'paths': lines}])
    notes = [json.loads(x) for x in log.getvalue().splitlines()]
    mesh = next(n for n in notes if n['kind'] == 'mesh')
    forced = [n for n in notes if n['kind'] == 'mesh_force']
    assert mesh['force'] == 10.0 and len(forced) >= mesh['points'] >= 12
    # held 30 ms over 10 g (mesh_force_sustain): it stops F x 30 ms deeper (+0.15 at F300, 30 g/mm: ~14.5 g),
    # the point put back to where it crossed 10 g (the model check below)
    assert all(n['grams'] == pytest.approx(10 + 30.0 * 0.15, abs=1) for n in forced)
    assert sim.probes <= 3                                  # the length's touches only
    assert any(n['kind'] == 'mesh_drop' for n in notes)
    assert not sim.drags
    pressed = 10.0 / 30.0                                   # the force points sit this deep in the surface
    for x, y, v in live.model.pts:
        assert v + live.length == pytest.approx(bowl(x, y) - pressed, abs=0.05)


def test_mesh_by_force_never_reached_touches_instead():
    s = Settings(mesh_pitch=10.0, mesh_force_g=10.0, mesh_force_max=0.3)
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, stiff=30.0)
    live = Live(sim, s)
    live.length = 0.0
    live.model.add(50.0, 50.0, bowl(50, 50) + 1.0)          # the guess 1 mm over the paper
    live.go(50.0, 52.0, live.gz(bowl(50, 52) + 3.0))
    r = live.mesh_force_touch(50.0, 52.0, bowl(50, 52) + 1.0)
    assert r == pytest.approx(bowl(50, 52), abs=0.02) and sim.probes >= 1


def test_unhomed_empty_head_homes_first_and_parks_off_the_holders():
    '''Klipper's idle timeout unhomes it between runs: an empty head homes before anything moves, and
    ends at X0 Y0 (not at the dock); with a tool on, it stops instead.'''
    s = Settings()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s)
    sim.homed = lambda: ''
    sim.carried = lambda: None
    live = Live(sim, s)
    live.plot([{'tool': 'T4', 'call': 'T4', 'paths': big_a()}])
    assert 'G28' in sim.cmds[:3]
    assert any('X0.00 Y0.00' in sc for sc in sim.scripts[-3:])
    sim2 = Sim(bowl, grid_mesh(lambda x, y: 0.0), s)
    sim2.homed, sim2.carried = (lambda: ''), (lambda: 42)
    with pytest.raises(PlotError, match='not homed'):
        Live(sim2, s).plot([{'tool': 'T4', 'call': 'T4', 'paths': big_a()}])


def test_a_long_fall_is_touched_again_from_just_over_it():
    '''2026-11-24: LIT drifts ~1.2 g a mm of Z travel in the air: a 4 mm fall tripped 2-3.5 mm high. A touch
    that fell over `seek` is touched again from approach over it until one falls less: the air trip steps down
    to the surface; a short fall costs nothing.'''
    s = Settings()
    sim = Sim(lambda x, y: 0.3, grid_mesh(lambda x, y: 0.0), s)
    air = iter([2.9, 1.8])                  # the first two trip in the air, then the surface (0.3)
    real = sim.probe

    def probe(pre='', args='', lift=0.0):
        z = next(air, None)
        if z is None:
            return real(pre, args, lift)
        sim.run(pre) if pre else None
        return z
    sim.probe = probe
    live = Live(sim, s)
    r = live.touch(50.0, 80.0, 4.0)
    assert abs(r - 0.3) < 0.05 and live.touches == 1 and live.seeks <= 3   # air trips: felt down to the paper
    n = live.touches
    live.touch(50.0, 80.0, 0.7)
    assert live.touches == n + 1


def test_a_touch_in_the_air_is_pressed_and_goes_on_down():
    '''The user's idea (2026-11-24): a touch the model can't vouch for is pressed 0.1 further; the ground
    pushes back, the air doesn't (the cable's drift tripped it): then on down from there.'''
    s = Settings()
    sim = Sim(lambda x, y: 0.3, grid_mesh(lambda x, y: 0.0), s)
    air = iter([0.9])                       # one trip 0.6 over the paper, a short fall (seek can't see it)
    real = sim.probe

    def probe(pre='', args='', lift=0.0):
        z = next(air, None)
        if z is None:
            return real(pre, args, lift)
        sim.run(pre) if pre else None
        sim.g[2] = z - sim.off - sim.m.z(*sim.g[:2])
        return z
    sim.probe = probe
    live = Live(sim, s)
    r = live.touch(50.0, 80.0, 1.4)
    assert abs(r - 0.3) < 0.05 and live.felts == 2 and live.seeks == 1


def test_a_touch_in_the_air_feels_its_way_down():
    '''00:xx: re-touching from an air trip crept 0.07-0.25 mm a touch (LIT trips that early): after an air
    verdict the tip steps down feel_step at a time reading LIT until a step jumps (ground), then one short touch.'''
    s = Settings()
    sim = Sim(lambda x, y: 0.3, grid_mesh(lambda x, y: 0.0), s)
    real, trips = sim.probe, iter([3.0])    # one air trip 2.7 mm over the paper

    def probe(pre='', args='', lift=0.0):
        z = next(trips, None)
        if z is None:
            return real(pre, args, lift)
        sim.run(pre) if pre else None
        sim.g[2] = z - sim.off - sim.m.z(*sim.g[:2])
        return z
    sim.probe = probe
    live = Live(sim, s)
    r = live.touch(50.0, 80.0, 3.2)
    assert abs(r - 0.3) < 0.05 and live.seeks == 1
    assert sim.cmds.count('LIT_TARE') >= 3          # one at the start, one a mm


def test_a_pen_by_force_goes_down_to_its_grams_and_rides_at_them():
    # 2026-11-25: pens ride a force (pen_ride_g) as a knife's cut does: tared over the start, down to the grams,
    # then held in the band; the touches' model may sit deep (crept): the pen rides over it
    import io
    s, log = Settings(pen_ride_g=15.0, pen_ride_seg=5.0), io.StringIO()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, stiff=30.0)
    Live(sim, s, log=log).plot([{'tool': 'T4', 'call': 'T4', 'press': 0.07, 'dwell': 0.3,
                                 'paths': [[(26, 95), (46, 95)], [(30, 100), (30, 110), (40, 110)]]}])
    notes = [json.loads(x) for x in log.getvalue().splitlines()]
    anchors = [n for n in notes if n['kind'] == 'anchor']
    rides = [n for n in notes if n['kind'] == 'ride']
    assert len(anchors) == 2 and all(a['tripped'] and a['grams'] == pytest.approx(15, abs=2) for a in anchors)
    assert len(rides) == 2 and all(6 <= r['g'][0] and r['g'][2] <= 30 and r['redigs'] == 0 for r in rides)
    assert 'G4 P300' in sim.cmds
    assert sum('LIT_TARE' in c for c in sim.cmds) == 1              # the second stroke within pen_tare_every
    assert not any(n['kind'] == 'stroke' and n.get('pts', [[0]])[0][0] in (26, 30) for n in notes)


def test_a_pen_by_force_touches_once_near_then_draws_plain():
    # run 11: each fill line touched by force (~5 s a stroke); within pen_anchor_near of a touch, plain strokes
    import io
    s, log = Settings(pen_ride_g=10.0, pen_anchor_near=3.0), io.StringIO()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, stiff=30.0)
    lines = [[(30 + 0.4 * k, 95), (30 + 0.4 * k, 99)] for k in range(10)] + [[(50, 95), (50, 99)]]
    Live(sim, s, log=log).plot([{'tool': 'T4', 'call': 'T4', 'press': 0.07, 'paths': lines}])
    notes = [json.loads(x) for x in log.getvalue().splitlines()]
    kinds = [n['kind'] for n in notes if n['kind'] in ('ride', 'stroke')]
    assert kinds.count('ride') == 3 and kinds.count('stroke') == 8          # x 30, 33.2 (> 3 from 30), 50


def test_purge_circles_by_force_touch_down_then_plain():
    # 2026-11-25: straight purges starved the nib (it wets only the dragged side), and purges by press ran in the
    # air; circles, the press found by force there
    import io
    s, log = Settings(pen_ride_g=10.0, purge_loops=5, purge_r=1.2), io.StringIO()
    sim = Sim(bowl, grid_mesh(lambda x, y: 0.0), s, stiff=30.0)
    box = [76.0, 47.0, 102.0, 90.0]
    live = Live(sim, s, log=log)
    live.plot([{'tool': 'T4', 'call': 'T4', 'press': 0.07, 'purge': box, 'paths': [[(40, 95), (44, 95)]]}])
    notes = [json.loads(x) for x in log.getvalue().splitlines()]
    purges = [n for n in notes if n['kind'] == 'stroke' and n['pts'][0][0] > 70]
    assert len(purges) == s.purge_lines // 4 and live.purged == 2
    p = np.array(purges[0]['pts'])
    assert np.ptp(p[:, 0]) == pytest.approx(2.4, abs=0.01) and len(p) == 24 * 5 + 1 + 32 * s.purge_eights
    rides = [n for n in notes if n['kind'] == 'ride']
    assert sum(r['pts'][0][0] > 70 for r in rides) == 2       # each circle (3.2 apart > 3) touched down, then plain


def test_a_full_purge_wakes_the_nib_on_paper_first():
    # 2026-11-25 (user): on copper the ink took long to flow; long curvy strokes on paper first, then the
    # copper circles shed the excess. The paper lies 1.6 under the clad: touched once there, then by force.
    import io
    clad = lambda x, y: bowl(x, y) + (1.6 if x > 40 else 0.0)
    s, log = Settings(pen_ride_g=10.0, purge_loops=5, purge_r=1.2), io.StringIO()
    sim = Sim(clad, grid_mesh(lambda x, y: 0.0), s, stiff=30.0)
    box, paper = [76.0, 47.0, 102.0, 90.0], [5.0, 40.0, 30.0, 70.0]
    probed, real = [], sim.probe

    def probe(pre='', args='', lift=0.0):       # where the head really is at each PROBE
        if pre:
            sim.run(pre)
        probed.append(tuple(sim.g[:2]))
        return real('', args, lift)
    sim.probe = probe
    live = Live(sim, s, log=log)
    lines = [[(50 + k, 95), (50 + k, 99)] for k in range(3)]
    live.plot([{'tool': 'T4', 'call': 'T4', 'press': 0.07, 'purge': box, 'paper': paper, 'paths': lines},
               {'tool': 'T4@2', 'call': 'T4', 'press': 0.07, 'purge': box, 'paper': paper, 'paths': lines}])
    notes = [json.loads(x) for x in log.getvalue().splitlines()]
    papers = [n for n in notes if n['kind'] == 'paper']
    assert [p['loops'] for p in papers] == [3, 3, 3] and live.papered == 3   # paper_first (2) after the pick
    assert len({tuple(p['at']) for p in papers}) == 3                        # each in its own slot
    on_paper = [n for n in notes if n['kind'] == 'ride' and n['pts'][0][0] < 31]
    assert len(on_paper) == 3 and all(len(n['pts']) > 100 for n in on_paper)
    touches = [n for n in notes if n['kind'] == 'touch' and n['x'] < 31]
    assert len(touches) <= 3 * len(papers)                                    # three a slot, not scouted
    # run 15: paper_prime probed where the head was (the copper box) and drove the pen into it
    assert touches and all(any(math.dist(p, (n['x'], n['y'])) < 0.01 for p in probed) for n in touches)
    i = notes.index(on_paper[0])
    assert any(n['kind'] == 'stroke' and n['pts'][0][0] > 70 for n in notes[i:])    # copper circles after it
    assert not sim.drags and max(d for *_, d in sim.drawn) < 1.0             # drawn on the paper, not dug into it


@pytest.mark.crashes_ok
def test_the_crash_detector_sees_a_move_into_the_paper(no_crashes):
    '''a test of the tests (2026-12-09: they had checked results, never moves): a G1 that takes the tip under the
    paper is a crash, the same move tagged as a press (PRESS) or a drawing move isn't; nor is going up out of it'''
    from plot.live import PRESS
    sim = Sim(lambda x, y: 0.0, grid_mesh(lambda x, y: 0.0))
    sim.run('G90\nG1 Z2.000 F300\nG1 X50.000 Y90.000 F6000')
    sim.run(f'G1 Z-0.150 F300{PRESS}')         # a pen-down
    sim.run('G1 X60.000 Y90.000 F1500')         # drawing
    sim.run('G1 Z1.000 F300')
    assert not sim.crashes
    sim.run('G1 Z-0.400 F300')                  # down, untagged: a crash
    sim.run('G1 X70.000 Y90.000 F6000')         # a travel at it: a drag, no deeper: no second crash
    assert [c['under'] for c in sim.crashes] == [pytest.approx(0.4)] and sim.drags
