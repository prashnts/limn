# plot.xytouch against plot.xysim: a turned, shifted strip with wavy rims, pens of other cones
import math

import pytest

from plot.live import PlotError
from plot.xysim import Pen, StripSim
from plot.xytouch import Settings, Strip, Touch, fit_v, interp, measure, offsets, survey

TRUE = dict(x=111.7, y=96.4, rot=0.6)       # the strip as built
PLACED = dict(x=112.0, y=96.0)              # where the user said it is


def setup(pen=None, wobble=0.015, **kw):
    true, nominal = Strip(**TRUE), Strip(**PLACED)
    sim = StripSim(true, pen or Pen(), wobble=wobble, **kw)
    return sim, nominal


def surveyed(**kw):
    sim, strip = setup(**kw)
    res = survey(Touch(sim, strip))
    return strip, res


def test_fit_v_exact():
    pts = [(1 + 0.4 * math.cos(a), 2 + 0.4 * math.sin(a), 0.5 + 1.3 * 0.4) for a in range(8)] + [(1.05, 2, 0.565)]
    x, y, zc, g, rms = fit_v(pts, (1.1, 1.9))
    assert (x, y, zc, g) == pytest.approx((1, 2, 0.5, 1.3), abs=1e-6)
    assert rms < 1e-6


def test_interp_carries_on():
    assert interp(-3.0, [-2.5, 0.0, 2.5], [1.0, 0.0, 0.0]) == pytest.approx(1.2)
    assert interp(1.25, [-2.5, 0.0, 2.5], [1.0, 0.0, 2.0]) == pytest.approx(1.0)


def test_survey_finds_the_pose():
    strip, res = surveyed(wobble=0.0)   # wavy rims: the centre is only as good as the middle lane
    assert strip.x == pytest.approx(TRUE['x'], abs=0.004)
    assert strip.y == pytest.approx(TRUE['y'], abs=0.004)
    assert strip.rot == pytest.approx(TRUE['rot'], abs=0.03)
    for i, (u, v, *_) in enumerate(strip.holes):
        assert strip.found[str(i)] == pytest.approx(Strip(**TRUE).at(u, v), abs=0.006)
    assert strip.found['s1'] == pytest.approx(Strip(**TRUE).at(11.0, 0.0), abs=0.004)     # B
    assert res['cone_r'] == pytest.approx(0.6, abs=0.01)     # Stabilo-like: 1 mm per mm at 0.6 deep


def test_survey_lanes_hold_the_wobble():
    strip, _ = surveyed(wobble=0.03)
    spread = max(max(c) - min(c) for ck in strip.corr.values() for c in ck.values())
    assert 0.02 < spread < 0.09              # up to 2 x wobble, and the noise


@pytest.mark.parametrize('tool', [41, 43, 45])
def test_offsets_other_pen_other_lane(tool):
    strip, _ = surveyed()
    ref_sim = StripSim(Strip(**TRUE), Pen(), wobble=0.015, seed=2)
    ref = measure(Touch(ref_sim, strip), 43, holes=[0, 1], squares=[1])
    pen = Pen(ox=0.31, oy=-0.17, dz=0.9, cone=0.7)     # a slimmer cone, a shorter pen
    sim = StripSim(Strip(**TRUE), pen, wobble=0.015, seed=3)
    res = measure(Touch(sim, strip), tool, holes=[0, 1], squares=[1])
    off = offsets(res, ref)
    assert off['a'] == pytest.approx((0.31, -0.17), abs=0.008)
    assert off['s1'] == pytest.approx((0.31, -0.17), abs=0.008)
    assert off['0'] == pytest.approx((0.31, -0.17), abs=0.008)
    assert off['1'] == pytest.approx((0.31, -0.17), abs=0.008)
    assert off['dz'] == pytest.approx(0.9, abs=0.005)
    assert res['cone_r'] == pytest.approx(0.6 * 0.7, abs=0.01)
    assert res['touches'] < 170


def test_thin_pen_falls_into_the_big_hole():
    strip, _ = surveyed()
    sim = StripSim(Strip(**TRUE), Pen(cone=1.0, r_max=1.0), wobble=0.015)     # holes r 1.09 .. 1.55
    res = measure(Touch(sim, strip), 42, holes=[0, 2])
    assert 'x' in res['holes']['0']
    assert 'floor' in res['holes']['2']['error']


