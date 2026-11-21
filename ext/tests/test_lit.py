# uv run python ext/tests/test_lit.py
import json
import os
import tempfile

from fakes import FakeReactor, run_tests
from limn.lit import Lit, LitBus, tone, TOUCH, ARMED, SUM_OK, TARING, RAIL
from limn.i2c import MCP23017
from test_dock import FakeSerial


def sample(g, flags=SUM_OK):
    return '!LRT>>data>>' + json.dumps({'values': [flags, int(g * 1000), 0, []], 'kind': 6, 'hop': 0,
                                         'state': 42}) + '>>\r\n'


def connected_lit(replies=None, log_dir=None):
    reactor = FakeReactor()
    said = []
    lit = Lit(reactor, '/dev/null', say=said.append, log_dir=log_dir or tempfile.mkdtemp())
    lit.link.serial = FakeSerial(replies)
    lit.link.timer = reactor.register_timer(lit.link._read, reactor.NOW)
    return reactor, lit, said


def test_reset_mutes_the_crash_watch_until_lit_streams_again():
    # 2026-11-19: after a crash LIT kept sending 7539 g; each Klipper start shut down on its first sample
    reactor, lit, said = connected_lit()
    old = lit.link.serial
    old.incoming = sample(7539).encode()
    seen = []
    lit.on_sample = seen.append
    back = reactor.t + 2.0                      # its USB comes back after ~2 s

    def connect():
        if lit.link.serial:
            return True
        if reactor.monotonic() < back:
            return False
        if not lit.link.serial:
            lit.link.serial = FakeSerial()
            lit.link.serial.incoming = (sample(3.0, SUM_OK | TARING) + sample(0.1)).encode()
            lit.link.timer = reactor.register_timer(lit.link._read, reactor.NOW)
        return True
    lit.link.connect = connect
    assert lit.reset()
    assert 'reset()\r\n' in old.written and 'rate(25)\r\n' in lit.link.serial.written
    assert seen == [] and not lit.resetting
    lit.link.serial.incoming = sample(0.2).encode()
    reactor.pause(reactor.t + 0.05)
    assert seen == [0.2]


def test_reset_gives_up_when_lit_stays_away():
    reactor, lit, _ = connected_lit()
    lit.link.connect = lambda: False
    assert not lit.reset() and not lit.resetting


def test_samples_give_the_force_and_flags():
    reactor, lit, _ = connected_lit()
    lit.link.serial.incoming = (sample(2.0) + sample(4.0, SUM_OK | ARMED) + sample(99, SUM_OK | TARING)).encode()
    reactor.pause(0.05)
    assert lit.mean() == 3.0                    # the taring sample is left out
    st = lit.status(reactor.t)
    assert st['connected'] and st['adc_ok'] and not st['touch']


def test_other_hops_and_kinds_are_ignored():
    reactor, lit, _ = connected_lit()
    lit.link.serial.incoming = b'!LRT>>data>>{"values": [12, 5000, 0, []], "kind": 4, "hop": 0}>>\n' \
                               b'!LRT>>data>>{"values": [12, 5000, 0, []], "kind": 6, "hop": 1}>>\n'
    reactor.pause(0.05)
    assert lit.mean() is None


def test_tare_waits_for_its_reply():
    reactor, lit, _ = connected_lit({'tare()': '!LRT>>log>>{"text": "adc>>ok"}>>\n!LRT>>log>>{"text": "tare>>391574"}>>\n'})
    assert lit.tare() == '391574'


def test_px_sends_the_colours_and_off():
    reactor, lit, _ = connected_lit({'px(2,ff0000,00ff00)': '!LRT>>log>>{"text": "px>>2 from 2, last (0, 51, 0)"}>>\n',
                                     'px(off)': '!LRT>>log>>{"text": "px>>60 from 0, last (0, 0, 0)"}>>\n'})
    assert lit.px(2, ['ff0000', '00ff00']) == '2 from 2, last (0, 51, 0)'
    assert lit.px() == '60 from 0, last (0, 0, 0)'
    try:
        lit.px(0, ['red'])
        assert False, 'not hex'
    except ValueError:
        pass


def test_servo_is_one_timed_move():
    reactor, lit, _ = connected_lit({'servo(1300,400)': '!LRT>>log>>{"text": "servo>>1300 us for 400 ms"}>>\n'})
    assert lit.servo(1300, 400) == '1300 us for 400 ms'


