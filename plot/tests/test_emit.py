# G-code: travels, z limits, placement, tools and the preview
import numpy as np
import pytest

from plot.emit import plot
from plot.job import Group, Placement, SurfaceSpec
from plot.preview import DRAW, TRAVEL, parse, render_svg, stats
from plot.profile import load_machine, load_tools
from plot.slicer import Cache
from plot.tools import REGISTRY, Tool

RED = {'stroke #ff0000': Group(tool='T3')}


def moves(gcode, cmd=None):
    out = []
    for line in gcode.splitlines():
        w = line.split()
        if w and w[0] in ('G0', 'G1') and (cmd is None or w[0] == cmd):
            out.append((w[0], {k[0]: float(k[1:]) for k in w[1:]}))
    return out


def zs(gcode, cmd):
    return [p['Z'] for c, p in moves(gcode, cmd) if 'Z' in p]


def test_structure_and_heights(write_svg, job_of):
    # Two short strokes 5mm apart, and a third 60mm away
    p = write_svg('''
        <path d="M10 10 H20 M25 10 H35 M95 10 H96" stroke="#ff0000" stroke-width="0.5" fill="none"/>''')
    r, _ = plot(job_of(p, groups=RED))
    g = r.gcode
    lines = [l for l in g.splitlines() if l and not l.startswith(';')]
    assert lines[:6] == ['LAZY_HOME', 'PLOT_START EXT=3', '_CLEAR_OFFSETS HOME=1', 'T3',
                         'TOOL_PREPARE CALIBRATE=auto PRIME=0', '_APPLY_OFFSETS HOME=1 MESH=lrt_paper']
    assert lines[-1] == 'PLOT_END'
    m, pen = load_machine(), load_tools()['T3']
    down = m.z_touch - pen.press
    assert all(z == pytest.approx(down) for z in zs(g, 'G1'))     # its press past touch
    travel = zs(g, 'G0')
    hop = m.z_touch + m.play.clear + m.play.extra((0, 0), pen.press)      # the profile's play, measured or not
    assert pytest.approx(hop) in travel              # the short hop: up the press, the clearance, the play
    assert m.z_travel in travel                      # the long travel
    assert max(travel) <= m.z_max
    assert not r.problems
    assert r.stats['tools']['T3']['strokes'] == 3
    assert r.stats['draw_mm'] == pytest.approx(21, abs=1e-3)


def test_travel_goes_up_before_and_down_after(write_svg, job_of):
    p = write_svg('<path d="M10 10 H20 M80 10 H90" stroke="#ff0000" stroke-width="0.5" fill="none"/>')
    g = plot(job_of(p, groups=RED))[0].gcode
    seq = moves(g)
    # Every XY travel happens at or above the travel height it needs: no XY move at pen height
    z = None
    for cmd, pr in seq:
        if 'Z' in pr and not ('X' in pr or 'Y' in pr):
            z = pr['Z']
        elif cmd == 'G0':
            assert z is None or z >= load_tools()['T3'].lift()


def test_z_limits_are_configurable(write_svg, job_of):
    p = write_svg('<path d="M10 10 H20 M80 10 H90" stroke="#ff0000" stroke-width="0.5" fill="none"/>')
    job = job_of(p, groups=RED)
    job.machine_overrides = {'z_travel': 4, 'z_max': 4.5}
    r, _ = plot(job)
    assert max(zs(r.gcode, 'G0')) == 4
    assert not r.problems
    # A pen that needs more than the limits allow is clamped, and it's a problem
    job.machine_overrides = {'z_max': 1.5}           # under the pen's hop
    r, _ = plot(job)
    assert max(zs(r.gcode, 'G0') + zs(r.gcode, 'G1')) <= 1.5
    assert any('z_max' in p or 'limits' in p for p in r.problems)
    job.machine_overrides = {'z_min': 1.5}
    r, _ = plot(job)
    assert min(zs(r.gcode, 'G1')) == 1.5
    assert any('limits' in p for p in r.problems)


