"""limn motor music, 2026-12-10: scores -> MOTOR_TUNE voices, checked with motor_tune.py's own planners.

    python notebooks/motor-music-20261210/tunes.py           # check every tune, print its voices
    python notebooks/motor-music-20261210/tunes.py --cfg     # the macro lines for klipper/buzzer.cfg

A score voice is text: `NOTE:BEATS[:LEGATO]` tokens (NOTE as BUZZ_TUNE's: Bb3, Cs4, R a rest), `@BPM` sets
the tempo from there, `|` is a bar line (ignored). LEGATO: the part of the beat that sounds (the voice's
default otherwise); the rest is the gap before the next note. Voices are timed from one clock (each note's
start and end rounded from the score's beats), so they stay together however long the tune.

Pieces: Grieg's In the Hall of the Mountain King (1875), Leontovych's Shchedryk (1916; only its four-note
motif, not Wilhousky's later "Carol of the Bells" arrangement), Pierpont's Jingle Bells (1857): all public
domain; the arrangements and the fanfare are ours.

Loud by design (the 12-08 ear tests): moved notes stay where a motor sings, ~F#2-A4 (15-70 mm/s; B4 and up,
80+ mm/s, wasn't heard); climaxes double the melody an octave down on the other motor (an octave, not a
unison: two motors on one pitch have an unknown phase between their ripples and may cancel); a shaken
voice at AMP 8 (Klipper drops the step pair at each quick turn, so AMP 4 swings 2 microsteps, AMP 8 six:
three times; a full step, 14, scared).
"""
import importlib.util
import pathlib
import sys

EXT = pathlib.Path(__file__).resolve().parents[2] / 'ext' / 'limn'


