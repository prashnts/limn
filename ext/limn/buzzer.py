# Limn - the Modulino buzzers: tones, and tunes of one voice per buzzer
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# A Modulino Buzzer takes 8 bytes, the frequency and the length in ms (uint32, LE), and a new
# write replaces the tone it is playing: one buzzer, one voice. A tune gives each voice its own
# buzzer and writes every note at its own time from the start, so a late note never pushes the
# ones after it. The bus is the Pi's /dev/i2c-<n> (i2c.Bus: one ioctl a note, nothing else on
# it) or LIT's Qwiic port (lit.LitBus: a USB round trip a note, in turn with the holders and
# the tag reader). With a `player` (LIT's tune()), the whole tune goes in one line and LIT times
# the notes: the host's timers stall while a G-code dwells past Klipper's 1 s buffer (2026-11-19:
# Family Mart, 8 s, came out as its last notes).
import logging
import re

BUZZER_ADDRESS = 0x1E           # a Modulino Buzzer's own address
LATE_MS = 20                    # a note this close to its end when written is dropped
_NOTE = re.compile(r'([A-G])([#SB]?)(-?\d)$')
_SEMITONES = dict(C=-9, D=-7, E=-5, F=-4, G=-2, A=0, B=2)     # from A, in one octave


def note_hz(name):
    '''A4 = 440 Hz. C#5, Cs5 (s: no # needed in G-code) or Db5; a number is Hz; R or 0: a rest.'''
    name = name.strip().upper()
    if name in ('R', '-'):
        return 0.
    m = _NOTE.match(name)
    if not m:
        return float(name)
    letter, sign, octave = m.groups()
    n = _SEMITONES[letter] + {'#': 1, 'S': 1, 'B': -1}.get(sign, 0) + 12 * (int(octave) - 4)
    return 440. * 2 ** (n / 12)


def parse_voice(text, octaves=0):
    '''"D5:535:65,Cs5:130" -> [(Hz, ms, gap ms)]: each note, how long it sounds, then the silence
    before the next one (0 if left out). octaves: moves the whole voice up (or down).'''
    notes = []
    for item in text.replace(' ', '').split(','):
        if not item:
            continue
        parts = item.split(':')
        if not 2 <= len(parts) <= 3:
            raise ValueError(f"note {item!r}: NAME:MS[:GAP]")
        hz = note_hz(parts[0]) * 2 ** octaves
        ms, gap = int(parts[1]), int(parts[2]) if len(parts) == 3 else 0
        if hz < 0 or ms < 0 or gap < 0:
            raise ValueError(f"note {item!r}: negative")
        notes.append((hz, ms, gap))
    return notes


def tone_bytes(freq, ms):
    return int(freq).to_bytes(4, 'little') + int(ms).to_bytes(4, 'little')


def move_bytes(new):
    '''A Modulino moves with 40 bytes: 'CF', then the new address doubled. It resets at once
    (the write may report an error even when it worked) and keeps the address over a power cycle.'''
    return b'CF' + bytes([new * 2]) + bytes(37)


class Buzzers:

    def __init__(self, reactor, bus, addresses=(BUZZER_ADDRESS,), ready=lambda: True, player=None):
        self.reactor = reactor
        self.bus = bus
        self.addresses = list(addresses)    # voice 1 first
        self.ready = ready                  # LIT: connected (or connects)
        self.player = player                # player(address, delay s, [(Hz, ms, at ms)]) or None

    def note(self, freq, ms, start, address=None):
        '''One tone at `start` (reactor time).'''
        address = self.addresses[0] if address is None else address
        if self.player:
            self._send(address, start, [(freq, ms, 0)])
        else:
            self.reactor.register_callback(lambda e: self.tone(freq, ms, address), start)

    def _send(self, address, start, notes):
        if not self.ready():
            return
        try:
            self.player(address, max(0., start - self.reactor.monotonic()), notes)
        except OSError as e:
            logging.info("[Buzzer] 0x%02x: %s", address, e)

    def tone(self, freq, ms, address=None):
        '''Never raises: beeps run inside the routines.'''
        address = self.addresses[0] if address is None else address
        if not self.ready():
            return
        try:
            self.bus.transfer(address, tone_bytes(freq, ms))
        except OSError as e:
            logging.info("[Buzzer] 0x%02x: %s", address, e)

    def play(self, voices, start):
        '''Each voice on its own buzzer from `start` (reactor time); a voice without a buzzer is
        left out. -> the tune's length in s.'''
        length = 0.
        for voice, address in zip(voices, self.addresses):
            at, plan = start, []
            for hz, ms, gap in voice:
                if hz > 0 and ms > 0:
                    plan.append((at, hz, ms))
                at += (ms + gap) / 1000.
            length = max(length, at - start)
            if plan and self.player:
                self._send(address, start, [(hz, ms, round((t - start) * 1000.)) for t, hz, ms in plan])
            elif plan:
                self._schedule(plan, address)
        return length

    def _schedule(self, plan, address):
        plan = list(reversed(plan))
        timer = None
        seen = dict(notes=len(plan), dropped=0, late=0., write=0.)

        def run(eventtime):
            at, hz, ms = plan.pop()
            late = max(0., self.reactor.monotonic() - at)
            left = round(ms - late * 1000.)
            seen['late'] = max(seen['late'], late)
            if left >= LATE_MS:
                t0 = self.reactor.monotonic()
                self.tone(hz, left, address)
                seen['write'] = max(seen['write'], self.reactor.monotonic() - t0)
            else:
                seen['dropped'] += 1
            if plan:
                return plan[-1][0]
            logging.info("[Buzzer] 0x%02x tune: %d notes, %d dropped, late %.0f ms, write %.0f ms (max)",
                         address, seen['notes'], seen['dropped'], seen['late'] * 1000, seen['write'] * 1000)
            self.reactor.unregister_timer(timer)
            return self.reactor.NEVER
        timer = self.reactor.register_timer(run, plan[-1][0])
