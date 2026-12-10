# uv run pytest ext/tests/test_motor_tune.py
import math

import fakes  # noqa: F401  (puts ext/ on the path)
from limn.motor_tune import (Segment, seg_end, seg_dist, shake_plan, move_plan, link_load, reach_in,
                             turn_bytes, RETURN_V, link_backlog, parse_notes, sing_points, excursion)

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


def _at(segs, t):
    '''Where a plan has its motor at time t.'''
    pos = 0.
    for g in segs:
        if t < g.t:
            break
        dt = t - g.t
        a = min(dt, g.accel_t)
        d = g.start_v * a + 0.5 * g.accel * a * a
        c = min(max(0., dt - g.accel_t), g.cruise_t)
        d += g.cruise_v * c
        b = min(max(0., dt - g.accel_t - g.cruise_t), g.decel_t)
        d += g.cruise_v * b - (0.5 * g.accel * b * b if g.accel else 0.)
        pos = g.start + g.dirn * d
    return pos


def test_the_motors_share_the_room():
    # fmart (2026-12-10): the melody's F#4 (59 mm/s, 1164 ms: 69 mm) turned back mid-note with 52 mm each;
    # the bass on B ran 7.5: given the rest, A plays it in one go and the head stays inside
    melody = [(293.7, 535, 65), (293.7, 670, 65), (415.3, 174, 5), (370., 1164, 65), (220., 1075, 5)]
    bass = [(146.8, 270, 180), (185., 270, 180), (220., 180, 120)] * 3
    reach = 52.
    b, lb = move_plan(bass, 0.16, reach, 3000.)
    a, la = move_plan(melody, 0.16, reach, 3000.)
    f_sharp = [g for g in a if 1.5 <= g.t < 2.7]
    assert len(f_sharp) == 2                                            # each its own: a turn mid-note
    room = 2 * reach - excursion(b)
    assert 5. < excursion(b) < 8. and room > 96.
    a, la = move_plan(melody, 0.16, room, 3000.)
    assert len([g for g in a if 1.5 <= g.t < 2.7]) == 1                 # shared: one run
    for i in range(int(max(la, lb) * 1000) + 1):
        pa, pb = _at(a, i / 1000.), _at(b, i / 1000.)
        assert abs(pa + pb) / 2 <= reach + 1e-6 and abs(pa - pb) / 2 <= reach + 1e-6
    assert excursion([]) == 0. and math.isclose(excursion(shake_plan([(440., 100, 0)], 0.08, 'tri')[0]), 0.08)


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


def test_a_short_high_chirp_queues_little_a_long_one_floods():
    per = turn_bytes('tri', 4)
    chirp = [(880., 120, 0)]                                            # 26 KB/s for 120 ms
    assert 0 < link_backlog([(chirp, per)], 13000.) < 2000.
    long = [(880., 2000, 0)]
    assert link_backlog([(long, per)], 13000.) > 20000.
    fmart_low = [(415.3, 174, 5), (370., 1164, 65)]                     # a tri melody near the link's pace
    assert link_backlog([(fmart_low, per)], 13000.) < 300.


def test_the_motif_notes():
    assert parse_notes('Eb4:1, G4:2,Bb3') == [(parse_notes('Eb4')[0][0], 1.), (parse_notes('G4')[0][0], 2.), (parse_notes('Bb3')[0][0], 1.)]
    assert round(parse_notes('Eb4')[0][0]) == 311
    for bad in ('R:1', 'Eb4:0', 'H4'):
        try:
            parse_notes(bad)
            assert False, bad
        except ValueError:
            pass


def _walk(start, points):
    prev, out = start, []
    for p, v in points:
        out.append((math.dist(prev, p), v))
        prev = p
    return out


def test_a_long_leg_travels_then_sings_into_its_stop():
    notes = parse_notes('Bb3:1,Eb4:1,G4:2')
    pts = sing_points((0., 0., 8.), (125., 0., 8.), 100., notes, 0.16, 0.16, 0.0025, 4.8)
    assert pts[-1][0] == (125., 0., 8.) and len(pts) == 4
    legs = _walk((0., 0., 8.), pts)
    assert legs[0][1] == 100.                                          # the way there at F
    for (d, v), (hz, beats) in zip(legs[1:], notes):
        assert math.isclose(v, hz * 0.16) and math.isclose(d / v, beats * 0.16)    # X alone: both motors at it
    assert sum(d for d, _ in legs) == 125.


def test_a_short_leg_is_all_motif_and_a_diagonal_runs_its_busy_motor():
    notes = parse_notes('Eb4:1,G4:1')
    pts = sing_points((100., 16., 8.), (100., 3., 8.), 108., notes, 0.16, 0.16, 0.0025, 4.8)
    legs = _walk((100., 16., 8.), pts)
    assert len(legs) == 2 and math.isclose(sum(d for d, _ in legs), 13.)     # no lead: the motif fills it
    diag = sing_points((0., 0., 8.), (30., 30., 8.), 100., parse_notes('G4:1'), 0.16, 0.16, 0.0025, 4.8)
    assert math.isclose(diag[-1][1] * math.sqrt(2), 392. * 0.16, rel_tol=1e-3)   # motor A at G4, B still


def test_z_legs_and_what_stays_plain():
    z = sing_points((125., 16., 7.), (125., 16., 9.2), 10., parse_notes('Bb6:9'), 0.16, 0.16, 0.0025, 4.8)
    assert len(z) == 1 and math.isclose(z[0][1], 1864.7 * 0.0025, rel_tol=1e-3)     # all of it at B6b's speed
    assert sing_points((0., 0., 7.), (0., 0., 9.), 10., parse_notes('C7'), 0.16, 0.16, 0.0025, 4.8) == [((0., 0., 9.), 10.)]
    assert sing_points((0., 0., 7.), (5., 0., 9.), 10., parse_notes('C4'), 0.16, 0.16, 0.0025, 4.8) == [((5., 0., 9.), 10.)]
    assert sing_points((1., 1., 7.), (1., 1., 7.), 10., parse_notes('C4'), 0.16, 0.16, 0.0025, 4.8) == [((1., 1., 7.), 10.)]
