# limn sim: the evidence. What the head's cell (LIT) felt in real docks and undocks, kept as small fixtures
# the sim is checked against: force against X in the dock, where contact starts, the lip a carried tool rides,
# the wall of a seated tool, the key's clamp at the lock, the pull-out, and the tool's weight joining or
# leaving the head.
#
# Sources, each read into the same records:
#   LIT_LOG   logs/limn-cell/<name>.jsonl: a header, then [t, g, flags, x, y, z, v] at 100/s, the position
#             from Klipper's trapq (where the head really was); RAW=1 logs add a sample number (600/s).
#   polls     the 2026-12-06 dock session's Moonraker polls (~4/s): [unix t, [x, y, z], g, K unlocks]; the
#             position is toolhead.position, the end of the queued move, so it leads the head in long moves.
#   dockrec   2026-11-06 DOCK recordings: a header with the command, then [t, g, flags], no position.
#   profiles  stepwise X profiles (xprof.py, dockscan.py, 2026-11-07/08): rows [x, g, holder switch].
#
# Sign: + = the head's nose pushed up (dock-cal README). A carried tool's weight reads about -30 g.
#
#   python evidence.py <log...>                 the summary of each run
#   python evidence.py <log...> --json DIR      one compact fixture per run in DIR
#   python evidence.py klippy <klippy.log...> --out DIR     the dock timeline of each log, with times
import json
import re
import sys
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path

import numpy as np

DOCK_X = 160.0          # past this X the head is in the dock (holders' lock X ~173-176, X125 = the approach)
X_MAX = 180.0           # the axis' end: trapq positions past it are a homing move's virtual ones (X270)
BIN = 0.05              # mm: force against X is binned this fine
CONTACT_G = 8.0         # g off the in-dock baseline (3 samples in a row) = first contact
WALL_G = -25.0          # g: pushing into a seated tool (12-06: -34 g at the wall 174.2 on holder 41)
BASELINE_S = 1.0        # s of samples before/after a visit for the cell's resting value
SETTLE_S = 0.3          # s after a visit before the resting value counts (the head still rings)
DEEP = 0.03             # mm: the first sample this close to a visit's deepest X ends its in pass
STILL = 0.005           # mm: the head moving less than this is standing still
STOP_S = 0.25           # s: a stand-still this long inside the dock is a stop (K, holder checks, dwells)
TARING, RAIL = 0x20, 0x40     # LIT's flags (ext/limn/lit.py): a tare running, the ADC railed


@dataclass
class Run:
    '''One recording: the cell's grams over time and where the head was (nan where not known).'''
    name: str
    source: str
    kind: str                   # lit_log | poll | dockrec
    position: str               # trapq (real) | commanded (queued end) | none
    started: float              # unix time of the first sample (nan if not known)
    t: np.ndarray
    g: np.ndarray
    x: np.ndarray
    y: np.ndarray
    z: np.ndarray
    tares: list = field(default_factory=list)       # times LIT was taring (its grams jump there)
    note: str = ''


@dataclass
class Pass:
    '''The head going in (or out) along X inside the dock, force relative to the in-dock baseline.'''
    x0: float
    x1: float
    peak_pos: tuple             # (g, x) the most positive
    peak_neg: tuple             # (g, x) the most negative
    profile: list               # [[x, g], ...] binned by BIN


@dataclass
class Stop:
    '''The head standing still inside the dock (a K move, a holder check, a dwell), force relative to rest.'''
    x: float
    t: float                    # s from the run's start
    seconds: float
    g_start: float
    g_end: float
    g_min: float
    g_max: float


@dataclass
class Visit:
    '''One stay of the head past DOCK_X: in, its stops, out. Forces are relative to the resting cell
    before the visit (the carried tool's weight included), so they are what the dock adds.'''
    t0: float
    t1: float
    y: float
    z: float
    x_deepest: float
    base_before: float          # resting grams before the visit (outside the dock)
    base_after: float           # resting grams after it, before any tare
    base_in: float              # grams just inside the dock (relative), before anything touches
    carried: float              # base_after - base_before: the tool joining (-) or leaving (+) the head
    contact_x: float            # first X where the force leaves base_in by CONTACT_G
    wall_x: float               # first X where it reaches WALL_G (a seated tool met), nan if never
    stops: list                 # [Stop], in order
    passes: dict                # 'in' / 'out' -> Pass


