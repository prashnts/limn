# the carried tool through each holder: return (_DOCK_TOOL ACT=undock) then pick (ACT=dock), LIT logged per step
import sys, time, requests
URL = 'https://limn.nb.malow.im'
def run(script, timeout=400):
    r = requests.post(f'{URL}/printer/gcode/script', json={'script': script}, timeout=timeout)
    if r.status_code != 200:
        raise RuntimeError(r.json().get('error', {}).get('message', r.text))
def q(obj):
    return requests.get(f'{URL}/printer/objects/query', params={obj: ''}, timeout=5).json()['result']['status'][obj]
def docked():
    return q('save_variables')['variables'].get('currently_docked_tool', 0)
def console(t0):
    for m in requests.get(f'{URL}/server/gcode_store', params={'count': 60}, timeout=5).json()['result']['gcode_store']:
        if m['time'] >= t0 and ('[Dock]' in m['message'] or 'error' in m['message'].lower() or '!!' in m['message']):
            print('   ', m['message'], flush=True)
order = [int(a) for a in sys.argv[1:]] or [45, 44, 42, 41, 43]
for h in order:
    for act in ('undock', 'dock'):
        assert (docked() != 0) == (act == 'undock'), f'docked {docked()} before {act} {h}'
        t0 = time.time()
        run(f'LIT_LOG START=1 NAME=hold-{h}-{act}')
        try:
            run(f'_DOCK_TOOL T={h} ACT={act}')
        finally:
            run('LIT_LOG START=0')
            print(f'{h} {act}: {time.time() - t0:.0f} s, occupied {q("limn")["tool_holder"]["occupied"]}, docked {docked()}', flush=True)
            console(t0 - 1)
        if act == 'dock':
            run(f'SAVE_VARIABLE VARIABLE=currently_docked_tool VALUE={h}')