def test_zones(write_svg, job_of, tmp_path):
    p = write_svg('<path d="M0 100 H1 M60 100 H61" stroke="#ff0000" stroke-width="0.5" fill="none"/>')
    job = job_of(p, x=20, y=100, groups=RED)
    # A clip in the way: the travel over it goes clearance above its top
    job.machine_overrides = {'zones': [{'name': 'clip', 'rect': [40, 95, 45, 105], 'z': 5.5}]}
    g = plot(job)[0].gcode
    assert 6.5 in zs(g, 'G0')
    job.machine_overrides = {'zones': [{'name': 'clip', 'rect': [40, 95, 45, 105], 'z': 6.5}]}
    assert any('over z_max' in p for p in plot(job)[0].problems)
    job.machine_overrides = {'zones': [{'name': 'holders', 'rect': [40, 95, 45, 105]}]}
    assert any('crosses holders' in p for p in plot(job)[0].problems)


def test_draw_area(write_svg, job_of):
    p = write_svg('<path d="M0 100 H50" stroke="#ff0000" stroke-width="0.5" fill="none"/>')
    r, _ = plot(job_of(p, x=80, y=100, groups=RED))
    assert any('outside the draw area' in p for p in r.problems)


def test_moving_doesnt_slice_again(write_svg, job_of):
    p = write_svg('<path d="M10 10 H20 V30" stroke="#ff0000" stroke-width="0.5" fill="none"/>')
    job = job_of(p, x=10, y=40, groups=RED)
    cache = Cache()
    a, _ = plot(job, cache)
    job.objects[0].placement = Placement(x=105, y=50, rotate=90)      # still on the paper
    b, _ = plot(job, cache)
    assert cache.slices == 1
    sa, sb = parse(a.gcode), parse(b.gcode)
    da, db = sa.segs[sa.kind == DRAW], sb.segs[sb.kind == DRAW]
    assert len(da) == len(db) == 2
    assert np.hypot(*(da[:, 3:5] - da[:, :2]).T).sum() == pytest.approx(np.hypot(*(db[:, 3:5] - db[:, :2]).T).sum())
    # Anything but the placement slices again
    job.objects[0].groups = {'stroke #ff0000': Group(tool='T4')}
    plot(job, cache)
    assert cache.slices == 2


def test_rotation_is_about_the_origin():
    pl = Placement(x=10, y=20, rotate=90)
    assert pl.apply([[1, 0, 0]])[0].tolist() == pytest.approx([10, 21, 0])
    assert pl.local(pl.apply([[3, 4, 0]]))[0].tolist() == pytest.approx([3, 4, 0])


def test_tool_kinds(write_svg, job_of, tmp_path):
    (tmp_path / 'kinds').mkdir()
    (tmp_path / 'kinds' / 'marker.py').write_text('''
from plot.tools import Pen, kind

@kind('test-marker')
class Marker(Pen):
    press: float = 0.2

    def down(self, ctx, z):
        return z + self.z_down - self.press
''')
    (tmp_path / 'tools.toml').write_text('''
plugins = ["kinds/marker.py"]
[T0]
kind = "pencil"
width = 0.3
wear = 100
[T1]
kind = "laser"
focus = 4
power = 99
[T2]
kind = "brush"
width = 1
reload_every = 30
well = [100, 20]
well_z = 0.5
dips = 1
[T3]
kind = "test-marker"
press = 0.3
''')
    body = '<path d="M10 10 H50" stroke="{}" stroke-width="0.2" fill="none"/>'
    p = write_svg(''.join(body.format(c).replace('M10 10', f'M10 {10 + 10 * i}')
                          for i, c in enumerate(['#000000', '#ff6a00', '#0000ff', '#00ff00'])))
    groups = {'stroke #000000': Group(tool='T0'), 'stroke #ff6a00': Group(tool='T1'),
              'stroke #0000ff': Group(tool='T2'), 'stroke #00ff00': Group(tool='T3')}
    job = job_of(p, groups=groups)
    job.tools = str(tmp_path / 'tools.toml')
    assert load_tools(job.tools)['T3'].__class__.__name__ == 'Marker'
    g = plot(job)[0].gcode
    blocks = dict(zip(['T0', 'T1', 'T2', 'T3'], g.split('\n; --- ')[1:]))
    # pencil: lower as it draws
    z0 = zs(blocks['T0'], 'G1')
    assert z0[0] == 1 and z0[-1] < 1
    # laser: at its focus, on while drawing
    assert 'M3 S99' in blocks['T1'] and 'M5' in blocks['T1']
    assert set(zs(blocks['T1'], 'G1')) <= {4.0}
    sim = parse(g)
    # brush: 40mm with a dip every 30: to the well twice
    well = [pr for c, pr in moves(blocks['T2'], 'G0') if pr.get('X') == 100 and pr.get('Y') == 20]
    assert len(well) == 2 and 0.5 in zs(blocks['T2'], 'G1')
    # the hand-written kind
    assert zs(blocks['T3'], 'G1') and all(z == pytest.approx(0.7) for z in zs(blocks['T3'], 'G1'))


