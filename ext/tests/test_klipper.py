# uv run python ext/tests/test_klipper.py
# The Klipper side, with stand-ins for Klipper's objects.
import json
import os
import re

import ast
import types

from fakes import FakeReactor, FakeBus, FakeMCP23017, FakePN532, run_tests
import limn
from limn.samples import FSR, S_MATRIX
from limn.tool_holder import ToolHolder, parse_pins
from test_tool_holder import tag_pages

PRINTER_CFG = os.path.join(os.path.dirname(__file__), '..', '..', 'klipper', 'printer.cfg')


class FakeConfig:
    '''The [limn] section, with the values SAVE_CONFIG wrote into printer.cfg.'''

    def __init__(self, printer):
        self.printer = printer
        text = open(PRINTER_CFG).read()
        section = text[text.index('#*# [limn]'):]
        end = section.find('#*# [', 1)
        if end > 0:
            section = section[:end]         # the [limn] section only
        self.values = dict(re.findall(r'#\*# (\w+) = (.*)', section))
        # The tests start from an RTP calibration: the FSR one the plotter saved since is theirs to make
        self.values.pop('fsr_ref', None)
        self.values['serial'] = '/dev/null'

    def get_name(self):
        return 'limn'

    def get_printer(self):
        return self.printer

    def get(self, key, default=None):
        return self.values.get(key, default)

    def getint(self, key, default=None):
        value = self.values.get(key, default)
        return None if value is None else int(value)


class GcodeError(Exception):
    pass


class FakeGcmd:
    def __init__(self, gcode, params):
        self.gcode = gcode
        self.params = {k: str(v) for k, v in params.items()}

    def get(self, key, default=KeyError):
        if key in self.params:
            return self.params[key]
        if default is KeyError:
            raise self.error(f"missing {key}")
        return default

    def get_int(self, key, default=KeyError, **limits):
        value = self.get(key, default)
        return None if value is None else int(value)

    def get_float(self, key, default=KeyError, **limits):
        value = self.get(key, default)
        return None if value is None else float(value)

    def respond_info(self, msg):
        self.gcode.respond_info(msg)

    def error(self, msg):
        return GcodeError(msg)


class FakeMutex:
    def __init__(self):
        self.locked = False

    def test(self):
        return self.locked


class FakeGcode:
    error = GcodeError

    def __init__(self):
        self.commands = {}
        self.said = []
        self.scripts = []
        self.on_script = None
        self.mutex = FakeMutex()

    def get_mutex(self):
        return self.mutex

    def register_command(self, name, handler, desc=None):
        if handler is None:                 # Klipper's: unregistered, the old handler back
            return self.commands.pop(name, None)
        self.commands[name] = handler

    def respond_info(self, msg):
        self.said.append(msg)

    def run_script_from_command(self, script):
        self.scripts.append(script)
        if self.on_script:
            self.on_script(script)

    def run_script(self, script):
        self.scripts.append(script)

    def create_gcode_command(self, command, commandline, params):
        return FakeGcmd(self, params)

    def run(self, name, **params):
        self.mutex.locked = True
        try:
            self.commands[name](FakeGcmd(self, params))
        finally:
            self.mutex.locked = False


class FakeSaveVariables:
    def __init__(self):
        self.allVariables = {}

    def cmd_SAVE_VARIABLE(self, gcmd):
        self.allVariables[gcmd.get('VARIABLE')] = ast.literal_eval(gcmd.get('VALUE'))


class FakeLedEffect:
    '''led_effect: `history` is every STATE it was set to, None for a stop.'''

    def __init__(self):
        self.enabled = False
        self.history = []

    def cmd_SET_LED_EFFECT(self, gcmd):
        if gcmd.get_int('STOP', 0):
            self.enabled = False
            self.history.append(None)
        else:
            self.enabled = True
            self.history.append(gcmd.get('STATE', None))

    @property
    def state(self):
        return self.history[-1] if self.enabled and self.history else None


LED_NAMES = ['ui_traffic_red', 'ui_traffic_yellow', 'ui_traffic_green', 'ui_tag', 'ui_alert', 'ui_icon', 'ui_progress'] \
    + [f'{kind}_{t}' for kind in ('holder', 'ui_tool') for t in (41, 42, 43, 44, 45)]


class FakeMacro:
    '''gcode_macro: only the variables it declares can be set.'''

    def __init__(self, **variables):
        self.variables = variables
        self.sets = 0

    def cmd_SET_GCODE_VARIABLE(self, gcmd):
        key = gcmd.get('VARIABLE')
        if key not in self.variables:
            raise gcmd.error(f"Unknown gcode_macro variable '{key}'")
        self.variables = {**self.variables, key: ast.literal_eval(gcmd.get('VALUE'))}
        self.sets += 1


class FakeKinematics:
    def __init__(self):
        self.checked = []

    def check_move(self, move):
        self.checked.append(move.end_pos)


class FakeMove:
    def __init__(self, *end_pos):
        self.end_pos = end_pos

    def move_error(self, msg="Move out of range"):
        return GcodeError(f"{msg}: {self.end_pos}")


class FakeToolhead:
    def __init__(self):
        self.waits = 0
        self.moves = []
        self.kin = FakeKinematics()

    def get_kinematics(self):
        return self.kin

    def wait_moves(self):
        self.waits += 1

    def manual_move(self, coord, speed):
        self.moves.append((coord, speed))

    def get_last_move_time(self):
        return 0.0


class FakeQueryEndstops:
    '''Only the tool lock's endstop: triggered with the key fully open.'''

    class Endstop:
        def __init__(self, triggered):
            self.triggered = triggered

        def query_endstop(self, print_time):
            return self.triggered

    def __init__(self, key_open):
        self.endstops = [(self.Endstop(key_open), 'manual_stepper axis_k')]


class FakeProbe:
    def get_offsets(self):
        return -34.34, 25.0, 0.8        # the BLTouch's


class FakeConfigfile:
    def __init__(self):
        self.saved = {}

    def set(self, section, key, value):
        self.saved[(section, key)] = value

    def get_status(self, eventtime):
        return {'settings': {'bed_mesh': {'horizontal_move_z': 5.5}}}


class FakePrinter:
    def __init__(self):
        self.reactor = FakeReactor()
        self.objects = {'gcode': FakeGcode(), 'configfile': FakeConfigfile(),
                        'save_variables': FakeSaveVariables(), 'toolhead': FakeToolhead()}
        self.events = {}
        self.sent = []

    def get_reactor(self):
        return self.reactor

    def add_object(self, name, obj):
        self.objects[name] = obj

    def lookup_object(self, name, default=KeyError):
        if name not in self.objects and default is not KeyError:
            return default
        return self.objects[name]

    def register_event_handler(self, event, handler):
        self.events[event] = handler

    def send_event(self, event, *args):
        self.sent.append((event,) + args)


def make():
    printer = FakePrinter()
    return limn.load_config(FakeConfig(printer)), printer


def test_serial_lit_shares_lits_port_for_the_chain():
    printer = FakePrinter()
    config = FakeConfig(printer)
    config.values.update(serial='lit', lit_serial='/dev/null', baud='115200')
    ext = limn.load_config(config)
    assert ext.dock_is_lit and ext.dock is ext.lit.link
    ext._on_data({'hop': 0, 'kind': 6, 'state': 42, 'values': [8, 1000, 0]})    # LIT's own cell
    ext._on_data({'hop': 1, 'kind': 4, 'state': 43, 'values': [1, 2]})          # the bed's FSR
    assert [s.hop for s in ext.samples.since(0)] == [1]


def test_commands_registered():
    ext, printer = make()
    names = set(printer.objects['gcode'].commands)
    for name in ('LRT_CONNECT', 'LRT_DISCONNECT', 'LRT_READ_BED_ID', 'LRT_MESH_CALIBRATE',
                 'LRT_CALIBRATE', 'LRT_PROBE_TOOL', 'LRT_CHAIN', 'LRT_DEBUG', 'LRT_FSR_Z', 'LRT_FSR_EDGE',
                 'LRT_FSR_MATRIX', 'LRT_FSR_MEASURE', 'LRT_FSR_SURVEY', 'LRT_FSR_MAP'):
        assert name in names, name

def test_saved_profile_loads():
    ext, _ = make()
    assert ext.calibrated('rtp') and not ext.calibrated('fsr')
    assert len(ext.profile['ref_samples']) == 12
    assert ext.profile['ref_samples'][0].mx == 30.0
    assert len(ext.profile['touch_params']) == 6

def test_save_profile():
    ext, printer = make()
    ext._save_profile({'fsr_ref': {'x': 70.0, 'y': 46.0, 'z': 3.1, 'gaps': [], 'bed_z': []}})
    saved = printer.objects['configfile'].saved
    assert saved[('limn', 'version')] == limn.LRT_CONF_VERSION
    assert '"x": 70.0' in saved[('limn', 'fsr_ref')]
    assert ext.calibrated('fsr')

def test_dock_lines_reach_the_samples():
    ext, printer = make()
    ext.dock.handle_line('!LRT>>data>>{"hop": 2, "kind": 4, "state": 43, "values": [[0, 0, 12]]}>>')
    ext.dock.handle_line('!LRT>>read_bed_id>>["BED_5", ["BED_5", 22000, 43000, 47500]]>>')
    assert ext.samples.latest(2, FSR).state == S_MATRIX
    assert ext.bed == 'BED_5'
    assert ext.get_status(0)['bed'] == 'BED_5'


class FakeOffsetsProbe:
    '''Klipper's probe as bed_mesh sees it: offsets read from probe_offsets on every call.'''

    def __init__(self, x, y, z):
        self.probe_offsets = types.SimpleNamespace(x_offset=x, y_offset=y, z_offset=z)

    def get_offsets(self, gcmd=None):
        o = self.probe_offsets
        return o.x_offset, o.y_offset, o.z_offset


def test_probe_tip_swaps_the_offsets_with_a_load_cell_head():
    printer = FakePrinter()
    config = FakeConfig(printer)
    config.values.update(probe_pen='True')
    ext = limn.load_config(config)
    printer.objects['probe'] = probe = FakeOffsetsProbe(-12.0, 8.5, 2.1)     # the pointer
    ext._find_probe_tips()
    gcode = printer.objects['gcode']
    gcode.run('LRT_PROBE_TIP', TIP='pen')
    assert probe.get_offsets() == (0.0, 0.0, 0.0) and ext.probe_tip == 'pen'
    gcode.run('LRT_PROBE_TIP')
    assert gcode.said[-1] == '[LRT] probe tip: pen, offsets 0, 0, 0'
    ext._set_probe_tip('probe')         # what a routine or a mesh does first
    assert probe.get_offsets() == (-12.0, 8.5, 2.1)


def test_a_bltouch_has_no_pen_tip():
    ext, printer = make()
    printer.objects['probe'] = probe = FakeOffsetsProbe(-34.34, 25.0, 0.8)
    ext._find_probe_tips()
    try:
        printer.objects['gcode'].run('LRT_PROBE_TIP', TIP='pen')
    except GcodeError as e:
        assert 'probe_pen' in str(e)
    else:
        raise AssertionError('a BLTouch probed with the pen tip')
    assert probe.get_offsets() == (-34.34, 25.0, 0.8)

