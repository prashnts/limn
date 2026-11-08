# Two-stage lock ladder at one holder (2026-11-08): where the second lock happens, and how deep
# the return unlocks. Through Moonraker; LIT_LOG keeps every sample (logs/limn-cell/<name>.jsonl).
# ladder.py <holder> <y> <z> <lock_x> <z_return> <cycles: A0,B0.5,..>   A air, B holder, C lean +0.5, D half out,
# F lean to LEAN_G
# The return steps in 0.25 until the holder switch closes, then `depth` further (A0.5: +0.5).
import json, os, sys, time, urllib.request
from penangle import pen_line

SHOTS = os.path.expanduser('~/limn-shot/dock-cal-20261108/ladder')

M = 'https://limn.nb.malow.im'
START_X, OUT_X, LIMIT = 125, 160, 170    # the config's tool_x: Y moves only at X <= 125
SECOND = {'A': None, 'B': 0.0, 'C': 0.5, 'D': -3.5, 'F': 'force'}   # second lock: X from lock_x (None: air)
LEAN_G = -45     # F: step in 0.1 until the cell reads this (at most +1.0)


def gc(script):
    req = urllib.request.Request(f'{M}/printer/gcode/script', json.dumps({'script': script}).encode(),
                                 {'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.load(r)


def state():
    with urllib.request.urlopen(f'{M}/printer/objects/query?limn', timeout=5) as r:
        l = json.load(r)['result']['status']['limn']
    return l['lit']['grams'], l['tool_holder']['occupied'] or []


def g(n=5, dt=0.08):
    return round(sum(state()[0] for _ in range(n) if not time.sleep(dt)) / n, 1)


def go(x, f=300):
    gc(f'G1 X{x} F{f}\nM400'); time.sleep(0.2)
    v = g()
    if abs(v) > LIMIT:
        raise RuntimeError(f'{v} g at X{x}')
    return v


def snap(r, name, stage):
    '''The side camera: the pen's tilt (deg) and left edge (px) at this stage.'''
    os.makedirs(SHOTS, exist_ok=True); time.sleep(0.3)
    path = f'{SHOTS}/{name}-{len(r["cam"]):02d}-{stage}.jpg'
    urllib.request.urlretrieve(f'{M}/webcam4/?action=snapshot', path)
    c = pen_line(path); r['cam'][stage] = c and (c['deg'], c['x'])


def cycle(h, y, z, lx, zr, kind, depth, name):
    r = {'kind': kind, 'depth': depth, 'cam': {}}
    snap(r, name, 'rest')
    gc(f'G90\nG1 Z9.2 F600\nG1 X{START_X} Y{y} F3000\nG1 Z{z} F600\nM400\nK_UNLOCK\nK_UNLOCK\nG1 X166 F1500\nM400')
    time.sleep(0.4); gc('LIT_TARE'); gc(f'LIT_LOG START=1 NAME={name}')
    try:
        for x in (170, 173, lx):
            go(x)
        # the macro's grab: nudge, push 0.3, lock, back
        gc('G91\nG1 F1500\nG1 Z0.5 Y-0.5 X-0.5\nG1 X0.5 Y0.5\nG1 Z-0.5\nG1 X0.3\nG90\nM400')
        r['push'] = g(); snap(r, name, 'push'); gc('K_LOCK'); r['lock1'] = g(); snap(r, name, 'lock1')
        r['back'] = go(lx, 1500); snap(r, name, 'back')
        if SECOND[kind] is None:
            r['out_before'] = go(OUT_X, 1500)
        elif SECOND[kind] == 'force':
            x, v = lx, r['back']
            while v > LEAN_G and x < lx + 1.0:
                x = round(x + 0.1, 2); v = go(x)
            r['lean_x'], r['at2'] = x, v
        else:
            r['at2'] = go(round(lx + SECOND[kind], 2))
        snap(r, name, 'at2'); gc('K_LOCK'); r['lock2'] = g(); snap(r, name, 'lock2')
        r['carried'] = go(OUT_X, 1500); time.sleep(0.5); r['carried'] = g(8)
        r['picked'] = h not in state()[1]
        if r['carried'] > -15:
            r['dropped'] = True; snap(r, name, 'dropped'); return r
        # return, at its own Z: the locked tool hangs lower and sits deeper on the head
        gc(f'G1 Z{zr} F600\nM400'); r['approach'] = [go(x) for x in (166, 170, 172)]; snap(r, name, 'ret172')
        x = 172
        while h not in state()[1]:
            x = round(x + 0.25, 2)
            if x > lx + 1.5:
                raise RuntimeError('no holder switch')
            go(x)
        r['switch_x'] = x; snap(r, name, 'switch')
        r['in'] = go(round(x + depth, 2))
        gc('K_UNLOCK IN_HOLDER=1\nK_UNLOCK IN_HOLDER=1'); r['unlocked'] = g(); snap(r, name, 'unlocked')
        r['leave'] = [go(x) for x in (r['switch_x'] - 0.5, 172, 170, 166)]
        r['home'] = h in state()[1]; snap(r, name, 'left')
    finally:
        gc('LIT_LOG START=0')
        gc(f'G1 X{START_X} F600\nG1 Z9.2 F600\nG28 X\nG28 Y\nM400')     # out along X only
    return r


def main():
    h, y, z, lx, zr = int(sys.argv[1]), *map(float, sys.argv[2:6])
    stamp = time.strftime('%H%M%S')
    for i, c in enumerate(sys.argv[6].split(',')):
        name = f'ladder-{h}-{stamp}-{i}{c[0]}'
        r = cycle(h, y, z, lx, zr, c[0], float(c[1:]), name)
        r['log'] = name
        print(json.dumps(r), flush=True)
        if r.get('dropped'):
            print('tool dropped: stop', flush=True); break
        if not r.get('home'):
            print('tool not home: stop', flush=True); break


main()