def test_unknown_kind():
    from plot.tools import resolve
    with pytest.raises(ValueError, match='no tool kind'):
        resolve('crayon')


def test_heightmap_object(write_svg, job_of, tmp_path):
    # A bump 3mm high under the middle of a 40mm line: the pen follows it,
    # and the travels go over it
    z = np.zeros((11, 41))
    z[:, 18:23] = 3.0
    np.save(tmp_path / 'bump.npy', z)
    p = write_svg('<path d="M0 50 H40 M0 45 H40" stroke="#ff0000" stroke-width="0.5" fill="none"/>', w=40, h=100)
    job = job_of(p, x=20, y=40, groups=RED,
                 surface=SurfaceSpec(kind='heightmap', path='bump.npy', origin=(0, 45), pitch=1))
    r, _ = plot(job)
    down = zs(r.gcode, 'G1')
    assert min(down) == 1 and max(down) == pytest.approx(4)
    sim = parse(r.gcode)
    trav = sim.segs[(sim.kind == TRAVEL) & (np.abs(sim.segs[:, 0] - sim.segs[:, 3]) > 1)]
    for s in trav:
        if 38 <= min(s[0], s[3]) <= 43 or min(s[0], s[3]) < 40 < max(s[0], s[3]):
            assert s[2] >= 4        # over the bump, clear of it


def off_paper_lows(machine, gcode):
    """Moves of the G-code (read back) that touch off the paper under safe_z."""
    x0, y0, x1, y1 = machine.draw_area
    on = lambda x, y: x0 - 1e-6 <= x <= x1 + 1e-6 and y0 - 1e-6 <= y <= y1 + 1e-6
    sim = parse(gcode)
    return [s for s in sim.segs if not np.isnan(s[[0, 1, 3, 4]]).any()
            and not (on(s[0], s[1]) and on(s[3], s[4])) and min(s[2], s[5]) < machine.safe_z - 1e-9]


def test_off_the_paper_the_pen_stays_over_safe_z(write_svg, job_of):
    p = write_svg('<path d="M10 10 H20 M80 10 H90" stroke="#ff0000" stroke-width="0.5" fill="none"/>')
    job = job_of(p, groups=RED)
    job.machine_overrides = {'park': [150, 100, 7]}     # the tool comes from off the paper
    r, _ = plot(job)
    m = load_machine(overrides=job.machine_overrides)
    assert not r.unsafe and off_paper_lows(m, r.gcode) == []
    seq = moves(r.gcode)
    first_xy = next(pr for c, pr in seq if 'X' in pr)
    assert 'Z' not in first_xy or first_xy['Z'] >= m.safe_z   # across at 7, down only on the paper
    # Tool limits under safe_z don't take it lower off the paper
    job.tool_overrides = {'T3': {'z_max': 3}}
    r, _ = plot(job)
    assert not r.unsafe and off_paper_lows(m, r.gcode) == [] and any('limits' in p for p in r.problems)