def test_moves_reach_klipper_as_plain_floats():
    # A numpy float in the toolhead's position breaks Klipper's status JSON (webhooks).
    import numpy as np
    from limn.machine import Machine
    _, printer = make()
    printer.objects['probe'] = FakeProbe()
    toolhead = printer.objects['toolhead']
    machine = Machine(printer, None)
    machine.move(*(np.array([111.75, 44.75]) - np.array([-34.34, 25.0])))
    machine.move(z=np.float64(4.2), speed=np.float64(2))
    for coord, speed in toolhead.moves:
        assert all(v is None or type(v) is float for v in coord) and type(speed) is float, (coord, speed)
    assert toolhead.moves[0][0][2] is None and toolhead.moves[1][0][:2] == [None, None]


def test_a_garbled_dock_line_does_not_stop_klipper():
    # Seen on the printer: a data line whose body was not JSON shut Klipper down
    # from the Dock's read timer.
    ext, printer = make()
    ext.dock.handle_line('!LRT>>data>>{"hop": 1, "kind": 4, "state": 43, "val>>')
    ext.dock.handle_line('!LRT>>data>>[1, 2]>>')
    ext.dock.on('hello', lambda data: data['nope'])         # a listener that breaks
    ext.dock.handle_line('!LRT>>hello>>{"hop": 1}>>')
    ext.dock.handle_line('!LRT>>data>>{"hop": 1, "kind": 4, "state": 43, "values": [[0, 0, 12]]}>>')
    assert len(ext.samples.recent) == 1 and ext.samples.latest(1, FSR).values == [[0, 0, 12]]


def test_fsr_matrix_reports_what_arrives():
    ext, printer = make()
    printer.objects['probe'] = FakeProbe()
    gcode, reactor = printer.objects['gcode'], printer.reactor
    ext.dock.request = lambda cmd, kind, timeout=3: ['BED_5', ['BED_5', 22000, 43000, 47500],
                                                     {'boot': 'b', 'placed': 1, 'powered': True}]
    sent = []
    ext.dock.send_to = lambda hop, cmd: sent.append((hop, cmd))
    cells = [[r, c, 900 if (r, c) == (1, 3) else 5] for r in range(4) for c in range(8)]

    def frame(eventtime):
        if (1, 'matrix(on)') in sent and (1, 'matrix(off)') not in sent:
            ext.dock.handle_line('!LRT>>data>>' + json.dumps({'hop': 1, 'kind': 4, 'state': 43, 'values': cells}) + '>>')
        return eventtime + 0.03
    reactor.register_timer(frame, 0)
    gcode.run('LRT_FSR_MATRIX', SECONDS=1)
    assert sent == [(1, 'matrix(on)'), (1, 'matrix(off)')]
    line = next(s for s in gcode.said if 'state 43' in s)
    assert 'hop 1 kind 4 state 43' in line and '32 cells' in line and 'strongest 900' in line, line
    assert any(s.startswith('[LRT] hop 1 cells: (1, 3)=900, ') for s in gcode.said), gcode.said

    gcode.said.clear()                                      # an array that only sends touches
    ext.samples = limn.Samples()
    reactor.unregister_timer(frame)
    gcode.run('LRT_FSR_MATRIX', SECONDS=0.5)
    assert any('hop 1: no matrix frames' in s for s in gcode.said) and any('nothing at all' in s for s in gcode.said)


def make_with_holder(low=(15, 14, 13, 12, 11), pages=None, carried=0, key_open=None):
    ext, printer = make()
    if key_open is not None:
        printer.objects['query_endstops'] = FakeQueryEndstops(key_open)
    mcp, nfc = FakeMCP23017(low), FakePN532(pages)
    ext._attach_holder(ToolHolder(printer.reactor, FakeBus(mcp, nfc), parse_pins('15:41, 14:42, 13:45, 12:43, 11:44'),
                                  say=printer.objects['gcode'].respond_info))
    ext.tool_macros = limn.parse_macros(limn.HOLDER_MACROS)
    svv = printer.objects['save_variables'].allVariables
    svv['currently_docked_tool'] = carried
    return ext, printer, mcp, nfc, printer.objects['gcode'], svv

def make_with_leds(**kwargs):
    ext, printer, mcp, nfc, gcode, svv = make_with_holder(**kwargs)
    leds = {name: FakeLedEffect() for name in LED_NAMES}
    printer.objects.update({'led_effect ' + name: effect for name, effect in leds.items()})
    printer.objects.update({f'gcode_macro T{i}': FakeMacro(color='', active=False) for i in range(4)})
    printer.objects['gcode_macro T4'] = FakeMacro()     # without the variables
    printer.events['klippy:connect']()
    wait(printer, 1)                                    # the holders settle while Klipper starts
    printer.events['klippy:ready']()
    wait(printer, 0.5)
    return ext, printer, mcp, gcode, svv, leds

def lit(leds):
    return {name: e.state for name, e in leds.items() if e.state}

def wait(printer, seconds):
    printer.reactor.pause(printer.reactor.t + seconds)

def raises(fn):
    try:
        fn()
    except GcodeError as e:
        return str(e)
    assert False, 'should raise'

def test_tool_holder_commands_registered():
    ext, printer = make()
    assert ext.holder is None
    for name in ('TOOL_HOLDERS', 'TOOL_HOLDER_CHECK', 'TOOL_TAG_READ', 'TOOL_TAG_WRITE'):
        assert name in printer.objects['gcode'].commands, name
    assert ext.get_status(0)['tool_holder']['enabled'] is False

def test_holder_check_without_holder_passes():
    ext, printer = make()
    printer.objects['gcode'].run('TOOL_HOLDER_CHECK', T=41, EXPECT='empty')
    assert 'not checking' in printer.objects['gcode'].said[-1]

def test_holder_check():
    ext, printer, mcp, _, gcode, _ = make_with_holder(low=(15,))
    gcode.run('TOOL_HOLDER_CHECK', T=41, EXPECT='occupied')
    assert 'occupied' in raises(lambda: gcode.run('TOOL_HOLDER_CHECK', T=41, EXPECT='empty'))
    assert 'no holder' in raises(lambda: gcode.run('TOOL_HOLDER_CHECK', T=40, EXPECT='empty'))
    assert printer.objects['toolhead'].waits >= 1
    mcp.fail = True
    assert "can't read" in raises(lambda: gcode.run('TOOL_HOLDER_CHECK', T=41, EXPECT='occupied'))

def test_dock_cycle_is_expected():
    ext, printer, mcp, _, gcode, svv = make_with_holder()
    printer.events['klippy:connect']()
    wait(printer, 1)
    gcode.run('TOOL_HOLDER_CHECK', T=42, EXPECT='occupied', ARM=1)
    mcp.low.discard(14)                                 # the carriage takes 42
    gcode.run('TOOL_HOLDER_CHECK', T=42, EXPECT='empty')
    wait(printer, 1)
    assert gcode.said[-1] == "[Tool holder] 42: tool removed (expected)"
    assert printer.sent[-1][-1] == set()
    assert ext.get_status(0)['tool_holder']['occupied'] == [41, 43, 44, 45]

def test_manual_return_clears_carried_tool():
    ext, printer, mcp, _, gcode, svv = make_with_holder(low=(15, 13, 12, 11), carried=42)
    svv['tool_offset_x'] = 0.3
    printer.events['klippy:connect']()
    wait(printer, 1)
    assert svv['currently_docked_tool'] == 42
    mcp.low.add(14)                                     # 42 put back by hand
    wait(printer, 1)
    assert "42: tool returned (manual)" in gcode.said[-2]
    assert svv['currently_docked_tool'] == 0 and svv['tool_offset_x'] == 0 and svv['tool_name'] == ''
    assert ext.get_status(0)['tool_holder']['last_manual']['added'] == [42]

def test_startup_finds_carried_tool_in_its_holder():
    ext, printer, mcp, _, gcode, svv = make_with_holder(carried=45)
    printer.events['klippy:connect']()
    wait(printer, 1)
    assert svv['currently_docked_tool'] == 0

def test_tag_read_saves_offsets():
    ext, printer, _, _, gcode, svv = make_with_holder(pages=tag_pages())
    gcode.run('TOOL_TAG_READ')
    assert gcode.scripts == ['_RFID_HOME']
    assert (svv['tool_offset_x'], svv['tool_offset_y'], svv['tool_offset_z']) == (1.25, -0.5, 0.05)
    assert svv['tool_name'] == 'Fineliner' and ext.get_status(0)['tag']['ok']

def test_tag_read_without_tag():
    ext, printer, _, _, gcode, svv = make_with_holder(pages=None)
    gcode.run('TOOL_TAG_READ', MOVE=0)
    assert gcode.scripts == [] and 'tool_offset_x' not in svv
    assert ext.get_status(0)['tag'] == {'ok': False, 'error': 'no tag', 'tries': 1}

def test_tag_write():
    ext, printer, _, nfc, gcode, svv = make_with_holder(pages=tag_pages())
    raises(lambda: gcode.run('TOOL_TAG_WRITE'))
    gcode.run('TOOL_TAG_WRITE', DX=2.5, NAME='Brush pen')
    assert svv['tool_offset_x'] == 2.5 and svv['tool_offset_z'] == 0.05 and svv['tool_name'] == 'Brush pen'
    nfc.pages = None
    assert 'write failed' in raises(lambda: gcode.run('TOOL_TAG_WRITE', DZ=1))


def test_tags_are_kept_by_holder():
    '''What each holder's tool last read, saved (the web UI takes the pens from it);
    a hand on a holder makes it stale: another tool may be in it now.'''
    ext, printer, mcp, nfc, gcode, svv = make_with_holder(low=(15, 13, 12, 11), pages=tag_pages(), carried=42)
    printer.events['klippy:connect']()
    wait(printer, 1)
    gcode.run('TOOL_TAG_WRITE', PEN='mic-01', COLOR='1F4AA8', NAME='Micron 01 Blue')
    t = ext.get_status(0)['tools']['42']
    assert (t['pen'], t['color'], t['name'], t['dx'], t['stale']) == \
        ('mic-01', '#1f4aa8', 'Micron 01 Blue', 1.25, False)
    assert svv['tool_tags']['42']['pen'] == 'mic-01'
    assert 'mic-01 #1f4aa8' in gcode.said[-1]
    gcode.run('TOOL_TAGS')
    assert '42: Micron 01 Blue, mic-01 #1f4aa8' in gcode.said[-1] and '41: not read' in gcode.said[-1]
    assert 'COLOR' not in raises(lambda: gcode.run('TOOL_TAG_WRITE', PEN='No Spaces'))
    assert 'rrggbb' in raises(lambda: gcode.run('TOOL_TAG_WRITE', COLOR='blue'))
    # Back in its holder by hand, and out again: stale
    mcp.low.add(14)
    wait(printer, 1)
    assert ext.get_status(0)['tools']['42']['stale'] and svv['tool_tags']['42']['stale']
    gcode.run('TOOL_TAGS')
    assert 'STALE' in gcode.said[-1]
    # Saved over a restart
    ext2, printer2, *_ = make_with_holder()
    printer2.objects['save_variables'].allVariables['tool_tags'] = svv['tool_tags']
    assert ext2.get_status(0)['tools']['42']['name'] == 'Micron 01 Blue'


