# Pictures of cut stickers (empty head): where the printed outline is vs the knife's slit.
#   uv run python notebooks/sheet-20261129/look.py PRINTED RUN ID [ID..]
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


def main():
    printed, run, ids = sys.argv[1], Path(sys.argv[2]), sys.argv[3:]
    sheet = S.Sheet.model_validate_json(Path(printed).read_text())
    m = np.array(json.loads((run / 'marks.json').read_text())['fit']['matrix'])
    off = np.array(requests.get(f'{PLOT}/api/toolcam/lens', timeout=10).json()['offset'])
    mr = Moonraker(MR)
    v = mr.query(save_variables='variables')['save_variables']['variables']
    if int(v.get('currently_docked_tool', 0) or 0):
        sys.exit('a tool is carried: the empty head only')
    mr.gcode('G90\nG1 Z8 F600', timeout=60)
    out = {}
    for iid in ids:
        it = next(i for i in sheet.items if i.id == iid)
        bed = m[:, :2] @ [it.x, it.y] + m[:, 2]
        x, y = bed - off
        mr.gcode(f'G1 X{x - 0.5:.3f} Y{y - 0.5:.3f} F4000\nG1 X{x:.3f} Y{y:.3f} F1200\nM400\nG4 P400', timeout=120)
        r = requests.get(f'{PLOT}/api/toolcam/rectified.jpg', params=dict(ppm=16, view='color', fresh=1), timeout=120)
        r.raise_for_status()
        path = run / f'look-{iid}.png'
        Image.open(io.BytesIO(r.content)).save(path)
        out[iid] = dict(bed=bed.round(3).tolist(), head=[round(x, 3), round(y, 3)], picture=str(path))
        print(iid, out[iid])
    (run / 'look.json').write_text(json.dumps(out, indent=1))


if __name__ == '__main__':
    main()
