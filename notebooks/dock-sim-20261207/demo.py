# Dock sim, 2026-12-07: a demo of the proposed pick and return (lab Tool system: Proposed motion), temporary:
# smooth moves, the switches checked at each step, the unlock ladder only if the key stays shut. Holder 41 (T0,
# a th7 tool without a pen), whose numbers the bench measured: mate X175.5, pick Z7.4, carried Z8.45, switch
# X173.3 (carried). Each pass is logged by the cell (LIT_LOG, logs/limn-cell/sim-demo-*.jsonl).
#
# uv run python notebooks/dock-sim-20261207/demo.py [cycles]      (from the repo root)
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench import Bench, Holder, FRONT_X, Stop  # noqa: E402

TOOL = 41
SWITCH_X = 173.3        # 41's switch, carried at Z8.45 (bench 2026-12-07)
PUSH = 0.3              # a pick pushes this far past the mate before K_LOCK
BOOP = 0.2              # a return goes this far past the switch before K_UNLOCK
OUT_CHECK = 3.0         # mm out slowly after the unlock, then the switch must still read the tool
LADDER = (('back', 0.3, 0.0), ('lift', 0.3, 0.5), ('both', 0.6, 0.8))


def say(msg):
    print(time.strftime('%H:%M:%S'), msg, flush=True)


class Demo(Bench):

    def k_switch(self):
        '''K's switch as the last K macro's QUERY_ENDSTOPS left it: True = triggered (a rack end).'''
        return bool(self.status()['k_switch'])

    def pick(self, h):
        st = self.status()
        assert not st['carried'] and h.tool in st['occupied'], st
        self.to_front(h, h.z)
        if self.k_switch():
            say('K reads open at its end already: no K_UNLOCK')
        else:
            self.gcode('K_UNLOCK')
        self.tare()
        self.log_start(f'demo-pick-{h.tool}')
        self.move_x(h.lock_x - 8.5, 5500)                    # free air: the K pin meets the slot at mate - 6.9
        self.move_x(h.lock_x + PUSH, 600)
        self.gcode('K_LOCK')
        if self.k_switch():
            # the key ran to its end: nothing clamped (the plates weren't mated)
            self.move_x(h.lock_x - 8.5, 300)
            self.log_stop()
            self.gcode('K_UNLOCK')
            raise Stop('pick: K ran to its end (nothing clamped): out, K open, the tool should still be home')
        say('pick: K stopped on the tool (its switch open)')
        self.move_x(h.lock_x, 600)
        self.move_x(h.lock_x - 8.5, 600)                     # out of the holder's magnets and jaws
        self.log_stop()
        after = self.settled(1.0)
        if h.tool in after['occupied']:
            raise Stop(f'pick: the holder still reads the tool ({after})')
        self.carry(h.tool)
        self.move_x(FRONT_X, 3000)
        say(f"pick: the tool on the head, {-(after['grams'] or 0):.0f} g on the cell")

    def put_back(self, h):
        st = self.status()
        assert st['carried'] == h.tool and h.tool not in st['occupied'], st
        self.to_front(h, h.zc)
        self.tare()
        self.log_start(f'demo-return-{h.tool}')
        self.move_x(160.0, 5500)                             # free air: the lip meets the arms at ~162.8
        self.move_x(SWITCH_X - 2.0, 1200)                    # through the lip ride, 20 mm/s
        self.move_x(SWITCH_X + BOOP, 600)
        x = SWITCH_X + BOOP
        s = self.settled()
        while h.tool not in s['occupied'] and x < h.lock_x + 0.5:
            x = round(x + 0.1, 2)                            # the switch not yet: creep (the fallback)
            self.move_x(x, 120)
            s = self.settled()
        if h.tool not in s['occupied']:
            self.move_x(160.0, 600)
            self.log_stop()
            raise Stop(f'return: no switch up to X{x} ({s})')
        say(f'return: the switch reads the tool at X{x}, {s["grams"]:+.0f} g')
        self.gcode('K_UNLOCK IN_HOLDER=1')
        opened = self.k_switch()
        rungs = ['unlock']
        for rung, back, lift in LADDER:
            if opened:
                break
            say(f'return: the key stayed shut: {rung} (back {back}, lift {lift})')
            self.gcode(f'G1 X{x - back:.3f} Z{h.zc + lift:.3f} F120', 'M400', 'G4 P300', 'K_UNLOCK IN_HOLDER=1')
            opened = self.k_switch()
            rungs.append(rung)
        if not opened:
            self.log_stop()
            raise Stop('return: the key never opened: the tool is in its holder, locked to the head; the head stays')
        say(f'return: K open after {" -> ".join(rungs)}')
        self.gcode(f'G1 Z{h.z:.3f} F120', 'M400')            # the empty head rises its sag: down first
        x_now = self.status()['x']
        self.move_x(x_now - OUT_CHECK, 600)
        s = self.settled()
        if h.tool not in s['occupied']:
            self.move_x(x_now, 300)                          # it came along: back in, the key as it is
            self.log_stop()
            self.carry(h.tool)
            raise Stop(f'return: the tool came along ({s}): back in its holder, carried state kept')
        self.move_x(160.0, 1200)
        self.log_stop()
        self.gcode('SAVE_VARIABLE VARIABLE=currently_docked_tool VALUE=0')
        self.move_x(FRONT_X, 3000)
        say(f'return: the tool stayed home ({s["grams"]:+.0f} g with the head 3 mm out, empty)')


def main(cycles=2):
    d = Demo()
    h = Holder.load(d.moon, TOOL)
    st = d.status()
    say(f'{h}; {st}')
    if st['homed'] != 'xyz':
        d.home()
    for i in range(cycles):
        say(f'-- cycle {i + 1} of {cycles}')
        t0 = time.time()
        d.pick(h)
        t1 = time.time()
        d.put_back(h)
        say(f'pick {t1 - t0:.0f} s, return {time.time() - t1:.0f} s')
    d.park()


if __name__ == '__main__':
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 2)
