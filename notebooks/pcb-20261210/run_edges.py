'''Inkjet v1 boards (2026-12-10): the edge pass again from its first stroke, after priming lines on clean copper,
with the S already on the head and just measured (user: skip the calibration): the UI's last sliced steps
(.plot-data/live/run-steps.json) T1 (starter lines) + T1@pcb-edge, call None (the pen carried), its XY offset and
length set from that run's log, the UI's live settings, same sheet. SIGTERM stops it after the stroke in hand.
    PYTHONPATH=. .venv/bin/python -u notebooks/pcb-20261210/run_edges.py [--dry]
'''
import json
import signal
import sys
from pathlib import Path

from plot.live import Moonraker, Settings, plot_job

ROOT = Path(__file__).resolve().parents[2]
LIVE = ROOT / '.plot-data' / 'live'
D, LENGTH = (1.8337, -0.0622), -0.0308      # live-20261210-184654 (the stopped UI run): xy d, length touched at (21.5, 56.0)

steps = [dict(st, call=None) for st in json.loads((LIVE / 'run-steps.json').read_text())
         if st.get('tool') in ('T1', 'T1@pcb-edge')]
print([(st['tool'], len(st['paths'])) for st in steps], 'first', steps[0]['paths'][0][:2])
live_set = json.loads((ROOT / '.plot-data' / 'settings.json').read_text())['live']
s = Settings(**live_set)
print({k: getattr(s, k) for k in ('prime', 'boop', 'verify', 'keep_tool', 'pen_ride_g', 'mesh_pitch')})
if '--dry' in sys.argv:
    raise SystemExit


def setup(live):
    live.dxy, live.length, live.holder, live.picked = D, LENGTH, 42, True
    signal.signal(signal.SIGTERM, lambda *a: setattr(live, 'stop', True))


live, logp = plot_job(Moonraker('https://limn.lan.malow.im'), steps, s, out=LIVE, new=False, prior='', setup=setup)
print('log', logp, 'done', live.done, 'touches', live.touches)
