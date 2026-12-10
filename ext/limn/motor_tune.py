# Limn - motor music: the X/Y motors play tunes (MOTOR_TUNE)
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# limn is CoreXY: motor A (stepper_x) runs X+Y, motor B (stepper_y) X-Y, 0.01 mm a microstep, 16 to
# a full step (0.16 mm), on the Melzi's A4982 drivers; Z (V3) is a 0.5 mm lead, 0.0025 mm a full step
# ("quite a cute sound", the user). A motor sounds what it does f times a second: one voice each.
# Two ways, tried by ear on 2026-12-08:
#   shake  each motor shakes in place, AMP microsteps out and back f times a second (the Bambu A1
#          mini's way). The head stays put. AMP is the volume: 16 (a full step) is very loud, 4 is
#          fine. WAVE=tri runs out and back at one speed with instant turns: a buzz. WAVE=sine speeds
#          up half way and brakes the rest, easing into each turn: near a sine (3rd harmonic 1/27).
#   move   each note runs its motor so the full steps come f times a second (0.16 f mm/s): the
#          motor's own full-step ripple sings. Slow runs are loud (a bass at 18-47 mm/s was heard),
#          fast ones go quiet (a melody at 80-133 mm/s wasn't). Each note heads back toward where
#          the tune began, and the head ends there.
# The steps go on a trapq of each motor's own, as FORCE_MOVE does: no input shaper (it smeared a
# 220 Hz shake into a flood of tiny steps and the Melzi shut down, Timer too close), no move checks
# (the head stays within REACH of where it was, checked first), and every motor ends where it began.
# Limits of the Melzi: its 250 kbaud link (~25 KB/s) carries every turn of a shake as a queue_step
# and a direction change, ~15 B for a tri (A3-G#4), so a shake costs about 2 f x 15 B/s: link_load()
# checks a tune first. A sine's steps come unevenly (more queue_steps): 15 B at A3 AMP 4 but more by
# G#4 (fmart's melody an octave down as a sine flooded the link, 12.5 KB/s by 15 B a turn: Timer too
# close, 2026-12-08, as a tri it played): counted 27 B a turn. And Klipper drops a step and the
# reversed step after it when they come under 750 us apart (stepcompress.c SDS_FILTER_TIME): a quick
# small shake loses a microstep at each turn.
# By ear (2026-12-08, the user): an A3 shake buzzes (tri) or nearly sings (sine, AMP 8-16); an A4 tri
# at AMP 4 is the most a tone. A full step is loud enough to scare. A shake at ~A4 and above is a tone,
# below it a buzz: a low voice is better moved (its full steps sing) than shaken.
from collections import namedtuple
import math

MODES = ('shake', 'move')
WAVES = ('sine', 'tri')
TURN_BYTES = {'tri': 15, 'sine': 27}  # sent each half period of a shake (tri measured A3-G#4; sine: its worst seen)
RETURN_V = 20.                          # mm/s, a move tune's way back to where it began
MAX_PIECES = 64

# One trapq_append: from t (s, after the tune's start), a motor at `start` mm runs in `dirn` (+1/-1):
# accel_t speeding up by `accel` from start_v to cruise_v, cruise_t at it, decel_t braking.
Segment = namedtuple('Segment', 't accel_t cruise_t decel_t start dirn start_v cruise_v accel')


def seg_end(seg):
    return seg.t + seg.accel_t + seg.cruise_t + seg.decel_t


def seg_dist(seg):
    up = (seg.start_v + seg.cruise_v) / 2. * seg.accel_t
    down = seg.cruise_v / 2. * seg.decel_t if seg.accel else seg.cruise_v * seg.decel_t
    return seg.dirn * (up + seg.cruise_v * seg.cruise_t + down)


