# A run as frames for FreeCAD (fc_replay.py): machine X, Y, Z, the key's turn, whether the tool is on the head.
#   python -m dock.trace <flow> <pick|return> [--dx 0] [--dz 0] [--zc ..] [--hz 20] --out run.json
import argparse
import json
from pathlib import Path

from .atlas import Case, _holders
from .outcome import judge
from .params import load
from .run import Sim
from .sequences import FLOWS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('flow')
    ap.add_argument('act')
    ap.add_argument('--dx', type=float, default=0.0)
    ap.add_argument('--dz', type=float, default=0.0)
    ap.add_argument('--zc', type=float)
    ap.add_argument('--hz', type=float, default=20.0)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    case = Case(flow=a.flow, act=a.act, dx=a.dx, dz=a.dz, zc=a.zc)
    saved, truth = _holders(case)
    sim = Sim(params=load(), holder=saved, truth=truth, start='docked' if a.act == 'pick' else 'carried')
    FLOWS[a.flow](sim, a.act)
    verdict = judge(sim, a.act)
    every = max(1, round(200 / a.hz))
    frames = [{'t': r.t, 'x': r.cmd[0], 'y': r.cmd[1], 'z': r.cmd[2], 'key_deg': r.key_deg, 'grams': r.grams,
               'on_head': bool(sum(abs(v) for v in r.tool_head) < 3), 'holder_switch': r.holder_switch,
               'k_switch': r.k_switch} for r in sim.trace[::every]]
    out = {'flow': a.flow, 'act': a.act, 'holder': saved.tool, 'dx': a.dx, 'dz': a.dz,
           'verdict': verdict['verdict'], 'frames': frames}
    Path(a.out).write_text(json.dumps(out, default=float))
    print(f"{len(frames)} frames, {verdict['verdict']} -> {a.out}")


if __name__ == '__main__':
    main()
