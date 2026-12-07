# The dock sim's checks: the geometry it reads from the STEP, the states it starts from, and the bench facts it
# has to keep reproducing. Needs build/ (fc_export.py, dock.features); skipped without it.
#   uv run pytest tests
import json

import numpy as np
import pytest

from dock.features import OUT

pytestmark = pytest.mark.skipif(not (OUT / 'features.json').exists(), reason='run python -m dock.features first')


def cam():
    t = np.load(OUT / 'cam.npz')
    return t['angles'], t['height']


def test_cam_has_its_slot_ramp_flat_and_detent():
    angles, h = cam()
    at = lambda a: h[np.argmin(abs(angles - a))]
    assert np.isinf(at(5)) or at(5) < at(20) - 1e-3          # in the slot: nothing to press on
    flat = at(75)
    assert abs(at(70) - flat) < 2e-5 and abs(at(80) - flat) < 2e-5
    assert 0.12e-3 < flat - at(90) < 0.18e-3                   # the 0.15 detent (Tool system: plate)
    assert at(30) < at(50) < flat                              # the ramp rises toward the flat
    assert abs(at(60) - at(120)) < 2e-5                        # symmetric about the detent


def test_the_k_pin_fits_the_slot_arms_by_a_tenth():
    f = json.loads((OUT / 'features.json').read_text())['slot_pin']
    assert abs(f['pin_top'] - 1.82e-3) < 0.05e-3 and abs(f['pin_bottom'] + 1.82e-3) < 0.05e-3


def test_a_docked_tool_rests_home():
    from dock.run import Sim
    s = Sim(start='docked').state()
    assert s['in_holder'] and s['tilt_deg'] < 0.5


def test_a_carried_tool_is_seated_and_clamped():
    from dock.run import Sim
    sim = Sim(start='carried')
    s = sim.state()
    assert s['seated'] and sim.cam.force > 0.5


@pytest.mark.parametrize('flow, act, kw, verdicts', [
    ('old_macro', 'pick', {}, {'ok'}),
    ('macro', 'return', {}, {'came_along', 'stuck', 'hung'}),          # 12-06: open 4.2 out, the tool comes back
    ('proposed', 'return', {}, {'ok'}),
    pytest.param('proposed', 'return', {'zc': 7.4, 'dx': 1.8}, {'ok'},  # 42 low: the ladder gets it out
                 marks=pytest.mark.xfail(reason="v2: the lift rung reads ~-40 g in the sim, bench -66 g: inside "
                                                "the holder rule's bracket (7/8 facts)", strict=False)),
])
def test_bench_facts(flow, act, kw, verdicts):
    from dock.atlas import Case, run_case
    assert run_case(Case(flow=flow, act=act, **kw))['verdict'] in verdicts
