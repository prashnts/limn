import math

import numpy as np
import pytest

from plot import knife
from plot.tools import Knife


def square(x0, y0, s):
    return np.array([(x0, y0, 0), (x0 + s, y0, 0), (x0 + s, y0 + s, 0), (x0, y0 + s, 0), (x0, y0, 0)], float)


def test_straight_line_runs_d_ahead():
    axis, at, _, h = knife.compensate(np.array([(0, 0, 0), (10, 0, 0)], float), 0.25)
    assert np.allclose(axis[:, :2], [(0.25, 0), (10.25, 0)])
    assert np.allclose(at, [0, 10]) and np.allclose(h, (1, 0))


def test_corner_circles_the_corner_point():
    pts = np.array([(0, 0, 0), (10, 0, 0), (10, 10, 0)], float)
    axis, at, _, h = knife.compensate(pts, 0.25)
    corner = axis[(at == 10)]
    # every axis point at the corner is d from it: the tip stays on the corner
    assert np.allclose(np.linalg.norm(corner[:, :2] - (10, 0), axis=1), 0.25)
    assert len(corner) >= 9                     # 90 degrees in 10 degree steps
    assert np.allclose(axis[-1, :2], (10, 10.25)) and np.allclose(h, (0, 1))


def test_soft_turn_no_arc():
    a = math.radians(10)
    pts = np.array([(0, 0, 0), (10, 0, 0), (10 + 10 * math.cos(a), 10 * math.sin(a), 0)], float)
    axis, at, _, _ = knife.compensate(pts, 0.25, swivel=15)
    assert len(axis) == 4


def test_heading_swivels_at_the_start():
    pts = np.array([(0, 0, 0), (0, 10, 0)], float)
    axis, at, _, _ = knife.compensate(pts, 0.25, heading=(1, 0))
    assert np.allclose(axis[0, :2], (0.25, 0))  # tip on the start, blade still pointing +x
    assert np.allclose(np.linalg.norm(axis[at == 0][:, :2], axis=1), 0.25)
    assert np.allclose(axis[-1, :2], (0, 10.25))


def test_closed_starts_on_longest_straight_and_overcuts():
    pts = np.array([(0, 0, 0), (30, 0, 0), (30, 5, 0), (0, 5, 0), (0, 0, 0)], float)
    out, ramp = knife.prepare(pts, ramp=2, overcut=1)
    assert ramp == 2
    assert np.allclose(out[0, :2], (15, 0)) or np.allclose(out[0, :2], (15, 5))
    run = np.linalg.norm(np.diff(out[:, :2], axis=0), axis=1).sum()
    assert run == pytest.approx(70 + 3)


def test_open_path_no_ramp():
    out, ramp = knife.prepare(np.array([(0, 0, 0), (5, 0, 0)], float), ramp=2, overcut=1)
    assert ramp == 0 and len(out) == 2


def test_open_path_goes_in_over_a_lead():
    t = Knife(id='T9', d=0.25, depth=0.2, passes=1, lead=1.5, score=0, avoid=[])
    (press, ((axis, lift),)), = knife.plan([np.array([(0, 0, 0), (5, 0, 0)], float)], t)
    assert np.allclose(axis[0, :2], (-1.5 + 0.25, 0)) and lift[0] == pytest.approx(press)
    assert lift[1] == pytest.approx(0) and np.allclose(axis[1, :2], (0.25, 0))    # full depth at its start


def test_order_inside_out():
    outer, hole, other = square(0, 0, 20), square(5, 5, 5), square(40, 0, 5)
    got = knife.order([outer, other, hole], start=(0, 0))
    at = {k: next(i for i, g in enumerate(got) if np.allclose(g, p)) for k, p in
          (('outer', outer), ('hole', hole), ('other', other))}
    assert at['hole'] < at['outer']             # the outer after its hole: it comes loose


def test_open_line_from_nearer_end():
    line = np.array([(10, 0, 0), (0, 0, 0)], float)
    got = knife.order([line], start=(-1, 0))
    assert np.allclose(got[0][0, :2], (0, 0))


