# Dock sim, 2026-12-07: measurements on the machine that pin the sim's unknowns, and the first try of a
# return led by the holder's switch. Only holders 41 (T0) and 42 (T1), whose th7 tools carry no pen.
#
# Near the dock the head walks in small steps and reads the cell after each (docking.py's crawl): LIT's own
# guards can't take these forces (LIT_GUARD only acts under crash_g, 150 g, and GUARDED_MOVE only trips on
# a rising force, while pushes into the dock read negative). Steps only while the tool sits in its holder
# or is locked on the head; after an unlock the head backs out in one slow move, a few mm, still inside
# the holder's jaws, and judges by the switch and the cell before going further: a tool that came along
# goes straight back in. Every pass is logged by the cell (LIT_LOG, 100/s, with where the toolhead was).
#
# Dock paths as the macros take them: Z9.2 at X125, the holder's Y, its Z, then in and out along X only.
#
# uv run python notebooks/dock-sim-20261207/bench.py <step> [holder] [options]   (from the repo root)
#   status | home | k-open | approach | pick | ride | switch | unlock | park
import argparse
import json
import sys
import time
from dataclasses import dataclass, asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from plot.live import Moonraker  # noqa: E402

URL = 'https://limn.lan.malow.im'
RUNS = Path(__file__).resolve().parent / 'run-20261207'

TRAVEL_Z = 9.2          # the macros' travel height in front of the dock
FRONT_X = 125.0         # where every dock path starts and ends
FAST = 3000             # mm/min up to the start of a walk, in free air
CRAWL = 120             # mm/min, 2 mm/s: each step of a walk, and the pull-out after an unlock
LIMIT_G = 260           # a walk stops past this, either sign (12-06: seat -217 g, lock -240 g)
RIDE_LIMIT_G = 150      # a carried tool walking into its holder (12-06: +93 g riding at 42's pick Z)
OUT_AFTER_UNLOCK = 2.5  # mm the head backs out after an unlock before it judges: still inside the jaws
SWITCH_SETTLE = 0.6     # s: the holders are polled every 0.2 s and need two equal reads


@dataclass
class Holder:
    '''One holder's saved calibration (dock_holders), machine mm.'''
    tool: int
    y: float
    z: float            # where an empty head picks
    zc: float           # where a carried tool goes back in
    lock_x: float       # where the plates mate

    @classmethod
    def load(cls, moon, tool):
        cal = moon.query('save_variables')['save_variables']['variables']['dock_holders'][str(tool)]
        return cls(tool, cal['y'], cal['z'], cal.get('zc', cal['z']), cal['x'] + cal['dx'])


class Stop(Exception):
    pass