def test_empty_holders_have_no_tag_entry():
    '''2026-12-08: holders 42-45 were empty and still said "knife" (last read, kept). An empty holder
    has no entry; the carried tool's holder keeps its own, and our pick's (not saved as carried yet);
    SWAP_HOLDER's move takes the entry to the new holder.'''
    old = {'pen': 'knife-60', 'name': 'Sir Cuts-a-Lot', 'stale': True}
    ext, printer, mcp, nfc, gcode, svv = make_with_holder(low=(15, 14))         # 41, 42 occupied
    svv['tool_tags'] = {'41': {'pen': 'mic-01', 'name': 'black'}, '42': {'pen': 'mic-01', 'name': 'green'},
                        '43': old, '44': old, '45': old, '90': {'name': 'by hand'}}
    printer.events['klippy:connect']()
    wait(printer, 1)
    assert sorted(ext.get_status(0)['tools']) == ['41', '42', '90'] and sorted(svv['tool_tags']) == ['41', '42', '90']
    assert any('[43, 44, 45]' in m for m in gcode.said)
    # Our pick out of 42: kept while the dock saves the carried tool
    gcode.run('TOOL_HOLDER_CHECK', T=42, EXPECT='occupied', ARM=1)
    mcp.low.discard(14)
    wait(printer, 1)
    assert ext.get_status(0)['tools']['42']['name'] == 'green'
    svv['currently_docked_tool'] = 42
    # Into 43 by our own move (SWAP_HOLDER TO=43): the entry follows the tool
    gcode.run('TOOL_HOLDER_CHECK', T=43, EXPECT='empty', ARM=1)
    mcp.low.add(12)
    wait(printer, 1)
    assert ext.get_status(0)['tools']['43']['name'] == 'green' and '42' not in ext.get_status(0)['tools']
    svv['currently_docked_tool'] = 0
    # 41's pen out by hand: gone
    mcp.low.discard(15)
    wait(printer, 1)
    assert sorted(svv['tool_tags']) == ['43', '90']


def test_leds_at_startup():
    ext, printer, mcp, gcode, svv, leds = make_with_leds(low=(15, 14, 13, 12), carried=44)
    assert lit(leds) == {'holder_41': 'occupied', 'holder_42': 'occupied', 'holder_43': 'occupied',
                         'holder_45': 'occupied', 'holder_44': 'carried', 'ui_tool_44': 'untagged',
                         'ui_alert': 'ok'}
    assert ext.get_status(0)['leds'] == lit(leds)            # the plot UI's virtual display reads them

def test_leds_drawn_when_holders_settled_during_startup():
    ext, printer, mcp, nfc, gcode, svv = make_with_holder()
    holder_41 = FakeLedEffect()
    printer.objects['led_effect holder_41'] = holder_41
    printer.events['klippy:connect']()
    wait(printer, 1)                                    # settled before klippy:ready: not drawn yet
    assert holder_41.state is None
    printer.events['klippy:ready']()
    wait(printer, 0.1)
    assert holder_41.state == 'occupied'

def test_leds_follow_a_dock():
    ext, printer, mcp, gcode, svv, leds = make_with_leds()
    gcode.run('TOOL_HOLDER_CHECK', T=42, EXPECT='occupied', ARM=1)
    wait(printer, 0.1)
    assert leds['holder_42'].state == 'occupied' and leds['ui_traffic_red'].state == 'on'
    gcode.run('TOOL_CHANGE_PHASE', PHASE='engage')
    wait(printer, 0.1)
    assert leds['ui_traffic_yellow'].state == 'on'
    assert leds['ui_traffic_red'].state is None
    mcp.low.discard(14)
    gcode.run('TOOL_CHANGE_PHASE', PHASE='leave')
    gcode.run('TOOL_HOLDER_CHECK', T=42, EXPECT='empty')
    svv['currently_docked_tool'] = 42                   # the macro's SAVE_VARIABLE, before the redraw
    wait(printer, 0.5)
    assert leds['holder_42'].state == 'carried' and leds['ui_traffic_green'].state == 'on'
    assert leds['ui_tool_42'].state == 'untagged'
    assert leds['holder_42'].history.count('carried') == 1          # no redraw without a change
    wait(printer, 4)
    assert leds['ui_traffic_green'].state is None

def test_leds_on_failed_check_and_manual_change():
    ext, printer, mcp, gcode, svv, leds = make_with_leds()
    raises(lambda: gcode.run('TOOL_HOLDER_CHECK', T=43, EXPECT='empty', ARM=1))
    wait(printer, 0.1)
    assert leds['holder_43'].state == 'error' and leds['ui_alert'].state == 'error_new'
    wait(printer, 3)
    assert leds['ui_alert'].state == 'error'
    gcode.run('TOOL_CHANGE_PHASE', PHASE='idle')
    mcp.low.discard(11)                                 # 44 lifted by hand
    wait(printer, 1)
    assert leds['holder_43'].state == 'occupied'
    assert leds['holder_44'].state == 'missing' and leds['ui_alert'].state == 'attention_fast'
    wait(printer, 5)
    assert leds['ui_alert'].state == 'warn'

def test_leds_heal_and_missing_effects():
    ext, printer, mcp, gcode, svv, leds = make_with_leds()
    leds['holder_41'].enabled = False                   # STOP_LED_EFFECTS from elsewhere
    del printer.objects['led_effect ui_alert']
    gcode.run('TOOL_LEDS')
    assert leds['holder_41'].state == 'occupied'
    assert 'holder_41=occupied' in gcode.said[-1]


def test_fluidd_tool_buttons():
    ext, printer, mcp, gcode, svv, leds = make_with_leds(low=(15, 13, 12, 11), carried=42)
    buttons = {i: printer.objects[f'gcode_macro T{i}'].variables for i in range(4)}
    assert buttons[0] == {'color': '4CAF50', 'active': False}
    assert buttons[1] == {'color': '', 'active': True}             # carried: no dot, highlighted
    assert printer.objects['gcode_macro T4'].variables == {}
    mcp.low.discard(12)                                 # 43 lifted by hand
    wait(printer, 5)
    assert printer.objects['gcode_macro T2'].variables['color'] == ''
    sets = printer.objects['gcode_macro T0'].sets
    gcode.run('TOOL_LEDS')
    assert printer.objects['gcode_macro T0'].sets == sets                   # only changes are set


def flaky_reader(nfc, gcode, nudges):
    '''The reader only reaches the tag after `nudges` nudges.'''
    pages, nfc.pages = nfc.pages, None
    def on_script(script):
        if script.startswith('_RFID_NUDGE') and sum(s.startswith('_RFID_NUDGE') for s in gcode.scripts) >= nudges:
            nfc.pages = pages
    gcode.on_script = on_script

def test_tag_read_nudges_the_reader():
    ext, printer, _, nfc, gcode, svv = make_with_holder(pages=tag_pages())
    flaky_reader(nfc, gcode, 1)
    gcode.run('TOOL_TAG_READ')
    assert gcode.scripts == ['_RFID_HOME', '_RFID_NUDGE ATTEMPT=1 T=0']
    assert svv['tool_name'] == 'Fineliner' and ext.tag['tries'] == 2
    assert "[Tag] no tag, nudging the reader (2/3)" in gcode.said

def test_tag_read_gives_up():
    ext, printer, _, nfc, gcode, svv = make_with_holder(pages=tag_pages())
    flaky_reader(nfc, gcode, 5)
    gcode.run('TOOL_TAG_READ')
    assert gcode.scripts == ['_RFID_HOME', '_RFID_NUDGE ATTEMPT=1 T=0', '_RFID_NUDGE ATTEMPT=2 T=0']
    assert ext.tag == {'ok': False, 'error': 'no tag', 'tries': 3} and 'tool_name' not in svv
    assert gcode.said[-1] == "[Tag] read failed after 3 tries: no tag"

def test_tag_without_moving_does_not_retry():
    ext, printer, _, nfc, gcode, svv = make_with_holder(pages=tag_pages())
    flaky_reader(nfc, gcode, 1)
    gcode.run('TOOL_TAG_READ', MOVE=0)
    assert gcode.scripts == [] and ext.tag['tries'] == 1

def test_tag_write_nudges_the_reader():
    ext, printer, _, nfc, gcode, svv = make_with_holder(pages=tag_pages())
    flaky_reader(nfc, gcode, 2)
    gcode.run('TOOL_TAG_WRITE', DZ=0.4)
    assert gcode.scripts[-1] == '_RFID_NUDGE ATTEMPT=2 T=0' and svv['tool_offset_z'] == 0.4
    ext.tag_retries = 0
    flaky_reader(nfc, gcode, 9)
    assert 'after 1 tries' in raises(lambda: gcode.run('TOOL_TAG_WRITE', DZ=0.5))


def test_nudge_reenters_the_carried_tools_holder():
    ext, printer, mcp, nfc, gcode, svv = make_with_holder(low=(15, 13, 12, 11), pages=tag_pages(), carried=42)
    printer.events['klippy:connect']()
    wait(printer, 1)
    flaky_reader(nfc, gcode, 1)
    inner = gcode.on_script
    def on_script(script):
        if script.startswith('_RFID_NUDGE'):
            mcp.low.add(14)                             # the carried 42 in its holder for a moment
            wait(printer, 0.6)
            mcp.low.discard(14)
            wait(printer, 0.2)                          # out again, the switch not settled yet
        inner(script)
    gcode.on_script = on_script
    gcode.run('TOOL_TAG_READ')
    assert gcode.scripts[-1] == '_RFID_NUDGE ATTEMPT=1 T=42'
    wait(printer, 1)
    assert svv['currently_docked_tool'] == 42 and ext.tag['ok']
    assert not any('manual' in line for line in gcode.said)
    assert ext.holder.expected == {} and ext.holder.occupied == {41, 43, 44, 45}

def test_nudge_without_reentering():
    ext, printer, mcp, nfc, gcode, svv = make_with_holder(pages=tag_pages(), carried=42)   # 42 reads as home
    flaky_reader(nfc, gcode, 1)
    gcode.run('TOOL_TAG_READ')
    assert gcode.scripts[-1] == '_RFID_NUDGE ATTEMPT=1 T=0'


def _nfc(ext):
    return ext.holder.nfc.bus.devices[0x24]

def test_hand_scan_names_the_holder_it_goes_into():
    ext, printer, mcp, gcode, svv, leds = make_with_leds(low=(15, 14, 13, 12))
    nfc = _nfc(ext)
    nfc.pages = tag_pages(name='Micron Red')
    wait(printer, 2.5)
    assert any('Scanned Micron Red' in m for m in gcode.said)
    assert gcode.scripts.count('_BUZZ_RFID_OK') == 1           # once, however long it is held there
    assert leds['ui_tag'].state == 'scanned'
    assert ext.get_status(printer.reactor.t)['scan']['name'] == 'Micron Red'
    nfc.pages = None
    wait(printer, 2)
    mcp.low.add(11)                                     # into holder 44 by hand
    wait(printer, 1)
    t = ext.get_status(0)['tools']['44']
    assert (t['name'], t['by'], t['stale'], t['dx']) == ('Micron Red', 'hand', False, 1.25)
    assert svv['tool_tags']['44']['by'] == 'hand' and '_BUZZ_711' in gcode.scripts
    assert ext.scan is None and leds['ui_tag'].state == 'taken'
    # Out again by hand: the holder is empty, its entry goes (2026-12-08: was kept as stale)
    mcp.low.discard(11)
    wait(printer, 1)
    assert '44' not in ext.get_status(0)['tools'] and '44' not in svv['tool_tags']

