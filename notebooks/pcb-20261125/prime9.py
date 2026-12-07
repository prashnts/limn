# Prime T1 (Staedtler, holder 42) on the scrap's bare copper (kapton off, 2026-11-25): 16 lines along Y.
import sys
from pathlib import Path

LIMN = Path.home() / 'repo/limn'
NB = LIMN / 'notebooks'
sys.path[:0] = [str(LIMN), str(NB / 'pcb-20261123'), str(NB / 'pcb-20261124')]
import run as run2                      # noqa: E402
import run3                             # noqa: E402
from plot import live as lv             # noqa: E402

OUT = NB / 'pcb-20261125' / 'prime9'
x0 = float(sys.argv[1]) if len(sys.argv) > 1 else 88.0
lines = [[(x0 + 0.5 * k, 60.0), (x0 + 0.5 * k, 72.0)][::1 - 2 * (k % 2)] for k in range(16)]
s = run2.settings()
s.prime = False
mo = lv.Moonraker('https://limn.nb.malow.im')
live, log = lv.plot_job(mo, [run2.step(lines, 0.07, 800)], s, OUT, new=True, setup=run3.net_retry,
                        progress=lambda l: print(f'{l.done}/{l.total} strokes, {l.touches} touches', flush=True))
print('done', live.touches, 'touches, lengths', live.lengths, 'log', log)
