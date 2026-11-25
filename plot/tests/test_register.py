# plot.register: a board put back on the bed, found by touch on its drilled holes (the sim: plot.xysim)
import math

from plot import register as rg
from plot.job import Placement
from plot.xysim import Pen, StripSim
from plot.xytouch import Strip

HOLES = [{'x': 12.16, 'y': 114.39, 'dia': 2.2}, {'x': 28.56, 'y': 46.8, 'dia': 2.2},
         {'x': 11.91, 'y': 75.7, 'dia': 1.5}]


def board(sx, sy, deg):
    th = math.radians(deg)
    c, s = math.cos(th), math.sin(th)
    true = [[c * h['x'] - s * h['y'] + sx, s * h['x'] + c * h['y'] + sy, h['dia'], 0.8] for h in HOLES]
    return true, StripSim(Strip(0.0, 0.0, squares=[], holes=true), Pen(needle=0.2, needle_len=1.5), top=0.5,
                          noise=0.003)


def test_holes_found_by_the_nib_dropping_in_and_the_move_fitted():
    '''A nib (no cone) on a board 0.6 mm and 0.5 deg off its marks: each hole within 0.02, the fit back.'''
    true, sim = board(-0.6, 0.35, 0.5)
    r = rg.find(rg.Finder(sim, guess=lambda x, y: 0.5), HOLES)
    for f, t in zip(r['found'], true):
        assert math.hypot(f['x'] - t[0], f['y'] - t[1]) < 0.02
    assert abs(r['fit']['rot'] - 0.5) < 0.02 and r['fit']['rms'] < 0.02


def test_the_cut_moves_with_the_board():
    '''moved(): a point of the drawing lands where the board's fit takes it.'''
    fit = rg.rigid([[h['x'], h['y']] for h in HOLES], [t[:2] for t in board(0.4, -0.2, -0.7)[0]])
    p = Placement(x=36.6, y=44.3, rotate=90)
    q = rg.moved(p, fit)
    a, b = p.apply([[3.0, 7.0]])[0], q.apply([[3.0, 7.0]])[0]
    th = math.radians(fit['rot'])
    want = (math.cos(th) * a[0] - math.sin(th) * a[1] + fit['tx'], math.sin(th) * a[0] + math.cos(th) * a[1] + fit['ty'])
    assert math.hypot(b[0] - want[0], b[1] - want[1]) < 1e-3


def test_far_apart_picks_the_widest_spread():
    assert sorted(rg.far_apart(HOLES, 2)) == [0, 1]


def test_drills_are_where_the_slicer_puts_them(tmp_path):
    # 2026-11-25: drills took the svg's y down as the object's y up: every hole mirrored
    from plot.job import Obj
    (tmp_path / 'b.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10mm" height="20mm" '
                                    'viewBox="0 0 10 20"><circle cx="3" cy="4" r="1.8" fill="#c83434"/>'
                                    '<circle cx="3" cy="4" r="0.75" fill="#ffffff"/></svg>')
    o = Obj(id='b', svg='b.svg', placement=Placement(x=100, y=50, rotate=90))
    (h,) = rg.drills(o, data=tmp_path)
    assert (h['x'], h['y'], h['dia']) == (100 - 16, 53, 1.5)        # local (3, 20 - 4), turned 90