# -- loading -------------------------------------------------------------------------------------------------

def load(path):
    '''Any of the formats above, by its first line. -> a list of Run (or of profile dicts for profiles).'''
    path = Path(path)
    text = path.read_text(errors='replace')
    first = text.lstrip()[:1]
    if path.suffix == '.txt':
        return [profile_from_text(path, text)]
    if first == '[':
        return [run_from_polls(path, json.loads(text))]
    head = json.loads(text.splitlines()[0])
    if 'row' in head:
        return [run_from_lit_log(path, text)]
    if 'cmd' in head:
        return [run_from_dockrec(path, text)]
    if 'rows' in head:
        return [profile_from_rows(path, json.loads(line)) for line in text.splitlines() if line.strip()]
    raise ValueError(f'{path}: unknown format')


def run_from_lit_log(path, text):
    '''LIT_LOG: rows taring or railed are dropped (their times kept as tares); positions may be null.'''
    lines = text.splitlines()
    head = json.loads(lines[0])
    rows = [json.loads(line) for line in lines[1:] if line.strip().startswith('[')]
    rows = [r for r in rows if r[1] is not None]
    flags = np.array([r[2] for r in rows], dtype=int)
    good = (flags & (TARING | RAIL)) == 0
    t = np.array([r[0] for r in rows], dtype=float)
    tares = sorted(set(np.round(t[(flags & TARING) != 0], 1).tolist()))
    pos = np.array([[np.nan if v is None else v for v in r[3:6]] for r in rows], dtype=float)
    offset = head['started'] - head['monotonic']        # monotonic -> unix
    return Run(path.stem, str(path), 'lit_log', 'trapq', t[0] + offset if len(t) else np.nan,
               t[good] - t[0], np.array([r[1] for r in rows])[good], *pos[good].T,
               tares=[round(x - t[0], 1) for x in tares], note='raw' if head.get('raw') else '')


def run_from_polls(path, rows):
    '''The 12-06 Moonraker polls. Samples with no grams (the cell between two reads) are dropped.'''
    rows = [r for r in rows if r[2] is not None]
    t = np.array([r[0] for r in rows], dtype=float)
    pos = np.array([r[1][:3] for r in rows], dtype=float)
    return Run(path.stem, str(path), 'poll', 'commanded', t[0], t - t[0],
               np.array([r[2] for r in rows], dtype=float), *pos.T)


def run_from_dockrec(path, text):
    '''dockrec.py: times from the command's start, no position.'''
    lines = text.splitlines()
    head = json.loads(lines[0])
    rows = [json.loads(line) for line in lines[1:] if line.strip()]
    t = np.array([r[0] for r in rows], dtype=float)
    nan = np.full(len(t), np.nan)
    return Run(path.stem, str(path), 'dockrec', 'none', head['t0'] + t[0], t - t[0],
               np.array([r[1] for r in rows], dtype=float), nan, nan.copy(), nan.copy(),
               note=head['cmd'] + (f" (error: {head['err'][:80]})" if head.get('err') else ''))


def profile_from_rows(path, d):
    '''A stepwise X profile from dockscan.py / xprof.py json: force at each X step, holder switch.'''
    rows = d['rows']
    return {'name': path.stem, 'source': str(path), 'kind': 'profile', 'holder': d.get('h'),
            'y': d.get('y'), 'z': d.get('z'), 'base': d.get('base', 0.0),
            'x': [r[0] for r in rows], 'g': [r[1] for r in rows], 'switch': [r[2] for r in rows]}


