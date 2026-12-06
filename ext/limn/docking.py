# Limn - docking with the head's load cell: force-guarded moves into a holder, the two-stage lock
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# From the 2026-11-08 runs (notebooks/dock-cal): the empty head going into a holder reads the force
# on LIT, + = the nose pushed up. Clean to the tool's face, then a wall. Off in Z: an early + wall
# (low) or a steady - drag (high); off in Y: an early wall, or the tool lifted off its switch.
#
# Pickup: K open (once, 2026-11-17: twice was no use), in, the nudge, lock 1 = the grab. (An edge
# lock 2 mm out, between the walls, was tried on 41 on 2026-11-17: it hung tilted 4 picks out of 4;
# the holders sit at an angle to X, the brushing is heard: the dock plate's screws first.) Then lock 2 turns the key on:
# a slotted tool in the air (magnets seat it on the kinematics), a pogo tool (TOOL_ID to GND through
# a resistor) still in the holder, leaning in, or the pogos twist it around the key. Return: in at the carried
# Z, locked, K open at unlock_at mm before the lock X (4.2 from 2026-12-06, the user's CAD: the rack's jaws hold
# the tool there, it can't fall; at 3 the th7 tool had started tilting onto the key and it wouldn't open), on to
# the switch and the seat (the lock X), out. open_first (K open at the approach, the head's magnets alone carry
# it in) dropped a th7 tool the same day: top heavy, shaken off by the guarded steps.
#
# Moves go to (holder x, holder y) at SAFE_Z first (lower next to the key posts: keyposts.py), then
# in and out along X only: the carried tool reaches into the dock. A guard trip clears by homing Z, then X, then Y (a stall loses X steps).
# A pick that ends with the tool not on the head puts it back (guarded) and tries once more; a
# failure that stays leaves the motors off (M84) to clear by hand.
from dataclasses import dataclass, asdict

SAFE_Z = 9.2
TRAVEL, Z_SPEED, FAST_IN, CRAWL, NUDGE, LEAVE = 120.0, 15.0, 40.0, 10.0, 25.0, 40.0    # mm/s
CRAWL_FROM = 3.0        # mm before the lock X: fast up to there, then guarded steps (a calibrated
                        #   holder is clean to ~1 mm out; calibration's own passes start 10 out)
RETURN_FROM = 10.0      # the carried tool rides the holder's front lip from ~9 mm out
CLEAN_G = 15.0          # |g| under this: nothing touching yet
G_PER_MM = 20.0         # scoring an approach: 20 g of mean drag count as 1 mm less reach
LOCK_G = 70.0           # calibration: lock at the deepest X under this,
LOCK_PAST = 1.5         #   at most this far past where contact starts
PICK_GUARD = 90.0       # g: stop going in (empty head); 60 until 2026-11-17: the new big-hole pen holders
                        #   tripped it at -69 (41, uncalibrated), the moves are smooth now
LOCK_GUARD = 160.0      #   the last step to the lock X (pogos push ~60); 120 until 2026-11-17 (43: -130)
RETURN_GUARD = 250.0    #   carried: rides +40..+144, closes the switch at up to -160 (170 until 2026-11-19:
                        #   a Lumocolor rides +150..+193, every return stopped once: too strict)
LEAN_G = 45.0           # pogo tool: lean in until the cell reads this, then lock 2
LEAN_MAX = 0.5          #   mm past the lock X at most
CARRIED_MIN = 12.0      # g a carried tool weighs at least (the test tool: ~30)
PROFILE_GUARD = 40.0    # calibration passes stop here: over a Z-too-high drag (-20..-35 g), under
                        #   the walls; a wall pushed to 50 g skipped an X step each pass (2026-11-08)
PROFILE_HOME_G = 25.0   #   a pass that touched more than this homes X/Y after it
ANGLES = (-0.02, -0.01, 0.01, 0.02)    # calibration: slot angles tried (mm Y per mm X; 0.02 ~ 1.1 deg)
PICK_TRIES = 2          # a pick that leaves the tool behind (or hanging): back in, and once more
UNLOCK_DEPTH = 0.0      # mm past where the switch closes (the holder's magnets pull the tool home)
RETURN_CHECKS = (5.0, 1.5)  # mm before the lock X: one force check each, moving between them
SEAT_G = 150.0          # a return pushes the tool on from its switch to the lock X (its seat) until this
                        #   much more than riding in (2026-12-06: left at the switch, 5 mm out, with the key
                        #   open, the head's magnets held the th7 tool ~2 mm proud of its seat)
