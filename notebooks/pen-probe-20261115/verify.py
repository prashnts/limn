# After the crashes: guard refuses a low carried move outside the bed; Z re-checked on the reference dot.
import json, sys, time, urllib.error
sys.path.insert(0, str(__import__('pathlib').Path(__file__).parent))
from zlit import gc, post
from speed import guarded


def refused(script):
    try:
        gc(script)
        return None
    except urllib.error.HTTPError as e:
        return json.load(e).get('error', {}).get('message', str(e))


def where():
    return post('/printer/objects/query', {'objects': {'toolhead': ['position']}})['result']['status']['toolhead']['position'][:3]


if __name__ == "__main__":
    gc("G28")
    gc('TOOL_PICK T=45')
    print('after pick at', where(), flush=True)
    gc('G90\nG1 X60 F3000\nM400')
    msg = refused('G1 Z2.0 F600')
    print('crash move G1 Z2.0 at', where(), '->', 'REFUSED: ' + msg if msg else 'NOT REFUSED (!)', flush=True)
    # the safe way: over the paper high, then down
    gc('G1 Y50 F3000\nM400\nG1 Z0.4 F300\nM400')
    msgs, peak, dt = guarded('PROBE_ACCURACY SAMPLES=5')
    res = next((m for m in msgs if 'probe accuracy results' in m), '')
    print(f'reference dot X60 Y50 (2 mm/s, 11:5x this morning -0.562): {res[3:]} peak {peak:.1f} g', flush=True)
    gc('G1 Z7.4 F600\nM400')
    gc('TOOL_RETURN T=45')
    print('DONE', flush=True)