def profile_from_text(path, text):
    '''xprof.py's printed lines: "y 56.50 z 8.50 x 164.50 +0.1 g H" (H: the holder switch reads the tool).'''
    xs, gs, sw, y, z = [], [], [], None, None
    pattern = re.compile(r'y\s+([\d.]+)\s+z\s+([\d.]+)\s+x\s+([\d.]+)\s+([+-][\d.]+) g\s*(H?)')
    for m in pattern.finditer(text):
        y, z = float(m[1]), float(m[2])
        xs.append(float(m[3]))
        gs.append(float(m[4]))
        sw.append(m[5] == 'H')
    holder = re.match(r'h?(\d\d)', path.stem)
    return {'name': path.stem, 'source': str(path), 'kind': 'profile',
            'holder': int(holder[1]) if holder else None, 'y': y, 'z': z, 'base': 0.0,
            'x': xs, 'g': gs, 'switch': sw}


# -- a run's visits to the dock ------------------------------------------------------------------------------

def visits(run):
    '''Index ranges [i0, i1) where the head is past DOCK_X.'''
    inside = np.nan_to_num(run.x, nan=0.0) > DOCK_X
    edges = np.flatnonzero(np.diff(inside.astype(int)))
    starts = list(edges[~inside[edges]] + 1)
    ends = list(edges[inside[edges]] + 1)
    if inside[0]:
        starts.insert(0, 0)
    if inside[-1]:
        ends.append(len(inside))
    return list(zip(starts, ends))


def resting(run, t0, t1):
    '''Median grams between two times, stopping at the first tare in that window (its grams jump).'''
    for tare in run.tares:
        if t0 <= tare < t1:
            t1 = tare
    window = (run.t >= t0) & (run.t < t1)
    return float(np.median(run.g[window])) if window.any() else float('nan')


def binned(x, g):
    '''Mean force per BIN of X, as [[x, g], ...].'''
    if not len(x):
        return []
    keys = np.round(x / BIN).astype(int)
    out = []
    for k in np.unique(keys):
        out.append([round(float(k * BIN), 2), round(float(g[keys == k].mean()), 1)])
    return out


def first_run(mask, n=3):
    '''The first index where mask holds n samples in a row, else None.'''
    count = 0
    for i, m in enumerate(mask):
        count = count + 1 if m else 0
        if count == n:
            return i - n + 1
    return None


def a_pass(x, rel):
    if not len(x):
        return None
    i, j = int(np.argmax(rel)), int(np.argmin(rel))
    return Pass(round(float(x[0]), 2), round(float(x[-1]), 2),
                (round(float(rel[i]), 1), round(float(x[i]), 2)),
                (round(float(rel[j]), 1), round(float(x[j]), 2)), binned(x, rel))


def stops(t, x, rel):
    '''Stretches where X stays within STILL mm for at least STOP_S.'''
    found, i = [], 0
    while i < len(x):
        j = i
        while j + 1 < len(x) and abs(x[j + 1] - x[i]) < STILL:
            j += 1
        if t[j] - t[i] >= STOP_S:
            part = rel[i:j + 1]
            found.append(Stop(round(float(x[i]), 2), round(float(t[i]), 2), round(float(t[j] - t[i]), 2),
                              round(float(part[:3].mean()), 1), round(float(part[-3:].mean()), 1),
                              round(float(part.min()), 1), round(float(part.max()), 1)))
        i = j + 1
    return found


def summarise_visit(run, i0, i1):
    t, g, x = run.t[i0:i1], run.g[i0:i1], run.x[i0:i1]
    deepest = float(np.nanmax(x))
    k = int(np.flatnonzero(x >= deepest - DEEP)[0])
    before = resting(run, t[0] - BASELINE_S, t[0])
    after = resting(run, t[-1] + SETTLE_S, t[-1] + SETTLE_S + BASELINE_S)
    reference = before if np.isfinite(before) else float(g[0])
    rel = g - reference
    near = x[:k] < DOCK_X + 1.5
    base_in = float(np.median(rel[:k][near])) if near.any() else 0.0
    contact = first_run(np.abs(rel[:k] - base_in) > CONTACT_G)
    wall = first_run(rel <= WALL_G)
    passes = {'in': a_pass(x[:k], rel[:k]), 'out': a_pass(x[k:], rel[k:])}
    return Visit(
        t0=round(float(t[0]), 2), t1=round(float(t[-1]), 2),
        y=round(float(np.nanmedian(run.y[i0:i1])), 2), z=round(float(np.nanmedian(run.z[i0:i1])), 2),
        x_deepest=round(deepest, 2), base_before=round(before, 1), base_after=round(after, 1),
        base_in=round(base_in, 1), carried=round(after - before, 1),
        contact_x=round(float(x[contact]), 2) if contact is not None else float('nan'),
        wall_x=round(float(x[wall]), 2) if wall is not None else float('nan'),
        stops=[asdict(stop) for stop in stops(t, x, rel)],
        passes={name: asdict(p) for name, p in passes.items() if p is not None})


