# uv run python ext/tests/test_docking.py
from fakes import run_tests
from limn.docking import (Docking, DockIO, DockError, Holder, judge, band_centre, lock_x_from, better,
                          CARRIED_MIN, NUDGE)

# Holder 42 on 2026-11-08 (notebooks/dock-cal/data/42-xpf-*, h42u-*): Y56.5 Z8.05 clean to 173,
# the face wall from 173.5; Y55.5 walls at 168.5; Z7.9 a + wall at 173; Z8.5 drags -20..-30.
Y55_5 = [(167.0, 0.2, True), (167.5, 0.0, True), (168.0, 5.9, True), (168.5, 27.3, True), (169.0, 73.2, True)]
Y56_5 = [(170.5, 0.4, True), (171.0, -5.3, True), (172.0, 1.0, True), (173.0, 7.2, True), (173.5, 12.3, True),
         (174.0, 59.9, True)]
Y57_5 = [(167.5, -14.0, True), (168.0, -11.0, True), (168.5, 3.4, True), (169.0, 24.3, True),
         (169.5, 24.8, True), (170.0, 56.4, True)]
Z8_5 = [(167.0, -3.0, True), (167.5, -14.0, True), (168.0, -19.7, True), (168.5, -22.9, True),
        (169.0, -22.3, True)]
KNOCKED = [(167.5, -11.7, True), (168.0, 15.2, True), (168.5, 32.4, True), (170.5, 36.8, False)]


def test_judge_reads_the_approach():
    r = judge(Y56_5)
    assert r['clean_to'] == 173.5 and not r['knocked']
    assert judge(Y55_5)['clean_to'] == 168.0 and judge(Y55_5)['drag'] > 0     # early + wall
    assert judge(Z8_5)['drag'] < -15                                          # pressed down: Z high
    assert judge(KNOCKED)['knocked']


def test_band_centre_is_the_middle_of_the_deep_ones():
    rows = {55.5: judge(Y55_5), 56.0: judge(Y56_5), 56.5: judge(Y56_5), 57.0: judge(Y56_5),
            57.5: judge(Y57_5), 58.0: judge(KNOCKED)}
    assert band_centre(rows) == 56.5
    assert band_centre({55.5: judge(KNOCKED)}) is None


def test_lock_x_is_the_deepest_under_70g_near_the_onset():
    assert lock_x_from(Y56_5) == 174.0          # 60 g at 174, under 70: where holder 42 locked
    rows = [(174.0, 7.2, True), (174.5, 26.8, True), (175.0, -19.1, True), (175.5, -90.0, True)]
    assert lock_x_from(rows) == 175.0
    assert better(judge(Y56_5), judge(Y55_5)) and not better(judge(Y55_5), judge(Y56_5))


def test_lock_x_counts_from_the_wall_not_a_lip_on_the_way_in():
    # 2026-12-06, holder 41 (th7), Y16 Z7.3: a lip at 169.5-170.5, free again, the wall at 174
    rows = [(169.0, 3, True), (169.5, 14, True), (170.0, 19, True), (170.5, 17, True), (171.0, 5, True),
            (171.5, 7, True), (172.0, 3, True), (172.5, 1, True), (173.0, 2, True), (173.5, 3, True),
            (174.0, -30, True), (174.25, -55, True), (174.5, -90, True)]
    assert lock_x_from(rows) == 174.25         # was 171.0: 1.5 past the lip


