# A flow as a video, rendered offscreen (EGL): the head, the key, the tool and the holder from one side, at the
# sim's own pace (or faster). Works with no display: for SSH, the lab, the outbox.
#   python -m dock.movie <flow> <pick|return> [--dx 0 --dz 0 --zc ..] [--speed 1] [--out file.mp4]
import argparse
import os
import subprocess
from pathlib import Path

os.environ.setdefault('MUJOCO_GL', 'egl')
import mujoco   # noqa: E402

from .atlas import Case, _holders   # noqa: E402
from .outcome import judge   # noqa: E402
from .params import load   # noqa: E402
from .run import Sim   # noqa: E402
from .sequences import FLOWS   # noqa: E402

WIDTH, HEIGHT, FPS = 960, 600, 30


def camera(azimuth=-40.0, elevation=-20.0, distance=0.12):
    cam = mujoco.MjvCamera()
    cam.type = mujoco.mjtCamera.mjCAMERA_FREE
    cam.lookat[:] = (0.012, 0.0, 0.002)     # between the head's face and the holder's back wall
    cam.azimuth, cam.elevation, cam.distance = azimuth, elevation, distance
    return cam


def render(flow, act, out, speed=1.0, dx=0.0, dz=0.0, zc=None):
    case = Case(flow=flow, act=act, dx=dx, dz=dz, zc=zc)
    saved, truth = _holders(case)
    sim = Sim(params=load(), holder=saved, truth=truth, start='docked' if act == 'pick' else 'carried')
    renderer = mujoco.Renderer(sim.model, HEIGHT, WIDTH)
    cam = camera()
    every = max(1, round(speed / (FPS * sim.dt)))
    out = Path(out)
    tmp = out.with_name('.' + out.name + '.part')
    ffmpeg = subprocess.Popen(['ffmpeg', '-loglevel', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
                               '-s', f'{WIDTH}x{HEIGHT}', '-r', str(FPS), '-i', '-', '-c:v', 'libx264',
                               '-pix_fmt', 'yuv420p', '-f', 'mp4', str(tmp)], stdin=subprocess.PIPE)
    step = sim.step
    count = {'n': 0}

    def filmed():
        step()
        count['n'] += 1
        if count['n'] % every == 0:
            renderer.update_scene(sim.data, cam)
            ffmpeg.stdin.write(renderer.render().tobytes())
    sim.step = filmed
    FLOWS[flow](sim, act)
    ffmpeg.stdin.close()
    ffmpeg.wait()
    tmp.replace(out)
    return judge(sim, act)['verdict']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('flow')
    ap.add_argument('act')
    ap.add_argument('--dx', type=float, default=0.0)
    ap.add_argument('--dz', type=float, default=0.0)
    ap.add_argument('--zc', type=float)
    ap.add_argument('--speed', type=float, default=1.0)
    ap.add_argument('--out')
    a = ap.parse_args()
    out = a.out or f'{a.flow}-{a.act}.mp4'
    verdict = render(a.flow, a.act, out, a.speed, a.dx, a.dz, a.zc)
    print(f'{verdict} -> {out}')


if __name__ == '__main__':
    main()
