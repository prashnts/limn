# X profile into a holder through Moonraker: force (LIT, Klipper's lit.py) + holder switch.
# xprof.py <holder> <y> <z> <x0> <x1> [step] [limit_g]   -> stops at |g - base| > limit, backs out to x0
import json, sys, time, urllib.request

M = 'https://limn.nb.malow.im'


def gc(script):
    req = urllib.request.Request(f'{M}/printer/gcode/script', json.dumps({'script': script}).encode(),
                                 {'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def state():
    with urllib.request.urlopen(f'{M}/printer/objects/query?limn', timeout=5) as r:
        l = json.load(r)['result']['status']['limn']
    return l['lit']['grams'], l['tool_holder']['occupied'] or []


def mean_g(n=4, dt=0.08):
    return sum(state()[0] for _ in range(n) if not time.sleep(dt)) / n


def main():
    h, y, z, x0, x1 = int(sys.argv[1]), *map(float, sys.argv[2:6])
    step = float(sys.argv[6]) if len(sys.argv) > 6 else 0.5
    limit = float(sys.argv[7]) if len(sys.argv) > 7 else 50
    gc(f'G90\nG1 Z9.2 F600\nG1 X{x0} Y{y} F3000\nG1 Z{z} F600\nM400')
    time.sleep(0.5); base = mean_g(6); rows = []
    x = x0
    try:
        while x < x1 - 1e-6:
            x = round(min(x1, x + step), 3)
            gc(f'G1 X{x} F300\nM400'); time.sleep(0.15)
            g = mean_g() - base; occ = h in state()[1]
            rows.append((x, round(g, 2), occ))
            print(f'y {y:6.2f} z {z:5.2f} x {x:7.2f} {g:+7.1f} g {"H" if occ else "-"}', flush=True)
            if abs(g) > limit or not occ:
                print('stop', flush=True); break
    finally:
        gc(f'G1 X{x0} F600\nM400')
        if rows and abs(rows[-1][1]) > limit:      # a stall loses X steps
            gc('G1 Z9.2 F600\nG1 X60 Y80 F3000\nG28 X\nG28 Y\nM400')
    print(json.dumps({'h': h, 'y': y, 'z': z, 'base': base, 'rows': rows}))


main()