def test_drawing_off_the_paper_is_clipped(write_svg, job_of):
    p = write_svg('<path d="M0 100 H50" stroke="#ff0000" stroke-width="0.5" fill="none"/>')
    job = job_of(p, x=80, y=100, groups=RED)
    r, _ = plot(job)
    m = load_machine()
    drawn = parse(r.gcode).segs[parse(r.gcode).kind == DRAW]
    assert drawn[:, [0, 3]].max() == pytest.approx(m.draw_area[2]) and drawn[:, [0, 3]].min() == pytest.approx(80)
    assert any('only the part on the paper' in p for p in r.problems)
    assert not r.unsafe and off_paper_lows(m, r.gcode) == []


def test_clip():
    from plot.emit import clip
    rect = (0, 0, 10, 10)
    a = np.array([[-5, 5, 0], [5, 5, 1], [15, 5, 2], [15, 8, 2], [5, 8, 3]], float)
    parts = clip(a, rect)
    assert [p[:, :2].tolist() for p in parts] == [[[0, 5], [5, 5], [10, 5]], [[10, 8], [5, 8]]]
    assert parts[0][0, 2] == pytest.approx(0.5)             # z along the cut segment
    assert clip(np.array([[20, 20, 0], [30, 30, 0]], float), rect) == []
    assert len(clip(np.array([[1, 1, 0], [2, 2, 0]], float), rect)) == 1


def test_unsafe_moves_are_caught():
    from plot.emit import unsafe
    from plot.gcode import Writer
    m = load_machine()
    g = Writer()
    g.at(50, 100, 7)
    g.rapid(x=150, y=100)                                   # off the paper at 7: fine
    assert unsafe(m, g.moves) == []
    g.line(z=0.5)                                           # down off the paper: not
    assert 'under safe_z' in unsafe(m, g.moves)[0]
    g = Writer()
    g.raw('T0')
    g.rapid(z=2)                                            # after a macro: where is it?
    assert 'not known' in unsafe(m, g.moves)[0]


def test_render_has_bed_art_and_tools(write_svg, job_of, machine, tools):
    p = write_svg('<path d="M10 10 H20" stroke="#ff0000" stroke-width="0.5" fill="none"/>')
    g = plot(job_of(p, groups=RED))[0].gcode
    out = render_svg(parse(g), machine, tools)
    assert 'data:image/svg+xml;base64,' in out
    assert 'stroke="#fb0207" stroke-width="0.5"' in out


def test_order_improves_and_keeps_every_path():
    from plot.order import improve, join, length, order
    rng = np.random.default_rng(1)
    paths = [np.array([p, p + rng.normal(0, 1, 2)]) for p in rng.uniform(0, 100, (300, 2))]

    def travel(ps):
        pos, t = np.zeros(2), 0.0
        for p in ps:
            t += np.hypot(*(p[0] - pos))
            pos = p[-1]
        return t
    g = order(paths)
    im = improve(g, (0, 0), 2.0)
    assert travel(im) < travel(g)
    assert len(im) == len(paths) and length(im) == pytest.approx(length(paths))
    ends = lambda ps: sorted(tuple(np.round(np.sort(p[[0, -1]], axis=0).ravel(), 9)) for p in ps)
    assert ends(im) == ends(paths)          # the same paths, some the other way round


def test_link_small_gaps_only():
    from plot.order import join
    a, b, c = (np.array([[0, 0, 0], [10, 0, 0]], float), np.array([[10.2, 0, 0], [20, 0, 0]], float),
               np.array([[21, 0, 0], [30, 0, 0]], float))
    out = join([a, b, c], link=0.25)
    assert len(out) == 2 and out[0][-1, 0] == 20        # down across 0.2, up for 1


def test_z_moves_in_a_row_are_one():
    from plot.gcode import Writer
    g = Writer()
    g.at(0, 0, 1)
    g.rapid(z=1.8, f=300)
    g.rapid(z=2.5, f=300)
    g.rapid(x=20, f=7800)
    g.rapid(z=1.8, f=300)
    g.rapid(z=1, f=300)         # down and up again: nothing
    assert g.lines == ['G0 Z2.5 F300', 'G0 X20 F7800', 'G0 Z1 F300']


