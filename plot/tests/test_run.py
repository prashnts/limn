# Runs: programs, swaps while another pen draws, trouble, restarts (plot/run.py, plot/live.py)
import json
import math
import threading
import time
import urllib.error
from types import SimpleNamespace

import pytest

from plot.job import ProgramStep as P
from plot.live import Live, PlotError, Settings, big_a, job_steps, place, program_steps
from plot.livesim import Sim, grid_mesh
from plot.run import Run, classify


def bowl(x, y):
    return 0.0


def sim(**kw):
    s = Settings()
    return Sim(bowl, grid_mesh(lambda x, y: 0.0), s, pens={'T1': 0.0, 'T2': 0.4}, **kw), s


def steps():
    return [{'tool': 'T1', 'base': 'T1', 'call': 'T1', 'holder': 41, 'paths': big_a(), 'kind': 'pen', 'z': 0.0},
            {'tool': 'T2', 'base': 'T2', 'call': 'T2', 'holder': 42, 'paths': place(big_a(), (28, 62)), 'kind': 'pen', 'z': 0.0},
            {'tool': 'T5', 'base': 'T5', 'call': 'T1', 'holder': 41, 'swap': 41, 'name': 'Red', 'pen': 'x', 'color': '#ff0000',
             'paths': place(big_a(), (30, 64)), 'kind': 'pen', 'z': 0.0}]


def test_program_orders_passes_and_pauses():
    out = program_steps(steps()[:2], [P(tool='T2'), P(kind='pause', note='tape'), P(tool='T2'), P(tool='T1')])
    assert [s.get('pause', s['tool']) for s in out] == ['T2', 'tape', 'T2', 'T1']
    assert program_steps(steps()[:2], [P(tool='T2')])[-1]['tool'] == 'T1'       # none is lost


def test_a_pass_after_a_swap_swaps_back():
    out = program_steps(steps(), [P(tool='T1'), P(tool='T5'), P(tool='T1'), P(tool='T5')])
    got = [x for x in out if x['tool'] in ('T1', 'T5')]
    assert [x.get('swap') for x in got[:4]] == [None, 41, 41, 41]


def test_programmed_pause_clears_the_head():
    m, s = sim()
    live = Live(m, s)
    seen = []
    live.on_pause = lambda lv, why: seen.append((why, 'UNDOCK' in m.cmds, lv.picked))
    live.plot(program_steps(steps()[:2], [P(tool='T1'), P(kind='pause', note='tape'), P(tool='T2')]))
    assert seen == [('tape', True, False)]
    assert live.done == live.total


def test_swap_done_early_doesnt_stop_the_plot():
    m, s = sim()
    occ = {41, 42}
    m.occupied = lambda: set(occ)
    live = Live(m, s)
    waits = []
    live.on_pause = lambda lv, why: waits.append(why)
    said = []
    live.on_swap = lambda lv, st: said.append(st['swap'])

    def hand(lv):           # T2 is drawing, T1 is home: the swap, by hand
        if lv.tool == 'T2' and lv.done == len(big_a()) + 1:
            lv.update_swaps(force=True)
            assert lv.swaps[2]['state'] == 'free'
            occ.discard(41)
            lv.update_swaps(force=True)
            occ.add(41)
            lv.update_swaps(force=True)
    live.on_progress = hand
    live.plot(steps())
    assert not waits and said == [41] and live.done == live.total


def test_swap_not_done_waits_with_the_other_pen_over_the_paper():
    m, s = sim()
    live = Live(m, s)
    seen = []
    live.on_pause = lambda lv, why: seen.append((why, lv.call))
    live.plot(steps())
    assert seen == [('put Red into holder 41', 'T2')]


def test_trouble_is_retried_at_the_same_stroke():
    m, s = sim()
    live = Live(m, s)
    boom = [True]
    real = live.stroke

    def stroke(pts):
        if live.done == 2 and boom:
            boom.clear()
            raise PlotError('LIT: no force samples')
        real(pts)
    live.stroke = stroke
    errs = []
    live.on_error = lambda lv, e: errs.append(classify(e)['kind']) or 'retry'
    live.plot(steps()[:2])
    assert errs == ['force'] and live.done == live.total and 'M84' not in m.cmds


def test_skip_goes_to_the_next_pen():
    m, s = sim()
    live = Live(m, s)
    real = live.stroke

    def stroke(pts):
        if live.tool == 'T1':
            raise PlotError('holder 41: the tool is not on the head')
        real(pts)
    live.stroke = stroke
    live.on_error = lambda lv, e: 'skip'
    live.plot(steps()[:2])
    assert live.done == live.total


@pytest.mark.parametrize('msg,kind,fatal', [
    ('holder 42: its switch never closed', 'dock', False), ('Must home axis first', 'home', True),
    ('MCU shutdown', 'shutdown', True), ('T1: XY offset +4 on the touch strip', 'calibration', False),
    ('No trigger on probe after full movement', 'calibration', False), ('tag read failed', 'tag', False)])
def test_classify(msg, kind, fatal):
    got = classify(PlotError(msg))
    assert (got['kind'], got['fatal']) == (kind, fatal)
    assert classify(urllib.error.URLError('x'))['kind'] == 'link'
    assert classify(PlotError('whatever'), 'shutdown')['fatal']


class Printer(Sim):
    fail_at = None

    def klippy(self):
        return 'shutdown' if self.fail_at == 'dead' else 'ready'