def shake_plan(notes, amp, wave='sine'):
    '''notes [(Hz, ms, gap ms)] -> ([Segment], length s): each note shakes `amp` mm out and back, a
    whole number of periods (it ends where it began) within its ms + gap. A note too short for one
    period is left out.'''
    if wave not in WAVES:
        raise ValueError(f"WAVE: one of {', '.join(WAVES)}")
    segs, t = [], 0.
    for hz, ms, gap in notes:
        slot = (ms + gap) / 1000.
        if hz > 0 and ms > 0 and amp > 0:
            half = 0.5 / hz
            n = 2 * max(1, round(ms / 1000. * hz))
            while n and n * half > slot + 1e-9:
                n -= 2
            for i in range(n):
                dirn = 1. if i % 2 == 0 else -1.
                start = 0. if dirn > 0 else amp
                t0 = t + i * half
                if wave == 'tri':
                    v = amp / half
                    segs.append(Segment(t0, 0., half, 0., start, dirn, v, v, 0.))
                else:
                    accel = 4. * amp / half ** 2
                    segs.append(Segment(t0, half / 2., 0., half / 2., start, dirn, 0., accel * half / 2., accel))
        t += slot
    return segs, t


def _trapezoid(v, dur, accel):
    '''A run of `dur` s toward speed v -> (peak, accel_t, cruise_t).'''
    if dur >= 2. * v / accel:
        return v, v / accel, dur - 2. * v / accel
    return accel * dur / 2., dur / 2., 0.


def _run(t, start, dirn, dist, v, accel):
    '''`dist` mm at up to v, from rest to rest -> Segment.'''
    peak = min(v, math.sqrt(dist * accel))
    accel_t = peak / accel
    cruise_t = (dist - peak * accel_t) / peak
    return Segment(t, accel_t, max(0., cruise_t), accel_t, start, dirn, 0., peak, accel)


def move_plan(notes, full_step, reach, accel, return_v=RETURN_V, v_max=None):
    '''notes [(Hz, ms, gap ms)] -> ([Segment], length s): each note runs at Hz full steps a second
    (`full_step` mm each) for its ms, from rest to rest, toward and past where the tune began; a
    note that can't stay within +-reach mm turns back in equal pieces. Then back to 0 at return_v.
    The steps skip the kinematics' limits: a note over v_max mm/s is refused (ValueError).'''
    segs, t, pos = [], 0., 0.
    for hz, ms, gap in notes:
        slot, sound = (ms + gap) / 1000., ms / 1000.
        if hz > 0 and sound > 0:
            v = hz * full_step
            if v_max and v > v_max:
                raise ValueError(f"a {hz:.0f} Hz note runs {v:.1f} mm/s, over this motor's {v_max:g}: lower it (OCTn=-1)")
            for k in range(1, MAX_PIECES + 1):
                peak, accel_t, cruise_t = _trapezoid(v, sound / k, accel)
                d = peak * (accel_t + cruise_t)
                runs, p, dirn = [], pos, -1. if pos > 0 else 1.
                for _ in range(k):
                    if abs(p + dirn * d) > reach:
                        dirn = -dirn
                    if abs(p + dirn * d) > reach:
                        break
                    runs.append((p, dirn))
                    p += dirn * d
                    dirn = -dirn
                if len(runs) == k:
                    break
            else:
                raise ValueError(f"a {hz:.0f} Hz note of {ms} ms needs more than +-{reach:.0f} mm")
            for j, (p0, dirn) in enumerate(runs):
                segs.append(Segment(t + j * sound / k, accel_t, cruise_t, accel_t, p0, dirn, 0., peak, accel))
            pos = p
        t += slot
    if abs(pos) > 1e-9:
        segs.append(_run(t, pos, -1. if pos > 0 else 1., abs(pos), min(return_v, v_max or return_v), accel))
        t = seg_end(segs[-1])
    return segs, t


def excursion(segs):
    '''The furthest a plan takes its motor from where it began (mm).'''
    return max((max(abs(g.start), abs(g.start + seg_dist(g))) for g in segs), default=0.)