def test_no_ramp_is_an_error():
    sim, strip = setup()
    strip.x += 3.0                  # placed 3 mm off: the touches find no rim where it should be
    t = Touch(sim, strip)
    t.find_top()
    with pytest.raises(PlotError):
        t.rim('+x', 0.0)


def test_xy_moves_only_over_the_top():
    sim, strip = setup()
    survey(Touch(sim, strip))
    assert min(sim.xy_at) >= sim.top + 0.79       # never sideways into a rim
    assert sim.g[2] == pytest.approx(6.0)         # left at safe_z


@pytest.mark.parametrize('rn', [0.15, 0.25])
def test_needle_tip_by_the_drop(rn):
    # a Micron-like tip (flat end, no cone at the bottom) against a Stabilo reference: rims by the drop
    strip, _ = surveyed()
    ref = measure(Touch(StripSim(Strip(**TRUE), Pen(), wobble=0.015, seed=2), strip), 43, squares=[1])
    sim = StripSim(Strip(**TRUE), Pen(ox=0.31, oy=-0.17, dz=0.9, needle=rn), wobble=0.015, seed=3)
    res = measure(Touch(sim, strip, tip=rn), 42, holes=[0], squares=[1])
    off = offsets(res, ref)
    assert off['a'] == pytest.approx((0.31, -0.17), abs=0.008)
    assert off['s1'] == pytest.approx((0.31, -0.17), abs=0.008)
    assert res['cone_r'] == pytest.approx(rn, abs=0.01)         # the drop: its radius
    assert 'cone' in res['holes']['0']['error']
    assert res['touches'] < 100


def test_steep_ramp_is_bisected():
    '''2026-11-17 A5 frame: the Stabilo's ramp ~3:1 (1.26 deep over 0.4 mm): the fixed steps went
    back and forth over it; the bracket is bisected.'''
    strip, res = surveyed(pen=Pen(cone=0.33, r_max=0.6))
    assert (strip.x, strip.y) == pytest.approx((TRUE['x'], TRUE['y']), abs=0.01)
    assert strip.rot == pytest.approx(TRUE['rot'], abs=0.2)     # the lanes' corr take the rest


def test_short_ramp_window():
    '''A nib ramp 0.3 deep (window 0.1-0.4): the aims spread over it, not all at its middle.'''
    sim, strip = setup(pen=Pen(cone=0.7, r_max=0.3))
    t = Touch(sim, strip, Settings(window=(0.1, 0.4), depth0=0.25))
    res = survey(t)
    assert (strip.x, strip.y) == pytest.approx((TRUE['x'], TRUE['y']), abs=0.01)


def test_tag_is_the_opposite_of_where_the_tip_lands():
    from plot.xytouch import mean_offset, tag_write
    off = {'a': (0.53, -0.08), 's1': (0.45, -0.12), 'dz': 0.9, '0': (9.0, 9.0)}   # holes don't count
    assert mean_offset(off) == (0.49, -0.1)
    assert tag_write(mean_offset(off)) == 'TOOL_TAG_WRITE DX=-0.49 DY=0.10'


def needle_pair(prior_shift=0.05):
    '''A surveyed strip, a Micron-like pen measured once, then again moved by prior_shift.'''
    strip, _ = surveyed()
    pen = dict(ox=0.2, oy=-0.1, dz=0.9, needle=0.15)
    first = measure(Touch(StripSim(Strip(**TRUE), Pen(**pen), wobble=0.015, seed=7), strip, tip=0.15), 42)
    pen['ox'] += prior_shift
    return strip, first, pen


def test_needle_moves_go_with_the_probe():
    '''11-19: 5 requests a touch (~0.25 s each); the moves now go with the PROBE: 2.'''
    strip, first, pen = needle_pair()
    sim = StripSim(Strip(**TRUE), Pen(**pen), wobble=0.015, seed=3)
    res = measure(Touch(sim, strip, tip=0.15), 42)
    assert sim.requests <= 2 * res['touches'] + 2
    assert min(sim.xy_at) >= sim.top + 0.29       # sideways only over the top
    assert res['rims']['-1.25'].keys() == {'+x', '-x', '+y', '-y'}