def summarise_run(run):
    found = [summarise_visit(run, i0, i1) for i0, i1 in visits(run) if np.nanmax(run.x[i0:i1]) <= X_MAX]
    return {'name': run.name, 'source': run.source, 'kind': run.kind, 'position': run.position,
            'started': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(run.started))
            if np.isfinite(run.started) else None,
            'seconds': round(float(run.t[-1]), 1) if len(run.t) else 0.0, 'note': run.note,
            'g_range': [round(float(run.g.min()), 1), round(float(run.g.max()), 1)] if len(run.g) else [],
            'tares': run.tares, 'visits': [asdict(v) for v in found]}


def summarise_profile(p):
    '''A stepwise profile: the same landmarks as a visit's in pass, from its own base.'''
    x, g = np.array(p['x'], dtype=float), np.array(p['g'], dtype=float) - (p['base'] or 0.0)
    contact = first_run(np.abs(g) > CONTACT_G, n=1)
    wall = first_run(g <= WALL_G, n=1)
    switch = p['switch']
    flips = [round(float(x[i]), 2) for i in range(1, len(switch)) if switch[i] != switch[i - 1]]
    return dict(p, contact_x=float(x[contact]) if contact is not None else float('nan'),
                wall_x=float(x[wall]) if wall is not None else float('nan'),
                peak_pos=[round(float(g.max()), 1), float(x[g.argmax()])] if len(g) else None,
                peak_neg=[round(float(g.min()), 1), float(x[g.argmin()])] if len(g) else None,
                switch_flips=flips)


# -- printing -----------------------------------------------------------------------------------------------

def show_run(s):
    print(f"{s['name']} [{s['kind']}, position {s['position']}] {s['started']} {s['seconds']} s "
          f"g {s['g_range']} {s['note']}")
    if not s['visits']:
        print('  no visit past X%.0f' % DOCK_X)
    for v in s['visits']:
        print(f"  visit {v['t0']:7.1f}-{v['t1']:7.1f} s  Y{v['y']} Z{v['z']} deepest X{v['x_deepest']}  "
              f"rest {v['base_before']:+.1f} -> {v['base_after']:+.1f} (carried {v['carried']:+.1f})  "
              f"in-dock base {v['base_in']:+.1f}")
        print(f"    contact X{v['contact_x']}  wall X{v['wall_x']}")
        for st in v['stops']:
            print(f"    stop X{st['x']} {st['seconds']:5.2f} s: {st['g_start']:+7.1f} -> {st['g_end']:+7.1f} "
                  f"(min {st['g_min']:+.1f}, max {st['g_max']:+.1f})")
        for k, p in v['passes'].items():
            print(f"    {k:3} X{p['x0']}->{p['x1']}  +peak {p['peak_pos'][0]:+.1f} at X{p['peak_pos'][1]}  "
                  f"-peak {p['peak_neg'][0]:+.1f} at X{p['peak_neg'][1]}")


def show_profile(s):
    print(f"{s['name']} [profile] holder {s['holder']} Y{s['y']} Z{s['z']} X{s['x'][0] if s['x'] else '-'}"
          f"->{s['x'][-1] if s['x'] else '-'}  contact X{s['contact_x']} wall X{s['wall_x']} "
          f"+{s['peak_pos']} -{s['peak_neg']} switch flips {s['switch_flips']}")