def turn_bytes(wave, amp_steps):
    '''What a shake's turn costs on the link, by its wave (the amplitude: not, as far as measured).'''
    return TURN_BYTES[wave]


def link_load(voices):
    '''Bytes a second the shaken voices send the MCU at their busiest (a moved note is a few
    queue_steps: left out). voices: [([(Hz, ms, gap ms)], bytes a turn), ..].'''
    events = []
    for notes, per_turn in voices:
        t = 0.
        for hz, ms, gap in notes:
            if hz > 0 and ms > 0:
                rate = 2. * hz * per_turn
                events += [(t, rate), (t + ms / 1000., -rate)]
            t += (ms + gap) / 1000.
    load = peak = 0.
    for _, rate in sorted(events, key=lambda e: (e[0], e[1])):
        load += rate
        peak = max(peak, load)
    return peak


def reach_in(pos, area):
    '''How far each motor may run from the head's (x, y) with the head inside area (x0, y0, x1, y1):
    A = X+Y and B = X-Y both within +-R keep the head in the diamond |dx| + |dy| <= R.'''
    x, y = pos[0], pos[1]
    x0, y0, x1, y1 = area
    return min(x - x0, x1 - x, y - y0, y1 - y)


class MotorPlayer:
    '''Plays plans: each stepper on a trapq and cartesian kinematics of its own, then back to the
    toolhead's. Every motor must end on the microstep it started on, or XY is left unhomed.'''

    def __init__(self, printer):
        self.printer = printer
        self._pairs = None

    def _setup(self):
        import chelper
        ffi_main, ffi_lib = chelper.get_ffi()
        mq = self.printer.lookup_object('motion_queuing')
        self._append = mq.lookup_trapq_append()
        self._pairs = [(mq.allocate_trapq(), ffi_main.gc(ffi_lib.cartesian_stepper_alloc(b'x'), ffi_lib.free))
                       for _ in range(3)]

    def stepper(self, name):
        toolhead = self.printer.lookup_object('toolhead')
        for s in toolhead.get_kinematics().get_steppers():
            if s.get_name() == name:
                return s
        raise ValueError(f"no stepper {name}")

    def play(self, plans, enable=False, at_start=None, length=0.):
        '''plans [(stepper, [Segment], length)] -> the steps each motor ended off (all 0 when fine).
        enable: motors that were off are turned on for it, and off again after. at_start(print time):
        told when the tune starts (the piezo's voice starts with it); length: the tune lasts at least.'''
        if self._pairs is None:
            self._setup()
        mq = self.printer.lookup_object('motion_queuing')
        toolhead = self.printer.lookup_object('toolhead')
        stepper_enable = self.printer.lookup_object('stepper_enable')
        names = [s.get_name() for s, _, _ in plans]
        turned_on = [n for n in names if enable and stepper_enable.set_motors_enable([n], True)]
        toolhead.flush_step_generation()
        swapped = []
        try:
            for (s, _, _), (trapq, sk) in zip(plans, self._pairs):
                before = s.get_mcu_position()
                prev_sk = s.set_stepper_kinematics(sk)
                prev_tq = s.set_trapq(trapq)
                s.set_position((0., 0., 0.))
                swapped.append((s, prev_sk, prev_tq, trapq, before))
            start = toolhead.get_last_move_time()
            if at_start:
                at_start(start)
            end = start + length
            for (s, segs, length), (_, _, _, trapq, _) in zip(plans, swapped):
                for g in segs:
                    self._append(trapq, start + g.t, g.accel_t, g.cruise_t, g.decel_t, g.start, 0., 0.,
                                 g.dirn, 0., 0., g.start_v, g.cruise_v, g.accel)
                end = max(end, start + length)
            mq.note_mcu_movequeue_activity(end)
            toolhead.dwell(end - start)
            toolhead.flush_step_generation()
        finally:
            off = []
            for s, prev_sk, prev_tq, trapq, before in swapped:
                after = s.get_mcu_position()
                s.set_trapq(prev_tq)
                s.set_stepper_kinematics(prev_sk)
                mq.wipe_trapq(trapq)
                off.append(after - before)
            if turned_on:
                stepper_enable.set_motors_enable(turned_on, False)
        return off