def test_tool_id_line():
    reactor, lit, _ = connected_lit({'tool()': '!LRT>>log>>{"text": "tool>>passive (adc 812)"}>>\n'})
    assert lit.tool() == ('passive', 812)
    reactor, lit, _ = connected_lit({'tool()': '!LRT>>log>>{"text": "tool>>none (adc 65535)"}>>\n'})
    assert lit.tool()[0] == 'none'


def i2c_reply(rid, data=None, error=None):
    d = {'id': rid, 'ok': error is None, 'data': data or []} if error is None else \
        {'id': rid, 'ok': False, 'error': error}
    return '!LRT>>i2c>>' + json.dumps(d) + '>>\n'


def test_i2c_over_lit_runs_the_mcp23017_driver():
    reactor, lit, _ = connected_lit({'i2c(1,32,w12,r2)': i2c_reply('1', ['0f80'])})
    assert MCP23017(LitBus(lit), 0x20).read() == 0x800f


def test_the_pn532_gets_a_long_bus_timeout_the_holders_not():
    reactor, lit, _ = connected_lit({'i2c(1,36,t250000,r1)': i2c_reply('1', ['01']),
                                     'i2c(2,32,w12,r2)': i2c_reply('2', ['0000'])})
    bus = LitBus(lit)
    assert bus.transfer(0x24, 1) == [b'\x01'] and bus.transfer(0x20, b'\x12', 2) == [b'\x00\x00']


def test_i2c_error_and_silence_are_oserrors():
    reactor, lit, _ = connected_lit({'i2c(1,36,r1)': i2c_reply('1', error='OSError(5,)')})
    for _ in range(2):              # the bus error, then no reply at all
        try:
            lit.i2c(0x24, 1)
            assert False
        except OSError:
            pass
    assert not lit._i2c_busy


def test_a_late_reply_to_another_request_is_dropped():
    '''2026-11-21: a beep timed out, its reply came late and stayed; 600 s on the ids came round and
    the holders' read took it (no data): IndexError in a timer, Klipper shut down.'''
    reactor, lit, _ = connected_lit({'i2c(1,32,w12,r2)': i2c_reply('1', ['0f80'])})
    lit.link.serial.incoming = i2c_reply('1').encode()          # the old write's, before we ask
    reactor.pause(0.05)
    assert MCP23017(LitBus(lit), 0x20).read() == 0x800f


def test_a_read_without_its_bytes_is_an_oserror():
    reactor, lit, _ = connected_lit({'i2c(1,32,w12,r2)': i2c_reply('1'),
                                     'i2c(2,32,w12,r2)': i2c_reply('2', ['0f'])})
    for _ in range(2):
        try:
            MCP23017(LitBus(lit), 0x20).read()
            assert False
        except OSError:
            pass


def probe_replies(answer, stuck_at=None, skip=()):
    replies, rid = {}, 0
    for addr in range(0x08, 0x78):
        if addr in skip:
            continue
        rid += 1
        error = 'OSError(110,)' if addr == stuck_at else None if addr in answer else 'OSError(5,)'
        replies[f'i2c({rid},{addr},r1)'] = i2c_reply(str(rid), ['01'], error=error)
    return replies


def test_probe_reads_each_address_but_the_tag_reader():
    reactor, lit, _ = connected_lit(probe_replies({0x1e, 0x20, 0x24, 0x49}, skip=(0x24,)))
    assert lit.i2c_probe(skip=(0x24,)) == [0x1e, 0x20, 0x49]
    assert not any(',36,' in w for w in lit.link.serial.written)


def test_probe_stops_at_a_stuck_bus():
    reactor, lit, _ = connected_lit(probe_replies({0x1e}, stuck_at=0x20))
    try:
        lit.i2c_probe()
        assert False
    except OSError as e:
        assert 'stuck at 0x20' in str(e)
    assert not any(',33,' in w for w in lit.link.serial.written)


def test_tone_writes_frequency_and_length():
    reactor, lit, _ = connected_lit({'i2c(1,30,wd007000064000000)': i2c_reply('1')})
    tone(lit, 2000, 100)
    assert lit.link.serial.written[-1].startswith('i2c(1,30,wd007000064000000)')