def test_hand_scan_too_late():
    ext, printer, mcp, gcode, svv, leds = make_with_leds(low=(15, 14, 13, 12))
    nfc = _nfc(ext)
    nfc.pages = tag_pages(name='Micron Red')
    wait(printer, 2.5)
    nfc.pages = None
    wait(printer, 9)
    mcp.low.add(11)
    wait(printer, 1)
    assert '44' not in ext.get_status(0)['tools']
    assert any('over 8 s' in m for m in gcode.said) and '_BUZZ_RFID_ERR' in gcode.scripts
    assert leds['ui_tag'].state == 'late'

def test_hand_scan_two_holders_at_once():
    ext, printer, mcp, gcode, svv, leds = make_with_leds(low=(15, 14, 13))
    nfc = _nfc(ext)
    nfc.pages = tag_pages(name='Micron Red')
    wait(printer, 2.5)
    nfc.pages = None
    mcp.low.update((11, 12))
    wait(printer, 1)
    assert '43' not in ext.get_status(0)['tools'] and '44' not in ext.get_status(0)['tools']
    assert any('which one' in m for m in gcode.said)

def test_carried_tool_at_the_reader_is_no_scan():
    ext, printer, mcp, gcode, svv, leds = make_with_leds(low=(15, 14, 13, 12), carried=44)
    svv['tool_tag_uid'] = '04112233445566'
    _nfc(ext).pages = tag_pages()
    wait(printer, 3)
    assert ext.scan is None and not any('Scanned' in m for m in gcode.said)

def test_listening_only_after_a_hand_when_idle_is_off():
    ext, printer, mcp, gcode, svv, leds = make_with_leds(low=(15, 14, 13, 12, 11))
    ext.scan_idle = 0
    nfc = _nfc(ext)
    wait(printer, 3)                                    # an idle listen may be on its way
    nfc.pages = tag_pages(name='Micron Red')
    wait(printer, 5)
    assert ext.scan is None
    mcp.low.discard(15)                                 # a hand takes 41 out
    wait(printer, 2)
    assert leds['ui_tag'].state in ('listening', 'scanned')
    assert ext.scan and ext.scan['tag'].name == 'Micron Red'

def test_listening_pace():
    ext, printer, mcp, gcode, svv, leds = make_with_leds(low=(15, 14, 13, 12, 11))
    assert ext._scan_gate() == 1.0                     # idle: every second (2026-11-17, was 2)
    printer.objects['print_stats'] = type('PS', (), {'get_status': lambda self, t: {'state': 'printing'}})()
    assert ext._scan_gate() == 5.0
    ext._wake(printer.reactor.t)
    assert ext._scan_gate() == 0.5
    ext.leds.set_phase('engage')                        # a tool change: the carriage may be at the reader
    assert ext._scan_gate() is None


def test_a_pen_left_uncapped_goes_red_and_beeps():
    ext, printer, mcp, gcode, svv, leds = make_with_leds(low=(15, 14, 13, 12))
    clock = [1000.0]
    ext.clock = lambda: clock[0]
    ext.drying = None
    beeps = []
    ext._play = lambda freq, ms: beeps.append(freq)
    import limn as limn_mod
    assert limn_mod.PENS_FILE.endswith('pens.toml') and ext._pen_dry().get('stb-88') == 240
    assert 'cam-u20' in ext._pens[2] and 'stb-88' not in ext._pens[2]          # a camera never dries
    nfc = _nfc(ext)
    nfc.pages = tag_pages(name='Stabilo')
    wait(printer, 2.5)
    nfc.pages = None
    mcp.low.add(11)                                     # scanned, into holder 44: a known pen, uncapped
    wait(printer, 2)
    assert ext.get_status(0)['drying']['44']['stage'] == 0 and svv['pen_since'] == {'44': 1000.0}
    printing = {'state': 'printing'}
    printer.objects['print_stats'] = type('PS', (), {'get_status': lambda self, t: printing})()
    wait(printer, 2)
    clock[0] += 3600                                    # an hour's print: the pens are wanted
    wait(printer, 2)
    assert leds['holder_44'].state == 'occupied' and ext.get_status(0)['drying']['44']['paused']
    assert not beeps
    printing['state'] = 'complete'
    wait(printer, 2)
    assert svv['pen_since']['44'] > 1000.0 + 3600 - 5   # the clock stood still, saved
    clock[0] += 601                                     # 10 minutes on, nothing printing
    wait(printer, 2)
    assert leds['holder_44'].state == 'drying_1'
    assert 'drying_1' in (leds['ui_tool_44'].state, leds['ui_icon'].state)     # its digit and a drop, by turns
    assert leds['ui_alert'].state == 'drying_1'
    assert beeps and not any(s.startswith('M300') for s in gcode.scripts)      # no dwell, a plot runs on
    clock[0] += 400
    wait(printer, 2)
    assert leds['holder_44'].state == 'drying_3'
    n = len(beeps)
    wait(printer, 8)                                    # a beep a minute, not every few seconds
    assert len(beeps) == n
    gcode.mutex.locked = True                           # G-code running (a calibration): quiet
    wait(printer, 2)
    assert leds['holder_44'].state == 'occupied'
    gcode.mutex.locked = False
    wait(printer, 2)
    assert leds['holder_44'].state == 'drying_3'
    gcode.run('TOOL_DRY', SILENCE=1)
    n = len(beeps)
    wait(printer, 70)
    assert len(beeps) == n
    gcode.run('TOOL_DRY', RESET=1, T=44)
    wait(printer, 2)
    assert leds['holder_44'].state == 'occupied' and 'uncapped' in ext.get_status(0)['drying']['44']
    gcode.run('TOOL_DRY', ON=0)                         # capped in the machine: the watch off
    clock[0] += 3600
    wait(printer, 2)
    assert leds['holder_44'].state == 'occupied' and ext.get_status(0)['drying'] == {}
    assert ext.get_status(0)['dry_off'] and svv['dry_off'] is True
    gcode.run('TOOL_DRY', ON=1)                         # uncapped: every clock afresh
    assert not svv['dry_off'] and ext.get_status(0)['drying']['44']['uncapped'] < 5
    mcp.low.discard(11)                                 # taken out by hand, capped: the clock stops
    wait(printer, 2)
    assert '44' in ext.get_status(0)['drying']          # not yet: a dock looks the same for a moment
    clock[0] += 25
    wait(printer, 2)
    assert ext.get_status(0)['drying'] == {} and svv['pen_since'] == {}


def _key(printer):
    return printer.objects['query_endstops'].endstops[0][0]

def _out_of_dock(printer):
    kin = printer.objects['toolhead'].kin
    try:
        kin.check_move(FakeMove(130.0, 50.0, 7.0, 0.0))
    except GcodeError:
        return True
    return False

def test_a_carried_tool_stays_high_outside_the_bed():
    ext, printer = make()
    ext._guard_moves()
    kin, svv = printer.objects['toolhead'].kin, ext._vars()
    svv['currently_docked_tool'] = 0
    kin.check_move(FakeMove(60.0, 176.5, 2.0, 0.0))        # nothing carried: anywhere
    svv['currently_docked_tool'] = 45
    try:
        kin.check_move(FakeMove(60.0, 176.5, 2.0, 0.0))    # 2026-11-15: lowered at the holders' Y
        assert False, 'a carried pen low outside the bed'
    except GcodeError as e:
        assert 'carried' in str(e)
    for ok in ((60.0, 176.5, 7.4, 0.0), (60.0, 50.0, -0.6, 0.0), (115.0, 45.0, 3.3, 0.0)):
        kin.check_move(FakeMove(*ok))
    assert kin.checked[-1] == (115.0, 45.0, 3.3, 0.0)
    assert ext.bed == 'BED_A5'                          # no id: the basic bed, its window and strip
    for ok in ((10.0, 2.0, 1.0, 0.0), (125.0, 160.0, 2.0, 0.0), (70.0, 171.0, 1.0, 0.0)):
        kin.check_move(FakeMove(*ok))
    for bad in ((100.0, 171.0, 2.0, 0.0), (135.0, 50.0, 2.0, 0.0)):
        try:
            kin.check_move(FakeMove(*bad))
            assert False, f'{bad}: low over the frame'
        except GcodeError:
            pass
    svv['currently_docked_tool'] = 0                    # TOOL_PICK doesn't set it: the key does
    printer.objects['gcode_macro _K_STATE'] = type('M', (), {'variables': {'unlocks': 0}})()
    try:
        kin.check_move(FakeMove(60.0, 176.5, 2.0, 0.0))
        assert False, 'locked key, low outside the bed'
    except GcodeError as e:
        assert 'key locked' in str(e)
    printer.objects['gcode_macro _K_STATE'].variables['unlocks'] = 2
    kin.check_move(FakeMove(60.0, 176.5, 2.0, 0.0))     # opened: nothing on


def test_the_pointer_stays_high_outside_its_area():
    printer = FakePrinter()
    config = FakeConfig(printer)
    config.values.update(pointer='-29.903, 0, 3.15', pointer_low_area='-30, 30, 120, 160')
    ext = limn.load_config(config)
    ext._guard_moves()
    kin = printer.objects['toolhead'].kin
    for ok in ((89.9, 100.0, -3.0, 0.0), (144.65, 48.5, 0.0, 0.0), (175.0, 176.5, 7.4, 0.0)):
        kin.check_move(FakeMove(*ok))                    # paper, FSR, a dock height
    for low in ((160.0, 100.0, 1.0, 0.0), (60.0, 176.5, 2.0, 0.0)):
        try:
            kin.check_move(FakeMove(*low))
            assert False, 'the pointer low outside its area'
        except GcodeError as e:
            assert 'pointer' in str(e)


def test_the_first_touch_after_a_descent_is_dropped():
    ext, printer = make()
    ext.probe_agree = 0                         # one touch each (agreement: its own test)
    pos, said = [0.0, 0.0, 8.0, 0.0], []

    class Head:
        def get_position(self):
            return list(pos)

        def manual_move(self, p, speed):
            pos[2] = p[2]

    class Gcmd:
        def __init__(self, drop=1):
            self.drop = drop

        def respond_info(self, msg):
            said.append(msg)

        def get_int(self, name, default, minval=None, maxval=None):
            return self.drop if name == 'DROP_FIRST' else default

    touches = iter([2.0, -1.24, -1.23, -1.5])   # 2026-11-16 from Z8: in the air at 2.0, then the paper

    def touch(gcmd):
        pos[2] = next(touches)
        return pos[2]
    probe = types.SimpleNamespace(probe_session=types.SimpleNamespace(_probe=touch),
                                  get_probe_params=lambda g: {'sample_retract_dist': 0.5, 'lift_speed': 5})
    printer.objects['toolhead'] = Head()
    ext._wrap_probe(probe)
    assert probe.probe_session._probe(Gcmd()) == -1.24 and len(said) == 1
    pos[2] += 0.5                               # a sample's retract: kept
    assert probe.probe_session._probe(Gcmd()) == -1.23 and len(said) == 1
    pos[2] = 3.0                                # from high, DROP_FIRST=0: one touch
    assert probe.probe_session._probe(Gcmd(0)) == -1.5 and len(said) == 1