def link_backlog(voices, drain):
    '''The most bytes waiting for the MCU link while the shaken voices play: they send 2 f x bytes a
    turn each second, the link carries `drain` a second. A short high chirp only queues a little
    (150 ms at 26 KB/s over 13: ~2 KB, a 0.15 s lag the step queue's lead absorbs); a long one floods
    it. voices: [([(Hz, ms, gap ms)], bytes a turn), ..].'''
    events = []
    for notes, per_turn in voices:
        t = 0.
        for hz, ms, gap in notes:
            if hz > 0 and ms > 0:
                rate = 2. * hz * per_turn
                events += [(t, rate), (t + ms / 1000., -rate)]
            t += (ms + gap) / 1000.
    backlog = worst = rate = last = 0.
    for t, change in sorted(events, key=lambda e: (e[0], e[1])):
        backlog = max(0., backlog + (rate - drain) * (t - last))
        worst = max(worst, backlog)
        rate, last = rate + change, t
    return worst


def parse_notes(text):
    '''"Eb4:1,G4:2" -> [(Hz, beats)] (SING_MOVE's motif: names as BUZZ_TUNE's, beats a note).'''
    from .buzzer import note_hz
    out = []
    for item in text.replace(' ', '').split(','):
        if not item:
            continue
        name, _, beats = item.partition(':')
        hz, beats = note_hz(name), float(beats or 1)
        if hz <= 0 or beats <= 0:
            raise ValueError(f"note {item!r}: NAME[:BEATS], a pitch and beats over 0")
        out.append((hz, beats))
    return out


def sing_points(start, end, feed, notes, beat, full_step, z_full_step, z_max_v, fill=0.8):
    '''A travel move start -> end ((x, y, z) mm) that sings `notes` [(Hz, beats)] into its end ->
    [((x, y, z), mm/s)]: the leg at `feed` mm/s, then the motif, each note at the speed that runs the
    busier motor at Hz full steps a second (an XY leg: both CoreXY motors, the faster one, `full_step`
    mm each; a Z leg: `z_full_step`). A leg the motif fills (`fill` of it or more) is all motif, its
    beat stretched or squeezed to fit. XY and Z together, no length, or a Z note over z_max_v: the
    move as it was, one point at feed.'''
    d_xy = math.hypot(end[0] - start[0], end[1] - start[1])
    d_z = abs(end[2] - start[2])
    plain = [(tuple(end), feed)]
    if (d_xy > 1e-6) == (d_z > 1e-6):
        return plain
    if d_xy > 1e-6:
        ux, uy = (end[0] - start[0]) / d_xy, (end[1] - start[1]) / d_xy
        busiest = max(abs(ux + uy), abs(ux - uy))
        speeds = [hz * full_step / busiest for hz, _ in notes]
        d = d_xy
    else:
        speeds = [hz * z_full_step for hz, _ in notes]
        if max(speeds) > z_max_v:
            return plain
        d = d_z
    lengths = [v * b * beat for v, (_, b) in zip(speeds, notes)]
    motif = sum(lengths)
    if motif >= fill * d:
        lengths = [x * d / motif for x in lengths]
        lead = 0.
    else:
        lead = d - motif
    points, done = [], 0.
    for dist, v in ([(lead, feed)] if lead > 1e-6 else []) + list(zip(lengths, speeds)):
        done += dist
        f = min(1., done / d)
        points.append((tuple(s + (e - s) * f for s, e in zip(start, end)), v))
    points[-1] = (tuple(end), points[-1][1])
    return points
