# A pen mesh of the paper with T45 (Klipper bed_mesh, the [probe] = LIT's touch line), 80 g guard.
import json, sys, time
sys.path.insert(0, str(__import__('pathlib').Path(__file__).parent))
from zlit import gc, post, OUT
from speed import guarded

STAMP = time.strftime('%Y%m%d-%H%M%S')
gc('G28')
gc('TOOL_PICK T=45')
gc('G90\nG1 X60 F3000\nM400\nG1 Z2.5 F600\nG1 X5 Y35 F3000\nM400')
try:
    msgs, peak, dt = guarded('BED_MESH_CALIBRATE_0 PROFILE=pen_paper MESH_MIN=5,35 MESH_MAX=88,155 '
                             'PROBE_COUNT=4,6 HORIZONTAL_MOVE_Z=2.5')
    print(f'mesh: {dt:.0f} s, peak {peak:.1f} g', flush=True)
    mesh = post('/printer/objects/query', {'objects': {'bed_mesh': None}})['result']['status']['bed_mesh']
    json.dump(mesh, open(f'{OUT}/pen_paper-{STAMP}.json', 'w'))
    for row in mesh['probed_matrix']:
        print(' '.join(f'{v:7.3f}' for v in row), flush=True)
finally:
    gc('BED_MESH_CLEAR')
    gc('G1 Z7.4 F600\nM400')
gc('TOOL_RETURN T=45')
print('DONE', flush=True)
