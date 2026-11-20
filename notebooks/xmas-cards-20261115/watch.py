# Side log of a plot, for later: Moonraker every 0.5 s (head position, LIT force, docked tool, print state)
# -> <out>/watch-<time>.jsonl, and the overhead camera every 20 s -> ~/limn-shot/<shots>/cam-<time>.jpg.
# python3 watch.py <out dir> <shots dir>; stops on SIGTERM or after 40 min.
import json
import sys
import time
from pathlib import Path

import requests

URL = 'https://limn.nb.malow.im'
Q = {'toolhead': 'position,homed_axes', 'limn': 'lit,tool_holder,drying', 'print_stats': 'state'}
out, shots = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
shots.mkdir(parents=True, exist_ok=True)
log = (out / f"watch-{time.strftime('%Y%m%d-%H%M%S')}.jsonl").open('a')
t0, last_cam = time.time(), 0.0
while time.time() - t0 < 40 * 60:
    now = time.time()
    try:
        st = requests.get(f'{URL}/printer/objects/query', params=Q, timeout=3).json()['result']['status']
        lit = st['limn']['lit']
        log.write(json.dumps({'t': round(now, 2), 'pos': [round(v, 3) for v in st['toolhead']['position'][:3]],
                              'g': lit.get('grams'), 'touch': lit.get('touch'), 'rails': lit.get('rails'),
                              'occupied': st['limn']['tool_holder']['occupied'], 'state': st['print_stats']['state']}) + '\n')
        log.flush()
    except Exception as e:      # noqa: BLE001 (a log: keep going)
        log.write(json.dumps({'t': round(now, 2), 'error': str(e)[:200]}) + '\n')
    if now - last_cam > 20:
        last_cam = now
        try:
            r = requests.get(f'{URL}/webcam4/', params={'action': 'snapshot'}, timeout=5)
            (shots / f"cam-{time.strftime('%H%M%S')}.jpg").write_bytes(r.content)
        except Exception:       # noqa: BLE001
            pass
    time.sleep(max(0.0, 0.5 - (time.time() - now)))
