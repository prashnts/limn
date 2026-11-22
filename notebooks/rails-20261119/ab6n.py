# after the trigger (X150 Y5), the first run to the back: control / slow / low accel / a route along X150
import requests
URL = 'https://limn.nb.malow.im'
def run(script, timeout=280):
    r = requests.post(f'{URL}/printer/gcode/script', json={'script': script}, timeout=timeout)
    r.raise_for_status()
def q(obj):
    return requests.get(f'{URL}/printer/objects/query', params={obj: ''}, timeout=5).json()['result']['status']
def rails():
    return q('limn')['limn']['lit']['rails']
if q('toolhead')['toolhead']['homed_axes'] != 'xyz':
    run('G28', 180)
assert q('limn')['limn'].get('lit') is not None
assert q('save_variables')['save_variables']['variables'].get('currently_docked_tool', 0) == 0, 'a tool is on'
accel = q('toolhead')['toolhead']['max_accel']
print('max_accel', accel, flush=True)
runs = {
    'V1 control 50 mm/s': 'G1 X0 Y0 F7200\nM400\nG1 X102 Y167 F3000',
    'V2 slow 25 mm/s': 'G1 X0 Y0 F7200\nM400\nG1 X102 Y167 F1500',
    'V3 accel 500': f'G1 X0 Y0 F7200\nM400\nSET_VELOCITY_LIMIT ACCEL=500\nG1 X102 Y167 F3000\nM400\nSET_VELOCITY_LIMIT ACCEL={accel}',
    'V4 route along X150': 'G1 X150 Y167 F3000\nG1 X102 Y167 F3000',
}
run('CHAIN_SETTLE ON=0\nLIT_LOG START=1 NAME=ab6-nousb')
try:
    for name, script in runs.items():
        out = []
        for i in range(3):
            run('G90\nG1 Z9.2 F600\nG1 X150 Y5 F7200\nM400\nG1 Z6 F600\nM400')
            a = rails()
            run(script + '\nM400')
            out.append(rails() - a)
        print(name, 'rails per run:', out, flush=True)
finally:
    run(f'SET_VELOCITY_LIMIT ACCEL={accel}\nLIT_LOG START=0\nCHAIN_SETTLE ON=1')
