# C: a tool change (UNDOCK, DOCK T=41 HOME=0), then the diagonal x3; twice
import requests
URL = 'https://limn.nb.malow.im'
def run(script, timeout=280):
    r = requests.post(f'{URL}/printer/gcode/script', json={'script': script}, timeout=timeout)
    r.raise_for_status()
def rails():
    return requests.get(f'{URL}/printer/objects/query', params={'limn': 'lit'}, timeout=5).json()['result']['status']['limn']['lit']['rails']
run('LIT_LOG START=1 NAME=ab3-t41')
for cycle in range(2):
    a = rails()
    run('UNDOCK\nDOCK T=41 HOME=0')
    change = rails() - a
    out = []
    run('G90\nG1 Z6 F600\nG1 X0 Y0 F7200\nM400')
    for i in range(3):
        a = rails()
        run('G1 X102 Y167 F3000\nM400')
        b = rails()
        run('G1 X0 Y0 F3000\nM400')
        out.append((b - a, rails() - b))
    print('cycle', cycle, 'rails during the change', change, 'then out/back:', out, flush=True)
run('LIT_LOG START=0')