class SimHolder(DockIO):
    '''One holder, its tool and the head, with the force shapes of 2026-11-08.'''

    def __init__(self, y=56.5, z=8.05, lock_x=174.0, pogo=False, zc_ok=(7.95, 8.25), angle=0.0):
        self.true = (y, z, lock_x)
        self.angle = angle              # the slot turned: its centre at Y = y + angle * (X - lock_x)
        self.pogo, self.zc_ok = pogo, zc_ok
        self.pos = [0.0, 0.0, 9.2]
        self.tare_g, self.on_head, self.grabbed, self.locked = 0.0, False, False, False
        self.ran, self.said = [], []
        self.knock = False
        self.unlocks = None
        self.jam = 0                    # K_UNLOCKs that leave the key shut (held in the plate's dent)
        self.k_was_open = None

    # the force the cell reads, + = nose pushed up
    def _raw(self):
        x, y, z = self.pos
        ty, tz, lx = self.true
        if self.on_head:
            g = -30.0
            if x > lx - 9:
                lo, hi = self.zc_ok
                g += 60 if lo <= z <= hi else (300 if z < lo else -300)      # off the band: over the guards
            return g
        if x < lx - 8:
            return 0.0
        dev = abs(y - (ty + self.angle * (x - lx)))
        if dev > 0.8:
            return 90.0 * (x - (lx - 8))          # early wall
        brush = -250.0 * dev                      # a side wall rubbing: dragged
        if z < tz - 0.1:                    # low: a + wall, the earlier the lower (42: Z7.9 at 173, Z7.5 at 170.5)
            start = lx - 1 - 10 * (tz - z)
            return 100.0 * (x - start) if x > start else 0.0
        face = 0.0 if x <= lx - 0.5 else -60.0 * (x - (lx - 0.5)) / 0.5 - (40.0 if self.pogo and x >= lx else 0.0)
        if z > tz + 0.1:
            return -15.0 - 50 * (z - tz) + face + brush     # pressed down all the way, then the face
        return face + brush

    def move(self, x=None, y=None, z=None, speed=50.0):
        for i, v in enumerate((x, y, z)):
            if v is not None:
                self.pos[i] = v
        if self.grabbed and not self.on_head and self.pos[0] < self.true[2] - 2:
            self.on_head = True             # the grab pulled it out
        if self.on_head and self.unlocks and self.pos[0] >= self.true[2] - 1.0:
            self.on_head, self.grabbed = False, False   # opened on the way in: the holder keeps it

    def position(self):
        return list(self.pos)

    def wait(self):
        pass

    def pause(self, seconds):
        pass

    def grams(self, seconds=0.06):
        return self._raw() - self.tare_g

    def tare(self):
        self.tare_g = self._raw()
        return '1'

    def tool_kind(self):
        return 'passive' if self.pogo else 'none'

    def in_holder(self, tool):
        x, lx = self.pos[0], self.true[2]
        if self.on_head:
            return x >= lx - 1.0
        return not (self.knock and abs(self.pos[1] - self.true[0]) > 1.2)

    def run(self, script):
        self.ran.append(script)
        if script.startswith('K_UNLOCK'):
            self.unlocks = min(2, (self.unlocks or 0) + 1)
        elif script == 'K_LOCK':
            self.unlocks = 0
        x, lx = self.pos[0], self.true[2]
        if script == 'K_LOCK' and abs(x - lx) <= 0.6 and abs(self.pos[1] - self.true[0]) <= 0.8:
            self.grabbed = True
        if script.startswith('K_UNLOCK'):
            self.k_was_open = self.jam <= 0
            if self.jam > 0:
                self.jam -= 1
                self.unlocks = 0
        if script.startswith('K_UNLOCK') and self.k_was_open and self.on_head and x >= lx - 1.0:
            self.on_head, self.grabbed = False, False
        if script in ('G28 X', 'G28 Y'):
            self.pos[0 if script.endswith('X') else 1] = 0.0
        if script == 'G28 Z':
            self.pos[2] = 8.0

    def say(self, msg):
        self.said.append(msg)

    def k_unlocks(self):
        return self.unlocks

    def k_open(self):
        return self.k_was_open


H42 = Holder(42, 125.0, 56.5, 8.05, 49.0, 8.05)


def test_pick_slotted_unlocks_once_locks_twice_second_in_the_air():
    sim = SimHolder()
    locks_at = []
    run = sim.run
    sim.run = lambda script: (locks_at.append(sim.pos[0]) if script == 'K_LOCK' else None, run(script))
    r = Docking(sim).pick(Holder(**{**H42.__dict__}))
    assert r['second'] == 'air' and r['carried_g'] <= -CARRIED_MIN
    assert sim.ran.count('K_UNLOCK') == 1 and sim.ran.count('K_LOCK') == 2
    assert locks_at == [H42.lock_x + 0.3, H42.x]              # the grab, then in the air
    i = sim.ran.index('TOOL_CHANGE_PHASE PHASE=leave')
    assert sim.ran[i + 1:] == ['K_LOCK']