def test_plan_passes_and_ramp_lift():
    t = Knife(id='T9', d=0.25, depth=0.3, passes=3, ramp=2, overcut=1, avoid=[])
    plan = knife.plan([square(0, 0, 10)], t)
    assert [p for p, _ in plan] == [0.02, 0.1, 0.2, 0.3]        # the light scoring pass first
    assert [knife.feed(t, k) for k in range(4)] == [1500, 600, 600, 600]
    press, ((cut, lift),) = plan[-1]
    assert len(cut) == len(lift) and (cut[:, 2] == 0).all()
    assert lift[0] == pytest.approx(press)      # the ramp starts at the touch
    assert lift[-1] == pytest.approx(0)         # full depth at the end
    assert (lift >= -1e-9).all() and (lift <= press + 1e-9).all()


def test_never_past_press_max():
    t = Knife(id='T9', depth=0.8, passes=2, press_max=0.45, score=0)
    assert [p for p, _ in knife.plan([square(0, 0, 10)], t)] == [0.225, 0.45]


def test_knife_ignores_fill_settings():
    t = Knife(id='T9', fill='hatch', small='skip', bleed=0.5)
    assert (t.fill, t.small, t.bleed, t.inks) == ('none', 'draw', 0.0, False)


KNIFE_TOOLS = '''
[T0]
kind = "pen"
name = "Black"
color = "#000000"
width = 0.4
press = 0.1

[T1]
kind = "knife"
name = "Knife 45"
color = "#ff00ff"
depth = 0.2
passes = 2
dx = 0.5
avoid = []
'''


def test_emit_cuts_outline_after_the_pens(write_svg, job_of, tmp_path):
    from plot.emit import plot
    from plot.job import Group
    (tmp_path / 'tk.toml').write_text(KNIFE_TOOLS)
    # a black square drawn, a filled red square over it cut (its outline, not hatched, not hiding the black)
    p = write_svg('''
        <rect x="10" y="10" width="20" height="20" fill="none" stroke="#000000" stroke-width="0.4"/>
        <rect x="15" y="15" width="20" height="20" fill="#ff0000"/>''')
    job = job_of(p, groups={'stroke #000000': Group(tool='T0'), 'fill #ff0000': Group(tool='T1')})
    job.tools = 'tk.toml'
    r, _ = plot(job)
    assert [s['tool'] for s in r.steps] == ['T0', 'T1', 'T1', 'T1']
    sc, a, b = r.steps[1:]
    assert (sc['press'], sc['feed'], a['feed']) == (0.02, 1500, 600)
    assert (a['press'], b['press'], a['pass'], b['pass']) == (0.1, 0.2, 2, 3)
    assert a['inks'] is False and a['dxy'] == (0.5, 0.0) and a['length_from'] == 4.0
    assert len(a['paths']) == 1 and len(a['paths'][0][0]) == 3     # x, y, lift
    cut = np.asarray(a['paths'][0])
    lo, hi = cut[:, :2].min(axis=0), cut[:, :2].max(axis=0)
    assert np.allclose(hi - lo, 20 + 2 * 0.25)                      # the outline, the arcs d past its corners
    black = np.asarray(r.steps[0]['paths'][0])
    assert len(black) >= 5 and np.ptp(black[:, 0]) == pytest.approx(20, abs=0.5)    # the black whole
    assert not [q for q in r.problems if 'ink' in q or 'UNSAFE' in q]
    assert r.gcode.index('pass 1') < r.gcode.index('pass 2')


def test_vernier_slices_into_ticks_and_slits(job_of, tmp_path):
    from plot.emit import plot
    from plot.job import Group
    (tmp_path / 'tk.toml').write_text(KNIFE_TOOLS.replace('dx = 0.5', ''))
    p = tmp_path / 'v.svg'
    p.write_text(knife.vernier_svg())
    job = job_of(p, groups={f'stroke {knife.PEN}': Group(tool='T0'), f'stroke {knife.CUT}': Group(tool='T1')})
    job.tools = 'tk.toml'
    r, _ = plot(job)
    pen, cut = r.steps[0], r.steps[1]
    assert len(pen['paths']) == 62 and len(cut['paths']) == 62
    # every slit 4 mm or more, the blade d ahead of it: one cut along it, a swivel at its start
    for c in cut['paths']:
        c = np.asarray(c)
        assert np.linalg.norm(c[-1, :2] - c[0, :2]) >= 4
    assert not [q for q in r.problems if 'UNSAFE' in q or 'small' in q]