@pytest.mark.parametrize('shift', [0.05, 0.4])
def test_prior_finds_the_rims_sooner(shift):
    strip, first, pen = needle_pair(shift)
    runs = {}
    for name, prior in [('cold', None), ('prior', first)]:
        sim = StripSim(Strip(**TRUE), Pen(**pen), wobble=0.015, seed=3)
        runs[name] = measure(Touch(sim, strip, tip=0.15, prior=prior), 42), sim.clock
    (cold, t_cold), (warm, t_warm) = runs['cold'], runs['prior']
    assert warm['a'] == pytest.approx(cold['a'], abs=0.01)
    assert warm['a'][0] - first['a'][0] == pytest.approx(-shift, abs=0.01)   # a tip landing +X finds it at -X
    assert warm['touches'] < cold['touches'] and t_warm < t_cold
    if shift < 0.1:
        assert warm['touches'] <= 24


def test_prior_of_another_kind_is_ignored():
    strip, first, pen = needle_pair()
    sim = StripSim(Strip(**TRUE), Pen(), wobble=0.015, seed=3)
    assert Touch(sim, strip, prior=first).prior == {}       # a cone pen: the needle's rims mean nothing


def test_needle_on_a_ramp_is_cut_where_it_crosses():
    '''11-19 red Micron: past its flat end the depth climbs 0.25 -> 0.48 over 0.4 mm: the crossing
    is interpolated, not bisected to the noise.'''
    strip, _ = surveyed()
    ref = measure(Touch(StripSim(Strip(**TRUE), Pen(), wobble=0.015, seed=2), strip), 43)
    pen = Pen(ox=0.31, oy=-0.17, dz=0.9, needle=0.15, needle_len=0.2, cone=0.5)
    res = measure(Touch(StripSim(Strip(**TRUE), pen, wobble=0.015, seed=3), strip, tip=0.15), 42)
    assert offsets(res, ref)['a'] == pytest.approx((0.31, -0.17), abs=0.012)
    assert res['touches'] <= 34


def test_each_pen_touches_the_top_in_its_lane():
    # 11-19: every pen's top touch landed on the same spot, on the others' ink
    strip, _ = surveyed()
    at = {}
    for holder in (41, 45):
        sim = StripSim(Strip(**TRUE), Pen(needle=0.15), wobble=0.015, seed=holder)
        t = Touch(sim, strip, tip=0.15)
        moves = []
        run = sim.run
        sim.run = lambda script, counted=True: (moves.append(script), run(script, counted))[1]
        t.find_top(strip.lanes[strip.lane(holder)])
        at[holder] = [ln for sc in moves for ln in sc.splitlines() if ' X' in ln][-1]
    assert at[41] != at[45]


@pytest.mark.parametrize('same', [False, True])
def test_side_mode_a_fat_pen_after_a_needle(same):
    # 2026-11-19: the Stabilo in a holder a Micron was measured in started its side probes on the walls
    # (contacts after 0.07-0.4 mm) and drew 1.3 mm off. Another pen's rims: further in; a contact right
    # at the start: again from further in. Same pen ox/oy: the same centre
    # (a pen 1 mm off the Micron, with a flank of 0.95 mm: a probe started on the wall echoes the prior)
    strip, first, pen = needle_pair(0.0)
    prior = first if same else {k: v for k, v in first.items() if k != 'top'}
    fat = Pen(**dict(pen, needle=0.95, ox=pen['ox'] + 1.0, oy=pen['oy'] - 0.6))
    ref = measure(Touch(StripSim(Strip(**TRUE), Pen(**dict(pen, needle=0.95, ox=pen['ox'] + 1.0, oy=pen['oy'] - 0.6)),
                                 wobble=0.015, seed=5), strip, Settings(mode='drop'), tip=0.3), 42)
    res = measure(Touch(StripSim(Strip(**TRUE), fat, wobble=0.015, seed=3), strip, Settings(mode='side'),
                        tip=0.3, prior=prior), 42)
    assert res['a'] == pytest.approx(ref['a'], abs=0.05)       # where its drops put it
    assert math.dist(res['a'], first['a']) > 0.9               # not the Micron's echoed


