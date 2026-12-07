# Dock sim v2, 2026-12-07: K_UNLOCK on a carried tool in free air, the fact the v1 fit lacked (all its facts
# were holder-loaded). Holder 42 (T1, a th7 tool without a pen; 41 was off the dock). The user: once open, the
# tool holds on the head's magnets and slots.
#   pick    the mate estimate 175.0 (42's switch 172.8 carried + 41's switch-to-mate 2.2; the saved 174.0
#           is short: its pick caught the key part-way), pushed 0.3 in, K_LOCK, out
#   air     over the bed (X125, 42's Y, Z9.2), tared, cell logged: K_UNLOCK, hold, K_LOCK, hold; the cell
#           read at each point (one cycle per call: look before the next)
#   return  the switch-led return at 42's carried Z 9.1, down to its pick Z 8.05 before backing out
# Logs: Pi logs/limn-cell/sim-kfree-*.jsonl; records run-20261207/kfree-*.json.
#
# uv run python notebooks/dock-sim-20261207/kfree.py pick|air|return|park    (from the repo root)
import sys
import time
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench import Bench, Holder, Stop, TRAVEL_Z  # noqa: E402

TOOL = 42
MATE = 175.0
SWITCH_X = 172.8        # 42's switch, carried (bench 12-07)
HOLD = 2500             # ms still after each K move


class KFree(Bench):

    raw = False

    def log_start(self, name):
        self.gcode(f'LIT_LOG START=1 RAW={int(self.raw)} NAME=sim-kfree-{name}')

    def record(self, name, **data):
        if 'log' in data:
            data['log'] = data['log'].replace('sim-', 'sim-kfree-', 1)
        super().record(f'kfree-{name}', **data)

    def air(self, h, tag):
        st = self.status()
        assert st['carried'] == h.tool and h.tool not in st['occupied'], st
        self.to_front(h, TRAVEL_Z)
        self.gcode('G4 P1000')
        self.tare()
        name = f'air-{h.tool}-{tag}'
        self.log_start(name)
        self.gcode('G4 P1500')
        points = {'before': self.status()}
        self.gcode('K_UNLOCK', f'G4 P{HOLD}')
        points['unlocked'] = self.status()
        self.gcode('K_LOCK', f'G4 P{HOLD}')
        points['relocked'] = self.status()
        self.log_stop()
        self.record(name, holder=h.__dict__, points=points, log=f'sim-{name}')
        for k, s in points.items():
            print(f'  {k:9s} {s["grams"]:+7.2f} g  K switch {s["k_switch"]}')


    def ladder_here(self, h, tag, rungs=(('unlock', 0, 0), ('back', 0.3, 0), ('lift', 0.3, 0.5),
                                         ('both', 0.6, 0.8))):
        '''After a return whose key stayed shut and whose tool came back in: the head where unlock() left it
        (the switch + boop, carried, the tool in its holder), back to the carried Z, then the ladder there.'''
        st = self.status()
        assert st['carried'] == h.tool and h.tool in st['occupied'], st
        x0, z = st['x'], h.zc
        name = f'ladder-{h.tool}-z{z:.2f}-{tag}'
        self.log_start(name)
        done, opened = [], False
        for rung, back, lift in rungs:
            self.gcode(f'G1 X{x0 - back:.3f} Z{z + lift:.3f} F120', 'M400', 'G4 P300')
            before = self.status()
            self.gcode('K_UNLOCK IN_HOLDER=1', 'G4 P300')
            after = self.status()
            opened = after['k_switch'] == 1
            done.append({'rung': rung, 'back': back, 'lift': lift, 'before': before, 'after': after,
                         'opened': opened})
            print(f'  {rung}: back {back} lift {lift}: K {"open" if opened else "stuck"}, '
                  f'{before["grams"]:+.1f} -> {after["grams"]:+.1f} g')
            if opened:
                break
        out, stayed = None, False
        if opened:
            self.gcode(f'G1 Z{h.z:.3f} F120', 'M400', 'G4 P300')
            self.move_x(self.status()['x'] - 2.5, 60)
            self.gcode('G4 P500')
            out = self.settled(1.0)
            stayed = h.tool in out['occupied']
            if not stayed:
                self.move_x(x0, 60)
        self.log_stop()
        if stayed:
            self.move_x(160.0, 120)
            self.gcode('SAVE_VARIABLE VARIABLE=currently_docked_tool VALUE=0')
            self.move_x(125.0)
        self.record(name, holder=h.__dict__, x0=x0, z=z, rungs=done, opened=opened, out=out, stayed=stayed,
                    log=f'sim-{name}')
        print(f'  opened {opened}, stayed {stayed}, out {out}')


    def deep(self, h, tag, limit=150):
        '''No K move: the head (carried, the tool in its holder) walks in at the carried Z to the mate,
        drops to the pick Z and backs out 2.5 mm. The tool stays: the key was open (the head's magnets
        alone had carried it off); it comes along: the key is shut.'''
        st = self.status()
        assert st['carried'] == h.tool and st['x'] > 170.0, st      # inside the holder's jaws
        name = f'deep-{h.tool}-{tag}'
        self.log_start(name)
        self.gcode(f'G1 Z{h.zc:.3f} F120', 'M400')
        rows, end = self.walk(st['x'], h.lock_x, 0.1, limit=limit)
        at_deep = self.settled()
        self.gcode(f'G1 Z{h.z:.3f} F120', 'M400', 'G4 P300')
        dropped = self.status()
        self.move_x(at_deep['x'] - 2.5, 60)
        self.gcode('G4 P500')
        out = self.settled(1.0)
        stayed = h.tool in out['occupied']
        self.log_stop()
        if stayed:
            self.move_x(160.0, 120)
            self.gcode('SAVE_VARIABLE VARIABLE=currently_docked_tool VALUE=0')
            self.move_x(125.0)
        self.record(name, holder=h.__dict__, rows=rows, end=end, at_deep=at_deep, dropped=dropped, out=out,
                    stayed=stayed, log=f'sim-{name}')
        print(f'  walk {end} at X{at_deep["x"]} {at_deep["grams"]:+.1f} g; at Z{h.z} {dropped["grams"]:+.1f} g; '
              f'out {out["grams"]:+.1f} g, stayed {stayed}')


def main(step, tag='a'):
    b = KFree()
    h = replace(Holder.load(b.moon, TOOL), lock_x=MATE)
    st = b.status()
    print(h, st)
    if step == 'pick':
        if st['homed'] != 'xyz':
            b.home()
        assert not b.status()['carried']
        b.gcode('K_UNLOCK')                     # empty head: K open before any dock probing
        b.pick(h)
    elif step == 'air':
        b.raw = tag.startswith('raw')
        b.air(h, tag)
    elif step == 'return':
        b.unlock(h, SWITCH_X, z=h.zc, after_z=h.z, tag=f'-{tag}')
    elif step == 'deep':
        b.deep(h, tag)
    elif step == 'ladder':
        b.ladder_here(h, tag)
    elif step == 'park':
        b.park()
    else:
        raise SystemExit(f'unknown step {step}')


if __name__ == '__main__':
    try:
        main(*sys.argv[1:])
    except Stop as e:
        print('STOP:', e)
        sys.exit(1)
