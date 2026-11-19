# D: after UNDOCK, the diagonal x3; then the K motor alone (K_LOCK_UNLOCK_LOCK, empty), the diagonal x3; twice
import requests
URL = 'https://limn.nb.malow.im'
def run(script, timeout=280):
    r = requests.post(f'{URL}/printer/gcode/script', json={'script': script}, timeout=timeout)
    r.raise_for_status()
def rails():
    return requests.get(f'{URL}/printer/objects/query', params={'limn': 'lit'}, timeout=5).json()['result']['status']['limn']['lit']['rails']
def trips(n=3):
    run('G90\nG1 Z6 F600\nG1 X0 Y0 F7200\nM400')
    out = []
    for i in range(n):
        a = rails()
        run('G1 X102 Y167 F3000\nM400')
        b = rails()
        run('G1 X0 Y0 F3000\nM400')
        out.append((b - a, rails() - b))
    return out
run('LIT_LOG START=1 NAME=ab4')
run('UNDOCK\nLRT_PROBE_TIP TIP=probe')
print('after UNDOCK:', trips(), flush=True)
for i in range(2):
    run('G90\nG1 Z9 F600\nG1 X60 Y60 F7200\nM400\nK_LOCK_UNLOCK_LOCK')
    print('after the K motor alone:', trips(), flush=True)
run('LIT_LOG START=0')