def test_side_mode_a_thin_pen_after_a_fat_one():
    # 2026-11-19: a Lumocolor after a Stabilo's rims found no wall in 1.9 mm (another pen: off either way)
    strip, first, pen = needle_pair(0.0)
    fat = measure(Touch(StripSim(Strip(**TRUE), Pen(**dict(pen, needle=0.95)), wobble=0.015, seed=5), strip,
                        Settings(mode='side'), tip=0.3), 42)
    prior = {k: v for k, v in fat.items() if k != 'top'}
    res = measure(Touch(StripSim(Strip(**TRUE), Pen(**dict(pen, needle=0.1)), wobble=0.015, seed=3), strip,
                        Settings(mode='side'), tip=0.3, prior=prior), 42)
    assert res['a'] == pytest.approx(fat['a'], abs=0.05)


def test_a_drop_search_stays_on_the_square():
    # 2026-11-19: a fat pen never dropped past `drop` and walked off the strip (X99 -> X147)
    strip, first, pen = needle_pair(0.0)
    sim = StripSim(Strip(**TRUE), Pen(**dict(pen, needle=0.0, cone=0.3, r_max=4.0)), wobble=0.0, seed=3)
    t = Touch(sim, strip, Settings(drop=5.0), tip=0.3)
    with pytest.raises(PlotError, match='no drop within the square'):
        measure(t, 42)


@pytest.mark.parametrize('ox, oy', [(1.0, -0.6), (0.6, 0.5)])
def test_side_mode_a_cone_nib_lowered_near_a_wall(ox, oy):
    # 2026-11-19: the Stabilo's X rims read a 1.09 mm nib, its Y ones 0.53, and it drew 0.5 mm off: lowered
    # onto a rim's edge, its drag tripped the probe early. A cone, off a Micron's prior: landing and
    # round-nib checks; it must land where its own drops put it
    strip, first, pen = needle_pair(0.0)
    prior = {k: v for k, v in first.items() if k != 'top'}
    cone = dict(pen, needle=0.0, cone=3.0, r_max=1.8, ox=pen['ox'] + ox, oy=pen['oy'] + oy)     # it lands on rims
    ref = measure(Touch(StripSim(Strip(**TRUE), Pen(**cone), wobble=0.015, seed=5), strip, Settings(mode='drop', drop=0.8),
                        tip=0.3), 42)
    sim = StripSim(Strip(**TRUE), Pen(**cone), wobble=0.015, seed=3)
    res = measure(Touch(sim, strip, Settings(mode='side'), tip=0.3, prior=prior), 42)
    assert res['a'] == pytest.approx(ref['a'], abs=0.05)


def test_round_nib_check_redoes_the_axis_with_the_bigger_radius():
    # the Stabilo's rims on 2026-11-19 (d0, mm): X read a 1.09 mm nib, Y 0.53. The X pair again, further in
    strip, first, pen = needle_pair(0.0)
    t = Touch(StripSim(Strip(**TRUE), Pen(**pen)), strip, Settings(mode='side'), tip=0.3)
    first_pass = {'+x': 1.8233, '-x': 0.3567, '+y': 0.537, '-y': 0.533}
    again = {'+x': 1.21, '-x': -0.15}
    calls = []

    def side(rim, lane, k=0, c=None, more=0.0):
        calls.append((rim, more))
        return (again[rim] if more else first_pass[rim]), None, []
    t.side = side
    (x, y), r, d, raw = t.centre(strip.lane(42))
    assert [c for c in calls if c[1]] == [('+x', 0.6), ('-x', 0.6)]
    assert raw['+x'] == 1.21 and raw['-x'] == -0.15 and raw['+y'] == 0.537


def test_side_mode_by_probe_xy():
    # 2026-11-19: PROBE_XY's sideways touch for the rims, against the drops, same pen
    strip, first, pen = needle_pair(0.0)
    sim = StripSim(Strip(**TRUE), Pen(**pen), wobble=0.015, seed=3)
    res = measure(Touch(sim, strip, Settings(mode='side'), tip=0.15, prior=first), 42)
    assert res['a'] == pytest.approx(first['a'], abs=0.02)
    assert res['touches'] <= 12     # top (2-3) + 4 sideways, each after a touch at its start (no blind lowering)


