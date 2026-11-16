# Watches the print: state, head grams (peak per 10 s), errors; exits when it ends
import json, time, urllib.request
M = 'https://limn.nb.malow.im'
def q(p):
    with urllib.request.urlopen(M + p, timeout=10) as r: return json.load(r)['result']
t0, peak, last = time.time(), 0, 0
while True:
    s = q('/printer/objects/query?print_stats=state,message&limn=lit&toolhead=position&display_status=progress')['status']
    g = s['limn']['lit']['grams'] or 0; peak = max(peak, g)
    if time.time() - last > 10:
        p = s['toolhead']['position']
        print(f"{time.time()-t0:5.0f}s {s['print_stats']['state']} {s['display_status']['progress']*100:4.1f}% Z{p[2]:.2f} peak {peak:.0f} g", flush=True)
        last, peak = time.time(), 0
    if s['print_stats']['state'] not in ('printing', 'paused'):
        print('END', s['print_stats'], flush=True); break
    time.sleep(0.25)
for g in q('/server/gcode_store?count=40')['gcode_store']:
    if g['message'].startswith('!!') or 'Dock' in g['message']: print(g['message'][:200])
