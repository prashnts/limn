# uv run python ext/tests/test_buzzer.py
from fakes import FakeReactor, run_tests
from limn.buzzer import Buzzers, note_hz, parse_voice, tone_bytes, move_bytes


class Wire:
    '''A bus that keeps (time, address, bytes); `fail` addresses raise.'''

    def __init__(self, reactor, fail=()):
        self.reactor, self.fail, self.sent = reactor, set(fail), []

    def transfer(self, addr, *parts):
        if addr in self.fail:
            raise OSError("NACK")
        self.sent.append((round(self.reactor.monotonic(), 2), addr, bytes(parts[0])))
        return []


def test_note_names():
    assert note_hz('A4') == 440.
    assert round(note_hz('D6')) == 1175 and round(note_hz('Cs6')) == 1109 == round(note_hz('C#6'))
    assert round(note_hz('Ab4')) == 415 == round(note_hz('Gs4'))
    assert note_hz('R') == 0. and note_hz('987') == 987.


def test_parse_voice_and_octaves():
    assert parse_voice('A4:100:20, R:50,880:10') == [(440., 100, 20), (0., 50, 0), (880., 10, 0)]
    assert parse_voice('A4:100', octaves=1) == [(880., 100, 0)]
    for bad in ('A4', 'A4:1:2:3', 'H4:100', 'A4:-1'):
        try:
            parse_voice(bad)
            assert False, bad
        except ValueError:
            pass


def test_bytes():
    assert tone_bytes(2000, 100) == bytes.fromhex('d007000064000000')
    assert move_bytes(0x1F)[:3] == b'CF>' and len(move_bytes(0x1F)) == 40


def test_voices_play_on_their_own_buzzers_on_time():
    reactor = FakeReactor()
    wire = Wire(reactor)
    buzzers = Buzzers(reactor, wire, [0x1E, 0x1F])
    length = buzzers.play([parse_voice('A4:100:100,R:100,B4:100'), parse_voice('A3:250:50,A3:100')], 1.0)
    assert abs(length - 0.4) < 1e-9
    reactor.pause(2.0)
    assert wire.sent == [(1.0, 0x1E, tone_bytes(440, 100)), (1.0, 0x1F, tone_bytes(220, 250)),
                         (1.3, 0x1E, tone_bytes(493, 100)), (1.3, 0x1F, tone_bytes(220, 100))]
    assert not reactor.timers or all(w == reactor.NEVER for w in reactor.timers.values())


def test_a_voice_without_a_buzzer_is_left_out_and_errors_stay_quiet():
    reactor = FakeReactor()
    wire = Wire(reactor, fail={0x1E})
    buzzers = Buzzers(reactor, wire, [0x1E])
    assert buzzers.play([parse_voice('A4:100'), parse_voice('A5:900')], 0.0) == 0.1
    reactor.pause(1.0)
    assert wire.sent == []
    Buzzers(reactor, wire, ready=lambda: False).tone(440, 100)
    assert wire.sent == []


def test_a_late_note_plays_what_is_left_or_nothing():
    reactor = FakeReactor()
    wire = Wire(reactor)
    buzzers = Buzzers(reactor, wire, [0x1E])
    reactor.t = 0.05                            # the reactor runs the tune 60 ms late (its tick)
    buzzers.play([parse_voice('A4:100,B4:60')], 0.0)
    reactor.pause(0.2)
    assert wire.sent[0][2] == tone_bytes(440, 40)
    assert len(wire.sent) == 2                  # B4 is on time again


def test_with_a_player_a_tune_is_one_call_a_voice_with_offsets():
    reactor = FakeReactor()
    calls = []
    buzzers = Buzzers(reactor, Wire(reactor), [0x1E], player=lambda *a: calls.append(a))
    reactor.t = 1.0
    buzzers.play([parse_voice('A4:100:50,R:200,B4:60'), parse_voice('A3:100')], 1.25)
    assert len(calls) == 1                      # the second voice has no buzzer
    address, delay, notes = calls[0]
    assert address == 0x1E and abs(delay - 0.25) < 1e-9
    assert [(round(hz), ms, at) for hz, ms, at in notes] == [(440, 100, 0), (494, 60, 350)]
    buzzers.note(880, 70, 1.5)
    assert calls[1][0] == 0x1E and calls[1][2] == [(880, 70, 0)]


if __name__ == '__main__':
    run_tests(globals())