def test_reach_keeps_tool_offsets_inside_the_axes(write_svg, job_of):
    # BED_5's paper starts at X0; a tool with dx -2.54 can't draw at X2 (Klipper: out of range)
    from plot.profile import load_machine
    m = load_machine(overrides={'bed_id': 'BED_5'})
    assert m.draw_area[0] == m.travel_area[0] + m.tool_max_dxy
    p = write_svg('<path d="M0 100 H20" stroke="#ff0000" stroke-width="0.5" fill="none"/>')
    job = job_of(p, x=2, y=100, groups=RED)
    job.machine_overrides = {'bed_id': 'BED_5'}
    r, _ = plot(job)
    assert any('outside the draw area' in p for p in r.problems)
    assert not any('travel limits' in p for p in r.problems)     # clipped to the paper: nothing at X2
    assert parse(r.gcode).segs[parse(r.gcode).kind == DRAW][:, [0, 3]].min() == pytest.approx(m.draw_area[0])
    job.objects[0].placement = Placement(x=6, y=100)
    assert not plot(job)[0].problems


def test_press_and_the_play(write_svg, job_of):
    """Pen-down is z_touch less the press; after a stroke the pen rises its press,
    the clearance, and what the play adds there: more where it was measured to."""
    from plot.profile import Play
    p = write_svg('<path d="M10 10 H20 M25 10 H35 M10 60 H20 M25 60 H35" stroke="#ff0000" stroke-width="0.5" fill="none"/>')
    job = job_of(p, x=10, y=40, groups=RED)
    # the play measured: little near y 60 (placed at y 40 + (100 - 10)), much near y 110
    job.machine_overrides = {'play': {'clear': 0.5, 'spots': [(30, 130, 0.0), (30, 80, 2.0)], 'max': 3.0}}
    job.tool_overrides = {'T3': {'press': 0.3}}
    r, _ = plot(job)
    m = load_machine(overrides=job.machine_overrides)
    assert all(z == pytest.approx(m.z_touch - 0.3) for z in zs(r.gcode, 'G1'))
    hops = sorted(set(zs(r.gcode, 'G0')))
    low, high = m.z_touch + 0.5 + 0.0, m.z_touch + 0.5 + 0.6        # extra: 0 x 0.3 and 2 x 0.3
    assert any(abs(h - low) < 0.1 for h in hops) and any(abs(h - high) < 0.1 for h in hops), hops
    assert Play(spots=[(0, 0, 1.0)], max=0.2).extra((50, 50), 0.5) == 0.2    # never over max


def test_press_variants_draw_with_their_tool(write_svg, job_of):
    """A colour mapped to T3@0.1 (mm) or T3@20g (the pen's force curve) is T3 at that press: drawn
    right after T3, no tool change, press_max still holds; the start gets the drawing's mesh box."""
    p = write_svg('<path d="M10 10 H20" stroke="#ff0000" stroke-width="0.5" fill="none"/>'
                  '<path d="M10 20 H20" stroke="#00ff00" stroke-width="0.5" fill="none"/>'
                  '<path d="M10 30 H20" stroke="#0000ff" stroke-width="0.5" fill="none"/>')
    groups = {'stroke #ff0000': Group(tool='T3'), 'stroke #00ff00': Group(tool='T3@0.1'),
              'stroke #0000ff': Group(tool='T3@20g')}
    job = job_of(p, x=10, y=40, groups=groups)
    job.tool_overrides = {'T3': {'force': [(0.0, 5.0), (0.1, 25.0)]}}
    job.machine_overrides = {'start': 'MESH {mesh_min} {mesh_max} {mesh_count} {mesh_center}'}
    r, _ = plot(job)
    m = load_machine(overrides=job.machine_overrides)
    downs = sorted(set(round(z, 4) for z in zs(r.gcode, 'G1')))
    # 20 g on (0, 5)..(0.1, 25): 0.075; T3's own 0.2; 0.1
    assert downs == pytest.approx(sorted([m.z_touch - 0.2, m.z_touch - 0.1, m.z_touch - 0.075]))
    assert r.gcode.count('; --- T3 ') == 1 and '; --- T3@0.075: press 0.075' not in r.gcode
    assert '; tool T3@0.1' in r.gcode and '; tool T3@20g' in r.gcode
    assert r.stats['tool_changes'] <= 1
    line = next(ln for ln in r.gcode.splitlines() if ln.startswith('MESH '))
    _, lo, hi, n, c = line.split(' ', 4)
    (x0, y0), (x1, y1) = ([float(v) for v in xy.split(',')] for xy in (lo, hi))
    ax0, ay0, ax1, ay1 = m.draw_area
    assert ax0 <= x0 <= 20 - 3 + 1e-6 and 30 + 3 - 1e-6 <= x1 <= ax1 and ay0 <= y0 < y1 <= ay1    # 3 mm round it
    assert n == '4,4' and c.startswith('X')
    job.objects[0].groups['stroke #0000ff'] = Group(tool='T3@0.9')    # over press_max 0.4: 0.4 it is
    r, _ = plot(job)
    assert min(zs(r.gcode, 'G1')) == pytest.approx(m.z_touch - 0.4)
    assert any('press_max' in p or 'at most' in p for p in r.problems)


