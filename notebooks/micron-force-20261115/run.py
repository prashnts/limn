# Upload + print a G-code; watch LIT: e-stop over LIMIT g while Z < 3 (near the paper). python3 run.py f.gcode [limit]
import json, sys, time, urllib.request, subprocess
sys.path.insert(0, '../pen-probe-20261115')
from zlit import MOON, post

path, LIMIT = sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 60
name = path.rsplit('/', 1)[-1]
subprocess.run(['curl', '-sf', '-F', f'file=@{path}', MOON + '/server/files/upload'], check=True, stdout=subprocess.DEVNULL)
post('/printer/print/start', {'filename': name})
t0, peak, seen = time.time(), 0.0, False
while True:
    with urllib.request.urlopen(MOON + '/printer/objects/query?limn=lit&toolhead=position&print_stats=state,message', timeout=10) as r:
        s = json.load(r)['result']['status']
    g, z, st = s['limn']['lit']['grams'] or 0, s['toolhead']['position'][2], s['print_stats']['state']
    seen |= st == 'printing'
    if z < 3:
        peak = max(peak, g)
        if g > LIMIT:
            post('/printer/emergency_stop', {}); print(f'!!! E-STOP {g:.0f} g at z {z:.2f}', flush=True); break
    if int(time.time() - t0) % 20 == 0:
        print(f'{time.time() - t0:5.0f} s {st} z {z:.2f} {g:6.1f} g peak(z<3) {peak:.1f}', flush=True); time.sleep(1)
    if seen and st != 'printing':
        print('done:', st, s['print_stats']['message'], f'peak(z<3) {peak:.1f} g'); break
    time.sleep(0.05)