def test_pick_pogo_locks_twice_in_the_holder():
    sim = SimHolder(pogo=True)
    r = Docking(sim).pick(Holder(**{**H42.__dict__}))
    assert r['kind'] == 'passive' and r['second'] == 'holder'
    i = sim.ran.index('TOOL_CHANGE_PHASE PHASE=leave')
    assert sim.ran[:i].count('K_LOCK') == 2


def test_pick_off_in_y_stops_backs_out_and_homes():
    sim = SimHolder(y=58.5)
    try:
        Docking(sim).pick(Holder(**{**H42.__dict__}))
        assert False
    except DockError as e:
        assert 'homed' in str(e)
    homes = [c for c in sim.ran if c.startswith('G28')]
    assert homes == ['G28 Z', 'G28 X', 'G28 Y'] and 'K_LOCK' not in sim.ran   # the safe clearance: Z, X, Y


def test_pick_safe_tries_again_then_motors_off():
    sim = SimHolder(y=58.5)
    try:
        Docking(sim).pick_safe(Holder(**{**H42.__dict__}))
        assert False
    except DockError as e:
        assert 'motors off' in str(e) and '2 tries' in str(e)
    homes = [c for c in sim.ran if c.startswith('G28')]
    assert homes == ['G28 Z', 'G28 X', 'G28 Y'] * 2 + ['G28 Z'] and sim.ran[-1] == 'M84'


def test_pick_safe_puts_a_hanging_tool_back_and_picks_again():
    # 2026-11-17, holder 41: locked in the air, the tool hung tilted, the head read ~0 g
    class Hanging(SimHolder):
        tries = 0

        def grams(self, seconds=0.06):
            if self.on_head and self.tries == 0 and self.pos[0] <= H42.x + 1:
                return 0.0
            return super().grams(seconds)

        def run(self, script):
            super().run(script)
            if script.startswith('K_UNLOCK IN_HOLDER'):
                self.tries += 1
    sim = Hanging()
    r = Docking(sim).pick_safe(Holder(**{**H42.__dict__}))
    assert sim.on_head and r['carried_g'] <= -CARRIED_MIN
    assert 'K_UNLOCK IN_HOLDER=1' in sim.ran and 'M84' not in sim.ran


def test_a_pickup_after_a_return_does_not_unlock_again():
    sim = SimHolder()
    d = Docking(sim)
    d.pick(Holder(**{**H42.__dict__}))
    d.put_back(Holder(**{**H42.__dict__}))
    n = len(sim.ran)
    d.pick(Holder(**{**H42.__dict__}))
    assert 'K_UNLOCK' not in sim.ran[n:] and sim.ran[n:].count('K_LOCK') == 2


def test_return_opens_the_key_at_the_approach_then_goes_in():
    # 2026-12-06 (user): opened inside, the tool had started into the rack, tilted and loaded the key (42, th7)
    sim = SimHolder()
    d = Docking(sim)
    d.pick(Holder(**{**H42.__dict__}))
    n, opened_at = len(sim.ran), []
    run = sim.run
    sim.run = lambda script: (opened_at.append(sim.pos[0]) if script.startswith('K_UNLOCK') else None, run(script))
    r = d.put_back(Holder(**{**H42.__dict__}), open_first=True)
    assert opened_at == [H42.x] and r['unlocked_at'] == H42.x       # once, at the approach point, before going in
    assert r['switch_x'] == 173.0 and r['seat_x'] == H42.lock_x and not sim.on_head     # on to its seat
    assert sim.ran[n:].count('K_UNLOCK IN_HOLDER=1') == 1


def test_a_key_shut_at_the_approach_stops_the_return_before_it_goes_in():
    sim = SimHolder()
    d = Docking(sim)
    d.pick(Holder(**{**H42.__dict__}))
    sim.jam = 99
    try:
        d.put_back(Holder(**{**H42.__dict__}), open_first=True)
        assert False
    except DockError as e:
        assert "won't open at the approach" in str(e)
    assert sim.on_head and sim.pos[0] == H42.x