RETURN_CHECK_G = 250.0  #   off by more than this at a check: out (rides up to ~+193; 150 until 2026-11-19)
RETURN_TRIES_UP = (0.2, 0.4)    # a return tripped by + (the nose pushed up: riding low): again this much
RETURN_TRIES_DOWN = (-0.2,)     #   higher; by -: lower (2026-11-19: a Lumocolor in 45 rode +150..+178 at
                                #   1.5 mm out, three times the same; the motors went off with it on)
SETTLE = 0.05           # s after a step before reading the force
SAMPLE = 0.04           # s of force averaged (4 samples at 100/s)


class DockError(RuntimeError):
    pass


@dataclass
class Holder:
    '''One holder: approach at (x, y), lock at x + dx, z empty, zc carried. a: its slot's angle,
    mm of Y per mm of X (2026-11-17: the holders sit a little turned, the tools brush going in
    straight); y is where the slot is at the lock X.'''
    tool: int
    x: float
    y: float
    z: float
    dx: float
    zc: float
    a: float = 0.0

    @property
    def lock_x(self):
        return self.x + self.dx

    def y_at(self, x):
        return self.y + self.a * (x - self.lock_x)


class DockIO:
    '''What docking needs from the machine (the extension's, or a test's fake).'''

    def move(self, x=None, y=None, z=None, speed=TRAVEL): raise NotImplementedError
    def position(self): raise NotImplementedError                   # [x, y, z] commanded
    def wait(self): raise NotImplementedError
    def pause(self, seconds): raise NotImplementedError
    def grams(self, seconds=SAMPLE): raise NotImplementedError      # mean force, None: no samples
    def tare(self): raise NotImplementedError
    def tool_kind(self): raise NotImplementedError                  # 'none' | 'passive' | 'id'
    def in_holder(self, tool): raise NotImplementedError            # raw switch read, None: unreadable
    def k_unlocks(self): raise NotImplementedError                  # K_UNLOCKs since the last K_LOCK, None: unknown
    def k_open(self): return None                                   # K's switch (the unlock end) after the last
                                                                    #   K_UNLOCK: True open, False not, None: unknown
    def y_limits(self): return (float('-inf'), float('inf'))        # the Y axis' range
    def z_max(self, y): return float('inf')                         # highest Z at this Y (the key posts)
    def run(self, script): raise NotImplementedError                # G-code (K_LOCK, G28 X, ..)
    def say(self, msg): raise NotImplementedError


# -- reading a profile ----------------------------------------------------

def judge(rows, clean_g=CLEAN_G):
    '''rows [(x, g, in_holder)] of one approach (stopped at a guard or at its end) -> clean_to: the
    last x before |g| reaches clean_g (None: touching from the start); drag: the mean of the first
    contact (+ pushed up: Z low, - pressed down: Z high); knocked: the tool came off its switch;
    score: how far it got less its mean drag (G_PER_MM), the higher the cleaner.'''
    clean_to, i = None, 0
    while i < len(rows) and abs(rows[i][1]) < clean_g:
        clean_to = rows[i][0]
        i += 1
    contact = [g for _, g, _ in rows[i:i + 3]]
    reach = rows[-1][0] if rows else float('-inf')
    soft = sum(abs(g) for _, g, _ in rows[:-1]) / max(1, len(rows) - 1)
    return {'clean_to': clean_to, 'drag': sum(contact) / len(contact) if contact else 0.0,
            'knocked': any(not held for _, _, held in rows), 'peak': max((abs(g) for _, g, _ in rows), default=0.0),
            'reach': reach, 'score': reach - soft / G_PER_MM}


def lock_x_from(rows, lock_g=LOCK_G, past=LOCK_PAST, clean_g=CLEAN_G):
    '''The lock X from a fine pass at the found (y, z): the deepest x still under lock_g,
    at most `past` mm beyond where the wall starts: the last run of contact that lasts to the end
    of the pass (2026-12-06, holder 41 with th7 tools: a +19 g lip at X169.5-170.5, free again to
    173.5, the wall at 174; counted from the lip, the lock X came out ~3 mm short of where the head
    mates, and the key closed on nothing).'''
    deepest = None
    for x, g, _ in rows:
        if abs(g) > lock_g:
            break
        deepest = x
    onset = None
    for x, g, _ in rows:
        if abs(g) >= clean_g:
            onset = x if onset is None else onset
        else:
            onset = None
    if deepest is None:
        return None
    return min(deepest, onset + past) if onset is not None else deepest


