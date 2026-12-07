# Watch a flow live in MuJoCo's viewer: the head, the key, the tool and the holder as the sim moves them.
#   python -m dock.view <flow> <pick|return> [--dx 0.0] [--dz 0.0] [--zc 8.45] [--speed 0.5]
# (old_macro | macro | ext | proposed | open_first ...; the window is yours: pause, drag, zoom)
import argparse
import time

import mujoco.viewer

from .atlas import Case, _holders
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
    ap.add_argument('--speed', type=float, default=0.5, help='sim seconds per wall second')
    ap.add_argument('--seconds', type=float, help='close the window this long after the flow ends')
    a = ap.parse_args()
    case = Case(flow=a.flow, act=a.act, dx=a.dx, dz=a.dz, zc=a.zc)
    saved, truth = _holders(case)
    sim = Sim(params=load(), holder=saved, truth=truth, start='docked' if a.act == 'pick' else 'carried')
    with mujoco.viewer.launch_passive(sim.model, sim.data) as viewer:
        step = sim.step
        wall0, sim0 = time.time(), sim.t

        def paced():
            with viewer.lock():             # the viewer's thread reads the same data
                step()
            if int(sim.t / sim.dt) % 20 == 0:
                viewer.sync()
                ahead = (sim.t - sim0) / a.speed - (time.time() - wall0)
                if ahead > 0:
                    time.sleep(ahead)
        sim.step = paced
        log = FLOWS[a.flow](sim, a.act)
        print(log, sim.state())
        end = time.time() + (a.seconds if a.seconds is not None else float('inf'))
        while viewer.is_running() and time.time() < end:
            time.sleep(0.1)


if __name__ == '__main__':
    main()
