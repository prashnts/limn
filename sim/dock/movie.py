# A flow as a video, rendered offscreen (EGL): the head, the key, the tool and the holder from one side, at the
# sim's own pace (or faster). Works with no display: for SSH, the lab, the outbox.
#   python -m dock.movie <flow> <pick|return> [--dx 0 --dz 0 --zc ..] [--card cam__overlap_flat_mm=0.15 ...]
#                                             [--follow] [--distance 0.12] [--speed 1] [--out file.mp4]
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


def render(flow, act, out, speed=1.0, dx=0.0, dz=0.0, zc=None, card=(), follow=False, distance=0.12, holder=41,
           args=()):
    case = Case(flow=flow, act=act, holder=holder, dx=dx, dz=dz, zc=zc, card=tuple(card), args=tuple(args))
    saved, truth = _holders(case)
    p = load().but(**dict(case.card)) if case.card else load()
    sim = Sim(params=p, holder=saved, truth=truth, start='docked' if act == 'pick' else 'carried')
    renderer = mujoco.Renderer(sim.model, HEIGHT, WIDTH)
    cam = camera(distance=distance)
    head = sim.fr.head if follow else None
    look0 = cam.lookat.copy()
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
            if head is not None:
                # the camera rides with the head: a mated head sits at the dock frame's origin, so its
                # world position is its offset from the mate
                cam.lookat[:] = look0 + sim.data.xpos[head]
            renderer.update_scene(sim.data, cam)
            ffmpeg.stdin.write(renderer.render().tobytes())
    sim.step = filmed
    log = FLOWS[flow](sim, act, **dict(case.args))
    ffmpeg.stdin.close()
    ffmpeg.wait()
    tmp.replace(out)
    j = judge(sim, act)
    return j['verdict'], {**(log or {}), 'max_tilt_deg': j.get('max_tilt_deg')}


def _value(v):
    try:
        return float(v)
    except ValueError:
        return v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('flow')
    ap.add_argument('act')
    ap.add_argument('--dx', type=float, default=0.0)
    ap.add_argument('--dz', type=float, default=0.0)
    ap.add_argument('--zc', type=float)
    ap.add_argument('--card', action='append', default=[], metavar='SECTION__KEY=VALUE',
                    help='a model-card number changed for this run (as atlas cards)')
    ap.add_argument('--follow', action='store_true', help='the camera rides with the head (carries)')
    ap.add_argument('--distance', type=float, default=0.12, help='camera distance (m)')
    ap.add_argument('--speed', type=float, default=1.0)
    ap.add_argument('--out')
    ap.add_argument('--holder', type=int, default=41)
    ap.add_argument('--arg', action='append', default=[], metavar='NAME=VALUE', help="the flow's own arguments")
    ap.add_argument('--holder-cal', metavar='LOCK_X,Z,ZC', help='the holder as saved (default: frames.HOLDERS)')
    a = ap.parse_args()
    out = a.out or f'{a.flow}-{a.act}.mp4'
    card = [(k, _value(v)) for k, v in (c.split('=', 1) for c in a.card)]
    args = [(k, _value(v)) for k, v in (c.split('=', 1) for c in a.arg)]
    if a.holder_cal:
        from dataclasses import replace
        from . import atlas, frames
        x, z, zc = (float(v) for v in a.holder_cal.split(','))
        frames.HOLDERS[a.holder] = atlas.HOLDERS[a.holder] = replace(frames.HOLDERS[a.holder], lock_x=x, z=z, zc=zc)
    verdict, log = render(a.flow, a.act, out, a.speed, a.dx, a.dz, a.zc, card, a.follow, a.distance, a.holder, args)
    print(f'{verdict} {log} -> {out}')


if __name__ == '__main__':
    main()
