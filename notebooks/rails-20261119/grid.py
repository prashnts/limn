# empty head at Z6: serpentine rows X0<->140 every 15 in Y (0..165), 30 mm/s, then the same in columns; LIT logged
import requests
URL = 'https://limn.nb.malow.im'
def run(script, timeout=280):
    requests.post(f'{URL}/printer/gcode/script', json={'script': script}, timeout=timeout).raise_for_status()
def q(obj):
    return requests.get(f'{URL}/printer/objects/query', params={obj: ''}, timeout=5).json()['result']['status'][obj]
assert q('toolhead')['homed_axes'] == 'xyz'
assert q('save_variables')['variables'].get('currently_docked_tool', 0) == 0, 'a tool is on'
r0 = q('limn')['lit']['rails']
run('G90\nG1 Z9.2 F600\nG1 X0 Y0 F6000\nG1 Z6 F600\nM400\nG4 P2000\nLIT_LOG START=1 NAME=grid-nousb\nG4 P2000')
try:
    for i, y in enumerate(range(0, 166, 15)):
        x0, x1 = (0, 140) if i % 2 == 0 else (140, 0)
        run(f'G1 X{x0} Y{y} F1800\nG4 P500\nG1 X{x1} Y{y} F1800\nG4 P500\nM400')
    for i, x in enumerate(range(0, 141, 20)):
        y0, y1 = (0, 165) if i % 2 == 0 else (165, 0)
        run(f'G1 X{x} Y{y0} F1800\nG4 P500\nG1 X{x} Y{y1} F1800\nG4 P500\nM400')
    run('G1 X0 Y0 F3000\nM400\nG4 P2000')
finally:
    run('LIT_LOG START=0')
print('rails during the grid:', q('limn')['lit']['rails'] - r0)