def test_swivel_arcs_lifted_to_the_touch():
    t = Knife(id='T9', d=0.25, depth=0.2, passes=1, ramp=0, overcut=0, lead=0, score=0, avoid=[])
    (press, ((axis, lift),)), = knife.plan([np.array([(0, 0, 0), (10, 0, 0), (10, 10, 0)], float)], t)
    arc = np.isclose(np.linalg.norm(axis[:, :2] - (10, 0), axis=1), 0.25) & (lift > 0)
    assert arc.sum() == 8 and np.allclose(lift[arc], press)     # the 9 steps of 90 degrees, ends at depth
    assert lift[0] == 0 and lift[-1] == 0
    ts = t.model_copy(update={'score': 0.02})
    (_, ((a2, l2),)), = knife.plan([np.array([(0, 0, 0), (10, 0, 0), (10, 10, 0)], float)], ts)[-1:]
    arc2 = np.isclose(np.linalg.norm(a2[:, :2] - (10, 0), axis=1), 0.25) & (l2 > 0)
    assert np.allclose(l2[arc2], 0.2 - 0.02)                   # a score pass: corners at its depth
    t0 = t.model_copy(update={'swivel_lift': 0.0})
    assert (knife.plan([np.array([(0, 0, 0), (10, 0, 0), (10, 10, 0)], float)], t0)[0][1][0][1] == 0).all()


def _headings(p):
    d = np.diff(np.asarray(p)[:, :2], axis=0)
    d = d[np.linalg.norm(d, axis=1) > 1e-6]
    return np.degrees(np.arctan2(d[:, 1], d[:, 0]))


def test_avoids_plus_x_square_cut_back():
    runs = knife.avoiding(square(0, 0, 10), avoid=[0.0], cone=30)
    assert runs is not None and len(runs) == 2
    for pts, _ in runs:
        assert not (np.abs(_headings(pts)) <= 30).any()
    rev = next(p for p, _ in runs if np.allclose(_headings(p)[_headings(p) != 0][:1], 180) or (_headings(p) == 180).any())
    assert rev[:, 0].max() >= 10 and rev[:, 0].min() <= 0.3 - 1e-9    # the bottom edge, whole, and past its end
    total = sum(np.linalg.norm(np.diff(p[:, :2], axis=0), axis=1).sum() for p, _ in runs)
    assert total >= 40 + 0.3 - 1e-6                         # all four sides, the joins where they may go


def test_avoids_on_a_circle_and_none_on_a_diamond():
    a = np.linspace(0, 2 * np.pi, 73)
    circle = np.column_stack([5 * np.cos(a), 5 * np.sin(a), np.zeros(len(a))])
    runs = knife.avoiding(circle, avoid=[0.0], cone=30)
    for pts, _ in runs:
        assert not (np.abs(_headings(pts)) <= 30 - 1e-6).any()
    h = 3
    diamond = np.array([(0, -h, 0), (h, 0, 0), (0, h, 0), (-h, 0, 0), (0, -h, 0)], float)
    assert knife.avoiding(diamond, avoid=[0.0], cone=30) is None


def test_plan_never_cuts_plus_x():
    t = Knife(id='T9', d=0.5, depth=0.1, passes=2)
    for press, cuts in knife.plan([square(0, 0, 6)], t):
        for axis, lift in cuts:
            step = np.diff(axis[:, :2], axis=0)
            long = np.linalg.norm(step, axis=1) > 0.2      # not the swivel arcs' steps (the blade turning on the spot)
            h = np.degrees(np.arctan2(step[long, 1], step[long, 0]))
            assert not (np.abs(h) <= 25).any()


def test_a_line_cut_backwards_still_goes_in_over_a_lead():
    (pts, ramp), = knife.avoiding(np.array([(0, 0, 0), (5, 0, 0)], float), [0.0], 30, lead=1.5)
    assert ramp == 1.5 and np.allclose(pts[0, :2], (6.5, 0)) and np.allclose(pts[-1, :2], (0, 0))