def test_a_touch_counts_once_the_next_agrees():
    # 2026-11-28: after a pick a jolt tripped 0.85 mm over the paper (3.70), then the paper (2.853, 2.848)
    ext, printer = make()
    pos, said = [0.0, 0.0, 4.0, 0.0], []

    class Head:
        def get_position(self):
            return list(pos)

        def manual_move(self, p, speed):
            pos[2] = p[2]

    class Gcmd:
        error = RuntimeError

        def __init__(self, agree=1):
            self.agree = agree

        def respond_info(self, msg):
            said.append(msg)

        def get_int(self, name, default, minval=None, maxval=None):
            return {'DROP_FIRST': 0, 'AGREE': self.agree}.get(name, default)

    heights = []

    def touch(gcmd):
        pos[2] = heights.pop(0)
        return pos[2]
    probe = types.SimpleNamespace(probe_session=types.SimpleNamespace(_probe=touch),
                                  get_probe_params=lambda g: {'sample_retract_dist': 0.5, 'lift_speed': 5})
    printer.objects['toolhead'] = Head()
    ext.probe_agree_on = True                   # off by default (the descent ratchet), on here
    ext._wrap_probe(probe)
    heights[:] = [3.70, 2.853, 2.848]
    assert probe.probe_session._probe(Gcmd()) == 2.848 and not heights
    assert len(said) == 1 and 'differ' in said[0]
    heights[:] = [2.85, 2.84]                   # the paper at once: one retouch
    assert probe.probe_session._probe(Gcmd()) == 2.84
    heights[:] = [3.7]                          # AGREE=0: one touch
    assert probe.probe_session._probe(Gcmd(0)) == 3.7
    heights[:] = [3.7, 3.3, 2.9, 2.5, 2.1]      # never agreeing: an error, not a guess
    try:
        probe.probe_session._probe(Gcmd())
        assert False, 'no two agreed'
    except RuntimeError as e:
        assert 'no two touches' in str(e)


def in_a_plot(printer):
    printer.objects['gcode_macro _UI'] = types.SimpleNamespace(variables={'live': 'draw'})


def test_the_crash_watch_only_in_a_plot():
    # 2026-11-22: K locked by hand outside a plot loaded the cell and shut Klipper down
    ext, printer = make()
    printer.objects['toolhead'] = types.SimpleNamespace(get_position=lambda: [0.0, 0.0, 1.0, 0.0],
                                                        get_status=lambda t: {'homed_axes': 'xyz'})
    downs = []
    printer.invoke_shutdown = downs.append
    ext._vars()['currently_docked_tool'] = 45
    ext._watch_force(300.0)
    assert downs == []
    printer.objects['print_stats'] = type('PS', (), {'get_status': lambda self, t: {'state': 'printing'}})()
    ext._watch_force(300.0)
    assert len(downs) == 1


def test_a_crash_force_shuts_down_with_a_tool_on():
    ext, printer = make()
    in_a_plot(printer)
    printer.objects['toolhead'] = types.SimpleNamespace(get_position=lambda: [0.0, 0.0, 1.0, 0.0],
                                                        get_status=lambda t: {'homed_axes': 'xyz'})   # low
    downs = []
    printer.invoke_shutdown = downs.append
    svv = ext._vars()
    svv['currently_docked_tool'] = 0
    ext._watch_force(400.0)                     # nothing on: a hand on the head, not a crash
    svv['currently_docked_tool'] = 45
    ext._watch_force(40.0)                      # drawing
    ext._dock_busy = True
    ext._watch_force(141.0)                     # a return rides the holder's lip
    ext._dock_busy = False
    assert downs == []
    ext._watch_force(260.0)
    ext._watch_force(300.0)                     # once
    assert len(downs) == 1 and '260 g' in downs[0]


def test_a_knife_stops_sooner(tmp_path):
    # a knife's tag (its pen a `knife` of the library): knife_crash_g (110), a pen's: crash_g (150)
    lib = tmp_path / 'pens.toml'
    lib.write_text('[knife-60]\nkind = "knife"\n\n[stb-88]\npress_max = 0.4\n')
    ext, printer = make()
    in_a_plot(printer)
    ext.dry_pens = str(lib)
    printer.objects['toolhead'] = types.SimpleNamespace(get_position=lambda: [0.0, 0.0, 1.0, 0.0],
                                                        get_status=lambda t: {'homed_axes': 'xyz'})   # low
    downs = []
    printer.invoke_shutdown = downs.append
    svv = ext._vars()
    svv['currently_docked_tool'] = 44
    svv['tool_tags'] = {'44': {'pen': 'knife-60', 'name': 'Sir Cuts-a-Lot'}, '45': {'pen': 'stb-88'}}
    ext._holder_tags = None
    ext._watch_force(90.0)                      # cutting deep (card 001 at 0.33: 86), not a jam yet
    assert downs == []
    ext._watch_force(115.0)
    assert len(downs) == 1 and 'knife' in downs[0] and '115 g' in downs[0]
    ext, printer = make()
    ext.dry_pens = str(lib)
    printer.objects['toolhead'] = types.SimpleNamespace(get_position=lambda: [0.0, 0.0, 1.0, 0.0],
                                                        get_status=lambda t: {'homed_axes': 'xyz'})
    downs = []
    printer.invoke_shutdown = downs.append
    svv = ext._vars()
    svv['currently_docked_tool'] = 45
    svv['tool_tags'] = {'45': {'pen': 'stb-88'}}
    ext._holder_tags = None
    ext._watch_force(120.0)                     # a pen: still crash_g
    assert downs == []


def test_a_crash_force_of_either_sign_and_a_long_rail_shut_down():
    ext, printer = make()
    in_a_plot(printer)
    printer.objects['toolhead'] = types.SimpleNamespace(get_position=lambda: [0.0, 0.0, 1.0, 0.0],
                                                        get_status=lambda t: {'homed_axes': 'xyz'})   # low
    downs = []
    printer.invoke_shutdown = downs.append
    ext._vars()['currently_docked_tool'] = 45
    ext._watch_force(-120.0)
    assert downs == []
    ext._watch_force(-200.0)                    # a push the twisted cell reads backwards: past the limit
    assert downs == []                          # ... for crash_neg_s first (a tap is shorter)
    ext.reactor.t += 0.13
    ext._watch_force(-200.0)
    assert len(downs) == 1 and '-200 g' in downs[0]
    ext, printer = make()
    downs = []
    printer.invoke_shutdown = downs.append
    printer.objects['toolhead'] = types.SimpleNamespace(get_position=lambda: [0.0, 0.0, 1.0, 0.0])
    ext._watch_rail(2.9)                        # nothing on: free to rail
    ext._vars()['currently_docked_tool'] = 45
    ext._watch_rail(1.0)                        # travel rails: 0.05-1 s
    assert downs == []
    ext._watch_rail(3.0)
    ext._watch_rail(3.1)
    assert len(downs) == 1 and 'railed for 3.0 s' in downs[0]


def test_a_touch_in_a_rail_is_done_again_then_an_error():
    ext, printer = make()
    pos, said = [0.0, 0.0, -0.5, 0.0], []      # under probe_drop_above over the last touch: no drop
    lit = types.SimpleNamespace(rails=0, flags=0, at=9e9)

    class Head:
        def get_position(self):
            return list(pos)

        def wait_moves(self):
            lit.rails += 5                      # a rail in the travel before: not the touch's

        def manual_move(self, p, speed):
            pos[2] = p[2]

    class Gcmd:
        error = RuntimeError

        def respond_info(self, msg):
            said.append(msg)

        def get_int(self, name, default, minval=None, maxval=None):
            return default

    rail_on = iter([True, False, True, True])

    def touch(gcmd):
        if next(rail_on):
            lit.rails += 1
        pos[2] = -1.2
        return pos[2]
    probe = types.SimpleNamespace(probe_session=types.SimpleNamespace(_probe=touch),
                                  get_probe_params=lambda g: {'sample_retract_dist': 0.5, 'lift_speed': 5})
    printer.objects['toolhead'] = Head()
    ext.lit, ext._last_touch_z, ext.probe_agree = lit, -1.0, 0
    ext._wrap_probe(probe)
    assert probe.probe_session._probe(Gcmd()) == -1.2
    assert len(said) == 1 and 'railed' in said[0]
    try:
        probe.probe_session._probe(Gcmd())
        assert False, 'two railed touches'
    except RuntimeError as e:
        assert 'railed during two touches' in str(e)


def test_a_crash_force_in_travel_is_logged_not_a_shutdown():
    ext, printer = make()
    in_a_plot(printer)
    downs = []
    printer.invoke_shutdown = downs.append
    ext._vars()['currently_docked_tool'] = 41
    z = [8.0]
    printer.objects['toolhead'] = types.SimpleNamespace(get_position=lambda: [0.0, 0.0, z[0], 0.0],
                                                        get_status=lambda t: {'homed_axes': 'xyz'})
    ext._watch_force(-3753.0)
    assert downs == []
    z[0] = 1.0
    ext._watch_force(300.0)
    assert len(downs) == 1


def test_a_rail_in_travel_waits_one_low_shuts_down():
    ext, printer = make()
    downs = []
    printer.invoke_shutdown = downs.append
    ext._vars()['currently_docked_tool'] = 42
    z = [6.0]
    printer.objects['toolhead'] = types.SimpleNamespace(get_position=lambda: [0.0, 0.0, z[0], 0.0])
    ext._watch_rail(3.0)
    ext._watch_rail(9.0)                        # travel: said once, no shutdown
    said = printer.objects['gcode'].said
    assert downs == [] and len([m for m in said if 'in travel' in m]) == 1
    z[0] = 1.2                                  # a pen maybe on the paper
    homed = ['']
    printer.objects['toolhead'].get_status = lambda t: {'homed_axes': homed[0]}
    ext._watch_rail(5.0)                        # after a restart: unhomed, Z reads 0: nothing moves
    assert downs == []
    homed[0] = 'xyz'
    ext._watch_rail(3.0)
    assert len(downs) == 1 and 'at Z1.20' in downs[0]


def test_a_probe_touch_holds_its_sustain_and_reads_as_before():
    # 2026-11-28: slow descents ratchet (builds over 5 g for <= ~30 ms, then a snap): a probe's arm makes
    # a touch hold probe_sustain ms, and the result is put back by speed x sustain
    ext, printer = make()
    trips = []
    ext.lit = types.SimpleNamespace(flags=0, arm=lambda: True, connect=lambda: True, rails=0, at=9e9,
                                    trip=lambda mode, *v: trips.append((mode,) + v) or 'ok')
    printer.objects['gcode'].run('LIT_ARM', PROBE='1')
    assert trips == [('band', 0.0, ext.lit_threshold[0], 40.0)]
    printer.objects['gcode'].run('LIT_ARM')
    assert len(trips) == 1                      # a plain arm: the threshold's rule
    pos = [0.0, 0.0, 1.0, 0.0]

    class Head:
        def get_position(self):
            return list(pos)

        def wait_moves(self):
            pass

        def manual_move(self, p, speed):
            pos[2] = p[2]

    class Gcmd:
        error = RuntimeError

        def respond_info(self, msg):
            pass

        def get_int(self, name, default, minval=None, maxval=None):
            return 0 if name == 'DROP_FIRST' else default

    def touch(gcmd):
        pos[2] = 1.5 - 0.08                     # tripped 40 ms after crossing at 2 mm/s
        return [0.0, 0.0, pos[2]]
    probe = types.SimpleNamespace(probe_session=types.SimpleNamespace(_probe=touch),
                                  get_probe_params=lambda g: {'probe_speed': 2.0, 'sample_retract_dist': 0.5,
                                                              'lift_speed': 5})
    printer.objects['toolhead'] = Head()
    ext._wrap_probe(probe)
    assert abs(probe.probe_session._probe(Gcmd())[2] - 1.5) < 1e-9


