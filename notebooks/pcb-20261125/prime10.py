# Wake T0's ink on paper (2026-11-25, user: a brief paper purge, in circles): 3 x 5 loops r 1.2 at X 10-13, Y 27-30.
import math
import sys
from pathlib import Path

import numpy as np

LIMN = Path.home() / 'repo/limn'
NB = LIMN / 'notebooks'
sys.path[:0] = [str(LIMN), str(NB / 'pcb-20261123'), str(NB / 'pcb-20261124')]
import run as run2                      # noqa: E402
import run3                             # noqa: E402
from plot import live as lv             # noqa: E402

OUT = NB / 'pcb-20261125' / 'prime10'
circles = [[(cx + 1.2 * math.cos(a), cy + 1.2 * math.sin(a)) for a in np.linspace(0, 10 * math.pi, 121)]
           for cx, cy in ((10.0, 27.0), (13.2, 27.0), (10.0, 30.2))]
s = run2.settings()
s.prime = False
step = {**run2.step(circles, 0.07, 600), 'tool': 'T0', 'call': 'T0', 'holder': 41}
mo = lv.Moonraker('https://limn.nb.malow.im')
live, log = lv.plot_job(mo, [step], s, OUT, new=True, setup=run3.net_retry,
                        progress=lambda l: print(f'{l.done}/{l.total} strokes, {l.touches} touches', flush=True))
print('done', live.touches, 'touches, log', log)