def _load(name):
    spec = importlib.util.spec_from_file_location(name, EXT / f'{name}.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


buzzer = _load('buzzer')
mt = _load('motor_tune')

# limn's numbers (printer.cfg, limn.cfg, ext defaults), the head at _MOTOR_SPOT's X57 Y88 Z8
SPOT = (57., 88.)
AREA = (5., 5., 110., 172.)
FULL_STEP = 32. / 200.          # A/B: rotation_distance 32, 200 full steps
STEP = FULL_STEP / 16.          # Klipper's microstep (0.01 mm)
ACCEL, V_MAX = 3000., 300.
Z_FULL_STEP, Z_REACH, Z_ACCEL, Z_V_MAX = 0.0025, 1.0, 100., 4.8
LINK, BACKLOG = 13000., 3000.
LOUD_V = (14., 71.)             # mm/s where a moved note was heard (F#2 .. A4, a little either side)


def render(text, bpm=120., legato=0.85):
    '''Score text -> BUZZ_TUNE notes "NAME:MS:GAP,..".'''
    out, t = [], 0.
    for tok in text.replace('|', ' ').split():
        if tok.startswith('@'):
            bpm = float(tok[1:])
            continue
        parts = tok.split(':')
        name, beats = parts[0], float(parts[1])
        leg = float(parts[2]) if len(parts) > 2 else legato
        dur = beats * 60000. / bpm
        start, end = round(t), round(t + dur)
        t += dur
        if name.upper() == 'R':
            if out and out[-1][0] != 'R':
                out[-1][2] += end - start
            elif out:
                out[-1][1] += end - start
            else:
                out.append(['R', end - start, 0])
            continue
        sound = max(1, round((end - start) * leg))
        out.append([name, sound, end - start - sound])
    return ','.join(f"{n}:{ms}" if n == 'R' or not gap else f"{n}:{ms}:{gap}" for n, ms, gap in out)


def length_ms(tune):
    return sum(ms + gap for _, ms, gap in buzzer.parse_voice(tune))


# ---------------------------------------------------------------------------------------------------
# In the Hall of the Mountain King (Grieg, Peer Gynt, 1875): the theme four times, faster and fuller each
# time, as Grieg's grows: B minor low (A alone, then the B-F# pizzicato pedal on B), F# minor with Z an
# octave up, then B minor an octave up with B doubling it below and Z on top, presto; four stamps.

def _king(root):
    '''The theme from `root` (a function: scale degree name -> note), 16 beats.'''
    B, Cs, D, E, Fs, F, C, A, B8 = (root(n) for n in ('B', 'Cs', 'D', 'E', 'Fs', 'F', 'C', 'A', 'B8'))
    return (f"{B}:.5 {Cs}:.5 {D}:.5 {E}:.5 {Fs}:.5 {D}:.5 {Fs}:1 | {F}:.5 {Cs}:.5 {F}:1 {E}:.5 {C}:.5 {E}:1 | "
            f"{B}:.5 {Cs}:.5 {D}:.5 {E}:.5 {Fs}:.5 {D}:.5 {Fs}:.5 {B8}:.5 | {A}:.5 {Fs}:.5 {D}:.5 {Fs}:.5 {A}:2")


def _in_b(octave):
    names = dict(B=('B', 0), Cs=('Cs', 1), D=('D', 1), E=('E', 1), Fs=('Fs', 1), F=('F', 1), C=('C', 1),
                 A=('A', 1), B8=('B', 1))
    return lambda n: f"{names[n][0]}{octave + names[n][1]}"


def _in_fs(octave):
    # the theme a fifth up: F# G# A B C# | C G# C, B G B | .. C#' F# | E C# A C# E
    names = dict(B=('Fs', 0), Cs=('Gs', 0), D=('A', 0), E=('B', 0), Fs=('Cs', 1), F=('C', 1), C=('G', 0),
                 A=('E', 1), B8=('Fs', 1))
    return lambda n: f"{names[n][0]}{octave + names[n][1]}"


def _accel(bars, start, end):
    '''@BPM marks for `bars` bars of 4 beats, rising evenly start -> end.'''
    return [f"@{start + (end - start) * i / max(1, bars - 1):.0f}" for i in range(bars)]


def _rests(marks):
    return ' | '.join(f"{m} R:4" for m in marks)


def _with_tempo(theme, marks):
    bars = theme.split('|')
    return ' | '.join(f"{m} {b.strip()}" for m, b in zip(marks, bars))


_PEDAL_B = "B2:1:.35 R:1 Fs2:1:.35 R:1"
_PEDAL_FS = "Fs2:1:.35 R:1 Cs3:1:.35 R:1"
_STAMPS_A = "@200 B3:1:.5 Fs3:1:.5 B3:1:.5 R:1 | B3:2:.9"
_STAMPS_B = "@200 B2:1:.5 Fs2:1:.5 B2:1:.5 R:1 | B2:2:.9"
_STAMPS_Z = "@200 B4:1:.5 Fs4:1:.5 B4:1:.5 R:1 | B4:2:.9"

_k1 = _with_tempo(_king(_in_b(2)), _accel(4, 100, 108))
_k2 = _with_tempo(_king(_in_b(2)), _accel(4, 112, 120))
_k3 = _with_tempo(_king(_in_fs(3)), _accel(4, 124, 136))
_k4 = _with_tempo(_king(_in_b(3)), _accel(4, 142, 160))
_k5 = _with_tempo(_king(_in_b(3)), _accel(4, 168, 196))

KING = dict(
    title="In the Hall of the Mountain King (Grieg, 1875)",
    legato=(0.7, 0.85, 0.7),
    v1=' | '.join([_k1, _k2, _k3, _k4, _k5, _STAMPS_A]),
    v2=' | '.join([_rests(_accel(4, 100, 108)), _with_tempo(' | '.join([_PEDAL_B] * 4), _accel(4, 112, 120)),
                   _with_tempo(' | '.join([_PEDAL_FS] * 4), _accel(4, 124, 136)),
                   _with_tempo(_king(_in_b(2)), _accel(4, 142, 160)),
                   _with_tempo(_king(_in_b(2)), _accel(4, 168, 196)), _STAMPS_B]),
    v3=' | '.join([_rests(_accel(4, 100, 108)), _rests(_accel(4, 112, 120)), _with_tempo(_king(_in_fs(4)), _accel(4, 124, 136)),
                   _with_tempo(_king(_in_b(4)), _accel(4, 142, 160)),
                   _with_tempo(_king(_in_b(4)), _accel(4, 168, 196)), _STAMPS_Z]),
)

# ---------------------------------------------------------------------------------------------------
# Shchedryk (Leontovych, 1916): only its motif Bb A Bb G (3/4) is his; the bass and Z's line are ours.
# The motif alone, then a falling bass G F Eb D on B, then Z's descant, then the loud bars: B doubles the
# motif an octave down and Z takes the bass; the motif alone at the end, softer (shorter).
_OST = "Bb3:1 A3:.5 Bb3:.5 G3:1"
_OST_LOW = "Bb2:1 A2:.5 Bb2:.5 G2:1"
_OST_SOFT = "Bb3:1:.45 A3:.5:.45 Bb3:.5:.45 G3:1:.45"
BELLS = dict(
    title="Shchedryk (Leontovych, 1916): the bells motif, our arrangement",
    legato=(0.8, 0.9, 0.9),
    v1="@168 " + ' | '.join([_OST] * 20 + [_OST_SOFT] * 3 + ["G3:3:.8"]),
    v2="@168 R:12 | " + ' | '.join(["G3:3 | F3:3 | Eb3:3 | D3:3"] * 3 + [_OST_LOW] * 4),
    v3="@168 R:24 | D5:3 | C5:3 | Bb4:2 C5:1 | A4:3 | G5:1.5 F5:.5 Eb5:1 | F5:1.5 Eb5:.5 D5:1 | "
       "Eb5:1.5 D5:.5 C5:1 | D5:3 | G4:3 | F4:3 | Eb4:3 | D4:3",
)

# ---------------------------------------------------------------------------------------------------
# Jingle Bells (Pierpont, 1857), the chorus twice: melody on A, an oom-pah bass on B, Z's off-beat
# jingle; the second time B doubles the melody an octave down and Z takes the bass. The piezo (BUZZ=)
# shakes the sleigh bells: on 2 and 4, then every beat.
_JB = ("E4:1 E4:1 E4:2 | E4:1 E4:1 E4:2 | E4:1 G4:1 C4:1.5 D4:.5 | E4:4 | F4:1 F4:1 F4:1.5 F4:.5 | "
       "F4:1 E4:1 E4:1 E4:.5 E4:.5 | E4:1 D4:1 D4:1 E4:1 | D4:2 G4:2 | E4:1 E4:1 E4:2 | E4:1 E4:1 E4:2 | "
       "E4:1 G4:1 C4:1.5 D4:.5 | E4:4 | F4:1 F4:1 F4:1 F4:1 | F4:1 E4:1 E4:1 E4:.5 E4:.5 | G4:1 G4:1 F4:1 D4:1")
_JB_LOW = _JB.replace('4:', '3:')
_CHORDS = "C C C C F C D G C C C C F C G".split()
_OOMPAH = dict(C=("C3", "G2"), F=("F2", "C3"), D=("D3", "A2"), G=("G2", "D3"))
_bass = ' | '.join(f"{_OOMPAH[c][0]}:1 {_OOMPAH[c][1]}:1 {_OOMPAH[c][0]}:1 {_OOMPAH[c][1]}:1" for c in _CHORDS)
_zbass = ' | '.join(f"{_OOMPAH[c][0].replace('3', '4').replace('2', '3')}:2 "
                    f"{_OOMPAH[c][1].replace('3', '4').replace('2', '3')}:2" for c in _CHORDS)
_jingle = ' | '.join(["R:1 G5:.5:.5 E5:.5:.5 R:1 G5:.5:.5 E5:.5:.5"] * 15)
_bells_24 = ' | '.join(["R:1 E7:.25:.7 C7:.25:.7 R:.5 R:1 E7:.25:.7 C7:.25:.7 R:.5"] * 15)
_bells_all = ' | '.join(["E7:.25:.7 C7:.25:.7 R:.5 " * 4] * 15)
JINGLE = dict(
    title="Jingle Bells (Pierpont, 1857), the chorus twice",
    legato=(0.75, 0.45, 0.6),
    v1=f"@200 {_JB} | C4:3 R:1 | {_JB} | C4:4:.9",
    v2=f"@200 {_bass} | C3:1 G2:1 C3:1 R:1 | {_JB_LOW} | C3:4:.9",
    v3=f"@200 {_jingle} | R:4 | {_zbass} | C4:4:.9",
    buzz=f"@200 {_bells_24} | R:4 | {_bells_all} | E7:.25:.7 C7:.25:.7 E7:.25:.7 C7:3.25:.3",
)

# ---------------------------------------------------------------------------------------------------
# limn's New Year fanfare (ours, 2026-12-10), E-flat major as limn's singing moves: a rising call, its
# answer, a C minor middle, and the call again louder (B doubles the melody an octave down, Z the bass);
# the piezo sparkles an Eb arpeggio on the last chord.
FANFARE = dict(
    title="limn's New Year fanfare (original, E-flat major)",
    legato=(0.8, 0.85, 0.9),
    v1="@126 Bb2:.5 Eb3:.5 G3:.5 Bb3:1.5 G3:.5 Bb3:.5 | Eb4:2 D4:1 C4:1 | Bb3:1.5 Ab3:.5 G3:1 Eb3:1 | F3:3 R:1 | "
       "Bb2:.5 Eb3:.5 G3:.5 Bb3:1.5 G3:.5 Bb3:.5 | Eb4:1 F4:1 G4:1.5 F4:.5 | Eb4:1 C4:1 D4:1 Bb3:1 | Eb4:3 R:1 | "
       "C4:1.5 D4:.5 Eb4:1 C4:1 | Ab3:1.5 Bb3:.5 C4:2 | Bb3:1.5 C4:.5 D4:1 Bb3:1 | G3:1.5 Ab3:.5 Bb3:2 | "
       "Eb4:.5 Eb4:.5 Eb4:.5 F4:.5 G4:2 | F4:.5 F4:.5 F4:.5 G4:.5 Ab4:2 | G4:1 Eb4:1 F4:.5 G4:.5 F4:.5 D4:.5 | "
       "Eb4:1 Bb3:.5:.6 Bb3:.5:.6 Eb4:2:.95",
    v2="@126 Eb3:2 Bb2:2 | C3:2 Bb2:1 Ab2:1 | Eb3:2 Bb2:2 | Bb2:3 R:1 | Eb3:2 Bb2:2 | Ab2:2 G2:2 | Ab2:2 Bb2:2 | "
       "Eb3:3 R:1 | C3:2 G2:2 | Ab2:4 | Bb2:4 | Eb3:2 Bb2:2 | "
       "Eb3:.5 Eb3:.5 Eb3:.5 F3:.5 G3:2 | F3:.5 F3:.5 F3:.5 G3:.5 Ab3:2 | G3:1 Eb3:1 F3:.5 G3:.5 F3:.5 D3:.5 | "
       "Eb3:1 Bb2:.5:.6 Bb2:.5:.6 Eb3:2:.95",
    v3="@126 R:16 | G4:4 | Ab4:2 G4:2 | Ab4:2 F4:2 | G4:3 R:1 | G5:4 | Ab5:4 | F5:4 | G5:2 Bb5:2 | "
       "Eb3:4 | Bb2:4 | Eb3:2 Bb2:2 | Eb3:1 Bb2:1 Eb3:2:.95",
    buzz="@126 R:62 | Eb6:.125:.95 G6:.125:.95 Bb6:.125:.95 Eb7:1.625:.5",
)

TUNES = dict(KING=KING, BELLS=BELLS, JINGLE=JINGLE, FANFARE=FANFARE)


# Family Mart (the user's notes, _FMART_MOTORS): already NAME:MS:GAP, the melody an octave down on A
FMART_V1 = ("D5:535:65,D5:535:65,B4:265:5,Cs5:130:5,D5:670:65,Cs5:210:60,Cs5:265:5,D5:174:5,Cs5:84:5,Gs5:174:5,"
            "Fs5:1164:65,D5:210:60,D5:265:5,Cs5:130:5,D5:400:65,D5:400:5,Cs5:400:5,B4:265:5,A4:1075:5")
FMART_V2 = ("D3:270:180,Fs3:270:180,A3:180:120,F3:257:171,A3:257:171,D4:170:114,E3:244:162,Gs3:244:162,"
            "B3:162:108,Cs4:255:170,Gs3:170:114,F3:170:114,Cs3:85:56,D3:257:171,Fs3:257:171,A3:170:114,"
            "E3:243:162,Gs3:243:162,R:270,A2:243:162,A2:150:255,A2:80:190")
FMART = dict(title="Family Mart (the user's notes), v1_motor", raw=True, v1=FMART_V1, v2=FMART_V2, v3=FMART_V2,
             buzz=FMART_V1)


def voices(tune):
    if tune.get('raw'):
        return [tune.get(k, '') for k in ('v1', 'v2', 'v3', 'buzz')]
    return [render(tune[k], legato=tune['legato'][i]) if tune.get(k) else ''
            for i, k in enumerate(('v1', 'v2', 'v3'))] + [render(tune['buzz'], legato=0.5) if tune.get('buzz') else '']


def at(segs, t):
    '''Where a plan has its motor at time t (mm from where it began).'''
    pos = 0.
    for g in segs:
        if t < g.t:
            break
        dt = t - g.t
        a = min(dt, g.accel_t)
        d = g.start_v * a + 0.5 * g.accel * a * a
        d += g.cruise_v * min(max(0., dt - g.accel_t), g.cruise_t)
        b = min(max(0., dt - g.accel_t - g.cruise_t), g.decel_t)
        d += g.cruise_v * b - (0.5 * g.accel * b * b if g.accel else 0.)
        pos = g.start + g.dirn * d
    return pos


def check(name, tune, shaken=(), amp=8, octs=(0, 0, 0), quiet=False):
    '''Plan every motor as MOTOR_TUNE would (move: the room from the spot, shared between A and B as the
    ext does; speeds; shake: the link), then follow the head every ms -> problems.'''
    vs = voices(tune)
    problems, lines = [], []
    reach = mt.reach_in(SPOT, AREA)
    lengths, shakes, plans, moved = [], [], {}, {}
    for i, (text, motor) in enumerate(zip(vs[:3], ('A', 'B', 'Z'))):
        if not text:
            continue
        notes = buzzer.parse_voice(text, octs[i])
        lengths.append(sum(ms + gap for _, ms, gap in notes) / 1000.)
        hz = [h for h, ms, _ in notes if h > 0 and ms > 0]
        if i in shaken:
            plans[motor] = mt.shake_plan(notes, amp * (STEP if motor != 'Z' else Z_FULL_STEP / 16.), 'tri')
            shakes.append((notes, mt.turn_bytes('tri', amp)))
            lines.append(f"  {motor} shake AMP {amp}: {min(hz):.0f}-{max(hz):.0f} Hz, {len(notes)} notes")
            continue
        fs, acc, vmax, rch = (Z_FULL_STEP, Z_ACCEL, Z_V_MAX, Z_REACH) if motor == 'Z' else (FULL_STEP, ACCEL, V_MAX, reach)
        plan = (lambda r, n=notes, fs=fs, acc=acc, vmax=vmax, z=motor == 'Z':
                mt.move_plan(n, fs, r, acc, return_v=1. if z else mt.RETURN_V, v_max=vmax))
        try:
            plans[motor] = plan(rch)
        except ValueError as e:
            problems.append(f"{motor}: {e}")
            continue
        if motor != 'Z':
            moved[motor] = plan
        lines.append(f"  {motor} move: {min(hz):.0f}-{max(hz):.0f} Hz, {min(hz) * fs:.2f}-{max(hz) * fs:.2f} mm/s, "
                     f"{len(notes)} notes")
        if motor != 'Z':
            out = sorted({n for n in text.split(',') if n.split(':')[0] != 'R'
                          and not LOUD_V[0] <= buzzer.note_hz(n.split(':')[0]) * 2 ** octs[i] * fs <= LOUD_V[1]})
            if out:
                lines.append(f"    outside the heard band {LOUD_V} mm/s: {sorted({o.split(':')[0] for o in out})}")
    if moved:
        turns = {m: len(plans[m][0]) for m in moved}
        wide = max(moved, key=lambda m: mt.excursion(plans[m][0]))
        other = max([mt.excursion(plans[m][0]) for m in plans if m not in (wide, 'Z')], default=0.)
        plans[wide] = moved[wide](2 * reach - other)
        if len(plans[wide][0]) < turns[wide]:
            lines.append(f"  {wide}: {turns[wide] - len(plans[wide][0])} mid-note turn(s) gone with the shared room")
    a, b = plans.get('A', ([], 0.)), plans.get('B', ([], 0.))
    worst = [0., 0.]
    for k in range(int(max(a[1], b[1]) * 1000) + 1):
        pa, pb = at(a[0], k / 1000.), at(b[0], k / 1000.)
        x, y = SPOT[0] + (pa + pb) / 2, SPOT[1] + (pa - pb) / 2
        worst = [max(worst[0], abs(x - SPOT[0])), max(worst[1], abs(y - SPOT[1]))]
        if not (AREA[0] - 1e-6 <= x <= AREA[2] + 1e-6 and AREA[1] - 1e-6 <= y <= AREA[3] + 1e-6):
            problems.append(f"head out of motor_tune_area at {k} ms: X{x:.1f} Y{y:.1f}")
            break
    lines.append(f"  head: within X+-{worst[0]:.1f} Y+-{worst[1]:.1f} mm of X{SPOT[0]:g} Y{SPOT[1]:g}"
                 + (f", Z +-{mt.excursion(plans['Z'][0]):.2f}" if 'Z' in plans else ''))
    if vs[3]:
        lines.append(f"  piezo: {len(buzzer.parse_voice(vs[3]))} notes, {length_ms(vs[3]) / 1000:.1f} s")
        lengths.append(length_ms(vs[3]) / 1000.)
    if shakes:
        load, backlog = mt.link_load(shakes), mt.link_backlog(shakes, LINK)
        lines.append(f"  link: {load / 1000:.1f} KB/s at its busiest, backlog {backlog / 1000:.2f} KB (max {BACKLOG / 1000:g})")
        if backlog > BACKLOG:
            problems.append(f"link backlog {backlog:.0f} B over {BACKLOG:g}")
    if max(lengths) - min(lengths) > 0.05:
        lines.append(f"  voice lengths differ: {[round(x, 2) for x in lengths]}")
    if not quiet:
        print(f"{name}: {tune['title']}, {max(lengths):.1f} s" + (f" (shaken {[('A', 'B', 'Z')[i] for i in shaken]})" if shaken else ''))
        print('\n'.join(lines))
        for p in problems:
            print("  PROBLEM:", p)
    return problems


def cfg():
    for name, tune in TUNES.items():
        vs = voices(tune)
        print(f"# {name}")
        for k, v in zip(('v1', 'v2', 'v3', 'buzz'), vs):
            if v:
                print(f'variable_{k}: "{v}"')


if __name__ == '__main__':
    if '--cfg' in sys.argv:
        cfg()
        sys.exit()
    bad = 0
    for name, tune in TUNES.items():
        bad += len(check(name, tune))
    # the in-place variants (SHAKE=1): the top voice shaken at AMP 8, an octave up where it would buzz
    print()
    bad += len(check('KING shaken', KING, shaken=(0,), octs=(0, 0, 0)))
    bad += len(check('BELLS shaken', BELLS, shaken=(0,), octs=(1, 0, 0)))
    print()
    bad += len(check('FMART dance', FMART, octs=(-1, 0, 0)))
    bad += len(check('FMART in place', FMART, shaken=(0,), amp=8, octs=(-1, 0, 0)))
    bad += len(check('FMART in place STILL=1', dict(FMART, v2=''), shaken=(0,), amp=8, octs=(-1, 0, 0)))
    sys.exit(1 if bad else 0)