def test_fineliners_are_never_driven_hard(write_svg, job_of):
    from plot.profile import load_pens
    for key, pen in load_pens().items():
        if pen.get('kind', 'pen') == 'camera':
            continue
        if pen.get('kind') == 'knife':          # its passes go down to depth, never past press_max
            from plot.tools import Knife
            assert pen['depth'] <= Knife(id='k', **{k: v for k, v in pen.items() if k not in ('short', 'name', 'kind')}).press_max, key
            continue
        assert pen['press'] <= pen['press_max'], key
        if key.startswith(('mic', 'std')):
            assert pen['press_max'] <= 0.25, key
    p = write_svg('<path d="M10 10 H20" stroke="#ff0000" stroke-width="0.5" fill="none"/>')
    job = job_of(p, groups=RED)
    job.tool_overrides = {'T3': {'press': 0.9}}
    r, _ = plot(job)
    m, pen = load_machine(), load_tools()['T3']
    assert all(z == pytest.approx(m.z_touch - pen.press_max) for z in zs(r.gcode, 'G1'))
    assert any('at most' in q for q in r.problems)
    job.tool_overrides = {'T3': {'press_max': 2}}
    with pytest.raises(ValueError, match='press_max'):
        plot(job)


def test_a_laser_never_touches():
    from plot.tools import REGISTRY
    laser = REGISTRY['laser'](id='T9', focus=5)
    assert not laser.touches and laser.lift(None, (10, 10)) == 5


def test_many_paths_are_ordered_through_a_grid_as_through_all_of_them():
    from plot import order
    rng = np.random.default_rng(1)
    paths = [np.array([a, a + rng.normal(0, 0.3, 2)]) for a in rng.uniform(0, 100, (3000, 2))]
    order.GRID, old = 10 ** 9, order.GRID
    try:
        exact = order.order(paths)
    finally:
        order.GRID = old
    fast = order.order(paths)
    assert order.GRID < len(paths)
    assert all(np.array_equal(a, b) for a, b in zip(exact, fast))


# Pens of the plan (job.pens): T5 on, drawn by a holder's pen of the same kind and colour, or
# swapped into a holder by hand once its own pen is done
TAGS = {'41': {'name': 'Micron Green', 'pen': 'mic-01', 'color': '#1e7b45', 'dx': 0, 'dy': 0, 'dz': 1},
        '42': {'name': 'Micron Red', 'pen': 'mic-01', 'color': '#c8102e', 'dx': 0, 'dy': 0, 'dz': 1},
        '43': {'name': 'Micron Purple', 'pen': 'mic-01', 'color': '#6a2c8f', 'dx': 0, 'dy': 0, 'dz': 1},
        '44': {'name': 'Micron Blue', 'pen': 'mic-01', 'color': '#1f4aa8', 'dx': 0, 'dy': 0, 'dz': 1},
        '45': {'name': 'Stabilo Blue', 'pen': 'stb-88', 'color': '#3a4fb8', 'dx': 0, 'dy': 0, 'dz': 1}}