@pytest.mark.parametrize('ox, oy', [(-4.34, -0.2), (3.6, 2.1), (0.4, -3.2)])
def test_a_far_off_pen_is_located_first(ox, oy):
    # 2026-11-20: a Posca in an old holder landed 4.34 mm off in X: no rim near where it should be. The
    # square is found by lines of drop touches (B and the holes read deeper), then measured from there
    strip, _ = surveyed()
    ref = measure(Touch(StripSim(Strip(**TRUE), Pen(needle=0.25), wobble=0.015, seed=2), strip, tip=0.25), 42)
    far = Touch(StripSim(Strip(**TRUE), Pen(ox=ox, oy=oy, dz=0.4, needle=0.35), wobble=0.015, seed=4), strip, tip=0.35)
    res = measure(far, 45)
    assert res.get('located')
    assert offsets(res, ref)['a'] == pytest.approx((ox, oy), abs=0.01)


def test_a_pen_found_nowhere_is_an_error():
    sim = StripSim(Strip(**TRUE), Pen(ox=9.0, needle=0.35), wobble=0.015)
    strip, _ = surveyed()
    with pytest.raises(PlotError):
        measure(Touch(sim, strip, tip=0.35), 45)


# 2026-12-08 cards: moving sideways at 2 mm/s the cell read sd 0.9 g (peaks 3-5 g), and PROBE_XY's plain 2 g
# tripped in the air: 41 of 57 side contacts had no force held after the stop (LIT's logs). Since 12-09 it holds
# 2 g for 30 ms and goes on past a stop nothing holds (xysim: held=True; the one before: held=False)
def noisy(pen, rate, held=True, seed=3):
    sim = StripSim(Strip(**TRUE), Pen(**pen), wobble=0.015, seed=seed)
    sim.air_per_mm, sim.held = rate, held
    return sim


@pytest.mark.parametrize('seed', range(5))
def test_side_mode_goes_on_past_trips_in_the_air(seed):
    strip, first, pen = needle_pair(0.0)
    sim = noisy(pen, 1.0, seed=seed)
    res = measure(Touch(sim, strip, Settings(mode='side'), tip=0.15, prior=first), 42)
    assert sim.xy_air > 0                                       # it met the noise
    assert res['a'] == pytest.approx(first['a'], abs=0.02)


def test_side_mode_the_old_probe_took_air_for_walls():
    # the same noise with the trip taken for the contact: centres off by up to ~1 mm, as on the cards
    strip, first, pen = needle_pair(0.0)
    errs = []
    for seed in range(5):
        try:
            res = measure(Touch(noisy(pen, 1.0, held=False, seed=seed), strip, Settings(mode='side'), tip=0.15,
                                prior=first), 42)
            errs.append(math.dist(res['a'], first['a']))
        except PlotError:
            errs.append(math.inf)
    assert max(errs) > 0.2


@pytest.mark.parametrize('ox, oy', [(1.5, -0.3), (-1.9, 0.4), (0.3, 1.7)])
def test_side_mode_a_posca_off_the_reference(ox, oy):
    # 12-08: the Posca landed ~1.5 mm off the other pens in X. From their rims its far rim lay past a probe's
    # reach (No trigger, then the drop: its valve nib gives under a touch), and the noise stopped it short of
    # the wall. Now: on sideways in the pocket, past the air trips
    import io
    import json
    strip, first, pen = needle_pair(0.0)
    prior = {k: v for k, v in first.items() if k != 'top'}     # the reference's rims: another pen's
    posca = dict(pen, needle=0.35, ox=pen['ox'] + ox, oy=pen['oy'] + oy, dz=0.4)
    log = io.StringIO()
    res = measure(Touch(noisy(posca, 0.5), strip, Settings(mode='side'), tip=0.35, prior=prior, log=log), 42)
    kinds = [json.loads(ln)['kind'] for ln in log.getvalue().splitlines()]
    assert 'drop' not in kinds and 'located' not in kinds       # every rim by PROBE_XY
    assert offsets(res, first)['a'] == pytest.approx((ox, oy), abs=0.02)