def band_centre(results, slack=1.0):
    '''results {y: judge()} -> the middle of the run of Ys that score within slack of the best
    one without knocking the tool. None when nothing went in.'''
    ok = {y: r for y, r in results.items() if not r['knocked']}
    if not ok:
        return None
    best = max(r['score'] for r in ok.values())
    good = sorted(y for y, r in ok.items() if r['score'] >= best - slack)
    top = max(good, key=lambda y: ok[y]['score'])
    lo = hi = top                       # the run of good Ys around the best one
    ys = sorted(results)
    i = ys.index(top)
    while i > 0 and ys[i - 1] in good:
        i -= 1; lo = ys[i]
    i = ys.index(top)
    while i < len(ys) - 1 and ys[i + 1] in good:
        i += 1; hi = ys[i]
    return (lo + hi) / 2


def better(a, b):
    '''Is judge() a a cleaner approach than b (its score; a knocked tool never is).'''
    if a['knocked']:
        return False
    return b is None or b['knocked'] or a['score'] > b['score']


# -- the routines ---------------------------------------------------------

class Docking:

    def __init__(self, io: DockIO):
        self.io = io
        self.trip_g = None          # put_back's last check trip, g (+: the nose pushed up)
        self.h = None               # the holder whose slot the head is in or at: X moves follow its line

    # moves
    def _x(self, x, speed):
        '''Along the current holder's slot to x (Y follows its angle).'''
        if self.h is None or not self.h.a:
            self.io.move(x=x, speed=speed)
        else:
            self.io.move(x=x, y=round(self.h.y_at(x), 4), speed=speed)

    def _at(self, x, speed=CRAWL):
        self._x(x, speed)
        self.io.wait()
        self.io.pause(SETTLE)
        g = self.io.grams()
        if g is None:
            raise DockError("LIT: no force samples")
        return g

    def _to_holder(self, h, z):
        '''Up, over to the holder's approach point, down to z: Y moves only at X <= the holder's x
        (deeper, the carried tool reaches into the dock: out along X first).'''
        if self.io.position()[0] > h.x:
            self._x(h.x, LEAVE)             # out along the slot it is in
        self.h = h
        y = round(h.y_at(h.x), 4)
        top = min(SAFE_Z, self.io.z_max(self.io.position()[1]), self.io.z_max(y))     # under the key posts
        if top < z - 1e-6:
            raise DockError(f"holder {h.tool}: its Z{z:g} is over Z{top:g}, the most next to the key posts")
        self.io.move(z=top, speed=Z_SPEED)
        self.io.move(x=h.x, y=y, speed=TRAVEL)
        self.io.move(z=z, speed=Z_SPEED)
        self.io.wait()

    def _out(self, h, home=False):
        '''Back along X to the approach point. home (a stall may have lost steps): the safe
        clearance instead, Z homed first, then X (out of the dock), then Y.'''
        if home:
            self.clear()
            return
        self._x(h.x, LEAVE)
        self.io.wait()

    def clear(self):
        '''The safe clearance: home Z (up), then X, then Y.'''
        self.io.wait()
        for axis in 'ZXY':
            self.io.run(f"G28 {axis}")

    def _crawl(self, h, x_from, x_to, guard, base, until=None, step=0.5, coarse=True):
        '''Guarded steps from x_from to x_to (1 mm ones up to 2 mm before it when coarse):
        [(x, g - base, in_holder)]. Stops at the guard (backs out, homes, raises) or when
        until(rows) says so.'''
        rows, x = [], x_from
        while x < x_to - 1e-6:
            x = round(min(x_to, x + (1.0 if coarse and x < x_to - 2 else step)), 3)
            g = self._at(x) - base
            rows.append((x, round(g, 1), self.io.in_holder(h.tool)))
            if abs(g) > guard:
                z = self.io.position()[2]
                self._out(h, home=True)
                seen = ' '.join(f'{rx:g}:{rg:+.0f}' for rx, rg, _ in rows[-6:])
                raise DockError(f"holder {h.tool}: {g:+.0f} g at X{x:g} Y{h.y:g} Z{z:g} (guard {guard:g}; "
                                f"X:g {seen}): out, X/Y homed")
            if until and until(rows):
                break
        return rows

    def unlock_open(self):
        '''K open: one K_UNLOCK since the last K_LOCK (a return leaves it so).'''
        done = self.io.k_unlocks() or 0
        for _ in range(max(0, 1 - done)):
            self.io.run("K_UNLOCK")

    def pick(self, h, push=0.3, second='auto'):
        '''Take the tool out of holder h. -> a summary dict.'''
        io = self.io
        self._to_holder(h, h.z)
        self.unlock_open()
        self._x(h.lock_x - CRAWL_FROM, FAST_IN)
        io.wait(); io.pause(SETTLE)
        io.tare()
        rows = self._crawl(h, h.lock_x - CRAWL_FROM, h.lock_x - 0.5, PICK_GUARD, 0.0)
        rows += self._crawl(h, h.lock_x - 0.5, h.lock_x, LOCK_GUARD, 0.0)
        # the grab: the macro's nudge, pushed in, lock 1
        x0 = h.lock_x
        for dx, dy, dz in ((-0.5, -0.5, 0.5), (0.5, 0.5, 0.0), (0.0, 0.0, -0.5)):
            pos = io.position()
            io.move(x=pos[0] + dx, y=pos[1] + dy, z=pos[2] + dz, speed=NUDGE)
        self._x(x0 + push, NUDGE)
        io.wait()
        io.run("K_LOCK")
        g1 = self._at(x0)
        kind = io.tool_kind()
        pogo = kind != 'none'
        where = 'holder' if second == 'holder' or (second == 'auto' and pogo) else 'air'
        if where == 'holder':
            x, g = x0, g1
            while g > -LEAN_G and x < x0 + LEAN_MAX - 1e-6:
                x = round(x + 0.1, 2)
                g = self._at(x)
                if abs(g) > LOCK_GUARD:
                    break
            io.run("K_LOCK")
            self._at(x0)
        io.run("TOOL_CHANGE_PHASE PHASE=leave")
        self._x(h.x, LEAVE)
        io.wait()
        if where == 'air':
            io.run("K_LOCK")
        io.pause(0.15)
        carried = io.grams(0.2)
        if carried is None or carried > -CARRIED_MIN:
            raise DockError(f"holder {h.tool}: the tool is not on the head ({carried} g carried)")
        if io.in_holder(h.tool) is True:    # 2026-11-17, holder 41: a missed grab read -12 g and more (the head
            raise DockError(f"holder {h.tool}: the tool is not on the head (still in its holder; "   # dragging)
                            f"{carried:.0f} g read)")
        return {'tool': h.tool, 'kind': kind, 'second': where, 'lock1_g': round(g1, 1),
                'carried_g': round(carried, 1), 'peak_g': max(abs(r[1]) for r in rows) if rows else 0.0}

    def pick_safe(self, h, push=0.3, second='auto', tries=PICK_TRIES):
        '''pick(), recovering: a tool not on the head after the pick (left in its holder, or hanging
        off the head) goes back in, guarded, and the pick goes again; a guard trip on the way in
        (cleared: homed Z, X, Y) goes again too. The last failure: cleared, motors off (M84).'''
        for i in range(tries):
            try:
                return self.pick(h, push=push, second=second)
            except DockError as e:
                last = e
                self.io.say(f"[Dock] pick {i + 1}/{tries} of {h.tool}: {e}")
                if i + 1 == tries:
                    break
                if 'not on the head' in str(e):
                    try:
                        if self.io.in_holder(h.tool) is not True:
                            self.put_back(h)            # hanging off the head: back into its holder
                        else:
                            self._out(h)
                    except DockError as e2:
                        last = e2
                        break
        self.give_up()
        raise DockError(f"{last} (after {tries} tries; motors off: clear it by hand, then home)")

    def give_up(self):
        '''Z up (homed) if it can, then the motors off: the user clears it by hand.'''
        try:
            self.io.run("G28 Z")
        except Exception:
            pass
        self.io.run("M84")

    def put_back(self, h, depth=UNLOCK_DEPTH, unlock_at=None, open_first=False, seat_it=True):
        '''Return the carried tool to holder h. -> a summary dict. open_first: K opens at the approach
        point, before going in (the head's magnets hold the tool, the holder's take it). Else (a pogo
        tool: the pins push it off once open) inside: unlock_at mm before the lock X once the holder
        has the tool, None: at the switch. seat_it: from the switch on to the lock X (the seat) before
        leaving, so the holder's magnets have it home.'''
        io = self.io
        self._to_holder(h, h.zc)
        if open_first:
            self._open_carried(h)
            unlock_at = None
        io.pause(0.2)
        base = io.grams(0.2)
        if base is None:
            raise DockError("LIT: no force samples")
        self._x(h.lock_x - RETURN_FROM, FAST_IN)
        # through the lip ride without stopping, the force read at a few points only
        checks = sorted(set(RETURN_CHECKS) | ({unlock_at} if unlock_at is not None else set()), reverse=True)
        rows, unlocked = [], open_first
        for back in checks:
            x = h.lock_x - back
            g = self._at(x) - base
            rows.append((x, round(g, 1), io.in_holder(h.tool)))
            if abs(g) > RETURN_CHECK_G:
                self._out(h, home=True)
                self.trip_g = g
                raise DockError(f"holder {h.tool}: {g:+.0f} g at X{x:g} going in carried (Z{h.zc:g}"
                                f"{', key open' if unlocked else ''}): out, X/Y homed, the tool still on")
            if back == unlock_at and not unlocked:      # (never with open_first: unlock_at is None)
                self._unlock_in_holder(h, x)
                unlocked = True
            if rows[-1][2]:
                break
        if not rows[-1][2]:
            try:
                rows += self._crawl(h, rows[-1][0], h.lock_x + 1.0, RETURN_GUARD, base,
                                    until=lambda rows: rows[-1][2], step=0.25, coarse=False)
            except DockError:
                self.trip_g = None      # the crawl's guard: its rows are in the message, no direction kept
                raise
        if not rows or not rows[-1][2]:
            self._out(h, home=True)
            raise DockError(f"holder {h.tool}: its switch never closed (to X{h.lock_x + 1:g}): out, the tool still on"
                            f"{' (the key is open: take it off by hand)' if unlocked else ''}")
        switch_x = rows[-1][0]
        seat = max(h.lock_x if seat_it else switch_x, switch_x + depth)
        if seat > switch_x + 1e-6 and abs(rows[-1][1]) < RETURN_GUARD - 30:
            # on to the seat (the macro's full depth), softly: stops early once the tool bottoms out
            rows += self._crawl(h, switch_x, seat, RETURN_GUARD, base, step=0.5,
                                until=lambda rows: abs(rows[-1][1]) > SEAT_G)
        if not unlocked:
            self._unlock_in_holder(h, io.position()[0])
        io.run("TOOL_CHANGE_PHASE PHASE=leave")
        self._x(h.x, LEAVE)
        io.wait()
        opened = h.x if open_first else h.lock_x - unlock_at if unlock_at is not None else switch_x
        return {'tool': h.tool, 'switch_x': switch_x, 'seat_x': rows[-1][0], 'ride_g': max(abs(r[1]) for r in rows),
                'unlocked_at': opened}

    def _open_carried(self, h, tries=2):
        '''K open at the approach point with the tool on (out of any holder: nothing loads the key), checked on
        K's switch; still shut after `tries`: the return stops here, the tool locked on, nothing went in.'''
        for i in range(tries):
            self.io.run("K_UNLOCK IN_HOLDER=1")
            if self.io.k_open() is not False:
                return
            self.io.say(f"[Dock] {h.tool}: the key stayed shut at the approach (K switch open)"
                        f"{': again' if i + 1 < tries else ''}")
        raise DockError(f"holder {h.tool}: the key won't open at the approach (K's switch never triggered): the "
                        f"tool is still locked on, nothing went in")

    def _unlock_in_holder(self, h, x, tries=3):
        '''K open (twice) with the tool in its holder at x, checked on K's switch (the unlock end): a key
        held in the plate's dent (2026-11-19, a Lumocolor in 45: both unlocks left it shut, the head pulled
        the pen back out) eases off 0.3 mm, comes back to x and goes again. Never leaves with the key shut.'''
        for i in range(tries):
            self.io.run("K_UNLOCK IN_HOLDER=1")
            self.io.run("K_UNLOCK IN_HOLDER=1")
            if self.io.k_open() is not False:
                return
            if i + 1 < tries:
                # off the dent and back where the holder has the tool (unlocked any further out, it drops)
                self.io.say(f"[Dock] {h.tool}: the key stayed shut (K switch open): eased off 0.3 mm and back, again")
                self._at(round(x - 0.3, 3))
                self._at(x)
        raise DockError(f"holder {h.tool}: the key won't open (K's switch never triggered): the tool is in its holder, "
                        f"locked to the head; the head stays (motors on). Open the key by hand (M84 frees K), then home")

    def put_back_safe(self, h, depth=UNLOCK_DEPTH, unlock_at=None, open_first=False, seat_it=True):
        '''put_back(), recovering: a return tripped at a check goes again a little higher (+ force: the
        tool rode low) or lower (-), out and homed in between. The last failure leaves the tool on, the
        head out of the dock and homed (motors on: TOOL_HANDOFF, or a retry). -> its dict + 'dz'.'''
        zc, errors = h.zc, []
        offsets = [0.0]
        for i in range(1 + len(RETURN_TRIES_UP)):
            self.trip_g = None
            dz = offsets[-1]
            h.zc = round(zc + dz, 3)
            try:
                r = self.put_back(h, depth=depth, unlock_at=unlock_at, open_first=open_first, seat_it=seat_it)
                r['dz'] = dz
                if dz:
                    self.io.say(f"[Dock] {h.tool}: back at carried Z{h.zc:g} ({dz:+g}): set zc for this pen/holder?")
                return r
            except DockError as e:
                errors.append(f"Z{h.zc:g}: {e}")
                if self.trip_g is None or 'never closed' in str(e) or "won't open" in str(e):
                    break
                steps = RETURN_TRIES_UP if self.trip_g > 0 else RETURN_TRIES_DOWN
                tried = [o for o in offsets if (o > 0) == (self.trip_g > 0) and o]
                if len(tried) >= len(steps):
                    break
                offsets.append(steps[len(tried)])
                self.io.say(f"[Dock] return {h.tool} tripped at Z{h.zc:g} ({self.trip_g:+.0f} g): again at "
                            f"Z{zc + offsets[-1]:g}")
            finally:
                h.zc = zc
        raise DockError('; '.join(errors) + " (the tool is still on, the head out and homed: TOOL_HANDOFF, or fix and retry)")

    # calibration
    def profile(self, h, y, z, x_guess, span=(10.0, 2.5), guard=PROFILE_GUARD, step=0.5):
        '''Empty head in at (y, z), 0.5 mm steps around x_guess: judge() + the rows. Homes X/Y
        after any real contact (PROFILE_HOME_G: a wall can skip X steps) or a knocked tool.'''
        io = self.io
        p = Holder(h.tool, h.x, y, z, h.dx, h.zc, h.a)
        self._to_holder(p, z)
        self._x(x_guess - span[0], FAST_IN)
        io.wait(); io.pause(SETTLE)
        io.tare()
        rows, x = [], x_guess - span[0]
        while x < x_guess + span[1] - 1e-6:
            x = round(x + step, 3)
            g = self._at(x)
            held = io.in_holder(h.tool)
            rows.append((x, round(g, 1), held is not False))
            if abs(g) > guard or held is False:
                break
        touched = any(abs(g) > PROFILE_HOME_G for _, g, _ in rows) or (rows and not rows[-1][2])
        self._out(p, home=touched)
        if touched and io.in_holder(h.tool) is False:
            io.pause(1.0)
            if io.in_holder(h.tool) is False:
                raise DockError(f"holder {h.tool}: the tool came off its seat at Y{y:g} Z{z:g}: put it back")
        r = judge(rows)
        r['rows'] = rows
        return r

    def calibrate(self, h, z_step_mm=0.2, y_span=1.0, proof=True):
        '''Find Y, Z, the lock X and the carried Z of holder h from its current values (Y within
        ~±2 mm, Z ~±0.6): coarse Y, Z, the Y band, a fine pass for the lock X, then a pickup and a
        return (proof). The holder must have its tool, the head none. -> a Holder.'''
        io = self.io
        self.unlock_open()
        x_guess = h.lock_x
        def at(y, z, what):
            r = self.profile(h, y, z, x_guess)
            io.say(f"[Dock] {h.tool} {what} Y{y:.2f} Z{z:.2f}: to X{r['reach']:g}, score {r['score']:.2f}, "
                   f"first contact {r['drag']:+.0f} g{', knocked' if r['knocked'] else ''}")
            return r
        # coarse Y at the given Z: the deepest of ±2 by 1
        lo, hi = io.y_limits()
        # the line in, at the saved angle, from the approach point: both ends in range (T4 at Y176, a -0.01:
        # Y177 started at Y177.49, 2026-11-23)
        ok = lambda y: lo <= y <= hi and lo <= y + h.a * (h.x - h.lock_x) <= hi
        coarse = {}
        for k in (0, -1, 1, -2, 2):
            y = round(h.y + k, 3)
            if ok(y):
                coarse[y] = at(y, h.z, 'Y')
        y0 = h.y
        for y, r in coarse.items():
            if better(r, coarse[y0]):
                y0 = y
        # Z: climb toward the deepest clean approach; the first contact's sign says which way first
        z, best = h.z, coarse[y0]
        way, step, tried = (1 if best['drag'] > 0 else -1), z_step_mm, {z}
        while step >= 0.1 - 1e-9:
            cand = round(z + way * step, 3)
            r = at(y0, cand, 'Z') if cand not in tried else None
            tried.add(cand)
            if r is not None and better(r, best):
                z, best = cand, r
            elif round(z - way * step, 3) not in tried:
                way = -way
            else:
                step /= 2
        if best['knocked'] or best['reach'] < x_guess - 6:
            raise DockError(f"holder {h.tool}: nothing goes in around Y{h.y:g} Z{h.z:g}: measure it again")
        # Y: the band that goes in as deep, its middle
        results = {y0: best}
        n = int(round(y_span / 0.5))
        for k in sorted(range(-n, n + 1), key=abs):
            y = round(y0 + 0.5 * k, 3)
            if y not in results and ok(y):
                results[y] = at(y, z, 'band')
        y = band_centre(results)
        if y is None:
            raise DockError(f"holder {h.tool}: no Y goes in around Y{h.y:g}")
        # the angle: the slope going in deepest with the least drag (straight: the tools brush)
        a, best_a = 0.0, results.get(y) or at(y, z, 'angle 0')
        for cand in ANGLES:
            tilted = Holder(h.tool, h.x, y, z, h.dx, h.zc, cand)
            if not lo <= tilted.y_at(h.x) <= hi:       # T4 next to Y max: its approach point out of range
                io.say(f"[Dock] {h.tool} angle {cand:+.3f}: approach Y{tilted.y_at(h.x):.2f} out of range, skipped")
                continue
            r = self.profile(tilted, y, z, x_guess)
            io.say(f"[Dock] {h.tool} angle {cand:+.3f}: to X{r['reach']:g}, score {r['score']:.2f}, "
                   f"first contact {r['drag']:+.0f} g")
            if better(r, best_a):
                a, best_a = cand, r
        # the lock X: a fine last pass at (y, z) along the angle
        r = self.profile(Holder(h.tool, h.x, y, z, h.dx, h.zc, a), y, z, x_guess, span=(4.0, 3.0),
                         guard=LOCK_G, step=0.25)
        lock_x = lock_x_from(r['rows'])
        if lock_x is None:
            raise DockError(f"holder {h.tool}: no lock X at Y{y:g} Z{z:g}")
        found = Holder(h.tool, h.x, y, z, round(lock_x - h.x, 2), z, a)
        io.say(f"[Dock] {h.tool}: Y{y:g} Z{z:g} lock X{lock_x:g} angle {a:+.3f}")
        if proof:
            found.zc = self.prove(found)
        return found

    def prove(self, h, tries=(0.0, 0.2, 0.4, -0.2)):
        '''A pickup (0.5 deeper once if the grab misses) and a return; the carried Z from the first
        return that closes the switch.'''
        try:
            self.pick(h)
        except DockError as e:
            if 'not on the head' not in str(e) or self.io.in_holder(h.tool) is False:
                raise
            self.io.say(f"[Dock] {h.tool}: {e}; again 0.5 deeper")
            h.dx = round(h.dx + 0.5, 2)
            self.unlock_open()
            self.pick(h)
        for dz in tries:
            p = Holder(h.tool, h.x, h.y, h.z, h.dx, round(h.z + dz, 3))
            try:
                r = self.put_back(p)
                self.io.say(f"[Dock] {h.tool}: back at Z{p.zc:g}, switch X{r['switch_x']:g}, ride {r['ride_g']:.0f} g")
                return p.zc
            except DockError as e:
                self.io.say(f"[Dock] {h.tool}: return at Z{p.zc:g}: {e}")
        raise DockError(f"holder {h.tool}: no return Z worked, the tool is still on the head")


def holder_dict(h):
    return {k: v for k, v in asdict(h).items() if k != 'tool'}