def test_power_loss_and_restart_at_a_stroke(tmp_path):
    run = Run(tmp_path)
    run.begin(steps()[:2], {})
    assert run.meta['total'] == 2 * len(big_a())
    run.meta.update(op=1, done=len(big_a()) + 1)
    run.save()
    again = Run(tmp_path)                       # the process is gone: it says so, the place is kept
    assert again.meta['status'] == 'interrupted'
    assert again.where() == (1, len(big_a()) + 1)
    assert again.where(done=1) == (0, 1) and again.where(op=1) == (1, len(big_a()))
    m, s = sim()
    p = Printer(bowl, grid_mesh(lambda x, y: 0.0), s, pens=m.pens)
    p.occupied = lambda: {41, 42}
    again.execute(p, s, new=False, op=1, done=len(big_a()) + 1)
    assert again.meta['status'] == 'done' and again.meta['done'] == again.meta['total']
    assert p.cmds.count('T1') == 0 and p.cmds.count('T2') == 1


def test_fatal_trouble_keeps_the_place(tmp_path):
    run = Run(tmp_path)
    run.begin(steps()[:2], {})
    _, s = sim()
    p = Printer(bowl, grid_mesh(lambda x, y: 0.0), s, pens={'T1': 0.0, 'T2': 0.4})
    p.fail_at = 'dead'
    real = p.probe
    n = [0]

    def probe():
        n[0] += 1
        if n[0] == 8:
            raise PlotError('Lost communication with MCU')
        return real()
    p.probe = probe
    run.execute(p, s)
    assert run.meta['status'] == 'failed' and run.meta['error']['kind'] == 'shutdown'
    assert json.loads((tmp_path / 'run.json').read_text())['status'] == 'failed'


def test_the_touch_preview_counts_each_place_once():
    from plot.live import touch_preview
    got = touch_preview(steps()[:2], Settings())
    assert got['touches'] == sum(s['n'] for s in got['steps']) > 0 and got['strip'] is None
    one = touch_preview(steps()[:1], Settings())['touches']
    again = touch_preview([steps()[0], steps()[0]], Settings())
    assert again['touches'] < 2 * one + 8                    # the second pass finds known ground


def live_touches(steps_, sheet=None):
    import io
    m, s = sim()
    log = io.StringIO()
    live = Live(m, s, log=log, sheet=sheet)
    live.on_pause = lambda lv, why: None
    live.plot(steps_)
    notes = [json.loads(x) for x in log.getvalue().splitlines()]
    return [(n['x'], n['y']) for n in notes if n['kind'] == 'touch'], live, s


@pytest.mark.parametrize('program', [[], [P(tool='T1'), P(kind='pause', note='tape'), P(tool='T2'), P(tool='T1')]])
def test_the_touch_preview_is_the_runs_touches(program):
    from plot.live import touch_preview
    st_ = program_steps(steps()[:2], program) if program else steps()[:2]
    got, live, s = live_touches(st_)
    pre = touch_preview(st_, s)
    want = []
    for x in pre['steps']:
        want += [tuple(x['length'])] * 2 if x['length'] else []
        want += [tuple(p) for p in x['pts']]
    assert pre['touches'] == len(got) == live.touches
    assert sorted(want) == sorted((round(x, 2), round(y, 2)) for x, y in got)
    again, _, _ = live_touches(st_, sheet=live.dump())         # the same sheet: its touches known
    assert touch_preview(st_, s, sheet=live.dump())['touches'] == len(again) < len(got)


def test_a_closed_stroke_is_touched_once_at_its_start():
    from plot.live import Model, scout_points
    box = [(0, 0), (30, 0), (30, 20), (0, 20), (0, 0)]
    pts = scout_points(box, Model(), 10, 2.5)
    assert pts[-1] == (0, 0) and all(math.dist(p, (0, 0)) > 5 for p in pts[:-1])


def test_a_program_line_takes_its_pen_from_a_holder():
    out = program_steps(steps()[:2], [P(tool='T1', holder=43), P(tool='T2')], {43: 'T9'})
    assert (out[0]['holder'], out[0]['call'], out[0]['swap']) == (43, 'T9', None)
    assert out[1]['holder'] == 42
    with pytest.raises(PlotError):
        program_steps(steps()[:2], [P(tool='T1', holder=99)], {43: 'T9'})


def test_hidden_plan_pen_is_left_out():
    res = SimpleNamespace(steps=[{**steps()[0], 'aliases': ['T6']}, steps()[1]], sheets=[], calls={})
    assert [s['tool'] for s in job_steps(res, skip={'T6'})] == ['T2']
    assert [s['tool'] for s in job_steps(res, only={'T6'})] == ['T1']


def test_a_step_goes_to_another_holder_while_it_waits(tmp_path):
    run = Run(tmp_path)
    run.begin(steps()[:2], {})
    p, s = sim()
    p.occupied = lambda: {42}               # 41 is empty: the pen is in 43
    p.carried = lambda: None
    t = threading.Thread(target=run.execute, args=(p, s))
    t.start()
    for _ in range(100):
        if run.live and run.live.paused:
            break
        time.sleep(0.05)
    assert run.live.paused == 'put T1 into holder 41'
    assert run.set_holder(0, 42, 'T2') == [0]
    t.join(10)
    assert not t.is_alive() and run.meta['status'] == 'done'
    assert run.meta['ops'][0]['holder'] == 42 and json.loads(run.steps_path.read_text())[0]['call'] == 'T2'


def test_a_chosen_holder_survives_a_restart_and_follows_the_pen(tmp_path):
    run = Run(tmp_path)
    run.begin(steps()[:2] + [steps()[0]], {})
    assert run.set_holder(0, 43, 'T9') == [0, 2]
    again = Run(tmp_path).restart_steps(0)
    assert [(s['holder'], s['call'], s['swap']) for s in again if s['tool'] == 'T1'] == [(43, 'T9', None)] * 2
