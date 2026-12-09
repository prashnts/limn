# uv run pytest plot/tests
import textwrap

import pytest

from plot.job import Job, Obj, Placement
from plot.profile import load_machine, load_tools


def svg_text(body, w=100, h=100):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}mm" height="{h}mm" viewBox="0 0 {w} {h}">'
            + textwrap.dedent(body) + '</svg>')


@pytest.fixture
def machine():
    return load_machine()


@pytest.fixture
def tools():
    return load_tools()


@pytest.fixture
def write_svg(tmp_path):
    def write(body, w=100, h=100, name='d.svg'):
        p = tmp_path / name
        p.write_text(svg_text(body, w, h))
        return p
    return write


@pytest.fixture
def job_of(tmp_path):
    '''A job of one SVG (mm units, 1 user unit = 1 mm) at (x, y).'''
    def make(svg_path, x=10, y=40, groups=None, **kw):
        obj = Obj(id='d', svg=str(svg_path), groups=groups or {}, placement=Placement(x=x, y=y), **kw)
        job = Job(objects=[obj])
        job._root = tmp_path
        return job
    return make


# Every test checks the moves, not only the results (2026-12-09: xytouch's side mode crashed a pen's tip into the
# strip 5+ times on the plotter while every test passed: they looked at offsets, never at where the tip went). Each
# simulator made in a test records its crashes (the tip under the surface along a move that isn't a probe); a test
# that made any fails, unless marked @pytest.mark.crashes_ok (one that shows a crash on purpose).
def pytest_configure(config):
    config.addinivalue_line('markers', 'crashes_ok: the test makes a simulator crash on purpose')


@pytest.fixture(autouse=True)
def no_crashes(request, monkeypatch):
    from plot import livesim, xysim
    made = []
    for cls in (xysim.StripSim, livesim.Sim):
        init = cls.__init__

        def track(self, *a, _init=init, **kw):
            _init(self, *a, **kw)
            made.append(self)
        monkeypatch.setattr(cls, '__init__', track)
    yield made
    if request.node.get_closest_marker('crashes_ok'):
        return
    crashes = [(type(sim).__name__, c) for sim in made for c in getattr(sim, 'crashes', [])]
    assert not crashes, f'{len(crashes)} crash(es) in the simulated moves: {crashes[:3]}'