def test_an_arm_waits_for_the_cell_to_read_again():
    ext, printer = make()
    reactor = ext.reactor
    lit = types.SimpleNamespace(flags=0x40, arm=lambda: True, connect=lambda: True)
    ext.lit = lit

    def clean(eventtime):
        lit.flags = 0
        return reactor.NEVER
    reactor.register_timer(clean, reactor.monotonic() + 2.0)
    printer.objects['gcode'].run('LIT_ARM')
    said = printer.objects['gcode'].said
    assert any('waits for the cell' in m for m in said) and said[-1] == '[LIT] armed'
    lit.flags = 0x40                            # never again: the arm fails, no shutdown
    ext.rail_wait_s = 1.0
    try:
        printer.objects['gcode'].run('LIT_ARM')
        assert False, 'still railed'
    except GcodeError as e:
        assert 'still railed after 1 s' in str(e)


def idle_priming(prime_fails=False):
    from limn.drying import Drying
    ext, printer = make()
    gcode = printer.objects['gcode']
    now = [100000.0]
    ext.clock = lambda: now[0]
    ext.holder = types.SimpleNamespace(occupied={41, 42, 43}, busy=lambda: False)
    ext.drying = Drying(600.0, {'41': now[0] - 0.9 * 14400, '42': now[0] - 500, '43': now[0] - 590, '44': now[0] - 9e9})
    ext.drying.limits = {41: 14400.0, 42: 600.0, 43: 600.0}
    carried = [0]
    ext._carried = lambda: carried[0]
    scripts = []

    def run_script(script):
        scripts.append(script)
        if 'PRIME_PEN' in script and prime_fails:
            carried[0] = 43
            raise GcodeError('LIT: tare failed, not armed')
        if 'UNDOCK' in script:
            carried[0] = 0
    gcode.run_script = run_script
    return ext, gcode, scripts


def test_idle_priming_fineliners_first_after_a_quiet_minute():
    ext, gcode, scripts = idle_priming()
    ext._idle_prime_check(0.0, False)
    assert scripts == [] and not ext._priming   # off unless debug mode asks
    gcode.run('PRIME_IDLE', ON=1)
    assert 'due now: 43, 42, 41' in gcode.said[-1]          # Microns (10 min) first, the driest first
    ext._idle_prime_check(10.0, False)
    ext._idle_prime_check(50.0, True)           # G-code ran: the quiet minute starts again
    ext._idle_prime_check(100.0, False)
    ext.reactor.pause(ext.reactor.monotonic() + 0.1)
    assert scripts == []
    ext._idle_prime_check(161.0, False)
    ext.reactor.pause(ext.reactor.monotonic() + 0.1)
    assert scripts == ['LAZY_HOME\nPRIME_PEN T=43 HOME=0', 'LAZY_HOME\nPRIME_PEN T=42 HOME=0',
                       'LAZY_HOME\nPRIME_PEN T=41 HOME=0'] and not ext._priming
    gcode.run('PRIME_IDLE', ON=0)
    ext._idle_prime_check(1000.0, False)
    ext._idle_prime_check(2000.0, False)
    ext.reactor.pause(ext.reactor.monotonic() + 0.1)
    assert len(scripts) == 3


def test_idle_priming_docks_back_after_a_failure_and_waits():
    ext, gcode, scripts = idle_priming(prime_fails=True)
    gcode.run('PRIME_IDLE', ON=1)
    ext._idle_prime_check(0.0, False)
    ext._idle_prime_check(60.0, False)
    ext.reactor.pause(ext.reactor.monotonic() + 0.1)
    assert scripts[-1] == 'UNDOCK\nLRT_PROBE_TIP TIP=probe' and ext._carried() == 0
    assert any('again in 10 min' in m for m in gcode.said)
    ext._idle_prime_check(70.0, False)
    ext._idle_prime_check(200.0, False)
    ext.reactor.pause(ext.reactor.monotonic() + 0.1)
    assert len(scripts) == 2                    # backing off (the rest skipped too)


def test_idle_priming_gives_way_to_gcode_between_pens():
    ext, gcode, scripts = idle_priming()
    original = gcode.run_script

    def run_script(script):
        original(script)
        gcode.mutex.locked = True               # a command waited for this pen: it holds the lock next
    gcode.run_script = run_script
    gcode.run('PRIME_IDLE', ON=1)
    ext._idle_prime_check(0.0, False)
    ext._idle_prime_check(60.0, False)
    ext.reactor.pause(ext.reactor.monotonic() + 1.0)
    assert scripts == ['LAZY_HOME\nPRIME_PEN T=43 HOME=0']
    assert 'stopped for other G-code; 42, 41 later' in gcode.said[-1] and not ext._priming


def test_nothing_is_primed_with_a_tool_on_or_not_due():
    ext, gcode, scripts = idle_priming()
    gcode.run('PRIME_IDLE', ON=1, AT=1.5)
    assert 'due now: none' in gcode.said[-1]
    ext.prime_idle_at = 0.8
    ext._carried = lambda: 42
    ext._idle_prime_check(0.0, False)
    ext._idle_prime_check(100.0, False)
    ext.reactor.pause(ext.reactor.monotonic() + 0.1)
    assert scripts == []


def test_dock_by_hand_then_take_it_off_at_the_reader():
    ext, printer, mcp, gcode, svv, leds = make_with_leds(key_open=True)      # empty carriage: the key open
    nfc = _nfc(ext)
    nfc.pages = tag_pages(name='Pi HQ cam')
    wait(printer, 2.5)
    assert any('onto the carriage within 20 s' in m for m in gcode.said)
    nfc.pages = None
    wait(printer, 3)
    assert svv['currently_docked_tool'] == 0             # pushed on, the key still open: not yet
    _key(printer).triggered = False                     # the key turned ~1 mm towards locked
    wait(printer, 0.5)
    assert svv['currently_docked_tool'] == limn.MANUAL_TOOL and svv['tool_name'] == 'Pi HQ cam'
    assert svv['tool_offset_x'] == 1.25 and svv['manual_tool']['name'] == 'Pi HQ cam'
    st = ext.get_status(0)
    assert st['manual']['by'] == 'hand' and st['tools'][str(limn.MANUAL_TOOL)]['name'] == 'Pi HQ cam'
    assert '_BUZZ_711' in gcode.scripts and any('docked by hand' in m for m in gcode.said)
    assert _out_of_dock(printer)
    printer.objects['toolhead'].kin.check_move(FakeMove(100.0, 50.0, 7.0, 0.0))       # elsewhere: as before
    assert printer.objects['toolhead'].kin.checked[-1] == (100.0, 50.0, 7.0, 0.0)
    assert 'docked by hand' in raises(lambda: gcode.run('TOOL_TAG_READ'))
    assert 'on the carriage' in raises(lambda: gcode.run('DOCK_MANUAL'))
    # Off by hand (the key opened), held to the reader again
    _key(printer).triggered = True
    nfc.pages = tag_pages(name='Pi HQ cam')
    wait(printer, 2.5)
    assert svv['currently_docked_tool'] == 0 and svv['manual_tool'] is None and ext.manual is None
    assert str(limn.MANUAL_TOOL) not in ext.get_status(0)['tools'] and not _out_of_dock(printer)
    said = len(gcode.said)
    wait(printer, 2.5)                                  # still held there: not a new scan
    assert not any('Scanned' in m for m in gcode.said[said:])

def test_dock_by_hand_too_late_or_key_already_locked():
    ext, printer, mcp, gcode, svv, leds = make_with_leds(key_open=False)
    nfc = _nfc(ext)
    nfc.pages = tag_pages(name='Pi HQ cam')
    wait(printer, 2.5)
    nfc.pages = None
    wait(printer, 2)                                    # locked all along: no edge, nothing docked
    assert svv['currently_docked_tool'] == 0
    _key(printer).triggered = True
    wait(printer, 20)                                   # open now, but the window is over
    _key(printer).triggered = False
    wait(printer, 1)
    assert svv['currently_docked_tool'] == 0 and ext.manual is None

def test_dock_by_hand_stays_over_a_restart_until_dock_clear():
    printer_vars = {'currently_docked_tool': limn.MANUAL_TOOL,
                    'manual_tool': {'uid': '04112233445566', 'name': 'Pi HQ cam', 'pen': 'picam', 'by': 'hand'}}
    ext, printer, mcp, nfc, gcode, svv = make_with_holder(key_open=True)
    svv.update(printer_vars)
    printer.events['klippy:connect']()
    wait(printer, 1)
    printer.events['klippy:ready']()
    wait(printer, 0.5)
    assert ext.manual['name'] == 'Pi HQ cam' and _out_of_dock(printer)
    gcode.run('DOCK_CLEAR')
    assert svv['currently_docked_tool'] == 0 and not _out_of_dock(printer) and ext.get_status(0)['manual'] is None
    gcode.run('DOCK_CLEAR')
    assert gcode.said[-1] == '[Dock] No tool docked by hand'


# A pen swapped into a holder by hand mid-plot (TOOL_SWAP): paused until it is scanned and in
def pen_pages(pen='mic-01', color='#e8651a', name='Micron Orange', **kw):
    from limn.tool_holder import encode_pen, encode_color, PAGE_PEN, PAGE_COLOR
    pages = tag_pages(name=name, **kw)
    data = encode_pen(pen)
    pages[PAGE_PEN], pages[PAGE_PEN + 1] = data[:4], data[4:]
    pages[PAGE_COLOR] = encode_color(color)
    return pages

class FakePrintStats:
    def __init__(self, state='printing'):
        self.state = state

    def get_status(self, eventtime):
        return {'state': self.state}

def swapping(low=(15, 14, 13, 12, 11), **kw):
    ext, printer, mcp, gcode, svv, leds = make_with_leds(low=low, **kw)
    printer.objects['print_stats'] = FakePrintStats()
    printer.objects['probe'] = FakeProbe()
    printer.objects['toolhead'].get_position = lambda: [130.0, 5.0, 3.0, 0.0]
    gcode.commands['PAUSE_BASE'] = lambda gcmd: None    # Fluidd's client.cfg renamed pause_resume's
    gcode.commands['RESUME_BASE'] = lambda gcmd: None
    return ext, printer, mcp, gcode, svv, leds

def test_swap_pauses_then_resumes_once_the_pen_is_in():
    ext, printer, mcp, gcode, svv, leds = swapping()
    gcode.run('TOOL_SWAP', T=41, PEN='mic-01', COLOR='e8651a', NAME='Micron 01 Orange')
    assert gcode.scripts[-1] == 'PAUSE_BASE' and ext.get_status(0)['swap']['holder'] == 41
    moves = printer.objects['toolhead'].moves
    assert moves[-1][0][:2] == [None, 100.0] and moves[-2][0][0] == 60.0      # out of the dock, over the paper
    assert moves[-3][0][2] >= 9                                                   # up first
    mcp.low.discard(15)                                 # the old pen out
    wait(printer, 1)
    nfc = _nfc(ext)
    nfc.pages = pen_pages(color='#1e7b45', name='Micron Green')     # the wrong one first
    wait(printer, 1.5)
    nfc.pages = None
    mcp.low.add(15)
    wait(printer, 1)
    assert any('waits for Micron 01 Orange' in m for m in gcode.said) and 'RESUME_BASE' not in gcode.scripts
    mcp.low.discard(15)
    wait(printer, 1)
    nfc.pages = pen_pages()                             # the right one
    wait(printer, 1.5)
    nfc.pages = None
    mcp.low.add(15)
    wait(printer, 1)
    assert 'RESUME_BASE' in gcode.scripts and ext.get_status(0)['swap'] is None
    assert svv['tool_tags']['41']['pen'] == 'mic-01' and svv['tool_tags']['41']['color'] == '#e8651a'

