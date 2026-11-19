# E: the far right in X at the front (X150 Y5, Z9.2: no holder), then (0,0), the diagonal x3; twice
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
run('LIT_LOG START=1 NAME=ab5')
for i in range(2):
    run('G90\nG1 Z9.2 F600\nG1 X150 Y5 F7200\nM400')
    print('after X150 Y5:', trips(), flush=True)
run('LIT_LOG START=0')
