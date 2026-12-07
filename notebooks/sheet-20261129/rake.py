# A cut sticker lit from one side at a time (empty head): the slit shows as a shadow line.
#   uv run python notebooks/sheet-20261129/rake.py PRINTED RUN ID|@X,Y [LEVEL]
# The LEDs are put back as they were after.
import io
import json
import sys
from pathlib import Path

import numpy as np
import requests
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from limn_cam.moonraker import Moonraker  # noqa: E402
from plot import sheet as S  # noqa: E402

MR = 'https://limn.nb.malow.im'
PLOT = 'http://127.0.0.1:4221'
LEDS = ('W', 'N', 'E', 'S')


def main():
    printed, run, iid = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
    level = int(sys.argv[4]) if len(sys.argv) > 4 else 1000
    sheet = S.Sheet.model_validate_json(Path(printed).read_text())
    m = np.array(json.loads((run / 'marks.json').read_text())['fit']['matrix'])
    off = np.array(requests.get(f'{PLOT}/api/toolcam/lens', timeout=10).json()['offset'])
    was = requests.get(f'{PLOT}/api/toolcam', timeout=10).json()
    mr = Moonraker(MR)
    if int(mr.query(save_variables='variables')['save_variables']['variables'].get('currently_docked_tool', 0) or 0):
        sys.exit('a tool is carried: the empty head only')
    if iid.startswith('@'):                 # a bed spot: @X,Y
        bed = np.array([float(v) for v in iid[1:].split(',')])
        iid = f'at-{bed[0]:.1f}-{bed[1]:.1f}'
    else:
        it = next(i for i in sheet.items if i.id == iid)
        bed = m[:, :2] @ [it.x, it.y] + m[:, 2]
    x, y = bed - off
    mr.gcode(f'G90\nG1 Z8 F600\nG1 X{x - 0.5:.3f} Y{y - 0.5:.3f} F4000\nG1 X{x:.3f} Y{y:.3f} F1200\nM400', timeout=120)
    try:
        for k, name in enumerate(LEDS):
            requests.post(f'{PLOT}/api/toolcam/leds', json={'mask': 1 << k, 'levels': [level] * 4}, timeout=60).raise_for_status()
            r = requests.get(f'{PLOT}/api/toolcam/rectified.jpg', params=dict(ppm=16, view='color', fresh=1), timeout=120)
            r.raise_for_status()
            Image.open(io.BytesIO(r.content)).save(run / f'rake-{iid}-{name}.png')
            print(name, 'saved')
    finally:
        requests.post(f'{PLOT}/api/toolcam/leds', json={'mask': was['leds'], 'levels': was['levels']}, timeout=60)
    print('centre on the bed', bed.round(3).tolist(), '(the picture middle)')


if __name__ == '__main__':
    main()
