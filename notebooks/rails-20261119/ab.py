# A/B: the move (0,0) -> (102,167) at Z6, F3000, five round trips, LIT logged; rails counted
import json, sys, time, requests
URL = 'https://limn.nb.malow.im'
name = sys.argv[1]
def run(script, timeout=280):
    r = requests.post(f'{URL}/printer/gcode/script', json={'script': script}, timeout=timeout)
    r.raise_for_status()
def lit():
    return requests.get(f'{URL}/printer/objects/query', params={'limn': 'lit'}, timeout=5).json()['result']['status']['limn']['lit']
run('G90\nG1 Z6 F600\nG1 X0 Y0 F6000\nM400')
r0 = lit()['rails']
run(f'LIT_LOG START=1 NAME=ab-{name}')
per = []
for i in range(5):
    a = lit()['rails']
    run('G1 X102 Y167 F3000\nM400')
    b = lit()['rails']
    run('G1 X0 Y0 F3000\nM400')
    c = lit()['rails']
    per.append((b - a, c - b))
run('LIT_LOG START=0')
print(name, 'rails out/back per trip:', per, 'total', lit()['rails'] - r0)
