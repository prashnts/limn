# Z / head-cell checks through Moonraker (Klipper holds LIT): reads printer.limn.lit.grams,
# records everything with LIT_LOG. Same ladders as the 2026-11-03 runs (pi:~/claude-cell/zcell.py).
import json
import statistics as st
import sys
import time
import urllib.error
import urllib.request

MOON = 'https://limn.nb.malow.im'
OUT = str(__import__('pathlib').Path(__file__).parent)
ABORT_G = float(sys.argv[2]) if len(sys.argv) > 2 else 25.0


def post(path, body, timeout=600):
    req = urllib.request.Request(MOON + path, json.dumps(body).encode(), {'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def gc(script):
    '''Runs G-code; the proxy gives up after ~60 s (504) while Klipper goes on: then wait for idle.'''
    try:
        return post('/printer/gcode/script', {'script': script})
    except urllib.error.HTTPError as e:
        if e.code != 504:
            raise
    while True:
        time.sleep(2)
        with urllib.request.urlopen(MOON + '/printer/objects/query?idle_timeout=state', timeout=10) as r:
            if json.load(r)['result']['status']['idle_timeout']['state'] != 'Printing':
                return None


def lit():
    with urllib.request.urlopen(MOON + '/printer/objects/query?limn=lit', timeout=10) as r:
        return json.load(r)['result']['status']['limn']['lit']


def read(n=6, gap=0.1):
    gs, touch = [], False
    for _ in range(n):
        s = lit()
        if s['grams'] is not None:
            gs.append(s['grams'])
        touch |= s['touch']
        time.sleep(gap)
    return st.mean(gs), (st.pstdev(gs) if len(gs) > 1 else 0.0), touch


def move(z, f=120):
    gc(f'G90\nG1 Z{z:.3f} F{f}\nM400')


rows = []


def row(label, z, settle=0.6):
    time.sleep(settle)
    g, sd, touch = read()
    r = {'label': label, 'z': z, 'g': round(g, 3), 'sd': round(sd, 3), 'touch': touch, 't': time.time()}
    rows.append(r)
    print(f'{label:10s} z {z:6.2f} {g:8.2f} g  sd {sd:.2f}{"  TOUCH" if touch else ""}', flush=True)
    if abs(g) > ABORT_G:
        move(min(z + 2, 7.5))
        raise SystemExit(f'ABORT: {g:.1f} g at z {z}')
    return g


def ladder(zs, label):
    for z in zs:
        move(z)
        row(label, z)


def frange(a, b, step):
    n = int(round(abs(b - a) / step))
    s = step if b > a else -step
    return [round(a + i * s, 3) for i in range(n + 1)]


def empty():
    stamp = time.strftime('%Y%m%d-%H%M%S')
    gc('G28')
    gc('G90\nG1 X60 Y90 F6000\nM400')
    row('homed z8', 8, settle=1.5)
    move(2)
    row('at 2', 2, settle=1.0)
    gc('LIT_TARE')
    gc(f'LIT_LOG START=1 NAME=zempty-{stamp}')
    try:
        for c in range(2):
            ladder(frange(2, 7.5, 0.25), f'f{c} up')
            ladder(frange(7.25, 2, 0.25), f'f{c} down')
        move(3)
        for c in range(2):
            ladder(frange(3, -3, 0.5), f'l{c} down')
            ladder(frange(-2.5, 3, 0.5), f'l{c} up')
        move(7.5)
        gc('G28 Z')
        row('switch z8', 8, settle=1.5)
        move(4)
        time.sleep(2)
        g = []
        t0 = time.time()
        while time.time() - t0 < 20:
            g.append(lit()['grams'])
            time.sleep(0.1)
        print(f'rest z4 20 s: mean {st.mean(g):.2f} sd {st.pstdev(g):.3f} min {min(g):.2f} max {max(g):.2f}')
        rows.append({'label': 'rest', 'z': 4, 'g': round(st.mean(g), 3), 'sd': round(st.pstdev(g), 3)})
    finally:
        gc('LIT_LOG START=0')
        json.dump(rows, open(f'{OUT}/zempty-{stamp}.json', 'w'))


if __name__ == '__main__':
    {'empty': empty}[sys.argv[1]]()
