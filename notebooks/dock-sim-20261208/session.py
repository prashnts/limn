# Dock sim live test, 2026-12-08 (lab Sim: Live test plan), session 1 of 3: bench.py's steps with today's
# records in run-20261208 and today's holder numbers. 42's saved calibration is stale (lock X 174.0 short,
# pick Z 8.05 low): the 12-07 night kfree numbers stand in (mate 175.0, pick Z 8.4, carried 9.45) until
# today's approach re-measures them.
#
# Changed from the 12-07 bench after the first try (user, 12-08 11:2x):
#   - X skips steps pushing into the pogo wall (~105-115 g at 41, Z7.4; known, "a feature"): every pass
#     ends with a re-home; a walk stops at 95 g or on a skip (the force falls back 15 g past 80 g)
#   - Z only moves 5 mm further out (X163, was 168): at 168 the head brushed the docked tool
#   - the head's IMU (toolcam_imu, 1 kHz on the camera board) recorded with each pass: does a skip show?
#
# LIMN_PI_SSH=user@host uv run python notebooks/dock-sim-20261208/session.py <step> [holder] [options]
import base64
import json
import threading
import urllib.request
import os
import shlex
import subprocess
import sys
import time
from dataclasses import asdict, replace
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'dock-sim-20261207'))
import bench  # noqa: E402

bench.RUNS = HERE / 'run-20261208'

OVERRIDE = {42: {'lock_x': 175.0, 'z': 8.4, 'zc': 9.45}}
BACKOFF_X = 163.0       # the walks start and end here; Z moves no nearer the dock
CARRIED_TARE_X = 158.0  # a carried tool tares here: at 163 its lip still touched 41's arms (-14 g)
APPROACH_LIMIT_G = 95      # pass 1 at 150 skipped twice, at -107 and -116 g (IMU 2.8, 3.0 g)
IMU_SKIP_G = 1.0           # a pass's IMU peak past this = a skip (normal steps <= 0.46 g)
SKIP_FROM_G = 50        # a skip: past this, the force falls back by SKIP_DROP_G on a step in
SKIP_DROP_G = 15
PICK = {41: (175.1, 7.4), 42: (174.8, 8.4)}     # mate + 0.3 (user 12-08: minimise the skips; 175.5 skipped 3 steps)
PICK_0 = {41: (175.5, 7.4), 42: (175.3, 8.25)}   # (mate + push, pick Z): 41 the 12-07 demo's; 42 kfree's
                                                # 175.3 + today's window centre (8.1 bottom, 8.4 top)
LOUPE_STREAM = 'https://limn.lan.malow.im/loupe/stream.mjpg'   # the loupe over the rack (user 12-08), 30 fps
LOUPE_KEEP = 3                  # every 3rd frame: 10 fps, ~1.1 MB/s
LOUPE_API = os.environ.get('LOUPE_URL', 'https://loupe.lan.malow.im')
# LOUPE_BURST=1: open_near also arms a 120 fps ring burst on the loupe (its RAM), saved at imu_stop:
# frames + frames.csv in /models/loupe (wall_ns = the loupe Pi's NTP clock). LOUPE_ROI=x,y,w,h: the
# slot as fractions of the displayed frame (inside the loupe's centre box for 120 fps, else ~66 fps)
SHOTS = Path.home() / 'limn-shot' / 'dock-20261208'
IMU_AXES = ((1, 1), (0, -1), (2, 1))    # [limn] toolcam_imu_axes: y, -x, z (chip -> machine)

_load = bench.Holder.load.__func__


def load(cls, moon, tool):
    return replace(_load(cls, moon, tool), **OVERRIDE.get(tool, {}))


bench.Holder.load = classmethod(load)