# -- klippy.log: the dock timeline ---------------------------------------------------------------------------

DOCK_WORDS = re.compile(r'\[Dock\]|\[Tool holder\]|\[K\]|\[GUARD\]|\[key posts\]|DOCK|TOOL_PICK|TOOL_RETURN|'
                        r'K_LOCK|K_UNLOCK|Must home|shutdown|Shutdown|Internal error|error|Error|'
                        r'\[LIT\] [-+]\d+ g|Start printer|Restarting printer|key\'s switch')
NOISE = re.compile(r'^\s|^Stats |^Receive:|^Sent |^\[LIT\] rail |^Received |^[a-z_]+ = |^#|Traceback|'
                   r'^gcode\.CommandError|^Once the|^"FIRMWARE_RESTART|^config, and')


def boot_offset(path):
    '''unix - monotonic from the log's first "Start printer at ... (<unix> <monotonic>)", else None.'''
    for line in Path(path).read_text(errors='replace').splitlines():
        start = re.match(r'Start printer at .*\(([\d.]+) ([\d.]+)\)', line)
        if start:
            return float(start[1]) - float(start[2])
    return None


def klippy_timeline(path, offset=None):
    '''The dock lines of a klippy.log with their times. Lines carry no time of their own: the last
    "Stats <monotonic>:" line gives it (Stats run ~1/s only while the printer is busy), and the boot's
    unix - monotonic offset maps it to the clock (the same for every Klipper start until the Pi reboots).'''
    out, mono, in_config = [], None, False
    offset = boot_offset(path) or offset
    for line in Path(path).read_text(errors='replace').splitlines():
        if line.startswith('===== Config file'):
            in_config = True
            continue
        if line.startswith('======================='):
            in_config = False
            continue
        if in_config:
            continue
        if line.startswith('Stats '):
            mono = float(line[6:line.index(':')])
            continue
        start = re.match(r'Start printer at .*\(([\d.]+) ([\d.]+)\)', line)
        if start:
            mono = float(start[2])
        if NOISE.search(line) or not DOCK_WORDS.search(line):
            continue
        when = '?' if mono is None or offset is None else time.strftime(
            '%Y-%m-%d %H:%M:%S', time.localtime(mono + offset))
        out.append(f'{when}  {line.strip()[:220]}')
    deduped = [line for i, line in enumerate(out) if i == 0 or line != out[i - 1]]
    return deduped


# -- main ----------------------------------------------------------------------------------------------------

def main(argv):
    if argv and argv[0] == 'klippy':
        out = Path(argv[argv.index('--out') + 1]) if '--out' in argv else None
        paths = [a for a in argv[1:] if a != '--out' and (out is None or a != str(out))]
        offsets = [o for o in map(boot_offset, paths) if o is not None]
        for path in paths:
            # a log with no Klipper start in it (a midnight rollover) takes the boot's offset from the rest
            lines = klippy_timeline(path, offsets[0] if offsets else None)
            if out:
                out.mkdir(parents=True, exist_ok=True)
                date = re.search(r'\d{4}-\d\d-\d\d', Path(path).name)
                name = f"klippy-dock-{date[0] if date else 'current'}.txt"
                (out / name).write_text('\n'.join(lines) + '\n')
                print(f'{path}: {len(lines)} lines -> {out / name}')
            else:
                print('\n'.join(lines))
        return
    out = Path(argv[argv.index('--json') + 1]) if '--json' in argv else None
    paths = [a for a in argv if a != '--json' and (out is None or a != str(out))]
    for path in paths:
        for item in load(path):
            if isinstance(item, dict):
                s = summarise_profile(item)
                show_profile(s)
            else:
                s = summarise_run(item)
                show_run(s)
            if out:
                out.mkdir(parents=True, exist_ok=True)
                (out / f"{s['name']}.json").write_text(json.dumps(s, separators=(',', ':')) + '\n')


if __name__ == '__main__':
    main(sys.argv[1:])