# 2026-12-09, on the plotter: the side mode lowered the pen blind to side_depth at starts it only guessed were in the
# pocket, and a Micron's tip crashed into the strip 5+ times; every test above passed (they checked results, never
# moves). Now every test fails on a crash (conftest.py), and these sweep what the plotter met: pens far off, unknown
# or wrong priors, longer pens, touches made late by Z play.
WRONG = {'rims': {'-1.25': {'+x': 0.39, '-x': -0.29, '+y': 0.17, '-y': -0.23}}, 'tip': 0.15, 'top': None}


@pytest.mark.parametrize('prior', ['none', 'other', 'wrong'])
@pytest.mark.parametrize('ox, oy', [(0, 0), (2, 0), (-3, 1), (0, -3.5)])
@pytest.mark.parametrize('shape', [dict(needle=0.15), dict(needle=0.35), dict(needle=0.0, cone=1.0, r_max=1.8)])
@pytest.mark.parametrize('dz, late', [(0.9, 0.0), (1.8, 0.2), (2.5, 0.0), (3.5, 0.1)])
def test_side_mode_never_crashes_the_tip(prior, ox, oy, shape, dz, late, no_crashes):
    strip, first, pen = needle_pair(0.0)
    priors = {'none': None, 'other': {k: v for k, v in first.items() if k != 'top'},
              'wrong': dict(first, **{**WRONG, 'top': first['top'] - 0.6})}     # its top 0.6 too low
    sim = StripSim(Strip(**TRUE), Pen(**dict(pen, ox=pen['ox'] + ox, oy=pen['oy'] + oy, dz=dz, **shape)),
                   wobble=0.015, seed=3, late=late)
    try:
        res = measure(Touch(sim, strip, Settings(mode='side'), tip=0.3, prior=priors[prior]), 42)
    except PlotError as e:
        assert 'refused' not in str(e)          # the algorithm never asks for a move the checker refuses
        res = None
    assert not sim.crashes                      # (the fixture checks it too)
    if res is not None and not late:
        assert math.dist(res['a'], (first['a'][0] - ox, first['a'][1] - oy)) < 0.05


def test_the_move_checker_refuses_going_under_the_top_but_by_probes():
    strip, first, pen = needle_pair(0.0)
    sim = StripSim(Strip(**TRUE), Pen(**pen), wobble=0.015, seed=3)
    t = Touch(sim, strip, Settings(mode='side'), tip=0.15)
    t.find_top(-1.25)
    x, y = strip.at(4.0 - 1.0, -1.25)          # 1 mm inside A's +x rim: over the pocket
    with pytest.raises(PlotError, match='refused'):
        t.go(x, y, t.top - 0.4)                 # 12-09's move: down to side_depth, blind
    t.go(x, y, t.over(0.8))                     # over the top: fine
    with pytest.raises(PlotError, match='refused'):
        t.go(x + 0.5, y, t.top_hi + 0.1)        # sideways under the clearance
    assert t.pocket(x, y) > 1.0                 # down there by a touch from over it, then up to the depth
    assert not sim.crashes


@pytest.mark.crashes_ok
def test_the_crash_detector_sees_a_blind_lowering(no_crashes):
    '''a test of the tests: a G1 into the strip's top is a crash; going up out of it, or a PROBE, isn't'''
    strip, first, pen = needle_pair(0.0)
    sim = StripSim(Strip(**TRUE), Pen(**pen), wobble=0.015, seed=3)
    x, y = strip.at(0.0, -6.5)                  # on the top, by the lanes
    sim.run(f'G1 X{x:.3f} Y{y:.3f} Z{sim.top + pen["dz"] + 1.0:.3f}')
    sim.probe()
    assert not sim.crashes
    sim.run(f'G1 Z{sim.top + pen["dz"] - 0.4:.3f}')       # the tip (dz under the head's z) 0.4 into the top
    sim.run(f'G1 Z{sim.top + 2.0:.3f}')
    assert len(sim.crashes) == 1 and sim.crashes[0]['under'] == pytest.approx(0.4, abs=0.01)