def test_return_opens_in_the_jaws_then_seats_the_tool():
    # 2026-12-06 (user's CAD): 4.2 mm before the lock X the rack's jaws hold the tool; then on to the seat
    sim = SimHolder()
    d = Docking(sim)
    d.pick(Holder(**{**H42.__dict__}))
    opened_at = []
    run = sim.run
    sim.run = lambda script: (opened_at.append(sim.pos[0]) if script.startswith('K_UNLOCK') else None, run(script))
    r = d.put_back(Holder(**{**H42.__dict__}), unlock_at=4.2)
    assert opened_at == [H42.lock_x - 4.2] * 2 and r['unlocked_at'] == H42.lock_x - 4.2
    assert r['seat_x'] == H42.lock_x and not sim.on_head


def test_return_steps_to_the_switch_then_unlocks_twice():
    sim = SimHolder()
    d = Docking(sim)
    d.pick(Holder(**{**H42.__dict__}))
    r = d.put_back(Holder(**{**H42.__dict__}), open_first=False)
    assert r['switch_x'] == 173.0 and not sim.on_head
    assert sim.ran[-3:-1] == ['K_UNLOCK IN_HOLDER=1', 'K_UNLOCK IN_HOLDER=1']


def test_return_can_open_the_key_once_the_holder_has_the_tool():
    sim = SimHolder()
    d = Docking(sim)
    d.pick(Holder(**{**H42.__dict__}))
    n = len(sim.ran)
    r = d.put_back(Holder(**{**H42.__dict__}), unlock_at=1.5, open_first=False)
    assert sim.ran[n:].count('K_UNLOCK IN_HOLDER=1') == 2 and not sim.on_head
    assert r['unlocked_at'] == H42.lock_x - 1.5 and r['unlocked_at'] < r['switch_x']


def test_return_at_a_wrong_carried_z_raises_with_the_tool_on():
    sim = SimHolder()
    d = Docking(sim)
    d.pick(Holder(**{**H42.__dict__}))
    try:
        d.put_back(Holder(**{**H42.__dict__, 'zc': 7.5}))
        assert False
    except DockError:
        assert sim.on_head and 'G28 X' in sim.ran


def test_a_return_riding_low_goes_again_higher():
    # 2026-11-19: a pen in 45 rode +150..+178 at the check 1.5 mm out, three times: the motors went off
    sim = SimHolder()
    d = Docking(sim)
    d.pick(Holder(**{**H42.__dict__}))
    h = Holder(**{**H42.__dict__, 'zc': 7.8})       # carried Z 0.15 under the band (7.95-8.25)
    r = d.put_back_safe(h)
    assert r['dz'] == 0.2 and not sim.on_head and h.zc == 7.8
    assert any('again at Z8' in m for m in sim.said) and 'M84' not in sim.ran


def test_a_return_that_keeps_failing_leaves_the_tool_on_out_and_homed():
    sim = SimHolder()
    d = Docking(sim)
    d.pick(Holder(**{**H42.__dict__}))
    try:
        d.put_back_safe(Holder(**{**H42.__dict__, 'zc': 7.0}))
        assert False
    except DockError as e:
        assert 'TOOL_HANDOFF' in str(e) and str(e).count('Z7') >= 3
    assert sim.on_head and 'M84' not in sim.ran and sim.ran.count('G28 X') == 3


def test_a_key_held_shut_eases_off_and_opens_again():
    # 2026-11-19: both unlocks left K's switch open, the head pulled the pen back out of 45
    sim = SimHolder()
    d = Docking(sim)
    d.pick(Holder(**{**H42.__dict__}))
    sim.jam = 2
    d.put_back(Holder(**{**H42.__dict__}), open_first=False)
    assert not sim.on_head and any('stayed shut' in m for m in sim.said)


def test_a_key_that_stays_shut_never_leaves_with_the_tool():
    sim = SimHolder()
    d = Docking(sim)
    d.pick(Holder(**{**H42.__dict__}))
    sim.jam = 99
    try:
        d.put_back(Holder(**{**H42.__dict__}), open_first=False)
        assert False
    except DockError as e:
        assert "won't open" in str(e)
    assert sim.on_head and sim.pos[0] > H42.lock_x - 2 and 'TOOL_CHANGE_PHASE PHASE=leave' not in sim.ran[-3:]