FOUR = '''<path d="M10 10 H20" stroke="#1e7b45" stroke-width="0.3" fill="none"/>
    <path d="M10 20 H20" stroke="#c8102e" stroke-width="0.3" fill="none"/>
    <path d="M10 30 H20" stroke="#e8651a" stroke-width="0.3" fill="none"/>
    <path d="M10 40 H20" stroke="#1f4aa9" stroke-width="0.3" fill="none"/>'''


def plan_job(job_of, write_svg, pens, **groups):
    job = job_of(write_svg(FOUR), groups={f'stroke {c}': Group(tool=t) for c, t in groups.items()})
    job.pens = pens
    return job


def test_a_plan_pen_a_holder_has_is_drawn_by_it(write_svg, job_of):
    from plot.job import PlanPen
    job = plan_job(job_of, write_svg, {'T5': PlanPen(pen='mic-01', color='#1f4aa8')},
                   **{'#1e7b45': 'T0', '#1f4aa9': 'T5', '#c8102e': 'skip', '#e8651a': 'skip'})
    job.objects[0].groups = {k: (Group() if v.tool == 'skip' else v) for k, v in job.objects[0].groups.items()}
    r, _ = plot(job, tags=TAGS)
    assert [s['tool'] for s in r.plan if s['kind'] == 'tool'] == ['T0', 'T3']       # T5 is T3: no swap
    assert next(s for s in r.plan if s.get('tool') == 'T3')['aliases'] == ['T5']
    assert 'TOOL_SWAP' not in r.gcode and r.stats['swaps'] == 0


def test_a_plan_pen_is_swapped_in_after_the_holders_pen(write_svg, job_of):
    from plot.job import PlanPen
    job = plan_job(job_of, write_svg, {'T5': PlanPen(pen='mic-01', color='#e8651a', holder=41)},
                   **{'#1e7b45': 'T0', '#c8102e': 'T1', '#e8651a': 'T5', '#1f4aa9': 'T3'})
    job.tool_order = ['T5', 'T0', 'T1', 'T3']               # asked first: it still waits for T0
    r, _ = plot(job, tags=TAGS)
    kinds = [(s['kind'], s.get('tool')) for s in r.plan]
    assert kinds.index(('tool', 'T0')) < kinds.index(('swap', 'T5')) < kinds.index(('tool', 'T5'))
    swap = next(s for s in r.plan if s['kind'] == 'swap')
    assert (swap['holder'], swap['out']) == (41, 'T0')
    lines = r.gcode.splitlines()
    i = lines.index('TOOL_SWAP T=41 PEN=mic-01 COLOR=e8651a NAME="Micron 01 Orange"')
    assert lines[i - 1] == 'UNDOCK' and 'T0' in lines[i + 1:i + 5]           # then picked up from holder 41
    assert r.stats['swaps'] == 1 and set(r.stats['tools']) == {'T0', 'T1', 'T3', 'T5'}
    sim = parse(r.gcode)
    assert sim.tools[sim.tool[sim.kind == DRAW][-1]] in ('T5', 'T3')     # the preview tells T5 from T0


def test_a_plan_pen_goes_into_a_holder_this_plot_doesnt_use(write_svg, job_of):
    from plot.job import PlanPen
    job = plan_job(job_of, write_svg, {'T5': PlanPen(pen='mic-01', color='#e8651a', calibrate=True)},
                   **{'#1e7b45': 'T0', '#c8102e': 'T1', '#e8651a': 'T5', '#1f4aa9': 'T3'})
    r, _ = plot(job, tags=TAGS)
    swap = next(s for s in r.plan if s['kind'] == 'swap')
    assert swap['holder'] == 43                             # T2's: not drawn here
    assert 'CALIBRATE=1' in r.gcode and 'TOOL_PREPARE CALIBRATE=1 PRIME=0' in r.gcode


def test_plan_pens_follow_the_holders(write_svg, job_of):
    from plot.emit import load
    from plot.job import Job, PlanPen
    with pytest.raises(ValueError):
        load(Job(pens={'T2': PlanPen(pen='mic-01')}))
    m, tools = load(Job(pens={'T5': PlanPen(pen='mic-01', color='#e8651a')}))
    t = tools['T5']
    assert (t.name, t.width, t.source, t.alias, t.swap) == ('Micron 01 Orange', 0.25, 'plan', None, None)


