# PROBE_ACCURACY with T45 at X60 Y50 at several probe speeds, an 80 g guard on LIT.
import json, re, sys, threading, time, urllib.request
sys.path.insert(0, str(__import__('pathlib').Path(__file__).parent))
from zlit import gc, lit, post, MOON

SPEEDS = [float(s) for s in sys.argv[1:] if not s.startswith('-')] or [0.5, 1, 2, 4]


def console_since(t0):
    with urllib.request.urlopen(MOON + '/server/gcode_store?count=200') as r:
        return [m['message'] for m in json.load(r)['result']['gcode_store'] if m['time'] >= t0]


def guarded(script, limit=80):
    stop = threading.Event(); peaks = []

    def watch():
        while not stop.is_set():
            g = lit()['grams'] or 0
            peaks.append(g)
            if g > limit:
                post('/printer/emergency_stop', {}); print(f'!!! EMERGENCY STOP at {g:.0f} g', flush=True); return
            time.sleep(0.02)
    t = threading.Thread(target=watch, daemon=True); t.start()
    t0 = time.time()
    try:
        gc(script)
    finally:
        stop.set(); t.join()
    return console_since(t0 - 0.5), max(peaks), time.time() - t0


if __name__ == "__main__":
    gc("G28")
    gc('TOOL_PICK T=45')
    gc('G90\nG1 X60 F3000\nM400\nG1 Y50 F3000\nM400\nG1 Z0.4 F300\nM400')
    for s in SPEEDS:
        msgs, peak, dt = guarded(f'PROBE_ACCURACY SAMPLES=5 PROBE_SPEED={s}')
        zs = [float(m.rsplit('=', 1)[1]) for m in msgs if m.startswith('// probe: at')]
        res = next((m for m in msgs if 'probe accuracy results' in m), '')
        print(f'speed {s}: {len(zs)} touches in {dt:.1f} s, peak {peak:.1f} g | {res[3:]}', flush=True)
        print('   z', zs, flush=True)
        gc('G1 Z0.4 F300\nM400')
    gc('G1 Z7.4 F600\nM400')
    gc('TOOL_RETURN T=45')
    print('DONE', flush=True)