class Bench:

    def __init__(self, url=URL):
        self.moon = Moonraker(url)
        RUNS.mkdir(parents=True, exist_ok=True)

    # -- the machine ------------------------------------------------------------------------------------

    def gcode(self, *lines, quiet=False):
        script = '\n'.join(lines)
        if not quiet:
            print('>', script.replace('\n', ' | '))
        self.moon.run(script)

    def status(self):
        s = self.moon.query('limn', 'toolhead=position,homed_axes', 'save_variables', 'query_endstops')
        limn = s['limn']
        return {'grams': (limn.get('lit') or {}).get('grams'),
                'occupied': sorted((limn.get('tool_holder') or {}).get('occupied') or []),
                'x': round(s['toolhead']['position'][0], 3), 'z': round(s['toolhead']['position'][2], 3),
                'homed': s['toolhead']['homed_axes'],
                'carried': s['save_variables']['variables'].get('currently_docked_tool'),
                'k_switch': s['query_endstops']['last_query'].get('manual_stepper axis_k')}

    def settled(self, seconds=SWITCH_SETTLE):
        time.sleep(seconds)
        return self.status()

    def log_start(self, name):
        self.gcode(f'LIT_LOG START=1 NAME=sim-{name}')

    def log_stop(self):
        self.gcode('LIT_LOG START=0')

    def record(self, name, **data):
        data['at'] = time.strftime('%Y-%m-%d %H:%M:%S')
        (RUNS / f'{name}.json').write_text(json.dumps(data, indent=1))
        print('saved', name)

    # -- moves ------------------------------------------------------------------------------------------

    def to_front(self, h, z):
        '''In front of the holder at Z, along the macros' path.'''
        self.gcode('G90', f'G1 Z{TRAVEL_Z} F600', f'G1 X{FRONT_X} F6000', f'G1 Y{h.y} F6000',
                   f'G1 Z{z:.3f} F600', 'M400')

    def move_x(self, x, speed=FAST):
        self.gcode(f'G1 X{x:.3f} F{speed}', 'M400')

    def tare(self):
        self.gcode('M400', 'G4 P400', 'LIT_TARE')

    def carry(self, tool):
        '''The ext takes a tool its holder's switch saw as returned by hand (currently_docked_tool 0): say
        again it is on the head once it came back out with it.'''
        self.gcode(f'SAVE_VARIABLE VARIABLE=currently_docked_tool VALUE={tool}')

    def walk(self, x_from, x_to, step, limit=LIMIT_G, until=None, watch=None):
        '''In steps from x_from to x_to, the cell read after each: stops past `limit` g (either sign) or
        once until(status) holds. -> the rows [{x, g, ...}] and why it ended ('end', 'limit', 'until').'''
        rows = []
        n = max(1, round(abs(x_to - x_from) / step))
        for i in range(1, n + 1):
            x = x_from + (x_to - x_from) * i / n
            self.gcode(f'G1 X{x:.3f} F{CRAWL}', 'M400', quiet=True)
            s = self.settled(SWITCH_SETTLE) if watch else self.status()
            rows.append({'x': round(x, 3), 'g': s['grams'], 'occupied': s['occupied']})
            if s['grams'] is not None and abs(s['grams']) > limit:
                print(f'  limit at X{x:.3f}: {s["grams"]:+.1f} g')
                return rows, 'limit'
            if until and until(s):
                return rows, 'until'
        return rows, 'end'

    # -- steps --------------------------------------------------------------------------------------------

    def home(self):
        self.gcode('G28')
        print(self.status())

    def k_open(self):
        '''K's state is unknown after a restart: one unlock with the head empty (K's switch is reported).'''
        st = self.status()
        assert not st['carried'], f"a tool is carried ({st['carried']}): K_UNLOCK would drop it"
        self.gcode('K_UNLOCK')
        self.record('k-open', status=self.settled())

    def approach(self, h, dzs=(0.0, 0.3, -0.3, 0.6, -0.6), start=168.0):
        '''Empty head, K open, into the seated tool along X at the pick Z and around it: the pogo wall,
        the plates' mate, the lock pin on the keyhole's edge when Z is off. Each pass walks to the mate
        (stopped by the limit), backs out, and is logged.'''
        st = self.status()
        assert not st['carried'] and h.tool in st['occupied'], st
        passes = []
        for dz in dzs:
            z = h.z + dz
            self.to_front(h, z)
            self.move_x(start)
            self.tare()
            name = f'approach-{h.tool}-z{z:.2f}'
            self.log_start(name)
            self.move_x(h.lock_x - 6.5, CRAWL)
            rows, end = self.walk(h.lock_x - 6.5, h.lock_x, 0.1)
            self.gcode('G4 P500')
            self.move_x(start, CRAWL)
            self.log_stop()
            passes.append({'dz': dz, 'z': z, 'end': end, 'rows': rows, 'log': f'sim-{name}'})
            print(f'  dz {dz:+.1f}: {end} at X{rows[-1]["x"]} {rows[-1]["g"]:+.1f} g')
        self.move_x(FRONT_X)
        self.record(f'approach-{h.tool}', holder=asdict(h), passes=passes)

    def pick(self, h, push=0.3, out_to=165.0):
        '''A pick as the macros do it, logged from the approach to the tool clear of its holder: the mate,
        K_LOCK pushed `push` in, the pull out of the holder's magnets and jaws (one slow move).'''
        st = self.status()
        assert not st['carried'] and h.tool in st['occupied'], st
        self.to_front(h, h.z)
        self.move_x(166.0)
        self.tare()
        self.log_start(f'pick-{h.tool}')
        self.move_x(h.lock_x - 3.0, CRAWL)
        rows, end = self.walk(h.lock_x - 3.0, h.lock_x + push, 0.1)
        if end == 'limit':
            self.move_x(166.0, CRAWL)
            self.log_stop()
            raise Stop(f'pick {h.tool}: stopped at X{rows[-1]["x"]} {rows[-1]["g"]:+.1f} g')
        self.gcode('G4 P400', 'K_LOCK', 'G4 P400')
        locked = self.status()
        self.move_x(h.lock_x, CRAWL)
        self.move_x(out_to, CRAWL)
        self.gcode('G4 P800')
        self.log_stop()
        after = self.settled(1.0)
        picked = h.tool not in after['occupied']
        if picked:
            self.gcode(f'SAVE_VARIABLE VARIABLE=currently_docked_tool VALUE={h.tool}')
        self.move_x(FRONT_X)
        self.record(f'pick-{h.tool}', holder=asdict(h), rows=rows, locked=locked, after=after, picked=picked,
                    log=f'sim-pick-{h.tool}')
        print(f'  picked {picked}, the tool weighs {-(after["grams"] or 0):.1f} g on the cell')
        return picked

    def ride(self, h, dzs=(0.0, -0.3, -0.6, 0.3), start=150.0, short=1.0):
        '''Carried and locked, into the holder at the carried Z and around it, up to `short` mm before the
        mate and back: the force of the tool riding the rack's lip and jaws, against Z.'''
        st = self.status()
        assert st['carried'] == h.tool and h.tool not in st['occupied'], st
        passes = []
        for dz in dzs:
            z = h.zc + dz
            self.to_front(h, z)
            self.move_x(start)
            self.tare()
            name = f'ride-{h.tool}-z{z:.2f}'
            self.log_start(name)
            rows, end = self.walk(start, h.lock_x - short, 0.2, limit=RIDE_LIMIT_G)
            self.gcode('G4 P400')
            self.move_x(start, CRAWL)
            self.log_stop()
            passes.append({'dz': dz, 'z': z, 'end': end, 'rows': rows, 'log': f'sim-{name}'})
            peak = max(rows, key=lambda r: abs(r['g'] or 0))
            print(f'  dz {dz:+.1f}: {end}, peak {peak["g"]:+.1f} g at X{peak["x"]}')
        self.move_x(FRONT_X)
        self.record(f'ride-{h.tool}', holder=asdict(h), passes=passes)

    def switch(self, h, z=None, ahead=3.0, past=0.8, step=0.1):
        '''Carried and locked, at Z (the carried Z by default): steps in from `ahead` mm before the mate
        until the holder's switch reads the tool (at most `past` mm past the mate). -> the X where it
        turned on.'''
        st = self.status()
        assert st['carried'] == h.tool, st
        z = h.zc if z is None else z
        self.to_front(h, z)
        self.move_x(160.0)
        self.tare()
        self.log_start(f'switch-{h.tool}-z{z:.2f}')
        self.move_x(h.lock_x - ahead, CRAWL)
        rows, end = self.walk(h.lock_x - ahead, h.lock_x + past, step, watch=True,
                              until=lambda s: h.tool in s['occupied'])
        on_at = rows[-1]['x'] if end == 'until' else None
        self.gcode('G4 P400')
        self.move_x(160.0, CRAWL)
        self.log_stop()
        self.carry(h.tool)
        self.move_x(FRONT_X)
        self.record(f'switch-{h.tool}-z{z:.2f}', holder=asdict(h), z=z, on_at=on_at, end=end, rows=rows)
        print(f'  switch on at X{on_at} ({end})')
        return on_at

    def unlock(self, h, switch_x, back=0.0, boop=0.2, z=None, lift=0.0, after_z=None, tag=''):
        '''The switch-led return: carried and locked, in at Z to the switch (+boop), back off `back` mm,
        lift `lift` mm, K_UNLOCK in the holder, out OUT_AFTER_UNLOCK mm in one slow move, then judge by
        the switch and the cell: the tool stayed (head empty) or came along (back in to the switch).
        after_z: the Z the head drops to once open, before it backs out (the empty head rises by the
        carried tool's sag: at the carried Z its K pin drags the slot's top edge).'''
        st = self.status()
        assert st['carried'] == h.tool and h.tool not in st['occupied'], st
        z = h.zc if z is None else z
        self.to_front(h, z)
        self.move_x(160.0)
        self.tare()
        name = f'unlock-{h.tool}-b{back:.1f}-l{lift:.1f}{tag}'
        self.log_start(name)
        self.move_x(switch_x - 2.5, CRAWL)
        rows, end = self.walk(switch_x - 2.5, switch_x + 1.0, 0.1, limit=LIMIT_G, watch=True,
                              until=lambda s: h.tool in s['occupied'])
        if end == 'until' and boop:
            switch_x = rows[-1]['x']
            self.move_x(switch_x + boop, CRAWL)
        else:
            switch_x = rows[-1]['x'] - boop
        at_switch = self.settled()
        if end == 'limit' or h.tool not in at_switch['occupied']:
            self.move_x(160.0, CRAWL)
            self.log_stop()
            raise Stop(f'unlock {h.tool}: no switch at X{switch_x + boop:.2f} ({end}, {at_switch})')
        if back:
            self.move_x(switch_x + boop - back, CRAWL)
        if lift:
            self.gcode(f'G1 Z{z + lift:.3f} F120', 'M400')
        before = self.status()
        self.gcode('G4 P300', 'K_UNLOCK IN_HOLDER=1', 'G4 P300')
        unlocked = self.status()
        if after_z is not None:
            self.gcode(f'G1 Z{after_z:.3f} F120', 'M400', 'G4 P300')
        self.move_x(switch_x + boop - back - OUT_AFTER_UNLOCK, CRAWL // 2)
        self.gcode('G4 P500')
        out = self.settled(1.0)
        stayed = h.tool in out['occupied']
        back_in = None
        if stayed:
            self.move_x(160.0, CRAWL)
        else:
            # it came along (or hangs): straight back in to the switch, the key as it is
            self.move_x(switch_x + boop, CRAWL // 2)
            back_in = self.settled(1.0)
        self.log_stop()
        if not stayed:
            self.carry(h.tool)
        if stayed:
            self.gcode('SAVE_VARIABLE VARIABLE=currently_docked_tool VALUE=0')
            self.move_x(FRONT_X)
        self.record(name, holder=asdict(h), switch_x=switch_x, back=back, boop=boop, lift=lift, z=z,
                    after_z=after_z, rows=rows, at_switch=at_switch, before_unlock=before, unlocked=unlocked, out=out,
                    stayed=stayed, back_in=back_in, log=f'sim-{name}')
        print(f'  stayed {stayed}; cell {before["grams"]} -> {unlocked["grams"]} -> {out["grams"]} g')
        return stayed

    def ladder(self, h, z=None, boop=0.2, tries=(('unlock', 0, 0), ('back', 0.3, 0), ('lift', 0.3, 0.5),
                                                  ('both', 0.6, 0.8)), tag=''):
        '''The switch-led return with its recovery ladder: carried and locked, in at Z until the holder's
        switch reads the tool, `boop` further, K_UNLOCK; K's switch after it says if the key reached its
        unlock end (triggered) or stopped on the way (open: the cam held by a loaded tool). Stuck: the next
        rung (back off, lift, both; mm from the switch point and from Z) and K_UNLOCK again. Open: down to
        the pick Z, out OUT_AFTER_UNLOCK mm, the holder's switch says if the tool stayed.'''
        st = self.status()
        assert st['carried'] == h.tool and h.tool not in st['occupied'], st
        z = h.zc if z is None else z
        self.to_front(h, z)
        self.move_x(160.0)
        self.tare()
        name = f'ladder-{h.tool}-z{z:.2f}{tag}'
        self.log_start(name)
        self.move_x(h.lock_x - 5.0, CRAWL)
        rows, end = self.walk(h.lock_x - 5.0, h.lock_x + 1.0, 0.1, limit=LIMIT_G, watch=True,
                              until=lambda s: h.tool in s['occupied'])
        if end != 'until':
            self.move_x(160.0, CRAWL)
            self.log_stop()
            raise Stop(f'ladder {h.tool}: no switch ({end}, {rows[-1]})')
        switch_x = rows[-1]['x']
        rungs = []
        opened = False
        for rung, back, lift in tries:
            self.gcode(f'G1 X{switch_x + boop - back:.3f} Z{z + lift:.3f} F120', 'M400', 'G4 P300')
            before = self.status()
            self.gcode('K_UNLOCK IN_HOLDER=1', 'G4 P300')
            after = self.status()
            opened = after['k_switch'] == 1
            rungs.append({'rung': rung, 'back': back, 'lift': lift, 'before': before, 'after': after,
                          'opened': opened})
            print(f'  {rung}: back {back} lift {lift}: K {"open (unlock end)" if opened else "stuck"}, '
                  f'{before["grams"]} -> {after["grams"]} g')
            if opened:
                break
        stayed = False
        out = None
        if opened:
            self.gcode(f'G1 Z{h.z:.3f} F120', 'M400', 'G4 P300')
            self.move_x(self.status()['x'] - OUT_AFTER_UNLOCK, CRAWL // 2)
            self.gcode('G4 P500')
            out = self.settled(1.0)
            stayed = h.tool in out['occupied']
        if stayed:
            self.move_x(160.0, CRAWL)
        else:
            self.move_x(switch_x + boop, CRAWL // 2)
        self.log_stop()
        if stayed:
            self.gcode('SAVE_VARIABLE VARIABLE=currently_docked_tool VALUE=0')
            self.move_x(FRONT_X)
        else:
            self.carry(h.tool)
        self.record(name, holder=asdict(h), z=z, boop=boop, switch_x=switch_x, rows=rows, rungs=rungs,
                    opened=opened, out=out, stayed=stayed, log=f'sim-{name}')
        print(f'  switch X{switch_x}, opened {opened}, stayed {stayed}')
        return stayed

    def park(self):
        self.gcode('G90', f'G1 Z{TRAVEL_Z} F600', f'G1 X{FRONT_X} F6000', 'G1 X60 Y90 F6000', 'M400')
        print(self.status())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('step')
    ap.add_argument('holder', nargs='?', type=int, default=41)
    ap.add_argument('--dz', type=float, nargs='*')
    ap.add_argument('--back', type=float, default=0.0)
    ap.add_argument('--lift', type=float, default=0.0)
    ap.add_argument('--boop', type=float, default=0.2)
    ap.add_argument('--z', type=float)
    ap.add_argument('--switch-x', type=float)
    ap.add_argument('--tag', default='')
    ap.add_argument('--after-z', type=float)
    a = ap.parse_args()
    b = Bench()
    h = Holder.load(b.moon, a.holder)
    print(h)
    steps = {
        'status': lambda: print(b.status()),
        'home': b.home,
        'k-open': b.k_open,
        'approach': lambda: b.approach(h, a.dz) if a.dz else b.approach(h),
        'pick': lambda: b.pick(h),
        'ride': lambda: b.ride(h, a.dz) if a.dz else b.ride(h),
        'switch': lambda: b.switch(h, z=a.z),
        'unlock': lambda: b.unlock(h, a.switch_x, back=a.back, boop=a.boop, z=a.z, lift=a.lift,
                                   after_z=a.after_z, tag=a.tag),
        'ladder': lambda: b.ladder(h, z=a.z, boop=a.boop, tag=a.tag),
        'park': b.park,
    }
    if a.step not in steps:
        sys.exit(f'unknown step {a.step}: {", ".join(steps)}')
    steps[a.step]()


if __name__ == '__main__':
    main()