class Session(bench.Bench):

    def gcode(self, *lines, quiet=False):
        super().gcode(*lines, quiet=quiet)
        if any(l.startswith(('K_LOCK', 'K_UNLOCK')) for l in lines):
            # user 12-08: don't leave K on (the macros end with ENABLE=0: check it)
            on = self.moon.query('stepper_enable')['stepper_enable']['steppers'].get('manual_stepper axis_k')
            if on:
                print('  K was left on: off')
                super().gcode('MANUAL_STEPPER STEPPER=axis_k ENABLE=0')

    # -- the head's IMU, through the Pi's plot server -------------------------------------------------

    def _imu(self, path, body=None):
        cmd = 'curl -s -m 30 -X POST -H "Content-Type: application/json" ' \
              f'-d {shlex.quote(json.dumps(body or {}))} localhost:4219/api/toolcam/imu/{path}'
        out = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-i', os.path.expanduser('~/.ssh/claude_id'),
                              os.environ['LIMN_PI_SSH'], cmd], capture_output=True, text=True, timeout=60)
        return json.loads(out.stdout)

    def loupe_start(self, name, keep=None):
        '''Records the loupe's stream (every LOUPE_KEEP-th frame) to ~/limn-shot/dock-20261208/<name>.mjpg, each
        frame's arrival time (the laptop's wall clock) in <name>-frames.json.'''
        SHOTS.mkdir(parents=True, exist_ok=True)
        stop = threading.Event()

        def run():
            times, buf, n = [], b'', 0
            try:
                with urllib.request.urlopen(LOUPE_STREAM, timeout=10) as r, open(SHOTS / f'{name}.mjpg', 'wb') as f:
                    while not stop.is_set():
                        buf += r.read(65536)
                        while True:
                            a = buf.find(b'\xff\xd8')
                            b = buf.find(b'\xff\xd9', a + 2) if a >= 0 else -1
                            if a < 0 or b < 0:
                                break
                            if n % (keep or LOUPE_KEEP) == 0:
                                f.write(buf[a:b + 2])
                                times.append(round(time.time(), 3))
                            n += 1
                            buf = buf[b + 2:]
            except Exception as e:
                times.append(f'error: {e}')
            (SHOTS / f'{name}-frames.json').write_text(json.dumps(times))

        th = threading.Thread(target=run, daemon=True)
        th.start()
        self._loupe = (stop, th)

    def loupe_stop(self):
        if getattr(self, '_loupe', None):
            stop, th = self._loupe
            stop.set()
            th.join(5)
            self._loupe = None

    def _loupe_api(self, path, body, timeout=120):
        r = urllib.request.Request(f'{LOUPE_API}/api/{path}', data=json.dumps(body).encode(), method='POST',
                                   headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(r, timeout=timeout) as f:
            return json.load(f)

    def loupe_burst_start(self, fps=120, seconds=10):
        '''Arms a ring burst: the loupe keeps the last `seconds` at `fps` until loupe_burst_stop (60 s max).
        Its live stream shows only the region meanwhile.'''
        body = {'fps': fps, 'seconds': seconds, 'ring': True, 'max_seconds': 60}
        if os.environ.get('LOUPE_ROI'):
            body['roi'] = [float(v) for v in os.environ['LOUPE_ROI'].split(',')]
        try:
            j = self._loupe_api('burst', body)
        except Exception as e:
            print(f'  loupe burst not armed: {e}')
            return
        p = j.get('progress') or {}
        print(f"  loupe burst armed: {p.get('fps')} fps, {p.get('size')}" + (f" ({j['note']})" if j.get('note') else ''))
        self._burst = j['id']

    def loupe_burst_stop(self, name):
        '''-> run-20261208/<name>-loupe.json: where the frames are (/models/loupe/...), fps, frame count.'''
        if not getattr(self, '_burst', None):
            return None
        self._burst = None
        try:
            j = self._loupe_api('stop', {'wait': True}, timeout=300)
        except Exception as e:
            print(f'  loupe burst lost: {e}')
            return None
        it = j.get('item') or {}
        out = {k: it.get(k) for k in ('id', 'pc_path', 'frames', 'fps', 'seconds', 'size')}
        out['error'] = j.get('error')
        (bench.RUNS / f'{name}-loupe.json').write_text(json.dumps(out, indent=1))
        print(f"  loupe burst: {out['frames']} frames at {out['fps']} fps -> {out['pc_path']}")
        return out

    def imu_start(self):
        self._imu('start', {'max_s': 300})

    def imu_stop(self, name):
        '''-> run-20261208/<name>-imu.npz: t (the Pi's wall clock, as the cell log's `started`), a (n x 3,
        machine axes, g). Align with the cell log: wall = started + (t - monotonic).'''
        self.loupe_stop()
        self.loupe_burst_stop(name)
        out = self._imu('stop')
        raw = np.frombuffer(base64.b64decode(out['data']), '>i2').reshape(-1, 3) / out['per_g']
        a = np.stack([raw[:, k] * s for k, s in IMU_AXES], 1)
        t = out['t0'] + out['dt'] * np.arange(out['n'])
        np.savez_compressed(bench.RUNS / f'{name}-imu.npz', t=t, a=a, meta=json.dumps(out.get('meta')))
        dev = np.linalg.norm(a - np.median(a, 0), axis=1)
        i = int(dev.argmax())
        return {'peak_g': round(float(dev[i]), 3), 't': float(t[i]), 'skip': bool(dev[i] > IMU_SKIP_G),
                'over': int((dev > IMU_SKIP_G).sum())}

    # -- moves ----------------------------------------------------------------------------------------

    def rehome(self):
        '''Out along X to the front, then G28 (Z up first, there): X may have skipped at the wall.'''
        self.move_x(bench.FRONT_X)
        self.gcode('G28')

    def walk(self, x_from, x_to, step, limit=bench.LIMIT_G, until=None, watch=None, skip=False):
        rows = []
        n = max(1, round(abs(x_to - x_from) / step))
        for i in range(1, n + 1):
            x = x_from + (x_to - x_from) * i / n
            self.gcode(f'G1 X{x:.3f} F{bench.CRAWL}', 'M400', quiet=True)
            s = self.settled(bench.SWITCH_SETTLE) if watch else self.status()
            rows.append({'x': round(x, 3), 'g': s['grams'], 'occupied': s['occupied'], 't': round(time.time(), 3)})
            g = s['grams']
            if g is not None and abs(g) > limit:
                print(f'  limit at X{x:.3f}: {g:+.1f} g')
                return rows, 'limit'
            if skip and g is not None and len(rows) > 1 and rows[-2]['g'] is not None:
                before = abs(rows[-2]['g'])
                if before > SKIP_FROM_G and before - abs(g) >= SKIP_DROP_G:
                    print(f'  skip at X{x:.3f}: {rows[-2]["g"]:+.1f} -> {g:+.1f} g')
                    return rows, 'skip'
            if until and until(s):
                return rows, 'until'
        return rows, 'end'

    # -- steps ----------------------------------------------------------------------------------------

    def approach(self, h, dzs=(0.0, 0.3, -0.3, 0.6, -0.6), start=BACKOFF_X, end_x=None, loupe=False):
        '''Empty head, K open, into the seated tool along X at the pick Z and around it, each pass to the
        mate, 150 g or a skip, then back out and re-home.'''
        st = self.status()
        assert not st['carried'] and h.tool in st['occupied'], st
        assert st['homed'] == 'xyz', st
        passes = []
        capped = end_x is not None
        end_x = h.lock_x if end_x is None else end_x
        for dz in dzs:
            z = h.z + dz
            self.to_front(h, z)
            self.move_x(start)
            self.tare()
            name = f'approach-{h.tool}-z{z:.2f}'
            self.log_start(name)
            self.imu_start()
            if loupe:
                self.loupe_start(name)
            self.move_x(h.lock_x - 6.5, bench.CRAWL)
            rows, end = self.walk(h.lock_x - 6.5, end_x, 0.1, limit=APPROACH_LIMIT_G, skip=True)
            self.gcode('G4 P500')
            self.move_x(start, bench.CRAWL)
            imu = self.imu_stop(name)
            self.loupe_stop()
            self.log_stop()
            self.rehome()
            imu['near_x'] = min(rows, key=lambda r: abs(r['t'] - imu['t']))['x']
            passes.append({'dz': dz, 'z': z, 'end': end, 'rows': rows, 'log': f'sim-{name}', 'imu': imu})
            print(f'  dz {dz:+.1f}: {end} at X{rows[-1]["x"]} {rows[-1]["g"]:+.1f} g; IMU peak {imu["peak_g"]} g'
                  f' near X{imu["near_x"]}' + (' SKIP' if imu['skip'] else ''))
            self.record(f'approach-{h.tool}', holder=asdict(h), passes=passes, done=False)
            if len(passes) == 1 and end == 'limit' and not capped and rows[-1]['x'] >= h.lock_x - 1.5 \
                    and rows[-1]['g'] < 0:      # the wall pushes (-); a slot arm lifts (+): 43 at 7.8, +102 g
                # off Z the pin rides a slot arm and the cell reads its lift, not the wall's push in X (41:
                # Z7.1/6.8 skipped at +23/+79 g): no further than the centre pass's limit
                end_x = min(h.lock_x, rows[-1]['x'] + 0.1)
                print(f'  the other passes end at X{end_x:.1f}')
        self.record(f'approach-{h.tool}', holder=asdict(h), passes=passes, done=True)


    def k_switch(self):
        '''K's switch as the last K macro's QUERY_ENDSTOPS left it: True = triggered (a rack end).'''
        return bool(self.status()['k_switch'])

    def pick(self, h):
        '''The proposed pick, smooth: in at the pick Z at 10 mm/s to the mate + push (X may skip at the wall:
        the soft stop), K_LOCK, K's switch open = stopped on the tool, out; then re-home with the tool on.'''
        st = self.status()
        assert not st['carried'] and h.tool in st['occupied'] and st['homed'] == 'xyz', st
        x, z = PICK[h.tool]
        self.to_front(h, z)
        if not self.k_switch():
            self.gcode('K_UNLOCK')
        self.move_x(BACKOFF_X)
        self.tare()
        name = f'pick-{h.tool}'
        self.log_start(name)
        self.imu_start()
        self.loupe_start(name)
        self.move_x(h.lock_x - 8.5)
        self.move_x(x, 600)
        self.gcode('G4 P400', 'K_LOCK', 'G4 P400')
        locked = self.status()
        if locked['k_switch']:
            self.move_x(BACKOFF_X, 300)
            imu = self.imu_stop(name)
            self.log_stop()
            self.gcode('K_UNLOCK')
            self.rehome()
            self.record(name, holder=asdict(h), x=x, z=z, locked=locked, imu=imu, picked=False)
            raise bench.Stop(f'pick {h.tool}: K ran to its end (nothing clamped): out, K open, re-homed')
        self.move_x(h.lock_x, 600)
        self.move_x(BACKOFF_X, 600)
        self.gcode('G4 P800')
        after = self.settled(1.0)
        imu = self.imu_stop(name)
        self.log_stop()
        picked = h.tool not in after['occupied']
        self.record(name, holder=asdict(h), x=x, z=z, locked=locked, after=after, imu=imu, picked=picked,
                    log=f'sim-{name}')
        if not picked:
            raise bench.Stop(f'pick {h.tool}: the holder still reads the tool ({after}): head at X{BACKOFF_X}')
        self.carry(h.tool)
        self.move_x(bench.FRONT_X)
        self.gcode('K_LOCK', 'G4 P300')     # lock 2 in free air (docking.py TOOL_PICK, no pogo; user 12-08: 42's
        k2 = self.status()                  # pick held badly with lock 1 only)
        self.record(name, holder=asdict(h), x=x, z=z, locked=locked, after=after, imu=imu, picked=picked,
                    log=f'sim-{name}', lock2=k2)
        if k2['k_switch']:
            raise bench.Stop(f'pick {h.tool}: lock 2 ran K to its end (nothing clamped?): head at X125, look')
        self.rehome()
        print(f"  picked: K stopped on the tool (lock 2 too), {-(after['grams'] or 0):.1f} g carried; IMU peak {imu['peak_g']} g"
              + (' (skip)' if imu['skip'] else ''))

    def ride(self, h, z=None):
        '''Carried and locked, at the carried Z: in through the lip ride (0.2 mm steps), then 0.1 mm steps with the
        holder's switch read from 4 mm before the mate, on to 95 g (the push-back ramp), back out.'''
        st = self.status()
        assert st['carried'] == h.tool and h.tool not in st['occupied'] and st['homed'] == 'xyz', st
        z = h.zc if z is None else z
        self.to_front(h, z)
        self.move_x(CARRIED_TARE_X)
        self.tare()
        self.move_x(BACKOFF_X, bench.CRAWL)
        name = f'ride-{h.tool}-z{z:.2f}'
        self.log_start(name)
        self.imu_start()
        self.loupe_start(name)
        rows, end = self.walk(BACKOFF_X, h.lock_x - 4.0, 0.2, limit=APPROACH_LIMIT_G, skip=True)
        if end == 'end':
            more, end = self.walk(h.lock_x - 4.0, h.lock_x + 0.3, 0.1, limit=APPROACH_LIMIT_G, skip=True, watch=True)
            rows += more
        self.gcode('G4 P400')
        self.move_x(BACKOFF_X, bench.CRAWL)
        after = self.settled(1.0)
        imu = self.imu_stop(name)
        self.log_stop()
        on = [r['x'] for r in rows if h.tool in r['occupied']]
        imu['near_x'] = min(rows, key=lambda r: abs(r['t'] - imu['t']))['x']
        self.record(name, holder=asdict(h), z=z, end=end, rows=rows, after=after, imu=imu, switch_x=on[0] if on else None,
                    log=f'sim-{name}')
        if h.tool in after['occupied']:
            raise bench.Stop(f'ride {h.tool}: the tool stayed in the holder ({after}): head at X{BACKOFF_X}')
        self.carry(h.tool)
        self.move_x(bench.FRONT_X)
        peak = max(rows, key=lambda r: abs(r['g'] or 0))
        print(f"  ride Z{z:.2f}: {end} at X{rows[-1]['x']} {rows[-1]['g']:+.1f} g, switch at X{on[0] if on else None},"
              f" peak {peak['g']:+.1f} g at X{peak['x']}; IMU peak {imu['peak_g']} g near X{imu['near_x']}"
              + (' SKIP' if imu['skip'] else ''))

    def open_near(self, h, mate, zc=None, before=14.0, into='switch', boop=0.2, tag='a', drop_z=True, out_f=600, in_f=600):
        '''Flow A (sim open_near): carried at the carried Z, K_UNLOCK in free air `before` mm before the mate
        (K's switch triggered = open, the tool on the head's magnets), smooth in to the switch + boop (or the
        mate), down to the pick Z, out 3 mm: the holder's switch must still read the tool. A tool that comes
        along or falls: stop, ask.'''
        st = self.status()
        assert st['carried'] == h.tool and h.tool not in st['occupied'] and st['homed'] == 'xyz', st
        z = h.zc if zc is None else zc
        open_x = mate - before
        target = mate - 2.2 + boop if into == 'switch' else mate
        self.to_front(h, z)
        self.move_x(open_x - 6.0)
        self.move_x(open_x, 1200)
        self.tare()
        name = f'open_near-{h.tool}-z{z:.2f}-{tag}'
        self.gcode(f'LIT_LOG START=1 RAW=1 NAME=sim-{name}')     # raw 600/s: the magnets' pull-in
        self.imu_start()
        self.loupe_start(name, keep=1)   # every frame (user 12-08: the pull-in is fast)
        if os.environ.get('LOUPE_BURST'):
            self.loupe_burst_start()
        self.gcode('G4 P200', 'K_UNLOCK', 'G4 P500')
        at_open = self.settled(0.4)
        log = {'mate': mate, 'open_x': open_x, 'target': target, 'z': z, 'pick_z': h.z,
               'opened': bool(at_open['k_switch']), 'open_g': at_open['grams']}
        print(f"  K_UNLOCK at X{open_x}: K switch {'triggered (open)' if log['opened'] else 'open (still shut)'},"
              f" {at_open['grams']:+.1f} g")
        if at_open['grams'] is not None and at_open['grams'] > 15:
            imu = self.imu_stop(name)
            self.log_stop()
            self.record(name, holder=asdict(h), log=log, imu=imu)
            raise bench.Stop(f'open_near {h.tool}: the cell lost {at_open["grams"]:+.1f} g at the open: tool fallen?')
        if not log['opened']:
            imu = self.imu_stop(name)
            self.log_stop()
            self.record(name, holder=asdict(h), log=log, imu=imu)
            raise bench.Stop(f'open_near {h.tool}: K stayed shut in free air (tool still locked on the head)')
        self.move_x(target - 2.0, 1200)
        self.move_x(target, in_f)
        s = self.settled(0.4)
        log.update(switch=h.tool in s['occupied'], in_g=s['grams'], in_f=in_f)
        if drop_z:      # run a; user 12-08: unnecessary (the way in, sag + the rack aligning the tool: expected)
            self.gcode(f'G1 Z{h.z:.3f} F120', 'M400')
        log['drop_z'] = drop_z
        self.move_x(target - 3.0, out_f)
        s = self.settled(0.6)
        log.update(stayed=h.tool in s['occupied'], out_g=s['grams'])
        self.move_x(BACKOFF_X, 600)
        imu = self.imu_stop(name)
        self.log_stop()
        end = self.settled(0.6)
        log['end'] = end
        self.record(name, holder=asdict(h), log=log, imu=imu, log_name=f'sim-{name}')
        print(f"  in to X{target}: switch {log['switch']}, {log['in_g']:+.1f} g; pick Z, out 3: stayed {log['stayed']},"
              f" {log['out_g']:+.1f} g; IMU peak {imu['peak_g']} g" + (' SKIP' if imu['skip'] else ''))
        if not log['stayed'] or h.tool not in end['occupied']:
            self.carry(h.tool)
            raise bench.Stop(f'open_near {h.tool}: the holder lost the tool on the way out ({end}): head at X{BACKOFF_X}')
        self.gcode('SAVE_VARIABLE VARIABLE=currently_docked_tool VALUE=0')
        self.rehome()   # the lip's knock reads like a skip on the IMU (2.7 g): re-home after every return
        return log

bench.Bench = Session

if __name__ == '__main__':
    bench.main()