def test_priming_is_asked_of_each_pen(write_svg, job_of):
    p = write_svg('<path d="M10 10 H20" stroke="#ff0000" stroke-width="0.5" fill="none"/>')
    job = job_of(p, groups=RED)
    job.machine_overrides = {'prime': True}
    r, _ = plot(job)
    assert 'TOOL_PREPARE CALIBRATE=auto PRIME=1' in r.gcode and next(s for s in r.plan if s['kind'] == 'tool')['prime']


def test_light_inks_plot_first_unless_the_order_is_asked_for(write_svg, job_of):
    # A light green fill with black text over it (a line font: it cuts nothing): the felt green
    # must go down first, or it smears the black
    from plot.job import PlanPen
    job = plan_job(job_of, write_svg, {'T5': PlanPen(pen='mic-01', color='#1b1b1b', holder=41),
                                       'T7': PlanPen(pen='stb-88', color='#8ccc3c', holder=42)},
                   **{'#1e7b45': 'T7', '#c8102e': 'T5', '#e8651a': 'T0', '#1f4aa9': 'T1'})
    r, _ = plot(job, tags=TAGS)
    tools = [s['tool'] for s in r.plan if s['kind'] == 'tool']
    assert tools.index('T7') < tools.index('T5')
    job.tool_order = ['T5', 'T7', 'T0', 'T1']               # asked for: the swaps still wait for their holders
    r, _ = plot(job, tags=TAGS)
    tools = [s['tool'] for s in r.plan if s['kind'] == 'tool']
    assert tools.index('T5') < tools.index('T7') and tools.index('T0') < tools.index('T5')


def test_the_a5_frame_notch_is_not_drawn_on():
    from plot.emit import _on_paper
    from plot.job import Placement
    m, problems = load_machine(), []                    # no bed id: BED_A5, its touch strip's notch
    out = _on_paper(m, 'o', 'T3', [np.array([[60, 160, 0], [120, 160, 0], [120, 100, 0]], float)], Placement(), problems)
    assert [p[:, :2].round(2).tolist() for p in out] == [[[120, 148.42], [120, 100]]]     # the purge band left of it too
    out = _on_paper(m, 'o', 'T3', [np.array([[30, 140, 0], [30, 160, 0]], float)], Placement(), [])
    assert [p[:, :2].round(2).tolist() for p in out] == [[[30, 140], [30, 150]]]
    assert problems


def test_a_camera_fit_moves_what_is_plotted_not_the_drawing(write_svg, job_of):
    '''2026-12-10: the job's camera fit (marks found on the print) goes on every drawing as it is plotted; the
    placement stays as designed, off: as designed.'''
    import math
    from plot.job import CameraFit
    def drawn(job):         # every drawing move's end, XY carried over from the moves before
        at, out = [None, None], []
        for c, q in moves(plot(job)[0].gcode):
            at = [q.get('X', at[0]), q.get('Y', at[1])]
            if c == 'G1' and ('X' in q or 'Y' in q):
                out.append(tuple(at))
        return out
    p = write_svg('<path d="M10 10 H40 V30" stroke="#ff0000" stroke-width="0.5" fill="none"/>')
    job = job_of(p, groups=RED)
    plain = drawn(job)
    th, s = math.radians(0.5), 1.004
    m = [[s * math.cos(th), -s * math.sin(th), 1.2], [s * math.sin(th), s * math.cos(th), -0.8]]
    job.fit = CameraFit(matrix=m, n=4)
    fitted = drawn(job)
    want = [(m[0][0] * x + m[0][1] * y + m[0][2], m[1][0] * x + m[1][1] * y + m[1][2]) for x, y in plain]
    assert len(fitted) == len(plain) and np.allclose(fitted, want, atol=2e-3)
    assert job.objects[0].placement == Placement(x=10, y=40)
    job.fit_on = False
    assert drawn(job) == plain
