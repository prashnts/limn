# T45 (Stabilo) on paper: contact, repeats, force ladder, hold, then Klipper PROBE through LIT -> Melzi PA3.
import json, statistics as st, sys, threading, time, urllib.request
sys.path.insert(0, str(__import__('pathlib').Path(__file__).parent))
import zlit
from zlit import gc, lit, move, post, MOON

X, Y = 60, 50
STAMP = time.strftime('%Y%m%d-%H%M%S')
out = open(f'{zlit.OUT}/paper-{STAMP}.jsonl', 'w')


def say(msg, **row):
    print(msg, flush=True)
    if row:
        out.write(json.dumps(row) + '\n'); out.flush()


def read(settle=0.35, n=6):
    time.sleep(settle)
    g = [lit()['grams'] for _ in range(n) if not time.sleep(0.08)]
    return st.mean(g)


def step_to(z, ref, label, f=60, limit=60):
    move(z, f)
    rel = read() - ref
    say(f'{label:8s} z {z:7.3f} {rel:+7.2f} g', label=label, z=z, rel=round(rel, 3))
    if rel > limit:
        move(z + 2)
        raise SystemExit(f'ABORT: {rel:.0f} g at z {z}')
    return rel


def console_since(t0):
    with urllib.request.urlopen(MOON + '/server/gcode_store?count=60') as r:
        return [m['message'] for m in json.load(r)['result']['gcode_store'] if m['time'] >= t0]


def guarded_probe(speed=0.5, limit=80):
    stop = threading.Event(); peak = [0.0]

    def watch():
        while not stop.is_set():
            g = lit()['grams'] or 0
            peak[0] = max(peak[0], g)
            if g > limit:
                post('/printer/emergency_stop', {})
                print(f'!!! EMERGENCY STOP at {g:.0f} g', flush=True)
                return
            time.sleep(0.03)
    t = threading.Thread(target=watch, daemon=True); t.start()
    t0 = time.time()
    try:
        gc(f'PROBE SPEED={speed}')
    finally:
        stop.set(); t.join()
    msgs = [m for m in console_since(t0 - 1) if 'probe at' in m]
    return (float(msgs[-1].rsplit('=', 1)[1]) if msgs else None), peak[0]


gc('LIT_LOG START=1 NAME=paper-' + STAMP)
try:
    gc('TOOL_PICK T=45')
    gc(f'G90\nG1 X{X} F3000\nM400\nG1 Y{Y} F3000\nM400')
    pos = zlit.post('/printer/objects/query', {'objects': {'toolhead': ['position']}})['result']['status']['toolhead']['position']
    say(f'at {pos[:3]} with T45')
    ref = read(0.8, 12); zc = None; prev = 0; z = round(pos[2], 2)
    while z > -2.5:
        z = round(z - 0.1, 2)
        rel = step_to(z, ref, 'coarse')
        if zc is None and rel > 2 and rel - prev > 0.8:
            zc = round(z + 0.1, 2)
        if rel >= 15:
            break
        prev = rel
    if zc is None:
        move(7.4); raise SystemExit('no contact')
    say(f'COARSE contact ~ z {zc}', ev='coarse', zc=zc)
    hits = []
    for r in range(5):
        move(zc + 1); move(zc + 0.4); ref = read(0.6, 10)
        z, prev, pz = zc + 0.4, 0, None
        for i in range(80):
            z = round(z - 0.02, 3)
            rel = step_to(z, ref, f'rep{r}')
            if rel >= 3:
                zx = pz + (2 - prev) / (rel - prev) * (z - pz) if prev < 2 and pz is not None else z
                hits.append(zx); say(f'REPEAT {r}: 2 g at z {zx:.3f}', ev='rep', z2=zx); break
            prev, pz = rel, z
    say(f'REPEATS: mean {st.mean(hits):.3f} sd {st.pstdev(hits) * 1000:.0f} um range {(max(hits) - min(hits)) * 1000:.0f} um',
        ev='repeats', hits=hits)
    z0 = st.mean(hits)
    move(z0 + 1); move(z0 + 0.3); ref = read(0.6, 10)
    zs, z = [], round(z0 + 0.3, 3)
    while z > z0 - 2.0:
        z = round(z - 0.05, 3); zs.append(z)
        if step_to(z, ref, 'ldown') >= 40:
            break
    for z in reversed(zs[:-1]):
        step_to(z, ref, 'lup')
    rows = [json.loads(l) for l in open(out.name) if '"ldown"' in l]
    zh = next((r['z'] for r in rows if r['rel'] >= 25), None)
    if zh is not None:
        move(z0 + 0.3); ref = read(0.6, 10); move(zh); t0 = time.time()
        for i in range(15):
            g = read(0, 20) - ref
            say(f'hold z {zh} t {time.time() - t0:4.0f}s {g:+7.2f} g', label='hold', z=zh, rel=round(g, 3))
    probes = []
    for i in range(5):
        move(z0 + 1.0)
        gc('LIT_ARM')
        zp, peak = guarded_probe()
        probes.append(zp)
        say(f'PROBE {i}: z {zp} (peak {peak:.1f} g)', ev='probe', z=zp, peak=peak)
    ok = [p for p in probes if p is not None]
    if ok:
        say(f'PROBES: mean {st.mean(ok):.3f} sd {st.pstdev(ok) * 1000:.0f} um vs ladder 2 g {z0:.3f}')
    move(7.4)
finally:
    gc('LIT_LOG START=0')
gc('TOOL_RETURN T=45')
say('DONE: T45 returned')