def test_swap_goes_on_when_the_pen_is_there_already():
    ext, printer, mcp, gcode, svv, leds = swapping()
    svv['tool_tags'] = {'41': {'name': 'Micron Orange', 'pen': 'mic-01', 'color': '#e8651a', 'stale': False,
                              'dx': 1, 'dy': 0, 'dz': 1}}
    ext._holder_tags = None
    gcode.run('TOOL_SWAP', T=41, PEN='mic-01', COLOR='e8651a', CALIBRATE=1)
    assert 'PAUSE_BASE' not in gcode.scripts and ext.swap is None and 41 in ext._calibrate_next

def test_swap_needs_an_empty_carriage_and_is_forgotten_when_cancelled():
    ext, printer, mcp, gcode, svv, leds = swapping(carried=42, low=(15, 13, 12, 11))
    assert 'UNDOCK first' in raises(lambda: gcode.run('TOOL_SWAP', T=41, PEN='mic-01'))
    svv['currently_docked_tool'] = 0
    gcode.run('TOOL_SWAP', T=41, PEN='mic-01')
    assert ext.get_status(0)['swap']
    printer.objects['print_stats'].state = 'cancelled'
    assert ext.get_status(0)['swap'] is None


if __name__ == '__main__':
    run_tests(globals())


def probe_xy_rig(stops, held):
    '''make() with a probe pin, X/Y/Z steppers, a homing whose probing moves stop at `stops` (Y, one a
    move; None: no trigger) and a LIT whose mean force after each stop is the next of `held`.
    -> ext, printer, es, z, pos, moves, resets, calls (LIT's: ('threshold', ..), ('trip', ..), ('mean',)),
    probes (target, speed) of each probing move'''
    ext, printer = make()

    class Stepper:
        def __init__(self, name, axes):
            self.name, self.axes = name, axes

        def is_active_axis(self, a):
            return a in self.axes

    class Trsync:
        def __init__(self, steppers):
            self._steppers = steppers

        def get_steppers(self):
            return list(self._steppers)

    class Endstop:                              # Klipper's MCU_endstop, its TriggerDispatch inside
        def __init__(self):
            self._dispatch = types.SimpleNamespace(_trsyncs=[Trsync([Stepper('stepper_z', 'z')])])

        def add_stepper(self, s):
            self._dispatch._trsyncs[0]._steppers.append(s)

        def get_steppers(self):
            return [s for t in self._dispatch._trsyncs for s in t.get_steppers()]

    es = Endstop()
    z = es.get_steppers()[0]
    kin = printer.objects['toolhead'].kin
    kin.get_steppers = lambda: [Stepper('stepper_x', 'xy'), Stepper('stepper_y', 'xy'), z]
    printer.objects['probe'] = types.SimpleNamespace(mcu_probe=types.SimpleNamespace(mcu_endstop=es))
    assert 'klippy:mcu_identify' not in printer.events      # Z probes keep only Z on the pin

    pos = [100.0, 160.0, 2.5]
    moves = []
    printer.objects['toolhead'].get_position = lambda: list(pos) + [0.0]
    printer.objects['toolhead'].manual_move = lambda c, s: moves.append((c, s))
    resets = []
    printer.objects['gcode_move'] = types.SimpleNamespace(reset_last_position=lambda: resets.append(1))

    probes = []
    stops, held = list(stops), list(held)

    class Homing:
        def probing_move(self, endstop, target, speed, check_movement=True):
            assert endstop is es and not check_movement
            assert [s.name for s in es.get_steppers()] == ['stepper_z', 'stepper_x', 'stepper_y']
            probes.append((list(target[:3]), speed))
            y = stops.pop(0)
            if y is None:
                raise GcodeError('No trigger on probe after full movement')
            pos[1] = y                          # stopped by the touch
            return [pos[0], y, pos[2], 0.0]
    printer.objects['homing'] = Homing()
    calls = []

    def mean(seconds):
        calls.append(('mean',))
        return held.pop(0)
    ext.lit = types.SimpleNamespace(threshold=lambda *g: calls.append(('threshold',) + g),
                                    trip=lambda *a: calls.append(('trip',) + a), mean=mean, status=lambda t: {})
    return ext, printer, es, z, pos, moves, resets, calls, probes


def test_probe_xy_moves_sideways_until_the_touch():
    # 2026-11-19: the pen's touch stops X/Y moves too (the probe's pin gets the X/Y steppers). 2026-12-08:
    # the touch is 2 g held 30 ms (LIT's band trip after the arm's tare), the contact put back by 0.5 mm/s x 30 ms
    ext, printer, es, z, pos, moves, resets, calls, probes = probe_xy_rig([160.83], [3.0])
    gcode = printer.objects['gcode']
    gcode.run('PROBE_XY', AXIS='y', DIR=1, DIST=1.5)
    assert probes == [([100.0, 161.5, 2.5], 0.5)]
    assert calls == [('threshold', 2.0, 2.0 * 0.7), ('trip', 'band', 0.0, 2.0, 30.0), ('mean',),
                     ('trip', 'off'), ('threshold', 5.0, 3.5)]      # 2 g (+ only) for this move, LIT's own after
    assert 'M400\nLIT_ARM' in gcode.scripts
    (away, speed), = moves
    assert abs(away[1] - 160.615) < 1e-9 and away[0] == 100.0 and speed == 0.5     # backed off BACK
    assert ext.get_status(0)['probe_xy'] == {'axis': 'Y', 'dir': 1, 'x': 100.0, 'y': 160.815, 'z': 2.5,
                                             'travel': 0.815, 'held': 3.0, 'air': []}
    assert resets and any('[PROBE_XY] Y+ contact' in m and '+3.0 g held' in m for m in gcode.said)
    assert es.get_steppers() == [z]                          # off again


def test_probe_xy_sustain_0_is_the_plain_threshold():
    ext, printer, es, z, pos, moves, resets, calls, probes = probe_xy_rig([160.83], [3.0])
    printer.objects['gcode'].run('PROBE_XY', AXIS='Y', DIR=1, DIST=1.5, SUSTAIN=0)
    assert calls == [('threshold', 2.0, 1.4), ('mean',), ('threshold', 5.0, 3.5)]
    assert ext.get_status(0)['probe_xy']['y'] == 160.83 and ext.get_status(0)['probe_xy']['travel'] == 0.83


def test_probe_xy_plain_goes_on_past_a_trip_in_the_air():
    # 2026-12-08: 41 of 57 side contacts on the cards were the plain 2 g's trips on the motion's noise: the pen
    # stopped, nothing held it. SUSTAIN=0 (the plain rule): on from the stop
    ext, printer, es, z, pos, moves, resets, calls, probes = probe_xy_rig([160.4, 160.9], [0.2, 3.1])
    gcode = printer.objects['gcode']
    gcode.run('PROBE_XY', AXIS='Y', DIR=1, DIST=1.5, SPEED=2, SUSTAIN=0)
    assert [t for t, _ in probes] == [[100.0, 161.5, 2.5]] * 2      # on from the stop to the same end
    assert gcode.scripts.count('M400\nLIT_ARM') == 1                # no tare near a wall
    assert calls == [('threshold', 2.0, 1.4), ('mean',), ('mean',), ('threshold', 5.0, 3.5)]
    got = ext.get_status(0)['probe_xy']
    assert got['air'] == [0.4] and got['y'] == 160.9 and got['held'] == 3.1 and abs(got['travel'] - 0.9) < 1e-9
    assert any('tripped in the air after 0.400 mm' in m for m in gcode.said)


def test_probe_xy_held_trip_is_the_contact_whatever_is_held_after():
    # 2026-12-09, a Stabilo 88 on the strip: a real wall at 4.8 g, then -1.6 g once stopped (the felt nib let go);
    # the old way on from there pushed 0.17 mm into the wall. Held 30 ms a trip is a contact (none in free air)
    ext, printer, es, z, pos, moves, resets, calls, probes = probe_xy_rig([160.4], [-1.6])
    gcode = printer.objects['gcode']
    gcode.run('PROBE_XY', AXIS='Y', DIR=1, DIST=1.5, SPEED=2)
    assert len(probes) == 1
    got = ext.get_status(0)['probe_xy']
    assert got['air'] == [] and got['held'] == -1.6 and abs(got['y'] - (160.4 - 2 * 0.03)) < 1e-9


def test_probe_xy_only_air_is_an_error_and_puts_lit_back():
    ext, printer, es, z, pos, moves, resets, calls, probes = probe_xy_rig([160.3, 160.6, 160.9], [0.1, -0.4, 0.3])
    gcode = printer.objects['gcode']
    msg = raises(lambda: gcode.run('PROBE_XY', AXIS='Y', DIR=1, DIST=1.5, SUSTAIN=0))
    assert '3 trips in the air' in msg and len(probes) == 3 and not moves
    assert calls[-1:] == [('threshold', 5.0, 3.5)] and es.get_steppers() == [z]


def test_probe_xy_errors_put_lit_back():
    ext, printer, es, z, pos, moves, resets, calls, probes = probe_xy_rig([None], [])
    gcode = printer.objects['gcode']
    try:
        gcode.run('PROBE_XY', AXIS='X', DIR=-1, G=3)
        assert False
    except GcodeError:
        pass
    assert calls == [('threshold', 3.0, 3.0 * 0.7), ('trip', 'band', 0.0, 3.0, 30.0), ('trip', 'off'),
                     ('threshold', 5.0, 3.5)] and es.get_steppers() == [z]     # put back on errors too
    for bad in ({'AXIS': 'Z', 'DIR': 1}, {'AXIS': 'X', 'DIR': 0}, {'AXIS': 'X', 'DIR': 1, 'DIST': 'x'}):
        try:
            gcode.run('PROBE_XY', **bad)
            assert False, bad
        except (GcodeError, ValueError):
            pass



