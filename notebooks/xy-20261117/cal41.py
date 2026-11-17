# Holder 41 after the dock plate screws (2026-11-17 night): calibrate (with the angle), then 3 picks.
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from plot.live import Moonraker, PlotError  # noqa: E402

p = Moonraker('https://limn.nb.malow.im')
p.run('G28')
p.run('DOCK_CALIBRATE T=41')
print(p.query('save_variables')['save_variables']['variables']['dock_holders'].get('41'), flush=True)
for i in range(3):
    try:
        p.run('DOCK T=41 HOME=0')
    except PlotError as e:
        print(i, 'ERR', str(e)[:200], flush=True)
        break
    v = p.query('save_variables')['save_variables']['variables']['currently_docked_tool']
    print(i, 'carried', v, flush=True)
    if v != 41:
        break
    p.run('UNDOCK')
