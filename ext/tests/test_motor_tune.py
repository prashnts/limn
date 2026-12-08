# uv run pytest ext/tests/test_motor_tune.py
import math

import fakes  # noqa: F401  (puts ext/ on the path)
from limn.motor_tune import (Segment, seg_end, seg_dist, shake_plan, move_plan, link_load, reach_in,
                             turn_bytes, RETURN_V)

STEP = 0.01


def _ordered(segs):
    for a, b in zip(segs, segs[1:]):
        assert seg_end(a) <= b.t + 1e-9, (a, b)


def _positions(segs):
    '''Each segment's start as planned vs. where the ones before it left the motor.'''
    pos = 0.
    for g in segs:
        assert math.isclose(g.start, pos, abs_tol=1e-9), (g, pos)
        pos += seg_dist(g)
    return pos


def test_a_shake_ends_where_it_began_on_time():
    for wave in ('sine', 'tri'):
        segs, length = shake_plan([(440., 300, 20), (0., 100, 0), (220., 500, 0)], 4 * STEP, wave)
        assert math.isclose(length, 0.92)
        _ordered(segs)
        assert abs(_positions(segs)) < 1e-12
        assert all(-1e-12 <= p <= 4 * STEP + 1e-12 for g in segs for p in (g.start, g.start + seg_dist(g)))
        a4 = [g for g in segs if g.t < 0.32]
        assert len(a4) == 264 and seg_end(a4[-1]) <= 0.32 + 1e-9      # 132 periods of A4 in 300 ms
        assert math.isclose(segs[len(a4)].t, 0.42)                     # the rest, then A3


def test_the_waves():
    tri = shake_plan([(250., 4, 0)], 4 * STEP, 'tri')[0][0]
    assert tri.accel == 0 and math.isclose(tri.cruise_v, 0.04 / 0.002) and tri.cruise_t == 0.002
    sine = shake_plan([(250., 4, 0)], 4 * STEP, 'sine')[0][0]
    assert sine.start_v == 0 and sine.accel_t == sine.decel_t == 0.001 and sine.cruise_t == 0
    assert math.isclose(seg_dist(sine), 0.04)                         # out the whole amplitude, at rest at the turn


def test_a_note_too_short_for_a_period_is_left_out():
    segs, length = shake_plan([(100., 5, 0), (100., 25, 0)], STEP, 'tri')
    assert math.isclose(length, 0.03) and len(segs) == 4 and segs[0].t == 0.005    # 2 periods of the 2nd


def test_a_move_tune_stays_inside_and_comes_back():
    notes = [(587.3, 535, 65), (587.3, 535, 65), (493.9, 265, 5), (740., 1164, 65), (440., 1075, 5)]
    segs, length = move_plan(notes, 0.16, 50., 3000.)
    _ordered(segs)
    pos, worst = 0., 0.
    for g in segs:
        pos += seg_dist(g)
        worst = max(worst, abs(pos), abs(g.start))
    assert abs(pos) < 1e-9 and worst <= 50. + 1e-9
    assert segs[-1].cruise_v <= RETURN_V                               # the way back, slow
    fs = [g for g in segs if g.t < 1.]
    assert math.isclose(fs[0].cruise_v, 587.3 * 0.16)                  # D5 at its full-step speed
    assert fs[0].dirn == 1 and fs[1].dirn == -1                         # each note back toward the start
    long = [g for g in segs if 1.47 <= g.t < 2.63]
    assert len(long) == 2 and long[0].dirn != long[1].dirn             # F#5, 138 mm in 1.16 s: turns once


def test_a_note_that_cannot_fit_is_refused():
    try:
        move_plan([(800., 60000, 0)], 0.16, 10., 3000.)
        assert False
    except ValueError as e:
        assert '+-10 mm' in str(e)


def test_the_link_load_adds_the_voices_that_overlap():
    a = [(440., 500, 0), (220., 500, 0)]
    b = [(0., 400, 0), (110., 600, 0)]
    per = turn_bytes('tri', 4)
    assert link_load([(a, per), (b, per)]) == 2 * 440 * per + 2 * 110 * per
    assert turn_bytes('sine', 4) > per                                 # a sine's uneven steps: more messages
    assert link_load([]) == 0.                                         # moved voices: not counted


def test_the_reach_keeps_the_diamond_inside():
    assert reach_in((57., 88., 8.), (5, 5, 110, 172)) == 52.
    assert reach_in((107., 88., 8.), (5, 5, 110, 172)) == 3.


def test_a_slow_motor_keeps_its_speed():
    try:
        move_plan([(2500., 100, 0)], 0.0025, 1., 100., return_v=1., v_max=4.)        # Z: 6.25 mm/s
        assert False
    except ValueError as e:
        assert 'over' in str(e)
    segs, _ = move_plan([(440., 300, 0)], 0.0025, 1., 100., return_v=1., v_max=4.)
    assert segs[-1].cruise_v <= 1. and abs(sum(seg_dist(g) for g in segs)) < 1e-9     # back slowly