def test_from_inside_the_dock_out_along_x_before_any_y_move():
    sim = SimHolder()
    sim.pos = [160.0, 20.0, 7.5]
    moves = []
    move = sim.move
    sim.move = lambda x=None, y=None, z=None, speed=50.0: (moves.append((x, y, z)), move(x, y, z, speed))
    Docking(sim)._to_holder(Holder(**{**H42.__dict__}), 8.05)
    assert moves[0] == (125.0, None, None)
    assert all(m[1] is None for m in moves[:2]) and sim.pos == [125.0, 56.5, 8.05]



def test_t4_next_to_the_key_post_is_reached_low():
    from limn.keyposts import Posts
    posts = Posts()
    sim = SimHolder(y=176.5, z=7.4)
    sim.z_max = posts.z_max
    moves = []
    move = sim.move
    sim.move = lambda x=None, y=None, z=None, speed=50.0: (moves.append(tuple(sim.pos)), move(x, y, z, speed))
    Docking(sim)._to_holder(Holder(45, 125.0, 176.5, 7.4, 50.25, 7.4), 7.4)
    moves.append(tuple(sim.pos))
    assert max(m[2] for m in moves[1:]) == 7.7 and sim.pos == [125.0, 176.5, 7.4]
    for a, b in zip(moves, moves[1:]):
        assert posts.move_error(a, b) is None, (a, b)
    sim.pos = [125.0, 56.5, 8.05]
    Docking(sim)._to_holder(Holder(**{**H42.__dict__}), 8.05)      # the others: SAFE_Z as before
    assert 9.2 in [m[2] for m in moves]

def test_calibrate_finds_the_holder_from_a_rough_guess():
    sim = SimHolder(y=56.5, z=8.05, lock_x=174.0, zc_ok=(8.2, 8.5))
    found = Docking(sim).calibrate(Holder(42, 125.0, 55.5, 8.45, 49.5, 8.45))
    assert abs(found.y - 56.5) <= 0.5, found
    assert abs(found.z - 8.05) <= 0.2, found
    assert abs(found.lock_x - 174.0) <= 0.75, found
    assert 8.2 <= found.zc <= 8.5 and not sim.on_head, found


def test_a_missed_grab_that_reads_heavy_is_not_a_pick():
    # 2026-11-17, holder 41: the grab missed, the head read heavy leaving (dragging), the switch said
    # the tool never left: calibration's proof saved it as picked
    class Missed(SimHolder):
        def run(self, script):
            super().run(script)
            self.grabbed = False

        def grams(self, seconds=0.06):
            return -25.0 if self.pos[0] <= H42.x + 1 else super().grams(seconds)
    sim = Missed()
    try:
        Docking(sim).pick(Holder(**{**H42.__dict__}))
    except DockError as e:
        assert 'not on the head' in str(e)
    else:
        raise AssertionError('a missed grab passed as a pick')


if __name__ == '__main__':
    run_tests(globals())


def test_calibrate_finds_a_turned_holders_angle():
    # 2026-11-17: the holders sit a little turned; straight in, the tool brushes a side wall
    sim = SimHolder(y=56.5, z=8.05, lock_x=174.0, zc_ok=(7.9, 8.6), angle=0.02)
    found = Docking(sim).calibrate(Holder(42, 125.0, 56.5, 8.05, 49.0, 8.05))
    assert found.a == 0.02, found
    assert abs(found.y - 56.5) <= 0.5 and abs(found.lock_x - 174.0) <= 0.75, found


def test_a_turned_holder_is_entered_along_its_angle():
    sim = SimHolder(angle=0.02)
    ys = []
    move = sim.move
    sim.move = lambda x=None, y=None, z=None, speed=50.0: (move(x, y, z, speed), ys.append((sim.pos[0], sim.pos[1], speed)))
    h = Holder(**{**H42.__dict__, 'a': 0.02})
    r = Docking(sim).pick(h)
    assert r['carried_g'] <= -CARRIED_MIN
    deep = [(x, y) for x, y, v in ys if x > h.lock_x - 8 and v != NUDGE]     # the nudge wiggles on purpose
    assert deep and all(abs(y - h.y_at(x)) < 1e-3 for x, y in deep)