def guarded(trips_at=None):
    '''make() with a probe pin, X/Y/Z steppers, a homing that stops at trips_at (or runs to the end) and a LIT
    that records its trip modes.'''
    ext, printer = make()

    class Stepper:
        def __init__(self, name, axes):
            self.name, self.axes = name, axes

        def is_active_axis(self, a):
            return a in self.axes

    class Trsync:
        def __init__(self, steppers):
            self._steppers = steppers

        def get_steppers(self):
            return list(self._steppers)

    class Endstop:
        def __init__(self):
            self._dispatch = types.SimpleNamespace(_trsyncs=[Trsync([Stepper('stepper_z', 'z')])])

        def add_stepper(self, s):
            self._dispatch._trsyncs[0]._steppers.append(s)

        def get_steppers(self):
            return [s for t in self._dispatch._trsyncs for s in t.get_steppers()]

    es = Endstop()
    z = es.get_steppers()[0]
    kin = printer.objects['toolhead'].kin
    kin.get_steppers = lambda: [Stepper('stepper_x', 'xy'), Stepper('stepper_y', 'xy'), z]
    printer.objects['probe'] = types.SimpleNamespace(mcu_probe=types.SimpleNamespace(mcu_endstop=es))
    pos = [110.0, 40.0, 1.5]
    printer.objects['toolhead'].get_position = lambda: list(pos) + [0.0]
    printer.objects['gcode_move'] = types.SimpleNamespace(reset_last_position=lambda: None)
    calls = []

    class Homing:
        def manual_home(self, toolhead, endstops, target, speed, probe_pos, triggered, check_triggered):
            calls.append((target[:3], speed, probe_pos, triggered, check_triggered,
                          [s.name for s in es.get_steppers()]))
            end = trips_at or target[:3]
            pos[:3] = end
            return list(end) + [0.0]
    printer.objects['homing'] = Homing()
    trips = []
    ext.lit = types.SimpleNamespace(trip=lambda mode, *v: trips.append((mode,) + v) or 'ok', grams=12.5, flags=0,
                                    status=lambda t: {}, connect=lambda: True)
    return ext, printer, es, z, calls, trips


def test_guarded_move_runs_to_its_end_untripped_with_xy_on_the_pin():
    ext, printer, es, z, calls, trips = guarded()
    gcode = printer.objects['gcode']
    gcode.run('GUARDED_MOVE', X=100, Z=1.2, F=120, MODE='band', LO=6, HI=25)
    (target, speed, probe_pos, triggered, check), = [c[:5] for c in calls]
    assert target == [100.0, 40.0, 1.2] and speed == 2.0 and probe_pos and triggered and not check
    assert calls[0][5] == ['stepper_z', 'stepper_x', 'stepper_y'] and es.get_steppers() == [z]
    assert trips == [('band', 6.0, 25.0), ('off',)]
    g = ext.get_status(0)['guard']
    assert not g['tripped'] and g['x'] == 100.0 and g['travel'] == g['of'] and g['grams'] == 12.5
    assert any('[GUARD] done' in m for m in gcode.said)


def test_guarded_move_says_where_it_tripped_and_takes_the_trip_off_on_errors():
    ext, printer, es, z, calls, trips = guarded(trips_at=[106.0, 40.0, 1.3])
    gcode = printer.objects['gcode']
    gcode.run('GUARDED_MOVE', X=100, Z=1.2, MODE='pierce', MIN=5, DROP=1, FLAT=250)
    assert trips == [('pierce', 5.0, 1.0, 250.0, 0.5, 0.0), ('off',)]
    g = ext.get_status(0)['guard']
    assert g['tripped'] and g['x'] == 106.0 and abs(g['travel'] - (16 + 0.04) ** 0.5) < 1e-3
    trips.clear()
    printer.objects['homing'].manual_home = lambda *a: (_ for _ in ()).throw(GcodeError('shutdown'))
    try:
        gcode.run('GUARDED_MOVE', X=90, MODE='above', HI=60)
        assert False
    except GcodeError:
        pass
    assert trips == [('band', 0.0, 60.0), ('off',)] and es.get_steppers() == [z]
    for bad in ({'MODE': 'off'}, {'MODE': 'what'}, {'MODE': 'band', 'LO': 30, 'HI': 20}, {'F': 0}):
        try:
            gcode.run('GUARDED_MOVE', X=90, **bad)
            assert False, bad
        except (GcodeError, ValueError):
            pass


def test_guarded_move_sends_sustain_and_drift_as_lit_band_extras():
    # 2026-11-22: a holder's knock rang +-20 g (SUSTAIN), the cable adds ~2-3 g/mm going down (DRIFT)
    ext, printer, es, z, calls, trips = guarded()
    gcode = printer.objects['gcode']
    gcode.run('GUARDED_MOVE', Z=-1, F=30, MODE='above', HI=6, SUSTAIN=30, DRIFT=3)
    assert trips == [('band', 0.0, 6.0, 30.0, 1.5), ('off',)]          # 3 g/mm at 0.5 mm/s
    trips.clear()
    gcode.run('GUARDED_MOVE', Z=-2, F=60, MODE='above', HI=6, DRIFT=2)
    assert trips == [('band', 0.0, 6.0, 0.0, 2.0), ('off',)]
    trips.clear()
    gcode.run('GUARDED_MOVE', Z=-1, MODE='band', LO=5, HI=25, SUSTAIN=20)
    assert trips == [('band', 5.0, 25.0, 20.0, 0.0), ('off',)]
    trips.clear()
    gcode.run('GUARDED_MOVE', Z=-2, MODE='above', HI=6)                   # none: the old two values
    assert trips == [('band', 0.0, 6.0), ('off',)]


def test_a_force_while_idle_is_a_hand_not_a_crash():
    # 2026-11-21: the head moved by hand, nothing queued: the knife's limit shut Klipper down
    ext, printer = make()
    in_a_plot(printer)
    downs = []
    printer.invoke_shutdown = downs.append
    ext._vars()['currently_docked_tool'] = 45
    busy = [10.0, 20.0, True]                   # print_time, MCU's estimate, lookahead empty: idle 10 s
    printer.objects['toolhead'] = types.SimpleNamespace(get_position=lambda: [0.0, 0.0, 1.0, 0.0],
                                                        get_status=lambda t: {'homed_axes': ''},
                                                        check_busy=lambda t: tuple(busy))
    ext._watch_force(-300.0)
    ext._watch_force(400.0)
    ext._watch_rail(9.0)
    said = [m for m in printer.objects['gcode'].said if 'while idle' in m]
    assert downs == [] and len(said) == 1
    busy[1] = 10.5                              # a move ended 0.5 s ago: still guarded
    ext._watch_force(300.0)
    assert len(downs) == 1 and '300 g' in downs[0]


def test_a_tap_is_no_crash_a_guard_is_low_and_at_once():
    ext, printer = make()
    downs = []
    printer.invoke_shutdown = downs.append
    ext._vars()['currently_docked_tool'] = 45
    printer.objects['toolhead'] = types.SimpleNamespace(get_position=lambda: [0.0, 0.0, 7.0, 0.0],
                                                        get_status=lambda t: {'homed_axes': 'xyz'})
    ext._watch_force(-180.0)                    # a tap: 40 ms past the limit
    ext.reactor.t += 0.04
    ext._watch_force(-160.0)
    ext.reactor.t += 0.04
    ext._watch_force(-20.0)
    ext._watch_force(-160.0)                    # a new one starts its own clock
    assert downs == []
    ext._guard_g, ext._guard_until = 40.0, ext.reactor.t + 60     # BOOP_PARK's: in travel too, at once
    ext.reactor.t += 61
    ext._watch_force(-45.0)                     # run out (a park that failed half way)
    assert downs == []
    ext._guard_until = ext.reactor.t + 60
    ext._watch_force(-148.0)                    # a boop during the park: a tap
    ext.reactor.t += 0.1
    ext._watch_force(-60.0)
    ext.reactor.t += 0.04
    ext._watch_force(-5.0)
    assert downs == []
    ext._watch_force(-45.0)                     # a snag: it lasts
    ext.reactor.t += 0.16
    ext._watch_force(-50.0)
    assert len(downs) == 1 and 'LIT_GUARD G=40' in downs[0]


def test_a_boop_pauses_a_live_plot_once():
    ext, printer = make()
    ui = types.SimpleNamespace(variables={'live': 'draw'})
    printer.objects['gcode_macro _UI'] = ui
    t = 0.0
    for dt, g in [(0, 0)] * 30 + [(0, -120), (0, -120), (0, 0), (0, 0), (0, 0), (0, -110), (0, -100)] + [(0, 0)] * 20:
        t += 0.04
        ext.reactor.t = t
        ext._on_force(float(g))
    assert ext.boops == 1 and ext._boop_pending
    gcmd = types.SimpleNamespace(error=RuntimeError)
    try:
        ext.cmd_BOOP_CHECK(gcmd)
        assert False, 'a boop is pending'
    except RuntimeError as e:
        assert 'booped' in str(e)
    ext.cmd_BOOP_CHECK(gcmd)                    # once
    ui.variables['live'] = ''
    for g in [-120, -120, 0, 0, 0, -110, -100] + [0] * 20:
        t += 0.04
        ext.reactor.t = t
        ext._on_force(float(g))
    assert ext.boops == 2 and not ext._boop_pending      # outside a plot: only the grams
    assert any(m.startswith('[boop] 120 g') for m in printer.objects['gcode'].said)


def test_k_turned_off_after_15_s_on():
    ext, printer = make()
    k = types.SimpleNamespace(on=True)
    k.is_motor_enabled = lambda: k.on
    printer.objects['stepper_enable'] = types.SimpleNamespace(get_steppers=lambda: ['axis_k'],
                                                              lookup_enable=lambda name: k)
    offs = []
    ext.reactor.register_callback = lambda cb: offs.append(cb)
    for t in (0.0, 10.0, 14.0):
        ext._k_tick(t)
    k.on = False
    ext._k_tick(16.0)                           # off in between: the clock starts again
    k.on = True
    for t in (17.0, 25.0, 31.9):
        ext._k_tick(t)
    assert offs == []
    ext._k_tick(32.0)
    assert len(offs) == 1


def test_guarded_move_nowhere_to_go_returns_at_once():
    # 2026-11-26: a pen's ride after its dig tripped at the target: a homing move of no steps shut the MCU down
    ext, printer, es, z, calls, trips = guarded()
    gcode = printer.objects['gcode']
    at = printer.objects['toolhead'].get_position()
    gcode.run('GUARDED_MOVE', X=at[0], Y=at[1], Z=at[2], F=2000, MODE='band', LO=6, HI=60)
    assert trips == [] and ext.guard['tripped'] is False and ext.guard['travel'] == 0.0

def test_tags_off_no_reads_no_scans_any_tool_for_a_swap():
    '''TOOL_TAG_USE ON=0 (user 2026-12-09: "make rfid completely optional"): kept over restarts; no read at the
    reader, no hand scans, a swap goes on with whatever tool is put in; the carried tool isn't "untagged".'''
    ext, printer, mcp, gcode, svv, leds = swapping()
    assert ext.get_status(0)['tags_on'] is True
    gcode.run('TOOL_TAG_USE', ON=0)
    assert svv['tags_off'] is True and ext.get_status(0)['tags_on'] is False and 'tags off' in gcode.said[-1]
    assert ext._scan_gate() is None                                     # no hand scans
    moves = len(printer.objects['toolhead'].moves)
    gcode.run('TOOL_TAG_READ')
    assert 'not read' in gcode.said[-1] and len(printer.objects['toolhead'].moves) == moves    # no trip to the reader
    assert ext.leds._carried_digit(43) == (43, 'carried')
    gcode.run('TOOL_SWAP', T=41, PEN='mic-01', COLOR='e8651a', NAME='Micron 01 Orange')
    assert gcode.scripts[-1] == 'PAUSE_BASE'
    mcp.low.discard(15)
    wait(printer, 1)
    mcp.low.add(15)                                     # a tool in, not scanned
    wait(printer, 1)
    assert 'RESUME_BASE' in gcode.scripts and ext.swap is None
    gcode.run('TOOL_TAG_USE', ON=1)
    assert svv['tags_off'] is False and ext.get_status(0)['tags_on'] is True and ext._scan_gate() is not None
