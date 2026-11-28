# uv run pytest ext/tests/test_maintenance.py
# Maintenance: the level's file, the motion lock (check_move, K, FORCE_MOVE), K off after each move.
import json
import os
import tempfile

from fakes import run_tests
from limn.maintenance import Maintenance
from test_klipper import FakeMove, GcodeError, make


def _tmp():
    return os.path.join(tempfile.mkdtemp(), 'limn-maintenance.json')


def test_the_default_until_a_file_says_otherwise():
    m = Maintenance(_tmp())
    assert m.load() is False and m.level == 'dev' and not m.locked
    m.save('locked', by='keyboard')
    assert m.locked and json.load(open(m.path))['level'] == 'locked'
    other = Maintenance(m.path, default='off')
    other.load()
    assert other.level == 'locked' and other.by == 'keyboard'
    with open(m.path, 'w') as f:            # written while Klipper was down (Moonraker's upload)
        f.write('{"level": "offline"}')
    os.utime(m.path, ns=(1, 1))
    assert other.load() is True and other.level == 'offline' and 'offline' in other.refusal()
    with open(m.path, 'w') as f:
        f.write('not json')
    os.utime(m.path, ns=(2, 2))
    other.load()
    assert other.level == 'off'             # unreadable: the default


class FakeManualStepper:
    def __init__(self):
        self.calls = []

    def cmd(self, gcmd):
        self.calls.append(dict(gcmd.params))


def _ext(level='dev'):
    ext, printer = make()
    ext.maint = Maintenance(_tmp())
    ext.maint.save(level)
    gcode = printer.objects['gcode']
    k = FakeManualStepper()
    gcode.mux_commands = {'MANUAL_STEPPER': ('STEPPER', {'axis_k': k.cmd})}
    forced = []
    gcode.commands['FORCE_MOVE'] = lambda gcmd: forced.append(gcmd.params)
    printer.is_shutdown = lambda: False
    ext._guard_moves()
    ext._guard_steppers()
    return ext, printer, gcode, k, forced


def _k(gcode, **params):
    gcode.mux_commands['MANUAL_STEPPER'][1]['axis_k'](gcode.create_gcode_command('MANUAL_STEPPER', '', params))


def test_k_off_after_each_move():
    ext, printer, gcode, k, _ = _ext()
    _k(gcode, STEPPER='axis_k', ENABLE=1, SET_POSITION=0, MOVE=16, SPEED=5)
    assert k.calls[-1] == {'STEPPER': 'axis_k', 'ENABLE': '0'} and len(k.calls) == 2
    _k(gcode, STEPPER='axis_k', ENABLE=0)                   # off: nothing after it
    assert len(k.calls) == 3
    _k(gcode, STEPPER='axis_k', ENABLE=1, MOVE=4, SYNC=0)   # beside the head's move: its caller turns it off
    assert len(k.calls) == 4


def test_locked_refuses_all_motion():
    ext, printer, gcode, k, forced = _ext('locked')
    kin = printer.objects['toolhead'].kin
    for run in (lambda: kin.check_move(FakeMove(60.0, 60.0, 5.0, 0.0)),
                lambda: _k(gcode, STEPPER='axis_k', ENABLE=1, MOVE=16),
                lambda: gcode.commands['FORCE_MOVE'](gcode.create_gcode_command('FORCE_MOVE', '', {}))):
        try:
            run()
            assert False, 'moved while locked'
        except GcodeError as e:
            assert 'MAINTENANCE LEVEL=dev' in str(e)
    assert k.calls == [] and forced == [] and kin.checked == []
    _k(gcode, STEPPER='axis_k', ENABLE=0)                   # off is always fine
    gcode.run('MAINTENANCE', LEVEL='dev')
    kin.check_move(FakeMove(60.0, 60.0, 5.0, 0.0))
    assert kin.checked and ext.get_status(0)['maintenance']['level'] == 'dev'


def test_maintenance_command():
    ext, printer, gcode, *_ = _ext()
    gcode.run('MAINTENANCE', LEVEL='offline', BY='keyboard')
    assert ext.maint.locked and json.load(open(ext.maint.path))['by'] == 'keyboard'
    gcode.run('MAINTENANCE')
    assert 'offline since' in gcode.said[-1]
    try:
        gcode.run('MAINTENANCE', LEVEL='party')
        assert False
    except GcodeError:
        pass
    gcode.run('MAINTENANCE', LEVEL='off')
    st = ext.get_status(0)['maintenance']
    assert st['level'] == 'off' and not st['locked'] and not st['calibrating']


if __name__ == '__main__':
    run_tests(globals())