def test_tare_failure_and_timeout():
    reactor, lit, _ = connected_lit({'tare()': '!LRT>>log>>{"text": "tare>>failed: no samples"}>>\n'})
    try:
        lit.tare()
        assert False
    except RuntimeError:
        pass
    reactor, lit, _ = connected_lit()
    try:
        lit.threshold(3)
        assert False
    except TimeoutError:
        pass


def test_arm():
    reactor, lit, _ = connected_lit({'arm(lit)': '!LRT>>armed>>{"hop": 0, "role": "lit", "armed": true}>>\n'})
    assert lit.arm() is True
    reactor, lit, _ = connected_lit({'arm(lit)': '!LRT>>armed>>{"hop": 0, "role": "lit", "armed": false}>>\n'})
    assert lit.arm() is False


def test_log_rows_have_where_the_toolhead_was():
    d = tempfile.mkdtemp()
    reactor, lit, _ = connected_lit(log_dir=d)
    path = lit.log_start('t1', lambda t: (1.0, 2.0, 0.5, 40.0))
    assert lit.link.serial.written[-1].strip() == 'rate(100)'
    lit.link.serial.incoming = (sample(7.5, SUM_OK | TOUCH)).encode()
    reactor.pause(0.05)
    assert lit.log_stop() == (path, 1)
    assert lit.link.serial.written[-1].strip() == 'rate(25)'
    head, row = [json.loads(l) for l in open(os.path.join(d, 't1.jsonl'))]
    assert head['row'][:3] == ['t', 'g', 'flags'] and row[1:] == [7.5, SUM_OK | TOUCH, 1.0, 2.0, 0.5, 40.0]


def test_debug_lines():
    reactor, lit, said = connected_lit()
    lit.debug(0.2)
    lit.link.serial.incoming = (sample(1.0) + sample(3.0)).encode()
    reactor.pause(0.45)
    assert any('+2.00 g' in s for s in said), said
    lit.debug(0)
    n = len(said)
    reactor.pause(1.0)
    assert len(said) == n


def test_railed_samples_skip_the_crash_watch_and_count_as_rails():
    # 2026-11-19: in fast travel LIT's reading sat at full scale (-7570 g) for 0.05-1 s, an open wire
    reactor, lit, _ = connected_lit()
    seen, rails = [], []
    lit.on_sample, lit.on_rail = seen.append, rails.append
    lit.link.serial.incoming = (sample(1.0) + sample(1.0, SUM_OK | RAIL | TOUCH)).encode()
    reactor.pause(0.05)
    lit.link.serial.incoming = (sample(1.0, SUM_OK | RAIL | TOUCH) + sample(1.2)).encode()
    reactor.pause(0.1)
    lit.link.serial.incoming = (sample(0.0, RAIL | TOUCH)).encode()
    reactor.pause(0.15)
    assert seen == [1.0, 1.2] and lit.rails == 2
    assert rails[0] == 0.0 and rails[1] > 0.0 and rails[2] == 0.0
    st = lit.status(reactor.t)
    assert st['railed'] and st['rails'] == 2


def test_rail_lines_go_to_the_log():
    reactor, lit, _ = connected_lit()
    lit.link.serial.incoming = b'!LRT>>log>>{"text": "rail>>- 230 ms, 138 samples, raw -8388608..-8388608"}>>\n'
    reactor.pause(0.05)
    assert lit.logs[-1].startswith('rail>>- 230 ms')


def test_threshold_lines():
    replies = {c: '!LRT>>log>>{"text": "threshold>>ok"}>>\n'
               for c in ('threshold(5)', 'threshold(5,3)', 'threshold(2,1.4,2)')}
    replies['threshold(0)'] = '!LRT>>log>>{"text": "threshold>>refused: 0"}>>\n'
    reactor, lit, _ = connected_lit(replies)
    lit.threshold(5)
    lit.threshold(5, 3)
    lit.threshold(2, None, 2)
    assert [w.strip() for w in lit.link.serial.written[-3:]] == ['threshold(5)', 'threshold(5,3)', 'threshold(2,1.4,2)']
    try:
        lit.threshold(0)
        assert False, 'refused'
    except ValueError:
        pass


if __name__ == '__main__':
    run_tests(globals())

