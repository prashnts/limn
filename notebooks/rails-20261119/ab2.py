# A: dock corner (125,176) then (0,0) then the diagonal; B: 30 s at (0,0) then the diagonal. 4 cycles each
import sys, time, requests
URL = 'https://limn.nb.malow.im'
def run(script, timeout=280):
    r = requests.post(f'{URL}/printer/gcode/script', json={'script': script}, timeout=timeout)
    r.raise_for_status()
def rails():
    return requests.get(f'{URL}/printer/objects/query', params={'limn': 'lit'}, timeout=5).json()['result']['status']['limn']['lit']['rails']
run('LIT_LOG START=1 NAME=ab2-t41')
for variant in ('A', 'B'):
    out = []
    for i in range(4):
        if variant == 'A':
            run('G90\nG1 Z9.2 F600\nG1 X125 Y176 F7200\nM400\nG1 X0 Y0 F7200\nG1 Z6 F600\nM400')
        else:
            run('G90\nG1 Z6 F600\nG1 X0 Y0 F7200\nM400')
            time.sleep(30)
        a = rails()
        run('G1 X102 Y167 F3000\nM400')
        b = rails()
        run('G1 X0 Y0 F3000\nM400')
        out.append((b - a, rails() - b))
    print(variant, 'rails out/back:', out, flush=True)
run('LIT_LOG START=0')
